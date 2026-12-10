"""Rename the call-up of a gift's substance to conjuring (#5406).

Schema only. ``PrimumCallUp`` becomes ``PrimumConjuring`` (play state: rows live only while a
caster stays or a scene lasts), its three constraints are removed and added again under the
new names (``RenameModel`` does not rename constraints), and two columns are renamed:
``ResonanceEnvironmentConfig.substance_call_up_anima`` (a staff-tuned value that survives the
rename) and ``CharacterEngagement.last_called_up_round`` (play state). No row is moved.
"""

import django.core.validators
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0182_per_face_invitations"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="primumcallup",
            name="magic_primumcallup_one_owner",
        ),
        migrations.RemoveConstraint(
            model_name="primumcallup",
            name="magic_primumcallup_caster_unique",
        ),
        migrations.RemoveConstraint(
            model_name="primumcallup",
            name="magic_primumcallup_scene_unique",
        ),
        migrations.RenameModel(
            old_name="PrimumCallUp",
            new_name="PrimumConjuring",
        ),
        migrations.AlterField(
            model_name="primumconjuring",
            name="amount_added",
            field=models.PositiveIntegerField(
                help_text="The Primum the conjuring added to the place."
            ),
        ),
        migrations.AlterField(
            model_name="primumconjuring",
            name="caster",
            field=models.ForeignKey(
                blank=True,
                help_text="The caster who conjured it. Set exactly one of caster and scene.",
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="primum_conjurings",
                to="arxii.charactersheet",
            ),
        ),
        migrations.AlterField(
            model_name="primumconjuring",
            name="room_profile",
            field=models.ForeignKey(
                help_text="The place the Primum was conjured in.",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="primum_conjurings",
                to="arxii.roomprofile",
            ),
        ),
        migrations.AlterField(
            model_name="primumconjuring",
            name="scene",
            field=models.ForeignKey(
                blank=True,
                help_text="The scene the conjuring lasts for. Set exactly one of caster and scene.",
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="primum_conjurings",
                to="arxii.scene",
            ),
        ),
        migrations.AlterField(
            model_name="primumconjuring",
            name="substance",
            field=models.ForeignKey(
                help_text="The substance conjured.",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="conjurings",
                to="arxii.substance",
            ),
        ),
        migrations.AddConstraint(
            model_name="primumconjuring",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("caster__isnull", False), ("scene__isnull", True)),
                    models.Q(("caster__isnull", True), ("scene__isnull", False)),
                    _connector="OR",
                ),
                name="magic_primumconjuring_one_owner",
            ),
        ),
        migrations.AddConstraint(
            model_name="primumconjuring",
            constraint=models.UniqueConstraint(
                condition=models.Q(("caster__isnull", False)),
                fields=("room_profile", "substance", "caster"),
                name="magic_primumconjuring_caster_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="primumconjuring",
            constraint=models.UniqueConstraint(
                condition=models.Q(("scene__isnull", False)),
                fields=("room_profile", "substance", "scene"),
                name="magic_primumconjuring_scene_unique",
            ),
        ),
        migrations.RenameField(
            model_name="resonanceenvironmentconfig",
            old_name="substance_call_up_anima",
            new_name="substance_conjure_anima",
        ),
        migrations.AlterField(
            model_name="resonanceenvironmentconfig",
            name="substance_conjure_anima",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text=(
                    "Anima one conjuring costs, raising the place's Primum by one step. "
                    "Shared by every caster who conjures it together; never refused for lack "
                    "of anima."
                ),
                verbose_name="Anima to conjure Primum",
            ),
        ),
        migrations.AlterField(
            model_name="resonanceenvironmentconfig",
            name="substance_place_cap_pct",
            field=models.PositiveSmallIntegerField(
                default=50,
                help_text=(
                    "Largest discount (a place of matching magic) or surcharge (a hostile "
                    "place) on conjuring, as a percent. The place's magnitude sets it, up to "
                    "this. 0 to 100."
                ),
                validators=[django.core.validators.MaxValueValidator(100)],
                verbose_name="Largest place discount or surcharge (%)",
            ),
        ),
        migrations.RenameField(
            model_name="characterengagement",
            old_name="last_called_up_round",
            new_name="last_conjured_round",
        ),
        migrations.AlterField(
            model_name="characterengagement",
            name="last_conjured_round",
            field=models.PositiveIntegerField(
                blank=True,
                help_text=(
                    "The combat round number in which this character last conjured her gift's "
                    "substance with no technique (#5018). Once a round, like dig deep, and kept "
                    "separately from it."
                ),
                null=True,
            ),
        ),
    ]
