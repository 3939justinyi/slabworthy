"""The naming test. Claude and TCGdex are both faked."""

import csv
import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from PIL import Image

from cards.management.commands import evaluate_centering
from cards.management.commands import evaluate_identification as command


def jpeg():
    out = io.BytesIO()
    Image.new("RGB", (600, 800)).save(out, "JPEG")
    return out.getvalue()


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows([header, *rows])


@pytest.fixture
def evaluate(tmp_path, monkeypatch, fake_claude, fake_tcgdex):
    """Card 1 is built on and card 2 is held back. Only card 1 has a photo."""
    write_csv(
        tmp_path / "split.csv", ["label", "group"], [["1", "build"], ["2", "held_back"]]
    )
    write_csv(
        tmp_path / "photos.csv",
        ["label", "front"],
        [["1", "one.jpg"], ["2", "two.jpg"]],
    )
    write_csv(
        tmp_path / "cards.csv",
        ["label", "tcgdex_id", "sleeve"],
        [["1", "swsh3-136", "no"], ["2", "swsh3-1", "no"]],
    )
    (tmp_path / "one.jpg").write_bytes(jpeg())
    monkeypatch.setattr(command, "EVALUATION", tmp_path)
    # cards_in, borrowed from the centering test, reads the split from its own.
    monkeypatch.setattr(evaluate_centering, "EVALUATION", tmp_path)
    fake_tcgdex.responses["cards"] = [
        {"id": "swsh3-136", "localId": "136", "name": "Furret"}
    ]
    fake_tcgdex.responses["sets"] = [
        {"id": "swsh3", "name": "Darkness Ablaze", "cardCount": {"official": 189}}
    ]

    def run(**options):
        out = io.StringIO()
        options.setdefault("photos", tmp_path)
        call_command("evaluate_identification", stdout=out, **options)
        return out.getvalue()

    run.folder = tmp_path
    return run


def table(evaluate, model="claude-sonnet-5-6"):
    path = evaluate.folder / f"results_identify_build_{model}.csv"
    with open(path, newline="") as file:
        return {row["label"]: row for row in csv.DictReader(file)}


def test_a_right_card_is_scored_and_saved(evaluate):
    # Card 2 is held back and has no photo, so opening it would fail.
    output = evaluate()

    row = table(evaluate)["1"]
    assert list(table(evaluate)) == ["1"]
    assert (row["name"], row["number"], row["set_size"]) == ("Furret", "136", "189")
    assert (row["best_match"], row["right"], row["in_list"]) == (
        "swsh3-136",
        "yes",
        "yes",
    )
    assert row["cost_usd"] == "0.01100"
    assert "best match right: 1 of 1" in output
    assert "right card in the list: 1 of 1" in output
    assert "average cost: $0.01100" in output


def test_the_night_set_is_listed_from_its_file_names(evaluate):
    night = evaluate.folder / "night"
    night.mkdir()
    # Card 43 takes the first two names, and only its front is a picture.
    for number in range(4001, 4045):
        (night / f"IMG_{number}.jpg").write_bytes(jpeg() if number == 4001 else b"")
    write_csv(evaluate.folder / "split.csv", ["label", "group"], [["43", "build"]])
    write_csv(
        evaluate.folder / "cards.csv",
        ["label", "tcgdex_id", "sleeve"],
        [["43", "swsh3-136", "no"]],
    )

    output = evaluate(photo_set="night", photos=night)

    assert "best match right: 1 of 1" in output
    table_name = "results_identify_night_build_claude-sonnet-5-6.csv"
    assert (evaluate.folder / table_name).exists()


def test_the_model_can_be_chosen(evaluate, fake_claude):
    evaluate(model="claude-haiku-5-5")

    assert fake_claude.sent["model"] == "claude-haiku-5-5"
    assert table(evaluate, "claude-haiku-5-5")["1"]["cost_usd"] == "0.00055"


def test_a_right_card_further_down_the_list_is_counted_apart(evaluate, fake_tcgdex):
    fake_tcgdex.responses["cards"].insert(
        0, {"id": "other-136", "localId": "136", "name": "Furret"}
    )
    fake_tcgdex.responses["sets"].append(
        {"id": "other", "name": "Other", "cardCount": {"official": 189}}
    )
    fake_tcgdex.responses["sets/other"] = {"abbreviation": {"official": "DAA"}}
    fake_tcgdex.responses["sets/swsh3"] = {}

    output = evaluate()

    assert "best match right: 0 of 1" in output
    assert "right card in the list: 1 of 1" in output


def test_a_failed_read_is_recorded_as_wrong(evaluate, fake_claude):
    fake_claude.stop_reason = "refusal"

    output = evaluate()

    assert "failed: The card reader wouldn't read this photo." in output
    assert table(evaluate)["1"]["right"] == "no"


def test_a_spending_limit_stops_the_run(evaluate, fake_claude):
    fake_claude.status = 402
    fake_claude.error_body = {"type": "billing_error", "message": "no"}

    with pytest.raises(CommandError, match="spending limit"):
        evaluate()


@pytest.mark.parametrize(
    "status, kind",
    [(401, "authentication_error"), (403, "permission_error"), (404, "not_found_error")],
)
def test_being_turned_away_stops_the_run(evaluate, fake_claude, status, kind):
    fake_claude.status = status
    fake_claude.error_body = {"type": kind, "message": "no"}

    with pytest.raises(CommandError, match="isn't set up correctly"):
        evaluate()

    assert not list(evaluate.folder.glob("results_*"))


def test_it_stops_without_a_key(evaluate, settings):
    settings.CARD_ID_API_KEY = ""

    with pytest.raises(CommandError, match="CARD_ID_API_KEY"):
        evaluate()


def test_only_the_building_cards_run_unless_asked():
    parser = command.Command().create_parser("manage.py", "evaluate_identification")

    options = parser.parse_args([])

    assert options.held_back is False
    assert options.model == "claude-sonnet-5-6"
    assert options.photo_set == "first"
