"""Headless PySide6 GUI tests (QT_QPA_PLATFORM=offscreen)."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from textlogoroator.themes import bundled_sample_theme
from textlogoroator.ui.main_window import MainWindow, slugify

from .conftest import BG


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    QStandardPaths.setTestModeEnabled(True)
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tmp_path, theme_file) -> MainWindow:
    w = MainWindow(theme_path=theme_file, settings_path=tmp_path / "settings.json")
    yield w
    w.close()
    w.deleteLater()


@pytest.fixture(autouse=True)
def no_modal_dialogs(monkeypatch):
    """Record QMessageBox warnings instead of blocking on them."""
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda _p, title, text, *a, **k: shown.append(f"{title}: {text}")))
    return shown


def test_starts_with_rendered_preview(window):
    assert window.preview.has_image()
    assert window.export_button.isEnabled()
    assert window.theme_label.text() == "sunset.json"
    assert window.theme_name_combo.currentText() == window.current_palette().name
    assert window.background_combo.currentData() == "background"
    assert window.paint_role_combo.currentData() == "accent"
    assert window.base_combo.currentData() is None
    assert len(window.swatches.chips) == 4


def test_default_theme_is_bundled_sample(qapp, tmp_path):
    w = MainWindow(settings_path=tmp_path / "s.json")
    assert w.theme_label.text() == bundled_sample_theme().name
    assert w.preview.has_image()


def test_bad_theme_falls_back_to_sample(qapp, tmp_path, no_modal_dialogs):
    bad = tmp_path / "bad.json"
    bad.write_text("{nope")
    w = MainWindow(theme_path=bad, settings_path=tmp_path / "s.json")
    assert w.theme_label.text() == bundled_sample_theme().name
    assert no_modal_dialogs and "not valid JSON" in no_modal_dialogs[0]


def test_controls_build_spec(window):
    window.text_edit.setPlainText("Hello")
    window.size_spin.setValue(90)
    window.paint_set_combo.setCurrentText("lines")
    window.current_param_form().editors["angle"].setValue(30.0)
    window.base_combo.setCurrentIndex(window.base_combo.findData("surface"))
    window.transparent_check.setChecked(True)
    spec = window.current_spec()
    assert (spec.text, spec.size, spec.paint, spec.base_role, spec.transparent) == ("Hello", 90, "lines", "surface", True)
    assert spec.paint_params.angle == 30.0
    assert not window.background_combo.isEnabled()


def test_edits_are_debounced(window):
    window.text_edit.setPlainText("Changed")
    assert window._render_timer.isActive()
    assert window.refresh_preview()
    assert not window._render_timer.isActive()


def test_render_error_shows_message(window):
    window.text_edit.setPlainText("   ")
    assert not window.refresh_preview()
    assert "empty" in window.preview.message()
    assert not window.export_button.isEnabled()
    window.text_edit.setPlainText("Back")
    assert window.refresh_preview() and window.export_button.isEnabled()


def test_export_logo(window, tmp_path):
    window.text_edit.setPlainText("Hi")
    window.base_combo.setCurrentIndex(window.base_combo.findData("surface"))
    out = window.export_logo(tmp_path / "logo")  # suffix added
    assert out == tmp_path / "logo.png"
    with Image.open(out) as image:
        assert image.getpixel((0, 0)) == BG
    assert window.recent_dirs.get("export_dir") == tmp_path


def test_export_svg(window, tmp_path, monkeypatch, no_modal_dialogs):
    out = window.export_logo(tmp_path / "logo.svg")
    assert out.read_text().startswith("<?xml")
    assert window.default_export_name().endswith(".svg")
    assert str(out) in window.cli_command()

    from textlogoroator.render import RenderError

    def fail(*args):
        raise RenderError("cannot")

    monkeypatch.setattr("textlogoroator.ui.main_window.save_logo", fail)
    assert window.export_logo(tmp_path / "b.svg") is None
    assert no_modal_dialogs == ["Export Failed: cannot"]


def test_export_dialog_file_type(window, tmp_path, monkeypatch):
    png, svg = "PNG Images (*.png)", "SVG Images (*.svg)"

    def export(name, chosen_filter):
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / name), chosen_filter))
        out = window.export_logo()
        return out and out.name

    assert export("a.png", png) == "a.png"
    assert export("a.png", svg) == "a.svg"  # changed the filter; the dialog kept the name
    assert export("b", svg) == "b.svg"
    window._last_export = None
    assert export("c.svg", png) == "c.svg"  # typed the suffix
    assert export("d", png) == "d.png"
    # A name that the dialog did not ask about is not replaced without asking.
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    assert export("d", png) is None


def test_multi_theme_file_and_role_carry_over(window, tmp_path):
    path = tmp_path / "two.json"
    path.write_text(json.dumps({
        "a": {"background": "#000000", "text": "#FFFFFF", "surface": "#222222"},
        "b": {"color_1": "#101010", "color_2": "#F0F0F0"},
    }))
    window.base_combo.setCurrentIndex(window.base_combo.findData("surface"))
    assert window.load_theme_file(path)
    assert window.theme_name_combo.isEnabled()
    # "surface" exists in theme "a": the selection is kept. No accent: paint falls back to text.
    assert window.base_combo.currentData() == "surface"
    assert window.paint_role_combo.currentData() == "text"
    window.theme_name_combo.setCurrentText("b")
    assert window.current_palette().name == "b"
    assert (window.background_combo.currentData(), window.paint_role_combo.currentData()) == ("color_1", "color_2")
    assert window.base_combo.currentData() is None
    assert "--theme-name b" in window.cli_command()


def test_cli_command_reproduces_gui_render(window, tmp_path):
    window.text_edit.setPlainText("Same")
    assert window.font_picker.set_font("Orbitron:Black")
    window.paint_set_combo.setCurrentText("lines")
    window.current_param_form().editors["spacing"].setValue(7.5)
    gui_out = window.export_logo(tmp_path / "gui.png")

    argv = shlex.split(window.cli_command())
    assert argv[:2] == ["textlogoroator", "render"]
    cli_out = tmp_path / "cli.png"
    argv[argv.index("-o") + 1] = str(cli_out)
    from textlogoroator.cli import main
    assert main(argv[1:]) == 0
    with Image.open(gui_out) as a, Image.open(cli_out) as b:
        assert a.tobytes() == b.tobytes()


def test_copy_cli_command(window):
    window.copy_cli_command()
    text = QGuiApplication.clipboard().text()
    assert text.startswith("textlogoroator render --theme ")


def test_font_picker_defaults_and_styles(window):
    picker = window.font_picker
    assert picker.families() == ["Audiowide", "Orbitron"]
    assert window.current_spec().font == "Audiowide:Regular"  # default font selected explicitly
    assert not picker.set_font("Missing")

    # Choosing a family keeps the current style when the family has it, else uses Regular.
    assert picker.set_font("Orbitron:Black")
    assert [picker.style_combo.itemText(i) for i in range(picker.style_combo.count())] == ["Regular", "Black"]
    picker.family_combo.setCurrentIndex(picker.family_combo.findText("Audiowide"))
    assert window.current_spec().font == "Audiowide:Regular"
    picker.family_combo.setCurrentIndex(picker.family_combo.findText("Orbitron"))
    picker.style_combo.setCurrentText("Black")
    assert window.current_spec().font == "Orbitron:Black"
    assert window._render_timer.isActive()


def test_font_picker_typed_family(window):
    picker = window.font_picker
    picker.family_combo.setEditText("orbitron")
    picker.family_combo.lineEdit().editingFinished.emit()
    assert window.current_spec().font == "Orbitron:Regular"
    picker.family_combo.setEditText("no such family")
    picker.family_combo.lineEdit().editingFinished.emit()
    assert picker.family_combo.currentText() == "Orbitron"  # restored


def test_add_font_file_and_reset_params(window, fixture_fonts, tmp_path, no_modal_dialogs):
    path = fixture_fonts / "Orbitron-Regular.ttf"
    count = window.font_picker.family_combo.count()
    assert window.add_font_file(path)
    assert window.add_font_file(path)  # added once
    assert window.font_picker.family_combo.count() == count + 1
    assert window.current_spec().font == str(path)
    assert not window.font_picker.style_combo.isEnabled()

    bad = tmp_path / "bad.ttf"
    bad.write_bytes(b"nope")
    assert not window.add_font_file(bad)
    assert no_modal_dialogs and "not a readable font" in no_modal_dialogs[-1]
    assert window.current_spec().font == str(path)

    form = window.current_param_form()
    form.editors["radius"].setValue(9.0)
    form.reset()
    assert form.params() == form.paint_set.Params()


def test_slugify():
    assert slugify("Neon Night!") == "neon_night"
    assert slugify("  ") == "logo"


def test_add_edit_reorder_duplicate_remove_layers(window):
    assert window.layer_list.count() == 1
    assert not window.remove_layer_button.isEnabled()

    # Add a second layer on top: defaults to an unused paint set ("lines") and distinct role ("text").
    window.add_layer()
    assert window.layer_list.count() == 2
    assert window.remove_layer_button.isEnabled()
    spec = window.current_spec()
    assert len(spec.layers) == 2
    assert (spec.layers[0].paint, spec.layers[0].role) == ("dots", "accent")
    assert (spec.layers[1].paint, spec.layers[1].role) == ("lines", "text")
    # Top layer is row 0 in the list.
    assert window.layer_list.currentRow() == 0
    assert window.paint_set_combo.currentText() == "lines"
    assert window.paint_role_combo.currentData() == "text"

    # Edit top layer params, switch to bottom layer, verify independent params.
    window.current_param_form().editors["angle"].setValue(15.0)
    window.layer_list.setCurrentRow(1)
    assert window.paint_set_combo.currentText() == "dots"
    window.current_param_form().editors["radius"].setValue(6.0)

    # Move bottom layer up (now on top).
    assert window.move_layer_up()
    spec = window.current_spec()
    assert spec.layers[0].paint == "lines" and spec.layers[0].params.angle == 15.0
    assert spec.layers[1].paint == "dots" and spec.layers[1].params.radius == 6.0

    # Duplicate top layer, then remove it.
    window.duplicate_layer()
    assert len(window.current_spec().layers) == 3
    assert window.remove_layer()
    assert len(window.current_spec().layers) == 2


def test_layer_visibility_and_multi_layer_cli_round_trip(window, tmp_path):
    from PySide6.QtCore import Qt

    window.text_edit.setPlainText("Hi")
    window.add_layer()  # lines on top of dots
    window.current_param_form().editors["angle"].setValue(-30.0)
    gui_out = window.export_logo(tmp_path / "gui_multi.png")

    cmd = window.cli_command()
    assert cmd is not None and "--layer" in cmd
    argv = shlex.split(cmd)
    cli_out = tmp_path / "cli_multi.png"
    argv[argv.index("-o") + 1] = str(cli_out)
    from textlogoroator.cli import main

    assert main(argv[1:]) == 0
    with Image.open(gui_out) as a, Image.open(cli_out) as b:
        assert a.tobytes() == b.tobytes()

    # Hide both layers: preview still renders, CLI command becomes unavailable.
    for row in range(window.layer_list.count()):
        window.layer_list.item(row).setCheckState(Qt.CheckState.Unchecked)
    assert window.refresh_preview()
    assert window.cli_command() is None
    assert not window.copy_command_button.isEnabled()


def test_recipe_round_trip_and_cli_match(window, qapp, tmp_path, no_modal_dialogs):
    from textlogoroator.cli import main

    window.text_edit.setPlainText("Re")
    window.font_picker.set_font("Orbitron:Black")
    window.size_spin.setValue(70)
    window.base_combo.setCurrentIndex(window.base_combo.findData("surface"))
    window.background_combo.setCurrentIndex(window.background_combo.findData("text"))
    window.add_layer("lines-stretch", "accent")
    window.current_param_form().editors["span"].setCurrentText("letter")
    window.add_layer("lines", "background")
    window._layers[0].visible = False
    out = window.export_logo(tmp_path / "gui.png")
    recipe = window.save_recipe(tmp_path / "r.recipe.json")
    with Image.open(out) as image:
        expected = image.tobytes()

    other = MainWindow(settings_path=tmp_path / "s2.json")  # starts on the sample theme
    try:
        assert other.open_recipe(recipe)
        assert other.current_spec() == window.current_spec()
        assert other.paint_set_combo.currentText() == "lines"  # top layer selected
        assert other.preview.has_image()
        assert other._recipe_output == out
        assert other.cli_command() == window.cli_command()
    finally:
        other.close()
        other.deleteLater()
    assert no_modal_dialogs == []

    out.unlink()
    assert main(["render", "--recipe", str(recipe)]) == 0
    with Image.open(out) as image:
        assert image.tobytes() == expected


def test_unexported_recipe_puts_png_beside_recipe(window, tmp_path):
    from textlogoroator.recipes import load_recipe

    assert load_recipe(window.save_recipe(tmp_path / "r.recipe.json")).output == tmp_path / "logo.png"


def test_bad_recipe_changes_nothing(window, tmp_path, theme_file, no_modal_dialogs):
    before = window.current_spec()
    assert not window.open_recipe(theme_file)
    assert no_modal_dialogs and no_modal_dialogs[0].startswith("Open Recipe Failed")
    assert window.current_spec() == before


def test_recipe_with_missing_parts(window, tmp_path, theme_file, no_modal_dialogs):
    path = window.save_recipe(tmp_path / "r.recipe.json")
    data = json.loads(path.read_text())
    data.update(font="Nope:Bold", base_role="gone", supersample=3, size=5000)
    path.write_text(json.dumps(data))
    theme_file.unlink()
    assert window.open_recipe(path)
    [message] = no_modal_dialogs
    for part in ("Theme file not found", "'Nope' not found", "no color 'gone'", "Size 5000"):
        assert part in message
    assert window.theme_label.text() == "sunset.json (saved colors)"
    assert window.current_spec().supersample == 3
    assert window.cli_command() is None  # no theme file for the command to name
    window.size_spin.setValue(60)
    assert window.refresh_preview()


def test_eye_toggles_layer(window, qapp):
    """A real click on the eye hides and shows the layer."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QStyle, QStyleOptionViewItem

    import textlogoroator.ui as ui

    for name in ("eye.svg", "eye-off.svg"):
        assert (ui._ICONS / name).is_file()
    qapp.setStyleSheet(ui._APP_STYLESHEET)
    try:
        window.add_layer()  # row 0; the first layer is row 1
        window.show()
        qapp.processEvents()
        view = window.layer_list
        option = QStyleOptionViewItem()
        view.initViewItemOption(option)
        option.rect = view.visualItemRect(view.item(1))
        option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        eye = view.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, view).center()

        def click():
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, eye)

        click()
        assert not window._layers[0].visible and window._layers[1].visible
        assert view.item(1).font().italic() and "show" in view.item(1).toolTip()
        click()
        assert window._layers[0].visible
        assert not view.item(1).font().italic() and "hide" in view.item(1).toolTip()
    finally:
        qapp.setStyleSheet("")


