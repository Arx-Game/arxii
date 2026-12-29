"""Area-generic room-graph core (#2449).

Extracted from ``world.buildings.room_services`` (#670): rooms, symmetric exit
pairs, grid-cell placement, and BFS reachability, with no notion of budgets,
ownership, or ``Building`` — those stay in ``room_services``, which delegates
the mechanical room/exit/grid operations here. This is the shared substrate
for both the owner-facing building room-builder and the staff world-builder
canvas (epic #2436).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from evennia_extensions.models import RoomProfile, RoomSizeTier
from evennia_extensions.services.display import set_permanent_description
from world.areas.constants import AreaLevel, GridOrigin

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB
    from evennia.objects.objects import DefaultObject

    from world.areas.models import Area


_EXIT_TYPECLASS = "typeclasses.exits.Exit"
_CHARACTER_TYPECLASS = "typeclasses.characters.Character"


class GridServiceError(Exception):
    """A grid-service operation was refused; carries ``user_message``.

    Never surface ``str(exc)`` to API responses — use ``exc.user_message``.
    """

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


def create_room(  # noqa: PLR0913 — mirrors dig_room's full room-creation surface
    *,
    area: Area,
    name: str,
    description: str = "",
    size: RoomSizeTier | None = None,
    grid_x: int | None = None,
    grid_y: int | None = None,
    floor: int = 0,
    origin: str = GridOrigin.PLAYER,
    fixture_key: str | None = None,
) -> RoomProfile:
    """Create a room object + its RoomProfile, with a written display description.

    Cosmetic grid placement (``grid_x``/``grid_y``/``floor``) and authorship
    (``origin``/``fixture_key``) are the caller's responsibility to validate —
    this is a pure creation primitive with no budget or ownership checks.

    #3477: an AUTHORED room (the staff world-builder canvas dig,
    ``StaffDigRoomAction``) is born unpublished — ``published_at=None``, not
    live in the world until ``staff_publish_room`` stamps it. A PLAYER room
    (the owner-facing Room Builder, ``room_services.dig_room``, which shares
    this same primitive) is born published — player housing has no staff
    review gate.
    """
    from evennia.utils import create as evennia_create  # noqa: PLC0415

    # create_object runs Room.at_object_creation, which get_or_creates a bare
    # RoomProfile; the update_or_create below then fills it. One extra write vs
    # the old bare-ObjectDB create, accepted to stay under the noqa ratchet and
    # keep typeclass init honest.
    room = evennia_create.create_object(
        typeclass="typeclasses.rooms.Room",
        key=name.strip(),
        nohome=True,
    )
    profile, _ = RoomProfile.objects.update_or_create(
        objectdb=room,
        defaults={
            "area": area,
            "is_outdoor": False,
            "size": size,
            "grid_x": grid_x,
            "grid_y": grid_y,
            "floor": floor,
            "origin": origin,
            "fixture_key": fixture_key,
            "published_at": None if origin == GridOrigin.AUTHORED else timezone.now(),
        },
    )
    set_permanent_description(room, description)
    return profile


def _create_exit(
    *, name: str, aliases: tuple[str, ...], source: DefaultObject, destination: DefaultObject
) -> ObjectDB:
    from evennia.utils import create as evennia_create  # noqa: PLC0415

    from world.areas.constants import DIRECTIONS  # noqa: PLC0415

    # An exit named for a direction always answers to its short form ("nw" for
    # "northwest"), whichever surface named it: the atlas links rooms with
    # free-typed names and passes no aliases of its own.
    direction = DIRECTIONS.get(name.strip().lower())
    if direction is not None:
        aliases = tuple(dict.fromkeys((*aliases, *direction.aliases)))

    # Unlike the old bare-ObjectDB create, create_object(location=...) fires
    # source.at_object_receive for the exit object. Room.at_object_receive's
    # gossip/tidings paths early-return for non-Characters and its scene
    # broadcast no-ops without live in-memory scene state, so this is benign —
    # traced in the #2449 Task 1 review.
    exit_obj = evennia_create.create_object(
        typeclass=_EXIT_TYPECLASS,
        key=name,
        location=source,
        destination=destination,
        nohome=True,
    )
    for alias in aliases:
        exit_obj.aliases.add(alias)
    return exit_obj


def create_exit(
    *, name: str, aliases: tuple[str, ...], source: DefaultObject, destination: DefaultObject
) -> ObjectDB:
    """Create one exit, ``source`` to ``destination``, with no return (#3860).

    The staff surfaces' deliberate one-way link (``StaffLinkRoomsAction`` with
    ``one_way``); the owner's building link and a GM's story link keep minting
    symmetric pairs through ``create_exit_pair`` (ADR-0301).
    """
    return _create_exit(name=name, aliases=aliases, source=source, destination=destination)


def one_way_exit_ids(exits: Iterable[ObjectDB]) -> set[int]:
    """The ids among ``exits`` with no exit leading back the other way (#3860).

    One query for the whole list: the return of a cross-area exit lives in
    another area's rooms, so the list itself cannot answer.
    """
    from evennia.objects.models import ObjectDB as _ObjectDB  # noqa: PLC0415

    exits = list(exits)
    if not exits:
        return set()
    location_ids = {e.db_location_id for e in exits if e.db_location_id is not None}
    destination_ids = {e.db_destination_id for e in exits if e.db_destination_id is not None}
    returning = set(
        _ObjectDB.objects.filter(
            db_typeclass_path=_EXIT_TYPECLASS,
            db_location_id__in=destination_ids,
            db_destination_id__in=location_ids,
        ).values_list("db_location_id", "db_destination_id")
    )
    return {
        e.pk
        for e in exits
        if e.db_destination_id is None or (e.db_destination_id, e.db_location_id) not in returning
    }


def create_exit_pair(  # noqa: PLR0913 — a symmetric pair needs both directions' name+aliases
    *,
    name: str,
    aliases: tuple[str, ...],
    reverse_name: str,
    reverse_aliases: tuple[str, ...],
    room_a: DefaultObject,
    room_b: DefaultObject,
) -> tuple[ObjectDB, ObjectDB]:
    """Create a symmetric exit pair between two existing rooms (any areas).

    No same-area requirement — cross-area exits (portals, travel links) are
    valid; that constraint belongs to callers like ``room_services.link_rooms``
    that must keep a building's interior self-contained.
    """
    forward = _create_exit(name=name, aliases=aliases, source=room_a, destination=room_b)
    backward = _create_exit(
        name=reverse_name, aliases=reverse_aliases, source=room_b, destination=room_a
    )
    return forward, backward


def has_city_map(area: Area) -> bool:
    """Whether ``area`` is drawn on a city's map: a barony, a ward or a neighborhood."""
    return AreaLevel.BUILDING < area.level <= AreaLevel.BARONY


def city_of(area: Area) -> Area:
    """The highest area above ``area`` no larger than a barony, or ``area`` itself."""
    root = area
    while root.parent is not None and root.parent.level <= AreaLevel.BARONY:
        root = root.parent
    return root


def map_root(area: Area) -> Area:
    """The area whose map ``area``'s rooms are drawn on (#6002).

    A building's rooms are on the building's own map. Any other room is on its city's, or on
    the map of the neighboring city its own is ``drawn_with`` (#6062). An area larger than a
    barony that holds rooms of its own has a map to itself.
    """
    if area.level == AreaLevel.BUILDING:
        return area
    city = city_of(area)
    neighbor = city.drawn_with
    return city if neighbor is None or not has_city_map(neighbor) else city_of(neighbor)


def map_areas(root: Area) -> list[Area]:
    """``root`` and every area whose rooms share its map, one query for each level down.

    Walks ``parent`` links, never the ``AreaClosure`` view, for the reason
    ``_descendant_area_ids`` gives.
    """
    from world.areas.models import Area as AreaModel  # noqa: PLC0415

    areas = [root]
    if not has_city_map(root):
        return areas
    # A place inside a city is on that city's map, whatever its own ``drawn_with`` says.
    whole_place = Q(parent=None) | Q(parent__level__gt=AreaLevel.BARONY)
    frontier = [root.pk]
    seen = {root.pk}
    while frontier:
        found = list(
            AreaModel.objects.filter(
                Q(parent_id__in=frontier) | (Q(drawn_with_id__in=frontier) & whole_place),
                level__gt=AreaLevel.BUILDING,
                level__lte=AreaLevel.BARONY,
            )
            .exclude(pk__in=seen)
            .order_by("name", "pk")
        )
        areas.extend(found)
        frontier = [area.pk for area in found]
        seen.update(frontier)
    return areas


def rooms_sharing_map(area: Area) -> QuerySet[RoomProfile]:
    """Every room drawn on the same map as ``area``'s own rooms."""
    return RoomProfile.objects.filter(area__in=map_areas(map_root(area)))


def cell_occupied(area: Area, x: int, y: int, floor: int) -> bool:
    """Whether a room already sits at this cell of the map ``area``'s rooms are on."""
    return rooms_sharing_map(area).filter(grid_x=x, grid_y=y, floor=floor).exists()


def exits_for_rooms(room_ids: set[int]) -> QuerySet:
    """Exits whose location AND destination are both in ``room_ids``."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    return ObjectDB.objects.filter(
        db_typeclass_path=_EXIT_TYPECLASS,
        db_location_id__in=room_ids,
        db_destination_id__in=room_ids,
    )


def exits_from_rooms(room_ids: set[int]) -> QuerySet:
    """Exits whose location is in ``room_ids`` (destination may lie outside it).

    Needed for builder payloads that show cross-area destinations at the edge
    of the rooms currently in view.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    return ObjectDB.objects.filter(
        db_typeclass_path=_EXIT_TYPECLASS,
        db_location_id__in=room_ids,
    )


def stranded_rooms(
    *,
    anchor_room_id: int,
    room_ids: set[int],
    drop_room_id: int | None = None,
    drop_exit_ids: frozenset[int] = frozenset(),
) -> set[int]:
    """Ids in ``room_ids`` unreachable from ``anchor_room_id`` after a hypothetical drop.

    BFS over the exit graph restricted to ``room_ids``, skipping the dropped
    room / exits. Room graphs stay small (a building, or one area's worth of
    rooms), so this is cheap.
    """
    room_ids = set(room_ids)
    room_ids.discard(drop_room_id)
    if anchor_room_id not in room_ids:
        return set()
    adjacency: dict[int, set[int]] = {rid: set() for rid in room_ids}
    for exit_obj in exits_for_rooms(room_ids):
        if exit_obj.pk in drop_exit_ids:
            continue
        src, dst = exit_obj.db_location_id, exit_obj.db_destination_id
        if src in room_ids and dst in room_ids:
            adjacency[src].add(dst)
            adjacency[dst].add(src)
    seen = {anchor_room_id}
    frontier = [anchor_room_id]
    while frontier:
        current = frontier.pop()
        for neighbor in adjacency.get(current, ()):
            if neighbor not in seen:
                seen.add(neighbor)
                frontier.append(neighbor)
    return room_ids - seen


def has_character_occupants(room: ObjectDB) -> bool:
    return any(obj.is_typeclass(_CHARACTER_TYPECLASS, exact=False) for obj in room.contents)


def has_non_exit_contents(room: ObjectDB) -> bool:
    """Any character or item still in ``room`` — exits don't count.

    Exits are cleaned up as part of removal itself (see ``StaffRemoveRoomAction``),
    so they're not "contents" blocking it; a character or a stray item is.
    """
    return any(not obj.is_typeclass(_EXIT_TYPECLASS, exact=False) for obj in room.contents)


def place_room_on_grid(*, profile: RoomProfile, grid_x: int, grid_y: int, floor: int) -> None:
    """Move a room to a grid cell, raising ``GridServiceError`` on collision.

    Placement never gates play — the one guard is cell collision on the
    target floor, so the map stays readable.
    """
    on_map = (
        rooms_sharing_map(profile.area)
        if profile.area is not None
        else RoomProfile.objects.filter(area=None)
    )
    occupied = (
        on_map.filter(grid_x=grid_x, grid_y=grid_y, floor=floor).exclude(pk=profile.pk).exists()
    )
    if occupied:
        msg = "That spot on the map is already occupied."
        raise GridServiceError(msg)
    profile.grid_x = grid_x
    profile.grid_y = grid_y
    profile.floor = floor
    profile.save(update_fields=["grid_x", "grid_y", "floor"])


def is_slug_segment(value: str) -> bool:
    """Whether ``value`` is exactly one non-empty slug segment (no ``/``)."""
    return bool(value) and slugify(value) == value


def _promote_room_to_authored(room_profile: RoomProfile, key: str) -> None:
    """Promote a room to AUTHORED, assigning its permanent ``<area-slug>/<room-slug>`` key.

    Beyond the ``<area-slug>/<room-slug>`` shape check, the ``<area-slug>`` segment
    must equal ``room_profile.area.slug`` exactly — a well-formed key naming the
    wrong area would otherwise be accepted silently and permanently (ADR-0140), while
    the exporter groups rooms by the room's actual FK, so the bundle filename and the
    key's prefix would disagree forever. If the room's area is AUTHORED but has no
    slug yet (AUTHORED areas can be slugless until they're promoted themselves), the
    area must be promoted first — there is no slug yet to compare against.
    """
    area_slug, _, room_slug = key.partition("/")
    if not room_slug or not is_slug_segment(area_slug) or not is_slug_segment(room_slug):
        msg = f"{key!r} is not a valid '<area-slug>/<room-slug>' fixture key."
        raise GridServiceError(msg)
    if room_profile.area is None or room_profile.area.origin != GridOrigin.AUTHORED:
        msg = (
            "This room's area must exist and be AUTHORED before the room can be "
            "promoted (a room whose area isn't AUTHORED can never export)."
        )
        raise GridServiceError(msg)
    if room_profile.area.slug is None:
        msg = "This room's area must be promoted (given a slug) before the room can be promoted."
        raise GridServiceError(msg)
    if area_slug != room_profile.area.slug:
        msg = (
            f"Fixture key {key!r} names area {area_slug!r}, but this room's area is "
            f"{room_profile.area.slug!r}."
        )
        raise GridServiceError(msg)
    if room_profile.fixture_key is not None and room_profile.fixture_key != key:
        msg = "This room already has a different fixture key; keys are permanent once set."
        raise GridServiceError(msg)
    # #3477 — published_at is deliberately left untouched: promotion acts on an
    # already-live, already-occupied PLAYER/STORY room, not a fresh canvas dig,
    # so its existing published state (born published, per the field default)
    # carries over as-is.
    room_profile.origin = GridOrigin.AUTHORED
    room_profile.fixture_key = key
    room_profile.save(update_fields=["origin", "fixture_key"])


def _descendant_area_ids(area: Area) -> list[int]:
    """The area's own id plus every descendant area id, via a parent-FK walk.

    Deliberately avoids the ``AreaClosure`` materialized view — this runs
    inside authoring actions and must not depend on the view's freshness (or
    its existence, in the SQLite test tier).
    """
    from world.areas.models import Area as AreaModel  # noqa: PLC0415

    ids = [area.pk]
    frontier = [area.pk]
    while frontier:
        frontier = list(
            AreaModel.objects.filter(parent_id__in=frontier).values_list("pk", flat=True)
        )
        ids.extend(frontier)
    return ids


def ensure_slug_change_allowed(area: Area, new_slug: str | None) -> str | None:
    """Refusal message when ``new_slug`` would break permanent fixture keys.

    A slug becomes permanent the moment a room beneath the area carries a
    ``fixture_key`` — the key embeds the area slug (``<area-slug>/<room-slug>``,
    ADR-0140), so a re-slug would orphan every one of them. Until then the
    slug is a recoverable authoring choice: a typo'd ward created five minutes
    ago can be fixed (#3269 relaxation of the #2449 refuse-outright rule).
    Shared by ``promote_to_authored`` and ``EditAreaAction``. Returns ``None``
    when the change is allowed.
    """
    if new_slug is None or area.slug is None or new_slug == area.slug:
        return None
    if RoomProfile.objects.filter(
        area_id__in=_descendant_area_ids(area), fixture_key__isnull=False
    ).exists():
        return (
            "This area's slug is baked into room fixture keys beneath it; "
            "keys are permanent once set."
        )
    return None


def _promote_area_to_authored(area: Area, key: str) -> None:
    if not is_slug_segment(key):
        msg = f"{key!r} is not a valid area slug."
        raise GridServiceError(msg)
    refusal = ensure_slug_change_allowed(area, key)
    if refusal is not None:
        raise GridServiceError(refusal)
    area.origin = GridOrigin.AUTHORED
    area.slug = key
    area.save(update_fields=["origin", "slug"])


def promote_to_authored(
    *, room_profile: RoomProfile | None = None, area: Area | None = None, key: str
) -> None:
    """Promote a PLAYER/STORY room or area to AUTHORED, assigning its permanent key.

    Exactly one of ``room_profile``/``area`` must be given. Validates the key
    format — ``<area-slug>/<room-slug>`` for a room, a plain slug for an area —
    and, for a room, enforces the slice-1 invariant that its area must exist and
    itself be AUTHORED (see ``core_management.grid_export.find_unhoused_authored_rooms``);
    otherwise the room would be silently unreachable to any export pass.

    Key permanence (ADR-0140): re-promoting with a *different* key than one
    already set raises — authored identity is assignment-time and permanent.
    Re-promoting with the *same* key is a no-op success.
    """
    if room_profile is not None and area is not None:
        msg = "Promote exactly one of room_profile or area, not both."
        raise GridServiceError(msg)
    if room_profile is not None:
        _promote_room_to_authored(room_profile, key)
    elif area is not None:
        _promote_area_to_authored(area, key)
    else:
        msg = "Promote exactly one of room_profile or area."
        raise GridServiceError(msg)


def suggest_fixture_key(area: Area, name: str) -> str:
    """Suggest a ``<area-slug>/<room-slug>`` fixture key for ``name`` in ``area``.

    Not a reservation — just a starting point for staff to accept or edit; the
    permanence contract lives in ``promote_to_authored``. ``area.slug`` must
    already be set (i.e. ``area`` is itself AUTHORED). Dedupes against existing
    fixture keys under this area's prefix with one ``startswith`` query, appending
    ``-2``, ``-3``, ... on collision.
    """
    if not area.slug:
        msg = "Can't suggest a fixture key for an area with no slug."
        raise GridServiceError(msg)
    base = f"{area.slug}/{slugify(name)}"
    prefix = f"{area.slug}/"
    existing = set(
        RoomProfile.objects.filter(fixture_key__startswith=prefix).values_list(
            "fixture_key", flat=True
        )
    )
    if base not in existing:
        return base
    suffix = 2
    while f"{base}-{suffix}" in existing:
        suffix += 1
    return f"{base}-{suffix}"
