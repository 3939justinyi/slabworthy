"""Test the centering check against the hand measurements.

Each photo of one side, the fronts unless --side back, goes through the upload
page's own code, exactly as it was saved, and the check's ratios are compared
with the hand-measured ones. Only the building cards in evaluation/split.csv
run, unless --held-back is given. The table goes to evaluation/results_build.csv
or results_back_build.csv, and the pictures with lines on them to
centering_debug/evaluation/. Sleeved cards' backs are left out: they weren't
measured, and the check refuses them.
"""

import base64
import csv
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError

from cards import photo_check
from cards.forms import PhotoForm
from evaluation.sides import facing, real_sides

EVALUATION = settings.BASE_DIR / "evaluation"
PICTURES = settings.BASE_DIR / "centering_debug" / "evaluation"
PHOTOS = Path.home() / "Desktop/Pokemon/Photos taken on Iphone"
CLOSE = 2  # points: how near a ratio has to be to count as close
SIDES = ("left", "right", "top", "bottom")
AXES = {"left_right": ("left", "right"), "top_bottom": ("top", "bottom")}
COLUMNS = ["label", "sleeve"]
for axis in AXES:
    COLUMNS += [f"app_{axis}", f"my_{axis}", f"{axis}_off"]
COLUMNS += ["problem"]
# Where each side's hand measurements are, and what its results file is called.
MEASUREMENTS = {"front": "measurements.csv", "back": "measurements_back.csv"}
RESULTS = {"front": "results_{}.csv", "back": "results_back_{}.csv"}


@dataclass
class Outcome:
    """What the check made of one card."""

    label: str
    sleeved: bool
    mine: dict  # {side: mm}, measured by hand
    app: dict | None = None  # the check's widths, on the card's real sides
    refused: str = ""  # the reason the upload page would give
    wrong_shape: str = ""  # measured something that can't be the card

    def off(self, axis):
        """How far the check's ratio is from the hand-measured one, in points."""
        a, b = AXES[axis]
        return round(abs(share(self.app, a, b) - share(self.mine, a, b)), 1)


def share(widths, a, b):
    """The first side's share of the pair, to the one decimal the app shows."""
    return round(100 * widths[a] / (widths[a] + widths[b]), 1)


def ratio(widths, axis):
    first = share(widths, *AXES[axis])
    return f"{first:.1f} / {100 - first:.1f}"


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def cards_in(group):
    """The card numbers on one side of the split: "build" or "held_back"."""
    rows = read_csv(EVALUATION / "split.csv")
    return [row["label"] for row in rows if row["group"] == group]


def hand_widths(label, measurements):
    """One card's border widths, averaged if it was measured twice."""
    looks = [r for r in measurements if r["label"] == label and r["left_mm"]]
    if not looks:
        raise CommandError(f"Card {label} has no hand measurement.")
    return {side: mean(float(r[f"{side}_mm"]) for r in looks) for side in SIDES}


def upload(name, data, side):
    """What the upload page does with this file."""
    form = PhotoForm({}, {"photo": SimpleUploadedFile(name, data, "image/jpeg")})
    if not form.is_valid():
        return photo_check.Result(refusal=form.errors["photo"][0])
    return photo_check.check(form.cleaned_data["photo"], side)


def judge(outcome, result, card_top):
    """Fill in what the check found, matched to the card's real sides."""
    if not result.found:
        outcome.refused = result.refusal
        return outcome
    widths = {side: getattr(result.found, side) for side in SIDES}
    try:
        outcome.app = real_sides(widths, card_top, facing(result.corners))
    except ValueError as problem:
        outcome.wrong_shape = str(problem)
    return outcome


def save_picture(label, side, result):
    path = PICTURES / f"{label}_{side}.jpg"
    path.unlink(missing_ok=True)  # don't leave an earlier run's picture
    if result.picture:
        path.write_bytes(base64.b64decode(result.picture.split(",", 1)[1]))


def write_table(path, outcomes):
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, COLUMNS, lineterminator="\n")
        writer.writeheader()
        for outcome in outcomes:
            row = {"label": outcome.label, "sleeve": "yes" if outcome.sleeved else "no"}
            row["problem"] = outcome.refused or outcome.wrong_shape
            for axis in AXES:
                row[f"my_{axis}"] = ratio(outcome.mine, axis)
                if outcome.app:
                    row[f"app_{axis}"] = ratio(outcome.app, axis)
                    row[f"{axis}_off"] = f"{outcome.off(axis):.1f}"
            writer.writerow(row)


