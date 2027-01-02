"""Room Builder services (#670): dig / resize / remove / link rooms, budgets.

The owner-facing mutation layer for laying out a building's interior. All
functions re-check permissions as a hard boundary (action prerequisites are
the primary UX gate, per the slice-1 ``set_room_display_data`` pattern) and
raise ``RoomBuildError`` subclasses carrying a player-facing ``user_message``.

Design (ratified on #670):
- Rooms within the building's ``space_budget`` are instant and free —
  construction/extension projects already paid for the space.
- ``dig_room`` is the stub-creation verb (direction + name required, all else
  defaulted); refinement happens through single-field edits afterwards.
- Grid coordinates are cosmetic only and never block creation: a dig whose
  target cell is occupied simply lands unplaced.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import models, transaction
from django.db.models import Q, Sum

from evennia_extensions.models import ExitProfile, RoomProfile, RoomSizeTier
from evennia_extensions.seeds import DEFAULT_ROOM_SIZE_NAME
from world.areas.grid_services import (
    GridServiceError,
    cell_occupied as _grid_cell_occupied,
    create_exit_pair as _grid_create_exit_pair,
    create_room as _grid_create_room,
    exits_for_rooms as _grid_exits_for_rooms,
    place_room_on_grid as _grid_place_room_on_grid,
    stranded_rooms as _grid_stranded_rooms,
)
from world.buildings.models import Building
from world.buildings.room_constants import DIRECTIONS, UNFINISHED_ROOM_DESC
from world.scenes.name_search import finds_by_real_name

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB
    from evennia.objects.objects import DefaultObject

    from world.scenes.models import Persona

logger = logging.getLogger(__name__)

EXIT_TYPECLASS_PATH = "typeclasses.exits.Exit"


class RoomBuildError(Exception):
    """A room-builder operation was refused; carries ``user_message``.

    Never surface ``str(exc)`` to API responses — use ``exc.user_message``.
    """

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


def building_for_room(room: DefaultObject) -> Building | None:
    """The Building whose Area this room belongs to, or None outside buildings."""
    try:
        profile = room.room_profile
    except RoomProfile.DoesNotExist:
        return None
    if profile.area_id is None:
        return None
    return Building.objects.filter(area_id=profile.area_id).first()


def space_used(building: Building) -> int:
    """Total room-size units currently spent in this building.

    Unsized rooms (``size`` NULL) count as 0 — they predate the budget system.
    """
    total = RoomProfile.objects.filter(area=building.area).aggregate(total=Sum("size__units"))[
        "total"
    ]
    return total or 0


def space_remaining(building: Building) -> int:
    return max(0, building.space_budget - space_used(building))


def _require_building_trustee(persona: Persona, room: DefaultObject) -> Building:
    """Resolve the room's Building and require TRUSTEE-or-above standing on the room.

    Renamed from ``_require_building_trustee`` with the ladder (#3902): restructuring a
    building is "control any home state", which Apostate's ruling gives to a trustee
    as well as the deed-holder. The name mattered enough to change -- it is what a
    reader checks when deciding what a new caller may do, and leaving it saying
    "owner" while it accepted trustees is the quiet lie that makes the next person
    widen the wrong gate.
    """
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415

    building = building_for_room(room)
    if building is None:
        msg = "This room isn't part of a building."
        raise RoomBuildError(msg)
    if not has_standing(persona, room, at_least=LocationRole.TRUSTEE):
        msg = "Only the building's owner or a trustee can restructure it."
        raise RoomBuildError(msg)
    return building


def _refuse_taken_exit_name(
    room: DefaultObject,
    name: str,
    aliases: tuple[str, ...] = (),
    *,
    renaming: DefaultObject | None = None,
) -> None:
    """Refuse a name or alias that another exit of ``room`` already answers to.

    A typed name has to pick one exit. ``renaming`` is the exit taking the name.
    """
    wanted = {word.lower() for word in (name, *aliases)}
    for other in room.contents:
        if other.destination is None or other == renaming:
            continue
        for word in (other.db_key, *other.aliases.all()):
            if word.lower() in wanted:
                msg = f"There is already an exit called {word} in {room.db_key}."
                raise RoomBuildError(msg)


def _cell_occupied(building: Building, x: int, y: int, floor: int) -> bool:
    return _grid_cell_occupied(building.area, x, y, floor)


def _room_description(room: DefaultObject) -> str:
    from evennia_extensions.models import ObjectDisplayData  # noqa: PLC0415

    display = ObjectDisplayData.objects.filter(object=room).first()
    return display.permanent_description if display else ""


def _resolve_like_profile(like: DefaultObject | None, building: Building) -> RoomProfile | None:
    """Validate + resolve the ``like=`` exemplar room within the same building."""
    if like is None:
        return None
    try:
        like_profile = like.room_profile
    except RoomProfile.DoesNotExist as exc:
        msg = "That room can't be used as a model."
        raise RoomBuildError(msg) from exc
    if like_profile.area_id != building.area_id:
        msg = "The model room must be in the same building."
        raise RoomBuildError(msg)
    return like_profile


def _charge_budget(building: Building, name: str, size: RoomSizeTier | None) -> None:
    """Refuse when the room's units exceed the remaining space budget."""
    cost = size.units if size else 0
    remaining = space_remaining(building)
    if cost > remaining:
        msg = (
            f"Not enough space: {name} needs {cost} units but only {remaining} of "
            f"{building.space_budget} remain. Extend the building or resize rooms."
        )
        raise RoomBuildError(msg)


def dig_room(  # noqa: PLR0913 — dig's optional knobs are the ratified UX surface
    *,
    persona: Persona,
    from_room: DefaultObject,
    direction: str,
    name: str,
    description: str = "",
    like: DefaultObject | None = None,
    size: RoomSizeTier | None = None,
) -> RoomProfile:
    """Create a stub room off ``from_room``, connected by a direction exit pair.

    Only ``direction`` + ``name`` are required (the ratified dig rhythm):
    size defaults to the exemplar's (``like``), else the seeded default tier;
    description defaults to the exemplar's, else the PLACEHOLDER stub text.
    Instant and free within the space budget. Freeform-named connections
    between existing rooms are ``link_rooms``'s job, not dig's.
    """
    direction = direction.strip().lower()
    spec = DIRECTIONS.get(direction)
    if spec is None:
        options = ", ".join(DIRECTIONS)
        msg = f"'{direction}' isn't a direction. Dig one of: {options}."
        raise RoomBuildError(msg)
    if not name.strip():
        msg = "The new room needs a name."
        raise RoomBuildError(msg)

    building = _require_building_trustee(persona, from_room)
    from_profile = from_room.room_profile
    like_profile = _resolve_like_profile(like, building)

    new_size = size or (like_profile.size if like_profile else None)
    if new_size is None:
        new_size = RoomSizeTier.objects.filter(name=DEFAULT_ROOM_SIZE_NAME).first()
    _charge_budget(building, name, new_size)
    _refuse_taken_exit_name(from_room, direction, spec.aliases)

    if not description:
        description = _room_description(like) if like is not None else ""
    description = description or UNFINISHED_ROOM_DESC

    # Cosmetic coordinates — never block creation on them.
    grid_x = grid_y = None
    floor = from_profile.floor + spec.dfloor
    if from_profile.grid_x is not None and from_profile.grid_y is not None:
        tx, ty = from_profile.grid_x + spec.dx, from_profile.grid_y + spec.dy
        if not _cell_occupied(building, tx, ty, floor):
            grid_x, grid_y = tx, ty

    with transaction.atomic():
        reverse = DIRECTIONS[spec.opposite]
        profile = _grid_create_room(
            area=building.area,
            name=name.strip(),
            description=description,
            size=new_size,
            grid_x=grid_x,
            grid_y=grid_y,
            floor=floor,
        )
        room = profile.objectdb
        _grid_create_exit_pair(
            name=direction,
            aliases=spec.aliases,
            reverse_name=spec.opposite,
            reverse_aliases=reverse.aliases,
            room_a=from_room,
            room_b=room,
        )
    logger.info(
        "dig_room: %s dug %s %s of room %s in building %s (%d/%d units used).",
        persona.pk,
        room.pk,
        direction,
        from_room.pk,
        building.pk,
        space_used(building),
        building.space_budget,
    )
    return profile


def resize_room(*, persona: Persona, room: DefaultObject, size: RoomSizeTier) -> RoomProfile:
    """Change a room's size tier, instant within the remaining budget."""
    building = _require_building_trustee(persona, room)
    profile = room.room_profile
    current = profile.size.units if profile.size else 0
    delta = size.units - current
    if delta > space_remaining(building):
        _charge_budget(building, room.db_key, size)  # raises with used/total detail
    profile.size = size
    profile.save(update_fields=["size"])
    return profile


def building_exits(
    building: Building,
    *,
    viewer: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever looks, staff and a GM included
) -> list[DefaultObject]:
    """The exits between this building's rooms, less the secret ones ``viewer`` has not found.

    An owner is shown none before finding it, in their own house either. Staff and a GM see
    them all (#6300).
    """
    room_ids = set(
        RoomProfile.objects.filter(area=building.area).values_list("objectdb_id", flat=True)
    )
    exits = _grid_exits_for_rooms(room_ids)
    if finds_by_real_name(viewer):
        return list(exits)
    found = ExitProfile.found_by.through.objects.filter(charactersheet_id=viewer.pk)
    return list(
        exits.filter(
            Q(exit_profile__search_level__isnull=True) | Q(pk__in=found.values("exitprofile_id"))
        )
    )


def _stranded_rooms(
    building: Building,
    *,
    drop_room_id: int | None = None,
    drop_exit_ids: frozenset[int] = frozenset(),
) -> list[str]:
    """Names of rooms unreachable from the entry room after a hypothetical removal.

    Thin building-flavored wrapper over ``grid_services.stranded_rooms``: the
    anchor is the building's entry room and the room set is everything in the
    building's area. Buildings top out at a few hundred rooms, so this is cheap.
    """
    entry = building.entry_room
    if entry is None:
        return []
    room_ids = set(
        RoomProfile.objects.filter(area=building.area).values_list("objectdb_id", flat=True)
    )
    orphaned = _grid_stranded_rooms(
        anchor_room_id=entry.objectdb_id,
        room_ids=room_ids,
        drop_room_id=drop_room_id,
        drop_exit_ids=drop_exit_ids,
    )
    if not orphaned:
        return []
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    return list(ObjectDB.objects.filter(pk__in=orphaned).values_list("db_key", flat=True))


def link_rooms(
    *,
    persona: Persona,
    room_a: DefaultObject,
    room_b: DefaultObject,
    name_ab: str,
    name_ba: str,
) -> None:
    """Create a named exit pair between two existing rooms in the same building.

    This is where freeform exit names live ("through the oak door");
    directional digs derive theirs from the direction.
    """
    building = _require_building_trustee(persona, room_a)
    for other in (room_b,):
        try:
            other_profile = other.room_profile
        except RoomProfile.DoesNotExist as exc:
            msg = "Both rooms must be in this building."
            raise RoomBuildError(msg) from exc
        if other_profile.area_id != building.area_id:
            msg = "Both rooms must be in this building."
            raise RoomBuildError(msg)
    if not name_ab.strip() or not name_ba.strip():
        msg = "Both exit names are needed (one for each direction)."
        raise RoomBuildError(msg)
    spec_ab = DIRECTIONS.get(name_ab.strip().lower())
    spec_ba = DIRECTIONS.get(name_ba.strip().lower())
    _refuse_taken_exit_name(room_a, name_ab.strip(), spec_ab.aliases if spec_ab else ())
    _refuse_taken_exit_name(room_b, name_ba.strip(), spec_ba.aliases if spec_ba else ())
    from world.apartments.doors import guards_turned_by_a_new_way, move_guard  # noqa: PLC0415

    turned = guards_turned_by_a_new_way(room_a, room_b)
    for held, way_in in turned:
        if way_in is None:
            msg = (
                f"A second way would make the lock or bars on {held.db_key} in "
                f"{held.location.db_key} guard the other room. Unlock it first."
            )
            raise RoomBuildError(msg)
    with transaction.atomic():
        for held, way_in in turned:
            move_guard(held, way_in)
        _grid_create_exit_pair(
            name=name_ab.strip(),
            aliases=spec_ab.aliases if spec_ab else (),
            reverse_name=name_ba.strip(),
            reverse_aliases=spec_ba.aliases if spec_ba else (),
            room_a=room_a,
            room_b=room_b,
        )


def exit_pair(exit_obj: DefaultObject) -> list[DefaultObject]:
    """The exit and its reverse-direction sibling (if one exists).

    Read from the two rooms' cached contents, since every step through a door asks (#5829).
    Two rooms may be linked twice: the n-th exit each way are one door.
    """
    here, there = exit_obj.location, exit_obj.destination
    if here is None or there is None:
        return [exit_obj]
    forward = sorted(e.pk for e in here.contents if e.destination == there)
    back = sorted((e for e in there.contents if e.destination == here), key=lambda e: e.pk)
    place = forward.index(exit_obj.pk) if exit_obj.pk in forward else 0
    return [exit_obj, *back[place : place + 1]]


def unlink_rooms(*, persona: Persona, exit_obj: DefaultObject) -> None:
    """Remove an exit (and its reverse sibling), refusing to strand rooms.

    The building's last way in from outside counts too (#5766): its owner cannot make
    another, because ``link_rooms`` joins rooms of one building only.
    """
    source = exit_obj.db_location
    building = _require_building_trustee(persona, source)
    pair = exit_pair(exit_obj)
    dropped = frozenset(e.pk for e in pair)
    stranded = _stranded_rooms(building, drop_exit_ids=dropped)
    stranded += _shut_off(building, drop_exit_ids=dropped)
    if stranded:
        names = ", ".join(sorted(stranded))
        msg = f"Removing that exit would cut off: {names}. Link them another way first."
        raise RoomBuildError(msg)
    for e in pair:
        e.delete()


def rename_exit(*, persona: Persona, exit_obj: DefaultObject, name: str) -> None:
    """Rename one direction of an exit (the reverse keeps its own name)."""
    _require_building_trustee(persona, exit_obj.db_location)
    if not name.strip():
        msg = "The exit needs a name."
        raise RoomBuildError(msg)
    _refuse_taken_exit_name(exit_obj.db_location, name.strip(), renaming=exit_obj)
    exit_obj.db_key = name.strip()
    exit_obj.save(update_fields=["db_key"])


def place_room(
    *,
    persona: Persona,
    room: DefaultObject,
    grid_x: int,
    grid_y: int,
    floor: int | None = None,
) -> RoomProfile:
    """Re-place a room on the building's cosmetic map grid (web canvas drag).

    Placement never gates play — it only moves the room's map cell. The one
    guard is cell collision on the target floor, so the map stays readable.
    """
    _require_building_trustee(persona, room)
    profile = room.room_profile
    target_floor = profile.floor if floor is None else floor
    try:
        _grid_place_room_on_grid(profile=profile, grid_x=grid_x, grid_y=grid_y, floor=target_floor)
    except GridServiceError as exc:
        raise RoomBuildError(exc.user_message) from exc
    return profile


def _shut_off(
    building: Building,
    *,
    drop_room_id: int | None = None,
    drop_exit_ids: frozenset[int] = frozenset(),
) -> list[str]:
    """The entry room's name when the removal takes the last way in from outside (#5766)."""
    from world.buildings.handover_services import ways_in  # noqa: PLC0415

    entries = set(ways_in(building.area_id).values_list("pk", "db_destination_id"))
    left = {pk for pk, room_id in entries if pk not in drop_exit_ids and room_id != drop_room_id}
    if building.entry_room is None or not entries or left:
        return []
    return [building.entry_room.objectdb.db_key]


def _room_removal_guards(building: Building, room: DefaultObject) -> None:
    """Raise RoomBuildError when the room can't be removed."""
    profile = room.room_profile
    if building.entry_room_id == profile.pk:
        msg = "The entry room can't be removed — it's the building's way in."
        raise RoomBuildError(msg)
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    if RoomFeatureInstance.objects.filter(room_profile=profile).active().exists():
        msg = "This room has an installed feature; remove that first."
        raise RoomBuildError(msg)
    from world.buildings.models import InteriorDesignDetails  # noqa: PLC0415
    from world.projects.constants import ProjectStatus  # noqa: PLC0415

    active_design = InteriorDesignDetails.objects.filter(
        room=profile,
        project__status__in=(ProjectStatus.PLANNING, ProjectStatus.ACTIVE),
    ).exists()
    if active_design:
        msg = "A decoration project is underway in this room; it must finish or be cancelled."
        raise RoomBuildError(msg)
    stranded = _stranded_rooms(building, drop_room_id=room.pk)
    stranded += _shut_off(building, drop_room_id=room.pk)
    if stranded:
        names = ", ".join(sorted(stranded))
        msg = f"Removing this room would cut off: {names}. Re-link them first."
        raise RoomBuildError(msg)


def remove_room(*, persona: Persona, room: DefaultObject) -> None:
    """Remove a room: evict tenants + contents to the entry room, delete exits.

    Budget reclaims implicitly (the room's units stop counting). Guards:
    never the entry room, no installed feature, and the exit graph must
    stay connected without it. (An active decoration project targeting the
    room also blocks — checked once INTERIOR_DESIGN lands.)
    """
    from django.utils import timezone  # noqa: PLC0415
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.locations.models import LocationTenancy  # noqa: PLC0415
    from world.locations.services import end_tenancy  # noqa: PLC0415
    from world.magic.services.gain import set_residence  # noqa: PLC0415

    building = _require_building_trustee(persona, room)
    _room_removal_guards(building, room)
    profile = room.room_profile
    entry_obj = building.entry_room.objectdb if building.entry_room else None

    now = timezone.now()
    with transaction.atomic():
        for tenancy in LocationTenancy.objects.filter(room_profile=profile).filter(
            models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=now)
        ):
            end_tenancy(tenancy, ended_at=now)
        # A deed keeps the owner's residence when the tenancies end, and the room is going.
        for resident in CharacterSheet.objects.filter(current_residence=profile):
            set_residence(resident, None)
        # The exits go before the contents move: an exit is one of the room's
        # contents, so moving first carried the dropped room's own exits into the
        # entry room, where they outlived it (#3657 tranche 19).
        ObjectDB.objects.filter(
            db_typeclass_path=EXIT_TYPECLASS_PATH,
            db_location=room,
        ).delete()
        ObjectDB.objects.filter(
            db_typeclass_path=EXIT_TYPECLASS_PATH,
            db_destination=room,
        ).delete()
        if entry_obj is not None:
            for obj in list(room.contents):
                obj.move_to(entry_obj, quiet=True)
        room.delete()


