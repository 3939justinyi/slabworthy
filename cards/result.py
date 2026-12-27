"""The words and rulers that show one check's result.

It turns a check's ratios, grades and grading verdicts into what the pages show,
so that both pages say the same thing and it can be tested without one. Nothing
is measured or judged here, and nothing touches the database.
"""

from dataclasses import dataclass
from itertools import groupby

from django.template.defaultfilters import floatformat

from . import grading, worth
from .models import CLEAN, GradingCompany

# A ruler runs from 50/50 to here. No front limit is looser than 75/25, and back
# limits go much further.
SCALE_END = {"front": 75, "back": 100}
# (the ratio judged, the ratio shown, its name)
WAYS = (
    ("left_right", "left_to_right", "left to right"),
    ("top_bottom", "top_to_bottom", "top to bottom"),
)


@dataclass(frozen=True)
class Block:
    """The part of a ruler that ends at a grade's limit."""

    label: str  # "10", or "9, 8 or 7" for grades that share a limit
    width: float  # percent of the ruler
    shade: int  # 10, 9, 8 or 7, which picks its color


@dataclass(frozen=True)
class Ruler:
    """One ratio, and where it falls among PSA's limits."""

    title: str
    ratio: str  # such as "52.2/47.8"
    judged: bool  # False for the top and bottom of a thin-topped front
    mark: float = 0  # percent from the left, where the card's line goes
    blocks: tuple = ()
    rest: float = 0  # percent past the last block


def rulers(sides, supertype, standards):
    """A Ruler for each ratio of the sides that were measured.

    sides is {"front": Centering or None, "back": the same}, and standards every
    CenteringStandard. The blocks are PSA's.
    """
    found = []
    for side, centering in sides.items():
        if centering is None:
            continue
        end = SCALE_END[side]
        blocks, rest = _blocks(side, standards)
        for judged_name, shown_name, way in WAYS:
            title = f"{side.capitalize()}, {way}"
            ratio = getattr(centering, shown_name).replace(" ", "")
            thin_top = supertype in grading.THIN_TOP
            if thin_top and side == "front" and way == "top to bottom":
                found.append(Ruler(title, ratio, judged=False))
                continue
            # To one decimal, as it's shown and judged.
            larger = round(getattr(centering, judged_name), 1)
            mark = _percent(min(larger, end) - 50, end)
            found.append(Ruler(title, ratio, True, mark, blocks, rest))
    return found


