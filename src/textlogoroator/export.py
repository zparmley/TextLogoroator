"""Save a logo to a file: SVG if the name ends in ``.svg``, else PNG."""

from __future__ import annotations

from pathlib import Path

from textlogoroator.render import render_logo
from textlogoroator.spec import LogoSpec
from textlogoroator.svg import render_svg


def save_logo(spec: LogoSpec, path: Path) -> tuple[int, int]:
    """Write the logo, and return its size in pixels."""
    if path.suffix.lower() == ".svg":
        document, size = render_svg(spec)
        path.write_text(document, encoding="utf-8")
        return size
    image = render_logo(spec)
    image.save(path, format="PNG")
    return image.size
