"""PySide6 GUI for TextLogoroator. Start it with ``textlogoroator gui``.

The app style follows ImageThemeExtractor (Fusion style, light stylesheet).
Themes color the logo only, never the GUI.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from textlogoroator.ui.main_window import MainWindow

_APP_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #F4F5F7;
    color: #1F242D;
    font-size: 12px;
}
QLabel, QCheckBox, QStackedWidget, ParamForm, FontField, FontPicker, RampRow, GradientBar, GradientEditor {
    background-color: transparent;
}
QGroupBox {
    font-weight: 600;
    color: #363E4B;
    border: 1px solid #D5DAE2;
    border-radius: 7px;
    margin-top: 10px;
    padding-top: 8px;
    background-color: #FAFBFD;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 5px;
    background-color: #F4F5F7;
}
QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #C6CDD8;
    border-radius: 5px;
    padding: 5px 14px;
    font-weight: 500;
}
QPushButton:hover:enabled {
    background-color: #EFF2F6;
    border-color: #9FA9B8;
}
QPushButton:disabled {
    color: #9BA3B0;
    background-color: #ECEFF3;
}
QPushButton#primaryButton {
    background-color: #2E6CDC;
    color: #FFFFFF;
    border-color: #275EC2;
    font-weight: 600;
}
QPushButton#primaryButton:hover:enabled {
    background-color: #255BC0;
}
QPushButton#primaryButton:disabled {
    background-color: #AFC6F0;
    border-color: #A5BCE8;
    color: #F4F7FC;
}
QCheckBox::indicator {
    width: 13px;
    height: 13px;
    border: 1px solid #9FA9B8;
    border-radius: 3px;
    background-color: #FFFFFF;
}
QCheckBox::indicator:checked {
    background-color: #2E6CDC;
    border-color: #275EC2;
}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit, QListWidget {
    background-color: #FFFFFF;
    border: 1px solid #C6CDD8;
    border-radius: 4px;
    padding: 3px 6px;
}
QListWidget {
    padding: 2px;
}
QListWidget::item {
    padding: 3px 4px;
    border-radius: 3px;
}
QListWidget::item:selected {
    background-color: #DCE8FB;
    color: #1F242D;
}
/* The layer list's check box is drawn as an eye: checked = visible. */
QListWidget::indicator {
    width: 18px;
    height: 18px;
    border-radius: 3px;
}
QListWidget::indicator:hover {
    background-color: #C9D8F2;
}
QListWidget::indicator:checked {
    image: url("@ICONS@/eye.svg");
}
QListWidget::indicator:unchecked {
    image: url("@ICONS@/eye-off.svg");
}
QLabel#hint {
    color: #6B7380;
    font-size: 11px;
}
QToolButton#rampButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 3px;
}
QToolButton#rampButton:hover {
    background-color: #EFF2F6;
    border-color: #C6CDD8;
}
QToolButton#rampButton:checked {
    background-color: #DCE8FB;
    border-color: #2E6CDC;
}
QPushButton#layerActionButton {
    padding: 3px 8px;
}
"""

_ICONS = Path(__file__).resolve().parent.parent / "assets" / "icons"
_APP_STYLESHEET = _APP_STYLESHEET.replace("@ICONS@", _ICONS.as_posix())

# Keeps the window alive when an existing QApplication owns the event loop.
_windows: list[MainWindow] = []


def main(theme: str | Path | None = None, recipe: str | Path | None = None) -> int:
    """Open the TextLogoroator window. Returns the event loop's exit code."""
    app = QApplication.instance()
    owns_app = app is None
    if app is None:
        app = QApplication(sys.argv[:1])
    app.setApplicationName("TextLogoroator")
    app.setWindowIcon(QIcon(str(_ICONS / "app-icon.png")))
    app.setStyle("Fusion")
    app.setStyleSheet(_APP_STYLESHEET)

    window = MainWindow(theme_path=Path(theme) if theme else None)
    window.show()
    if recipe:
        window.open_recipe(recipe)
    _windows.append(window)
    return app.exec() if owns_app else 0


__all__ = ["MainWindow", "main"]
