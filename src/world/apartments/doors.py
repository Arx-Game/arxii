"""The rules of an apartment's door: who opens it, who sees it, who may force it (#5819).

A bedroom's door stands in its hall, so the rules that ask about "the exit's room" ask
about the bedroom instead. Every other exit is left as it was.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from django.db.models import Q
from django.utils import timezone

from evennia_extensions.services.exits import profile_of
from world.apartments.models import ApartmentHall, ApartmentRoom
from world.apartments.types import ResidentRoomControls

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Persona


def apartment_behind(exit_obj: ObjectDB) -> ApartmentRoom | None:
    """The apartment whose hall-side door ``exit_obj`` is, else None."""
    profile = profile_of(exit_obj)
    if profile is None:
        return None
    try:
        return profile.apartment_room
    except ApartmentRoom.DoesNotExist:
        return None


def apartment_left_by(exit_obj: ObjectDB) -> ApartmentRoom | None:
    """The apartment ``exit_obj`` leads out of, else None."""
    location = exit_obj.location
    profile = None if location is None else location.room_profile_or_none
    if profile is None:
        return None
    try:
        return profile.apartment_room
    except ApartmentRoom.DoesNotExist:
        return None


def room_the_lock_guards(exit_obj: ObjectDB):
    """The room whose standing opens ``exit_obj``: the bedroom for its door."""
    room = apartment_behind(exit_obj)
    return exit_obj.location if room is None else room.room_profile.objectdb


def exit_a_lock_moves(exit_obj: ObjectDB) -> ObjectDB:
    """What locking ``exit_obj`` locks: from inside a bedroom, its door."""
    room = apartment_left_by(exit_obj)
    return exit_obj if room is None else room.door.objectdb


def forcing_refused(exit_obj: ObjectDB) -> bool:
    """Whether ``exit_obj`` is a door its resident has not let anyone pick or break."""
    room = apartment_behind(exit_obj)
    return room is not None and not room.allows_forcing


def visitor_rooms(circle_id: int, persona: Persona) -> list[ApartmentRoom]:
    """The bedrooms of a Circle's buildings ``persona`` holds a key or tenancy to.

    What the Visitor's Entry lists, their own room among them, in one query. Each room's
    door is loaded with it: the door bears the resident's name. A room that is not a
    Circle has none.
    """
    from world.locations.models import LocationTenancy  # noqa: PLC0415

    held = (
        LocationTenancy.objects.filter(tenant_persona=persona, room_profile__isnull=False)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()))
        .values("room_profile_id")
    )
    return list(
        ApartmentRoom.objects.filter(site__circle_id=circle_id, room_profile_id__in=held)
        .select_related("door__objectdb")
        .order_by("door__objectdb__db_key", "pk")
    )


def resident_room_controls(room_id: int, sheet_id: int) -> ResidentRoomControls | None:
    """What the room panel needs when a resident stands in their own apartment room.

    None anywhere else. ``exit_id`` is the way out, which the door actions are aimed at.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    room = ApartmentRoom.objects.filter(room_profile_id=room_id, resident_id=sheet_id)
    room = room.select_related("hall").first()
    if room is None:
        return None
    way_out = (
        ObjectDB.objects.filter(db_location_id=room_id, db_destination_id=room.hall.room_profile_id)
        .values_list("pk", flat=True)
        .first()
    )
    if way_out is None:
        return None
    return ResidentRoomControls(way_out, room.allows_forcing, room.has_own_text)


def _resident_is_active() -> Q:
    """The residents whose doors show: their player is about, and they are not gone.

    Away is only no sign-in for 30 days or a declared hiatus (``activity_state``). A
    captured or comatose character whose player is about keeps their door.
    """
    from world.character_sheets.types import ActivityState, LifecycleState  # noqa: PLC0415

    return Q(resident__activity_state=ActivityState.ACTIVE) & ~Q(
        resident__lifecycle_state__in=(LifecycleState.RETIRED, LifecycleState.DEAD)
    )


def door_is_withheld(exit_obj: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM - any exit
    """Whether ``exit_obj`` is a door strangers are not shown: its resident is away."""
    return ApartmentRoom.objects.filter(door_id=exit_obj.pk).exclude(_resident_is_active()).exists()


def without_apartments(rooms: QuerySet) -> QuerySet:
    """``rooms`` (room profiles) less every generated hall and bedroom.

    For the ordinary room lists and searches, which they would fill. Two joins on the
    room's own key, so nothing is read for each one left out.
    """
    return rooms.filter(apartment_room__isnull=True, apartment_hall__isnull=True)


def without_apartment_doors(found: list) -> list:
    """``found`` less any apartment door. Asks the database only when an exit is among them."""
    exits = [each.pk for each in found if each.db_destination_id is not None]
    if not exits:
        return found
    doors = set(ApartmentRoom.objects.filter(door_id__in=exits).values_list("door_id", flat=True))
    return [each for each in found if each.pk not in doors]


def unstrikable_door_ids(object_ids: Iterable[int]) -> set[int]:
    """Which of these are doors no blow may land on, in one query.

    A door that may not be forced, and an absent resident's door, which strangers
    are not shown at all.
    """
    return set(
        ApartmentRoom.objects.filter(door_id__in=list(object_ids))
        .filter(Q(allows_forcing=False) | ~_resident_is_active())
        .values_list("door_id", flat=True)
    )


def hidden_door_ids(
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any room, a hall or not
    viewer: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the looking character
) -> set[int]:
    """The doors in ``room`` that ``viewer`` neither sees, names nor walks through.

    In a hall: the doors of residents who are away, except the viewer's own and those
    they hold a key to. One query for a hall, none for any other room once read.
    """
    from world.locations.models import LocationTenancy  # noqa: PLC0415

    if room is None or viewer is None or viewer.is_story_runner:
        return set()
    profile = room.room_profile_or_none
    if profile is None:
        return set()
    try:
        hall = profile.apartment_hall
    except ApartmentHall.DoesNotExist:
        return set()
    held = (
        LocationTenancy.objects.filter(
            tenant_persona__character_sheet_id=viewer.pk, room_profile__isnull=False
        )
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()))
        .values("room_profile_id")
    )
    return set(
        ApartmentRoom.objects.filter(hall=hall)
        .exclude(_resident_is_active())
        .exclude(resident_id=viewer.pk)
        .exclude(room_profile_id__in=held)
        .values_list("door_id", flat=True)
    )
