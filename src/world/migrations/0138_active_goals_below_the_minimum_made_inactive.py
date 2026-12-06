"""An active goal that holds fewer points than the minimum is made inactive (#5381).

Step 1 of 2. The next-but-one migration adds a check constraint: an active goal holds at
least ``MIN_ACTIVE_GOAL_POINTS`` (1) point. Until then only the service and the serializer
enforced it, and the admin could save an active goal with none (before #5381 a goal with
no points was a note to yourself). PostgreSQL validates every existing row when the
constraint is added, so a row like that would stop the deploy.

Data only. ``CharacterGoal`` is play state: this changes one column on rows that already
exist, deletes nothing and creates nothing. An inactive goal keeps its title, its
description and its journal entries, and its player can take it up again with points. On
production's dump of 2026-12-06 the table holds no rows, so the migration is expected to
touch none; on an empty table it does nothing.

The reverse does nothing: which goals were changed is not kept, and an inactive goal is a
valid goal under the old rules too.
"""

from django.db import migrations

#: ``world.goals.constants.MIN_ACTIVE_GOAL_POINTS`` and ``GoalStatus``, as the values they
#: held when this migration was written (a migration never imports app code).
MIN_ACTIVE_GOAL_POINTS = 1
ACTIVE = "active"
INACTIVE = "inactive"


def make_empty_goals_inactive(apps, schema_editor):
    CharacterGoal = apps.get_model("arxii", "CharacterGoal")
    CharacterGoal.objects.filter(status=ACTIVE, points__lt=MIN_ACTIVE_GOAL_POINTS).update(
        status=INACTIVE
    )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0137_action_attempt_phrase_aim_and_source"),
    ]

    operations = [
        migrations.RunPython(make_empty_goals_inactive, migrations.RunPython.noop),
    ]