def _blocks(side, standards):
    """(a side's Blocks, the percent left over)."""
    ladder = sorted(
        (s for s in standards if s.company == GradingCompany.PSA),
        key=lambda s: s.grade,
        reverse=True,
    )
    end = SCALE_END[side]
    blocks, reached = [], 50
    for limit, sharing in groupby(ladder, key=lambda s: getattr(s, f"{side}_limit")):
        grades = [standard.grade for standard in sharing]
        upto = min(float(limit), end)
        if upto <= reached:
            continue
        names = [_number(grade) for grade in grades]
        label = names[-1]
        if len(names) > 1:
            label = f"{', '.join(names[:-1])} or {label}"
        shade = max(7, int(grades[len(grades) // 2]))
        blocks.append(Block(label, _percent(upto - reached, end), shade))
        reached = upto
    return tuple(blocks), _percent(end - reached, end)


def _percent(points, end):
    """So many ratio points as a share of a ruler that runs from 50 to end."""
    return round(100 * points / (end - 50), 2)


def allowed(ceilings):
    """What the centering allows, from grading.centering_ceilings' answer.

    PSA leads, with its reason when it's held back, and the others follow.
    """
    psa, others = ceilings[0], ceilings[1:]
    if psa.grade is None:
        heading = f"Centering is below a {psa.company} {_number(psa.lowest)}"
    else:
        heading = f"Centering allows a {short(psa)}"
    return {
        "heading": heading,
        "held_by": psa.held_by,
        "others": _others(others, all_top=not any(c.held_by for c in ceilings)),
    }


def short(ceiling):
    """"PSA 9", or "below PSA 7"."""
    if ceiling.grade is None:
        return f"below {ceiling.company} {_number(ceiling.lowest)}"
    return f"{ceiling.company} {_number(ceiling.grade)}"


def _others(ceilings, all_top):
    """The other companies' grades in one sentence."""
    if not ceilings:
        return ""
    if all_top:
        return _and([short(c) for c in ceilings]) + " too."
    phrases = [
        f"{c.company} less than {worth.a_grade(c.lowest)}"
        if c.grade is None
        else f"{c.company} {worth.a_grade(c.grade)}"
        for c in ceilings
    ]
    phrases[0] = phrases[0].replace(" ", " allows ", 1)
    return _and(phrases) + "."


def _and(phrases):
    if len(phrases) < 2:
        return "".join(phrases)
    return f"{', '.join(phrases[:-1])} and {phrases[-1]}"


def highest(ceilings, answers):
    """The top of the answer panel: each company's highest grade, and why PSA's.

    ceilings is what grading.highest_ceilings returned, in the order the pages
    list companies, and answers {area: the picked answer or ""}.
    """
    picked = [answer for answer in answers.values() if answer]
    finished = len(picked) == len(answers)
    psa = ceilings[0]
    if not picked:
        because = "Answer the three questions to see what else holds it back."
    elif psa.held_by:
        because = f"{short(psa)}. {psa.held_by}".replace("below", "Below", 1)
    elif any(answer != CLEAN for answer in picked):
        because = f"{short(psa)}. What you picked doesn't hold it lower."
    else:
        more = "" if finished else " so far"
        because = f"{short(psa)}. Nothing you picked{more} holds it back."
    return {
        "title": "Highest grade now" if finished else "Highest grade, if the rest is clean",
        "grades": [
            {
                "company": ceiling.company,
                "below": ceiling.grade is None,
                "grade": _number(ceiling.lowest if ceiling.grade is None else ceiling.grade),
            }
            for ceiling in ceilings
        ],
        "because": because,
    }


def headline(verdicts):
    """The answer for a card, in the words My Collection uses for its notes.

    verdicts is every company's Verdict, best first, and the first one leads.
    """
    verdict = verdicts[0]
    if verdict.answer == worth.WORTH_IT:
        return f"Worth grading at {verdict.company}"
    if verdict.answer.startswith(worth.ONLY_IF):
        grade = _number(verdict.grades[0].grade)
        return f"Only worth it as a {verdict.company} {grade}"
    if verdict.answer == worth.NOT_WORTH_IT:
        # Short of all of them losing, the ones that do are named.
        losing = _companies(verdicts, worth.NOT_WORTH_IT)
        if len(losing) == len(verdicts):
            return "Not worth grading"
        return f"Not worth grading at {_or(losing)}"
    return verdict.answer  # "Too close to call" or "Can't say"


def reason(verdicts, raw_price=None):
    """A sentence or two on why the first of verdicts, best first, is what it is.

    raw_price is what the card sells for ungraded, if it's known.
    """
    verdict = verdicts[0]
    if verdict.answer == worth.CANT_SAY:
        if verdict.why.startswith("No sales were found"):
            return _no_sales(verdict, raw_price)
        return verdict.why
    allowed_grade = verdict.grades[0]
    top = f"{verdict.company} {_number(allowed_grade.grade)}"
    if verdict.answer == worth.NOT_WORTH_IT:
        said = f"Even a {top} {_makes(allowed_grade)} next to selling it raw."
        unknown = _companies(verdicts, worth.CANT_SAY)
        return f"{said} Can't say for {_or(unknown)}." if unknown else said
    lower = verdict.grades[1]
    first = f"A {top} {_makes(allowed_grade)} next to selling it raw"
    second = f"a {verdict.company} {_number(lower.grade)}"
    if verdict.answer == worth.WORTH_IT:
        return f"{first}, and {second} {_makes(lower)}."
    if verdict.answer == worth.TOO_CLOSE:
        return f"{first}, but {second} is close to breaking even: it {_makes(lower)}."
    return f"{first}, but {second} {_makes(lower)}."


def _companies(verdicts, answer):
    """The companies with that answer, in the order the pages list them."""
    found = {verdict.company for verdict in verdicts if verdict.answer == answer}
    return [company.label for company in GradingCompany if company in found]


def _or(names):
    """"PSA", or "PSA or Beckett"."""
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} or {names[-1]}"


def _no_sales(verdict, raw_price):
    """Which company's grade had none, and what it would take to break even."""
    # The first without a price, which is the one worth.judge stopped at.
    missing = next(graded for graded in verdict.grades if graded.price is None)
    said = f"No sales were found for a {verdict.company} {_number(missing.grade)}."
    if missing.break_even is None or raw_price is None:
        return said
    return (
        f"{said} One would have to sell for {_dollars(missing.break_even)} to "
        f"break even, and this card sells for {_dollars(raw_price)} raw."
    )


def _dollars(amount):
    return f"${floatformat(amount, '2g')}"


def _makes(graded):
    """"gains $1,285.59" or "loses $24.10"."""
    way = "loses" if graded.gain < 0 else "gains"
    return f"{way} {_dollars(graded.amount)}"


def _number(grade):
    """10.0 as "10", and 9.5 as "9.5"."""
    return f"{grade.normalize():f}"