# ---------------------------------------------------------------------------
# BUILDING_EXTENSION — grow the space budget via a funded project (#670)
# ---------------------------------------------------------------------------


def start_building_extension(*, persona: Persona, building: Building, added_budget: int):
    """Open a BUILDING_EXTENSION project adding ``added_budget`` units on completion.

    For the owner or a trustee. Threshold scales with the budget added
    (``EXTENSION_THRESHOLD_PER_UNIT``, PLACEHOLDER pending the economy pass);
    funding flows through the standard contribution pipe.
    """
    from datetime import timedelta  # noqa: PLC0415

    from world.buildings.models import BuildingExtensionDetails  # noqa: PLC0415
    from world.buildings.room_constants import EXTENSION_THRESHOLD_PER_UNIT  # noqa: PLC0415
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415
    from world.projects.constants import (  # noqa: PLC0415
        ProjectKind,
    )
    from world.projects.services import open_project  # noqa: PLC0415

    entry = building.entry_room
    # TRUSTEE (#3902): structural work is "control any home state", which the
    # ruling gives to a trustee as well as the owner. A tenant may furnish the
    # place (room features) but not restructure the building it sits in.
    if entry is None or not has_standing(persona, entry.objectdb, at_least=LocationRole.TRUSTEE):
        msg = "Only the building's owner or a trustee can extend it."
        raise RoomBuildError(msg)
    if added_budget < 1:
        msg = "The extension must add at least one unit of space."
        raise RoomBuildError(msg)

    with transaction.atomic():
        project = open_project(
            kind=ProjectKind.BUILDING_EXTENSION,
            owner_persona=persona,
            lasts=timedelta(days=30),
            threshold_target=added_budget * EXTENSION_THRESHOLD_PER_UNIT,
            description=f"Extend {building} by {added_budget} units",
        )
        BuildingExtensionDetails.objects.create(
            project=project,
            building=building,
            added_budget=added_budget,
        )
    return project


