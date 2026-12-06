"""Give the existing GM rank rows their highest check level (#5405).

0105 adds ``GMLevelCap.max_check_level`` with one default for every row. The ranks differ, and
``seed_default_gm_level_caps`` uses ``get_or_create``, so it never updates a row that exists.
This writes only the new column. A database with no rows yet is untouched.
"""

from django.db import migrations

# GMLevel values, written out so a later rename of the enum cannot change this migration.
LEVELS_BY_RANK = {
    "starting": 3,
    "junior": 5,
    "gm": 10,
    "experienced": 15,
    "senior": 20,
}


def set_check_level_limits(apps, schema_editor):
    cap_model = apps.get_model("arxii", "GMLevelCap")
    for rank, highest in LEVELS_BY_RANK.items():
        cap_model.objects.filter(level=rank).update(max_check_level=highest)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0105_gmlevelcap_max_check_level_scene_level"),
    ]

    operations = [
        migrations.RunPython(set_check_level_limits, migrations.RunPython.noop),
    ]
