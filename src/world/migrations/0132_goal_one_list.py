"""Goals become one list, step 3 of 3: remove the horizon and number goals by character (#5381).

0120 dropped the old unique constraint and 0121 renumbered each character's goals 1..n.
This removes ``CharacterGoal.horizon``, orders goals by their number alone, and adds the
unique constraint on (character, ordinal), which every row 0121 left already meets.

Schema only. Data disposition (ADR-0237): ``RemoveField CharacterGoal.horizon`` on a
play-state table; the short term or long term label is deliberately discarded (owner
ruling 2026-12-06), and the goal numbers were carried across by 0121.

Reversing it puts the column back as short term on every row, the field's old default.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0131_goal_renumber_one_list"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="charactergoal",
            options={"ordering": ["character_id", "ordinal"]},
        ),
        migrations.RemoveField(
            model_name="charactergoal",
            name="horizon",
        ),
        migrations.AddConstraint(
            model_name="charactergoal",
            constraint=models.UniqueConstraint(
                fields=("character", "ordinal"),
                name="goal_ordinal_unique_per_character",
            ),
        ),
    ]
