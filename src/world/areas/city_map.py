"""A city as one map (#6002): reading it, and putting rooms on it.

Every room outside a building is drawn on its city's map, whichever ward or neighborhood it
belongs to. ``grid_services.map_root`` says which map a room is on; the squares themselves
stay on ``RoomProfile``. Nothing here decides where a character can walk.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from evennia_extensions.models import ExitProfile, RoomProfile
from world.areas.constants import DIRECTIONS, UNFINISHED_ROOM_DESC, AreaLevel, GridOrigin
from world.areas.grid_services import (
    GridServiceError,
    create_exit,
    create_room,
    exits_for_rooms,
    exits_from_rooms,
    has_city_map,
    map_areas,
    map_root,
    rooms_sharing_map,
    suggest_fixture_key,
)
from world.areas.map_layout import MapRoom, MapWay, lay_out, points_right
from world.areas.models import Area
from world.areas.public_rooms import open_rooms

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

#: The group name for rooms that already stand on the shared map.
_ON_THE_MAP = "map"

#: The two ways a map moves over: sideways, or up and down.
_ACROSS, _UPRIGHT = "grid_x", "grid_y"


def _map_ways(exits: Iterable[ObjectDB]) -> list[MapWay]:
    """The exits named for a direction, as steps on the map. "in" or "gate" has no step."""
    ways: list[MapWay] = []
    for exit_obj in exits:
        spec = DIRECTIONS.get(exit_obj.db_key.strip().lower())
        if spec is not None:
            ways.append(
                MapWay(exit_obj.db_location_id, exit_obj.db_destination_id, spec.dx, spec.dy)
            )
    return ways


def _save_squares(profiles: list[RoomProfile]) -> None:
    RoomProfile.objects.bulk_update_with_reason(
        profiles,
        ["grid_x", "grid_y"],
        reason="A city's rooms move together; each square is set on the shared row first.",
    )


def settle_new_rooms(
    area: Area, new_room_ids: Collection[int], *, came_from: dict[int, int] | None = None
) -> None:
    """Put rooms that just joined ``area``'s map on it, where their exits say they belong.

    Rooms numbered together keep their positions relative to each other: those of one area,
    or of all the areas ``came_from`` gives the same former map. The rooms already on the map
    stay where they are. A building's rooms keep the squares they were given: that map is the
    building's own.
    """
    came_from = came_from or {}
    if not has_city_map(area) or not new_room_ids:
        return
    new = set(new_room_ids)
    profiles = {profile.pk: profile for profile in rooms_sharing_map(area)}
    squares = lay_out(
        [
            MapRoom(
                p.pk,
                came_from.get(p.area_id, p.area_id) if p.pk in new else _ON_THE_MAP,
                p.grid_x,
                p.grid_y,
                p.floor,
            )
            for p in profiles.values()
        ],
        _map_ways(exits_for_rooms(set(profiles))),
        base=_ON_THE_MAP,
    )
    moved = []
    for pk in new & set(squares):
        if (profiles[pk].grid_x, profiles[pk].grid_y) != squares[pk]:
            profiles[pk].grid_x, profiles[pk].grid_y = squares[pk]
            moved.append(profiles[pk])
    _save_squares(moved)


def settle_edited_area(area: Area, *, old_map: Area, old_level: int) -> None:
    """Number ``area``'s rooms on the map they are on after a change to where it belongs.

    That is a new parent, level or ``drawn_with``.

    A moved area's rooms already shared one map, so they move as one. An area that was
    larger than a barony had no map to share: each area right under it had its own.
    """
    grew_a_map = area.level <= AreaLevel.BARONY < old_level
    if map_root(area) == old_map and not grew_a_map:
        return
    areas = map_areas(area)
    came_from = {area.pk: area.pk}
    # Parents come before their children in ``map_areas``.
    for each in areas[1:]:
        own_map = grew_a_map and each.parent_id == area.pk
        above = each.parent_id if each.parent_id in came_from else each.drawn_with_id
        came_from[each.pk] = each.pk if own_map else came_from[above]
    rooms = RoomProfile.objects.filter(area__in=areas).values_list("pk", flat=True)
    settle_new_rooms(area, set(rooms), came_from=came_from)


@dataclass(frozen=True)
class _Cut:
    """A line across the map: everything on its far side moves over by one."""

    axis: str
    step: int
    at: int

    def beyond(self, square: tuple[int, int]) -> bool:
        value = square[0] if self.axis == _ACROSS else square[1]
        return (value - self.at) * self.step >= 0


def _move_over(profiles: Iterable[RoomProfile], cut: _Cut) -> int:
    moved = []
    for profile in profiles:
        if profile.grid_x is None or profile.grid_y is None:
            continue
        if cut.beyond((profile.grid_x, profile.grid_y)):
            setattr(profile, cut.axis, getattr(profile, cut.axis) + cut.step)
            moved.append(profile)
    _save_squares(moved)
    return len(moved)


def _street_crosses(square: tuple[int, int], floor: int, profiles: dict[int, RoomProfile]) -> bool:
    """Whether a street between two other rooms runs over ``square``."""
    x, y = square
    for way in _map_ways(exits_for_rooms(set(profiles))):
        start, end = profiles[way.start], profiles[way.end]
        if None in (start.grid_x, start.grid_y, end.grid_x, end.grid_y):
            continue
        if start.floor != floor or end.floor != floor:
            continue
        on_row = start.grid_y == end.grid_y == y
        on_column = start.grid_x == end.grid_x == x
        if on_row and min(start.grid_x, end.grid_x) < x < max(start.grid_x, end.grid_x):
            return True
        if on_column and min(start.grid_y, end.grid_y) < y < max(start.grid_y, end.grid_y):
            return True
    return False


def make_space_beside(anchor: RoomProfile, direction: str) -> int:
    """Free the square next to ``anchor`` on its city's map; how many rooms moved over.

    Nothing moves when the square is open ground. When another room stands on it, or a
    street runs over it, everything from there on moves over by one. Only the four plain
    directions can be widened this way.
    """
    spec = DIRECTIONS[direction]
    if anchor.area is None or not has_city_map(anchor.area) or abs(spec.dx) + abs(spec.dy) != 1:
        return 0
    profiles = {profile.pk: profile for profile in rooms_sharing_map(anchor.area)}
    square = (anchor.grid_x + spec.dx, anchor.grid_y + spec.dy)
    taken = any((p.grid_x, p.grid_y, p.floor) == (*square, anchor.floor) for p in profiles.values())
    if not taken and not _street_crosses(square, anchor.floor, profiles):
        return 0
    axis, at = (_ACROSS, square[0]) if spec.dx else (_UPRIGHT, square[1])
    return _move_over(profiles.values(), _Cut(axis, spec.dx or spec.dy, at))


def _joining_exits(start: RoomProfile, end: RoomProfile) -> tuple[str, list[ObjectDB]]:
    """The plain direction from ``start`` to ``end``, and the exits that run along it.

    Refuses a pair that no north, south, east or west exit joins on one level.
    """
    along: dict[str, list[ObjectDB]] = {}
    for exit_obj in exits_for_rooms({start.pk, end.pk}):
        name = exit_obj.db_key.strip().lower()
        spec = DIRECTIONS.get(name)
        if spec is None or abs(spec.dx) + abs(spec.dy) != 1:
            continue
        direction = name if exit_obj.db_location_id == start.pk else spec.opposite
        along.setdefault(direction, []).append(exit_obj)
    for direction, exits in along.items():
        spec = DIRECTIONS[direction]
        way = MapWay(start.pk, end.pk, spec.dx, spec.dy)
        if start.floor == end.floor and points_right(
            (start.grid_x, start.grid_y), (end.grid_x, end.grid_y), way
        ):
            return direction, exits
    msg = "A room can go between two rooms only where a straight street joins them."
    raise GridServiceError(msg)


@dataclass(frozen=True)
class InsertedRoom:
    """What ``insert_room`` made, and how many rooms moved over to make space."""

    profile: RoomProfile
    moved: int


@transaction.atomic
def insert_room(
    *, start: RoomProfile, end: RoomProfile, area: Area, name: str, publish: bool
) -> InsertedRoom:
    """Make a room on the street between two joined rooms (#6002).

    The two exits that ran between them now lead to the new room, so their names, locks and
    doors stay as they were; the new room gets the matching exits onward. When the two rooms
    stood side by side, everything beyond the gap moves over by one.
    """
    if None in (start.grid_x, start.grid_y, end.grid_x, end.grid_y):
        msg = "Place both rooms on the map first."
        raise GridServiceError(msg)
    if start.area is None or end.area is None or map_root(start.area) != map_root(end.area):
        msg = "Those rooms are not on the same map."
        raise GridServiceError(msg)
    if not has_city_map(start.area) or map_root(area) != map_root(start.area):
        msg = "The new room has to be on the same city map."
        raise GridServiceError(msg)
    direction, exits = _joining_exits(start, end)
    fixture_key = suggest_fixture_key(area, name)
    spec = DIRECTIONS[direction]
    square = (start.grid_x + spec.dx, start.grid_y + spec.dy)
    on_map = list(rooms_sharing_map(start.area))
    profile = create_room(
        area=area,
        name=name,
        description=UNFINISHED_ROOM_DESC,
        grid_x=square[0],
        grid_y=square[1],
        floor=start.floor,
        origin=GridOrigin.AUTHORED,
        fixture_key=fixture_key,
    )
    copy_open_air(profile, start)
    if publish:
        profile.published_at = timezone.now()
        profile.save(update_fields=["published_at"])
    _thread_exits(exits, start, end, profile, direction)
    # A longer street already has open squares on it, so nothing moves unless a room stands
    # on the next one. The move comes last: a refusal before it leaves every room in place.
    moved = 0
    if any((p.grid_x, p.grid_y, p.floor) == (*square, start.floor) for p in on_map):
        axis, at = (_ACROSS, square[0]) if spec.dx else (_UPRIGHT, square[1])
        moved = _move_over(on_map, _Cut(axis, spec.dx or spec.dy, at))
    return InsertedRoom(profile, moved)


def _thread_exits(
    exits: Iterable[ObjectDB],
    start: RoomProfile,
    end: RoomProfile,
    middle: RoomProfile,
    direction: str,
) -> None:
    """Lead each exit between two rooms into the one now between them, and onward."""
    onward = {start.pk: (end, direction), end.pk: (start, DIRECTIONS[direction].opposite)}
    done: set[int] = set()
    for exit_obj in exits:
        far, name = onward[exit_obj.db_location_id]
        exit_obj.db_destination = middle.objectdb
        exit_obj.save(update_fields=["db_destination"])
        if exit_obj.db_location_id not in done:
            done.add(exit_obj.db_location_id)
            create_exit(
                name=name,
                aliases=DIRECTIONS[name].aliases,
                source=middle.objectdb,
                destination=far.objectdb,
            )


def copy_open_air(profile: RoomProfile, neighbor: RoomProfile) -> None:
    """Make a room dug beside a street as open to the sky as the street is."""
    profile.is_outdoor = neighbor.is_outdoor
    profile.enclosure = neighbor.enclosure
    profile.save(update_fields=["is_outdoor", "enclosure"])


def _owner_colors(areas: Iterable[Area]) -> dict[int, str]:
    """The main color of the organization holding each area, by area id.

    An area with no holder of its own takes the nearest one above it. One query.
    """
    from world.locations.models import LocationOwnership  # noqa: PLC0415

    chains: dict[int, list[int]] = {}
    for area in areas:
        chain, node = [], area
        while node is not None:
            chain.append(node.pk)
            node = node.parent
        chains[area.pk] = chain
    holders = {
        row.area_id: row
        for row in LocationOwnership.objects.filter(
            ended_at__isnull=True, area_id__in={pk for chain in chains.values() for pk in chain}
        ).select_related("holder_organization")
    }
    owners: dict[int, str] = {}
    for pk, chain in chains.items():
        row = next((holders[step] for step in chain if step in holders), None)
        if row is not None and row.holder_organization is not None:
            owners[pk] = row.holder_organization.primary_color
    return owners


def _inside_squares(
    placed: Collection[int], unplaced: Collection[int], exits: Iterable[ObjectDB]
) -> dict[int, int]:
    """The square each room with none of its own is inside, by room id (#6095).

    Such a room opens off a room on the map by an exit that names no direction, or off
    another room inside the same square. One reached by a direction is a street that has
    not been placed yet.
    """
    ways: dict[int, list[int]] = defaultdict(list)
    for exit_obj in exits:
        start, end = exit_obj.db_location_id, exit_obj.db_destination_id
        off_street = start in placed and exit_obj.db_key.strip().lower() in DIRECTIONS
        if end in unplaced and not off_street:
            ways[start].append(end)
    inside: dict[int, int] = {}
    reached = [(square, square) for square in sorted(placed)]
    for room_id, square in reached:
        for found in ways[room_id]:
            if found not in inside:
                inside[found] = square
                reached.append((found, square))
    return inside


def _building_doors(
    outgoing: Iterable[ObjectDB], buildings: dict[int, Area], inside: dict[int, int]
) -> list[dict]:
    """Each building a street room, or a room inside it, opens into."""
    outgoing = list(outgoing)
    behind = dict(
        RoomProfile.objects.filter(
            pk__in={e.db_destination_id for e in outgoing}, area_id__in=buildings
        ).values_list("pk", "area_id")
    )
    doors = {
        (inside.get(e.db_location_id, e.db_location_id), behind[e.db_destination_id])
        for e in outgoing
        if e.db_destination_id in behind
    }
    return [
        {"room_id": room_id, "area_id": area_id, "name": buildings[area_id].name}
        for room_id, area_id in sorted(doors)
    ]


def _public_ways(exits: QuerySet) -> list[ObjectDB]:
    """``exits`` less both directions of any way that is secret from either side (#6300)."""
    ways = [(each, {each.db_location_id, each.db_destination_id}) for each in exits]
    secret = ExitProfile.objects.filter(
        pk__in=[each.pk for each, _rooms in ways], search_level__isnull=False
    ).values_list("pk", flat=True)
    hidden = [rooms for each, rooms in ways if each.pk in set(secret)]
    return [each for each, rooms in ways if rooms not in hidden]


def player_map_payload(area: Area) -> dict | None:
    """The city map players see from ``area`` (#6062); None where there is no city.

    Only rooms open to every player, the streets between them, and the rooms inside a square
    and public buildings off it. A way that leads anywhere else is not hinted at. The number of
    queries does not grow with the number of rooms.
    """
    while area.level == AreaLevel.BUILDING and area.parent is not None:
        area = area.parent
    if not has_city_map(area):
        return None
    areas = map_areas(map_root(area))
    on_map = {p.pk: p for p in open_rooms().filter(area__in=areas)}
    streets = {pk: p for pk, p in on_map.items() if None not in (p.grid_x, p.grid_y)}
    indoors: dict[int, RoomProfile] = {
        p.pk: p for p in open_rooms().filter(area__parent__in=areas, area__level=AreaLevel.BUILDING)
    }
    exits = _public_ways(exits_from_rooms(set(on_map)).exclude(db_destination=None).order_by("pk"))
    inside = _inside_squares(streets, on_map.keys() - streets.keys(), exits)
    squares = {pk: pk for pk in streets} | inside
    ways_in = {
        (squares[e.db_location_id], indoors[e.db_destination_id].area)
        for e in exits
        if e.db_destination_id in indoors and e.db_location_id in squares
    }
    shown = {p.area_id for p in streets.values()}
    for each in reversed(areas):  # children come after their parents
        if each.pk in shown:
            shown.add(each.parent_id)
    areas = [each for each in areas if each.pk in shown]
    owners = _owner_colors(areas)
    return {
        "areas": [_area_row(each, owners) for each in areas],
        "rooms": [
            {
                "id": p.pk,
                "name": p.objectdb.db_key,
                "area_id": p.area_id,
                "x": p.grid_x,
                "y": p.grid_y,
                "floor": p.floor,
            }
            for p in streets.values()
        ],
        "exits": [
            _exit_row(e)
            for e in exits
            if e.db_location_id in streets and e.db_destination_id in streets
        ],
        "inside": [
            {"room_id": inside[pk], "id": pk, "name": p.objectdb.db_key}
            for pk, p in on_map.items()
            if pk in inside
        ],
        "buildings": [
            {
                "room_id": room_id,
                "area_id": building.pk,
                "name": building.name,
                "rooms": [
                    {"id": p.pk, "name": p.objectdb.db_key}
                    for p in indoors.values()
                    if p.area_id == building.pk
                ],
            }
            for room_id, building in sorted(ways_in, key=lambda way: (way[1].name, way[0]))
        ],
    }


def _area_row(area: Area, owners: dict[int, str]) -> dict:
    return {
        "id": area.pk,
        "name": area.name,
        "level": area.level,
        "parent_id": area.parent_id,
        "map_color": area.map_color,
        "owner_color": owners.get(area.pk, ""),
    }


def _exit_row(exit_obj: ObjectDB) -> dict:
    return {
        "id": exit_obj.pk,
        "name": exit_obj.db_key,
        "from_room_id": exit_obj.db_location_id,
        "to_room_id": exit_obj.db_destination_id,
    }


def city_map_payload(area: Area, *, covered: Collection[int] | None = None) -> dict:
    """The whole map ``area`` is on: areas, rooms, streets and the buildings behind doors.

    ``covered`` limits the answer to the areas a game master's warrant reaches; None is
    everything. The number of queries does not grow with the number of rooms.
    """
    areas = [a for a in map_areas(map_root(area)) if covered is None or a.pk in covered]
    area_ids = [a.pk for a in areas]
    profiles = list(
        RoomProfile.objects.filter(area_id__in=area_ids)
        .select_related("objectdb")
        .order_by("objectdb__db_key", "pk")
    )
    room_ids = {p.pk for p in profiles}
    outgoing = list(exits_from_rooms(room_ids).exclude(db_destination=None).order_by("pk"))
    buildings = {
        b.pk: b
        for b in Area.objects.filter(parent_id__in=area_ids, level=AreaLevel.BUILDING).order_by(
            "name", "pk"
        )
        if covered is None or b.pk in covered
    }
    placed = {p.pk for p in profiles if None not in (p.grid_x, p.grid_y)}
    inside = _inside_squares(placed, room_ids - placed, outgoing)
    doors = _building_doors(
        [e for e in outgoing if e.db_destination_id not in room_ids], buildings, inside
    )
    behind_doors = {door["area_id"] for door in doors}
    owners = _owner_colors(areas)
    leads_off: dict[int, set[str]] = defaultdict(set)
    for exit_obj in outgoing:
        side = exit_obj.db_key.strip().lower()
        if exit_obj.db_destination_id not in room_ids and side in DIRECTIONS:
            leads_off[exit_obj.db_location_id].add(side)
    return {
        "areas": [_area_row(a, owners) for a in areas],
        "rooms": [
            {
                "id": p.pk,
                "name": p.objectdb.db_key,
                "area_id": p.area_id,
                "x": p.grid_x,
                "y": p.grid_y,
                "floor": p.floor,
                "published": p.published_at is not None,
                "leads_off": sorted(leads_off[p.pk]),
                "inside_id": inside.get(p.pk),
            }
            for p in profiles
        ],
        "exits": [_exit_row(e) for e in outgoing if e.db_destination_id in room_ids],
        "doors": doors,
        "loose_buildings": [
            {"id": b.pk, "name": b.name} for b in buildings.values() if b.pk not in behind_doors
        ],
    }
