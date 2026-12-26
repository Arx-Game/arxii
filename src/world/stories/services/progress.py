"""Scope-polymorphic helpers for looking up and advancing story progress.

CHARACTER owner uses StoryProgress (owned by CharacterSheet).
GROUP owner uses GroupStoryProgress (owned by GMTable).
GLOBAL owner uses GlobalStoryProgress (singleton per story).

All three share the same (current_episode, last_advanced_at, is_active)
shape — these helpers abstract over that.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.stories.constants import StoryOwner
from world.stories.types import StoryStatus

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.gm.models import GMTable
    from world.stories.models import (
        Episode,
        GlobalStoryProgress,
        GroupStoryProgress,
        Story,
        StoryProgress,
    )
    from world.stories.types import AnyStoryProgress


def get_active_progress_for_story(story: Story) -> AnyStoryProgress | None:
    """Return the active progress record for a story, dispatching on owner.

    Returns None if no progress record exists (e.g., GLOBAL story that
    hasn't been started yet, or no characters have begun a CHARACTER story).
    For GROUP owner, returns the first active GroupStoryProgress; if the
    story has multiple GMTables assigned, callers should query more
    specifically.
    """
    from world.stories.models import GlobalStoryProgress  # noqa: PLC0415

    match story.owner:
        case StoryOwner.CHARACTER:
            return story.progress_records.filter(is_active=True).first()
        case StoryOwner.GROUP:
            return story.group_progress_records.filter(is_active=True).first()
        case StoryOwner.GLOBAL:
            try:
                return story.global_progress
            except GlobalStoryProgress.DoesNotExist:
                return None
        case _:
            return None


def advance_progress_to_episode(
    progress: AnyStoryProgress,
    target_episode: Episode | None,
) -> None:
    """Update current_episode on whichever progress type is passed.

    All three progress models have the same (current_episode,
    last_advanced_at auto_now) shape. This wrapper keeps callers free of
    isinstance checks. A story placed on an episode starts to run here.
    """
    progress.current_episode = target_episode
    progress.save(update_fields=["current_episode", "last_advanced_at"])
    activate_running_story(progress.story)


def activate_running_story(story: Story) -> None:
    """Make an inactive story ACTIVE once it runs: it has a GM and stands on an episode (#5764).

    Called at the two moments that can complete the pair, whichever comes last: the story is
    placed on an episode (``advance_progress_to_episode``) or gets its GM
    (``tables.assign_story_to_table``). A Global story is run by staff and needs no table. A
    story that ended or was called off keeps its status.
    """
    if story.status != StoryStatus.INACTIVE:
        return
    if story.primary_table_id is None and story.owner != StoryOwner.GLOBAL:
        return
    progress = get_active_progress_for_story(story)
    if progress is None or progress.current_episode_id is None:
        return
    story.status = StoryStatus.ACTIVE
    story.save(update_fields=["status", "updated_at"])


def create_character_progress(
    *,
    story: Story,
    character_sheet: CharacterSheet,
    current_episode: Episode | None = None,
) -> StoryProgress:
    """Create a StoryProgress and immediately evaluate auto-beats.

    Catches retroactive matches — e.g., a character already has the
    required achievement when the story is created. Without the snapshot,
    the beat would stay UNSATISFIED until some unrelated trigger fires.
    """
    from world.stories.exceptions import StoryNotAssignedError  # noqa: PLC0415
    from world.stories.models import StoryProgress  # noqa: PLC0415
    from world.stories.services.beats import evaluate_auto_beats  # noqa: PLC0415

    if story.owner == StoryOwner.UNASSIGNED:
        raise StoryNotAssignedError

    progress = StoryProgress.objects.create(
        story=story,
        character_sheet=character_sheet,
        current_episode=current_episode,
    )
    evaluate_auto_beats(progress)
    return progress


def create_group_progress(
    *,
    story: Story,
    gm_table: GMTable,
    current_episode: Episode | None = None,
) -> GroupStoryProgress:
    """Create a GroupStoryProgress and immediately evaluate auto-beats.

    Mirrors create_character_progress for GROUP owner — catches retroactive
    matches where a group member already satisfies the beat when the group
    story is created (with Wave 5 ANY-member evaluation).
    """
    from world.stories.exceptions import StoryNotAssignedError  # noqa: PLC0415
    from world.stories.models import GroupStoryProgress  # noqa: PLC0415
    from world.stories.services.beats import evaluate_auto_beats  # noqa: PLC0415

    if story.owner == StoryOwner.UNASSIGNED:
        raise StoryNotAssignedError

    progress = GroupStoryProgress.objects.create(
        story=story,
        gm_table=gm_table,
        current_episode=current_episode,
    )
    evaluate_auto_beats(progress)
    return progress


def create_global_progress(
    *,
    story: Story,
    current_episode: Episode | None = None,
) -> GlobalStoryProgress:
    """Create a GlobalStoryProgress singleton and immediately evaluate auto-beats.

    A GLOBAL-owned story at WORLD scope additionally requires a CLEARED
    canon review before it may be activated (#2003) — world-touching content
    must pass staff sign-off before the metaplot moves. Raises ``StoryError``
    if the story is WORLD-tier and uncleared.
    """
    from world.societies.constants import ImpactTier, canon_review_class  # noqa: PLC0415
    from world.stories.exceptions import StoryError, StoryNotAssignedError  # noqa: PLC0415
    from world.stories.models import GlobalStoryProgress  # noqa: PLC0415
    from world.stories.services.beats import evaluate_auto_beats  # noqa: PLC0415
    from world.stories.services.canon_review import story_is_cleared  # noqa: PLC0415

    if story.owner == StoryOwner.UNASSIGNED:
        raise StoryNotAssignedError

    if canon_review_class(story.scope) == ImpactTier.WORLD and not story_is_cleared(story):
        msg = (
            f"Story {story.pk!r} is a WORLD-scope GLOBAL story without a "
            "cleared canon review; it cannot be activated until staff clears it."
        )
        raise StoryError(msg)

    progress = GlobalStoryProgress.objects.create(
        story=story,
        current_episode=current_episode,
    )
    evaluate_auto_beats(progress)
    return progress
