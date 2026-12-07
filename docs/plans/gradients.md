# Plan: Layer Gradients

Status: done.

## Goal

Let layer settings change gradually across the text: for example, dots that
grow from left to right, or a layer that fades out. Keep the GUI simple for
users who do not use gradients.

## Design

Two ideas are separate:

- **Where the fade runs**: the gradient. Each layer has at most one.
- **Which settings follow it**: each setting that follows the gradient has a
  From value and a To value. The setting's normal value is the From value.

To get two different fades, duplicate the layer.

### Settings that can follow a gradient

| Setting | Paint sets |
|---|---|
| `opacity` | All |
| `spacing` | All |
| Color (theme color to theme color) | All |
| `radius` | `dots` |
| `width` | `lines`, `lines-stretch` |
| `size` | `crosses`, `hashes`, `stars`, `glyphs` |
| `rotation` | `crosses`, `hashes`, `stars`, `glyphs` |

### Gradient settings

| Setting | Default | Meaning |
|---|---|---|
| `shape` | `linear` | `linear`; `radial-out` (From at the center, To at the farthest corner of the text); or `radial-in` (the reverse). Radial fades are circles. |
| `span` | `text` | `text`: one fade across the whole text. `letter`: the fade restarts on each letter and fits that letter's own width and height. |
| `center_x`, `center_y` | 50 % | Radial: the center, from the left and the top of the text. |
| `angle` | 0° | Linear: direction. 0° runs left to right; 90° runs bottom to top (counter-clockwise, like the other angles). |
| `start` | 0 % | Where the fade begins, across the text. Before it, the value is From. |
| `end` | 100 % | Where the fade finishes, across the text. After it, the value is To. |
| `mid` | 50 % | Where the halfway value falls, between `start` and `end`. |

### Behavior

- **Range**: `start` and `end` are measured across the text, without padding.
  A fade still fits when the text or font changes.
- **Midpoint**: 50 % is an even fade. Other values bend the fade smoothly, with
  no hard break.
- **Shrinking to nothing**: `size`, `radius` and `width` can fade to 0.
- **Between letters**: with `span` `letter`, paint outside the letters follows the
  nearest letter.
- **Whole marks**: each mark takes its size and rotation from its center, so
  shapes do not distort. Opacity fades smoothly through marks.
- **Line thickness**: when `size` fades, the line widths in `crosses` and
  `hashes` shrink with the mark. The largest mark has the set width.
- **Color**: colors blend in OKLCH. The hue turns the short way around the color
  wheel, so the middle stays vivid, and can show hues that are not in the theme.
- **Spacing of marks**: the grid has the closest spacing, and marks are left out
  where it must be wider. The rest stay in rows and columns: at double the
  spacing, every second row and column is left. A fixed dither pattern (Bayer)
  chooses the marks, so renders repeat exactly.
- **Spacing of lines**: lines always spread out across their own direction,
  whatever the gradient's angle is. The angle only chooses which way. `span` has no
  effect on them.
- **Tapered lines**: when `width` fades, each stripe tapers. Caps and the letters
  that a stripe touches depend on its thickness at that point.
- **Offset**: the gradient moves with the layer, so a duplicated drop shadow
  fades in the same way.
- **Compatibility**: existing recipes, and logos without a gradient, render
  exactly as before.

### GUI

Each supported setting has a small toggle (◢). The **Gradient** section shows
only when at least one toggle is on.

```
 Radius    [ 2 px ] → [ 7 px ]   [◢]   ◢ on: From → To
 Opacity   [ 100% ] → [ 20%  ]   [◢]
 Rotation  [ 0°   ]              [◿]   ◿ off: one value

 ┌ Gradient ──────────────────────────────┐
 │ Angle [90°]                   [Reverse]│
 │ ░░░░░▒▒▒▒▒▒▒▓▓▓▓▓▓▓████████████        │
 │ ▲start      ◆midpoint          ▲end    │
 └────────────────────────────────────────┘
```

- Start, midpoint and end are draggable handles.
- **Reverse** flips the fade.
- When a toggle is turned on, To starts at 0 % for opacity, half the current
  size, or the current rotation + 90°, so that the effect shows at once.

### CLI

In `--layer`, a range is two values with two dots between them:

```
--layer "dots:radius=2..7,opacity=100..20,gradient-angle=90,gradient-mid=40"
```

The single-layer options (`--opacity`, `--dots-radius`, ...) take only one
value. With `--recipe`, they replace the fade of that setting.

### Recipes

The gradient is saved with its layer.

## Stages

1. **Rendering, CLI and recipes.** (Done.) Then show sample images to the user before
   stage 2, because the look is cheaper to change at that point.
2. **GUI**: toggles, From → To fields, and the gradient bar. (Done. The bar also
   has Start, Mid and End number fields, for exact values and keyboard use.)
3. **Tapered line width** for `lines` and `lines-stretch`. (Done.)
4. **Color fades** from one theme color to another. (Done. In `--layer`:
   `role=accent..text`.)
5. **Radial gradients**. (Done.)
6. **Per-letter gradients**, where the fade restarts on each letter. (Done.)
7. **Handles on the preview**, to drag the gradient directly on the logo. (Done.
   They show while the mouse is over the preview.)
8. **Spacing**. (Done.) Marks thin out; lines spread apart.

## Saved for Later

Nothing is left from the original list.
