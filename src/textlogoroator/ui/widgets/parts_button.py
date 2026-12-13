"""A button with a menu that chooses which parts of an SVG shape a layer fills."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QMouseEvent
from PySide6.QtWidgets import QComboBox, QMenu, QWidget

from textlogoroator.shapes import Part

WHOLE = "Whole shape"


class _StayOpenMenu(QMenu):
    """A menu that stays open when a check box item is clicked, so that several can be chosen."""

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        action = self.actionAt(event.position().toPoint())
        if action is not None and action.isCheckable() and action.isEnabled():
            action.trigger()
            return
        super().mouseReleaseEvent(event)


class PartsButton(QComboBox):
    """Looks like a combo box that shows the chosen parts; its menu has **Whole shape** and a
    check box for each part.

    ``selected()`` is the chosen part names in drawing order, or ``()`` for the whole shape.
    """

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(4)
        self.addItem(WHOLE)  # the one item shows the choice
        self._menu = _StayOpenMenu(self)
        self._whole = QAction(WHOLE, self, checkable=True)
        self._whole.triggered.connect(lambda: self._choose(()))
        self._actions: dict[str, QAction] = {}
        self._selected: tuple[str, ...] = ()
        self.set_parts([])

    def set_parts(self, parts: list[Part]) -> None:
        """Offer these parts. Chosen parts that are not among them are dropped."""
        self._menu.clear()
        self._menu.addAction(self._whole)
        self._menu.addSeparator()
        self._actions = {}
        for part in parts:
            label = part.name if part.name == part.kind else f"{part.name}  ({part.kind})"
            action = QAction(label, self, checkable=True)
            action.triggered.connect(lambda _checked=False, name=part.name: self._toggle(name))
            self._menu.addAction(action)
            self._actions[part.name] = action
        self.set_selected(self._selected)

    def set_selected(self, names: tuple[str, ...]) -> None:
        """Show ``names`` as chosen, without ``changed``."""
        self._selected = tuple(name for name in self._actions if name in names)
        self._whole.setChecked(not self._selected)
        for name, action in self._actions.items():
            action.setChecked(name in self._selected)
        text = ", ".join(self._selected) if self._selected else WHOLE
        self.setItemText(0, text)
        self.setToolTip(f"Fills: {text}" if self._selected else "This layer fills the whole shape. Click to choose parts")

    def selected(self) -> tuple[str, ...]:
        return self._selected

    def showPopup(self) -> None:
        self._menu.setMinimumWidth(self.width())
        self._menu.popup(self.mapToGlobal(self.rect().bottomLeft()))

    def text(self) -> str:
        return self.itemText(0)

    def _choose(self, names: tuple[str, ...]) -> None:
        self.set_selected(names)
        self.changed.emit()

    def _toggle(self, name: str) -> None:
        chosen = set(self._selected) ^ {name}
        self._choose(tuple(n for n in self._actions if n in chosen))
