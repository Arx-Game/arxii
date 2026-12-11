from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0190_one_look_roll_per_face"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="lookresult",
            name="kind",
        ),
        migrations.AddConstraint(
            model_name="lookresult",
            constraint=models.UniqueConstraint(
                condition=models.Q(("persona__isnull", False)),
                fields=("viewer", "persona", "disguise_form", "scene", "day"),
                name="look_result_one_per_face_per_scene_or_day",
                nulls_distinct=False,
            ),
        ),
        migrations.AddConstraint(
            model_name="lookresult",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("item_instance__isnull", True), ("persona__isnull", False)),
                    models.Q(("item_instance__isnull", False), ("persona__isnull", True)),
                    _connector="OR",
                ),
                name="look_result_face_or_item",
            ),
        ),
    ]
