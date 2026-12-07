"""The About window."""

from __future__ import annotations

from importlib.metadata import version
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget

_LOGO = Path(__file__).resolve().parents[2] / "assets" / "logo_dark.png"  # dark ink, for the light GUI
_LOGO_WIDTH = 420


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("About TextLogoroator")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(6)
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(str(_LOGO)).scaledToWidth(
            round(_LOGO_WIDTH * ratio), Qt.TransformationMode.SmoothTransformation
        )
        pixmap.setDevicePixelRatio(ratio)
        self.logo = QLabel()
        self.logo.setPixmap(pixmap)
        self.logo.setAccessibleName("TextLogoroator")
        self.version = QLabel(f"Version {version('textlogoroator')}")
        text = QLabel("Text logos, painted with ImageThemeExtractor themes.")
        for label in (self.logo, text, self.version):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label)
        self.version.setObjectName("hint")
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
