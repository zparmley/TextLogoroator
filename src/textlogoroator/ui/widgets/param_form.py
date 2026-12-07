"""Form of paint-set parameter widgets, generated from the paint set's ``Params`` fields."""

from __future__ import annotations

import dataclasses
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from textlogoroator.fonts import is_font_file
from textlogoroator.paints import PaintSet, param_fields
from textlogoroator.ui.widgets.font_picker import FontPicker

_FLOAT_MAX = 10_000.0


def _label(name: str) -> str:
    return name.replace("_", " ").capitalize()


class FontField(QWidget):
    """A font param: **Same as text** (empty value), or a ``FontPicker``."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.same_check = QCheckBox("Same as text")
        self.picker = FontPicker()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.same_check)
        layout.addWidget(self.picker)
        self.same_check.toggled.connect(self.picker.setHidden)
        self.same_check.setChecked(True)
        self.same_check.toggled.connect(self.changed)
        self.picker.changed.connect(self.changed)

    def value(self) -> str:
        return "" if self.same_check.isChecked() else self.picker.font() or ""

    def set_value(self, font: str) -> None:
        if font:
            self.picker.add_font_file(font) if is_font_file(font) else self.picker.set_font(font)
        self.same_check.setChecked(not font)


class ParamForm(QWidget):
    """One editor widget per ``Params`` field. Emits ``changed`` on any edit.

    Field types map to widgets: ``bool`` → QCheckBox, ``choices`` → QComboBox,
    ``float`` → QDoubleSpinBox, ``int`` → QSpinBox, ``font`` → FontField, other
    ``str`` → QLineEdit. ``min``/``max`` metadata
    set the widget range; ``unit`` sets the suffix and step.
    """

    changed = Signal()

    def __init__(self, paint_set: PaintSet, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.paint_set = paint_set
        self.editors: dict[str, QWidget] = {}
        layout = QFormLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for f in param_fields(paint_set):
            editor = self._make_editor(f)
            editor.setToolTip(f.metadata.get("help", ""))
            self.editors[f.name] = editor
            layout.addRow(_label(f.name), editor)
        self.set_params(paint_set.Params())

    def _make_editor(self, f: dataclasses.Field) -> QWidget:
        meta = f.metadata
        ftype = str(f.type)
        if ftype == "bool":
            w = QCheckBox()
            w.toggled.connect(self.changed)
            return w
        if "choices" in meta:
            w = QComboBox()
            w.addItems(list(meta["choices"]))
            w.currentIndexChanged.connect(self.changed)
            return w
        if meta.get("font"):
            w = FontField()
            w.changed.connect(self.changed)
            return w
        if ftype == "str":
            w = QLineEdit()
            w.textChanged.connect(self.changed)
            return w
        if ftype == "int":
            w = QSpinBox()
            w.setRange(int(meta.get("min", -1_000_000)), int(meta.get("max", 1_000_000)))
        else:
            w = QDoubleSpinBox()
            w.setDecimals(1)
            w.setRange(float(meta.get("min", -_FLOAT_MAX)), float(meta.get("max", _FLOAT_MAX)))
            unit = meta.get("unit")
            if unit == "px":
                w.setSuffix(" px")
                w.setSingleStep(0.5)
            elif unit == "deg":
                w.setSuffix("°")
                w.setSingleStep(5.0)
                w.setWrapping(True)
        if meta.get("unit") == "%":
            w.setSuffix(" %")
        w.setKeyboardTracking(False)
        w.valueChanged.connect(self.changed)
        return w

    def params(self) -> Any:
        values: dict[str, Any] = {}
        for f in param_fields(self.paint_set):
            w = self.editors[f.name]
            if isinstance(w, QCheckBox):
                values[f.name] = w.isChecked()
            elif isinstance(w, QComboBox):
                values[f.name] = w.currentText()
            elif isinstance(w, QLineEdit):
                values[f.name] = w.text()
            elif isinstance(w, FontField):
                values[f.name] = w.value()
            elif isinstance(w, QSpinBox):
                values[f.name] = w.value()
            else:
                values[f.name] = float(w.value())
        return self.paint_set.Params(**values)

    def set_params(self, params: Any) -> None:
        """Show ``params`` in the editors, emitting ``changed`` once."""
        for f in param_fields(self.paint_set):
            w = self.editors[f.name]
            value = getattr(params, f.name)
            w.blockSignals(True)
            if isinstance(w, QCheckBox):
                w.setChecked(bool(value))
            elif isinstance(w, QComboBox):
                w.setCurrentText(str(value))
            elif isinstance(w, QLineEdit):
                w.setText(value)
            elif isinstance(w, FontField):
                w.set_value(value)
            else:
                w.setValue(value)
            w.blockSignals(False)
        self.changed.emit()

    def reset(self) -> None:
        self.set_params(self.paint_set.Params())
