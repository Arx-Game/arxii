"""Functionary actions: list, place and remove the NPCs that anchor a room (#1766, #5350).

A Functionary is a non-piloted class-1 NPC that anchors a room's gameplay loops (you ``hire``
it to reach its services). Listing is open; placing and removing need the Builder permission,
read from the actor's account the way a ``perm()`` lock reads it. Thin over
``world.npc_services.functionaries``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.errors import (
    NOT_ABLE_MESSAGE,
    NOT_IN_ROOM_MESSAGE,
    TARGET_UNAVAILABLE_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.kinds import InputKind, Record, Text
from actions.inputs.shapes import NamedRow
from actions.prerequisites import Prerequisite
from actions.types import ActionResult, TargetType
from world.npc_services.models import NPCRole

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from evennia_extensions.models import RoomProfile

_BUILDER_PERM = "Builder"


def _all_roles(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return NPCRole.objects.all()


# A role, by its name (any case, else the start of one) or its number.
ANY_ROLE = NamedRow(NPCRole, _all_roles)


@dataclass
class BuilderPermissionPrerequisite(Prerequisite):
    """The actor's account holds the Builder permission.

    The account's permissions, the way a ``perm()`` lock reads them: Evennia's
    ``check_permstring`` on a character reads the character's own permissions (an account's
    only when it is a superuser), so a staff account puppeting an ordinary character was
    refused here (#3657 tranche 13).
    """

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        holder = actor.account or actor
        if holder.check_permstring(_BUILDER_PERM):
            return True, ""
        return False, NOT_ABLE_MESSAGE


def _room_profile(actor: ObjectDB) -> RoomProfile | None:  # noqa: OBJECTDB_PARAM - the actor
    from world.areas.services import get_room_profile  # noqa: PLC0415

    location = actor.location
    return None if location is None else get_room_profile(location)


@dataclass
class ListFunctionariesAction(Action):
    """List the functionaries standing in the actor's room."""

    key: str = "list_functionaries"
    name: str = "Functionaries Here"
    icon: str = "list"
    category: str = "npc_services"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.functionaries import functionaries_in_room  # noqa: PLC0415

        room = _room_profile(actor)
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        names = [each.display_name for each in functionaries_in_room(room)]
        if not names:
            return ActionResult(success=True, message="No functionaries are here.")
        return ActionResult(success=True, message="|wFunctionaries here:|n " + ", ".join(names))


@dataclass
class PlaceFunctionaryAction(Action):
    """Place a functionary of a role in the actor's room, under a name of its own if given."""

    key: str = "place_functionary"
    name: str = "Place Functionary"
    icon: str = "user-plus"
    category: str = "npc_services"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "role": Record(ANY_ROLE),
        "name": Text(optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [BuilderPermissionPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.functionaries import place_functionary  # noqa: PLC0415

        room = _room_profile(actor)
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        role = kwargs["role"]
        functionary = place_functionary(
            role=role, room=room, name_override=(kwargs.get("name") or "").strip()
        )
        return ActionResult(
            success=True, message=f"Placed {functionary.display_name} ({role.name}) here."
        )


@dataclass
class RemoveFunctionaryAction(Action):
    """Remove the functionary of a role from the actor's room."""

    key: str = "remove_functionary"
    name: str = "Remove Functionary"
    icon: str = "user-minus"
    category: str = "npc_services"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"role": Record(ANY_ROLE)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [BuilderPermissionPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.functionaries import remove_functionary  # noqa: PLC0415

        room = _room_profile(actor)
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        role = kwargs["role"]
        if not remove_functionary(role=role, room=room):
            refused = InputRefused(
                TARGET_UNAVAILABLE_MESSAGE, RefusalReason.NO_FUNCTIONARY, {"role": role.name}
            )
            return ActionResult(success=False, message=refused.user_message)
        return ActionResult(success=True, message=f"Removed the {role.name} functionary here.")
