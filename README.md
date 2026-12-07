# TextLogoroator

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="src/textlogoroator/assets/logo_light.png">
  <img src="src/textlogoroator/assets/logo_dark.png" alt="TextLogoroator" width="600">
</picture>

Generate stylized text logos: render text in a font, paint over the letter
shapes with a paint set (dots, lines, crosses, hashes, stars, any character, ...), and color the result with an
[ImageThemeExtractor](https://github.com/zparmley/ImageThemeExtractor) theme.
TextLogoroator has a CLI and a PySide6 GUI.

## Usage

Requires Python `>=3.12` and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run textlogoroator render "LOGO" --theme theme.json -o logo.png
uv run textlogoroator render "LOGO" --theme theme.json -o logo.png \
    --paint lines --lines-angle 30 --font "Avenir Next:Heavy" --base-role surface
uv run textlogoroator render "LOGO" --theme theme.json -o logo.png \
    --layer lines:role=text,angle=30 --layer dots:role=accent,stagger=true
uv run textlogoroator render "tnt" --theme theme.json -o logo.png --base-role text \
    --paint lines-stretch --lines-stretch-angle 0 --lines-stretch-overhang 8 --lines-stretch-cap round
uv run textlogoroator render "LOGO" --theme theme.json -o logo.png \
    --layer crosses:legs=3 --layer "glyphs:char=w,font=Times New Roman:Bold,role=text"
uv run textlogoroator render "LOGO" --theme theme.json -o logo.png --save-recipe logo.recipe.json
uv run textlogoroator render --recipe logo.recipe.json             # replay; options override it
uv run textlogoroator gui       # open the GUI (live preview, export, copy CLI command)
uv run textlogoroator fonts     # installed system fonts (Family:Style); add a filter, e.g. 'fonts avenir'
uv run textlogoroator paints    # paint sets and their options
uv run textlogoroator render --help
```

`--theme` takes an ImageThemeExtractor JSON export (RGB or Hex). The
background uses the `background` color and the paint uses `accent` (or
`text`). Override either with `--background-role` / `--paint-role`.

A **recipe** is a JSON file with every setting for one logo. Its paths are
relative to the recipe file, so a folder with a recipe, theme and font can be
moved or shared. Save and open recipes in the GUI, or with `--save-recipe` and
`--recipe`. See [Recipes](docs/design.md#recipes).

## Running Tests

```bash
uv run pytest
```

## Documentation

- [Design](docs/design.md)
- [Build Log](BuildLog.md)
