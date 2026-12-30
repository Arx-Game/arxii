"""Read the effort rows as a percent of a rank (#6099).

Data only. An effort row used to add its number to a roll as points. It now holds a percent of
a rank. The defaults were written when a rank was 10 points wide, so each default times ten is
the percent it stood for. Only a row still at its old default is changed. A row staff retuned
is left alone, and production's rows (-30, -10, 0, 20, 40) are already the new numbers.
"""

# seed-data-ok: restates defaults that 0204 wrote, in the unit the code now reads.
from django.db import migrations

# EffortLevel value -> (the default as points, the same default as a percent of a rank).
_DEFAULTS = (
    ("very_low", -3, -30),
    ("low", -1, -10),
    ("high", 2, 20),
    ("extreme", 4, 40),
)


def to_percent(apps, schema_editor):
    rows = apps.get_model("arxii", "EffortCheckModifier").objects
    for effort_level, points, percent in _DEFAULTS:
        rows.filter(effort_level=effort_level, modifier_value=points).update(modifier_value=percent)


def to_points(apps, schema_editor):
    rows = apps.get_model("arxii", "EffortCheckModifier").objects
    for effort_level, points, percent in _DEFAULTS:
        rows.filter(effort_level=effort_level, modifier_value=percent).update(modifier_value=points)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0242_one_time_invite_links"),
    ]

    operations = [
        migrations.RunPython(to_percent, to_points),
    ]
