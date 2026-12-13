# TextLogoroator Design

This document describes the current version. The reasons for decisions are in
[`BuildLog.md`](../BuildLog.md).

## Goal

TextLogoroator renders a text string in a chosen font, then paints over the
letter shapes with a *paint set* (for example, a dot grid or line hatching),
using colors from an ImageThemeExtractor theme. The result is saved as a PNG or SVG.

The same rendering core serves two front ends:

- **CLI** (`textlogoroator render ...`) for scripted, repeatable output.
- **GUI** (`textlogoroator gui`) built with PySide6 for interactive tuning
  with a live preview. The GUI follows the structure and look of
  ImageThemeExtractor (`ui/main_window.py`, `ui/widgets/`, Fusion style).

The theme colors the **logo only**. The GUI uses a fixed light stylesheet.

## Rendering Pipeline

```
LogoSpec ──► load font ──► render text mask (L, supersampled)
                              │
theme JSON ──► Palette ──► resolve roles ──► background / base / per-layer paint colors
                              │
             for each visible PaintLayer (bottom to top):
               paint set .paint(mask, colors, params) ──► RGBA paint layer
                              │
        composite: background ◄ base fill (optional) ◄ layer 0 ◄ layer 1 ◄ ...
                              │
              downscale (LANCZOS) ──► PNG
```

1. **Mask**: Draw the text in white on a black `"L"` image with
   `ImageDraw.text`. Size the canvas from `font.getbbox(text)` plus padding.
   Do all drawing at `supersample` × the output size (default `4`), then
   downscale the final image with `Image.LANCZOS` for anti-aliased edges.
