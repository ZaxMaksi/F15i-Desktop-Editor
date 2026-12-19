"""USB HID transport for MOOER F15i on Windows (via hidapi).

Verified on live hardware (MOOER F15i firmware V1.2.0):
  - USB Composite Device: VID=0x34DB (Mooer Corporation), PID=0x000B (Application)
    (Bootloader / DFU mode uses PID=0xF000)
  - Interface MI_03: HID-compliant device (UsagePage=0x0001, Usage=0x0000)
    InputReportByteLength=65, OutputReportByteLength=65 (Report ID 0x00 + 64B payload)
  - Framing over HID:
    * TX (Host -> F15i): 65-byte report [0x00, chunk_len (1..63), chunk_bytes..., 0x00 padding]
    * RX (F15i -> Host): 64-byte report [chunk_len (1..63), chunk_bytes..., 0x00 padding]
    Concatenating chunks across reports carries the exact same AA 55 + CRC-16/CCITT protocol as BLE.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import threading
from typing import Callable

from .protocol import Cmd, FrameDecoder, build_frame, cmd_ack_drum

F15I_USB_VID = 0x34DB
F15I_USB_PID = 0x000B
F15I_BOOTLOADER_PID = 0xF000
F15I_HID_INTERFACE = 3

HID_REPORT_ID = 0x00
HID_PAYLOAD_SIZE = 64
HID_MAX_CHUNK = HID_PAYLOAD_SIZE - 1  # 63 bytes after 1-byte chunk length prefix


@dataclass
class HidDeviceInfo:
    path: bytes
    vendor_id: int
    product_id: int
    interface_number: int
    manufacturer: str
    product: str
    serial_number: str
    usage_page: int
    usage: int

    @property
    def path_str(self) -> str:
        return self.path.decode("utf-8", errors="replace") if isinstance(self.path, bytes) else str(self.path)


def pack_hid_reports(frame: bytes) -> list[bytes]:
    """Split an AA 55 frame into 65-byte HID Output Reports: [0x00, len, data..., 0x00 pad]."""
    if not frame:
        return []
    reports: list[bytes] = []
    for off in range(0, len(frame), HID_MAX_CHUNK):
        chunk = frame[off : off + HID_MAX_CHUNK]
        pad_len = HID_MAX_CHUNK - len(chunk)
        reports.append(bytes([HID_REPORT_ID, len(chunk)]) + chunk + bytes(pad_len))
    return reports


def unpack_hid_report(raw: bytes | bytearray | list[int]) -> bytes:
    """Extract framed bytes from a 64-byte (or 65-byte with Report ID 0x00) HID Input Report."""
    data = bytes(raw)
    if not data:
        return b""
    # If OS/backend included leading Report ID 0x00 in a 65-byte buffer, strip it
    if len(data) == HID_PAYLOAD_SIZE + 1 and data[0] == HID_REPORT_ID:
        data = data[1:]
    chunk_len = data[0]
    if chunk_len == 0 or chunk_len > len(data) - 1:
        return b""
    return data[1 : 1 + chunk_len]


def scan_usb_devices(
    vendor_id: int = F15I_USB_VID,
    product_id: int = F15I_USB_PID,
) -> list[HidDeviceInfo]:
    """Enumerate connected MOOER F15i USB HID interfaces."""
    import hid  # Lazy import so BLE-only environments still work

    found: list[HidDeviceInfo] = []
    for d in hid.enumerate(vendor_id, product_id):
        found.append(
            HidDeviceInfo(
                path=d["path"],
                vendor_id=int(d.get("vendor_id", 0)),
                product_id=int(d.get("product_id", 0)),
                interface_number=int(d.get("interface_number", -1)),
                manufacturer=str(d.get("manufacturer_string") or ""),
                product=str(d.get("product_string") or ""),
                serial_number=str(d.get("serial_number") or ""),
                usage_page=int(d.get("usage_page", 0)),
                usage=int(d.get("usage", 0)),
            )
        )
    # Prefer interface MI_03 first if multiple interfaces appear
    found.sort(key=lambda info: (0 if info.interface_number == F15I_HID_INTERFACE else 1, info.interface_number))
    return found


class UsbHidTransport:
    """Async USB HID transport mirroring BleTransport's API for MOOER F15i."""

    transport_name = "USB-HID"

    def __init__(
        self,
        device_path: bytes | str | None = None,
        vendor_id: int = F15I_USB_VID,
        product_id: int = F15I_USB_PID,
        auto_ack_drum: bool = True,
        on_frame: Callable[[int, bytes], None] | None = None,
        on_raw_rx: Callable[[bytes], None] | None = None,
        on_raw_tx: Callable[[bytes], None] | None = None,
    ) -> None:
        self._device_path_override = (
            device_path.encode("utf-8") if isinstance(device_path, str) else device_path
        )
        self.vendor_id = vendor_id
        self.product_id = product_id
        self._auto_ack_drum = auto_ack_drum
        self._on_frame = on_frame
        self._on_raw_rx = on_raw_rx
        self._on_raw_tx = on_raw_tx

        self._dev: object | None = None
        self._decoder = FrameDecoder()
        self._tx_lock = asyncio.Lock()
        self._io_lock = threading.Lock()
        self._pending: dict[int, list[asyncio.Future[bytes]]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event = threading.Event()
        self._reader_thread: threading.Thread | None = None

        self.device_info: HidDeviceInfo | None = None

    @property
    def crc_errors(self) -> int:
        return self._decoder.crc_errors

    @property
    def is_connected(self) -> bool:
        return self._dev is not None and not self._stop_event.is_set()

    async def connect(self, timeout: float = 5.0) -> None:
        del timeout  # HID open is immediate
        import hid

        self._loop = asyncio.get_running_loop()
        self._decoder.clear()
        self._stop_event.clear()

        devices = scan_usb_devices(self.vendor_id, self.product_id)
        if self._device_path_override is not None:
            target_path = self._device_path_override
            self.device_info = next((d for d in devices if d.path == target_path), None)
        else:
            if not devices:
                raise RuntimeError(
                    f"No MOOER F15i USB HID device found (VID=0x{self.vendor_id:04X}, PID=0x{self.product_id:04X}). "
                    "Ensure F15i is powered on and connected via USB-C data cable."
                )
            self.device_info = devices[0]
            target_path = self.device_info.path

        dev = hid.device()
        dev.open_path(target_path)
        dev.set_nonblocking(False)
        self._dev = dev

        # Drain any stale buffered input reports quickly
        while True:
            stale = dev.read(HID_PAYLOAD_SIZE + 1, timeout_ms=5)
            if not stale:
                break

        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            name="f15i-hid-reader",
            daemon=True,
        )
        self._reader_thread.start()

    def _reader_loop(self) -> None:
        while not self._stop_event.is_set():
            dev = self._dev
            if dev is None:
                break
            try:
                raw = dev.read(HID_PAYLOAD_SIZE + 1, timeout_ms=50)
            except OSError:
                break
            except Exception:
                break
            if not raw:
                continue
            chunk = unpack_hid_report(raw)
            if chunk and self._loop is not None and not self._loop.is_closed():
                self._loop.call_soon_threadsafe(self._handle_rx_chunk, chunk)

    def _handle_rx_chunk(self, chunk: bytes) -> None:
        if self._on_raw_rx:
            self._on_raw_rx(chunk)

        for payload in self._decoder.feed(chunk):
            if not payload:
                continue
            cmd = payload[0]
            body = payload[1:]

            waiters = self._pending.get(cmd)
            if waiters:
                while waiters:
                    fut = waiters.pop(0)
                    if not fut.done():
                        fut.set_result(body)
                        break

            if self._auto_ack_drum and cmd == Cmd.DRUM_STATE_PUSH and self._loop is not None:
                self._loop.create_task(self.send_payload(cmd_ack_drum()))

            if self._on_frame:
                self._on_frame(cmd, body)

    async def disconnect(self) -> None:
        self._stop_event.set()
        for futs in self._pending.values():
            for fut in futs:
                if not fut.done():
                    fut.cancel()
        self._pending.clear()

        thread = self._reader_thread
        self._reader_thread = None
        if thread is not None and thread.is_alive():
            await asyncio.to_thread(thread.join, 0.5)

        dev = self._dev
        self._dev = None
        if dev is not None:
            try:
                dev.close()
            except Exception:
                pass

    async def send_payload(self, payload: bytes, timeout: float = 2.0) -> bytes:
        """Frame and send payload over USB HID in 65-byte chunked Output Reports."""
        if self._dev is None:
            raise RuntimeError("Not connected to F15i USB HID")

        frame = build_frame(payload)
        if self._on_raw_tx:
            self._on_raw_tx(frame)

        reports = pack_hid_reports(frame)
        async with self._tx_lock:
            def _write_all() -> None:
                with self._io_lock:
                    if self._dev is None:
                        raise RuntimeError("USB HID device closed")
                    for rep in reports:
                        written = self._dev.write(rep)
                        if written < 0:
                            raise OSError(f"HID write failed (returned {written})")

            try:
                await asyncio.wait_for(asyncio.to_thread(_write_all), timeout=timeout)
            except asyncio.TimeoutError as exc:
                raise TimeoutError("USB HID write timed out (device unresponsive or disconnected)") from exc
        return frame

    async def request(
        self,
        payload: bytes,
        expect_cmd: int,
        timeout: float = 3.0,
        retries: int = 3,
    ) -> bytes:
        """Send payload and wait for response frame with `expect_cmd`."""
        loop = asyncio.get_running_loop()
        last_err: Exception | None = None

        for _attempt in range(retries):
            fut: asyncio.Future[bytes] = loop.create_future()
            self._pending.setdefault(expect_cmd, []).append(fut)
            try:
                await self.send_payload(payload)
                return await asyncio.wait_for(fut, timeout=timeout)
            except asyncio.TimeoutError as exc:
                last_err = exc
                waiters = self._pending.get(expect_cmd, [])
                if fut in waiters:
                    waiters.remove(fut)
        raise TimeoutError(
            f"No response CMD 0x{expect_cmd:02X} after {retries} attempts ({timeout}s each)"
        ) from last_err
