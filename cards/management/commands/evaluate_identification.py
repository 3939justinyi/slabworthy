"""Test naming a card from its front photo against evaluation/cards.csv.

Each photo is read by Claude and looked up on TCGdex, and the best match is
compared with the card's tcgdex_id. --set night runs the photos taken at night.
Only the building cards in evaluation/split.csv run, unless --held-back is
given. Each run costs money. The table goes to
evaluation/results_identify_build_MODEL.csv, or
results_identify_night_build_MODEL.csv for the night set.
"""

import csv
import time
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean

from django.core.management.base import BaseCommand, CommandError

from cards import claude, identify, tcgdex
from evaluation import photo_sets

from .evaluate_centering import EVALUATION, cards_in, read_csv

READ_FIELDS = ["name", "number", "set_size", "set_code", "stamp"]
YES_NO_FIELDS = ["is_pokemon_card", "in_english"]
COLUMNS = ["label", "sleeve", "expected", *READ_FIELDS, *YES_NO_FIELDS]
COLUMNS += ["best_match", "right", "in_list", "matches", "seconds", "cost_usd"]
COLUMNS += ["problem"]


@dataclass
class Outcome:
    """What came back for one card."""

    label: str
    sleeved: bool
    expected: str  # the card's tcgdex_id
    reading: claude.CardReading | None = None
    matches: list = field(default_factory=list)  # tcgdex_ids, best first
    seconds: float = 0  # from the photo to the matches
    cost: float | None = None  # US dollars; unknown if the call failed
    problem: str = ""
    unreachable: bool = False  # Claude or TCGdex didn't answer

    @property
    def best(self):
        return self.matches[0] if self.matches else ""

    @property
    def right(self):
        return self.best == self.expected

    @property
    def in_list(self):
        return self.expected in self.matches


def find_with_retries(reading):
    """find_matches, tried again after a wait because TCGdex sometimes fails.

    Claude isn't asked again, so a retry costs nothing.
    """
    for attempt in range(1, tcgdex.ATTEMPTS + 1):
        try:
            return identify.find_matches(reading)
        except tcgdex.TCGdexError:
            if attempt == tcgdex.ATTEMPTS:
                raise
            time.sleep(2 * attempt)


def run(outcome, photo_bytes, model):
    """Name one card, filling in the outcome."""
    started = time.perf_counter()
    try:
        read = claude.read_card(photo_bytes, model)
        outcome.reading = read.reading
        outcome.cost = read.cost(model)
        outcome.matches = [card["id"] for card in find_with_retries(read.reading)]
    except (claude.NotSetUp, claude.AccessDenied, claude.SpendLimitReached) as error:
        raise CommandError(str(error))  # every other card would fail too
    except claude.CardReaderError as error:
        outcome.problem = str(error)
        outcome.unreachable = isinstance(error, (claude.Busy, claude.TimedOut))
    except tcgdex.TCGdexError:
        outcome.problem = "TCGdex couldn't be reached."
        outcome.unreachable = True
    outcome.seconds = time.perf_counter() - started
    return outcome


def write_table(path, outcomes):
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, COLUMNS, lineterminator="\n")
        writer.writeheader()
        for outcome in outcomes:
            row = {
                "label": outcome.label,
                "sleeve": "yes" if outcome.sleeved else "no",
                "expected": outcome.expected,
                "best_match": outcome.best,
                "right": "yes" if outcome.right else "no",
                "in_list": "yes" if outcome.in_list else "no",
                "matches": " ".join(outcome.matches),
                "seconds": f"{outcome.seconds:.1f}",
                "cost_usd": "" if outcome.cost is None else f"{outcome.cost:.5f}",
                "problem": outcome.problem,
            }
            if outcome.reading:
                for name in READ_FIELDS:
                    row[name] = getattr(outcome.reading, name)
                for name in YES_NO_FIELDS:
                    row[name] = "yes" if getattr(outcome.reading, name) else "no"
            writer.writerow(row)


