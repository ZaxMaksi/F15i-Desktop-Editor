"""High-level async device controller for MOOER F15i (USB HID + BLE GATT + Mock)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Callable

from .catalog import resolve_fx_model
from .mock_transport import MockF15Transport
from .presets import (
    dumps_preset_json,
    loads_preset_json,
    pack_preset_container,
    unpack_preset_container,
)
from .protocol import (
    MNRS_CHUNK_SIZE,
    BatteryInfo,
    BootInfo,
    Cmd,
    CommonFileEntry,
    FxSlot,
    GlobalParams,
    LooperState,
    LooperTrackInfo,
    PresetData,
    cmd_ack_enter_page,
    cmd_delete_gnr_gir,
    cmd_enter_page,
    cmd_fx_add,
    cmd_fx_delete,
    cmd_fx_move,
    cmd_fx_replace,
    cmd_get_battery_info,
    cmd_get_common_file_list,
    cmd_get_device_info,
    cmd_get_factory_eq,
    cmd_get_fx_params,
    cmd_get_global_params,
    cmd_get_looper_file_list,
    cmd_get_preset_names,
    cmd_get_preset_params,
    cmd_receive_file,
    cmd_receive_preset_data,
    cmd_save_preset,
    cmd_send_looper_action,
    cmd_send_preset_data,
    cmd_set_fx_params,
    cmd_set_global_params,
    cmd_switch_drum,
    cmd_transfer_file,
    parse_battery,
    parse_boot_info,
    parse_common_file_list,
    parse_current_fx_params,
    parse_delete_gnr_gir_result,
    parse_drum_state,
    parse_factory_eq,
    parse_global_params,
    parse_looper_file_list,
    parse_looper_progress,
    parse_looper_state,
    parse_preset_data,
    parse_preset_data_chunk,
    parse_preset_names,
    parse_receive_file_data,
    parse_send_preset_ack,
    parse_transfer_file_ack,
    parse_tuner_params,
    parse_usb_transfer_state,
    truncate_utf8_bytes,
)
from .transport import BleTransport, scan_ble_devices
from .usb_hid import UsbHidTransport, scan_usb_devices

AnyTransport = UsbHidTransport | BleTransport | MockF15Transport
ProgressCallback = Callable[[int, int], None]
PushEventCallback = Callable[[str, Any], None]


@dataclass
class DeviceSnapshot:
    """Summary of current device state for UI consumption."""

    connected: bool = False
    transport_label: str = "Disconnected"
    boot_info: BootInfo | None = None
    battery: BatteryInfo | None = None
    global_params: GlobalParams | None = None
    preset_names: dict[int, str] = field(default_factory=dict)
    active_preset: PresetData | None = None
    gnr_slots: dict[int, str] = field(default_factory=dict)
    gir_slots: dict[int, str] = field(default_factory=dict)
    gnr_files: list[CommonFileEntry] = field(default_factory=list)
    gir_files: list[CommonFileEntry] = field(default_factory=list)
    drum_files: list[CommonFileEntry] = field(default_factory=list)
    looper_tracks: list[LooperTrackInfo] = field(default_factory=list)
    drum_playing: bool = False
    looper_state: LooperState | None = None


class F15iDevice:
    """High-level async controller wrapping UsbHidTransport / BleTransport / MockF15Transport."""

    def __init__(self, on_push_event: PushEventCallback | None = None) -> None:
        self._transport: AnyTransport | None = None
        self._op_lock = asyncio.Lock()
        self._fx_action_seq = 0
        self._on_push_event = on_push_event
        self.state = DeviceSnapshot()

    def set_push_handler(self, callback: PushEventCallback | None) -> None:
        self._on_push_event = callback

    @property
    def is_connected(self) -> bool:
        return self._transport is not None and self.state.connected

    @property
    def crc_errors(self) -> int:
        return self._transport.crc_errors if self._transport is not None else 0

    @property
    def transport(self) -> AnyTransport | None:
        return self._transport

    def _next_seq(self) -> int:
        seq = self._fx_action_seq
        self._fx_action_seq = (self._fx_action_seq + 1) % 50
        return seq

    # ------------------------------------------------------------------
    # Unsolicited push frame handling (0x15, 0x27, 0x45, 0x49, 0x4E..51, 0x93, 0x9B)
    # ------------------------------------------------------------------

    def _emit_push(self, kind: str, payload: Any) -> None:
        if self._on_push_event is not None:
            try:
                self._on_push_event(kind, payload)
            except Exception:
                pass

    def _on_transport_frame(self, cmd: int, body: bytes) -> None:
        try:
            if cmd == Cmd.GLOBAL_PARAMS_PUSH:
                gp = parse_global_params(body)
                self.state.global_params = gp
                self._emit_push("global", gp)
            elif cmd == Cmd.FX_PARAMS_PUSH:
                slot = parse_current_fx_params(body)
                if self.state.active_preset is not None:
                    for existing in self.state.active_preset.slots:
                        if existing.position == slot.position:
                            existing.fx_type = slot.fx_type
                            existing.byte_len = slot.byte_len
                            existing.raw_params = list(slot.raw_params)
                            break
                self._emit_push("fx_slot", slot)
            elif cmd == Cmd.ENTER_PAGE:
                page_id = body[0] if body else 0
                if self._transport is not None:
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(self._transport.send_payload(cmd_ack_enter_page()))
                    except RuntimeError:
                        pass
                self._emit_push("tool_page", page_id)
            elif cmd == Cmd.TUNER_PARAMS:
                reading = parse_tuner_params(body)
                self._emit_push("tuner", reading)
            elif cmd == Cmd.DRUM_STATE_PUSH:
                ds = parse_drum_state(body)
                self.state.drum_playing = ds.playing
                self._emit_push("drum", ds)
            elif cmd == Cmd.LOOPER_LIST_CHANGED:
                self._emit_push("looper_list_changed", None)
            elif cmd in (Cmd.LOOPER_STATE_1, Cmd.LOOPER_STATE_2):
                ls = parse_looper_state(body)
                self.state.looper_state = ls
                self._emit_push("looper_state", ls)
            elif cmd == Cmd.LOOPER_PROGRESS:
                lp = parse_looper_progress(body)
                self._emit_push("looper_progress", lp)
            elif cmd == Cmd.COMMON_FILE_LIST_PUSH:
                self._emit_push("common_files_changed", None)
            elif cmd == Cmd.BATTERY_INFO_PUSH:
                batt = parse_battery(body)
                self.state.battery = batt
                self._emit_push("battery", batt)
            elif cmd == Cmd.USB_TRANSFER_STATE:
                mode = parse_usb_transfer_state(body)
                self._emit_push("usb_transfer", mode)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    async def connect_auto(self, ble_timeout: float = 5.0) -> DeviceSnapshot:
        """Connect via USB-C HID first if present, otherwise scan and connect via BLE."""
        usb_devs = scan_usb_devices()
        if usb_devs:
            return await self.connect_usb()
        return await self.connect_ble_auto(timeout=ble_timeout)

    async def connect_usb(self) -> DeviceSnapshot:
        await self.disconnect()
        tr = UsbHidTransport(on_frame=self._on_transport_frame)
        await tr.connect()
        di = tr.device_info
        label = (
            f"USB-C HID ({di.product} MI_{di.interface_number:02d})"
            if di is not None
            else "USB-C HID (F15i)"
        )
        self._transport = tr
        self.state = DeviceSnapshot(connected=True, transport_label=label)
        try:
            await self.sync_all()
        except Exception:
            await self.disconnect()
            raise
        return self.state

    async def connect_ble_auto(self, timeout: float = 5.0) -> DeviceSnapshot:
        ble_devs = await scan_ble_devices(timeout=timeout, f15i_only=True)
        if not ble_devs:
            raise RuntimeError(
                "No MOOER F15i found over USB-C HID or Bluetooth.\n"
                "Connect F15i via USB-C data cable or power it on for BLE."
            )
        return await self.connect_ble(ble_devs[0].address, ble_devs[0].name)

    async def connect_ble(self, address: str, name: str = "F15i") -> DeviceSnapshot:
        await self.disconnect()
        tr = BleTransport(address=address, on_frame=self._on_transport_frame)
        await tr.connect()
        self._transport = tr
        self.state = DeviceSnapshot(connected=True, transport_label=f"BLE ({name})")
        try:
            await self.sync_all()
        except Exception:
            await self.disconnect()
            raise
        return self.state

    async def connect_mock(self, transport: MockF15Transport | None = None) -> DeviceSnapshot:
        """Connect to the in-memory MockF15Transport emulator (Demo Mode / automated tests)."""
        await self.disconnect()
        tr = transport if transport is not None else MockF15Transport(on_frame=self._on_transport_frame)
        tr._on_frame = self._on_transport_frame
        await tr.connect()
        self._transport = tr
        self.state = DeviceSnapshot(connected=True, transport_label="Demo Emulator (Mock F15i)")
        try:
            await self.sync_all()
        except Exception:
            await self.disconnect()
            raise
        return self.state

    async def disconnect(self) -> None:
        tr = self._transport
        self._transport = None
        if tr is not None:
            try:
                await tr.disconnect()
            except Exception:
                pass
        self.state = DeviceSnapshot(connected=False, transport_label="Disconnected")

    def _require_transport(self) -> AnyTransport:
        if self._transport is None or not self.state.connected:
            raise RuntimeError("Not connected to MOOER F15i")
        return self._transport

    # ------------------------------------------------------------------
    # Full state sync & background poll
    # ------------------------------------------------------------------

    async def sync_all(self) -> DeviceSnapshot:
        """Full handshake and state hydration: BootInfo, Battery, GlobalParams, Presets, GIR/GNR/Drums/Looper."""
        async with self._op_lock:
            tr = self._require_transport()

            boot = parse_boot_info(await tr.request(cmd_get_device_info(english=True), Cmd.DEVICE_INFO))
            self.state.boot_info = boot

            try:
                self.state.battery = parse_battery(await tr.request(cmd_get_battery_info(), Cmd.BATTERY_INFO))
            except TimeoutError:
                pass

            gp = parse_global_params(await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS))
            self.state.global_params = gp

            # Load all preset names in pages of 40 (inclusive start..end)
            total_presets = boot.preset_count or 80
            names: dict[int, str] = {}
            for start_id in range(1, total_presets + 1, 40):
                end_id = min(start_id + 39, total_presets)
                raw_page = await tr.request(cmd_get_preset_names(start_id, end_id), Cmd.PRESET_NAMES)
                names.update(parse_preset_names(raw_page))
            self.state.preset_names = names

            # Load custom GIR (type=1), GNR (type=2), Drum patterns (type=3)
            self.state.gir_files = await self._load_common_files(tr, 1, boot.gir_count)
            self.state.gnr_files = await self._load_common_files(tr, 2, boot.gnr_count)
            self.state.drum_files = await self._load_common_files(tr, 3, boot.drum_count)
            self.state.gir_slots = {e.slot_id: e.name for e in self.state.gir_files if e.exists and e.name}
            self.state.gnr_slots = {e.slot_id: e.name for e in self.state.gnr_files if e.exists and e.name}

            # Load looper file list (F15i V1.2.0 responds with slots 1..10 on [0x53, 1, 5])
            if boot.looper_count > 0:
                try:
                    raw_loop = await tr.request(
                        cmd_get_looper_file_list(1, 5),
                        Cmd.LOOPER_FILE_LIST,
                        timeout=1.5,
                        retries=1,
                    )
                    self.state.looper_tracks = parse_looper_file_list(raw_loop)
                except TimeoutError:
                    self.state.looper_tracks = []

            # Load active preset chain
            active_id = gp.current_preset_id or 1
            raw_preset = await tr.request(cmd_get_preset_params(active_id), Cmd.PRESET_PARAMS)
            self.state.active_preset = parse_preset_data(raw_preset)
            return self.state

    async def _load_common_files(
        self,
        tr: AnyTransport,
        file_type: int,
        max_count: int,
    ) -> list[CommonFileEntry]:
        if max_count <= 0:
            return []
        entries_by_slot: dict[int, CommonFileEntry] = {}
        page_size = 15
        for start_id in range(1, max_count + 1, page_size):
            end_id = min(start_id + page_size - 1, max_count)
            try:
                raw = await tr.request(
                    cmd_get_common_file_list(file_type, start_id, end_id),
                    Cmd.COMMON_FILE_LIST,
                    timeout=2.5,
                    retries=2,
                )
                for entry in parse_common_file_list(raw):
                    if 1 <= entry.slot_id <= max_count:
                        entries_by_slot[entry.slot_id] = entry
            except TimeoutError:
                break
        return [entries_by_slot[sid] for sid in sorted(entries_by_slot)]

    async def poll_status(self) -> tuple[bool, bool]:
        """Lightweight periodic poll (Battery + GlobalParams).

        Returns `(global_changed, preset_changed)` so GUI only redraws when hardware state actually changed.
        """
        async with self._op_lock:
            tr = self._require_transport()
            global_changed = False
            preset_changed = False

            try:
                new_batt = parse_battery(
                    await tr.request(cmd_get_battery_info(), Cmd.BATTERY_INFO, timeout=1.5, retries=1)
                )
                if self.state.battery != new_batt:
                    self.state.battery = new_batt
                    global_changed = True
            except TimeoutError:
                pass

            prev_gp = self.state.global_params
            new_gp = parse_global_params(
                await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS, timeout=1.5, retries=1)
            )
            if prev_gp is None or bytes(prev_gp.raw) != bytes(new_gp.raw):
                global_changed = True
            self.state.global_params = new_gp

            active_id = new_gp.current_preset_id or 1
            cur_preset = self.state.active_preset
            if cur_preset is None or cur_preset.preset_id != active_id:
                raw_preset = await tr.request(
                    cmd_get_preset_params(active_id), Cmd.PRESET_PARAMS, timeout=2.0, retries=2
                )
                self.state.active_preset = parse_preset_data(raw_preset)
                preset_changed = True

            return global_changed, preset_changed

    # ------------------------------------------------------------------
    # Presets & Real-Time FX Editing
    # ------------------------------------------------------------------

    async def reload_active_preset(self) -> PresetData:
        async with self._op_lock:
            tr = self._require_transport()
            pid = self.state.global_params.current_preset_id if self.state.global_params else 1
            raw_preset = await tr.request(cmd_get_preset_params(pid or 1), Cmd.PRESET_PARAMS)
            preset = parse_preset_data(raw_preset)
            self.state.active_preset = preset
            return preset

    async def select_preset(self, preset_id: int) -> PresetData:
        """Switch active preset via GlobalParams RMW (CMD 0x13) and load its FX chain (CMD 0x21)."""
        if not (1 <= preset_id <= 80):
            raise ValueError(f"preset_id must be 1..80, got {preset_id}")
        async with self._op_lock:
            tr = self._require_transport()
            if self.state.global_params is None:
                self.state.global_params = parse_global_params(
                    await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS)
                )
            self.state.global_params.current_preset_id = preset_id
            await tr.send_payload(cmd_set_global_params(self.state.global_params.raw))
            await asyncio.sleep(0.06)
            raw_preset = await tr.request(cmd_get_preset_params(preset_id), Cmd.PRESET_PARAMS)
            preset = parse_preset_data(raw_preset)
            self.state.active_preset = preset
            return preset

    async def save_preset(self, slot_id: int, name: str) -> bytes:
        """Save current edited preset into `slot_id` (1..80) with `name` (up to 20 UTF-8 bytes)."""
        clean_name = truncate_utf8_bytes(name.strip() or f"Preset {slot_id}", 20).decode("utf-8")
        async with self._op_lock:
            tr = self._require_transport()
            ack = await tr.request(cmd_save_preset(slot_id, clean_name), Cmd.SAVE_PRESET_RESULT)
            self.state.preset_names[slot_id] = clean_name
            if self.state.active_preset is not None and self.state.active_preset.preset_id == slot_id:
                self.state.active_preset.name = clean_name
            return ack

    def _find_slot(self, pos_1based: int) -> FxSlot:
        if self.state.active_preset is None:
            raise RuntimeError("No active preset loaded")
        slot = next((s for s in self.state.active_preset.slots if s.position == pos_1based), None)
        if slot is None or slot.fx_type == 0:
            raise ValueError(f"Slot {pos_1based} is empty or out of range")
        return slot

    def _clamp_param_value(self, fx_type: int, mode: int, param_idx: int, value: int) -> int:
        model = resolve_fx_model(
            fx_type,
            mode,
            gnr_names=self.state.gnr_slots,
            gir_names=self.state.gir_slots,
        )
        if 0 <= param_idx < len(model.params):
            pspec = model.params[param_idx]
            return max(pspec.min_val, min(pspec.max_val, int(value)))
        return max(0, min(100, int(value)))

    async def set_fx_enabled(self, pos_1based: int, enabled: bool) -> FxSlot:
        """Toggle FX bypass in real time via CMD 0x25 while preserving exact wire parameter array length."""
        async with self._op_lock:
            tr = self._require_transport()
            slot = self._find_slot(pos_1based)
            if len(slot.raw_params) < 2:
                raise RuntimeError(f"Slot {pos_1based} has invalid raw_params: {slot.raw_params}")
            slot.raw_params[0] = 1 if enabled else 0
            await tr.send_payload(
                cmd_set_fx_params(slot.position, slot.fx_type, enabled, slot.mode, slot.knob_values)
            )
            return slot

    async def set_fx_param(self, pos_1based: int, param_idx: int, value: int) -> FxSlot:
        """Update single knob `param_idx` in real time via CMD 0x25 with strict catalog bounds clamping."""
        async with self._op_lock:
            tr = self._require_transport()
            slot = self._find_slot(pos_1based)
            safe_val = self._clamp_param_value(slot.fx_type, slot.mode, param_idx, value)
            target_i = 2 + param_idx
            while len(slot.raw_params) <= target_i:
                slot.raw_params.append(0)
            slot.raw_params[target_i] = safe_val
            await tr.send_payload(
                cmd_set_fx_params(slot.position, slot.fx_type, slot.enabled, slot.mode, slot.knob_values)
            )
            return slot

    async def read_fx_slot(self, pos_1based: int) -> FxSlot:
        async with self._op_lock:
            tr = self._require_transport()
            raw = await tr.request(cmd_get_fx_params(pos_1based), Cmd.FX_PARAMS)
            return parse_current_fx_params(raw)

    async def replace_fx(self, pos_1based: int, fx_type: int, mode: int) -> PresetData:
        """Replace FX model/category at `pos_1based` via CMD 0x2D (action=2) and reload preset defaults."""
        async with self._op_lock:
            tr = self._require_transport()
            await tr.request(cmd_fx_replace(self._next_seq(), pos_1based, fx_type, mode), Cmd.FX_ACTION_RESULT)
            await asyncio.sleep(0.05)
            pid = self.state.active_preset.preset_id if self.state.active_preset else 1
            preset = parse_preset_data(await tr.request(cmd_get_preset_params(pid), Cmd.PRESET_PARAMS))
            self.state.active_preset = preset
            return preset

    async def add_fx(self, pos_1based: int, fx_type: int, mode: int) -> PresetData:
        """Add FX block at `pos_1based` via CMD 0x2D (action=1) and reload active preset."""
        async with self._op_lock:
            tr = self._require_transport()
            await tr.request(cmd_fx_add(self._next_seq(), pos_1based, fx_type, mode), Cmd.FX_ACTION_RESULT)
            await asyncio.sleep(0.05)
            pid = self.state.active_preset.preset_id if self.state.active_preset else 1
            preset = parse_preset_data(await tr.request(cmd_get_preset_params(pid), Cmd.PRESET_PARAMS))
            self.state.active_preset = preset
            return preset

    async def delete_fx(self, pos_1based: int) -> PresetData:
        """Delete FX block at `pos_1based` via CMD 0x2D (action=3) and reload active preset."""
        async with self._op_lock:
            tr = self._require_transport()
            await tr.request(cmd_fx_delete(self._next_seq(), pos_1based), Cmd.FX_ACTION_RESULT)
            await asyncio.sleep(0.05)
            pid = self.state.active_preset.preset_id if self.state.active_preset else 1
            preset = parse_preset_data(await tr.request(cmd_get_preset_params(pid), Cmd.PRESET_PARAMS))
            self.state.active_preset = preset
            return preset

    async def move_fx(self, from_1based: int, to_1based: int) -> PresetData:
        """Move FX block in signal chain via CMD 0x2D (action=4) and reload active preset."""
        async with self._op_lock:
            tr = self._require_transport()
            await tr.request(cmd_fx_move(self._next_seq(), from_1based, to_1based), Cmd.FX_ACTION_RESULT)
            await asyncio.sleep(0.05)
            pid = self.state.active_preset.preset_id if self.state.active_preset else 1
            preset = parse_preset_data(await tr.request(cmd_get_preset_params(pid), Cmd.PRESET_PARAMS))
            self.state.active_preset = preset
            return preset

    # ------------------------------------------------------------------
    # Global Mixer, Global EQ, Bluetooth Rename, Language, Factory EQ
    # ------------------------------------------------------------------

    async def set_global_mixer(
        self,
        *,
        master_vol: int | None = None,
        master_switch: int | None = None,
        bluetooth_vol: int | None = None,
        bluetooth_switch: int | None = None,
        usb_vol: int | None = None,
        usb_switch: int | None = None,
        instrument_vol: int | None = None,
        instrument_switch: int | None = None,
        global_eq: list[int] | None = None,
        bluetooth_name: str | None = None,
        language: int | None = None,
        drum_pattern: int | None = None,
        drum_bpm: int | None = None,
        drum_vol: int | None = None,
        drum_sync: int | None = None,
        tuner_ref_hz: int | None = None,
        tuner_mode: int | None = None,
        looper_vol: int | None = None,
    ) -> GlobalParams:
        """Read-Modify-Write mixer, Global EQ, BT name, language, Drum/Tuner/Looper globals via CMD 0x13."""
        async with self._op_lock:
            tr = self._require_transport()
            if self.state.global_params is None:
                self.state.global_params = parse_global_params(
                    await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS)
                )
            gp = self.state.global_params
            if master_vol is not None:
                gp.master_vol = master_vol
            if master_switch is not None:
                gp.master_switch = master_switch
            if bluetooth_vol is not None:
                gp.bluetooth_vol = bluetooth_vol
            if bluetooth_switch is not None:
                gp.bluetooth_switch = bluetooth_switch
            if usb_vol is not None:
                gp.usb_vol = usb_vol
            if usb_switch is not None:
                gp.usb_switch = usb_switch
            if instrument_vol is not None:
                gp.instrument_vol = instrument_vol
            if instrument_switch is not None:
                gp.instrument_switch = instrument_switch
            if global_eq is not None:
                gp.global_eq = global_eq
            if bluetooth_name is not None:
                gp.bluetooth_name = bluetooth_name
            if language is not None:
                gp.language = language
            if drum_pattern is not None:
                gp.drum_pattern = drum_pattern
            if drum_bpm is not None:
                gp.drum_bpm = drum_bpm
            if drum_vol is not None:
                gp.drum_vol = drum_vol
            if drum_sync is not None:
                gp.drum_sync = drum_sync
            if tuner_ref_hz is not None:
                gp.tuner_ref_hz = tuner_ref_hz
            if tuner_mode is not None:
                gp.tuner_mode = tuner_mode
            if looper_vol is not None:
                gp.looper_vol = looper_vol
            await tr.send_payload(cmd_set_global_params(gp.raw))
            return gp

    async def reset_factory_eq(self) -> GlobalParams:
        """Reset 4-band user Global EQ to neutral flat defaults via CMD 0x13 (after querying CMD 0x17)."""
        async with self._op_lock:
            tr = self._require_transport()
            try:
                raw_eq = await tr.request(cmd_get_factory_eq(), Cmd.FACTORY_EQ, timeout=2.0, retries=1)
                eq_vals = parse_factory_eq(raw_eq)
            except TimeoutError:
                eq_vals = [0, 0, 0, 0]

            if self.state.global_params is None:
                self.state.global_params = parse_global_params(
                    await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS)
                )
            self.state.global_params.global_eq = eq_vals
            await tr.send_payload(cmd_set_global_params(self.state.global_params.raw))
            return self.state.global_params

    # ------------------------------------------------------------------
    # Phase 3: Binary `.preset` (0xAB-0xAE) & `.f15preset.json` Export / Import
    # ------------------------------------------------------------------

    async def export_preset_binary(self, progress_cb: ProgressCallback | None = None) -> bytes:
        """Download active preset from F15i via CMD 0xAB/0xAC and pack into `.preset` container."""
        async with self._op_lock:
            tr = self._require_transport()
            raw_hdr = await tr.request(cmd_receive_preset_data(0), Cmd.PRESET_DATA_CHUNK, timeout=3.0)
            hdr = parse_preset_data_chunk(raw_hdr, requested_idx=0)
            total = hdr.total_frames or 0
            if total <= 0:
                raise RuntimeError("Device reported 0 frames for preset export")

            frames: list[bytes] = []
            for idx in range(1, total + 1):
                raw_fr = await tr.request(cmd_receive_preset_data(idx), Cmd.PRESET_DATA_CHUNK, timeout=3.0)
                parsed = parse_preset_data_chunk(raw_fr, requested_idx=idx)
                if parsed.frame_idx != idx or parsed.data is None:
                    raise RuntimeError(f"Preset frame mismatch: expected #{idx}, got #{parsed.frame_idx}")
                frames.append(parsed.data)
                if progress_cb is not None:
                    progress_cb(idx, total)

            return pack_preset_container(frames)

    async def import_preset_binary(
        self,
        container_bytes: bytes | bytearray,
        progress_cb: ProgressCallback | None = None,
    ) -> PresetData:
        """Upload a `.preset` binary container to the active preset via CMD 0xAD/0xAE and reload."""
        frames = unpack_preset_container(container_bytes)
        total = len(frames)
        async with self._op_lock:
            tr = self._require_transport()
            for idx, frame in enumerate(frames, start=1):
                raw_ack = await tr.request(
                    cmd_send_preset_data(idx, frame), Cmd.SEND_PRESET_DATA_ACK, timeout=3.0
                )
                ack_idx = parse_send_preset_ack(raw_ack)
                if ack_idx != idx:
                    raise RuntimeError(f"Preset upload ACK mismatch: expected #{idx}, got #{ack_idx}")
                if progress_cb is not None:
                    progress_cb(idx, total)

            await asyncio.sleep(0.08)
            pid = self.state.global_params.current_preset_id if self.state.global_params else 1
            preset = parse_preset_data(await tr.request(cmd_get_preset_params(pid or 1), Cmd.PRESET_PARAMS))
            self.state.active_preset = preset
            return preset

    def export_preset_json(self) -> str:
        """Serialize the currently active preset to `.f15preset.json` text."""
        if self.state.active_preset is None:
            raise RuntimeError("No active preset loaded")
        fw = self.state.boot_info.firmware_version if self.state.boot_info else ""
        return dumps_preset_json(self.state.active_preset, firmware_version=fw)

    async def import_preset_json(
        self,
        json_text: str,
        progress_cb: ProgressCallback | None = None,
    ) -> PresetData:
        """Apply a `.f15preset.json` signal chain to the active preset via CMD 0x2D + CMD 0x25."""
        target = loads_preset_json(json_text)
        target_slots = [s for s in target.slots if s.fx_type != 0]

        async with self._op_lock:
            tr = self._require_transport()
            pid = self.state.global_params.current_preset_id if self.state.global_params else 1
            current = parse_preset_data(await tr.request(cmd_get_preset_params(pid or 1), Cmd.PRESET_PARAMS))
            cur_active = [s for s in current.slots if s.fx_type != 0]

            total_steps = max(1, len(cur_active) + len(target_slots) * 2)
            done = 0

            # 1. Remove excess slots from the end
            while len(cur_active) > len(target_slots):
                pos_to_del = cur_active[-1].position
                await tr.request(cmd_fx_delete(self._next_seq(), pos_to_del), Cmd.FX_ACTION_RESULT)
                cur_active.pop()
                done += 1
                if progress_cb:
                    progress_cb(min(done, total_steps), total_steps)

            # 2. Replace existing positions or add new ones
            for idx, tslot in enumerate(target_slots, start=1):
                if idx <= len(cur_active):
                    await tr.request(
                        cmd_fx_replace(self._next_seq(), idx, tslot.fx_type, tslot.mode),
                        Cmd.FX_ACTION_RESULT,
                    )
                else:
                    await tr.request(
                        cmd_fx_add(self._next_seq(), idx, tslot.fx_type, tslot.mode),
                        Cmd.FX_ACTION_RESULT,
                    )
                done += 1
                if progress_cb:
                    progress_cb(min(done, total_steps), total_steps)

            await asyncio.sleep(0.06)

            # 3. Reload defaults so wire param lengths match, then apply clamped knob values & bypass
            reloaded = parse_preset_data(await tr.request(cmd_get_preset_params(pid or 1), Cmd.PRESET_PARAMS))
            for idx, tslot in enumerate(target_slots, start=1):
                hw_slot = next((s for s in reloaded.slots if s.position == idx), None)
                if hw_slot is None:
                    continue
                target_knobs = list(hw_slot.knob_values)
                for pidx, val in enumerate(tslot.knob_values):
                    safe_val = self._clamp_param_value(tslot.fx_type, tslot.mode, pidx, val)
                    if pidx < len(target_knobs):
                        target_knobs[pidx] = safe_val
                await tr.send_payload(
                    cmd_set_fx_params(idx, tslot.fx_type, tslot.enabled, tslot.mode, target_knobs)
                )
                done += 1
                if progress_cb:
                    progress_cb(min(done, total_steps), total_steps)

            await asyncio.sleep(0.05)
            final_preset = parse_preset_data(await tr.request(cmd_get_preset_params(pid or 1), Cmd.PRESET_PARAMS))
            self.state.active_preset = final_preset
            if progress_cb:
                progress_cb(total_steps, total_steps)
            return final_preset

    # ------------------------------------------------------------------
    # Phase 3: MNRS Manager (GNR=2, GIR=1) via 0x61-0x64, 0x65, 0x70
    # ------------------------------------------------------------------

    async def refresh_mnrs_lists(self) -> tuple[list[CommonFileEntry], list[CommonFileEntry]]:
        """Reload GIR (1) and GNR (2) file slot tables from device."""
        async with self._op_lock:
            tr = self._require_transport()
            boot = self.state.boot_info
            gir_max = boot.gir_count if boot else 10
            gnr_max = boot.gnr_count if boot else 10
            self.state.gir_files = await self._load_common_files(tr, 1, gir_max)
            self.state.gnr_files = await self._load_common_files(tr, 2, gnr_max)
            self.state.gir_slots = {e.slot_id: e.name for e in self.state.gir_files if e.exists and e.name}
            self.state.gnr_slots = {e.slot_id: e.name for e in self.state.gnr_files if e.exists and e.name}
            return self.state.gir_files, self.state.gnr_files

    async def upload_mnrs_file(
        self,
        file_type: int,
        slot_id: int,
        filename: str,
        raw_bytes: bytes | bytearray,
        progress_cb: ProgressCallback | None = None,
    ) -> list[CommonFileEntry]:
        """Upload a GIR (file_type=1) or GNR (file_type=2) file in 400B chunks via CMD 0x61/0x62."""
        if file_type not in (1, 2):
            raise ValueError(f"file_type must be 1 (GIR) or 2 (GNR), got {file_type}")
        data = bytes(raw_bytes)
        if not data:
            raise ValueError("Cannot upload empty MNRS file")

        chunks = [data[off : off + MNRS_CHUNK_SIZE] for off in range(0, len(data), MNRS_CHUNK_SIZE)]
        total_frames = 1 + len(chunks)
        if total_frames > 255:
            raise ValueError(
                f"MNRS file too large ({len(data)}B -> {total_frames} frames; max 255 frames / ~101 KB)"
            )

        name_bytes = truncate_utf8_bytes(filename.strip() or f"slot_{slot_id}", 50)
        async with self._op_lock:
            tr = self._require_transport()

            # Frame 0: filename
            ack0 = parse_transfer_file_ack(
                await tr.request(
                    cmd_transfer_file(file_type, slot_id, total_frames, 0, name_bytes),
                    Cmd.TRANSFER_FILE_ACK,
                    timeout=3.0,
                )
            )
            if not ack0.ok:
                raise RuntimeError("Device rejected MNRS upload header (frame 0)")
            if progress_cb:
                progress_cb(1, total_frames)

            # Frames 1..total_frames-1: 400B chunks
            for idx, chunk in enumerate(chunks, start=1):
                ack = parse_transfer_file_ack(
                    await tr.request(
                        cmd_transfer_file(file_type, slot_id, total_frames, idx, chunk),
                        Cmd.TRANSFER_FILE_ACK,
                        timeout=3.0,
                    )
                )
                if not ack.ok:
                    raise RuntimeError(f"Device rejected MNRS chunk {idx}/{total_frames - 1}")
                if progress_cb:
                    progress_cb(idx + 1, total_frames)

            # Refresh slot table
            boot = self.state.boot_info
            max_cnt = (boot.gir_count if file_type == 1 else boot.gnr_count) if boot else 10
            updated = await self._load_common_files(tr, file_type, max_cnt)
            if file_type == 1:
                self.state.gir_files = updated
                self.state.gir_slots = {e.slot_id: e.name for e in updated if e.exists and e.name}
            else:
                self.state.gnr_files = updated
                self.state.gnr_slots = {e.slot_id: e.name for e in updated if e.exists and e.name}
            return updated

    async def download_mnrs_file(
        self,
        file_type: int,
        slot_id: int,
        progress_cb: ProgressCallback | None = None,
    ) -> tuple[str, bytes]:
        """Download a GIR (file_type=1) or GNR (file_type=2) file via CMD 0x63/0x64."""
        if file_type not in (1, 2):
            raise ValueError(f"file_type must be 1 (GIR) or 2 (GNR), got {file_type}")
        async with self._op_lock:
            tr = self._require_transport()
            f0 = parse_receive_file_data(
                await tr.request(cmd_receive_file(file_type, slot_id, 0), Cmd.RECEIVE_FILE_DATA, timeout=3.0)
            )
            if (
                f0.file_type != file_type
                or (f0.file_idx & 0xFF) != (slot_id & 0xFF)
                or not f0.exists
                or f0.total_frames <= 1
            ):
                raise RuntimeError(f"Slot #{slot_id} is empty or returned invalid metadata")

            filename = f0.data.decode("utf-8", errors="replace").strip("\x00 ").strip() or f"slot_{slot_id}"
            total = f0.total_frames
            if progress_cb:
                progress_cb(1, total)

            buf = bytearray()
            for idx in range(1, total):
                fr = parse_receive_file_data(
                    await tr.request(
                        cmd_receive_file(file_type, slot_id, idx), Cmd.RECEIVE_FILE_DATA, timeout=3.0
                    )
                )
                if (
                    fr.file_type != file_type
                    or (fr.file_idx & 0xFF) != (slot_id & 0xFF)
                    or fr.cur_frame != idx
                ):
                    raise RuntimeError(f"MNRS download frame mismatch at frame {idx}")
                buf.extend(fr.data)
                if progress_cb:
                    progress_cb(idx + 1, total)

            return filename, bytes(buf)

    async def delete_mnrs_file(self, file_type: int, slot_id: int) -> list[CommonFileEntry]:
        """Delete custom GIR (1) or GNR (2) slot via CMD 0x70/0x71 and refresh slot list."""
        if file_type not in (1, 2):
            raise ValueError(f"file_type must be 1 (GIR) or 2 (GNR), got {file_type}")
        async with self._op_lock:
            tr = self._require_transport()
            raw = await tr.request(cmd_delete_gnr_gir(file_type, slot_id), Cmd.DELETE_GNR_GIR_RESULT, timeout=3.0)
            if not parse_delete_gnr_gir_result(raw):
                raise RuntimeError(f"Device refused to delete slot #{slot_id}")

            boot = self.state.boot_info
            max_cnt = (boot.gir_count if file_type == 1 else boot.gnr_count) if boot else 10
            updated = await self._load_common_files(tr, file_type, max_cnt)
            if file_type == 1:
                self.state.gir_files = updated
                self.state.gir_slots = {e.slot_id: e.name for e in updated if e.exists and e.name}
            else:
                self.state.gnr_files = updated
                self.state.gnr_slots = {e.slot_id: e.name for e in updated if e.exists and e.name}
            return updated

    # ------------------------------------------------------------------
    # Phase 3: Tools (Tuner 0x43/0x45, Drum 0x47/0x49, Looper 0x4D-0x54)
    # ------------------------------------------------------------------

    async def enter_page(self, page_id: int) -> bool:
        """Send CMD 0x41 to switch device tool page (0=Exit, 1=Drum, 2=Looper, 3=Tuner) and wait for CMD 0x42 ACK."""
        async with self._op_lock:
            tr = self._require_transport()
            try:
                ack = await tr.request(
                    cmd_enter_page(page_id),
                    Cmd.ENTER_TOOL_PAGE_ACK,
                    timeout=1.5,
                    retries=1,
                )
                return bool(ack[0]) if ack else True
            except TimeoutError:
                return False

    async def switch_drum(self, playing: bool) -> bool:
        """Start or stop drum machine via CMD 0x47."""
        async with self._op_lock:
            tr = self._require_transport()
            await tr.send_payload(cmd_switch_drum(1 if playing else 0))
            self.state.drum_playing = playing
            return playing

    async def send_looper_action(self, action: int) -> None:
        """Send CMD 0x4D looper transport command."""
        async with self._op_lock:
            tr = self._require_transport()
            await tr.send_payload(cmd_send_looper_action(action))

    async def refresh_looper_tracks(self) -> list[LooperTrackInfo]:
        """Request looper track list via CMD 0x53 -> 0x54."""
        async with self._op_lock:
            tr = self._require_transport()
            raw = await tr.request(
                cmd_get_looper_file_list(1, 5),
                Cmd.LOOPER_FILE_LIST,
                timeout=2.5,
            )
            tracks = parse_looper_file_list(raw)
            self.state.looper_tracks = tracks
            return tracks
