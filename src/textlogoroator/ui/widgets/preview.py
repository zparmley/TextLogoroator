"""Logo preview: the rendered image scaled to fit, over a checkerboard for transparency."""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

_CHECK = 10
_CHECK_LIGHT = QColor("#FFFFFF")
_CHECK_DARK = QColor("#E3E6EB")


def pil_to_qimage(image: Image.Image) -> QImage:
    """Convert a PIL image to a QImage that owns its pixel data."""
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    return QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()


def _checkerboard() -> QPixmap:
    tile = QPixmap(_CHECK * 2, _CHECK * 2)
    tile.fill(_CHECK_LIGHT)
    p = QPainter(tile)
    p.fillRect(0, 0, _CHECK, _CHECK, _CHECK_DARK)
    p.fillRect(_CHECK, _CHECK, _CHECK, _CHECK, _CHECK_DARK)
    p.end()
    return tile


class PreviewWidget(QWidget):
    """Show a logo scaled down to fit (never scaled up), or a centred message."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self._message = ""
        self._checker = _checkerboard()
        self.setMinimumSize(320, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(720, 420)

    def has_image(self) -> bool:
        return self._pixmap is not None

    def set_image(self, image: Image.Image) -> None:
        self._pixmap = QPixmap.fromImage(pil_to_qimage(image))
        self._message = ""
        self.update()

    def set_message(self, message: str) -> None:
        self._pixmap = None
        self._message = message
        self.update()

    def message(self) -> str:
        return self._message

    def image_rect(self) -> QRect:
        """Rectangle where the image is drawn (empty when there is no image)."""
        if self._pixmap is None:
            return QRect()
        size = self._pixmap.size()
        if size.width() > self.width() or size.height() > self.height():
            size = size.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        x = (self.width() - size.width()) // 2
        y = (self.height() - size.height()) // 2
        return QRect(x, y, size.width(), size.height())

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt override)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._pixmap is None:
            p.setPen(QColor("#6B7380"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._message)
            p.end()
            return
        target = self.image_rect()
        p.drawTiledPixmap(target, self._checker)
        p.drawPixmap(target, self._pixmap)
        p.end()
