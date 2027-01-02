"""Staff world-builder actions (#2449) — the canvas's dispatch seam.

Forty-four REGISTRY actions (eleven original + six discovery/portal-authoring
#2451, plus the #3269 recoverability pair, the Phase B room-authoring set:
stats, places, ambient lines/emits, feature fiat, staffing, travel hub,
blueprint, starting-room bindings, exit detail, duplicate, batch dig, the
#3291 description-variant pair, ``author_clue`` (#3432),
``staff_publish_room`` (#3477 Task 2), ``staff_insert_room`` (#6002), and the
``staff_add_ambient_condition``/``staff_remove_ambient_condition`` pair
(#3477 Task 3 — wires the pre-existing ``AmbientEmoteCondition`` model to the
canvas)), all
``category="world_builder"``, ``target_type=SELF``. Every one of them except
``author_clue`` is gated by
``BuildWarrantPrerequisite`` (#3477 — staff bypass unconditionally, same as
the ``StaffOnlyPrerequisite`` it replaces; non-staff GMs additionally pass
with an ``AreaBuildGrant`` covering every declared target). Each action
DECLARES its warrant targets via the ``warrant_targets`` ClassVar — a
``(kind, kwarg_name)`` tuple the base ``get_prerequisites`` hands to the
prerequisite (#3477 fix round 2; see ``BuildWarrantPrerequisite``'s docstring
for the kind table and level semantics). Declarative targets are the fix for
three review findings at once: an undeclared caller-supplied ``area_id`` can
no longer spoof the check onto a room the grant doesn't cover (dispatch
passes raw kwargs through ``execute(**kwargs)``, which ignores extras);
two-place actions (``staff_move_room``/``staff_duplicate_room``) require the
warrant over BOTH the source room's area and the destination; and the
row-anchored verbs (exits, places, variants, emits, placed clues/triggers/
anchors) resolve through their own FK chains instead of refusing every
warranted non-staff GM as "You are not able to do that.". ``edit_area``/``create_area`` add
``warrant_level_param="level"`` — for ``edit_area`` the ceiling check is the
stricter of the area's current level and the incoming ``level`` kwarg (#3477
fix round 1); ``staff_remove_area``/``promote_area`` use the ``"area"`` kind,
whose level is the area's OWN level (a BUILDING-capped grant on a ward row
builds inside the ward but never deletes/promotes the ward itself);
``author_clue`` gates at ``MinimumGMLevelPrerequisite(SENIOR)`` instead
(staff bypass built in) — canon-creating clue authorship is a SENIOR+ GM
power, not staff-only, per the #3432 owner ruling. Each is a thin wrapper
over the Task 1+2 substrate: ``world.areas.grid_services`` (room/exit/grid
primitives + ``promote_to_authored``/``suggest_fixture_key``) and
``world.locations.services.set_room_display_data(..., bypass_ownership=True)``.

Unlike the owner-facing Room Builder (``locations.py``), there is no "anchor
room" (``actor.location``) fallback — every id kwarg (``area_id``/``room_id``/
``exit_id``/etc.) is resolved explicitly inside ``execute()``, since REST
dispatch passes raw ints and staff building happens over the whole shared map,
not from the actor's own position (#2163).

``staff_dig_room`` requires an AUTHORED area (canonical world rooms only — a
STORY/PLAYER area is out of scope for this canvas). Digging into an AUTHORED
area therefore also births the room unpublished (#3477 — see
``world.areas.grid_services.create_room``'s ``published_at=None`` default for
that origin): it is not enterable and its exits are hidden from anyone but a
story-runner (GM/Staff) until ``staff_publish_room`` stamps it — re-publishing
is idempotent, and there is no unpublish verb. ``staff_remove_room``
refuses a room that has actually shipped in an export bundle
(``exported_at`` set, #3269 — a fixture key alone is a recoverable mistake):
exported rooms come out via the report-never-delete pipeline (see
``core_management.content_export``), never the canvas. ``staff_unlink_rooms``'s
stranding guard is deliberately looser than the building Room Builder's
BFS-reachability check (which has no meaningful "anchor room" world-wide) — it
only refuses when the drop would leave an occupied room with zero exits.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.kwarg_parsing import truthy_kwarg
from actions.prerequisites import BuildWarrantPrerequisite, MinimumGMLevelPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType
from world.gm.constants import GMLevel

# Shared error messages.
_NO_SUCH_AREA = "No such area."
_NO_SUCH_ROOM_MSG = "No such room."
_NO_SUCH_EXIT_MSG = "No such exit."

# Batch-dig corridor bounds (#3269): 1 is a plain dig; >20 deserves deliberate strokes.
_BATCH_DIG_MIN = 2
_BATCH_DIG_MAX = 20

if TYPE_CHECKING:
    from actions.types import ActionContext
    from evennia_extensions.models import RoomProfile
    from world.areas.models import Area
    from world.clues.models import Clue, ClueTrigger, RoomClue
    from world.magic.models import PortalAnchor

_EXIT_TYPECLASS = "typeclasses.exits.Exit"
_SEARCH_LEVEL = "search_level"


def _resolve_area(area_id: Any) -> Area | None:
    from world.areas.models import Area  # noqa: PLC0415

    if not area_id:
        return None
    return Area.objects.filter(pk=area_id).first()


def _resolve_room_profile(room_id: Any) -> RoomProfile | None:
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    if not room_id:
        return None
    return (
        RoomProfile.objects.filter(objectdb_id=room_id).select_related("objectdb", "area").first()
    )


def _resolve_room_clue(room_clue_id: Any) -> RoomClue | None:
    from world.clues.models import RoomClue  # noqa: PLC0415

    if not room_clue_id:
        return None
    return RoomClue.objects.filter(pk=room_clue_id).select_related("room_profile", "clue").first()


def _resolve_clue_trigger(clue_trigger_id: Any) -> ClueTrigger | None:
    from world.clues.models import ClueTrigger  # noqa: PLC0415

    if not clue_trigger_id:
        return None
    return (
        ClueTrigger.objects.filter(pk=clue_trigger_id)
        .select_related("room_profile", "clue")
        .first()
    )


def _resolve_ambient_line(line_id: Any) -> Any | None:
    from world.narrative.models import AmbientEmoteLine  # noqa: PLC0415

    if not line_id:
        return None
    return AmbientEmoteLine.objects.filter(pk=line_id).first()


def _resync_ambient_for_line(line: Any) -> None:
    """Re-derive the delivery Trigger graph after an ambient line/condition write
    (#3477 fix round 2) — entry lines deliver only through pre-derived Triggers
    with frozen line groups, so without this the write is invisible to room
    entry until a re-import that ADR-0238 forbids on a populated database.
    Safe on a just-deleted line: only its parent FK ids are read.
    """
    from world.locations.constants import LocationParentType  # noqa: PLC0415
    from world.narrative.ambient_triggers import (  # noqa: PLC0415
        resync_area_ambient_triggers,
        resync_room_ambient_triggers,
    )

    if line.parent_type == LocationParentType.ROOM and line.room_profile_id:
        resync_room_ambient_triggers(line.room_profile)
    elif line.parent_type == LocationParentType.AREA and line.area_id:
        resync_area_ambient_triggers(line.area)


def _resolve_portal_anchor(anchor_id: Any) -> PortalAnchor | None:
    from world.magic.models import PortalAnchor  # noqa: PLC0415

    if not anchor_id:
        return None
    return PortalAnchor.objects.active().filter(pk=anchor_id).select_related("room_profile").first()


def _resolve_exit(exit_id: Any) -> ObjectDB | None:
    if not exit_id:
        return None
    return ObjectDB.objects.filter(pk=exit_id, db_typeclass_path=_EXIT_TYPECLASS).first()


def _exit_pair(exit_obj: ObjectDB) -> list[ObjectDB]:
    """The exit and its reverse-direction sibling (if one exists)."""
    pair = [exit_obj]
    reverse = ObjectDB.objects.filter(
        db_typeclass_path=_EXIT_TYPECLASS,
        db_location=exit_obj.db_destination,
        db_destination=exit_obj.db_location,
    ).first()
    if reverse is not None:
        pair.append(reverse)
    return pair


def _resolve_authored_area(area_id: Any) -> tuple[Area | None, str | None]:
    """Resolve ``area_id`` to an AUTHORED area, or an error message.

    Collapses "no such area" and "area isn't AUTHORED yet" into one call so
    ``StaffDigRoomAction.execute`` doesn't need two separate early returns
    for what's really one precondition (stays under the return-count lint).
    """
    from world.areas.constants import GridOrigin  # noqa: PLC0415

    area = _resolve_area(area_id)
    if area is None:
        return None, _NO_SUCH_AREA
    if area.origin != GridOrigin.AUTHORED:
        return None, "This area must be AUTHORED before rooms can be dug into it."
    return area, None


def _room_stat_override_qs(profile: Any, stat_key: str) -> Any:
    from world.locations.constants import KeyType, LocationParentType  # noqa: PLC0415
    from world.locations.models import LocationValueOverride  # noqa: PLC0415

    return LocationValueOverride.objects.filter(
        parent_type=LocationParentType.ROOM,
        room_profile=profile,
        key_type=KeyType.STAT,
        stat_key=stat_key,
    )


def _upsert_room_stat_override(profile: Any, stat_key: str, value: int) -> None:
    from world.locations.constants import KeyType, LocationParentType  # noqa: PLC0415
    from world.locations.models import LocationValueOverride  # noqa: PLC0415

    row = _room_stat_override_qs(profile, stat_key).first()
    if row is None:
        LocationValueOverride.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=profile,
            key_type=KeyType.STAT,
            stat_key=stat_key,
            value=value,
        )
    elif row.value != value:
        row.value = value
        row.save(update_fields=["value"])


def _mint_emit_key(profile: Any) -> str:
    """Mint a stable ambient-emit key from the room's fixture key (#3269).

    "arx-city/golden-hart-taproom" -> "golden-hart-taproom-emit-001"; keyless
    rooms fall back to the objectdb pk. Counter skips existing keys.
    """
    from world.narrative.models import AmbientEmit  # noqa: PLC0415

    base = (
        profile.fixture_key.rsplit("/", 1)[-1]
        if profile.fixture_key
        else f"room{profile.objectdb_id}"
    )
    counter = 1
    while AmbientEmit.objects.filter(key=f"{base}-emit-{counter:03d}").exists():
        counter += 1
    return f"{base}-emit-{counter:03d}"


def _apply_area_identity(area: Any, kwargs: dict[str, Any], new_slug: Any) -> str | None:
    """Apply name/slug/level/parent kwargs to ``area``, pre-save."""
    if kwargs.get("name") is not None:
        area.name = kwargs["name"]
    if new_slug is not None:
        area.slug = new_slug
    if kwargs.get("level") is not None:
        try:
            area.level = int(kwargs["level"])
        except (TypeError, ValueError):
            return "Pick a valid level."
    parent_id = kwargs.get("parent_id")
    if parent_id is not None:
        parent = _resolve_area(parent_id)
        if parent is None:
            return "No such parent area."
        area.parent = parent
    return None


def _resolve_named_row(model: Any, value: str) -> tuple[Any | None, str | None]:
    """Resolve a name-keyed row; "" clears (None), unknown names refuse."""
    if value == "":
        return None, None
    row = model.objects.filter(name__iexact=value).first()
    if row is None:
        options = ", ".join(model.objects.values_list("name", flat=True)[:30])
        return None, f"No {model.__name__} named '{value}'. Options: {options}."
    return row, None


def _apply_area_named_fks(area: Any, kwargs: dict[str, Any]) -> str | None:
    """Apply realm/climate/dominant_society by name (#3269 Phase C); the error, or None."""
    if kwargs.get("realm") is not None:
        from world.realms.models import Realm  # noqa: PLC0415

        row, error = _resolve_named_row(Realm, kwargs["realm"])
        if error:
            return error
        area.realm = row
    if kwargs.get("climate") is not None:
        from world.weather.models import Climate  # noqa: PLC0415

        row, error = _resolve_named_row(Climate, kwargs["climate"])
        if error:
            return error
        area.climate = row
    if kwargs.get("dominant_society") is not None:
        from world.societies.models import Society  # noqa: PLC0415

        row, error = _resolve_named_row(Society, kwargs["dominant_society"])
        if error:
            return error
        area.dominant_society = row
    return None


def _apply_area_plain_fields(area: Any, kwargs: dict[str, Any]) -> str | None:
    """Apply description/color/permits/season/map/ward-grid coords (#3269)."""
    if kwargs.get("description") is not None:
        area.description = kwargs["description"]
    if kwargs.get("color") is not None:
        area.color = kwargs["color"]
    if kwargs.get("permit_eligibility") is not None:
        from world.buildings.constants import PermitEligibility  # noqa: PLC0415

        value = (kwargs["permit_eligibility"] or "").strip().lower()
        if value not in PermitEligibility.values:
            options = ", ".join(PermitEligibility.values)
            return f"No '{value}' permit eligibility. Options: {options}."
        area.permit_eligibility = value
    if kwargs.get("season") is not None:
        from world.game_clock.constants import Season  # noqa: PLC0415

        season = str(kwargs["season"]).strip().lower()
        if season and season not in Season.values:
            return f"No season named '{season}'. Options: {', '.join(Season.labels)}."
        area.season = season
    if kwargs.get("phase") is not None:
        from world.game_clock.constants import TimePhase  # noqa: PLC0415

        phase = str(kwargs["phase"]).strip().lower()
        if phase and phase not in TimePhase.values:
            return f"No time of day named '{phase}'. Options: {', '.join(TimePhase.labels)}."
        area.phase = phase
    return _apply_area_map(area, kwargs) or _apply_area_grid(area, kwargs)


def _apply_area_map(area: Any, kwargs: dict[str, Any]) -> str | None:
    """Apply the area's color on its city's map, and which city's map that is (#6002, #6062)."""
    if kwargs.get("map_color") is not None:
        from world.forms.colors import is_hex  # noqa: PLC0415

        map_color = str(kwargs["map_color"]).strip().lower()
        if map_color and not is_hex(map_color):
            return "Enter a color as #rrggbb."
        area.map_color = map_color
    if kwargs.get("drawn_with_id") is not None:
        area.drawn_with = _resolve_area(kwargs["drawn_with_id"])
        if kwargs["drawn_with_id"] and area.drawn_with is None:
            return _NO_SUCH_AREA
    return None


def _apply_area_grid(area: Any, kwargs: dict[str, Any]) -> str | None:
    """Apply parent-local ``grid_x``/``grid_y`` kwargs to ``area``, pre-save.

    Absent keys leave the coordinate untouched; an explicit ``None`` unplaces
    it. Shared by ``create_area`` and ``edit_area``.
    """
    for coord in ("grid_x", "grid_y"):
        if coord not in kwargs:
            continue
        raw = kwargs[coord]
        if raw is None:
            setattr(area, coord, None)
            continue
        try:
            setattr(area, coord, int(raw))
        except (TypeError, ValueError):
            return "Grid coordinates must be numbers."
    return None


def _apply_room_profile_flags(
    profile: Any, kwargs: dict[str, Any], enclosure_choices: Any
) -> str | None:
    """Apply staff_edit_room's profile-flag kwargs, saving touched fields; error or None."""
    update_fields = []
    if kwargs.get("is_social_hub") is not None:
        profile.is_social_hub = bool(kwargs["is_social_hub"])
        update_fields.append("is_social_hub")
    if kwargs.get("is_outdoor") is not None:
        profile.is_outdoor = bool(kwargs["is_outdoor"])
        update_fields.append("is_outdoor")
    enclosure = kwargs.get("enclosure")
    if enclosure:
        valid = {choice for choice, _ in enclosure_choices.choices}
        if enclosure not in valid:
            options = ", ".join(sorted(valid))
            return f"Pick an enclosure: {options}."
        profile.enclosure = enclosure
        update_fields.append("enclosure")
    if update_fields:
        profile.save(update_fields=update_fields)
    return None


def _resolve_art_media(art_id: Any) -> tuple[Any | None, str | None]:
    """Resolve an ``art_id`` kwarg to ``(Media | None, error)`` (#3535).

    Truthy id -> the Media row (or an error when it doesn't exist); falsy
    (0/""/null) -> None, meaning "take the art down". Callers only invoke
    this when the kwarg is present -- absent means untouched.
    """
    from evennia_extensions.models import Media  # noqa: PLC0415

    if not art_id:
        return None, None
    media = Media.objects.filter(pk=art_id).first()
    if media is None:
        return None, "No such art."
    return media, None


def _apply_area_metadata(area: Any, kwargs: dict[str, Any]) -> str | None:
    """Apply every Phase C metadata kwarg to ``area``, pre-save (#3269); the error, or None."""
    error = _apply_area_named_fks(area, kwargs)
    if error is not None:
        return error
    plain_error = _apply_area_plain_fields(area, kwargs)
    if plain_error is not None:
        return plain_error
    if kwargs.get("art_id") is not None:
        media, art_error = _resolve_art_media(kwargs["art_id"])
        if art_error is not None:
            return art_error
        area.art = media
    return None


def _room_description(profile: Any) -> str:
    """The room's permanent description, or "" when none is written."""
    from evennia_extensions.models import ObjectDisplayData  # noqa: PLC0415

    row = ObjectDisplayData.objects.filter(object_id=profile.objectdb_id).first()
    return row.permanent_description if row is not None else ""


#: The ``direction`` that digs a room inside its anchor's square, not beside it (#6095).
_INSIDE = "in"


def _relational_dig_target(
    kwargs: dict[str, Any], area: Any
) -> tuple[Any | None, Any | None, str | None]:
    """Resolve the ``from_room_id``/``direction`` relational-dig kwargs (#3269).

    Returns ``(anchor_profile, direction_spec, error)``; a dig inside the anchor's
    square has no spec. Both anchor and
    direction must come together; the anchor must sit placed on the map the
    target area is on, since the new cell derives from its square. On a city's
    map that may be a room of the next neighborhood (#6002).
    """
    from world.areas.constants import DIRECTIONS  # noqa: PLC0415
    from world.areas.grid_services import map_root  # noqa: PLC0415

    from_room_id = kwargs.get("from_room_id")
    direction = (kwargs.get("direction") or "").strip().lower()
    if from_room_id is None and not direction:
        return None, None, None
    if from_room_id is None or not direction:
        return None, None, "Relational digs need both from_room_id and direction."
    spec = DIRECTIONS.get(direction)
    if spec is None and direction != _INSIDE:
        options = ", ".join((*DIRECTIONS, _INSIDE))
        return None, None, f"No '{direction}' direction. Directions: {options}."
    anchor = _resolve_room_profile(from_room_id)
    if anchor is None:
        return None, None, _NO_SUCH_ROOM_MSG
    if anchor.area is None or map_root(anchor.area) != map_root(area):
        return None, None, "The anchor room is on a different map."
    if anchor.grid_x is None or anchor.grid_y is None:
        return None, None, "Place the anchor room on the grid first."
    return anchor, spec, None


def _resolve_dig_exemplar_and_size(
    kwargs: dict[str, Any],
) -> tuple[Any | None, Any | None, str | None]:
    """Resolve the ``like_room_id`` exemplar and the room size (#3269).

    Returns ``(size, like_profile, error)``: an explicit ``size`` name wins;
    otherwise the exemplar's size carries over.
    """
    from evennia_extensions.models import RoomSizeTier  # noqa: PLC0415

    like_profile = None
    if kwargs.get("like_room_id") is not None:
        like_profile = _resolve_room_profile(kwargs.get("like_room_id"))
        if like_profile is None:
            return None, None, "No such model room."
    size = None
    size_name = (kwargs.get("size") or "").strip()
    if size_name:
        size = RoomSizeTier.objects.filter(name__iexact=size_name).first()
        if size is None:
            options = ", ".join(RoomSizeTier.objects.values_list("name", flat=True))
            return None, like_profile, f"No '{size_name}' size. Sizes: {options}."
    elif like_profile is not None:
        size = like_profile.size
    return size, like_profile, None


def _resolve_dig_description(kwargs: dict[str, Any], like_profile: Any | None) -> str:
    """Explicit text, else the exemplar's prose, else the PLACEHOLDER stub (#3269)."""
    from world.areas.constants import UNFINISHED_ROOM_DESC  # noqa: PLC0415

    description = kwargs.get("description") or ""
    if not description and like_profile is not None:
        description = _room_description(like_profile)
    return description or UNFINISHED_ROOM_DESC


def _resolve_dig_placement(
    kwargs: dict[str, Any], area: Any
) -> tuple[int | None, int | None, int, Any | None, Any | None, str | None]:
    """Resolve the dig cell: relational (anchor + direction) or absolute (#3269).

    Returns ``(grid_x, grid_y, floor, anchor, direction_spec, error)``.
    """
    anchor, direction_spec, rel_error = _relational_dig_target(kwargs, area)
    if rel_error is not None:
        return None, None, 0, None, None, rel_error
    parsed_grid = _parse_dig_room_grid(kwargs)
    if parsed_grid is None:
        return None, None, 0, None, None, "Grid position and floor must be numbers."
    grid_x, grid_y, floor = parsed_grid
    if anchor is not None and direction_spec is None:
        return None, None, anchor.floor, anchor, None, None
    if anchor is not None and direction_spec is not None:
        grid_x = anchor.grid_x + direction_spec.dx
        grid_y = anchor.grid_y + direction_spec.dy
        floor = anchor.floor + direction_spec.dfloor
    return grid_x, grid_y, floor, anchor, direction_spec, None


def _parse_dig_room_grid(kwargs: dict[str, Any]) -> tuple[int | None, int | None, int] | None:
    """Parse ``grid_x``/``grid_y``/``floor`` ints out of ``kwargs``.

    Returns ``None`` on any malformed value instead of letting ``int()`` raise
    past ``execute()`` into an unhandled exception (#2449 review finding).
    """
    grid_x_raw = kwargs.get("grid_x")
    grid_y_raw = kwargs.get("grid_y")
    try:
        grid_x = int(grid_x_raw) if grid_x_raw is not None else None
        grid_y = int(grid_y_raw) if grid_y_raw is not None else None
        floor = int(kwargs.get("floor") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    return grid_x, grid_y, floor


def _stranded_occupied_room(rooms: set[ObjectDB], dropped_exit_ids: set[int]) -> ObjectDB | None:
    """The first room in ``rooms`` that would be left exit-less AND occupied."""
    from world.areas.grid_services import has_character_occupants  # noqa: PLC0415

    for room in rooms:
        if room is None:
            # A dangling one-way exit can have a null db_location/db_destination
            # (nullable FKs) — nothing to strand there.
            continue
        remaining = (
            ObjectDB.objects.filter(db_typeclass_path=_EXIT_TYPECLASS, db_location=room)
            .exclude(pk__in=dropped_exit_ids)
            .exists()
        )
        if not remaining and has_character_occupants(room):
            return room
    return None


@dataclass
class _WorldBuilderAction(Action):
    """Shared shape for the staff world-builder canvas verbs (#2449).

    ``warrant_targets`` declares which kwargs the warrant check resolves and
    how (#3477 fix round 2) — see ``BuildWarrantPrerequisite``. The default
    covers the most common shape (a single ``room_id``); every action whose
    kwargs differ MUST override it, or non-staff grant holders are refused
    ("You are not able to do that.") on kwargs the check can't resolve.
    """

    category: str = "world_builder"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("room", "room_id"),)
    warrant_level_param: ClassVar[str | None] = None
    warrant_adds_rooms: ClassVar[bool] = False
    warrant_rooms_count_param: ClassVar[str | None] = None

    def get_prerequisites(self) -> list[Prerequisite]:
        return [
            BuildWarrantPrerequisite(
                targets=self.warrant_targets,
                level_param=self.warrant_level_param,
                adds_rooms=self.warrant_adds_rooms,
                rooms_count_param=self.warrant_rooms_count_param,
            )
        ]


@dataclass
class CreateAreaAction(_WorldBuilderAction):
    """Create a new AUTHORED area.

    Kwargs: ``name``, ``slug``, ``level`` (int), optional ``parent_id`` and
    ``grid_x``/``grid_y`` (parent-local placement, so a square planned on the
    parent's map lands where it was planned instead of unplaced). The result's
    ``data`` carries ``area_id`` so a caller can chain a follow-up (move a room
    inside, dig its first room) without waiting for a refetch to reveal the id.
    """

    key: str = "create_area"
    name: str = "Create Area"
    icon: str = "map"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("parent", "parent_id"),)
    warrant_level_param: ClassVar[str | None] = "level"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.areas.constants import GridOrigin  # noqa: PLC0415
        from world.areas.models import Area  # noqa: PLC0415

        area_name = (kwargs.get("name") or "").strip()
        slug = (kwargs.get("slug") or "").strip()
        if not area_name or not slug:
            return ActionResult(success=False, message="An area needs both a name and a slug.")
        try:
            level = int(kwargs["level"])
        except (KeyError, TypeError, ValueError):
            return ActionResult(success=False, message="Pick a level.")
        parent_id = kwargs.get("parent_id")
        parent = _resolve_area(parent_id)
        if parent_id and parent is None:
            return ActionResult(success=False, message="No such parent area.")
        area = Area(
            name=area_name,
            slug=slug,
            level=level,
            parent=parent,
            origin=GridOrigin.AUTHORED,
        )
        grid_error = _apply_area_grid(area, kwargs)
        if grid_error is not None:
            return ActionResult(success=False, message=grid_error)
        try:
            area.save()
        except ValidationError as exc:
            return ActionResult(success=False, message="; ".join(exc.messages))
        return ActionResult(
            success=True,
            message=f"{area.name} created (area #{area.pk}).",
            data={"area_id": area.pk},
        )


@dataclass
class EditAreaAction(_WorldBuilderAction):
    """Edit an area. Kwargs: ``area_id``, optional ``name``/``slug``/``level``/
    ``map_color`` (``#rrggbb`` on the city's map, ``""`` clears, #6002)/
    ``drawn_with_id`` (a city whose map shows this place, 0 clears, #6062)/
    ``parent_id``, plus the Phase C metadata (#3269): ``realm``/``climate``/
    ``dominant_society`` (names; empty string clears), ``season`` (held all
    year, ``""`` gives it back to the calendar, #6056), ``phase`` (held at one
    time of day, ``""`` gives it back to the clock, #6267), ``description``,
    ``color``, ``permit_eligibility``, ``grid_x``/``grid_y`` (parent-local
    ward placement), and ``art_id`` (#3535 — a ``Media`` pk hung as the
    area's ``art``; falsy takes it down, absent leaves it untouched; rooms
    beneath inherit via the most-specific-wins cascade).

    A slug change is refused once a room beneath carries a fixture key —
    keys are permanent from that moment (shares ``ensure_slug_change_allowed``
    with ``promote_to_authored``'s guard). A climate at any level is fine: each
    climate-bearing area rolls its own weather, so per-ward climates mean
    per-ward weather (the old "below REGION" warning went with the rung, #4085).

    Gated by ``BuildWarrantPrerequisite(level_param="level")`` rather than the
    base class's bare default (#3477 fix round 1): this is the one
    world_builder action that can reclassify an area's ``level`` in place, so
    a GM's ``AreaBuildGrant.max_level`` ceiling must be checked against the
    stricter of the area's current level and the incoming ``level`` kwarg —
    otherwise a BUILDING-capped grant could edit a WARD it directly holds (the
    bare default only ever checks BUILDING) or reclassify past its own
    ceiling in the same call.
    """

    key: str = "edit_area"
    name: str = "Edit Area"
    icon: str = "map"
    # Drawing a place on a city's map can move that city's rooms over, as digging there does.
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (
        ("area", "area_id"),
        ("room_container", "drawn_with_id"),
    )
    warrant_level_param: ClassVar[str | None] = "level"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from core.identity_map import CacheGuard  # noqa: PLC0415
        from world.areas.city_map import settle_edited_area  # noqa: PLC0415
        from world.areas.grid_services import (  # noqa: PLC0415
            ensure_slug_change_allowed,
            map_root,
        )
        from world.buildings.handover_services import open_waiting_ways_in  # noqa: PLC0415

        area = _resolve_area(kwargs.get("area_id"))
        if area is None:
            return ActionResult(success=False, message=_NO_SUCH_AREA)
        old_map, old_level = map_root(area), area.level
        new_slug = kwargs.get("slug")
        refusal = ensure_slug_change_allowed(area, new_slug)
        if refusal is not None:
            return ActionResult(success=False, message=refusal)
        # The area is shared by the whole server: a refused edit must leave nothing on it.
        guard = CacheGuard()
        guard.keep(area)
        refusal = _apply_area_identity(area, kwargs, new_slug)
        if refusal is None:
            refusal = _apply_area_metadata(area, kwargs)
        if refusal is None:
            try:
                area.save()
            except ValidationError as exc:
                refusal = "; ".join(exc.messages)
        if refusal is not None:
            guard.restore()
            return ActionResult(success=False, message=refusal)
        settle_edited_area(area, old_map=old_map, old_level=old_level)
        if kwargs.get("parent_id") is not None:
            open_waiting_ways_in(area)
        return ActionResult(success=True, message=f"{area.name} updated.")


def _link_dug_room(profile: RoomProfile, anchor: RoomProfile, direction: str) -> None:
    """Join a room dug beside ``anchor`` to it, both ways.

    On a city's map the new room is as open to the sky as its neighbor (#6002). The way into
    a room inside the anchor's square has the room's name.
    """
    from world.areas.city_map import copy_open_air  # noqa: PLC0415
    from world.areas.constants import DIRECTIONS  # noqa: PLC0415
    from world.areas.grid_services import create_exit_pair, has_city_map  # noqa: PLC0415

    if has_city_map(profile.area):
        copy_open_air(profile, anchor)
    if direction == _INSIDE:
        create_exit_pair(
            name=profile.objectdb.db_key,
            aliases=(),
            reverse_name="out",
            reverse_aliases=(),
            room_a=anchor.objectdb,
            room_b=profile.objectdb,
        )
        return
    spec = DIRECTIONS[direction]
    create_exit_pair(
        name=direction,
        aliases=spec.aliases,
        reverse_name=spec.opposite,
        reverse_aliases=DIRECTIONS[spec.opposite].aliases,
        room_a=anchor.objectdb,
        room_b=profile.objectdb,
    )


@dataclass
class StaffDigRoomAction(_WorldBuilderAction):
    """Dig a room into an AUTHORED area.

    Kwargs: ``area_id``, ``name``, optional ``description``/``size``/``grid_x``/
    ``grid_y``/``floor``/``fixture_key`` (defaults to ``suggest_fixture_key``),
    plus (#3269): ``from_room_id`` + ``direction`` for a relational dig — the
    cell derives from the anchor room and the aliased exit pair is created in
    that direction (the primary flow; absolute coordinates are the advanced
    path) — and ``like_room_id``, an exemplar whose size and description seed
    the new room (cross-area allowed). A blank description defaults to the
    PLACEHOLDER stub so the needs-prose list can find it later.

    On a city's map (#6002) a relational dig may start from a room in another
    neighborhood, the new room is as open to the sky as that room, and the rest
    of the map moves over when the square beside it is not open ground. The direction
    ``in`` makes a room inside that room's square (#6095): it takes no square, and the
    exits are its own name and "out".
    """

    key: str = "staff_dig_room"
    name: str = "Dig World Room"
    icon: str = "hammer"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("room_container", "area_id"),)
    warrant_adds_rooms: ClassVar[bool] = True

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.city_map import make_space_beside  # noqa: PLC0415
        from world.areas.constants import GridOrigin  # noqa: PLC0415
        from world.areas.grid_services import (  # noqa: PLC0415
            GridServiceError,
            cell_occupied,
            create_room,
            suggest_fixture_key,
        )

        area, area_error = _resolve_authored_area(kwargs.get("area_id"))
        if area_error is not None:
            return ActionResult(success=False, message=area_error)
        room_name = (kwargs.get("name") or "").strip()
        if not room_name:
            return ActionResult(success=False, message="Name the room.")
        size, like_profile, exemplar_error = _resolve_dig_exemplar_and_size(kwargs)
        if exemplar_error is not None:
            return ActionResult(success=False, message=exemplar_error)
        fixture_key = kwargs.get("fixture_key")
        if not fixture_key:
            try:
                fixture_key = suggest_fixture_key(area, room_name)
            except GridServiceError as exc:
                return ActionResult(success=False, message=exc.user_message)
        grid_x, grid_y, floor, anchor, spec, placement_error = _resolve_dig_placement(kwargs, area)
        if placement_error is not None:
            return ActionResult(success=False, message=placement_error)
        description = _resolve_dig_description(kwargs, like_profile)
        direction_name = (kwargs.get("direction") or "").strip().lower()
        if anchor is not None and spec is not None:
            make_space_beside(anchor, direction_name)
        unplaced_note = ""
        if grid_x is not None and grid_y is not None and cell_occupied(area, grid_x, grid_y, floor):
            # Cosmetic coordinates never block creation (mirrors dig_room's
            # precedent) — place_room_on_grid is the verb that still raises.
            grid_x = None
            grid_y = None
            unplaced_note = " That cell was occupied. Room created unplaced; drag it into position."
        profile = create_room(
            area=area,
            name=room_name,
            description=description,
            size=size,
            grid_x=grid_x,
            grid_y=grid_y,
            floor=floor,
            origin=GridOrigin.AUTHORED,
            fixture_key=fixture_key,
        )
        link_note = ""
        if anchor is not None:
            _link_dug_room(profile, anchor, direction_name)
            link_note = f" Linked {direction_name} from {anchor.objectdb.db_key}."
        return ActionResult(
            success=True,
            message=f"{profile.objectdb.db_key} dug (#{profile.pk}).{link_note}{unplaced_note}",
            data={"room_id": profile.pk},
        )


