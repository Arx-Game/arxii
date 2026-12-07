"""A wound becomes its own record (#5436, ADR-5436). Schema only: the expand step.

``WoundDetails`` is renamed ``Wound`` with its table pinned to ``arxii_wounddetails``, so the
rename moves no rows. The condition link stops being one-to-one and becomes an optional
foreign key (a minor wound, or a major wound whose check passed, has no condition). The wound
gains ``character_sheet`` (added empty here and filled by the next migration), ``kind`` (every
existing row is a major wound, so it is added with a default that fills every row and is then
dropped from the model state), and three foreign keys that point at a wound: the wound a
treatment attempt tried to mend, the wound a declared fight heal names and the wound a scene
treatment request names. No constraint is added or changed here. The next migration backfills
and the one after it contracts.

Data disposition (ADR-0237): nothing is removed or discarded. Wounds are alpha play state.
"""

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0147_seed_level_seam_tables"),
    ]

    operations = [
        # The model keeps the table name it already has, so RenameModel renames no table.
        migrations.AlterModelTable(name="wounddetails", table="arxii_wounddetails"),
        migrations.RenameModel(old_name="WoundDetails", new_name="Wound"),
        migrations.AlterField(
            model_name="wound",
            name="condition_instance",
            field=models.ForeignKey(
                blank=True,
                help_text="The wound condition the wound check applied. Blank for a minor wound, for a major wound whose check passed, and after the condition is cured or expires.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="wounds",
                to="arxii.conditioninstance",
            ),
        ),
        migrations.AddField(
            model_name="wound",
            name="character_sheet",
            field=models.ForeignKey(
                blank=True,
                help_text="The wounded character.",
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="wounds",
                to="arxii.charactersheet",
            ),
        ),
        migrations.AddField(
            model_name="wound",
            name="kind",
            field=models.CharField(
                choices=[("major", "Major"), ("minor", "Minor")],
                default="major",
                help_text="Major: one blow at or past the major-wound threshold. Minor: one round's damage below that threshold.",
                max_length=10,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="treatmentattempt",
            name="target_wound",
            field=models.ForeignKey(
                blank=True,
                help_text="The wound this attempt mended or tried to mend (#5436). Blank for a treatment that names no wound.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="treatment_attempts",
                to="arxii.wound",
            ),
        ),
        migrations.AddField(
            model_name="combatroundaction",
            name="focused_wound",
            field=models.ForeignKey(
                blank=True,
                help_text="The wound of the ally a declared heal names (#5436); null mends the largest.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="arxii.wound",
            ),
        ),
        migrations.AddField(
            model_name="sceneactionrequest",
            name="target_wound",
            field=models.ForeignKey(
                blank=True,
                help_text="The wound a mending treatment names (#5436); blank mends the largest.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="arxii.wound",
            ),
        ),
    ]
