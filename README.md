# TextLogoroator

Generate stylized text logos: render text in a font, paint over the letter
shapes with a paint set (dots, lines, lines-stretch, ...), and color the result with an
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
uv run textlogoroator gui       # open the GUI (live preview, export, copy CLI command)
uv run textlogoroator fonts     # installed system fonts (Family:Style); add a filter, e.g. 'fonts avenir'
uv run textlogoroator paints    # paint sets and their options
uv run textlogoroator render --help
```

`--theme` takes an ImageThemeExtractor JSON export (RGB or Hex). The
background uses the `background` color and the paint uses `accent` (or
`text`). Override either with `--background-role` / `--paint-role`.

## Running Tests

```bash
uv run pytest
```

## Documentation

- [Design](docs/design.md)
- [Build Log](BuildLog.md)
