"""Measure a card's centering from one photo.

measure() takes the bytes of a photo and returns the four border widths, or
raises CannotMeasure with a reason a person can read. The steps it chains are
public so the check_centering command can draw what each one found. Nothing
here touches Django or the disk.
"""

import io
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

# Photos are resized to this width before anything else, so every size below
# means the same thing whatever phone took the picture.
WORK_WIDTH = 1200

# A real card is 63 by 88 mm. The flattened card has this many pixels per mm.
CARD_WIDTH_MM = 63
CARD_HEIGHT_MM = 88
PX_PER_MM = 12
FLAT_WIDTH = CARD_WIDTH_MM * PX_PER_MM
FLAT_HEIGHT = CARD_HEIGHT_MM * PX_PER_MM
# OpenCV puts pixel centres on whole numbers, so the card's outer edge sits
# half a pixel outside the first and last rows and columns.
FLAT_CORNERS = np.float32(
    [
        [-0.5, -0.5],
        [FLAT_WIDTH - 0.5, -0.5],
        [FLAT_WIDTH - 0.5, FLAT_HEIGHT - 0.5],
        [-0.5, FLAT_HEIGHT - 0.5],
    ]
)

# Finding the card.
MIN_CARD_AREA = 0.05  # share of the photo the card must cover
SIDE_MIDDLE = (0.15, 0.85)  # part of each side used for its line; skips round corners
PROPORTION_TOLERANCE = 0.15  # how far width/height may be from 63/88

# Finding the borders. Left and right (or top and bottom) add up to about 5 to
# 7 mm on real cards, so this range covers a border from dead centre out to
# 70/30 on the narrowest and 85/15 on the widest. It is the same for every
# photo; never adjust it to suit one.
BORDER_RANGE_MM = (1.5, 6.0)
CARD_EDGE_MM = 0.8  # the card's own edge can still show up to this depth
SEGMENTS = 20  # pieces each side is cut into, which must agree on the depth
STEP_WINDOW_MM = 0.33  # how much is averaged on each side of a colour step
DEPTH_TOLERANCE_MM = 0.17  # how far the pieces' steps may wander from each other
AGREEMENT = 75  # percent of the pieces that must show the step
MIN_STEP = 3.0  # colour difference (CIE delta E); about the least an eye notices
STAND_OUT = 4.0  # times stronger than the side's typical step
# ... and this many times stronger than anything in the border outside it. Real
# edges scored 10 or more; false ones on synthetic glittering foil 6.3 or less.
QUIET_BORDER = 8.0


class CannotMeasure(Exception):
    """The photo can't be measured. str() of it is the reason, for the user."""


@dataclass(frozen=True)
class Centering:
    """Border widths in millimetres, on the card held upright."""

    left: float
    right: float
    top: float
    bottom: float

    @property
    def left_right(self):
        """The wider of left and right as a share of both: 55 means 55/45."""
        return _larger_share(self.left, self.right)

    @property
    def top_bottom(self):
        return _larger_share(self.top, self.bottom)


def _larger_share(a, b):
    return 100 * max(a, b) / (a + b)


def measure(photo_bytes):
    image = load_photo(photo_bytes)
    corners = find_card(image)
    return find_borders(flatten(image, corners))


def load_photo(photo_bytes):
    """Decode the photo in memory, stand it the way the phone held it, resize.

    Returns an RGB array WORK_WIDTH pixels wide.
    """
    try:
        with Image.open(io.BytesIO(photo_bytes)) as photo:
            # Phones store the picture sideways and record the turn in EXIF.
            photo = ImageOps.exif_transpose(photo).convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
        raise CannotMeasure("That file isn't a photo that can be read.")
    height = round(photo.height * WORK_WIDTH / photo.width)
    photo = photo.resize((WORK_WIDTH, height), Image.Resampling.LANCZOS)
    return np.asarray(photo)


