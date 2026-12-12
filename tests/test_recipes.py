from __future__ import annotations

import json
import shutil

import pytest
from PIL import Image

from textlogoroator.cli import main
from textlogoroator.paints import get_paint_set
from textlogoroator.recipes import Recipe, RecipeError, load_recipe, recipe_from_dict, save_recipe
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.themes import ThemeError, bundled_sample_theme, load_theme

from .conftest import FIXTURE_FONTS

MINIMAL = {"kind": "textlogoroator.recipe", "schema_version": 1, "text": "Hi", "theme": {"path": "t.json"}}


@pytest.fixture
def spec(theme_file) -> LogoSpec:
    layers = (
        PaintLayer("lines-stretch", get_paint_set("lines-stretch").Params(span="letter", overhang=-2.5), "text"),
        PaintLayer("dots", get_paint_set("dots").Params(stagger=True), "accent", visible=False),
    )
    return LogoSpec(text="Hé\nyo", palette=load_theme(theme_file), font="Orbitron:Black", size=50, padding=5,
                    background_role="surface", base_role="text", transparent=True, supersample=2, layers=layers)


def _pixels(path):
    with Image.open(path) as image:
        return image.mode, image.size, image.tobytes()


def test_round_trip(spec, theme_file, tmp_path):
    (tmp_path / "recipes").mkdir()
    path = save_recipe(Recipe.from_spec(spec, theme_file, tmp_path / "out.png"), tmp_path / "recipes" / "a.recipe.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["theme"]["path"] == "../sunset.json" and data["output"] == "../out.png"
    recipe = load_recipe(path)
    assert (recipe.theme_path, recipe.output) == (theme_file, tmp_path / "out.png")
    loaded = recipe.to_spec()
    assert loaded == LogoSpec(**{**vars(spec), "paint": loaded.paint})


def test_recipe_folder_can_move(spec, theme_file, tmp_path, monkeypatch):
    old = tmp_path / "old"
    old.mkdir()
    shutil.copy(theme_file, old / "t.json")
    shutil.copy(FIXTURE_FONTS / "Orbitron-Black.ttf", old / "f.ttf")
    spec = LogoSpec(**{**vars(spec), "font": str(old / "f.ttf")})
    save_recipe(Recipe.from_spec(spec, old / "t.json", old / "out.png"), old / "r.recipe.json")
    new = tmp_path / "new"
    old.rename(new)
    monkeypatch.chdir("/")  # paths resolve against the recipe, not the current folder
    assert main(["render", "--recipe", str(new / "r.recipe.json")]) == 0
    assert (new / "out.png").exists()


def test_missing_theme_uses_saved_colors(spec, theme_file, tmp_path, capsys):
    path = save_recipe(Recipe.from_spec(spec, theme_file, tmp_path / "out.png"), tmp_path / "r.recipe.json")
    assert main(["render", "--recipe", str(path)]) == 0
    before = _pixels(tmp_path / "out.png")
    theme_file.unlink()
    assert main(["render", "--recipe", str(path)]) == 0
    assert "using the colors saved in the recipe" in capsys.readouterr().err
    assert _pixels(tmp_path / "out.png") == before


def test_theme_file_wins_over_saved_colors(spec, theme_file, tmp_path):
    path = save_recipe(Recipe.from_spec(spec, theme_file, None), tmp_path / "r.recipe.json")
    data = json.loads(theme_file.read_text())
    data["sunset"]["text"] = [1, 2, 3]
    theme_file.write_text(json.dumps(data))
    assert load_recipe(path).load_palette().colors["text"] == (1, 2, 3)


def test_missing_theme_without_colors(tmp_path):
    with pytest.raises(ThemeError, match="Cannot read theme file"):
        recipe_from_dict(MINIMAL, tmp_path).to_spec()


def test_bundled_theme_and_default_font(tmp_path):
    theme = bundled_sample_theme()
    path = save_recipe(Recipe.from_spec(LogoSpec(text="Hi", palette=load_theme(theme)), theme, None), tmp_path / "r.json")
    data = json.loads(path.read_text())
    assert data["theme"]["path"] == "bundled:sample.json"
    assert data["font"] == "Audiowide:Regular"
    assert load_recipe(path).theme_path == theme


def test_save_refuses_to_replace_theme(spec, theme_file):
    before = theme_file.read_text()
    with pytest.raises(RecipeError, match="is the theme file"):
        save_recipe(Recipe.from_spec(spec, theme_file, None), theme_file)
    assert theme_file.read_text() == before


@pytest.mark.parametrize(
    "change, message",
    [
        ({"kind": "imagethemeextractor.recipe"}, "Not a TextLogoroator recipe"),
        ({"schema_version": 2}, "newer"),
        ({"schema_version": "1"}, "schema_version"),
        ({"text": None}, "missing 'text'"),
        ({"theme": {}}, "needs a 'path' or 'colors'"),
        ({"theme": {"colors": {"a": "red", "b": "#000000"}}}, "theme.colors"),
        ({"size": True}, "'size' must be an integer"),
        ({"size": 0}, "'size' must be at least 1"),
        ({"layers": []}, "must not be empty"),
        ({"layers": [{"paint": "nope"}]}, "Unknown paint set"),
        ({"layers": [{"paint": "dots", "params": {"nope": 1}}]}, "unknown option"),
        ({"layers": [{"paint": "dots", "params": {"spacing": "x"}}]}, "must be a number"),
        ({"layers": [{"paint": "dots", "params": {"spacing": float("nan")}}]}, "must be a number"),
        ({"layers": [{"paint": "dots", "params": {"spacing": 0}}]}, "must be >= 1.0"),
        ({"font": "A", "font_file": "a.ttf"}, "both"),
        ({"output": ".zshrc"}, "must be a .png or .svg file"),
    ],
)
def test_invalid_recipes(change, message, tmp_path):
    with pytest.raises(RecipeError, match=message):
        recipe_from_dict({**MINIMAL, **change}, tmp_path)


def test_unreadable_recipe_exits_1(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    assert main(["render", "--recipe", str(bad)]) == 1
    assert "not valid JSON" in capsys.readouterr().err
    assert main(["render", "--recipe", str(tmp_path / "none.json")]) == 1


def test_cli_save_then_replay_and_override(theme_file, tmp_path):
    out, recipe = tmp_path / "a.png", tmp_path / "a.recipe.json"
    assert main(["render", "Hi", "--theme", str(theme_file), "-o", str(out), "--size", "60", "--transparent",
                 "--paint", "lines", "--lines-angle", "10", "--save-recipe", str(recipe)]) == 0
    first = _pixels(out)
    out.unlink()
    assert main(["render", "--recipe", str(recipe)]) == 0
    assert _pixels(out) == first

    out2, recipe2 = tmp_path / "b.png", tmp_path / "b.recipe.json"
    assert main(["render", "Yo", "--recipe", str(recipe), "-o", str(out2), "--no-transparent", "--lines-width", "5",
                 "--save-recipe", str(recipe2)]) == 0
    changed = load_recipe(recipe2)
    assert (changed.text, changed.size, changed.transparent, changed.output) == ("Yo", 60, False, out2)
    params = changed.layers[0].params
    assert (params.angle, params.width) == (10.0, 5.0)  # kept, overridden


def test_cli_override_layers(spec, theme_file, tmp_path, capsys):
    path = save_recipe(Recipe.from_spec(spec, theme_file, tmp_path / "o.png"), tmp_path / "r.recipe.json")
    with pytest.raises(SystemExit):
        main(["render", "--recipe", str(path), "--paint", "dots"])
    assert "several layers" in capsys.readouterr().err
    assert main(["render", "--recipe", str(path), "--layer", "dots"]) == 0


def test_cli_required_arguments(capsys, theme_file):
    with pytest.raises(SystemExit):
        main(["render", "Hi"])
    assert "required: --theme, -o/--output" in capsys.readouterr().err