def table_lines(outcomes):
    yield (
        f"{'Card':6}{'Read':38}{'Best match':17}{'Right':7}{'Seconds':>7}  {'Cost':>8}"
    )
    for outcome in outcomes:
        r = outcome.reading
        if r:
            read = f"{r.name or '(no name)'} {r.number or '?'}"
            if r.set_size:
                read += f"/{r.set_size}"
            read = " ".join(filter(None, [read, r.set_code, r.stamp]))
            if not r.is_pokemon_card:
                read += " (not a card)"
            if not r.in_english:
                read += " (not English)"
        else:
            read = f"failed: {outcome.problem}"
        cost = "" if outcome.cost is None else f"${outcome.cost:.5f}"
        yield (
            f"{outcome.label:6}{read:37} {outcome.best or 'none':17}"
            f"{'yes' if outcome.right else 'NO':7}{outcome.seconds:7.1f}  {cost:>8}"
        )


def summary_lines(model, outcomes):
    count = len(outcomes)
    yield f"{model}, {count} cards"
    yield f"  best match right: {sum(o.right for o in outcomes)} of {count}"
    yield f"  right card in the list: {sum(o.in_list for o in outcomes)} of {count}"
    yield f"  average time: {mean(o.seconds for o in outcomes):.1f} seconds"
    costs = [o.cost for o in outcomes if o.cost is not None]
    if costs:
        yield f"  average cost: ${mean(costs):.5f}, ${sum(costs):.4f} in all"


def plan(group, photo_set, folder):
    """(Outcome, photo's path) for each card to name. Opens no photo."""
    try:
        names = photo_sets.photo_list(photo_set, folder, EVALUATION)
    except ValueError as problem:
        raise CommandError(str(problem))
    cards = {r["label"]: r for r in read_csv(EVALUATION / "cards.csv")}
    labels = photo_sets.in_set(photo_set, cards_in(group))
    # Only these cards' files are ever opened.
    missing = [
        names[label]["front"]
        for label in labels
        if not (folder / names[label]["front"]).is_file()
    ]
    if missing:
        raise CommandError(f"Not in {folder}: {', '.join(missing)}.")
    return [
        (
            Outcome(label, cards[label]["sleeve"] == "yes", cards[label]["tcgdex_id"]),
            folder / names[label]["front"],
        )
        for label in labels
    ]


def name_cards(jobs, model):
    return [run(outcome, path.read_bytes(), model) for outcome, path in jobs]


def table_path(group, photo_set, model):
    tag = photo_sets.tag(photo_set, group)
    return EVALUATION / f"results_identify_{tag}_{model}.csv"


class Command(BaseCommand):
    help = "Test naming cards from their front photos. Each run costs money."

    def add_arguments(self, parser):
        parser.add_argument(
            "--model",
            choices=sorted(claude.PRICES),
            default=claude.DEFAULT_MODEL,
            help="which Claude model reads the cards",
        )
        parser.add_argument(
            "--set",
            dest="photo_set",
            choices=tuple(photo_sets.FOLDERS),
            default="first",
            help="which set of photos to name",
        )
        parser.add_argument(
            "--photos", type=Path, help="the folder of phone photos, if moved"
        )
        parser.add_argument(
            "--held-back",
            action="store_true",
            help="run the held back cards instead of the building cards",
        )

    def handle(self, *args, model, photos, photo_set, held_back, **options):
        if not claude.is_set_up():
            raise CommandError("Set CARD_ID_API_KEY first.")
        group = "held_back" if held_back else "build"
        folder = photos or photo_sets.FOLDERS[photo_set]
        outcomes = name_cards(plan(group, photo_set, folder), model)

        table = table_path(group, photo_set, model)
        write_table(table, outcomes)
        for line in table_lines(outcomes):
            self.stdout.write(line)
        self.stdout.write("")
        for line in summary_lines(model, outcomes):
            self.stdout.write(line)
        self.stdout.write(f"\nTable: {table}")