def test_drop_shadow_offset(window, tmp_path):
    window.duplicate_layer()
    window.move_layer_down()
    window.offset_spins["offset_x"].setValue(6)
    window.offset_spins["offset_y"].setValue(-8)
    shadow, top = window.current_spec().layers
    assert (shadow.offset_x, shadow.offset_y) == (6, -8)
    assert (top.offset_x, top.offset_y) == (0, 0)
    window.layer_list.setCurrentRow(0)
    assert window.offset_spins["offset_x"].value() == 0
    window.layer_list.setCurrentRow(1)
    assert window.offset_spins["offset_y"].value() == -8
    window.duplicate_layer()
    assert window.current_spec().layers[1].offset_x == 6
    before = window.current_spec()
    assert window.open_recipe(window.save_recipe(tmp_path / "r.recipe.json"))
    assert window.current_spec().layers == before.layers


def test_glyphs_editor(window, tmp_path, no_modal_dialogs, fixture_fonts):
    window.add_layer("glyphs")
    editors = window.current_param_form().editors
    field = editors["font"]
    editors["char"].setText("w")
    params = window.current_spec().layers[1].params
    assert (params.char, params.font) == ("w", "")
    assert field.same_check.isChecked() and field.picker.isHidden()
    assert window.refresh_preview()

    field.same_check.setChecked(False)
    field.picker.set_font("Orbitron:Black")
    assert window.current_spec().layers[1].params.font == "Orbitron:Black"
    assert window.font_picker.font() != "Orbitron:Black"  # the logo's font is separate
    window.layer_list.setCurrentRow(1)
    window.layer_list.setCurrentRow(0)
    assert window.current_param_form().editors["font"].value() == "Orbitron:Black"

    # A recipe with a missing glyph font falls back to the text font.
    path = window.save_recipe(tmp_path / "r.recipe.json")
    path.write_text(path.read_text().replace("Orbitron:Black", "Nope:Bold"))
    assert window.open_recipe(path)
    assert "'Nope' not found" in no_modal_dialogs[0]
    assert window.current_spec().layers[1].params.font == ""

    font = next(fixture_fonts.rglob("Audiowide*.ttf"))
    assert window.add_font_file(font, field.picker)
    field.same_check.setChecked(False)
    assert window.current_spec().layers[1].params.font == str(font)
    editors["char"].setText("")
    assert not window.refresh_preview()


