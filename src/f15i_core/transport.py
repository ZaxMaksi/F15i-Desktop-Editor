"""BLE GATT transport for MOOER F15i on Windows (via bleak / WinRT)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Callable

from bleak import BleakClient, BleakScanner

from .protocol import Cmd, FrameDecoder, build_frame, cmd_ack_drum

STANDARD_GATT_SERVICES = {
    "00001800-0000-1000-8000-00805f9b34fb",  # Generic Access
    "00001801-0000-1000-8000-00805f9b34fb",  # Generic Attribute
    "0000180a-0000-1000-8000-00805f9b34fb",  # Device Information
    "0000180f-0000-1000-8000-00805f9b34fb",  # Battery Service
}

FUTURE_SERIES_PREFIXES = ("F15I", "F40", "FLE")


@dataclass
class DiscoveredDevice:
    address: str
    name: str
    rssi: int | None = None
    service_uuids: list[str] = field(default_factory=list)


@dataclass
class GattCharacteristicInfo:
    service_uuid: str
    service_description: str
    uuid: str
    handle: int | None
    properties: list[str]


async def scan_ble_devices(
    timeout: float = 5.0,
    f15i_only: bool = True,
) -> list[DiscoveredDevice]:
    """Scan nearby BLE devices. By default filters to MOOER Future Series (`F15i*`)."""
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    devices: list[DiscoveredDevice] = []
    for _addr, (dev, adv) in found.items():
        name = (dev.name or adv.local_name or "").strip()
        if f15i_only and not name.upper().startswith("F15I"):
            continue
        devices.append(
            DiscoveredDevice(
                address=dev.address,
                name=name or "<unnamed>",
                rssi=adv.rssi,
                service_uuids=list(adv.service_uuids or []),
            )
        )
    devices.sort(key=lambda d: (d.rssi if d.rssi is not None else -999), reverse=True)
    return devices


class BleTransport:
    """Async BLE GATT transport implementing MOOER AA 55 chunked write & request/response."""

    def __init__(
        self,
        address: str,
        rx_uuid: str | None = None,
        tx_uuid: str | None = None,
        write_without_response: bool | None = None,
        auto_ack_drum: bool = True,
        on_frame: Callable[[int, bytes], None] | None = None,
        on_raw_rx: Callable[[bytes], None] | None = None,
        on_raw_tx: Callable[[bytes], None] | None = None,
    ) -> None:
        self.address = address
        self._rx_uuid_override = rx_uuid.lower() if rx_uuid else None
        self._tx_uuid_override = tx_uuid.lower() if tx_uuid else None
        self._write_without_response_override = write_without_response
        self._auto_ack_drum = auto_ack_drum
        self._on_frame = on_frame
        self._on_raw_rx = on_raw_rx
        self._on_raw_tx = on_raw_tx

        self._client: BleakClient | None = None
        self._decoder = FrameDecoder()
        self._tx_lock = asyncio.Lock()
        self._pending: dict[int, list[asyncio.Future[bytes]]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

        self.gatt_table: list[GattCharacteristicInfo] = []
        self.rx_uuid: str | None = None
        self.tx_uuid: str | None = None
        self.tx_with_response: bool = True

    @property
    def mtu(self) -> int:
        if self._client is None:
            return 23
        return int(getattr(self._client, "mtu_size", 23) or 23)

    @property
    def chunk_size(self) -> int:
        # Matches SplitWrite.splitWrite: min(mtuNow - 3, 256)
        return max(20, min(self.mtu - 3, 256))

    @property
    def crc_errors(self) -> int:
        return self._decoder.crc_errors

    async def connect(self, timeout: float = 15.0) -> None:
        self._loop = asyncio.get_running_loop()
        self._decoder.clear()
        self._client = BleakClient(self.address, timeout=timeout)
        await self._client.connect()

        self.gatt_table = []
        for svc in self._client.services:
            for ch in svc.characteristics:
                self.gatt_table.append(
                    GattCharacteristicInfo(
                        service_uuid=svc.uuid.lower(),
                        service_description=svc.description or "",
                        uuid=ch.uuid.lower(),
                        handle=getattr(ch, "handle", None),
                        properties=list(ch.properties),
                    )
                )

        self._select_characteristics()
        if not self.rx_uuid or not self.tx_uuid:
            raise RuntimeError(
                f"Could not auto-detect RX/TX characteristics (rx={self.rx_uuid}, tx={self.tx_uuid}). "
                "Inspect GATT table and pass --rx-uuid / --tx-uuid."
            )

        await self._client.start_notify(self.rx_uuid, self._handle_notification)

    def _select_characteristics(self) -> None:
        vendor_chars = [c for c in self.gatt_table if c.service_uuid not in STANDARD_GATT_SERVICES]
        pool = vendor_chars if vendor_chars else self.gatt_table

        if self._rx_uuid_override:
            self.rx_uuid = self._rx_uuid_override
        else:
            # Prefer last vendor char with both read & notify (mirrors IAMPBle.discoverServices)
            rx_read_notify = [c for c in pool if "notify" in c.properties and "read" in c.properties]
            rx_notify = [c for c in pool if "notify" in c.properties]
            rx_indicate = [c for c in pool if "indicate" in c.properties]
            chosen = rx_read_notify or rx_notify or rx_indicate
            self.rx_uuid = chosen[-1].uuid if chosen else None

        if self._tx_uuid_override:
            self.tx_uuid = self._tx_uuid_override
            matched = [c for c in self.gatt_table if c.uuid == self.tx_uuid]
            tx_props = matched[0].properties if matched else ["write"]
        else:
            tx_write = [c for c in pool if "write" in c.properties]
            tx_wnr = [c for c in pool if "write-without-response" in c.properties]
            chosen_tx = tx_write or tx_wnr
            if chosen_tx:
                self.tx_uuid = chosen_tx[-1].uuid
                tx_props = chosen_tx[-1].properties
            else:
                self.tx_uuid = None
                tx_props = []

        if self._write_without_response_override is not None:
            self.tx_with_response = not self._write_without_response_override
        else:
            self.tx_with_response = "write" in tx_props

    async def disconnect(self) -> None:
        for futs in self._pending.values():
            for fut in futs:
                if not fut.done():
                    fut.cancel()
        self._pending.clear()

        if self._client is not None:
            try:
                if self._client.is_connected and self.rx_uuid:
                    await self._client.stop_notify(self.rx_uuid)
            except Exception:
                pass
            try:
                if self._client.is_connected:
                    await self._client.disconnect()
            except Exception:
                pass
            self._client = None

    def _handle_notification(self, _sender: object, data: bytearray) -> None:
        raw = bytes(data)
        if self._on_raw_rx:
            self._on_raw_rx(raw)

        for payload in self._decoder.feed(raw):
            if not payload:
                continue
            cmd = payload[0]
            body = payload[1:]

            # Resolve waiting request futures first
            waiters = self._pending.get(cmd)
            if waiters:
                while waiters:
                    fut = waiters.pop(0)
                    if not fut.done():
                        fut.set_result(body)
                        break

            # Automatic ACK [0x4A, 0x01] on drum state push 0x49 (mirrors F15Params.receive @0xac1dfc)
            if self._auto_ack_drum and cmd == Cmd.DRUM_STATE_PUSH and self._loop is not None:
                self._loop.create_task(self.send_payload(cmd_ack_drum()))

            if self._on_frame:
                self._on_frame(cmd, body)

    async def send_payload(self, payload: bytes) -> bytes:
        """Frame and send a payload over TX characteristic in MTU-sized chunks."""
        if self._client is None or not self._client.is_connected or not self.tx_uuid:
            raise RuntimeError("Not connected to F15i")

        frame = build_frame(payload)
        if self._on_raw_tx:
            self._on_raw_tx(frame)

        csize = self.chunk_size
        async with self._tx_lock:
            for offset in range(0, len(frame), csize):
                chunk = frame[offset : offset + csize]
                for attempt in range(3):
                    try:
                        await self._client.write_gatt_char(
                            self.tx_uuid,
                            chunk,
                            response=self.tx_with_response,
                        )
                        break
                    except Exception:
                        if attempt == 2:
                            raise
                        await asyncio.sleep(0.02)  # 20 ms retry like IAMPBle._writeDataToDevice
        return frame

    async def request(
        self,
        payload: bytes,
        expect_cmd: int,
        timeout: float = 3.0,
        retries: int = 3,
    ) -> bytes:
        """Send payload and wait for response frame with `expect_cmd` (timeout=3s, retries=3)."""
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
