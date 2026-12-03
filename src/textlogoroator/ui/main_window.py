"""Main TextLogoroator window: controls on the left, live preview on the right.

The window holds no rendering logic. It builds a ``LogoSpec`` from the controls
and calls ``render_logo`` (see ``docs/design.md``, GUI).
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from textlogoroator.cli import render_argv
from textlogoroator.fonts import DEFAULT_FONT, FontError, bundled_fonts
from textlogoroator.paints import PAINT_SETS, PaintError
from textlogoroator.render import RenderError, render_logo
from textlogoroator.spec import DEFAULT_PADDING, DEFAULT_PAINT, DEFAULT_SIZE, DEFAULT_SUPERSAMPLE, LogoSpec
from textlogoroator.themes import (
    RGB,
    Palette,
    ThemeError,
    bundled_sample_theme,
    default_role_keys,
    load_themes,
)
from textlogoroator.ui.settings import EXPORT_DIR, FONT_DIR, THEME_DIR, RecentDirs, default_settings_path
from textlogoroator.ui.widgets.param_form import ParamForm
from textlogoroator.ui.widgets.preview import PreviewWidget

DEFAULT_TEXT = "LOGO"
PREVIEW_SUPERSAMPLE = 2
RENDER_DEBOUNCE_MS = 150
_BROWSE = "__browse__"
_RENDER_ERRORS = (ThemeError, FontError, PaintError, RenderError, OSError)


def _swatch_icon(rgb: RGB, size: int = 14) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(QColor(*rgb))
    return QIcon(pix)


def _hex(rgb: RGB) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def slugify(text: str) -> str:
    """File-name stem for ``text``: ``"Neon Night!"`` → ``"neon_night"``."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "logo"