def test_layer_opacity(window, tmp_path):
    window.duplicate_layer()
    window.opacity_spin.setValue(35)
    assert [layer.opacity for layer in window.current_spec().layers] == [100, 35]
    window.layer_list.setCurrentRow(1)
    assert window.opacity_spin.value() == 100
    window.layer_list.setCurrentRow(0)
    assert window.opacity_spin.value() == 35
    window.duplicate_layer()
    before = window.current_spec().layers
    assert [layer.opacity for layer in before] == [100, 35, 35]
    assert window.open_recipe(window.save_recipe(tmp_path / "r.recipe.json"))
    assert window.current_spec().layers == before


def test_recipe_gradient_survives_gui(window, tmp_path):
    from textlogoroator.cli import parse_layer_spec
    from textlogoroator.recipes import load_recipe

    path = window.save_recipe(tmp_path / "r.recipe.json")
    data = json.loads(path.read_text())
    data["layers"][0]["gradient"] = {"angle": 90, "to": {"radius": 1, "opacity": 10}}
    path.write_text(json.dumps(data))
    assert window.open_recipe(path)
    layers = window.current_spec().layers
    assert layers == load_recipe(path).layers
    spec_text = window.cli_command()
    assert "radius=4..1" in spec_text and "opacity=100..10" in spec_text
    assert parse_layer_spec("dots:opacity=100..10").gradient.to == {"opacity": 10}
    window.paint_set_combo.setCurrentText("lines")  # lines have no radius
    assert window.current_spec().layers[0].gradient.to == {"opacity": 10}
    assert window.refresh_preview()
    window.paint_set_combo.setCurrentText("dots")
    assert window.current_spec().layers == layers


