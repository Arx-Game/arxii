"""Granting apartment rooms, building as they fill, and their template text (#5819).

Every lookup here reads by an index, and nothing grows with the number of characters.
A grant locks its site row, so two grants at once take two different slots.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, NamedTuple

from django.db import transaction
from django.db.models import Q, Subquery
from django.utils import timezone

from world.apartments.constants import (
    DEFAULT_DESCRIPTIONS,
    DEFAULT_NAMES,
    FLOORS_PER_BUILDING,
    OUT_EXIT_ALIASES,
    OUT_EXIT_NAME,
    SLOTS_PER_HALL,
    ApartmentPiece,
    Wing,
)
from world.apartments.models import ApartmentHall, ApartmentRoom, ApartmentSite
from world.areas.services import _room_display_name, containing_areas

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import RoomProfile
    from world.apartments.models import ApartmentTemplate
    from world.areas.models import Area
    from world.character_creation.models import Beginnings
    from world.character_sheets.models import CharacterSheet
    from world.missions.models import MissionInstance
    from world.scenes.models import Persona


class HallPlace(NamedTuple):
    """Where a hall stands: building from 1, floor from 1, and its wing."""

    building: int
    floor: int
    wing: int


def hall_index(place: HallPlace) -> int:
    """How many halls fill before the hall at ``place``."""
    floors_before = (place.building - 1) * FLOORS_PER_BUILDING + place.floor - 1
    return floors_before * len(Wing) + place.wing


def hall_place(index: int) -> HallPlace:
    """The place of the hall that fills after ``index`` other halls."""
    floors, wing = divmod(index, len(Wing))
    building, floor = divmod(floors, FLOORS_PER_BUILDING)
    return HallPlace(building + 1, floor + 1, wing)


# ------------------------------------------------------------ rollback

# A rolled-back transaction reverts the tables, not the identity map or a room's kept
# contents. Each thing a grant makes is noted here with how to take it back out
# (django_notes.md, "Idmapper Rollback Staleness").
_undo: ContextVar[list[Callable[[], None]] | None] = ContextVar("apartment_undo", default=None)


@contextmanager
def discarding_rooms_on_failure() -> Iterator[None]:
    """Take everything granted inside out of memory if the block raises.

    Wrap any transaction that grants a room and may still fail afterwards. Nests. A caller
    that makes something of its own inside it names its own way back with ``on_failure``.
    """
    outer = _undo.get()
    steps: list[Callable[[], None]] = []
    token = _undo.set(steps)
    finished = False
    try:
        yield
        finished = True
    finally:
        _undo.reset(token)
        if not finished:
            for step in reversed(steps):
                step()
        elif outer is not None:
            outer.extend(steps)


def on_failure(step: Callable[[], None]) -> None:
    """Run ``step`` if the ``discarding_rooms_on_failure`` around the caller fails."""
    steps = _undo.get()
    if steps is not None:
        steps.append(step)


def _forget(row: object) -> None:
    on_failure(lambda: row.flush_from_cache(force=True))


def _forget_room(profile: RoomProfile) -> None:
    _forget(profile.objectdb)
    _forget(profile)


def forget_objects(*objects: ObjectDB) -> None:  # noqa: OBJECTDB_PARAM - an exit or a character
    """Take these new objects out of the room they are in, and out of memory, on a failure."""
    for each in objects:

        def step(each: ObjectDB = each) -> None:
            source = each.location
            if source is not None:
                source.contents_cache.remove(each)
            each.flush_from_cache(force=True)

        on_failure(step)


# ------------------------------------------------------------ templates


def template_name(site: ApartmentSite, piece: str) -> str:
    row = site.cached_templates.get(piece)
    return row.name if row is not None else DEFAULT_NAMES[piece]


def template_description(site: ApartmentSite, piece: str) -> str:
    row = site.cached_templates.get(piece)
    return (row.description if row is not None else "") or DEFAULT_DESCRIPTIONS[piece]


def _template_size(site: ApartmentSite, piece: str):
    from evennia_extensions.models import RoomSizeTier  # noqa: PLC0415
    from evennia_extensions.seeds import DEFAULT_ROOM_SIZE_NAME  # noqa: PLC0415

    row = site.cached_templates.get(piece)
    if row is not None and row.size is not None:
        return row.size
    return RoomSizeTier.objects.filter(name=DEFAULT_ROOM_SIZE_NAME).first()


def untouched_room_description(profile: RoomProfile) -> str:
    """The template text for an apartment room or hall with none of its own, else ""."""
    try:
        room = profile.apartment_room
    except ApartmentRoom.DoesNotExist:
        pass
    else:
        return template_description(room.site, ApartmentPiece.BEDROOM)
    try:
        hall = profile.apartment_hall
    except ApartmentHall.DoesNotExist:
        return ""
    return template_description(hall.site, ApartmentPiece.HALLWAY)


def _building_name(name: str, number: int) -> str:
    return name if number == 1 else f"{name} {number}"


def _rename(objects: list, key: str) -> None:
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    for each in objects:
        each.db_key = key
    ObjectDB.objects.bulk_update(objects, ["db_key"])


def reapply_piece(site: ApartmentSite, piece: str) -> None:
    """Carry a piece's template to its rooms again, the placeholder where it has none."""
    from world.apartments.models import ApartmentTemplate  # noqa: PLC0415

    site.forget_templates()
    template = site.cached_templates.get(piece) or ApartmentTemplate(
        site=site,
        piece=piece,
        name=DEFAULT_NAMES[piece],
        size=_template_size(site, piece),
    )
    apply_template(template)


