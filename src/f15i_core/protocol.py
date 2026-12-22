"""MOOER F15i wire protocol: AA 55 framing, CRC-16/CCITT, command builders, and parsers.

All byte layouts are verified against MOOER iAMP 2.0.0 (`libapp.so`, Dart 3.11.1).
See `research/BLUETOOTH_PROTOCOL.md`, `research/EFFECTS_DATABASE.md`, and `research/PRESET_FORMAT.md`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
import struct


HEADER = b"\xAA\x55"
MAX_RX_BUFFER = 10_000


class Cmd(IntEnum):
    # Handshake & device info
    GET_DEVICE_INFO = 0x01
    DEVICE_INFO = 0x02
    GET_FIRMWARE_LIST = 0x03
    FIRMWARE_LIST = 0x04

    # Global parameters & EQ
    GET_GLOBAL_PARAMS = 0x11
    GLOBAL_PARAMS = 0x12
    SET_GLOBAL_PARAMS = 0x13
    GLOBAL_PARAMS_PUSH = 0x15
    GET_FACTORY_EQ = 0x17
    FACTORY_EQ = 0x18

    # Presets & FX blocks
    GET_PRESET_PARAMS = 0x21
    PRESET_PARAMS = 0x22
    GET_FX_PARAMS = 0x23
    FX_PARAMS = 0x24
    SET_FX_PARAMS = 0x25
    FX_PARAMS_PUSH = 0x27
    GET_PRESET_NAMES = 0x29
    PRESET_NAMES = 0x2A
    GET_FX_TYPE_STATE = 0x2B
    FX_TYPE_STATE = 0x2C
    SEND_FX_ACTION = 0x2D
    FX_ACTION_RESULT = 0x2E
    SAVE_PRESET = 0x2F
    SAVE_PRESET_RESULT = 0x30
    SELECT_QUICK_TONE = 0x31
    GET_MIC_INST_PRESET = 0x33
    MIC_INST_PRESET = 0x34
    SEND_REPLACED_STATUS = 0x37
    REPLACED_STATUS_RESULT = 0x38
    GET_PRESET_CHANGE_PARAMS = 0x3B
    PRESET_CHANGE_PARAMS = 0x3C

    # Tools (page, tuner, drum, looper)
    ENTER_TOOL_PAGE = 0x41
    ENTER_TOOL_PAGE_ACK = 0x42
    ENTER_PAGE = 0x43
    ENTER_PAGE_ACK = 0x44
    TUNER_PARAMS = 0x45
    SWITCH_DRUM_STATE = 0x47
    DRUM_STATE_PUSH = 0x49
    DRUM_STATE_ACK = 0x4A
    LOOPER_LIST_CHANGED = 0x4C
    SEND_LOOPER_ACTION = 0x4D
    LOOPER_STATE_1 = 0x4E
    LOOPER_STATE_2 = 0x4F
    LOOPER_PROGRESS = 0x51
    GET_LOOPER_FILE_LIST = 0x53
    LOOPER_FILE_LIST = 0x54

    # File transfer (GNR/GIR/Drum)
    TRANSFER_FILE = 0x61
    TRANSFER_FILE_ACK = 0x62
    RECEIVE_FILE = 0x63
    RECEIVE_FILE_DATA = 0x64
    GET_COMMON_FILE_LIST = 0x65
    COMMON_FILE_LIST = 0x66
    COMMON_FILE_LIST_PUSH = 0x69
    DELETE_GNR_GIR = 0x70
    DELETE_GNR_GIR_RESULT = 0x71

    # System, battery, footswitch, USB transfer, factory reset, preset file transfer
    GET_BATTERY_INFO = 0x91
    BATTERY_INFO = 0x92
    BATTERY_INFO_PUSH = 0x93
    SET_FST_CONNECT_STATE = 0x95
    FST_CONNECT_RESULT = 0x96
    FST_STATE_PUSH = 0x97
    USB_TRANSFER_STATE = 0x9B
    RESET_TO_FACTORY = 0xA1
    RESET_TO_FACTORY_RESULT = 0xA2
    SET_ACTIVE_INFO = 0xA7
    SET_ACTIVE_INFO_RESULT = 0xA8
    GET_ACTIVE_INFO = 0xA9
    ACTIVE_INFO = 0xAA
    RECEIVE_PRESET_DATA = 0xAB
    PRESET_DATA_CHUNK = 0xAC
    SEND_PRESET_DATA = 0xAD
    SEND_PRESET_DATA_ACK = 0xAE


FX_CATEGORIES: dict[int, str] = {
    0: "EMPTY",
    1: "OD/DS",
    2: "AMP",
    3: "CAB",
    4: "DYNA",
    5: "FILTER",
    6: "MOD",
    7: "DELAY",
    8: "REVERB",
    9: "EQ",
}


def _make_crc_table(poly: int = 0x1021) -> tuple[int, ...]:
    table = []
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            crc = ((crc << 1) ^ poly) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
        table.append(crc)
    return tuple(table)


_CRC_TABLE = _make_crc_table(0x1021)


def mooer_crc16(body: bytes | bytearray) -> bytes:
    """Compute MOOER CRC-16/CCITT (poly=0x1021, init=0x0000, xorout=0xFFFF, big-endian)."""
    crc = 0
    for b in body:
        crc = ((crc << 8) ^ _CRC_TABLE[((crc >> 8) ^ b) & 0xFF]) & 0xFFFF
    crc ^= 0xFFFF
    return bytes([(crc >> 8) & 0xFF, crc & 0xFF])


def build_frame(payload: bytes | bytearray) -> bytes:
    """Wrap `payload` (starting with CMD byte) into an AA 55 frame with CRC-16."""
    if not payload:
        raise ValueError("Payload must contain at least a CMD byte")
    length = len(payload)
    if length > 0xFFFF:
        raise ValueError(f"Payload too large: {length}")
    body = struct.pack("<H", length) + bytes(payload)
    return HEADER + body + mooer_crc16(body)


def truncate_utf8_bytes(text: str, max_bytes: int) -> bytes:
    """Encode `text` as UTF-8 and truncate cleanly on character boundaries to <= `max_bytes`."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return encoded
    return encoded[:max_bytes].decode("utf-8", errors="ignore").encode("utf-8")


