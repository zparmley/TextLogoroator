"""Logo preview: the rendered image scaled to fit, over a checkerboard for transparency."""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from textlogoroator.ui.widgets.gradient_handles import TIPS, GradientHandles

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
    """Show a logo scaled down to fit (never scaled up), or a centred message.

    While the mouse is over the preview, the handles of the selected layer's gradient
    are shown. Dragging one emits ``gradientDragged`` with the new ``Gradient``.
    """

    gradientDragged = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self._message = ""
        self._checker = _checkerboard()
        self._handles: GradientHandles | None = None
        self._hovered = False
        self._dragging: str | None = None
        self.setMouseTracking(True)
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

    # ---- gradient handles -----------------------------------------------

    def set_handles(self, handles: GradientHandles | None) -> None:
        self._handles = handles
        if handles is None:
            self._dragging = None
            self._show_handle_hint(None)
        self.update()

    def handles(self) -> GradientHandles | None:
        return self._handles

    def is_dragging(self) -> bool:
        return self._dragging is not None

    def _scale(self) -> float:
        return self.image_rect().width() / self._pixmap.width() if self._pixmap is not None else 1.0

    def to_widget(self, p: QPointF) -> QPointF:
        return QPointF(self.image_rect().topLeft()) + p * self._scale()

    def _to_image(self, p: QPointF) -> QPointF:
        return (p - QPointF(self.image_rect().topLeft())) / self._scale()

    def _handle_at(self, p: QPointF) -> str | None:
        if self._handles is None or self._pixmap is None:
            return None
        return self._handles.handle_at(self._to_image(p), self._scale())

    def _show_handle_hint(self, name: str | None) -> None:
        self.setCursor(Qt.CursorShape.ArrowCursor if name is None else Qt.CursorShape.PointingHandCursor)
        self.setToolTip(TIPS.get(name, ""))

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hovered = True
        self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hovered = False
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = self._handle_at(event.position())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = None
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging is None:
            self._show_handle_hint(self._handle_at(event.position()))
        elif self._handles is not None and self._pixmap is not None:
            snap = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            gradient = self._handles.dragged(self._dragging, self._to_image(event.position()), snap)
            if gradient != self._handles.gradient:
                self.gradientDragged.emit(gradient)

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
        if self._handles is not None and (self._hovered or self._dragging is not None):
            self._handles.paint(p, QPointF(target.topLeft()), self._scale())
        p.end()
