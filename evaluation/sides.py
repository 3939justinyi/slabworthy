"""Match the check's sides to the card's real ones, for the accuracy test.

The check gets each photo the way it was saved, and takes one of the card's
short sides as its top. On a card lying sideways or upside down that can be the
real bottom, and its left is then the real right. photos.csv says which way the
real top points, and the corners the check found say which way its top faced.
"""

DIRECTIONS = ("up", "right", "down", "left")  # in clockwise order


def facing(corners):
    """Which way the check's top faced in the photo.

    corners are the ones it found: its top left, top right, bottom right and
    bottom left, each (x, y) with y pointing down.
    """
    xs, ys = zip(*corners)
    x = (xs[0] + xs[1]) / 2 - sum(xs) / 4
    y = (ys[0] + ys[1]) / 2 - sum(ys) / 4
    if abs(x) > abs(y):
        return "right" if x > 0 else "left"
    return "down" if y > 0 else "up"


def real_sides(widths, card_top, check_top):
    """The check's {side: width}, renamed to the card's real sides."""
    turn = (DIRECTIONS.index(check_top) - DIRECTIONS.index(card_top)) % 4
    if turn == 0:
        return dict(widths)
    if turn == 2:
        return {
            "left": widths["right"],
            "right": widths["left"],
            "top": widths["bottom"],
            "bottom": widths["top"],
        }
    # The check always takes a short side as its top, so it found something else.
    raise ValueError(f"The card's top points {card_top}, the check's {check_top}.")
