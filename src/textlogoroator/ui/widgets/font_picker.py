"""System font picker: searchable family combo, style combo, and font-file entries."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QCompleter, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from textlogoroator.fonts import FontError, FontFace, default_font, default_style, font_families, read_faces

_FAMILY = "family"
_FILE = "file"


def _data(kind: str, value: str) -> str:
    """Item data as a plain string: Qt's ``findData`` compares strings by value."""
    return f"{kind}\t{value}"


def _parse(data: str | None) -> tuple[str, str] | None:
    if not data:
        return None
    kind, _, value = data.partition("\t")
    return kind, value


class FontPicker(QWidget):
    """Pick a system font as family + style, or a font file.

    ``font()`` returns ``"Family:Style"`` for a system font, a path string for a
    font file, or ``None`` when no font is installed. Emits ``changed`` on edits
    and ``browseRequested`` when the **File…** button is clicked (the window
    owns the file dialog and its remembered folder).
    """

    changed = Signal()
    browseRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._families: dict[str, list[FontFace]] = font_families()

        self.family_combo = QComboBox()
        self.family_combo.setEditable(True)
        self.family_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.family_combo.setMaxVisibleItems(20)
        self.family_combo.lineEdit().setPlaceholderText("Search fonts…")
        completer = QCompleter(self.family_combo.model(), self.family_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.family_combo.setCompleter(completer)
        for family in self._families:
            self.family_combo.addItem(family, _data(_FAMILY, family))

        self.style_combo = QComboBox()
        # Size to a short name, not the longest of hundreds of family names.
        for combo in (self.family_combo, self.style_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
        self.file_button = QPushButton("File…")
        self.file_button.setToolTip("Use a font file (.ttf, .otf, .ttc)")
        self.file_button.clicked.connect(self.browseRequested)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.family_combo, stretch=1)
        top.addWidget(self.file_button)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        root.addLayout(top)
        root.addWidget(self.style_combo)

        try:
            initial = default_font().name
        except FontError:
            initial = None
        if initial is not None:
            self.set_font(initial, emit=False)
        else:
            self.family_combo.setEditText("")
            self.style_combo.setEnabled(False)

        self.family_combo.currentIndexChanged.connect(self._on_family_changed)
        self.family_combo.lineEdit().editingFinished.connect(self._on_family_edited)
        self.style_combo.currentIndexChanged.connect(self.changed)

    # ---- queries --------------------------------------------------------

    def families(self) -> list[str]:
        return list(self._families)

    def font(self) -> str | None:
        parsed = _parse(self.family_combo.currentData())
        if parsed is None:
            return None
        kind, value = parsed
        if kind == _FILE:
            return value
        style = self.style_combo.currentText()
        return f"{value}:{style}" if style else value

    # ---- changes --------------------------------------------------------

    def set_font(self, name: str, emit: bool = True) -> bool:
        """Select ``"Family[:Style]"`` (case-insensitive). Returns ``False`` if not installed."""
        family, _, style = name.partition(":")
        match = self._match_family(family)
        index = self.family_combo.findData(_data(_FAMILY, match)) if match is not None else -1
        if index < 0:
            return False
        self._select_family(index, wanted_style=style.strip() or None)
        if emit:
            self.changed.emit()
        return True

    def add_font_file(self, path: str | Path) -> bool:
        """Add a font file entry (once) and select it. Returns ``False`` if the file is not a font."""
        resolved = str(Path(path))
        if not read_faces(Path(resolved)):
            return False
        index = self.family_combo.findData(_data(_FILE, resolved))
        if index < 0:
            self.family_combo.blockSignals(True)
            self.family_combo.insertItem(0, f"{Path(resolved).name} (file)", _data(_FILE, resolved))
            self.family_combo.setItemData(0, resolved, Qt.ItemDataRole.ToolTipRole)
            self.family_combo.blockSignals(False)
            index = 0
        self._select_family(index)
        self.changed.emit()
        return True

    def _match_family(self, family: str) -> str | None:
        key = family.strip().casefold()
        return next((f for f in self._families if f.casefold() == key), None)

    def _select_family(self, index: int, wanted_style: str | None = None) -> None:
        """Select a family row and refill styles, keeping the current style name when possible."""
        keep = wanted_style or self.style_combo.currentText() or None
        self.family_combo.blockSignals(True)
        self.family_combo.setCurrentIndex(index)
        self.family_combo.blockSignals(False)
        kind, value = _parse(self.family_combo.itemData(index))

        self.style_combo.blockSignals(True)
        self.style_combo.clear()
        if kind == _FAMILY:
            faces = self._families[value]
            for face in faces:
                self.style_combo.addItem(face.style)
            styles = [f.style.casefold() for f in faces]
            if keep is not None and keep.casefold() in styles:
                self.style_combo.setCurrentIndex(styles.index(keep.casefold()))
            else:
                self.style_combo.setCurrentText(default_style(faces).style)
            self.style_combo.setEnabled(True)
        else:
            self.style_combo.setEnabled(False)
        self.style_combo.blockSignals(False)

    def _on_family_changed(self, index: int) -> None:
        if index >= 0:
            self._select_family(index)
            self.changed.emit()

    def _on_family_edited(self) -> None:
        """Typed text: select the matching family, else restore the current family's name."""
        text = self.family_combo.currentText()
        family = self._match_family(text)
        current = self.family_combo.currentIndex()
        if family is not None:
            index = self.family_combo.findData(_data(_FAMILY, family))
            if index != current:
                self._select_family(index)
                self.changed.emit()
                return
        if current >= 0:
            self.family_combo.setEditText(self.family_combo.itemText(current))
