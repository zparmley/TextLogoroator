from __future__ import annotations

import dataclasses
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF

from textlogoroator.gradient import Gradient
from textlogoroator.ui.widgets.gradient_handles import GradientHandles

BOX = (100, 50, 300, 150)


def _xy(p: QPointF) -> tuple[float, float]:
    return p.x(), p.y()


def test_linear_points():
    points = GradientHandles(Gradient(start=10, end=60), BOX, offset=(5, -5)).points(2.0)
    assert _xy(points["start"]) == pytest.approx((125, 95)) and _xy(points["end"]) == pytest.approx((225, 95))
    assert _xy(points["mid"]) == pytest.approx((175, 95))
    assert _xy(points["angle"]) == pytest.approx((205, 75))  # 40 widget px above the center
    up = GradientHandles(Gradient(angle=90), BOX).points(1.0)
    assert _xy(up["start"]) == pytest.approx((200, 150)) and _xy(up["end"]) == pytest.approx((200, 50))


def test_radial_points():
    out = GradientHandles(Gradient(shape="radial-out"), BOX).points(1.0)
    assert _xy(out["center"]) == _xy(out["start"]) == (200, 100)
    assert abs(out["end"].x() - 200) == pytest.approx(100) and abs(out["end"].y() - 100) == pytest.approx(50)
    inward = GradientHandles(Gradient(shape="radial-in"), BOX).points(1.0)
    assert _xy(inward["end"]) == pytest.approx((200, 100)) and _xy(inward["start"]) == pytest.approx(_xy(out["end"]))


@pytest.mark.parametrize("gradient", [
    Gradient(), Gradient(angle=37, start=10, end=70, mid=30), Gradient(angle=-120),
    Gradient(shape="radial-out", start=20, end=80), Gradient(shape="radial-in", start=20, end=80, center_x=10),
])
@pytest.mark.parametrize("name, value", [("start", 40), ("end", 90), ("mid", 65)])
def test_drag_matches_where_the_handle_lands(gradient, name, value):
    wanted = dataclasses.replace(gradient, **{name: float(value)})
    target = GradientHandles(wanted, BOX, (7, 3)).points(1.0)[name]
    dragged = GradientHandles(gradient, BOX, (7, 3)).dragged(name, target)
    assert getattr(dragged, name) == pytest.approx(value, abs=1)
    assert dataclasses.replace(dragged, **{name: float(value)}) == wanted  # nothing else moved


@pytest.mark.parametrize("to, angle", [((200, 0), 0), ((0, 100), 90), ((200, 300), 180), ((400, 100), -90)])
def test_drag_angle(to, angle):
    assert GradientHandles(Gradient(angle=33), BOX).dragged("angle", QPointF(*to)).angle == angle


def test_drag_angle_snaps_and_ignores_the_center():
    handles = GradientHandles(Gradient(angle=33), BOX)
    assert handles.dragged("angle", QPointF(190, 20)).angle == 7
    assert handles.dragged("angle", QPointF(190, 20), snap=True).angle == 0
    assert handles.dragged("angle", QPointF(200, 100)) == handles.gradient


def test_drag_limits():
    handles = GradientHandles(Gradient(start=20, end=60), BOX)
    assert handles.dragged("start", QPointF(999, 0)).start == 59
    assert handles.dragged("end", QPointF(-999, 0)).end == 21
    assert handles.dragged("mid", QPointF(-999, 0)).mid == 1
    radial = GradientHandles(Gradient(shape="radial-out"), BOX)
    moved = radial.dragged("center", QPointF(150, 999))
    assert (moved.center_x, moved.center_y) == (25, 100)


def test_handle_at():
    handles = GradientHandles(Gradient(), BOX)
    assert handles.handle_at(QPointF(102, 103), 1.0) == "start"
    assert handles.handle_at(QPointF(102, 103), 4.0) is None  # out of reach on the screen
    assert handles.handle_at(QPointF(200, 61), 1.0) == "angle"
    assert handles.handle_at(QPointF(130, 60), 1.0) is None
    assert GradientHandles(Gradient(shape="radial-out"), BOX).handle_at(QPointF(201, 100), 1.0) == "center"
