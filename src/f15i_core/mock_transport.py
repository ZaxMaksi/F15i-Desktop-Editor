"""Full in-memory MOOER F15i protocol emulator for offline development, Demo Mode, and automated tests."""

from __future__ import annotations

import asyncio
import struct
from typing import Callable

from .catalog import resolve_fx_model
from .protocol import (
    MNRS_CHUNK_SIZE,
    Cmd,
    FrameDecoder,
    FxSlot,
    PresetData,
    build_frame,
    cmd_ack_drum,
    parse_preset_data,
    truncate_utf8_bytes,
)


def _pad(text: str, length: int) -> bytes:
    raw = truncate_utf8_bytes(text, length)
    return raw + bytes(length - len(raw))


def _serialize_preset_payload(preset: PresetData) -> bytes:
    """Serialize PresetData into a wire CMD 0x22 payload (without CMD byte)."""
    out = bytearray([preset.preset_id])
    out.extend(_pad(preset.name, 20))

    active = [s for s in preset.slots if s.fx_type != 0]
    active.sort(key=lambda s: s.position)

    # Emit 20 slots (occupied first, then empty up to 20)
    by_pos = {idx: slot for idx, slot in enumerate(active, start=1)}
    c1_entries: list[tuple[int, str]] = []
    c2_entries: list[tuple[int, str]] = []

    for pos in range(1, 21):
        slot = by_pos.get(pos)
        if slot is None:
            out.extend(bytes([pos, 0, 0]))
        else:
            byte_len = len(slot.raw_params) * 2
            out.extend(bytes([pos, slot.fx_type, byte_len]))
            for v in slot.raw_params:
                out.extend(struct.pack("<H", v & 0xFFFF))
            if slot.custom_name_1:
                c1_entries.append((pos, slot.custom_name_1))
            if slot.custom_name_2:
                c2_entries.append((pos, slot.custom_name_2))

    out.append(len(c1_entries))
    for pos, cname in c1_entries:
        out.append(pos)
        out.extend(_pad(cname, 50))

    out.append(len(c2_entries))
    for pos, cname in c2_entries:
        out.append(pos)
        out.extend(_pad(cname, 50))

    return bytes(out)


