"""Goals become one list, step 2 of 3: renumber each character's goals 1..n (#5381).

A goal's number (``ordinal``) was counted within short term and within long term, so one
character could hold a short term goal 1 and a long term goal 1. With one list the number
has to be unique for the character. Each character's goals are renumbered from 1: the
short term goals first, in the order of their old numbers, then the long term goals in
the order of theirs. A character who held only short term goals keeps every number.

Data only. ``CharacterGoal`` is play state, not authored content. The migration writes one
column on rows that already exist and creates nothing. It reads the table once and writes
back only the rows whose number changes, so an empty table, and a table that is already
numbered this way, are left untouched: running it twice changes nothing.

The reverse does nothing. The old numbering cannot be rebuilt once 0122 has dropped the
column, and the numbers this leaves are unique for each character, which is all the
constraint 0120's reverse restores asks for.
"""

from django.db import migrations
from django.db.models import Case, IntegerField, Value, When

SHORT_TERM = "short_term"
BATCH_SIZE = 500


def renumber_goals(apps, schema_editor):
    CharacterGoal = apps.get_model("arxii", "CharacterGoal")

    # One read of the whole table: each character's goals together, short term before
    # long term, each in the order of its old number (the id settles a tie).
    goals = CharacterGoal.objects.annotate(
        term_order=Case(
            When(horizon=SHORT_TERM, then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        )
    ).order_by("character_id", "term_order", "ordinal", "pk")

    changed = []
    last_character_id = None
    number = 0
    for goal in goals:
        if goal.character_id != last_character_id:
            last_character_id = goal.character_id
            number = 0
        number += 1
        if goal.ordinal != number:
            goal.ordinal = number
            changed.append(goal)

    if changed:
        CharacterGoal.objects.bulk_update(changed, ["ordinal"], batch_size=BATCH_SIZE)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0130_goal_drop_horizon_constraint"),
    ]

    operations = [
        migrations.RunPython(renumber_goals, migrations.RunPython.noop),
    ]
