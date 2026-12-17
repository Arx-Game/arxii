"""Copy the tier toughness, effort and stat-bound constants into their rows (#5350).

Data only. Migration 0197 added the columns and tables; this fills them with the values the
code held until now, so the code that reads them (Task 31) finds the numbers it used to
hardcode. Every number is a placeholder that staff tune.

The values are literals copied from the constants that code deletes next
(``OPPONENT_TIER_TOUGHNESS_LEVELS``, ``EFFORT_CHECK_MODIFIER``, ``STAT_CLAMPS``), so the
migration reads the same when it is run later and does not change when the module does.

It writes only where there is nothing staff authored: a tier's offset is set only while the
row still holds the column default of 0, and an effort level or stat key gets a row only when
it has none. A tier with no ``OpponentTierTemplate`` row gets none made (the row holds the
tier's other authored stats). The reverse deletes only the effort and bound rows that still
hold the values written here; the tier offsets go with the column when 0197 is reversed.
"""

# seed-data-ok: carries values the code hardcoded into the rows that now hold them, and writes
# only where a row is absent or still at the column default.
from decimal import Decimal

from django.db import migrations

# OpponentTier value -> levels added to toughness. Tiers not listed stay at 0.
_TIER_TOUGHNESS_LEVELS = (
    ("elite", Decimal(1)),
    ("boss", Decimal(2)),
    ("hero_killer", Decimal(3)),
)

# EffortLevel value -> flat check modifier.
_EFFORT_CHECK_MODIFIERS = (
    ("very_low", -3),
    ("low", -1),
    ("medium", 0),
    ("high", 2),
    ("extreme", 4),
)

# StatKey value -> (minimum, maximum), inclusive.
_STAT_BOUNDS = (
    ("crime", 0, 100),
    ("order", 0, 100),
    ("cleanliness", 0, 100),
    ("lighting", -2, 2),
    ("noise", 0, 100),
    ("traffic", 0, 100),
    ("cold", 0, 100_000),
    ("heat", 0, 100_000),
    ("wet", 0, 100_000),
    ("wind", 0, 100_000),
    ("dry", 0, 100_000),
    ("amenity", 0, 1_000_000),
    ("sun", 0, 100_000),
)


def copy_values(apps, schema_editor):
    """Write each constant into its row, leaving any row that already has a value alone."""
    tier_template = apps.get_model("arxii", "OpponentTierTemplate")
    for tier, levels in _TIER_TOUGHNESS_LEVELS:
        for template in tier_template.objects.filter(tier=tier, toughness_levels=0):
            template.toughness_levels = levels
            template.save(update_fields=["toughness_levels"])

    effort_modifier = apps.get_model("arxii", "EffortCheckModifier")
    for effort_level, modifier_value in _EFFORT_CHECK_MODIFIERS:
        effort_modifier.objects.get_or_create(
            effort_level=effort_level, defaults={"modifier_value": modifier_value}
        )

    stat_bound = apps.get_model("arxii", "LocationStatBound")
    for stat_key, minimum, maximum in _STAT_BOUNDS:
        stat_bound.objects.get_or_create(
            stat_key=stat_key, defaults={"minimum": minimum, "maximum": maximum}
        )


def remove_values(apps, schema_editor):
    """Delete the effort and bound rows that still hold what ``copy_values`` wrote."""
    effort_modifier = apps.get_model("arxii", "EffortCheckModifier")
    for effort_level, modifier_value in _EFFORT_CHECK_MODIFIERS:
        effort_modifier.objects.filter(
            effort_level=effort_level, modifier_value=modifier_value
        ).delete()

    stat_bound = apps.get_model("arxii", "LocationStatBound")
    for stat_key, minimum, maximum in _STAT_BOUNDS:
        stat_bound.objects.filter(stat_key=stat_key, minimum=minimum, maximum=maximum).delete()


class Migration(migrations.Migration):
    """Data only: the hardcoded tier, effort and stat-bound numbers become rows."""

    dependencies = [
        ("arxii", "0203_hardcoded_values_become_rows"),
    ]

    operations = [
        migrations.RunPython(copy_values, remove_values),
    ]
