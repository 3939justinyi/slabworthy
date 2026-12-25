"""The whole report, on made-up photos. Claude and TCGdex are both faked."""

import io
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from cards.management.commands import evaluate_centering as centering_test
from cards.management.commands import evaluate_identification as naming_test
from cards.management.commands import evaluation_report as command
from evaluation import photo_sets

from .test_evaluate_centering import BORDERS, card_photo, write

pytestmark = pytest.mark.django_db

EVEN = (3.0, 3.0, 3.0, 3.0)  # 50 / 50 both ways, a better grade than in the photos
# (card, sleeve, group, hand measurements)
CARDS = [
    ("39", "yes", "build", BORDERS),
    ("43", "no", "build", BORDERS),
    ("45", "no", "build", EVEN),
    ("36", "yes", "held_back", BORDERS),
    ("44", "no", "held_back", BORDERS),
]
NIGHT = [f"IMG_{number}.jpg" for number in range(4001, 4045)]
# Where each card's front and back fall among them.
NIGHT_OF = {"43": NIGHT[0:2], "44": NIGHT[2:4], "45": NIGHT[4:6]}


@pytest.fixture(scope="module")
def photo():
    return card_photo()


@pytest.fixture
def made_up(tmp_path, monkeypatch, fake_claude, fake_tcgdex, photo):
    """A small evaluation. Holds what tests need to change or look at."""
    folder, first = tmp_path / "evaluation", tmp_path / "first"
    folder.mkdir()
    first.mkdir()
    monkeypatch.setattr(centering_test, "EVALUATION", folder)
    monkeypatch.setattr(centering_test, "PICTURES", tmp_path / "pictures")
    monkeypatch.setattr(naming_test, "EVALUATION", folder)
    monkeypatch.setitem(photo_sets.FOLDERS, "first", first)
    monkeypatch.setitem(photo_sets.FOLDERS, "night", tmp_path / "night")

    write(
        folder / "photos.csv",
        ["label", "front", "back", "front_top", "back_top"],
        [[c, f"{c}.jpg", f"{c}b.jpg", "up", "up"] for c, *_ in CARDS],
    )
    write(
        folder / "cards.csv",
        ["label", "sleeve", "tcgdex_id"],
        [[c, sleeve, "swsh3-136"] for c, sleeve, *_ in CARDS],
    )
    write(folder / "split.csv", ["label", "group"], [[c, g] for c, _, g, _ in CARDS])
    for name in ("measurements.csv", "measurements_back.csv"):
        write(
            folder / name,
            ["label", "round", "left_mm", "right_mm", "top_mm", "bottom_mm"],
            [[c, 1, *widths] for c, _, _, widths in CARDS],
        )
    for c, *_ in CARDS:
        (first / f"{c}.jpg").write_bytes(photo)
        (first / f"{c}b.jpg").write_bytes(photo)

    fake_tcgdex.responses["cards"] = [
        {"id": "swsh3-136", "localId": "136", "name": "Furret"}
    ]
    fake_tcgdex.responses["sets"] = [
        {"id": "swsh3", "name": "Darkness Ablaze", "cardCount": {"official": 189}}
    ]

    opened = []
    read_bytes = Path.read_bytes

    def noting_read(path):
        opened.append(path.name)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", noting_read)

    class MadeUp:
        evaluation = folder
        report = folder / "report_held_back.txt"
        claude = fake_claude

        def __init__(self):
            self.opened = opened

        def add_night(self, names=NIGHT):
            (tmp_path / "night").mkdir()
            for name in names:
                (tmp_path / "night" / name).write_bytes(photo)

        def save_naming(self, rows, photo_set="first"):
            write(
                naming_test.table_path("build", photo_set, command.MODEL),
                ["label", "sleeve", "right"],
                rows,
            )

        def run(self, **options):
            out = io.StringIO()
            call_command("evaluation_report", stdout=out, **options)
            return out.getvalue()

    return MadeUp()


def line(output, start):
    """The only line that starts with this, its runs of spaces closed up."""
    (found,) = [
        " ".join(row.split())
        for row in output.splitlines()
        if " ".join(row.split()).startswith(start)
    ]
    return found


def part(output, sleeved):
    not_sleeved, sleeves = output.split("\nSLEEVED")
    return sleeves if sleeved else not_sleeved


def test_the_building_report_uses_saved_naming_and_costs_nothing(made_up):
    made_up.save_naming([["39", "yes", "no"], ["43", "no", "yes"], ["45", "no", "no"]])

    output = made_up.run()

    assert made_up.claude.requests == []
    assert "The night photos aren't there yet." in output
    cards = part(output, sleeved=False)
    assert line(cards, "First fronts").startswith("First fronts 2 0 0 ")
    assert line(cards, "First backs").startswith("First backs 2 0 0 ")
    assert line(cards, "fronts:").endswith("from 4 ratios")
    assert line(cards, "First photos:") == "First photos: 1 of 2"
    sleeves = part(output, sleeved=True)
    assert line(sleeves, "First fronts").startswith("First fronts 1 0 0 ")
    assert "backs 1" not in sleeves
    assert line(sleeves, "First photos:") == "First photos: 0 of 1"
    # Only the building cards' photos, and never a sleeved card's back.
    assert sorted(made_up.opened) == ["39.jpg", "43.jpg", "43b.jpg", "45.jpg", "45b.jpg"]
    assert not made_up.report.exists()


