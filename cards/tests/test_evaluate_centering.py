"""The accuracy test, run on synthetic photos. No real photo is read here."""

import csv
import io

import numpy as np
import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from PIL import Image

from cards.management.commands import evaluate_centering as command

from .test_centering import FRAME_GREEN, YELLOW, draw_card, jpeg, photograph

BORDERS = (2.0, 4.0, 3.5, 2.5)  # 33.3 / 66.7 across, 58.3 / 41.7 down
# Quarter turns, counterclockwise, that point the card's top each way.
TURNS = {"up": 0, "left": 1, "down": 2, "right": -1}


def card_photo(card_top="up", angle=3):
    photo = photograph(draw_card(YELLOW, FRAME_GREEN, BORDERS), angle=angle)
    pixels = np.asarray(Image.open(io.BytesIO(photo)))
    return jpeg(np.rot90(pixels, TURNS[card_top]).copy())


@pytest.fixture(scope="module")
def upright():
    return card_photo()


def write(path, header, rows):
    with open(path, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(rows)


def card(label, photo, group="build", sleeve="no", top="up", looks=(BORDERS,)):
    return {
        "label": label, "photo": photo, "group": group,
        "sleeve": sleeve, "top": top, "looks": looks,
    }  # fmt: skip


@pytest.fixture
def evaluate(tmp_path, monkeypatch):
    """Lay out a small evaluation of synthetic cards and run the command."""
    folder, photos = tmp_path / "evaluation", tmp_path / "photos"
    folder.mkdir()
    photos.mkdir()
    monkeypatch.setattr(command, "EVALUATION", folder)
    monkeypatch.setattr(command, "PICTURES", tmp_path / "pictures")

    def run(*cards):
        write(
            folder / "photos.csv",
            ["label", "front", "back", "front_top", "back_top"],
            [[c["label"], f"{c['label']}.jpg", "", c["top"], "up"] for c in cards],
        )
        write(
            folder / "cards.csv",
            ["label", "sleeve"],
            [[c["label"], c["sleeve"]] for c in cards],
        )
        write(
            folder / "split.csv",
            ["label", "group"],
            [[c["label"], c["group"]] for c in cards],
        )
        write(
            folder / "measurements.csv",
            ["label", "round", "left_mm", "right_mm", "top_mm", "bottom_mm"],
            [
                [c["label"], number, *widths]
                for c in cards
                for number, widths in enumerate(c["looks"], 1)
            ],
        )
        for c in cards:
            if c["photo"]:
                (photos / f"{c['label']}.jpg").write_bytes(c["photo"])
        out = io.StringIO()
        call_command("evaluate_centering", photos=photos, stdout=out)
        return out.getvalue()

    run.folder, run.pictures = folder, tmp_path / "pictures"
    return run


def table(evaluate):
    with open(evaluate.folder / "results_build.csv", newline="") as file:
        return {row["label"]: row for row in csv.DictReader(file)}


# Both tilts, because on a sideways card they change which end the check calls top.
@pytest.mark.parametrize(
    "top, angle",
    [("up", 3), ("down", 3), ("right", 3), ("right", -3), ("left", 3), ("left", -3)],
)
def test_the_sides_match_however_the_card_lay(evaluate, top, angle):
    evaluate(card("1", card_photo(top, angle), top=top))

    row = table(evaluate)["1"]
    assert row["my_left_right"] == "33.3 / 66.7"
    assert row["my_top_bottom"] == "58.3 / 41.7"
    assert float(row["left_right_off"]) <= 1
    assert float(row["top_bottom_off"]) <= 1


def test_held_back_cards_are_never_opened(evaluate, upright):
    # Card 2 is held back and has no photo file, so opening it would fail.
    output = evaluate(card("1", upright), card("2", None, group="held_back"))

    assert list(table(evaluate)) == ["1"]
    assert [p.name for p in evaluate.pictures.iterdir()] == ["1_front.jpg"]
    assert "Not sleeved (1 cards): 1 measured, 0 refused" in output
    assert not (evaluate.folder / "results_held_back.csv").exists()
    assert command.cards_in("held_back") == ["2"]


def test_only_the_building_cards_run_unless_asked():
    parser = command.Command().create_parser("manage.py", "evaluate_centering")

    options = parser.parse_args([])

    assert options.held_back is False
    assert options.photos.parts[-2:] == ("Pokemon", "Photos taken on Iphone")


def test_two_looks_are_averaged(evaluate, upright):
    # Left and right average to 2.0 and 4.0.
    looks = ((1.8, 4.2, 3.5, 2.5), (2.2, 3.8, 3.5, 2.5))

    evaluate(card("1", upright, looks=looks))

    assert table(evaluate)["1"]["my_left_right"] == "33.3 / 66.7"


def test_sleeved_cards_and_refusals_are_counted_apart(evaluate, upright):
    blank = jpeg(np.full((800, 600, 3), 40, np.uint8))
    wrong = (3.0, 3.0, 3.5, 2.5)  # 50 / 50 across, well off what's in the photo

    output = evaluate(
        card("1", upright),
        card("2", upright, looks=(wrong,)),
        card("3", blank, sleeve="yes"),
    )

    assert "3     yes    refused: No card found" in output
    assert "Not sleeved (2 cards): 2 measured, 0 refused" in output
    assert "within 2 points: 3 of 4 ratios (75%)" in output
    assert "Sleeved (1 cards): 0 measured, 1 refused" in output
    assert table(evaluate)["3"]["problem"].startswith("No card found")
    assert table(evaluate)["3"]["app_left_right"] == ""


def test_a_file_the_page_would_turn_away_is_refused(evaluate):
    out = io.BytesIO()
    Image.new("RGB", (600, 800)).save(out, "PNG")

    output = evaluate(card("1", out.getvalue()))

    assert "refused: Only JPEG photos can be checked." in output


def test_a_shape_that_cannot_be_the_card_is_not_scored(
    evaluate, upright, monkeypatch
):
    monkeypatch.setattr(command, "facing", lambda corners: "right")

    output = evaluate(card("1", upright))

    assert "1 cards): 0 measured, 0 refused, 1 the wrong shape" in output
    assert table(evaluate)["1"]["left_right_off"] == ""


def test_a_missing_photo_stops_before_anything_is_written(evaluate, upright):
    with pytest.raises(CommandError, match="2.jpg"):
        evaluate(card("1", upright), card("2", None))

    assert not (evaluate.folder / "results_build.csv").exists()


def test_the_committed_table_holds_building_cards_only():
    path = settings.BASE_DIR / "evaluation" / "results_build.csv"
    if not path.exists():
        pytest.skip("not run yet")

    with open(path, newline="") as file:
        labels = [row["label"] for row in csv.DictReader(file)]

    assert labels == command.cards_in("build")
