"""Penguin Trashman: a small cleanup flourish, drawn rather than shipped.

When a server, backup, log or add-on is swept away the app shows a quiet card
in the corner: a penguin leans on a broom and the file slides out of the frame.
It is pure QPainter work, monochrome like the rest of the shell, and it removes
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

WIDTH = 284
HEIGHT = 148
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
        self._sweep.setDuration(1100)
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
        file_x = 116 + 98 * progress
        file_y = 38 - 6 * progress
        fade = max(0.0, 1.0 - max(0.0, progress - 0.55) / 0.45)
        if fade > 0:
            painter.setOpacity(fade)
            self._draw_file(painter, file_x, file_y)
            painter.setOpacity(1.0)

        # Broom first, so the flipper appears to hold it.
        handle_start = (78.0, 72.0)
        head_x = 102 + 48 * progress
        head_y = 106.0
        painter.setPen(QPen(QColor(p.text_muted), 2.4, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawLine(*handle_start, head_x, head_y)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.text))
        painter.drawRoundedRect(QRectF(head_x - 11, head_y - 3, 23, 7), 3, 3)
        painter.setPen(QPen(QColor(p.text_muted), 1.2, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        for offset in (-7, -2, 3, 8):
            painter.drawLine(head_x + offset, head_y + 3,
                             head_x + offset + 1.5, head_y + 9)

        self._draw_penguin(painter, 58.0, 38.0)

        # Caption in the same mono voice as the telemetry.
        font = QFont(self.font())
        font.setFamilies(["Poppins", "Segoe UI"])
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(QColor(p.text_muted))
        painter.drawText(QRectF(16, 120, WIDTH - 32, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         self._message)
        painter.end()

    def _draw_penguin(self, painter: QPainter, cx: float, top: float) -> None:
        """A compact, recognisable penguin: dark back, white belly and face."""
        p = TOKENS.palette

        # Soft shadow on the floor.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.surface_hover))
        painter.drawEllipse(QRectF(cx - 24, top + 64, 50, 8))

        # Feet.
        painter.setBrush(QColor(p.text_muted))
        painter.drawEllipse(QRectF(cx - 15, top + 60, 14, 7))
        painter.drawEllipse(QRectF(cx + 4, top + 60, 14, 7))

        # Back flipper, peeking out behind the body.
        painter.setBrush(QColor(p.surface_top))
        painter.setPen(QPen(QColor(p.text_muted), 1.4))
        painter.drawEllipse(QRectF(cx - 26, top + 27, 12, 30))

        # Head and body as one smooth silhouette.
        outline = QPainterPath()
        outline.moveTo(cx, top + 1)
        outline.cubicTo(cx + 15, top + 1, cx + 18, top + 11, cx + 18, top + 18)
        outline.cubicTo(cx + 24, top + 27, cx + 22, top + 50, cx + 18, top + 60)
        outline.cubicTo(cx + 11, top + 66, cx - 11, top + 66, cx - 18, top + 60)
        outline.cubicTo(cx - 22, top + 50, cx - 24, top + 27, cx - 18, top + 18)
        outline.cubicTo(cx - 18, top + 11, cx - 15, top + 1, cx, top + 1)
        outline.closeSubpath()
        painter.setPen(QPen(QColor(p.text_muted), 1.6))
        painter.setBrush(QColor(p.surface_top))
        painter.drawPath(outline)

        # White belly.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.text))
        painter.drawEllipse(QRectF(cx - 13, top + 25, 26, 37))

        # White face patches, then the dark eyes.
        painter.setBrush(QColor(p.text))
        painter.drawEllipse(QRectF(cx - 12, top + 8, 10, 14))
        painter.drawEllipse(QRectF(cx + 2, top + 8, 10, 14))
        painter.setBrush(QColor(p.background))
        painter.drawEllipse(QRectF(cx - 8.5, top + 12.5, 4, 5))
        painter.drawEllipse(QRectF(cx + 5.5, top + 12.5, 4, 5))
        painter.setBrush(QColor(p.text_muted))
        painter.drawEllipse(QRectF(cx - 7.5, top + 13, 1.3, 1.5))
        painter.drawEllipse(QRectF(cx + 6.5, top + 13, 1.3, 1.5))

        # Small beak.
        beak = QPainterPath()
        beak.moveTo(cx - 4, top + 22)
        beak.lineTo(cx + 5, top + 22)
        beak.lineTo(cx + 0.5, top + 28)
        beak.closeSubpath()
        painter.setBrush(QColor(p.text_muted))
        painter.drawPath(beak)

        # Front flipper reaching for the broom.
        painter.save()
        painter.translate(cx + 17, top + 30)
        painter.rotate(-18)
        painter.setBrush(QColor(p.surface_top))
        painter.setPen(QPen(QColor(p.text_muted), 1.4))
        painter.drawEllipse(QRectF(0, 0, 11, 28))
        painter.restore()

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


def sweep_from(widget: QWidget, message: str | None = None) -> PenguinSweep:
    """Show the cleanup card over the app shell that contains ``widget``."""
    host = widget.window()
    shell = host.findChild(QWidget, "Shell") if host is not None else None
    return sweep(shell or host or widget, message)
