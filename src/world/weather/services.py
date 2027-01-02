"""Read services for the weather system (#1522).

Three concerns:

- **Climate resolution** — ``get_effective_climate`` walks the area hierarchy
  most-specific-wins (mirrors ``world.areas.services.get_effective_realm``).
- **Seasonal temperature shift** — ``current_temperature_shift`` reads the IC clock's
  month and looks up the global per-month curve.
- **Exposure decomposition** — ``climate_exposure_base`` turns a resolved climate's
  signed temperature/moisture (plus the seasonal shift) into the per-axis floored base
  that ``world.locations.services.felt_exposure`` folds into the comfort cascade.
"""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

from evennia_extensions.models import RoomProfile
from world.areas.services import containing_areas
from world.game_clock.constants import Season, TimePhase
from world.game_clock.services import (
    get_ic_now,
    get_ic_phase,
    get_ic_season,
    get_moon_phase,
)
from world.locations.constants import KeyType, LocationParentType, StatKey
from world.locations.models import LocationValueModifier
from world.weather.constants import (
    HELD_SEASON_MONTH,
    MONTH_TEMPERATURE_SHIFT,
    WEATHER_FADE_DAYS,
    WEATHER_SOURCE_PREFIX,
)
from world.weather.models import FeastDay, RegionWeatherState, WeatherEmit, WeatherType
from world.weather.types import ConditionsSummary

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from evennia.objects.objects import DefaultObject

    from world.areas.models import Area
    from world.weather.models import Climate


def _weighted_choice(items: list, weights: list[int]):
    """Pick one item by weight using the CSPRNG (avoids ruff's S311 on ``random``).

    ``secrets`` has no weighted helper, so walk the cumulative weights with one random int.
    """
    total = sum(weights)
    if total <= 0:
        return items[0]
    target = secrets.randbelow(total)
    cumulative = 0
    for item, weight in zip(items, weights, strict=True):
        cumulative += weight
        if target < cumulative:
            return item
    return items[-1]


def get_effective_climate(area: Area | None) -> Climate | None:
    """Walk up the area hierarchy to the nearest climate assignment (#1522).

    Most-specific-wins: a sub-region's own climate shadows its parent's. Returns None if
    no ancestor (or the area itself) designates a climate. Mirrors ``get_effective_realm``.
    """
    node = area
    while node is not None:
        if node.climate_id is not None:
            return node.climate
        node = node.parent
    return None


def month_temperature_shift(month: int) -> int:
    """The global temperature shift for an IC month (1–12); 0 if out of range."""
    return MONTH_TEMPERATURE_SHIFT.get(month, 0)


def get_held_season(area: Area | None) -> Season | None:
    """The season staff hold ``area`` in, from the nearest area that sets one (#6056)."""
    for node in containing_areas(area):
        if node.season:
            return Season(node.season)
    return None


def get_held_phase(area: Area | None) -> TimePhase | None:
    """The time of day staff hold ``area`` at, from the nearest area that sets one (#6267)."""
    for node in containing_areas(area):
        if node.phase:
            return TimePhase(node.phase)
    return None


def current_temperature_shift(area: Area | None = None, *, real_now: datetime | None = None) -> int:
    """The current seasonal temperature shift from the IC clock (#1522).

    Reads ``game_clock`` for the current IC month and looks up the per-month curve.
    Returns 0 when no game clock exists yet (the shift is simply absent, not an error).
    An ``area`` held in a season has that season's shift all year (#6056).
    """
    held = get_held_season(area)
    if held is not None:
        return month_temperature_shift(HELD_SEASON_MONTH[held])
    ic_now = get_ic_now(real_now=real_now)
    if ic_now is None:
        return 0
    return month_temperature_shift(ic_now.month)


def climate_exposure_base(
    climate: Climate | None,
    stat_key: StatKey,
    *,
    temperature_shift: int = 0,
) -> int:
    """A climate's contribution to one exposure axis, before local modifiers/floor (#1522).

    Decomposes the signed weights onto the floored axes, applying the seasonal shift to
    temperature first: ``temperature`` > 0 → HEAT, < 0 → COLD; ``moisture`` > 0 → WET, < 0
    → DRY. Each axis is floored at 0 (a signed weight feeds exactly one of its pair). WIND
    is never climate-driven (it comes from weather/magic), so it returns 0 here. The
    result is the per-axis *base* that the comfort cascade adds local modifiers onto
    before its own 0-floor — so a desert's HEAT base and a cooling fixture's negative HEAT
    modifier combine before flooring.
    """
    if climate is None:
        return 0
    if stat_key == StatKey.HEAT:
        return max(0, climate.temperature + temperature_shift)
    if stat_key == StatKey.COLD:
        return max(0, -(climate.temperature + temperature_shift))
    if stat_key == StatKey.WET:
        return max(0, climate.moisture)
    if stat_key == StatKey.DRY:
        return max(0, -climate.moisture)
    return 0


def _weather_modifier_source(area_pk: int) -> str:
    """The ``source`` tag for a region's weather-written cascade modifiers."""
    return f"{WEATHER_SOURCE_PREFIX}{area_pk}"


