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

# Evening out the light, so the limits below mean the same in every photo.
PAPER_LEVEL = 125  # brightness the paper is set to, out of 255
PAPER_EDGE = 1 / 40  # strip along each edge of the photo taken as paper
WASHED_OUT = 254  # a colour channel this high has lost its detail
MAX_WASHED_OUT = 3.0  # percent of the photo that may be washed out

# A real card is 63 by 88 mm. The flattened card has this many pixels per mm.
CARD_WIDTH_MM = 63
CARD_HEIGHT_MM = 88
PX_PER_MM = 12
FLAT_WIDTH = CARD_WIDTH_MM * PX_PER_MM
FLAT_HEIGHT = CARD_HEIGHT_MM * PX_PER_MM
EDGES = ("left", "right", "top", "bottom")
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
EDGE_LIMITS = (30, 90)  # Canny's thresholds for the card's outline
GAP_PX = 15  # breaks in the outline up to this long are closed
MARK_PX = 81  # anything thinner than this, such as writing, is cleared
SIDE_REACH = 0.05  # how far from the rough side to look, as a share of card width
MAX_SLANT = 0.05  # how far a side may lean from the rough one, per length
COVERAGE = 0.5  # share of the side's middle that must have an edge on the line
LINE_WIDTH_PX = 1.5  # edges this close to the line belong to it

# Spotting a clear sleeve. Its edge is as straight as the card's, but shows paper
# on both sides of it, and leaves faint lines outside the card.
FAINT_LIMITS = (10, 30)  # Canny's thresholds for those lines
OUTSIDE_MM = (0.8, 7.0)  # where to look for them; nearer is the card's shadow
JUST_INSIDE_MM = (0.33, 0.58, 0.83)  # where to look for paper inside the edge
SAME_AS_PAPER = 7.0  # colour difference (CIE delta E) across the edge

# Telling the card's shadow from a sleeve. A shadow's outer edge is a straight
# line too, but the paper gets darker there once and stays that way up to the
# card. Past a sleeve's edge it gets lighter again. A pale border can look the
# same when the outline is on the frame inside it, but it has a colour of its own
# and runs along opposite sides. All in percent of the paper outside the line.
SHADOW_DROP = (7, 16)
SHADOW_SPREAD = 4  # how much the shadow's own brightness may vary
LINE_REACH_MM = 0.5  # how far from its middle a line blurs into what's beside it

# Moving a side off the thin shadow under the card's edge.
FAR_PAPER_MM = (3.0, 6.0)  # paper out of reach of most of the shadow
NEAR_PAPER_MM = (0.2, 0.5)  # paper right next to the side
SHADED = 7  # percent darker than the far paper, for a side to be in shadow
SHADOW_REACH_MM = 1.0  # how far in to look for the thin shadow's darkest point
# The thin shadow ends where it gets lighter again, or, if the foil after it is
# dark too, where it stops getting darker. DIP_END and DIP_DEPTH are in percent of
# the paper's brightness.
DIP_END = 3  # a rise this big ends it, and a smaller drop than this may
DIP_DEPTH = 15  # how much darker it must get first
HALF_AS_BRIGHT = 0.5  # unless something this much darker comes after

# Finding the borders. Left and right (or top and bottom) add up to about 5 to
# 7 mm on real cards, so this range covers a border from dead centre out to
# 90/10. It is the same for every photo; never adjust it to suit one.
BORDER_RANGE_MM = (0.5, 6.5)
SEGMENTS = 20  # pieces each side is cut into, which must agree on the depth
STEP_WINDOW_MM = 0.25  # how much is averaged on each side of a colour step
DEPTH_TOLERANCE_MM = 0.17  # how far the pieces' steps may wander from each other
AGREEMENT = 75  # percent of the pieces that must show the step
MIN_STEP = 3.0  # colour difference (CIE delta E); about the least an eye notices
STAND_OUT = 6.0  # times stronger than the side's typical colour variation

# Choosing between steps. A side can show several: the card's own edge, small
# print and the picture's frame as well as the border. Two opposite borders add
# up to 5.0 to 7.2 mm on real cards, so a pair outside this range has a wrong
# step in it.
PAIR_RANGE_MM = (4.5, 7.5)
# The card's own edge shows as a step this near the edge. It is only believed to
# be a thin border if the one opposite is wide enough to explain it.
THIN_BORDER_MM = 1.0
WIDE_BORDER_MM = 4.5  # at least 60/40 even on the widest pair
RIVAL = 0.6  # another pair at least this share as strong makes it a guess
SAME_RATIO = 2.0  # points; pairs nearer than this give the same answer

