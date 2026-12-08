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

# Finding the borders.
BORDER_SAMPLE_MM = (0.4, 0.8)  # depth at which the border colour is sampled
ENTER_BORDER_MM = 1.0  # the border must start within this depth of the edge
MAX_BORDER_MM = 10.0  # inner edges deeper than this are not looked for
BORDER_CONTRAST = 20.0  # colour difference (CIE delta E) that ends the border
REFINE_MM = 0.4  # window around the threshold crossing for the sub-pixel edge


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
    """Depth in mm at which the border gives way to the artwork."""
    rows = len(strip)
    # The middle of the side only: corners are rounded and often worn.
    strip = strip[int(rows * 0.2) : int(rows * 0.8), : round(MAX_BORDER_MM * PX_PER_MM)]
    sample = strip[:, _px(BORDER_SAMPLE_MM[0]) : _px(BORDER_SAMPLE_MM[1])]
    border_colour = np.median(sample.reshape(-1, 3), axis=0)
    difference = np.linalg.norm(strip - border_colour, axis=2)
    # The median over all rows ignores the rows where the artwork happens to
    # match the border colour. The edge is straight, so the rest agree on it.
    profile = np.median(difference, axis=0)

    not_found = CannotMeasure(f"Couldn't find the {name} border.")
    inside = np.flatnonzero(profile < BORDER_CONTRAST)
    if not len(inside) or inside[0] > _px(ENTER_BORDER_MM):
        raise not_found
    beyond = np.flatnonzero(profile[inside[0] :] >= BORDER_CONTRAST)
    if not len(beyond):
        raise not_found
    crossing = inside[0] + beyond[0]

    # The threshold crossing moves with blur and contrast. The steepest point
    # of the profile doesn't, so find that near the crossing, between pixels.
    steps = np.diff(profile)  # steps[k] is the change from column k to k + 1
    window = _px(REFINE_MM)
    low = max(crossing - window, 1)
    high = min(crossing + window, len(steps) - 1)
    k = low + int(np.argmax(steps[low:high]))
    before, peak, after = steps[k - 1], steps[k], steps[k + 1]
    curve = before - 2 * peak + after
    shift = 0.5 * (before - after) / curve if curve < 0 else 0.0
    # Column k's centre is k + 0.5 px from the edge, so the step between
    # columns k and k + 1 sits at k + 1.
    return (k + 1 + shift) / PX_PER_MM


def _px(mm):
    return round(mm * PX_PER_MM)
