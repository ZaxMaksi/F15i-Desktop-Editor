"""High-level async device controller for MOOER F15i (USB HID + BLE GATT)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from .catalog import resolve_fx_model
from .protocol import (
    BatteryInfo,
    BootInfo,
    Cmd,
    CommonFileEntry,
    FxSlot,
    GlobalParams,
    PresetData,
    cmd_fx_add,
    cmd_fx_delete,
    cmd_fx_move,
    cmd_fx_replace,
    cmd_get_battery_info,
    cmd_get_common_file_list,
    cmd_get_device_info,
    cmd_get_fx_params,
    cmd_get_global_params,
    cmd_get_preset_names,
    cmd_get_preset_params,
    cmd_save_preset,
    cmd_set_fx_params,
    cmd_set_global_params,
    parse_battery,
    parse_boot_info,
    parse_common_file_list,
    parse_current_fx_params,
    parse_global_params,
    parse_preset_data,
    parse_preset_names,
)
from .transport import BleTransport, scan_ble_devices
from .usb_hid import UsbHidTransport, scan_usb_devices


@dataclass
class DeviceSnapshot:
    """Immutable-style summary of current device state for UI consumption."""

    connected: bool = False
    transport_label: str = "Disconnected"
    boot_info: BootInfo | None = None
    battery: BatteryInfo | None = None
    global_params: GlobalParams | None = None
    preset_names: dict[int, str] = field(default_factory=dict)
    active_preset: PresetData | None = None
    gnr_slots: dict[int, str] = field(default_factory=dict)
    gir_slots: dict[int, str] = field(default_factory=dict)


class F15iDevice:
    """High-level async controller wrapping UsbHidTransport / BleTransport with full state sync."""

    def __init__(self) -> None:
        self._transport: UsbHidTransport | BleTransport | None = None
        self._op_lock = asyncio.Lock()
        self._fx_action_seq = 0
        self.state = DeviceSnapshot()

    @property
    def is_connected(self) -> bool:
        return self._transport is not None and self.state.connected

    @property
    def crc_errors(self) -> int:
        return self._transport.crc_errors if self._transport is not None else 0

    def _next_seq(self) -> int:
        seq = self._fx_action_seq
        self._fx_action_seq = (self._fx_action_seq + 1) % 50
        return seq

    async def connect_auto(self, ble_timeout: float = 5.0) -> DeviceSnapshot:
        """Connect via USB-C HID first if present, otherwise scan and connect via BLE."""
        usb_devs = scan_usb_devices()
        if usb_devs:
            return await self.connect_usb()
        ble_devs = await scan_ble_devices(timeout=ble_timeout, f15i_only=True)
        if ble_devs:
            return await self.connect_ble(ble_devs[0].address, ble_devs[0].name)
        raise RuntimeError(
            "No MOOER F15i found over USB-C HID or Bluetooth.\n"
            "Connect F15i via USB-C data cable and power it on."
        )

    async def connect_usb(self) -> DeviceSnapshot:
        await self.disconnect()
        tr = UsbHidTransport()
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

    async def connect_ble(self, address: str, name: str = "F15i") -> DeviceSnapshot:
        await self.disconnect()
        tr = BleTransport(address=address)
        await tr.connect()
        self._transport = tr
        self.state = DeviceSnapshot(connected=True, transport_label=f"BLE ({name})")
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

    def _require_transport(self) -> UsbHidTransport | BleTransport:
        if self._transport is None or not self.state.connected:
            raise RuntimeError("Not connected to MOOER F15i")
        return self._transport

    async def sync_all(self) -> DeviceSnapshot:
        """Full handshake and state hydration: BootInfo, Battery, GlobalParams, 80 presets, GNR/GIR, active preset."""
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

            # Load custom GIR (type=1) and GNR (type=2) slot names
            self.state.gir_slots = await self._load_custom_slots(tr, 1, boot.gir_count)
            self.state.gnr_slots = await self._load_custom_slots(tr, 2, boot.gnr_count)

            # Load active preset chain
            active_id = gp.current_preset_id or 1
            raw_preset = await tr.request(cmd_get_preset_params(active_id), Cmd.PRESET_PARAMS)
            self.state.active_preset = parse_preset_data(raw_preset)
            return self.state

    async def _load_custom_slots(
        self,
        tr: UsbHidTransport | BleTransport,
        file_type: int,
        max_count: int,
    ) -> dict[int, str]:
        if max_count <= 0:
            return {}
        try:
            raw = await tr.request(
                cmd_get_common_file_list(file_type, 1, min(15, max_count)),
                Cmd.COMMON_FILE_LIST,
                timeout=2.5,
            )
            entries: list[CommonFileEntry] = parse_common_file_list(raw)[:max_count]
            return {e.slot_id: e.name for e in entries if e.exists and e.name}
        except TimeoutError:
            return {}

    async def poll_status(self) -> tuple[bool, bool]:
        """Lightweight periodic poll (Battery + GlobalParams).

        Returns `(global_changed, preset_changed)` so GUI only redraws when hardware state actually changed.
        """
        async with self._op_lock:
            tr = self._require_transport()
            global_changed = False
            preset_changed = False

            try:
                new_batt = parse_battery(await tr.request(cmd_get_battery_info(), Cmd.BATTERY_INFO, timeout=1.5, retries=1))
                if self.state.battery != new_batt:
                    self.state.battery = new_batt
                    global_changed = True
            except TimeoutError:
                pass

            prev_gp = self.state.global_params
            new_gp = parse_global_params(await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS, timeout=1.5, retries=1))
            if prev_gp is None or bytes(prev_gp.raw) != bytes(new_gp.raw):
                global_changed = True
            self.state.global_params = new_gp

            active_id = new_gp.current_preset_id or 1
            cur_preset = self.state.active_preset
            if cur_preset is None or cur_preset.preset_id != active_id:
                raw_preset = await tr.request(cmd_get_preset_params(active_id), Cmd.PRESET_PARAMS, timeout=2.0, retries=2)
                self.state.active_preset = parse_preset_data(raw_preset)
                preset_changed = True

            return global_changed, preset_changed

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
        clean_name = name.strip() or f"Preset {slot_id}"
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

            # Defense-in-depth: strictly clamp to the model's valid hardware parameter range
            # (out-of-bounds values like AMP Bass > 100 can crash the F15i DSP!)
            model = resolve_fx_model(
                slot.fx_type,
                slot.mode,
                gnr_names=self.state.gnr_slots,
                gir_names=self.state.gir_slots,
            )
            if 0 <= param_idx < len(model.params):
                pspec = model.params[param_idx]
                safe_val = max(pspec.min_val, min(pspec.max_val, int(value)))
            else:
                safe_val = max(0, min(100, int(value)))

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
    ) -> GlobalParams:
        """Read-Modify-Write mixer & global EQ parameters via CMD 0x13."""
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
            await tr.send_payload(cmd_set_global_params(gp.raw))
            return gp
