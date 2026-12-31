from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0251_filed_houses_hold_their_land"),
    ]

    operations = [
        migrations.AddField(
            model_name="escalationcurve",
            name="ceiling",
            field=models.PositiveIntegerField(
                default=10,
                help_text="How intense the fight gets from its rounds, knockouts and boss moments. Three things go past it and raise it by as much: a blow that could kill a character, a character starting to bleed out, and a GM's dramatic beat.",
            ),
        ),
        migrations.RemoveField(
            model_name="escalationcurve",
            name="can_peak",
        ),
    ]
