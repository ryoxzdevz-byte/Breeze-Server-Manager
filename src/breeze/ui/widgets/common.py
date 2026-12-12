"""Small helpers to build themed widgets consistently."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QWidget,
)

from breeze.ui.theme.icons import icon
from breeze.ui.theme.tokens import TOKENS


def repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after a dynamic property changed."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def set_prop(widget: QWidget, name: str, value) -> None:
    """Set a dynamic style property and refresh the widget's style."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        repolish(widget)


def button(
    text: str = "",
    icon_name: str | None = None,
    *,
    variant: str = "secondary",
    tooltip: str | None = None,
    parent: QWidget | None = None,
    icon_color: str | None = None,
    tone: str | None = None,
) -> QPushButton:
    """A themed push button (``variant``: primary, secondary, danger, ghost, icon, nav).

    ``tone`` tints the hover/pressed colors by intent: ``success`` (start),
    ``warning`` (restart, auto fix) or ``danger`` (delete, stop, backup).
    """
    btn = QPushButton(text, parent)
    btn.setProperty("variant", variant)
    if tone:
        btn.setProperty("tone", tone)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        from breeze.ui.theme.tokens import TOKENS  # pylint: disable=import-outside-toplevel

        color = icon_color
        if color is None:
            color = {
                "primary": TOKENS.palette.text_on_accent,
                "secondary": TOKENS.palette.text_muted,
                "ghost": TOKENS.palette.text_muted,
                "danger": "#ffffff",
            }.get(variant)
        btn.setIcon(icon(icon_name, color))
        btn.setIconSize(QSize(18, 18))
    if tooltip:
        btn.setToolTip(tooltip)
        btn.setAccessibleName(tooltip)
    elif text:
        btn.setAccessibleName(text)
    return btn


def icon_button(icon_name: str, tooltip: str, *, parent: QWidget | None = None,
                color: str | None = None) -> QPushButton:
    """A square, borderless icon button with a tooltip (required for accessibility)."""
    return button("", icon_name, variant="icon", tooltip=tooltip, parent=parent, icon_color=color)


def label(text: str = "", role: str | None = None, *, parent: QWidget | None = None,
          wrap: bool = False) -> QLabel:
    """A themed label (``role``: display, headline, title, muted, caption, error, overline)."""
    lbl = QLabel(text, parent)
    if role:
        lbl.setProperty("role", role)
    if wrap:
        lbl.setWordWrap(True)
    return lbl


def chip(text: str = "", icon_name: str | None = None, *,
         parent: QWidget | None = None) -> QLabel:
    """A small pill of metadata (server type, version, RAM, players…)."""
    lbl = QLabel(text, parent)
    lbl.setProperty("role", "chip")
    if icon_name:
        lbl.setPixmap(icon(icon_name, TOKENS.palette.text_muted).pixmap(14))
    return lbl


