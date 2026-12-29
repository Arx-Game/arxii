from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import connection
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi

from evennia_extensions.models import RoomProfile
from world.areas.models import Area, AreaClosure
from world.societies.models import Society

if TYPE_CHECKING:
    from world.areas.constants import AreaLevel
    from world.realms.models import Realm
    from world.roster.models import RosterTenure
    from world.scenes.models import Scene


def get_ancestry(area: Area) -> list[Area]:
    """Return the full ancestor chain from root down to this area.

    Walks ``Area.parent`` (``containing_areas``), which each area keeps once read, so a
    second call for the same area asks the database nothing (#5557). The chain is the
    one the ``AreaClosure`` view lists, root first.
    """
    return list(reversed(containing_areas(area)))


def containing_areas(area: Area | None) -> list[Area]:
    """The area itself, then each parent up to the root, by walking ``parent`` links.

    The SQLite tier's test databases carry no ``AreaClosure`` matview, so readers that
    have to work there (gossip's reach, the justice heat chain, character creation's
    Whispers) walk the links instead of calling ``get_ancestry``; this is that walk,
    cycle-safe, in one place (#4085). Empty for ``None``.
    """
    chain: list[Area] = []
    seen: set[int] = set()
    node = area
    while node is not None and node.pk not in seen:
        chain.append(node)
        seen.add(node.pk)
        node = node.parent
    return chain


def get_ancestor_at_level(area: Area, target_level: AreaLevel) -> Area | None:
    """Walk the ancestry to find the ancestor at the given AreaLevel.

    Returns None if no ancestor exists at that level.
    """
    for ancestor in get_ancestry(area):
        if ancestor.level == target_level:
            return ancestor
    return None


# ---------------------------------------------------------------------------
# `where` — the public presence / navigation surface (#1463)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WherePerson:
    """Somebody the ``where`` list shows, by the face they wear."""

    persona_id: int
    name: str
    first_name: str
    is_friend: bool


@dataclass(frozen=True)
class WhereArea:
    """One step of a room's place in the world, its name in the area's color."""

    id: int
    name: str


@dataclass(frozen=True)
class WhereRoom:
    """One public room with people in it, and the areas it is in, outermost first (#6062)."""

    room_id: int
    room_name: str
    areas: list[WhereArea]
    people: list[WherePerson]

    @property
    def path(self) -> str:
        return " - ".join([*(area.name for area in self.areas), self.room_name])


