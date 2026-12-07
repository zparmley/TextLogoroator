"""TextLogoroator: stylized text logos painted with ImageThemeExtractor themes."""

from __future__ import annotations


def main() -> None:
    import sys

    from textlogoroator.cli import main as cli_main
    from textlogoroator.mac_app import relaunch

    relaunch(sys.argv[1:])
    sys.exit(cli_main())
