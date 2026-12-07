"""Tiny smooth chart of the last N samples (line + soft area)."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from mcsc_gui.ui.theme.tokens import TOKENS

LINE_WIDTH = 1.8
DOT_RADIUS = 2.0


class Sparkline(QWidget):
    """A compact trend line with a soft gradient below it.

    The old "pixel bar" look is gone: the line is anti-aliased, the newest
    sample gets a dot and the area under the curve fades out, which stays
    readable in every theme.
    """

    def __init__(self, capacity: int = 60, color: str | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.capacity = capacity
        self._values: list[float] = []
        self._color = QColor(color or TOKENS.palette.accent)
        self.setMinimumHeight(24)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(120, 28)

    @property
    def values(self) -> list[float]:
        return list(self._values)

    def set_values(self, values: Iterable[float]) -> None:
        self._values = [float(v) for v in values][-self.capacity:]
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        if not self._values:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        top = max(self._values) or 1.0
        pad = DOT_RADIUS + 1.0
        bottom = h - pad
        usable = max(1.0, bottom - pad)

        def point(index: int, value: float) -> QPointF:
            if len(self._values) > 1:
                x = w - (len(self._values) - index - 1) * (
                    w / (len(self._values) - 1))
            else:
                x = w / 2
            y = bottom - (max(0.0, value) / top) * usable
            return QPointF(x, y)

        points = [point(index, value) for index, value in enumerate(self._values)]

        if len(points) == 1:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._color)
            painter.drawEllipse(points[0], DOT_RADIUS, DOT_RADIUS)
            return

        line = QPainterPath(points[0])
        for previous, current in zip(points, points[1:]):
            # A soft cubic curve keeps the trend smooth without overshooting.
            mid = QPointF((previous.x() + current.x()) / 2, previous.y())
            line.cubicTo(mid, QPointF(mid.x(), current.y()), current)

        area = QPainterPath(line)
        area.lineTo(points[-1].x(), bottom)
        area.lineTo(points[0].x(), bottom)
        area.closeSubpath()

        fill = QColor(self._color)
        fill.setAlpha(70)
        fade = QColor(self._color)
        fade.setAlpha(0)
        gradient = QLinearGradient(0, 0, 0, h)
        gradient.setColorAt(0.0, fill)
        gradient.setColorAt(1.0, fade)
        painter.fillPath(area, gradient)

        pen = QPen(self._color, LINE_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(points[-1], DOT_RADIUS, DOT_RADIUS)
