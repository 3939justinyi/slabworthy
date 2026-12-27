"""The tables on the grading guide, built from the limits and the flaw rules.

Every number and reason on that page comes from the CenteringStandard and
FlawRule rows passed in here, so a change in the admin shows on it and no rule
is written twice. Nothing here touches the database.
"""

from decimal import Decimal

from .grading import PSA_FLAWS_ALLOWED, ratio_pair
from .models import CLEAN, FLAW_ANSWERS, FlawArea, GradingCompany
from .worth import a_grade

# The centering table's rows. A grade such as Beckett's 9.5 goes in the row
# above it when its company has nothing higher for that row.
ROWS = (10, 9, 8)
WORDS = {1: "one", 2: "two", 3: "three"}
# Where to look for each kind of flaw. The pictures are in templates/icons/.
HINTS = {
    FlawArea.CORNERS: "Look at the tips. White means the top layer has worn off.",
    FlawArea.EDGES: "Run your eye along the back, where white specks show first.",
    FlawArea.SURFACE: "Tilt it until the light slides across the front.",
}


def build(standards, rules):
    """What guide.html shows, from every CenteringStandard and FlawRule."""
    ladders = {
        company: sorted(
            (s for s in standards if s.company == company),
            key=lambda s: s.grade,
            reverse=True,
        )
        for company in GradingCompany
    }
    companies = [company for company in GradingCompany if ladders[company]]
    centering = [
        {
            "grade": row,
            "cells": [_limits(ladders[company], row) for company in companies],
        }
        for row in ROWS
    ]
    # Such as Beckett's 9.5, for the grades the table shows.
    one_way = [
        f"{cell['company'].label}'s {cell['grade']} also needs one direction "
        f"at {cell['one_way']}."
        for row in centering
        for cell in row["cells"]
        if cell and cell["one_way"]
    ]
    lowest = {company: ladders[company][-1].grade for company in companies}
    sources = {rule.company: rule.source_url for rule in rules}
    return {
        "companies": [company.label for company in companies],
        "centering": centering,
        "one_way": one_way,
        "areas": _areas(rules, companies, lowest),
        "psa_flaws": _psa_flaws(),
        # The oldest, so the page never claims a later check than it had.
        "checked": min((rule.date_checked for rule in rules), default=None),
        "sources": [
            {"company": company.label, "url": sources[company]}
            for company in companies
            if company in sources
        ],
    }


def _limits(ladder, row):
    """One company's cell in the centering table, or None."""
    standard = next((s for s in ladder if s.grade == row), None)
    standard = standard or next((s for s in ladder if row - 1 < s.grade < row), None)
    if standard is None:
        return None
    one_way = standard.front_one_way_limit
    return {
        "company": GradingCompany(standard.company),
        "grade": _number(standard.grade),
        # Set only when the row's own grade isn't the one shown.
        "other_grade": "" if standard.grade == row else a_grade(standard.grade),
        "front": ratio_pair(standard.front_limit),
        "back": ratio_pair(standard.back_limit),
        "one_way": "" if one_way is None else ratio_pair(one_way),
    }


def _areas(rules, companies, lowest):
    """For each area: a row per flaw, and each company's reason for it."""
    by_flaw = {(rule.area, rule.answer, rule.company): rule for rule in rules}
    areas = []
    for area in FlawArea:
        rows = []
        for answer, label in FLAW_ANSWERS[area]:
            if answer == CLEAN:
                continue
            found = [by_flaw.get((area, answer, company)) for company in companies]
            if not any(found):
                continue
            cells = [
                None if rule is None else {
                    "below": rule.best_grade is None,
                    "grade": _number(
                        lowest[company] if rule.best_grade is None else rule.best_grade
                    ),
                }
                for company, rule in zip(companies, found)
            ]
            reasons = [
                (company.label, rule.reason)
                for company, rule in zip(companies, found)
                if rule
            ]
            rows.append({"label": label, "cells": cells, "reasons": reasons})
        areas.append(
            {"name": area.value, "title": area.label, "hint": HINTS[area], "rows": rows}
        )
    return areas


def _psa_flaws():
    """"A 9 allows one and an 8 allows two." """
    (first, one), (second, two) = PSA_FLAWS_ALLOWED[:2]
    return (
        f"{a_grade(Decimal(first)).capitalize()} allows {WORDS[one]} and "
        f"{a_grade(Decimal(second))} allows {WORDS[two]}."
    )


def _number(grade):
    """10.0 as "10", and 9.5 as "9.5"."""
    return f"{grade.normalize():f}"
