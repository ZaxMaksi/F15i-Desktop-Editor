"""Main application window for MOOER F15i Desktop Editor."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from f15i_core.catalog import (
    get_category,
    get_models_for_category,
    resolve_fx_model,
)
from f15i_core.device import DeviceSnapshot
from f15i_core.protocol import FxSlot, GlobalParams, PresetData

from .bridge import AsyncDeviceBridge
from .phase3_tabs import MnrsManagerTab, ToolsTab
from .widgets import AddFxDialog, RotaryKnob, SavePresetDialog, SignalBlockCard

DARK_THEME_QSS = """
QMainWindow, QDialog {
    background-color: #111318;
    color: #E2E8F0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QWidget {
    color: #E2E8F0;
}
QFrame#TopBar {
    background-color: #161922;
    border-bottom: 1px solid #242936;
}
QFrame#PanelCard {
    background-color: #161922;
    border: 1px solid #242936;
    border-radius: 10px;
}
QLineEdit, QComboBox, QSpinBox {
    background-color: #1E232E;
    color: #F1F5F9;
    border: 1px solid #303746;
    border-radius: 6px;
    padding: 5px 9px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #3B82F6;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #1B202A;
    color: #F1F5F9;
    selection-background-color: #2563EB;
    border: 1px solid #303746;
}
QListWidget {
    background-color: #141720;
    border: 1px solid #242936;
    border-radius: 8px;
    outline: none;
    padding: 4px;
}
QListWidget::item {
    padding: 7px 10px;
    border-radius: 5px;
    margin: 1px 0px;
}
QListWidget::item:hover {
    background-color: #1E2430;
}
QListWidget::item:selected {
    background-color: #2563EB;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton {
    background-color: #232834;
    color: #E2E8F0;
    border: 1px solid #333B4C;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #2C3343;
    border-color: #475569;
}
QPushButton:disabled {
    background-color: #181B22;
    color: #475569;
    border-color: #232833;
}
QPushButton#PrimaryBtn {
    background-color: #2563EB;
    border-color: #3B82F6;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1D4ED8;
}
QPushButton#DangerBtn {
    background-color: #3B181E;
    border-color: #7F1D1D;
    color: #FCA5A5;
}
QPushButton#DangerBtn:hover {
    background-color: #7F1D1D;
    color: #FFFFFF;
}
QPushButton#SegBtnLeft, QPushButton#SegBtnRight {
    background-color: #1A1F2A;
    color: #94A3B8;
    border: 1px solid #303746;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#SegBtnLeft {
    border-top-left-radius: 6px;
    border-bottom-left-radius: 6px;
    border-top-right-radius: 0px;
    border-bottom-right-radius: 0px;
    border-right: none;
}
QPushButton#SegBtnRight {
    border-top-left-radius: 0px;
    border-bottom-left-radius: 0px;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}
