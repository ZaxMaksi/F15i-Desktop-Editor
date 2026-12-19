"""Thread-safe asyncio <-> Qt bridge for F15iDevice with debounced real-time parameter writes."""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Coroutine

from PySide6.QtCore import QObject, QTimer, Signal

from f15i_core.device import DeviceSnapshot, F15iDevice


class AsyncDeviceBridge(QObject):
    """Runs F15iDevice's asyncio event loop on a dedicated background thread and emits Qt signals."""

    connected_changed = Signal(bool, str)
    state_updated = Signal(object)      # DeviceSnapshot
    preset_updated = Signal(object)     # PresetData
    global_updated = Signal(object)     # GlobalParams
    status_message = Signal(str)
    error_occurred = Signal(str)
    busy_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.device = F15iDevice()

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

    def _submit(
        self,
        coro: Coroutine[Any, Any, Any],
        *,
        on_done: Any = None,
        show_busy: bool = False,
        silent_error: bool = False,
    ) -> None:
        if show_busy:
            self.busy_changed.emit(True)

        async def _runner() -> None:
            try:
                res = await coro
                if on_done is not None:
                    on_done(res)
            except Exception as exc:
                if not silent_error:
                    self.error_occurred.emit(str(exc))
            finally:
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
            QTimer.singleShot(0, self._poll_timer.start)

        self._submit(self.device.connect_auto(), on_done=_ok, show_busy=True)

    def connect_usb(self) -> None:
        self.status_message.emit("Connecting to MOOER F15i via USB-C HID...")

        def _ok(snap: DeviceSnapshot) -> None:
            self.connected_changed.emit(True, snap.transport_label)
            self.state_updated.emit(snap)
            self.status_message.emit(f"Connected via {snap.transport_label}")
            QTimer.singleShot(0, self._poll_timer.start)

        self._submit(self.device.connect_usb(), on_done=_ok, show_busy=True)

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
        if not self.device.is_connected:
            return
        self._pending_knobs.clear()
        self.status_message.emit(f"Moving slot #{from_1based} -> #{to_1based}...")

        def _ok(preset: Any) -> None:
            self.preset_updated.emit(preset)
            self.status_message.emit(f"Moved slot #{from_1based} -> #{to_1based}")

        self._submit(self.device.move_fx(from_1based, to_1based), on_done=_ok, show_busy=True)

    # ------------------------------------------------------------------
    # Global Mixer & EQ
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

    # ------------------------------------------------------------------
    # Background sync poll
    # ------------------------------------------------------------------

    def _on_poll_tick(self) -> None:
        if (
            not self.device.is_connected
            or self._poll_in_flight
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
