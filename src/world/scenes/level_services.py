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
    from world.battles.constants import BattleParticipantStatus  # noqa: PLC0415
    from world.battles.models import BattleParticipant  # noqa: PLC0415
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    sheet = character.character_sheet
    if sheet is not None:
        fighter = (
            CombatParticipant.objects.filter(
                character_sheet_id=sheet.pk,
                status=ParticipantStatus.ACTIVE,
                encounter__completed_at__isnull=True,
            )
            .select_related("encounter__scene")
            .order_by("-pk")
            .first()
        )
        if fighter is not None:
            return fighter.encounter.scene
        soldier = (
            BattleParticipant.objects.filter(
                character_sheet_id=sheet.pk,
                status=BattleParticipantStatus.ACTIVE,
                battle__concluded_at__isnull=True,
            )
            .select_related("battle__scene")
            .order_by("-pk")
            .first()
        )
        if soldier is not None:
            return soldier.battle.scene
    return get_active_scene(character.location)


def level_for_character_scene(character: ObjectDB) -> int:  # noqa: OBJECTDB_PARAM - any acting body
    """The level of the scene ``character`` is playing in; 1 with no scene."""
    return scene_level(scene_for_character(character))
