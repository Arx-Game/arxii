"""A sighting names exactly one thing, a substance or a resonance (#3771). Schema-only.

Kept apart from 0465, which adds the nullable ``resonance`` column the check pairs with
``substance``. Every existing row has a substance and no resonance, so the constraint holds
for all of them with nothing to backfill.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0465_charged_rooms_schema"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="primumsighting",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("resonance__isnull", True), ("substance__isnull", False)),
                    models.Q(("resonance__isnull", False), ("substance__isnull", True)),
                    _connector="OR",
                ),
                name="magic_primumsighting_one_kind",
            ),
        ),
    ]