def test_gradient_controls(window, tmp_path):
    form = window.current_param_form()
    row = form.ramp_rows["radius"]
    assert window.gradient_box.isHidden() and row.to_spin.isHidden()
    row.toggle.click()
    assert not window.gradient_box.isHidden() and not row.to_spin.isHidden()
    assert window.current_spec().layers[0].gradient.to == {"radius": 2.0}  # half of 4
    row.to_spin.setValue(0.5)
    form.editors["radius"].setValue(6)
    window.opacity_ramp.toggle.click()
    editor = window.gradient_editor
    editor.angle_spin.setValue(90)
    editor.percent_spins["mid"].setValue(30)
    layer = window.current_spec().layers[0]
    assert layer.params.radius == 6 and layer.opacity == 100
    assert layer.gradient.to == {"radius": 0.5, "opacity": 0} and (layer.gradient.angle, layer.gradient.mid) == (90, 30)
    assert window.refresh_preview()

    editor.reverse_button.click()
    assert window.current_spec().layers[0].gradient.angle == -90
    editor.reverse_button.click()
    assert window.current_spec().layers[0].gradient.angle == 90

    # Each layer has its own gradient, and duplicates copy it.
    window.duplicate_layer()
    window.opacity_ramp.toggle.click()
    first, second = window.current_spec().layers
    assert first == layer and second.gradient.to == {"radius": 0.5}
    window.layer_list.setCurrentRow(1)
    assert window.opacity_ramp.value() == 0 and editor.percent_spins["mid"].value() == 30

    before = window.current_spec().layers
    assert window.open_recipe(window.save_recipe(tmp_path / "r.recipe.json"))
    assert window.current_spec().layers == before

    # A paint set without the setting hides it; switching back restores it.
    window.paint_set_combo.setCurrentText("lines")
    assert window.gradient_box.isHidden() and window.current_spec().layers[1].gradient is None
    window.opacity_ramp.toggle.click()
    assert window.current_spec().layers[1].gradient.to == {"opacity": 0}
    window.paint_set_combo.setCurrentText("dots")
    assert window.current_spec().layers[1].gradient.to == {"radius": 0.5, "opacity": 0}

    window.reset_params_button.click()
    assert window.current_spec().layers[1].gradient.to == {"opacity": 0}
    window.opacity_ramp.toggle.click()
    assert window.gradient_box.isHidden() and window.current_spec().layers[1].gradient is None


