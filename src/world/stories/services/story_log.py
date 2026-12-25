"""Story log query + visibility filtering.

The story log is a chronological stream of BeatCompletion and
EpisodeResolution entries for a story. Visibility filtering applies
HINTED/SECRET/VISIBLE rules based on the requester's viewer role.
"""

from __future__ import annotations

from datetime import datetime

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser

from world.character_sheets.models import CharacterSheet
from world.gm.models import GMTable
from world.gm.services import played_sheet_ids
from world.stories.constants import BeatVisibility, StoryOwner
from world.stories.models import (
    BeatCompletion,
    EpisodeResolution,
    GroupStoryProgress,
    Story,
    StoryProgress,
)
from world.stories.permissions import (
    VIEWER_ROLE_LEAD_GM,
    VIEWER_ROLE_NO_ACCESS,
    VIEWER_ROLE_PLAYER,
    VIEWER_ROLE_STAFF,
)
from world.stories.services.progress import get_active_progress_for_story
from world.stories.types import (
    AnyStoryProgress,
    StoryLogBeatEntry,
    StoryLogEpisodeEntry,
)

_PRIVILEGED_ROLES = frozenset([VIEWER_ROLE_LEAD_GM, VIEWER_ROLE_STAFF])


def serialize_story_log(
    *,
    story: Story,
    progress: AnyStoryProgress | None,
    viewer_role: str,
) -> list[StoryLogBeatEntry | StoryLogEpisodeEntry]:
    """Build the chronological log entries for a story, filtered per role.

    Returns a list mixing StoryLogBeatEntry and StoryLogEpisodeEntry,
    ordered by timestamp (oldest first).

    viewer_role: "staff" | "lead_gm" | "player" | "no_access"
        "no_access" returns an empty list.
    """
    if viewer_role == VIEWER_ROLE_NO_ACCESS:
        return []

    beat_entries = _collect_beat_entries(story=story, progress=progress, viewer_role=viewer_role)
    episode_entries = _collect_episode_entries(
        story=story, progress=progress, viewer_role=viewer_role
    )

    def _sort_key(entry: StoryLogBeatEntry | StoryLogEpisodeEntry) -> datetime:
        if isinstance(entry, StoryLogBeatEntry):
            return entry.completion.recorded_at
        return entry.resolution.resolved_at

    return sorted([*beat_entries, *episode_entries], key=_sort_key)


def story_log_progress(
    story: Story, user: AbstractBaseUser | AnonymousUser
) -> AnyStoryProgress | None:
    """The run whose log ``user`` reads: the active one, else the one that ended (#5833).

    An ended story keeps its progress rows, inactive. A player reads it by the same rule as
    while it ran: a Group story takes a seat at the table of the run, so among several ended
    runs it is the latest one at a table where the player sits. With no such seat the latest
    run is returned all the same, and the seat check then refuses.
    """
    progress = get_active_progress_for_story(story)
    if progress is not None:
        return progress
    if story.owner == StoryOwner.CHARACTER:
        return story.progress_records.filter(character_sheet_id=story.character_sheet_id).first()
    if story.owner == StoryOwner.GROUP:
        runs = story.group_progress_records.order_by("-last_advanced_at", "-pk")
        seated = runs.filter(
            gm_table__memberships__persona__character_sheet_id__in=played_sheet_ids(user),
            gm_table__memberships__left_at__isnull=True,
        )
        return seated.first() or runs.first()
    return None


def _run_of(progress: AnyStoryProgress | None) -> dict[str, CharacterSheet | GMTable]:
    """The filter that keeps the rows of one run: a character's, or a table's.

    A Global run is everybody's, so it filters nothing, as a story with no run does.
    """
    if isinstance(progress, StoryProgress):
        return {"character_sheet": progress.character_sheet}
    if isinstance(progress, GroupStoryProgress):
        return {"gm_table": progress.gm_table}
    return {}


def _collect_beat_entries(
    *,
    story: Story,
    progress: AnyStoryProgress | None,
    viewer_role: str,
) -> list[StoryLogBeatEntry]:
    completions_qs = BeatCompletion.objects.filter(
        beat__episode__chapter__story=story,
    ).select_related("beat", "beat__episode", "beat__episode__chapter")

    # For players, scope to the completions of their own run.
    if viewer_role == VIEWER_ROLE_PLAYER:
        completions_qs = completions_qs.filter(**_run_of(progress))

    is_privileged = viewer_role in _PRIVILEGED_ROLES

    entries: list[StoryLogBeatEntry] = []
    for completion in completions_qs:
        beat = completion.beat

        # SECRET beats surface on completion (author-controlled vagueness).
        # For players, the player_hint is suppressed — only resolution text shows.
        if viewer_role == VIEWER_ROLE_PLAYER and beat.visibility == BeatVisibility.SECRET:
            player_hint = ""
        else:
            player_hint = beat.player_hint

        entries.append(
            StoryLogBeatEntry(
                beat=beat,
                completion=completion,
                visible_player_hint=player_hint,
                visible_player_resolution_text=beat.player_resolution_text,
                visible_internal_description=beat.internal_description if is_privileged else None,
                visible_gm_notes=completion.gm_notes if is_privileged else None,
                visible_danger_declared_after=(
                    completion.danger_declared_after if is_privileged else None
                ),
            )
        )
    return entries


def _collect_episode_entries(
    *,
    story: Story,
    progress: AnyStoryProgress | None,
    viewer_role: str,
) -> list[StoryLogEpisodeEntry]:
    resolutions_qs = EpisodeResolution.objects.filter(
        episode__chapter__story=story,
    ).select_related(
        "episode",
        "episode__chapter",
        "chosen_transition",
        "chosen_transition__target_episode",
        "chosen_transition__target_episode__chapter",
    )

    # For players, scope to the resolutions of their own run.
    if viewer_role == VIEWER_ROLE_PLAYER:
        resolutions_qs = resolutions_qs.filter(**_run_of(progress))

    is_privileged = viewer_role in _PRIVILEGED_ROLES

    return [
        StoryLogEpisodeEntry(
            resolution=resolution,
            visible_internal_notes=resolution.gm_notes if is_privileged else None,
        )
        for resolution in resolutions_qs
    ]