#: Why a template's write goes past ``save()``: the instances written are the kept ones.
_TEMPLATE_WRITE = "One staff template edit, written to every room that uses it (#5819)."


def apply_template(template: ApartmentTemplate) -> None:
    """Carry a written template to every room still using it.

    Descriptions are read from the template, so nothing is written for them. A room's
    name is its game object's key, which the whole game reads, so names (and sizes) are
    written here in one update each. A room its resident wrote is left alone.
    """
    template.site.forget_templates()
    if template.piece == ApartmentPiece.BUILDING:
        _apply_building_name(template.site, template.name)
        return
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    if template.piece == ApartmentPiece.BEDROOM:
        rows = ApartmentRoom.objects.filter(site=template.site, has_own_text=False)
    else:
        rows = ApartmentHall.objects.filter(site=template.site)
    ids = rows.values("room_profile_id")
    _rename(list(ObjectDB.objects.filter(pk__in=Subquery(ids))), template.name)
    if template.size is not None:
        profiles = list(RoomProfile.objects.filter(pk__in=Subquery(ids)))
        for profile in profiles:
            profile.size = template.size
        RoomProfile.objects.bulk_update_with_reason(profiles, ["size"], reason=_TEMPLATE_WRITE)


def _apply_building_name(site: ApartmentSite, name: str) -> None:
    """Rename a site's buildings and the doors into them from the Circle."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from world.areas.models import Area  # noqa: PLC0415

    entrances = list(
        ApartmentHall.objects.filter(site=site, floor=1, wing=Wing.CENTRAL).values_list(
            "building_number", "area_id", "room_profile_id"
        )
    )
    numbers_by_area = {area_id: number for number, area_id, _ in entrances}
    numbers_by_room = {room_id: number for number, _, room_id in entrances}
    description = template_description(site, ApartmentPiece.BUILDING)
    areas = list(Area.objects.filter(pk__in=numbers_by_area))
    for area in areas:
        area.name = _building_name(name, numbers_by_area[area.pk])
        area.description = description
    Area.objects.bulk_update_with_reason(areas, ["name", "description"], reason=_TEMPLATE_WRITE)
    exits = list(
        ObjectDB.objects.filter(
            db_location_id=site.circle_id, db_destination_id__in=numbers_by_room
        )
    )
    for exit_obj in exits:
        exit_obj.db_key = _building_name(name, numbers_by_room[exit_obj.db_destination_id])
        # The exit's command is named for its key and is built again on next use.
        exit_obj.cmdset.remove_default()
    ObjectDB.objects.bulk_update(exits, ["db_key"])


# ------------------------------------------------------------ building


def _new_room(
    site: ApartmentSite,
    piece: str,
    area: Area,
    *,
    floor: int,
    grid: tuple[int, int] | None = None,
) -> RoomProfile:
    from world.areas.grid_services import create_room  # noqa: PLC0415

    profile = create_room(
        area=area,
        name=template_name(site, piece),
        size=_template_size(site, piece),
        floor=floor - 1,
        grid_x=grid[0] if grid else None,
        grid_y=grid[1] if grid else None,
    )
    _forget_room(profile)
    return profile


def _link(
    room_a: ObjectDB, room_b: ObjectDB, *, name: str, reverse: str
) -> tuple[ObjectDB, ObjectDB]:
    from world.areas.constants import DIRECTIONS  # noqa: PLC0415
    from world.areas.grid_services import create_exit_pair  # noqa: PLC0415

    def aliases(word: str) -> tuple[str, ...]:
        if word == OUT_EXIT_NAME:
            return OUT_EXIT_ALIASES
        return DIRECTIONS[word].aliases if word in DIRECTIONS else ()

    pair = create_exit_pair(
        name=name,
        aliases=aliases(name),
        reverse_name=reverse,
        reverse_aliases=aliases(reverse),
        room_a=room_a,
        room_b=room_b,
    )
    forget_objects(*pair)
    return pair


def _new_building_area(site: ApartmentSite, number: int) -> Area:
    from world.areas.constants import AreaLevel  # noqa: PLC0415
    from world.areas.models import Area  # noqa: PLC0415

    around = site.circle.area
    while around is not None and around.level <= AreaLevel.BUILDING:
        around = around.parent
    area = Area.objects.create(
        name=_building_name(template_name(site, ApartmentPiece.BUILDING), number),
        level=AreaLevel.BUILDING,
        parent=around,
        description=template_description(site, ApartmentPiece.BUILDING),
    )
    _forget(area)
    return area


def _open_hall(site: ApartmentSite, place: HallPlace) -> ApartmentHall:
    """Make the hall at ``place`` and the way into it."""
    from world.areas.constants import DIRECTIONS  # noqa: PLC0415

    new_building = place.floor == 1 and place.wing == Wing.CENTRAL
    link_from = None
    if not new_building:
        # A central hall hangs under the one below it; a wing off its floor's central.
        below = place.floor - 1 if place.wing == Wing.CENTRAL else place.floor
        link_from = ApartmentHall.objects.get(
            site=site, building_number=place.building, floor=below, wing=Wing.CENTRAL
        )
    area = link_from.area if link_from else _new_building_area(site, place.building)
    step = DIRECTIONS.get(Wing(place.wing).name.lower())
    profile = _new_room(
        site,
        ApartmentPiece.HALLWAY,
        area,
        floor=place.floor,
        grid=(step.dx, step.dy) if step else (0, 0),
    )
    if link_from is None:
        name = _building_name(template_name(site, ApartmentPiece.BUILDING), place.building)
        _link(site.circle.objectdb, profile.objectdb, name=name, reverse=OUT_EXIT_NAME)
    else:
        name = "up" if place.wing == Wing.CENTRAL else Wing(place.wing).name.lower()
        _link(
            link_from.room_profile.objectdb,
            profile.objectdb,
            name=name,
            reverse=DIRECTIONS[name].opposite,
        )
    hall = ApartmentHall.objects.create(
        site=site,
        building_number=place.building,
        area=area,
        floor=place.floor,
        wing=place.wing,
        room_profile=profile,
    )
    _forget(hall)
    return hall


def _hall_with_a_free_slot(site: ApartmentSite) -> ApartmentHall:
    """The newest hall if it has room, else the next one, newly made."""
    # Read as values: the count must be the table's, not a kept instance's.
    newest = (
        ApartmentHall.objects.filter(site=site)
        .order_by("-building_number", "-floor", "-wing")
        .values_list("pk", "bedroom_count", "building_number", "floor", "wing")
        .first()
    )
    if newest is None:
        return _open_hall(site, hall_place(0))
    pk, count, *place = newest
    if count >= SLOTS_PER_HALL:
        return _open_hall(site, hall_place(hall_index(HallPlace(*place)) + 1))
    hall = ApartmentHall.objects.get(pk=pk)
    hall.bedroom_count = count
    return hall


def _move_in(sheet: CharacterSheet, profile: RoomProfile) -> None:
    """Make the resident a tenant, and the room their home only when they have none."""
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.models import LocationTenancy  # noqa: PLC0415
    from world.locations.services import grant_tenancy, set_primary_home  # noqa: PLC0415

    persona = sheet.primary_persona
    # Read before the grant: granting a tenancy fills an empty current residence.
    needs_home = (
        sheet.current_residence_id is None
        and not LocationTenancy.objects.filter(
            tenant_persona=persona, is_primary_home=True
        ).exists()
    )
    previous = sheet.current_residence
    previous_home = sheet.character.db_home

    def restore() -> None:
        sheet.current_residence = previous
        sheet.character.db_home = previous_home

    on_failure(restore)
    tenancy = grant_tenancy(
        kind=LocationRole.TENANT,
        room_profile=profile,
        tenant_persona=persona,
        notes="Apartment",
    )
    _forget(tenancy)
    if needs_home:
        set_primary_home(persona=persona, room=profile.objectdb)


def _alias_door(door: ObjectDB) -> None:
    """Let a door be typed by the first word of its resident's name."""
    door.aliases.clear()
    words = door.db_key.split()
    if len(words) > 1:
        door.aliases.add(words[0])
    # The exit's command is named for its key and aliases, and is built again on next use.
    door.cmdset.remove_default()


