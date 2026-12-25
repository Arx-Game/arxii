"""Apartment acts (#5819): the Visitor's Entry, and what a resident decides about their room.

The Visitor's Entry stands in a Circle and takes a key holder straight to a bedroom. A
resident chooses whether their door may be forced, and may put their room back to its
template.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.doors import ExitHere
from actions.definitions.movement import TraverseExitAction
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionContext, ActionResult, TargetType
from world.apartments.doors import apartment_behind, apartment_left_by, visitor_rooms
from world.apartments.models import ApartmentRoom
from world.apartments.services import restore_template_text
from world.scenes.services import active_persona_for_sheet

_NOT_YOUR_DOOR = "You can only do that at your own apartment door."
NO_ENTRIES_MESSAGE = "You have no key to any room from here. A resident can give you one."


def _entries(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[ApartmentRoom]:
    """The rooms the Visitor's Entry where ``actor`` stands lists for them."""
    sheet = actor.character_sheet
    if sheet is None or actor.location is None:
        return []
    return visitor_rooms(actor.location.pk, active_persona_for_sheet(sheet))


@dataclass(frozen=True)
class VisitorEntry(Shape):
    """A room the Visitor's Entry lists for the actor, by its resident's name.

    The value is the apartment. A name they hold no key under is not found, whether or
    not anyone of that name lives there.
    """

    needs_room: ClassVar[bool] = True

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, ApartmentRoom) and any(
            each.pk == value.pk for each in _entries(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, _entries(actor), lambda each: [each.door.objectdb.db_key])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return _entries(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        room_id = id_kwarg(raw_id)
        return next((each for each in _entries(actor) if each.pk == room_id), None)


@dataclass
class ListVisitorEntriesAction(Action):
    """List the rooms the Visitor's Entry can take you to."""

    key: str = "list_visitor_entries"
    name: str = "Visitor's Entry"
    icon: str = "door"
    category: str = "movement"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        names = [each.door.objectdb.db_key for each in _entries(actor)]
        if not names:
            return ActionResult(success=True, message=NO_ENTRIES_MESSAGE)
        return ActionResult(success=True, message="\n".join(["Visitor's Entry:", *names]))


@dataclass
class VisitAction(Action):
    """Walk from a Circle straight through a bedroom door you hold a key to."""

    key: str = "visit"
    name: str = "Visit"
    icon: str = "door"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"room": Target(VisitorEntry())}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        # The ordinary walk through that door, so locks, blocks, messages and followers
        # are what they would be in the hall.
        return TraverseExitAction().run(actor, target=kwargs["room"].door.objectdb)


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
