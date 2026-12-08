"""Centering measured on synthetic photos of cards with known borders."""

import io

import cv2
import numpy as np
import pytest
from PIL import Image

from cards.centering import CannotMeasure, measure
from cards.management.commands.check_centering import annotate

YELLOW = (238, 196, 48)
SILVER = (190, 192, 198)
BACK_BLUE = (28, 62, 150)
SWIRL_BLUE = (80, 130, 215)
FRAME_GREEN = (110, 160, 90)
FRAME_RED = (190, 70, 55)

DRAW_PX_PER_MM = 20


def draw_card(border, frame, borders_mm, size_mm=(63, 88), seed=0):
    """A flat card as an RGB array: border colour, then the frame, then art."""
    rng = np.random.default_rng(seed)
    left, right, top, bottom = (round(b * DRAW_PX_PER_MM) for b in borders_mm)
    width, height = (s * DRAW_PX_PER_MM for s in size_mm)
    card = np.empty((height, width, 3), np.uint8)
    card[:] = border
    card[top : height - bottom, left : width - right] = frame
    # Random coloured blocks stand in for the artwork, inside the frame.
    inset = 2 * DRAW_PX_PER_MM
    for _ in range(60):
        x = rng.integers(left + inset, width - right - inset - 40)
        y = rng.integers(top + inset, height - bottom - inset - 40)
        w, h = rng.integers(20, 200, size=2)
        x2 = min(x + w, width - right - inset)
        y2 = min(y + h, height - bottom - inset)
        card[y:y2, x:x2] = rng.integers(0, 256, size=3)
    return card


def draw_full_art(seed=0):
    """Artwork right to the edge, with no border at all."""
    rng = np.random.default_rng(seed)
    card = rng.integers(0, 256, size=(88, 63, 3)).astype(np.uint8)
    size = (63 * DRAW_PX_PER_MM, 88 * DRAW_PX_PER_MM)
    return cv2.resize(card, size, interpolation=cv2.INTER_NEAREST)


def rounded_mask(height, width, radius):
    mask = np.zeros((height, width), np.float32)
    cv2.rectangle(mask, (radius, 0), (width - 1 - radius, height - 1), 1, -1)
    cv2.rectangle(mask, (0, radius), (width - 1, height - 1 - radius), 1, -1)
    for cx in (radius, width - 1 - radius):
        for cy in (radius, height - 1 - radius):
            cv2.circle(mask, (cx, cy), radius, 1, -1)
    return mask


def photograph(card, angle=0, tilt=0.0, blur=1.2, noise=4.0, seed=0):
    """Place the card on a dark table, turned and in perspective, as a JPEG."""
    rng = np.random.default_rng(seed)
    canvas_w, canvas_h = 2400, 3000
    height, width = card.shape[:2]
    scale = 1500 / width
    # The card's corners around the centre of the photo, turned by angle.
    half = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * [width, height] / 2 * scale
    # Tilt makes the top narrower than the bottom, as if the phone leaned back.
    half[:2, 0] *= 1 - tilt
    half[2:, 0] *= 1 + tilt
    turn = np.radians(angle)
    rotation = np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]])
    corners = half @ rotation.T + [canvas_w / 2, canvas_h / 2]
    corners += rng.normal(0, 6, size=corners.shape)

    source = np.float32([[0, 0], [width, 0], [width, height], [0, height]]) - 0.5
    matrix = cv2.getPerspectiveTransform(source, corners.astype(np.float32))
    placed = cv2.warpPerspective(
        card, matrix, (canvas_w, canvas_h), flags=cv2.INTER_AREA
    )
    mask = rounded_mask(height, width, radius=3 * DRAW_PX_PER_MM)
    alpha = cv2.warpPerspective(mask, matrix, (canvas_w, canvas_h))[..., None]

    table = np.full((canvas_h, canvas_w, 3), (22, 24, 30), np.float32)
    photo = table * (1 - alpha) + placed * alpha
    photo = cv2.GaussianBlur(photo, (0, 0), blur)
    photo += rng.normal(0, noise, size=photo.shape)
    return jpeg(np.clip(photo, 0, 255).astype(np.uint8))


def jpeg(pixels, **save_options):
    out = io.BytesIO()
    Image.fromarray(pixels).save(out, "JPEG", quality=92, **save_options)
    return out.getvalue()


def share(a, b):
    return 100 * max(a, b) / (a + b)


