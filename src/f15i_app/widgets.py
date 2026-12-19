"""Custom guitar-editor PySide6 widgets: RotaryKnob, SignalBlockCard, AddFxDialog, SavePresetDialog."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from f15i_core.catalog import (
    CATEGORIES,
    FxModelSpec,
    ParamSpec,
    get_models_for_category,
)


class RotaryKnob(QWidget):
    """Studio rotary potentiometer with vertical drag, mouse wheel, and double-click center reset."""

    value_changed = Signal(int)

    def __init__(
        self,
        spec: ParamSpec,
        value: int = 0,
        accent_hex: str = "#3B82F6",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.spec = spec
        self._min = spec.min_val
        self._max = spec.max_val
        self._value = max(self._min, min(self._max, int(value)))
        self._default_value = (self._min + self._max) // 2
        self._accent = QColor(accent_hex)
        self._dragging = False
        self._drag_start_y = 0.0
        self._drag_start_val = self._value

        self.setFixedSize(96, 114)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setToolTip(f"{spec.name} ({self._min}..{self._max}) — drag up/down or scroll")

    @property
    def value(self) -> int:
        return self._value

    def set_value(self, value: int, emit: bool = False) -> None:
        clamped = max(self._min, min(self._max, int(value)))
        if clamped != self._value:
            self._value = clamped
            self.update()
            if emit:
                self.value_changed.emit(self._value)

    def _ratio(self) -> float:
        span = self._max - self._min
        if span <= 0:
            return 0.0
        return (self._value - self._min) / span

    def paintEvent(self, _event: object) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()

        # 1. Top parameter name label
        name_font = QFont("Segoe UI", 8)
        name_font.setWeight(QFont.Weight.DemiBold)
        p.setFont(name_font)
        p.setPen(QColor("#CBD5E1"))
        p.drawText(QRectF(2, 2, w - 4, 18), Qt.AlignmentFlag.AlignCenter, self.spec.name)

        # 2. Knob circle & arc geometry
        cx = w / 2.0
        cy = 54.0
        arc_r = 28.0
        arc_rect = QRectF(cx - arc_r, cy - arc_r, arc_r * 2, arc_r * 2)

        # Sweep from 225 deg (bottom-left) clockwise 270 deg to -45 deg (bottom-right)
        start_deg = 225.0
        total_span = -270.0
        ratio = self._ratio()

        # Background track arc
        track_pen = QPen(QColor("#2B313D"), 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.drawArc(arc_rect, int(start_deg * 16), int(total_span * 16))

        # Active value arc
        if ratio > 0.001:
            active_pen = QPen(self._accent, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(active_pen)
            p.drawArc(arc_rect, int(start_deg * 16), int(total_span * ratio * 16))

        # Inner metallic dial body
        body_r = 21.0
        p.setPen(QPen(QColor("#384152"), 1.5))
        p.setBrush(QColor("#1E232D"))
        p.drawEllipse(QPointF(cx, cy), body_r, body_r)

        # Pointer indicator line
        angle_deg = start_deg + total_span * ratio
        rad = math.radians(angle_deg)
        p1 = QPointF(cx + math.cos(rad) * 6.0, cy - math.sin(rad) * 6.0)
        p2 = QPointF(cx + math.cos(rad) * (body_r - 3.5), cy - math.sin(rad) * (body_r - 3.5))
        p.setPen(QPen(QColor("#F8FAFC"), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(p1, p2)

        # 3. Bottom live formatted value readout
        val_font = QFont("Consolas", 9)
        val_font.setWeight(QFont.Weight.Bold)
        p.setFont(val_font)
        p.setPen(QColor("#F1F5F9"))
        p.drawText(
            QRectF(2, h - 22, w - 4, 20),
            Qt.AlignmentFlag.AlignCenter,
            self.spec.format_value(self._value),
        )
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_start_y = event.position().y()
            self._drag_start_val = self._value
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            dy = self._drag_start_y - event.position().y()
            span = max(1, self._max - self._min)
            # Fine control when holding Shift
            px_full_sweep = 450.0 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 150.0
            delta = round((dy / px_full_sweep) * span)
            self.set_value(self._drag_start_val + delta, emit=True)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_value(self._default_value, emit=True)
            event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        delta_y = event.angleDelta().y()
        if delta_y == 0:
            return
        span = max(1, self._max - self._min)
        step = max(1, span // 50) if span > 200 else 1
        direction = 1 if delta_y > 0 else -1
        self.set_value(self._value + direction * step, emit=True)
        event.accept()


class SignalBlockCard(QFrame):
    """One FX pedal block card in the horizontal signal chain."""

    clicked = Signal(int)          # pos_1based
    toggled = Signal(int, bool)    # pos_1based, new_enabled

    def __init__(
        self,
        pos_1based: int,
        category_name: str,
        model_name: str,
        color_hex: str,
        enabled: bool,
        selected: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.pos_1based = pos_1based
        self._color_hex = color_hex
        self._enabled = enabled
        self._selected = selected

        self.setFixedSize(134, 118)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("SignalBlockCard")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 8)
        root.setSpacing(4)

        # Top colored category stripe
        stripe = QFrame()
        stripe.setFixedHeight(6)
        stripe.setStyleSheet(
            f"background-color: {color_hex if enabled else '#334155'}; "
            "border-top-left-radius: 7px; border-top-right-radius: 7px;"
        )
        root.addWidget(stripe)

        # Row: Slot # and Category badge
        top_row = QHBoxLayout()
        top_row.setContentsMargins(9, 2, 9, 0)
        lbl_pos = QLabel(f"#{pos_1based:02d}")
        lbl_pos.setStyleSheet("color: #64748B; font-size: 10px; font-weight: 700;")
        lbl_cat = QLabel(category_name)
        lbl_cat.setStyleSheet(
            f"color: {color_hex if enabled else '#94A3B8'}; font-size: 11px; font-weight: 700;"
        )
        top_row.addWidget(lbl_cat)
        top_row.addStretch()
        top_row.addWidget(lbl_pos)
        root.addLayout(top_row)

        # Model title
        lbl_model = QLabel(model_name)
        lbl_model.setWordWrap(True)
        lbl_model.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lbl_model.setContentsMargins(9, 0, 9, 0)
        lbl_model.setStyleSheet(
            f"color: {'#F8FAFC' if enabled else '#64748B'}; font-size: 12px; font-weight: 600;"
        )
        root.addWidget(lbl_model, 1)

        # Bypass toggle button
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(9, 0, 9, 0)
        self._btn_bypass = QPushButton("ON" if enabled else "OFF")
        self._btn_bypass.setFixedHeight(22)
        self._btn_bypass.setCursor(Qt.CursorShape.PointingHandCursor)
        if enabled:
            self._btn_bypass.setStyleSheet(
                f"QPushButton {{ background-color: {color_hex}; color: #FFFFFF; border: none; "
                "border-radius: 4px; font-size: 10px; font-weight: 700; }"
            )
        else:
            self._btn_bypass.setStyleSheet(
                "QPushButton { background-color: #1E2430; color: #64748B; border: 1px solid #334155; "
                "border-radius: 4px; font-size: 10px; font-weight: 700; }"
            )
        self._btn_bypass.clicked.connect(lambda: self.toggled.emit(self.pos_1based, not self._enabled))
        btn_row.addWidget(self._btn_bypass)
        root.addLayout(btn_row)

        border_color = "#F8FAFC" if selected else ("#3B4354" if enabled else "#232833")
        border_w = 2 if selected else 1
        bg = "#1D222D" if selected else ("#171B24" if enabled else "#13161D")
        self.setStyleSheet(
            f"QFrame#SignalBlockCard {{ background-color: {bg}; border: {border_w}px solid {border_color}; "
            "border-radius: 8px; }"
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.pos_1based)
            event.accept()


class AddFxDialog(QDialog):
    """Modal dialog to choose a category & model when adding a new FX block."""

    def __init__(
        self,
        gnr_names: dict[int, str],
        gir_names: dict[int, str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Effect Block")
        self.setMinimumWidth(380)
        self._gnr_names = gnr_names
        self._gir_names = gir_names
        self._models: list[FxModelSpec] = []

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.cmb_category = QComboBox()
        for fx_type, cat in CATEGORIES.items():
            # Skip CAB if no custom GIR slots exist on device
            if fx_type == 3 and not gir_names:
                continue
            self.cmb_category.addItem(cat.display_name, fx_type)
        self.cmb_category.currentIndexChanged.connect(self._populate_models)

        self.cmb_model = QComboBox()
        self.cmb_model.currentIndexChanged.connect(self._update_desc)

        self.lbl_desc = QLabel("")
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setStyleSheet("color: #94A3B8; font-size: 12px;")

        form.addRow("Category:", self.cmb_category)
        form.addRow("Model:", self.cmb_model)
        layout.addLayout(form)
        layout.addWidget(self.lbl_desc)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._populate_models()

    def _populate_models(self) -> None:
        fx_type = int(self.cmb_category.currentData() or 1)
        self._models = get_models_for_category(fx_type, self._gnr_names, self._gir_names)
        self.cmb_model.clear()
        for m in self._models:
            weight_tag = " [DSP 2x]" if m.dsp_weight > 1 else ""
            self.cmb_model.addItem(f"{m.name}{weight_tag}", m.mode)
        self._update_desc()

    def _update_desc(self) -> None:
        idx = self.cmb_model.currentIndex()
        if 0 <= idx < len(self._models):
            self.lbl_desc.setText(self._models[idx].description)
        else:
            self.lbl_desc.setText("")

    def selected_fx(self) -> tuple[int, int]:
        fx_type = int(self.cmb_category.currentData() or 1)
        mode = int(self.cmb_model.currentData() or 0)
        return fx_type, mode


class SavePresetDialog(QDialog):
    """Modal dialog to save/rename current preset to slot 1..80 (max 20 UTF-8 bytes)."""

    def __init__(
        self,
        current_slot: int,
        current_name: str,
        max_slots: int = 80,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Save Preset")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.spn_slot = QSpinBox()
        self.spn_slot.setRange(1, max_slots)
        self.spn_slot.setValue(max(1, min(max_slots, current_slot)))

        self.edt_name = QLineEdit(current_name)
        self.edt_name.setMaxLength(20)
        self.edt_name.textChanged.connect(self._update_counter)

        self.lbl_bytes = QLabel("")
        self.lbl_bytes.setStyleSheet("color: #94A3B8; font-size: 11px;")

        form.addRow("Target Slot (1..80):", self.spn_slot)
        form.addRow("Preset Name:", self.edt_name)
        layout.addLayout(form)
        layout.addWidget(self.lbl_bytes)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._update_counter()

    def _update_counter(self) -> None:
        nbytes = len(self.edt_name.text().encode("utf-8"))
        color = "#F87171" if nbytes > 20 else "#94A3B8"
        self.lbl_bytes.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.lbl_bytes.setText(f"{nbytes} / 20 bytes (UTF-8)")

    def result_values(self) -> tuple[int, str]:
        return self.spn_slot.value(), self.edt_name.text().strip()
