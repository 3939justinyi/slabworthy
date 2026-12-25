"""The two sets of phone photos the accuracy test runs on.

The first set is listed by hand in photos.csv. The night set's list is made from
the order of its file names alone, so no photo is opened to make it. There's no
Django here.
"""

import csv
import re
from pathlib import Path

HOME = Path.home() / "Desktop/Pokemon"
FOLDERS = {"first": HOME / "Photos taken on Iphone", "night": HOME / "Photos at night"}
# The unsleeved cards, photographed in this order: each one's front, then its
# back, with the card upright.
NIGHT_CARDS = [str(number) for number in range(43, 66) if number != 51]


def photo_list(photo_set, folder, evaluation):
    """{card: its row in photos.csv, or the same made up for the night set}.

    A row has the front and back file names and which way the card's top points
    in each. evaluation is the folder that holds photos.csv.
    """
    if photo_set == "night":
        return night_list(folder)
    with open(evaluation / "photos.csv", newline="", encoding="utf-8") as file:
        return {row["label"]: row for row in csv.DictReader(file)}


def night_list(folder):
    """Give the night folder's files to the cards, in the order of their names."""
    if not folder.is_dir():
        raise ValueError(f"There's no folder {folder}.")
    names = sorted(
        (
            path.name
            for path in folder.iterdir()
            if path.is_file() and not path.name.startswith(".")
        ),
        key=_number_order,
    )
    wanted = 2 * len(NIGHT_CARDS)
    if len(names) != wanted:
        raise ValueError(
            f"{folder} needs exactly {wanted} photos, the front and back of "
            f"{len(NIGHT_CARDS)} cards, but has {len(names)}."
        )
    # The check only takes JPEGs, so anything else would count as refused.
    others = [n for n in names if Path(n).suffix.lower() not in (".jpg", ".jpeg")]
    if others:
        raise ValueError(f"Not JPEG photos in {folder}: {', '.join(others)}.")
    return {
        label: {
            "label": label,
            "front": front,
            "back": back,
            "front_top": "up",
            "back_top": "up",
        }
        for label, front, back in zip(NIGHT_CARDS, names[::2], names[1::2])
    }


def in_set(photo_set, labels):
    """The cards among labels that the set has photos of."""
    if photo_set == "night":
        return [label for label in labels if label in NIGHT_CARDS]
    return labels


def tag(photo_set, group):
    """What a set's results files are called: "build", or "night_build"."""
    return group if photo_set == "first" else f"{photo_set}_{group}"


def _number_order(name):
    """Sorts IMG_999 before IMG_1000."""
    parts = re.split(r"(\d+)", name.lower())
    return [int(part) if part.isdigit() else part for part in parts]