def rename_resident_doors(sheet: CharacterSheet, name: str) -> None:
    """Carry a character's new name to the doors of their bedrooms."""
    rooms = ApartmentRoom.objects.filter(resident=sheet).select_related("door__objectdb")
    for room in rooms:
        door = room.door.objectdb
        door.db_key = name
        door.save(update_fields=["db_key"])
        _alias_door(door)


def grant_apartment(sheet: CharacterSheet, site: ApartmentSite) -> ApartmentRoom:
    """Give the character a bedroom at ``site``; the one they hold there if any."""
    from evennia_extensions.models import ExitProfile  # noqa: PLC0415
    from evennia_extensions.services.exits import set_locked  # noqa: PLC0415

    with discarding_rooms_on_failure(), transaction.atomic():
        ApartmentSite.objects.select_for_update().filter(pk=site.pk).values_list(
            "pk", flat=True
        ).get()
        held = ApartmentRoom.objects.filter(site=site, resident=sheet).first()
        if held is not None:
            return held
        hall = _hall_with_a_free_slot(site)
        previous_count = hall.bedroom_count
        on_failure(lambda: setattr(hall, "bedroom_count", previous_count))
        profile = _new_room(site, ApartmentPiece.BEDROOM, hall.area, floor=hall.floor)
        profile.is_public = False
        profile.save(update_fields=["is_public"])
        door, _ = _link(
            hall.room_profile.objectdb,
            profile.objectdb,
            name=sheet.primary_persona.name,
            reverse=OUT_EXIT_NAME,
        )
        _alias_door(door)
        door_profile = ExitProfile.get_or_create_for_exit(door)
        _forget(door_profile)
        set_locked(door, True)
        room = ApartmentRoom.objects.create(
            hall=hall,
            site=site,
            slot=previous_count + 1,
            resident=sheet,
            room_profile=profile,
            door=door_profile,
        )
        _forget(room)
        hall.bedroom_count = previous_count + 1
        hall.save(update_fields=["bedroom_count"])
        _move_in(sheet, profile)
    return room


