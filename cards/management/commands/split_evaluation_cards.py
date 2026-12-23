"""Split the 30 evaluation cards into 15 for building and 15 held back.

Run once, after evaluation/cards.csv is filled in, and commit the result on its
own before any tuning. It refuses to run again, so the split can't be redrawn.
"""

import csv
import random

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

CARDS_FILE = settings.BASE_DIR / "evaluation" / "cards.csv"
SPLIT_FILE = settings.BASE_DIR / "evaluation" / "split.csv"
# Each card's number in the original scans. Only fronts are tested.
LABELS = [str(n) for n in (5, 6, 9, 10, 11, 16, *range(19, 43))]
HELD_BACK = 15
SEED = 20261208  # fixed, so anyone can rerun the draw and get the same split


def read_cards(path):
    with open(path, newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    if [row["label"] for row in rows] != LABELS:
        numbers = ", ".join(LABELS)
        raise CommandError(f"{path.name} needs one row each, in order, for {numbers}.")
    # The ID is blank when TCGdex lacks the card, so the note is what's required.
    missing = [row["label"] for row in rows if not row["note"].strip()]
    if missing:
        raise CommandError(f"No note naming the card yet for {', '.join(missing)}.")
    return rows


def split(labels):
    """Return {label: "build" or "held_back"}, the same every time."""
    held_back = set(random.Random(SEED).sample(labels, HELD_BACK))
    return {label: "held_back" if label in held_back else "build" for label in labels}


class Command(BaseCommand):
    help = "Split the evaluation cards into 15 for building and 15 held back."

    def handle(self, *args, **options):
        if SPLIT_FILE.exists():
            raise CommandError(f"{SPLIT_FILE.name} already exists. The split is final.")
        rows = read_cards(CARDS_FILE)
        groups = split(LABELS)
        with open(SPLIT_FILE, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["label", "tcgdex_id", "group"])
            for row in rows:
                writer.writerow([row["label"], row["tcgdex_id"], groups[row["label"]]])
        build = len(LABELS) - HELD_BACK
        done = f"Wrote {SPLIT_FILE}: {build} build, {HELD_BACK} held back."
        self.stdout.write(self.style.SUCCESS(done))