CASES = [
    # border colour, frame colour, (left, right, top, bottom) mm, angle, tilt
    pytest.param(YELLOW, FRAME_GREEN, (2.0, 4.0, 3.0, 3.5), -12, 0.05, id="yellow"),
    pytest.param(YELLOW, FRAME_RED, (3.4, 2.6, 2.2, 3.9), 8, -0.06, id="yellow-red"),
    pytest.param(SILVER, FRAME_RED, (3.0, 3.0, 4.2, 2.3), 17, 0.03, id="silver"),
    pytest.param(BACK_BLUE, SWIRL_BLUE, (2.5, 3.8, 3.6, 3.6), -5, 0.08, id="back"),
    pytest.param(YELLOW, FRAME_GREEN, (1.6, 4.4, 3.1, 3.1), 0, 0.0, id="straight"),
]


@pytest.mark.parametrize("border, frame, borders_mm, angle, tilt", CASES)
def test_measures_known_borders(border, frame, borders_mm, angle, tilt):
    photo = photograph(draw_card(border, frame, borders_mm), angle=angle, tilt=tilt)

    centering = measure(photo)

    left, right, top, bottom = borders_mm
    assert centering.left_right == pytest.approx(share(left, right), abs=1)
    assert centering.top_bottom == pytest.approx(share(top, bottom), abs=1)
    measured = (centering.left, centering.right, centering.top, centering.bottom)
    assert measured == pytest.approx(borders_mm, abs=0.15)


def test_card_lying_sideways_is_stood_up():
    borders = (2.0, 4.0, 3.0, 3.6)
    photo = photograph(draw_card(YELLOW, FRAME_GREEN, borders), angle=90, tilt=0.04)

    centering = measure(photo)

    # Which way up it ends is a guess, but the pairs stay pairs.
    assert centering.left_right == pytest.approx(share(2.0, 4.0), abs=1)
    assert centering.top_bottom == pytest.approx(share(3.0, 3.6), abs=1)


def test_exif_orientation_is_applied():
    borders = (2.4, 3.6, 2.8, 3.8)
    photo = photograph(draw_card(YELLOW, FRAME_GREEN, borders), angle=4)
    # Store the pixels on their side and record the turn, as phones do.
    pixels = np.asarray(Image.open(io.BytesIO(photo)))
    sideways = np.rot90(pixels)  # 90 degrees counterclockwise
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 clockwise to display
    photo = jpeg(np.ascontiguousarray(sideways), exif=exif)

    centering = measure(photo)

    measured = (centering.left, centering.right, centering.top, centering.bottom)
    assert measured == pytest.approx(borders, abs=0.15)


def test_ratio_is_the_larger_share():
    photo = photograph(draw_card(YELLOW, FRAME_GREEN, (4.0, 2.0, 3.0, 3.0)), angle=3)

    centering = measure(photo)

    assert centering.left_right == pytest.approx(66.7, abs=1)
    assert centering.top_bottom == pytest.approx(50, abs=1)


def test_refuses_what_isnt_a_photo():
    with pytest.raises(CannotMeasure, match="isn't a photo"):
        measure(b"not a picture")


def test_refuses_a_photo_with_no_card():
    empty = np.full((1600, 1200, 3), 25, np.uint8)
    with pytest.raises(CannotMeasure, match="No card found"):
        measure(jpeg(empty))


def test_refuses_a_shape_with_the_wrong_proportions():
    square = draw_card(YELLOW, FRAME_GREEN, (3, 3, 3, 3), size_mm=(80, 80))
    with pytest.raises(CannotMeasure, match="shape of a card"):
        measure(photograph(square, angle=10))


def test_refuses_when_a_border_cant_be_found():
    # Artwork the colour of the border on every side: no inner edge to find.
    plain = draw_card(YELLOW, YELLOW, (3, 3, 3, 3))
    plain[:] = YELLOW
    with pytest.raises(CannotMeasure, match="Couldn't find the left border"):
        measure(photograph(plain, angle=6))


def test_refuses_full_art():
    with pytest.raises(CannotMeasure, match="Couldn't find the .* border"):
        measure(photograph(draw_full_art(), angle=-7))


def test_check_centering_annotates_the_photo():
    photo = photograph(draw_card(YELLOW, FRAME_GREEN, (2.0, 4.0, 3.0, 3.0)), angle=5)

    text, picture = annotate(photo)

    assert text.startswith("L/R 66.")
    assert picture.shape[1] == 1200


def test_check_centering_reports_a_refusal():
    text, _ = annotate(jpeg(np.full((800, 600, 3), 25, np.uint8)))

    assert text.startswith("No card found")
