"""Run the centering check on photos and save annotated copies to look at.

A tool for tuning cards/centering.py on real photos; the app doesn't use it.

An outlines.json beside the photos can hold corners placed by hand, so the
border step can be checked on photos whose card isn't found yet. It maps a file
name to four [x, y] corners, clockwise from the top left, on the photo resized
to centering.WORK_WIDTH.
"""

import json
from pathlib import Path

import cv2
import numpy as np
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from cards import centering
from cards.photo_check import draw_borders, draw_outline

OUTPUT_DIR = settings.BASE_DIR / "centering_debug"

WHITE = (255, 255, 255)


def annotate(photo_bytes, hand_outline=None, side="front"):
    """Measure one photo. Returns the result as text and an annotated BGR image.

    hand_outline is used only if the card can't be found, and the text says so.
    """
    image = centering.load_photo(photo_bytes)
    picture = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    note = ""
    try:
        image = centering.even_light(image)
        try:
            corners = centering.find_card(image)
        except centering.CannotMeasure:
            if hand_outline is None:
                raise
            corners = np.array(hand_outline)
            note = "HAND OUTLINE  "
        draw_outline(picture, corners)
        found = centering.find_borders(centering.flatten(image, corners), side)
        draw_borders(picture, found, corners)
        text = (
            f"L/R {found.left_right:.1f}/{100 - found.left_right:.1f}  "
            f"T/B {found.top_bottom:.1f}/{100 - found.top_bottom:.1f}  "
            f"(mm L {found.left:.2f} R {found.right:.2f} "
            f"T {found.top:.2f} B {found.bottom:.2f})"
        )
    except centering.CannotMeasure as refusal:
        text = str(refusal)
    text = note + text
    _write(picture, text)
    return text, picture


def _hand_outline(path):
    outlines = path.parent / "outlines.json"
    if not outlines.is_file():
        return None
    return json.loads(outlines.read_text()).get(path.name)


def _write(picture, text):
    cv2.rectangle(picture, (0, 0), (picture.shape[1], 40), (0, 0, 0), -1)
    cv2.putText(picture, text, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, WHITE, 2)


class Command(BaseCommand):
    help = "Measure centering on photos and save annotated copies to centering_debug/."

    def add_arguments(self, parser):
        parser.add_argument("photos", nargs="+", type=Path)
        parser.add_argument(
            "--side",
            choices=("front", "back"),
            default="front",
            help="which side of the card the photos show",
        )

    def handle(self, *args, photos, side, **options):
        OUTPUT_DIR.mkdir(exist_ok=True)
        for path in photos:
            if not path.is_file():
                raise CommandError(f"No such file: {path}")
            try:
                text, picture = annotate(path.read_bytes(), _hand_outline(path), side)
            except centering.CannotMeasure as refusal:
                # The photo couldn't be read, so there's nothing to draw on.
                self.stdout.write(f"{path.name}: {refusal}")
                continue
            out = OUTPUT_DIR / f"{path.stem}.jpg"
            cv2.imwrite(str(out), picture)
            self.stdout.write(f"{path.name}: {text}  ->  {out}")