class ToggleSwitch(QAbstractButton):
    """A real checkable button drawn as one switch (no text and no duplicate control)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ToggleSwitch")
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(38, 20)
        self.toggled.connect(self.update)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return self.size()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = TOKENS.palette
        checked = self.isChecked()
        track = self.rect().adjusted(1, 1, -1, -1)
        painter.setPen(QColor(palette.accent_hover) if self.hasFocus()
                       else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.accent if checked else "#2c2f35"))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        diameter = min(self.height() - 8, self.width() // 2)
        inset = (self.height() - diameter) / 2
        left = self.width() - diameter - inset if checked else inset
        knob = QRectF(left, inset, diameter, diameter).adjusted(1, 1, -1, -1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.text_on_accent if checked else palette.surface_raised))
        painter.drawEllipse(knob)


class NumberControl(QWidget):
    """A number changer: optional slider, minus/plus steppers and a spin box.

    It keeps the old text-editor API (:meth:`text`/:meth:`setText`) so existing
    callers keep working, while the visible control is a real value changer with
    a bounded range instead of a free-text box.
    """

    changed = Signal()

    def __init__(self, value, *, minimum: float | None = None,
                 maximum: float | None = None, step: float = 1,
                 decimals: int = 0, unit: str = "", slider: bool = True,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("NumberControl")
        self._decimals = max(0, int(decimals))
        self._unit = unit
        current = value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
        lo = minimum if minimum is not None else min(0, current)
        hi = maximum if maximum is not None else max(1000, current + 100)
        # Never clamp a value the user already has in the file.
        lo, hi = min(lo, current), max(hi, current)
        if hi <= lo:
            hi = lo + 1
        self._step = abs(step) or 1

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.slider: QSlider | None = None
        span = hi - lo
        if slider and self._decimals == 0 and span <= 400:
            self.slider = QSlider(Qt.Orientation.Horizontal)
            self.slider.setRange(int(lo), int(hi))
            self.slider.setSingleStep(max(1, int(self._step)))
            self.slider.setPageStep(max(1, int(span // 10) or 1))
            self.slider.setValue(int(current))
            self.slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.slider.setMinimumWidth(64)
            row.addWidget(self.slider, 1)

        self._minus = button("", "remove", variant="step", parent=self,
                             tooltip=_decrease_tooltip())
        row.addWidget(self._minus)

        if self._decimals:
            self.spin: QSpinBox | QDoubleSpinBox = QDoubleSpinBox(self)
            self.spin.setDecimals(self._decimals)
            self.spin.setRange(float(lo), float(hi))
            self.spin.setSingleStep(float(self._step))
            self.spin.setValue(float(current))
        else:
            self.spin = QSpinBox(self)
            self.spin.setRange(int(lo), int(hi))
            self.spin.setSingleStep(max(1, int(self._step)))
            self.spin.setValue(int(current))
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin.setFixedWidth(74)
        self.spin.setAccessibleName(self.objectName())
        row.addWidget(self.spin)

        self._plus = button("", "add", variant="step", parent=self,
                            tooltip=_increase_tooltip())
        row.addWidget(self._plus)
        if unit:
            unit_label = label(unit, "caption")
            unit_label.setObjectName("NumberUnit")
            row.addWidget(unit_label)

        self._minus.clicked.connect(lambda: self._bump(-1))
        self._plus.clicked.connect(lambda: self._bump(1))
        self.spin.valueChanged.connect(self._on_spin_changed)
        if self.slider is not None:
            self.slider.valueChanged.connect(self._on_slider_changed)

    # --------------------------------------------------------------- values

    def value(self):
        return self.spin.value()

    def setValue(self, value) -> None:  # noqa: N802 - Qt-style API
        self.spin.setValue(value)

    def text(self) -> str:
        if isinstance(self.spin, QDoubleSpinBox):
            return self.spin.cleanText()
        return str(self.spin.value())

    def setText(self, text: str) -> None:  # noqa: N802 - QLineEdit compatibility
        raw = str(text).strip()
        if not raw:
            return
        try:
            number = float(raw) if self._decimals else int(float(raw))
        except ValueError:
            return
        self.spin.setValue(number)

    def setToolTip(self, text: str) -> None:  # noqa: N802 - Qt API
        super().setToolTip(text)
        self.spin.setToolTip(text)
        if self.slider is not None:
            self.slider.setToolTip(text)

    # -------------------------------------------------------------- internals

    def _bump(self, direction: int) -> None:
        self.spin.setValue(self.spin.value() + direction * self._step)

    def _on_spin_changed(self, value) -> None:
        if self.slider is not None:
            self.slider.blockSignals(True)
            self.slider.setValue(int(round(value)))
            self.slider.blockSignals(False)
        self.changed.emit()

    def _on_slider_changed(self, value: int) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(value)
        self.spin.blockSignals(False)
        self.changed.emit()


def _increase_tooltip() -> str:
    from breeze.core.translations import translate  # pylint: disable=import-outside-toplevel
    return translate("Increase")


def _decrease_tooltip() -> str:
    from breeze.core.translations import translate  # pylint: disable=import-outside-toplevel
    return translate("Decrease")


def separator(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setObjectName("Separator")
    line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return line
