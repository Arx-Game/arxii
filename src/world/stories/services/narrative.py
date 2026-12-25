"""Stories → narrative integration helpers.

After a BeatCompletion or EpisodeResolution is committed, stories calls
these helpers to fan out a NarrativeMessage to the owner-appropriate
recipients. Each helper resolves recipients by story owner, composes the
message body, and delegates to world.narrative.services.send_narrative_message.

- CHARACTER owner: one recipient (the story's owning character_sheet).
- GROUP owner: all active GMTableMembership personas' character_sheets.
- GLOBAL owner: all active StoryParticipation members' sheets.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.narrative.constants import NarrativeCategory
from world.narrative.services import send_narrative_message
from world.stories.constants import StoryOwner

if TYPE_CHECKING:
    from collections.abc import Iterable

    from world.character_sheets.models import CharacterSheet
    from world.gm.models import GMProfile
    from world.stories.models import BeatCompletion, EpisodeResolution, Story
    from world.stories.types import AnyStoryProgress

_DEFAULT_BEAT_TEXT = "A beat has resolved in your story."
_DEFAULT_EPISODE_TEXT = "Your story advances to a new episode."
_DEFAULT_FORECLOSED_TEXT = (
    "A thread of your story has been closed. It ended without reaching its "
    "intended conclusion, but its part in your story is acknowledged and laid to rest."
)


def notify_beat_completion(
    completion: BeatCompletion,
    progress: AnyStoryProgress,
) -> None:
    """Fan out a NarrativeMessage for a newly-recorded BeatCompletion.

    Body defaults to the beat's player_resolution_text when set,
    otherwise a minimal fallback. Offline recipients stay queued; online
    recipients get a real-time push.
    """
    beat = completion.beat
    story = beat.episode.chapter.story
    recipients = list(_recipients_for_progress(story, progress))
    body = beat.player_resolution_text or _DEFAULT_BEAT_TEXT

    send_narrative_message(
        recipients=recipients,
        body=body,
        category=NarrativeCategory.STORY,
        related_story=story,
        related_beat_completion=completion,
    )


def notify_episode_resolution(
    resolution: EpisodeResolution,
    progress: AnyStoryProgress,
) -> None:
    """Fan out a NarrativeMessage for a newly-recorded EpisodeResolution.

    Body composes connection_type + connection_summary when a transition
    fired; falls back to the episode's summary or a generic line when
    the resolution parked at a frontier (no transition) or when the
    transition lacks narrative text.
    """
    story = progress.story
    recipients = list(_recipients_for_progress(story, progress))
    body = _render_episode_resolution_text(resolution)

    send_narrative_message(
        recipients=recipients,
        body=body,
        category=NarrativeCategory.STORY,
        related_story=story,
        related_episode_resolution=resolution,
    )


def _recipients_for_progress(
    story: Story,
    progress: AnyStoryProgress,
) -> Iterable[CharacterSheet]:
    """Yield the owner-appropriate recipient sheets for a progress record.

    CHARACTER: the story's owning character_sheet.
    GROUP: active GMTableMembership personas' character_sheets, each character once
    however many of their faces are seated (one delivery per recipient, #5849).
    GLOBAL: active StoryParticipation members' sheets.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    match story.owner:
        case StoryOwner.CHARACTER:
            if progress.character_sheet_id:
                yield progress.character_sheet
        case StoryOwner.GROUP:
            table = progress.gm_table
            memberships = table.memberships.filter(left_at__isnull=True).select_related(
                "persona__character_sheet",
            )
            yield from dict.fromkeys(
                membership.persona.character_sheet
                for membership in memberships
                if membership.persona.character_sheet_id
            )
        case StoryOwner.GLOBAL:
            participations = story.participants.filter(is_active=True).select_related(
                "character",
            )
            for participation in participations:
                try:
                    yield participation.character
                except CharacterSheet.DoesNotExist:
                    continue


def _render_episode_resolution_text(resolution: EpisodeResolution) -> str:
    """Compose a player-facing line for an episode resolution.

    When a transition fired and has a connection_summary, use that.
    When the resolution parked at a frontier (no transition) or the
    transition lacks summary text, fall back to the episode's summary.
    If neither is available, return a minimal default.
    """
    transition = resolution.chosen_transition
    if transition is not None and transition.connection_summary:
        return transition.connection_summary
    episode_summary = resolution.episode.summary
    if episode_summary:
        return episode_summary
    return _DEFAULT_EPISODE_TEXT


def notify_foreclosed_resolved(
    *,
    progress: AnyStoryProgress,
    resolved_by: GMProfile | None,
) -> None:
    """Fan out an honest closure message for a wrapped-up FORECLOSED thread.

    Body acknowledges the thread ended unresolved (never claims completion).
    ``resolved_by.account`` is the message sender (staff-sourced). Mirrors
    ``notify_episode_resolution``: reuses ``_recipients_for_progress`` for
    owner-appropriate recipients; ``related_story`` is set so mute suppression
    applies.
    """
    story = progress.story
    recipients = list(_recipients_for_progress(story, progress))
    send_narrative_message(
        recipients=recipients,
        body=_DEFAULT_FORECLOSED_TEXT,
        category=NarrativeCategory.STORY,
        related_story=story,
        sender_account=resolved_by.account if resolved_by is not None else None,
        ooc_note="Foreclosed thread wrapped up by staff.",
    )
