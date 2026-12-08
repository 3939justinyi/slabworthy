import pytest
from django.core.management.base import CommandError

from cards.management.commands.split_evaluation_cards import (
    LABELS,
    read_cards,
    split,
)


def test_split_is_25_and_15_and_never_changes():
    groups = split(LABELS)

    assert list(groups.values()).count("build") == 25
    assert list(groups.values()).count("held_back") == 15
    assert split(LABELS) == groups


def write(tmp_path, ids):
    path = tmp_path / "cards.csv"
    lines = ["label,tcgdex_id,note"] + [f"{l},{i}," for l, i in zip(LABELS, ids)]
    path.write_text("\n".join(lines) + "\n")
    return path


def test_refuses_until_every_card_has_an_id(tmp_path):
    ids = ["swsh3-136"] * 39 + [""]
    with pytest.raises(CommandError, match="E40"):
        read_cards(write(tmp_path, ids))


def test_reads_a_complete_list(tmp_path):
    rows = read_cards(write(tmp_path, ["swsh3-136"] * 40))
    assert len(rows) == 40
