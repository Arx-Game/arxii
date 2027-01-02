"""Periodic weather tasks (#1522, phase-aligned #2845), registered with the ``game_clock``
scheduler.

The weather tick is checked every scheduler tick but FIRES only when the IC time-of-day phase
transitions (dawn/day/dusk/night, #2845): it rerolls the weather of each area with a climate or
a held season, and echoes one season/phase-appropriate line to each online character, from the
weather of the nearest such area, as a
``WEATHER`` narrative message (so the frontend can route it to a tab and players can squelch
it). Rolling AT the boundary means the echo always describes the phase that just began —
morning lines at dawn, night lines at nightfall — instead of landing mid-phase off a
wall-clock interval. Four transitions per IC day ≈ the old 2-real-hour cadence at the default
3x ratio, so churn is unchanged. Best-effort and quiet.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from world.areas.models import Area
from world.narrative.ambient_texture import online_occupied_rooms
from world.narrative.constants import NarrativeCategory
from world.narrative.services import send_narrative_message
from world.weather.models import RegionWeatherState
from world.weather.services import (
    clear_weather_with_no_source,
    nearest_weather,
    roll_region_weather,
    select_weather_emit,
    special_weather_for_today,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet

logger = logging.getLogger("world.weather")

WEATHER_TASK_KEY = "weather.roll"


def _echo_weather() -> None:
    """Tell each online character one line about the weather where it stands (#1522, #6056).

    The rooms come from the online players, never from a scan of the grid, and each room's
    weather is the nearest area's, so nobody is also told of the region's further up.
    """
    rooms, sheets_by_room = online_occupied_rooms()
    states = {
        state.area_id: state
        for state in RegionWeatherState.objects.select_related("area", "weather_type")
    }
    listeners: dict[int, list[CharacterSheet]] = {}
    regions: dict[int, Area] = {}
    for room_pk, room in rooms.items():
        profile = room.room_profile_or_none
        state = nearest_weather(profile.area, states) if profile is not None else None
        if state is None:
            continue
        regions[state.area_id] = state.area
        listeners.setdefault(state.area_id, []).extend(sheets_by_room.get(room_pk, []))
    for area_pk, recipients in listeners.items():
        emit = select_weather_emit(regions[area_pk])
        if emit is None or not recipients:
            continue
        send_narrative_message(
            recipients=recipients,
            body=emit.text,
            category=NarrativeCategory.WEATHER,
            ooc_note="Weather echo (#1522).",
        )


def _phase_transitioned_since_last_run() -> bool:
    """Whether the IC time-of-day phase changed since this task's last stamped run (#2845).

    Thin wrapper over the shared ``game_clock.task_registry.phase_transitioned_since_last_run``
    (extracted #2988 so the ambient-texture roll can share the exact guard shape against its
    own task key) — see that function's docstring for the full behavior.
    """
    from world.game_clock.task_registry import phase_transitioned_since_last_run  # noqa: PLC0415

    return phase_transitioned_since_last_run(WEATHER_TASK_KEY)


def roll_and_echo_weather() -> None:
    """Reroll the weather of each area that has its own, and echo it, at IC phase boundaries.

    Checked every scheduler tick; no-ops unless the time-of-day phase transitioned since
    the last run (#2845), so the roll + phase-gated echo land right as dawn/day/dusk/night
    begins. On a **feast day** (Eclipse / Moon Madness), the special weather is forced
    world-wide, overriding the normal climate-gated roll — the automation that replaces a
    GM pulling the lever. Best-effort: a region with no eligible weather or no online
    occupants simply emits nothing. Weather attaches to areas with a climate, a held season
    or a held time of day (``Area.has_own_weather``); the areas inside inherit
    via the most-specific-wins resolver.
    """
    if not _phase_transitioned_since_last_run():
        return
    special = special_weather_for_today()
    clear_weather_with_no_source()
    for region in Area.objects.exclude(climate=None, season="", phase=""):
        roll_region_weather(region, weather_type=special)
    _echo_weather()
