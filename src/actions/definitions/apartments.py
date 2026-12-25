"""What a resident decides about their apartment (#5819).

Whether their door may be forced, and putting their room back to its template.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.definitions.doors import ExitHere
from actions.inputs.kinds import InputKind, Target
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionContext, ActionResult, TargetType
from world.apartments.doors import apartment_behind, apartment_left_by
from world.apartments.models import ApartmentRoom
from world.apartments.services import restore_template_text

_NOT_YOUR_DOOR = "You can only do that at your own apartment door."


@dataclass
class _DoorForcingAction(Action):
    """Set whether the actor's own apartment door may be picked or broken."""

    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"exit": Target(ExitHere())}
    allows: ClassVar[bool]
    done: ClassVar[str]

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = kwargs["exit"]
        room = apartment_behind(exit_obj) or apartment_left_by(exit_obj)
        if room is None or room.resident_id != actor.pk:
            return ActionResult(success=False, message=_NOT_YOUR_DOOR)
        room.allows_forcing = self.allows
        room.save(update_fields=["allows_forcing"])
        return ActionResult(success=True, message=self.done)


@dataclass
class AllowDoorForcingAction(_DoorForcingAction):
    """Let others try to pick or break your apartment door."""

    key: str = "allow_door_forcing"
    name: str = "Allow Forcing"
    icon: str = "lock-open"
    allows: ClassVar[bool] = True
    done: ClassVar[str] = "Your door can now be picked or broken."


@dataclass
class ForbidDoorForcingAction(_DoorForcingAction):
    """Stop anyone picking or breaking your apartment door."""

    key: str = "forbid_door_forcing"
    name: str = "Forbid Forcing"
    icon: str = "lock"
    allows: ClassVar[bool] = False
    done: ClassVar[str] = "Your door can no longer be picked or broken."


@dataclass
class RestoreRoomTemplateAction(Action):
    """Put your apartment room back to the name and description it came with."""

    key: str = "restore_room_template"
    name: str = "Restore Room"
    icon: str = "home"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        here = actor.location
        room = ApartmentRoom.objects.filter(
            room_profile_id=None if here is None else here.pk, resident_id=actor.pk
        ).first()
        if room is None:
            return ActionResult(success=False, message="Go to your own apartment room first.")
        restore_template_text(room)
        return ActionResult(
            success=True, message="Your room has its original name and description again."
        )
