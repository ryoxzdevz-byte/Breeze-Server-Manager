"""RAM slider with the current value and a "suggested" marker."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QSlider, QVBoxLayout, QWidget

from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.common import label

TRACK_HEIGHT = 6
HANDLE_RADIUS = 8


class _MarkedSlider(QSlider):
    """A smooth rounded RAM track with a round handle and a suggested tick.

    The block-per-GB look was replaced by a modern track: a soft groove, an
    accent fill up to the value and a round handle. The suggested value is a
    small warning-colored dot above the groove. Keyboard, wheel, click and drag
    behave like a normal slider.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.suggested: int | None = None
        self.setMinimumHeight(HANDLE_RADIUS * 2 + 8)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # ------------------------------------------------------------ geometry

    def _ratio(self, value: int) -> float:
        span = self.maximum() - self.minimum()
        if span <= 0:
            return 0.0
        return min(1.0, max(0.0, (value - self.minimum()) / span))

    def _x_for(self, value: int) -> float:
        left = HANDLE_RADIUS
        right = self.width() - HANDLE_RADIUS
        return left + self._ratio(value) * max(0.0, right - left)

    def _value_at(self, x: float) -> int:
        left = HANDLE_RADIUS
        right = self.width() - HANDLE_RADIUS
        span = self.maximum() - self.minimum()
        ratio = min(1.0, max(0.0, (x - left) / max(1.0, right - left)))
        return self.minimum() + round(ratio * span)

    # --------------------------------------------------------------- mouse

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.isSliderDown():
            self.setSliderDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # --------------------------------------------------------------- paint

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        p = TOKENS.palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()

        center_y = self.height() / 2
        left = HANDLE_RADIUS
        right = self.width() - HANDLE_RADIUS
        groove = QRectF(left, center_y - TRACK_HEIGHT / 2,
                        max(0.0, right - left), TRACK_HEIGHT)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.surface_sunken))
        painter.drawRoundedRect(groove, TRACK_HEIGHT / 2, TRACK_HEIGHT / 2)

        handle_x = self._x_for(self.value())
        fill = QColor(p.accent if enabled else p.text_disabled)
        filled = QRectF(left, groove.top(), max(0.0, handle_x - left), TRACK_HEIGHT)
        painter.setBrush(fill)
        painter.drawRoundedRect(filled, TRACK_HEIGHT / 2, TRACK_HEIGHT / 2)

        # Suggested value: a small tick above the groove.
        if (self.suggested is not None
                and self.minimum() <= self.suggested <= self.maximum()):
            tick_x = self._x_for(self.suggested)
            painter.setBrush(QColor(p.warning))
            painter.drawEllipse(QRectF(tick_x - 2.5, groove.top() - 5, 5, 5))

        # Round handle with a thin ring so it reads on every background.
        ring = QColor(p.accent_hover if self.hasFocus() else p.surface_raised)
        painter.setPen(QPen(ring, 2))
        painter.setBrush(fill)
        painter.drawEllipse(QRectF(handle_x - HANDLE_RADIUS,
                                   center_y - HANDLE_RADIUS,
                                   HANDLE_RADIUS * 2, HANDLE_RADIUS * 2))


class RamSlider(QWidget):
    valueChanged = Signal(int)  # noqa: N815 - Qt naming

    def __init__(self, maximum: int, value: int, suggested: int | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS.spacing.xs)

        head = QHBoxLayout()
        head.addWidget(label(_("Dedicated RAM"), "title"), 1)
        self.value_label = label("", "title")
        self.value_label.setStyleSheet(f"color: {TOKENS.palette.accent};")
        head.addWidget(self.value_label)
        layout.addLayout(head)

        self.slider = _MarkedSlider(self)
        self.slider.setRange(1, max(1, maximum))
        self.slider.setPageStep(1)
        self.slider.suggested = suggested
        self.slider.setAccessibleName(_("Dedicated RAM"))
        self.slider.valueChanged.connect(self._on_change)
        layout.addWidget(self.slider)

        scale = QHBoxLayout()
        scale.addWidget(label("1 GB", "caption"))
        scale.addStretch(1)
        if suggested is not None:
            hint = label(_("Suggested for this device: {value} GB", value=suggested), "caption")
            scale.addWidget(hint)
            scale.addStretch(1)
        scale.addWidget(label(f"{max(1, maximum)} GB", "caption"))
        layout.addLayout(scale)

        self.slider.setValue(min(max(1, value), self.slider.maximum()))
        self._on_change(self.slider.value())

    def value(self) -> int:
        return self.slider.value()

    def setValue(self, value: int) -> None:  # noqa: N802 - Qt naming
        self.slider.setValue(value)

    def maximum(self) -> int:
        return self.slider.maximum()

    def _on_change(self, value: int) -> None:
        self.value_label.setText(f"{value} GB")
        self.slider.setToolTip(f"{value} GB")
        self.valueChanged.emit(value)
