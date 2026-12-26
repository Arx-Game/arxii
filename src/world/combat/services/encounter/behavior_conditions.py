"""Behavior-altering conditions on opponents."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

    from world.conditions.models import ConditionInstance


def _new_behavior_altering_conditions(objectdb_id: int, since: datetime) -> list[ConditionInstance]:
    """Behavior-altering rows in force on *objectdb_id* that were applied since *since*."""
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.conditions.services import in_force_q  # noqa: PLC0415

    return list(
        ConditionInstance.objects.filter(
            in_force_q(),
            target_id=objectdb_id,
            condition__category__alters_behavior=True,
            applied_at__gte=since,
        ).select_related("condition")
    )


def _has_active_behavior_altering_condition(objectdb_id: int) -> bool:
    """True if *objectdb_id* currently carries an active behavior-altering condition.

    Mirrors ``CharacterSheet.in_control``'s canonical active-condition read
    (ADR-0024).
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.conditions.services import in_force_q  # noqa: PLC0415

    return ConditionInstance.objects.filter(
        in_force_q(),
        target_id=objectdb_id,
        condition__category__alters_behavior=True,
    ).exists()
