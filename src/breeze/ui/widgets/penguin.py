"""Penguin Trashman: a small cleanup flourish, drawn rather than shipped.

When a server, backup or mod is swept away the app shows a quiet card in the
corner: a penguin leans on a broom and the file slides out of the frame. It is
pure QPainter work, monochrome like the rest of the shell, and it removes
itself after about a second. Nothing loops and nothing runs in the tray.
"""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

from breeze.core.translations import translate as _
from breeze.ui.theme.tokens import TOKENS

WIDTH = 264
HEIGHT = 132
MARGIN = 24


class PenguinSweep(QWidget):
    """The cleanup card. Parent it to the window; call :func:`sweep` to show one."""

    def __init__(self, host: QWidget, message: str) -> None:
        super().__init__(host)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFixedSize(WIDTH, HEIGHT)
        self._message = message
        self._progress = 0.0

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)

        self._sweep = QPropertyAnimation(self, b"progress", self)
        self._sweep.setDuration(1000)
        self._sweep.setStartValue(0.0)
        self._sweep.setEndValue(1.0)
        self._sweep.setEasingCurve(QEasingCurve.Type.InOutCubic)

        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(TOKENS.motion.slow_ms)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.setEasingCurve(QEasingCurve.Type.InQuad)
        self._fade.finished.connect(self.deleteLater)
        self._sweep.finished.connect(self._fade.start)

    # ------------------------------------------------------------- animation

    def get_progress(self) -> float:
        return self._progress

    def set_progress(self, value: float) -> None:
        self._progress = value
        self.update()

    progress = Property(float, get_progress, set_progress)

    def start(self) -> None:
        """Place the card in the host's bottom-right corner and run once."""
        host = self.parentWidget()
        if host is not None:
            self.move(max(MARGIN, host.width() - WIDTH - MARGIN),
                      max(MARGIN, host.height() - HEIGHT - MARGIN))
        self.show()
        self.raise_()
        self._sweep.start()

    # --------------------------------------------------------------- painting

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        p = TOKENS.palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        card = QRectF(1, 1, WIDTH - 2, HEIGHT - 2)
        painter.setPen(QPen(QColor(p.border), 1))
        painter.setBrush(QColor(p.surface_raised))
        painter.drawRoundedRect(card, TOKENS.radii.card, TOKENS.radii.card)

        progress = self._progress

        # The file being swept out: slides right as the broom follows it.
        file_x = 86 + 108 * progress
        file_y = 40 - 8 * progress
        fade = max(0.0, 1.0 - max(0.0, progress - 0.55) / 0.45)
        if fade > 0:
            painter.setOpacity(fade)
            self._draw_file(painter, file_x, file_y)
            painter.setOpacity(1.0)

        self._draw_penguin(painter, 48, 44)

        # Broom: the handle pivots from the flipper, the head sweeps the floor.
        handle_end = (48 + 56 * progress, 98)
        painter.setPen(QPen(QColor(p.text_muted), 2, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawLine(74, 74, *handle_end)
        painter.setPen(QPen(QColor(p.text), 2, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawLine(handle_end[0] - 8, 96, handle_end[0] + 10, 96)

        # Caption in the same mono voice as the telemetry.
        font = QFont(self.font())
        font.setFamilies(["Poppins", "Segoe UI"])
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(QColor(p.text_muted))
        painter.drawText(QRectF(16, 104, WIDTH - 32, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         self._message)
        painter.end()

    def _draw_penguin(self, painter: QPainter, x: float, y: float) -> None:
        p = TOKENS.palette
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.text_muted))
        painter.drawEllipse(QRectF(x - 10, y + 34, 11, 6))   # left foot
        painter.drawEllipse(QRectF(x + 6, y + 34, 11, 6))    # right foot

        painter.setBrush(QColor(p.text))
        painter.drawEllipse(QRectF(x, y, 26, 38))            # body

        painter.setBrush(QColor(p.text))
        painter.drawEllipse(QRectF(x + 2, y - 10, 22, 22))   # head

        painter.setBrush(QColor(p.surface_raised))
        painter.drawEllipse(QRectF(x + 7, y + 8, 12, 26))    # belly

        painter.setBrush(QColor(p.background))
        painter.drawEllipse(QRectF(x + 7, y - 4, 3, 4))      # eye
        painter.drawEllipse(QRectF(x + 15, y - 4, 3, 4))     # eye

        painter.setBrush(QColor(p.text_disabled))
        painter.drawEllipse(QRectF(x + 12, y + 2, 6, 3))     # beak

        painter.setPen(QPen(QColor(p.text), 3, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawLine(x + 22, y + 14, x + 32, y + 24)     # flipper on broom
        painter.setPen(Qt.PenStyle.NoPen)

    def _draw_file(self, painter: QPainter, x: float, y: float) -> None:
        p = TOKENS.palette
        path = QPainterPath()
        path.moveTo(x, y)
        path.lineTo(x + 15, y)
        path.lineTo(x + 21, y + 6)
        path.lineTo(x + 21, y + 27)
        path.lineTo(x, y + 27)
        path.closeSubpath()
        painter.setPen(QPen(QColor(p.text_disabled), 1))
        painter.setBrush(QColor(p.surface_hover))
        painter.drawPath(path)

        painter.setPen(QPen(QColor(p.border_strong), 1))
        painter.drawLine(x + 4, y + 10, x + 16, y + 10)
        painter.drawLine(x + 4, y + 15, x + 16, y + 15)
        painter.drawLine(x + 4, y + 20, x + 12, y + 20)


def sweep(host: QWidget, message: str | None = None) -> PenguinSweep:
    """Show one cleanup card over ``host`` (no-owned window, deletes itself)."""
    widget = PenguinSweep(host, message or _("Swept away"))
    widget.start()
    return widget
