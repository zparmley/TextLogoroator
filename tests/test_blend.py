from __future__ import annotations

import colorsys
import itertools

import pytest

from textlogoroator.blend import blend_steps

ORANGE, TEAL = (255, 122, 69), (62, 193, 174)
COLORS = [ORANGE, TEAL, (255, 0, 0), (0, 0, 255), (255, 220, 0), (128, 128, 128), (0, 0, 0), (255, 255, 255)]


@pytest.mark.parametrize("start, end", list(itertools.product(COLORS, COLORS)))
def test_exact_ends_and_no_jumps(start, end):
    steps = blend_steps(start, end)
    assert len(steps) == 256 and steps[0] == start and steps[-1] == end
    assert all(0 <= c <= 255 for rgb in steps for c in rgb)
    assert max(abs(a - b) for p, q in itertools.pairwise(steps) for a, b in zip(p, q)) <= 24


def test_middle_stays_vivid():
    def saturation(rgb):
        return colorsys.rgb_to_hsv(*(c / 255 for c in rgb))[1]

    plain = tuple((a + b) // 2 for a, b in zip(ORANGE, TEAL))
    assert saturation(blend_steps(ORANGE, TEAL)[128]) > 2 * saturation(plain)


def test_grays_stay_gray_and_do_not_add_hues():
    assert all(max(rgb) - min(rgb) <= 2 for rgb in blend_steps((0, 0, 0), (255, 255, 255)))
    # Gray to teal never turns red: teal is the only hue.
    assert all(r <= g + 2 for r, g, _ in blend_steps((128, 128, 128), TEAL))