def complete_building_extension(project, outcome_tier: object | None = None) -> None:  # noqa: ARG001
    """Kind handler: apply the extension's budget to the building, exactly once.

    Registered with ``register_kind_handler`` at app-ready time; signature
    matches the framework's ``KindHandler`` (project, outcome_tier).
    """
    from django.utils import timezone  # noqa: PLC0415

    from world.buildings.models import BuildingExtensionDetails  # noqa: PLC0415

    with transaction.atomic():
        # The claim filter hits the DB, so a second call sees the non-null
        # applied_at and no-ops even though the cached instance is stale.
        claimed = BuildingExtensionDetails.objects.filter(
            project=project, applied_at__isnull=True
        ).update_with_reason(
            reason="issue #3817: intentional atomic write",
            applied_at=timezone.now(),
        )
        if not claimed:
            return
        details = BuildingExtensionDetails.objects.get(project=project)
        # Instance mutation, not queryset .update(): SharedMemoryModel keeps
        # one live instance per row, and a queryset update would leave every
        # holder of it (including this test run) reading the old budget.
        building = details.building
        building.space_budget += details.added_budget
        building.save(update_fields=["space_budget"])
    logger.info(
        "building extension %s applied: +%d units to building %s.",
        project.pk,
        details.added_budget,
        details.building_id,
    )


