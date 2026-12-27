"""The highest grade a card can get at each company.

centering_ceilings() compares the ratios from a check with the limits in
CenteringStandard. highest_ceilings() then lowers that for the flaws the owner
says they can see, by the FlawRules. Neither is a predicted grade: it's the most
a grader could give. Nothing here reads or writes the database.
"""

from dataclasses import dataclass, replace
from decimal import Decimal

from .models import CLEAN, Card, FlawArea, GradingCompany
from .worth import a_grade

# The check is about 1 point off on average, so a limit of 50/50 is met by 52/48.
# No other limit is tighter than this, so no other limit is loosened.
EVEN_COUNTS_AS = 52

# These are printed with a thinner top border (about 42/58 top to bottom), so
# their fronts can't be judged that way.
THIN_TOP = (Card.Supertype.TRAINER, Card.Supertype.ENERGY)

# PSA also counts flaws: (grade, how many it allows). One flaw is left to its own
# rule. Two or more hold a card to a grade that allows that many.
PSA_FLAWS_ALLOWED = ((9, 1), (8, 2), (7, 3))
NUMBERS = {2: "two", 3: "three"}


@dataclass(frozen=True)
class Ceiling:
    """One company's highest grade for a card, and what holds it there."""

    company: str
    grade: Decimal | None  # None: under the lowest grade listed
    lowest: Decimal  # the lowest grade listed
    held_by: str  # empty when the card gets the highest grade listed

    def __str__(self):
        if self.grade is None:
            name = f"{self.company}: below {_grade(self.lowest)}"
        else:
            name = f"{self.company} {_grade(self.grade)}"
        held_by = self.held_by or "Centering allows the highest grade checked here."
        return f"{name}. {held_by}"


def centering_ceilings(front, back, supertype, standards):
    """A Ceiling for each company that has standards.

    front and back are the Centering of each side, and supertype is the Card's.
    """
    judge_top = supertype not in THIN_TOP
    ceilings = []
    for company in GradingCompany:
        ladder = sorted(
            (s for s in standards if s.company == company),
            key=lambda s: s.grade,
            reverse=True,
        )
        if not ladder:
            continue
        held_by = ""
        reached = None
        for standard in ladder:
            misses = _misses(standard, front, back, judge_top)
            if not misses:
                reached = standard.grade
                break
            # The limit missed by the most, on the lowest grade out of reach.
            worst = max(misses, key=lambda miss: miss[0])[1]
            held_by = f"{worst}."
        ceilings.append(
            Ceiling(company.label, reached, ladder[-1].grade, held_by)
        )
    return ceilings


def highest_ceilings(ceilings, answers, rules, standards):
    """centering_ceilings' answer, lowered by the flaws the owner picked.

    answers is {area: the picked answer or ""}, and rules every FlawRule. Each
    company gets the lowest of what its centering allows, what each flaw allows
    and, for PSA, what that many flaws allow. held_by says which of those it was,
    the first in that order if two come to the same grade.
    """
    flaws = [
        (area, answers[area])
        for area in FlawArea.values
        if answers.get(area) not in (None, "", CLEAN)
    ]
    by_flaw = {(rule.company, rule.area, rule.answer): rule for rule in rules}
    found = []
    for ceiling in ceilings:
        ladder = sorted(
            (s.grade for s in standards if s.company == ceiling.company),
            reverse=True,
        )
        # (the most this allows, why). None is below every grade listed.
        limits = [(ceiling.grade, ceiling.held_by)]
        for area, answer in flaws:
            rule = by_flaw.get((ceiling.company, area, answer))
            if rule:
                limits.append((rule.best_grade, rule.reason))
        if ceiling.company == GradingCompany.PSA and len(flaws) > 1:
            limits.append(_count_limit(len(flaws)))
        cap, why = min(limits, key=lambda limit: _height(limit[0]))
        # A rule may name a grade we don't list, which rounds down to one we do.
        reached = None
        if cap is not None:
            reached = next((grade for grade in ladder if grade <= cap), None)
        found.append(replace(ceiling, grade=reached, held_by=why))
    return found


def _count_limit(count):
    """(PSA's highest grade with this many flaws, why)."""
    grade = max(
        Decimal(grade) for grade, allowed in PSA_FLAWS_ALLOWED if allowed >= count
    )
    return grade, (
        f"{a_grade(grade).capitalize()} is as high as PSA goes with "
        f"{NUMBERS[count]} flaws."
    )


def _height(grade):
    """A grade for comparing, with below every grade listed as the lowest."""
    return Decimal(0) if grade is None else grade


def _misses(standard, front, back, judge_top):
    """(points over, why) for each of a grade's limits the card doesn't meet."""
    grade = a_grade(standard.grade)
    front_ratios = {"left to right": _shown(front.left_right)}
    if judge_top:
        front_ratios["top to bottom"] = _shown(front.top_bottom)
    sides = [
        ("Front", front_ratios, standard.front_limit),
        (
            "Back",
            {
                "left to right": _shown(back.left_right),
                "top to bottom": _shown(back.top_bottom),
            },
            standard.back_limit,
        ),
    ]
    misses = [
        (
            ratio - float(limit),
            f"{side} {way} is {ratio_pair(ratio)}, and {grade} needs {ratio_pair(limit)}",
        )
        for side, ratios, limit in sides
        for way, ratio in ratios.items()
        if ratio > float(limit)
    ]

    one_way = standard.front_one_way_limit
    # With only left to right to go on, top to bottom may be the even one.
    if one_way is not None and judge_top:
        allowed = max(float(one_way), EVEN_COUNTS_AS)
        best = min(front_ratios.values())
        if best > allowed:
            both = " and ".join(
                f"{ratio_pair(ratio)} {way}" for way, ratio in front_ratios.items()
            )
            misses.append(
                (
                    best - allowed,
                    f"Front is {both}, and {grade} needs one of them "
                    f"at {ratio_pair(one_way)}",
                )
            )
    return misses


def _shown(ratio):
    """A ratio to the one decimal it's shown with, so the verdict matches it."""
    return round(ratio, 1)


def ratio_pair(larger):
    """55 as "55/45", and 57.3 as "57.3/42.7"."""
    larger = float(larger)
    return f"{larger:g}/{round(100 - larger, 1):g}"


def _grade(grade):
    """10.0 as "10", and 9.5 as "9.5"."""
    return f"{grade.normalize():f}"
