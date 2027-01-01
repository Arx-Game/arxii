"""Read services for the location ambient stats cascade."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, cast

from django.db import models, transaction
from django.utils import timezone

from core.table_cache import cached_table_rows
from evennia_extensions.cached_property import fill_cold_lists
from evennia_extensions.constants import RoomEnclosure
from evennia_extensions.models import ObjectDisplayData, RoomProfile
from evennia_extensions.services.exits import effective_enclosure_for_room
from world.areas.services import containing_areas
from world.checks.exceptions import ModifierConfigError
from world.conditions.models import DamageType
from world.locations.constants import (
    AP_REGEN_MULTIPLIER_PCT,
    COMFORT_LEVEL_FLOORS,
    COMFORT_LEVEL_MIN,
    ENCLOSURE_SHELTERED_AXES,
    EXPOSURE_STAT_KEYS,
    LOCATION_ROLE_RANK,
    OWNER_RANK,
    STAT_DEFAULTS,
    WEATHER_EXPOSURE_AXES,
    HolderType,
    KeyType,
    LocationParentType,
    LocationRole,
    StatKey,
)
from world.locations.models import (
    LocationOwnership,
    LocationStatBound,
    LocationTenancy,
    LocationValueModifier,
    LocationValueOverride,
)
from world.weather.constants import WEATHER_SOURCE_PREFIX
from world.weather.services import (
    climate_exposure_base,
    current_temperature_shift,
    get_effective_climate,
)

# Sentinel distinguishing "climate not supplied, resolve it" from "resolved to no climate".
_UNRESOLVED = object()
# Sentinel distinguishing "thumbnail URL not supplied, resolve it" from "resolved to none"
# (see resolve_area_art).
_THUMBNAIL_UNRESOLVED: object = object()

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from datetime import datetime

    from django.db.models import QuerySet
    from evennia.objects.objects import DefaultObject

    from world.areas.models import Area
    from world.checks.services import DifficultyTables
    from world.magic.models import Resonance
    from world.scenes.models import Persona
    from world.societies.models import Organization
    from world.weather.models import Climate


def _room_profile_and_chain(room: DefaultObject) -> tuple[RoomProfile | None, list[Area]]:
    """A room's RoomProfile and the areas it sits in, its own area first, then each parent.

    The chain is walked through ``Area.parent`` (``containing_areas``), which each area
    keeps once read, so a second resolve of the same room asks the database nothing
    (#5557). It holds the same areas the ``AreaClosure`` view lists as the room's area's
    ancestors. The profile is None for a room that has none, and the chain is empty for
    a profile with no area.

    Callers handle their own empty-result semantics (return default, None, or an empty
    list) based on the returned profile.
    """
    profile = room.room_profile_or_none
    if profile is None:
        return None, []
    return profile, containing_areas(profile.area)


class _Axis(NamedTuple):
    """Which value a cascade row carries: one stat, one resonance or one damage type."""

    key_type: str
    stat_key: str = ""
    resonance_id: int | None = None
    damage_type_id: int | None = None

    def holds(self, row: LocationValueOverride | LocationValueModifier) -> bool:
        if row.key_type != self.key_type:
            return False
        if self.key_type == KeyType.STAT:
            return row.stat_key == self.stat_key
        if self.key_type == KeyType.RESONANCE:
            return row.resonance_id == self.resonance_id
        return row.damage_type_id == self.damage_type_id


def _overrides_on_chain(profile: RoomProfile, areas: list[Area]) -> list[LocationValueOverride]:
    """Every override on the room and on each area it sits in, from the lists they keep."""
    rows = list(profile.cached_location_overrides)
    for area in areas:
        rows.extend(area.cached_location_overrides)
    return rows


def _modifiers_on_chain(profile: RoomProfile, areas: list[Area]) -> list[LocationValueModifier]:
    """Every modifier on the room and on each area it sits in, from the lists they keep.

    A place has one weather, its nearest area's: the weather rows of the areas beyond that
    one are left out (#6056).
    """
    rows = list(profile.cached_location_modifiers)
    hidden = _areas_past_the_weather(areas)
    for area in areas:
        rows.extend(
            row
            for row in area.cached_location_modifiers
            if area.pk not in hidden or not _is_weather_row(row)
        )
    return rows


def _areas_past_the_weather(areas: list[Area]) -> set[int]:
    """The ids of the areas in the chain above the nearest one with weather of its own."""
    for index, area in enumerate(areas):
        if area.has_own_weather:
            return {further.pk for further in areas[index + 1 :]}
    return set()


def cascade_modifiers(room: DefaultObject) -> list[LocationValueModifier]:
    """Every modifier that reaches ``room``: its own and those of each area it sits in.

    For a reader that needs the rows themselves, such as which resonances a room carries
    at all. Empty for a room with no profile. No query once the lists are read.
    """
    profile, areas = _room_profile_and_chain(room)
    if profile is None:
        return []
    return _modifiers_on_chain(profile, areas)


def _bulk_room_profiles_and_ancestors(
    rooms: Iterable[DefaultObject],
) -> tuple[dict[int, RoomProfile], dict[int, list[int]], set[int]]:
    """Bulk-resolve RoomProfiles and area ancestors for many rooms.

    Returns three values:
      - room_to_profile: room.pk -> RoomProfile (rooms without a
        profile are absent from this dict)
      - profile_to_ancestor_ids: profile.pk -> list of the ids of the
        areas the room sits in, its own area first (absent if
        profile.area is None)
      - all_ancestor_ids: union of every ancestor id, useful for
        bulk filters like Q(area_id__in=all_ancestor_ids)

    **One SQL query** for profiles, regardless of room count. RoomProfile
    is keyed by ``objectdb_id`` (its primary key IS the room pk), so we can
    fetch all profiles in a single ``filter(objectdb_id__in=...)`` instead
    of relying on the per-room reverse OneToOne accessor (which fires
    a separate query per uncached room). The areas come from the same
    parent walk the single-room readers use (``containing_areas``), so the
    two always agree and an area already read costs nothing (#5557).
    """
    rooms_list = list(rooms)
    room_pks = [r.pk for r in rooms_list]
    room_to_profile: dict[int, RoomProfile] = {}
    profile_to_ancestor_ids: dict[int, list[int]] = {}
    all_ancestor_ids: set[int] = set()
    chain_by_area_pk: dict[int, list[int]] = {}

    for profile in RoomProfile.objects.filter(objectdb_id__in=room_pks):
        room_to_profile[profile.objectdb_id] = profile
        if profile.area_id is None:
            continue
        chain = chain_by_area_pk.get(profile.area_id)
        if chain is None:
            chain = [area.pk for area in containing_areas(profile.area)]
            chain_by_area_pk[profile.area_id] = chain
        profile_to_ancestor_ids[profile.pk] = chain
        all_ancestor_ids.update(chain)

    return room_to_profile, profile_to_ancestor_ids, all_ancestor_ids


def _persona_organization_ids(persona: Persona) -> set[int]:
    """Return organization IDs this persona is a CURRENT member of.

    Current means ``left_at IS NULL AND exiled_at IS NULL``, which is what
    ``OrganizationMembership``'s own docstring and the membership serializer's
    ``is_active`` both say. An earlier version of this helper asserted the model had
    no lifecycle fields and that departures were deletes; that has not been true since
    those fields landed, so every ex-member and every exile kept the organization's
    tenancies — the key to the keep they were thrown out of (#3901).

    Read from the list the persona keeps (``cached_organization_memberships``), which a
    membership's save or delete drops.
    """
    return {
        membership.organization_id
        for membership in persona.cached_organization_memberships
        if membership.left_at is None and membership.exiled_at is None
    }


def _validate_location_kwargs(area: Area | None, room_profile: RoomProfile | None) -> None:
    """Raise ValueError unless exactly one of (area, room_profile) is set."""
    if (area is None) == (room_profile is None):
        msg = "Must pass exactly one of area or room_profile."
        raise ValueError(msg)


def _validate_holder_kwargs(persona: Persona | None, organization: Organization | None) -> None:
    """Raise ValueError unless exactly one of (persona, organization) is set.

    Used by both ownership (holder) and tenancy (tenant) helpers — both have
    the same Persona-XOR-Organization shape.
    """
    if (persona is None) == (organization is None):
        msg = "Must pass exactly one of the persona or organization holder."
        raise ValueError(msg)


def stat_bounds(stat_key: StatKey) -> tuple[int, int]:
    """The inclusive ``(minimum, maximum)`` a stat's final value is held to, from its row.

    Read once and served from memory until a row is written. Raises ``ModifierConfigError``
    when the stat has no ``LocationStatBound`` row: nothing fills in a stat's bounds.
    """
    rows = cached_table_rows(
        LocationStatBound,
        "all",
        lambda: LocationStatBound.objects.values_list("stat_key", "minimum", "maximum"),
    )
    for row_key, minimum, maximum in rows:
        if row_key == stat_key:
            return minimum, maximum
    msg = f"The location stat {str(stat_key)!r} has no LocationStatBound row."
    raise ModifierConfigError(msg)


def _clamp(value: int, stat_key: StatKey) -> int:
    low, high = stat_bounds(stat_key)
    return max(low, min(high, value))


def _resolve_cascade(
    profile: RoomProfile,
    areas: list[Area],
    axis: _Axis,
    *,
    exclude: Callable[[LocationValueModifier], bool] | None = None,
) -> tuple[int | None, int]:
    """Resolve one axis's raw cascade, unclamped (shared by effective_value/felt_exposure).

    Returns ``(override_value, modifier_sum)``: if a most-specific override applies,
    ``override_value`` is its value and ``modifier_sum`` is 0; otherwise ``override_value``
    is None and ``modifier_sum`` is the summed modifier ``current_value``s. Neither the axis
    default nor any clamp is applied here — callers add their base (axis default or climate)
    and clamp, so climate can combine with local modifiers before the 0-floor.
    """
    override_val, positive_sum, negative_sum = _cascade_parts(profile, areas, axis, exclude=exclude)
    if override_val is not None:
        return override_val, 0
    return None, positive_sum - negative_sum


def _cascade_parts(
    profile: RoomProfile,
    areas: list[Area],
    axis: _Axis,
    *,
    exclude: Callable[[LocationValueModifier], bool] | None = None,
) -> tuple[int | None, int, int]:
    """One axis's cascade, decomposed: ``(override, positive_sum, negative_sum)`` (#1514).

    ``negative_sum`` is a magnitude (>= 0). The decomposition feeds the owner
    build-HUD's pressure-vs-mitigation readout; ``_resolve_cascade`` recombines
    the parts for the plain summed read.

    ``exclude`` (#5018) drops the modifier rows it answers True for from the sum: an
    enclosure keeping the weather's rows out, or a writer reading the room without its
    own row. Overrides are never excluded (a sanctum's fixed setting beats everything).

    The rows come from the lists the room and its areas keep (``_overrides_on_chain``,
    ``_modifiers_on_chain``), so a second read of the same room asks the database nothing.
    """
    overrides = [row for row in _overrides_on_chain(profile, areas) if axis.holds(row)]
    if overrides:
        return _fold_cascade(profile, overrides, [])

    modifiers = [row for row in _modifiers_on_chain(profile, areas) if axis.holds(row)]
    if exclude is not None:
        modifiers = [row for row in modifiers if not exclude(row)]
    return _fold_cascade(profile, [], modifiers)


def _fold_cascade(
    profile: RoomProfile,
    overrides: Sequence[LocationValueOverride],
    modifiers: Iterable[LocationValueModifier],
) -> tuple[int | None, int, int]:
    """One axis's already-fetched rows folded into ``(override, positive_sum, negative_sum)``.

    The room's own override beats an area's, and the most specific area's beats the rest;
    any override ignores the modifiers. Shared by ``_cascade_parts`` (one axis, its own
    queries) and ``felt_readings`` (several axes from one fetch).
    """
    if overrides:
        room_overrides = [o for o in overrides if o.room_profile_id == profile.pk]
        if room_overrides:
            return room_overrides[0].value, 0, 0
        return min(overrides, key=lambda o: o.area.level).value, 0, 0
    positive_sum = 0
    negative_sum = 0
    for mod in modifiers:
        current = mod.current_value()
        if current >= 0:
            positive_sum += current
        else:
            negative_sum += -current
    return None, positive_sum, negative_sum


def _resolve_room_climate(profile: RoomProfile | None) -> tuple[Climate | None, int]:
    """The room's effective climate and current seasonal temperature shift (#1522).

    Returns ``(None, 0)`` when the room has no profile/area or no climate is designated
    anywhere up its hierarchy. The seasonal shift is only read when a climate exists.
    """
    if profile is None or profile.area_id is None:
        return None, 0
    climate = get_effective_climate(profile.area)
    if climate is None:
        return None, 0
    return climate, current_temperature_shift(profile.area)


def resolve_area_art(
    room_profile: RoomProfile | None,
    *,
    thumbnail_url: object = _THUMBNAIL_UNRESOLVED,
) -> str | None:
    """The room's effective art URL (#3477): thumbnail-first, then area cascade.

    A room's own ``ObjectDisplayData.thumbnail`` (an explicit per-room image) always wins
    outright. Absent that, walks the room's area upward for the nearest ``Area.art``,
    mirroring ``get_effective_climate``'s most-specific-wins convention. Returns None when
    neither the room nor any ancestor area designates art.

    ``thumbnail_url`` lets a bulk caller that has already fetched ``ObjectDisplayData``
    for many rooms (e.g. ``world.areas.builder_views._room_rows``) pass the room's
    precomputed thumbnail URL (``None`` meaning "no thumbnail") to skip this function's
    own per-room query — the query-per-call default here is fine for a single-room
    caller (e.g. the room-detail endpoint), but would be a query-in-a-loop otherwise.
    """
    if room_profile is None:
        return None
    if thumbnail_url is _THUMBNAIL_UNRESOLVED:
        display_data = (
            ObjectDisplayData.objects.filter(object_id=room_profile.objectdb_id)
            .select_related("thumbnail")
            .first()
        )
        thumbnail_url = (
            display_data.thumbnail.cloudinary_url
            if display_data is not None and display_data.thumbnail_id is not None
            else None
        )
    if thumbnail_url is not None:
        return thumbnail_url  # type: ignore[return-value]  # caller/query above verified type
    node = room_profile.area
    while node is not None:
        if node.art_id is not None:
            return node.art.cloudinary_url
        node = node.parent
    return None


def effective_value(
    room: DefaultObject,
    *,
    stat_key: StatKey | None = None,
    resonance: Resonance | None = None,
    damage_type: DamageType | None = None,
) -> int:
    """Cascade-resolve a single axis value (stat, resonance, or damage-type shelter) for a room.

    Exactly one of ``stat_key``, ``resonance``, or ``damage_type`` must be provided.

    Stats are clamped to their ``LocationStatBound`` rows and start from STAT_DEFAULTS.
    Resonance and damage-type values are not clamped and default to 0.

    Algorithm (no query once the room, its areas and their rows have been read;
    modifier ``current_value()`` is in-memory math):
      1. Resolve ``room.room_profile`` and its area. If the profile is
         missing, return the axis default (clamped for stats).
      2. Walk the area's parents (``_room_profile_and_chain``).
      3. If any ``LocationValueOverride`` for the matching axis exists on
         those areas or on the room_profile, pick the most-specific
         (room > deepest area) and return its value (clamped for stats).
      4. Otherwise sum every ``LocationValueModifier.current_value`` for
         the same scope and axis, add the axis default, clamp for stats.
    """
    provided = [stat_key is not None, resonance is not None, damage_type is not None]
    if sum(provided) != 1:
        msg = "Provide exactly one of stat_key, resonance, or damage_type."
        raise ValueError(msg)

    if stat_key is not None:
        default = STAT_DEFAULTS.get(stat_key, 0)
        axis = _Axis(KeyType.STAT, stat_key=stat_key)
    elif resonance is not None:
        default = 0
        axis = _Axis(KeyType.RESONANCE, resonance_id=resonance.pk)
    else:
        default = 0
        axis = _Axis(KeyType.DAMAGE_TYPE, damage_type_id=damage_type.pk)

    def _maybe_clamp(value: int) -> int:
        return _clamp(value, stat_key) if stat_key is not None else value

    profile, areas = _room_profile_and_chain(room)
    if profile is None:
        return _maybe_clamp(default)

    override_val, modifier_sum = _resolve_cascade(profile, areas, axis)
    if override_val is not None:
        return _maybe_clamp(override_val)
    return _maybe_clamp(default + modifier_sum)


def hazard_is_covered(room: DefaultObject, damage_type: DamageType, *, threshold: int = 1) -> bool:
    """Whether *room* grants shelter against *damage_type* (#1744).

    A hard gate, not an arithmetic resistance — this answers "does the hazard reach this
    place at all," the same kind of fact ``RoomProfile.is_outdoor`` already answers, not
    "how much damage gets through" (that stays ``ConditionResistanceModifier`` arithmetic,
    per ADR-0073). ``threshold`` lets a future caller require a stronger shelter claim than
    the default "any positive value covers"; v1 callers use the default.
    """
    return effective_value(room, damage_type=damage_type) >= threshold


def _character_position_shelter(character: DefaultObject, damage_type: DamageType) -> int:
    """Position shelter for a character, or 0 if they have no position.

    Looks up the character's current Position via ``position_of`` (existing,
    in ``world.areas.positioning.services``) and sums ``PositionShelter``
    rows for the given damage_type.
    """
    from world.areas.positioning.services import (  # noqa: PLC0415
        position_of,
        position_shelter_value,
    )

    position = position_of(character)
    if position is None:
        return 0
    return position_shelter_value(position, damage_type)


def hazard_is_covered_for(
    character: DefaultObject,
    room: DefaultObject | None,
    damage_type: DamageType,
    *,
    threshold: int = 1,
) -> bool:
    """Whether *character* in *room* is sheltered against *damage_type*.

    Composes the room-level cascade (``effective_value``) with position-level
    shelter (additive). A character at a sheltering Position (e.g. under a tent)
    is covered even when the room as a whole is not — the tent's shelter adds
    to the room's value regardless of room overrides (#1756).

    Args:
        character: the ObjectDB character whose shelter to check.
        room: the room the character is in (may be None — returns False).
        damage_type: the hazard to check shelter against.
        threshold: minimum total shelter value to count as covered (default 1).

    Returns:
        True if room cascade value + position shelter value >= threshold.
    """
    if room is None:
        return False
    room_value = effective_value(room, damage_type=damage_type)
    position_value = _character_position_shelter(character, damage_type)
    return (room_value + position_value) >= threshold


def room_enclosure(room: DefaultObject) -> RoomEnclosure:
    """The room's enclosure level (#1514); ``WALLED`` (a normal indoor room) if no profile."""
    try:
        return RoomEnclosure(room.room_profile.enclosure)
    except RoomProfile.DoesNotExist:
        return RoomEnclosure.WALLED


class _ExposureContext(NamedTuple):
    """A room's once-resolved state for felt-exposure reads (#1514, #1522).

    Built once per room by ``_exposure_context`` so multi-axis reads (``room_discomfort``,
    ``comfort_summary``) don't re-resolve the profile, climate, or enclosure per axis.
    """

    profile: RoomProfile | None
    areas: list[Area]
    climate: Climate | None
    temperature_shift: int
    sheltered_axes: frozenset[StatKey]


def _exposure_context(room: DefaultObject) -> _ExposureContext:
    """Resolve a room's profile, effective climate + seasonal shift, and sheltered axes once."""
    profile, areas = _room_profile_and_chain(room)
    climate, temperature_shift = _resolve_room_climate(profile)
    effective_enclosure = effective_enclosure_for_room(room)
    sheltered_axes = ENCLOSURE_SHELTERED_AXES.get(effective_enclosure, frozenset())
    return _ExposureContext(profile, areas, climate, temperature_shift, sheltered_axes)


class FeltReading(NamedTuple):
    """One axis as a person standing in the room feels it, before the clamp (#5018).

    ``override`` is a fixed setting (a warded sanctum) that beats everything; otherwise
    ``raw`` is the base plus every counted modifier, unclamped, so a writer can work out
    what one more row would do. ``value`` is the clamped figure ``felt_exposure`` returns.
    """

    stat_key: StatKey
    override: int | None
    raw: int

    @property
    def value(self) -> int:
        return _clamp(self.override if self.override is not None else self.raw, self.stat_key)


def _felt_reading_for_axis(
    ctx: _ExposureContext, stat_key: StatKey, *, exclude_source: str = ""
) -> FeltReading:
    """One axis's felt reading given already-resolved room/climate state (#1514, #5018).

    Folds the regional climate base (for exposure axes) into the same pre-floor sum as the
    local cascade modifiers — so a desert's HEAT base and a cooling fixture's negative HEAT
    modifier combine before the 0-floor. A warded-sanctum override still trumps both climate
    and modifiers. Non-exposure stats fall back to ``STAT_DEFAULTS`` as their base.

    A sheltered axis (``ENCLOSURE_SHELTERED_AXES``) keeps the weather out, not the room's
    own: the climate base and every ``weather:`` row drop, while builder, style, decoration,
    conjuring and GM-mark rows still count (#5018, rulings 19 and 22).
    """
    sheltered = stat_key in ctx.sheltered_axes
    base = _axis_base(ctx, stat_key)
    if ctx.profile is None:
        return FeltReading(stat_key, None, base)

    def left_out(row: LocationValueModifier) -> bool:
        if exclude_source and row.source == exclude_source:
            return True
        return sheltered and _is_weather_row(row)

    override_val, modifier_sum = _resolve_cascade(
        ctx.profile,
        ctx.areas,
        _Axis(KeyType.STAT, stat_key=stat_key),
        exclude=left_out,
    )
    return FeltReading(stat_key, override_val, base + modifier_sum)


def _axis_base(ctx: _ExposureContext, stat_key: StatKey) -> int:
    """An axis's base before modifiers: the climate's for an exposure axis the room lets the
    weather reach, else the axis default."""
    sheltered = stat_key in ctx.sheltered_axes
    if stat_key in EXPOSURE_STAT_KEYS and not (sheltered and stat_key in WEATHER_EXPOSURE_AXES):
        return climate_exposure_base(ctx.climate, stat_key, temperature_shift=ctx.temperature_shift)
    return STAT_DEFAULTS.get(stat_key, 0)


def _is_weather_row(modifier: LocationValueModifier) -> bool:
    """Whether ``modifier`` is one of the weather layer's rows, which an enclosure keeps
    out of a sheltered axis."""
    return modifier.source.startswith(WEATHER_SOURCE_PREFIX)


def felt_readings(room: DefaultObject, stat_keys: Iterable[StatKey]) -> dict[StatKey, FeltReading]:
    """The room's felt reading on each of ``stat_keys``, as ``felt_reading`` gives one (#5125).

    The room's profile, climate and enclosure are resolved once, and the overrides and
    modifiers for every axis come from the lists the room and its areas keep, so a caller
    reading several axes (every substance's room condition) asks the database nothing
    once those are read.
    """
    keys = list(dict.fromkeys(stat_keys))
    if not keys:
        return {}
    ctx = _exposure_context(room)
    if ctx.profile is None:
        return {key: FeltReading(key, None, _axis_base(ctx, key)) for key in keys}
    wanted = set(keys)
    overrides: dict[str, list[LocationValueOverride]] = {}
    for row in _overrides_on_chain(ctx.profile, ctx.areas):
        if row.key_type == KeyType.STAT and row.stat_key in wanted:
            overrides.setdefault(row.stat_key, []).append(row)
    modifiers: dict[str, list[LocationValueModifier]] = {}
    for modifier in _modifiers_on_chain(ctx.profile, ctx.areas):
        if modifier.key_type == KeyType.STAT and modifier.stat_key in wanted:
            modifiers.setdefault(modifier.stat_key, []).append(modifier)
    readings: dict[StatKey, FeltReading] = {}
    for key in keys:
        rows = modifiers.get(key, [])
        if key in ctx.sheltered_axes:
            rows = [row for row in rows if not _is_weather_row(row)]
        override_val, positive_sum, negative_sum = _fold_cascade(
            ctx.profile, overrides.get(key, []), rows
        )
        raw = _axis_base(ctx, key) + positive_sum - negative_sum
        readings[key] = FeltReading(key, override_val, raw)
    return readings


def _felt_exposure_for_axis(ctx: _ExposureContext, stat_key: StatKey) -> int:
    """One axis's felt exposure, clamped (see ``_felt_reading_for_axis``)."""
    return _felt_reading_for_axis(ctx, stat_key).value


def felt_reading(
    room: DefaultObject, *, stat_key: StatKey, exclude_source: str = ""
) -> FeltReading:
    """A room's felt reading on one axis, optionally without one source's row (#5018).

    ``exclude_source`` names a modifier ``source`` to leave out (exact match), so a writer
    that owns that row (a caster's conjuring, a GM's mark) can read the room as it would be
    without it and set its row to just what it needs.
    """
    return _felt_reading_for_axis(_exposure_context(room), stat_key, exclude_source=exclude_source)


def felt_exposure(room: DefaultObject, *, stat_key: StatKey) -> int:
    """A room's *felt* exposure on one axis, after enclosure sheltering (#1514, #1522).

    Enclosure keeps the weather out: under a roof the weather's WET rows and the climate's
    wet base read as nothing; walls do the same for WIND and for LIGHTING (#5018). A room's
    own rows still count. Temperature axes (COLD, HEAT) always seep through and are felt in
    full; insulation against them comes from fixtures/style, not enclosure. The room's
    regional climate baseline (#1522) folds into the exposure axes before the 0-floor.
    """
    return _felt_exposure_for_axis(_exposure_context(room), stat_key)


def room_discomfort(room: DefaultObject) -> int:
    """Total residual environmental discomfort at a room (#1514, #1522).

    Sums the *felt* exposure axes (``EXPOSURE_STAT_KEYS`` — COLD, HEAT, WET, WIND, DRY): each
    is the regional climate baseline (#1522) plus the local cascade (weather/style up,
    counter-fixtures down), clamped at its 0-floor (a counter zeroes its own axis but never
    goes negative or touches another), then gated by enclosure for the weather axes (a
    sheltered room feels no rain or wind). Climate and the seasonal shift are resolved once
    for the whole room. The sum is always ``>= 0``; 0 means a perfectly comfortable room.
    """
    ctx = _exposure_context(room)
    return sum(_felt_exposure_for_axis(ctx, key) for key in EXPOSURE_STAT_KEYS)


def comfort_points(room: DefaultObject) -> int:
    """A room's raw comfort points (#1514): ``amenities − felt discomfort``.

    The wide pool that maps to a 1–10 level. Amenities (luxury decorations + magical comfort,
    the ``AMENITY`` axis) push it up; felt environmental discomfort pushes it down. Per-character
    inputs (condition penalties/buffs from wounds, fatigue, chilled, protection magic) are NOT
    here — they're passed as ``comfort_offset`` to ``comfort_level`` by the consumer, since the
    room sets the environmental base and the character's conditions adjust it.
    """
    return effective_value(room, stat_key=StatKey.AMENITY) - room_discomfort(room)


def comfort_level_for_points(points: int) -> int:
    """Map raw comfort points to a 1–10 comfort level (#1514).

    Returns the highest level whose points-floor is met (``COMFORT_LEVEL_FLOORS``); below the
    lowest floor is level 1. 5 is neutral. Bands are a PLACEHOLDER author pass — the shape
    (wide, sharp, 5 = "Fine") is fixed, the exact cuts are tunable.
    """
    for floor, level in COMFORT_LEVEL_FLOORS:
        if points >= floor:
            return level
    return COMFORT_LEVEL_MIN


def comfort_level(room: DefaultObject, *, comfort_offset: int = 0) -> int:
    """A room's comfort level (1–10) for an occupant (#1514).

    ``comfort_offset`` is the occupant's net per-character comfort contribution (condition
    penalties − / buffs +), supplied by the caller (e.g. the AP-regen hook reads the character's
    active conditions). Defaults to 0 for a bare environmental read.
    """
    return comfort_level_for_points(comfort_points(room) + comfort_offset)


def ap_regen_multiplier_pct(level: int) -> int:
    """The AP-regen percentage adjustment for a comfort level (#1514) — 0 at neutral (5)."""
    return AP_REGEN_MULTIPLIER_PCT.get(level, 0)


class ComfortSummary(NamedTuple):
    """A room's comfort readout for the in-room mechanical surface (#1514).

    The desc stays the player's trusted flavour; this is the separate *mechanical* readout that
    is the actual arbiter (a player can't write away the cold). ``felt_exposures`` holds only the
    non-zero discomfort axes (after enclosure + mitigation), so the surface lists what's actually
    biting.
    """

    level: int
    points: int
    felt_exposures: dict[StatKey, int]
    amenity: int


def comfort_summary(room: DefaultObject) -> ComfortSummary:
    """Resolve a room's comfort readout (#1514): level, points, the biting exposures, amenity."""
    ctx = _exposure_context(room)
    felt = {key: _felt_exposure_for_axis(ctx, key) for key in EXPOSURE_STAT_KEYS}
    points = comfort_points(room)
    return ComfortSummary(
        level=comfort_level_for_points(points),
        points=points,
        felt_exposures={key: value for key, value in felt.items() if value},
        amenity=effective_value(room, stat_key=StatKey.AMENITY),
    )


class AxisBreakdown(NamedTuple):
    """One exposure axis decomposed for the owner build-HUD (#1514).

    ``pressure`` is what pushes the axis up (climate base + positive cascade
    contributions), ``mitigation`` what pulls it down (fixtures/style, as a
    magnitude), ``net`` the felt value after the 0-floor and enclosure gate.
    ``sheltered`` marks a weather axis the room's enclosure keeps the weather out of: the
    weather's rows and the climate base drop, the room's own rows still count (#5018).
    An authored override reports as pure pressure (it IS the value).
    """

    stat_key: StatKey
    pressure: int
    mitigation: int
    net: int
    sheltered: bool


def room_exposure_breakdown(room: DefaultObject) -> list[AxisBreakdown]:
    """Per-axis pressure/mitigation/net for a room — the build-HUD's engine (#1514).

    The gap the owner reads is ``net`` (what's still biting); the mitigation
    column shows their fixtures/style earning their keep. Matches
    ``felt_exposure`` semantics axis-for-axis (same context, same 0-floor,
    same enclosure gate).
    """
    ctx = _exposure_context(room)
    rows: list[AxisBreakdown] = []
    for stat_key in EXPOSURE_STAT_KEYS:
        base = climate_exposure_base(ctx.climate, stat_key, temperature_shift=ctx.temperature_shift)
        sheltered = stat_key in WEATHER_EXPOSURE_AXES and stat_key in ctx.sheltered_axes
        # Pressure keeps showing what the roof is blocking; ``net`` is what gets through.
        pressure = max(0, base)
        mitigation = max(0, -base)
        if ctx.profile is not None:
            override_val, positive_sum, negative_sum = _cascade_parts(
                ctx.profile,
                ctx.areas,
                _Axis(KeyType.STAT, stat_key=stat_key),
            )
            if override_val is not None:
                pressure, mitigation = max(0, override_val), 0
            else:
                pressure += positive_sum
                mitigation += negative_sum
        net = _felt_exposure_for_axis(ctx, stat_key)
        rows.append(
            AxisBreakdown(
                stat_key=stat_key,
                pressure=pressure,
                mitigation=mitigation,
                net=net,
                sheltered=sheltered,
            )
        )
    return rows


class _StatCascadeIndex(NamedTuple):
    """Pre-built lookup indexes for bulk stat resolution.

    Keyed by (profile_pk | area_pk) -> stat_key -> override/modifier(s).
    Built once per ``effective_stats_for_rooms`` call and reused for
    every (room, stat_key) pair in the pass.
    """

    overrides_by_profile: dict[int, dict[str, LocationValueOverride]]
    overrides_by_area: dict[int, dict[str, LocationValueOverride]]
    modifiers_by_profile: dict[int, dict[str, list[LocationValueModifier]]]
    modifiers_by_area: dict[int, dict[str, list[LocationValueModifier]]]


def _build_stat_cascade_index(
    overrides: list[LocationValueOverride],
    modifiers: list[LocationValueModifier],
) -> _StatCascadeIndex:
    """Build profile/area-keyed lookup indexes for stat overrides + modifiers."""
    overrides_by_profile: dict[int, dict[str, LocationValueOverride]] = {}
    overrides_by_area: dict[int, dict[str, LocationValueOverride]] = {}
    for o in overrides:
        if o.room_profile_id is not None:
            overrides_by_profile.setdefault(o.room_profile_id, {})[o.stat_key] = o
        elif o.area_id is not None:
            overrides_by_area.setdefault(o.area_id, {})[o.stat_key] = o

    modifiers_by_profile: dict[int, dict[str, list[LocationValueModifier]]] = {}
    modifiers_by_area: dict[int, dict[str, list[LocationValueModifier]]] = {}
    for m in modifiers:
        if m.room_profile_id is not None:
            modifiers_by_profile.setdefault(m.room_profile_id, {}).setdefault(
                m.stat_key, []
            ).append(m)
        elif m.area_id is not None:
            modifiers_by_area.setdefault(m.area_id, {}).setdefault(m.stat_key, []).append(m)

    return _StatCascadeIndex(
        overrides_by_profile=overrides_by_profile,
        overrides_by_area=overrides_by_area,
        modifiers_by_profile=modifiers_by_profile,
        modifiers_by_area=modifiers_by_area,
    )


def _resolve_stat_for_profile(
    profile: RoomProfile,
    stat_key: StatKey,
    ancestor_ids: list[int],
    index: _StatCascadeIndex,
    hidden: set[int],
) -> int:
    """Resolve one (profile, stat_key) from a pre-built index.

    ``hidden`` holds the areas whose weather does not reach the room
    (``_areas_past_the_weather``).

    Mirrors the singular ``effective_stat`` cascade rules: most-specific
    override wins (room beats deepest area); otherwise sum modifier
    current_values across the chain plus STAT_DEFAULTS, then clamp.
    """
    # Step 1: most-specific override (room beats deepest area)
    room_override = index.overrides_by_profile.get(profile.pk, {}).get(stat_key)
    if room_override is not None:
        return _clamp(room_override.value, stat_key)
    area_overrides = [
        index.overrides_by_area.get(area_id, {}).get(stat_key) for area_id in ancestor_ids
    ]
    area_overrides = [o for o in area_overrides if o is not None]
    if area_overrides:
        # Smaller area.level wins (BUILDING=10 most specific)
        chosen = min(area_overrides, key=lambda o: o.area.level)
        return _clamp(chosen.value, stat_key)

    # Step 2: sum modifier current_values
    total = STAT_DEFAULTS.get(stat_key, 0)
    for m in index.modifiers_by_profile.get(profile.pk, {}).get(stat_key, []):
        total += m.current_value()
    for area_id in ancestor_ids:
        for m in index.modifiers_by_area.get(area_id, {}).get(stat_key, []):
            if area_id not in hidden or not _is_weather_row(m):
                total += m.current_value()
    return _clamp(total, stat_key)


class _ResonanceCascadeIndex(NamedTuple):
    """Pre-built lookup indexes for bulk resonance resolution.

    Mirrors _StatCascadeIndex but keyed by resonance.pk (int) instead of
    stat_key (str). Resonance rows always have ``key_type=RESONANCE`` and
    ``resonance_id`` set; stat-keyed rows are filtered out at fetch time.
    """

    overrides_by_profile: dict[int, dict[int, LocationValueOverride]]
    overrides_by_area: dict[int, dict[int, LocationValueOverride]]
    modifiers_by_profile: dict[int, dict[int, list[LocationValueModifier]]]
    modifiers_by_area: dict[int, dict[int, list[LocationValueModifier]]]


def _build_resonance_cascade_index(
    overrides: list[LocationValueOverride],
    modifiers: list[LocationValueModifier],
) -> _ResonanceCascadeIndex:
    """Build profile/area-keyed lookup indexes for resonance rows."""
    overrides_by_profile: dict[int, dict[int, LocationValueOverride]] = {}
    overrides_by_area: dict[int, dict[int, LocationValueOverride]] = {}
    for o in overrides:
        if o.resonance_id is None:
            continue
        if o.room_profile_id is not None:
            overrides_by_profile.setdefault(o.room_profile_id, {})[o.resonance_id] = o
        elif o.area_id is not None:
            overrides_by_area.setdefault(o.area_id, {})[o.resonance_id] = o

    modifiers_by_profile: dict[int, dict[int, list[LocationValueModifier]]] = {}
    modifiers_by_area: dict[int, dict[int, list[LocationValueModifier]]] = {}
    for m in modifiers:
        if m.resonance_id is None:
            continue
        if m.room_profile_id is not None:
            modifiers_by_profile.setdefault(m.room_profile_id, {}).setdefault(
                m.resonance_id, []
            ).append(m)
        elif m.area_id is not None:
            modifiers_by_area.setdefault(m.area_id, {}).setdefault(m.resonance_id, []).append(m)

    return _ResonanceCascadeIndex(
        overrides_by_profile=overrides_by_profile,
        overrides_by_area=overrides_by_area,
        modifiers_by_profile=modifiers_by_profile,
        modifiers_by_area=modifiers_by_area,
    )


def _resolve_resonance_for_profile(
    profile: RoomProfile,
    resonance_id: int,
    ancestor_ids: list[int],
    index: _ResonanceCascadeIndex,
) -> int:
    """Resolve one (profile, resonance_id) from a pre-built index.

    Mirrors the singular ``effective_value`` resonance path: most-specific
    override wins (room beats deepest area); otherwise sum modifier
    current_values across the chain plus 0 default. No clamping.
    """
    room_override = index.overrides_by_profile.get(profile.pk, {}).get(resonance_id)
    if room_override is not None:
        return room_override.value
    area_overrides_raw = [
        index.overrides_by_area.get(area_id, {}).get(resonance_id) for area_id in ancestor_ids
    ]
    area_overrides = [o for o in area_overrides_raw if o is not None]
    if area_overrides:
        chosen = min(area_overrides, key=lambda o: o.area.level)
        return chosen.value

    total = 0  # resonance default
    for m in index.modifiers_by_profile.get(profile.pk, {}).get(resonance_id, []):
        total += m.current_value()
    for area_id in ancestor_ids:
        for m in index.modifiers_by_area.get(area_id, {}).get(resonance_id, []):
            total += m.current_value()
    return total


def effective_values_for_rooms(
    rooms: Iterable[DefaultObject],
    *,
    stat_keys: Iterable[StatKey] | None = None,
    resonances: Iterable[Resonance] | None = None,
) -> dict[int, dict[StatKey | Resonance, int]]:
    """Bulk-resolve cascade values across many rooms for one axis.

    Exactly one of ``stat_keys`` or ``resonances`` must be provided.

    Stat-keyed reads delegate to :func:`effective_stats_for_rooms`.
    Resonance reads share the same 3-query budget: profiles + overrides
    + modifiers, independent of room count.

    Returns: ``{room.pk: {axis_key: int}}`` where axis_key is StatKey or
    Resonance depending on which kwarg was passed. Rooms without a
    RoomProfile fall through to STAT_DEFAULTS (clamped) for stats and
    0 for resonances.
    """
    if (stat_keys is None) == (resonances is None):
        msg = "Provide exactly one of stat_keys or resonances."
        raise ValueError(msg)

    if stat_keys is not None:
        return effective_stats_for_rooms(rooms, stat_keys)  # type: ignore[return-value]

    rooms_list = list(rooms)
    resonances_list = list(resonances) if resonances is not None else []
    if not rooms_list:
        return {}
    if not resonances_list:
        return {room.pk: {} for room in rooms_list}

    resonance_ids = [r.pk for r in resonances_list]
    resonance_by_id = {r.pk: r for r in resonances_list}

    room_to_profile, profile_to_ancestor_ids, all_ancestor_ids = _bulk_room_profiles_and_ancestors(
        rooms_list
    )
    profile_pks = {p.pk for p in room_to_profile.values()}

    overrides = list(
        LocationValueOverride.objects.filter(
            key_type=KeyType.RESONANCE,
            resonance_id__in=resonance_ids,
        )
        .select_related("area")
        .filter(models.Q(room_profile_id__in=profile_pks) | models.Q(area_id__in=all_ancestor_ids))
    )
    modifiers = list(
        LocationValueModifier.objects.filter(
            key_type=KeyType.RESONANCE,
            resonance_id__in=resonance_ids,
        ).filter(models.Q(room_profile_id__in=profile_pks) | models.Q(area_id__in=all_ancestor_ids))
    )
    index = _build_resonance_cascade_index(overrides, modifiers)

    result: dict[int, dict[StatKey | Resonance, int]] = {}
    for room in rooms_list:
        profile = room_to_profile.get(room.pk)
        if profile is None:
            result[room.pk] = dict.fromkeys(resonances_list, 0)
            continue
        ancestor_ids = profile_to_ancestor_ids.get(profile.pk, [])
        result[room.pk] = {
            resonance_by_id[r_id]: _resolve_resonance_for_profile(
                profile, r_id, ancestor_ids, index
            )
            for r_id in resonance_ids
        }
    return result


def effective_stats_for_rooms(
    rooms: Iterable[DefaultObject],
    stat_keys: Iterable[StatKey],
) -> dict[int, dict[StatKey, int]]:
    """Bulk-resolve stats for many rooms in one pass.

    Returns: {room.pk: {stat_key: int}}.

    One walk of each room's areas (in memory, via
    _bulk_room_profiles_and_ancestors), one fetch of LocationValueOverride
    for those ids + room_profiles + stat_keys, one fetch of
    LocationValueModifier for the same scope, then resolves per room in
    Python.

    Rooms with no RoomProfile fall through to STAT_DEFAULTS[stat_key]
    clamped to ``stat_bounds(stat_key)`` for each requested stat_key.

    Query budget: 3 total queries regardless of room count (profiles +
    overrides + modifiers).
    """
    rooms_list = list(rooms)
    stat_keys_list = list(stat_keys)
    if not rooms_list:
        return {}
    if not stat_keys_list:
        # Rooms present but no stat keys → empty per-room dicts
        return {room.pk: {} for room in rooms_list}

    room_to_profile, profile_to_ancestor_ids, all_ancestor_ids = _bulk_room_profiles_and_ancestors(
        rooms_list
    )

    # Bulk fetch overrides matching the union of (room_profiles, ancestor_ids).
    profile_pks = {p.pk for p in room_to_profile.values()}
    overrides = list(
        LocationValueOverride.objects.filter(stat_key__in=stat_keys_list)
        .select_related("area")
        .filter(models.Q(room_profile_id__in=profile_pks) | models.Q(area_id__in=all_ancestor_ids))
    )
    modifiers = list(
        LocationValueModifier.objects.filter(stat_key__in=stat_keys_list).filter(
            models.Q(room_profile_id__in=profile_pks) | models.Q(area_id__in=all_ancestor_ids)
        )
    )
    index = _build_stat_cascade_index(overrides, modifiers)

    result: dict[int, dict[StatKey, int]] = {}
    for room in rooms_list:
        profile = room_to_profile.get(room.pk)
        if profile is None:
            result[room.pk] = {
                stat_key: _clamp(STAT_DEFAULTS.get(stat_key, 0), stat_key)
                for stat_key in stat_keys_list
            }
            continue
        ancestor_ids = profile_to_ancestor_ids.get(profile.pk, [])
        hidden = _areas_past_the_weather(containing_areas(profile.area))
        result[room.pk] = {
            stat_key: _resolve_stat_for_profile(profile, stat_key, ancestor_ids, index, hidden)
            for stat_key in stat_keys_list
        }
    return result


def effective_owner(room: DefaultObject) -> LocationOwnership | None:
    """Cascade-resolve the most-specific active owner of a room.

    Algorithm:
      1. Resolve the room's RoomProfile and its area. If profile is
         missing (or area is None), return None.
      2. Walk the area's parents (``_room_profile_and_chain``).
      3. Take the active (``ended_at IS NULL``) LocationOwnership rows the
         room and each of those areas keep (``cached_location_ownerships``).
      4. Most-specific wins: room-level beats area-level; among areas,
         smallest level wins (BUILDING=10 is most specific).

    Returns the LocationOwnership row (caller can call
    ``.get_active_target()`` for the Persona/Organization), or None
    if no active ownership exists in the chain.
    """

    profile, areas = _room_profile_and_chain(room)
    if profile is None:
        return None

    rows = [row for row in profile.cached_location_ownerships if row.ended_at is None]
    for area in areas:
        rows.extend(row for row in area.cached_location_ownerships if row.ended_at is None)
    if not rows:
        return None

    room_rows = [r for r in rows if r.room_profile_id == profile.pk]
    if room_rows:
        return room_rows[0]
    return min(rows, key=lambda r: r.area.level)


def effective_owners_for_rooms(
    rooms: Iterable[DefaultObject],
) -> dict[int, LocationOwnership | None]:
    """Bulk-resolve owners for many rooms in one pass.

    Returns: {room.pk: LocationOwnership | None}.

    One walk of each room's areas (in memory, via
    _bulk_room_profiles_and_ancestors), one fetch of active
    LocationOwnership rows for those ids + room_profiles (with
    select_related on area + holders), then most-specific-wins
    selection per room in Python.

    Query budget: 2 total queries regardless of room count (profiles +
    ownership).
    """
    rooms_list = list(rooms)
    if not rooms_list:
        return {}

    room_to_profile, profile_to_ancestor_ids, all_ancestor_ids = _bulk_room_profiles_and_ancestors(
        rooms_list
    )

    profile_pks = {p.pk for p in room_to_profile.values()}

    rows = list(
        LocationOwnership.objects.filter(ended_at__isnull=True)
        .select_related("area", "holder_persona", "holder_organization")
        .filter(models.Q(room_profile_id__in=profile_pks) | models.Q(area_id__in=all_ancestor_ids))
    )

    # Index: profile-level overrides and area-level rows
    by_room: dict[int, LocationOwnership] = {}
    by_area: dict[int, LocationOwnership] = {}
    for r in rows:
        if r.room_profile_id is not None:
            by_room[r.room_profile_id] = r
        elif r.area_id is not None:
            by_area[r.area_id] = r

    result: dict[int, LocationOwnership | None] = {}
    for room in rooms_list:
        profile = room_to_profile.get(room.pk)
        if profile is None:
            result[room.pk] = None
            continue
        # Room-level wins
        if profile.pk in by_room:
            result[room.pk] = by_room[profile.pk]
            continue
        # Among area-level rows, smallest level wins (BUILDING=10 most specific)
        ancestor_ids = profile_to_ancestor_ids.get(profile.pk, [])
        area_rows = [by_area[aid] for aid in ancestor_ids if aid in by_area]
        if area_rows:
            result[room.pk] = min(area_rows, key=lambda r: r.area.level)
        else:
            result[room.pk] = None
    return result


def effective_owner_for_area(area: Area | None) -> LocationOwnership | None:
    """Cascade-resolve the most-specific active owner of an area itself (#696).

    The area-scoped sibling of ``effective_owner`` (which resolves a room) -
    for callers that hold an Area and no room, e.g. Task 2's domain
    eligibility count. Self-first, most-specific-wins: an area's own active
    LocationOwnership row wins even when an ancestor also has one.

    Walks ``parent`` FKs directly (self-first, cycle-safe), deliberately NOT
    the ``AreaClosure`` materialized view, so this works identically on the
    SQLite fast tier - same idiom as ``area_stat_total`` above and
    ``world.justice.services._chain``.

    Returns the LocationOwnership row, or None if no active ownership row
    exists anywhere in the chain.
    """
    chain: list[Area] = []
    seen: set[int] = set()
    node = area
    while node is not None and node.pk not in seen:
        chain.append(node)
        seen.add(node.pk)
        node = node.parent
    if not chain:
        return None

    rows = LocationOwnership.objects.filter(
        ended_at__isnull=True,
        area_id__in=[a.pk for a in chain],
    ).select_related("area", "holder_persona", "holder_organization")
    by_area_id = {r.area_id: r for r in rows}

    for a in chain:
        if a.pk in by_area_id:
            return by_area_id[a.pk]
    return None


def current_tenants(room: DefaultObject) -> list[LocationTenancy]:
    """Return all currently-active tenancies that apply to a room.

    Includes:
      - Room-level tenancies where ``room_profile = this`` and active.
      - Area-level tenancies on the room's area or any area above it.

    "Active" means ``ends_at IS NULL OR ends_at > now()``. Historical
    or expired tenancies are excluded. Multiple concurrent tenancies
    are valid (married couples, roommates, communal access).

    A list, read from the rows the room and each of its areas keep
    (``cached_location_tenancies``): no query once those are read. A grant's
    end is checked against the clock on every call, so one that runs out
    between two calls is gone from the second.
    """

    profile, areas = _room_profile_and_chain(room)
    if profile is None:
        return []

    now = timezone.now()
    rows = list(profile.cached_location_tenancies)
    for area in areas:
        rows.extend(area.cached_location_tenancies)
    return [row for row in rows if row.ends_at is None or row.ends_at > now]


def tenancies_for_rooms(
    rooms: Iterable[DefaultObject],
) -> dict[int, list[LocationTenancy]]:
    """Bulk-resolve currently-active tenancies for many rooms.

    Returns: {room.pk: [LocationTenancy, ...]}.

    One walk of each room's areas (in memory, via
    _bulk_room_profiles_and_ancestors), one fetch of active
    LocationTenancy rows (with select_related on area + tenants),
    then group per room in Python.

    Returns a list per room (not a QuerySet) because grouping in
    Python after the bulk fetch precludes lazy evaluation. Rooms
    without a RoomProfile get an empty list.

    Query budget: 2 total queries regardless of room count (profiles +
    tenancy).
    """
    rooms_list = list(rooms)
    if not rooms_list:
        return {}

    room_to_profile, profile_to_ancestor_ids, all_ancestor_ids = _bulk_room_profiles_and_ancestors(
        rooms_list
    )

    profile_pks = {p.pk for p in room_to_profile.values()}

    now = timezone.now()
    rows = list(
        LocationTenancy.objects.filter(models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=now))
        .select_related("area", "tenant_persona", "tenant_organization")
        .filter(models.Q(room_profile_id__in=profile_pks) | models.Q(area_id__in=all_ancestor_ids))
    )

    # Index rows by their parent
    by_room: dict[int, list[LocationTenancy]] = {}
    by_area: dict[int, list[LocationTenancy]] = {}
    for t in rows:
        if t.room_profile_id is not None:
            by_room.setdefault(t.room_profile_id, []).append(t)
        elif t.area_id is not None:
            by_area.setdefault(t.area_id, []).append(t)

    result: dict[int, list[LocationTenancy]] = {}
    for room in rooms_list:
        profile = room_to_profile.get(room.pk)
        if profile is None:
            result[room.pk] = []
            continue
        applicable: list[LocationTenancy] = list(by_room.get(profile.pk, []))
        ancestor_ids = profile_to_ancestor_ids.get(profile.pk, [])
        for aid in ancestor_ids:
            applicable.extend(by_area.get(aid, []))
        result[room.pk] = applicable
    return result


def ownership_for(persona: Persona, room: DefaultObject) -> LocationOwnership | None:
    """Return the LocationOwnership row that gives this persona standing
    at this room, or None.

    Standing exists when:
      - The cascade-resolved owner is this persona directly, OR
      - The cascade-resolved owner is an Organization this persona is a
        current member of.

    Does not consider OrganizationMembership.rank — downstream gating
    on rank is each consumer's responsibility.

    Query budget: none once the room's rows and the persona's memberships are read.
    """
    row = effective_owner(room)
    if row is None:
        return None
    if row.holder_type == HolderType.PERSONA:
        if row.holder_persona_id == persona.pk:
            return row
        return None
    # HolderType.ORGANIZATION
    if row.holder_organization_id in _persona_organization_ids(persona):
        return row
    return None


def is_owner(persona: Persona, room: DefaultObject) -> bool:
    """True when ``ownership_for(persona, room)`` returns a row."""
    return ownership_for(persona, room) is not None


def rooms_owned_by(persona: Persona, profiles: list[RoomProfile]) -> set[int]:
    """The pks of the rooms among ``profiles`` that ``is_owner`` gives ``persona``.

    The rooms that keep no owner list yet are read together, so a page that lists a whole
    building asks once, and nothing the next time.
    """

    def load(cold: list[int]) -> list[tuple[int, LocationOwnership]]:
        rows = LocationOwnership.objects.filter(ended_at__isnull=True, room_profile_id__in=cold)
        return [(row.room_profile_id, row) for row in rows]

    fill_cold_lists(profiles, "cached_location_ownerships", load)
    return {profile.pk for profile in profiles if is_owner(persona, profile.objectdb)}


def tenancies_for(persona: Persona, room: DefaultObject) -> list[LocationTenancy]:
    """Return the currently-active tenancies that give this persona standing
    at this room.

    Includes:
      - Direct persona tenancies (tenant_persona = this persona)
      - Organization tenancies where this persona is a current member
        of the tenant_organization

    Builds on ``current_tenants(room)`` (which already filters for
    active rows and collects across the room + ancestor-area chain),
    then narrows to rows relevant to this persona.

    Query budget: none once the room's rows and the persona's memberships are read.
    """
    org_ids = _persona_organization_ids(persona)
    return [
        tenancy
        for tenancy in current_tenants(room)
        if tenancy.tenant_persona_id == persona.pk or tenancy.tenant_organization_id in org_ids
    ]


def _kinds_at_or_above(role: str) -> list[str]:
    """Every ``LocationRole`` whose rank meets or beats ``role``.

    Derived from ``LOCATION_ROLE_RANK`` rather than written out, so adding a fourth
    rung cannot leave a stale list behind. #3923 is the precedent: a hand-written copy
    of an enumerated set went stale when the set grew, granted MORE access than
    intended, and raised nothing.
    """
    threshold = LOCATION_ROLE_RANK[role]
    return [kind for kind, rank in LOCATION_ROLE_RANK.items() if rank >= threshold]


def role_at(persona: Persona | None, room: DefaultObject) -> int | None:
    """The highest rank this persona holds at this room, or ``None`` for no standing.

    Ranks are the ints in ``LOCATION_ROLE_RANK`` plus ``OWNER_RANK`` on top. Returns a
    rank rather than a ``LocationRole`` because OWNER is not a member of that enum --
    the deed is a ``LocationOwnership`` row, a different model with a different
    lifecycle (see the enum's docstring).

    Multiple concurrent grants are legal by design (a married couple, a lease holder
    plus a roommate), and a persona can hold one directly and another through an
    organization, so the answer is the MAXIMUM rung they hold, not the first one found.
    """
    if persona is None:
        return None
    if is_owner(persona, room):
        return OWNER_RANK
    ranks = [
        LOCATION_ROLE_RANK[tenancy.kind]
        for tenancy in tenancies_for(persona, room)
        if tenancy.kind in LOCATION_ROLE_RANK
    ]
    return max(ranks) if ranks else None


def has_standing(
    persona: Persona | None,
    room: DefaultObject,
    *,
    at_least: str = LocationRole.GUEST,
) -> bool:
    """Whether ``persona`` holds at least ``at_least`` at ``room`` (#3902).

    The one gate for "may this persona do a thing here". It replaced the
    ``is_owner(p, r) or is_tenant(p, r)`` spelling that used to be copied across
    eleven call sites: that expression silently started meaning "guest included" the
    moment grants gained a rung, and every one of those sites wanted a different
    answer. Naming the rung at the call site is the point.

    An owner clears every rung -- the deed outranks any grant -- so owner-only checks
    keep using ``is_owner`` directly rather than asking for a rung above TRUSTEE.
    """
    if persona is None:
        return False
    if is_owner(persona, room):
        return True
    if LOCATION_ROLE_RANK[at_least] == LOCATION_ROLE_RANK[LocationRole.GUEST]:
        # The floor: any active grant clears it, so skip building the kind filter.
        return bool(tenancies_for(persona, room))
    kinds = _kinds_at_or_above(at_least)
    return any(tenancy.kind in kinds for tenancy in tenancies_for(persona, room))


def can_grant(persona: Persona | None, room: DefaultObject, kind: str) -> bool:
    """Whether ``persona`` may hand out a grant of ``kind`` at ``room`` (#3902).

    Apostate's ruling: granting ACCESS (a guest key) is a Tenant power and granting
    TENANCY is a Trustee power. Appointing a TRUSTEE is the owner's alone: a trustee
    is "someone trusted by the owner", and trust that a trustee could pass on to a
    friend, who could pass it on again, is not the owner's trust any more. Revoking
    a trustee is owner-only for the same reason, and the two halves must agree or the
    owner ends up removing appointments they never made.
    """
    if kind == LocationRole.TRUSTEE:
        return persona is not None and is_owner(persona, room)
    needed = LocationRole.TENANT if kind == LocationRole.GUEST else LocationRole.TRUSTEE
    return has_standing(persona, room, at_least=needed)


def transfer_ownership(  # noqa: PLR0913
    *,
    area: Area | None = None,
    room_profile: RoomProfile | None = None,
    to_persona: Persona | None = None,
    to_organization: Organization | None = None,
    notes: str = "",
    transferred_at: datetime | None = None,
) -> LocationOwnership:
    """Atomically transfer (or claim) ownership of a location.

    Ends the current active LocationOwnership row (if any) and creates a
    new row with the new holder. Wrapped in transaction.atomic so the
    "no active owner" window never appears to concurrent readers.

    Handles both first-time claims (no current owner) and transfers
    (current owner ended, new owner created). The protocol is identical;
    conflating them reduces API surface.

    Caller is responsible for permission gating — substrate does not
    check authority to transfer.

    Concurrent transfers on the same parent serialize via
    ``select_for_update`` on the existing-row lookup — the losing caller
    waits for the winning transaction to commit, then re-reads the now-
    ended row and proceeds. Concurrent *claims* of a never-owned
    location still race at the INSERT step and rely on the partial-
    unique constraint to surface ``IntegrityError`` for the loser; that
    contention is rare in practice (an area is only claimed once).
    """
    _validate_location_kwargs(area, room_profile)
    _validate_holder_kwargs(to_persona, to_organization)

    parent_type = LocationParentType.AREA if area is not None else LocationParentType.ROOM
    holder_type = HolderType.PERSONA if to_persona is not None else HolderType.ORGANIZATION
    when = transferred_at if transferred_at is not None else timezone.now()

    with transaction.atomic():
        existing_qs = LocationOwnership.objects.select_for_update().filter(ended_at__isnull=True)
        if area is not None:
            existing_qs = existing_qs.filter(area=area)
        else:
            existing_qs = existing_qs.filter(room_profile=room_profile)
        existing = existing_qs.first()
        if existing is not None:
            existing.ended_at = when
            existing.save()

        ownership = LocationOwnership.objects.create(
            parent_type=parent_type,
            area=area,
            room_profile=room_profile,
            holder_type=holder_type,
            holder_persona=to_persona,
            holder_organization=to_organization,
            acquired_at=when,
            notes=notes,
        )
        # Acquire a room with no home yet → it becomes your home until you change it (#1514).
        # Area-level ownership and org owners are skipped (no single character / not a room).
        maybe_default_residence(to_persona, room_profile)
        return ownership


def grant_tenancy(  # noqa: PLR0913
    *,
    kind: str,
    area: Area | None = None,
    room_profile: RoomProfile | None = None,
    tenant_persona: Persona | None = None,
    tenant_organization: Organization | None = None,
    granted_by: Persona | None = None,
    ends_at: datetime | None = None,
    notes: str = "",
) -> LocationTenancy:
    """Create a new LocationTenancy row at rung ``kind`` (#3902).

    Multiple concurrent tenancies on the same location are valid by design — no
    conflict check. A married couple, a lease holder plus a roommate and a communal
    bunkroom are all several rows, and so is a resident who also holds a guest key
    somewhere inside the same area.

    ``kind`` is REQUIRED and has no default here even though the model has one. The
    model's default is a safety net for rows written by other paths; a caller of this
    function is deciding what to hand someone and should have to say it. The old
    signature took no rung at all, and its docstring deferred authorization to callers
    who overwhelmingly did not do it:

        Caller is responsible for permission gating (only owners should grant tenancy).

    ``granted_by`` now closes that. When it is a persona, the ladder is enforced here
    as a hard boundary: granting a GUEST needs Tenant-or-above, granting a TENANT or a
    TRUSTEE needs Trustee-or-above. When it is None the grant is a system or staff act
    — character generation's starting residence, the admin, seeds — which is a real
    case and stays allowed, but it is now spelled out at the call site rather than
    being what happens when nobody thought about it.
    """
    _validate_location_kwargs(area, room_profile)
    _validate_holder_kwargs(tenant_persona, tenant_organization)
    if kind not in LOCATION_ROLE_RANK:
        msg = f"Unknown grant kind {kind!r}."
        raise ValueError(msg)
    if granted_by is not None:
        target = room_profile.objectdb if room_profile is not None else None
        if target is None or not can_grant(granted_by, target, kind):
            msg = "You do not have the standing here to grant that."
            raise TenancyGrantNotPermitted(msg)

    parent_type = LocationParentType.AREA if area is not None else LocationParentType.ROOM
    tenant_type = HolderType.PERSONA if tenant_persona is not None else HolderType.ORGANIZATION
    tenancy = LocationTenancy.objects.create(
        parent_type=parent_type,
        area=area,
        room_profile=room_profile,
        tenant_type=tenant_type,
        tenant_persona=tenant_persona,
        tenant_organization=tenant_organization,
        kind=kind,
        granted_by=granted_by,
        ends_at=ends_at,
        notes=notes,
    )
    # Rent a room with no home yet → it becomes your home until you change it (#1514).
    # A guest key is not a claim to live somewhere, and a trustee may never have slept
    # there (#3902): the trustee chooses the room if it is their home.
    if kind == LocationRole.TENANT:
        maybe_default_residence(tenant_persona, room_profile)
    return tenancy


def _character_for_persona(persona: Persona | None) -> DefaultObject | None:
    """The character (ObjectDB) behind a persona, or None."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    if persona is None:
        return None
    try:
        return persona.character_sheet.character
    except (AttributeError, ObjectDoesNotExist):
        return None


def set_residence(*, character: DefaultObject, room: DefaultObject) -> None:
    """Set a character's primary residence (#1514).

    Reuses Evennia's ``home`` — the location ``CmdHome`` recalls to and the fall-back if the
    current room is destroyed — which is the intended dual meaning for a residence. Permission
    gating (the character has owner/tenant standing in ``room``) is the caller's concern.
    """
    from world.locations.comfort_effect import recompute_comfort_regen_modifier  # noqa: PLC0415

    character.home = room
    recompute_comfort_regen_modifier(character)  # home comfort → AP-regen modifier (#1514)


def leave_starting_city(character: DefaultObject) -> None:
    """Move ``home`` out of a city the character started in and has now left (ADR-5747).

    A Beginning may start its characters in a room of its own
    (``Beginnings.starting_room_override``), and that room is their ``home`` from approval.
    Once they stand outside that city, ``home`` becomes the room everybody else starts in, so
    that neither the command nor a rescue takes them back. The city is the nearest area around
    the room that is a Barony or larger, and all that lies in it. A room in no area, such as a
    cell, says nothing about where they are, and neither does a room they only dream of. A home
    they live in by choice (their ``current_residence``) stays.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.areas.constants import AreaLevel  # noqa: PLC0415
    from world.areas.services import containing_areas  # noqa: PLC0415
    from world.character_creation.models import Beginnings  # noqa: PLC0415
    from world.character_creation.services import (  # noqa: PLC0415
        resolve_fallback_starting_room,
    )
    from world.vitals.services import perceives_dreamside  # noqa: PLC0415

    home, room = character.home, character.location
    if home is None or room is None or home == room:
        return
    if all(row.starting_room_override_id != home.pk for row in Beginnings.objects.cached_all()):
        return
    try:
        home_area, area = home.room_profile.area, room.room_profile.area
        residence = character.sheet_data.current_residence_id
    except (AttributeError, ObjectDoesNotExist):
        return
    if area is None or residence == home.pk:
        return
    around_home = containing_areas(home_area)
    city = next((each for each in around_home if each.level >= AreaLevel.BARONY), home_area)
    if city in containing_areas(area) or perceives_dreamside(character.sheet_data):
        return
    city_center = resolve_fallback_starting_room()
    if city_center is not None and city_center != home:
        set_residence(character=character, room=cast("DefaultObject", city_center))


def _has_chosen_residence(character: DefaultObject) -> bool:
    """Whether the character has a *real* residence vs none / the system default fall-back home.

    Evennia gives every object a default ``home`` (``settings.DEFAULT_HOME``), so "no residence
    yet" is not simply ``home is None`` — it's that *or* the global default.
    """
    from django.conf import settings  # noqa: PLC0415

    home = character.home
    if home is None:
        return False
    default = settings.DEFAULT_HOME
    return default is None or f"#{home.id}" != default


def maybe_default_residence(persona: Persona | None, room_profile: RoomProfile | None) -> None:
    """Default a persona's character home to this room when it has none yet (#1514, #2036).

    Called when a persona accepts a room (tenancy/ownership). Per-character (Evennia ``home``),
    triggered by a persona grant; never overwrites a residence the player has already chosen.
    Also defaults ``CharacterSheet.current_residence`` (#2036) the same way — the first room a
    character rents or acquires becomes both their Evennia home and their declared residence,
    with zero additional player action.
    """
    if persona is None or room_profile is None:
        return
    character = _character_for_persona(persona)
    if character is not None and not _has_chosen_residence(character):
        set_residence(character=character, room=room_profile.objectdb)
    sheet = persona.character_sheet
    if sheet.current_residence_id is None:
        from world.magic.services.gain import (  # noqa: PLC0415
            set_residence as set_current_residence,
        )

        set_current_residence(sheet, room_profile)


def _grant_refusal(persona: Persona, room: DefaultObject, kind: str) -> str:
    """The player-facing reason ``can_grant`` said no, naming what they CAN do."""
    if kind == LocationRole.TRUSTEE and has_standing(persona, room, at_least=LocationRole.TRUSTEE):
        return "Only the owner can appoint a trustee."
    if kind != LocationRole.GUEST and has_standing(persona, room, at_least=LocationRole.TENANT):
        return "You can hand out a key here, but not a tenancy."
    return "You don't have the standing here to grant that."


def assign_room_tenant(  # noqa: PLR0913
    *,
    persona: Persona,
    room: DefaultObject,
    tenant_persona: Persona,
    kind: str = LocationRole.TENANT,
    ends_at: datetime | None = None,
    notes: str = "",
) -> LocationTenancy:
    """The player seam over ``grant_tenancy`` (#670, ladder #3902).

    Was owner-only. Apostate's ruling opens it by rung: a TENANT may hand out a GUEST
    key and a TRUSTEE may hand out a tenancy, while appointing a trustee stays with
    the owner. ``can_grant`` holds that comparison in one place, and ``grant_tenancy``
    re-checks it as a hard boundary because action prerequisites are the UX gate, not
    the security one.

    ``kind`` defaults to TENANT rather than to the model's GUEST: this is the seam a
    landlord uses to install a tenant, and every caller before the ladder existed
    meant exactly that. A key-giving surface passes ``LocationRole.GUEST`` explicitly.
    """
    try:
        profile = room.room_profile
    except RoomProfile.DoesNotExist as exc:
        msg = "This room can't hold tenants."
        raise RoomEditError(msg) from exc
    if not can_grant(persona, room, kind):
        raise TenancyGrantNotPermitted(_grant_refusal(persona, room, kind))
    return grant_tenancy(
        kind=kind,
        room_profile=profile,
        tenant_persona=tenant_persona,
        granted_by=persona,
        ends_at=ends_at,
        notes=notes,
    )


def end_room_tenancy(*, persona: Persona, tenancy: LocationTenancy) -> LocationTenancy:
    """End a room tenancy (#670, ladder #3902): departure, or taking back what you gave.

    Three ways this is allowed:

    1. **Departure.** The holder may always end their own grant, whatever its rung.
       Nobody is trapped in a tenancy or obliged to keep a key.
    2. **The owner ends anything.** "Controls all forms of access" is the deed's one
       reserved power, and it is the only way a system grant (``granted_by`` NULL --
       character generation, staff) or a departed granter's grant ever ends.
    3. **You take back what you handed out.** Revocation follows the chain of grants,
       not rank: the row's ``granted_by`` must be this persona, and they must still
       hold the standing to have granted it (``can_grant``), so a tenant who has since
       been evicted cannot reach back in. This is the reason ``granted_by`` exists. A
       tenant may not pull a key the owner gave, and a trustee may not evict a tenant
       the owner installed -- rank alone let both happen, and both unpick the owner's
       arrangements from inside.
    """
    room = tenancy.room_profile.objectdb if tenancy.room_profile else None
    if tenancy.tenant_persona_id == persona.pk:
        return end_tenancy(tenancy)
    if room is None:
        msg = "Only the room's owner or the tenant can end this tenancy."
        raise RoomEditError(msg)
    if is_owner(persona, room):
        return end_tenancy(tenancy)
    if tenancy.granted_by_id != persona.pk:
        msg = "You didn't grant that, so you can't take it back. Only the owner can."
        raise RoomEditError(msg)
    if not can_grant(persona, room, tenancy.kind):
        msg = "You no longer have the standing here to take that back."
        raise RoomEditError(msg)
    return end_tenancy(tenancy)


def set_primary_home(*, persona: Persona, room: DefaultObject, notes: str = "") -> LocationTenancy:
    """Designate a room the persona may live in as their home (#670, #2036).

    The Arx-1 ``addhome``: one active primary home per persona (partial unique
    constraint); drives prestige-from-dwellings. Also syncs the character-level
    residence (#1514 Evennia ``home``: recall + comfort regen) and
    ``CharacterSheet.current_residence`` (#2036) so "home" stays one concept with
    multiple consumers.

    Accepts org-derived tenant standing, not only a direct persona tenancy (#2036):
    when the persona has no direct TENANT-or-above row on this room (a guest key is not
    one, #3902) but holds that standing (composed via org membership by
    ``has_standing``), a personal tenancy is minted first. This is the only way "one
    residence per character" stays meaningful when access to the room comes from a shared
    family/org/Academy grant (multiple tenants of the same shared row can each declare
    their own home).
    ``notes`` is forwarded to the minted tenancy (e.g. authoring "may be charged rent").
    """
    try:
        profile = room.room_profile
    except RoomProfile.DoesNotExist as exc:
        msg = "That isn't a room you could live in."
        raise RoomEditError(msg) from exc
    now = timezone.now()
    tenancy = (
        LocationTenancy.objects.filter(
            tenant_persona=persona,
            room_profile=profile,
            kind__in=_kinds_at_or_above(LocationRole.TENANT),
        )
        .filter(models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=now))
        .order_by("started_at")
        .first()
    )
    if tenancy is None:
        # TENANT (#3902): a guest key is not a claim to live somewhere. The minted row
        # is a TENANT grant for the same reason -- it is the persona's own residence,
        # not a key someone handed them -- and granted_by stays None because the world
        # is minting it off existing standing rather than anyone handing it over.
        if not has_standing(persona, room, at_least=LocationRole.TENANT):
            msg = "You need standing here first. This room isn't yours to live in."
            raise RoomEditError(msg)
        tenancy = grant_tenancy(
            kind=LocationRole.TENANT,
            room_profile=profile,
            tenant_persona=persona,
            notes=notes,
        )
    with transaction.atomic():
        # Saved row by row: a raw UPDATE leaves a tenancy already in memory marked as
        # the home, and the building page reads that mark off the cached list (#5557).
        for old_home in LocationTenancy.objects.filter(
            tenant_persona=persona, is_primary_home=True
        ).exclude(pk=tenancy.pk):
            old_home.is_primary_home = False
            old_home.save(update_fields=["is_primary_home"])
        tenancy.is_primary_home = True
        tenancy.save(update_fields=["is_primary_home"])
    character = _character_for_persona(persona)
    if character is not None:
        set_residence(character=character, room=room)
    from world.magic.services.gain import set_residence as set_current_residence  # noqa: PLC0415

    set_current_residence(persona.character_sheet, tenancy.room_profile)
    from world.buildings.polish_services import (  # noqa: PLC0415
        recompute_persona_prestige_from_dwellings,
    )

    recompute_persona_prestige_from_dwellings(persona)
    return tenancy


def end_tenancy(
    tenancy: LocationTenancy,
    *,
    ended_at: datetime | None = None,
) -> LocationTenancy:
    """End a tenancy by setting ``ends_at``.

    Covers eviction AND voluntary departure — the code path is identical
    and the semantic distinction is the caller's UX concern.

    Idempotent: re-calling on an already-ended tenancy overwrites
    ``ends_at`` with the new value. The new value can be in the past
    (eviction effective immediately) or in the future (planned end of
    lease).

    Clears the tenant's declared ``current_residence`` when it is this room and nothing
    else lets them live there (#2036) — a character shouldn't keep trickling resonance
    from a room they may no longer live in. A planned end clears it now, because nothing
    runs on the day the lease is up. Evennia ``home`` (the recall-fallback
    location, #1514) is left alone — surviving eviction is existing, separate behavior
    this fold-in doesn't widen.
    """
    tenancy.ends_at = ended_at if ended_at is not None else timezone.now()
    tenancy.save()
    _maybe_clear_residence_on_tenancy_end(tenancy)
    if tenancy.tenant_persona is not None:
        from world.buildings.polish_services import (  # noqa: PLC0415
            recompute_persona_prestige_from_dwellings,
        )

        recompute_persona_prestige_from_dwellings(tenancy.tenant_persona)
    return tenancy


def _maybe_clear_residence_on_tenancy_end(tenancy: LocationTenancy) -> None:
    """Clear ``current_residence`` when ``tenancy`` was the last thing that let them live there.

    The residence is the character's, so another tenancy, a deed or an organization's grant
    that any of their personas holds on the room keeps it (#5677).
    """
    persona = tenancy.tenant_persona
    if persona is None or tenancy.room_profile_id is None:
        return
    sheet = persona.character_sheet
    if sheet.current_residence_id != tenancy.room_profile_id:
        return
    room = tenancy.room_profile.objectdb
    lives_there_as = _kinds_at_or_above(LocationRole.TENANT)
    # The ended row is skipped by key: a planned end still reads as running today.
    if any(
        is_owner(face, room)
        or any(
            other.pk != tenancy.pk and other.kind in lives_there_as
            for other in tenancies_for(face, room)
        )
        for face in sheet.personas.all()
    ):
        return
    from world.magic.services.gain import set_residence as set_current_residence  # noqa: PLC0415

    set_current_residence(sheet, None)


def ownership_history_for(
    *,
    area: Area | None = None,
    room_profile: RoomProfile | None = None,
) -> QuerySet[LocationOwnership]:
    """Return ALL LocationOwnership rows (active and ended) for a
    location, ordered by acquired_at ascending.

    No closure walk — returns only rows directly attached to this
    location. Caller passes exactly one of (area, room_profile).

    Useful for forensics, GM tooling, and audit log displays.
    """
    _validate_location_kwargs(area, room_profile)
    qs = LocationOwnership.objects.select_related("area", "holder_persona", "holder_organization")
    if area is not None:
        qs = qs.filter(area=area)
    else:
        qs = qs.filter(room_profile=room_profile)
    return qs.order_by("acquired_at", "pk")


def tenancy_history_for(
    *,
    area: Area | None = None,
    room_profile: RoomProfile | None = None,
) -> QuerySet[LocationTenancy]:
    """Return ALL LocationTenancy rows (active and ended) for a
    location, ordered by started_at ascending.

    No closure walk — returns only rows directly attached to this
    location. Caller passes exactly one of (area, room_profile).
    """
    _validate_location_kwargs(area, room_profile)
    qs = LocationTenancy.objects.select_related("area", "tenant_persona", "tenant_organization")
    if area is not None:
        qs = qs.filter(area=area)
    else:
        qs = qs.filter(room_profile=room_profile)
    return qs.order_by("started_at", "pk")


@transaction.atomic
def upsert_room_resonance_modifier(
    room_profile: RoomProfile,
    resonance: Resonance,
    *,
    source: str,
    delta: int,
) -> LocationValueModifier:
    """Get-or-create the room-level (room_profile, resonance, source) cascade row and
    add ``delta`` to its value (signed). Returns the row.

    Mechanic only — callers own any cap/floor policy. Uses select_for_update on the
    existing row so concurrent mutators serialize; SharedMemoryModel-safe save.
    """
    row = (
        LocationValueModifier.objects.select_for_update()
        .filter(
            parent_type=LocationParentType.ROOM,
            room_profile=room_profile,
            key_type=KeyType.RESONANCE,
            resonance=resonance,
            source=source,
        )
        .first()
    )
    if row is None:
        return LocationValueModifier.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=room_profile,
            key_type=KeyType.RESONANCE,
            resonance=resonance,
            value=delta,
            change_per_day=0,
            source=source,
        )
    row.value += delta
    row.save(update_fields=["value"])
    return row


def set_room_stat_modifier(
    room_profile: RoomProfile,
    stat_key: StatKey,
    *,
    source: str,
    value: int,
) -> LocationValueModifier | None:
    """Set the room-level ``(room_profile, stat_key, source)`` cascade row to ``value``.

    Unlike :func:`upsert_room_resonance_modifier` (which *adds* a signed delta),
    this *sets* an absolute magnitude — the natural shape for a source whose whole
    contribution is recomputed from current state (e.g. a room feature's
    ``level * per_level`` bonus). ``value == 0`` deletes the row, so an inactive
    source leaves no trace in the cascade. ``change_per_day`` is 0 (permanent
    while the source stands, overriding any per-stat decay default). Returns the
    row, or ``None`` when the row is cleared.
    """
    base_filter = {
        "parent_type": LocationParentType.ROOM,
        "room_profile": room_profile,
        "key_type": KeyType.STAT,
        "stat_key": stat_key,
        "source": source,
    }
    if value == 0:
        LocationValueModifier.objects.filter(**base_filter).delete()
        return None
    row = LocationValueModifier.objects.select_for_update().filter(**base_filter).first()
    if row is None:
        return LocationValueModifier.objects.create(value=value, change_per_day=0, **base_filter)
    if row.value != value:
        row.value = value
        row.save(update_fields=["value"])
    return row


def cleanup_decayed_modifiers(now: datetime | None = None) -> int:
    """Delete LocationValueModifier rows whose current_value() has
    decayed to zero.

    Iterates rows with non-zero change_per_day (zero-rate rows never
    decay), computes current_value() in Python (matching the read-side
    semantics), and deletes those whose value has crossed zero.

    Returns the count of rows deleted.

    Cheap to call from a cron or management command on any cadence —
    rows that haven't decayed yet are skipped without write traffic.

    The caller may pass ``now`` to make the sweep deterministic for
    tests; otherwise the model's current_value() defaults to
    timezone.now().

    Wrapped in transaction.atomic with select_for_update on the
    candidate iteration so concurrent ``applied_at = now()`` refreshes
    can't slip past us — the sweep serializes against modifier writes
    while it runs. Safe for daily-cadence cron; not recommended for
    high-frequency invocation.
    """
    with transaction.atomic():
        candidates = LocationValueModifier.objects.exclude(change_per_day=0).select_for_update()
        to_delete_ids: list[int] = [row.pk for row in candidates if row.current_value(now=now) == 0]
        if to_delete_ids:
            LocationValueModifier.objects.filter(pk__in=to_delete_ids).delete()
        return len(to_delete_ids)


# ---------------------------------------------------------------------------
# Owner-facing room editing (#1470) — the player room-editor MVP seam
# ---------------------------------------------------------------------------


class RoomEditError(Exception):
    """A room edit was refused; carries a player-facing ``user_message``.

    Never surface ``str(exc)`` to API responses — use ``exc.user_message``.
    """

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


class TenancyGrantNotPermitted(RoomEditError):
    """A persona tried to hand out a grant they do not have the standing to give (#3902).

    A subclass of ``RoomEditError`` so every seam that already maps that to a
    player-facing response keeps working unchanged, and so ``user_message`` stays the
    only thing that ever reaches a response body.

    Defined here, below ``RoomEditError``, and referenced from ``grant_tenancy`` further
    up the module: Python resolves the name when the function runs, not when it is
    defined, and moving ``RoomEditError`` up to satisfy declaration order would churn a
    class several other modules import.
    """


def _has_active_non_public_scene(room: DefaultObject) -> bool:
    """Whether an active, non-PUBLIC scene is running in this room.

    The inverse of the #1287 scene-privacy invariant: a publicly-listed room may
    host only PUBLIC scenes, so a room cannot be *made* public while a
    PRIVATE/EPHEMERAL scene is live in it.
    """
    from world.scenes.constants import ScenePrivacyMode  # noqa: PLC0415
    from world.scenes.models import Scene  # noqa: PLC0415

    return (
        Scene.objects.filter(location_id=room.pk, is_active=True)
        .exclude(privacy_mode=ScenePrivacyMode.PUBLIC)
        .exists()
    )


def set_room_display_data(  # noqa: PLR0913 — staff bypass adds one flag to the owner-edit surface
    *,
    room: DefaultObject,
    persona: Persona | None = None,
    name: str | None = None,
    description: str | None = None,
    is_public: bool | None = None,
    bypass_ownership: bool = False,
) -> None:
    """Owner-or-tenant-gated edit of a room's display name, description, and public listing.

    Re-checks owner-or-tenant standing as a hard boundary (the action prerequisite is the primary
    UX gate). Refuses to make a room public while a non-public scene is active in
    it. Writes name → BOTH ``ObjectDB.db_key`` and ``ObjectDisplayData.longname``
    (#3269 — ``look`` reads the key while the area path reads display data, so
    the two must stay in sync; the old longname-only write made canvas renames
    silently invisible), description → ``permanent_description`` (``%r``/``%t``
    normalized — the convention telnet input already applies, #3269), listing →
    ``RoomProfile.is_public``. Idempotent; only the provided fields are touched.

    ``persona`` is only ever consulted when ``bypass_ownership=False`` — the
    owner-facing caller always has one. ``bypass_ownership=True`` (staff
    world-builder, #2449) skips the ownership check entirely, so ``persona``
    may be omitted (``None``) there; the #1287 scene-privacy re-check still
    runs unconditionally, so staff can never force a room public over a live
    non-public scene.
    """
    from evennia_extensions.models import ObjectDisplayData  # noqa: PLC0415

    # TENANT (#3902): editing the room is "change a house", a resident's power. Staff
    # still bypass entirely via bypass_ownership.
    if not bypass_ownership and not has_standing(persona, room, at_least=LocationRole.TENANT):
        msg = "You don't own this room."
        raise RoomEditError(msg)
    if is_public is True and _has_active_non_public_scene(room):
        msg = "A non-public scene is happening here. It must end before the room can be public."
        raise RoomEditError(msg)

    if name is not None or description is not None:
        from server.conf.mush_markup import normalize_mush_markup  # noqa: PLC0415

        display, _ = ObjectDisplayData.objects.get_or_create(object=room)
        if name is not None:
            display.longname = name
            room.db_key = name
            room.save(update_fields=["db_key"])
        if description is not None:
            display.permanent_description = normalize_mush_markup(description)
        display.save()
        from world.apartments.services import note_resident_text  # noqa: PLC0415

        # An apartment bedroom its resident wrote is left alone by its template (#5819).
        if room.room_profile_or_none is not None:
            note_resident_text(room.room_profile_or_none)
    if is_public is not None:
        profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        profile.is_public = is_public
        profile.save(update_fields=["is_public"])
    # Everybody in the room sees the new words in their panel.
    room._broadcast_room_state()  # noqa: SLF001


_AREA_ANCESTOR_WALK_CAP = 10  # defensive bound on parent-chain traversal


def area_order_pressure(area: Area | None) -> int:
    """An area's CRIME total minus its ORDER total (#696 items 1 and 8); 0 for no area.

    Both totals come from ``area_stat_total``. Each point is a tenth of a level to the
    checks that read it.
    """
    from world.locations.constants import StatKey  # noqa: PLC0415

    if area is None:
        return 0
    return area_stat_total(area, StatKey.CRIME) - area_stat_total(area, StatKey.ORDER)


def area_order_difficulty(
    area: Area | None, level: int, tables: DifficultyTables | None = None
) -> int:
    """Check difficulty at ``level`` implied by an area's order versus crime (#696 items 1 and 8).

    Normal at ``level``, moved by net pressure (``area_order_pressure``), each point a tenth
    of a level, and held between Trivial and Harrowing at ``level`` (#5405). ``None`` is a
    quiet area at Normal. Read by the collection run (worst stop wins,
    ``currency.services``). A caller reading many areas passes one ``tables``. PLACEHOLDER
    tuning: a tenth of a level per point is a first guess.
    """
    from world.checks.gm_words import held_between_gm_words, normal_plus_tenths  # noqa: PLC0415
    from world.checks.services import load_difficulty_tables  # noqa: PLC0415

    tables = load_difficulty_tables() if tables is None else tables
    shifted = normal_plus_tenths(area_order_pressure(area), level, tables)
    return held_between_gm_words(shifted, level, tables)


def area_stat_total(area: Area | None, stat_key: str) -> int:
    """Summed area-level modifier rows for *stat_key* on *area* + ancestors (#2862), each
    at its value now.

    The area-scoped sibling of the per-room cascade resolve — for callers that
    hold an Area but no room (e.g. the justice pressure ladder reading
    ``StatKey.CRIME``, written by neighborhood turf control).
    """
    from world.locations.models import LocationValueModifier  # noqa: PLC0415

    total = 0
    seen = 0
    node = area
    while node is not None and seen < _AREA_ANCESTOR_WALK_CAP:
        rows = LocationValueModifier.objects.filter(area=node, stat_key=stat_key)
        total += sum(row.current_value() for row in rows)
        node = node.parent
        seen += 1
    return total
