"""Hazard-response actions (#2846): the player's answer to a hazard prompt.

``hazard_endure`` (tough it out) and ``hazard_retreat`` (flee to safety) are
the two one-click dispatches on the hazard prompt card; cover-up and
seek-shade route through the existing outfit / room-position surfaces. Both
target SELF and resolve against the character's currently-prompted hazard
condition instance (any environmental hazard with a HazardResponseState).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused, RefusalReason
from actions.types import ActionContext, ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.models import ConditionInstance


def _prompted_hazard_instance(actor: ObjectDB) -> ConditionInstance | None:
    """The actor's unresolved hazard-prompted condition instance, or None."""
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    return (
        ConditionInstance.objects.filter(
            target=actor,
            resolved_at__isnull=True,
            hazard_response__isnull=False,
        )
        .select_related("condition", "current_stage")
        .first()
    )


def _cannot_now(reason: RefusalReason) -> ActionResult:
    """The shared line for an act that cannot be done now, with the reason it cannot."""
    return ActionResult(
        success=False, message=InputRefused(TARGET_UNAVAILABLE_MESSAGE, reason).user_message
    )


@dataclass
class HazardEndureAction(Action):
    """Tough it out: stay put and take what the hazard deals.

    PLACEHOLDER (#2846): v1 always succeeds — the design calls for a
    willpower-flavored check that is deliberately easy for characters whose
    own species carries the bane/allergy; the check wiring is a content-pass
    follow-through on the spec issue, not new machinery.
    """

    key: str = "hazard_endure"
    name: str = "Tough It Out"
    icon: str = "flame"
    category: str = "hazard"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.hazard_prompt import mark_endured  # noqa: PLC0415
        from world.game_clock.services import get_real_time_after_ic_delay  # noqa: PLC0415
        from world.species.sun_constants import ENDURE_IC_HOURS  # noqa: PLC0415

        instance = _prompted_hazard_instance(actor)
        if instance is None:
            return _cannot_now(RefusalReason.NO_HAZARD)
        hold = timedelta(hours=ENDURE_IC_HOURS)
        mark_endured(instance, until=get_real_time_after_ic_delay(hold))
        return ActionResult(
            success=True,
            message=("You grit your teeth and endure. You will not be moved, whatever it costs."),
            broadcast=f"{actor.key} stands firm against the elements.",
        )


@dataclass
class HazardRetreatAction(Action):
    """Retreat to safety: the auto-flee pathing, chosen consciously."""

    key: str = "hazard_retreat"
    name: str = "Retreat To Safety"
    icon: str = "door-open"
    category: str = "hazard"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.hazard_prompt import mark_responded  # noqa: PLC0415
        from world.species.sun_refuge import flee_to_sun_refuge  # noqa: PLC0415

        instance = _prompted_hazard_instance(actor)
        if instance is None:
            return _cannot_now(RefusalReason.NO_HAZARD)
        if not flee_to_sun_refuge(actor):
            return _cannot_now(RefusalReason.NO_SHELTER)
        # Shelter has usually ended the condition, and its row is gone with it.
        if instance.pk is not None:
            mark_responded(instance)
        return ActionResult(success=True, message="You retreat to cover.")
