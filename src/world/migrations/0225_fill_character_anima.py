"""Fill every character's anima once (#5664).

Character creation left the pool at 10 whatever its maximum was. ``glut`` is not touched.
Play state only, so the reverse does nothing.
"""

from django.db import migrations
from django.db.models import F


def fill_anima(apps, schema_editor):
    CharacterAnima = apps.get_model("arxii", "CharacterAnima")
    CharacterAnima.objects.filter(current__lt=F("maximum")).update(current=F("maximum"))


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0224_rename_daily_regen_amount_animaconfig_daily_regen_percent_and_more"),
    ]

    operations = [
        migrations.RunPython(fill_anima, migrations.RunPython.noop),
    ]
