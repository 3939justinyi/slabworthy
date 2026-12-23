import pytest
from django.core.management.base import CommandError

from cards.management.commands.split_evaluation_cards import (
    CARDS_FILE,
    LABELS,
    read_cards,
    split,
)


def test_split_is_15_and_15_and_never_changes():
    groups = split(LABELS)

    assert len(groups) == 30
    assert list(groups.values()).count("build") == 15
    assert list(groups.values()).count("held_back") == 15
    assert split(LABELS) == groups


def test_the_committed_list_is_ready_to_split():
    assert len(read_cards(CARDS_FILE)) == 30


def write(tmp_path, ids, notes=("A card",) * 30):
    path = tmp_path / "cards.csv"
    lines = ["label,tcgdex_id,note"]
    lines += [f"{l},{i},{n}" for l, i, n in zip(LABELS, ids, notes)]
    path.write_text("\n".join(lines) + "\n")
    return path


def test_refuses_until_every_card_is_named(tmp_path):
    notes = ["A card"] * 29 + [""]
    with pytest.raises(CommandError, match="for 42"):
        read_cards(write(tmp_path, ["swsh3-136"] * 30, notes))


def test_a_card_tcgdex_lacks_can_have_no_id(tmp_path):
    rows = read_cards(write(tmp_path, ["swsh3-136"] * 29 + [""]))

    assert rows[-1]["tcgdex_id"] == ""


def test_refuses_a_list_with_the_wrong_cards(tmp_path):
    with pytest.raises(CommandError, match="in order"):
        read_cards(write(tmp_path, ["swsh3-136"] * 29))
