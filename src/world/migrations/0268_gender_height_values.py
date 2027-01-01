"""Women and non-binary characters get realistic height bands.

The authored bands fit men: Average is 68 to 71 inches, and the CDC's middle half of
adult men is 67.0 to 71.0. Its middle half of adult women is 61.6 to 65.3, six inches
lower. Staff can change either number on the gender's admin page afterwards.
"""

from __future__ import annotations

from django.db import migrations

SHIFTS = {"female": -6, "non_binary": -3}


def set_shifts(apps, schema_editor):
    genders = apps.get_model("arxii", "Gender").objects.using(schema_editor.connection.alias)
    for key, inches in SHIFTS.items():
        genders.filter(key=key).update(height_shift_inches=inches)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0267_gender_height_shift"),
    ]

    operations = [
        migrations.RunPython(set_shifts, migrations.RunPython.noop),
    ]
