"""The highest grade a card's centering allows at each company.

centering_ceilings() compares the ratios from a check with the limits in
CenteringStandard. It covers centering only, so it isn't a predicted grade:
corners, edges and surface count too. Nothing here reads or writes the database.
"""

from dataclasses import dataclass
from decimal import Decimal

from .models import Card, GradingCompany

# The check is about 1 point off on average, so a limit of 50/50 is met by 52/48.
# No other limit is tighter than this, so no other limit is loosened.
EVEN_COUNTS_AS = 52

# These are printed with a thinner top border (about 42/58 top to bottom), so
# their fronts can't be judged that way.
THIN_TOP = (Card.Supertype.TRAINER, Card.Supertype.ENERGY)


@dataclass(frozen=True)
class Ceiling:
    """One company's highest grade for a card, and what keeps it from the next."""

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


def _misses(standard, front, back, judge_top):
    """(points over, why) for each of a grade's limits the card doesn't meet."""
    grade = _a(standard.grade)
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
            f"{side} {way} is {_pair(ratio)}, and {grade} needs {_pair(limit)}",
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
                f"{_pair(ratio)} {way}" for way, ratio in front_ratios.items()
            )
            misses.append(
                (
                    best - allowed,
                    f"Front is {both}, and {grade} needs one of them "
                    f"at {_pair(one_way)}",
                )
            )
    return misses


def _shown(ratio):
    """A ratio to the one decimal it's shown with, so the verdict matches it."""
    return round(ratio, 1)


def _pair(larger):
    """55 as "55/45", and 57.3 as "57.3/42.7"."""
    larger = float(larger)
    return f"{larger:g}/{round(100 - larger, 1):g}"


def _a(grade):
    """"a 10" or "an 8.5"."""
    number = _grade(grade)
    return f"an {number}" if number.startswith("8") else f"a {number}"


def _grade(grade):
    """10.0 as "10", and 9.5 as "9.5"."""
    return f"{grade.normalize():f}"