def find_card(image):
    """Find the card's four corners in the photo.

    Returns a 4x2 float array: top left, top right, bottom right, bottom left,
    chosen so the card stands taller than wide.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(gray, 30, 90)
    # Close small gaps so the card's outline is one unbroken loop.
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)

    min_area = MIN_CARD_AREA * image.shape[0] * image.shape[1]
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        if cv2.contourArea(contour) < min_area:
            break
        perimeter = cv2.arcLength(contour, closed=True)
        rough = cv2.approxPolyDP(contour, 0.02 * perimeter, closed=True)
        if len(rough) == 4 and cv2.isContourConvex(rough):
            corners = _order_corners(_straight_corners(contour, rough.reshape(4, 2)))
            _check_proportions(corners)
            return corners
    raise CannotMeasure("No card found: there's no clear four-sided shape.")


def _straight_corners(contour, rough):
    """Fit a line to the middle of each side and cross neighbouring lines.

    The rough corners lie on the rounded corners, inside the card's true
    corners. Where the straight sides meet is where a square card would end.
    """
    points = contour.reshape(-1, 2).astype(np.float64)
    lines = []
    for i in range(4):
        start, end = rough[i].astype(np.float64), rough[(i + 1) % 4].astype(np.float64)
        length = np.linalg.norm(end - start)
        direction = (end - start) / length
        offset = points - start
        along = offset @ direction / length
        across = np.abs(offset[:, 0] * direction[1] - offset[:, 1] * direction[0])
        in_middle = (along > SIDE_MIDDLE[0]) & (along < SIDE_MIDDLE[1])
        on_side = in_middle & (across < 0.05 * length)
        if on_side.sum() < 10:
            raise CannotMeasure("No card found: one side of the shape isn't straight.")
        vx, vy, x0, y0 = cv2.fitLine(
            points[on_side].astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01
        ).ravel()
        lines.append((np.array([x0, y0]), np.array([vx, vy])))

    corners = []
    for i in range(4):
        (p, d), (q, e) = lines[i - 1], lines[i]
        # Solve p + t*d = q + s*e for t.
        t, _ = np.linalg.solve(np.column_stack([d, -e]), q - p)
        corners.append(p + t * d)
    return np.array(corners)


def _order_corners(corners):
    """Start at the top left and go clockwise, with a short side on top."""
    x, y = corners[:, 0], corners[:, 1]
    # Shoelace area: positive means clockwise on screen, where y points down.
    if np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y) < 0:
        corners = corners[::-1]
    sides = np.linalg.norm(np.roll(corners, -1, axis=0) - corners, axis=1)
    start = 0 if sides[0] + sides[2] < sides[1] + sides[3] else 1
    # Of the two short sides, the one higher in the photo is the top.
    top_y = corners[[start, (start + 1) % 4], 1].mean()
    bottom_y = corners[[(start + 2) % 4, (start + 3) % 4], 1].mean()
    if top_y > bottom_y:
        start += 2
    return np.roll(corners, -start, axis=0)


def _check_proportions(corners):
    sides = np.linalg.norm(np.roll(corners, -1, axis=0) - corners, axis=1)
    width = (sides[0] + sides[2]) / 2
    height = (sides[1] + sides[3]) / 2
    expected = CARD_WIDTH_MM / CARD_HEIGHT_MM
    if abs(width / height / expected - 1) > PROPORTION_TOLERANCE:
        raise CannotMeasure(
            "The shape found isn't the shape of a card. "
            "Take the photo from straight above."
        )


def flatten(image, corners):
    """Warp the card into a flat, upright 63 by 88 mm rectangle."""
    matrix = cv2.getPerspectiveTransform(corners.astype(np.float32), FLAT_CORNERS)
    return cv2.warpPerspective(
        image, matrix, (FLAT_WIDTH, FLAT_HEIGHT), flags=cv2.INTER_LINEAR
    )


def find_borders(flat):
    """Measure the four borders of a flattened card. Returns a Centering."""
    lab = cv2.cvtColor(flat.astype(np.float32) / 255, cv2.COLOR_RGB2Lab)
    # Turn each side to the left, so every side is read left to right:
    # rows run along the side, columns go from the edge into the card.
    sides = {
        "left": lab,
        "right": lab[:, ::-1],
        "top": lab.transpose(1, 0, 2),
        "bottom": lab.transpose(1, 0, 2)[:, ::-1],
    }
    widths = {name: _border_width(name, strip) for name, strip in sides.items()}
    return Centering(**widths)


def _border_width(name, strip):
    """Depth in mm of the outermost colour step that runs along the whole side.

    The border's inner edge is a straight line, so every piece of the side
    changes colour at nearly the same depth. Glare, print and artwork don't.
    Comparing colours only across the step means it doesn't matter if the
    border's colour drifts along the side, as foil does.
    """
    rows = len(strip)
    window = _px(STEP_WINDOW_MM)
    tolerance = _px(DEPTH_TOLERANCE_MM)
    nearest, deepest = (_px(mm) for mm in BORDER_RANGE_MM)
    # The middle of the side only: corners are rounded and often worn.
    strip = strip[int(rows * 0.2) : int(rows * 0.8), : deepest + 2 * window]
    pieces = np.stack([p.mean(axis=0) for p in np.array_split(strip, SEGMENTS)])

    # steps[piece, d]: colour change at d pixels from the edge, between the
    # average of the columns just before d and of those just after.
    steps = np.zeros(pieces.shape[:2], np.float32)
    for d in range(window, pieces.shape[1] - window + 1):
        before = pieces[:, d - window : d].mean(axis=1)
        after = pieces[:, d : d + window].mean(axis=1)
        steps[:, d] = np.linalg.norm(after - before, axis=1)

    # The step that most pieces reach at each depth, give or take the tolerance.
    nearby = cv2.dilate(steps, np.ones((1, 2 * tolerance + 1), np.uint8))
    shared = np.percentile(nearby, 100 - AGREEMENT, axis=0)
    typical = np.median(shared[nearest : deepest + 1])
    limit = max(MIN_STEP, STAND_OUT * typical)
    not_found = CannotMeasure(f"Couldn't find the {name} border.")
    found = np.flatnonzero(shared[nearest : deepest + 1] >= limit)
    if not len(found):
        raise not_found

    # A step starts to show a little before its centre, so look just past the
    # outermost depth found for the centre itself.
    start = nearest + found[0]
    reach = slice(start, start + 2 * window + tolerance)
    centre = start + int(np.argmax(np.median(steps[:, reach], axis=0)))

    # If the foil outside this step is nearly as uneven, this may be glare, or
    # the picture's edge with the real border edge lost in the glare before it.
    outside = shared[_px(CARD_EDGE_MM) : centre - 2 * window]
    if len(outside) and shared[centre] < QUIET_BORDER * outside.max():
        raise not_found
    return np.median([_peak(piece, centre, tolerance) for piece in steps]) / PX_PER_MM


def _peak(values, centre, reach):
    """Position of the highest value within reach of centre, between pixels."""
    k = centre - reach + int(np.argmax(values[centre - reach : centre + reach + 1]))
    before, peak, after = values[k - 1 : k + 2]
    curve = before - 2 * peak + after
    return k + (0.5 * (before - after) / curve if curve < 0 else 0.0)


def _px(mm):
    return round(mm * PX_PER_MM)
