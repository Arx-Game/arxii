"""Restate capability values as tenths of a level (#5350).

Data only. Migration 0199 added the level columns; this fills them from the ADR-0164 ladder
values they replace. Five old ladder points are one level, so every value doubles into tenths
of a level: an unimpaired mortal's baseline of 5 becomes 10 (level 1), an effect of -100
becomes -200, -15 becomes -30 and +3 becomes +6. ``power_per_doubling`` carries across to
``power_per_level`` unchanged.

ADR-0237 disposition: *restructure*. Every row is carried across and the old columns are
left untouched (a later migration drops them). The owner ruled these values placeholder on
2026-12-15, so staff retune them afterwards.

A negative ``innate_baseline`` becomes 0: the ladder bottoms out at 0 (blocked), the effective
value is floored at 0, and the new column cannot hold a negative. No authored or seeded row
holds one.

It writes only where nothing staff authored would be overwritten: a level column is copied
only while it still holds its column default (0 for the two tenths columns, 10 for
``power_per_level``), so running it again, or after staff retuned a row, changes nothing.
The reverse writes the old columns back from the level columns, halving tenths toward zero.
"""

# seed-data-ok: carries each row's existing value into its new column; it writes only rows
# whose new column is still at the column default.
from django.db import migrations
from django.db.models import F

_POWER_PER_LEVEL_DEFAULT = 10


def copy_values_to_levels(apps, schema_editor):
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


def restore_values_from_levels(apps, schema_editor):
    capability_type = apps.get_model("arxii", "CapabilityType")
    effect = apps.get_model("arxii", "ConditionCapabilityEffect")
    power_config = apps.get_model("arxii", "CapabilityPowerConfig")

    # A negative baseline never reached the level column, so leave the old one alone.
    capability_type.objects.exclude(innate_level_tenths=0, innate_baseline__lt=0).update(
        innate_baseline=F("innate_level_tenths") / 2
    )
    effect.objects.update(value=F("level_tenths") / 2)
    power_config.objects.update(power_per_doubling=F("power_per_level"))


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0199_capability_levels_expand"),
    ]

    operations = [
        migrations.RunPython(copy_values_to_levels, restore_values_from_levels),
    ]
