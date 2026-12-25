"""Print the whole accuracy report: centering, grades and naming.

    python manage.py evaluation_report              the building cards
    python manage.py evaluation_report --held-back  the final test

On the building cards it checks the centering of whichever photo sets are there
and takes naming from the results evaluate_identification saved, so it costs
nothing. The final test needs both sets and names the held back cards too, which
costs money. It runs once: the report is saved to evaluation/report_held_back.txt,
and after that the command only prints it. The rules are in evaluation/notes.md.
"""

import datetime
from statistics import mean

from django.core.management.base import BaseCommand, CommandError

from cards import claude, queries
from cards.centering import Centering
from cards.grading import centering_ceilings
from cards.models import Card, GradingCompany
from evaluation import photo_sets

from . import evaluate_centering as centering_test
from . import evaluate_identification as naming_test

GROUPS = {"build": "building cards", "held_back": "held back cards"}
SET_NAMES = {"first": "First", "night": "Night"}
SIDE_NAMES = {"front": "fronts", "back": "backs"}
COVERS = 90  # percent of the errors that fall within the error range
MODEL = claude.DEFAULT_MODEL


def errors_of(outcomes):
    """Every measured ratio's distance from the hand measurement, in points."""
    return [o.off(axis) for o in outcomes if o.app for axis in centering_test.AXES]


