"""A city grid from a table (#5866): additions-only entry of areas, rooms and the ways between.

Three kinds of row, told apart by their first cell::

    area | slug | name | level | parent slug | x | y
    room | area-slug/room-slug | name | x | y | floor | size | outdoors | description
    exit | room key | direction | room key

A room is outdoors with ``yes``, outdoors under a roof with ``roofed`` (no sun or rain reaches
it), and indoors with ``no`` or nothing.

A row may name something that already exists or something an earlier row makes. An ``exit``
row makes the pair, there and back. The rules are the paste scaffold's
(``web.admin.paste_common``): an area or room that exists is skipped, never updated; a name
that resolves to nothing is an error; nothing is deleted; one transaction makes every row or
none. New rooms are drafts, as a room dug in the Atlas is (#3477), unless the operator ticks
the box that opens them.

A room's x and y say where it stands among the rooms of its own area. Outside a building the
Atlas draws a whole city as one map (#6002), so once the exits are made, each area's new rooms
are set down on that map together, where their exits join them to the rest.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Container
from dataclasses import dataclass, field

from django.contrib import messages
from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from core.identifier_dashes import contains_dash
from evennia_extensions.constants import RoomEnclosure
from evennia_extensions.models import RoomProfile, RoomSizeTier
from web.admin.paste_common import (
    ACTION_CREATE,
    STATUS_CREATE,
    STATUS_ERROR,
    PasteRow,
    check_post,
    digest_of,
    refusal,
)
from web.admin.tuning.views import superuser_required
from world.areas.city_map import settle_new_rooms
from world.areas.constants import DIRECTIONS, UNFINISHED_ROOM_DESC, AreaLevel, GridOrigin
from world.areas.grid_services import (
    create_exit_pair,
    create_room,
    exits_from_rooms,
    is_slug_segment,
    map_root,
)
from world.areas.models import Area
from world.buildings.handover_services import open_waiting_ways_in

KIND_AREA = "area"
KIND_ROOM = "room"
KIND_EXIT = "exit"

#: The columns after the kind, as the page shows them.
COLUMNS: dict[str, tuple[str, ...]] = {
    KIND_AREA: ("slug", "name", "level", "parent slug", "x", "y"),
    KIND_ROOM: (
        "key",
        "name",
        "x",
        "y",
        "floor",
        "size",
        "outdoors (yes, no or roofed)",
        "description",
    ),
    KIND_EXIT: ("room key", "direction", "room key"),
}
MAX_NAME = 200
MAX_AREA_SLUG = 100
MAX_ROOM_KEY = 255
#: A map cell or a floor; well inside the smallest column that stores one.
MAX_CELL = 10_000

_LEVELS = {label.lower(): AreaLevel(value) for value, label in AreaLevel.choices}
#: What the outdoors column makes of the room: how open to the sky it is, "" for indoors.
_OUTDOORS: dict[str, str] = {
    "yes": RoomEnclosure.OPEN_AIR,
    "roofed": RoomEnclosure.ROOFED,
    "no": "",
    "": "",
}

Cell = tuple[int, int]


@dataclass
class GridRow(PasteRow):
    """One line of the table, resolved. ``key`` is the slug or room key it makes."""

    kind: str = ""
    name: str = ""
    key: str = ""
    parent_slug: str = ""
    level: int | None = None
    x: int | None = None
    y: int | None = None
    floor: int = 0
    size_id: int | None = None
    #: The ``RoomEnclosure`` of an outdoor room; "" for an indoor one.
    outdoors: str = ""
    description: str = ""
    direction: str = ""
    destination: str = ""

    @property
    def will_create(self) -> str:
        if self.kind == KIND_AREA:
            level = AreaLevel(self.level).label if self.level is not None else ""
            where = f" in {self.parent_slug}" if self.parent_slug else ""
            return f"{level}{where}, map square {_cell_label(self.x, self.y)}"
        if self.kind == KIND_ROOM:
            floor = f", floor {self.floor}" if self.floor else ""
            return f"Room {self.key}, map square {_cell_label(self.x, self.y)}{floor}"
        return f"Exits {self.direction} and {DIRECTIONS[self.direction].opposite}"


def _cell_label(x: int | None, y: int | None) -> str:
    return "none" if x is None or y is None else f"{x}, {y}"


def _whole(raw: str, what: str, row: GridRow) -> int | None:
    """``raw`` as a whole number in range, None for a blank cell; a bad one fails the row."""
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        value = MAX_CELL + 1
    if abs(value) > MAX_CELL:
        row.fail(f"{what} is a whole number up to {MAX_CELL}, not {raw!r}")
        return None
    return value


def _map_square(raw_x: str, raw_y: str, row: GridRow) -> None:
    row.x, row.y = _whole(raw_x, "x", row), _whole(raw_y, "y", row)
    if bool(raw_x) != bool(raw_y):
        row.fail("give both x and y, or neither")


def _check_name(row: GridRow) -> None:
    if not row.name:
        row.fail("no name")
    elif len(row.name) > MAX_NAME:
        row.fail(f"names are at most {MAX_NAME} characters")
    elif contains_dash(row.name):
        row.fail("names use a hyphen, not a dash")


def _names_in(lines: list[list[str]]) -> tuple[set[str], set[str]]:
    """The area slugs and the room keys a table's lines name."""
    slugs: set[str] = set()
    keys: set[str] = set()
    for cells in lines:
        kind, first = cells[0], cells[1]
        if kind == KIND_AREA:
            slugs.update((first, cells[4]))
        elif kind == KIND_ROOM:
            keys.add(first)
            slugs.add(first.partition("/")[0])
        elif kind == KIND_EXIT:
            keys.update((first, cells[3]))
    return slugs, keys


