"""Thread-safe asyncio <-> Qt bridge for F15iDevice with debounced writes, transfers, and push events."""

from __future__ import annotations

import asyncio
from pathlib import Path
import threading
from typing import Any, Coroutine

from PySide6.QtCore import QObject, QTimer, Signal

from f15i_core.device import DeviceSnapshot, F15iDevice
from f15i_core.protocol import UsbTransferMode


class AsyncDeviceBridge(QObject):
    """Runs F15iDevice's asyncio event loop on a dedicated background thread and emits Qt signals."""

    connected_changed = Signal(bool, str)
    state_updated = Signal(object)            # DeviceSnapshot
    preset_updated = Signal(object)           # PresetData
    global_updated = Signal(object)           # GlobalParams
    status_message = Signal(str)
    error_occurred = Signal(str)
    busy_changed = Signal(bool)

    # Phase 3 signals: transfers & real-time hardware tools
    transfer_progress = Signal(int, int, str)  # current, total, label
    transfer_finished = Signal(str)            # completion message
    tuner_updated = Signal(object)             # TunerReading
    tool_page_updated = Signal(int)            # ToolPage from hardware CMD 0x43
    drum_state_updated = Signal(bool)          # playing
    looper_state_updated = Signal(object)      # LooperState
    looper_progress_updated = Signal(object)   # LooperProgress
    looper_tracks_updated = Signal(list)       # list[LooperTrackInfo]
    usb_transfer_lock_changed = Signal(bool)   # True = locked by external USB transfer

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.device = F15iDevice(on_push_event=self._on_device_push)

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="f15i-asyncio", daemon=True)
        self._thread.start()

        # Debounced pending real-time knob writes: (slot_pos, param_idx) -> latest_value
        self._pending_knobs: dict[tuple[int, int], int] = {}
        self._knob_timer = QTimer(self)
        self._knob_timer.setInterval(25)  # ~40 Hz max TX rate when dragging knobs smoothly
        self._knob_timer.setSingleShot(True)
        self._knob_timer.timeout.connect(self._flush_knobs)

        # Debounced pending mixer writes
        self._pending_mixer: dict[str, Any] = {}
        self._mixer_timer = QTimer(self)
        self._mixer_timer.setInterval(40)
        self._mixer_timer.setSingleShot(True)
        self._mixer_timer.timeout.connect(self._flush_mixer)

        # Lightweight background poll to keep PC UI in sync with physical controls on F15i
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1500)
        self._poll_timer.timeout.connect(self._on_poll_tick)
        self._poll_in_flight = False
        self._transfer_in_flight = False

        # Manage poll timer strictly on the Qt GUI thread
        self.connected_changed.connect(self._on_connected_for_poll)

    def _on_connected_for_poll(self, connected: bool, _label: str) -> None:
        if connected:
            if not self._poll_timer.isActive():
                self._poll_timer.start()
        else:
            self._poll_timer.stop()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def shutdown(self) -> None:
        self._poll_timer.stop()
        self._knob_timer.stop()
        self._mixer_timer.stop()
        if self._loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self.device.disconnect(), self._loop)
            try:
                fut.result(timeout=1.5)
            except Exception:
                pass
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def _on_device_push(self, kind: str, payload: Any) -> None:
        """Called from the asyncio thread when an unsolicited push frame arrives."""
        if kind == "global":
            self.global_updated.emit(payload)
        elif kind == "fx_slot":
            if self.device.state.active_preset is not None:
                self.preset_updated.emit(self.device.state.active_preset)
        elif kind == "tuner":
            self.tuner_updated.emit(payload)
        elif kind == "tool_page":
            self.tool_page_updated.emit(int(payload))
        elif kind == "drum":
            self.drum_state_updated.emit(bool(payload.playing))
        elif kind == "looper_state":
            self.looper_state_updated.emit(payload)
        elif kind == "looper_progress":
            self.looper_progress_updated.emit(payload)
        elif kind == "looper_list_changed":
            self.refresh_looper_tracks()
        elif kind == "common_files_changed":
            self.refresh_mnrs_lists()
        elif kind == "battery":
            self.state_updated.emit(self.device.state)
        elif kind == "usb_transfer":
            if payload == UsbTransferMode.ENTER_LOCK:
                self.usb_transfer_lock_changed.emit(True)
                self.status_message.emit("USB Transfer active on F15i — controls temporarily locked")
            elif payload == UsbTransferMode.EXIT_NO_CHANGE:
                self.usb_transfer_lock_changed.emit(False)
                self.status_message.emit("USB Transfer finished")
            elif payload == UsbTransferMode.EXIT_RESYNC:
                self.usb_transfer_lock_changed.emit(False)
                self.status_message.emit("USB Transfer changed device data — resyncing...")
                QTimer.singleShot(1000, self.refresh_all)

    def _submit(
        self,
        coro: Coroutine[Any, Any, Any],
        *,
        on_done: Any = None,
        show_busy: bool = False,
        silent_error: bool = False,
        is_transfer: bool = False,
    ) -> None:
        if show_busy:
            self.busy_changed.emit(True)
        if is_transfer:
            self._transfer_in_flight = True

        async def _runner() -> None:
            try:
                res = await coro
                if on_done is not None:
                    on_done(res)
            except Exception as exc:
                if not silent_error:
                    self.error_occurred.emit(str(exc))
            finally:
                if is_transfer:
                    self._transfer_in_flight = False
                if show_busy:
                    self.busy_changed.emit(False)

        asyncio.run_coroutine_threadsafe(_runner(), self._loop)

    # ------------------------------------------------------------------
    # Connection & full sync
    # ------------------------------------------------------------------

    def connect_auto(self) -> None:
        self.status_message.emit("Searching for MOOER F15i (USB-C HID / BLE)...")

        def _ok(snap: DeviceSnapshot) -> None:
            self.connected_changed.emit(True, snap.transport_label)
            self.state_updated.emit(snap)
            self.status_message.emit(f"Connected via {snap.transport_label}")

        self._submit(self.device.connect_auto(), on_done=_ok, show_busy=True)

    def connect_usb(self) -> None:
        self.status_message.emit("Connecting to MOOER F15i via USB-C HID...")

        def _ok(snap: DeviceSnapshot) -> None:
            self.connected_changed.emit(True, snap.transport_label)
            self.state_updated.emit(snap)
            self.status_message.emit(f"Connected via {snap.transport_label}")

        self._submit(self.device.connect_usb(), on_done=_ok, show_busy=True)

    def connect_ble(self) -> None:
        self.status_message.emit("Scanning for MOOER F15i via Bluetooth LE...")

        def _ok(snap: DeviceSnapshot) -> None:
            self.connected_changed.emit(True, snap.transport_label)
            self.state_updated.emit(snap)
            self.status_message.emit(f"Connected via {snap.transport_label}")

        self._submit(self.device.connect_ble_auto(), on_done=_ok, show_busy=True)

    def connect_mock(self) -> None:
        self.status_message.emit("Starting offline MOOER F15i Demo Emulator...")

        def _ok(snap: DeviceSnapshot) -> None:
            self.connected_changed.emit(True, snap.transport_label)
            self.state_updated.emit(snap)
            self.status_message.emit(f"Connected via {snap.transport_label}")

        self._submit(self.device.connect_mock(), on_done=_ok, show_busy=True)

    def disconnect_device(self) -> None:
        self._poll_timer.stop()
        self._pending_knobs.clear()
        self._pending_mixer.clear()

        def _ok(_res: Any) -> None:
            self.connected_changed.emit(False, "Disconnected")
            self.state_updated.emit(self.device.state)
            self.status_message.emit("Disconnected")

        self._submit(self.device.disconnect(), on_done=_ok, show_busy=False)

    def refresh_all(self) -> None:
        if not self.device.is_connected:
            return
        self.status_message.emit("Syncing presets and parameters from F15i...")

        def _ok(snap: DeviceSnapshot) -> None:
            self.state_updated.emit(snap)
            self.status_message.emit("Synced with F15i")

        self._submit(self.device.sync_all(), on_done=_ok, show_busy=True)

    # ------------------------------------------------------------------
    # Presets
    # ------------------------------------------------------------------

    def select_preset(self, preset_id: int) -> None:
        if not self.device.is_connected:
            return
        self._pending_knobs.clear()
        self.status_message.emit(f"Loading preset #{preset_id:02d}...")

        def _ok(preset: Any) -> None:
            self.preset_updated.emit(preset)
            if self.device.state.global_params is not None:
                self.global_updated.emit(self.device.state.global_params)
            self.status_message.emit(f"Loaded preset #{preset.preset_id:02d}: {preset.name}")

        self._submit(self.device.select_preset(preset_id), on_done=_ok, show_busy=True)

    def save_preset(self, slot_id: int, name: str) -> None:
        if not self.device.is_connected:
            return
        self.status_message.emit(f"Saving preset to #{slot_id:02d} ({name})...")

        def _ok(_ack: Any) -> None:
            self.state_updated.emit(self.device.state)
            self.status_message.emit(f"Saved preset #{slot_id:02d}: {name}")

        self._submit(self.device.save_preset(slot_id, name), on_done=_ok, show_busy=True)

    # ------------------------------------------------------------------
    # Phase 3: Preset Export / Import (`.preset` binary & `.f15preset.json`)
    # ------------------------------------------------------------------

    def export_preset_to_file(self, path: str) -> None:
        if not self.device.is_connected:
            return
        target = Path(path)
        if target.suffix.lower() == ".json":
            try:
                text = self.device.export_preset_json()
                target.write_text(text, encoding="utf-8")
                self.transfer_finished.emit(f"Exported JSON preset to {target.name}")
                self.status_message.emit(f"Exported JSON preset: {target.name}")
            except Exception as exc:
                self.error_occurred.emit(str(exc))
            return

        self.status_message.emit(f"Exporting binary preset to {target.name}...")

        def _prog(cur: int, total: int) -> None:
            self.transfer_progress.emit(cur, total, f"Exporting preset ({cur}/{total})")

        async def _job() -> str:
            blob = await self.device.export_preset_binary(progress_cb=_prog)
            target.write_bytes(blob)
            return f"Exported binary preset ({len(blob)} B) to {target.name}"

        def _ok(msg: str) -> None:
            self.transfer_finished.emit(msg)
            self.status_message.emit(msg)

        self._submit(_job(), on_done=_ok, show_busy=True, is_transfer=True)

    def import_preset_from_file(self, path: str) -> None:
        if not self.device.is_connected:
            return
        source = Path(path)
        self._pending_knobs.clear()
        self.status_message.emit(f"Importing preset from {source.name}...")

        def _prog(cur: int, total: int) -> None:
            self.transfer_progress.emit(cur, total, f"Importing preset ({cur}/{total})")

        async def _job() -> Any:
            if source.suffix.lower() == ".json":
                text = source.read_text(encoding="utf-8")
                return await self.device.import_preset_json(text, progress_cb=_prog)
            blob = source.read_bytes()
            return await self.device.import_preset_binary(blob, progress_cb=_prog)

        def _ok(preset: Any) -> None:
            self.preset_updated.emit(preset)
            msg = f"Imported preset from {source.name} into active buffer (click Save Preset to persist)"
            self.transfer_finished.emit(msg)
            self.status_message.emit(msg)

        self._submit(_job(), on_done=_ok, show_busy=True, is_transfer=True)

    # ------------------------------------------------------------------
    # Phase 3: MNRS Manager (GNR=2, GIR=1)
    # ------------------------------------------------------------------

    def refresh_mnrs_lists(self) -> None:
        if not self.device.is_connected:
            return
        self.status_message.emit("Refreshing GNR/GIR slots from F15i...")

        def _ok(_res: Any) -> None:
            self.state_updated.emit(self.device.state)
            self.status_message.emit("Refreshed GNR/GIR slot tables")

        self._submit(self.device.refresh_mnrs_lists(), on_done=_ok, show_busy=True)

    def upload_mnrs_file(self, file_type: int, slot_id: int, path: str) -> None:
        if not self.device.is_connected:
            return
        source = Path(path)
        kind = "GIR" if file_type == 1 else "GNR"
        self.status_message.emit(f"Uploading {kind} #{slot_id}: {source.name}...")

        def _prog(cur: int, total: int) -> None:
            self.transfer_progress.emit(cur, total, f"Uploading {kind} #{slot_id} ({cur}/{total})")

        async def _job() -> str:
            raw = source.read_bytes()
            await self.device.upload_mnrs_file(file_type, slot_id, source.name, raw, progress_cb=_prog)
            return f"Uploaded {source.name} ({len(raw)} B) to {kind} slot #{slot_id}"

        def _ok(msg: str) -> None:
            self.state_updated.emit(self.device.state)
            self.transfer_finished.emit(msg)
            self.status_message.emit(msg)

        self._submit(_job(), on_done=_ok, show_busy=True, is_transfer=True)

    def download_mnrs_file(self, file_type: int, slot_id: int, dest_path: str) -> None:
        if not self.device.is_connected:
            return
        dest = Path(dest_path)
        kind = "GIR" if file_type == 1 else "GNR"
        self.status_message.emit(f"Downloading {kind} #{slot_id}...")

        def _prog(cur: int, total: int) -> None:
            self.transfer_progress.emit(cur, total, f"Downloading {kind} #{slot_id} ({cur}/{total})")

        async def _job() -> str:
            _fname, raw = await self.device.download_mnrs_file(file_type, slot_id, progress_cb=_prog)
            dest.write_bytes(raw)
            return f"Downloaded {kind} #{slot_id} ({len(raw)} B) to {dest.name}"

        def _ok(msg: str) -> None:
            self.transfer_finished.emit(msg)
            self.status_message.emit(msg)

        self._submit(_job(), on_done=_ok, show_busy=True, is_transfer=True)

    def delete_mnrs_file(self, file_type: int, slot_id: int) -> None:
        if not self.device.is_connected:
            return
        kind = "GIR" if file_type == 1 else "GNR"
        self.status_message.emit(f"Deleting {kind} slot #{slot_id}...")

        def _ok(_res: Any) -> None:
            self.state_updated.emit(self.device.state)
            self.status_message.emit(f"Deleted {kind} slot #{slot_id}")

        self._submit(self.device.delete_mnrs_file(file_type, slot_id), on_done=_ok, show_busy=True)

    # ------------------------------------------------------------------
    # Real-time FX control & chain editing
    # ------------------------------------------------------------------

    def set_fx_enabled(self, pos_1based: int, enabled: bool) -> None:
        if not self.device.is_connected:
            return

        def _ok(_slot: Any) -> None:
            if self.device.state.active_preset is not None:
                self.preset_updated.emit(self.device.state.active_preset)

        self._submit(self.device.set_fx_enabled(pos_1based, enabled), on_done=_ok)

    def set_fx_param(self, pos_1based: int, param_idx: int, value: int) -> None:
        if not self.device.is_connected:
            return
        self._pending_knobs[(pos_1based, param_idx)] = value
        if not self._knob_timer.isActive():
            self._knob_timer.start()

    def _flush_knobs(self) -> None:
        if not self._pending_knobs or not self.device.is_connected:
            return
        batch = list(self._pending_knobs.items())
        self._pending_knobs.clear()

        async def _send_batch() -> None:
            for (pos, pidx), val in batch:
                try:
                    await self.device.set_fx_param(pos, pidx, val)
                except (OSError, TimeoutError) as exc:
                    self._pending_knobs.clear()
                    await self.device.disconnect()
                    self.connected_changed.emit(False, "Disconnected")
                    self.state_updated.emit(self.device.state)
                    raise RuntimeError(f"Connection lost while sending parameter: {exc}") from exc

        self._submit(_send_batch())

    def replace_fx(self, pos_1based: int, fx_type: int, mode: int) -> None:
        if not self.device.is_connected:
            return
        self._pending_knobs.clear()
        self.status_message.emit(f"Changing model on slot #{pos_1based}...")

        def _ok(preset: Any) -> None:
            self.preset_updated.emit(preset)
            self.status_message.emit(f"Updated slot #{pos_1based}")

        self._submit(self.device.replace_fx(pos_1based, fx_type, mode), on_done=_ok, show_busy=True)

    def add_fx(self, pos_1based: int, fx_type: int, mode: int) -> None:
        if not self.device.is_connected:
            return
        self._pending_knobs.clear()
        self.status_message.emit(f"Adding effect at slot #{pos_1based}...")

        def _ok(preset: Any) -> None:
            self.preset_updated.emit(preset)
            self.status_message.emit(f"Added effect at slot #{pos_1based}")

        self._submit(self.device.add_fx(pos_1based, fx_type, mode), on_done=_ok, show_busy=True)

    def delete_fx(self, pos_1based: int) -> None:
        if not self.device.is_connected:
            return
        self._pending_knobs.clear()
        self.status_message.emit(f"Removing slot #{pos_1based}...")

        def _ok(preset: Any) -> None:
            self.preset_updated.emit(preset)
            self.status_message.emit(f"Removed slot #{pos_1based}")

        self._submit(self.device.delete_fx(pos_1based), on_done=_ok, show_busy=True)

    def move_fx(self, from_1based: int, to_1based: int) -> None:
        if not self.device.is_connected or from_1based == to_1based:
            return
        self._pending_knobs.clear()
        self.status_message.emit(f"Moving slot #{from_1based} -> #{to_1based}...")

        def _ok(preset: Any) -> None:
            self.preset_updated.emit(preset)
            self.status_message.emit(f"Moved slot #{from_1based} -> #{to_1based}")

        self._submit(self.device.move_fx(from_1based, to_1based), on_done=_ok, show_busy=True)

    # ------------------------------------------------------------------
    # Global Mixer, Global EQ, Bluetooth Rename, Language, Factory EQ
    # ------------------------------------------------------------------

    def set_global_mixer(self, **kwargs: Any) -> None:
        if not self.device.is_connected:
            return
        self._pending_mixer.update(kwargs)
        if not self._mixer_timer.isActive():
            self._mixer_timer.start()

    def _flush_mixer(self) -> None:
        if not self._pending_mixer or not self.device.is_connected:
            return
        payload = dict(self._pending_mixer)
        self._pending_mixer.clear()

        def _ok(gp: Any) -> None:
            self.global_updated.emit(gp)

        self._submit(self.device.set_global_mixer(**payload), on_done=_ok)

    def reset_factory_eq(self) -> None:
        if not self.device.is_connected:
            return
        self.status_message.emit("Resetting Global EQ to factory defaults...")

        def _ok(gp: Any) -> None:
            self.global_updated.emit(gp)
            self.status_message.emit("Global EQ restored to factory defaults")

        self._submit(self.device.reset_factory_eq(), on_done=_ok, show_busy=True)

    # ------------------------------------------------------------------
    # Phase 3: Tools (Tuner, Drum Machine, Looper)
    # ------------------------------------------------------------------

    def enter_page(self, page_id: int) -> None:
        if not self.device.is_connected:
            return
        names = {0: "Main", 1: "Drum Machine", 2: "Tuner", 3: "Looper"}
        label = names.get(page_id, f"Page {page_id}")

        def _ok(ack: bool) -> None:
            if ack:
                self.status_message.emit(f"Switched F15i mode -> {label}")

        self._submit(self.device.enter_page(page_id), on_done=_ok)

    def switch_drum(self, playing: bool) -> None:
        if not self.device.is_connected:
            return

        def _ok(state: bool) -> None:
            self.drum_state_updated.emit(state)
            self.status_message.emit("Drum machine playing" if state else "Drum machine stopped")

        self._submit(self.device.switch_drum(playing), on_done=_ok)

    def send_looper_action(self, action: int) -> None:
        if not self.device.is_connected:
            return
        self._submit(self.device.send_looper_action(action))

    def refresh_looper_tracks(self) -> None:
        if not self.device.is_connected:
            return

        def _ok(tracks: list[Any]) -> None:
            self.looper_tracks_updated.emit(tracks)

        self._submit(self.device.refresh_looper_tracks(), on_done=_ok, silent_error=True)

    # ------------------------------------------------------------------
    # Background sync poll
    # ------------------------------------------------------------------

    def _on_poll_tick(self) -> None:
        if (
            not self.device.is_connected
            or self._poll_in_flight
            or self._transfer_in_flight
            or self._pending_knobs
            or self._pending_mixer
        ):
            return
        self._poll_in_flight = True

        async def _poll() -> tuple[bool, bool]:
            try:
                return await self.device.poll_status()
            finally:
                self._poll_in_flight = False

        def _ok(changed: tuple[bool, bool]) -> None:
            global_changed, preset_changed = changed
            if preset_changed or global_changed:
                self.state_updated.emit(self.device.state)

        self._submit(_poll(), on_done=_ok, silent_error=True)
