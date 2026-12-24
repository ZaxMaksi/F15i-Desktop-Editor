"""Custom guitar-editor PySide6 widgets: RotaryKnob, SignalBlockCard (with Drag&Drop), TunerGaugeWidget, dialogs."""

from __future__ import annotations

import math

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QMouseEvent,
    QPainter,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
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

SLOT_MIME_TYPE = "application/x-f15i-slot"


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
    """One FX pedal block card in the horizontal signal chain with Drag-and-Drop reordering."""

    clicked = Signal(int)          # pos_1based
    toggled = Signal(int, bool)    # pos_1based, new_enabled
    moved = Signal(int, int)       # from_pos_1based, to_pos_1based

    def __init__(
        self,
        pos_1based: int,
        category_name: str,
        model_name: str,
        color_hex: str,
        enabled: bool,
        selected: bool,
        tooltip_extra: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.pos_1based = pos_1based
        self._color_hex = color_hex
        self._enabled = enabled
        self._selected = selected
        self._drop_hover = False
        self._drag_start_pos: QPoint | None = None

        self.setFixedSize(148, 122)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAcceptDrops(True)
        self.setObjectName("SignalBlockCard")
        tip_lines = [model_name]
        if tooltip_extra:
            tip_lines.append(tooltip_extra)
        tip_lines.append("Click to edit · Drag onto another block to reorder")
        self.setToolTip("\n".join(tip_lines))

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
        self._lbl_model = QLabel(model_name)
        self._lbl_model.setWordWrap(True)
        self._lbl_model.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_model.setContentsMargins(9, 0, 9, 0)
        font_px = 11 if len(model_name) > 20 else 12
        self._lbl_model.setStyleSheet(
            f"color: {'#F8FAFC' if enabled else '#64748B'}; font-size: {font_px}px; font-weight: 600;"
        )
        root.addWidget(self._lbl_model, 1)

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

        self._apply_card_style()

    def _apply_card_style(self) -> None:
        if self._drop_hover:
            border_color = "#38BDF8"
            border_w = 2
            bg = "#1E293B"
        else:
            border_color = "#F8FAFC" if self._selected else ("#3B4354" if self._enabled else "#232833")
            border_w = 2 if self._selected else 1
            bg = "#1D222D" if self._selected else ("#171B24" if self._enabled else "#13161D")
        self.setStyleSheet(
            f"QFrame#SignalBlockCard {{ background-color: {bg}; border: {border_w}px solid {border_color}; "
            "border-radius: 8px; }"
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
            self.clicked.emit(self.pos_1based)
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            return
        dist = (event.position().toPoint() - self._drag_start_pos).manhattanLength()
        if dist < QApplication.startDragDistance():
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(SLOT_MIME_TYPE, str(self.pos_1based).encode("ascii"))
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(event.position().toPoint())
        self._drag_start_pos = None
        drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasFormat(SLOT_MIME_TYPE):
            try:
                src = int(bytes(event.mimeData().data(SLOT_MIME_TYPE)).decode("ascii"))
            except ValueError:
                return
            if src != self.pos_1based:
                self._drop_hover = True
                self._apply_card_style()
                event.acceptProposedAction()

    def dragLeaveEvent(self, _event: QDragLeaveEvent) -> None:  # noqa: N802
        if self._drop_hover:
            self._drop_hover = False
            self._apply_card_style()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self._drop_hover = False
        self._apply_card_style()
        if event.mimeData().hasFormat(SLOT_MIME_TYPE):
            try:
                src = int(bytes(event.mimeData().data(SLOT_MIME_TYPE)).decode("ascii"))
            except ValueError:
                return
            if src != self.pos_1based:
                event.acceptProposedAction()
                self.moved.emit(src, self.pos_1based)


class TunerGaugeWidget(QWidget):
    """Chromatic pitch gauge for hardware CMD 0x45 and USB Audio tuner readings (-50..+50 cents)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._note = "--"
        self._cents = 0
        self._active = False
        self._freq_hz = 0.0
        self.setMinimumSize(360, 175)

    def set_reading(self, note: str, cents: int, active: bool, freq_hz: float = 0.0) -> None:
        self._note = note if active else "--"
        self._cents = max(-50, min(50, int(cents)))
        self._active = active
        self._freq_hz = float(freq_hz) if active else 0.0
        self.update()

    def paintEvent(self, _event: object) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        in_tune = self._active and abs(self._cents) <= 3

        # Background card
        p.setPen(QPen(QColor("#242936"), 1.5))
        p.setBrush(QColor("#12151D"))
        p.drawRoundedRect(QRectF(2, 2, w - 4, h - 4), 10, 10)

        # Scale bar (-50 .. 0 .. +50)
        bar_x = 34.0
        bar_w = w - 68.0
        bar_y = 40.0
        mid_x = bar_x + bar_w / 2.0

        # Draw tick marks every 10 cents
        for ct in range(-50, 51, 5):
            tx = mid_x + (ct / 50.0) * (bar_w / 2.0)
            is_major = ct % 10 == 0
            tick_h = 16.0 if ct == 0 else (11.0 if is_major else 6.0)
            if ct == 0:
                color = QColor("#22C55E") if in_tune else QColor("#64748B")
            else:
                color = QColor("#475569")
            p.setPen(QPen(color, 2.2 if ct == 0 else 1.2))
            p.drawLine(QPointF(tx, bar_y - tick_h / 2), QPointF(tx, bar_y + tick_h / 2))

        # Flat / Sharp labels
        lbl_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        p.setFont(lbl_font)
        p.setPen(QColor("#64748B"))
        p.drawText(QRectF(8, bar_y - 10, 22, 20), Qt.AlignmentFlag.AlignCenter, "b")
        p.drawText(QRectF(w - 30, bar_y - 10, 22, 20), Qt.AlignmentFlag.AlignCenter, "#")

        # Active pitch indicator pill
        if self._active:
            nx = mid_x + (self._cents / 50.0) * (bar_w / 2.0)
            needle_color = QColor("#22C55E") if in_tune else (QColor("#F59E0B") if abs(self._cents) <= 15 else QColor("#EF4444"))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(needle_color)
            p.drawRoundedRect(QRectF(nx - 4, bar_y - 14, 8, 28), 4, 4)

        # Big note readout
        note_font = QFont("Segoe UI", 42, QFont.Weight.ExtraBold)
        p.setFont(note_font)
        p.setPen(QColor("#22C55E") if in_tune else (QColor("#F8FAFC") if self._active else QColor("#475569")))
        p.drawText(QRectF(0, 68, w, 66), Qt.AlignmentFlag.AlignCenter, self._note)

        # Cents readout
        cents_font = QFont("Consolas", 11, QFont.Weight.Bold)
        p.setFont(cents_font)
        hz_part = f" · {self._freq_hz:.1f} Hz" if self._freq_hz > 0.0 else ""
        if not self._active:
            text = "Play a string..."
            c_col = QColor("#64748B")
        elif in_tune:
            text = f"IN TUNE ({self._cents:+d} ct){hz_part}"
            c_col = QColor("#22C55E")
        else:
            text = f"{self._cents:+d} cents{hz_part}"
            c_col = QColor("#F59E0B") if abs(self._cents) <= 15 else QColor("#EF4444")
        p.setPen(c_col)
        p.drawText(QRectF(0, h - 34, w, 24), Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class AddFxDialog(QDialog):
    """Modal dialog to choose a category & model when adding a new FX block."""

    def __init__(
        self,
        gnr_names: dict[int, str],
        gir_names: dict[int, str],
        parent: QWidget | None = None,
        use_original_names: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Effect Block")
        self.setMinimumWidth(420)
        self._gnr_names = gnr_names
        self._gir_names = gir_names
        self._use_original_names = use_original_names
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
            label = m.display_name(self._use_original_names)
            self.cmb_model.addItem(f"{label}{weight_tag}", m.mode)
        self._update_desc()

    def _update_desc(self) -> None:
        idx = self.cmb_model.currentIndex()
        if 0 <= idx < len(self._models):
            self.lbl_desc.setText(self._models[idx].display_description(self._use_original_names))
        else:
            self.lbl_desc.setText("")

    def selected_fx(self) -> tuple[int, int]:
        fx_type = int(self.cmb_category.currentData() or 1)
        mode = int(self.cmb_model.currentData() or 0)
        return fx_type, mode


class SavePresetDialog(QDialog):
    """Modal dialog to save/rename current preset to slot 1..80 (strictly <= 20 UTF-8 bytes)."""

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
        self.edt_name.textChanged.connect(self._update_counter)

        self.lbl_bytes = QLabel("")
        self.lbl_bytes.setStyleSheet("color: #94A3B8; font-size: 11px;")

        form.addRow("Target Slot (1..80):", self.spn_slot)
        form.addRow("Preset Name:", self.edt_name)
        layout.addLayout(form)
        layout.addWidget(self.lbl_bytes)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)

        self._update_counter()

    def _update_counter(self) -> None:
        text = self.edt_name.text().strip()
        nbytes = len(text.encode("utf-8"))
        valid = 0 < nbytes <= 20
        color = "#F87171" if nbytes > 20 else "#94A3B8"
        self.lbl_bytes.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.lbl_bytes.setText(f"{nbytes} / 20 bytes (UTF-8)")
        save_btn = self._buttons.button(QDialogButtonBox.StandardButton.Save)
        if save_btn is not None:
            save_btn.setEnabled(valid)

    def result_values(self) -> tuple[int, str]:
        return self.spn_slot.value(), self.edt_name.text().strip()
