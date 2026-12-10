"""Shared opponent-line spawner for authored encounter rosters (#3425, #3565).

Two authoring surfaces share the same "creature x count x position hint"
shape: a Beat's ``BeatOpponentLine`` rows (session prep, ``RunBeatAction``)
and a scenario ``MissionOption``'s ``MissionOptionOpponentLine`` rows (a
scenario-graph ENCOUNTER option, ``world.missions.services.encounter_option``).
``spawn_opponent_lines`` is the one spawn loop both call - a bad line (a
deleted creature template, an unresolvable position) is logged and skipped
rather than aborting every other authored line.

Position resolution is inlined here rather than reused from
``commands.utils.gm_resolution.resolve_position_by_name``: ``world`` must
never import ``commands`` (the telnet-compatibility layer), so
``_resolve_position_by_name`` runs the same query that helper wraps
(case-insensitive exact match, falling back to a unique prefix match) but
returns ``None`` on no/ambiguous match instead of raising - the caller logs
and spawns without a position rather than refusing the whole line.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from django.db import transaction

from world.scenes.action_constants import MAX_CHALLENGE_LEVEL

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.accounts.models import AccountDB

    from world.areas.positioning.models import Position
    from world.combat.models import CombatEncounter
    from world.standoffs.services.placement import OpponentLine

logger = logging.getLogger(__name__)


def _resolve_position_by_name(room: object, name: str) -> Position | None:
    """Resolve a ``Position`` by name, scoped to *room*; ``None`` on no/ambiguous match.

    Mirrors ``commands.utils.gm_resolution.resolve_position_by_name``'s query
    (case-insensitive exact match, else a unique prefix match) - but ``world``
    must not import ``commands``, so the query is re-run here rather than
    reused, and a miss returns ``None`` (logged) instead of raising.
    """
    from world.areas.positioning.models import Position as PositionModel  # noqa: PLC0415

    positions = list(PositionModel.objects.filter(room=room))
    lname = name.lower()
    for position in positions:
        if position.name.lower() == lname:
            return position
    prefix_matches = [p for p in positions if p.name.lower().startswith(lname)]
    if len(prefix_matches) == 1:
        return prefix_matches[0]
    if len(prefix_matches) > 1:
        logger.warning(
            "spawn_opponent_lines: '%s' is an ambiguous position name in room %s.", name, room
        )
        return None
    logger.warning("spawn_opponent_lines: no such position '%s' in room %s.", name, room)
    return None


def _opponent_line_position(room: object | None, name: str) -> tuple[Position | None, str]:
    if not name or room is None:
        return None, ""
    position = _resolve_position_by_name(room, name)
    if position is None:
        return None, f"position '{name}' not found; spawned without it"
    return position, ""


def spawn_opponent_lines(
    encounter: CombatEncounter,
    lines: Iterable[OpponentLine],
    *,
    acting_account: AccountDB | None = None,
    default_level: int | None = None,
) -> list[dict[str, Any]]:
    """Spawn every authored opponent line onto ``encounter``; per-line log-and-continue.

    Returns the per-line outcome dicts (``line_id``, ``creature``,
    ``opponent_id``/``success``/``message``) callers surface in their own
    result payloads. A line whose spawn fails (e.g. the encounter's scaling
    formula rejecting the template) is logged and skipped rather than
    aborting the whole roster - the mission-grant log-and-continue pattern.

    ``default_level`` (#5405) is the level a line takes when neither its named
    character nor its creature template has one (a mission's level), held at
    ``MAX_CHALLENGE_LEVEL``. Left None, such a line takes the scene's level.
    """
    from world.areas.positioning.exceptions import PositionError  # noqa: PLC0415
    from world.combat.services import (  # noqa: PLC0415
        own_opponent_level,
        spawn_from_creature_template,
    )
    from world.standoffs.services.placement import line_persona  # noqa: PLC0415

    room = encounter.room
    if default_level is not None:
        default_level = min(default_level, MAX_CHALLENGE_LEVEL)
    outcomes: list[dict[str, Any]] = []
    for line in lines:
        position, note = _opponent_line_position(room, line.position_name)
        # A named NPC line stands one opponent: the NPC itself (#4373).
        persona = line_persona(line)
        spawn_count = 1 if persona is not None else line.count
        own_level = own_opponent_level(
            sheet=persona.character_sheet if persona is not None else None,
            creature_template=line.creature_template,
        )
        level = default_level if own_level is None else None
        for _index in range(spawn_count):
            try:
                with transaction.atomic():
                    opponent = spawn_from_creature_template(
                        encounter,
                        line.creature_template,
                        position=position,
                        acting_account=acting_account,
                        line=line,
                        level=level,
                    )
            except (ValueError, PositionError) as exc:
                logger.warning(
                    "spawn_opponent_lines: failed to spawn opponent line %s (encounter %s): %s",
                    line.pk,
                    encounter.pk,
                    exc,
                )
                outcomes.append(
                    {
                        "line_id": line.pk,
                        "creature": line.creature_template.name,
                        "success": False,
                        "message": str(exc),
                    }
                )
                continue
            outcomes.append(
                {
                    "line_id": line.pk,
                    "creature": line.creature_template.name,
                    "opponent_id": opponent.pk,
                    "success": True,
                    "message": note,
                }
            )
    return outcomes
