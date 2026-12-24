"""Story participation service functions."""

from __future__ import annotations

from evennia.objects.models import ObjectDB

from world.character_sheets.models import CharacterSheet
from world.magic.exceptions import ProtagonismLockedError
from world.stories.constants import StoryOwner
from world.stories.models import GroupStoryProgress, Story, StoryParticipation
from world.stories.services.progress import get_active_progress_for_story


def create_story_participation(
    story: Story,
    character: ObjectDB,
    participation_level: str,
) -> StoryParticipation:
    """Create a StoryParticipation record for a character.

    Raises:
        ProtagonismLockedError: If the character's sheet is in the terminal
            corruption stage (stage 5), blocking all protagonist-track actions.
    """

    sheet = character.character_sheet
    if sheet is None:
        msg = "Only sheet-backed characters can join stories."
        raise ValueError(msg)

    if sheet.is_protagonism_locked:
        raise ProtagonismLockedError

    return StoryParticipation.objects.create(
        story=story,
        character=sheet,
        participation_level=participation_level,
    )


def takes_part_in_story(sheet: CharacterSheet, story: Story) -> bool:
    """Whether this character has a part in ``story`` now (#5034).

    An active ``StoryParticipation`` is a part in any story. Without one, the parts are the
    ones the story log reads (``classify_story_log_viewer_role``): the character a story
    belongs to, a present member of a group story's table, and everybody in a global story.
    """
    if story.owner == StoryOwner.GLOBAL:
        return True
    if story.owner == StoryOwner.CHARACTER and story.character_sheet_id == sheet.pk:
        return True
    if story.participants.filter(character=sheet, is_active=True).exists():
        return True
    if story.owner != StoryOwner.GROUP:
        return False
    progress = get_active_progress_for_story(story)
    return (
        isinstance(progress, GroupStoryProgress)
        and progress.gm_table is not None
        and progress.gm_table.memberships.filter(
            persona__character_sheet=sheet, left_at__isnull=True
        ).exists()
    )