def get_effective_weather(area: Area | None) -> RegionWeatherState | None:
    """Walk up the area hierarchy to the nearest current-weather state (#1522).

    Most-specific-wins, like climate/realm. Returns None if no ancestor (or the area itself)
    holds weather, or if the nearest area with weather of its own has not rolled any yet: the
    weather beyond it has no effect there, so it is not shown either (#6056).
    """
    # Query the table rather than the cached reverse accessor: with the SharedMemoryModel
    # identity map, a queryset .delete() (clear_region_weather) doesn't evict an Area's
    # instance-cached ``weather_state``, so the accessor can return a stale, deleted row.
    states = RegionWeatherState.objects.filter(area__in=containing_areas(area))
    return nearest_weather(area, {state.area_id: state for state in states})


def nearest_weather(
    area: Area | None, states: Mapping[int, RegionWeatherState]
) -> RegionWeatherState | None:
    """``get_effective_weather`` from states already read, keyed by area id."""
    for node in containing_areas(area):
        if node.pk in states:
            return states[node.pk]
        if node.has_own_weather:
            return None
    return None


def eligible_weather_types(area: Area | None) -> list[WeatherType]:
    """Automated, active weather types whose temperature band fits the region's climate (#1522).

    A type with a ``min``/``max_temperature`` is only eligible where the region's *effective*
    climate temperature (baseline + current seasonal shift) falls within the band — so blizzards
    never roll in the tropics. Types with no bounds are always eligible. Where the area is held
    in a season or at a time of day, a type that has lines but none for it does not come (#6056,
    #6267).
    """
    climate = get_effective_climate(area)
    base = climate.temperature if climate is not None else 0
    temperature = base + current_temperature_shift(area)
    eligible: list[WeatherType] = []
    for weather_type in WeatherType.objects.filter(is_automated=True, is_active=True):
        if weather_type.min_temperature is not None and temperature < weather_type.min_temperature:
            continue
        if weather_type.max_temperature is not None and temperature > weather_type.max_temperature:
            continue
        eligible.append(weather_type)
    season, phase = get_held_season(area), get_held_phase(area)
    flags = [f"in_{season.value}"] if season else []
    flags += [f"at_{phase.value}"] if phase else []
    return _with_a_line_for(eligible, flags) if flags else eligible


def _with_a_line_for(weather_types: list[WeatherType], flags: list[str]) -> list[WeatherType]:
    """``weather_types`` without those that have lines, none of them with all of ``flags``."""
    fitting: dict[int, bool] = {}
    for type_id, *fits in WeatherEmit.objects.filter(weather_type__in=weather_types).values_list(
        "weather_type_id", *flags
    ):
        fitting[type_id] = fitting.get(type_id, False) or all(fits)
    return [weather for weather in weather_types if fitting.get(weather.pk, True)]


def apply_weather_exposure(state: RegionWeatherState) -> None:
    """Re-materialize a region's weather as decaying source-tagged cascade modifiers (#1522).

    Deletes the region's prior weather-sourced ``LocationValueModifier`` rows, then writes one per
    ``WeatherTypeExposure`` of the current type, each decaying toward zero over
    ``WEATHER_FADE_DAYS`` (so weather softens between rolls and self-clears if the cron stalls).
    They cascade to the region's rooms and stack with the climate baseline. Idempotent.
    """
    source = _weather_modifier_source(state.area_id)
    LocationValueModifier.objects.filter(source=source, area_id=state.area_id).delete()
    for exposure in state.weather_type.exposures.all():
        change_per_day = round(-exposure.value / WEATHER_FADE_DAYS) if exposure.value else 0
        LocationValueModifier.objects.create(
            parent_type=LocationParentType.AREA,
            area=state.area,
            key_type=KeyType.STAT,
            stat_key=exposure.stat_key,
            value=exposure.value,
            change_per_day=change_per_day,
            source=source,
        )
    # #2845/ADR-0180: cloud cover IS area-wide shelter. Shelter rows land on the
    # DAMAGE_TYPE axis of the same cascade, so overcast weather raises the graded
    # shade term of felt sun exposure (#2846) — and any future hazard reading the
    # shelter cascade — with no consumer-side code.
    for shelter in state.weather_type.shelters.all():
        change_per_day = round(-shelter.value / WEATHER_FADE_DAYS) if shelter.value else 0
        LocationValueModifier.objects.create(
            parent_type=LocationParentType.AREA,
            area=state.area,
            key_type=KeyType.DAMAGE_TYPE,
            damage_type=shelter.damage_type,
            value=shelter.value,
            change_per_day=change_per_day,
            source=source,
        )


