"""Goals become one list, step 1 of 3: drop the numbering rule that needs a horizon (#5381).

The owner ruled on 2026-12-06 that goals have no short term and long term. A goal's
number was unique within (character, horizon); it becomes unique within the character.
This migration only drops the old unique constraint, so that 0121 can renumber each
character's goals 1..n without two rows ever breaking a rule that is still in force.
0122 then removes the column and adds the new constraint.

Schema only. Reversing it puts the old constraint back, which holds: 0122's reverse
restores ``horizon`` as short term on every row, and 0121 left the numbers unique for
each character.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0119_goal_bonus_usage"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="charactergoal",
            name="goal_ordinal_unique_per_horizon",
        ),
    ]
