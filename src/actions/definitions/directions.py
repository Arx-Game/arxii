"""Directions to a public place (#6062). They show the way and never move the character."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Text
from actions.types import ActionResult, TargetType
from core.plain_names import plain

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.areas.services import WhereRoom

NO_SUCH_PLACE = "No public place, and nobody on the where list, goes by that name."
NO_PUBLIC_PATH = "There's no clear public path there."
NO_DIRECTIONS = "You aren't following any directions."
#: How many places a name that fits several is answered with.
NAMES_SHOWN = 10


def _rooms_of_people_named(listing: list[WhereRoom], name: str) -> dict[int, str]:
    """The rooms the where list shows a person of this name in, by room id."""
    name = plain(name.strip())
    return {
        room.room_id: f"{person.name}: {room.room_name}"
        for room in listing
        for person in room.people
        if name in (plain(person.name), plain(person.first_name))
    }


@dataclass
class DirectionsAction(Action):
    """Show the way to a room. Kwargs: ``target`` (a room id, from the web) or ``place`` (typed).

    A typed name is a person on the where list first, then a public room or its building.
    With neither, the directions already being followed are said again.
    """

    key: str = "directions"
    name: str = "Directions"
    icon: str = "route"
    category: str = "movement"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"place": Text(optional=True)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.areas.directions import (  # noqa: PLC0415
            current_directions,
            start_directions,
        )

        place = str(kwargs.get("place") or "").strip()
        if not place and kwargs.get("target") is None:
            following = current_directions(actor)
            if following is None:
                return ActionResult(success=False, message=NO_DIRECTIONS)
            return ActionResult(success=True, message=following.line)
        if actor.location is None:
            return ActionResult(success=False, message=NO_PUBLIC_PATH)
        destination, refusal = self._destination(actor, place, kwargs.get("target"))
        if destination is None:
            return ActionResult(success=False, message=refusal)
        if destination == actor.location:
            return ActionResult(success=False, message="You're already there.")
        directions = start_directions(actor, destination)
        actor.send_room_state()
        if directions is None:
            return ActionResult(success=False, message=NO_PUBLIC_PATH)
        return ActionResult(success=True, message=directions.line)

    @staticmethod
    def _destination(actor: ObjectDB, place: str, target: Any) -> tuple[ObjectDB | None, str]:
        """The room meant: an open one, or any the where list shows somebody in.

        The list holds rooms no search finds: the halls of generated apartments.
        """
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.areas.public_rooms import (  # noqa: PLC0415
            open_rooms,
            place_label,
            rooms_meant,
        )
        from world.areas.services import where_listing  # noqa: PLC0415

        listing = where_listing(actor.active_account)
        if not place:
            if not str(target).isdigit():
                return None, NO_PUBLIC_PATH
            listed = any(room.room_id == int(target) for room in listing)
            rooms = RoomProfile.objects.all() if listed else open_rooms()
            found = rooms.filter(pk=target).first()
            return (found.objectdb, "") if found else (None, NO_PUBLIC_PATH)
        people = _rooms_of_people_named(listing, place)
        found = (
            list(RoomProfile.objects.filter(pk__in=people).select_related("objectdb"))
            if people
            else rooms_meant(place)
        )
        if not found:
            return None, NO_SUCH_PLACE
        if len(found) == 1:
            return found[0].objectdb, ""
        names = [people.get(profile.pk) or place_label(profile) for profile in found]
        more = f"\n  and {len(names) - NAMES_SHOWN} more" if len(names) > NAMES_SHOWN else ""
        choices = "\n".join(f"  {name}" for name in names[:NAMES_SHOWN])
        return None, f"Several places fit that name:\n{choices}{more}"


@dataclass
class StopDirectionsAction(Action):
    """Put the directions away."""

    key: str = "stop_directions"
    name: str = "Stop Directions"
    icon: str = "x"
    category: str = "movement"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.areas.directions import current_directions, stop_directions  # noqa: PLC0415

        if current_directions(actor) is None:
            return ActionResult(success=False, message=NO_DIRECTIONS)
        stop_directions(actor)
        actor.send_room_state()
        return ActionResult(success=True, message="Directions stopped.")