# Every English card has the same back, so its opposite borders always add up to
# about the same. On 22 backs measured by hand, left and right came to 6.15 to
# 6.47 mm and top and bottom to 6.82 to 7.15. When glare hides one border, that
# says where to look for a weaker step than the limits above allow.
BACK_TOTAL_MM = {"left": 6.3, "top": 7.0}  # by the first side of the pair
BACK_TOLERANCE_MM = 0.4
WEAK_STAND_OUT = 2.5  # in place of STAND_OUT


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

    @property
    def left_to_right(self):
        """Left's and right's shares in that order, such as "45.0 / 55.0"."""
        return _shares(self.left, self.right)

    @property
    def top_to_bottom(self):
        return _shares(self.top, self.bottom)


@dataclass(frozen=True)
class Step:
    """A colour change that runs along a whole side: maybe the border's edge."""

    depth: float  # mm from the card's edge
    strength: float  # colour difference (CIE delta E)


def _larger_share(a, b):
    return 100 * max(a, b) / (a + b)


def _shares(a, b):
    first = round(100 * a / (a + b), 1)
    return f"{first:.1f} / {100 - first:.1f}"


def measure(photo_bytes, side="front"):
    """side is "front" or "back": which side of the card the photo shows."""
    image = even_light(load_photo(photo_bytes))
    corners = find_card(image)
    return find_borders(flatten(image, corners), side)


def load_photo(photo_bytes):
    """Decode the photo in memory, stand it the way the phone held it, resize.

    Returns an RGB array WORK_WIDTH pixels wide.
    """
    try:
        with Image.open(io.BytesIO(photo_bytes)) as photo:
            # Phones store the picture sideways and record the turn in EXIF.
            # Turned in place, and converted only if needed: each extra copy of
            # a 48 megapixel photo costs about 150 MB.
            ImageOps.exif_transpose(photo, in_place=True)
            if photo.mode != "RGB":
                photo = photo.convert("RGB")
            height = round(photo.height * WORK_WIDTH / photo.width)
            small = photo.resize((WORK_WIDTH, height), Image.Resampling.LANCZOS)
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        SyntaxError,  # Pillow raises these two for some damaged files
        ValueError,
    ):
        raise CannotMeasure("That file isn't a photo that can be read.")
    return np.asarray(small)


def even_light(image):
    """Scale the photo so the paper has the same brightness every time.

    Refuses a photo that's too bright, because what's washed out can't be
    brought back. One colour channel is enough: on foil and off-white paper it
    goes well before the others do, and shifts the edges the check looks for.
    """
    brightest = image.max(axis=2)
    if 100 * np.mean(brightest >= WASHED_OUT) > MAX_WASHED_OUT:
        raise CannotMeasure(
            "This photo is too bright: parts of it are washed out. "
            "Take it again with less light or a lower exposure."
        )
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    edge = round(PAPER_EDGE * min(gray.shape))
    strips = gray[:edge], gray[-edge:], gray[:, :edge], gray[:, -edge:]
    # The middle of the four, so a dark table along one side doesn't count.
    paper = np.median([np.median(strip) for strip in strips])
    # On a dark table that isn't paper at all, brighten only as far as the
    # card's own colours allow.
    most = 255 / max(1, np.percentile(brightest, 100 - MAX_WASHED_OUT))
    scale = min(PAPER_LEVEL / max(1, paper), most)
    return cv2.convertScaleAbs(image, alpha=scale)


def find_card(image):
    """Find the card's four corners in the photo.

    Each side is found on its own, so a gap or a mark on one doesn't matter.
    Returns a 4x2 float array: top left, top right, bottom right, bottom left,
    chosen so the card stands taller than wide.
    """
    try:
        return _find_card(image, cv2.cvtColor(image, cv2.COLOR_RGB2GRAY))
    except CannotMeasure as refusal:
        # Try again with the colours: a yellow border is about as bright as white
        # paper, but far less blue. They come second because they also pick up
        # more of the paper's grain.
        try:
            return _find_card(image, image)
        except CannotMeasure:
            raise refusal from None


