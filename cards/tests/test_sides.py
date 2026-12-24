"""Matching the check's sides to the card's real ones."""

import numpy as np
import pytest

from cards.centering import _order_corners
from evaluation.sides import facing, real_sides

WIDTHS = {"left": 1, "right": 2, "top": 3, "bottom": 4}


def test_a_card_read_the_right_way_up_keeps_its_sides():
    assert real_sides(WIDTHS, "right", "right") == WIDTHS


@pytest.mark.parametrize("card_top, check_top", [("down", "up"), ("right", "left")])
def test_a_card_read_upside_down_swaps_both_pairs(card_top, check_top):
    real = real_sides(WIDTHS, card_top, check_top)

    assert real == {"left": 2, "right": 1, "top": 4, "bottom": 3}


def test_a_quarter_turn_means_something_went_wrong():
    with pytest.raises(ValueError):
        real_sides(WIDTHS, "up", "right")


@pytest.mark.parametrize("rise, end", [(5, "right"), (-5, "left")])
def test_on_a_sideways_card_the_check_takes_the_higher_end_as_top(rise, end):
    # A card lying on its side, its right end this much higher than its left.
    corners = np.array([(100, 200), (800, 200 - rise), (800, 700 - rise), (100, 700)])

    assert facing(_order_corners(corners)) == end


def test_on_an_upright_card_the_check_faces_up():
    corners = np.array([(100, 100), (600, 100), (600, 800), (100, 800)])

    assert facing(_order_corners(corners)) == "up"
