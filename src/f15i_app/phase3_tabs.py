"""Phase 3 PySide6 UI tabs: MNRS Manager (GNR/GIR) and Tools (Tuner, Drum Machine, Looper)."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from f15i_core.device import DeviceSnapshot
from f15i_core.protocol import (
    METRONOME_LABELS,
    CommonFileEntry,
    GlobalParams,
    LooperProgress,
    LooperState,
    LooperTrackInfo,
    ToolPage,
    TunerReading,
)

from .audio_tuner import UsbAudioTuner
from .bridge import AsyncDeviceBridge
from .widgets import TunerGaugeWidget


def _fmt_size(nbytes: int) -> str:
    if nbytes <= 0:
        return "—"
    if nbytes >= 1024:
        return f"{nbytes / 1024:.1f} KB"
    return f"{nbytes} B"


def _fmt_ms(ms: int) -> str:
    if ms <= 0:
        return "00:00.0"
    sec = ms / 1000.0
    mins = int(sec // 60)
    rem = sec - mins * 60
    return f"{mins:02d}:{rem:04.1f}"


class MnrsManagerTab(QWidget):
    """MNRS GNR (AMP) & GIR (CAB/IR) slot manager using CMD 0x61-0x64, 0x65, 0x70."""

    def __init__(self, bridge: AsyncDeviceBridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._connected = False
        self._gnr_entries: list[CommonFileEntry] = []
        self._gir_entries: list[CommonFileEntry] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 8, 0, 0)
        root.setSpacing(10)

        # Header / Refresh & Progress bar
        hdr = QHBoxLayout()
        lbl_info = QLabel(
            "Manage custom MNRS Amp Captures (.gnr) and Cabinet Impulse Responses (.gir) in 400-byte chunks."
        )
        lbl_info.setStyleSheet("color: #94A3B8; font-size: 12px;")
        self._btn_refresh = QPushButton("Refresh Slots")
        self._btn_refresh.clicked.connect(self.bridge.refresh_mnrs_lists)
        hdr.addWidget(lbl_info)
        hdr.addStretch()
        hdr.addWidget(self._btn_refresh)
        root.addLayout(hdr)

        self._progress = QProgressBar()
        self._progress.setVisible(False)
        self._progress.setFixedHeight(18)
        self._progress.setStyleSheet(
            "QProgressBar { background-color: #1A1F2B; border: 1px solid #303746; border-radius: 5px; "
            "text-align: center; font-size: 11px; color: #F8FAFC; } "
            "QProgressBar::chunk { background-color: #2563EB; border-radius: 4px; }"
        )
        root.addWidget(self._progress)

        # Two side-by-side panels: GNR (type=2) & GIR (type=1)
        row = QHBoxLayout()
        row.setSpacing(12)

        gnr_grp, self._gnr_table, self._gnr_btns = self._build_slot_group(
            "GNR Amp Models (MNRS · AMP slots)",
            file_type=2,
            ext_filter="MOOER GNR Files (*.gnr);;All Files (*.*)",
        )
        gir_grp, self._gir_table, self._gir_btns = self._build_slot_group(
            "GIR Cabinet IRs (CAB slots)",
            file_type=1,
            ext_filter="MOOER GIR / IR Files (*.gir *.wav);;All Files (*.*)",
        )

        row.addWidget(gnr_grp, 1)
        row.addWidget(gir_grp, 1)
        root.addLayout(row, 1)

        self.set_connected(False)

    def _build_slot_group(
        self,
        title: str,
        *,
        file_type: int,
        ext_filter: str,
    ) -> tuple[QGroupBox, QTableWidget, list[QPushButton]]:
        grp = QGroupBox(title)
        lay = QVBoxLayout(grp)
        lay.setSpacing(8)

        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Slot", "Status", "Name", "Size"])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.setStyleSheet(
            "QTableWidget { background-color: #13161E; border: 1px solid #242936; border-radius: 6px; "
            "gridline-color: #1F2430; } "
            "QHeaderView::section { background-color: #1B202C; color: #94A3B8; padding: 5px; "
            "border: none; border-bottom: 1px solid #242936; font-weight: 700; font-size: 11px; }"
        )
        hh = table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(table, 1)

        btn_row = QHBoxLayout()
        btn_upload = QPushButton("Upload...")
        btn_upload.setObjectName("PrimaryBtn")
        btn_download = QPushButton("Download...")
        btn_delete = QPushButton("Delete")
        btn_delete.setObjectName("DangerBtn")

        btn_upload.clicked.connect(lambda: self._on_upload(file_type, table, ext_filter))
        btn_download.clicked.connect(lambda: self._on_download(file_type, table, ext_filter))
        btn_delete.clicked.connect(lambda: self._on_delete(file_type, table))

        btn_row.addWidget(btn_upload)
        btn_row.addWidget(btn_download)
        btn_row.addStretch()
        btn_row.addWidget(btn_delete)
        lay.addLayout(btn_row)

        return grp, table, [btn_upload, btn_download, btn_delete]

    def set_connected(self, connected: bool) -> None:
        self._connected = connected
        self._btn_refresh.setEnabled(connected)
        for btn in (*self._gnr_btns, *self._gir_btns):
            btn.setEnabled(connected)

    def update_from_snapshot(self, snap: DeviceSnapshot) -> None:
        gnr_cnt = snap.boot_info.gnr_count if snap.boot_info else 10
        gir_cnt = snap.boot_info.gir_count if snap.boot_info else 10
        self._gnr_entries = self._normalize_entries(snap.gnr_files, 2, gnr_cnt)
        self._gir_entries = self._normalize_entries(snap.gir_files, 1, gir_cnt)
        self._populate_table(self._gnr_table, self._gnr_entries)
        self._populate_table(self._gir_table, self._gir_entries)

    def _normalize_entries(
        self,
        entries: list[CommonFileEntry],
        file_type: int,
        count: int,
    ) -> list[CommonFileEntry]:
        by_slot = {e.slot_id: e for e in entries}
        return [
            by_slot.get(sid, CommonFileEntry(file_type=file_type, slot_id=sid, exists=False, flag=0, name="", file_size=0))
            for sid in range(1, max(1, count) + 1)
        ]

    def _populate_table(self, table: QTableWidget, entries: list[CommonFileEntry]) -> None:
        prev_row = table.currentRow()
        table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            item_slot = QTableWidgetItem(f"#{entry.slot_id:02d}")
            item_slot.setData(Qt.ItemDataRole.UserRole, entry.slot_id)
            item_status = QTableWidgetItem("Loaded" if entry.exists else "Empty")
            item_name = QTableWidgetItem(entry.name if entry.exists else "(empty slot)")
            item_size = QTableWidgetItem(_fmt_size(entry.file_size) if entry.exists else "—")
            if not entry.exists:
                for it in (item_status, item_name, item_size):
                    it.setForeground(Qt.GlobalColor.gray)
            table.setItem(row, 0, item_slot)
            table.setItem(row, 1, item_status)
            table.setItem(row, 2, item_name)
            table.setItem(row, 3, item_size)
        if 0 <= prev_row < len(entries):
            table.selectRow(prev_row)
        elif entries:
            table.selectRow(0)

    def _selected_entry(self, file_type: int, table: QTableWidget) -> CommonFileEntry | None:
        row = table.currentRow()
        entries = self._gnr_entries if file_type == 2 else self._gir_entries
        if 0 <= row < len(entries):
            return entries[row]
        return None

    def _on_upload(self, file_type: int, table: QTableWidget, ext_filter: str) -> None:
        entry = self._selected_entry(file_type, table)
        if entry is None:
            QMessageBox.information(self, "MNRS Manager", "Select a target slot first.")
            return
        kind = "GNR" if file_type == 2 else "GIR"
        path, _ = QFileDialog.getOpenFileName(self, f"Upload {kind} to Slot #{entry.slot_id}", "", ext_filter)
        if path:
            self.bridge.upload_mnrs_file(file_type, entry.slot_id, path)

    def _on_download(self, file_type: int, table: QTableWidget, ext_filter: str) -> None:
        entry = self._selected_entry(file_type, table)
        if entry is None or not entry.exists:
            QMessageBox.information(self, "MNRS Manager", "Select an occupied slot to download.")
            return
        ext = ".gnr" if file_type == 2 else ".gir"
        default_name = entry.name if entry.name.lower().endswith(ext) else f"{entry.name or f'slot_{entry.slot_id}'}{ext}"
        path, _ = QFileDialog.getSaveFileName(self, f"Save Slot #{entry.slot_id}", default_name, ext_filter)
        if path:
            self.bridge.download_mnrs_file(file_type, entry.slot_id, path)

    def _on_delete(self, file_type: int, table: QTableWidget) -> None:
        entry = self._selected_entry(file_type, table)
        if entry is None or not entry.exists:
            QMessageBox.information(self, "MNRS Manager", "Select an occupied slot to delete.")
            return
        kind = "GNR" if file_type == 2 else "GIR"
        ans = QMessageBox.question(
            self,
            f"Delete {kind} Slot",
            f"Delete {kind} slot #{entry.slot_id} ({entry.name}) from MOOER F15i?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.bridge.delete_mnrs_file(file_type, entry.slot_id)

    def set_progress(self, current: int, total: int, label: str) -> None:
        self._progress.setVisible(True)
        self._progress.setMaximum(max(1, total))
        self._progress.setValue(min(current, total))
        self._progress.setFormat(f"{label}  (%p%)")

    def clear_progress(self) -> None:
        self._progress.setVisible(False)


class ToolsTab(QWidget):
    """Chromatic Tuner (0x41/0x45), Drum Machine (0x47/0x49/BPM/Vol/70 patterns), and Looper (0x4D-0x54)."""

    def __init__(self, bridge: AsyncDeviceBridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._tuner_enabled = False
        self._drum_playing = False
        self._suppress_controls = False
        self._tap_times: list[float] = []
        self._drum_patterns: list[CommonFileEntry] = []
        self._active_drum_pattern: int = 1
        self._last_hw_tuner_ts: float = 0.0

        self._audio_tuner = UsbAudioTuner(self)
        self._audio_tuner.reading_ready.connect(self._on_audio_tuner_reading)
        self._audio_tuner.status_changed.connect(self._on_audio_tuner_status)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 8, 0, 0)
        root.setSpacing(12)

        top_row = QHBoxLayout()
        top_row.setSpacing(12)
        top_row.addWidget(self._build_tuner_group(), 1)
        top_row.addWidget(self._build_drum_group(), 1)
        root.addLayout(top_row, 1)

        root.addWidget(self._build_looper_group(), 1)

        self.set_connected(False)

    def _build_tuner_group(self) -> QGroupBox:
        grp = QGroupBox("Chromatic Tuner (CMD 0x41 / 0x45)")
        lay = QVBoxLayout(grp)
        lay.setSpacing(10)

        self._tuner_gauge = TunerGaugeWidget()
        lay.addWidget(self._tuner_gauge, 1)

        self._lbl_tuner_source = QLabel("Tuner idle — click Enable Tuner Mode")
        self._lbl_tuner_source.setStyleSheet("color: #64748B; font-size: 11px;")
        lay.addWidget(self._lbl_tuner_source)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)
        self._btn_tuner_toggle = QPushButton("Enable Tuner Mode")
        self._btn_tuner_toggle.setObjectName("PrimaryBtn")
        self._btn_tuner_toggle.clicked.connect(self._on_toggle_tuner)

        lbl_ref = QLabel("A4:")
        self._spn_tuner_ref = QSpinBox()
        self._spn_tuner_ref.setRange(430, 445)
        self._spn_tuner_ref.setValue(440)
        self._spn_tuner_ref.setSuffix(" Hz")
        self._spn_tuner_ref.valueChanged.connect(self._on_tuner_ref_changed)

        self._cmb_tuner_mode = QComboBox()
        self._cmb_tuner_mode.addItem("Bypass", 1)
        self._cmb_tuner_mode.addItem("Mute", 2)
        self._cmb_tuner_mode.currentIndexChanged.connect(self._on_tuner_mode_changed)

        ctrl.addWidget(self._btn_tuner_toggle)
        ctrl.addStretch()
        ctrl.addWidget(lbl_ref)
        ctrl.addWidget(self._spn_tuner_ref)
        ctrl.addWidget(self._cmb_tuner_mode)
        lay.addLayout(ctrl)
        return grp

    def _build_drum_group(self) -> QGroupBox:
        grp = QGroupBox("Drum Machine (CMD 0x47 / 0x49 · 60 Grooves + 10 Metronomes)")
        lay = QVBoxLayout(grp)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self._btn_drum_play = QPushButton("Play Drums")
        self._btn_drum_play.setObjectName("PrimaryBtn")
        self._btn_drum_play.clicked.connect(self._on_toggle_drum)

        self._lbl_bpm = QLabel("BPM:")
        self._spn_bpm = QSpinBox()
        self._spn_bpm.setRange(40, 260)
        self._spn_bpm.setValue(120)
        self._spn_bpm.valueChanged.connect(self._on_bpm_spin_changed)

        self._sld_bpm = QSlider(Qt.Orientation.Horizontal)
        self._sld_bpm.setRange(40, 260)
        self._sld_bpm.setValue(120)
        self._sld_bpm.valueChanged.connect(self._on_bpm_slider_changed)

        self._btn_tap = QPushButton("Tap Tempo")
        self._btn_tap.clicked.connect(self._on_tap_tempo)

        top.addWidget(self._btn_drum_play)
        top.addSpacing(8)
        top.addWidget(self._lbl_bpm)
        top.addWidget(self._spn_bpm)
        top.addWidget(self._sld_bpm, 1)
        top.addWidget(self._btn_tap)
        lay.addLayout(top)

        vol_row = QHBoxLayout()
        lbl_vol = QLabel("Drum Vol:")
        self._sld_drum_vol = QSlider(Qt.Orientation.Horizontal)
        self._sld_drum_vol.setRange(0, 100)
        self._sld_drum_vol.setValue(64)
        self._sld_drum_vol.valueChanged.connect(self._on_drum_vol_changed)
        self._lbl_drum_vol_val = QLabel("64")
        self._lbl_drum_vol_val.setFixedWidth(28)
        self._lbl_drum_vol_val.setStyleSheet("font-family: Consolas; font-weight: 700;")
        vol_row.addWidget(lbl_vol)
        vol_row.addWidget(self._sld_drum_vol, 1)
        vol_row.addWidget(self._lbl_drum_vol_val)
        lay.addLayout(vol_row)

        self._edt_drum_filter = QLineEdit()
        self._edt_drum_filter.setPlaceholderText("Filter 70 patterns (POP, ROCK, METAL, METRONOME 4/4...)...")
        self._edt_drum_filter.setClearButtonEnabled(True)
        self._edt_drum_filter.textChanged.connect(self._rebuild_drum_list)
        lay.addWidget(self._edt_drum_filter)

        self._list_drums = QListWidget()
        self._list_drums.itemClicked.connect(self._on_drum_pattern_clicked)
        lay.addWidget(self._list_drums, 1)
        return grp

    def _build_looper_group(self) -> QGroupBox:
        grp = QGroupBox("Looper (CMD 0x4D – 0x54)")
        lay = QVBoxLayout(grp)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self._lbl_looper_state = QLabel("STOPPED")
        self._lbl_looper_state.setStyleSheet(
            "background-color: #1E2430; color: #CBD5E1; border-radius: 6px; "
            "padding: 4px 12px; font-weight: 800; font-size: 12px;"
        )
        self._lbl_looper_time = QLabel("00:00.0 / 00:00.0")
        self._lbl_looper_time.setStyleSheet("font-family: Consolas; font-size: 13px; font-weight: 700; color: #F8FAFC;")

        self._looper_progress = QProgressBar()
        self._looper_progress.setRange(0, 1000)
        self._looper_progress.setValue(0)
        self._looper_progress.setTextVisible(False)
        self._looper_progress.setFixedHeight(12)
        self._looper_progress.setStyleSheet(
            "QProgressBar { background-color: #1A1F2B; border: 1px solid #303746; border-radius: 6px; } "
            "QProgressBar::chunk { background-color: #22C55E; border-radius: 5px; }"
        )

        lbl_lvol = QLabel("Vol:")
        self._sld_looper_vol = QSlider(Qt.Orientation.Horizontal)
        self._sld_looper_vol.setRange(0, 100)
        self._sld_looper_vol.setValue(60)
        self._sld_looper_vol.setFixedWidth(110)
        self._sld_looper_vol.valueChanged.connect(self._on_looper_vol_changed)
        self._lbl_looper_vol_val = QLabel("60")
        self._lbl_looper_vol_val.setFixedWidth(26)
        self._lbl_looper_vol_val.setStyleSheet("font-family: Consolas; font-weight: 700;")

        top.addWidget(self._lbl_looper_state)
        top.addWidget(self._lbl_looper_time)
        top.addWidget(self._looper_progress, 1)
        top.addSpacing(8)
        top.addWidget(lbl_lvol)
        top.addWidget(self._sld_looper_vol)
        top.addWidget(self._lbl_looper_vol_val)
        lay.addLayout(top)

        btns = QHBoxLayout()
        actions = [
            ("Rec", 1, "DangerBtn"),
            ("Play", 2, "PrimaryBtn"),
            ("Overdub", 3, ""),
            ("Stop", 0, ""),
            ("Undo / Redo", 5, ""),
            ("Clear", 4, "DangerBtn"),
        ]
        self._looper_btns: list[QPushButton] = []
        for label, code, obj_name in actions:
            btn = QPushButton(label)
            if obj_name:
                btn.setObjectName(obj_name)
            btn.clicked.connect(lambda _checked=False, c=code: self.bridge.send_looper_action(c))
            btns.addWidget(btn)
            self._looper_btns.append(btn)

        btns.addStretch()
        self._btn_refresh_looper = QPushButton("Refresh Tracks")
        self._btn_refresh_looper.clicked.connect(self.bridge.refresh_looper_tracks)
        btns.addWidget(self._btn_refresh_looper)
        lay.addLayout(btns)

        self._tbl_looper = QTableWidget(0, 3)
        self._tbl_looper.setHorizontalHeaderLabels(["Slot", "Status", "Duration / Name"])
        self._tbl_looper.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_looper.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_looper.verticalHeader().setVisible(False)
        self._tbl_looper.setMaximumHeight(165)
        self._tbl_looper.setStyleSheet(
            "QTableWidget { background-color: #13161E; border: 1px solid #242936; border-radius: 6px; "
            "gridline-color: #1F2430; } "
            "QHeaderView::section { background-color: #1B202C; color: #94A3B8; padding: 5px; "
            "border: none; border-bottom: 1px solid #242936; font-weight: 700; font-size: 11px; }"
        )
        hh = self._tbl_looper.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self._tbl_looper)
        return grp

    def set_connected(self, connected: bool) -> None:
        for w in (
            self._btn_tuner_toggle,
            self._spn_tuner_ref,
            self._cmb_tuner_mode,
            self._btn_drum_play,
            self._spn_bpm,
            self._sld_bpm,
            self._sld_drum_vol,
            self._btn_tap,
            self._list_drums,
            self._sld_looper_vol,
            self._btn_refresh_looper,
            *self._looper_btns,
        ):
            w.setEnabled(connected)
        if not connected:
            self._audio_tuner.stop()
            self._tuner_enabled = False
            self._btn_tuner_toggle.setText("Enable Tuner Mode")
            self._tuner_gauge.set_reading("--", 0, False)
            self._lbl_tuner_source.setText("Tuner idle — connect F15i")
            self.on_drum_state(False)

    def update_from_snapshot(self, snap: DeviceSnapshot) -> None:
        self._drum_patterns = list(snap.drum_files)
        if snap.global_params is not None:
            self.update_from_global(snap.global_params)
        else:
            self._rebuild_drum_list()
        self.on_drum_state(snap.drum_playing)
        self.on_looper_tracks(snap.looper_tracks)
        if snap.looper_state is not None:
            self.on_looper_state(snap.looper_state)

    def update_from_global(self, gp: GlobalParams) -> None:
        self._suppress_controls = True
        try:
            if gp.drum_bpm > 0:
                bpm = max(40, min(260, int(gp.drum_bpm)))
                self._spn_bpm.setValue(bpm)
                self._sld_bpm.setValue(bpm)
            self._sld_drum_vol.setValue(gp.drum_vol)
            self._lbl_drum_vol_val.setText(str(gp.drum_vol))
            self._spn_tuner_ref.setValue(max(430, min(445, gp.tuner_ref_hz)))
            self._audio_tuner.set_a4_hz(gp.tuner_ref_hz)
            mode_idx = self._cmb_tuner_mode.findData(gp.tuner_mode)
            if mode_idx >= 0:
                self._cmb_tuner_mode.setCurrentIndex(mode_idx)
            self._sld_looper_vol.setValue(gp.looper_vol)
            self._lbl_looper_vol_val.setText(str(gp.looper_vol))
            self._active_drum_pattern = gp.drum_pattern
        finally:
            self._suppress_controls = False
        self._rebuild_drum_list()

    def set_bpm_display(self, bpm: int) -> None:
        clamped = max(40, min(260, int(bpm)))
        self._suppress_controls = True
        try:
            self._spn_bpm.setValue(clamped)
            self._sld_bpm.setValue(clamped)
        finally:
            self._suppress_controls = False

    def _on_bpm_spin_changed(self, value: int) -> None:
        if self._suppress_controls:
            return
        self._suppress_controls = True
        self._sld_bpm.setValue(value)
        self._suppress_controls = False
        self.bridge.set_global_mixer(drum_bpm=value)

    def _on_bpm_slider_changed(self, value: int) -> None:
        if self._suppress_controls:
            return
        self._suppress_controls = True
        self._spn_bpm.setValue(value)
        self._suppress_controls = False
        self.bridge.set_global_mixer(drum_bpm=value)

    def _on_drum_vol_changed(self, value: int) -> None:
        self._lbl_drum_vol_val.setText(str(value))
        if not self._suppress_controls:
            self.bridge.set_global_mixer(drum_vol=value)

    def _on_tuner_ref_changed(self, hz: int) -> None:
        self._audio_tuner.set_a4_hz(hz)
        if not self._suppress_controls:
            self.bridge.set_global_mixer(tuner_ref_hz=hz)

    def _on_tuner_mode_changed(self, _idx: int) -> None:
        if not self._suppress_controls:
            mode = int(self._cmb_tuner_mode.currentData() or 1)
            self.bridge.set_global_mixer(tuner_mode=mode)
            if self._tuner_enabled and self._audio_tuner.is_running:
                self._on_audio_tuner_status("USB Audio (F15i)")

    def _on_looper_vol_changed(self, value: int) -> None:
        self._lbl_looper_vol_val.setText(str(value))
        if not self._suppress_controls:
            self.bridge.set_global_mixer(looper_vol=value)

    def _on_tap_tempo(self) -> None:
        now = time.monotonic()
        if self._tap_times and (now - self._tap_times[-1]) > 2.0:
            self._tap_times.clear()
        self._tap_times.append(now)
        if len(self._tap_times) > 5:
            self._tap_times = self._tap_times[-5:]
        if len(self._tap_times) >= 2:
            intervals = [b - a for a, b in zip(self._tap_times, self._tap_times[1:]) if b > a]
            avg = sum(intervals) / len(intervals)
            if avg > 0:
                bpm = max(40, min(260, round(60.0 / avg)))
                self.set_bpm_display(bpm)
                self.bridge.set_global_mixer(drum_bpm=bpm)

    def _pattern_display_name(self, entry: CommonFileEntry) -> str:
        if entry.name:
            return entry.name
        metro_idx = entry.slot_id - 61
        if 0 <= metro_idx < len(METRONOME_LABELS):
            return METRONOME_LABELS[metro_idx]
        return f"Pattern #{entry.slot_id:02d}"

    def _rebuild_drum_list(self) -> None:
        q = self._edt_drum_filter.text().strip().lower()
        self._list_drums.blockSignals(True)
        self._list_drums.clear()
        selected_item: QListWidgetItem | None = None
        for entry in self._drum_patterns:
            name = self._pattern_display_name(entry)
            pattern_id_1based = entry.slot_id
            if q and q not in name.lower() and q not in f"{entry.slot_id:02d}":
                continue
            item = QListWidgetItem(f"#{entry.slot_id:02d}   {name}")
            item.setData(Qt.ItemDataRole.UserRole, pattern_id_1based)
            self._list_drums.addItem(item)
            if pattern_id_1based == self._active_drum_pattern:
                selected_item = item
        if selected_item is not None:
            self._list_drums.setCurrentItem(selected_item)
        self._list_drums.blockSignals(False)

    def _on_drum_pattern_clicked(self, item: QListWidgetItem) -> None:
        raw = item.data(Qt.ItemDataRole.UserRole)
        if raw is None:
            return
        pattern_id = int(raw)
        self._active_drum_pattern = pattern_id
        self.bridge.set_global_mixer(drum_pattern=pattern_id)

    def _on_toggle_tuner(self) -> None:
        self._tuner_enabled = not self._tuner_enabled
        self._btn_tuner_toggle.setText("Exit Tuner Mode" if self._tuner_enabled else "Enable Tuner Mode")
        if self._tuner_enabled:
            self._audio_tuner.set_a4_hz(self._spn_tuner_ref.value())
            started = self._audio_tuner.start()
            if not started:
                self._lbl_tuner_source.setText("Waiting for hardware CMD 0x45 (no F15i USB audio input)")
        else:
            self._audio_tuner.stop()
            self._tuner_gauge.set_reading("--", 0, False)
            self._lbl_tuner_source.setText("Tuner idle — click Enable Tuner Mode")
        self.bridge.enter_page(int(ToolPage.TUNER if self._tuner_enabled else ToolPage.EXIT))

    def shutdown(self) -> None:
        self._audio_tuner.stop()

    def on_tool_page_changed(self, page_id: int) -> None:
        """Sync UI state when physical Tuner/Tools button on F15i sends CMD 0x43."""
        is_tuner = page_id == int(ToolPage.TUNER)
        self._tuner_enabled = is_tuner
        self._btn_tuner_toggle.setText("Exit Tuner Mode" if is_tuner else "Enable Tuner Mode")
        if is_tuner:
            if not self._audio_tuner.is_running:
                self._audio_tuner.set_a4_hz(self._spn_tuner_ref.value())
                self._audio_tuner.start()
        else:
            self._audio_tuner.stop()
            self._tuner_gauge.set_reading("--", 0, False)
            self._lbl_tuner_source.setText("Tuner idle — click Enable Tuner Mode")

    def _on_toggle_drum(self) -> None:
        self.bridge.switch_drum(not self._drum_playing)

    def _on_audio_tuner_status(self, msg: str) -> None:
        if self._tuner_enabled:
            hint = " (tip: switch Mute -> Bypass if silent)" if self._cmb_tuner_mode.currentData() == 2 else ""
            self._lbl_tuner_source.setText(f"Source: {msg}{hint}")

    def _on_audio_tuner_reading(self, reading: TunerReading, freq_hz: float) -> None:
        if not self._tuner_enabled:
            return
        # Hardware CMD 0x45 takes priority while actively streaming
        if (time.monotonic() - self._last_hw_tuner_ts) < 2.0:
            return
        self._tuner_gauge.set_reading(reading.note_name, reading.cents, reading.active, freq_hz=freq_hz)

    def on_tuner_reading(self, reading: TunerReading) -> None:
        self._last_hw_tuner_ts = time.monotonic()
        self._lbl_tuner_source.setText("Source: Hardware (CMD 0x45)")
        self._tuner_gauge.set_reading(reading.note_name, reading.cents, reading.active)

    def on_drum_state(self, playing: bool) -> None:
        self._drum_playing = playing
        self._btn_drum_play.setText("Stop Drums" if playing else "Play Drums")

    def on_looper_state(self, st: LooperState) -> None:
        track = f" · Track #{st.track_idx}" if st.track_idx is not None else ""
        self._lbl_looper_state.setText(f"{st.state_label.upper()}{track}")
        color = "#DC2626" if st.state == 1 else ("#16A34A" if st.state == 2 else ("#D97706" if st.state == 3 else "#1E2430"))
        self._lbl_looper_state.setStyleSheet(
            f"background-color: {color}; color: #F8FAFC; border-radius: 6px; "
            "padding: 4px 12px; font-weight: 800; font-size: 12px;"
        )

    def on_looper_progress(self, prog: LooperProgress) -> None:
        self._lbl_looper_time.setText(f"{_fmt_ms(prog.current_ms)} / {_fmt_ms(prog.total_ms)}")
        if prog.total_ms > 0:
            pct = int((prog.current_ms / prog.total_ms) * 1000)
            self._looper_progress.setValue(max(0, min(1000, pct)))
        else:
            self._looper_progress.setValue(0)

    def on_looper_tracks(self, tracks: list[LooperTrackInfo]) -> None:
        self._tbl_looper.setRowCount(len(tracks))
        for row, tr in enumerate(tracks):
            s_item = QTableWidgetItem(f"#{tr.slot_id:02d}")
            st_item = QTableWidgetItem("Recorded" if tr.exists else "Empty")
            desc = f"{tr.name} ({_fmt_ms(tr.duration_ms)})" if tr.exists and tr.duration_ms > 0 else (tr.name if tr.exists else "—")
            d_item = QTableWidgetItem(desc)
            if not tr.exists:
                st_item.setForeground(Qt.GlobalColor.gray)
                d_item.setForeground(Qt.GlobalColor.gray)
            self._tbl_looper.setItem(row, 0, s_item)
            self._tbl_looper.setItem(row, 1, st_item)
            self._tbl_looper.setItem(row, 2, d_item)
