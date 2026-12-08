"""Server state tag: a rounded pill with a status dot (FR-025)."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from breeze_core import ServerState

from breeze.core.server_manager import status_label
from breeze.ui.theme.tokens import TOKENS

_DOT = 6
_PAD_X = 8
_GAP = 6


def state_color(state: ServerState) -> str:
    p = TOKENS.palette
    return {
        ServerState.STOPPED: p.text_muted,
        ServerState.STARTING: p.warning,
        ServerState.RUNNING: p.success,
        ServerState.STOPPING: p.warning,
    }[ServerState(state)]


class StatusBadge(QWidget):
    """Shows a :class:`~breeze_core.ServerState`, or the running operation ("Backing up…")."""

    def __init__(self, state: ServerState = ServerState.STOPPED,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = ServerState(state)
        self._activity: str | None = None
        self._pulse = 1.0
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(1.0)
        self._anim.setKeyValueAt(0.5, 0.25)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(1100)
        self._anim.setLoopCount(-1)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._anim.valueChanged.connect(self._on_pulse)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_state(state)

    @property
    def state(self) -> ServerState:
        return self._state

    @property
    def activity(self) -> str | None:
        return self._activity

    @property
    def text(self) -> str:
        return self._activity or status_label(self._state)

    def _busy(self) -> bool:
        return self._activity is not None or self._state in (ServerState.STARTING,
                                                              ServerState.STOPPING)

    def set_activity(self, activity: str | None) -> None:
        """Show an operation (backup, restore...) instead of the state; ``None`` clears it."""
        if activity == self._activity:
            return
        self._activity = activity
        self.set_state(self._state)

    @property
    def pulsing(self) -> bool:
        return self._anim.state() == QVariantAnimation.State.Running

    def set_state(self, state: ServerState | str) -> None:
        self._state = ServerState(state)
        if self._busy():
            if not self.pulsing:
                self._anim.start()
        else:
            self._anim.stop()
            self._pulse = 1.0
        self.setAccessibleName(self.text)
        self.setToolTip(self.text)
        self.updateGeometry()
        self.update()

    def _on_pulse(self, value) -> None:
        self._pulse = float(value)
        self.update()

    def _tag_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(10)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        metrics = QFontMetrics(self._tag_font())
        return QSize(_PAD_X * 2 + _DOT + _GAP + metrics.horizontalAdvance(self.text),
                     max(24, metrics.height() + 9))

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(TOKENS.palette.warning if self._activity else state_color(self._state))
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2

        background = QColor(color)
        background.setAlpha(28)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(background)
        painter.drawRoundedRect(rect, radius, radius)

        outline = QColor(color)
        if self._state is ServerState.STOPPED and not self._activity:
            outline = QColor(TOKENS.palette.border_strong)
        outline.setAlpha(150)
        painter.setPen(QPen(outline, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, radius, radius)

        led = QColor(color)
        led.setAlphaF(self._pulse)
        cy = rect.center().y()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(led)
        painter.drawEllipse(QRectF(_PAD_X, cy - _DOT / 2, _DOT, _DOT))

        painter.setFont(self._tag_font())
        text_color = TOKENS.palette.warning_text if self._busy() else color.name()
        painter.setPen(QColor(text_color))
        text_rect = QRectF(_PAD_X + _DOT + _GAP, 0, rect.width(), rect.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         self.text)