# ---------------------------------------------------------------------------
# INTERIOR_DESIGN — commission a polish template against a building/room (#670)
# ---------------------------------------------------------------------------


def _check_template_prerequisites(building: Building, template) -> None:
    """Refuse commissioning when the building misses a tier prerequisite."""
    from world.buildings.models import BuildingPolish  # noqa: PLC0415

    for prereq in template.tier_prerequisites.select_related("category"):
        row = BuildingPolish.objects.filter(building=building, category=prereq.category).first()
        current = row.value if row else 0
        if current < prereq.min_value:
            msg = (
                f"'{template.name}' needs {prereq.category.name} at "
                f"{prereq.tier_name} ({prereq.min_value}); this building is at {current}."
            )
            raise RoomBuildError(msg)


def commission_decoration(
    *,
    persona: Persona,
    building: Building,
    template,
    room: DefaultObject | None = None,
):
    """Open an INTERIOR_DESIGN project applying ``template``'s polish on completion.

    For the owner or a trustee; checks the template's tier prerequisites against the
    building's current polish. ``room=None`` targets the whole building.
    Threshold = the template's admin-authored ``base_cost``.
    """
    from datetime import timedelta  # noqa: PLC0415

    from world.buildings.models import InteriorDesignDetails  # noqa: PLC0415
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415
    from world.projects.constants import (  # noqa: PLC0415
        ProjectKind,
    )
    from world.projects.services import open_project  # noqa: PLC0415

    entry = building.entry_room
    # TRUSTEE (#3902): structural work is "control any home state", which the
    # ruling gives to a trustee as well as the owner. A tenant may furnish the
    # place (room features) but not restructure the building it sits in.
    if entry is None or not has_standing(persona, entry.objectdb, at_least=LocationRole.TRUSTEE):
        msg = "Only the building's owner or a trustee can commission decoration."
        raise RoomBuildError(msg)
    room_profile = None
    if room is not None:
        try:
            room_profile = room.room_profile
        except RoomProfile.DoesNotExist as exc:
            msg = "That room isn't part of this building."
            raise RoomBuildError(msg) from exc
        if room_profile.area_id != building.area_id:
            msg = "That room isn't part of this building."
            raise RoomBuildError(msg)
    _check_template_prerequisites(building, template)

    with transaction.atomic():
        project = open_project(
            kind=ProjectKind.INTERIOR_DESIGN,
            owner_persona=persona,
            lasts=timedelta(days=30),
            threshold_target=max(1, template.base_cost),
            description=f"Commission '{template.name}'",
        )
        InteriorDesignDetails.objects.create(
            project=project,
            template=template,
            building=building,
            room=room_profile,
        )
    return project


