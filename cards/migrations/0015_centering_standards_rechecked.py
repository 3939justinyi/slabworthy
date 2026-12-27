"""All twelve centering limits were checked against their sources again on
2026-12-27, and none had changed. Only the date moves.
"""

import datetime

from django.db import migrations

CHECKED = datetime.date(2026, 12, 27)


def recheck(apps, schema_editor):
    CenteringStandard = apps.get_model("cards", "CenteringStandard")
    # A later date, set in the admin, is left alone.
    CenteringStandard.objects.filter(date_checked__lt=CHECKED).update(
        date_checked=CHECKED
    )


class Migration(migrations.Migration):

    dependencies = [("cards", "0014_flaw_rules_data")]

    # Nothing to undo: the date before is no more true than this one.
    operations = [migrations.RunPython(recheck, migrations.RunPython.noop)]
