"""Gradient handles for the preview: where they are, how they move the gradient, how they look.

All points are in image pixels. ``scale`` is widget pixels per image pixel.
"""

from __future__ import annotations

import dataclasses
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from textlogoroator.gradient import Gradient, GradientField

Box = tuple[float, float, float, float]

REACH = 11  # widget px from a handle that still grabs it
_STALK = 40  # widget px from the center of the line to the rotation knob
_DARK = QColor("#1F242D")
_WHITE = QColor("#FFFFFF")
_FILL = {"start": QColor("#E4ECFA"), "end": QColor("#2E6CDC"), "mid": _DARK, "angle": QColor("#FFB020"), "center": _WHITE}

TIPS = {
    "start": "Drag to set where the fade starts",
    "mid": "Drag to set the midpoint",
    "end": "Drag to set where the fade ends",
    "angle": "Drag to turn the gradient (hold Shift for steps of 15°)",
    "center": "Drag to move the center",
}


class GradientHandles:
    """Handles for ``gradient``, which fades across ``box`` (the text, or one letter)."""

    def __init__(self, gradient: Gradient, box: Box, offset: tuple[float, float] = (0.0, 0.0)) -> None:
        self.gradient = gradient
        self.offset = offset
        dx, dy = offset
        self.box = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
        self.field = GradientField(gradient, self.box)
        left, top, right, bottom = self.box
        if gradient.radial:
            # The handles lie on the way to the farthest corner.
            self.center = QPointF(self.field.cx, self.field.cy)
            corner = max(
                ((x, y) for x in (left, right) for y in (top, bottom)),
                key=lambda p: math.hypot(p[0] - self.center.x(), p[1] - self.center.y()),
            )
            r = self.field.radius
            self.along = QPointF((corner[0] - self.center.x()) / r, (corner[1] - self.center.y()) / r)
        else:
            self.center = QPointF((left + right) / 2, (top + bottom) / 2)
            self.along = QPointF(*self.field.u)

    # ---- geometry -------------------------------------------------------

    def _point(self, percent: float) -> QPointF:
        """The point on the handle line at ``percent`` of the way across."""
        f = percent / 100
        if self.gradient.radial:
            return self.center + self.along * (self.field.radius * (1 - f if self.gradient.shape == "radial-in" else f))
        at_center = QPointF.dotProduct(self.center, self.along)
        return self.center + self.along * (self.field.low + (self.field.high - self.field.low) * f - at_center)

    def _percent(self, p: QPointF) -> float:
        if self.gradient.radial:
            f = math.hypot(p.x() - self.center.x(), p.y() - self.center.y()) / self.field.radius
            return 100 * (1 - f if self.gradient.shape == "radial-in" else f)
        return 100 * (QPointF.dotProduct(p, self.along) - self.field.low) / ((self.field.high - self.field.low) or 1)

    def points(self, scale: float) -> dict[str, QPointF]:
        g = self.gradient
        points = {}
        if g.radial:
            points["center"] = self.center
        else:
            points["angle"] = self.center + QPointF(self.along.y(), -self.along.x()) * (_STALK / scale)
        points["mid"] = self._point(g.start + (g.end - g.start) * g.mid / 100)
        points["start"], points["end"] = self._point(g.start), self._point(g.end)
        return points

    def handle_at(self, p: QPointF, scale: float) -> str | None:
        """The nearest handle in reach. The center wins when handles overlap."""
        name, distance = None, REACH + 0.001
        for candidate, point in self.points(scale).items():
            d = math.hypot(point.x() - p.x(), point.y() - p.y()) * scale
            if d < distance - 1:
                name, distance = candidate, d
        return name

    def dragged(self, name: str, p: QPointF, snap: bool = False) -> Gradient:
        """The gradient after handle ``name`` is dragged to ``p``."""
        g = self.gradient
        if name == "center":
            left, top, right, bottom = self.box
            x = (p.x() - left) / ((right - left) or 1) * 100
            y = (p.y() - top) / ((bottom - top) or 1) * 100
            x, y = (float(round(min(100, max(0, v)))) for v in (x, y))
            return dataclasses.replace(g, center_x=x, center_y=y)
        if name == "angle":
            turn = p - self.center
            if turn.isNull():
                return g
            step = 15 if snap else 1
            angle = round((math.degrees(math.atan2(-turn.y(), turn.x())) - 90) / step) * step
            return dataclasses.replace(g, angle=float(angle + 360 if angle <= -180 else angle))
        percent = self._percent(p)
        if name == "mid":
            percent = (percent - g.start) / (g.end - g.start) * 100
        return g.moved(name, round(percent))

    # ---- painting -------------------------------------------------------

    def paint(self, painter: QPainter, origin: QPointF, scale: float) -> None:
        """Draw in widget coordinates; image point (0, 0) is at ``origin``."""

        def to_widget(p: QPointF) -> QPointF:
            return origin + p * scale

        points = {name: to_widget(p) for name, p in self.points(scale).items()}
        center = to_widget(self.center)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for pen in (QPen(_WHITE, 3.5), QPen(_DARK, 1.5)):
            painter.setPen(pen)
            if self.gradient.radial:
                painter.drawLine(center, to_widget(self._point(0 if self.gradient.shape == "radial-in" else 100)))
            else:
                painter.drawLine(to_widget(self._point(0)), to_widget(self._point(100)))
                painter.drawLine(center, points["angle"])
        for pen in (QPen(_WHITE, 2.5), QPen(_DARK, 1, Qt.PenStyle.DashLine)):
            painter.setPen(pen)
            if self.gradient.radial:
                for name in ("start", "end"):
                    r = math.hypot(points[name].x() - center.x(), points[name].y() - center.y())
                    painter.drawEllipse(center, r, r)
            if self.gradient.span == "letter":
                left, top, right, bottom = self.box
                painter.drawRect(QRectF(to_widget(QPointF(left, top)), to_widget(QPointF(right, bottom))))

        for name in ("start", "end", "mid", "angle", "center"):
            if name not in points:
                continue
            p = points[name]
            painter.setBrush(_FILL[name])
            painter.setPen(QPen(_WHITE if name in ("mid", "end") else _DARK, 1.5))
            if name == "mid":
                painter.drawPolygon(QPolygonF([p + QPointF(0, -7), p + QPointF(7, 0), p + QPointF(0, 7), p + QPointF(-7, 0)]))
            else:
                r = 5.5 if name == "angle" else 7
                painter.drawEllipse(p, r, r)
            if name == "center":
                painter.drawLine(p + QPointF(-4, 0), p + QPointF(4, 0))
                painter.drawLine(p + QPointF(0, -4), p + QPointF(0, 4))
