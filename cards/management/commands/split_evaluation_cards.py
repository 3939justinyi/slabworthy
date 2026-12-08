"""Split the 40 evaluation cards into 25 for building and 15 held back.

Run once, after evaluation/cards.csv is filled in, and commit the result on its
own before any tuning. It refuses to run again, so the split can't be redrawn.
"""

import csv
import random

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

CARDS_FILE = settings.BASE_DIR / "evaluation" / "cards.csv"
SPLIT_FILE = settings.BASE_DIR / "evaluation" / "split.csv"
LABELS = [f"E{n:02d}" for n in range(1, 41)]
HELD_BACK = 15
SEED = 20261208  # fixed, so anyone can rerun the draw and get the same split


def read_cards(path):
    with open(path, newline="") as file:
        rows = list(csv.DictReader(file))
    if [row["label"] for row in rows] != LABELS:
        raise CommandError(f"{path.name} needs one row each for E01 to E40, in order.")
    missing = [row["label"] for row in rows if not row["tcgdex_id"].strip()]
    if missing:
        raise CommandError(f"No TCGdex ID yet for {', '.join(missing)}.")
    return rows


def split(labels):
    """Return {label: "build" or "held_back"}, the same every time."""
    held_back = set(random.Random(SEED).sample(labels, HELD_BACK))
    return {label: "held_back" if label in held_back else "build" for label in labels}


class Command(BaseCommand):
    help = "Split the evaluation cards into 25 for building and 15 held back."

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
        done = f"Wrote {SPLIT_FILE}: 25 build, 15 held back."
        self.stdout.write(self.style.SUCCESS(done))