@dataclass
class _Known:
    """What the table's rows resolve against: the rows that exist, read once, and then
    whatever earlier rows of the table add. No row reads the database for itself."""

    #: Level and whether rooms may go in, by area slug.
    areas: dict[str, tuple[int, bool]] = field(default_factory=dict)
    rooms: set[str] = field(default_factory=set)
    #: The line that adds each area slug and room key this table makes.
    added: dict[str, int] = field(default_factory=dict)
    sizes: dict[str, int] = field(default_factory=dict)
    #: Taken map squares: ``(parent slug, x, y)`` and ``(area slug, floor, x, y)``.
    area_cells: set[tuple[str, int, int]] = field(default_factory=set)
    room_cells: set[tuple[str, int, int, int]] = field(default_factory=set)
    #: The room each way out leads to, by ``(room key, direction)``; "" for one with no key.
    ways: dict[tuple[str, str], str] = field(default_factory=dict)

    @classmethod
    def for_table(cls, lines: list[list[str]]) -> _Known:
        """Read what the table names, in a fixed number of queries whatever its length."""
        slugs, keys = _names_in(lines)
        known = cls(sizes={s.name.lower(): s.pk for s in RoomSizeTier.objects.all()})
        for slug, level, origin, parent, x, y in Area.objects.filter(
            Q(slug__in=slugs) | Q(parent__slug__in=slugs)
        ).values_list("slug", "level", "origin", "parent__slug", "grid_x", "grid_y"):
            if slug:
                known.areas[slug] = (level, origin == GridOrigin.AUTHORED)
            if parent and x is not None and y is not None:
                known.area_cells.add((parent, x, y))
        room_keys: dict[int, str] = {}
        for pk, key, slug, level, floor, x, y in RoomProfile.objects.filter(
            Q(fixture_key__in=keys) | Q(area__slug__in=slugs)
        ).values_list(
            "pk", "fixture_key", "area__slug", "area__level", "floor", "grid_x", "grid_y"
        ):
            if key:
                known.rooms.add(key)
                room_keys[pk] = key
            # Only a building's rooms are still numbered the way its rows are; a street's
            # square is a city square, and new streets go wherever their exits say.
            if level == AreaLevel.BUILDING and slug and x is not None and y is not None:
                known.room_cells.add((slug, floor, x, y))
        for name, start, end in exits_from_rooms(set(room_keys)).values_list(
            "db_key", "db_location_id", "db_destination_id"
        ):
            known.ways[room_keys[start], name.lower()] = room_keys.get(end, "")
        return known


