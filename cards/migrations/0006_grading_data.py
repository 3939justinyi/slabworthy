"""The centering limits and grading fees as each source gave them on 2026-12-24.

After this they're edited in the admin, not here.
"""

import datetime

from django.db import migrations

CHECKED = datetime.date(2026, 12, 24)

PSA_GRADING_STANDARDS = "https://www.psacard.com/gradingstandards"
PSA_AT_GAMESTOP = "https://www.gamestop.com/psa"
BECKETT_SCALE = "https://www.beckett.com/grading/scale"
TAG_RUBRIC = "https://taggrading.com/pages/rubric"

# (company, grade, front limit, front limit one way, back limit, source)
STANDARDS = [
    ("PSA", "10", "55", None, "75", PSA_GRADING_STANDARDS),
    ("PSA", "9", "60", None, "90", PSA_AT_GAMESTOP),
    ("PSA", "8", "65", None, "90", PSA_AT_GAMESTOP),
    ("PSA", "7", "70", None, "90", PSA_AT_GAMESTOP),
    ("Beckett", "9.5", "55", "50", "60", BECKETT_SCALE),
    ("Beckett", "9", "55", None, "70", BECKETT_SCALE),
    ("Beckett", "8", "60", None, "80", BECKETT_SCALE),
    ("Beckett", "7", "65", None, "90", BECKETT_SCALE),
    ("TAG", "10", "55", None, "65", TAG_RUBRIC),
    ("TAG", "9", "60", None, "75", TAG_RUBRIC),
    ("TAG", "8.5", "62.5", None, "85", TAG_RUBRIC),
    ("TAG", "8", "65", None, "95", TAG_RUBRIC),
]

FEE_SOURCES = {
    "PSA": "https://www.psacard.com/services/tradingcardgrading",
    "Beckett": "https://beckett.com/grading",
    "TAG": "https://taggrading.com/pages/pricing",
}

# (company, service level, fee, max card value, minimum cards, turnaround, open)
FEES = [
    ("PSA", "Bulk (members only)", "31.99", "500", 15, "90 to 110", True),
    ("PSA", "Value", "39.99", "500", 1, "75 to 85", True),
    ("PSA", "Standard", "59.99", "1000", 1, "60 to 70", True),
    ("PSA", "Priority", "79.99", "1500", 1, "40 to 50", True),
    ("PSA", "Express", "199", "2500", 1, "20 to 30", True),
    ("PSA", "Super Express", "349", "5000", 1, "10 to 15", True),
    ("PSA", "Premier", "599", "10000", 1, "7 to 10", True),
    ("Beckett", "Base", "17.95", None, 1, "120 or more", False),
    ("Beckett", "Standard", "34.95", None, 1, "45", False),
    ("Beckett", "Express", "79.95", None, 1, "15", True),
    ("Beckett", "Priority", "124.95", None, 1, "5", False),
    ("TAG", "Value", "29.95", "250", 10, "90", True),
    ("TAG", "Base", "39.95", "500", 5, "60", True),
    ("TAG", "Standard", "59.95", "1000", 1, "45", True),
    ("TAG", "Priority", "79.95", "1500", 1, "30", True),
    ("TAG", "Express", "149.95", "2500", 1, "10", True),
    ("TAG", "Premier", "299.95", "5000", 1, "3 to 5", True),
]


def add(apps, schema_editor):
    CenteringStandard = apps.get_model("cards", "CenteringStandard")
    GradingFee = apps.get_model("cards", "GradingFee")
    CenteringStandard.objects.bulk_create(
        CenteringStandard(
            company=company,
            grade=grade,
            front_limit=front,
            front_one_way_limit=one_way,
            back_limit=back,
            source_url=source,
            date_checked=CHECKED,
        )
        for company, grade, front, one_way, back, source in STANDARDS
    )
    GradingFee.objects.bulk_create(
        GradingFee(
            company=company,
            service_level=level,
            fee=fee,
            max_card_value=max_value,
            minimum_cards=minimum,
            turnaround=turnaround,
            is_open=is_open,
            source_url=FEE_SOURCES[company],
            date_checked=CHECKED,
        )
        for company, level, fee, max_value, minimum, turnaround, is_open in FEES
    )


def remove(apps, schema_editor):
    """Empty both tables, which the migration before this one then drops."""
    apps.get_model("cards", "CenteringStandard").objects.all().delete()
    apps.get_model("cards", "GradingFee").objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [("cards", "0005_grading")]

    operations = [migrations.RunPython(add, remove)]