@dataclass
class StaffInsertRoomAction(_WorldBuilderAction):
    """Make a room on the street between two joined rooms of a city's map (#6002).

    Kwargs: ``room_a_id``, ``room_b_id``, ``name``, optional ``area_id`` (the
    neighborhood the new room belongs to; the first room's by default) and
    ``publish``, which opens it to players at once. Without it the street is
    closed to players until staff publish the room, as with any new room.
    The warrant covers both rooms and the new room's area. Rooms elsewhere on
    the map may move over by one, which changes the drawing and nothing else.
    """

    key: str = "staff_insert_room"
    name: str = "Insert World Room"
    icon: str = "hammer"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (
        ("room", "room_a_id"),
        ("room", "room_b_id"),
        ("room_container", "area_id"),
    )
    warrant_adds_rooms: ClassVar[bool] = True

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.city_map import insert_room  # noqa: PLC0415
        from world.areas.grid_services import GridServiceError  # noqa: PLC0415
        from world.buildings.handover_services import open_waiting_ways_in  # noqa: PLC0415

        start = _resolve_room_profile(kwargs.get("room_a_id"))
        end = _resolve_room_profile(kwargs.get("room_b_id"))
        if start is None or end is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        room_name = (kwargs.get("name") or "").strip()
        if not room_name:
            return ActionResult(success=False, message="Name the room.")
        area, area_error = _resolve_authored_area(kwargs.get("area_id") or start.area_id)
        if area_error is not None:
            return ActionResult(success=False, message=area_error)
        publish = truthy_kwarg(kwargs.get("publish"))
        try:
            made = insert_room(start=start, end=end, area=area, name=room_name, publish=publish)
        except GridServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if publish:
            open_waiting_ways_in(area)
        moved = f" {made.moved} rooms moved over to make space." if made.moved else ""
        return ActionResult(
            success=True,
            message=(
                f"Created {room_name}. It joins {start.objectdb.db_key} and "
                f"{end.objectdb.db_key}.{moved}"
            ),
            data={"room_id": made.profile.pk},
        )


