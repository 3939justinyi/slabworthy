"""Split the 29 evaluation cards into 14 for building and 15 held back.

Sleeved cards are drawn apart from the others, so each half gets a share of
both. Run once, after evaluation/cards.csv is filled in, and commit the result
on its own before any tuning. It refuses to run again.
"""

import csv
import random
from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

CARDS_FILE = settings.BASE_DIR / "evaluation" / "cards.csv"
SPLIT_FILE = settings.BASE_DIR / "evaluation" / "split.csv"
# Each card's number in the scans. Only fronts are tested.
LABELS = [str(n) for n in (*range(36, 51), *range(52, 66))]
# By the sleeve column: how many cards there are, and how many are held back.
CARDS = {"yes": 7, "no": 22}
HELD_BACK = {"yes": 4, "no": 11}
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
    if Counter(row.get("sleeve") for row in rows) != CARDS:
        counts = " and ".join(f"{n} with {answer}" for answer, n in CARDS.items())
        raise CommandError(f"The sleeve column of {path.name} needs {counts}.")
    return rows


def split(rows):
    """Return {label: "build" or "held_back"}, the same every time."""
    held_back = set()
    for sleeve, count in HELD_BACK.items():
        group = [row["label"] for row in rows if row["sleeve"] == sleeve]
        held_back.update(random.Random(SEED).sample(group, count))
    return {
        row["label"]: "held_back" if row["label"] in held_back else "build"
        for row in rows
    }


class Command(BaseCommand):
    help = "Split the evaluation cards into 14 for building and 15 held back."

    def handle(self, *args, **options):
        if SPLIT_FILE.exists():
            raise CommandError(f"{SPLIT_FILE.name} already exists. The split is final.")
        rows = read_cards(CARDS_FILE)
        groups = split(rows)
        with open(SPLIT_FILE, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["label", "tcgdex_id", "group"])
            for row in rows:
                writer.writerow([row["label"], row["tcgdex_id"], groups[row["label"]]])
        held_back = sum(HELD_BACK.values())
        build = len(LABELS) - held_back
        done = f"Wrote {SPLIT_FILE}: {build} build, {held_back} held back."
        self.stdout.write(self.style.SUCCESS(done))