def grant_for_beginnings(
    sheet: CharacterSheet, beginnings: Beginnings | None
) -> ApartmentRoom | None:
    """The bedroom a new character of ``beginnings`` gets; None where it has no site."""
    if beginnings is None:
        return None
    site = ApartmentSite.objects.filter(beginnings=beginnings).first()
    return None if site is None else grant_apartment(sheet, site)


def grant_for_mission(instance: MissionInstance) -> None:
    """Give everybody on a run that succeeded the room its mission grants, if it grants one."""
    site = ApartmentSite.objects.filter(mission_template_id=instance.template_id).first()
    if site is None:
        return
    for member in instance.participants.select_related("character"):
        grant_apartment(member.character, site)


# ------------------------------------------------------------ a resident's own text


def note_resident_text(profile: RoomProfile) -> None:
    """After an edit of a room: whether an apartment bedroom now has words of its own."""
    try:
        room = profile.apartment_room
    except ApartmentRoom.DoesNotExist:
        return
    from evennia_extensions.models import ObjectDisplayData  # noqa: PLC0415

    try:
        written = profile.objectdb.display_data.permanent_description
    except ObjectDisplayData.DoesNotExist:
        written = ""
    own = bool(written) or (
        profile.objectdb.db_key != template_name(room.site, ApartmentPiece.BEDROOM)
    )
    if own != room.has_own_text:
        room.has_own_text = own
        room.save(update_fields=["has_own_text"])