def test_rotation_ramp_starts_turned(window):
    window.add_layer("crosses")
    window.current_param_form().ramp_rows["rotation"].toggle.click()
    assert window.current_spec().layers[1].gradient.to == {"rotation": 90}


def test_gradient_start_and_end_cannot_cross(window):
    window.opacity_ramp.toggle.click()
    spins = window.gradient_editor.percent_spins
    spins["end"].setValue(40)
    spins["start"].setValue(70)
    assert (spins["start"].value(), spins["end"].value()) == (39, 40)
    spins["end"].setValue(0)
    assert (spins["start"].value(), spins["end"].value()) == (39, 40)
    spins["start"].setValue(0)
    spins["end"].setValue(0)
    assert (spins["start"].value(), spins["end"].value()) == (0, 1)
    assert window.refresh_preview()


def test_gradient_bar_dragging(window, qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    window.opacity_ramp.toggle.click()
    window.show()
    qapp.processEvents()
    bar = window.gradient_editor.bar

    def drag(name, percent):
        start = bar.handle_pos(name).toPoint()
        end = QPoint(round(bar._percent_x(percent)), start.y())
        QTest.mousePress(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(bar, end)
        QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)

    def gradient():
        return window.current_spec().layers[0].gradient

    drag("start", 20)
    drag("end", 80)
    drag("mid", 35)
    assert gradient().start == pytest.approx(20, abs=1) and gradient().end == pytest.approx(80, abs=1)
    assert gradient().mid == pytest.approx(25, abs=2)  # 35 % of the bar is a quarter of the way from 20 to 80
    assert gradient().to == {"opacity": 0}
    drag("start", 95)
    assert gradient().start == gradient().end - 1
    QTest.mouseDClick(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, bar.handle_pos("mid").toPoint())
    assert gradient().mid == 50


def test_color_fade_controls(window, tmp_path, no_modal_dialogs):
    window.color_ramp.toggle.click()
    layer = window.current_spec().layers[0]
    assert layer.role == "accent" and layer.gradient.to_role not in (None, "accent", "background")
    assert not window.gradient_box.isHidden()
    window.to_role_combo.setCurrentIndex(window.to_role_combo.findData("surface"))
    assert window.current_spec().layers[0].gradient.to_role == "surface"
    assert window.layer_list.item(0).text() == "dots (accent → surface)"
    assert window.refresh_preview()
    assert "role=accent..surface" in window.cli_command()

    window.duplicate_layer()
    window.color_ramp.toggle.click()
    assert [layer.gradient is None for layer in window.current_spec().layers] == [False, True]
    assert window.layer_list.item(0).text() == "dots (accent)"
    window.layer_list.setCurrentRow(1)
    assert window.color_ramp.value() == "surface"

    before = window.current_spec().layers
    path = window.save_recipe(tmp_path / "r.recipe.json")
    assert window.open_recipe(path) and window.current_spec().layers == before

    # A theme without the To color gets another one.
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"o": {"background": [0, 0, 0], "text": [255, 255, 255], "accent": [255, 0, 0]}}))
    assert window.load_theme_file(other)
    assert window.current_spec().layers[0].gradient.to_role == "text"
    assert window.refresh_preview()

    data = json.loads(path.read_text())
    data["layers"][0]["gradient"]["to_role"] = "gone"
    path.write_text(json.dumps(data))
    assert window.open_recipe(path)
    assert "no color 'gone'" in no_modal_dialogs[-1]
    assert window.refresh_preview()