@dataclass
class StaffEditRoomAction(_WorldBuilderAction):
    """Edit a world room's display data + profile flags.

    Kwargs: ``room_id``, optional ``name``/``description``/``is_public``/
    ``is_social_hub``/``is_outdoor``/``enclosure``, and ``art_id`` (#3535 —
    a ``Media`` pk hung as the room's ``ObjectDisplayData.thumbnail``; falsy
    takes the art down, absent leaves it untouched).
    """

    key: str = "staff_edit_room"
    name: str = "Edit World Room"
    icon: str = "pencil"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.constants import RoomEnclosure  # noqa: PLC0415
        from world.buildings.handover_services import open_waiting_ways_in  # noqa: PLC0415
        from world.locations.services import RoomEditError, set_room_display_data  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        display_name = kwargs.get("name")
        description = kwargs.get("description")
        is_public = kwargs.get("is_public")
        if display_name is not None or description is not None or is_public is not None:
            try:
                set_room_display_data(
                    room=profile.objectdb,
                    persona=None,
                    name=display_name,
                    description=description,
                    is_public=is_public,
                    bypass_ownership=True,
                )
            except RoomEditError as exc:
                return ActionResult(success=False, message=exc.user_message)
        flags_error = _apply_room_profile_flags(profile, kwargs, RoomEnclosure)
        if flags_error is not None:
            return ActionResult(success=False, message=flags_error)
        if kwargs.get("is_outdoor") or is_public:
            open_waiting_ways_in(profile.area)
        if kwargs.get("art_id") is not None:
            from evennia_extensions.models import ObjectDisplayData  # noqa: PLC0415

            media, art_error = _resolve_art_media(kwargs["art_id"])
            if art_error is not None:
                return ActionResult(success=False, message=art_error)
            ObjectDisplayData.objects.update_or_create(
                object=profile.objectdb, defaults={"thumbnail": media}
            )
        return ActionResult(success=True, message=f"{profile.objectdb.db_key} updated.")


