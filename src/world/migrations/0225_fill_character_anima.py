"""Fill every character's anima once (#5664).

Character creation left the pool at 10 whatever its maximum was. A character in the old-age
dying window has no anima, so their maximum, ``current``, ``glut`` and any stored pre-Audere
maximum become 0 instead. Everyone else keeps their ``glut``. Play state only, so the reverse
does nothing.
"""

from django.db import migrations
from django.db.models import F


def fill_anima(apps, schema_editor):
    CharacterAnima = apps.get_model("arxii", "CharacterAnima")
    CharacterVitals = apps.get_model("arxii", "CharacterVitals")
    dying_ids = CharacterVitals.objects.filter(aging_death_ic_deadline__isnull=False).values(
        "character_sheet_id"
    )
    dying = CharacterAnima.objects.filter(character_id__in=dying_ids)
    dying.update(maximum=0, current=0, glut=0)
    dying.filter(pre_audere_maximum__isnull=False).update(pre_audere_maximum=0)
    CharacterAnima.objects.exclude(character_id__in=dying_ids).filter(
        current__lt=F("maximum")
    ).update(current=F("maximum"))


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0224_rename_daily_regen_amount_animaconfig_daily_regen_percent_and_more"),
    ]

    operations = [
        migrations.RunPython(fill_anima, migrations.RunPython.noop),
    ]