def test_radial_controls(window, tmp_path):
    window.opacity_ramp.toggle.click()
    editor = window.gradient_editor
    assert not editor.angle_spin.isHidden() and editor._center_row.isHidden()
    editor.shape_combo.setCurrentIndex(editor.shape_combo.findData("radial-out"))
    assert editor.angle_spin.isHidden() and not editor._center_row.isHidden()
    editor.center_spins["center_x"].setValue(25)
    gradient = window.current_spec().layers[0].gradient
    assert (gradient.shape, gradient.center_x, gradient.center_y) == ("radial-out", 25, 50)
    assert window.refresh_preview()
    editor.reverse_button.click()
    assert window.current_spec().layers[0].gradient.shape == "radial-in"
    assert editor.shape_combo.currentData() == "radial-in"
    before = window.current_spec().layers
    window.add_layer()  # a new layer has no gradient
    assert editor.shape_combo.currentData() == "linear"
    window.remove_layer()
    assert window.open_recipe(window.save_recipe(tmp_path / "r.recipe.json"))
    assert window.current_spec().layers == before and editor.shape_combo.currentData() == "radial-in"
    assert "gradient-center-x=25" in window.cli_command()


def test_per_letter_gradient_control(window, tmp_path):
    window.opacity_ramp.toggle.click()
    combo = window.gradient_editor.span_combo
    combo.setCurrentIndex(combo.findData("letter"))
    assert window.current_spec().layers[0].gradient.span == "letter"
    assert window.refresh_preview()
    assert "gradient-span=letter" in window.cli_command()
    before = window.current_spec().layers
    window.add_layer()
    assert combo.currentData() == "text"
    window.remove_layer()
    assert window.open_recipe(window.save_recipe(tmp_path / "r.recipe.json"))
    assert window.current_spec().layers == before and combo.currentData() == "letter"


