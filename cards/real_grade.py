"""The grade a card really got, beside what the app said it could get.

Which grades a slab can carry, whether the real one was the same as, lower than
or higher than the app's highest, and the words for it. Everything is passed in:
nothing here touches the database, and nothing judges a card.

A grade of None means below the lowest grade the app lists for that company,
both for the real grade ("Lower") and for the app's highest.
"""

from decimal import Decimal

from .worth import a_grade

SAME, LOWER, HIGHER = "same", "lower", "higher"
NO_9_5 = ("PSA", "TAG")  # companies whose scale has no 9.5


def number(grade):
    """10.0 as "10", and 9.5 as "9.5"."""
    return f"{grade.normalize():f}"


def slab_grades(company, lowest):
    """The grades a slab can be given, highest first: half steps from 10 down to
    lowest, the lowest grade the app lists for that company.
    """
    steps = [10 - Decimal(n) / 2 for n in range(int((10 - lowest) * 2) + 1)]
    if company in NO_9_5:
        steps.remove(Decimal("9.5"))
    return steps


def counted(grade, listed):
    """A real grade as the app counts it: rounded down to one of the grades in
    listed, or None if it's below them all.
    """
    if grade is None:
        return None
    return max((one for one in listed if one <= grade), default=None)


def outcome(grade, app_highest, listed):
    """SAME, LOWER or HIGHER: the real grade against the app's highest."""
    # None, below every grade listed, compares as the lowest of all.
    real = counted(grade, listed) or 0
    said = app_highest or 0
    if real == said:
        return SAME
    return LOWER if real < said else HIGHER


def name(company, grade, lowest):
    """"PSA 9", or "below PSA 7" for a grade of None."""
    if grade is None:
        return f"below {company} {number(lowest)}"
    return f"{company} {number(grade)}"


def sentence(company, grade, app_highest, lowest, found):
    """What to say under a real grade. found is what outcome() returned."""
    if app_highest is None:
        said = f"The app said below a {company} {number(lowest)}"
        return f"{said}, and it was." if found == SAME else f"{said}, so the app was wrong."
    said = f"The app's highest was a {company} {number(app_highest)}"
    if found == LOWER:
        return f"{said}, so its limit held."
    if found == HIGHER:
        return f"{said}, so the app was wrong."
    if grade == app_highest:
        return "That's the highest grade the app gave it."
    # The same only after rounding down, such as an 8.5 where only 8 is listed.
    return f"{said}, and it counts {a_grade(grade)} as {a_grade(app_highest)}."


def how_often(outcomes):
    """(graded no higher than the app allowed, exactly its highest, all)."""
    outcomes = list(outcomes)
    held = sum(found != HIGHER for found in outcomes)
    return held, outcomes.count(SAME), len(outcomes)
