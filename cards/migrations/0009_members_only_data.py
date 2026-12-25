"""Mark PSA Bulk as members only, and have graded prices looked up afresh."""

from django.db import migrations

OLD_NAME = "Bulk (members only)"


def mark(apps, schema_editor):
    GradingFee = apps.get_model("cards", "GradingFee")
    GradingFee.objects.filter(company="PSA", service_level=OLD_NAME).update(
        service_level="Bulk", members_only=True
    )
    # Prices saved until now were picked by older rules. Forgetting the lookups
    # makes the next tap of the button pick them again.
    apps.get_model("cards", "GradedPriceLookup").objects.all().delete()


def unmark(apps, schema_editor):
    GradingFee = apps.get_model("cards", "GradingFee")
    GradingFee.objects.filter(company="PSA", service_level="Bulk").update(
        service_level=OLD_NAME, members_only=False
    )


class Migration(migrations.Migration):

    dependencies = [("cards", "0008_gradingfee_members_only")]

    operations = [migrations.RunPython(mark, unmark)]