def _pad_utf8_bytes(text: str, length: int) -> bytes:
    raw = truncate_utf8_bytes(text.strip(), length)
    return raw + bytes(length - len(raw))


def _decode_padded_text(raw: bytes) -> str:
    """Decode MOOER padded string: UTF-8 (fallback latin-1), 0x00 -> space, remove 0xFF, trim."""
    filtered = bytes(b for b in raw if b != 0xFF)
    text = filtered.decode("utf-8", errors="replace").replace("\x00", " ")
    return text.strip()


class FrameDecoder:
    """Incremental parser for AA 55 framed byte streams (mirrors IAMPBle.splitCacheData)."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.crc_errors = 0

    def clear(self) -> None:
        self._buf.clear()

    def feed(self, chunk: bytes | bytearray) -> list[bytes]:
        """Feed incoming BLE/USB bytes and return a list of verified payloads (starting with CMD)."""
        if len(self._buf) + len(chunk) > MAX_RX_BUFFER:
            self._buf.clear()
        self._buf.extend(chunk)

        payloads: list[bytes] = []
        while True:
            hdr_idx = self._buf.find(HEADER)
            if hdr_idx == -1:
                # Keep trailing 0xAA in case 0x55 arrives in the next chunk
                if self._buf and self._buf[-1] == 0xAA:
                    del self._buf[:-1]
                else:
                    self._buf.clear()
                break

            if hdr_idx > 0:
                del self._buf[:hdr_idx]

            if len(self._buf) < 6:
                break

            payload_len = struct.unpack_from("<H", self._buf, 2)[0]
            total_len = payload_len + 6

            if total_len > MAX_RX_BUFFER:
                # Bogus header match inside noise; advance past 0xAA and resync
                del self._buf[:1]
                continue

            if len(self._buf) < total_len:
                break

            body = bytes(self._buf[2 : total_len - 2])
            rx_crc = bytes(self._buf[total_len - 2 : total_len])
            if mooer_crc16(body) == rx_crc:
                payloads.append(bytes(self._buf[4 : total_len - 2]))
                del self._buf[:total_len]
            else:
                self.crc_errors += 1
                del self._buf[:1]

        return payloads


# ---------------------------------------------------------------------------
# Command builders (return payload starting with CMD byte)
# ---------------------------------------------------------------------------

def cmd_get_device_info(english: bool = True) -> bytes:
    """CMD 0x01: Handshake. lang=1 (English), lang=0 (Simplified Chinese)."""
    return bytes([Cmd.GET_DEVICE_INFO, 1 if english else 0])


def cmd_get_global_params() -> bytes:
    return bytes([Cmd.GET_GLOBAL_PARAMS])


def cmd_set_global_params(raw_global_91b: bytes | bytearray) -> bytes:
    return bytes([Cmd.SET_GLOBAL_PARAMS]) + bytes(raw_global_91b)


def cmd_get_preset_params(preset_id: int) -> bytes:
    if not (1 <= preset_id <= 80):
        raise ValueError(f"preset_id must be 1..80, got {preset_id}")
    return bytes([Cmd.GET_PRESET_PARAMS, preset_id])


def cmd_get_fx_params(pos_1based: int) -> bytes:
    return bytes([Cmd.GET_FX_PARAMS, pos_1based])


def cmd_set_fx_params(
    pos_1based: int,
    fx_type: int,
    enabled: bool,
    mode: int,
    knob_values: list[int],
) -> bytes:
    """Build CMD 0x25 payload for real-time FX switch / knob update."""
    all_params = [1 if enabled else 0, mode, *knob_values]
    byte_len = len(all_params) * 2
    out = bytearray([Cmd.SET_FX_PARAMS, pos_1based, fx_type, byte_len])
    for v in all_params:
        out.extend(struct.pack("<H", v & 0xFFFF))
    return bytes(out)


def cmd_get_preset_names(start_1based: int = 1, end_1based: int = 40) -> bytes:
    """CMD 0x29: Request preset names for inclusive range [start_1based, end_1based]."""
    return bytes([Cmd.GET_PRESET_NAMES, start_1based, end_1based])


def cmd_get_fx_type_state() -> bytes:
    return bytes([Cmd.GET_FX_TYPE_STATE])


def cmd_get_common_file_list(file_type: int, start_1based: int = 1, end_1based: int = 15) -> bytes:
    """CMD 0x65: file_type 1=GIR, 2=GNR, 3=Drum. Inclusive range [start_1based, end_1based] (verified on F15i V1.2.0)."""
    return bytes([Cmd.GET_COMMON_FILE_LIST, file_type]) + struct.pack("<HH", start_1based, end_1based)


def cmd_get_battery_info() -> bytes:
    return bytes([Cmd.GET_BATTERY_INFO])


def cmd_ack_drum() -> bytes:
    return bytes([Cmd.DRUM_STATE_ACK, 0x01])


def cmd_fx_add(seq: int, pos_1based: int, fx_type: int, mode: int) -> bytes:
    """CMD 0x2D action=1: Add FX block at 1-based position (seq 0..49)."""
    return bytes([Cmd.SEND_FX_ACTION, seq % 50, 1, pos_1based, fx_type, mode & 0xFF])


def cmd_fx_replace(seq: int, pos_1based: int, fx_type: int, mode: int) -> bytes:
    """CMD 0x2D action=2: Replace FX block at 1-based position (seq 100..149)."""
    return bytes([Cmd.SEND_FX_ACTION, 100 + (seq % 50), 2, pos_1based, fx_type, mode & 0xFF])


def cmd_fx_delete(seq: int, pos_1based: int) -> bytes:
    """CMD 0x2D action=3: Delete FX block at 1-based position (seq 50..99)."""
    return bytes([Cmd.SEND_FX_ACTION, 50 + (seq % 50), 3, pos_1based])


def cmd_fx_move(seq: int, from_1based: int, to_1based: int) -> bytes:
    """CMD 0x2D action=4: Move FX block from `from_1based` to `to_1based` (seq 150..199)."""
    return bytes([Cmd.SEND_FX_ACTION, 150 + (seq % 50), 4, from_1based, to_1based])


def cmd_save_preset(slot_1based: int, name: str) -> bytes:
    """CMD 0x2F: Save active preset into `slot_1based` (1..80) with 20-byte UTF-8 name."""
    if not (1 <= slot_1based <= 80):
        raise ValueError(f"slot_1based must be 1..80, got {slot_1based}")
    return bytes([Cmd.SAVE_PRESET, slot_1based]) + _pad_utf8_bytes(name, 20)


def cmd_get_factory_eq() -> bytes:
    """CMD 0x17: Request factory Global EQ defaults."""
    return bytes([Cmd.GET_FACTORY_EQ])


class ToolPage(IntEnum):
    EXIT = 0
    DRUM = 1
    TUNER = 2
    LOOPER = 3


def cmd_enter_page(page_id: int) -> bytes:
    """CMD 0x41: Switch device tool page (0=Exit/Main, 1=Drum, 2=Tuner, 3=Looper/Tools). Verified on F15i V1.2.0."""
    return bytes([Cmd.ENTER_TOOL_PAGE, page_id & 0xFF])


def cmd_ack_enter_page() -> bytes:
    """CMD 0x44: ACK for incoming CMD 0x43 page-change notification from hardware."""
    return bytes([Cmd.ENTER_PAGE_ACK, 0x00])


METRONOME_LABELS: tuple[str, ...] = (
    "METRONOME 1/4",
    "METRONOME 2/4",
    "METRONOME 3/4",
    "METRONOME 4/4",
    "METRONOME 5/4",
    "METRONOME 6/4",
    "METRONOME 7/4",
    "METRONOME 6/8",
    "METRONOME 7/8",
    "METRONOME 9/8",
)


def cmd_switch_drum(state: int, extra: int = 0) -> bytes:
    """CMD 0x47: Start/stop drum machine (1=play, 0=stop) — 4-byte wire format [0x47, state, u16LE(extra)]."""
    return bytes([Cmd.SWITCH_DRUM_STATE, state & 0xFF]) + struct.pack("<H", extra & 0xFFFF)


def cmd_send_looper_action(action: int) -> bytes:
    """CMD 0x4D: Control looper (record/play/overdub/stop/clear/undo)."""
    return bytes([Cmd.SEND_LOOPER_ACTION, action & 0xFF])


def cmd_get_looper_file_list(start_1based: int = 1, count: int = 10) -> bytes:
    """CMD 0x53: Request looper track list."""
    return bytes([Cmd.GET_LOOPER_FILE_LIST, start_1based & 0xFF, count & 0xFF])


def cmd_receive_preset_data(frame_idx: int) -> bytes:
    """CMD 0xAB: Request preset binary frame (`0` = query total frame count, `1..N` = frame data)."""
    return bytes([Cmd.RECEIVE_PRESET_DATA]) + struct.pack("<H", frame_idx & 0xFFFF)


def cmd_send_preset_data(frame_idx: int, chunk: bytes | bytearray) -> bytes:
    """CMD 0xAD: Upload preset binary frame `1..N` with uint16 LE length prefix."""
    data = bytes(chunk)
    return bytes([Cmd.SEND_PRESET_DATA]) + struct.pack("<HH", frame_idx & 0xFFFF, len(data)) + data


MNRS_CHUNK_SIZE = 400


def cmd_transfer_file(
    file_type: int,
    file_idx: int,
    total_frames: int,
    cur_frame: int,
    data: bytes | bytearray,
) -> bytes:
    """CMD 0x61: Upload MNRS GNR/GIR file chunk (cur_frame=0 is filename, 1..total_frames-1 are <=400B chunks)."""
    raw = bytes(data)
    if not (1 <= total_frames <= 255):
        raise ValueError(f"total_frames must be 1..255, got {total_frames}")
    if not (0 <= cur_frame < total_frames):
        raise ValueError(f"cur_frame {cur_frame} out of range for total_frames={total_frames}")
    return (
        bytes([Cmd.TRANSFER_FILE, file_type & 0xFF])
        + struct.pack("<HBBH", file_idx & 0xFFFF, total_frames & 0xFF, cur_frame & 0xFF, len(raw))
        + raw
    )


def cmd_receive_file(file_type: int, file_idx: int, frame_idx: int) -> bytes:
    """CMD 0x63: Request frame `frame_idx` (0=filename, 1..N-1=data) of GNR/GIR file."""
    return bytes([Cmd.RECEIVE_FILE, file_type & 0xFF]) + struct.pack("<HB", file_idx & 0xFFFF, frame_idx & 0xFF)


def cmd_delete_gnr_gir(file_type: int, file_idx: int) -> bytes:
    """CMD 0x70: Delete custom GIR (1) or GNR (2) file at `file_idx` (1-based)."""
    return bytes([Cmd.DELETE_GNR_GIR, file_type & 0xFF]) + struct.pack("<H", file_idx & 0xFFFF)


# ---------------------------------------------------------------------------
# Parsed domain structures & parsers (all receive `data` WITHOUT CMD byte)
# ---------------------------------------------------------------------------

@dataclass
class BootInfo:
    mode_byte: int
    is_application: bool
    firmware_type: int
    firmware_version: str
    extra_count: int
    preset_count: int = 0
    gir_count: int = 0
    gnr_count: int = 0
    drum_count: int = 0
    looper_count: int = 0
    raw: bytes = b""


def parse_boot_info(data: bytes) -> BootInfo:
    if len(data) < 10:
        raise ValueError(f"BootInfo payload too short: {len(data)}B")
    mode_byte = data[0]
    is_app = mode_byte == 0x41  # 'A' = Application, else BootLoader
    fw_type = data[1]
    fw_ver = _decode_padded_text(data[2:9])
    extra = data[9]
    return BootInfo(
        mode_byte=mode_byte,
        is_application=is_app,
        firmware_type=fw_type,
        firmware_version=fw_ver,
        extra_count=extra,
        preset_count=data[10] if extra > 0 and len(data) > 10 else 0,
        gir_count=data[11] if extra > 1 and len(data) > 11 else 0,
        gnr_count=data[12] if extra > 2 and len(data) > 12 else 0,
        drum_count=data[13] if extra > 3 and len(data) > 13 else 0,
        looper_count=data[14] if extra > 4 and len(data) > 14 else 0,
        raw=bytes(data),
    )


@dataclass
class BatteryInfo:
    level: int
    charging: int


def parse_battery(data: bytes) -> BatteryInfo:
    if len(data) < 2:
        raise ValueError(f"Battery payload too short: {len(data)}B")
    return BatteryInfo(level=data[0], charging=data[1])


@dataclass
class FxSlot:
    position: int  # 1-based
    fx_type: int
    byte_len: int
    raw_params: list[int] = field(default_factory=list)
    custom_name_1: str = ""
    custom_name_2: str = ""

    @property
    def category_name(self) -> str:
        return FX_CATEGORIES.get(self.fx_type, f"TYPE_{self.fx_type}")

    @property
    def enabled(self) -> bool:
        return bool(self.raw_params[0]) if len(self.raw_params) >= 1 else False

    @property
    def mode(self) -> int:
        return self.raw_params[1] if len(self.raw_params) >= 2 else 0

    @property
    def knob_values(self) -> list[int]:
        return self.raw_params[2:] if len(self.raw_params) >= 2 else []


@dataclass
class PresetData:
    preset_id: int
    name: str
    slots: list[FxSlot]
    raw: bytes = b""


def _unpack_u16_le_list(raw: bytes) -> list[int]:
    count = len(raw) // 2
    return list(struct.unpack_from(f"<{count}H", raw, 0)) if count > 0 else []


def parse_current_fx_params(data: bytes) -> FxSlot:
    """Parse CMD 0x24 / 0x27 payload (without CMD byte)."""
    if len(data) < 3:
        raise ValueError(f"FX params payload too short: {len(data)}B")
    pos, fx_type, byte_len = data[0], data[1], data[2]
    if byte_len == 0 or len(data) < 3 + byte_len:
        raise ValueError(f"Invalid FX byte_len={byte_len} for payload len={len(data)}")
    params = _unpack_u16_le_list(data[3 : 3 + byte_len])
    return FxSlot(position=pos, fx_type=fx_type, byte_len=byte_len, raw_params=params)


def parse_preset_data(data: bytes) -> PresetData:
    """Parse CMD 0x22 payload (without CMD byte), mirroring F15PresetParams.parsePresetData + splitFxParams."""
    if len(data) < 21:
        raise ValueError(f"Preset payload too short: {len(data)}B")
    preset_id = data[0]
    name = _decode_padded_text(data[1:21])

    idx = 21
    slots: list[FxSlot] = []
    last_seq = 0
    while last_seq < 20 and len(data) - idx >= 3:
        seq = data[idx]
        fx_type = data[idx + 1]
        byte_len = data[idx + 2]
        if seq <= last_seq or seq > 20 or len(data) - (idx + 3) < byte_len:
            break
        raw_params = _unpack_u16_le_list(data[idx + 3 : idx + 3 + byte_len])
        slots.append(FxSlot(position=seq, fx_type=fx_type, byte_len=byte_len, raw_params=raw_params))
        idx += 3 + byte_len
        last_seq = seq

    # Optional trailing custom name table 1 (51B records: 1B pos + 50B ASCII)
    if idx < len(data):
        c1 = data[idx]
        idx += 1
        for _ in range(c1):
            if idx + 51 > len(data):
                break
            pos = data[idx]
            cname = _decode_padded_text(data[idx + 1 : idx + 51])
            if 1 <= pos <= len(slots):
                slots[pos - 1].custom_name_1 = cname
            idx += 51

    # Optional trailing custom name table 2 (51B records: 1B pos + 50B ASCII)
    if idx < len(data):
        c2 = data[idx]
        idx += 1
        for _ in range(c2):
            if idx + 51 > len(data):
                break
            pos = data[idx]
            cname = _decode_padded_text(data[idx + 1 : idx + 51])
            if 1 <= pos <= len(slots):
                slots[pos - 1].custom_name_2 = cname
            idx += 51

    return PresetData(preset_id=preset_id, name=name, slots=slots, raw=bytes(data))


def parse_preset_names(data: bytes) -> dict[int, str]:
    """Parse CMD 0x2A payload (start_1based, end_1based inclusive, then 20B UTF-8 per preset)."""
    result: dict[int, str] = {}
    if len(data) < 2:
        return result
    start_id = data[0]
    end_id = data[1]
    if start_id == 0 or end_id < start_id:
        return result
    count = end_id - start_id + 1
    idx = 2
    for i in range(count):
        if idx + 20 > len(data):
            break
        result[start_id + i] = _decode_padded_text(data[idx : idx + 20])
        idx += 20
    return result


@dataclass
class CommonFileEntry:
    """One slot entry from CMD 0x66 (GIR=1, GNR=2, Drum=3). Verified 59-byte record stride on F15i V1.2.0."""

    file_type: int
    slot_id: int
    exists: bool
    flag: int
    name: str
    file_size: int = 0


def parse_common_file_list(data: bytes) -> list[CommonFileEntry]:
    """Parse CMD 0x66 payload (without CMD byte): sequence of 59-byte records.

    Record layout (59B): [type(1B), slot_id(u16le), exists(1B), flag(1B), name(50B), file_size(u32le)].
    """
    record_size = 59
    entries: list[CommonFileEntry] = []
    for off in range(0, len(data) - record_size + 1, record_size):
        ftype = data[off]
        slot_id = struct.unpack_from("<H", data, off + 1)[0]
        exists = bool(data[off + 3])
        flag = data[off + 4]
        name = _decode_padded_text(data[off + 5 : off + 55])
        file_size = struct.unpack_from("<I", data, off + 55)[0]
        entries.append(
            CommonFileEntry(
                file_type=ftype,
                slot_id=slot_id,
                exists=exists,
                flag=flag,
                name=name,
                file_size=file_size,
            )
        )
    return entries


@dataclass
class GlobalParams:
    """Read-Modify-Write wrapper around the 91-byte GlobalParams packet (CMD 0x12 / 0x13 / 0x15)."""

    raw: bytearray

    @property
    def current_preset_id(self) -> int:
        return self.raw[0] if len(self.raw) > 0 else 0

    @current_preset_id.setter
    def current_preset_id(self, value: int) -> None:
        self.raw[0] = max(1, min(80, value))

    @property
    def global_eq(self) -> list[int]:
        return list(self.raw[2:6]) if len(self.raw) >= 6 else []

    @global_eq.setter
    def global_eq(self, values: list[int]) -> None:
        if len(self.raw) >= 6 and len(values) == 4:
            for i, v in enumerate(values):
                self.raw[2 + i] = max(0, min(100, int(v)))

    @property
    def bluetooth_name(self) -> str:
        return _decode_padded_text(bytes(self.raw[8:28])) if len(self.raw) >= 28 else ""

    @bluetooth_name.setter
    def bluetooth_name(self, value: str) -> None:
        if len(self.raw) >= 28:
            self.raw[8:28] = _pad_utf8_bytes(value, 20)

    @property
    def bluetooth_switch(self) -> int:
        return self.raw[28] if len(self.raw) > 28 else 0

    @bluetooth_switch.setter
    def bluetooth_switch(self, value: int) -> None:
        if len(self.raw) > 28:
            self.raw[28] = 1 if value else 0

    @property
    def bluetooth_vol(self) -> int:
        return self.raw[29] if len(self.raw) > 29 else 0

    @bluetooth_vol.setter
    def bluetooth_vol(self, value: int) -> None:
        if len(self.raw) > 29:
            self.raw[29] = max(0, min(100, int(value)))

    @property
    def usb_switch(self) -> int:
        return self.raw[30] if len(self.raw) > 30 else 0

    @usb_switch.setter
    def usb_switch(self, value: int) -> None:
        if len(self.raw) > 30:
            self.raw[30] = 1 if value else 0

    @property
    def usb_vol(self) -> int:
        return self.raw[31] if len(self.raw) > 31 else 0

    @usb_vol.setter
    def usb_vol(self, value: int) -> None:
        if len(self.raw) > 31:
            self.raw[31] = max(0, min(100, int(value)))

    @property
    def instrument_switch(self) -> int:
        return self.raw[32] if len(self.raw) > 32 else 0

    @instrument_switch.setter
    def instrument_switch(self, value: int) -> None:
        if len(self.raw) > 32:
            self.raw[32] = 1 if value else 0

    @property
    def instrument_vol(self) -> int:
        return self.raw[33] if len(self.raw) > 33 else 0

    @instrument_vol.setter
    def instrument_vol(self, value: int) -> None:
        if len(self.raw) > 33:
            self.raw[33] = max(0, min(100, int(value)))

    @property
    def drum_vol(self) -> int:
        """Drum machine volume at byte[39] (0..100). Verified against F15GlobalParams +0x13f."""
        return self.raw[39] if len(self.raw) > 39 else 0

    @drum_vol.setter
    def drum_vol(self, value: int) -> None:
        if len(self.raw) > 39:
            self.raw[39] = max(0, min(100, int(value)))

    @property
    def drum_bpm(self) -> int:
        return struct.unpack_from("<H", self.raw, 40)[0] if len(self.raw) >= 42 else 0

    @drum_bpm.setter
    def drum_bpm(self, value: int) -> None:
        if len(self.raw) >= 42:
            clamped = max(40, min(260, int(value)))
            struct.pack_into("<H", self.raw, 40, clamped)

    @property
    def drum_pattern(self) -> int:
        """1-based drum/metronome pattern index at byte[42] (1..56=grooves, 57..60=METRONOME01..04, 61..70=1/4..9/8)."""
        return self.raw[42] if len(self.raw) > 42 else 1

    @drum_pattern.setter
    def drum_pattern(self, value: int) -> None:
        if len(self.raw) > 42:
            self.raw[42] = max(1, min(70, int(value)))

    @property
    def tuner_ref_hz(self) -> int:
        """Tuner reference pitch A4 in Hz (430..445 Hz, stored as offset 0..15 at byte[43])."""
        return 430 + (self.raw[43] if len(self.raw) > 43 else 10)

    @tuner_ref_hz.setter
    def tuner_ref_hz(self, hz: int) -> None:
        if len(self.raw) > 43:
            self.raw[43] = max(0, min(15, int(hz) - 430))

    @property
    def tuner_mode(self) -> int:
        """Tuner output mode at byte[44]: 1=Bypass, 2=Mute."""
        return self.raw[44] if len(self.raw) > 44 else 1

    @tuner_mode.setter
    def tuner_mode(self, mode: int) -> None:
        if len(self.raw) > 44:
            self.raw[44] = 2 if int(mode) == 2 else 1

    @property
    def drum_sync(self) -> int:
        return self.raw[45] if len(self.raw) > 45 else 0

    @drum_sync.setter
    def drum_sync(self, value: int) -> None:
        if len(self.raw) > 45:
            self.raw[45] = 1 if value else 0

    @property
    def looper_vol(self) -> int:
        return self.raw[46] if len(self.raw) > 46 else 0

    @looper_vol.setter
    def looper_vol(self, value: int) -> None:
        if len(self.raw) > 46:
            self.raw[46] = max(0, min(100, int(value)))

    @property
    def master_switch(self) -> int:
        return self.raw[50] if len(self.raw) > 50 else 0

    @master_switch.setter
    def master_switch(self, value: int) -> None:
        if len(self.raw) > 50:
            self.raw[50] = 1 if value else 0

    @property
    def master_vol(self) -> int:
        return self.raw[51] if len(self.raw) > 51 else 0

    @master_vol.setter
    def master_vol(self, value: int) -> None:
        if len(self.raw) > 51:
            self.raw[51] = max(0, min(100, int(value)))

    @property
    def language(self) -> int:
        return self.raw[80] if len(self.raw) > 80 else 1

    @language.setter
    def language(self, value: int) -> None:
        if len(self.raw) > 80:
            self.raw[80] = 1 if value else 0


def parse_global_params(data: bytes) -> GlobalParams:
    return GlobalParams(raw=bytearray(data))


def parse_factory_eq(data: bytes) -> list[int]:
    """Parse CMD 0x18 factory EQ (338B DSP biquad table on V1.2.0 -> neutral user Global EQ [0, 0, 0, 0])."""
    if len(data) == 4:
        return [max(0, min(100, b)) for b in data]
    return [0, 0, 0, 0]


# ---------------------------------------------------------------------------
# Phase 3 parsers: Preset transfer (0xAC/0xAE), MNRS transfer (0x62/0x64/0x71),
# Tuner (0x45), Drum (0x49), Looper (0x4E/0x4F/0x51/0x54), USB transfer (0x9B)
# ---------------------------------------------------------------------------

@dataclass
class PresetTransferChunk:
    """Parsed CMD 0xAC response: either total frame count (data is None) or one frame chunk."""

    frame_idx: int
    total_frames: int | None = None
    data: bytes | None = None


def parse_preset_data_chunk(data: bytes, requested_idx: int) -> PresetTransferChunk:
    """Parse CMD 0xAC payload (without CMD byte)."""
    if requested_idx == 0:
        if len(data) < 2:
            raise ValueError(f"Preset total_frames payload too short: {len(data)}B")
        total = struct.unpack_from("<H", data, 0)[0]
        return PresetTransferChunk(frame_idx=0, total_frames=total, data=None)
    if len(data) < 4:
        raise ValueError(f"Preset frame payload too short: {len(data)}B")
    rx_idx, data_len = struct.unpack_from("<HH", data, 0)
    if len(data) < 4 + data_len:
        raise ValueError(f"Preset frame {rx_idx} truncated: expected {data_len}B, got {len(data) - 4}B")
    return PresetTransferChunk(frame_idx=rx_idx, data=bytes(data[4 : 4 + data_len]))


def parse_send_preset_ack(data: bytes) -> int:
    """Parse CMD 0xAE payload (without CMD byte) -> acknowledged 1-based frame index."""
    if len(data) < 2:
        raise ValueError(f"Preset ACK payload too short: {len(data)}B")
    return struct.unpack_from("<H", data, 0)[0]


@dataclass
class TransferFileAck:
    file_type: int | None = None
    file_idx: int | None = None
    cur_frame: int | None = None
    ok: bool = True
    raw: bytes = b""


def parse_transfer_file_ack(data: bytes) -> TransferFileAck:
    """Parse CMD 0x62 ACK payload (tolerant of short/extended firmware ACK formats)."""
    if len(data) >= 5:
        ftype = data[0]
        fidx = struct.unpack_from("<H", data, 1)[0]
        cur = data[3]
        status = data[4]
        return TransferFileAck(file_type=ftype, file_idx=fidx, cur_frame=cur, ok=(status != 0), raw=bytes(data))
    if len(data) >= 4:
        ftype = data[0]
        fidx = struct.unpack_from("<H", data, 1)[0]
        cur = data[3]
        return TransferFileAck(file_type=ftype, file_idx=fidx, cur_frame=cur, ok=True, raw=bytes(data))
    if len(data) >= 1:
        return TransferFileAck(ok=(data[0] != 0), raw=bytes(data))
    return TransferFileAck(ok=True, raw=bytes(data))


@dataclass
class ReceiveFileChunk:
    file_type: int
    file_idx: int
    exists: bool
    total_frames: int
    cur_frame: int
    data: bytes


def parse_receive_file_data(data: bytes) -> ReceiveFileChunk:
    """Parse CMD 0x64 payload (without CMD byte), verified on live MOOER F15i FW V1.2.0.

    Wire layout (8B header + data):
      [0]    file_type (u8: 1=GIR, 2=GNR)
      [1..2] file_idx  (u16 LE; on V1.2.0 data frames hi-byte may be 0x01, lo-byte is slot_id)
      [3]    exists    (u8: 1=present, 0=empty)
      [4]    total_frames (u8)
      [5]    cur_frame    (u8: 0=filename, 1..total_frames-1=data chunks)
      [6..7] data_len     (u16 LE)
      [8..]  data         (data_len bytes)
    """
    if len(data) < 8:
        raise ValueError(f"CMD 0x64 payload too short: {len(data)}B")
    ftype = data[0]
    fidx = struct.unpack_from("<H", data, 1)[0]
    exists = bool(data[3])
    total_frames = data[4]
    cur_frame = data[5]
    data_len = struct.unpack_from("<H", data, 6)[0]
    if len(data) < 8 + data_len:
        raise ValueError(f"CMD 0x64 truncated: expected {data_len}B, got {len(data) - 8}B")
    return ReceiveFileChunk(
        file_type=ftype,
        file_idx=fidx,
        exists=exists,
        total_frames=total_frames,
        cur_frame=cur_frame,
        data=bytes(data[8 : 8 + data_len]),
    )


def parse_delete_gnr_gir_result(data: bytes) -> bool:
    """Parse CMD 0x71 delete result."""
    if not data:
        return True
    # Firmware returns [status] or [type, idx_lo, idx_hi, status]
    return data[-1] != 0


NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


@dataclass
class TunerReading:
    """Parsed CMD 0x45 tuner pitch event."""

    note_index: int
    note_name: str
    cents: int  # -50 .. +50 (0 = in tune)
    active: bool = True
    raw: bytes = b""


def parse_tuner_params(data: bytes) -> TunerReading:
    """Parse CMD 0x45 payload (without CMD byte).

    Protocol spec (BLUETOOTH_PROTOCOL.md §5): 2 elements (note + cents offset).
    Handles unsigned 0..100 centered at 50 (MOOER standard), signed int8 (-50..+50),
    and 4-byte `[note_u16, cents_i16]` payloads safely.
    """
    if len(data) < 2:
        return TunerReading(note_index=-1, note_name="--", cents=0, active=False, raw=bytes(data))
    if len(data) >= 4:
        note_raw = struct.unpack_from("<H", data, 0)[0]
        cents_raw = struct.unpack_from("<h", data, 2)[0]
    else:
        note_raw = data[0]
        b1 = data[1]
        if b1 > 127:
            cents_raw = b1 - 256
        elif 0 <= b1 <= 100:
            # MOOER 0..100 scale centered at 50 (50 = 0 cents)
            cents_raw = b1 - 50
        else:
            cents_raw = 0

    if note_raw == 0xFF or note_raw == 0xFFFF:
        return TunerReading(note_index=-1, note_name="--", cents=0, active=False, raw=bytes(data))
    note_name = NOTE_NAMES[note_raw % 12]
    cents = max(-50, min(50, int(cents_raw)))
    return TunerReading(note_index=int(note_raw), note_name=note_name, cents=cents, active=True, raw=bytes(data))


@dataclass
class DrumState:
    playing: bool
    raw: bytes = b""


def parse_drum_state(data: bytes) -> DrumState:
    """Parse CMD 0x49 drum state push."""
    playing = bool(data[0]) if data else False
    return DrumState(playing=playing, raw=bytes(data))


@dataclass
class LooperState:
    state: int
    track_idx: int | None = None
    raw: bytes = b""

    @property
    def state_label(self) -> str:
        labels = {
            0: "Stopped",
            1: "Recording",
            2: "Playing",
            3: "Overdubbing",
            4: "Paused",
            5: "Empty",
        }
        return labels.get(self.state, f"State #{self.state}")


def parse_looper_state(data: bytes) -> LooperState:
    """Parse CMD 0x4E / 0x4F looper state push."""
    state = data[0] if len(data) >= 1 else 0
    track = data[1] if len(data) >= 2 else None
    return LooperState(state=state, track_idx=track, raw=bytes(data))


@dataclass
class LooperProgress:
    total_ms: int
    current_ms: int
    loading: bool = False


def parse_looper_progress(data: bytes) -> LooperProgress:
    """Parse CMD 0x51 looper progress push: [u32LE totalMs, u32LE curMs, loadingFlag]."""
    if len(data) < 9:
        raise ValueError(f"Looper progress payload too short: {len(data)}B")
    total_ms, cur_ms = struct.unpack_from("<II", data, 0)
    loading = bool(data[8])
    return LooperProgress(total_ms=total_ms, current_ms=cur_ms, loading=loading)


@dataclass
class LooperTrackInfo:
    slot_id: int
    exists: bool
    duration_ms: int = 0
    name: str = ""


def parse_looper_file_list(data: bytes) -> list[LooperTrackInfo]:
    """Parse CMD 0x54 looper file list (verified on live MOOER F15i FW V1.2.0).

    Verified wire layout: [start_1based(1B), end_1based(1B)] followed by (end - start + 1)
    records of 26 bytes each: [meta(6B: exists/flags/duration), name(20B padded ASCII)].
    Empty slots carry name "no record".
    """
    if len(data) >= 28:
        start_id, end_id = data[0], data[1]
        if start_id >= 1 and end_id >= start_id:
            count = end_id - start_id + 1
            if len(data) >= 2 + count * 26:
                tracks: list[LooperTrackInfo] = []
                for i in range(count):
                    off = 2 + i * 26
                    meta = data[off : off + 6]
                    name = _decode_padded_text(data[off + 6 : off + 26])
                    dur_ms = struct.unpack_from("<I", meta, 2)[0]
                    is_empty_name = (not name) or (name.lower() == "no record")
                    exists = (not is_empty_name) or any(b != 0 for b in meta)
                    tracks.append(
                        LooperTrackInfo(
                            slot_id=start_id + i,
                            exists=exists,
                            duration_ms=dur_ms,
                            name=name or f"Loop #{start_id + i}",
                        )
                    )
                return tracks

    if len(data) >= 59 and len(data) % 59 == 0:
        entries = parse_common_file_list(data)
        return [
            LooperTrackInfo(
                slot_id=e.slot_id,
                exists=e.exists,
                duration_ms=e.file_size,
                name=e.name or f"Loop #{e.slot_id}",
            )
            for e in entries
        ]
    return []


class UsbTransferMode(IntEnum):
    ENTER_LOCK = 0
    EXIT_NO_CHANGE = 1
    EXIT_RESYNC = 2


def parse_usb_transfer_state(data: bytes) -> UsbTransferMode:
    """Parse CMD 0x9B USB/PC transfer state notification."""
    code = data[0] if data else 1
    try:
        return UsbTransferMode(code)
    except ValueError:
        return UsbTransferMode.EXIT_NO_CHANGE
