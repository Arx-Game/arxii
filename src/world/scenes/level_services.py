"""What level a scene is played at (#5405).

A scene's level is the level a GM set on the scene, else the running story beat's target level,
else 1. A check with no target is measured from it, never from the level of whoever rolls.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.scenes.beat_selectors import running_beat_for_scene

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Scene


def scene_level(scene: Scene | None) -> int:
    """The level a GM typed on the scene, else the running beat's target level, else 1."""
    if scene is None:
        return 1
    if scene.level:
        return int(scene.level)
    beat = running_beat_for_scene(scene)
    if beat is not None and beat.target_level:
        return int(beat.target_level)
    return 1


def scene_for_character(character: ObjectDB) -> Scene | None:  # noqa: OBJECTDB_PARAM - any acting body
    """The scene ``character`` is playing in, or None.

    An active combat encounter's scene, else an active battle's scene, else the active scene
    of the room. A battle's scene has no room, so only the second lookup finds it. A body
    with no sheet can be in neither fight and goes straight to the room.
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is not None:
        # The sheet's cached ACTIVE enlistments, filtered by the fight's own state, so a
        # repeat read costs nothing (#5403).
        fighter = max(
            (
                row
                for row in sheet.cached_combat_participations
                if row.encounter.completed_at is None
            ),
            key=lambda row: row.pk,
            default=None,
        )
        if fighter is not None:
            return fighter.encounter.scene
        soldier = max(
            (row for row in sheet.cached_battle_participations if row.battle.concluded_at is None),
            key=lambda row: row.pk,
            default=None,
        )
        if soldier is not None:
            return soldier.battle.scene
    return get_active_scene(character.location)


def level_of(source: ObjectDB | None) -> int | None:  # noqa: OBJECTDB_PARAM - any acting body
    """The level ``source`` acts at, for a strength it passes along (#6100).

    Its level in the open fight where it stands as an opponent, else its sheet's level. None
    for nobody, or a body with neither: the scene's level counts then.
    """
    from world.combat.services.encounter.participant import (  # noqa: PLC0415
        open_opponent_rows,
    )

    if source is None:
        return None
    opponent = open_opponent_rows([source.pk]).order_by("-pk").first()
    if opponent is not None:
        return opponent.level
    sheet = source.character_sheet
    return (sheet.current_level or None) if sheet is not None else None


def level_for_character_scene(character: ObjectDB) -> int:  # noqa: OBJECTDB_PARAM - any acting body
    """The level of the scene ``character`` is playing in; 1 with no scene."""
    return scene_level(scene_for_character(character))