def _room_display_name(room: ObjectDB) -> str:
    """A room's display name (edited longname if any, else its key)."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        return room.display_data.get_display_name()
    except (AttributeError, ObjectDoesNotExist):
        return room.key


def _colored_place(room: ObjectDB) -> tuple[list[WhereArea], str]:
    """The areas a room is in, outermost first, and its own name, each in its color (#1463).

    Each area uses its own ``color`` or inherits the nearest colored ancestor's, so a color
    set on a region or house cascades down to the room.
    """
    room_name = _room_display_name(room)
    profile = room.room_profile_or_none
    if profile is None or profile.area is None:
        return [], room_name
    areas: list[WhereArea] = []
    current_color = ""
    for area in get_ancestry(profile.area):
        current_color = area.color or current_color
        areas.append(WhereArea(area.pk, _colored(current_color, area.name)))
    return areas, _colored(current_color, room_name)


def _colored(color: str, text: str) -> str:
    """``text`` wrapped in ``color`` and a reset; plain when there is no colour to reset."""
    return f"{color}{text}|n" if color else text


def _where_person(
    puppet: ObjectDB, viewer_account: object | None, viewer_tenure: RosterTenure | None
) -> WherePerson | None:
    """How the list shows somebody to this viewer, or None to leave them off it."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from actions.definitions.friends import tenure_of  # noqa: PLC0415
    from world.conditions.services import is_concealed  # noqa: PLC0415
    from world.scenes.friend_services import is_friend  # noqa: PLC0415
    from world.scenes.presence import hidden_from_viewer  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    if hidden_from_viewer(puppet, viewer_account) or is_concealed(puppet):
        return None
    try:
        sheet = puppet.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None
    persona = active_persona_for_sheet(sheet)
    tenure = tenure_of(puppet)
    return WherePerson(
        persona_id=persona.pk,
        name=persona.name,
        first_name=persona.first_name or persona.name,
        is_friend=(
            viewer_tenure is not None
            and tenure is not None
            and is_friend(owner_tenure=viewer_tenure, friend_tenure=tenure, face=persona)
        ),
    )


def where_listing(
    viewer_account: object | None = None, viewer_tenure: RosterTenure | None = None
) -> list[WhereRoom]:
    """The public rooms with people in them, in the order of their areas (#1463, #6062).

    The pull/navigation surface of the public world — who's out and about to be RP'd with.
    Characters in non-public rooms (``RoomProfile.is_public=False``) or in no room are
    omitted, so private RP stays off ``where`` (the #1287 privacy invariant). A character is
    listed once, by the **active** persona (a TEMPORARY mask shows that face, by design).
    Quiet-mode characters (#1463) are omitted unless ``viewer_account`` is the player
    themselves or on their allowlist — though they still appear to others in the room itself;
    ``where`` is the at-a-distance surface quiet mode opts out of. A concealed character
    (#1225 — any active ``conceals_from_perception`` condition) is omitted unconditionally:
    unlike the room-occupant list, there is no per-observer "detection" concept for an
    anonymous global directory, and ``where`` additionally reveals the character's exact room
    path, so leaving concealment to per-viewer gating here would defeat the concealment system
    entirely. ``viewer_tenure`` is the run of the character whose friends are marked.
    """
    from evennia import SESSION_HANDLER  # noqa: PLC0415

    from evennia_extensions.models import room_is_publicly_listed  # noqa: PLC0415
    from world.scenes.block_services import characters_hidden_from  # noqa: PLC0415

    puppets = {s.puppet.id: s.puppet for s in SESSION_HANDLER.get_sessions() if s.puppet}
    # Neither player in a block sees the other listed (ADR-6074).
    blocked = characters_hidden_from(viewer_account, puppets.values())
    rooms: dict[ObjectDB, list[WherePerson]] = {}
    for puppet in puppets.values():
        room = puppet.location
        if puppet.id in blocked or room is None or not room_is_publicly_listed(room):
            continue
        if room.room_profile.published_at is None:
            continue
        person = _where_person(puppet, viewer_account, viewer_tenure)
        if person is not None:
            rooms.setdefault(room, []).append(person)
    listing = []
    for room, people in rooms.items():
        areas, name = _colored_place(room)
        people.sort(key=lambda person: person.name.lower())
        listing.append(WhereRoom(room.id, name, areas, people))
    return sorted(listing, key=lambda room: strip_ansi(room.path).lower())


def area_grid_path(area: Area) -> list[tuple[int | None, int | None]]:
    """Return the chain of parent-local (grid_x, grid_y) pairs from root to ``area``.

    Rendering-support primitive only (per this issue's Decision 2): each entry is
    that area's position within ITS OWN parent's local grid, not a resolved world
    coordinate — composing these into a global position is a future renderer's job,
    not this helper's. Entries are ``(None, None)`` for any area in the chain with
    unset coordinates; nothing here is consulted by ``find_route`` or any other
    routing code.
    """
    return [(ancestor.grid_x, ancestor.grid_y) for ancestor in get_ancestry(area)]


def get_effective_realm(area: Area) -> Realm | None:
    """Walk up the hierarchy to find the nearest realm assignment.

    Returns None if no ancestor has a realm set.
    """
    node: Area | None = area
    while node is not None:
        if node.realm_id is not None:
            return node.realm
        node = node.parent
    return None


def get_descendant_areas(area: Area) -> list[Area]:
    """Return all areas in the subtree below this area."""
    descendant_pks = list(
        AreaClosure.objects.filter(ancestor_id=area.pk, depth__gt=0).values_list(
            "descendant_id", flat=True
        )
    )
    return list(Area.objects.filter(pk__in=descendant_pks))


def get_rooms_in_area(area: Area) -> list[RoomProfile]:
    """Return all RoomProfiles in this area and everything beneath it."""
    all_area_pks = list(
        AreaClosure.objects.filter(ancestor_id=area.pk).values_list("descendant_id", flat=True)
    )
    return list(
        RoomProfile.objects.filter(area_id__in=all_area_pks).select_related("objectdb", "area")
    )


def area_subtree_pks(area: Area) -> list[int]:
    """Return pks of ``area`` and all its descendants.

    Uses the AreaClosure materialized view on Postgres. On SQLite (test
    cache) the view does not exist, so we walk the ``Area.parent`` hierarchy
    directly. Area trees are shallow, so the Python walk is cheap.
    """
    if connection.vendor == "postgresql":  # noqa: STRING_LITERAL
        return list(
            AreaClosure.objects.filter(ancestor_id=area.pk).values_list("descendant_id", flat=True)
        )

    # SQLite fallback: breadth-first walk of Area.parent.
    subtree: set[int] = {area.pk}
    frontier = [area.pk]
    while frontier:
        parent_ids = frontier
        frontier = []
        for child in Area.objects.filter(parent_id__in=parent_ids):
            if child.pk not in subtree:
                subtree.add(child.pk)
                frontier.append(child.pk)
    return list(subtree)


def reparent_area(area: Area, new_parent: Area | None) -> None:
    """Move an area under a new parent.

    The AreaClosure materialized view is refreshed automatically by Area.save(),
    so descendants' ancestry is always consistent after this call.
    """
    area.parent = new_parent
    area.save()


def get_room_profile(room_obj: ObjectDB) -> RoomProfile:
    """Get or create the RoomProfile for a room ObjectDB instance.

    The room keeps its profile after the first read (``room_profile_or_none``), so only
    a room that has none yet reaches the database (#5557).
    """
    profile = room_obj.room_profile_or_none
    if profile is None:
        profile, _ = RoomProfile.objects.get_or_create(objectdb=room_obj)
        # The room answered "none" and keeps that answer; give it the row, whoever made it.
        RoomProfile._meta.get_field("objectdb").remote_field.set_cached_value(room_obj, profile)  # noqa: SLF001
    return profile


def area_for_scene(scene: Scene | None) -> Area | None:
    """Resolve the Area for a scene's location, or None.

    A ``Scene.location`` FK points at the room's bare ``ObjectDB`` — the room
    typeclass carries no ``.area`` attribute of its own; the Area lives on the
    room's ``RoomProfile`` (reverse OneToOne, accessor ``room_profile``, absent
    for a room with no profile row yet). Shared home for a walk that used to be
    inlined (and duplicated, untested) in two places: ``world.magic``'s
    ``services/gain.py`` (dramatic-moment renown award) and
    ``audere_majora._mint_crossing_deed`` — both wrote a bare
    ``scene.location.area`` that raised ``AttributeError`` on any scene whose
    location lacks a ``RoomProfile`` (#2183). ``world.magic`` already depends on
    ``world.areas`` at module level elsewhere (e.g.
    ``services/resonance_environment.py``); the reverse import would be a
    circular-import failure (``world.magic.models`` imports ``audere_majora`` at
    package-init time), so this module — not ``world.magic`` — is the safe home
    for the shared helper.
    """
    profile = scene.location if scene is not None else None
    return profile.area if profile is not None else None


def societies_for_scene(scene: Scene) -> list[Society]:
    """Resolve which societies are relevant at a scene's location (#1464 walk fix).

    Permissive by default: ANY society sharing the nearest resolvable realm is
    relevant; a ``dominant_society`` on any ancestor (nearest-first) overrides.
    ``realm``/``dominant_society`` are set high in the tree (Kingdom/Region), so
    the walk climbs the parent chain from the room's immediate area — a room in
    a Building-level area no longer resolves to nobody. Parent-FK walk
    (identity-map cheap, no ``AreaClosure`` dependency — the #1765 jurisdiction
    idiom, so it behaves identically on the SQLite tier). Returns ``[]`` when
    the location, its RoomProfile, its area, or any realm cannot be resolved.
    Callers: fashion perception (checks), scandal reach minting (#1464).
    """
    area = area_for_scene(scene)
    if area is None:
        return []
    return societies_for_area(area)


def societies_for_area(area: Area | None) -> list[Society]:
    """Nearest-first ancestor walk: dominant society wins, else realm societies.

    Cycle-safe; the first node carrying ``dominant_society`` short-circuits to
    exactly that society, else the first node carrying ``realm`` yields every
    society of that realm.
    """
    seen: set[int] = set()
    node = area
    while node is not None and node.pk not in seen:
        if node.dominant_society_id is not None:
            return [node.dominant_society]
        if node.realm_id is not None:
            return list(Society.objects.filter(realm_id=node.realm_id))
        seen.add(node.pk)
        node = node.parent
    return []
