# TextLogoroator

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="src/textlogoroator/assets/logo_light.png">
  <img src="src/textlogoroator/assets/logo_dark.png" alt="TextLogoroator" width="600">
</picture>

Make stylized text logos. TextLogoroator draws your text in any installed font,
fills the letters with patterns (dots, lines, crosses, hashes, stars or any
character), and saves a PNG or SVG. Stack several patterns as layers, and let color,
opacity, size or spacing fade across the text.

Use the desktop app (PySide6) or the command line. Colors come from the included
themes, or from themes that you make with
[ImageThemeExtractor](https://github.com/zparmley/ImageThemeExtractor).

## Install

You need [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/). uv
installs Python 3.12 if you do not have it.

```bash
git clone https://github.com/zparmley/TextLogoroator.git
cd TextLogoroator
uv sync
```

Developed and tested on macOS. Linux and Windows should work, but are untested.

## Run the App

```bash
uv run textlogoroator gui
```

Type your text, choose a theme, adjust the layers, then click **Export…**.

On macOS, this also creates a small `TextLogoroator.app` in
`~/.local/share/textlogoroator`, which gives the app its name and icon.

## Run from the Command Line

```bash
uv run textlogoroator render "LOGO" --theme src/textlogoroator/assets/themes/sample.json -o logo.png
```

To draw an SVG file instead of text, use `--shape icon.svg` (or **SVG Shape…** in the
app). Its colors are not used; the patterns fill everything that is not transparent, and
`--size` is its height.

A layer can fill only some parts of the SVG: its top-level elements, or its Inkscape
layers. In the app, choose them in the layer's **Parts** menu, or click **One Layer per
Part**. On the command line, `uv run textlogoroator parts icon.svg` lists them; then, for example,
`--layer "lines:parts=1+2,fill=surface" --layer "dots:parts=3"`. `fill=` gives a layer a
color under its pattern (**Fill** in the app); it also works with text.

To save an SVG instead, end the name in `.svg`. The letters become shapes, so the
SVG looks right on computers that do not have the font. To fill or clip to an SVG
shape in an SVG file, the shape must not contain text or images; convert text to
outlines in your drawing app first.

More examples. These use a shell variable for the theme, so they need a
macOS or Linux shell:

```bash
THEME=src/textlogoroator/assets/themes/love_dark.json

# Diagonal lines over filled letters
uv run textlogoroator render "LOGO" --theme $THEME -o logo.png \
    --paint lines --lines-angle 30 --base-role surface

# Two layers
uv run textlogoroator render "LOGO" --theme $THEME -o logo.png \
    --layer lines:role=text,angle=30 --layer dots:role=accent,stagger=true

# Dots that shrink and change color from left to right
uv run textlogoroator render "LOGO" --theme $THEME -o logo.png \
    --layer "dots:radius=6..1,role=accent..highlight"

# Lines that stretch across the whole word
uv run textlogoroator render "LOGO" --theme $THEME -o logo.png \
    --paint lines-stretch --lines-stretch-angle 0 --lines-stretch-cap round
```

Other commands:

```bash
uv run textlogoroator fonts            # installed fonts, for --font "Family:Style"
uv run textlogoroator paints           # patterns and their options
uv run textlogoroator parts icon.svg   # the parts of an SVG, for parts=
uv run textlogoroator render --help    # all options
```

**Copy CLI Command** in the app gives the command for the logo on the screen.

## Themes

The included themes are in
[`src/textlogoroator/assets/themes`](src/textlogoroator/assets/themes). `--theme`
also takes any JSON file that ImageThemeExtractor exports (RGB or Hex). The
background uses the theme's `background` color and the pattern uses `accent`.
Choose others with `--background-role` and `--paint-role`.

## Recipes

A recipe is a JSON file with every setting for one logo. Save and open recipes
in the app, or on the command line:

```bash
uv run textlogoroator render "LOGO" --theme src/textlogoroator/assets/themes/sample.json \
    -o logo.png --save-recipe logo.recipe.json
uv run textlogoroator render --recipe logo.recipe.json
```

A recipe also says where to save its logo, and replaces a file that is already
there. If somebody else made the recipe, choose the file yourself with `-o`. See
[Recipes](docs/design.md#recipes).

## Run the Tests

```bash
uv run pytest
```

## Documentation

- [Design](docs/design.md): how it works, and every option.
- [Gradients](docs/plans/gradients.md): how fades work.
- [Build log](BuildLog.md): the development history. TextLogoroator is built with
  AI coding agents, and the log is their working record.

## License

[MIT](LICENSE). The fonts in `tests/fixtures/fonts` are only for the tests, and
have their own license, the SIL Open Font License
([Orbitron](tests/fixtures/fonts/OFL-Orbitron.txt),
[Audiowide](tests/fixtures/fonts/OFL-Audiowide.txt)).