def _pick_next_weather(
    current: RegionWeatherState | None,
    candidates: list[WeatherType],
) -> WeatherType:
    """Pick the next weather from the transition graph, or the global pool (#2845, ADR-0181).

    When the region currently holds a type with authored outgoing
    ``WeatherTransition`` edges, the roll draws from those edges intersected
    with the climate-eligible candidates — weather walks the graph, so shifts
    trend (clear -> overcast -> storm) rather than jump-cut. A type with no
    outgoing edges, an empty intersection (e.g. seasonal eligibility pruned
    every authored destination), or no current state falls back to the global
    ``selection_weight`` roll — sparse authoring degrades to today's behavior.
    """
    from world.weather.models import WeatherTransition  # noqa: PLC0415

    if current is not None:
        edge_weights = {
            edge.to_type_id: edge.weight
            for edge in WeatherTransition.objects.filter(from_type=current.weather_type)
        }
        reachable = [c for c in candidates if c.pk in edge_weights]
        if reachable:
            return _weighted_choice(reachable, [max(1, edge_weights[c.pk]) for c in reachable])
    return _weighted_choice(candidates, [max(1, c.selection_weight) for c in candidates])


def roll_region_weather(
    area: Area,
    *,
    weather_type: WeatherType | None = None,
) -> RegionWeatherState | None:
    """Set (or roll) a region's current weather and re-apply its exposure modifiers (#1522).

    With ``weather_type`` given, forces it (the path the special feast-day loop uses for Eclipse /
    Moon Madness). Otherwise picks a weighted-random *automated* type eligible for the region's
    climate; returns None if none are eligible (nothing changes). Updates ``RegionWeatherState``
    and rewrites the decaying weather modifiers.
    """
    if weather_type is None:
        candidates = eligible_weather_types(area)
        if not candidates:
            return None
        weather_type = _pick_next_weather(
            RegionWeatherState.objects.filter(area=area).first(), candidates
        )
    state, _ = RegionWeatherState.objects.update_or_create(
        area=area, defaults={"weather_type": weather_type}
    )
    apply_weather_exposure(state)
    return state


def clear_region_weather(area: Area) -> None:
    """Remove a region's weather state and its weather-sourced exposure modifiers (#1522)."""
    LocationValueModifier.objects.filter(
        source=_weather_modifier_source(area.pk), area_id=area.pk
    ).delete()
    RegionWeatherState.objects.filter(area=area).delete()


def select_weather_emit(
    area: Area | None,
    *,
    season: Season | None = None,
    phase: TimePhase | None = None,
) -> WeatherEmit | None:
    """Pick a weighted-random atmospheric emit for a region's current weather (#1522).

    Resolves the region's effective weather, then filters its emits to those flagged for the
    area's held season and time of day, or else the calendar's and the clock's, when not supplied.
    Returns None if there's no weather, no IC clock, or no matching emit. This is the *selection*
    seam; pushing the line to the room is a later slice.
    """
    state = get_effective_weather(area)
    if state is None:
        return None
    if season is None:
        season = get_held_season(area) or get_ic_season()
    if phase is None:
        phase = get_held_phase(area) or get_ic_phase()
    if season is None or phase is None:
        return None
    emits = list(
        state.weather_type.emits.filter(**{f"in_{season.value}": True, f"at_{phase.value}": True})
    )
    if not emits:
        return None
    return _weighted_choice(emits, [max(1, emit.weight) for emit in emits])


def _room_area(room: DefaultObject) -> Area | None:
    """The Area a room sits in, or None if it has no RoomProfile/area."""
    try:
        return room.room_profile.area
    except (RoomProfile.DoesNotExist, AttributeError):
        return None


def current_conditions(room: DefaultObject) -> ConditionsSummary:
    """IC time + the weather holding at a room, for the ``time`` command and frontend (#1522).

    Reads the IC clock (time/phase/season) and the room's effective weather (most-specific-wins);
    a time of day the area is held at beats the clock's (#6267),
    plus one season/phase-appropriate emit line. Any field is None when its source is absent (no
    game clock, or no weather designated for the location).
    """
    area = _room_area(room)
    state = get_effective_weather(area)
    emit = select_weather_emit(area) if state is not None else None
    ic_phase = get_ic_phase()
    return ConditionsSummary(
        ic_time=get_ic_now(),
        phase=ic_phase and (get_held_phase(area) or ic_phase),
        season=get_ic_season(),
        moon_phase=get_moon_phase(),
        weather_type=state.weather_type if state is not None else None,
        emit_text=emit.text if emit is not None else None,
    )


def clear_weather_with_no_source() -> None:
    """Clear the weather an area keeps from before its climate or season was taken away (#6056).

    Without this the last roll would stand over the area for good, hiding its region's.
    """
    for state in RegionWeatherState.objects.filter(
        area__climate=None, area__season="", area__phase=""
    ):
        clear_region_weather(state.area)


def special_weather_for_today(*, real_now: datetime | None = None) -> WeatherType | None:
    """The special weather forced by a feast day on the current IC date, if any (#1522).

    Reads the IC calendar (``game_clock``) and matches an active ``FeastDay`` by recurring
    ``(ic_month, ic_day)``. Returns its ``WeatherType`` (overriding the normal climate-gated roll
    world-wide that day) or None on an ordinary day / with no clock.
    """
    ic_now = get_ic_now(real_now=real_now)
    if ic_now is None:
        return None
    feast = (
        FeastDay.objects.filter(ic_month=ic_now.month, ic_day=ic_now.day, is_active=True)
        .select_related("weather_type")
        .first()
    )
    return feast.weather_type if feast is not None else None