def table_lines(outcomes):
    yield f"{'':13}{'Left to right':36}Top to bottom"
    heading = f"{'app':13}{'mine':13}{'off':>4}      "
    yield f"{'Card':6}{'Sleeve':7}{heading}{heading}".rstrip()
    for outcome in outcomes:
        start = f"{outcome.label:6}{'yes' if outcome.sleeved else '':7}"
        if outcome.refused:
            yield f"{start}refused: {outcome.refused}"
        elif outcome.wrong_shape:
            yield f"{start}wrong shape: {outcome.wrong_shape}"
        else:
            cells = (
                f"{ratio(outcome.app, axis):13}{ratio(outcome.mine, axis):13}"
                f"{outcome.off(axis):4.1f}      "
                for axis in AXES
            )
            yield (start + "".join(cells)).rstrip()


def summary_lines(name, outcomes):
    measured = [o for o in outcomes if o.app]
    counts = f"{len(measured)} measured, {sum(bool(o.refused) for o in outcomes)} refused"
    wrong = sum(bool(o.wrong_shape) for o in outcomes)
    if wrong:
        counts += f", {wrong} the wrong shape"
    yield f"{name} ({len(outcomes)} cards): {counts}"
    errors = [o.off(axis) for o in measured for axis in AXES]
    if errors:
        close = sum(error <= CLOSE for error in errors)
        yield f"  error: {mean(errors):.1f} points on average, {max(errors):.1f} at most"
        yield (
            f"  within {CLOSE} points: {close} of {len(errors)} ratios "
            f"({100 * close / len(errors):.0f}%)"
        )


class Command(BaseCommand):
    help = "Test the centering check on the evaluation photos."

    def add_arguments(self, parser):
        parser.add_argument(
            "--side",
            choices=("front", "back"),
            default="front",
            help="which side of the cards to test",
        )
        parser.add_argument(
            "--photos", type=Path, default=PHOTOS, help="the folder of phone photos"
        )
        parser.add_argument(
            "--held-back",
            action="store_true",
            help="run the held back cards instead of the building cards",
        )

    def handle(self, *args, photos, held_back, side, **options):
        group = "held_back" if held_back else "build"
        labels = cards_in(group)
        # Only these cards' files are ever opened.
        names = {r["label"]: r for r in read_csv(EVALUATION / "photos.csv")}
        sleeves = {r["label"]: r["sleeve"] for r in read_csv(EVALUATION / "cards.csv")}
        left_out = []
        if side == "back":
            left_out = [label for label in labels if sleeves[label] == "yes"]
            labels = [label for label in labels if label not in left_out]
        measurements_path = EVALUATION / MEASUREMENTS[side]
        if not measurements_path.is_file():
            raise CommandError(f"No hand measurements yet: {measurements_path}.")
        measurements = read_csv(measurements_path)
        mine = {label: hand_widths(label, measurements) for label in labels}
        missing = [
            names[label][side]
            for label in labels
            if not (photos / names[label][side]).is_file()
        ]
        if missing:
            raise CommandError(f"Not in {photos}: {', '.join(missing)}.")

        PICTURES.mkdir(parents=True, exist_ok=True)
        outcomes = []
        for label in labels:
            name = names[label][side]
            result = upload(name, (photos / name).read_bytes(), side)
            save_picture(label, side, result)
            outcome = Outcome(label, sleeves[label] == "yes", mine[label])
            outcomes.append(judge(outcome, result, names[label][f"{side}_top"]))

        table = EVALUATION / RESULTS[side].format(group)
        write_table(table, outcomes)
        for line in table_lines(outcomes):
            self.stdout.write(line)
        self.stdout.write("")
        for name, sleeved in (("Not sleeved", False), ("Sleeved", True)):
            if sleeved and side == "back":
                continue
            for line in summary_lines(
                name, [o for o in outcomes if o.sleeved == sleeved]
            ):
                self.stdout.write(line)
        if left_out:
            self.stdout.write(f"Sleeved, backs not tested: {', '.join(left_out)}")
        self.stdout.write(f"\nTable: {table}\nPictures: {PICTURES}")
