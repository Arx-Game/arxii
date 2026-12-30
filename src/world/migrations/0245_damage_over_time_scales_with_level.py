from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("arxii", "0244_fight_intensity_for_audere"),
    ]

    operations = [
        migrations.AddField(
            model_name="conditiondamageovertime",
            name="scales_with_level",
            field=models.BooleanField(
                default=False,
                help_text="When true, the base damage is what it deals at level 1, and it grows with the level the condition counts at, as a hit's damage does. Power estimates in the admin read it at level 1.",
            ),
        ),
    ]