def test_drag_gradient_on_preview(window, qapp):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    preview = window.preview
    window.show()
    window.refresh_preview()
    qapp.processEvents()
    assert preview.handles() is None
    window.opacity_ramp.toggle.click()
    assert preview.handles() is not None

    def points():
        return preview.handles().points(preview._scale())

    def drag(name, target):
        start = preview.to_widget(points()[name]).toPoint()
        end = preview.to_widget(target).toPoint()
        QTest.mousePress(preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        assert preview.is_dragging()
        QTest.mouseMove(preview, (start + end) / 2)
        QTest.mouseMove(preview, end)
        assert window._render_timer.isActive()
        QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        assert not preview.is_dragging()

    def gradient():
        return window.current_spec().layers[0].gradient

    left, top, right, bottom = preview.handles().box
    middle = (top + bottom) / 2
    drag("start", QPointF(left + (right - left) * 0.2, middle))
    assert gradient().start == pytest.approx(20, abs=1) and gradient().to == {"opacity": 0}
    assert window.gradient_editor.percent_spins["start"].value() == round(gradient().start)
    drag("angle", QPointF(left, middle))
    assert gradient().angle == pytest.approx(90, abs=1) and window.gradient_editor.angle_spin.value() == gradient().angle

    combo = window.gradient_editor.shape_combo
    combo.setCurrentIndex(combo.findData("radial-out"))
    drag("center", QPointF(left + (right - left) * 0.25, middle))
    assert gradient().center_x == pytest.approx(25, abs=1)

    # A press that misses the handles does nothing.
    before = gradient()
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, preview.rect().topLeft())
    QTest.mouseMove(preview, preview.rect().center())
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton)
    assert gradient() == before


def test_preview_handles_follow_the_selected_layer(window):
    from PySide6.QtCore import Qt

    preview = window.preview
    window.refresh_preview()
    window.opacity_ramp.toggle.click()
    text_box = preview.handles().box
    window.offset_spins["offset_x"].setValue(10)
    assert preview.handles().box[0] == text_box[0] + 10
    combo = window.gradient_editor.span_combo
    combo.setCurrentIndex(combo.findData("letter"))
    box = preview.handles().box
    assert box[2] - box[0] < (text_box[2] - text_box[0]) / 2
    window.add_layer()  # no gradient
    assert preview.handles() is None
    window.layer_list.setCurrentRow(1)
    assert preview.handles() is not None
    window.layer_list.item(1).setCheckState(Qt.CheckState.Unchecked)  # hidden layer
    assert preview.handles() is None
    window.layer_list.item(1).setCheckState(Qt.CheckState.Checked)
    window.text_edit.setPlainText("Longer text")
    window.refresh_preview()
    assert preview.handles() is not None
    window.opacity_ramp.toggle.click()
    assert preview.handles() is None


def test_spacing_fade_starts_doubled(window):
    window.current_param_form().ramp_rows["spacing"].toggle.click()
    assert window.current_spec().layers[0].gradient.to == {"spacing": 24}
    assert window.refresh_preview()


def test_bundled_themes_are_in_the_theme_list(window, tmp_path):
    combo = window.theme_name_combo
    own = combo.currentText()
    for name, file in (("love_dark", "love_dark.json"), ("ScorpionGlow", "ScorpionGlow.json")):
        combo.setCurrentText(name)
        assert window.current_palette().name == name
        assert window.theme_label.text() == file
        assert file in window.cli_command() and "--theme-name" not in window.cli_command()
    assert window.save_recipe(tmp_path / "r.recipe.json")
    assert "bundled:ScorpionGlow.json" in (tmp_path / "r.recipe.json").read_text()
    combo.setCurrentText(own)  # the opened file stays in the list
    assert window.theme_label.text() == "sunset.json"
    assert window.open_recipe(tmp_path / "r.recipe.json")
    assert combo.currentText() == window.current_palette().name == "ScorpionGlow"
    names = [combo.itemText(i) for i in range(combo.count())]
    assert own in names and len(names) == len(set(names))