class SwatchStrip(QWidget):
    """Row of color chips for the current palette (tooltip: key and hex)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(3)
        self.chips: list[QLabel] = []

    def set_palette(self, palette: Palette) -> None:
        for chip in self.chips:
            chip.deleteLater()
        self.chips = []
        for key, rgb in palette.colors.items():
            chip = QLabel()
            chip.setFixedHeight(18)
            chip.setMinimumWidth(12)
            chip.setToolTip(f"{key}  {_hex(rgb)}")
            chip.setStyleSheet(f"background-color: {_hex(rgb)}; border: 1px solid #C6CDD8; border-radius: 3px;")
            self._layout.addWidget(chip, stretch=1)
            self.chips.append(chip)


class MainWindow(QMainWindow):
    """Primary TextLogoroator window."""

    def __init__(self, theme_path: Path | None = None, settings_path: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle("TextLogoroator")
        self.resize(1120, 780)

        self.recent_dirs = RecentDirs(settings_path or default_settings_path())
        self._theme_path: Path | None = None
        self._themes: dict[str, Palette] = {}
        self._palette: Palette | None = None
        self._font_index = 0
        self._last_export: Path | None = None

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(RENDER_DEBOUNCE_MS)
        self._render_timer.timeout.connect(self.refresh_preview)

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 8)
        root.setSpacing(12)

        controls = QWidget()
        col = QVBoxLayout(controls)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(10)
        col.addWidget(self._build_text_group())
        col.addWidget(self._build_font_group())
        col.addWidget(self._build_theme_group())
        col.addWidget(self._build_paint_group())
        col.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(controls)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(360)
        root.addWidget(scroll)
        root.addWidget(self._build_preview_group(), stretch=1)

        if theme_path is None or not self.load_theme_file(theme_path):
            self.load_theme_file(bundled_sample_theme())
        self.refresh_preview()

    # ---- control groups -------------------------------------------------

    def _build_text_group(self) -> QGroupBox:
        box = QGroupBox("Text")
        layout = QVBoxLayout(box)
        self.text_edit = QPlainTextEdit(DEFAULT_TEXT)
        self.text_edit.setPlaceholderText("Logo text (Enter for a new line)")
        self.text_edit.setFixedHeight(64)
        self.text_edit.setTabChangesFocus(True)
        self.text_edit.textChanged.connect(self.schedule_render)
        layout.addWidget(self.text_edit)
        return box

    def _build_font_group(self) -> QGroupBox:
        box = QGroupBox("Font")
        form = QFormLayout(box)
        self.font_combo = QComboBox()
        for stem in bundled_fonts():
            self.font_combo.addItem(stem, stem)
        self.font_combo.insertSeparator(self.font_combo.count())
        self.font_combo.addItem("Browse…", _BROWSE)
        self._font_index = max(0, self.font_combo.findData(DEFAULT_FONT))
        self.font_combo.setCurrentIndex(self._font_index)
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        form.addRow("Font", self.font_combo)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(8, 2000)
        self.size_spin.setValue(DEFAULT_SIZE)
        self.size_spin.setSuffix(" px")
        self.size_spin.setKeyboardTracking(False)
        self.size_spin.valueChanged.connect(self.schedule_render)
        form.addRow("Size", self.size_spin)

        self.padding_spin = QSpinBox()
        self.padding_spin.setRange(0, 1000)
        self.padding_spin.setValue(DEFAULT_PADDING)
        self.padding_spin.setSuffix(" px")
        self.padding_spin.setKeyboardTracking(False)
        self.padding_spin.valueChanged.connect(self.schedule_render)
        form.addRow("Padding", self.padding_spin)
        return box

    def _build_theme_group(self) -> QGroupBox:
        box = QGroupBox("Theme")
        form = QFormLayout(box)

        file_row = QHBoxLayout()
        self.theme_label = QLabel("No theme")
        self.theme_label.setMinimumWidth(10)
        file_row.addWidget(self.theme_label, stretch=1)
        self.open_theme_button = QPushButton("Open…")
        self.open_theme_button.clicked.connect(self._open_theme_dialog)
        file_row.addWidget(self.open_theme_button)
        form.addRow("File", file_row)

        self.theme_name_combo = QComboBox()
        self.theme_name_combo.currentTextChanged.connect(self._on_theme_name_changed)
        form.addRow("Theme", self.theme_name_combo)

        self.swatches = SwatchStrip()
        form.addRow("Colors", self.swatches)

        self.background_combo = QComboBox()
        self.paint_role_combo = QComboBox()
        self.base_combo = QComboBox()
        for combo in (self.background_combo, self.paint_role_combo, self.base_combo):
            combo.currentIndexChanged.connect(self.schedule_render)
        form.addRow("Background", self.background_combo)
        form.addRow("Paint", self.paint_role_combo)
        form.addRow("Letter fill", self.base_combo)

        self.transparent_check = QCheckBox("Transparent background")
        self.transparent_check.toggled.connect(self.schedule_render)
        self.transparent_check.toggled.connect(self.background_combo.setDisabled)
        form.addRow("", self.transparent_check)
        return box

    def _build_paint_group(self) -> QGroupBox:
        box = QGroupBox("Paint")
        layout = QVBoxLayout(box)
        top = QHBoxLayout()
        self.paint_set_combo = QComboBox()
        self.param_stack = QStackedWidget()
        self.param_forms: dict[str, ParamForm] = {}
        for name, paint_set in PAINT_SETS.items():
            self.paint_set_combo.addItem(name)
            form = ParamForm(paint_set)
            form.changed.connect(self.schedule_render)
            self.param_forms[name] = form
            self.param_stack.addWidget(form)
        self.paint_set_combo.currentTextChanged.connect(self._on_paint_set_changed)
        top.addWidget(self.paint_set_combo, stretch=1)
        self.reset_params_button = QPushButton("Reset")
        self.reset_params_button.setToolTip("Reset this paint set's options to their defaults")
        self.reset_params_button.clicked.connect(lambda: self.current_param_form().reset())
        top.addWidget(self.reset_params_button)
        layout.addLayout(top)
        layout.addWidget(self.param_stack)
        self.paint_set_combo.setCurrentText(DEFAULT_PAINT)
        return box

    def _build_preview_group(self) -> QGroupBox:
        box = QGroupBox("Preview")
        layout = QVBoxLayout(box)
        self.preview = PreviewWidget()
        layout.addWidget(self.preview, stretch=1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.copy_command_button = QPushButton("Copy CLI Command")
        self.copy_command_button.setToolTip("Copy the textlogoroator render command for these settings")
        self.copy_command_button.clicked.connect(self.copy_cli_command)
        buttons.addWidget(self.copy_command_button)
        self.export_button = QPushButton("Export PNG…")
        self.export_button.setObjectName("primaryButton")
        self.export_button.clicked.connect(lambda: self.export_png())
        buttons.addWidget(self.export_button)
        layout.addLayout(buttons)
        return box

    # ---- themes ---------------------------------------------------------

    def load_theme_file(self, path: str | Path) -> bool:
        """Load every theme in a JSON theme file and select the first one."""
        resolved = Path(path)
        try:
            themes = load_themes(resolved)
        except ThemeError as exc:
            QMessageBox.warning(self, "Could Not Open Theme", str(exc))
            return False
        self._theme_path = resolved
        self._themes = themes
        self.theme_label.setText(resolved.name)
        self.theme_label.setToolTip(str(resolved))
        self.theme_name_combo.blockSignals(True)
        self.theme_name_combo.clear()
        self.theme_name_combo.addItems(list(themes))
        self.theme_name_combo.setEnabled(len(themes) > 1)
        self.theme_name_combo.blockSignals(False)
        self._apply_palette(next(iter(themes.values())))
        self.statusBar().showMessage(f"Opened theme {resolved.name}", 3000)
        return True

    def _open_theme_dialog(self) -> None:
        start = self.recent_dirs.get(THEME_DIR) or Path.home()
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Theme", str(start), "Theme JSON (*.json);;All Files (*)"
        )
        if path and self.load_theme_file(path):
            self.recent_dirs.set(THEME_DIR, Path(path).parent)

    def _on_theme_name_changed(self, name: str) -> None:
        if name in self._themes:
            self._apply_palette(self._themes[name])

    def _apply_palette(self, palette: Palette) -> None:
        """Show ``palette`` and refill the role combos, keeping selections whose key still exists."""
        self._palette = palette
        self.swatches.set_palette(palette)
        default_bg, default_paint = default_role_keys(palette)
        keep = {
            self.background_combo: self.background_combo.currentData() or default_bg,
            self.paint_role_combo: self.paint_role_combo.currentData() or default_paint,
            self.base_combo: self.base_combo.currentData(),
        }
        fallback = {self.background_combo: default_bg, self.paint_role_combo: default_paint, self.base_combo: None}
        for combo, wanted in keep.items():
            combo.blockSignals(True)
            combo.clear()
            if combo is self.base_combo:
                combo.addItem("None", None)
            for key, rgb in palette.colors.items():
                combo.addItem(_swatch_icon(rgb), key, key)
            index = combo.findData(wanted) if wanted is not None else 0
            if index < 0:
                index = combo.findData(fallback[combo]) if fallback[combo] is not None else 0
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self.schedule_render()

    def current_palette(self) -> Palette | None:
        return self._palette

    # ---- fonts and paint sets -----------------------------------------

    def _on_font_changed(self, index: int) -> None:
        if self.font_combo.itemData(index) != _BROWSE:
            self._font_index = index
            self.schedule_render()
            return
        start = self.recent_dirs.get(FONT_DIR) or Path.home()
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose Font", str(start), "Fonts (*.ttf *.otf *.ttc);;All Files (*)"
        )
        if path:
            self.add_font_file(path)
            self.recent_dirs.set(FONT_DIR, Path(path).parent)
        else:
            self.font_combo.blockSignals(True)
            self.font_combo.setCurrentIndex(self._font_index)
            self.font_combo.blockSignals(False)

    def add_font_file(self, path: str | Path) -> None:
        """Add a font file to the font list (once) and select it."""
        resolved = str(Path(path))
        index = self.font_combo.findData(resolved)
        if index < 0:
            index = self.font_combo.count() - 2  # before the separator
            self.font_combo.blockSignals(True)
            self.font_combo.insertItem(index, Path(resolved).name, resolved)
            self.font_combo.setItemData(index, resolved, Qt.ItemDataRole.ToolTipRole)
            self.font_combo.blockSignals(False)
        self.font_combo.setCurrentIndex(index)

    def _on_paint_set_changed(self, name: str) -> None:
        self.param_stack.setCurrentWidget(self.param_forms[name])
        self.schedule_render()

    def current_param_form(self) -> ParamForm:
        return self.param_forms[self.paint_set_combo.currentText()]

    # ---- spec, preview, export ------------------------------------------

    def current_spec(self, supersample: int = DEFAULT_SUPERSAMPLE) -> LogoSpec | None:
        """Build a ``LogoSpec`` from the controls (``None`` without a theme)."""
        if self._palette is None:
            return None
        return LogoSpec(
            text=self.text_edit.toPlainText(),
            palette=self._palette,
            font=self.font_combo.itemData(self._font_index),
            size=self.size_spin.value(),
            padding=self.padding_spin.value(),
            paint=self.paint_set_combo.currentText(),
            paint_params=self.current_param_form().params(),
            background_role=self.background_combo.currentData(),
            paint_role=self.paint_role_combo.currentData(),
            base_role=self.base_combo.currentData(),
            transparent=self.transparent_check.isChecked(),
            supersample=supersample,
        )

    def schedule_render(self) -> None:
        """Restart the debounce timer; the preview renders once edits pause."""
        self._render_timer.start()

    def refresh_preview(self) -> bool:
        """Render the preview now. Returns ``True`` on success."""
        self._render_timer.stop()
        spec = self.current_spec(PREVIEW_SUPERSAMPLE)
        if spec is None:
            self.preview.set_message("Open a theme to preview the logo")
            self._set_can_export(False)
            return False
        try:
            image = render_logo(spec)
        except _RENDER_ERRORS as exc:
            self.preview.set_message(str(exc))
            self._set_can_export(False)
            return False
        self.preview.set_image(image)
        self._set_can_export(True)
        self.statusBar().showMessage(f"{image.width}×{image.height} px")
        return True

    def _set_can_export(self, enabled: bool) -> None:
        self.export_button.setEnabled(enabled)
        self.copy_command_button.setEnabled(enabled)

    def default_export_dir(self) -> Path:
        remembered = self.recent_dirs.get(EXPORT_DIR)
        if remembered is not None:
            return remembered
        pictures = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        return Path(pictures) if pictures and Path(pictures).is_dir() else Path.home()

    def default_export_name(self) -> str:
        return f"{slugify(self.text_edit.toPlainText())}.png"

    def export_png(self, path: str | Path | None = None) -> Path | None:
        """Render at full quality and save a PNG. Asks for a path when ``path`` is ``None``."""
        spec = self.current_spec()
        if spec is None:
            return None
        if path is None:
            start = self.default_export_dir() / self.default_export_name()
            chosen, _ = QFileDialog.getSaveFileName(self, "Export PNG", str(start), "PNG Images (*.png)")
            if not chosen:
                return None
            path = chosen
        target = Path(path)
        if target.suffix.lower() != ".png":
            target = target.with_name(target.name + ".png")
        try:
            image = render_logo(spec)
            image.save(target, format="PNG")
        except _RENDER_ERRORS as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))
            return None
        self._last_export = target
        self.recent_dirs.set(EXPORT_DIR, target.parent)
        self.statusBar().showMessage(f"Exported {target.name} ({image.width}×{image.height})", 5000)
        return target

    def cli_command(self) -> str | None:
        """The POSIX-shell ``textlogoroator render`` command for the current settings."""
        spec = self.current_spec()
        if spec is None or self._theme_path is None:
            return None
        output = self._last_export or Path(self.default_export_name())
        theme_name = self._palette.name if len(self._themes) > 1 else None
        return shlex.join(render_argv(spec, self._theme_path, output, theme_name))

    def copy_cli_command(self) -> None:
        command = self.cli_command()
        if command is None:
            return
        QGuiApplication.clipboard().setText(command)
        self.statusBar().showMessage("Copied CLI command to clipboard", 3000)

