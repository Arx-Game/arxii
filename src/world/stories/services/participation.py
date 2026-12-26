"""Story participation service functions."""

from __future__ import annotations

from django.db.models import Q
from evennia.objects.models import ObjectDB

from world.character_sheets.models import CharacterSheet
from world.gm.models import GMTable
from world.magic.exceptions import ProtagonismLockedError
from world.stories.constants import StoryOwner
from world.stories.models import Beat, GroupStoryProgress, Story, StoryParticipation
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
    belongs to, one ``characters_seated_for`` a group story, and everybody in a global story.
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
        and sheet in characters_seated_for(story, progress.gm_table)
    )


def characters_seated_for(story: Story, table: GMTable) -> list[CharacterSheet]:
    """The characters at ``table`` whom a Group ``story`` is about, each once.

    A character may have two faces seated. A table may also seat people for other stories, so
    a covenant's story counts only its members and those who take part in it. A war covenant is
    dissolved when its story ends, and the members it had then still count. Reading has its own
    query (``permissions.stories_of_characters``), which counts those former members only on
    the war covenant's own campaign story.
    """
    seats = table.memberships.filter(left_at__isnull=True)
    if story.covenant_id is not None:
        sworn = Q(left_at__isnull=True)
        if story.completed_at is not None:
            sworn |= Q(covenant__dissolved_at__isnull=False, left_at__gte=story.completed_at)
        members = story.covenant.memberships.filter(sworn)
        taking_part = story.participants.filter(is_active=True)
        seats = seats.filter(
            Q(persona__character_sheet__in=members.values("character_sheet"))
            | Q(persona__character_sheet__in=taking_part.values("character"))
        )
    rows = seats.select_related("persona__character_sheet").order_by("pk")
    return list(dict.fromkeys(row.persona.character_sheet for row in rows))


def may_contribute_to_beat(sheet: CharacterSheet, beat: Beat) -> bool:
    """Whether this character may add points to an aggregate ``beat`` (#5034).

    Anyone with a part in the story may. So may a character committed to this beat's open
    stakes contract, who is at risk in it and can be a guest from outside the table.
    """
    if beat.stake_activations.filter(resolved_at__isnull=True, participant_sheets=sheet).exists():
        return True
    return takes_part_in_story(sheet, beat.episode.chapter.story)
