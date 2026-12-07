"""Close the wound columns and move the one-try constraints onto the wound (#5436).

Schema only: ``character_sheet`` becomes required (the previous migration filled it on every
row), the one-try-per-healer constraint is narrowed to attempts that name no wound, a second
one covers attempts that do (``(helper, target_wound)``), and a partial unique constraint
allows one minor wound per character, fight and round.

Every constraint holds on the existing rows. Every existing wound is major, so the minor
wound constraint matches no row. Before this change a wound and its condition instance were
one-to-one, so no helper has two guarded attempts on one wound or on one instance, and the
narrowed and new constraints each cover a subset of rows the old one already held.
"""

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0149_wound_backfill"),
    ]

    operations = [
        migrations.AlterField(
            model_name="wound",
            name="character_sheet",
            field=models.ForeignKey(
                help_text="The wounded character.",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="wounds",
                to="arxii.charactersheet",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="treatmentattempt",
            name="unique_treatment_attempt_per_helper_wound",
        ),
        migrations.AddConstraint(
            model_name="treatmentattempt",
            constraint=models.UniqueConstraint(
                condition=models.Q(("once_per_wound_guard", True), ("target_wound__isnull", True)),
                fields=("helper", "target_condition_instance"),
                name="unique_treatment_attempt_per_helper_wound",
            ),
        ),
        migrations.AddConstraint(
            model_name="treatmentattempt",
            constraint=models.UniqueConstraint(
                condition=models.Q(("once_per_wound_guard", True), ("target_wound__isnull", False)),
                fields=("helper", "target_wound"),
                name="unique_treatment_attempt_per_helper_target_wound",
            ),
        ),
        migrations.AddConstraint(
            model_name="wound",
            constraint=models.UniqueConstraint(
                condition=models.Q(("kind", "minor")),
                fields=("character_sheet", "created_encounter", "created_round"),
                name="unique_minor_wound_per_sheet_fight_round",
            ),
        ),
    ]