@dataclass
class StaffPublishRoomAction(_WorldBuilderAction):
    """Publish a world room, making it live: enterable, its exits visible.

    Kwarg: ``room_id``. Idempotent — re-publishing a room refreshes the
    stamp rather than refusing (#3477: "publish" means "this room is live
    as of now," not a one-shot flag); there is no separate "done" state and
    no unpublish verb — pulling a room back out of the live world is
    ``staff_remove_room``'s job, not a state toggle here. Only
    ``origin=AUTHORED`` rooms (dug via ``staff_dig_room``) are ever born
    unpublished (see ``world.areas.grid_services.create_room``), but this
    action doesn't gate on origin — stamping a PLAYER room (already
    published at creation) is a harmless no-op refresh. Buildings of the ward
    that had no street to open on get their exits here (#5766).
    """

    key: str = "staff_publish_room"
    name: str = "Publish World Room"
    icon: str = "check-circle"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.utils import timezone  # noqa: PLC0415

        from world.buildings.handover_services import open_waiting_ways_in  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        profile.published_at = timezone.now()
        profile.save(update_fields=["published_at"])
        open_waiting_ways_in(profile.area)
        return ActionResult(success=True, message=f"{profile.objectdb.db_key} published.")


@dataclass
class StaffLinkRoomsAction(_WorldBuilderAction):
    """Link two world rooms with a named exit pair — cross-area allowed.

    Kwargs: ``room_a_id``, ``room_b_id``, ``name_ab``, ``name_ba``, and ``one_way``
    (#3860): with it, only the exit from A to B is made and ``name_ba`` is not
    needed. Two-way stays the default; one-way is the staff's deliberate choice.
    """

    key: str = "staff_link_rooms"
    name: str = "Link World Rooms"
    icon: str = "link"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (
        ("room", "room_a_id"),
        ("room", "room_b_id"),
    )

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.grid_services import create_exit, create_exit_pair  # noqa: PLC0415

        room_a = _resolve_room_profile(kwargs.get("room_a_id"))
        room_b = _resolve_room_profile(kwargs.get("room_b_id"))
        if room_a is None or room_b is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        name_ab = (kwargs.get("name_ab") or "").strip()
        name_ba = (kwargs.get("name_ba") or "").strip()
        one_way = bool(kwargs.get("one_way", False))
        if one_way:
            if not name_ab:
                return ActionResult(success=False, message="The exit needs a name.")
            create_exit(
                name=name_ab, aliases=(), source=room_a.objectdb, destination=room_b.objectdb
            )
            return ActionResult(
                success=True,
                message=(f"Linked {room_a.objectdb.db_key} -> {room_b.objectdb.db_key} (one way)."),
            )
        if not name_ab or not name_ba:
            return ActionResult(
                success=False, message="Both exit names are needed (one for each direction)."
            )
        create_exit_pair(
            name=name_ab,
            aliases=(),
            reverse_name=name_ba,
            reverse_aliases=(),
            room_a=room_a.objectdb,
            room_b=room_b.objectdb,
        )
        return ActionResult(
            success=True,
            message=f"Linked {room_a.objectdb.db_key} <-> {room_b.objectdb.db_key}.",
        )


