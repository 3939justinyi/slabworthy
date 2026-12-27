"""Check one photo and draw what was found on it, all in memory.

The lines go on the photo as it was taken, and a measured card also comes back
straightened, which is what the check page shows.
"""

import base64
import threading
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import centering

GREEN = (0, 200, 0)  # OpenCV draws in BGR
RED = (0, 0, 255)
LINE_WIDTH = 3  # still visible when a phone shrinks the picture to fit
JPEG_QUALITY = 80

# The straightened picture: the card with a little of the paper around it, and
# lines wide enough to survive being shrunk to about a quarter of the size.
ROOM_MM = 3
FLAT_LINE_WIDTH = 6

# A large photo takes hundreds of MB while it's worked on, so threads take turns.
# cards/claude.py takes the same turns while it prepares a photo.
one_at_a_time = threading.Lock()


@dataclass(frozen=True)
class Result:
    found: centering.Centering | None = None
    refusal: str = ""  # why there's no measurement
    picture: str = ""  # the photo with lines on it, as a data: URI
    straightened: str = ""  # the card flattened, with lines, when it was measured
    # The card's four corners in the photo, when it was measured.
    corners: np.ndarray | None = field(default=None, compare=False)


def check(photo_bytes, side):
    """Measure one photo of the card's "front" or "back".

    A refused photo still comes back to be looked at.
    """
    with one_at_a_time:
        try:
            photo = centering.load_photo(photo_bytes)
        except centering.CannotMeasure as refusal:
            return Result(refusal=str(refusal))
        picture = cv2.cvtColor(photo, cv2.COLOR_RGB2BGR)
        try:
            image = centering.even_light(photo)  # the pictures keep their own light
            corners = centering.find_card(image)
            draw_outline(picture, corners, LINE_WIDTH)
            found = centering.find_borders(centering.flatten(image, corners), side)
        except centering.CannotMeasure as refusal:
            return Result(refusal=str(refusal), picture=_data_uri(picture))
        draw_borders(picture, found, corners, LINE_WIDTH)
        return Result(
            found=found,
            picture=_data_uri(picture),
            straightened=_data_uri(_straightened(photo, corners, found)),
            corners=corners,
        )


def _straightened(photo, corners, found):
    """The card flattened and upright, with its own lines on it."""
    room = ROOM_MM * centering.PX_PER_MM
    unmarked = cv2.cvtColor(photo, cv2.COLOR_RGB2BGR)
    flat = centering.flatten(unmarked, corners, room)
    edges = centering.FLAT_CORNERS + np.float32(room)  # the card's, in this picture
    draw_outline(flat, edges, FLAT_LINE_WIDTH)
    draw_borders(flat, found, edges, FLAT_LINE_WIDTH)
    return flat


def draw_outline(picture, corners, width=1):
    """The card's outer edge."""
    _draw_quad(picture, corners, GREEN, width)


def draw_borders(picture, found, corners, width=1):
    """The inner edges of the four borders."""
    px = centering.PX_PER_MM
    left = found.left * px - 0.5
    right = centering.FLAT_WIDTH - found.right * px - 0.5
    top = found.top * px - 0.5
    bottom = centering.FLAT_HEIGHT - found.bottom * px - 0.5
    inner = np.float32([[[left, top], [right, top], [right, bottom], [left, bottom]]])
    # Map from the flattened card back into the photo.
    matrix = cv2.getPerspectiveTransform(
        centering.FLAT_CORNERS, corners.astype(np.float32)
    )
    _draw_quad(picture, cv2.perspectiveTransform(inner, matrix)[0], RED, width)


def _draw_quad(picture, corners, colour, width):
    points = np.round(corners).astype(np.int32).reshape(-1, 1, 2)
    cv2.polylines(picture, [points], isClosed=True, color=colour, thickness=width)


def _data_uri(picture):
    """The picture as text that goes straight into an <img> tag."""
    _, jpeg = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
