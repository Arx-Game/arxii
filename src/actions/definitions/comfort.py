"""``comfort``: how comfortable the actor is where she stands (#1514, #1522, #5350).

Leads with the actor's own comfort: the room's exposure (climate, weather and style) after her
worn clothing mitigates it, a named band with the biting reasons (cold, heat, wet, injured).
The room's own comfort level follows as context. It is kept apart from the room's
description: the description is the player's trusted flavour, the comfort readout is the
mechanical arbiter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class ComfortAction(Action):
    """Read the actor's comfort band, what is biting, and the room's comfort level."""

    key: str = "comfort"
    name: str = "Comfort"
    icon: str = "thermometer"
    category: str = "perception"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.locations.character_comfort import character_comfort_summary  # noqa: PLC0415
        from world.locations.constants import COMFORT_LEVEL_LABELS  # noqa: PLC0415
        from world.locations.services import comfort_summary  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        me = character_comfort_summary(actor)
        lines = [f"|wYou feel {me.band.lower()}.|n"]
        if me.reasons:
            lines.append(f"  |x({', '.join(me.reasons)})|n")

        room_summary = comfort_summary(room)
        room_label = COMFORT_LEVEL_LABELS.get(room_summary.level, "")
        lines.append(f"|xThe room itself:|n {room_label} ({room_summary.level}/10)")
        return ActionResult(success=True, message="\n".join(lines))