class MockF15Transport:
    """In-memory MOOER F15i emulator speaking real AA 55 + CRC-16 frames over async API."""

    transport_name = "MOCK-F15i"

    def __init__(
        self,
        auto_ack_drum: bool = True,
        on_frame: Callable[[int, bytes], None] | None = None,
    ) -> None:
        self._auto_ack_drum = auto_ack_drum
        self._on_frame = on_frame
        self._rx_decoder = FrameDecoder()
        self._tx_decoder = FrameDecoder()
        self._pending: dict[int, list[asyncio.Future[bytes]]] = {}
        self._connected = False
        self._loop: asyncio.AbstractEventLoop | None = None

        # Simulated device state
        self.firmware_version = "V1.2.0"
        self.battery_level = 84
        self.battery_charging = 1
        self.drum_playing = False
        self.drum_ack_count = 0
        self.looper_state = 0
        self.looper_track = 1
        self.tuner_active = False

        # GlobalParams 91 bytes
        gp = bytearray(91)
        gp[0] = 1  # active preset #1
        gp[2:6] = bytes([25, 25, 25, 25])
        gp[8:28] = _pad("F15i-Studio", 20)
        gp[28] = 0
        gp[29] = 75
        gp[30] = 0
        gp[31] = 80
        gp[32] = 0
        gp[33] = 85
        gp[39] = 64  # Drum volume (0..100)
        struct.pack_into("<H", gp, 40, 120)  # BPM=120
        gp[42] = 1   # POP01 (1-based 1..70)
        gp[43] = 10  # Tuner Ref 440 Hz
        gp[44] = 1   # Tuner Bypass
        gp[45] = 0   # Drum sync off
        gp[46] = 60  # Looper volume
        gp[50] = 0
        gp[51] = 70
        gp[80] = 1  # English
        self.global_raw = gp

        # Custom MNRS files: {file_type: {slot_id: (name, raw_bytes)}}
        # file_type: 1=GIR, 2=GNR, 3=Drum
        self.files: dict[int, dict[int, tuple[str, bytes]]] = {
            1: {1: ("V30_4x12_SM57.gir", b"GIR_DEMO_DATA_" * 120)},
            2: {1: ("JCM800 MEGADETH.gnr", b"GNR_DEMO_DATA_" * 180)},
            3: {},
        }
        drum_styles = ["Rock", "Pop", "Funk", "Blues", "Metal", "Jazz", "Metronome"]
        for i in range(1, 71):
            style = drum_styles[(i - 1) // 10]
            num = ((i - 1) % 10) + 1
            self.files[3][i] = (f"{style} {num:02d}", b"")

        # Looper tracks (10 slots)
        self.looper_tracks: dict[int, tuple[bool, int, str]] = {
            i: (i == 1, 8000 if i == 1 else 0, f"Loop #{i}") for i in range(1, 11)
        }

        # 80 presets
        self.presets: dict[int, PresetData] = {}
        self._init_demo_presets()

        # In-progress upload buffers
        self._mnrs_rx_buf: dict[tuple[int, int], tuple[str, dict[int, bytes], int]] = {}
        self._preset_rx_frames: dict[int, bytes] = {}
        self._preset_tx_frames: list[bytes] = []

    def _init_demo_presets(self) -> None:
        p1 = PresetData(
            preset_id=1,
            name="British J800 Clean",
            slots=[
                FxSlot(1, 4, 10, [1, 0, 50, 50, 60]),                       # Red Comp
                FxSlot(2, 1, 10, [0, 3, 45, 55, 65]),                       # 808 (OFF)
                FxSlot(3, 2, 16, [1, 29, 42, 55, 58, 62, 50, 72]),          # J800
                FxSlot(4, 6, 10, [1, 10, 40, 50, 35]),                      # Ana Chorus
                FxSlot(5, 7, 10, [1, 6, 35, 40, 420]),                      # PingPong
                FxSlot(6, 8, 12, [1, 1, 20, 38, 52, 60]),                   # Hall
            ],
        )
        p2 = PresetData(
            preset_id=2,
            name="Classic Metal",
            slots=[
                FxSlot(1, 4, 8, [1, 2, 65, 50]),                            # Noise Killer
                FxSlot(2, 2, 16, [1, 33, 78, 60, 42, 68, 62, 75]),          # Powerbell DS
                FxSlot(3, 9, 16, [1, 0, 36, 34, 28, 36, 38, 60]),           # 5 Bands EQ
                FxSlot(4, 8, 12, [1, 0, 10, 22, 35, 55]),                   # Room
            ],
        )
        self.presets[1] = p1
        self.presets[2] = p2
        for pid in range(3, 81):
            self.presets[pid] = PresetData(
                preset_id=pid,
                name=f"Factory Tone {pid:02d}",
                slots=[
                    FxSlot(1, 2, 16, [1, (pid - 1) % 55, 50, 50, 50, 50, 50, 65]),
                    FxSlot(2, 8, 12, [1, 1, 15, 30, 45, 50]),
                ],
            )

    @property
    def crc_errors(self) -> int:
        return self._rx_decoder.crc_errors

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def connect(self, timeout: float = 5.0) -> None:
        del timeout
        self._loop = asyncio.get_running_loop()
        self._rx_decoder.clear()
        self._tx_decoder.clear()
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False
        for futs in self._pending.values():
            for fut in futs:
                if not fut.done():
                    fut.cancel()
        self._pending.clear()

    def _deliver_frame(self, payload: bytes) -> None:
        """Encode response into a real AA 55 frame, decode it via FrameDecoder, and dispatch."""
        wire = build_frame(payload)
        for decoded in self._rx_decoder.feed(wire):
            if not decoded:
                continue
            cmd = decoded[0]
            body = decoded[1:]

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

    def emit_push(self, cmd: int, body: bytes) -> None:
        """Inject an unsolicited hardware push frame (for tests and interactive demo)."""
        if self._connected:
            self._deliver_frame(bytes([cmd]) + body)

    async def send_payload(self, payload: bytes) -> bytes:
        if not self._connected:
            raise RuntimeError("MockF15Transport is not connected")
        frame = build_frame(payload)
        for decoded in self._tx_decoder.feed(frame):
            if decoded:
                self._handle_tx_payload(decoded[0], decoded[1:])
        return frame

    async def request(
        self,
        payload: bytes,
        expect_cmd: int,
        timeout: float = 3.0,
        retries: int = 3,
    ) -> bytes:
        loop = asyncio.get_running_loop()
        last_err: Exception | None = None
        for _ in range(retries):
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
        raise TimeoutError(f"Mock timeout waiting for CMD 0x{expect_cmd:02X}") from last_err

    # ------------------------------------------------------------------
    # Command handlers
    # ------------------------------------------------------------------

    def _active_preset(self) -> PresetData:
        pid = self.global_raw[0] or 1
        return self.presets[pid]

    def _handle_tx_payload(self, cmd: int, data: bytes) -> None:
        if cmd == Cmd.GET_DEVICE_INFO:
            body = bytes([0x41, 0x01]) + _pad(self.firmware_version, 7) + bytes([5, 80, 10, 10, 70, 10])
            self._deliver_frame(bytes([Cmd.DEVICE_INFO]) + body)

        elif cmd == Cmd.GET_BATTERY_INFO:
            self._deliver_frame(bytes([Cmd.BATTERY_INFO, self.battery_level, self.battery_charging]))

        elif cmd == Cmd.GET_GLOBAL_PARAMS:
            self._deliver_frame(bytes([Cmd.GLOBAL_PARAMS]) + bytes(self.global_raw))

        elif cmd == Cmd.SET_GLOBAL_PARAMS:
            if len(data) == len(self.global_raw):
                self.global_raw[:] = data

        elif cmd == Cmd.GET_FACTORY_EQ:
            self._deliver_frame(bytes([Cmd.FACTORY_EQ, 0, 0, 0, 0]))

        elif cmd == Cmd.GET_PRESET_NAMES:
            start_id, end_id = data[0], data[1]
            if start_id == 0 or end_id < start_id:
                self._deliver_frame(bytes([Cmd.PRESET_NAMES, 0]))
            else:
                out = bytearray([Cmd.PRESET_NAMES, start_id, end_id])
                for pid in range(start_id, end_id + 1):
                    p = self.presets.get(pid)
                    out.extend(_pad(p.name if p else f"Preset {pid}", 20))
                self._deliver_frame(bytes(out))

        elif cmd == Cmd.GET_PRESET_PARAMS:
            pid = data[0]
            preset = self.presets.get(pid, self.presets[1])
            self._deliver_frame(bytes([Cmd.PRESET_PARAMS]) + _serialize_preset_payload(preset))

        elif cmd == Cmd.GET_FX_PARAMS:
            pos = data[0]
            preset = self._active_preset()
            slot = next((s for s in preset.slots if s.position == pos), None)
            if slot is not None:
                out = bytearray([Cmd.FX_PARAMS, slot.position, slot.fx_type, len(slot.raw_params) * 2])
                for v in slot.raw_params:
                    out.extend(struct.pack("<H", v & 0xFFFF))
                self._deliver_frame(bytes(out))

        elif cmd == Cmd.SET_FX_PARAMS:
            pos, fx_type, byte_len = data[0], data[1], data[2]
            cnt = byte_len // 2
            vals = list(struct.unpack_from(f"<{cnt}H", data, 3))
            preset = self._active_preset()
            for slot in preset.slots:
                if slot.position == pos:
                    slot.fx_type = fx_type
                    slot.byte_len = byte_len
                    slot.raw_params = vals
                    break

        elif cmd == Cmd.SEND_FX_ACTION:
            seq_id, action = data[0], data[1]
            preset = self._active_preset()
            active = [s for s in preset.slots if s.fx_type != 0]
            active.sort(key=lambda s: s.position)

            if action == 1:  # Add
                pos, fx_type, mode = data[2], data[3], data[4]
                model = resolve_fx_model(fx_type, mode)
                defaults = [(p.min_val + p.max_val) // 2 for p in model.params]
                raw_params = [1, mode, *defaults]
                new_slot = FxSlot(pos, fx_type, len(raw_params) * 2, raw_params)
                insert_idx = max(0, min(len(active), pos - 1))
                active.insert(insert_idx, new_slot)
            elif action == 2:  # Replace
                pos, fx_type, mode = data[2], data[3], data[4]
                model = resolve_fx_model(fx_type, mode)
                defaults = [(p.min_val + p.max_val) // 2 for p in model.params]
                raw_params = [1, mode, *defaults]
                for s in active:
                    if s.position == pos:
                        s.fx_type = fx_type
                        s.raw_params = raw_params
                        s.byte_len = len(raw_params) * 2
                        break
            elif action == 3:  # Delete
                pos = data[2]
                active = [s for s in active if s.position != pos]
            elif action == 4:  # Move
                from_p, to_p = data[2], data[3]
                src_idx = next((i for i, s in enumerate(active) if s.position == from_p), None)
                if src_idx is not None:
                    moved = active.pop(src_idx)
                    dst_idx = max(0, min(len(active), to_p - 1))
                    active.insert(dst_idx, moved)

            for i, s in enumerate(active, start=1):
                s.position = i
            preset.slots = active
            self._deliver_frame(bytes([Cmd.FX_ACTION_RESULT, seq_id, 1]))

        elif cmd == Cmd.SAVE_PRESET:
            slot_id = data[0]
            name = bytes(b for b in data[1:21] if b != 0xFF).decode("utf-8", errors="replace").replace("\x00", " ").strip()
            cur = self._active_preset()
            cloned_slots = [
                FxSlot(s.position, s.fx_type, s.byte_len, list(s.raw_params), s.custom_name_1, s.custom_name_2)
                for s in cur.slots
            ]
            self.presets[slot_id] = PresetData(preset_id=slot_id, name=name, slots=cloned_slots)
            self.global_raw[0] = slot_id
            self._deliver_frame(bytes([Cmd.SAVE_PRESET_RESULT, 1]))

        elif cmd == Cmd.GET_COMMON_FILE_LIST:
            ftype = data[0]
            start_1based, end_1based = struct.unpack_from("<HH", data, 1)
            max_slots = 70 if ftype == 3 else 10
            if start_1based == 0 or end_1based < start_1based:
                self._deliver_frame(bytes([Cmd.COMMON_FILE_LIST, 0]))
                return
            bucket = self.files.setdefault(ftype, {})
            out = bytearray([Cmd.COMMON_FILE_LIST])
            for slot_id in range(start_1based, min(end_1based, max_slots) + 1):
                entry = bucket.get(slot_id)
                exists = 1 if entry is not None else 0
                name = entry[0] if entry is not None else ""
                size = len(entry[1]) if entry is not None else 0
                out.append(ftype)
                out.extend(struct.pack("<H", slot_id))
                out.extend(bytes([exists, exists]))
                out.extend(_pad(name, 50))
                out.extend(struct.pack("<I", size))
            self._deliver_frame(bytes(out))

        elif cmd == Cmd.TRANSFER_FILE:
            ftype = data[0]
            fidx, total_frames, cur_frame, data_len = struct.unpack_from("<HBBH", data, 1)
            chunk = data[7 : 7 + data_len]
            key = (ftype, fidx)
            if cur_frame == 0:
                fname = chunk.decode("utf-8", errors="replace").strip() or f"slot_{fidx}"
                self._mnrs_rx_buf[key] = (fname, {}, total_frames)
            else:
                fname, parts, expected = self._mnrs_rx_buf.get(key, (f"slot_{fidx}", {}, total_frames))
                parts[cur_frame] = chunk
                self._mnrs_rx_buf[key] = (fname, parts, expected)

            fname, parts, expected = self._mnrs_rx_buf[key]
            if cur_frame == expected - 1:
                assembled = b"".join(parts.get(i, b"") for i in range(1, expected))
                self.files.setdefault(ftype, {})[fidx] = (fname, assembled)
                del self._mnrs_rx_buf[key]

            ack = bytes([Cmd.TRANSFER_FILE_ACK, ftype]) + struct.pack("<HBB", fidx, cur_frame, 1)
            self._deliver_frame(ack)

        elif cmd == Cmd.RECEIVE_FILE:
            ftype = data[0]
            fidx, frame_idx = struct.unpack_from("<HB", data, 1)
            entry = self.files.get(ftype, {}).get(fidx)
            if entry is None:
                resp = bytes([Cmd.RECEIVE_FILE_DATA, ftype]) + struct.pack("<HBBBH", fidx, 0, 0, frame_idx, 0)
                self._deliver_frame(resp)
            else:
                fname, raw = entry
                chunks = [raw[off : off + MNRS_CHUNK_SIZE] for off in range(0, len(raw), MNRS_CHUNK_SIZE)] or [b""]
                total_frames = 1 + len(chunks)
                payload_chunk = _pad(fname, 50) if frame_idx == 0 else chunks[frame_idx - 1]
                # Mirror live F15i V1.2.0 8-byte header (including exists=1 at offset 3)
                wire_idx = fidx if frame_idx == 0 else (fidx | 0x0100)
                resp = (
                    bytes([Cmd.RECEIVE_FILE_DATA, ftype])
                    + struct.pack("<HBBBH", wire_idx, 1, total_frames, frame_idx, len(payload_chunk))
                    + payload_chunk
                )
                self._deliver_frame(resp)

        elif cmd == Cmd.DELETE_GNR_GIR:
            ftype = data[0]
            fidx = struct.unpack_from("<H", data, 1)[0]
            self.files.get(ftype, {}).pop(fidx, None)
            self._deliver_frame(bytes([Cmd.DELETE_GNR_GIR_RESULT, ftype]) + struct.pack("<HB", fidx, 1))

        elif cmd == Cmd.RECEIVE_PRESET_DATA:
            req_idx = struct.unpack_from("<H", data, 0)[0]
            if req_idx == 0:
                blob = _serialize_preset_payload(self._active_preset())
                # Split into 128-byte frames to exercise multi-frame transfer
                self._preset_tx_frames = [blob[i : i + 128] for i in range(0, len(blob), 128)]
                self._deliver_frame(bytes([Cmd.PRESET_DATA_CHUNK]) + struct.pack("<H", len(self._preset_tx_frames)))
            else:
                fr = self._preset_tx_frames[req_idx - 1]
                self._deliver_frame(
                    bytes([Cmd.PRESET_DATA_CHUNK]) + struct.pack("<HH", req_idx, len(fr)) + fr
                )

        elif cmd == Cmd.SEND_PRESET_DATA:
            frame_idx, data_len = struct.unpack_from("<HH", data, 0)
            chunk = data[4 : 4 + data_len]
            if frame_idx == 1:
                self._preset_rx_frames.clear()
            self._preset_rx_frames[frame_idx] = chunk
            # Try decoding assembled payload if complete
            assembled = b"".join(self._preset_rx_frames[i] for i in sorted(self._preset_rx_frames))
            try:
                parsed = parse_preset_data(assembled)
                cur_id = self.global_raw[0] or 1
                parsed.preset_id = cur_id
                self.presets[cur_id] = parsed
            except Exception:
                pass
            self._deliver_frame(bytes([Cmd.SEND_PRESET_DATA_ACK]) + struct.pack("<H", frame_idx))

        elif cmd == Cmd.ENTER_TOOL_PAGE:
            page_id = data[0] if data else 0
            self.tuner_active = page_id == 2
            self._deliver_frame(bytes([Cmd.ENTER_TOOL_PAGE_ACK, 1]))
            if self.tuner_active:
                # Emit an A440 (+0 cents on 0..100 scale centered at 50) sample reading in demo mode
                self._deliver_frame(bytes([Cmd.TUNER_PARAMS, 9, 50]))

        elif cmd == Cmd.SWITCH_DRUM_STATE:
            self.drum_playing = bool(data[0]) if data else False
            self._deliver_frame(bytes([Cmd.DRUM_STATE_PUSH, 1 if self.drum_playing else 0]))

        elif cmd == Cmd.DRUM_STATE_ACK:
            self.drum_ack_count += 1

        elif cmd == Cmd.SEND_LOOPER_ACTION:
            action = data[0] if data else 0
            # Map common actions: 0=Stop, 1=Rec, 2=Play, 3=Overdub, 4=Clear, 5=Undo
            if action == 4:
                self.looper_state = 0
                self._deliver_frame(bytes([Cmd.LOOPER_STATE_1, 0, self.looper_track]))
                self._deliver_frame(bytes([Cmd.LOOPER_PROGRESS]) + struct.pack("<IIB", 0, 0, 0))
            else:
                self.looper_state = action
                self._deliver_frame(bytes([Cmd.LOOPER_STATE_1, self.looper_state, self.looper_track]))
                if self.looper_state in (1, 2, 3):
                    self._deliver_frame(bytes([Cmd.LOOPER_PROGRESS]) + struct.pack("<IIB", 8000, 2400, 0))

        elif cmd == Cmd.GET_LOOPER_FILE_LIST:
            # Mirror live F15i V1.2.0: [start=1, end=10] + 10 records of 26 bytes (6B meta + 20B name)
            out = bytearray([Cmd.LOOPER_FILE_LIST, 1, 10])
            for slot_id in range(1, 11):
                exists, dur_ms, name = self.looper_tracks[slot_id]
                meta = bytes([1 if exists else 0, 0]) + struct.pack("<I", dur_ms if exists else 0)
                out.extend(meta)
                out.extend(_pad(name if exists else "no record", 20))
            self._deliver_frame(bytes(out))
