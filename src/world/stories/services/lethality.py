"""Whether a story's GM marked it as non-lethal, asked of a scene, a character or a beat (#6146).

A story can kill unless its GM says otherwise (``Story.is_non_lethal``). In a non-lethal story
nobody dies and nothing pays Legend. Its stakes stay Personal, so people can still lose things.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q

from world.scenes.beat_selectors import running_beat_for_scene
from world.stories.models import Story
from world.stories.services.custody import is_death_prevented_by_story

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Scene
    from world.stories.models import Beat


def beat_is_non_lethal(beat: Beat | None) -> bool:
    """Whether ``beat`` belongs to a non-lethal story. No beat means no."""
    return beat is not None and beat.episode.chapter.story.is_non_lethal


def is_in_non_lethal_story(sheet: CharacterSheet) -> bool:
    """Whether what happens to this character now happens in a non-lethal story.

    The battle they fight in answers first, then the scene in their room. A mission they are
    running answers only where no scene does, so a mission cannot make a deadly scene safe.
    """
    for scene in _scenes_played_by(sheet):
        answer = _scene_is_non_lethal(scene)
        if answer is not None:
            return answer
    return _runs_a_non_lethal_mission(sheet)


def story_forbids_death(
    sheet: CharacterSheet,
    attacker: ObjectDB | None,  # noqa: OBJECTDB_PARAM - whoever caused the harm
) -> bool:
    """Whether a story keeps this character alive, for either reason.

    The story is non-lethal, or another story needs them (``is_death_prevented_by_story``).
    """
    return is_in_non_lethal_story(sheet) or is_death_prevented_by_story(sheet, attacker)


def _scenes_played_by(sheet: CharacterSheet) -> list[Scene]:
    """The active battle scenes this character fights in, then the active scene in their room."""
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.models import Scene  # noqa: PLC0415

    battles = Scene.objects.filter(is_active=True, battle__participants__character_sheet=sheet)
    here = get_active_scene(sheet.character.location)
    return [*battles, *([here] if here is not None else [])]


def _scene_is_non_lethal(scene: Scene) -> bool | None:
    """What the story this scene plays says, or None when it plays no story.

    The running beat's story decides. Between beats, or once a fight is over, the stories
    linked to the scene decide, and one that can kill is enough to make the scene deadly.
    """
    beat = running_beat_for_scene(scene)
    if beat is not None:
        return beat_is_non_lethal(beat)
    answers = set(
        Story.objects.filter(
            Q(chapters__episodes__episode_scenes__scene=scene)
            | Q(chapters__episodes__beats__resolving_encounters__scene=scene)
            | Q(chapters__episodes__beats__resolving_battles__scene=scene)
            | Q(battles__scene=scene)
        ).values_list("is_non_lethal", flat=True)
    )
    return all(answers) if answers else None


def _runs_a_non_lethal_mission(sheet: CharacterSheet) -> bool:
    from world.missions.constants import MissionStatus  # noqa: PLC0415
    from world.missions.models import MissionInstance  # noqa: PLC0415

    return MissionInstance.objects.filter(
        participants__character=sheet,
        status=MissionStatus.ACTIVE,
        source_beat__episode__chapter__story__is_non_lethal=True,
    ).exists()
