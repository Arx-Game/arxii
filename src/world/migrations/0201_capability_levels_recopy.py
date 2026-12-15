"""Copy the old capability columns into the level columns once more (#5350).

Data only. Migration 0200 carried each old ladder value across; this runs just before the
migration that drops the old columns, to catch any row that was written between 0200 and the
deploy that ships the drop: a row staff created in that window, or one whose old value was
edited after 0200 ran. Five old ladder points are one level, so a value doubles into tenths of a
level (``innate_baseline`` 5 becomes 10, ``value`` -15 becomes -30), and ``power_per_doubling``
carries across to ``power_per_level`` unchanged.

ADR-0237 disposition: *restructure*. This migration and 0200 together carry every row of the
three old columns across before they are dropped. No authored column is lost.

It never overwrites a level value that differs from the default. A level column is written only
while it still holds its column default (0 for the two tenths columns, 10 for
``power_per_level``). A row whose level column holds anything else, whether or not it equals what
the old value converts to, is left as it is. Running it again changes nothing. The one case it
cannot tell apart is a level staff set to the default value itself on a row whose old value is
not the default: it reads that as not yet copied. A negative ``innate_baseline`` is skipped: the
new column cannot hold a negative, and no authored or seeded row has one.

The reverse does nothing. Migration 0200's reverse writes the old columns back from the level
columns, and by then this migration has nothing of its own to undo.
"""

# seed-data-ok: carries each row's existing value into its new column; it writes only rows
# whose new column is still at the column default.
from django.db import migrations
from django.db.models import F

_POWER_PER_LEVEL_DEFAULT = 10


def recopy_values_to_levels(apps, schema_editor):
    capability_type = apps.get_model("arxii", "CapabilityType")
    effect = apps.get_model("arxii", "ConditionCapabilityEffect")
    power_config = apps.get_model("arxii", "CapabilityPowerConfig")

    capability_type.objects.filter(innate_level_tenths=0, innate_baseline__gt=0).update(
        innate_level_tenths=F("innate_baseline") * 2
    )
    effect.objects.filter(level_tenths=0).exclude(value=0).update(level_tenths=F("value") * 2)
    power_config.objects.filter(power_per_level=_POWER_PER_LEVEL_DEFAULT).exclude(
        power_per_doubling=_POWER_PER_LEVEL_DEFAULT
    ).update(power_per_level=F("power_per_doubling"))


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0200_capability_levels_copy"),
    ]

    operations = [
        migrations.RunPython(recopy_values_to_levels, migrations.RunPython.noop),
    ]
