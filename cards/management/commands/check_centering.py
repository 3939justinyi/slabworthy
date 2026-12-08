"""Run the centering check on photos and save annotated copies to look at.

A tool for tuning cards/centering.py on real photos; the app doesn't use it.
"""

from pathlib import Path

import cv2
import numpy as np
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from cards import centering

OUTPUT_DIR = settings.BASE_DIR / "centering_debug"

GREEN = (0, 200, 0)  # OpenCV draws in BGR
RED = (0, 0, 255)
WHITE = (255, 255, 255)


def annotate(photo_bytes):
    """Measure one photo. Returns the result as text and an annotated BGR image."""
    image = centering.load_photo(photo_bytes)
    picture = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    try:
        corners = centering.find_card(image)
        _draw_quad(picture, corners, GREEN)
        found = centering.find_borders(centering.flatten(image, corners))
        _draw_quad(picture, _inner_corners(found, corners), RED)
        text = (
            f"L/R {found.left_right:.1f}/{100 - found.left_right:.1f}  "
            f"T/B {found.top_bottom:.1f}/{100 - found.top_bottom:.1f}  "
            f"(mm L {found.left:.2f} R {found.right:.2f} "
            f"T {found.top:.2f} B {found.bottom:.2f})"
        )
    except centering.CannotMeasure as refusal:
        text = str(refusal)
    _write(picture, text)
    return text, picture


def _inner_corners(found, corners):
    """Where the inner edges of the borders lie in the photo."""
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
    return cv2.perspectiveTransform(inner, matrix)[0]


def _draw_quad(picture, corners, colour):
    points = np.round(corners).astype(np.int32).reshape(-1, 1, 2)
    cv2.polylines(picture, [points], isClosed=True, color=colour, thickness=1)


def _write(picture, text):
    cv2.rectangle(picture, (0, 0), (picture.shape[1], 40), (0, 0, 0), -1)
    cv2.putText(picture, text, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, WHITE, 2)


class Command(BaseCommand):
    help = "Measure centering on photos and save annotated copies to centering_debug/."

    def add_arguments(self, parser):
        parser.add_argument("photos", nargs="+", type=Path)

    def handle(self, *args, photos, **options):
        OUTPUT_DIR.mkdir(exist_ok=True)
        for path in photos:
            if not path.is_file():
                raise CommandError(f"No such file: {path}")
            try:
                text, picture = annotate(path.read_bytes())
            except centering.CannotMeasure as refusal:
                # The photo couldn't be read, so there's nothing to draw on.
                self.stdout.write(f"{path.name}: {refusal}")
                continue
            out = OUTPUT_DIR / f"{path.stem}.jpg"
            cv2.imwrite(str(out), picture)
            self.stdout.write(f"{path.name}: {text}  ->  {out}")
