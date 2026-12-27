"""What each company's wording allows a flawed card, as checked on 2026-12-27.

After this the rules are edited in the admin, not here.
"""

import datetime

from django.db import migrations

CHECKED = datetime.date(2026, 12, 27)

SOURCES = {
    "PSA": "https://www.psacard.com/gradingstandards",
    "Beckett": "https://www.beckett.com/grading/scale",
    "TAG": "https://taggrading.com/pages/rubric",
}

# (company, area, answer, best grade, reason). No best grade means below the
# lowest grade we list.
RULES = [
    ("PSA", "corners", "small", "8",
     "An 8 allows slight fraying on one or two corners. A 9 doesn't."),
    ("Beckett", "corners", "small", "8",
     "An 8 allows slight flaws you can see up close. A 9 allows only a speck you have to hunt for."),
    ("TAG", "corners", "small", "9",
     "A 9 allows up to two very light touches on the front."),
    ("PSA", "corners", "worn", "7",
     "A 7 allows slight fraying on some corners."),
    ("Beckett", "corners", "worn", "7",
     "A 7 allows very minor wear on two or three corners."),
    ("TAG", "corners", "worn", "8.5",
     "An 8.5 allows several light touches on the front."),
    ("PSA", "edges", "small", "9",
     "Edges don't come up above a 6, so this is our reading. We count it as the one small flaw a 9 allows."),
    ("Beckett", "edges", "small", "9",
     "A 9 allows small chips that don't stand out. A 9.5 allows one speck you can barely find."),
    ("TAG", "edges", "small", "9",
     "A 9 allows minor wear on one or two edges."),
    ("PSA", "edges", "worn", None,
     "A 6 is the first to allow any notching on the edges."),
    ("Beckett", "edges", "worn", "8",
     "An 8 allows chipping you can see with the naked eye."),
    ("TAG", "edges", "worn", "8.5",
     "An 8.5 allows light chipping on several front edges."),
    ("PSA", "surface", "line", "10",
     "A 10 allows a slight print flaw if it doesn't hurt the look of the card."),
    ("Beckett", "surface", "line", "9",
     "A 9 allows one faint print line. A 9.5 allows none."),
    ("TAG", "surface", "line", "10",
     "A 10 allows one light print line."),
    ("PSA", "surface", "scratch", "7",
     "A 7 allows slight surface wear you can see up close. An 8 doesn't."),
    ("Beckett", "surface", "scratch", "9",
     "A 9 allows one or two tiny scratches you can barely notice."),
    ("TAG", "surface", "scratch", "10",
     "A 10 allows a light scratch that doesn't break the gloss."),
    ("PSA", "surface", "dent", None,
     "No grade from 5 up mentions a dent or a crease."),
    ("Beckett", "surface", "dent", None,
     "No grade from 5 up mentions a crease."),
    ("TAG", "surface", "dent", None,
     "Dents don't come up until a 7.5."),
]


def add(apps, schema_editor):
    FlawRule = apps.get_model("cards", "FlawRule")
    FlawRule.objects.bulk_create(
        FlawRule(
            company=company,
            area=area,
            answer=answer,
            best_grade=best,
            reason=reason,
            source_url=SOURCES[company],
            date_checked=CHECKED,
        )
        for company, area, answer, best, reason in RULES
    )


def remove(apps, schema_editor):
    """Empty the table, which the migration before this one then drops."""
    apps.get_model("cards", "FlawRule").objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [("cards", "0013_flaw_rules")]

    operations = [migrations.RunPython(add, remove)]