QPushButton#SegBtnLeft:hover, QPushButton#SegBtnRight:hover {
    background-color: #242B3A;
    color: #E2E8F0;
}
QPushButton#SegBtnLeft:checked, QPushButton#SegBtnRight:checked {
    background-color: #2563EB;
    border-color: #3B82F6;
    color: #FFFFFF;
}
QTabWidget::pane {
    border: none;
    background-color: transparent;
}
QTabBar::tab {
    background-color: #161922;
    color: #94A3B8;
    border: 1px solid #242936;
    border-bottom: none;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1E2432;
    color: #F8FAFC;
    border-color: #3B82F6;
}
QGroupBox {
    background-color: #161922;
    border: 1px solid #242936;
    border-radius: 8px;
    margin-top: 12px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
    color: #CBD5E1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QScrollArea {
    background-color: transparent;
    border: none;
}
QScrollBar:horizontal, QScrollBar:vertical {
    background: #141720;
    height: 10px;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal, QScrollBar::handle:vertical {
    background: #334155;
    border-radius: 5px;
    min-width: 24px;
    min-height: 24px;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0px;
    height: 0px;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #262C38;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #3B82F6;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
    background: #F8FAFC;
    border: 2px solid #2563EB;
}
QStatusBar {
    background-color: #141720;
    color: #94A3B8;
    border-top: 1px solid #242936;
}
"""


class MainWindow(QMainWindow):
    """MOOER F15i Desktop Editor main window."""

    _SETTINGS_ORG = "MOOER-F15i-Community"
    _SETTINGS_APP = "F15i-Desktop-Editor"
    _SETTINGS_KEY_ORIGINAL_NAMES = "ui/use_original_names"

    def __init__(
        self,
        auto_connect: bool = True,
        demo_mode: bool = False,
        use_original_names: bool | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("MOOER F15i Desktop Editor")
        self.resize(1320, 820)
        self.setMinimumSize(1020, 660)

        self._settings = QSettings(self._SETTINGS_ORG, self._SETTINGS_APP)
        if use_original_names is None:
            self._use_original_names = bool(
                self._settings.value(self._SETTINGS_KEY_ORIGINAL_NAMES, False, type=bool)
            )
        else:
            self._use_original_names = bool(use_original_names)

        self.bridge = AsyncDeviceBridge(self)
        self._snapshot = DeviceSnapshot()
        self._selected_slot_pos: int | None = None
        self._suppress_ui_signals = False
        self._mixer_controls: dict[str, tuple[QSlider, QLabel, QCheckBox | None]] = {}
        self._eq_controls: list[tuple[QSlider, QLabel]] = []

        self._build_ui()
        self._wire_bridge()
        self._update_connection_controls(False, "Disconnected")

        if demo_mode:
            QTimer.singleShot(150, self.bridge.connect_mock)
        elif auto_connect:
            QTimer.singleShot(200, self.bridge.connect_auto)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 1. Top Header Bar
        outer.addWidget(self._build_top_bar())

        # 1b. USB Transfer Lock Banner (CMD 0x9B)
        self._usb_lock_banner = QLabel(
            "USB Transfer Mode active on F15i (CMD 0x9B) — editing is temporarily locked until transfer finishes."
        )
        self._usb_lock_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._usb_lock_banner.setVisible(False)
        self._usb_lock_banner.setStyleSheet(
            "background-color: #7C2D12; color: #FED7AA; padding: 6px 12px; font-weight: 700;"
        )
        outer.addWidget(self._usb_lock_banner)

        # 2. Main Split Body: Left Preset Sidebar + Right Tabs
        self._main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._main_splitter.setHandleWidth(2)
        self._main_splitter.setContentsMargins(12, 12, 12, 8)
        self._main_splitter.addWidget(self._build_preset_sidebar())
        self._main_splitter.addWidget(self._build_main_tabs())
        self._main_splitter.setSizes([280, 1020])
        self._main_splitter.setStretchFactor(0, 0)
        self._main_splitter.setStretchFactor(1, 1)

        body_wrap = QWidget()
        body_lay = QVBoxLayout(body_wrap)
        body_lay.setContentsMargins(12, 12, 12, 8)
        body_lay.addWidget(self._main_splitter)
        outer.addWidget(body_wrap, 1)

        # 3. Status Bar
        self._status_progress = QProgressBar()
        self._status_progress.setFixedWidth(220)
        self._status_progress.setFixedHeight(14)
        self._status_progress.setVisible(False)
        self._status_progress.setStyleSheet(
            "QProgressBar { background-color: #1A1F2B; border: 1px solid #303746; border-radius: 4px; "
            "text-align: center; font-size: 10px; color: #F8FAFC; } "
            "QProgressBar::chunk { background-color: #2563EB; border-radius: 3px; }"
        )
        self.statusBar().addPermanentWidget(self._status_progress)

        self._lbl_crc = QLabel("CRC Errors: 0")
        self._lbl_crc.setStyleSheet("color: #64748B; padding-right: 10px;")
        self.statusBar().addPermanentWidget(self._lbl_crc)
        self.statusBar().showMessage("Ready — connect your MOOER F15i via USB-C, BLE, or Demo Mode")

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(56)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(10)

        title = QLabel("MOOER F15i")
        title.setStyleSheet("font-size: 17px; font-weight: 800; color: #F8FAFC; letter-spacing: 0.5px;")
        subtitle = QLabel("Desktop Editor")
        subtitle.setStyleSheet("font-size: 12px; color: #64748B; font-weight: 600;")

        self._lbl_conn_badge = QLabel("DISCONNECTED")
        self._lbl_conn_badge.setStyleSheet(
            "background-color: #27272A; color: #A1A1AA; border-radius: 10px; "
            "padding: 3px 10px; font-size: 11px; font-weight: 700;"
        )

        self._lbl_fw_badge = QLabel("FW --")
        self._lbl_fw_badge.setStyleSheet(
            "background-color: #1E2430; color: #94A3B8; border-radius: 6px; "
            "padding: 3px 8px; font-size: 11px; font-weight: 600;"
        )

        self._lbl_batt_badge = QLabel("BAT --")
        self._lbl_batt_badge.setStyleSheet(
            "background-color: #1E2430; color: #94A3B8; border-radius: 6px; "
            "padding: 3px 8px; font-size: 11px; font-weight: 600;"
        )

        self._btn_connect = QPushButton("Connect")
        self._btn_connect.setObjectName("PrimaryBtn")
        self._btn_connect.clicked.connect(self._on_connect_clicked)

        self._btn_conn_opts = QPushButton("Mode")
        conn_menu = QMenu(self)
        conn_menu.addAction("Auto (USB-C -> BLE)", self.bridge.connect_auto)
        conn_menu.addAction("USB-C HID Only", self.bridge.connect_usb)
        conn_menu.addAction("Bluetooth LE Only", self.bridge.connect_ble)
        conn_menu.addSeparator()
        conn_menu.addAction("Demo Emulator (Offline)", self.bridge.connect_mock)
        self._btn_conn_opts.setMenu(conn_menu)

        self._btn_refresh = QPushButton("Sync")
        self._btn_refresh.clicked.connect(self.bridge.refresh_all)

        self._btn_save = QPushButton("Save Preset")
        self._btn_save.clicked.connect(self._on_save_preset_clicked)

        lay.addWidget(title)
        lay.addWidget(subtitle)
        lay.addSpacing(12)
        lay.addWidget(self._lbl_conn_badge)
        lay.addWidget(self._lbl_fw_badge)
        lay.addWidget(self._lbl_batt_badge)
        lay.addStretch()
        lay.addWidget(self._btn_refresh)
        lay.addWidget(self._btn_save)
        lay.addWidget(self._btn_conn_opts)
        lay.addWidget(self._btn_connect)
        return bar

    def _build_preset_sidebar(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("PanelCard")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        lbl = QLabel("PRESETS")
        lbl.setStyleSheet("font-size: 11px; font-weight: 800; color: #94A3B8; letter-spacing: 1px;")
        self._lbl_preset_count = QLabel("0 / 80")
        self._lbl_preset_count.setStyleSheet("font-size: 11px; color: #64748B;")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self._lbl_preset_count)
        lay.addLayout(hdr)

        self._edt_preset_filter = QLineEdit()
        self._edt_preset_filter.setPlaceholderText("Filter presets...")
        self._edt_preset_filter.setClearButtonEnabled(True)
        self._edt_preset_filter.textChanged.connect(self._rebuild_preset_list)
        lay.addWidget(self._edt_preset_filter)

        self._list_presets = QListWidget()
        self._list_presets.itemClicked.connect(self._on_preset_item_clicked)
        lay.addWidget(self._list_presets, 1)

        # Phase 3: Preset Export / Import (.preset binary & .f15preset.json)
        io_row = QHBoxLayout()
        io_row.setSpacing(6)
        self._btn_export_preset = QPushButton("Export...")
        self._btn_export_preset.setToolTip("Export active preset as native .preset or .f15preset.json")
        self._btn_export_preset.clicked.connect(self._on_export_preset_clicked)

        self._btn_import_preset = QPushButton("Import...")
        self._btn_import_preset.setToolTip("Import .preset binary or .f15preset.json into active preset")
        self._btn_import_preset.clicked.connect(self._on_import_preset_clicked)

        io_row.addWidget(self._btn_export_preset)
        io_row.addWidget(self._btn_import_preset)
        lay.addLayout(io_row)
        return panel

    def _build_main_tabs(self) -> QTabWidget:
        self._tabs = QTabWidget()
        self._mnrs_tab = MnrsManagerTab(self.bridge, self)
        self._tools_tab = ToolsTab(self.bridge, self)
        self._tabs.addTab(self._build_tone_editor_tab(), "Tone Editor")
        self._tabs.addTab(self._build_mixer_tab(), "Mixer & Global")
        self._tabs.addTab(self._mnrs_tab, "MNRS (GNR / GIR)")
        self._tabs.addTab(self._tools_tab, "Tools")
        return self._tabs

    def _build_tone_editor_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(12)

        # Active Preset Banner + Signal Chain Card
        chain_card = QFrame()
        chain_card.setObjectName("PanelCard")
        chain_lay = QVBoxLayout(chain_card)
        chain_lay.setContentsMargins(14, 12, 14, 12)
        chain_lay.setSpacing(10)

        top = QHBoxLayout()
        self._lbl_active_preset = QLabel("No Preset Loaded")
        self._lbl_active_preset.setStyleSheet("font-size: 18px; font-weight: 700; color: #F8FAFC;")
        self._lbl_slot_summary = QLabel("0 / 20 slots")
        self._lbl_slot_summary.setStyleSheet("font-size: 12px; color: #94A3B8;")

        # Naming mode segmented toggle: MOOER names vs Original prototype names
        name_toggle_tip = (
            "Switch amp & pedal labels between MOOER names (e.g. J800, 808) "
            "and Original prototype names (e.g. Marshall JCM800, Ibanez TS808)"
        )
        lbl_names = QLabel("Names:")
        lbl_names.setStyleSheet("font-size: 12px; color: #94A3B8; font-weight: 600;")
        lbl_names.setToolTip(name_toggle_tip)

        self._btn_names_mooer = QPushButton("MOOER")
        self._btn_names_mooer.setObjectName("SegBtnLeft")
        self._btn_names_mooer.setCheckable(True)
        self._btn_names_mooer.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_names_mooer.setToolTip(name_toggle_tip)

        self._btn_names_original = QPushButton("Original")
        self._btn_names_original.setObjectName("SegBtnRight")
        self._btn_names_original.setCheckable(True)
        self._btn_names_original.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_names_original.setToolTip(name_toggle_tip)

        self._name_mode_group = QButtonGroup(self)
        self._name_mode_group.setExclusive(True)
        self._name_mode_group.addButton(self._btn_names_mooer, 0)
        self._name_mode_group.addButton(self._btn_names_original, 1)
        self._btn_names_original.setChecked(self._use_original_names)
        self._btn_names_mooer.setChecked(not self._use_original_names)
        self._name_mode_group.idToggled.connect(self._on_name_mode_toggled)

        seg_box = QHBoxLayout()
        seg_box.setContentsMargins(0, 0, 0, 0)
        seg_box.setSpacing(0)
        seg_box.addWidget(self._btn_names_mooer)
        seg_box.addWidget(self._btn_names_original)

        self._btn_add_fx = QPushButton("+ Add Effect")
        self._btn_add_fx.setObjectName("PrimaryBtn")
        self._btn_add_fx.clicked.connect(self._on_add_fx_clicked)

        top.addWidget(self._lbl_active_preset)
        top.addSpacing(10)
        top.addWidget(self._lbl_slot_summary)
        top.addStretch()
        top.addWidget(lbl_names)
        top.addSpacing(4)
        top.addLayout(seg_box)
        top.addSpacing(10)
        top.addWidget(self._btn_add_fx)
        chain_lay.addLayout(top)

        # Horizontal scrollable signal chain strip
        self._chain_scroll = QScrollArea()
        self._chain_scroll.setWidgetResizable(True)
        self._chain_scroll.setFixedHeight(152)
        self._chain_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._chain_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._chain_container = QWidget()
        self._chain_container.setStyleSheet("background-color: transparent;")
        self._chain_row = QHBoxLayout(self._chain_container)
        self._chain_row.setContentsMargins(4, 6, 4, 6)
        self._chain_row.setSpacing(6)
        self._chain_scroll.setWidget(self._chain_container)
        chain_lay.addWidget(self._chain_scroll)
        lay.addWidget(chain_card)

        # Selected Effect Block Inspector Card
        insp_card = QFrame()
        insp_card.setObjectName("PanelCard")
        insp_lay = QVBoxLayout(insp_card)
        insp_lay.setContentsMargins(16, 14, 16, 14)
        insp_lay.setSpacing(12)

        insp_hdr = QHBoxLayout()
        insp_hdr.setSpacing(10)

        self._lbl_insp_cat = QLabel("SELECT A BLOCK")
        self._lbl_insp_cat.setStyleSheet(
            "background-color: #242936; color: #94A3B8; border-radius: 5px; "
            "padding: 4px 10px; font-size: 12px; font-weight: 800;"
        )

        self._cmb_insp_model = QComboBox()
        self._cmb_insp_model.setMinimumWidth(280)
        self._cmb_insp_model.currentIndexChanged.connect(self._on_model_changed)

        self._btn_insp_bypass = QPushButton("OFF")
        self._btn_insp_bypass.setFixedWidth(74)
        self._btn_insp_bypass.clicked.connect(self._on_insp_bypass_clicked)

        self._btn_move_left = QPushButton("< Move")
        self._btn_move_left.setToolTip("Move block earlier in signal chain")
        self._btn_move_left.clicked.connect(lambda: self._on_move_slot(-1))

        self._btn_move_right = QPushButton("Move >")
        self._btn_move_right.setToolTip("Move block later in signal chain")
        self._btn_move_right.clicked.connect(lambda: self._on_move_slot(+1))

        self._btn_delete_fx = QPushButton("Remove")
        self._btn_delete_fx.setObjectName("DangerBtn")
        self._btn_delete_fx.clicked.connect(self._on_delete_slot_clicked)

        insp_hdr.addWidget(self._lbl_insp_cat)
        insp_hdr.addWidget(self._cmb_insp_model)
        insp_hdr.addWidget(self._btn_insp_bypass)
        insp_hdr.addStretch()
        insp_hdr.addWidget(self._btn_move_left)
        insp_hdr.addWidget(self._btn_move_right)
        insp_hdr.addWidget(self._btn_delete_fx)
        insp_lay.addLayout(insp_hdr)

        self._lbl_insp_desc = QLabel("Connect your F15i and select any block in the signal chain to edit its parameters.")
        self._lbl_insp_desc.setStyleSheet("color: #94A3B8; font-size: 12px;")
        insp_lay.addWidget(self._lbl_insp_desc)

        # Scrollable Rotary Knob Grid
        knob_scroll = QScrollArea()
        knob_scroll.setWidgetResizable(True)
        self._knob_host = QWidget()
        self._knob_host.setStyleSheet("background-color: transparent;")
        self._knob_grid = QGridLayout(self._knob_host)
        self._knob_grid.setContentsMargins(4, 8, 4, 8)
        self._knob_grid.setHorizontalSpacing(14)
        self._knob_grid.setVerticalSpacing(14)
        knob_scroll.setWidget(self._knob_host)
        insp_lay.addWidget(knob_scroll, 1)

        lay.addWidget(insp_card, 1)
        return page

    def _build_mixer_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(12)

        top_row = QHBoxLayout()
        top_row.setSpacing(12)

        # Volume Mixer Group
        grp_mix = QGroupBox("Channel Mixer")
        mix_lay = QGridLayout(grp_mix)
        mix_lay.setVerticalSpacing(14)
        mix_lay.setHorizontalSpacing(12)

        channels = [
            ("master", "Master Volume", "master_vol", "master_switch"),
            ("instrument", "Instrument", "instrument_vol", "instrument_switch"),
            ("usb", "USB REC / OTG", "usb_vol", "usb_switch"),
            ("bluetooth", "Bluetooth Audio", "bluetooth_vol", "bluetooth_switch"),
        ]
        for row, (key, title, vol_arg, sw_arg) in enumerate(channels):
            lbl_name = QLabel(title)
            lbl_name.setMinimumWidth(120)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            lbl_val = QLabel("0")
            lbl_val.setFixedWidth(36)
            lbl_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lbl_val.setStyleSheet("font-family: Consolas; font-weight: 700;")

            chk_mute = QCheckBox("Mute")
            slider.valueChanged.connect(
                lambda val, lv=lbl_val, arg=vol_arg: self._on_mixer_slider(lv, arg, val)
            )
            chk_mute.toggled.connect(
                lambda checked, arg=sw_arg: self._on_mixer_switch(arg, checked)
            )

            mix_lay.addWidget(lbl_name, row, 0)
            mix_lay.addWidget(slider, row, 1)
            mix_lay.addWidget(lbl_val, row, 2)
            mix_lay.addWidget(chk_mute, row, 3)
            self._mixer_controls[key] = (slider, lbl_val, chk_mute)

        top_row.addWidget(grp_mix, 3)

        # Global EQ Group
        grp_eq = QGroupBox("Global EQ (4-Band)")
        eq_lay = QGridLayout(grp_eq)
        eq_lay.setVerticalSpacing(14)
        for i, label in enumerate(["Low", "Low-Mid", "High-Mid", "High"]):
            lbl = QLabel(label)
            lbl.setMinimumWidth(72)
            sld = QSlider(Qt.Orientation.Horizontal)
            sld.setRange(0, 100)
            val_lbl = QLabel("0")
            val_lbl.setFixedWidth(32)
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            val_lbl.setStyleSheet("font-family: Consolas; font-weight: 700;")
            sld.valueChanged.connect(lambda val, idx=i, lv=val_lbl: self._on_global_eq_changed(idx, lv, val))
            eq_lay.addWidget(lbl, i, 0)
            eq_lay.addWidget(sld, i, 1)
            eq_lay.addWidget(val_lbl, i, 2)
            self._eq_controls.append((sld, val_lbl))

        self._btn_factory_eq = QPushButton("Reset Factory EQ")
        self._btn_factory_eq.setToolTip("Load factory Global EQ defaults from F15i (CMD 0x17)")
        self._btn_factory_eq.clicked.connect(self.bridge.reset_factory_eq)
        eq_lay.addWidget(self._btn_factory_eq, 4, 0, 1, 3)

        top_row.addWidget(grp_eq, 2)
        lay.addLayout(top_row)

        # Phase 3: Device Settings (Bluetooth Rename + Language)
        grp_sys = QGroupBox("Device Settings (Bluetooth Rename & Language)")
        sys_lay = QHBoxLayout(grp_sys)
        sys_lay.setSpacing(10)

        lbl_bt = QLabel("Bluetooth Name (max 20B):")
        self._edt_bt_name = QLineEdit()
        self._edt_bt_name.setPlaceholderText("F15i")
        self._edt_bt_name.setMaximumWidth(240)
        self._btn_bt_apply = QPushButton("Rename BT")
        self._btn_bt_apply.setObjectName("PrimaryBtn")
        self._btn_bt_apply.clicked.connect(self._on_apply_bt_name)

        lbl_lang = QLabel("Device Language:")
        self._cmb_language = QComboBox()
        self._cmb_language.addItem("English", 1)
        self._cmb_language.addItem("简体中文", 0)
        self._cmb_language.currentIndexChanged.connect(self._on_language_changed)

        sys_lay.addWidget(lbl_bt)
        sys_lay.addWidget(self._edt_bt_name)
        sys_lay.addWidget(self._btn_bt_apply)
        sys_lay.addSpacing(20)
        sys_lay.addWidget(lbl_lang)
        sys_lay.addWidget(self._cmb_language)
        sys_lay.addStretch()
        lay.addWidget(grp_sys)

        # Device Info & Custom MNRS Slots Summary
        grp_info = QGroupBox("Device Info & Custom MNRS Slots (GNR / GIR)")
        info_lay = QVBoxLayout(grp_info)
        self._lbl_device_summary = QLabel("Not connected.")
        self._lbl_device_summary.setWordWrap(True)
        self._lbl_device_summary.setStyleSheet("color: #CBD5E1; font-family: Consolas; font-size: 12px;")
        info_lay.addWidget(self._lbl_device_summary)
        lay.addWidget(grp_info)
        lay.addStretch()
        return page

    # ------------------------------------------------------------------
    # Bridge wiring & event handlers
    # ------------------------------------------------------------------

    def _wire_bridge(self) -> None:
        self.bridge.connected_changed.connect(self._update_connection_controls)
        self.bridge.state_updated.connect(self._on_state_updated)
        self.bridge.preset_updated.connect(self._on_preset_updated)
        self.bridge.global_updated.connect(self._on_global_updated)
        self.bridge.status_message.connect(self._on_status_message)
        self.bridge.error_occurred.connect(self._on_error)
        self.bridge.busy_changed.connect(self._on_busy_changed)

        # Phase 3 signal wiring
        self.bridge.transfer_progress.connect(self._on_transfer_progress)
        self.bridge.transfer_finished.connect(self._on_transfer_finished)
        self.bridge.tuner_updated.connect(self._tools_tab.on_tuner_reading)
        self.bridge.tool_page_updated.connect(self._tools_tab.on_tool_page_changed)
        self.bridge.drum_state_updated.connect(self._tools_tab.on_drum_state)
        self.bridge.looper_state_updated.connect(self._tools_tab.on_looper_state)
        self.bridge.looper_progress_updated.connect(self._tools_tab.on_looper_progress)
        self.bridge.looper_tracks_updated.connect(self._tools_tab.on_looper_tracks)
        self.bridge.usb_transfer_lock_changed.connect(self._on_usb_transfer_lock)

    def _on_transfer_progress(self, current: int, total: int, label: str) -> None:
        self._status_progress.setVisible(True)
        self._status_progress.setMaximum(max(1, total))
        self._status_progress.setValue(min(current, total))
        self._status_progress.setFormat(f"{label} (%p%)")
        self._mnrs_tab.set_progress(current, total, label)

    def _on_transfer_finished(self, _msg: str) -> None:
        self._status_progress.setVisible(False)
        self._mnrs_tab.clear_progress()

    def _on_usb_transfer_lock(self, locked: bool) -> None:
        self._usb_lock_banner.setVisible(locked)
        self._main_splitter.setEnabled(not locked)

    def _on_busy_changed(self, busy: bool) -> None:
        self.setCursor(Qt.CursorShape.WaitCursor if busy else Qt.CursorShape.ArrowCursor)

    def _on_status_message(self, msg: str) -> None:
        self.statusBar().showMessage(msg)
        self._lbl_crc.setText(f"CRC Errors: {self.bridge.device.crc_errors}")

    def _on_error(self, msg: str) -> None:
        self.statusBar().showMessage(f"Error: {msg}")
        QMessageBox.warning(self, "MOOER F15i", msg)

    def _on_connect_clicked(self) -> None:
        if self.bridge.device.is_connected:
            self.bridge.disconnect_device()
        else:
            self.bridge.connect_auto()

    def _update_connection_controls(self, connected: bool, label: str) -> None:
        if connected:
            self._lbl_conn_badge.setText(f"CONNECTED · {label.upper()}")
            self._lbl_conn_badge.setStyleSheet(
                "background-color: #14532D; color: #86EFAC; border-radius: 10px; "
                "padding: 3px 10px; font-size: 11px; font-weight: 700;"
            )
            self._btn_connect.setText("Disconnect")
            self._btn_connect.setObjectName("")
        else:
            self._lbl_conn_badge.setText("DISCONNECTED")
            self._lbl_conn_badge.setStyleSheet(
                "background-color: #27272A; color: #A1A1AA; border-radius: 10px; "
                "padding: 3px 10px; font-size: 11px; font-weight: 700;"
            )
            self._btn_connect.setText("Connect")
            self._btn_connect.setObjectName("PrimaryBtn")
            self._lbl_fw_badge.setText("FW --")
            self._lbl_batt_badge.setText("BAT --")
            self._status_progress.setVisible(False)
            self._mnrs_tab.clear_progress()
            self._usb_lock_banner.setVisible(False)
            self._main_splitter.setEnabled(True)

        # Refresh stylesheet for dynamic objectName switch
        self._btn_connect.style().unpolish(self._btn_connect)
        self._btn_connect.style().polish(self._btn_connect)

        for w in (
            self._btn_refresh,
            self._btn_save,
            self._btn_export_preset,
            self._btn_import_preset,
            self._btn_add_fx,
            self._cmb_insp_model,
            self._btn_insp_bypass,
            self._btn_move_left,
            self._btn_move_right,
            self._btn_delete_fx,
            self._btn_factory_eq,
            self._edt_bt_name,
            self._btn_bt_apply,
            self._cmb_language,
        ):
            w.setEnabled(connected)
        self._mnrs_tab.set_connected(connected)
        self._tools_tab.set_connected(connected)

    # ------------------------------------------------------------------
    # State Rendering
    # ------------------------------------------------------------------

    def _on_state_updated(self, snap: DeviceSnapshot) -> None:
        self._snapshot = snap
        if snap.boot_info:
            self._lbl_fw_badge.setText(f"FW {snap.boot_info.firmware_version}")
        if snap.battery:
            chg = " CHG" if snap.battery.charging else ""
            self._lbl_batt_badge.setText(f"BAT {snap.battery.level}%{chg}")

        self._rebuild_preset_list()
        if snap.global_params is not None:
            self._on_global_updated(snap.global_params)
        if snap.active_preset is not None:
            self._on_preset_updated(snap.active_preset)
        else:
            self._clear_chain_and_inspector()
        self._render_device_summary()
        self._mnrs_tab.update_from_snapshot(snap)
        self._tools_tab.update_from_snapshot(snap)
        self._lbl_crc.setText(f"CRC Errors: {self.bridge.device.crc_errors}")

    def _rebuild_preset_list(self) -> None:
        query = self._edt_preset_filter.text().strip().lower()
        names = self._snapshot.preset_names
        active_id = (
            self._snapshot.active_preset.preset_id
            if self._snapshot.active_preset
            else (self._snapshot.global_params.current_preset_id if self._snapshot.global_params else 0)
        )

        self._list_presets.blockSignals(True)
        self._list_presets.clear()
        for pid in sorted(names):
            pname = names[pid]
            if query and query not in pname.lower() and query not in f"{pid:02d}":
                continue
            item = QListWidgetItem(f"{pid:02d}   {pname}")
            item.setData(Qt.ItemDataRole.UserRole, pid)
            self._list_presets.addItem(item)
            if pid == active_id:
                self._list_presets.setCurrentItem(item)
        self._list_presets.blockSignals(False)
        total = self._snapshot.boot_info.preset_count if self._snapshot.boot_info else 80
        self._lbl_preset_count.setText(f"{len(names)} / {total}")

    def _on_preset_item_clicked(self, item: QListWidgetItem) -> None:
        pid = int(item.data(Qt.ItemDataRole.UserRole) or 0)
        if pid > 0:
            self.bridge.select_preset(pid)

    def _on_preset_updated(self, preset: PresetData) -> None:
        self._snapshot.active_preset = preset
        active_slots = [s for s in preset.slots if s.fx_type != 0]
        self._lbl_active_preset.setText(f"#{preset.preset_id:02d}  {preset.name}")
        self._lbl_slot_summary.setText(f"{len(active_slots)} / 20 slots")

        # Keep selected slot valid
        active_positions = [s.position for s in active_slots]
        if self._selected_slot_pos not in active_positions:
            self._selected_slot_pos = active_positions[0] if active_positions else None

        self._rebuild_preset_list()
        self._render_signal_chain(active_slots)
        self._render_inspector(active_slots)

    def _clear_chain_and_inspector(self) -> None:
        self._lbl_active_preset.setText("No Preset Loaded")
        self._lbl_slot_summary.setText("0 / 20 slots")
        self._selected_slot_pos = None
        self._render_signal_chain([])
        self._render_inspector([])

    def _render_signal_chain(self, active_slots: list[FxSlot]) -> None:
        while self._chain_row.count():
            item = self._chain_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        in_lbl = QLabel("IN")
        in_lbl.setStyleSheet(
            "background-color: #1E2430; color: #94A3B8; border-radius: 6px; "
            "padding: 6px 10px; font-weight: 800; font-size: 11px;"
        )
        self._chain_row.addWidget(in_lbl)

        for slot in active_slots:
            arrow = QLabel("->")
            arrow.setStyleSheet("color: #475569; font-weight: 700;")
            self._chain_row.addWidget(arrow)

            cat = get_category(slot.fx_type)
            custom_name = slot.custom_name_1 or slot.custom_name_2
            model = resolve_fx_model(
                slot.fx_type,
                slot.mode,
                custom_name=custom_name,
                gnr_names=self._snapshot.gnr_slots,
                gir_names=self._snapshot.gir_slots,
            )
            card = SignalBlockCard(
                pos_1based=slot.position,
                category_name=cat.short_name,
                model_name=model.display_name(self._use_original_names),
                color_hex=cat.color_hex,
                enabled=slot.enabled,
                selected=(slot.position == self._selected_slot_pos),
                tooltip_extra=model.display_description(self._use_original_names),
            )
            card.clicked.connect(self._on_slot_selected)
            card.toggled.connect(self.bridge.set_fx_enabled)
            card.moved.connect(self._on_drag_move_slot)
            self._chain_row.addWidget(card)

        arrow_end = QLabel("->")
        arrow_end.setStyleSheet("color: #475569; font-weight: 700;")
        self._chain_row.addWidget(arrow_end)

        out_lbl = QLabel("OUT")
        out_lbl.setStyleSheet(
            "background-color: #1E2430; color: #94A3B8; border-radius: 6px; "
            "padding: 6px 10px; font-weight: 800; font-size: 11px;"
        )
        self._chain_row.addWidget(out_lbl)
        self._chain_row.addStretch()

    def _on_slot_selected(self, pos_1based: int) -> None:
        self._selected_slot_pos = pos_1based
        if self._snapshot.active_preset is not None:
            active_slots = [s for s in self._snapshot.active_preset.slots if s.fx_type != 0]
            self._render_signal_chain(active_slots)
            self._render_inspector(active_slots)

    def _current_selected_slot(self) -> FxSlot | None:
        if self._snapshot.active_preset is None or self._selected_slot_pos is None:
            return None
        return next(
            (
                s
                for s in self._snapshot.active_preset.slots
                if s.position == self._selected_slot_pos and s.fx_type != 0
            ),
            None,
        )

    def _render_inspector(self, active_slots: list[FxSlot]) -> None:
        # Clear existing knobs
        while self._knob_grid.count():
            item = self._knob_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        slot = self._current_selected_slot()
        if slot is None:
            self._lbl_insp_cat.setText("NO BLOCK SELECTED")
            self._lbl_insp_cat.setStyleSheet(
                "background-color: #242936; color: #94A3B8; border-radius: 5px; "
                "padding: 4px 10px; font-size: 12px; font-weight: 800;"
            )
            self._cmb_insp_model.blockSignals(True)
            self._cmb_insp_model.clear()
            self._cmb_insp_model.blockSignals(False)
            self._lbl_insp_desc.setText("Select a block in the signal chain above to edit its parameters.")
            for b in (self._btn_insp_bypass, self._btn_move_left, self._btn_move_right, self._btn_delete_fx):
                b.setEnabled(False)
            return

        cat = get_category(slot.fx_type)
        custom_name = slot.custom_name_1 or slot.custom_name_2
        model = resolve_fx_model(
            slot.fx_type,
            slot.mode,
            custom_name=custom_name,
            gnr_names=self._snapshot.gnr_slots,
            gir_names=self._snapshot.gir_slots,
        )

        self._lbl_insp_cat.setText(f"SLOT #{slot.position:02d} · {cat.display_name}")
        self._lbl_insp_cat.setStyleSheet(
            f"background-color: {cat.color_hex}; color: #FFFFFF; border-radius: 5px; "
            "padding: 4px 10px; font-size: 12px; font-weight: 800;"
        )

        # Populate model dropdown (all models in this category + current embedded MNRS if mode==200)
        models = get_models_for_category(slot.fx_type, self._snapshot.gnr_slots, self._snapshot.gir_slots)
        self._cmb_insp_model.blockSignals(True)
        self._cmb_insp_model.clear()
        selected_idx = -1
        for i, m in enumerate(models):
            self._cmb_insp_model.addItem(m.display_name(self._use_original_names), m.mode)
            if m.mode == slot.mode:
                selected_idx = i
        if selected_idx == -1:
            self._cmb_insp_model.addItem(model.display_name(self._use_original_names), slot.mode)
            selected_idx = self._cmb_insp_model.count() - 1
        self._cmb_insp_model.setCurrentIndex(selected_idx)
        self._cmb_insp_model.setEnabled(self._cmb_insp_model.count() > 1 and self.bridge.device.is_connected)
        self._cmb_insp_model.blockSignals(False)

        # Bypass button
        self._btn_insp_bypass.setEnabled(self.bridge.device.is_connected)
        self._btn_insp_bypass.setText("ON" if slot.enabled else "OFF")
        if slot.enabled:
            self._btn_insp_bypass.setStyleSheet(
                f"QPushButton {{ background-color: {cat.color_hex}; color: #FFFFFF; border: none; "
                "border-radius: 6px; font-weight: 800; }"
            )
        else:
            self._btn_insp_bypass.setStyleSheet(
                "QPushButton { background-color: #1E2430; color: #94A3B8; border: 1px solid #334155; "
                "border-radius: 6px; font-weight: 700; }"
            )

        # Move / delete buttons
        positions = [s.position for s in active_slots]
        cur_idx = positions.index(slot.position) if slot.position in positions else -1
        self._btn_move_left.setEnabled(self.bridge.device.is_connected and cur_idx > 0)
        self._btn_move_right.setEnabled(self.bridge.device.is_connected and 0 <= cur_idx < len(positions) - 1)
        self._btn_delete_fx.setEnabled(self.bridge.device.is_connected)

        weight_note = " · DSP 2x" if model.dsp_weight > 1 else ""
        desc_text = model.display_description(self._use_original_names)
        self._lbl_insp_desc.setText(f"{desc_text}  (wire mode={slot.mode}{weight_note})")

        # Build RotaryKnob controls
        knobs = slot.knob_values
        cols = 6
        for pidx, pspec in enumerate(model.params):
            val = knobs[pidx] if pidx < len(knobs) else pspec.min_val
            knob = RotaryKnob(pspec, value=val, accent_hex=cat.color_hex)
            knob.value_changed.connect(
                lambda new_v, pos=slot.position, idx=pidx: self.bridge.set_fx_param(pos, idx, new_v)
            )
            self._knob_grid.addWidget(knob, pidx // cols, pidx % cols, Qt.AlignmentFlag.AlignCenter)

        # Push knobs neatly to top-left
        self._knob_grid.setRowStretch((len(model.params) // cols) + 1, 1)
        self._knob_grid.setColumnStretch(cols, 1)

    # ------------------------------------------------------------------
    # Inspector & Chain Actions
    # ------------------------------------------------------------------

    @property
    def use_original_names(self) -> bool:
        return self._use_original_names

    def set_use_original_names(self, use_original: bool, persist: bool = True) -> None:
        flag = bool(use_original)
        if flag == self._use_original_names:
            return
        self._use_original_names = flag
        self._name_mode_group.blockSignals(True)
        self._btn_names_original.setChecked(flag)
        self._btn_names_mooer.setChecked(not flag)
        self._name_mode_group.blockSignals(False)
        if persist:
            self._settings.setValue(self._SETTINGS_KEY_ORIGINAL_NAMES, flag)
        if self._snapshot.active_preset is not None:
            active_slots = [s for s in self._snapshot.active_preset.slots if s.fx_type != 0]
            self._render_signal_chain(active_slots)
            self._render_inspector(active_slots)
        mode_label = "Original prototype names" if flag else "MOOER names"
        self.statusBar().showMessage(f"Effect naming mode: {mode_label}", 3000)

    def _on_name_mode_toggled(self, btn_id: int, checked: bool) -> None:
        if checked:
            self.set_use_original_names(btn_id == 1)

    def _on_insp_bypass_clicked(self) -> None:
        slot = self._current_selected_slot()
        if slot is not None:
            self.bridge.set_fx_enabled(slot.position, not slot.enabled)

    def _on_model_changed(self, _index: int) -> None:
        slot = self._current_selected_slot()
        if slot is None:
            return
        new_mode = int(self._cmb_insp_model.currentData() if self._cmb_insp_model.currentData() is not None else slot.mode)
        if new_mode != slot.mode:
            self.bridge.replace_fx(slot.position, slot.fx_type, new_mode)

    def _on_add_fx_clicked(self) -> None:
        if self._snapshot.active_preset is None:
            return
        active_slots = [s for s in self._snapshot.active_preset.slots if s.fx_type != 0]
        if len(active_slots) >= 20:
            QMessageBox.information(self, "Signal Chain Full", "All 20 slots are currently occupied.")
            return
        dlg = AddFxDialog(
            self._snapshot.gnr_slots,
            self._snapshot.gir_slots,
            self,
            use_original_names=self._use_original_names,
        )
        if dlg.exec():
            fx_type, mode = dlg.selected_fx()
            next_pos = len(active_slots) + 1
            self._selected_slot_pos = next_pos
            self.bridge.add_fx(next_pos, fx_type, mode)

    def _on_drag_move_slot(self, from_pos: int, to_pos: int) -> None:
        if from_pos != to_pos:
            self._selected_slot_pos = to_pos
            self.bridge.move_fx(from_pos, to_pos)

    def _on_move_slot(self, delta: int) -> None:
        slot = self._current_selected_slot()
        if slot is None or self._snapshot.active_preset is None:
            return
        active_positions = [s.position for s in self._snapshot.active_preset.slots if s.fx_type != 0]
        if slot.position not in active_positions:
            return
        idx = active_positions.index(slot.position)
        new_idx = idx + delta
        if 0 <= new_idx < len(active_positions):
            target_pos = active_positions[new_idx]
            self._selected_slot_pos = target_pos
            self.bridge.move_fx(slot.position, target_pos)

    def _on_delete_slot_clicked(self) -> None:
        slot = self._current_selected_slot()
        if slot is None:
            return
        ans = QMessageBox.question(
            self,
            "Remove Effect Block",
            f"Remove slot #{slot.position:02d} ({slot.category_name}) from the signal chain?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.bridge.delete_fx(slot.position)

    def _on_save_preset_clicked(self) -> None:
        preset = self._snapshot.active_preset
        if preset is None:
            return
        max_slots = self._snapshot.boot_info.preset_count if self._snapshot.boot_info else 80
        dlg = SavePresetDialog(preset.preset_id, preset.name, max_slots=max_slots, parent=self)
        if dlg.exec():
            slot_id, name = dlg.result_values()
            if name:
                self.bridge.save_preset(slot_id, name)

    def _on_export_preset_clicked(self) -> None:
        preset = self._snapshot.active_preset
        if preset is None:
            return
        safe_name = "".join(c if c.isalnum() or c in " _-" else "_" for c in preset.name).strip() or f"preset_{preset.preset_id:02d}"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Preset",
            f"{preset.preset_id:02d}_{safe_name}.preset",
            "MOOER Binary Preset (*.preset);;F15i Readable JSON (*.f15preset.json *.json)",
        )
        if path:
            self.bridge.export_preset_to_file(path)

    def _on_import_preset_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Preset",
            "",
            "F15i Presets (*.preset *.f15preset.json *.json);;All Files (*.*)",
        )
        if path:
            self.bridge.import_preset_from_file(path)

    # ------------------------------------------------------------------
    # Mixer & Global Tab
    # ------------------------------------------------------------------

    def _on_global_updated(self, gp: GlobalParams) -> None:
        self._snapshot.global_params = gp
        self._suppress_ui_signals = True
        try:
            mapping = {
                "master": (gp.master_vol, gp.master_switch),
                "instrument": (gp.instrument_vol, gp.instrument_switch),
                "usb": (gp.usb_vol, gp.usb_switch),
                "bluetooth": (gp.bluetooth_vol, gp.bluetooth_switch),
            }
            for key, (vol, sw) in mapping.items():
                slider, lbl, chk = self._mixer_controls[key]
                slider.setValue(vol)
                lbl.setText(str(vol))
                if chk is not None:
                    chk.setChecked(bool(sw))

            eq_vals = gp.global_eq
            for i, (sld, lbl) in enumerate(self._eq_controls):
                v = eq_vals[i] if i < len(eq_vals) else 0
                sld.setValue(v)
                lbl.setText(str(v))

            if not self._edt_bt_name.hasFocus():
                self._edt_bt_name.setText(gp.bluetooth_name)
            lang_idx = self._cmb_language.findData(gp.language)
            if lang_idx >= 0:
                self._cmb_language.setCurrentIndex(lang_idx)
            self._tools_tab.update_from_global(gp)
        finally:
            self._suppress_ui_signals = False
        self._render_device_summary()

    def _on_apply_bt_name(self) -> None:
        name = self._edt_bt_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Bluetooth Name", "Bluetooth name cannot be empty.")
            return
        if len(name.encode("utf-8")) > 20:
            QMessageBox.warning(self, "Bluetooth Name", "Bluetooth name must be at most 20 UTF-8 bytes.")
            return
        self.bridge.set_global_mixer(bluetooth_name=name)
        self.statusBar().showMessage(f"Updated Bluetooth name to '{name}'")

    def _on_language_changed(self, _index: int) -> None:
        if self._suppress_ui_signals:
            return
        lang = int(self._cmb_language.currentData() if self._cmb_language.currentData() is not None else 1)
        self.bridge.set_global_mixer(language=lang)

    def _on_mixer_slider(self, lbl: QLabel, kwarg: str, val: int) -> None:
        lbl.setText(str(val))
        if not self._suppress_ui_signals:
            self.bridge.set_global_mixer(**{kwarg: val})

    def _on_mixer_switch(self, kwarg: str, checked: bool) -> None:
        if not self._suppress_ui_signals:
            self.bridge.set_global_mixer(**{kwarg: 1 if checked else 0})

    def _on_global_eq_changed(self, _band_idx: int, lbl: QLabel, val: int) -> None:
        lbl.setText(str(val))
        if not self._suppress_ui_signals:
            vals = [sld.value() for sld, _ in self._eq_controls]
            self.bridge.set_global_mixer(global_eq=vals)

    def _render_device_summary(self) -> None:
        snap = self._snapshot
        if not snap.connected or snap.boot_info is None:
            self._lbl_device_summary.setText("Not connected. Plug in MOOER F15i via USB-C and click 'Connect USB'.")
            return
        b = snap.boot_info
        gp = snap.global_params
        gnr_str = (
            ", ".join(f"#{k}: {v}" for k, v in sorted(snap.gnr_slots.items()))
            if snap.gnr_slots
            else "(none)"
        )
        gir_str = (
            ", ".join(f"#{k}: {v}" for k, v in sorted(snap.gir_slots.items()))
            if snap.gir_slots
            else "(none)"
        )
        lines = [
            f"Transport:   {snap.transport_label}",
            f"Firmware:    {b.firmware_version}  (mode={'Application' if b.is_application else 'BootLoader'}, type={b.firmware_type})",
            f"Bluetooth:   {gp.bluetooth_name if gp else '--'}",
            f"Capacities:  {b.preset_count} Presets | {b.gnr_count} GNR | {b.gir_count} GIR | {b.drum_count} Drums | {b.looper_count} Looper",
            f"Custom GNR:  {gnr_str}",
            f"Custom GIR:  {gir_str}",
        ]
        self._lbl_device_summary.setText("\n".join(lines))

    # ------------------------------------------------------------------
    # Clean Shutdown
    # ------------------------------------------------------------------

    def closeEvent(self, event: object) -> None:  # noqa: N802
        self._tools_tab.shutdown()
        self.bridge.shutdown()
        super().closeEvent(event)  # type: ignore[arg-type]
