"""Honorees are unique by the face named, not by the character behind it (#5403).

Schema only; follows the backfill in 0168 so every existing row has its face first.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0168_backfill_ceremony_faces"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="ceremonyhonoree",
            name="unique_ceremony_honoree",
        ),
        migrations.AddConstraint(
            model_name="ceremonyhonoree",
            constraint=models.UniqueConstraint(
                fields=("ceremony", "honoree_persona"),
                name="unique_ceremony_honoree_face",
            ),
        ),
    ]
