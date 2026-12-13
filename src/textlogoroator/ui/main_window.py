"""Main TextLogoroator window: controls on the left, live preview on the right.

The window holds no rendering logic. It builds a ``LogoSpec`` from the controls
and calls ``render_logo`` (see ``docs/design.md``, GUI).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import dataclasses
import re
import shlex
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QAction, QBrush, QColor, QGuiApplication, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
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
from textlogoroator.export import save_logo
from textlogoroator.fonts import FontError, is_font_file, resolve_font
from textlogoroator.gradient import Gradient, gradient_limits
from textlogoroator.paints import PAINT_SETS, PaintError, font_fields, get_paint_set
from textlogoroator.recipes import RECIPE_SUFFIX, Recipe, RecipeError, load_recipe, save_recipe
from textlogoroator.render import RenderError, fade_box, render_logo
from textlogoroator.shapes import Part, ShapeError, shape_mask, shape_parts
from textlogoroator.spec import (
    DEFAULT_PADDING,
    DEFAULT_PAINT,
    DEFAULT_SIZE,
    DEFAULT_SUPERSAMPLE,
    LogoSpec,
    PaintLayer,
)
from textlogoroator.themes import (
    RGB,
    Palette,
    ThemeError,
    bundled_sample_theme,
    default_role_keys,
    load_bundled_themes,
    load_themes,
    next_layer_role,
)
from textlogoroator.ui.settings import (
    EXPORT_DIR,
    FONT_DIR,
    RECIPE_DIR,
    SHAPE_DIR,
    THEME_DIR,
    RecentDirs,
    default_settings_path,
)
from textlogoroator.ui.widgets.about import AboutDialog
from textlogoroator.ui.widgets.font_picker import FontPicker
from textlogoroator.ui.widgets.gradient_editor import ColorRampRow, GradientEditor, RampRow
from textlogoroator.ui.widgets.gradient_handles import GradientHandles
from textlogoroator.ui.widgets.param_form import FontField, ParamForm
from textlogoroator.ui.widgets.parts_button import PartsButton
from textlogoroator.ui.widgets.preview import PreviewWidget

DEFAULT_TEXT = "LOGO"
PREVIEW_SUPERSAMPLE = 2
RENDER_DEBOUNCE_MS = 150
_HIDDEN_LAYER_COLOR = QColor("#A3ABB8")
_RECIPE_FILTER = "Recipe Files (*.recipe.json *.json);;All Files (*)"
_RENDER_ERRORS = (ThemeError, FontError, PaintError, RenderError, OSError)
_EXPORT_FILTERS = {".png": "PNG Images (*.png)", ".svg": "SVG Images (*.svg)"}


def _with_export_suffix(path: Path, before: str = "", after: str = "") -> Path:
    """``path`` with a suffix that says which type to export.

    ``before`` and ``after`` are the file dialog's filters as it opened and closed. Some
    dialogs keep the old suffix when the user changes the filter.
    """
    wanted = next((suffix for suffix, name in _EXPORT_FILTERS.items() if name == after), ".png")
    if path.suffix.lower() not in _EXPORT_FILTERS:
        return path.with_name(path.name + wanted)
    if after in _EXPORT_FILTERS.values() and before != after and _EXPORT_FILTERS[path.suffix.lower()] == before:
        return path.with_suffix(wanted)
    return path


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


class _CurrentPageStack(QStackedWidget):
    """A stack that is as tall as its current page, not its tallest page."""

    def _fit(self, hint: QSize, page_hint: str) -> QSize:
        page = self.currentWidget()
        if page is not None:
            hint.setHeight(getattr(page, page_hint)().height())
        return hint

    def sizeHint(self) -> QSize:
        return self._fit(super().sizeHint(), "sizeHint")

    def minimumSizeHint(self) -> QSize:
        return self._fit(super().minimumSizeHint(), "minimumSizeHint")

    def hasHeightForWidth(self) -> bool:
        return False


@dataclass
class _LayerState:
    """Mutable GUI state for one paint layer."""

    paint: str = DEFAULT_PAINT
    role: str | None = None
    visible: bool = True
    offset_x: float = 0.0
    offset_y: float = 0.0
    opacity: float = 100.0
    gradient: Gradient | None = None
    parts: tuple[str, ...] = ()  # of the SVG shape; empty: all of it
    fill_role: str | None = None
    params_by_paint: dict[str, Any] = field(
        default_factory=lambda: {name: ps.Params() for name, ps in PAINT_SETS.items()}
    )

    @classmethod
    def from_paint_layer(cls, layer: PaintLayer, default_role: str) -> _LayerState:
        state = cls(
            paint=layer.paint,
            role=layer.role or default_role,
            visible=layer.visible,
            offset_x=layer.offset_x,
            offset_y=layer.offset_y,
            opacity=layer.opacity,
            gradient=layer.gradient,
            parts=layer.parts,
            fill_role=layer.fill_role,
        )
        if layer.params is not None:
            state.params_by_paint[layer.paint] = layer.params
        return state

    def supported_gradient(self) -> Gradient | None:
        """The gradient, without settings that the current paint set does not have."""
        if self.gradient is None:
            return None
        limits = gradient_limits(PAINT_SETS[self.paint])
        to = {name: value for name, value in self.gradient.to.items() if name in limits}
        gradient = dataclasses.replace(self.gradient, to=to)
        return gradient if gradient.active else None

    def to_paint_layer(self) -> PaintLayer:
        return PaintLayer(
            paint=self.paint,
            params=self.params_by_paint[self.paint],
            role=self.role,
            visible=self.visible,
            offset_x=self.offset_x,
            offset_y=self.offset_y,
            opacity=self.opacity,
            gradient=self.supported_gradient(),
            parts=self.parts,
            fill_role=self.fill_role,
        )

    def clone(self) -> _LayerState:
        return _LayerState(
            paint=self.paint,
            role=self.role,
            visible=self.visible,
            offset_x=self.offset_x,
            offset_y=self.offset_y,
            opacity=self.opacity,
            gradient=self.gradient,
            parts=self.parts,
            fill_role=self.fill_role,
            params_by_paint=dict(self.params_by_paint),
        )


@dataclass(frozen=True)
class _ThemeChoice:
    """One theme in the theme combo."""

    path: Path | None
    themes: dict[str, Palette]  # every theme in the file
    palette: Palette
    missing: bool = False  # the file was not found; colors are from a recipe

    def matches(self, other: _ThemeChoice) -> bool:
        if self.palette.name != other.palette.name or self.missing != other.missing:
            return False
        paths = [c.path and c.path.expanduser().resolve() for c in (self, other)]
        return paths[0] == paths[1]


class MainWindow(QMainWindow):
    """Primary TextLogoroator window."""

    def __init__(self, theme_path: Path | None = None, settings_path: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle("TextLogoroator")
        self.resize(1120, 780)

        self.recent_dirs = RecentDirs(settings_path or default_settings_path())
        self._theme_path: Path | None = None
        self._themes: dict[str, Palette] = {}  # every theme in the theme file
        self._bundled_themes = [
            _ThemeChoice(path, themes, palette)
            for path, themes in load_bundled_themes().items()
            for palette in themes.values()
        ]
        self._opened_themes: list[_ThemeChoice] = []  # from the last file that is not bundled
        self._theme_choices: list[_ThemeChoice] = []  # in the theme combo
        self._palette: Palette | None = None
        self._shape: Path | None = None  # an SVG drawn instead of the text
        self._parts: list[Part] = []  # of the shape
        self._preview_spec: LogoSpec | None = None  # the logo shown in the preview
        # Its gradient boxes, by span and parts.
        self._fade_boxes: dict[tuple[str, tuple[str, ...]], tuple[int, int, int, int] | None] = {}
        self._theme_file_missing = False  # showing colors saved in a recipe
        self._last_export: Path | None = None
        self._recipe_path: Path | None = None
        self._recipe_output: Path | None = None  # export path suggested by an opened recipe
        self._supersample = DEFAULT_SUPERSAMPLE
        # Stored bottom-to-top (index 0 is drawn first; -1 is on top).
        self._layers: list[_LayerState] = [_LayerState(paint=DEFAULT_PAINT)]
        self._selected_layer: int = 0
        self._syncing_layer_ui: bool = False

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
        scroll = self._controls_scroll = QScrollArea()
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

        self.about_action = QAction("About TextLogoroator", self)
        # On macOS, Qt moves this to the application menu.
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)
        self.about_action.triggered.connect(self.show_about)
        self.menuBar().addMenu("Help").addAction(self.about_action)

    def show_about(self) -> None:
        dialog = AboutDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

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
        self.shape_label = QLabel()
        self.shape_label.setMinimumWidth(10)
        self.shape_label.setVisible(False)
        layout.addWidget(self.shape_label)
        row = QHBoxLayout()
        self.shape_button = QPushButton("SVG Shape…")
        self.shape_button.setToolTip("Draw an SVG file instead of the text. Its colors are not used")
        self.shape_button.clicked.connect(self._open_shape_dialog)
        row.addWidget(self.shape_button)
        self.use_text_button = QPushButton("Use Text")
        self.use_text_button.setVisible(False)
        self.use_text_button.clicked.connect(lambda: self.set_shape(None))
        row.addWidget(self.use_text_button)
        row.addStretch(1)
        layout.addLayout(row)
        return box

    def _open_shape_dialog(self) -> None:
        start = self.recent_dirs.get(SHAPE_DIR) or Path.home()
        path, _ = QFileDialog.getOpenFileName(self, "Choose SVG Shape", str(start), "SVG Files (*.svg);;All Files (*)")
        if path and self.set_shape(path):
            self.recent_dirs.set(SHAPE_DIR, Path(path).parent)

    def set_shape(self, path: str | Path | None, warn: bool = True) -> bool:
        """Draw an SVG instead of the text, or the text again if ``path`` is ``None``.

        Returns ``False`` if the file cannot be used, and shows a warning if ``warn``.
        """
        parts: list[Part] = []
        if path is not None:
            path = Path(path).expanduser().absolute()
            try:
                shape_mask(path, 32)
                parts = shape_parts(path)
            except ShapeError as exc:
                if warn:
                    QMessageBox.warning(self, "Could Not Use SVG", str(exc))
                return False
        self._shape = path
        self._set_parts(parts, warn)
        self.text_edit.setVisible(path is None)
        self.shape_label.setVisible(path is not None)
        self.use_text_button.setVisible(path is not None)
        self.shape_button.setText("Change SVG…" if path is not None else "SVG Shape…")
        if path is not None:
            self.shape_label.setText(f"Shape: {path.name}")
            self.shape_label.setToolTip(str(path))
        self.size_spin.setToolTip("Height of the shape" if path is not None else "Font size")
        self.schedule_render()
        return True

    def _set_parts(self, parts: list[Part], warn: bool = True) -> None:
        """Offer the shape's parts to the layers. Layers lose parts that the shape does not have."""
        self._parts = parts
        names = {part.name for part in parts}
        dropped = []
        for layer in self._layers:
            kept = tuple(name for name in layer.parts if name in names)
            if kept != layer.parts:
                dropped += [name for name in layer.parts if name not in names]
                layer.parts = kept
        self.parts_button.set_parts(parts)
        self._editor_form.setRowVisible(self.parts_button, len(parts) > 1)
        self.layers_from_parts_button.setVisible(len(parts) > 1)
        self._refresh_layer_list()
        self._sync_layer_editor()
        if dropped and warn:
            gone = ", ".join(dict.fromkeys(dropped))
            self.statusBar().showMessage(f"The shape has no part {gone}; those layers now fill the whole shape", 6000)

    def layers_from_parts(self) -> bool:
        """Make one layer for each part of the shape, in drawing order. Asks before replacing several layers."""
        if len(self._parts) < 2:
            return False
        if len(self._layers) > 1 and QMessageBox.question(
            self,
            "One Layer per Part",
            f"Replace the {len(self._layers)} layers with one layer for each of the {len(self._parts)} parts?",
        ) != QMessageBox.StandardButton.Yes:
            return False
        first = self._layers[0]
        self._layers = []
        for part in self._parts:
            if not self._layers:
                layer = first.clone()
                layer.parts = (part.name,)
            else:
                used = [layer.role for layer in self._layers if layer.role is not None]
                role = next_layer_role(self._palette, used, self.background_combo.currentData()) if self._palette else None
                layer = _LayerState(paint=self._next_default_paint(), role=role, parts=(part.name,))
            self._layers.append(layer)
        self._selected_layer = len(self._layers) - 1
        self._refresh_layer_list()
        self._sync_layer_editor()
        self.schedule_render()
        return True

    def _build_font_group(self) -> QGroupBox:
        box = QGroupBox("Font")
        form = QFormLayout(box)
        self.font_picker = FontPicker()
        self.font_picker.changed.connect(self.schedule_render)
        self.font_picker.browseRequested.connect(self._open_font_dialog)
        form.addRow("Font", self.font_picker)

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
        self.theme_name_combo.currentIndexChanged.connect(self._on_theme_chosen)
        form.addRow("Theme", self.theme_name_combo)

        self.swatches = SwatchStrip()
        form.addRow("Colors", self.swatches)

        self.background_combo = QComboBox()
        self.base_combo = QComboBox()
        for combo in (self.background_combo, self.base_combo):
            combo.currentIndexChanged.connect(self.schedule_render)
        form.addRow("Background", self.background_combo)
        form.addRow("Letter fill", self.base_combo)

        self.transparent_check = QCheckBox("Transparent background")
        self.transparent_check.toggled.connect(self.schedule_render)
        self.transparent_check.toggled.connect(self.background_combo.setDisabled)
        form.addRow("", self.transparent_check)
        return box

    def _build_paint_group(self) -> QGroupBox:
        box = QGroupBox("Layers")
        layout = QVBoxLayout(box)

        self.layer_list = QListWidget()
        self.layer_list.setFixedHeight(104)
        self.layer_list.currentRowChanged.connect(self._on_layer_row_changed)
        self.layer_list.itemChanged.connect(self._on_layer_item_changed)
        layout.addWidget(self.layer_list)

        actions = QHBoxLayout()
        actions.setSpacing(4)
        self.add_layer_button = QPushButton("Add")
        self.add_layer_button.setObjectName("layerActionButton")
        self.add_layer_button.setToolTip("Add a new paint layer on top")
        self.add_layer_button.clicked.connect(lambda: self.add_layer())

        self.duplicate_layer_button = QPushButton("Dup")
        self.duplicate_layer_button.setObjectName("layerActionButton")
        self.duplicate_layer_button.setToolTip("Duplicate the selected layer")
        self.duplicate_layer_button.clicked.connect(self.duplicate_layer)

        self.remove_layer_button = QPushButton("Remove")
        self.remove_layer_button.setObjectName("layerActionButton")
        self.remove_layer_button.setToolTip("Remove the selected layer")
        self.remove_layer_button.clicked.connect(self.remove_layer)

        self.move_up_button = QPushButton("Up")
        self.move_up_button.setObjectName("layerActionButton")
        self.move_up_button.setToolTip("Move selected layer up (drawn on top)")
        self.move_up_button.clicked.connect(self.move_layer_up)

        self.move_down_button = QPushButton("Down")
        self.move_down_button.setObjectName("layerActionButton")
        self.move_down_button.setToolTip("Move selected layer down (drawn behind)")
        self.move_down_button.clicked.connect(self.move_layer_down)

        for btn in (
            self.add_layer_button,
            self.duplicate_layer_button,
            self.remove_layer_button,
            self.move_up_button,
            self.move_down_button,
        ):
            actions.addWidget(btn)
        layout.addLayout(actions)
        self.layers_from_parts_button = QPushButton("One Layer per Part")
        self.layers_from_parts_button.setToolTip("Make one layer for each part of the SVG shape")
        self.layers_from_parts_button.clicked.connect(self.layers_from_parts)
        self.layers_from_parts_button.setVisible(False)
        layout.addWidget(self.layers_from_parts_button)

        editor_form = self._editor_form = QFormLayout()
        paint_row = QHBoxLayout()
        self.paint_set_combo = QComboBox()
        self.param_stack = _CurrentPageStack()
        self.param_stack.currentChanged.connect(lambda _index: self.param_stack.updateGeometry())
        self.param_forms: dict[str, ParamForm] = {}
        for name, paint_set in PAINT_SETS.items():
            self.paint_set_combo.addItem(name)
            form = ParamForm(paint_set)
            form.changed.connect(self._on_param_form_changed)
            form.rampsChanged.connect(self._on_gradient_changed)
            for editor in form.editors.values():
                if isinstance(editor, FontField):
                    picker = editor.picker
                    picker.browseRequested.connect(lambda picker=picker: self._open_font_dialog(picker))
            self.param_forms[name] = form
            self.param_stack.addWidget(form)
        self.paint_set_combo.currentTextChanged.connect(self._on_paint_set_changed)
        paint_row.addWidget(self.paint_set_combo, stretch=1)
        self.reset_params_button = QPushButton("Reset")
        self.reset_params_button.setToolTip("Reset this layer's paint options to their defaults")
        self.reset_params_button.clicked.connect(lambda: self.current_param_form().reset())
        paint_row.addWidget(self.reset_params_button)
        editor_form.addRow("Paint", paint_row)

        self.paint_role_combo = QComboBox()
        self.paint_role_combo.currentIndexChanged.connect(self._on_layer_role_changed)
        self.to_role_combo = QComboBox()
        for combo in (self.paint_role_combo, self.to_role_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(4)
        self.color_ramp = ColorRampRow(self.paint_role_combo, self.to_role_combo, self._initial_to_role)
        self.to_role_combo.setToolTip("Color at the end of the gradient")
        self.color_ramp.changed.connect(self._on_gradient_changed)
        self.color_ramp.changed.connect(lambda: self._update_layer_item(self._selected_layer))
        editor_form.addRow("Color", self.color_ramp)

        self.fill_combo = QComboBox()
        self.fill_combo.setToolTip("Fill this layer's letters (or parts) with a color under its pattern")
        self.fill_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.fill_combo.setMinimumContentsLength(4)
        self.fill_combo.currentIndexChanged.connect(self._on_layer_fill_changed)
        editor_form.addRow("Fill", self.fill_combo)

        self.parts_button = PartsButton()
        self.parts_button.changed.connect(self._on_layer_parts_changed)
        editor_form.addRow("Parts", self.parts_button)

        offset_row = QHBoxLayout()
        self.offset_spins: dict[str, QDoubleSpinBox] = {}
        for name, prefix, tip in (
            ("offset_x", "X ", "Move this layer right (negative: left)"),
            ("offset_y", "Y ", "Move this layer down (negative: up)"),
        ):
            spin = QDoubleSpinBox()
            spin.setRange(-10_000, 10_000)
            spin.setDecimals(1)
            spin.setPrefix(prefix)
            spin.setSuffix(" px")
            spin.setToolTip(tip)
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(lambda value, name=name: self._on_layer_number_changed(name, value))
            self.offset_spins[name] = spin
            offset_row.addWidget(spin, stretch=1)
        editor_form.addRow("Offset", offset_row)

        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(0, 100)
        self.opacity_spin.setSingleStep(5)
        self.opacity_spin.setSuffix(" %")
        self.opacity_spin.setToolTip("Layer opacity: 100 % is solid, 0 % is invisible")
        self.opacity_spin.setKeyboardTracking(False)
        self.opacity_spin.valueChanged.connect(lambda value: self._on_layer_number_changed("opacity", float(value)))
        opacity_to = QSpinBox()
        opacity_to.setRange(0, 100)
        opacity_to.setSingleStep(5)
        opacity_to.setSuffix(" %")
        opacity_to.setKeyboardTracking(False)
        self.opacity_ramp = RampRow(self.opacity_spin, opacity_to, lambda value: 0 if value else 100)
        self.opacity_ramp.changed.connect(self._on_gradient_changed)
        editor_form.addRow("Opacity", self.opacity_ramp)
        layout.addLayout(editor_form)

        layout.addWidget(self.param_stack)

        self.gradient_box = QGroupBox("Gradient")
        self.gradient_editor = GradientEditor()
        self.gradient_editor.changed.connect(self._on_gradient_changed)
        QVBoxLayout(self.gradient_box).addWidget(self.gradient_editor)
        layout.addWidget(self.gradient_box)
        editor_form.setRowVisible(self.parts_button, False)
        self._refresh_layer_list()
        self._sync_layer_editor()
        return box

    def _build_preview_group(self) -> QGroupBox:
        box = QGroupBox("Preview")
        layout = QVBoxLayout(box)
        self.preview = PreviewWidget()
        self.preview.gradientDragged.connect(self._on_gradient_dragged)
        layout.addWidget(self.preview, stretch=1)
        buttons = QHBoxLayout()
        self.open_recipe_button = QPushButton("Open Recipe…")
        self.open_recipe_button.setToolTip("Restore a saved recipe: text, font, theme, layers and export path")
        self.open_recipe_button.setShortcut(QKeySequence.StandardKey.Open)
        self.open_recipe_button.clicked.connect(self._open_recipe_dialog)
        buttons.addWidget(self.open_recipe_button)
        self.save_recipe_button = QPushButton("Save Recipe…")
        self.save_recipe_button.setToolTip("Save all settings as a recipe file")
        self.save_recipe_button.setShortcut(QKeySequence.StandardKey.Save)
        self.save_recipe_button.clicked.connect(self._save_recipe_dialog)
        buttons.addWidget(self.save_recipe_button)
        buttons.addStretch(1)
        self.copy_command_button = QPushButton("Copy CLI Command")
        self.copy_command_button.setToolTip("Copy the textlogoroator render command for these settings")
        self.copy_command_button.clicked.connect(self.copy_cli_command)
        buttons.addWidget(self.copy_command_button)
        self.export_button = QPushButton("Export…")
        self.export_button.setObjectName("primaryButton")
        self.export_button.setToolTip("Save the logo as a PNG or SVG file")
        self.export_button.clicked.connect(lambda: self.export_logo())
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
        self._set_themes(resolved, themes, next(iter(themes.values())))
        self.statusBar().showMessage(f"Opened theme {resolved.name}", 3000)
        return True

    def _set_themes(
        self, path: Path | None, themes: dict[str, Palette], palette: Palette, missing: bool = False
    ) -> None:
        """List ``themes`` above the bundled ones, and use ``palette``."""
        current = _ThemeChoice(path, themes, palette, missing)
        if not any(c.matches(current) for c in self._bundled_themes):
            self._opened_themes = [_ThemeChoice(path, themes, p, missing) for p in themes.values()]
        self._theme_choices = [*self._opened_themes, *self._bundled_themes]
        combo = self.theme_name_combo
        combo.blockSignals(True)
        combo.clear()
        for i, choice in enumerate(self._theme_choices):
            if i and i == len(self._opened_themes):
                combo.insertSeparator(combo.count())
            combo.addItem(choice.palette.name, i)
        selected = next(i for i, c in enumerate(self._theme_choices) if c.matches(current))
        combo.setCurrentIndex(combo.findData(selected))
        combo.setEnabled(len(self._theme_choices) > 1)
        combo.blockSignals(False)
        self._use_theme(current)

    def _use_theme(self, choice: _ThemeChoice) -> None:
        path, themes, palette, missing = choice.path, choice.themes, choice.palette, choice.missing
        self._theme_path = path
        self._theme_file_missing = missing
        self._themes = themes
        name = path.name if path is not None else palette.name
        self.theme_label.setText(f"{name} (saved colors)" if missing else name)
        self.theme_label.setToolTip(f"{path or name}" + (" — file not found; using the recipe's colors" if missing else ""))
        self._apply_palette(palette)

    def _open_theme_dialog(self) -> None:
        start = self.recent_dirs.get(THEME_DIR) or Path.home()
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Theme", str(start), "Theme JSON (*.json);;All Files (*)"
        )
        if path and self.load_theme_file(path):
            self.recent_dirs.set(THEME_DIR, Path(path).parent)

    def _on_theme_chosen(self) -> None:
        index = self.theme_name_combo.currentData()
        if index is not None:
            self._use_theme(self._theme_choices[index])

    def _apply_palette(self, palette: Palette) -> None:
        """Show ``palette`` and refill the role combos, keeping selections whose key still exists."""
        self._palette = palette
        self.swatches.set_palette(palette)
        default_bg, _ = default_role_keys(palette)
        keep = {
            self.background_combo: self.background_combo.currentData() or default_bg,
            self.base_combo: self.base_combo.currentData(),
        }
        fallback = {self.background_combo: default_bg, self.base_combo: None}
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

        for combo in (self.paint_role_combo, self.to_role_combo, self.fill_combo):
            combo.blockSignals(True)
            combo.clear()
            if combo is self.fill_combo:
                combo.addItem("None", None)
            for key, rgb in palette.colors.items():
                combo.addItem(_swatch_icon(rgb), key, key)
            combo.blockSignals(False)

        bg_key = self.background_combo.currentData()
        used: list[str] = []
        for layer in self._layers:
            if layer.role not in palette.colors:
                layer.role = next_layer_role(palette, used, bg_key)
            used.append(layer.role)
            if layer.fill_role not in palette.colors:
                layer.fill_role = None
            gradient = layer.gradient
            if gradient is not None and gradient.to_role is not None and gradient.to_role not in palette.colors:
                to_role = next_layer_role(palette, [layer.role], bg_key)
                layer.gradient = dataclasses.replace(gradient, to_role=to_role)

        self._refresh_layer_list()
        self._sync_layer_editor()
        self.schedule_render()

    def current_palette(self) -> Palette | None:
        return self._palette

    # ---- fonts and paint sets -----------------------------------------

    def _open_font_dialog(self, picker: FontPicker | None = None) -> None:
        start = self.recent_dirs.get(FONT_DIR) or Path.home()
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose Font File", str(start), "Fonts (*.ttf *.otf *.ttc *.otc);;All Files (*)"
        )
        if path:
            self.add_font_file(path, picker)
            self.recent_dirs.set(FONT_DIR, Path(path).parent)

    def add_font_file(self, path: str | Path, picker: FontPicker | None = None) -> bool:
        """Use a font file. Shows a warning and returns ``False`` if it is not a readable font."""
        if (picker or self.font_picker).add_font_file(path):
            return True
        QMessageBox.warning(self, "Could Not Open Font", f"{Path(path).name} is not a readable font file.")
        return False

    # ---- layers ---------------------------------------------------------

    def _row_to_layer_index(self, row: int) -> int:
        return len(self._layers) - 1 - row

    def _layer_index_to_row(self, index: int) -> int:
        return len(self._layers) - 1 - index

    def _current_layer(self) -> _LayerState:
        return self._layers[self._selected_layer]

    def _layer_item_label(self, layer: _LayerState) -> str:
        parts = f" · {', '.join(layer.parts)}" if layer.parts else ""
        if not layer.role:
            return layer.paint + parts
        fade = f" → {layer.gradient.to_role}" if layer.gradient is not None and layer.gradient.to_role else ""
        return f"{layer.paint} ({layer.role}{fade}){parts}"

    def _refresh_layer_list(self) -> None:
        """Rebuild the QListWidget rows from ``self._layers`` (top layer first)."""
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        for layer in reversed(self._layers):
            item = QListWidgetItem(self._layer_item_label(layer))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked)
            if self._palette is not None and layer.role in self._palette.colors:
                item.setIcon(_swatch_icon(self._palette.colors[layer.role]))
            self._style_layer_item(item, layer.visible)
            self.layer_list.addItem(item)
        self.layer_list.setCurrentRow(self._layer_index_to_row(self._selected_layer))
        self.layer_list.blockSignals(False)
        self._update_layer_buttons()

    def _style_layer_item(self, item: QListWidgetItem, visible: bool) -> None:
        """Dim hidden layers. The app stylesheet draws the check box as an eye."""
        font = item.font()
        font.setItalic(not visible)
        item.setFont(font)
        item.setForeground(QBrush() if visible else QBrush(_HIDDEN_LAYER_COLOR))
        item.setToolTip(f"Click the eye to {'hide' if visible else 'show'} this layer")

    def _update_layer_item(self, layer_index: int) -> None:
        item = self.layer_list.item(self._layer_index_to_row(layer_index))
        if item is None:
            return
        layer = self._layers[layer_index]
        self.layer_list.blockSignals(True)
        item.setText(self._layer_item_label(layer))
        if self._palette is not None and layer.role in self._palette.colors:
            item.setIcon(_swatch_icon(self._palette.colors[layer.role]))
        self.layer_list.blockSignals(False)

    def _update_layer_buttons(self) -> None:
        count = len(self._layers)
        self.remove_layer_button.setEnabled(count > 1)
        self.move_up_button.setEnabled(self._selected_layer < count - 1)
        self.move_down_button.setEnabled(self._selected_layer > 0)

    def _sync_layer_editor(self) -> None:
        """Populate the selected-layer controls from ``self._current_layer()``."""
        layer = self._current_layer()
        self._syncing_layer_ui = True
        try:
            self.paint_set_combo.blockSignals(True)
            self.paint_set_combo.setCurrentText(layer.paint)
            self.paint_set_combo.blockSignals(False)
            self.param_stack.setCurrentWidget(self.param_forms[layer.paint])

            form = self.param_forms[layer.paint]
            form.blockSignals(True)
            form.set_params(layer.params_by_paint[layer.paint])
            form.blockSignals(False)

            for name, spin in self.offset_spins.items():
                spin.setValue(getattr(layer, name))
            self.opacity_spin.setValue(round(layer.opacity))

            self.paint_role_combo.blockSignals(True)
            if layer.role is not None:
                idx = self.paint_role_combo.findData(layer.role)
                if idx >= 0:
                    self.paint_role_combo.setCurrentIndex(idx)
            self.paint_role_combo.blockSignals(False)
            self.fill_combo.blockSignals(True)
            self.fill_combo.setCurrentIndex(max(0, self.fill_combo.findData(layer.fill_role)) if layer.fill_role else 0)
            self.fill_combo.blockSignals(False)
            self.parts_button.set_selected(layer.parts)
            self._sync_gradient()
        finally:
            self._syncing_layer_ui = False

    def _sync_gradient(self) -> None:
        layer = self._current_layer()
        gradient = layer.gradient or Gradient()
        self.param_forms[layer.paint].set_ramps(gradient.to)
        self.opacity_ramp.set_value(gradient.to.get("opacity"))
        self.color_ramp.set_value(gradient.to_role)
        self._update_bar_colors()
        self.gradient_editor.set_gradient(gradient)
        self.gradient_box.setVisible(layer.supported_gradient() is not None)

    def _initial_to_role(self, role: str | None) -> str | None:
        if self._palette is None:
            return None
        return next_layer_role(self._palette, [role] if role else [], self.background_combo.currentData())

    def _update_bar_colors(self) -> None:
        """Show the layer's color fade, if it has one, in the gradient bar."""
        layer = self._current_layer()
        keys = (layer.role, layer.gradient.to_role if layer.gradient is not None else None)
        colors = self._palette.colors if self._palette is not None else {}
        found = all(key in colors for key in keys)
        self.gradient_editor.bar.set_colors(tuple(QColor(*colors[key]) for key in keys) if found else None)

    def _on_gradient_changed(self) -> None:
        if self._syncing_layer_ui:
            return
        layer = self._current_layer()
        # Keep fades of other paint sets, in case the user switches back.
        limits = gradient_limits(PAINT_SETS[layer.paint])
        old = layer.gradient.to if layer.gradient is not None else {}
        to = {name: value for name, value in old.items() if name not in limits}
        to |= self.param_forms[layer.paint].ramps()
        opacity = self.opacity_ramp.value()
        if opacity is not None:
            to["opacity"] = opacity
        layer.gradient = dataclasses.replace(self.gradient_editor.gradient(), to=to, to_role=self.color_ramp.value())
        self._update_bar_colors()
        show = layer.supported_gradient() is not None
        if show and self.gradient_box.isHidden():
            # It opens below the toggle, maybe out of view. Wait for the new layout.
            QTimer.singleShot(0, lambda: self._controls_scroll.ensureWidgetVisible(self.gradient_box))
        self.gradient_box.setVisible(show)
        self.schedule_render()

    def _on_layer_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._layers):
            return
        self._selected_layer = self._row_to_layer_index(row)
        self._update_layer_buttons()
        self._sync_layer_editor()
        self._update_handles()

    def _on_layer_item_changed(self, item: QListWidgetItem) -> None:
        row = self.layer_list.row(item)
        if row < 0 or row >= len(self._layers):
            return
        layer = self._layers[self._row_to_layer_index(row)]
        visible = item.checkState() == Qt.CheckState.Checked
        if layer.visible != visible:
            layer.visible = visible
            self.layer_list.blockSignals(True)
            self._style_layer_item(item, visible)
            self.layer_list.blockSignals(False)
            self.schedule_render()

    def _next_default_paint(self) -> str:
        names = list(PAINT_SETS)
        if not names:
            return DEFAULT_PAINT
        used = {layer.paint for layer in self._layers}
        for name in names:
            if name not in used:
                return name
        return DEFAULT_PAINT

    def add_layer(self, paint: str | None = None, role: str | None = None) -> int:
        """Append a new layer on top of the stack and select it. Returns its bottom-to-top index."""
        chosen_paint = paint if paint is not None else self._next_default_paint()
        if role is not None:
            chosen_role: str | None = role
        elif self._palette is not None:
            used_roles = [layer.role for layer in self._layers if layer.role is not None]
            chosen_role = next_layer_role(self._palette, used_roles, self.background_combo.currentData())
        else:
            chosen_role = None
        self._layers.append(_LayerState(paint=chosen_paint, role=chosen_role))
        self._selected_layer = len(self._layers) - 1
        self._refresh_layer_list()
        self._sync_layer_editor()
        self.schedule_render()
        return self._selected_layer

    def duplicate_layer(self) -> int:
        """Duplicate the selected layer directly above it and select the copy."""
        insert_at = self._selected_layer + 1
        self._layers.insert(insert_at, self._current_layer().clone())
        self._selected_layer = insert_at
        self._refresh_layer_list()
        self._sync_layer_editor()
        self.schedule_render()
        return self._selected_layer

    def remove_layer(self) -> bool:
        """Remove the selected layer (no-op if only one layer remains)."""
        if len(self._layers) <= 1:
            return False
        self._layers.pop(self._selected_layer)
        self._selected_layer = min(self._selected_layer, len(self._layers) - 1)
        self._refresh_layer_list()
        self._sync_layer_editor()
        self.schedule_render()
        return True

    def move_layer_up(self) -> bool:
        """Move the selected layer one step closer to the top (drawn on top)."""
        idx = self._selected_layer
        if idx >= len(self._layers) - 1:
            return False
        self._layers[idx], self._layers[idx + 1] = self._layers[idx + 1], self._layers[idx]
        self._selected_layer = idx + 1
        self._refresh_layer_list()
        self.schedule_render()
        return True

    def move_layer_down(self) -> bool:
        """Move the selected layer one step closer to the bottom (drawn behind)."""
        idx = self._selected_layer
        if idx <= 0:
            return False
        self._layers[idx], self._layers[idx - 1] = self._layers[idx - 1], self._layers[idx]
        self._selected_layer = idx - 1
        self._refresh_layer_list()
        self.schedule_render()
        return True

    def _on_paint_set_changed(self, name: str) -> None:
        if self._syncing_layer_ui or name not in self.param_forms:
            return
        layer = self._current_layer()
        layer.paint = name
        self.param_stack.setCurrentWidget(self.param_forms[name])
        form = self.param_forms[name]
        self._syncing_layer_ui = True
        try:
            form.blockSignals(True)
            form.set_params(layer.params_by_paint[name])
            form.blockSignals(False)
            self._sync_gradient()
        finally:
            self._syncing_layer_ui = False
        self._update_layer_item(self._selected_layer)
        self.schedule_render()

    def _on_layer_role_changed(self, _index: int) -> None:
        if self._syncing_layer_ui:
            return
        role = self.paint_role_combo.currentData()
        if role is None:
            return
        self._current_layer().role = role
        self._update_bar_colors()
        self._update_layer_item(self._selected_layer)
        self.schedule_render()

    def _on_layer_fill_changed(self, _index: int) -> None:
        if self._syncing_layer_ui:
            return
        self._current_layer().fill_role = self.fill_combo.currentData()
        self.schedule_render()

    def _on_layer_parts_changed(self) -> None:
        if self._syncing_layer_ui:
            return
        self._current_layer().parts = self.parts_button.selected()
        self._update_layer_item(self._selected_layer)
        self._update_handles()
        self.schedule_render()

    def _on_layer_number_changed(self, name: str, value: float) -> None:
        if self._syncing_layer_ui:
            return
        setattr(self._current_layer(), name, value)
        self.schedule_render()

    def _on_param_form_changed(self) -> None:
        if self._syncing_layer_ui:
            return
        layer = self._current_layer()
        layer.params_by_paint[layer.paint] = self.param_forms[layer.paint].params()
        self.schedule_render()

    def current_param_form(self) -> ParamForm:
        return self.param_forms[self.paint_set_combo.currentText()]

    # ---- spec, preview, export ------------------------------------------

    def current_spec(self, supersample: int | None = None) -> LogoSpec | None:
        """Build a ``LogoSpec`` from the controls (``None`` without a theme)."""
        if self._palette is None:
            return None
        layers = tuple(layer.to_paint_layer() for layer in self._layers)
        first = layers[0]
        return LogoSpec(
            text=self.text_edit.toPlainText(),
            shape=self._shape,
            palette=self._palette,
            font=self.font_picker.font(),
            size=self.size_spin.value(),
            padding=self.padding_spin.value(),
            paint=first.paint,
            paint_params=first.params,
            background_role=self.background_combo.currentData(),
            paint_role=first.role,
            base_role=self.base_combo.currentData(),
            transparent=self.transparent_check.isChecked(),
            supersample=supersample if supersample is not None else self._supersample,
            layers=layers,
        )

    def schedule_render(self) -> None:
        """Restart the debounce timer; the preview renders once edits pause.

        While a gradient handle is dragged, the preview also renders during the drag.
        """
        if not (self.preview.is_dragging() and self._render_timer.isActive()):
            self._render_timer.start()
        self._update_handles()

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
        self._fade_boxes = {}
        self._preview_spec = spec
        self._update_handles()
        self._set_can_export(True)
        self.statusBar().showMessage(f"{image.width}×{image.height} px")
        return True

    def _update_handles(self) -> None:
        """Show the selected layer's gradient handles on the preview."""
        layer = self._current_layer()
        gradient = layer.supported_gradient() if layer.visible else None
        box = None
        if gradient is not None and self._preview_spec is not None:
            # Measured in the logo that is on the screen, which can be older than the controls.
            key = (gradient.span, layer.parts)
            if key not in self._fade_boxes:
                self._fade_boxes[key] = fade_box(self._preview_spec, gradient.span, layer.parts)
            box = self._fade_boxes[key]
        offset = (layer.offset_x, layer.offset_y)
        self.preview.set_handles(GradientHandles(gradient, box, offset) if box is not None else None)

    def _on_gradient_dragged(self, gradient: Gradient) -> None:
        self.gradient_editor.set_gradient(gradient)
        self._on_gradient_changed()

    def _set_can_export(self, enabled: bool) -> None:
        self.export_button.setEnabled(enabled)
        self.copy_command_button.setEnabled(enabled and self.cli_command() is not None)

    def default_export_dir(self) -> Path:
        remembered = self.recent_dirs.get(EXPORT_DIR)
        if remembered is not None:
            return remembered
        pictures = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        return Path(pictures) if pictures and Path(pictures).is_dir() else Path.home()

    def default_export_name(self) -> str:
        suffix = self._last_export.suffix if self._last_export is not None else ".png"
        return f"{self._slug()}{suffix}"

    def _slug(self) -> str:
        return slugify(self._shape.stem if self._shape is not None else self.text_edit.toPlainText())

    def export_logo(self, path: str | Path | None = None) -> Path | None:
        """Save the logo as a PNG at full quality, or as an SVG. Asks for a path when ``path`` is ``None``."""
        spec = self.current_spec()
        if spec is None:
            return None
        if path is None:
            start = self.default_export_dir() / self.default_export_name()
            if self._recipe_output is not None and self._recipe_output.parent.is_dir():
                start = self._recipe_output
            before = _EXPORT_FILTERS.get(start.suffix.lower(), _EXPORT_FILTERS[".png"])
            chosen, after = QFileDialog.getSaveFileName(
                self, "Export", str(start), ";;".join(_EXPORT_FILTERS.values()), before
            )
            if not chosen:
                return None
            path = _with_export_suffix(Path(chosen), before, after)
            # The dialog only asked about the name as typed.
            if path != Path(chosen) and path.exists() and QMessageBox.question(
                self, "Export", f"{path.name} already exists. Replace it?"
            ) != QMessageBox.StandardButton.Yes:
                return None
        target = _with_export_suffix(Path(path))
        try:
            width, height = save_logo(spec, target)
        except _RENDER_ERRORS as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))
            return None
        self._last_export = target
        self._recipe_output = None
        self.recent_dirs.set(EXPORT_DIR, target.parent)
        self.statusBar().showMessage(f"Exported {target.name} ({width}×{height})", 5000)
        return target

    def cli_command(self) -> str | None:
        """The POSIX-shell ``textlogoroator render`` command for the current settings."""
        spec = self.current_spec()
        if spec is None or self._theme_path is None or self._theme_file_missing:
            return None
        if not any(layer.visible for layer in spec.effective_layers()):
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

    # ---- recipes --------------------------------------------------------

    def default_recipe_path(self) -> Path:
        if self._recipe_path is not None and self._recipe_path.parent.is_dir():
            return self._recipe_path
        folder = self.recent_dirs.get(RECIPE_DIR) or self.default_export_dir()
        return folder / f"{self._slug()}{RECIPE_SUFFIX}"

    def _save_recipe_dialog(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save Recipe", str(self.default_recipe_path()), _RECIPE_FILTER
        )
        if not chosen:
            return
        target = Path(chosen)
        if target.suffix.lower() != ".json":
            target = target.with_name(target.name + RECIPE_SUFFIX)
            # The dialog only asked about the name as typed.
            if target.exists() and QMessageBox.question(
                self, "Save Recipe", f"{target.name} already exists. Replace it?"
            ) != QMessageBox.StandardButton.Yes:
                return
        self.save_recipe(target)

    def save_recipe(self, path: str | Path) -> Path | None:
        """Save the current settings. Shows a warning and returns ``None`` on failure."""
        spec = self.current_spec()
        if spec is None:
            return None
        target = Path(path)
        # Not exported yet: put the logo beside the recipe.
        output = self._last_export or target.parent / self.default_export_name()
        try:
            saved = save_recipe(Recipe.from_spec(spec, self._theme_path, output), target)
        except (RecipeError, FontError, OSError) as exc:
            QMessageBox.warning(self, "Save Recipe Failed", str(exc))
            return None
        self._recipe_path = saved
        self.recent_dirs.set(RECIPE_DIR, saved.parent)
        self.statusBar().showMessage(f"Saved recipe {saved.name}", 3000)
        return saved

    def _open_recipe_dialog(self) -> None:
        start = self.recent_dirs.get(RECIPE_DIR) or self.default_export_dir()
        chosen, _ = QFileDialog.getOpenFileName(self, "Open Recipe", str(start), _RECIPE_FILTER)
        if chosen:
            self.open_recipe(chosen)

    def open_recipe(self, path: str | Path) -> bool:
        """Restore every control from a recipe.

        A recipe that cannot be loaded changes nothing. Parts that this machine
        lacks (a font, a theme color) are replaced, and one warning lists them.
        """
        resolved = Path(path).expanduser().absolute()
        try:
            recipe = load_recipe(resolved)
            palette = recipe.load_palette()
            missing = recipe.uses_saved_colors()
            themes = {palette.name: palette} if missing else load_themes(recipe.theme_path)
        except (RecipeError, ThemeError) as exc:
            QMessageBox.warning(self, "Open Recipe Failed", str(exc))
            return False

        notes: list[str] = []
        if missing and recipe.theme_path is not None:
            notes.append(f"Theme file not found: {recipe.theme_path}. Using the colors saved in the recipe.")
        roles = [recipe.background_role, recipe.base_role, *(layer.role for layer in recipe.layers)]
        roles += [layer.fill_role for layer in recipe.layers]
        roles += [layer.gradient.to_role for layer in recipe.layers if layer.gradient is not None]
        for role in dict.fromkeys(r for r in roles if r is not None and r not in palette.colors):
            notes.append(f"The theme has no color {role!r}. Using a default color.")

        bg_key = recipe.background_role if recipe.background_role in palette.colors else default_role_keys(palette)[0]
        default_paint = default_role_keys(palette, bg_key)[1]
        self._layers = [
            _LayerState.from_paint_layer(self._replace_missing_fonts(layer, notes), default_paint)
            for layer in recipe.layers
        ]
        self._selected_layer = len(self._layers) - 1
        self._set_themes(recipe.theme_path, themes, palette, missing)
        self.background_combo.setCurrentIndex(self.background_combo.findData(bg_key))
        base_index = self.base_combo.findData(recipe.base_role) if recipe.base_role is not None else 0
        self.base_combo.setCurrentIndex(max(0, base_index))
        self.transparent_check.setChecked(recipe.transparent)

        self.text_edit.setPlainText(recipe.text)
        if not (recipe.shape is not None and self.set_shape(recipe.shape, warn=False)):
            if recipe.shape is not None:
                notes.append(f"Cannot use the SVG shape {recipe.shape}. Showing the text.")
            self.set_shape(None, warn=False)
        if self._shape is not None:
            names = {part.name for part in self._parts}
            gone = [n for layer in recipe.layers for n in layer.parts if n not in names]
            for name in dict.fromkeys(gone):
                notes.append(f"The shape has no part {name!r}. Its layers fill the whole shape.")
        try:
            face = resolve_font(recipe.font)
            if recipe.font is not None and is_font_file(recipe.font):
                self.font_picker.add_font_file(recipe.font)
            else:
                self.font_picker.set_font(face.name)
        except FontError as exc:
            notes.append(f"{exc} Keeping the current font.")
        for spin, value, label in (
            (self.size_spin, recipe.size, "Size"),
            (self.padding_spin, recipe.padding, "Padding"),
        ):
            spin.setValue(value)
            if spin.value() != value:
                notes.append(f"{label} {value} px is out of range. Using {spin.value()} px.")

        self._supersample = recipe.supersample
        self._last_export = self._recipe_output = recipe.output
        self._recipe_path = resolved
        self.recent_dirs.set(RECIPE_DIR, resolved.parent)
        self.refresh_preview()
        self.statusBar().showMessage(f"Opened recipe {resolved.name}", 3000)
        if notes:
            QMessageBox.warning(self, "Recipe Opened With Changes", "\n\n".join(notes))
        return True

    @staticmethod
    def _replace_missing_fonts(layer: PaintLayer, notes: list[str]) -> PaintLayer:
        """Make paint options with a missing font use the logo's font."""
        for f in font_fields(get_paint_set(layer.paint)):
            font = getattr(layer.params, f.name, "")
            try:
                if font:
                    resolve_font(font)
            except FontError as exc:
                notes.append(f"{exc} Using the text font for the {layer.paint} layer.")
                layer = dataclasses.replace(layer, params=dataclasses.replace(layer.params, **{f.name: ""}))
        return layer
