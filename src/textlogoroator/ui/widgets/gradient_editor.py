"""Layer gradient widgets: the From → To row, the draggable bar, and its settings."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from textlogoroator.blend import blend_steps
from textlogoroator.gradient import SETTINGS, SHAPES, SPANS, Gradient

_RAMP_ICON = Path(__file__).resolve().parents[2] / "assets" / "icons" / "ramp.svg"
_FROM_COLOR = QColor("#E4ECFA")
_TO_COLOR = QColor("#2E6CDC")
_HANDLE_COLOR = QColor("#1F242D")


class RampRow(QWidget):
    """A setting's normal (From) editor, plus a toggle that adds a To editor.

    ``value()`` is the To value, or ``None`` while the toggle is off. ``initial``
    gives the To value when the user turns the toggle on.
    """

    changed = Signal()

    def __init__(
        self,
        from_spin: QWidget,
        to_spin: QWidget,
        initial: Callable[[Any], Any],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.from_spin = from_spin
        self.to_spin = to_spin
        self._initial = initial
        self.arrow = QLabel("→")
        self.toggle = QToolButton()
        self.toggle.setObjectName("rampButton")
        self.toggle.setCheckable(True)
        self.toggle.setIcon(QIcon(str(_RAMP_ICON)))
        self.toggle.setIconSize(QSize(14, 14))
        to_spin.setToolTip("Value at the end of the gradient")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for spin in (from_spin, to_spin):
            spin.setMinimumWidth(72)
        layout.addWidget(from_spin, stretch=1)
        layout.addWidget(self.arrow)
        layout.addWidget(to_spin, stretch=1)
        layout.addWidget(self.toggle)
        self._show(False)
        self.toggle.clicked.connect(self._on_toggled)  # clicks only, not setChecked
        self._connect_to()

    def _show(self, on: bool) -> None:
        self.arrow.setVisible(on)
        self.to_spin.setVisible(on)
        self.toggle.setToolTip("Use one value" if on else "Fade this setting across the text")

    def _on_toggled(self, on: bool) -> None:
        if on:
            self._set_to(self._initial(self._from()))
        self._show(on)
        self.changed.emit()

    def value(self) -> Any:
        return self._to() if self.toggle.isChecked() else None

    # How to read and write the editors; a subclass can use other widgets.

    def _connect_to(self) -> None:
        self.to_spin.valueChanged.connect(self.changed)

    def _from(self) -> Any:
        return self.from_spin.value()

    def _to(self) -> Any:
        return float(self.to_spin.value())

    def _set_to(self, value: Any) -> None:
        self.to_spin.blockSignals(True)
        self.to_spin.setValue(round(value) if isinstance(self.to_spin, QSpinBox) else value)
        self.to_spin.blockSignals(False)

    def set_value(self, value: Any) -> None:
        """Show a To value, or turn the toggle off. Does not emit ``changed``."""
        if value is not None:
            self._set_to(value)
        self.toggle.setChecked(value is not None)
        self._show(value is not None)


class ColorRampRow(RampRow):
    """A ``RampRow`` with combos whose item data are theme keys."""

    def _connect_to(self) -> None:
        self.to_spin.currentIndexChanged.connect(self.changed)

    def _from(self) -> str | None:
        return self.from_spin.currentData()

    def _to(self) -> str | None:
        return self.to_spin.currentData()

    def _set_to(self, value: str | None) -> None:
        self.to_spin.blockSignals(True)
        self.to_spin.setCurrentIndex(self.to_spin.findData(value))
        self.to_spin.blockSignals(False)


class GradientBar(QWidget):
    """The fade from From (light) to To (dark), with draggable handles.

    The start and end triangles are below the bar; the midpoint diamond is on it.
    """

    changed = Signal()

    MARGIN = 8
    BAR_HEIGHT = 22
    _REACH = 10  # px from a handle that still grabs it

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.gradient = Gradient()
        self._dragging: str | None = None
        self.set_colors(None)
        self.setFixedHeight(self.BAR_HEIGHT + 14)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip("Drag the triangles to set the start and end, and the diamond to set the midpoint")

    def set_gradient(self, gradient: Gradient) -> None:
        self.gradient = gradient
        self.update()

    def set_colors(self, colors: tuple[QColor, QColor] | None) -> None:
        """Show a color fade; ``None`` shows the neutral blue."""
        start, end = colors or (_FROM_COLOR, _TO_COLOR)
        self._steps = [QColor(*rgb) for rgb in blend_steps(start.getRgb()[:3], end.getRgb()[:3])]
        self.update()

    # ---- geometry -------------------------------------------------------

    def _percent_x(self, percent: float) -> float:
        return self.MARGIN + percent / 100 * (self.width() - 2 * self.MARGIN)

    def handle_pos(self, name: str) -> QPointF:
        g = self.gradient
        if name == "mid":
            return QPointF(self._percent_x(g.start + (g.end - g.start) * g.mid / 100), self.BAR_HEIGHT / 2)
        return QPointF(self._percent_x(getattr(g, name)), self.BAR_HEIGHT + 7)

    def _handle_at(self, pos: QPointF) -> str | None:
        names = ("mid",) if pos.y() < self.BAR_HEIGHT else ("start", "end")
        name = min(names, key=lambda n: abs(self.handle_pos(n).x() - pos.x()))
        return name if abs(self.handle_pos(name).x() - pos.x()) <= self._REACH else None

    # ---- mouse ----------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = self._handle_at(event.position())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        name = self._handle_at(event.position())
        if name is not None:
            self._change(name, SETTINGS[name])

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._dragging is None:
            over = self._handle_at(pos) is not None
            self.setCursor(Qt.CursorShape.SizeHorCursor if over else Qt.CursorShape.ArrowCursor)
            return
        percent = (pos.x() - self.MARGIN) / max(1, self.width() - 2 * self.MARGIN) * 100
        if self._dragging == "mid":
            g = self.gradient
            percent = (percent - g.start) / (g.end - g.start) * 100
        self._change(self._dragging, round(percent))

    def _change(self, name: str, percent: float) -> None:
        g = self.gradient
        low, high = {"start": (0, g.end - 1), "end": (g.start + 1, 100), "mid": (1, 99)}[name]
        changed = dataclasses.replace(g, **{name: float(min(high, max(low, percent)))})
        # A fractional value from a recipe can leave less than 1 % between start and end.
        if changed != g and 0 <= changed.start < changed.end <= 100:
            self.set_gradient(changed)
            self.changed.emit()

    # ---- painting -------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bar = QRectF(self.MARGIN, 0.5, self.width() - 2 * self.MARGIN, self.BAR_HEIGHT - 1)
        outline = QPainterPath()
        outline.addRoundedRect(bar, 4, 4)
        painter.save()
        painter.setClipPath(outline)
        for x in range(int(bar.left()), int(bar.right()) + 1):
            t = self.gradient.position((x - bar.left()) / bar.width())
            painter.fillRect(x, 0, 1, self.BAR_HEIGHT, self._steps[round(t * 255)])
        painter.restore()
        painter.setPen(QPen(QColor("#C6CDD8"), 1))
        painter.drawPath(outline)

        painter.setBrush(_HANDLE_COLOR)
        painter.setPen(QPen(Qt.GlobalColor.white, 1.2))
        for name in ("start", "end"):
            x = self.handle_pos(name).x()
            y = self.BAR_HEIGHT + 1
            painter.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + 6, y + 11), QPointF(x - 6, y + 11)]))
        c = self.handle_pos("mid")
        painter.drawPolygon(
            QPolygonF([QPointF(c.x(), c.y() - 6), QPointF(c.x() + 6, c.y()), QPointF(c.x(), c.y() + 6), QPointF(c.x() - 6, c.y())])
        )


class GradientEditor(QWidget):
    """Where a layer's gradient runs: shape, **Reverse**, angle or center, the bar, and exact percentages."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._gradient = Gradient()
        self.shape_combo = QComboBox()
        for shape, label in zip(SHAPES, ("Linear", "Radial, outward", "Radial, inward"), strict=True):
            self.shape_combo.addItem(label, shape)
        self.shape_combo.currentIndexChanged.connect(lambda _index: self._update(shape=self.shape_combo.currentData()))
        self.span_combo = QComboBox()
        for span, label in zip(SPANS, ("The whole text", "Each letter"), strict=True):
            self.span_combo.addItem(label, span)
        self.span_combo.setToolTip("Run one gradient across the text, or restart it on each letter")
        self.span_combo.currentIndexChanged.connect(lambda _index: self._update(span=self.span_combo.currentData()))
        self.angle_spin = QDoubleSpinBox()
        self.angle_spin.setRange(-360, 360)
        self.angle_spin.setDecimals(1)
        self.angle_spin.setSingleStep(15)
        self.angle_spin.setWrapping(True)
        self.angle_spin.setSuffix("°")
        self.angle_spin.setKeyboardTracking(False)
        self.angle_spin.setToolTip("Direction: 0° is left to right, 90° is bottom to top")
        self.angle_spin.valueChanged.connect(lambda value: self._update(angle=value))
        self.reverse_button = QPushButton("Reverse")
        self.reverse_button.setToolTip("Run the gradient the other way")
        self.reverse_button.clicked.connect(self._reverse)
        self.bar = GradientBar()
        self.bar.changed.connect(self._on_bar_changed)

        shape_row = QHBoxLayout()
        shape_row.addWidget(self.shape_combo, stretch=1)
        shape_row.addWidget(self.reverse_button)
        self.center_spins: dict[str, QSpinBox] = {}
        self._center_row = QWidget()
        center_layout = QHBoxLayout(self._center_row)
        center_layout.setContentsMargins(0, 0, 0, 0)
        for name, prefix, tip in (
            ("center_x", "X ", "Center across the text: 0% is the left edge"),
            ("center_y", "Y ", "Center down the text: 0% is the top"),
        ):
            spin = QSpinBox()
            spin.setRange(0, 100)
            spin.setSingleStep(5)
            spin.setPrefix(prefix)
            spin.setSuffix("%")
            spin.setKeyboardTracking(False)
            spin.setToolTip(tip)
            spin.valueChanged.connect(lambda value, name=name: self._update(**{name: float(value)}))
            self.center_spins[name] = spin
            center_layout.addWidget(spin, stretch=1)
        form = self._form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Shape", shape_row)
        form.addRow("Across", self.span_combo)
        form.addRow("Angle", self.angle_spin)
        form.addRow("Center", self._center_row)

        percents = QHBoxLayout()
        percents.setSpacing(4)
        self.percent_spins: dict[str, QSpinBox] = {}
        for name, tip in (
            ("start", "Where the fade begins, across the text"),
            ("mid", "Where the halfway value falls, between start and end"),
            ("end", "Where the fade finishes, across the text"),
        ):
            spin = QSpinBox()
            spin.setRange(1 if name == "mid" else 0, 99 if name == "mid" else 100)
            spin.setPrefix(f"{name.capitalize()} ")
            spin.setSuffix("%")
            spin.setMinimumWidth(60)
            spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            spin.setKeyboardTracking(False)
            spin.setToolTip(tip)
            spin.valueChanged.connect(lambda value, name=name: self._update(**{name: float(value)}))
            self.percent_spins[name] = spin
            percents.addWidget(spin, stretch=1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(form)
        layout.addWidget(self.bar)
        layout.addLayout(percents)
        self.set_gradient(Gradient())

    def gradient(self) -> Gradient:
        """The gradient's position settings; ``to`` is not edited here."""
        return self._gradient

    def set_gradient(self, gradient: Gradient) -> None:
        """Show ``gradient``. Does not emit ``changed``."""
        self._gradient = gradient
        percent_spins = self.percent_spins | self.center_spins
        editors = (self.shape_combo, self.span_combo, self.angle_spin, *percent_spins.values())
        for editor in editors:
            editor.blockSignals(True)
        self.shape_combo.setCurrentIndex(self.shape_combo.findData(gradient.shape))
        self.span_combo.setCurrentIndex(self.span_combo.findData(gradient.span))
        self.angle_spin.setValue(gradient.angle)
        for name, spin in percent_spins.items():
            spin.setValue(round(getattr(gradient, name)))
        for editor in editors:
            editor.blockSignals(False)
        self._form.setRowVisible(self.angle_spin, not gradient.radial)
        self._form.setRowVisible(self._center_row, gradient.radial)
        self.bar.set_gradient(gradient)

    def _update(self, **changes: Any) -> None:
        g = dataclasses.replace(self._gradient, **changes)
        if g.start >= g.end:  # stop the edited handle just short of the other one
            g = dataclasses.replace(g, **({"start": max(0.0, g.end - 1)} if "start" in changes else {"end": min(100.0, g.start + 1)}))
        self.set_gradient(g)
        self.changed.emit()

    def _reverse(self) -> None:
        if self._gradient.radial:
            self._update(shape="radial-in" if self._gradient.shape == "radial-out" else "radial-out")
            return
        angle = self._gradient.angle + 180
        self._update(angle=angle - 360 if angle > 180 else angle)

    def _on_bar_changed(self) -> None:
        self.set_gradient(self.bar.gradient)
        self.changed.emit()
