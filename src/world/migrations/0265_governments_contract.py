"""Governments and claimants, step 3 of 3 (#6197): drop what step 2 carried across.

Data disposition (ADR-0237): restructure. The copy step before this one moved what these
columns held; ``chosen_heir`` was empty on every production row.
"""

from __future__ import annotations

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0264_governments_copy"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="titleclaim", name="houses_title_claim_one_claimant"
        ),
        migrations.RemoveConstraint(
            model_name="titleclaim", name="houses_title_claim_once_per_person"
        ),
        migrations.RemoveConstraint(
            model_name="titleclaim", name="houses_title_claim_once_per_house"
        ),
        migrations.RemoveField(model_name="titleclaim", name="house"),
        migrations.RemoveField(model_name="titleclaim", name="claimant"),
        migrations.RenameField(
            model_name="titleclaim", old_name="claimant_kin", new_name="claimant"
        ),
        migrations.AlterField(
            model_name="titleclaim",
            name="claimant",
            field=models.ForeignKey(
                help_text=(
                    "Who claims the title. A claim on a kingdom or an empire is public on the "
                    "realm page, so record it only once it is being pressed."
                ),
                on_delete=django.db.models.deletion.CASCADE,
                related_name="title_claims",
                to="arxii.kinsperson",
            ),
        ),
        migrations.AddConstraint(
            model_name="titleclaim",
            constraint=models.UniqueConstraint(
                fields=("title", "claimant"), name="houses_title_claim_once_per_person"
            ),
        ),
        migrations.RemoveField(model_name="successionlaw", name="enatic_tiebreak"),
        migrations.RemoveField(model_name="successionlaw", name="chosen_heir"),
    ]