@dataclass
class StaffUnlinkRoomsAction(_WorldBuilderAction):
    """Remove an exit and its reverse sibling. Kwarg: ``exit_id``.

    Refuses only when the removal would leave an occupied room with zero
    remaining exits (a world-wide BFS-reachability guard, like the building
    Room Builder's, has no meaningful anchor room here).
    """

    key: str = "staff_unlink_rooms"
    name: str = "Unlink World Rooms"
    icon: str = "unlink"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("exit", "exit_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = _resolve_exit(kwargs.get("exit_id"))
        if exit_obj is None:
            return ActionResult(success=False, message=_NO_SUCH_EXIT_MSG)
        pair = _exit_pair(exit_obj)
        rooms = {exit_obj.db_location, exit_obj.db_destination}
        stranded = _stranded_occupied_room(rooms, {e.pk for e in pair})
        if stranded is not None:
            return ActionResult(
                success=False,
                message=f"Removing that exit would strand {stranded.db_key}, which has "
                "characters in it.",
            )
        for e in pair:
            e.delete()
        return ActionResult(success=True, message="Exit removed.")


@dataclass
class StaffRenameExitAction(_WorldBuilderAction):
    """Rename one direction of an exit. Kwargs: ``exit_id``, ``name``."""

    key: str = "staff_rename_exit"
    name: str = "Rename World Exit"
    icon: str = "pencil"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("exit", "exit_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = _resolve_exit(kwargs.get("exit_id"))
        if exit_obj is None:
            return ActionResult(success=False, message=_NO_SUCH_EXIT_MSG)
        new_name = (kwargs.get("name") or "").strip()
        if not new_name:
            return ActionResult(success=False, message="The exit needs a name.")
        exit_obj.db_key = new_name
        exit_obj.save(update_fields=["db_key"])
        return ActionResult(success=True, message=f"Exit renamed to {new_name}.")


@dataclass
class StaffPlaceRoomAction(_WorldBuilderAction):
    """Place a world room on its area's map grid (cosmetic; canvas drag).

    Kwargs: ``room_id``, ``grid_x``, ``grid_y``, optional ``floor``.
    """

    key: str = "staff_place_room"
    name: str = "Place World Room"
    icon: str = "move"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.grid_services import GridServiceError, place_room_on_grid  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        try:
            grid_x, grid_y = int(kwargs["grid_x"]), int(kwargs["grid_y"])
        except (KeyError, TypeError, ValueError):
            return ActionResult(success=False, message="Pick a spot on the map.")
        floor = kwargs.get("floor")
        try:
            place_room_on_grid(
                profile=profile,
                grid_x=grid_x,
                grid_y=grid_y,
                floor=int(floor) if floor is not None else profile.floor,
            )
        except GridServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Room placed.")


@dataclass
class StaffRemoveRoomAction(_WorldBuilderAction):
    """Remove a world room. Kwarg: ``room_id``.

    Refuses when the room has any contents (characters or items — empty it
    first, so an item is never silently orphaned with ``db_location=NULL``),
    when it has an installed ``RoomFeatureInstance``, or when it has actually
    shipped in an export bundle (``exported_at`` set — those come out via the
    report-never-delete pipeline, not the canvas). A keyed-but-never-exported
    room is a recoverable mistake and deletes fine (#3269 — the old
    fixture_key gate made every builder-dug room instantly undeletable).
    Else deletes exits pointing in/out, then the room itself, atomically.
    """

    key: str = "staff_remove_room"
    name: str = "Remove World Room"
    icon: str = "trash"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db import transaction  # noqa: PLC0415

        from world.areas.grid_services import has_non_exit_contents  # noqa: PLC0415
        from world.buildings.handover_services import open_waiting_ways_in  # noqa: PLC0415
        from world.magic.models import PortalAnchorKind  # noqa: PLC0415
        from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        room = profile.objectdb
        area = profile.area
        if has_non_exit_contents(room):
            return ActionResult(success=False, message="This room isn't empty; empty it first.")
        if RoomFeatureInstance.objects.filter(room_profile=profile).active().exists():
            return ActionResult(
                success=False, message="This room has an installed feature; remove that first."
            )
        if profile.exported_at is not None:
            return ActionResult(
                success=False,
                message="Exported rooms are removed via the report-never-delete pipeline, "
                "not the canvas.",
            )
        if PortalAnchorKind.objects.filter(hub_room=profile).exists():
            return ActionResult(
                success=False, message="This room is the hub of a portal anchor kind."
            )
        with transaction.atomic():
            ObjectDB.objects.filter(db_typeclass_path=_EXIT_TYPECLASS, db_location=room).delete()
            ObjectDB.objects.filter(db_typeclass_path=_EXIT_TYPECLASS, db_destination=room).delete()
            room.delete()
            # The houses that opened on it get another street of the ward (#5766).
            open_waiting_ways_in(area)
        return ActionResult(success=True, message="Room removed.")


@dataclass
class StaffRemoveAreaAction(_WorldBuilderAction):
    """Remove an empty area. Kwarg: ``area_id``.

    Refuses while the area still contains rooms or child areas — deletion is
    for undoing a mistaken creation, never for pruning live geography (#3269).
    Anything else still referencing the area (a domain, a starting area, …)
    surfaces as a refusal rather than a cascade.
    """

    key: str = "staff_remove_area"
    name: str = "Remove Area"
    icon: str = "trash"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("area", "area_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db.models.deletion import ProtectedError  # noqa: PLC0415

        from world.areas.models import Area  # noqa: PLC0415

        area = _resolve_area(kwargs.get("area_id"))
        if area is None:
            return ActionResult(success=False, message=_NO_SUCH_AREA)
        if area.rooms.exists():
            return ActionResult(
                success=False,
                message="This area still contains rooms; remove or move them first.",
            )
        if Area.objects.filter(parent=area).exists():
            return ActionResult(
                success=False, message="This area has child areas; remove them first."
            )
        try:
            area.delete()
        except ProtectedError:
            return ActionResult(
                success=False,
                message="Something still references this area (a domain, starting area, "
                "or similar); detach that first.",
            )
        return ActionResult(success=True, message="Area removed.")


@dataclass
class StaffMoveRoomAction(_WorldBuilderAction):
    """Re-parent a room to another AUTHORED area. Kwargs: ``room_id``, ``area_id``.

    A room that changes neighborhood on one city's map keeps its square
    (#6002). On any other move the coordinates reset to unplaced: the two maps
    are numbered apart, so the old square means nothing. A fixture key, if already set,
    keeps its old area prefix (permanent by ADR-0140); the result message says
    so, and round-tripping is unaffected since import keys on fixture_key
    globally (#3269).
    """

    key: str = "staff_move_room"
    name: str = "Move World Room"
    icon: str = "move"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (
        ("room", "room_id"),
        ("room_container", "area_id"),
    )

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.grid_services import map_root  # noqa: PLC0415
        from world.buildings.handover_services import open_waiting_ways_in  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        area, area_error = _resolve_authored_area(kwargs.get("area_id"))
        if area_error is not None:
            return ActionResult(success=False, message=area_error)
        if profile.area_id == area.pk:
            return ActionResult(success=False, message="That room is already in this area.")
        same_map = profile.area is not None and map_root(profile.area) == map_root(area)
        profile.area = area
        if not same_map:
            profile.grid_x = None
            profile.grid_y = None
        profile.save(update_fields=["area", "grid_x", "grid_y"])
        open_waiting_ways_in(area)
        note = ""
        if profile.fixture_key:
            note = (
                " Its fixture key keeps the old area prefix (keys are permanent); "
                "exports still resolve it by key."
            )
        where = "" if same_map else " It has no spot on that map yet; place it there."
        return ActionResult(
            success=True,
            message=f"{profile.objectdb.db_key} moved to {area.name}.{where}{note}",
        )


@dataclass
class StaffSetRoomStatAction(_WorldBuilderAction):
    """Author a room's ambient stat (#3269 Phase B). Kwargs: ``room_id``,
    ``stat_key``, ``value`` (int), optional ``pin``/``clear``.

    The default write is a permanent authored `LocationValueModifier`
    (``source="authored:staff"``, ``change_per_day=0``) — the cascade's
    documented authoring primitive, which composes with weather/traffic
    instead of silencing them. ``pin=True`` writes a `LocationValueOverride`
    instead: the rare "this is the value, period" claim that cuts the whole
    cascade (including weather) for that stat — the result message says so.
    ``clear=True`` removes both the authored modifier and any override.
    """

    key: str = "staff_set_room_stat"
    name: str = "Set Room Stat"
    icon: str = "sliders"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db import transaction  # noqa: PLC0415

        from world.locations.constants import AUTHORED_STAT_SOURCE, StatKey  # noqa: PLC0415
        from world.locations.services import set_room_stat_modifier  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        stat_key = (kwargs.get("stat_key") or "").strip().lower()
        if stat_key not in StatKey.values:
            options = ", ".join(StatKey.values)
            return ActionResult(success=False, message=f"No '{stat_key}' stat. Stats: {options}.")
        if kwargs.get("clear"):
            with transaction.atomic():
                set_room_stat_modifier(
                    profile, StatKey(stat_key), source=AUTHORED_STAT_SOURCE, value=0
                )
                _room_stat_override_qs(profile, stat_key).delete()
            return ActionResult(success=True, message=f"{stat_key} cleared (authored + pin).")
        try:
            value = int(kwargs.get("value"))
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Value must be a number.")
        if kwargs.get("pin"):
            _upsert_room_stat_override(profile, stat_key, value)
            return ActionResult(
                success=True,
                message=f"{stat_key} pinned at {value}. Pinning cuts the whole cascade "
                "for this stat — weather, traffic, and area values no longer reach "
                "this room until the pin is cleared.",
            )
        with transaction.atomic():
            set_room_stat_modifier(
                profile, StatKey(stat_key), source=AUTHORED_STAT_SOURCE, value=value
            )
        return ActionResult(success=True, message=f"{stat_key} authored at {value}.")


@dataclass
class StaffAddPlaceAction(_WorldBuilderAction):
    """Add a conversational sub-location to a room (#3269 Phase B).

    Kwargs: ``room_id``, ``name``, optional ``description``.
    """

    key: str = "staff_add_place"
    name: str = "Add Place"
    icon: str = "armchair"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.place_models import Place  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        place_name = (kwargs.get("name") or "").strip()
        if not place_name:
            return ActionResult(success=False, message="Name the place.")
        if Place.objects.filter(room=profile, name__iexact=place_name).exists():
            return ActionResult(success=False, message="This room already has that place.")
        Place.objects.create(
            room=profile,
            name=place_name,
            description=(kwargs.get("description") or "").strip(),
        )
        return ActionResult(success=True, message=f"Place '{place_name}' added.")


@dataclass
class StaffEditPlaceAction(_WorldBuilderAction):
    """Edit a place's name/description. Kwargs: ``place_id``, ``name?``, ``description?``."""

    key: str = "staff_edit_place"
    name: str = "Edit Place"
    icon: str = "pencil"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("place", "place_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.place_models import Place  # noqa: PLC0415

        place = Place.objects.filter(pk=kwargs.get("place_id") or 0).first()
        if place is None:
            return ActionResult(success=False, message="No such place.")
        new_name = (kwargs.get("name") or "").strip()
        if new_name:
            place.name = new_name
        if kwargs.get("description") is not None:
            place.description = (kwargs.get("description") or "").strip()
        place.save()
        return ActionResult(success=True, message=f"Place '{place.name}' updated.")


@dataclass
class StaffRemovePlaceAction(_WorldBuilderAction):
    """Remove a place. Kwarg: ``place_id``."""

    key: str = "staff_remove_place"
    name: str = "Remove Place"
    icon: str = "trash"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("place", "place_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.place_models import Place  # noqa: PLC0415

        place = Place.objects.filter(pk=kwargs.get("place_id") or 0).first()
        if place is None:
            return ActionResult(success=False, message="No such place.")
        place_name = place.name
        place.delete()
        return ActionResult(success=True, message=f"Place '{place_name}' removed.")


@dataclass
class StaffAddAmbientLineAction(_WorldBuilderAction):
    """Add an unconditional room-entry ambient line (#3269 Phase B).

    Kwargs: ``room_id``, at least one of ``arriver_body``/``bystander_body``,
    optional ``weight``/``fire_chance``/``cooldown_minutes``. Conditional
    (DSL-filtered) lines stay admin/content authoring.
    """

    key: str = "staff_add_ambient_line"
    name: str = "Add Ambient Line"
    icon: str = "message-circle"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.locations.constants import LocationParentType  # noqa: PLC0415
        from world.narrative.models import AmbientEmoteLine  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        arriver = (kwargs.get("arriver_body") or "").strip()
        bystander = (kwargs.get("bystander_body") or "").strip()
        if not arriver and not bystander:
            return ActionResult(
                success=False, message="Author at least one of arriver/bystander text."
            )
        line = AmbientEmoteLine.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=profile,
            arriver_body=arriver,
            bystander_body=bystander,
            weight=int(kwargs.get("weight") or 1),
            fire_chance=int(kwargs.get("fire_chance") or 100),
            cooldown_minutes=int(kwargs.get("cooldown_minutes") or 0),
        )
        _resync_ambient_for_line(line)
        return ActionResult(success=True, message="Ambient entry line added.")


@dataclass
class StaffRemoveAmbientLineAction(_WorldBuilderAction):
    """Remove an ambient entry line. Kwarg: ``line_id``."""

    key: str = "staff_remove_ambient_line"
    name: str = "Remove Ambient Line"
    icon: str = "trash"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("line", "line_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.narrative.models import AmbientEmoteLine  # noqa: PLC0415

        line = AmbientEmoteLine.objects.filter(pk=kwargs.get("line_id") or 0).first()
        if line is None:
            return ActionResult(success=False, message="No such ambient line.")
        line.delete()
        _resync_ambient_for_line(line)
        return ActionResult(success=True, message="Ambient entry line removed.")


@dataclass
class StaffAddAmbientEmitAction(_WorldBuilderAction):
    """Add a periodic room-linger line (#3269 Phase B).

    Kwargs: ``room_id``, ``text``, optional ``key`` (minted from the room's
    fixture key when absent — required for export round-trip), ``weight``,
    ``cooldown_minutes``, ``gate_stat_key``/``gate_min``/``gate_max`` (risk
    telegraph; blank = plain atmosphere).
    """

    key: str = "staff_add_ambient_emit"
    name: str = "Add Ambient Emit"
    icon: str = "radio"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.locations.constants import StatKey  # noqa: PLC0415
        from world.narrative.models import AmbientEmit  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        text = (kwargs.get("text") or "").strip()
        if not text:
            return ActionResult(success=False, message="Write the line.")
        gate_stat_key = (kwargs.get("gate_stat_key") or "").strip().lower()
        if gate_stat_key and gate_stat_key not in StatKey.values:
            options = ", ".join(StatKey.values)
            return ActionResult(
                success=False, message=f"No '{gate_stat_key}' stat. Stats: {options}."
            )
        emit_key = (kwargs.get("key") or "").strip() or _mint_emit_key(profile)
        if AmbientEmit.objects.filter(key=emit_key).exists():
            return ActionResult(success=False, message=f"Emit key '{emit_key}' already exists.")
        AmbientEmit.objects.create(
            key=emit_key,
            text=text,
            room_profile=profile,
            weight=int(kwargs.get("weight") or 1),
            cooldown_minutes=int(kwargs.get("cooldown_minutes") or 0),
            gate_stat_key=gate_stat_key,
            gate_min=kwargs.get("gate_min"),
            gate_max=kwargs.get("gate_max"),
        )
        return ActionResult(success=True, message=f"Ambient emit '{emit_key}' added.")


@dataclass
class StaffRemoveAmbientEmitAction(_WorldBuilderAction):
    """Remove an ambient emit. Kwarg: ``emit_id``. Warns when the row is credited."""

    key: str = "staff_remove_ambient_emit"
    name: str = "Remove Ambient Emit"
    icon: str = "trash"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("emit", "emit_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.narrative.models import AmbientEmit  # noqa: PLC0415

        emit = AmbientEmit.objects.filter(pk=kwargs.get("emit_id") or 0).first()
        if emit is None:
            return ActionResult(success=False, message="No such ambient emit.")
        note = ""
        if emit.written_by_id is not None:
            note = " (It carried a writer credit; the content repo copy is untouched.)"
        emit.delete()
        return ActionResult(success=True, message=f"Ambient emit removed.{note}")


def _apply_resonance_min_ref(condition: Any, kwargs: dict[str, Any]) -> str | None:
    from world.magic.models import Resonance  # noqa: PLC0415

    resonance = Resonance.objects.filter(pk=kwargs.get("target_id") or 0).first()
    if resonance is None:
        return "No such resonance."
    condition.resonance = resonance
    # Validated here, not left to save(): a non-int escapes the caller's
    # ValidationError handler as an uncaught ValueError from the
    # PositiveIntegerField's own prep (#3477 fix round 2).
    try:
        minimum_value = int(kwargs.get("minimum_value"))
    except (TypeError, ValueError):
        return "Minimum value must be a whole number."
    if minimum_value < 1:
        return "Minimum value must be at least 1."
    condition.minimum_value = minimum_value
    return None


def _apply_renown_min_ref(condition: Any, kwargs: dict[str, Any]) -> str | None:
    from world.societies.constants import FameTier  # noqa: PLC0415

    tier = (kwargs.get("min_fame_tier") or "").strip()
    # Validated here, not left to save(): save() calls clean(), never
    # full_clean(), so a garbage tier would persist silently and later
    # crash room entry in fame_tier_at_least's FAME_TIER_ORDER.index
    # (#3477 fix round 2). Emptiness stays clean()'s refusal.
    if tier and tier not in FameTier.values:
        options = ", ".join(FameTier.values)
        return f"No '{tier}' fame tier. Options: {options}."
    condition.min_fame_tier = tier
    perceiving_society_id = kwargs.get("perceiving_society_id")
    if perceiving_society_id:
        from world.societies.models import Society  # noqa: PLC0415

        society = Society.objects.filter(pk=perceiving_society_id).first()
        if society is None:
            return "No such society."
        condition.perceiving_society = society
    return None


def _apply_ambient_condition_ref(
    condition: Any, condition_type: str, kwargs: dict[str, Any]
) -> str | None:
    """Resolve + attach the ref field(s) a condition_type requires onto ``condition``.

    Mutates ``condition`` in place; returns an error message, or None on success.
    LEGEND_DEED needs no ref field and always succeeds as a no-op.
    """
    from world.narrative.constants import ConditionType  # noqa: PLC0415

    target_id = kwargs.get("target_id")
    if condition_type == ConditionType.SPECIES:
        from world.species.models import Species  # noqa: PLC0415

        species = Species.objects.filter(pk=target_id or 0).first()
        if species is None:
            return "No such species."
        condition.species = species
    elif condition_type == ConditionType.RESONANCE_MIN:
        return _apply_resonance_min_ref(condition, kwargs)
    elif condition_type == ConditionType.DISTINCTION:
        from world.distinctions.models import Distinction  # noqa: PLC0415

        distinction = Distinction.objects.filter(pk=target_id or 0).first()
        if distinction is None:
            return "No such distinction."
        condition.distinction = distinction
    elif condition_type == ConditionType.RENOWN_MIN:
        return _apply_renown_min_ref(condition, kwargs)
    # LEGEND_DEED needs no ref field — no-op.
    return None


@dataclass
class StaffAddAmbientConditionAction(_WorldBuilderAction):
    """Attach one condition to an ambient entry line (#3477).

    Wires the pre-existing ``AmbientEmoteCondition`` model — BUILT NOT WIRED before this
    action — to the world-builder canvas. Kwargs: ``line_id``, ``condition_type`` (a
    ``world.narrative.constants.ConditionType`` value), and ``target_id`` for the type's
    required ref row (species/resonance/distinction pk). RESONANCE_MIN also needs
    ``minimum_value``; RENOWN_MIN needs ``min_fame_tier`` (a FameTier value) and takes an
    optional ``perceiving_society_id``; SPECIES/DISTINCTION take only ``target_id``.
    LEGEND_DEED needs none of the above — a bare presence-of-deeds check.
    """

    key: str = "staff_add_ambient_condition"
    name: str = "Add Ambient Condition"
    icon: str = "filter"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("line", "line_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.narrative.constants import ConditionType  # noqa: PLC0415
        from world.narrative.models import AmbientEmoteCondition  # noqa: PLC0415

        line = _resolve_ambient_line(kwargs.get("line_id"))
        if line is None:
            return ActionResult(success=False, message="No such ambient line.")
        condition_type = (kwargs.get("condition_type") or "").strip()
        if condition_type not in ConditionType.values:
            options = ", ".join(ConditionType.values)
            return ActionResult(
                success=False, message=f"No '{condition_type}' condition type. Options: {options}."
            )

        condition = AmbientEmoteCondition(line=line, condition_type=condition_type)
        ref_error = _apply_ambient_condition_ref(condition, condition_type, kwargs)
        if ref_error is not None:
            return ActionResult(success=False, message=ref_error)

        try:
            condition.save()
        except ValidationError as exc:
            return ActionResult(success=False, message="; ".join(exc.messages))
        _resync_ambient_for_line(line)
        return ActionResult(success=True, message="Ambient condition added.")


@dataclass
class StaffRemoveAmbientConditionAction(_WorldBuilderAction):
    """Remove an ambient condition. Kwargs: ``condition_id``, ``line_id``.

    ``line_id`` names the condition's own line (#3477 Task 3 fix round 1) -- this action
    has no ``area_id``/``room_id`` kwarg of its own, so
    ``BuildWarrantPrerequisite(line_param="line_id")`` needs it to resolve a non-staff GM's
    warrant. Refused (not silently ignored) when the condition doesn't actually belong to
    the named line, so a warrant covering an unrelated line/room/area can't be used to
    delete a condition outside it. Staff bypass the warrant check entirely and may omit
    ``line_id``.
    """

    key: str = "staff_remove_ambient_condition"
    name: str = "Remove Ambient Condition"
    icon: str = "filter-x"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("line", "line_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.narrative.models import AmbientEmoteCondition  # noqa: PLC0415

        condition = AmbientEmoteCondition.objects.filter(pk=kwargs.get("condition_id") or 0).first()
        if condition is None:
            return ActionResult(success=False, message="No such ambient condition.")
        line_id = kwargs.get("line_id")
        if line_id:
            try:
                line_id = int(line_id)
            except (TypeError, ValueError):
                return ActionResult(success=False, message="Invalid line_id.")
            if condition.line_id != line_id:
                return ActionResult(success=False, message="That condition isn't on that line.")
        line = condition.line
        condition.delete()
        _resync_ambient_for_line(line)
        return ActionResult(success=True, message="Ambient condition removed.")


@dataclass
class StaffSetRoomDescVariantAction(_WorldBuilderAction):
    """Author (create or overwrite) a season/phase description variant (#3291).

    Kwargs: ``room_id``, ``description``, optional ``season``/``phase`` (at
    least one must be set — a variant with neither would just duplicate the
    base description). Upserts on the (room, season, phase) triple.
    """

    key: str = "staff_set_room_desc_variant"
    name: str = "Set Room Description Variant"
    icon: str = "calendar"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.models import RoomDescVariant  # noqa: PLC0415
        from world.game_clock.constants import Season, TimePhase  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        description = (kwargs.get("description") or "").strip()
        if not description:
            return ActionResult(success=False, message="Write the variant description.")
        season = (kwargs.get("season") or "").strip() or None
        if season is not None and season not in Season.values:
            options = ", ".join(Season.values)
            return ActionResult(success=False, message=f"Pick a season: {options}.")
        phase = (kwargs.get("phase") or "").strip() or None
        if phase is not None and phase not in TimePhase.values:
            options = ", ".join(TimePhase.values)
            return ActionResult(success=False, message=f"Pick a phase: {options}.")
        if season is None and phase is None:
            return ActionResult(
                success=False, message="Set a season or a phase (or both) for the variant."
            )
        RoomDescVariant.objects.update_or_create(
            room_profile=profile,
            season=season,
            phase=phase,
            defaults={"description": description},
        )
        return ActionResult(success=True, message="Description variant saved.")


@dataclass
class StaffRemoveRoomDescVariantAction(_WorldBuilderAction):
    """Remove a room description variant. Kwarg: ``variant_id``."""

    key: str = "staff_remove_room_desc_variant"
    name: str = "Remove Room Description Variant"
    icon: str = "trash"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("variant", "variant_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.models import RoomDescVariant  # noqa: PLC0415

        variant = RoomDescVariant.objects.filter(pk=kwargs.get("variant_id") or 0).first()
        if variant is None:
            return ActionResult(success=False, message="No such description variant.")
        variant.delete()
        return ActionResult(success=True, message="Description variant removed.")


@dataclass
class StaffInstallRoomFeatureAction(_WorldBuilderAction):
    """Install/level a room feature by staff fiat (#3269 Phase B).

    Kwargs: ``room_id``, ``kind`` (RoomFeatureKind name), optional
    ``target_level``. Runs the identical per-kind strategy handler as the
    player project path via an instantly-completed audit project — see
    ``world.room_features.services.staff_install_feature``. SANCTUM (ritual)
    and VAULT (founder-owned) refuse; ward/alarm are a different seam.
    """

    key: str = "staff_install_room_feature"
    name: str = "Install Room Feature"
    icon: str = "puzzle"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.definitions.room_features import _resolve_active_persona  # noqa: PLC0415
        from world.room_features.models import RoomFeatureKind  # noqa: PLC0415
        from world.room_features.services import staff_install_feature  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        kind_name = (kwargs.get("kind") or "").strip()
        kind = RoomFeatureKind.objects.filter(name__iexact=kind_name).first()
        if kind is None:
            options = ", ".join(RoomFeatureKind.objects.values_list("name", flat=True))
            return ActionResult(success=False, message=f"No '{kind_name}' kind. Kinds: {options}.")
        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message="You need an active persona to build as.")
        try:
            target_level = int(kwargs.get("target_level") or 1)
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Level must be a number.")
        refusal = staff_install_feature(
            profile, kind, owner_persona=persona, target_level=target_level
        )
        if refusal is not None:
            return ActionResult(success=False, message=refusal)
        return ActionResult(success=True, message=f"{kind.name} installed at level {target_level}.")


@dataclass
class StaffRemoveRoomFeatureAction(_WorldBuilderAction):
    """Dissolve the room's active feature by staff fiat. Kwarg: ``room_id``."""

    key: str = "staff_remove_room_feature"
    name: str = "Remove Room Feature"
    icon: str = "trash"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.room_features.services import staff_dissolve_feature  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        refusal = staff_dissolve_feature(profile)
        if refusal is not None:
            return ActionResult(success=False, message=refusal)
        return ActionResult(success=True, message="Feature dissolved; side effects reconciled.")


@dataclass
class StaffAssignFunctionaryAction(_WorldBuilderAction):
    """Staff a room with a Class-1 functionary NPC (#3269 Phase B).

    Kwargs: ``room_id``, ``role`` (NPCRole name). The web mirror of telnet
    ``functionary place`` (``commands/functionary.py``), sharing
    ``place_functionary`` — idempotent per (role, room).
    """

    key: str = "staff_assign_functionary"
    name: str = "Assign Functionary"
    icon: str = "user-plus"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.functionaries import place_functionary  # noqa: PLC0415
        from world.npc_services.models import NPCRole  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        role_name = (kwargs.get("role") or "").strip()
        role = NPCRole.objects.filter(name__iexact=role_name).first()
        if role is None:
            options = ", ".join(NPCRole.objects.values_list("name", flat=True)[:30])
            return ActionResult(success=False, message=f"No '{role_name}' role. Roles: {options}.")
        place_functionary(role=role, room=profile)
        return ActionResult(success=True, message=f"{role.name} staffed here.")


@dataclass
class StaffRemoveFunctionaryAction(_WorldBuilderAction):
    """Remove a room's functionary. Kwargs: ``room_id``, ``role`` (NPCRole name).

    Soft-removes (mirrors telnet ``functionary remove``). Note: a role on the
    room's building-kind StaffingProfile is re-provisioned by the weekly
    staffing sweep — the result message says so when it applies.
    """

    key: str = "staff_remove_functionary"
    name: str = "Remove Functionary"
    icon: str = "user-minus"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.functionaries import remove_functionary  # noqa: PLC0415
        from world.npc_services.models import NPCRole, StaffingProfileLine  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        role_name = (kwargs.get("role") or "").strip()
        role = NPCRole.objects.filter(name__iexact=role_name).first()
        if role is None:
            return ActionResult(success=False, message=f"No '{role_name}' role.")
        removed = remove_functionary(role=role, room=profile)
        if not removed:
            return ActionResult(success=False, message="No such functionary here.")
        note = ""
        if StaffingProfileLine.objects.filter(role=role).exists():
            note = (
                " This role appears on a staffing profile — the weekly sweep re-provisions "
                "it in profiled buildings."
            )
        return ActionResult(success=True, message=f"{role.name} removed.{note}")


@dataclass
class StaffSetTravelHubAction(_WorldBuilderAction):
    """Toggle a room as a travel hub (#3269 Phase B).

    Kwargs: ``room_id``, ``enabled`` (bool), optional ``name``/``modes``
    (comma list of LAND/SEA/AIR)/``is_transit_stop``. Exports as a room flag
    only — routes/methods remain admin/content-owned prerequisites.
    """

    key: str = "staff_set_travel_hub"
    name: str = "Set Travel Hub"
    icon: str = "ship"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.travel.constants import TravelMode  # noqa: PLC0415
        from world.travel.models import TravelHub  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        if not kwargs.get("enabled"):
            deleted, _ = TravelHub.objects.filter(room_profile=profile).delete()
            message = "Travel hub removed." if deleted else "This room was not a hub."
            return ActionResult(success=True, message=message)
        modes_raw = [m.strip().upper() for m in (kwargs.get("modes") or "").split(",") if m.strip()]
        bad = [m for m in modes_raw if m not in TravelMode.values]
        if bad:
            options = ", ".join(TravelMode.values)
            return ActionResult(
                success=False, message=f"Unknown mode(s) {', '.join(bad)}. Modes: {options}."
            )
        hub, _created = TravelHub.objects.update_or_create(
            room_profile=profile,
            defaults={
                "name": (kwargs.get("name") or "").strip() or profile.objectdb.db_key,
                "travel_modes": modes_raw or [TravelMode.LAND.value],
                "is_transit_stop": bool(kwargs.get("is_transit_stop", True)),
                "is_active": True,
            },
        )
        return ActionResult(
            success=True,
            message=f"Travel hub '{hub.name}' set ({', '.join(hub.travel_modes)}). "
            "Routes/methods are authored separately.",
        )


@dataclass
class StaffSetRoomBlueprintAction(_WorldBuilderAction):
    """Set/clear the room's default tactical blueprint (#3269 Phase B).

    Kwargs: ``room_id``, ``blueprint`` (PositionBlueprint name, or blank to clear).
    """

    key: str = "staff_set_room_blueprint"
    name: str = "Set Room Blueprint"
    icon: str = "map"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.positioning.models import PositionBlueprint  # noqa: PLC0415

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        blueprint_name = (kwargs.get("blueprint") or "").strip()
        if not blueprint_name:
            profile.default_blueprint = None
            profile.save(update_fields=["default_blueprint"])
            return ActionResult(success=True, message="Default blueprint cleared.")
        blueprint = PositionBlueprint.objects.filter(name__iexact=blueprint_name).first()
        if blueprint is None:
            options = ", ".join(PositionBlueprint.objects.values_list("name", flat=True)[:30])
            return ActionResult(
                success=False, message=f"No '{blueprint_name}' blueprint. Blueprints: {options}."
            )
        profile.default_blueprint = blueprint
        profile.save(update_fields=["default_blueprint"])
        return ActionResult(success=True, message=f"Default blueprint set to {blueprint.name}.")


@dataclass
class StaffSetStartingRoomAction(_WorldBuilderAction):
    """Bind a room as a CG starting room (#3269 Phase B) — the last admin-only
    step between "grid built" and "characters can enter it".

    Kwargs: ``room_id``, exactly one of ``starting_area_id``
    (StartingArea.default_starting_room) or ``beginnings_id``
    (Beginnings.starting_room_override); ``clear=True`` unbinds instead.
    """

    key: str = "staff_set_starting_room"
    name: str = "Set Starting Room"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.character_creation.models import Beginnings, StartingArea  # noqa: PLC0415

        starting_area_id = kwargs.get("starting_area_id")
        beginnings_id = kwargs.get("beginnings_id")
        if bool(starting_area_id) == bool(beginnings_id):
            return ActionResult(
                success=False,
                message="Name exactly one of starting_area_id or beginnings_id.",
            )
        room_profile = None
        if not kwargs.get("clear"):
            room_profile = _resolve_room_profile(kwargs.get("room_id"))
            if room_profile is None:
                return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        if starting_area_id:
            target = StartingArea.objects.filter(pk=starting_area_id).first()
            if target is None:
                return ActionResult(success=False, message="No such starting area.")
            target.default_starting_room = room_profile
            target.save(update_fields=["default_starting_room"])
            label = f"starting area '{target.name}'"
        else:
            target = Beginnings.objects.filter(pk=beginnings_id).first()
            if target is None:
                return ActionResult(success=False, message="No such beginning.")
            target.starting_room_override = room_profile
            target.save(update_fields=["starting_room_override"])
            label = f"beginning '{target.name}'"
        verb = "cleared for" if room_profile is None else "bound to"
        room_name = room_profile.objectdb.db_key if room_profile is not None else ""
        return ActionResult(success=True, message=f"Starting room {verb} {label}. {room_name}")


def _open_or_close_way_back(exit_obj: ObjectDB, was: str, kind: str) -> str | None:
    """Keep the way back in step when an exit becomes an open way or stops being one.

    Returns the refusal while the exit is locked or barred, else None.
    """
    from evennia_extensions.constants import ExitKind  # noqa: PLC0415
    from evennia_extensions.models import ExitProfile  # noqa: PLC0415
    from world.apartments.doors import holding_halves  # noqa: PLC0415
    from world.buildings.room_services import exit_pair  # noqa: PLC0415

    if kind == was or ExitKind.OPEN_WAY not in (kind, was):
        return None
    halves = exit_pair(exit_obj)
    # Each side is asked: at an apartment ``holding_halves`` answers for one side only.
    if any(holding_halves(half) for half in halves):
        return "That exit is locked or barred. Clear that first."
    for back in halves[1:]:
        profile = ExitProfile.get_or_create_for_exit(back)
        is_way = kind == ExitKind.OPEN_WAY
        profile.exit_kind = ExitKind.OPEN_WAY if is_way else ExitKind.DOOR
        profile.save(update_fields=["exit_kind"])
    return None


def _is_check_level(level: object) -> bool:
    """Whether a check can be rolled at this level: not below 0, nor past the top baseline."""
    from world.checks.exceptions import ModifierConfigError  # noqa: PLC0415
    from world.checks.services import difficulty_points  # noqa: PLC0415

    if not isinstance(level, int) or level < 0:
        return False
    try:
        difficulty_points(level)
    except ModifierConfigError:
        return False
    return True


def _replace_aliases(exit_obj: ObjectDB, listed: str) -> str:
    """Give the exit exactly the aliases in a comma list; the note that says so."""
    wanted = [a.strip() for a in listed.split(",") if a.strip()]
    exit_obj.aliases.clear()
    for alias in wanted:
        exit_obj.aliases.add(alias)
    return f"aliases: {', '.join(wanted) or 'none'}"


@dataclass
class StaffSetExitDetailAction(_WorldBuilderAction):
    """Edit an exit's kind/openness/aliases/secrecy (#3269 Phase B).

    Kwargs: ``exit_id``, optional ``kind`` (open_way/door/window), ``is_open`` (bool),
    ``aliases`` (comma list — replaces the alias set), ``search_level`` (the level a search
    must beat to find this side of the exit; None makes it an ordinary exit, #6300). Switching
    to WINDOW auto-opens unless ``is_open`` is passed explicitly — a closed window
    blocks traversal, so a bare kind-flip must never sever a live link. Making an
    exit an open way, or making one something else, changes the way back too (#6091).
    """

    key: str = "staff_set_exit_detail"
    name: str = "Set Exit Detail"
    icon: str = "door-open"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("exit", "exit_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.constants import ExitKind  # noqa: PLC0415
        from evennia_extensions.models import ExitProfile  # noqa: PLC0415

        exit_obj = _resolve_exit(kwargs.get("exit_id"))
        if exit_obj is None:
            return ActionResult(success=False, message=_NO_SUCH_EXIT_MSG)
        search_level = kwargs.get(_SEARCH_LEVEL)
        if search_level is not None and not _is_check_level(search_level):
            return ActionResult(success=False, message=f"No check has level {search_level}.")
        exit_profile = ExitProfile.get_or_create_for_exit(exit_obj)
        notes = []
        kind = (kwargs.get("kind") or "").strip().lower()
        if kind:
            if kind not in ExitKind.values:
                options = ", ".join(ExitKind.values)
                return ActionResult(success=False, message=f"No '{kind}' kind. Kinds: {options}.")
            switching_to_window = kind == ExitKind.WINDOW and exit_profile.exit_kind != kind
            refusal = _open_or_close_way_back(exit_obj, exit_profile.exit_kind, kind)
            if refusal is not None:
                return ActionResult(success=False, message=refusal)
            exit_profile.exit_kind = kind
            if switching_to_window and kwargs.get("is_open") is None:
                exit_profile.is_open = True
                notes.append("opened (a closed window blocks traversal)")
        if kwargs.get("is_open") is not None:
            exit_profile.is_open = bool(kwargs.get("is_open"))
        if _SEARCH_LEVEL in kwargs:  # None is a choice: it makes the exit an ordinary one
            exit_profile.search_level = search_level
        exit_profile.save()
        if kwargs.get("aliases") is not None:
            notes.append(_replace_aliases(exit_obj, str(kwargs.get("aliases"))))
        suffix = f" ({'; '.join(notes)})" if notes else ""
        return ActionResult(success=True, message=f"Exit updated.{suffix}")


@dataclass
class StaffDuplicateRoomAction(_WorldBuilderAction):
    """Duplicate a room as a template, cross-area (#3269 Phase B bulk).

    Kwargs: ``room_id`` (source), ``name``, optional ``area_id`` (defaults to
    the source's area). Copies size, description, authored stat rows, places,
    and the feature (same kind/level, via the fiat installer). Exits and grid
    position are NOT copied — the copy lands unplaced.
    """

    key: str = "staff_duplicate_room"
    name: str = "Duplicate Room"
    icon: str = "copy"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (
        ("room", "room_id"),
        ("room_container", "area_id"),
    )
    warrant_adds_rooms: ClassVar[bool] = True

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.definitions.room_features import _resolve_active_persona  # noqa: PLC0415
        from world.areas.constants import GridOrigin  # noqa: PLC0415
        from world.areas.grid_services import (  # noqa: PLC0415
            GridServiceError,
            create_room,
            suggest_fixture_key,
        )
        from world.locations.constants import AUTHORED_STAT_SOURCE  # noqa: PLC0415
        from world.locations.models import LocationValueModifier  # noqa: PLC0415
        from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415
        from world.room_features.services import staff_install_feature  # noqa: PLC0415
        from world.scenes.place_models import Place  # noqa: PLC0415

        source = _resolve_room_profile(kwargs.get("room_id"))
        if source is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        area, area_error = _resolve_authored_area(kwargs.get("area_id") or source.area_id)
        if area_error is not None:
            return ActionResult(success=False, message=area_error)
        room_name = (kwargs.get("name") or "").strip()
        if not room_name:
            return ActionResult(success=False, message="Name the copy.")
        try:
            fixture_key = suggest_fixture_key(area, room_name)
        except GridServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        profile = create_room(
            area=area,
            name=room_name,
            description=_room_description(source),
            size=source.size,
            origin=GridOrigin.AUTHORED,
            fixture_key=fixture_key,
        )
        for row in LocationValueModifier.objects.filter(
            room_profile=source, source=AUTHORED_STAT_SOURCE
        ):
            LocationValueModifier.objects.create(
                parent_type=row.parent_type,
                room_profile=profile,
                key_type=row.key_type,
                stat_key=row.stat_key,
                value=row.value,
                change_per_day=0,
                source=AUTHORED_STAT_SOURCE,
            )
        for place in Place.objects.filter(room=source):
            Place.objects.create(room=profile, name=place.name, description=place.description)
        feature_note = ""
        instance = RoomFeatureInstance.objects.filter(room_profile=source).active().first()
        if instance is not None:
            persona = _resolve_active_persona(actor)
            if persona is not None:
                refusal = staff_install_feature(
                    profile,
                    instance.feature_kind,
                    owner_persona=persona,
                    target_level=instance.level,
                )
                feature_note = f" Feature copy: {refusal}" if refusal else " Feature copied."
        return ActionResult(
            success=True,
            message=f"{room_name} duplicated (#{profile.pk}); it is unplaced — "
            f"drag it into position.{feature_note}",
        )


def _batch_dig_cells(
    area: Any, anchor: Any, spec: Any, count: int
) -> tuple[list[tuple[int, int, int]], str | None]:
    """Walk *count* cells from *anchor* along *spec*, refusing any occupied cell (#3269).

    Returns ``(cells, error)`` - an empty list with a message on the first
    occupied cell, otherwise the full list of ``(x, y, floor)`` targets.
    """
    from world.areas.grid_services import cell_occupied  # noqa: PLC0415

    cells: list[tuple[int, int, int]] = []
    x, y, floor = anchor.grid_x, anchor.grid_y, anchor.floor
    for _step in range(count):
        x, y, floor = x + spec.dx, y + spec.dy, floor + spec.dfloor
        if cell_occupied(area, x, y, floor):
            return [], f"Cell ({x}, {y}) floor {floor} is occupied."
        cells.append((x, y, floor))
    return cells, None


def _dig_batch_rooms(  # noqa: PLR0913 - split from the batch-dig execute() (#3269)
    area: Any,
    base_name: str,
    cells: list[tuple[int, int, int]],
    direction_name: str,
    spec: Any,
    anchor: Any,
) -> tuple[list[str], str | None]:
    """Create + link the batch-dig rooms, stopping loud on a fixture-key collision (#3269).

    Returns ``(made_room_names, error)`` - rooms already dug before a
    mid-batch failure are kept in *made_room_names* for the error message.
    """
    from world.areas.constants import DIRECTIONS, GridOrigin  # noqa: PLC0415
    from world.areas.grid_services import (  # noqa: PLC0415
        GridServiceError,
        create_exit_pair,
        create_room,
        suggest_fixture_key,
    )

    previous = anchor.objectdb
    made: list[str] = []
    for index, (cx, cy, cfloor) in enumerate(cells, start=1):
        room_name = f"{base_name} {index}"
        try:
            fixture_key = suggest_fixture_key(area, room_name)
        except GridServiceError as exc:
            return made, (
                f"Stopped at {room_name}: {exc.user_message} ({len(made)} room(s) already dug)."
            )
        profile = create_room(
            area=area,
            name=room_name,
            grid_x=cx,
            grid_y=cy,
            floor=cfloor,
            origin=GridOrigin.AUTHORED,
            fixture_key=fixture_key,
        )
        create_exit_pair(
            name=direction_name,
            aliases=spec.aliases,
            reverse_name=spec.opposite,
            reverse_aliases=DIRECTIONS[spec.opposite].aliases,
            room_a=previous,
            room_b=profile.objectdb,
        )
        previous = profile.objectdb
        made.append(room_name)
    return made, None


@dataclass
class StaffBatchDigAction(_WorldBuilderAction):
    """Dig a corridor of linked rooms in one stroke (#3269 Phase B bulk).

    Kwargs: ``area_id``, ``base_name``, ``count`` (2-20), ``from_room_id``,
    ``direction``. Rooms are named "Base 1..N", each aliased-linked to the
    previous; refuses up-front if any target cell is occupied.
    """

    key: str = "staff_batch_dig"
    name: str = "Batch Dig"
    icon: str = "rows"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (
        ("room_container", "area_id"),
        ("room", "from_room_id"),
    )
    warrant_adds_rooms: ClassVar[bool] = True
    warrant_rooms_count_param: ClassVar[str | None] = "count"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        area, area_error = _resolve_authored_area(kwargs.get("area_id"))
        if area_error is not None:
            return ActionResult(success=False, message=area_error)
        base_name = (kwargs.get("base_name") or "").strip()
        if not base_name:
            return ActionResult(success=False, message="Name the rooms.")
        try:
            count = int(kwargs.get("count") or 0)
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Count must be a number.")
        if not _BATCH_DIG_MIN <= count <= _BATCH_DIG_MAX:
            return ActionResult(
                success=False,
                message=f"Count must be between {_BATCH_DIG_MIN} and {_BATCH_DIG_MAX}.",
            )
        anchor, spec, rel_error = _relational_dig_target(kwargs, area)
        if rel_error is not None or anchor is None or spec is None:
            return ActionResult(
                success=False, message=rel_error or "Batch digs need an anchor + direction."
            )
        cells, cells_error = _batch_dig_cells(area, anchor, spec, count)
        if cells_error is not None:
            return ActionResult(success=False, message=cells_error)
        direction_name = (kwargs.get("direction") or "").strip().lower()
        made, dig_error = _dig_batch_rooms(area, base_name, cells, direction_name, spec, anchor)
        if dig_error is not None:
            return ActionResult(success=False, message=dig_error)
        return ActionResult(
            success=True,
            message=f"Dug {len(made)} linked rooms {direction_name} of "
            f"{anchor.objectdb.db_key}: {made[0]} … {made[-1]}.",
        )


@dataclass
class PromoteRoomAction(_WorldBuilderAction):
    """Promote a room to AUTHORED. Kwargs: ``room_id``, optional ``fixture_key`` (suggested)."""

    key: str = "promote_room"
    name: str = "Promote Room"
    icon: str = "star"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.grid_services import (  # noqa: PLC0415
            GridServiceError,
            promote_to_authored,
            suggest_fixture_key,
        )

        profile = _resolve_room_profile(kwargs.get("room_id"))
        if profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        fixture_key = kwargs.get("fixture_key")
        if not fixture_key:
            if profile.area is None:
                return ActionResult(success=False, message="This room has no area to promote into.")
            try:
                fixture_key = suggest_fixture_key(profile.area, profile.objectdb.db_key)
            except GridServiceError as exc:
                return ActionResult(success=False, message=exc.user_message)
        try:
            promote_to_authored(room_profile=profile, key=fixture_key)
        except GridServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=f"{profile.objectdb.db_key} promoted as {fixture_key}."
        )


@dataclass
class PromoteAreaAction(_WorldBuilderAction):
    """Promote an area to AUTHORED. Kwargs: ``area_id``, optional ``slug`` (slugified name)."""

    key: str = "promote_area"
    name: str = "Promote Area"
    icon: str = "star"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("area", "area_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.utils.text import slugify  # noqa: PLC0415

        from world.areas.grid_services import GridServiceError, promote_to_authored  # noqa: PLC0415

        area = _resolve_area(kwargs.get("area_id"))
        if area is None:
            return ActionResult(success=False, message=_NO_SUCH_AREA)
        slug = kwargs.get("slug") or slugify(area.name)
        try:
            promote_to_authored(area=area, key=slug)
        except GridServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"{area.name} promoted as {slug}.")


def _unique_clue_slug(base_slug: str) -> str:
    """Uniquify ``base_slug`` against ``Clue.slug`` with a numeric suffix on collision.

    ``Clue.slug`` is a plain nullable ``SlugField`` with no auto-populate (#2451) —
    unlike ``PromoteAreaAction``'s bare ``slugify()``, minting a fresh clue always
    needs a slug (both place actions resolve a clue by slug, so a null slug would
    silently break the placement handoff), and two clues can share a name.
    """
    from world.clues.models import Clue  # noqa: PLC0415

    slug = base_slug
    suffix = 2
    while Clue.objects.filter(slug=slug).exists():
        slug = f"{base_slug}-{suffix}"
        suffix += 1
    return slug


# Multi-discriminator clue kinds (#2120 PERSONA_LINK, #2540 ITEM) need a second
# target ref beyond the one ``Clue.DISCRIMINATOR_MAP`` tracks as primary --
# mirrors the model's own documented exception, see ``world.clues.models.Clue``.
_CLUE_TARGET_SECONDARY_FIELD = {
    "persona_link": "target_persona_linked",
    "item": "target_item_instance",
}
_CLUE_NAME_REQUIRED_MSG = "Name is required."
_CLUE_TEXT_REQUIRED_MSG = "Clue text is required."
_NO_SUCH_CLUE_TARGET_MSG = "No such target."
# Refusal message about SECRET-kind clue targets, not a credential (S105 false positive).
_SECRET_CLUE_STAFF_ONLY_MSG = "Secret-target clues are staff-authored for now (#3432 Decision 1a)."  # noqa: S105


@dataclass
class AuthorClueAction(_WorldBuilderAction):
    """Mint a new ``Clue`` pointer (#3432) — SENIOR GM or staff.

    Kwargs: ``name``, ``description`` (the clue text — player-visible),
    ``target_kind`` (one of ``ClueTargetKind``), ``target_id`` (pk of the
    primary target for that kind, per ``Clue.DISCRIMINATOR_MAP``), optional
    ``target_secondary_id`` (the second FK the two documented
    multi-discriminator kinds need: the paired persona for PERSONA_LINK --
    required by ``clean()`` -- or the narrowing item instance for ITEM --
    optional).

    Gate (owner ruling, #3432 Decision 1, verbatim rationale recorded on the
    issue): lore invention is "-much- more dangerous than most other things"
    -- unlike the JUNIOR tier most GM-authoring verbs use (``situations.py``),
    a canon-creating surface like this one gates at SENIOR+ (staff bypass
    built into the prerequisite, see ``get_prerequisites`` below).
    **SECRET-target clues are additionally staff-only** (Decision 1a): no
    GM-scoped secrets listing exists yet (``AuthoredSecretViewSet`` is
    ``IsAdminUser``-only and ``Secret`` records no authoring GM account), and
    the "author a clue to this secret" entry point lives on the staff-only
    ``StaffSecretsPanel`` anyway. Opening SECRET targets to SENIOR GMs would
    need a new scoped-secrets surface -- deliberately not built here.

    Validation delegates entirely to ``Clue.clean()`` (the target-kind/FK
    discriminator invariants) -- this action does not duplicate those rules;
    it only resolves each target id against the model's own FK relation
    (via ``Clue.DISCRIMINATOR_MAP``/the secondary-field map above) so a
    dangling pk fails with a clean "No such target." instead of an
    ``IntegrityError`` at save time. ``slug`` is generated explicitly (see
    ``_unique_clue_slug``) via ``slugify(name)``, mirroring
    ``PromoteAreaAction``'s slugify pattern above plus a collision uniquify.
    Result is actor-only (no room emit, mirrors ``staff_place_clue``) and
    returns the new clue's slug in ``data["slug"]`` for the frontend's
    mint-then-place handoff.
    """

    key: str = "author_clue"
    name: str = "Author Clue"
    icon: str = "book-plus"

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.SENIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415
        from django.utils.text import slugify  # noqa: PLC0415

        from core_management.permissions import is_staff_observer  # noqa: PLC0415
        from world.clues.models import Clue  # noqa: PLC0415
        from world.clues.services import clue_target_kind_allowed  # noqa: PLC0415

        clue_name = (kwargs.get("name") or "").strip()
        if not clue_name:
            return ActionResult(success=False, message=_CLUE_NAME_REQUIRED_MSG)
        description = (kwargs.get("description") or "").strip()
        if not description:
            return ActionResult(success=False, message=_CLUE_TEXT_REQUIRED_MSG)
        target_kind = (kwargs.get("target_kind") or "").strip()

        try:
            account = actor.active_account
        except AttributeError:
            account = None
        allowed = (
            is_staff_observer(actor)
            if account is None
            else clue_target_kind_allowed(account, target_kind)
        )
        if not allowed:
            return ActionResult(success=False, message=_SECRET_CLUE_STAFF_ONLY_MSG)

        clue = Clue(name=clue_name, description=description, target_kind=target_kind)
        primary_field = Clue.DISCRIMINATOR_MAP.get(target_kind)
        error = _set_clue_target(clue, primary_field, kwargs.get("target_id"))
        if error is None:
            secondary_field = _CLUE_TARGET_SECONDARY_FIELD.get(target_kind)
            error = _set_clue_target(clue, secondary_field, kwargs.get("target_secondary_id"))
        if error is not None:
            return ActionResult(success=False, message=error)

        try:
            clue.clean()
        except ValidationError as exc:
            message = "; ".join(
                f"{field}: {detail}"
                for field, details in exc.message_dict.items()
                for detail in details
            )
            return ActionResult(success=False, message=message)

        clue.slug = _unique_clue_slug(slugify(clue_name))
        clue.save()
        return ActionResult(
            success=True,
            message=f"Clue '{clue.name}' authored (slug: {clue.slug}).",
            data={"slug": clue.slug},
        )


def _set_clue_target(clue: Clue, field_name: str | None, target_id: Any) -> str | None:
    """Resolve ``target_id`` against ``field_name``'s FK relation and set it on ``clue``.

    Returns an error message on a dangling pk, else ``None``. A no-op (returns ``None``
    without touching ``clue``) when ``field_name`` is unrecognized (unknown target_kind --
    left for ``Clue.clean()`` to reject) or ``target_id`` is not given (left for
    ``Clue.clean()`` to reject as a missing required discriminator target).
    """
    if field_name is None or target_id is None:
        return None
    related_model = clue._meta.get_field(field_name).related_model  # noqa: SLF001
    if related_model is None or not related_model.objects.filter(pk=target_id).exists():
        return _NO_SUCH_CLUE_TARGET_MSG
    setattr(clue, f"{field_name}_id", target_id)
    return None


@dataclass
class StaffPlaceClueAction(_WorldBuilderAction):
    """Place a ``RoomClue`` in a room. Kwargs: ``room_id``, ``clue_slug``, optional
    ``detect_difficulty_level`` (int, default 0), optional ``fixture_key`` (auto-suggested
    from ``room-<id>/<clue_slug>`` when omitted).
    """

    key: str = "staff_place_clue"
    name: str = "Place Room Clue"
    icon: str = "search"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.clues.models import Clue, RoomClue  # noqa: PLC0415

        room_profile = _resolve_room_profile(kwargs.get("room_id"))
        if room_profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        clue_slug = (kwargs.get("clue_slug") or "").strip()
        clue = Clue.objects.filter(slug=clue_slug).first() if clue_slug else None
        if clue is None:
            return ActionResult(success=False, message="No such clue.")
        try:
            detect_difficulty_level = int(kwargs.get("detect_difficulty_level") or 0)
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Detect difficulty must be a number.")
        fixture_key = kwargs.get("fixture_key") or f"room-{room_profile.objectdb_id}/{clue_slug}"
        _room_clue, _ = RoomClue.objects.update_or_create(
            room_profile=room_profile,
            clue=clue,
            defaults={
                "detect_difficulty_level": detect_difficulty_level,
                "fixture_key": fixture_key,
            },
        )
        return ActionResult(
            success=True, message=f"{clue.name} placed in {room_profile.objectdb.db_key}."
        )


@dataclass
class StaffRemoveClueAction(_WorldBuilderAction):
    """Remove a ``RoomClue`` placement. Kwarg: ``room_clue_id``."""

    key: str = "staff_remove_clue"
    name: str = "Remove Room Clue"
    icon: str = "trash"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("room_clue", "room_clue_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        room_clue = _resolve_room_clue(kwargs.get("room_clue_id"))
        if room_clue is None:
            return ActionResult(success=False, message="No such clue placement.")
        room_clue.delete()
        return ActionResult(success=True, message="Clue placement removed.")


@dataclass
class StaffPlaceClueTriggerAction(_WorldBuilderAction):
    """Place a ``ClueTrigger`` in a room. Kwargs: ``room_id``, ``clue_slug``, optional
    ``fixture_key`` (auto-suggested from ``room-<id>/trigger-<clue_slug>`` when omitted).
    """

    key: str = "staff_place_clue_trigger"
    name: str = "Place Clue Trigger"
    icon: str = "zap"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.clues.models import Clue, ClueTrigger  # noqa: PLC0415

        room_profile = _resolve_room_profile(kwargs.get("room_id"))
        if room_profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        clue_slug = (kwargs.get("clue_slug") or "").strip()
        clue = Clue.objects.filter(slug=clue_slug).first() if clue_slug else None
        if clue is None:
            return ActionResult(success=False, message="No such clue.")
        fixture_key = kwargs.get("fixture_key") or (
            f"room-{room_profile.objectdb_id}/trigger-{clue_slug}"
        )
        ClueTrigger.objects.update_or_create(
            room_profile=room_profile, clue=clue, defaults={"fixture_key": fixture_key}
        )
        return ActionResult(
            success=True, message=f"{clue.name} trigger placed in {room_profile.objectdb.db_key}."
        )


@dataclass
class StaffRemoveClueTriggerAction(_WorldBuilderAction):
    """Remove a ``ClueTrigger`` placement. Kwarg: ``clue_trigger_id``."""

    key: str = "staff_remove_clue_trigger"
    name: str = "Remove Clue Trigger"
    icon: str = "trash"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("clue_trigger", "clue_trigger_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        trigger = _resolve_clue_trigger(kwargs.get("clue_trigger_id"))
        if trigger is None:
            return ActionResult(success=False, message="No such clue trigger.")
        trigger.delete()
        return ActionResult(success=True, message="Clue trigger removed.")


@dataclass
class StaffPlacePortalAnchorAction(_WorldBuilderAction):
    """Install a ``PortalAnchor`` from the canvas (staff variant, #2451).

    Kwargs: ``room_id``, ``kind_name``, ``name``, optional ``fixture_key``
    (auto-suggested from ``room-<id>/<kind_name-slugified>`` when omitted),
    optional ``is_network_open`` (default True; False makes a city gate that
    only leads out, #6274). No standing/cost gate — see ``install_portal_anchor_as_staff``.
    """

    key: str = "staff_place_portal_anchor"
    name: str = "Place Portal Anchor"
    icon: str = "door-open"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.utils.text import slugify  # noqa: PLC0415

        from world.magic.exceptions import PortalAnchorKindAlreadyInstalled  # noqa: PLC0415
        from world.magic.models import PortalAnchorKind  # noqa: PLC0415
        from world.magic.services.portal_travel import (  # noqa: PLC0415
            install_portal_anchor_as_staff,
        )

        room_profile = _resolve_room_profile(kwargs.get("room_id"))
        if room_profile is None:
            return ActionResult(success=False, message=_NO_SUCH_ROOM_MSG)
        kind_name = (kwargs.get("kind_name") or "").strip()
        kind = PortalAnchorKind.objects.filter(name__iexact=kind_name).first()
        if kind is None:
            return ActionResult(success=False, message="No such anchor kind.")
        anchor_name = (kwargs.get("name") or "").strip()
        if not anchor_name:
            return ActionResult(success=False, message="Name the anchor.")
        fixture_key = kwargs.get("fixture_key") or (
            f"room-{room_profile.objectdb_id}/{slugify(kind_name)}"
        )
        try:
            install_portal_anchor_as_staff(
                room=room_profile.objectdb,
                kind=kind,
                name=anchor_name,
                fixture_key=fixture_key,
                is_network_open=kwargs.get("is_network_open") is not False,
            )
        except PortalAnchorKindAlreadyInstalled:
            return ActionResult(
                success=False, message=f"This room already has an active {kind.name} anchor."
            )
        return ActionResult(
            success=True, message=f"{anchor_name} installed in {room_profile.objectdb.db_key}."
        )


@dataclass
class StaffRemovePortalAnchorAction(_WorldBuilderAction):
    """Dissolve a ``PortalAnchor`` (soft-delete). Kwarg: ``anchor_id``."""

    key: str = "staff_remove_portal_anchor"
    name: str = "Dissolve Portal Anchor"
    icon: str = "door-closed"
    warrant_targets: ClassVar[tuple[tuple[str, str], ...]] = (("anchor", "anchor_id"),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.utils import timezone  # noqa: PLC0415

        anchor = _resolve_portal_anchor(kwargs.get("anchor_id"))
        if anchor is None:
            return ActionResult(success=False, message="No such active anchor.")
        anchor.dissolved_at = timezone.now()
        anchor.save(update_fields=["dissolved_at"])
        return ActionResult(success=True, message=f"{anchor.name} dissolves.")
