from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0156_backfill_relationship_faces"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="characterrelationship",
            name="unique_relationship_pair",
        ),
        migrations.AddConstraint(
            model_name="characterrelationship",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("source_persona__isnull", False), ("target_persona__isnull", False)
                ),
                fields=("source_persona", "target_persona"),
                name="unique_relationship_face_pair",
            ),
        ),
        migrations.AddConstraint(
            model_name="characterrelationship",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("target_companion__isnull", True),
                    ("target_persona__isnull", True),
                    _connector="OR",
                ),
                name="relationship_companion_has_no_face",
            ),
        ),
    ]
