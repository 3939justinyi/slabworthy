"""Note on each photo reading whether a demo account made it.

Rows already saved are marked too, while their demo accounts still exist.
"""

from django.db import migrations, models


def mark(apps, schema_editor):
    PhotoReading = apps.get_model("cards", "PhotoReading")
    PhotoReading.objects.filter(user__username__startswith="demo:").update(is_demo=True)


class Migration(migrations.Migration):

    dependencies = [("cards", "0011_photoreading")]

    operations = [
        migrations.AddField(
            model_name="photoreading",
            name="is_demo",
            field=models.BooleanField(default=False, verbose_name="demo account"),
        ),
        migrations.RunPython(mark, migrations.RunPython.noop),
    ]
