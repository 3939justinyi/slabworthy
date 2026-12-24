import csv

import pytest
from django.conf import settings
from django.core.management.base import CommandError

from cards.management.commands.split_evaluation_cards import (
    CARDS_FILE,
    LABELS,
    read_cards,
    split,
)
from evaluation.sides import DIRECTIONS

SLEEVES = ["yes"] * 7 + ["no"] * 22


def test_split_draws_sleeved_cards_apart_and_never_changes():
    rows = read_cards(CARDS_FILE)

    groups = split(rows)

    assert len(groups) == 29
    counts = [(row["sleeve"], groups[row["label"]]) for row in rows]
    assert counts.count(("yes", "build")) == 3
    assert counts.count(("yes", "held_back")) == 4
    assert counts.count(("no", "build")) == 11
    assert counts.count(("no", "held_back")) == 11
    assert split(rows) == groups


def test_the_committed_list_is_ready_to_split():
    rows = read_cards(CARDS_FILE)

    assert [row["label"] for row in rows] == LABELS
    assert [row["label"] for row in rows if row["sleeve"] == "yes"] == LABELS[:7]


def test_every_card_has_its_own_two_photos():
    with open(settings.BASE_DIR / "evaluation" / "photos.csv", newline="") as file:
        rows = list(csv.DictReader(file))

    assert [row["label"] for row in rows] == LABELS
    photos = [row[side] for row in rows for side in ("front", "back")]
    assert len(set(photos)) == 58
    tops = {row[side] for row in rows for side in ("front_top", "back_top")}
    assert tops <= set(DIRECTIONS)


def write(tmp_path, ids, notes=("A card",) * 29, sleeves=SLEEVES):
    path = tmp_path / "cards.csv"
    lines = ["label,tcgdex_id,note,sleeve"]
    lines += [
        f"{label},{card_id},{note},{sleeve}"
        for label, card_id, note, sleeve in zip(LABELS, ids, notes, sleeves)
    ]
    path.write_text("\n".join(lines) + "\n")
    return path


def test_refuses_until_every_card_is_named(tmp_path):
    notes = ["A card"] * 28 + [""]
    with pytest.raises(CommandError, match="for 65"):
        read_cards(write(tmp_path, ["swsh3-136"] * 29, notes))


def test_a_card_tcgdex_lacks_can_have_no_id(tmp_path):
    rows = read_cards(write(tmp_path, ["swsh3-136"] * 28 + [""]))

    assert rows[-1]["tcgdex_id"] == ""


def test_refuses_a_list_with_the_wrong_cards(tmp_path):
    with pytest.raises(CommandError, match="in order"):
        read_cards(write(tmp_path, ["swsh3-136"] * 28))


def test_refuses_a_sleeve_column_that_would_change_the_draw(tmp_path):
    sleeves = ["yes"] * 6 + ["no"] * 23
    with pytest.raises(CommandError, match="7 with yes and 22 with no"):
        read_cards(write(tmp_path, ["swsh3-136"] * 29, sleeves=sleeves))
