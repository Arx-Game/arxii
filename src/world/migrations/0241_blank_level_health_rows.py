"""Add one blank health row for each of levels 1 to 30 (#6078). Data only.

A blank cell keeps the health a character or an enemy has today, so this changes no number. The
rows are there for staff to fill in on one page.
"""

# seed-data-ok: blank rows only, one per level, for staff to type health into.
from django.db import migrations

LEVELS = range(1, 31)


def add_blank_rows(apps, schema_editor):
    """One blank row per level."""
    level_health = apps.get_model("arxii", "LevelHealth")
    for level in LEVELS:
        level_health.objects.get_or_create(level=level)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0240_level_health"),
    ]

    operations = [
        migrations.RunPython(add_blank_rows, migrations.RunPython.noop),
    ]