def complete_interior_design(project, outcome_tier: object | None = None) -> None:  # noqa: ARG001
    """Kind handler: apply the commissioned template's polish, exactly once.

    Building target → ``apply_project_completion`` (snapshot + polish rows).
    Room target → each ``ProjectTemplatePolishIncrement`` through
    ``apply_room_polish_delta`` (which also recomputes prestige).
    """
    from django.utils import timezone  # noqa: PLC0415

    from world.buildings.models import InteriorDesignDetails  # noqa: PLC0415
    from world.buildings.polish_services import (  # noqa: PLC0415
        apply_project_completion,
        apply_room_polish_delta,
    )

    with transaction.atomic():
        claimed = InteriorDesignDetails.objects.filter(
            project=project, applied_at__isnull=True
        ).update_with_reason(
            reason="issue #3817: intentional atomic write",
            applied_at=timezone.now(),
        )
        if not claimed:
            return
        details = InteriorDesignDetails.objects.select_related("template", "building", "room").get(
            project=project
        )
        if details.room is None:
            apply_project_completion(details.building, details.template, source_project=project)
        else:
            for increment in details.template.polish_increment_rows.select_related("category"):
                apply_room_polish_delta(details.room, increment.category, increment.value)
    logger.info("interior design %s applied (template %s).", project.pk, details.template_id)