2. **Paint layers**: Each `PaintLayer` specifies a paint set, its `Params`, a
   theme color role, a `visible` flag, an `offset_x`/`offset_y` in output
   pixels (positive: right, down) that moves the whole painted layer after
   clipping (for example, for a drop shadow), and an `opacity` (0 to 100
   percent). A layer can also have `parts` (see [SVG Shapes](#svg-shapes)) and a
   `fill_role`: a color that fills the layer's letters (or parts) under its pattern,
   and moves and fades with it. For each visible layer, the paint
   set draws a full-canvas pattern and the renderer clips it to the mask
   (multiplies the pattern alpha by the mask), unless the paint set's own
   placement already respects the mask (see `dots` `placement=center`).
3. **Composite**: Composite bottom to top:
   - the background (opaque, or transparent with `--transparent`);
   - an optional base fill of the letter shapes (`--base-role`);
   - each visible paint layer in order.

The core entry point is a pure function:

```python
def render_logo(spec: LogoSpec) -> PIL.Image.Image: ...
```

`LogoSpec` is a frozen dataclass that holds all inputs: text, font, size,
padding, palette, role mapping, single-layer paint fields or an ordered
`layers: tuple[PaintLayer, ...]`, supersample, and transparency. The CLI and
the GUI both build a `LogoSpec` and call `render_logo`, so they cannot produce
different output for the same settings.

## SVG Shapes

`LogoSpec.shape` names an SVG file that is drawn instead of the text (`shapes.py`).

- resvg (`resvg-py`) draws the SVG flat, `size` × `supersample` pixels high. Only the
  alpha is used: the SVG's colors do not matter, and transparent parts are not shape.
  The canvas is the shape plus `padding`, as for text.
- Each separate piece of the drawing is a "letter" (`shapes.pieces`), for gradients and
  `lines-stretch` with `span` `letter`. Pieces that touch, also at a corner or with
  anti-aliased edges, are one piece. Pieces are ordered left to right.
- The drawn shape is cached while the file's time and size do not change.
- resvg-py is called with 96 dpi. With its default of 0, a size in `mm`, `cm`, `in` or `pt`
  (as Inkscape writes) is not valid.
- **Parts** (`shapes.shape_parts`): the drawing's top-level elements, in drawing order.
  If one group holds everything (as in many exports), its elements are the parts, and so
  on. Inkscape layers are top-level groups, so each shown layer is a part. Hidden
  elements, `<defs>`, `<style>`, `<metadata>` and other elements that are not drawn
  where they are, are not parts. A part's name is its `inkscape:label`, `data-name`, an
  `id` in any namespace (Affinity writes `serif:id`), or `id`; if it has none, or the name
  is a number or is used twice, its number from 1.
- A layer with `parts` fills only those parts: its mask, its clip, its letters (the
  separate pieces in those parts), its gradient box and its fill are those of the parts.
  The parts' mask is drawn with the other parts hidden (`display:none` is added to their
  style), so the canvas does not change and `<use>` of hidden elements still works.
  Parts can overlap; each layer fills its parts' whole outline.
- For SVG output, `shapes.shape_outlines` reads the shape as filled paths with picosvg,
  which turns strokes, `<use>`, clip paths and transforms into paths. Before that, rules
  in a `<style>` with simple selectors (`.class`, `#id`, `tag`) are copied to each
  element, and lengths with units (`6px`, `2in`) become numbers, because picosvg reads
  neither. `Outlines.placement` maps the viewBox onto the drawn shape, as
  `preserveAspectRatio` says. Files with `<text>` or `<image>`, or with other CSS, have
  no outlines.

## SVG Output

`export.save_logo` writes an SVG if the file name ends in `.svg`, else a PNG.
`svg.render_svg` builds the SVG:

- Each paint set has `shapes()`, which gives its pattern as circles and polygons
  (`paints/_shapes.py`). `dots` and lines also draw their PNG from `shapes()`. The marks
  share the shape of one mark (`mark()`); `glyphs` uses font outlines.
- Shapes are calculated on the PNG's supersampled canvas and mask, so that the pattern
  is in the same place. Coordinates are in output pixels in the file.
- `outlines.py` reads letter outlines with fontTools. Pillow gives the position of each
  character (`render.letter_positions`). The SVG does not need the font.
- Each layer is one `<g>`. Clipping is a `<clipPath>` of the letters. A color fade is
  an SVG gradient with many stops, because SVG does not blend in OKLCH. An opacity
  fade is a `<mask>`.
- An SVG shape's base fill and clip path are its outlines (`shapes.shape_outlines`), with
  a `transform` that places them. Only these need the outlines: without a fill or a
  clipped layer, a shape with `<text>` can still be saved as SVG.
- A color or opacity fade with `span` `letter`: the layer's shapes are saved once in
  `<defs>`, and a `<use>` for each letter draws them with that letter's gradients,
  clipped to the part of the canvas that follows that letter
  (`LetterField.regions`). The parts are boxes on the grid at which the PNG computes the
  fade, and are shared by all layers. The PNG blends between letters over one grid step;
  the SVG changes at the box edge.

The SVG has the exact shapes. Pillow rounds shapes to whole supersampled pixels, so thin
lines in a PNG are slightly thicker. Pillow also hints letters.

## Themes (ImageThemeExtractor JSON)

Source: https://github.com/zparmley/ImageThemeExtractor,
`src/imagethemeextractor/core/exporters.py` (`export_palette`).

### Accepted format

TextLogoroator accepts the two JSON export formats, `JSON (RGB)` and
`JSON (Hex)`. Both formats share one shape: a top-level object maps the theme
name to an object that maps a color key to a color.

```json
{
  "sunset": {
    "background": [18, 22, 40],
    "text": [244, 236, 220],
    "accent": [255, 120, 64],
    "surface": [30, 36, 60]
  }
}
```

```json
{ "sunset": { "background": "#121628", "text": "#F4ECDC", "accent": "#FF7840" } }
```

The loader applies these rules:

- **Colors**: Accept a list of three integers from 0 to 255, or a `#RRGGBB`
  string. Hex strings are case-insensitive. ImageThemeExtractor writes
  uppercase.
- **Keys**: Role keys are the snake_case form of the ImageThemeExtractor roles,
  in its `ROLE_ORDER`: `background`, `text`, `accent`, `surface`, `accent_2`,
  `muted`, `border`, `highlight`, `accent_3`, `surface_2`, `divider`,
  `shadow`, `accent_4`, `surface_3`, `muted_2`, `border_2`. Palettes exported
  without roles use `color_1` … `color_N`. Keep unknown keys. A user can
  select any key by name.
- **Size**: A palette has 2 to 16 colors.
- **Theme selection**: If the file contains one theme, use that theme. If the
  file contains more than one theme, `--theme-name` is required. A file can
  hold more than one theme if it was combined by hand.
- **Order**: Keep the key order from the file. Python 3.7+ `json` keeps the
  order. ImageThemeExtractor writes keys in role order.
- **Not supported**: the `.py` export (loading it would need code
  execution) and the `.css` export.

### Role mapping

| Logo element | Default key | Fallback when the key is missing |
|---|---|---|
| Background | `background` | first key in the palette |
| Paint | `accent` | `text`, then the first key that is not the background |
| Base fill (off by default) | none | none |

You can override each element with `--background-role`, `--paint-role` and
`--base-role`. Each option takes any key in the palette, for example `surface`
or `color_3`. Each layer can have its own color.

## Paint Sets

A paint set is a module in `textlogoroator.paints` that is registered by name:

```python
class PaintSet(Protocol):
    name: str
    Params: type  # frozen dataclass; field defaults are the CLI/GUI defaults
    def paint(self, size: tuple[int, int], mask: Image.Image,
              colors: PaintColors, params: Any,
              letters: Callable[[], list[LetterMask]] | None = None,
              vary: Vary | None = None,  # only passed when a param follows a gradient
              ) -> Image.Image: ...  # RGBA
    def needs_clip(self, params: Any) -> bool: ...  # renderer clips to the mask
```

The renderer scales lengths in `Params` to output pixels × `supersample`. The
CLI flags and the GUI widgets for each paint set are generated from its
`Params` fields: name, type, default and an optional `metadata` range. Adding
a paint set therefore needs no changes in the CLI or the GUI.

### Built-in paint sets

**`dots`**: A grid of filled circles.

| Param | Default | Meaning |
|---|---|---|
| `spacing` | 12 px | Distance between dot centers |
| `radius` | 4 px | Dot radius |
| `angle` | 0° | Grid rotation, counter-clockwise |
| `stagger` | `false` | Offset alternate rows by half a spacing (hex-like grid) |
| `placement` | `center` | `center`: draw whole dots whose center is inside the letter. `clip`: clip dots at the letter edges. |

**Marks** (`crosses`, `hashes`, `stars`, `glyphs`): One small shape, repeated on
a grid like `dots`. All four have these params:

| Param | Default | Meaning |
|---|---|---|
| `spacing` | 14 px (`hashes`: 18) | Distance between mark centers |
| `size` | `crosses` 10, `hashes` 14, `stars` 12, `glyphs` 18 px | Line length, star diameter or font size |
| `rotation` | 0° | Rotation of each mark, counter-clockwise |
| `angle` | 0° | Grid rotation; does not rotate the marks |
| `stagger`, `placement` | | As for `dots` |

| Paint set | Param | Default | Meaning |
|---|---|---|---|
| `crosses` | `legs` | 2 | Number of lines through the center: 2 looks like x, 3 like * |
| | `width`, `cap` | 2 px, `butt` | As for `lines` |
| `hashes` | `gap` | 5 px | Distance between parallel lines |
| | `slant` | 10° | Lean of the upright lines |
| | `width`, `cap` | 1.5 px, `butt` | As for `lines` |
| `stars` | `points` | 5 | Number of points |
| | `inner` | 38 % | Inner radius as a percentage of the outer radius |
| `glyphs` | `char` | `o` | Character (or short text) to repeat |
| | `font` | empty | `"Family[:Style]"` or a font file. Empty uses the logo's font. |

Each mark is drawn once as a stamp and pasted at every grid point. Glyphs are
centered on their ink. The renderer fills in an empty param that has `font`
metadata with the logo's font.

**`lines`**: Parallel stripes.

| Param | Default | Meaning |
|---|---|---|
| `spacing` | 10 px | Distance between line centers |
| `width` | 3 px | Line thickness |
| `angle` | 45° | Line angle, counter-clockwise (0° = horizontal) |
| `overhang` | 0 px | Moves each line end along the line. Positive extends past the letter edge; negative stops short of it. A segment shorter than twice a negative overhang is not drawn. |
| `cap` | `butt` | Line ends: `butt` (flat at the end), `square` (flat, extended by half the width), `round`, `pointed` (a 90° point, half the width long) |
| `clip` | `false` | Cut lines at the letter edges. `lines` with `overhang` 0 and `cap` `butt` are always cut. |

With `overhang` 0 and `cap` `butt`, the renderer clips full-canvas stripes to
the letter shapes, so the line ends follow the letter edges. With any other
`overhang` or `cap`, each stripe is drawn as separate segments, one for each
run where it touches a letter. Segment ends are cut square to the line and
then capped.

**`lines-stretch`**: Parallel stripes, each drawn as one segment from the
first letter it touches to the last, across the gaps between letters and
through counters (the hole in an "O"). Stripes that touch no letter are not
drawn. It is clipped only if `clip` is on, and then looks like `lines` unless
`overhang` is negative. It has the same params as `lines`, and:

| Param | Default | Meaning |
|---|---|---|
| `span` | `text` | `text`: stretch each line across the whole text. `letter`: stretch it inside each character separately; lines still align between characters. |

For `span=letter`, the renderer gives paint sets a `letters()` callable that
returns one cropped mask for each visible character (`render.letter_masks`),
computed on first use. It places characters as `ImageDraw.multiline_text`
does, including kerning, and keeps combining marks with their base. It assumes
left-to-right text without ligatures.

How segments are found (`paints/lines.py`):

- A stripe touches a letter where any part of its thickness covers a mask
  pixel of 50% or more. This is not limited to the center line, so thick lines
  do not drop out at thin parts of a letter.
- An affine transform resamples the mask into a square where the stripes run
  horizontally. For each stripe, the rows under its thickness are combined
  into one row, and the non-zero runs are its segments.
- Segments get `overhang` and then `cap`, and are drawn as polygons (round
  caps add a circle at each end) in canvas space.
- `overhang` is measured along the line, not straight out from the letter
  edge. Ends past the canvas edge are cut off; increase `padding` to keep them.

## Fonts

TextLogoroator ships no fonts. It uses the fonts installed on the system, and
it also accepts a font file path.

- **Index**: `fonts.system_fonts()` scans the platform font folders
  recursively for `.ttf`, `.otf`, `.ttc`, `.otc` and `.dfont` files. Pillow
  (FreeType) reads each face's family and style name. Every face in a
  collection (`.ttc`) is indexed with its face index.
  - The scan order is user folders first, then system folders:
    - macOS: `~/Library/Fonts`, `/Library/Fonts`, `/System/Library/Fonts`.
    - Windows: `%LOCALAPPDATA%\Microsoft\Windows\Fonts`, `%WINDIR%\Fonts`.
    - Linux: `$XDG_DATA_HOME/fonts`, `~/.fonts`, `$XDG_DATA_DIRS/*/fonts`.
  - When the same family and style appear more than once, the first one found
    wins.
  - Families whose names start with `.` are OS-private and are skipped.
  - `TEXTLOGOROATOR_FONT_DIRS` (`os.pathsep`-separated) replaces the folder
    list. The tests use it.
- **Cache**: The index is cached in-process for each set of folders. A cold
  scan of a stock macOS install (530 files, 944 faces) takes about 0.3 s, so
  there is no on-disk cache.
- **Names**: A face is named `"Family:Style"`, for example
  `"Helvetica Neue:Bold"`.
  - Matching is case-insensitive.
  - With no style (`"Helvetica Neue"`), the first of Regular, Book, Roman,
    Normal, Plain or Medium is used. If none exists, the first style is used.
  - An unknown family suggests close matches. An unknown style lists the
    available styles.
- **Font files**: A value with a font suffix, or a path to an existing file,
  is loaded as a font file (face 0).
- **Default**: `LogoSpec.font` is `None` by default. `None` resolves to the
  first installed face of `DEFAULT_FONT_CANDIDATES`: Helvetica Neue, Helvetica,
  Arial, Segoe UI, DejaVu Sans, Liberation Sans or Noto Sans, all in Bold. If
  none is installed, the first indexed face is used.
- **Style order**: Lists order styles upright before italic and narrow widths
  last, then by weight from Thin to Black (`fonts.style_sort_key`).

## Recipes

A recipe (`recipes.py`) is a JSON file that fully describes one logo. The
design follows ImageThemeExtractor's `core/recipes.py`. The usual file name is
`<name>.recipe.json`.

```json
{
  "kind": "textlogoroator.recipe",
  "schema_version": 1,
  "text": "tnt",
  "theme": {
    "path": "themes/sunset.json",
    "name": "sunset",
    "colors": {"background": "#14182B", "accent": "#FF7A45"}
  },
  "font": "Helvetica Neue:Bold",
  "size": 200,
  "padding": 40,
  "background_role": "background",
  "base_role": "surface",
  "transparent": false,
  "supersample": 4,
  "layers": [
    {"paint": "lines-stretch", "role": "accent", "visible": true,
     "offset_x": 0.0, "offset_y": 0.0, "opacity": 100.0,
     "params": {"angle": 0.0, "span": "letter"}}
  ],
  "output": "tnt.png"
}
```

- **Shape**: `"shape": "icon.svg"` draws that SVG instead of `text`. If the file cannot
  be used, the GUI shows the text and a warning; the CLI stops with an error.
- **Required**: `kind`, `schema_version`, `text`, and `theme.path` or
  `theme.colors`. Other keys have the CLI defaults.
- **Paths** (`theme.path`, `font_file`, `shape`, `output`) are saved relative to the
  recipe's folder, with `..` if needed. On Windows, a path on another drive is
  absolute. They resolve against the recipe's folder, not the current folder.
  `~` is expanded.
- **Theme**: The theme file's current colors are used. `theme.colors` is a saved
  copy, used only when the file is missing. A bundled theme is saved
  as `bundled:` and its file name.
- **Font**: `font` is `"Family[:Style]"`; `font_file` is a path. The default
  font is saved by name.
- **Gradients**: a layer can have `"gradient": {"shape": "linear", "span": "text", "angle": 0, "start": 0, "end": 100,
  "mid": 50, "to": {"opacity": 20}}`. `to` holds the To value of each setting.
  `"to_role"` is the theme key of the To color.
- **Parts and fill**: a layer can have `"parts": ["Front", "3"]` and `"fill_role": "surface"`.
- **Layers** are in bottom-to-top order and include hidden layers. A `glyphs`
  font file is saved as the param `font_file`, with a relative path.
- **Validation**: Unknown top-level keys are ignored. Unknown paint params,
  wrong types, newer schema versions and an `output` that is not `.png` or `.svg` are
  errors. The CLI replaces an existing file at `output` without asking. Saving over the recipe's own theme file is refused.

## CLI

```
textlogoroator render TEXT --theme FILE -o OUT.png [options]
textlogoroator render --shape FILE.svg --theme FILE -o OUT.png [options]
textlogoroator render --recipe FILE [options]
textlogoroator gui [--theme FILE] [--recipe FILE]
textlogoroator fonts [FILTER] [--families] [--paths]   # list system fonts
textlogoroator paints       # list paint sets and their params
textlogoroator parts FILE.svg   # list the parts of an SVG, for a layer's parts=
```

`render` options:

- `--font FAMILY[:STYLE]|PATH`: A system font (for example,
  `"Helvetica Neue:Bold"`) or a font file path. See [Fonts](#fonts). Default:
  the platform default font. `render_argv` omits `--font` only when
  `LogoSpec.font` is `None`.
- `--size PX`: Font size in output pixels. Default: `200`.
- `--padding PX`: Space around the text. Default: `40`.
- `--theme FILE`, `--theme-name NAME`: See [Themes](#themes-imagethemeextractor-json).
- `--background-role`, `--paint-role`, `--base-role KEY`: Role overrides.
- `--transparent` / `--no-transparent`: Use a transparent background.
- `--paint NAME`: A paint set for single-layer renders. Default: `dots`.
- Paint parameters as `--<paint>-<param>`, for example `--dots-spacing 16` or
  `--lines-angle 30`.
- In `--layer` values, write a comma as `\,` and a backslash as `\\`.
- `--offset-x PX`, `--offset-y PX`: Move the paint layer. In `--layer`, use
  `offset_x=` and `offset_y=`.
- `--opacity N`: Paint layer opacity, 0 to 100 percent. In `--layer`, use
  `opacity=`.
- In `--layer` only: `fill=KEY` fills the layer's letters under its pattern;
  `parts=NAME+NAME` fills only those parts of the SVG shape (write a `+` in a name as
  `\+`).
- **Gradients**: in `--layer`, `FROM..TO` makes a setting fade across the text,
  for example `radius=6..1`, `opacity=100..20` or
  `role=accent..text`. `gradient-shape`
  (`linear`, `radial-out`, `radial-in`), `gradient-span` (`text`, `letter`), `gradient-center-x`, `gradient-center-y`,
  `gradient-angle`, `gradient-start`, `gradient-end` and `gradient-mid` adjust the fade. See the
  [gradients plan](plans/gradients.md).
- `--layer SPEC`: Repeatable paint layer (`PAINT[:key=value,...]`, for example
  `--layer lines:role=text,angle=30 --layer dots:role=accent,stagger=true`),
  composited bottom to top. Cannot be combined with `--paint`, `--paint-role`,
  or `--<paint>-*`.
- `--supersample N`: Default: `4`.
- `-o/--output PATH`: The output file: an SVG if it ends in `.svg`, else a PNG. The folder must exist. Required
  unless the recipe has an `output`.
- `--recipe FILE`: Replay a [recipe](#recipes). `TEXT`, `--theme` and `-o` are
  then optional, and every option that is passed overrides the recipe:
  - `--theme` drops the recipe's theme name and saved colors.
  - `--paint`, `--paint-role`, `--offset-x/-y`, `--opacity` and `--<paint>-*` change the layer of a
    single-layer recipe. They are rejected for a recipe with several layers.
  - `--layer` replaces all layers.
- `--save-recipe FILE`: After rendering, save the settings as a recipe.

Paint options for a paint set other than `--paint` are rejected (exit code 2).
Theme, font, paint-parameter and render errors print `textlogoroator: error: ...`
and exit with code 1.

## GUI (PySide6)

`textlogoroator gui` opens `ui.main_window.MainWindow`. The window opens the
`--theme` file, or the bundled sample theme
(`assets/themes/sample.json`) if no file is given or the file cannot be read.

On macOS, the command first makes `TextLogoroator.app` in the user's data folder
(`~/.local/share/textlogoroator`) and restarts itself inside it, because macOS takes
an app's name from its bundle. The bundle links to the current Python environment.
If it cannot be made, the GUI runs as plain Python.

**About TextLogoroator** (application menu on macOS, **Help** elsewhere) shows the
logo and version.

- **Left column** (scrolls): groups that mirror the CLI.
  - **Text**: multi-line text.
  - **Font**: `ui.widgets.font_picker.FontPicker`. It has a searchable family
    combo (the completer matches any part of the name, case-insensitive), a
    style combo, and **File…** to choose a font file. A chosen file is added
    at the top of the family list, and the style combo is disabled for it. When
    the family changes, the current style is kept if the new family has it;
    otherwise the Regular-like default is used. The window starts with the
    default font selected as an explicit `"Family:Style"`. Size; padding.
  - **Theme**: **Open…**; a theme combo (the themes in the last opened file,
    then the bundled themes); color chips; role combos for **Background** and
    **Letter fill** (base, `None` by default) with color icons; **Transparent
    background**.
  - **Layers**: a top-to-bottom list of paint layers (each with an eye
    icon to hide or show it, a color swatch, and a paint/role label; hidden
    layers are dimmed), **Add / Dup / Remove / Up /
    Down** buttons, **One Layer per Part** (for an SVG shape with parts; it asks before it
    replaces several layers, and the first new layer keeps the settings of the bottom
    layer), and the selected-layer editor: paint-set combo, **Reset**,
    per-layer **Color** role combo, **Fill** (`None` or a role), **Parts** (for an SVG shape
    with parts: a menu with **Whole shape** and a check box for each part, which stays open
    so that several can be chosen; `ui.widgets.parts_button`), X/Y **Offset**, **Opacity**,
    a **Gradient** section (shown
    when a ramp button makes a setting fade From → To; see the
    [gradients plan](plans/gradients.md); its handles can also be dragged on
    the preview while the mouse is over it), and the parameter form
    (`ui.widgets.param_form.ParamForm`) generated from the paint set's `Params`.
    Adding a layer picks an unused paint set and the next distinct theme role
    (`themes.next_layer_role`). The layer list shows a layer's parts. When the shape
    changes, layers lose the parts that the new shape does not have (a status message, or
    a note when a recipe is opened); with text, layers have no parts.
- **Preview** (`ui.widgets.preview.PreviewWidget`): the logo, scaled down to
  fit and never scaled up, over a checkerboard. A render error shows as a
  message in the preview, and export is disabled until the error is fixed.
- **Rendering**: Each control change restarts a 150 ms single-shot `QTimer`.
  The preview renders at `supersample=2` on the GUI thread.
- **Export…** renders at `supersample` 4, or that of the opened recipe, and saves a PNG or
  SVG. The default name is the slugified text, with the type of the last export.
- **Copy CLI Command** copies a POSIX-shell `textlogoroator render` command
  built by `cli.render_argv`. The command omits default values. The command
  writes to the last export path, or to `<slug>.png`. The CLI command makes
  the same file as **Export…** (tested).
- **Open Recipe…** (Ctrl/Cmd+O) and **Save Recipe…** (Ctrl/Cmd+S):
  - Saving stores the last export path, or `<slug>.png` beside the recipe if
    nothing was exported.
  - Opening restores every control. **Export…** then suggests the recipe's
    `output`.
  - A recipe that cannot be loaded changes nothing. Missing fonts, theme files
    or theme colors are replaced, and one warning lists them.
  - With saved colors (no theme file), **Copy CLI Command** is disabled.
- **Theme switch**: When the theme changes, each role combo keeps its key if
  the new palette has that key. Otherwise the combo uses the default.
- **Settings**: The last-used theme, font, export and recipe folders are kept in
  `$XDG_DATA_HOME/textlogoroator/settings.json`
  (`~/.local/share/textlogoroator/settings.json` by default).
- The GUI does not contain rendering logic. The GUI only builds a `LogoSpec`
  and calls `render_logo` or `save_logo`.

## Package Layout

```
src/textlogoroator/
  __init__.py        main() → cli.main
  cli.py             argparse subcommands
  spec.py            LogoSpec, PaintLayer
  render.py          render_logo, text mask, compositing
  shapes.py          SVG shapes: shape_mask, shape_parts, pieces, shape_outlines
  svg.py             render_svg
  outlines.py        letter outlines (fontTools)
  export.py          save_logo (PNG or SVG)
  fonts.py           system font index, Family:Style resolution, default font
  recipes.py         Recipe, load_recipe, save_recipe
  blend.py           vivid color blending (OKLCH)
  gradient.py        Gradient, GradientField (layer settings that fade)
  themes.py          Palette, PaintColors, load_theme, role resolution
  paints/__init__.py PaintSet protocol and registry
  paints/_grid.py    grid and rotation helpers
  paints/_shapes.py  circles, polygons and other shapes of a pattern
  paints/dots.py
  paints/marks.py    crosses, hashes, stars, glyphs
  paints/lines.py    lines, lines-stretch (segments, overhang, caps)
  mac_app.py         macOS app bundle (name and icon)
  ui/__init__.py     GUI main(), app stylesheet
  ui/main_window.py  MainWindow
  ui/settings.py     XDG data folder, RecentDirs
  ui/widgets/        FontPicker, GradientEditor, GradientHandles, ParamForm,
                     PreviewWidget, AboutDialog
  assets/            logo_light.png (for dark pages), logo_dark.png (for light pages)
  assets/icons/      eye.svg, eye-off.svg (layer visibility), ramp.svg (gradients),
                     app.png (icon source), app-icon.png and app.icns (made from it)
  assets/themes/     sample.json (GUI startup theme) and other bundled themes
tests/
  fixtures/fonts/    Orbitron (Regular, Black), Audiowide (Regular): the only
                     fonts the tests index
```

## Testing

Run the tests with `uv run pytest`. Cover these areas:

- Theme parsing: RGB and Hex formats, more than one theme, invalid colors, and
  role fallbacks.
- Fonts: indexing, `"Family:Style"` matching, the default font, font files,
  and errors. An autouse fixture sets `TEXTLOGOROATOR_FONT_DIRS` to
  `tests/fixtures/fonts/`, so results do not depend on installed fonts.
- Mask rendering.
- Recipes: round trips, relative paths, missing inputs, invalid files, CLI
  overrides, and that GUI and CLI renders of one recipe match.
- Each paint set: paint pixels appear only inside the mask (with a small
  tolerance at anti-aliased edges). `lines-stretch`, `overhang` and `cap`
  paint outside the mask by design; they are tested on simple box masks for
  exact segment ends.
- Parts (`tests/test_parts.py`, `tests/fixtures/shapes/layers.svg` with Inkscape
  layers): names, masks, outlines, letters, fills, CLI, recipes, SVG output.
- SVG: rendered with `resvg-py` and compared with the PNG. Shape outlines are drawn on
  top of the drawn shape and compared, also with `<style>` rules, units and each
  `preserveAspectRatio`.
- A CLI end-to-end test that writes a PNG to `tmp_path`.
- The GUI: headless tests (`QT_QPA_PLATFORM=offscreen`, as in
  ImageThemeExtractor). The tests check that the controls build the expected
  `LogoSpec`, the debounce, error display, export, theme switching, and that
  **Copy CLI Command** reproduces **Export…** byte for byte. An autouse
  fixture points `HOME` and `XDG_DATA_HOME` at a temporary folder.
