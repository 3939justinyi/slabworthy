"""Centering measured on synthetic photos of cards with known borders."""

import io

import cv2
import numpy as np
import pytest
from PIL import Image

from cards.centering import (
    FLAT_HEIGHT,
    FLAT_WIDTH,
    CannotMeasure,
    Step,
    _choose_pair,
    _first_dip,
    _is_shadow,
    even_light,
    find_borders,
    measure,
)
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


def smooth_noise(rng, shape, blur_mm, depth):
    """Random patches about blur_mm across, from -depth to depth."""
    small = rng.normal(size=(shape[0] // 10, shape[1] // 10)).astype(np.float32)
    small = cv2.GaussianBlur(small, (0, 0), blur_mm * DRAW_PX_PER_MM / 10)
    small *= depth / np.abs(small).max()
    return cv2.resize(small, (shape[1], shape[0]))[..., None]


def draw_weak_back(borders_mm, seed=0):
    """A back whose dark border is only a little darker than what's inside it.

    Colours come from phone photos of real backs. A bright swirl further in
    gives a much stronger edge than the border does.
    """
    rng = np.random.default_rng(seed)
    left, right, top, bottom = (round(b * DRAW_PX_PER_MM) for b in borders_mm)
    height, width = 88 * DRAW_PX_PER_MM, 63 * DRAW_PX_PER_MM
    inside = np.full((height, width, 3), (45, 57, 76), np.float32)
    inside += smooth_noise(rng, (height, width), 4, 9)
    swirl = np.zeros((height, width), np.float32)
    centre = (width // 2, height // 2)
    for x, y in ((24, 36), (22, 27), (17, 18)):
        axes = (x * DRAW_PX_PER_MM, y * DRAW_PX_PER_MM)
        cv2.ellipse(swirl, centre, axes, 0, 0, 360, 1, 3 * DRAW_PX_PER_MM)
    swirl = cv2.GaussianBlur(swirl, (0, 0), 0.7 * DRAW_PX_PER_MM)[..., None]
    inside += swirl * (105, 95, 85)
    card = np.empty((height, width, 3), np.float32)
    card[:] = (18, 30, 60)
    inner = np.s_[top : height - bottom, left : width - right]
    card[inner] = inside[inner]
    return np.clip(card, 0, 255).astype(np.uint8)


def draw_foil_front(borders_mm, seed=0, glitter=0):
    """A silver foil border beside a silver frame, under uneven glare.

    Glare crosses the card in bands. The foil reflects more of it than the
    frame does, so the border is lighter than the frame in some places, darker
    in others, and varies more along its length than it differs from the frame.
    glitter adds bright specks to the foil, as when light catches it directly.
    """
    rng = np.random.default_rng(seed)
    height, width = 88 * DRAW_PX_PER_MM, 63 * DRAW_PX_PER_MM
    left, right, top, bottom = (round(b * DRAW_PX_PER_MM) for b in borders_mm)
    inner = np.s_[top : height - bottom, left : width - right]
    inset = round(2.5 * DRAW_PX_PER_MM)
    picture = np.s_[
        top + inset : height - bottom - inset, left + inset : width - right - inset
    ]
    card = np.empty((height, width, 3), np.uint8)
    card[:] = (132, 120, 94)
    card[inner] = (110, 110, 108)
    # The picture's edge is a stronger step than the border's, but deeper in.
    card[picture] = (120, 75, 45)
    # Small print sits in the bottom border, as on real cards.
    baseline = (width * 3 // 10, height - bottom // 3)
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(card, "2026 SMALL PRINT / SMALL PRINT", baseline, font, 1, (40,) * 3, 3)

    foil = np.ones((height, width, 1), np.float32)
    foil[inner] = 0.35
    bands = rng.normal(size=(height, 3)).astype(np.float32)
    bands = cv2.GaussianBlur(bands, (1, 481), sigmaX=0, sigmaY=4 * DRAW_PX_PER_MM)
    bands = bands[:, None] / np.abs(bands).max()
    patches = smooth_noise(rng, (height, width), 6, 20)
    grain = rng.normal(0, 12, size=(height, width, 1))
    specks = smooth_noise(rng, (height, width), 0.5, glitter)
    glare = 60 * bands + patches + grain + specks
    return np.clip(card + foil * glare, 0, 255).astype(np.uint8)


def rounded_mask(height, width, radius):
    mask = np.zeros((height, width), np.float32)
    cv2.rectangle(mask, (radius, 0), (width - 1 - radius, height - 1), 1, -1)
    cv2.rectangle(mask, (0, radius), (width - 1, height - 1 - radius), 1, -1)
    for cx in (radius, width - 1 - radius):
        for cy in (radius, height - 1 - radius):
            cv2.circle(mask, (cx, cy), radius, 1, -1)
    return mask


DARK_TABLE = (22, 24, 30)
WHITE_TABLE = (225, 225, 222)


def photograph(
    card,
    angle=0,
    tilt=0.0,
    blur=1.2,
    noise=4.0,
    seed=0,
    table_colour=DARK_TABLE,
    light=1,
):
    """Place the card on a plain table, turned and in perspective, as a JPEG."""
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

    table = np.full((canvas_h, canvas_w, 3), table_colour, np.float32)
    photo = table * (1 - alpha) + placed * alpha
    photo = cv2.GaussianBlur(photo, (0, 0), blur)
    photo += rng.normal(0, noise, size=photo.shape)
    photo *= light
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


# Backs and foil fronts failed on real photos. The white table keeps the outline
# easy to find, so these test the borders alone.
WEAK_EDGE_BORDERS = [(3.5, 2.7, 3.3, 3.8), (2.2, 3.1, 2.6, 2.4)]


def measure_on_white(card, seed):
    return measure(
        photograph(card, angle=4, tilt=0.02, seed=seed, table_colour=WHITE_TABLE)
    )


def assert_ratios(centering, borders_mm):
    left, right, top, bottom = borders_mm
    assert centering.left_right == pytest.approx(share(left, right), abs=1)
    assert centering.top_bottom == pytest.approx(share(top, bottom), abs=1)


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("borders_mm", WEAK_EDGE_BORDERS)
def test_measures_a_back_with_a_weak_border_edge(seed, borders_mm):
    centering = measure_on_white(draw_weak_back(borders_mm, seed=seed), seed)

    assert_ratios(centering, borders_mm)


def test_foil_front_is_measured_right_and_rarely_refused():
    refused = 0
    for borders_mm in WEAK_EDGE_BORDERS:
        for seed in range(4):
            try:
                centering = measure_on_white(draw_foil_front(borders_mm, seed), seed)
            except CannotMeasure:
                refused += 1
                continue
            assert_ratios(centering, borders_mm)
    assert refused <= 2, "of 8"


def draw_yellow_front(borders_mm, seed=0):
    return draw_card(YELLOW, FRAME_GREEN, borders_mm, seed=seed)


# Left and right total 6 mm on the fronts and 7 mm on the back, as on real cards.
FAR_OFF_CENTER = [
    pytest.param(draw_yellow_front, (1.2, 4.8, 3.1, 2.9), id="yellow-80"),
    pytest.param(draw_yellow_front, (5.4, 0.6, 3.1, 2.9), id="yellow-90"),
    pytest.param(draw_foil_front, (1.2, 4.8, 2.8, 2.6), id="foil-80"),
    pytest.param(draw_foil_front, (5.4, 0.6, 2.8, 2.6), id="foil-90"),
    pytest.param(draw_weak_back, (1.4, 5.6, 3.6, 3.4), id="back-80"),
    pytest.param(draw_weak_back, (6.3, 0.7, 3.6, 3.4), id="back-90"),
    pytest.param(draw_weak_back, (3.6, 3.4, 0.7, 6.3), id="back-90-top"),
]


@pytest.mark.parametrize("draw, borders_mm", FAR_OFF_CENTER)
def test_measures_cards_far_off_center(draw, borders_mm):
    centering = measure_on_white(draw(borders_mm, seed=0), seed=0)

    assert_ratios(centering, borders_mm)


@pytest.mark.parametrize(
    "draw, reason",
    [
        (draw_yellow_front, "far off center: the right border"),
        # The left side's only line is the picture's edge, so it isn't missing.
        (draw_foil_front, "no two lines fit together"),
    ],
)
def test_refuses_a_card_with_no_visible_border_on_one_side(draw, reason):
    card = draw((0.1, 5.4, 2.8, 2.6), seed=0)

    with pytest.raises(CannotMeasure, match=reason):
        measure_on_white(card, seed=0)


def choose(left, right):
    """Choose from (depth in mm, strength) steps on two opposite sides."""
    steps = {"left": [Step(*s) for s in left], "right": [Step(*s) for s in right]}
    return _choose_pair("left", "right", steps)


def test_the_cards_own_edge_isnt_taken_for_a_thin_border():
    # 0.5 and 4.2 add up to enough, but 4.2 isn't wide enough to explain 0.5.
    with pytest.raises(CannotMeasure, match="Couldn't find the left border"):
        choose([(0.5, 20)], [(4.2, 20)])


def test_a_thin_border_is_believed_beside_a_wide_one():
    assert choose([(0.6, 20)], [(5.4, 20)]) == (0.6, 5.4)


def test_a_line_nearer_the_edge_than_any_border_is_dropped():
    flat = np.full((FLAT_HEIGHT, FLAT_WIDTH, 3), SILVER, np.uint8)
    flat[:, 5:] = YELLOW  # 0.4 mm from the left edge
    flat[:, -62:] = FRAME_RED  # 5.2 mm from the right edge

    with pytest.raises(CannotMeasure, match="far off center: the right border"):
        find_borders(flat)


def test_a_much_fainter_pair_further_in_is_ignored():
    assert choose([(2.2, 21)], [(2.8, 23), (4.6, 10)]) == (2.2, 2.8)


@pytest.mark.parametrize(
    "right",
    [
        pytest.param([(2.8, 23), (4.6, 18)], id="nearly-as-strong"),
        pytest.param([(2.8, 6), (4.6, 23)], id="faint-but-outside"),
    ],
)
def test_refuses_when_another_pair_could_be_the_borders(right):
    with pytest.raises(CannotMeasure, match="more than one pair fits"):
        choose([(2.2, 23)], right)


@pytest.mark.parametrize("glitter", [50, 100, 150, 200, 250])
def test_glittering_foil_is_measured_right_or_refused(glitter):
    # Glitter can drown the border's edge but not the picture's edge inside it,
    # which must not be taken for the border.
    for seed in range(6):
        card = draw_foil_front((2.6, 2.5, 2.7, 2.5), seed=seed, glitter=glitter)
        size = (FLAT_WIDTH, FLAT_HEIGHT)
        flat = cv2.resize(card, size, interpolation=cv2.INTER_AREA)
        try:
            centering = find_borders(flat)
        except CannotMeasure:
            continue
        assert_ratios(centering, (2.6, 2.5, 2.7, 2.5))


def on_paper(card):
    """The card lying straight on paper, 100 px from the left and top."""
    small = cv2.resize(card, (756, 1056), interpolation=cv2.INTER_AREA)
    mask = rounded_mask(1056, 756, 36)[..., None]
    photo = np.full((1300, 1200, 3), WHITE_TABLE, np.float32)
    photo[100:1156, 100:856] += (small - photo[100:1156, 100:856]) * mask
    return photo


def finish(photo, light=1):
    noise = np.random.default_rng(0).normal(0, 2, photo.shape)
    photo = (cv2.GaussianBlur(photo, (0, 0), 1) + noise) * light
    return jpeg(np.clip(photo, 0, 255).astype(np.uint8))


UNEVEN = (2.4, 3.2, 2.8, 3.4)


def test_writing_that_touches_the_card_doesnt_hide_it():
    photo = on_paper(draw_card(YELLOW, FRAME_GREEN, UNEVEN)).astype(np.uint8)
    cv2.putText(photo, "62", (845, 600), cv2.FONT_HERSHEY_SIMPLEX, 4, (60,) * 3, 5)

    assert_ratios(measure(finish(photo)), UNEVEN)


def test_a_gap_in_the_cards_edge_doesnt_hide_it():
    photo = on_paper(draw_card(YELLOW, FRAME_RED, UNEVEN))
    # Part of the top border is the colour of the paper.
    photo[100:130, 350:550] = WHITE_TABLE

    assert_ratios(measure(finish(photo)), UNEVEN)


# Half the drawn light is about what the real photos have: paper near 110.
@pytest.mark.parametrize("light", [0.2, 0.3, 0.5, 0.75, 1])
@pytest.mark.parametrize("border", [YELLOW, BACK_BLUE])
def test_measures_the_same_card_in_dark_and_bright_light(border, light):
    card = draw_card(border, FRAME_RED, UNEVEN)
    photo = photograph(card, angle=4, table_colour=WHITE_TABLE, light=light)

    assert_ratios(measure(photo), UNEVEN)


@pytest.mark.parametrize("light", [0.2, 1])
def test_a_sleeve_is_refused_in_dark_and_bright_light(light):
    with pytest.raises(CannotMeasure, match="sleeve, take it out"):
        measure(in_sleeve((1.5, 1.5, 1.5, 1.5), light=light))


@pytest.mark.parametrize("level", [40, 90, 200])
def test_the_paper_ends_at_the_same_brightness_beside_a_dark_table(level):
    photo = np.full((1600, 1200, 3), level, np.uint8)
    photo[:, :150] = 8  # the table, along the left edge

    evened = even_light(photo)

    assert evened[800, 600] == pytest.approx(125, abs=1)


def test_brightening_a_dark_table_doesnt_wash_out_the_card():
    photo = np.full((1600, 1200, 3), 25, np.uint8)
    photo[400:1200, 300:900] = 200

    evened = even_light(photo)

    # The card reaches full brightness and no more, so the table stays dark.
    assert evened[800, 600] == pytest.approx(255, abs=1)
    assert evened[800, 100] == pytest.approx(32, abs=1)


def test_refuses_a_photo_thats_too_bright():
    photo = on_paper(draw_card(YELLOW, FRAME_RED, UNEVEN))

    with pytest.raises(CannotMeasure, match="too bright"):
        measure(finish(photo, light=1.3))


def test_refuses_when_only_one_colour_is_washed_out():
    photo = np.full((1600, 1200, 3), 120, np.uint8)
    photo[:100] = (255, 180, 120)

    with pytest.raises(CannotMeasure, match="too bright"):
        even_light(photo)


def in_sleeve(margins_mm, seen=("left", "right", "top", "bottom"), light=1):
    """A card in a clear sleeve, with the sleeve's edge showing on some sides."""
    photo = on_paper(draw_card(YELLOW, FRAME_GREEN, UNEVEN))
    left, right, top, bottom = (round(12 * mm) for mm in margins_mm)
    x1, x2, y1, y2 = 100 - left, 856 + right, 100 - top, 1156 + bottom
    ends = {
        "left": ((x1, y1), (x1, y2)),
        "right": ((x2, y1), (x2, y2)),
        "top": ((x1, y1), (x2, y1)),
        "bottom": ((x1, y2), (x2, y2)),
    }
    for side in seen:
        cv2.line(photo, *ends[side], (120, 120, 118), 3)
    return finish(photo, light)


def test_the_card_in_the_sleeve_tests_is_measured_without_one():
    assert_ratios(measure(in_sleeve((0, 0, 0, 0), seen=())), UNEVEN)


@pytest.mark.parametrize(
    "photo",
    [
        pytest.param(in_sleeve((1.5, 1.5, 1.5, 1.5)), id="even"),
        pytest.param(in_sleeve((2.4, 0.6, 0.6, 2.4)), id="pushed-into-a-corner"),
        pytest.param(in_sleeve((0.7, 0.7, 0.7, 0.7)), id="tight"),
        pytest.param(in_sleeve((1.5, 1.5, 1.5, 1.5), ["right"]), id="one-edge-seen"),
    ],
)
def test_a_sleeves_edge_is_never_taken_for_the_cards(photo):
    with pytest.raises(CannotMeasure, match="No card found.*sleeve, take it out"):
        measure(photo)


# Brightness, as a share of the paper's, going in under the card's edge.
THIN_SHADOW = (0.6, 0.3, 0.05, 0.02)


def cast_shadow(photo, width_mm=1.7, line=None):
    """The card's shadow on the paper to its left, as in the real photos.

    A soft one with a straight outer edge, then a thin deep one at the card.
    line is the brightness of a thin line along the outer edge, as a sleeve has.
    """
    start = 100 - round(12 * width_mm)
    photo[60:1196, start:100] *= 0.88
    if line:
        photo[60:1196, start : start + 3] = line
    for i, level in enumerate(THIN_SHADOW, 100 - len(THIN_SHADOW)):
        photo[100:1156, i] = WHITE_TABLE[0] * level
    return photo


@pytest.mark.parametrize("light", [0.3, 0.5, 1])
@pytest.mark.parametrize("width_mm", [1.3, 1.7, 2.3])
@pytest.mark.parametrize("draw", [draw_weak_back, draw_yellow_front])
def test_a_shadow_isnt_a_sleeve_or_part_of_the_border(draw, width_mm, light):
    photo = finish(cast_shadow(on_paper(draw(UNEVEN)), width_mm), light)

    centering = measure(photo, "back" if draw is draw_weak_back else "front")

    # Measured from the outside of the thin shadow it would be over 3 points off.
    left, right, *_ = UNEVEN
    assert centering.left_right == pytest.approx(share(left, right), abs=2)


@pytest.mark.parametrize("light", [0.3, 0.5, 1])
def test_a_sleeve_with_shade_inside_it_isnt_a_shadow(light):
    photo = cast_shadow(on_paper(draw_weak_back(UNEVEN)), line=165)

    with pytest.raises(CannotMeasure, match="sleeve, take it out"):
        measure(finish(photo, light), "back")


# Across a line, from the paper to the card, in 1/12 mm steps.
@pytest.mark.parametrize(
    "after, shadow",
    [
        pytest.param([88] * 20, True, id="shadow"),
        pytest.param([80] * 2 + [88] * 18, False, id="dark-line-then-lighter"),
        pytest.param([80] * 2 + [100] * 18, False, id="dark-line-on-paper"),
        pytest.param([70] * 20, False, id="too-dark"),
        pytest.param([97] * 20, False, id="too-faint"),
        pytest.param(np.linspace(92, 82, 20), False, id="keeps-getting-darker"),
    ],
)
def test_a_shadow_gets_darker_once_and_stays_that_way(after, shadow):
    assert _is_shadow(np.array([100] * 12 + list(after), float), 12) == shadow


@pytest.mark.parametrize("light", [0.3, 0.5, 1])
def test_a_pale_border_isnt_taken_for_a_shadow_around_the_frame(light):
    # About as much darker than the paper as a shadow, and just as grey.
    photo = finish(on_paper(draw_card(SILVER, FRAME_RED, UNEVEN)), light)

    try:
        centering = measure(photo)
    except CannotMeasure:
        return
    assert_ratios(centering, UNEVEN)


@pytest.mark.parametrize(
    "values, dip",
    [
        pytest.param([87, 85, 78, 63, 53, 66, 76, 61, 45], 4, id="then-a-glint"),
        pytest.param([87, 80, 65, 64, 65, 60, 52, 48], 2, id="then-darker-foil"),
        pytest.param([90, 81, 39, 21, 20, 17, 9, 3, 3, 4], 7, id="half-lit-on-a-back"),
        pytest.param([93, 96, 106, 84, 70, 72], 0, id="bright-edge-so-no-shadow"),
        pytest.param([87, 86, 85, 85, 85, 85], 0, id="no-dip"),
    ],
)
def test_the_card_starts_at_the_first_dark_point(values, dip):
    assert _first_dip(np.array(values)) == dip


def back_under_glare(borders_mm, seed):
    """A flat back whose right side is lost in glare, all but a weak edge."""
    card = draw_weak_back(borders_mm, seed)
    height, width = card.shape[:2]
    # The glare fades in from 25 to 10 mm from the right edge.
    across = (np.arange(width) / DRAW_PX_PER_MM - (63 - 25)) / 15
    glare = np.clip(across, 0, 1)[None, :, None]
    speckle = smooth_noise(np.random.default_rng(seed), (height, width), 0.5, 150)
    card = card * (1 - 0.6 * glare) + (110 + speckle) * glare
    card = np.clip(card, 0, 255).astype(np.uint8)
    return cv2.resize(card, (FLAT_WIDTH, FLAT_HEIGHT), interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("seed", range(4))
def test_a_border_hidden_by_glare_is_found_from_the_opposite_one(seed):
    borders = (3.5, 2.8, 3.3, 3.7)
    flat = back_under_glare(borders, seed)

    assert_ratios(find_borders(flat, "back"), borders)
    # Fronts differ from each other, so nothing says how deep to look.
    with pytest.raises(CannotMeasure, match="Couldn't find the right border"):
        find_borders(flat, "front")


@pytest.mark.parametrize("right", [1.9, 3.7])
def test_a_weak_line_where_no_back_has_its_border_isnt_used(right):
    # With 3.5 mm on the left these add up to 5.4 and 7.2 mm, not about 6.3.
    flat = back_under_glare((3.5, right, 3.3, 3.7), seed=0)

    with pytest.raises(CannotMeasure, match="Couldn't find the right border"):
        find_borders(flat, "back")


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
    with pytest.raises(CannotMeasure, match="Couldn't .* border"):
        measure(photograph(draw_full_art(), angle=-7))


def test_check_centering_annotates_the_photo():
    photo = photograph(draw_card(YELLOW, FRAME_GREEN, (2.0, 4.0, 3.0, 3.0)), angle=5)

    text, picture = annotate(photo)

    assert text.startswith("L/R 66.")
    assert picture.shape[1] == 1200


def test_check_centering_reports_a_refusal():
    text, _ = annotate(jpeg(np.full((800, 600, 3), 25, np.uint8)))

    assert text.startswith("No card found")


def test_check_centering_falls_back_to_a_hand_outline_and_says_so(monkeypatch):
    def not_found(image):
        raise CannotMeasure("No card found")

    monkeypatch.setattr("cards.centering.find_card", not_found)
    borders = (3.5, 2.7, 3.3, 3.8)
    card = draw_weak_back(borders)
    card = cv2.resize(card, (756, 1056), interpolation=cv2.INTER_AREA)
    image = np.full((1600, 1200, 3), (18, 30, 60), np.uint8)
    image[200:1256, 200:956] = card
    outline = [[199.5, 199.5], [955.5, 199.5], [955.5, 1255.5], [199.5, 1255.5]]
    photo = jpeg(image)

    assert annotate(photo)[0].startswith("No card found")
    assert annotate(photo, outline)[0].startswith("HAND OUTLINE  L/R 56.")