def error_range(errors):
    """The smallest of the errors that COVERS percent of them are no bigger than."""
    needed = -(-COVERS * len(errors) // 100)  # rounded up
    return sorted(errors)[needed - 1]


def centering_lines(centering, sleeved):
    """One row for each set and side. centering is {(set, side): outcomes}."""
    yield (
        f"  {'Photos':15}{'Tried':>5}{'Refused':>9}{'Wrong shape':>13}"
        f"{'Average':>9}{'Largest':>9}   Within {centering_test.CLOSE} points"
    )
    for (photo_set, side), outcomes in centering.items():
        cards = [o for o in outcomes if o.sleeved == sleeved]
        if not cards:
            continue
        row = (
            f"  {f'{SET_NAMES[photo_set]} {SIDE_NAMES[side]}':15}{len(cards):>5}"
            f"{sum(bool(o.refused) for o in cards):>9}"
            f"{sum(bool(o.wrong_shape) for o in cards):>13}"
        )
        errors = errors_of(cards)
        if errors:
            close = sum(error <= centering_test.CLOSE for error in errors)
            row += (
                f"{mean(errors):>9.1f}{max(errors):>9.1f}   {close} of {len(errors)} "
                f"ratios ({100 * close / len(errors):.0f}%)"
            )
        else:
            row += f"{'-':>9}{'-':>9}   no ratios"
        yield row


def range_lines(centering):
    """The error range of the unsleeved fronts and backs, all sets together."""
    sets = " and ".join(dict.fromkeys(SET_NAMES[s].lower() for s, _ in centering))
    yield (
        f"Error range: {COVERS}% of the errors are this size or less "
        f"({sets} photos)"
    )
    for side, name in SIDE_NAMES.items():
        errors = []
        for (_, of_side), outcomes in centering.items():
            if of_side == side:
                errors += errors_of([o for o in outcomes if not o.sleeved])
        if errors:
            yield f"  {name}: {error_range(errors):.1f} points, from {len(errors)} ratios"
        else:
            yield f"  {name}: no ratios"


def ceilings(front, back, standards):
    """{company: highest grade} for one card's border widths, as the app has it."""
    # All the evaluation cards are Pokémon, so top to bottom counts on fronts.
    found = centering_ceilings(
        Centering(**front), Centering(**back), Card.Supertype.POKEMON, standards
    )
    return {ceiling.company: ceiling.grade for ceiling in found}


def grade_lines(centering, standards):
    """The app's grades beside those of the hand measurements, card by card."""
    companies = [company.label for company in GradingCompany]
    yield "Grade agreement: the highest grade centering allows, app's / mine"
    yield "  " + f"{'Card':6}{'Photos':8}" + "".join(f"{c:15}" for c in companies).rstrip()
    totals = []
    for photo_set in dict.fromkeys(s for s, _ in centering):
        fronts, backs = (
            {o.label: o for o in centering[photo_set, side] if not o.sleeved}
            for side in SIDE_NAMES
        )
        both = [
            label
            for label, front in fronts.items()
            if front.app and label in backs and backs[label].app
        ]
        same = dict.fromkeys(companies, 0)
        for label in both:
            front, back = fronts[label], backs[label]
            app = ceilings(front.app, back.app, standards)
            mine = ceilings(front.mine, back.mine, standards)
            row = f"  {label:6}{SET_NAMES[photo_set].lower():8}"
            for company in companies:
                same[company] += app[company] == mine[company]
                row += f"{f'{_grade(app[company])} / {_grade(mine[company])}':15}"
            yield row.rstrip()
        counts = ", ".join(f"{c} {same[c]} of {len(both)}" for c in companies)
        totals.append(
            f"  {SET_NAMES[photo_set]} photos, same grade: {counts} "
            f"({len(both)} of {len(fronts)} cards had both sides measured)"
        )
    yield from totals


def _grade(grade):
    return "under" if grade is None else f"{grade.normalize():f}"


def naming_lines(naming, sleeved):
    """naming is {set: [(sleeved, right)], or why there are no results}."""
    yield f"Best matches right ({MODEL})"
    for photo_set, results in naming.items():
        if isinstance(results, str):
            yield f"  {SET_NAMES[photo_set]} photos: {results}"
            continue
        cards = [right for is_sleeved, right in results if is_sleeved == sleeved]
        if cards:
            yield f"  {SET_NAMES[photo_set]} photos: {sum(cards)} of {len(cards)}"


def report_lines(title, centering, naming, standards):
    yield title
    yield "Errors are how far the check's ratio is from the hand-measured one, in points."
    checked = max(standard.date_checked for standard in standards)
    yield f"Grade limits are the app's own, last checked {checked}."
    yield ""
    yield "NOT SLEEVED"
    yield ""
    yield "Centering"
    yield from centering_lines(centering, sleeved=False)
    yield ""
    yield from range_lines(centering)
    yield ""
    yield from grade_lines(centering, standards)
    yield ""
    yield from naming_lines(naming, sleeved=False)
    yield ""
    yield "SLEEVED (fronts only: their backs aren't tested, so there are no grades)"
    yield ""
    yield "Centering"
    fronts = {key: value for key, value in centering.items() if key[1] == "front"}
    yield from centering_lines(fronts, sleeved=True)
    yield ""
    yield from naming_lines(
        {s: r for s, r in naming.items() if not isinstance(r, str)}, sleeved=True
    )


def saved_naming(group, photo_set):
    """[(sleeved, right)] from evaluate_identification's table, or why not."""
    path = naming_test.table_path(group, photo_set, MODEL)
    if not path.is_file():
        option = "" if photo_set == "first" else f" --set {photo_set}"
        return f"not run yet (python manage.py evaluate_identification{option})"
    rows = centering_test.read_csv(path)
    cards = photo_sets.in_set(photo_set, centering_test.cards_in(group))
    if [row["label"] for row in rows] != cards:
        raise CommandError(f"{path.name} isn't for these cards. Run naming again.")
    return [(row["sleeve"] == "yes", row["right"] == "yes") for row in rows]


def plan_centering(group, sets):
    """{(set, side): jobs}, after checking everything each one needs."""
    return {
        (photo_set, side): centering_test.plan(
            side, group, photo_set, photo_sets.FOLDERS[photo_set]
        )[0]
        for photo_set in sets
        for side in SIDE_NAMES
    }


def run_centering(plans):
    return {
        (photo_set, side): centering_test.run_jobs(side, photo_set, jobs)
        for (photo_set, side), jobs in plans.items()
    }


def save_centering(group, centering):
    for (photo_set, side), outcomes in centering.items():
        path = centering_test.table_path(side, group, photo_set)
        centering_test.write_table(path, outcomes)


class Command(BaseCommand):
    help = "Print the accuracy report. --held-back is the final test, run once."

    def add_arguments(self, parser):
        parser.add_argument(
            "--held-back",
            action="store_true",
            help="the final test, on the held back cards with both sets of photos",
        )

    def handle(self, *args, held_back, **options):
        saved = centering_test.EVALUATION / "report_held_back.txt"
        if held_back and saved.is_file():
            self.stdout.write("The final test has been run. This is its saved report.\n")
            self.stdout.write(saved.read_text(encoding="utf-8"))
            return
        standards = queries.centering_standards()
        if not standards:
            raise CommandError("No grade limits. Run python manage.py migrate first.")
        if held_back:
            self._final_test(saved, standards)
        else:
            self._building_report(standards)

    def _building_report(self, standards):
        group = "build"
        sets = ["first"]
        if photo_sets.FOLDERS["night"].is_dir():
            sets.append("night")
        else:
            self.stdout.write("The night photos aren't there yet.\n")
        naming = {photo_set: saved_naming(group, photo_set) for photo_set in sets}
        centering = run_centering(plan_centering(group, sets))
        save_centering(group, centering)
        title = f"Accuracy report: {GROUPS[group]}"
        for line in report_lines(title, centering, naming, standards):
            self.stdout.write(line)

    def _final_test(self, saved, standards):
        group = "held_back"
        if not claude.is_set_up():
            raise CommandError("Set CARD_ID_API_KEY first.")
        sets = list(photo_sets.FOLDERS)
        # Everything is checked before any photo is opened.
        plans = plan_centering(group, sets)
        naming_plans = {
            photo_set: naming_test.plan(group, photo_set, photo_sets.FOLDERS[photo_set])
            for photo_set in sets
        }

        centering = run_centering(plans)
        named = {}
        for photo_set, jobs in naming_plans.items():
            named[photo_set] = naming_test.name_cards(jobs, MODEL)
            failed = [o for o in named[photo_set] if o.unreachable]
            if failed:
                raise CommandError(
                    f"{failed[0].problem} Nothing was saved or shown, so run the "
                    "final test again."
                )
        naming = {
            photo_set: [(o.sleeved, o.right) for o in outcomes]
            for photo_set, outcomes in named.items()
        }
        title = f"Final accuracy test: {GROUPS[group]}, run {datetime.date.today()}"
        report = "\n".join(report_lines(title, centering, naming, standards)) + "\n"

        save_centering(group, centering)
        for photo_set, outcomes in named.items():
            path = naming_test.table_path(group, photo_set, MODEL)
            naming_test.write_table(path, outcomes)
        saved.write_text(report, encoding="utf-8")
        self.stdout.write(report)
        self.stdout.write(f"Saved to {saved}")
