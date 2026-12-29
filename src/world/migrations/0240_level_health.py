"""Create the table of health typed by hand for each level (#6078). Schema only."""

import django.core.validators
from django.db import migrations, models

import core.table_cache


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0239_mute_covers_one_character"),
    ]

    operations = [
        migrations.CreateModel(
            name="LevelHealth",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "level",
                    models.PositiveSmallIntegerField(
                        unique=True, validators=[django.core.validators.MinValueValidator(1)]
                    ),
                ),
                (
                    "character",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Health a character has from her level. Stamina, vows and threads add to it. Blank uses the class health rates.",
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "mook",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Health of an enemy of this tier at this level, before the scene's risk and a large party change it. Blank uses the tier's base health.",
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "elite",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Health of an enemy of this tier at this level, before the scene's risk and a large party change it. Blank uses the tier's base health.",
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "boss",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Health of an enemy of this tier at this level, before the scene's risk and a large party change it. Blank uses the tier's base health.",
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
            ],
            options={
                "verbose_name": "Health by level",
                "verbose_name_plural": "Health by level",
                "ordering": ["level"],
            },
            bases=(core.table_cache.TableCachedModel, models.Model),
        ),
    ]