def test_bundled_themes_load():
    from textlogoroator.themes import bundled_theme_files, load_themes

    for path in bundled_theme_files():
        assert load_themes(path)


def test_about_window(window):
    from textlogoroator.ui.widgets.about import AboutDialog

    window.about_action.trigger()
    dialog = window.findChild(AboutDialog)
    assert dialog.isVisible() and not dialog.logo.pixmap().isNull()
    assert "Version 0" in dialog.version.text()
    dialog.close()


def test_svg_shape(window, tmp_path, monkeypatch, no_modal_dialogs):
    from .test_shapes import ICON

    assert window.set_shape(ICON)
    assert window.text_edit.isHidden() and not window.use_text_button.isHidden()
    assert window.current_spec().shape == ICON and window.refresh_preview()
    assert window.default_export_name() == "icon.png"
    assert window.cli_command().endswith(f"--shape {ICON}")
    recipe = window.save_recipe(tmp_path / "r.recipe.json")

    bad = tmp_path / "bad.svg"
    bad.write_text("<svg")
    assert not window.set_shape(bad)
    assert window.current_spec().shape == ICON and no_modal_dialogs[-1].startswith("Could Not Use SVG")

    window.use_text_button.click()
    assert window.current_spec().shape is None and not window.text_edit.isHidden()
    assert window.open_recipe(recipe) and window.current_spec().shape == ICON

    data = json.loads(recipe.read_text())
    data["shape"] = "missing.svg"
    recipe.write_text(json.dumps(data))
    assert window.open_recipe(recipe) and window.current_spec().shape is None
    assert "Cannot use the SVG shape" in no_modal_dialogs[-1]


def test_svg_parts(window, tmp_path, monkeypatch, no_modal_dialogs):
    from .test_parts import LAYERS

    form = window._editor_form
    assert not form.isRowVisible(window.parts_button) and window.layers_from_parts_button.isHidden()
    assert window.set_shape(LAYERS)
    assert form.isRowVisible(window.parts_button) and not window.layers_from_parts_button.isHidden()
    assert [a.text() for a in window.parts_button._menu.actions() if a.text()] == [
        "Whole shape", "Back  (group of 1)", "Front  (group of 2)",
    ]

    # Choose parts in the menu: Whole shape unchecks them.
    actions = {a.text().split()[0]: a for a in window.parts_button._menu.actions() if a.text()}
    actions["Front"].trigger()
    actions["Back"].trigger()
    assert window.current_spec().layers[0].parts == ("Back", "Front")  # in drawing order
    assert window.parts_button.text() == "Back, Front" and "Back, Front" in window.layer_list.item(0).text()
    actions["Whole"].trigger()
    assert window.current_spec().layers[0].parts == () and window.parts_button.text() == "Whole shape"
    actions["Front"].trigger()

    window.fill_combo.setCurrentIndex(window.fill_combo.findData("surface"))
    assert window.current_spec().layers[0].fill_role == "surface"
    assert window.refresh_preview()
    assert "parts=Front" in window.cli_command() and "fill=surface" in window.cli_command()

    # One layer for each part; the first keeps the old layer's settings.
    window.add_layer()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.No))
    assert not window.layers_from_parts() and len(window._layers) == 2
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    assert window.layers_from_parts()
    layers = window.current_spec().layers
    assert [layer.parts for layer in layers] == [("Back",), ("Front",)]
    assert layers[0].fill_role == "surface" and layers[0].paint == "dots" and layers[1].paint != "dots"
    assert window.refresh_preview()

    # Selecting a layer shows its parts and fill; the recipe keeps them.
    window.layer_list.setCurrentRow(1)  # the bottom layer
    assert window.parts_button.text() == "Back" and window.fill_combo.currentData() == "surface"
    recipe = window.save_recipe(tmp_path / "r.recipe.json")
    window.use_text_button.click()  # text has no parts
    assert all(not layer.parts for layer in window.current_spec().layers) and window.refresh_preview()
    assert window.layers_from_parts_button.isHidden()
    assert window.open_recipe(recipe)
    assert [layer.parts for layer in window.current_spec().layers] == [("Back",), ("Front",)]

    # A shape without a part that a layer uses: the layer fills the whole shape.
    data = json.loads(recipe.read_text())
    data["layers"][1]["parts"] = ["Side"]
    recipe.write_text(json.dumps(data))
    assert window.open_recipe(recipe)
    assert window.current_spec().layers[1].parts == () and "no part 'Side'" in no_modal_dialogs[-1]
