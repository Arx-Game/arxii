from django.db import migrations
from django.db.models import Exists, OuterRef


def clear_values_behind_unticked_flags(apps, schema_editor):
    """Clear a stack limit or turn order number whose tick box is off (#5559).

    The next migration removes ``is_stackable`` and ``affects_turn_order``; afterwards
    ``max_stacks`` above 1 means the condition stacks and a non-zero
    ``turn_order_modifier`` means it moves the bearer in the round. A row with the box
    unticked and the number still set did neither, so the number is cleared and the row
    keeps behaving as it did.
    """
    templates = apps.get_model("arxii", "ConditionTemplate").objects
    templates.filter(is_stackable=False, max_stacks__gt=1).update(max_stacks=1)
    templates.filter(affects_turn_order=False).exclude(turn_order_modifier=0).update(
        turn_order_modifier=0
    )


def tick_flags_from_values(apps, schema_editor):
    """On reverse, tick each restored box from the field that replaced it."""
    templates = apps.get_model("arxii", "ConditionTemplate").objects
    stages = apps.get_model("arxii", "ConditionStage").objects
    templates.filter(max_stacks__gt=1).update(is_stackable=True)
    templates.exclude(turn_order_modifier=0).update(affects_turn_order=True)
    templates.filter(Exists(stages.filter(condition_id=OuterRef("pk")))).update(
        has_progression=True
    )


class Migration(migrations.Migration):
    """Data only: runs before 0199 removes the three ConditionTemplate tick boxes."""

    dependencies = [
        ("arxii", "0197_condition_stage_observer_description"),
    ]

    operations = [
        migrations.RunPython(clear_values_behind_unticked_flags, tick_flags_from_values),
    ]
