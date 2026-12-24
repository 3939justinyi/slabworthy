"""What the hand-measuring tool records, and the order it asks for cards.

There's no window code here, so it can be tested. It shares nothing with
cards/centering.py, which these measurements are there to judge.
"""

import csv
import os
import random
from dataclasses import dataclass

SIDES = ("left", "right", "top", "bottom")
MM_PER_PX = 25.4 / 600  # the scans are 600 dpi
MIN_BORDER_MM = 0.2  # anything less is a double click or the wrong order
REPEATS = 5
# Sleeved cards, whose fronts were measured on 2026-12-23. The tool doesn't ask
# for them again, or for their backs, which the check would refuse.
EARLIER = ("36", "37", "38", "39", "40", "41", "42")
REPEAT_SEED = 20261223  # so the same cards come back after a restart
# Each width is followed by where it came from, in pixels of the scan page: the
# two clicks across the side (x for left and right, y for top and bottom) and
# where the line sat along it (the other one).
COLUMNS = ("mm", "edge_px", "inner_px", "line_px")
FIELDS = ["label", "round", *(f"{s}_{c}" for s in SIDES for c in COLUMNS)]
# The first card number on each page of scans. Six cards to a page.
PAGES = {
    1: "pokemon-.jpg",
    7: "pokemon-0001.jpg",
    13: "pokemon-0002.jpg",
    19: "pokemon-0006.jpg",
    25: "pokemon-0007.jpg",
    31: "pokemon-0008.jpg",
    37: "pokemon-0010.jpg",
    43: "pokemon-0012.jpg",
    49: "pokemon-0014.jpg",
    55: "pokemon-0016.jpg",
    61: "pokemon-0018.jpg",
}
# The backs of the unsleeved cards, laid out the same way.
BACK_PAGES = {
    43: "pokemon-0013.jpg",
    49: "pokemon-0015.jpg",
    55: "pokemon-0017.jpg",
    61: "pokemon-0019.jpg",
}


def page_name(number, pages=PAGES):
    return pages[max(first for first in pages if first <= number)]


def border_mm(side, edge, inner):
    """The width between two clicks, or None if inner isn't inside edge.

    edge and inner are positions across the side, in scan pixels.
    """
    inward = 1 if side in ("left", "top") else -1
    width = (inner - edge) * inward * MM_PER_PX
    return width if width >= MIN_BORDER_MM else None


@dataclass
class Record:
    label: str
    round: int  # 1, or 2 for the second look
    clicks: list | None  # (position, line) for each click; None if skipped


class Session:
    """One card at a time: two clicks on each of its four sides."""

    def __init__(self, labels, path):
        self.labels = [label for label in labels if label not in EARLIER]
        self.path = path
        records = load(path)
        # Earlier rows are written back unchanged, and undo never reaches them.
        self.earlier = [r for r in records if r.label in EARLIER]
        self.records = [r for r in records if r.label not in EARLIER]
        self.clicks = []  # this card's, an edge and an inner edge for each side
        self.task = self._next_task()  # (label, round), or None when finished

    @property
    def side(self):
        return SIDES[len(self.clicks) // 2]

    @property
    def edge(self):
        """This side's first click, while the second is still to come."""
        return self.clicks[-1][0] if len(self.clicks) % 2 else None

    @property
    def line(self):
        """Where the line was for that first click."""
        return self.clicks[-1][1] if len(self.clicks) % 2 else None

    def click(self, position, line):
        """Take one click. Returns False if it can't be this side's inner edge."""
        if self.edge is not None and border_mm(self.side, self.edge, position) is None:
            return False
        self.clicks.append((position, line))
        if len(self.clicks) == 2 * len(SIDES):
            self._finish(self.clicks)
        return True

    def forget_edge(self):
        """The line moved along the side, so the two clicks would not match."""
        if self.edge is not None:
            self.clicks.pop()

    def skip(self):
        self._finish(None)

    def undo(self):
        """Take back the last click, going back a card if this one has none."""
        if self.clicks:
            self.clicks.pop()
        elif self.records:
            last = self.records.pop()
            self.task = (last.label, last.round)
            self.clicks = (last.clicks or [])[:-1]  # a skipped card starts over
            self._save()

    @property
    def skipped(self):
        return [r.label for r in self.records if r.clicks is None]

    def retry_skipped(self):
        self.records = [r for r in self.records if r.clicks is not None]
        self.clicks = []
        self._save()
        self.task = self._next_task()

    def repeat_labels(self):
        """The measured cards to be shown a second time."""
        measured = {r.label for r in self.records if r.round == 1 and r.clicks}
        shuffled = random.Random(REPEAT_SEED).sample(self.labels, len(self.labels))
        return [label for label in shuffled if label in measured][:REPEATS]

    def progress(self):
        """(which card this is, how many there are) in the current round."""
        _, this_round = self.task
        total = len(self.labels) if this_round == 1 else len(self.repeat_labels())
        return sum(r.round == this_round for r in self.records) + 1, total

    def _next_task(self):
        asked = {(r.label, r.round) for r in self.records}
        for label in self.labels:
            if (label, 1) not in asked:
                return label, 1
        for label in self.repeat_labels():
            if (label, 2) not in asked:
                return label, 2
        return None

    def _finish(self, clicks):
        label, this_round = self.task
        self.records.append(Record(label, this_round, clicks))
        self.clicks = []
        self._save()
        self.task = self._next_task()

    def _save(self):
        """Rewrite the whole file, swapping it in so a crash can't cut it short."""
        temporary = self.path.with_name(self.path.name + ".tmp")
        with open(temporary, "w", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(FIELDS)
            for record in [*self.earlier, *self.records]:
                writer.writerow([record.label, record.round, *_cells(record.clicks)])
        os.replace(temporary, self.path)


def _cells(clicks):
    """One card's columns, four for each side. All blank if it was skipped."""
    if clicks is None:
        return [""] * len(SIDES) * len(COLUMNS)
    cells = []
    for side, (edge, line), (inner, _) in zip(SIDES, clicks[::2], clicks[1::2]):
        width = border_mm(side, edge, inner)
        cells += [f"{width:.3f}", f"{edge:.2f}", f"{inner:.2f}", line]
    return cells


def load(path):
    if not path.exists():
        return []
    records = []
    with open(path, newline="") as file:
        for row in csv.DictReader(file):
            clicks = None
            if row["left_mm"]:
                clicks = [
                    (float(row[f"{side}_{end}_px"]), int(row[f"{side}_line_px"]))
                    for side in SIDES
                    for end in ("edge", "inner")
                ]
            records.append(Record(row["label"], int(row["round"]), clicks))
    return records