def test_grades_are_compared_with_those_of_the_hand_measurements(made_up):
    output = made_up.run()

    # The photos are 67/33 across: PSA 7. Card 45 was "measured" as 50/50.
    assert line(output, "43 first").startswith("43 first 7 / 7 ")
    assert line(output, "45 first").startswith("45 first 7 / 10 ")
    totals = line(output, "First photos, same grade:")
    assert "PSA 1 of 2," in totals
    assert "(2 of 2 cards had both sides measured)" in totals


def test_it_says_so_when_naming_has_not_been_run(made_up):
    made_up.add_night()

    output = made_up.run()

    assert "evaluate_identification)" in output
    assert "evaluate_identification --set night)" in output
    assert made_up.claude.requests == []
    assert line(output, "Night fronts").startswith("Night fronts 2 0 0 ")
    assert line(output, "fronts:").endswith("from 8 ratios")
    assert "(first and night photos)" in output
    assert (made_up.evaluation / "results_night_build.csv").exists()
    assert (made_up.evaluation / "results_back_night_build.csv").exists()


def test_naming_saved_for_other_cards_is_not_used(made_up):
    made_up.save_naming([["43", "no", "yes"]])

    with pytest.raises(CommandError, match="isn't for these cards"):
        made_up.run()


def test_a_night_folder_without_44_photos_stops_before_any_photo(made_up):
    made_up.add_night(NIGHT[:-1])

    with pytest.raises(CommandError, match="exactly 44"):
        made_up.run()

    assert made_up.opened == []


def test_the_final_test_runs_once_on_both_sets_and_saves_everything(made_up):
    made_up.add_night()

    output = made_up.run(held_back=True)

    # Fronts of 36 and 44 in the first set, and of 44 at night.
    assert len(made_up.claude.requests) == 3
    assert sorted(made_up.opened) == sorted(
        ["36.jpg", "44.jpg", "44b.jpg", *NIGHT_OF["44"]]  # to check centering
        + ["36.jpg", "44.jpg", NIGHT_OF["44"][0]]  # to name them
    )
    assert output.startswith("Final accuracy test: held back cards, run ")
    assert line(part(output, sleeved=False), "Night photos:") == "Night photos: 1 of 1"
    assert made_up.report.read_text() in output
    saved = {path.name for path in made_up.evaluation.glob("results_*")}
    assert saved == {
        "results_held_back.csv",
        "results_back_held_back.csv",
        "results_night_held_back.csv",
        "results_back_night_held_back.csv",
        f"results_identify_held_back_{command.MODEL}.csv",
        f"results_identify_night_held_back_{command.MODEL}.csv",
    }

    made_up.opened.clear()
    again = made_up.run(held_back=True)

    assert made_up.report.read_text() in again
    assert "has been run" in again
    assert made_up.opened == []
    assert len(made_up.claude.requests) == 3


@pytest.mark.parametrize("missing", ["night photos", "a key"])
def test_the_final_test_checks_everything_before_opening_a_photo(
    made_up, settings, missing
):
    if missing == "a key":
        made_up.add_night()
        settings.CARD_ID_API_KEY = ""

    with pytest.raises(CommandError):
        made_up.run(held_back=True)

    assert made_up.opened == []
    assert not list(made_up.evaluation.glob("results_*"))


def test_nothing_is_saved_if_a_service_cannot_be_reached(made_up):
    made_up.add_night()
    made_up.claude.status = 529
    made_up.claude.error_body = {"type": "overloaded_error", "message": "busy"}

    with pytest.raises(CommandError, match="Nothing was saved"):
        made_up.run(held_back=True)

    assert not made_up.report.exists()
    assert not list(made_up.evaluation.glob("results_*"))


@pytest.mark.parametrize(
    "status, kind",
    [(401, "authentication_error"), (403, "permission_error"), (404, "not_found_error")],
)
def test_nothing_is_saved_or_shown_if_claude_turns_the_run_away(made_up, status, kind):
    made_up.add_night()
    made_up.claude.status = status
    made_up.claude.error_body = {"type": kind, "message": "no"}
    out = io.StringIO()

    with pytest.raises(CommandError, match="isn't set up correctly"):
        call_command("evaluation_report", held_back=True, stdout=out)

    assert out.getvalue() == ""
    assert not made_up.report.exists()
    assert not list(made_up.evaluation.glob("results_*"))


def test_the_error_range_covers_90_percent_of_the_errors():
    assert command.error_range([10, 9, 8, 7, 6, 5, 4, 3, 2, 1]) == 9
    assert command.error_range([0.5] * 8 + [2.0, 3.0]) == 2.0
    assert command.error_range([1.0, 2.0, 3.0]) == 3.0  # 2 of 3 is only 67%