def restore_template_text(room: ApartmentRoom) -> None:
    """Put a bedroom back to its template's name and description."""
    from evennia_extensions.models import ObjectDisplayData  # noqa: PLC0415

    obj = room.room_profile.objectdb
    name = template_name(room.site, ApartmentPiece.BEDROOM)
    obj.db_key = name
    obj.save(update_fields=["db_key"])
    display, _ = ObjectDisplayData.objects.get_or_create(object=obj)
    display.longname = ""
    display.permanent_description = ""
    display.save(update_fields=["longname", "permanent_description", "updated_date"])
    room.has_own_text = False
    room.save(update_fields=["has_own_text"])
    obj._broadcast_room_state()  # noqa: SLF001


# An area with every area above it, loaded with the row that names it: the ladder is
# shorter than this, so one query reads a whole path.
_AREA_CHAIN = "__".join(["parent"] * 9)


class Home(NamedTuple):
    """One home of a character: its name, where it is, and whether it is a house or a room.

    ``id`` is the deed's for a house and the tenancy's for a room, so it is unique only
    among homes of one kind.
    """

    id: int
    name: str
    where: str
    is_house: bool


def _path(area: Area | None) -> str:
    """``area`` and every area above it, outermost first."""
    return " - ".join(each.name for each in reversed(containing_areas(area)))


def homes_of(persona: Persona) -> list[Home]:
    """The house buildings ``persona`` owns and the bedrooms they hold, in two queries.

    ``persona`` is a character's primary face: what a disguise or another face holds is
    never read here. Ownership is the deed (``LocationOwnership``). A bedroom is a room
    held as a tenant or above that is an apartment room or the primary home.
    """
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.models import LocationOwnership, LocationTenancy  # noqa: PLC0415

    owned = (
        LocationOwnership.objects.filter(
            holder_persona=persona, ended_at__isnull=True, area__building_profile__isnull=False
        )
        .select_related(f"area__{_AREA_CHAIN}")
        .order_by("area__name", "pk")
    )
    held = (
        LocationTenancy.objects.filter(
            Q(room_profile__apartment_room__isnull=False) | Q(is_primary_home=True),
            tenant_persona=persona,
            kind__in=(LocationRole.TENANT, LocationRole.TRUSTEE),
            room_profile__isnull=False,
        )
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()))
        .select_related(
            "room_profile__objectdb__display_data", f"room_profile__area__{_AREA_CHAIN}"
        )
        .order_by("pk")
    )
    houses = [Home(row.pk, row.area.name, _path(row.area.parent), True) for row in owned]
    rooms = [
        Home(
            row.pk,
            _room_display_name(row.room_profile.objectdb),
            _path(row.room_profile.area),
            False,
        )
        for row in held
    ]
    return houses + rooms