def _already_there(row: GridRow, known: _Known, existing: Container[str]) -> bool:
    """Skip a row the database already has; fail one an earlier line of the table makes."""
    if row.key in known.added:
        row.fail(f"line {known.added[row.key]} already makes this {row.kind}")
    elif row.key in existing:
        row.skip(f"this {row.kind} exists")
    else:
        return False
    return True


def _area_row(row: GridRow, cells: list[str], known: _Known) -> None:
    row.key, row.name, raw_level, row.parent_slug, raw_x, raw_y = cells[1:7]
    if _already_there(row, known, known.areas):
        return
    if not is_slug_segment(row.key) or len(row.key) > MAX_AREA_SLUG:
        row.fail("a slug is lower-case words joined by hyphens")
    _check_name(row)
    row.level = _LEVELS.get(raw_level.lower())
    if row.level is None:
        row.fail(f"unknown level {raw_level!r}")
    _map_square(raw_x, raw_y, row)
    if row.parent_slug:
        parent = known.areas.get(row.parent_slug)
        if parent is None:
            row.fail(f"unknown parent area {row.parent_slug!r}")
        elif row.level is not None and row.level >= parent[0]:
            row.fail("an area is smaller than the one it is in")
    if row.parent_slug and row.x is not None and row.y is not None:
        square = (row.parent_slug, row.x, row.y)
        if square in known.area_cells:
            row.fail(f"map square {row.x}, {row.y} is taken")
        known.area_cells.add(square)
    if row.status == STATUS_CREATE and row.level is not None:
        known.areas[row.key] = (row.level, True)
        known.added[row.key] = row.line_no


def _take_room_square(row: GridRow, known: _Known) -> None:
    if row.x is None or row.y is None:
        return
    square = (row.parent_slug, row.floor, row.x, row.y)
    if square in known.room_cells:
        row.fail(f"map square {row.x}, {row.y} is taken")
    known.room_cells.add(square)


def _room_row(row: GridRow, cells: list[str], known: _Known) -> None:
    row.key, row.name, raw_x, raw_y, raw_floor, raw_size, raw_outdoors = cells[1:8]
    row.description = cells[8]
    if _already_there(row, known, known.rooms):
        return
    row.parent_slug, _, room_slug = row.key.partition("/")
    well_formed = is_slug_segment(row.parent_slug) and is_slug_segment(room_slug)
    if not well_formed or len(row.key) > MAX_ROOM_KEY:
        row.fail("a room key is area-slug/room-slug")
    _check_name(row)
    area = known.areas.get(row.parent_slug)
    if area is None:
        row.fail(f"unknown area {row.parent_slug!r}")
    elif not area[1]:
        row.fail(f"area {row.parent_slug!r} is not staff-built")
    _map_square(raw_x, raw_y, row)
    row.floor = _whole(raw_floor, "floor", row) or 0
    if raw_size:
        row.size_id = known.sizes.get(raw_size.lower())
        if row.size_id is None:
            row.fail(f"unknown size {raw_size!r}")
    outdoors = _OUTDOORS.get(raw_outdoors.lower())
    if outdoors is None:
        row.fail(f"outdoors is yes, no or roofed, not {raw_outdoors!r}")
    row.outdoors = outdoors or ""
    _take_room_square(row, known)
    if row.status == STATUS_CREATE:
        known.rooms.add(row.key)
        known.added[row.key] = row.line_no


def _exit_row(row: GridRow, cells: list[str], known: _Known) -> None:
    row.key, row.direction, row.destination = cells[1], cells[2].lower(), cells[3]
    row.name = f"{row.key} {row.direction} {row.destination}"
    for key in (row.key, row.destination):
        if key not in known.rooms:
            row.fail(f"unknown room {key!r}")
    if row.key == row.destination:
        row.fail("a room cannot lead to itself")
    direction = DIRECTIONS.get(row.direction)
    if direction is None:
        row.fail(f"unknown direction {row.direction!r}")
        return
    if row.status == STATUS_ERROR:
        return
    there, back = (row.key, row.direction), (row.destination, direction.opposite)
    if known.ways.get(there) == row.destination and known.ways.get(back) == row.key:
        row.skip("these exits exist")
        return
    for key, way in (there, back):
        if (key, way) in known.ways:
            row.fail(f"{key} already has an exit {way}")
    if row.status == STATUS_CREATE:
        known.ways[there], known.ways[back] = row.destination, row.key


