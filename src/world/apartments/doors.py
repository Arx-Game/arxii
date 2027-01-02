"""The rules of a door: which room its lock guards, and an apartment's own rules (#5819).

A door is two exits, one each way. A lock or bars on either of them guard one of the two
rooms (``room_the_lock_guards``): they stop a stranger going in and never stop anyone
coming out (#5829). An apartment's door stands in its hall and always guards the bedroom.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from django.db.models import Q
from django.utils import timezone

from evennia_extensions.services.exits import profile_of, unfound_secret_exits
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
    """The room that a lock or bars on ``exit_obj`` guard, and whose standing opens them.

    At an apartment, the bedroom. Within one building, the room this door cuts off from
    the building's entry. Else, of the two rooms: the one in a building, then the one let
    to someone other than its owner, then the one that has an owner, then the one the exit
    leads into (#5829).
    """
    apartment = apartment_behind(exit_obj)
    if apartment is not None:
        return apartment.room_profile.objectdb
    here, there = exit_obj.location, exit_obj.destination
    if apartment_left_by(exit_obj) is not None or here is None or there is None:
        return here
    inner = _room_cut_off(exit_obj)
    if inner is not None:
        return inner
    return here if _claim(here) > _claim(there) else there


def _claim(room: ObjectDB) -> tuple[bool, bool, bool]:  # noqa: OBJECTDB_PARAM - any room
    """In a building, let, owned: compared to tell which side of a door is held closer."""
    from world.buildings.room_services import building_for_room  # noqa: PLC0415
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import effective_owner, is_owner  # noqa: PLC0415

    profile = room.room_profile_or_none
    if profile is None:
        return False, False, False
    now = timezone.now()
    tenancies = (
        row
        for row in profile.cached_location_tenancies
        if row.kind == LocationRole.TENANT and (row.ends_at is None or row.ends_at > now)
    )
    # An owner's own tenancy (their home) sets no room of theirs apart from the rest.
    let = any(
        row.tenant_persona is None or not is_owner(row.tenant_persona, room) for row in tenancies
    ) or any(row.ended_at is None for row in profile.cached_location_ownerships)
    return building_for_room(room) is not None, let, effective_owner(room) is not None


def _room_cut_off(exit_obj: ObjectDB):
    """Which of the door's rooms cannot reach the building's entry without it, else None."""
    return _side_cut_off(exit_obj, _cut_without(exit_obj))


def _side_cut_off(exit_obj: ObjectDB, cut: set[int] | None):
    """Which of the door's rooms is among the ``cut`` ones (``_cut_without``), when one is."""
    if cut is None:
        return None
    here, there = exit_obj.location, exit_obj.destination
    if (here.pk in cut) == (there.pk in cut):
        return None
    return here if here.pk in cut else there


def _cut_without(exit_obj: ObjectDB, *, held_too: bool = False) -> set[int] | None:
    """The rooms that cannot reach the building's entry without this door.

    None when the door does not join two rooms of one building that has an entry. With
    ``held_too``, a door that is locked or barred counts as no way through either.
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.areas.grid_services import stranded_rooms  # noqa: PLC0415
    from world.buildings.room_services import building_for_room, exit_pair  # noqa: PLC0415

    here, there = exit_obj.location, exit_obj.destination
    building = building_for_room(here)
    if building is None or building.entry_room is None or building_for_room(there) != building:
        return None
    room_ids = set(
        RoomProfile.objects.filter(area=building.area).values_list("objectdb_id", flat=True)
    )
    dropped = {each.pk for each in exit_pair(exit_obj)}
    if held_too:
        dropped |= _held_exit_ids(room_ids)
    return stranded_rooms(
        anchor_room_id=building.entry_room.objectdb_id,
        room_ids=room_ids,
        drop_exit_ids=frozenset(dropped),
    )


def _held_exits(room_ids: set[int]) -> QuerySet:
    """The locked or barred exits between these rooms."""
    from world.areas.grid_services import exits_for_rooms  # noqa: PLC0415

    return exits_for_rooms(room_ids).filter(
        Q(exit_profile__is_locked=True)
        | Q(
            exit_profile__bars_details__isnull=False,
            exit_profile__bars_details__dissolved_at__isnull=True,
        )
    )


def _held_exit_ids(room_ids: set[int]) -> set[int]:
    """Both exits of every locked or barred door between these rooms."""
    from world.buildings.room_services import exit_pair  # noqa: PLC0415

    return {half.pk for each in _held_exits(room_ids) for half in exit_pair(each)}


def guards_turned_by_a_new_way(
    room_a: ObjectDB, room_b: ObjectDB
) -> list[tuple[ObjectDB, ObjectDB | None]]:
    """The locks and bars that would guard another room once a way joins these two rooms.

    Each is the exit holding it, and the exit of the same door that would still guard the
    same room, or None when neither would.
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.buildings.room_services import building_for_room, exit_pair  # noqa: PLC0415

    building = building_for_room(room_a)
    room_ids = set(
        RoomProfile.objects.filter(area=building.area).values_list("objectdb_id", flat=True)
    )
    turned = []
    for held in _held_exits(room_ids):
        if apartment_behind(held) or apartment_left_by(held):
            continue
        cut = _cut_without(held)
        inner = _side_cut_off(held, cut)
        # A way that does not go round this door changes nothing about it.
        if inner is None or (room_a.pk in cut) == (room_b.pk in cut):
            continue
        # With a way round, the closer-held room is guarded, else the one the exit leads into.
        here, there = held.location, held.destination
        after = here if _claim(here) > _claim(there) else there
        if after == inner:
            continue
        way_in = None
        if _claim(here) == _claim(there):
            way_in = next((each for each in exit_pair(held)[1:] if each.destination == inner), None)
        turned.append((held, way_in))
    return turned


def move_guard(held: ObjectDB, way_in: ObjectDB) -> None:
    """Move the lock and bars on ``held`` to ``way_in``, the other exit of its door.

    The stronger lock and the stronger bars stay where both exits hold one.
    """
    from evennia_extensions.models import ExitProfile  # noqa: PLC0415
    from evennia_extensions.services.exits import is_locked, set_locked  # noqa: PLC0415
    from world.room_features.models import ExitBarsDetails  # noqa: PLC0415

    target = ExitProfile.get_or_create_for_exit(way_in)
    if is_locked(held):
        level = profile_of(held).lock_level
        target.lock_level = max(level, target.lock_level) if is_locked(way_in) else level
        target.save(update_fields=["lock_level"])
        set_locked(way_in, True)
        set_locked(held, False)
    bars = ExitBarsDetails.objects.filter(exit_profile_id=held.pk).active().first()
    if bars is None:
        return
    there = ExitBarsDetails.objects.filter(exit_profile_id=way_in.pk).active().first()
    ExitBarsDetails.objects.update_or_create(
        exit_profile=target,
        defaults={
            "level": max(bars.level, there.level if there else 0),
            "installed_at": bars.installed_at,
            "last_upgraded_at": bars.last_upgraded_at,
            "dissolved_at": None,
        },
    )
    bars.dissolved_at = timezone.now()
    bars.save(update_fields=["dissolved_at"])


def holding_halves(exit_obj: ObjectDB) -> list[ObjectDB]:
    """The exits of this door that are locked or barred, ``exit_obj`` or the way back.

    At an apartment only ``exit_obj`` itself is asked, as before (#5819).
    """
    from evennia_extensions.services.exits import is_locked  # noqa: PLC0415
    from world.buildings.room_services import exit_pair  # noqa: PLC0415
    from world.room_features.models import ExitBarsDetails  # noqa: PLC0415

    halves = exit_pair(exit_obj)
    # An exit with no profile has no lock and no bars, and is asked nothing more.
    profiled = [each.pk for each in halves if profile_of(each) is not None]
    if not profiled:
        return []
    barred = set(
        ExitBarsDetails.objects.filter(exit_profile_id__in=profiled)
        .active()
        .values_list("exit_profile_id", flat=True)
    )
    held = [each for each in halves if each.pk in barred or is_locked(each)]
    if held and (apartment_behind(exit_obj) or apartment_left_by(exit_obj)):
        return [each for each in held if each.pk == exit_obj.pk]
    return held


def rooms_the_door_opens_to(exit_obj: ObjectDB, persona: Persona) -> list[tuple]:
    """Each exit of this door whose guarded room ``persona`` may lock, with that room."""
    from world.buildings.room_services import exit_pair  # noqa: PLC0415
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415

    found = []
    for half in exit_pair(exit_obj):
        room = room_the_lock_guards(half)
        # TENANT (#3902): locking a door is access control, which a guest key is not.
        if room is not None and has_standing(persona, room, at_least=LocationRole.TENANT):
            found.append((half, room))
    return found


def exits_a_lock_moves(exit_obj: ObjectDB, persona: Persona) -> list[ObjectDB]:
    """What locking ``exit_obj`` locks: itself, or the way back where only that one guards
    a room of ``persona``'s, or both (``_between_own_rooms``). From inside a bedroom, its door.
    """
    room = apartment_left_by(exit_obj)
    if room is not None:
        return [room.door.objectdb]
    return _between_own_rooms(exit_obj, persona) or [
        rooms_the_door_opens_to(exit_obj, persona)[0][0]
    ]


def exits_bars_go_on(exit_obj: ObjectDB, persona: Persona) -> list[ObjectDB]:
    """The exits that bars ordered at ``exit_obj`` go on: itself, or ``_between_own_rooms``."""
    return _between_own_rooms(exit_obj, persona) or [exit_obj]


def _between_own_rooms(exit_obj: ObjectDB, persona: Persona) -> list[ObjectDB]:
    """The exits to shut of a door whose exits guard different rooms, both ``persona``'s.

    Both, while each room has another way out that is not locked or barred. When this door is
    the last way out of one of them, only the exit that guards that room: its lock keeps
    people out and lets them leave. None for any other door.
    """
    opens = rooms_the_door_opens_to(exit_obj, persona)
    if len(opens) < 2 or opens[0][1] == opens[1][1]:  # noqa: PLR2004 - a door's two exits
        return []
    cut = _cut_without(exit_obj, held_too=True)
    if cut is None:
        return []
    last_way_out = [half for half, room in opens if room.pk in cut]
    if len(last_way_out) == len(opens):
        return []
    return last_way_out or [half for half, _ in opens]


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

    Any room's secret exits that the viewer has not found (#6300). In a hall, also the
    doors of residents who are away, except the viewer's own and those they hold a key to.
    One query for a hall, none for a room with neither once read.
    """
    if room is None or viewer is None or viewer.is_story_runner:
        return set()
    return {each.pk for each in unfound_secret_exits(room, viewer)} | _absent_residents_doors(
        room, viewer
    )


def _absent_residents_doors(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - any room, a hall or not
    viewer: ObjectDB,  # noqa: OBJECTDB_PARAM - the looking character
) -> set[int]:
    """The doors of this hall that stay unseen while their residents are away (#5819)."""
    from world.locations.models import LocationTenancy  # noqa: PLC0415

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