def _find_card(image, seen):
    """Find the corners from the edges in seen: the photo, or its brightness."""
    # Given colours, Canny uses whichever changes most at each point.
    edges = cv2.Canny(cv2.GaussianBlur(seen, (5, 5), 0), *EDGE_LIMITS)
    rough = _rough_corners(edges)
    # lines[i] runs from corner i to the next, so corner i is where it crosses
    # the line before it.
    lines = [_side_line(edges, rough, i) for i in range(4)]
    corners = np.array([_cross(lines[i - 1], lines[i]) for i in range(4)])
    _check_proportions(corners)
    _check_for_sleeve(image, corners)
    return _leave_shadow(image, corners)


def _no_card(why):
    return CannotMeasure(
        f"No card found: {why}. If the card is in a sleeve, take it out."
    )


def _rough_corners(edges):
    """Four corners around the largest solid shape, near the card's own."""
    # Room around the photo, so shapes touching its side are treated the same.
    room = [MARK_PX] * 4
    shape = cv2.copyMakeBorder(edges, *room, cv2.BORDER_CONSTANT, value=0)
    shape = cv2.morphologyEx(shape, cv2.MORPH_CLOSE, np.ones((GAP_PX, GAP_PX)))
    outlines, _ = cv2.findContours(shape, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(shape, outlines, -1, 255, cv2.FILLED)
    # Opening a shape removes every part too thin to hold the square.
    shape = cv2.morphologyEx(shape, cv2.MORPH_OPEN, np.ones((MARK_PX, MARK_PX)))
    solid, _ = cv2.findContours(shape, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    largest = max(solid, key=cv2.contourArea, default=None)
    if largest is None or cv2.contourArea(largest) < MIN_CARD_AREA * edges.size:
        raise _no_card("there's no clear four-sided shape")
    corners = cv2.approxPolyN(largest, 4, ensure_convex=True).reshape(4, 2)
    return _order_corners(corners.astype(np.float64) - MARK_PX)


def _side_line(edges, rough, i):
    """The outermost straight line near one rough side, as (point, direction)."""
    start, end = rough[i], rough[(i + 1) % 4]
    length = np.linalg.norm(end - start)
    along = (end - start) / length
    inward = np.array([-along[1], along[0]])  # the corners go clockwise
    reach = round(SIDE_REACH * np.linalg.norm(rough[1] - rough[0]))

    # A strip of the photo, as in find_borders: rows run along the side, columns
    # go from outside the card inwards.
    down = np.arange(*(int(share * length) for share in SIDE_MIDDLE))
    across = np.arange(-reach, reach + 1)
    places = start + down[:, None, None] * along + across[:, None] * inward
    places = places.astype(np.float32)
    strip = cv2.remap(edges, places, None, cv2.INTER_NEAREST) > 0

    slants, coverage = _line_coverage(strip)
    enough = np.flatnonzero(coverage.max(axis=0) >= COVERAGE)
    if not len(enough):
        raise _no_card("one of its sides isn't clear")
    # An edge counts one pixel either side of it, so its own line is among the
    # first three columns. Looking further could find a second line inside it.
    nearby = coverage[:, enough[0] : enough[0] + 3]
    slant, column = np.unravel_index(nearby.argmax(), nearby.shape)
    line = enough[0] + column + slants[slant] * _from_middle(len(strip))

    rows, columns = np.nonzero(strip)
    on_line = np.abs(columns - line[rows]) <= LINE_WIDTH_PX
    points = places[rows[on_line], columns[on_line]]
    vx, vy, x, y = cv2.fitLine(points, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    return np.array([x, y]), np.array([vx, vy])


def _line_coverage(strip):
    """How much of a strip's length has an edge on each straight line down it.

    Returns the slants tried, in columns from end to end, and the shares as
    coverage[slant, column], where column is where the line passes halfway down.
    """
    rows, columns = strip.shape
    # An edge counts for the lines one pixel either side of it too.
    near = cv2.dilate(strip.astype(np.uint8), np.ones((1, 3), np.uint8))
    most = round(MAX_SLANT * rows)
    slants = np.arange(-most, most + 1)
    room = most // 2 + 1
    near = np.pad(near, ((0, 0), (room, room)))
    row = np.arange(rows)[:, None]
    coverage = [
        near[row, np.arange(columns) + room + shift[:, None]].mean(axis=0)
        for shift in np.round(slants[:, None] * _from_middle(rows)).astype(int)
    ]
    return slants, np.array(coverage)


def _from_middle(rows):
    """Each row's place along the strip, from -0.5 to 0.5."""
    return np.linspace(-0.5, 0.5, rows)


def _cross(first, second):
    (p, d), (q, e) = first, second
    # Solve p + t*d = q + s*e for t.
    t, _ = np.linalg.solve(np.column_stack([d, -e]), q - p)
    return p + t * d


def _check_for_sleeve(image, corners):
    """Refuse if any side looks like a clear sleeve's edge and not the card's."""
    room = _px(OUTSIDE_MM[1] + 1)
    wide = flatten(image, corners, room)
    lab = cv2.cvtColor(wide.astype(np.float32) / 255, cv2.COLOR_RGB2Lab)
    gray = cv2.cvtColor(wide, cv2.COLOR_RGB2GRAY)
    faint = cv2.Canny(cv2.GaussianBlur(gray, (0, 0), 1.5), *FAINT_LIMITS) > 0
    colours, edges, light = _sides(lab), _sides(faint), _sides(wide)
    shaded = []
    outside = slice(*(room - _px(mm) for mm in reversed(OUTSIDE_MM)))
    for name in EDGES:
        length = len(edges[name]) - 2 * room
        middle = slice(*(room + int(share * length) for share in SIDE_MIDDLE))
        # Compare the paper, 1 to 2 mm outside the edge, with each thin strip
        # just inside it. A tight sleeve shows paper in only one of them.
        pieces = np.array_split(colours[name][middle], SEGMENTS)
        pieces = np.stack([piece.mean(axis=0) for piece in pieces])
        paper = pieces[:, room - _px(2) : room - _px(1)].mean(axis=1)
        change = min(
            np.median(np.linalg.norm(strip.mean(axis=1) - paper, axis=1))
            for strip in (
                pieces[:, room + _px(mm) : room + _px(mm + 0.25)]
                for mm in JUST_INSIDE_MM
            )
        )
        shadows, others = _lines_outside(
            edges[name][middle, outside], light[name][middle, :room], outside.start
        )
        if shadows:
            shaded.append(name)
        # Light comes from one direction, so shadows don't fall on opposite sides.
        opposite = {"left", "right"} <= set(shaded) or {"top", "bottom"} <= set(shaded)
        if change < SAME_AS_PAPER or others or opposite:
            raise _no_card("its edge can't be told from the lines around it")


def _lines_outside(edges, light, start):
    """How many straight lines outside one side are shadows, and how many aren't.

    light is the picture from its edge up to the card, in RGB, and edges is the
    part of it searched for lines, which begins at column start.
    """
    shadows = others = 0
    slants, coverage = _line_coverage(edges)
    reach = _px(LINE_REACH_MM)
    while coverage.max() >= COVERAGE:
        slant, column = np.unravel_index(coverage.argmax(), coverage.shape)
        lean = np.round(slants[slant] * _from_middle(len(light))).astype(int)
        # Follow the line down the side, so its brightness isn't smeared.
        # Stop short of the card, whose own edge begins to blur in, and shorter
        # still if the line leans towards it.
        end = light.shape[1] - start - column - _px(NEAR_PAPER_MM[0]) - lean.max()
        across = np.arange(-2 * reach, end)
        places = start + column + across + lean[:, None]
        places = places.clip(0, light.shape[1] - 1)[..., None]
        profile = np.median(np.take_along_axis(light, places, axis=1), axis=0)
        # A shadow dims red, green and blue alike.
        if all(_is_shadow(channel, 2 * reach) for channel in profile.T):
            shadows += 1
        else:
            others += 1
        coverage[:, max(0, column - reach) : column + reach + 1] = 0
    return shadows, others


def _is_shadow(profile, line):
    """Whether brightness drops once at the line and stays there to the card."""
    reach = _px(LINE_REACH_MM)
    paper = profile[: line - reach + 1].mean()
    settled = profile[line + reach :]
    if not len(settled) or not paper:
        return False
    drop = 100 * (1 - np.median(settled) / paper)
    # From the darkest point anywhere, so a thin dark line counts against it.
    spread = 100 * (settled.max() - profile.min()) / paper
    return SHADOW_DROP[0] <= drop <= SHADOW_DROP[1] and spread <= SHADOW_SPREAD


def _leave_shadow(image, corners):
    """Move each side that sits on the card's shadow in to the card itself.

    Under a card's edge, on the side away from the light, runs a thin line of
    deep shadow. The outline is found on the outside of it, so the card starts
    at its darkest point.
    """
    room = _px(FAR_PAPER_MM[1] + 1)
    gray = cv2.cvtColor(flatten(image, corners, room), cv2.COLOR_RGB2GRAY)
    move = dict.fromkeys(EDGES, 0)
    for name, strip in _sides(gray).items():
        length = len(strip) - 2 * room
        middle = slice(*(room + int(share * length) for share in SIDE_MIDDLE))
        # One profile for the whole side, so a mark or a glint hardly counts.
        profile = np.median(strip[middle], axis=0)
        far, near = (
            np.median(profile[room - _px(outer) : room - _px(inner)])
            for inner, outer in (FAR_PAPER_MM, NEAR_PAPER_MM)
        )
        if near <= (1 - SHADED / 100) * far:
            # Start on the paper: if it gets brighter from there, light is
            # catching the card's edge and there's no thin shadow to leave.
            start = room - _px(NEAR_PAPER_MM[0])
            inside = profile[start : room + _px(SHADOW_REACH_MM) + 1]
            dip = start + _first_dip(100 * inside / far)
            move[name] = max(0, _peak(-profile, dip, 1) - (room - 0.5))

    left, right, top, bottom = (move[name] for name in EDGES)
    inward = np.float32([[left, top], [-right, top], [-right, -bottom], [left, -bottom]])
    matrix = cv2.getPerspectiveTransform(FLAT_CORNERS, corners.astype(np.float32))
    moved = cv2.perspectiveTransform((FLAT_CORNERS + inward)[None], matrix)[0]
    return moved.astype(np.float64)


def _first_dip(values):
    """Where brightness, in percent of the paper's, first reaches a low point.

    0, the start, if it never gets much darker than there.
    """
    lowest = 0
    for i, value in enumerate(values[:-1]):
        if value < values[lowest]:
            lowest = i
        if value >= values[lowest] + DIP_END:
            break
        deep = value <= values[0] - DIP_DEPTH
        levels_off = value - values[i + 1] < DIP_END
        if deep and levels_off and values[i:].min() >= HALF_AS_BRIGHT * value:
            break
    return lowest if values[lowest] <= values[0] - DIP_DEPTH else 0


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


def flatten(image, corners, room=0):
    """Warp the card into a flat, upright 63 by 88 mm rectangle.

    room is how many pixels to keep around it.
    """
    matrix = cv2.getPerspectiveTransform(
        corners.astype(np.float32), FLAT_CORNERS + np.float32(room)
    )
    size = (FLAT_WIDTH + 2 * room, FLAT_HEIGHT + 2 * room)
    # Past the photo's own edge, repeat it: a black area would look like a line.
    return cv2.warpPerspective(
        image, matrix, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )


def _sides(flat):
    """Turn each side to the left, so every side is read left to right.

    Rows run along the side, columns go from the edge into the card.
    """
    turned = flat.swapaxes(0, 1)
    return {
        "left": flat,
        "right": flat[:, ::-1],
        "top": turned,
        "bottom": turned[:, ::-1],
    }


def find_borders(flat, side="front"):
    """Measure the four borders of a flattened card. Returns a Centering."""
    lab = cv2.cvtColor(flat.astype(np.float32) / 255, cv2.COLOR_RGB2Lab)
    strips = _sides(lab)
    steps = {name: _border_steps(strip) for name, strip in strips.items()}
    if side == "back":
        for a, b in (("left", "right"), ("top", "bottom")):
            _find_hidden_border(a, b, steps, strips)
    left, right = _choose_pair("left", "right", steps)
    top, bottom = _choose_pair("top", "bottom", steps)
    return Centering(left, right, top, bottom)


def _find_hidden_border(a, b, steps, strips):
    """On a back, add the border glare hides on one side, if a weak step fits.

    The opposite border has to be clear: it says how deep to look.
    """
    if any(_could_be_borders(p, q) for p in steps[a] for q in steps[b]):
        return
    clear = {
        name: [step for step in steps[name] if step.depth >= THIN_BORDER_MM]
        for name in (a, b)
    }
    if bool(clear[a]) == bool(clear[b]):
        return  # neither is missing, or both are
    seen, hidden = (a, b) if clear[a] else (b, a)
    weak = _border_steps(strips[hidden], WEAK_STAND_OUT)
    steps[hidden] = [
        step
        for step in weak
        if any(
            abs(step.depth + opposite.depth - BACK_TOTAL_MM[a]) <= BACK_TOLERANCE_MM
            for opposite in clear[seen]
        )
    ]


def _choose_pair(a, b, steps):
    """The widths of two opposite borders, chosen together.

    Of the pairs that could be two real borders, take the one whose weaker step
    is strongest. Refuse if there's none, or if a different one is nearly as
    strong. A different pair lying outside it counts however faint it is: the
    picture's edge is often stronger than the border's, but always further in.
    """
    pairs = [(p, q) for p in steps[a] for q in steps[b] if _could_be_borders(p, q)]
    if not pairs:
        raise CannotMeasure(_why_no_pair(a, b, steps))

    def strength(pair):
        return min(step.strength for step in pair)

    def share(pair):
        return 100 * pair[0].depth / (pair[0].depth + pair[1].depth)

    best = max(pairs, key=strength)
    for pair in pairs:
        if abs(share(pair) - share(best)) <= SAME_RATIO:
            continue
        outside = all(p.depth <= q.depth for p, q in zip(pair, best))
        if outside or strength(pair) >= RIVAL * strength(best):
            raise CannotMeasure(
                f"Couldn't tell which lines are the {a} and {b} borders: "
                "more than one pair fits."
            )
    return best[0].depth, best[1].depth


def _could_be_borders(p, q):
    thin, wide = sorted((p.depth, q.depth))
    if thin < THIN_BORDER_MM and wide < WIDE_BORDER_MM:
        return False
    return PAIR_RANGE_MM[0] <= thin + wide <= PAIR_RANGE_MM[1]


def _why_no_pair(a, b, steps):
    # Each side's strongest step, leaving out what is probably the card's edge.
    inner = {
        name: max(
            (step for step in steps[name] if step.depth >= THIN_BORDER_MM),
            key=lambda step: step.strength,
            default=None,
        )
        for name in (a, b)
    }
    missing = [name for name in (a, b) if inner[name] is None]
    if not missing:
        return f"Couldn't find the {a} and {b} borders: no two lines fit together."
    thin = missing[0]
    wide = b if thin == a else a
    if inner[wide] and inner[wide].depth >= WIDE_BORDER_MM:
        return (
            f"This card looks far off center: the {wide} border is about "
            f"{inner[wide].depth:.1f} mm and the {thin} one is too thin to measure."
        )
    return f"Couldn't find the {thin} border."


def _border_steps(strip, stand_out=STAND_OUT):
    """Every colour step that runs along the whole side, outermost first.

    The border's inner edge is a straight line, so every piece of the side
    changes colour at nearly the same depth. Glare and artwork mostly don't.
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

    # Keep only the peaks. The card's own edge shows as a slope that fades with
    # depth, so without this it would hide or pass for a thin border.
    around = cv2.dilate(steps, np.ones((1, 3), np.uint8))
    peaks = np.where(steps == around, steps, 0)
    peaks[:, window] = 0  # the first depth has nothing outside it to compare with

    # The peak that most pieces reach at each depth, give or take the tolerance.
    nearby = cv2.dilate(peaks, np.ones((1, 2 * tolerance + 1), np.uint8))
    shared = np.percentile(nearby, 100 - AGREEMENT, axis=0)[: deepest + 1]
    typical = np.median(np.percentile(steps, 100 - AGREEMENT, axis=0)[nearest:])
    limit = max(MIN_STEP, stand_out * typical)

    # Take the strongest step, clear the depths it covers, and look again.
    left = np.where(np.arange(len(shared)) < nearest, 0, shared)
    found = []
    while (strength := left.max()) >= limit:
        # The tolerance makes one step show at several depths; take the middle.
        start = end = int(np.argmax(left))
        while end + 1 < len(left) and left[end + 1] == strength:
            end += 1
        centre = (start + end) // 2
        left[max(0, start - 2 * tolerance) : end + 2 * tolerance + 1] = 0
        depth = np.median([_peak(piece, centre, tolerance) for piece in steps])
        depth = float(depth) / PX_PER_MM
        # The tolerance also lets in steps just outside the range: the card's edge.
        if depth >= BORDER_RANGE_MM[0]:
            found.append(Step(depth, float(strength)))
    return sorted(found, key=lambda step: step.depth)


def _peak(values, centre, reach):
    """Position of the highest value within reach of centre, between pixels."""
    k = centre - reach + int(np.argmax(values[centre - reach : centre + reach + 1]))
    before, peak, after = values[k - 1 : k + 2]
    curve = before - 2 * peak + after
    return k + (0.5 * (before - after) / curve if curve < 0 else 0.0)


def _px(mm):
    return round(mm * PX_PER_MM)