_READERS: dict[str, Callable[[GridRow, list[str], _Known], None]] = {
    KIND_AREA: _area_row,
    KIND_ROOM: _room_row,
    KIND_EXIT: _exit_row,
}


def _split(text: str) -> list[tuple[int, list[str]]]:
    """Each non-blank, non-comment line as its cells, padded to its kind's width.

    A line is cut only as often as its kind has columns, so a pipe in the last one stays: a
    description keeps its colour codes (``|r``) as typed.
    """
    out: list[tuple[int, list[str]]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        kind = line.partition("|")[0].strip().lower()
        width = 1 + len(COLUMNS.get(kind, ("",)))
        cells = [cell.strip() for cell in line.split("|", width - 1)]
        cells[0] = kind
        out.append((line_no, cells + [""] * (width - len(cells))))
    return out


def parse_table(text: str) -> list[GridRow]:
    """Every row of ``text`` in order, resolved against the database and the rows above it."""
    split = _split(text)
    known = _Known.for_table([cells for _, cells in split])
    rows: list[GridRow] = []
    for line_no, cells in split:
        row = GridRow(line_no=line_no, kind=cells[0])
        rows.append(row)
        reader = _READERS.get(row.kind)
        if reader is None:
            row.name = cells[0]
            row.fail("a row starts with area, room or exit")
            continue
        reader(row, cells, known)
    return rows


def table_digest(rows: list[GridRow]) -> str:
    """A digest of exactly what the preview showed."""
    return digest_of(
        [
            (
                r.line_no, r.kind, r.key, r.name, r.status, r.parent_slug, r.level, r.x, r.y,
                r.floor, r.size_id, r.outdoors, r.description, r.direction, r.destination,
            )
            for r in rows
        ]
    )  # fmt: skip


def _create_areas(rows: list[GridRow], areas: dict[str, Area]) -> None:
    for row in rows:
        parent = areas[row.parent_slug] if row.parent_slug else None
        area = Area(
            name=row.name,
            slug=row.key,
            level=row.level,
            parent=parent,
            grid_x=row.x,
            grid_y=row.y,
            origin=GridOrigin.AUTHORED,
        )
        area.save()
        areas[row.key] = area


def _create_rooms(
    rows: list[GridRow], areas: dict[str, Area], *, publish: bool
) -> dict[str, RoomProfile]:
    sizes = RoomSizeTier.objects.in_bulk({r.size_id for r in rows if r.size_id is not None})
    made: dict[str, RoomProfile] = {}
    for row in rows:
        profile = create_room(
            area=areas[row.parent_slug],
            name=row.name,
            description=row.description or UNFINISHED_ROOM_DESC,
            size=sizes[row.size_id] if row.size_id is not None else None,
            grid_x=row.x,
            grid_y=row.y,
            floor=row.floor,
            origin=GridOrigin.AUTHORED,
            fixture_key=row.key,
        )
        changed: list[str] = []
        if row.outdoors:
            profile.is_outdoor, profile.enclosure = True, row.outdoors
            changed += ["is_outdoor", "enclosure"]
        if publish:
            profile.published_at = timezone.now()
            changed.append("published_at")
        if changed:
            profile.save(update_fields=changed)
        made[row.key] = profile
    return made


def _create_exits(rows: list[GridRow], made: dict[str, RoomProfile]) -> Counter[Area]:
    """Make the pairs; how many were made from each area."""
    named = {key for row in rows for key in (row.key, row.destination)}
    existing = RoomProfile.objects.filter(fixture_key__in=named - set(made)).select_related(
        "objectdb", "area"
    )
    rooms = made | {profile.fixture_key: profile for profile in existing}
    per_area: Counter[Area] = Counter()
    for row in rows:
        direction = DIRECTIONS[row.direction]
        create_exit_pair(
            name=row.direction,
            aliases=direction.aliases,
            reverse_name=direction.opposite,
            reverse_aliases=DIRECTIONS[direction.opposite].aliases,
            room_a=rooms[row.key].objectdb,
            room_b=rooms[row.destination].objectdb,
        )
        area = rooms[row.key].area
        if area is not None:
            per_area[area] += 1
    return per_area


def _place_on_city_maps(made: dict[str, RoomProfile]) -> None:
    """Set the new rooms down on their cities' maps, once for each city."""
    by_map: dict[Area, set[int]] = {}
    for profile in made.values():
        by_map.setdefault(map_root(profile.area), set()).add(profile.pk)
    for root, room_ids in by_map.items():
        settle_new_rooms(root, room_ids)


def _create_rows(rows: list[GridRow], user_id: int, *, publish: bool) -> dict[str, int]:
    """Make every ``create`` row, with one log line for each area it touches.

    Runs inside the caller's transaction, which already holds the paste lock.
    """
    wanted = {
        kind: [r for r in rows if r.kind == kind and r.status == STATUS_CREATE] for kind in COLUMNS
    }
    slugs = {r.parent_slug for kind in (KIND_AREA, KIND_ROOM) for r in wanted[kind]}
    areas = {area.slug: area for area in Area.objects.filter(slug__in=slugs)}
    _create_areas(wanted[KIND_AREA], areas)
    made = _create_rooms(wanted[KIND_ROOM], areas, publish=publish)
    exits = _create_exits(wanted[KIND_EXIT], made)
    rooms = Counter(areas[row.parent_slug] for row in wanted[KIND_ROOM])
    _place_on_city_maps(made)
    if publish:
        # A new street opens the owned buildings that waited for one, as publishing it in the
        # Atlas does. After the exits, so a building takes a name the table did not.
        for area in rooms:
            open_waiting_ways_in(area)
    new_areas = [areas[row.key] for row in wanted[KIND_AREA]]
    for area in dict.fromkeys([*new_areas, *rooms, *exits]):
        LogEntry.objects.log_actions(
            user_id,
            [area],
            ADDITION,
            change_message=(
                f"Added {rooms[area]} rooms and {exits[area]} pairs of exits "
                "from a grid table (#5866)"
            ),
        )
    return {kind: len(wanted[kind]) for kind in COLUMNS}


def _lock_pastes() -> None:
    """Make a second create wait for the first one, then read what it wrote.

    Exits have no unique constraint, so two presses at once would each find them missing and
    make them twice. Every grid paste locks the one row that is always there: Area's own
    content type.
    """
    kind = ContentType.objects.get_for_model(Area)
    ContentType.objects.select_for_update(no_key=True).get(pk=kind.pk)


def _render(request: HttpRequest, **context: object) -> HttpResponse:
    base = {
        "title": "Add a grid from a table",
        "columns": [" | ".join((kind, *cells)) for kind, cells in COLUMNS.items()],
        "directions": ", ".join(DIRECTIONS),
        "publish": False,
        "text": "",
        "rows": None,
        "digest": "",
        "counts": None,
    }
    base.update(context)
    return render(request, "admin/import_hub/grid.html", base)


@superuser_required
def grid_paste(request: HttpRequest) -> HttpResponse:
    """GET the form; POST ``action=check`` previews; POST ``action=create`` writes."""
    if request.method != "POST":
        return _render(request)
    publish = bool(request.POST.get("publish"))
    with transaction.atomic():
        if request.POST.get("action") == ACTION_CREATE:
            _lock_pastes()
        checked = check_post(request, parse_table, table_digest)
        if checked.action != ACTION_CREATE:
            return _render(request, publish=publish, **checked.context)
        refused = refusal(request, checked)
        if refused is not None:
            messages.add_message(request, *refused)
            return _render(request, publish=publish, **checked.context)
        created = _create_rows(checked.rows, request.user.pk, publish=publish)
    state = "open to players" if publish else "drafts"
    messages.success(
        request,
        f"Created {created[KIND_AREA]} area(s), {created[KIND_ROOM]} room(s) as {state}, "
        f"and {created[KIND_EXIT]} pair(s) of exits.",
    )
    return redirect(reverse("admin:arxii_area_changelist"))
