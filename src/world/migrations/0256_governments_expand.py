"""Governments and claimants, step 1 of 3 (#6197): add what the copy step fills."""

from __future__ import annotations

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0255_item_materials"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="successionlaw",
            options={
                "ordering": ["name"],
                "verbose_name": "Government",
                "verbose_name_plural": "Governments",
            },
        ),
        migrations.AlterField(
            model_name="successionlaw",
            name="derivation",
            field=models.CharField(
                "how it passes",
                choices=[
                    ("blood", "By blood"),
                    ("vote", "By vote"),
                    ("story", "Only by story"),
                ],
                help_text="Only 'By blood' names an heir; the settings below matter only to it.",
                max_length=30,
            ),
        ),
        migrations.AlterField(
            model_name="successionlaw",
            name="gender_tiebreak",
            field=models.CharField(
                "gender",
                blank=True,
                choices=[
                    ("", "No preference"),
                    ("female", "Daughters first"),
                    ("male", "Sons first"),
                    ("female_only", "Only women"),
                ],
                db_default="",
                default="",
                help_text=(
                    "Under 'Most powerful Gifted first', a preference gives way only to a whole "
                    "power tier: a level 11 son comes before a level 6 daughter, a level 10 son "
                    "does not. Under 'Eldest first', it decides between children of one age. "
                    "'Only women' never names a man."
                ),
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name="titleclaim",
            name="claimant_kin",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="arxii.kinsperson",
            ),
        ),
    ]
