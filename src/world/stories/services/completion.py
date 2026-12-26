"""Story completion: the explicit staff/owner action that concludes a story.

Honest about unresolved threads — in-flight progress is FORECLOSED, not falsely
COMPLETED and never orphaned — and never blocks on absent participants.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.stories.constants import ProgressStatus, StoryOwner
from world.stories.models import (
    GlobalStoryProgress,
    GroupStoryProgress,
    Story,
    StoryProgress,
)
from world.stories.services.frontier import TERMINAL_PROGRESS_STATUSES, set_progress_status
from world.stories.types import AnyStoryProgress, StoryStatus

if TYPE_CHECKING:
    from world.gm.models import GMProfile

# Every per-run pointer model that tracks progress through a story. complete_story
# forecloses any still-active row across all three regardless of the story's owner.
_PROGRESS_MODELS = (
    (StoryProgress, StoryOwner.CHARACTER),
    (GroupStoryProgress, StoryOwner.GROUP),
    (GlobalStoryProgress, StoryOwner.GLOBAL),
)


def _unfinished_runs(
    model: type[StoryProgress | GroupStoryProgress | GlobalStoryProgress], story: Story
) -> list[AnyStoryProgress]:
    """The runs of ``story`` in ``model`` that concluding it has to foreclose.

    The running ones: ``is_active`` is False for every COMPLETED or FORECLOSED run. When none
    is running, the latest one stopped by taking the story off its table (``services.tables``).
    A run stopped before the story moved on is not this ending's.
    """
    running = list(model.objects.filter(story=story, is_active=True))
    if running:
        return running
    stopped = model.objects.filter(story=story).exclude(status__in=TERMINAL_PROGRESS_STATUSES)
    return list(stopped.order_by("-last_advanced_at", "-pk")[:1])


@transaction.atomic
def complete_story(*, story: Story) -> Story:
    """Conclude a story. Idempotent: a no-op if it is already COMPLETED.

    Sets status + completed_at, then forecloses every run of it that is left unfinished
    (``_unfinished_runs``) — the honest record that those threads ended unresolved when the
    story closed.
    """
    if story.status == StoryStatus.COMPLETED:
        return story
    story.status = StoryStatus.COMPLETED
    story.completed_at = timezone.now()
    story.save(update_fields=["status", "completed_at"])
    from world.stories.services.beats import settle_story_end_for_run  # noqa: PLC0415

    for model, owner in _PROGRESS_MODELS:
        for progress in _unfinished_runs(model, story):
            # Ending the story by hand pays each table's bulk Legend through the same one
            # function the final beat of an ending episode uses (#4599).
            settle_story_end_for_run(story=story, progress=progress, owner=owner)
            set_progress_status(progress, ProgressStatus.FORECLOSED)
    _dissolve_linked_campaigns(story)
    _credit_story_completion_reward(story)
    return story


def _credit_story_completion_reward(story: Story) -> None:
    """Credit the story's Lead GM with GM Story Reward XP for completion (#2123).

    The GM of record is ``story.primary_table.gm`` — no caller-supplied
    ``resolved_by`` parameter exists on ``complete_story`` (staff or the owner
    triggers completion; the *credited* GM is always the table's own GM, not
    the completing actor). No-ops when the story is orphaned
    (``primary_table`` is None).
    """
    from world.gm.models import GMRewardConfig  # noqa: PLC0415
    from world.stories.services.gm_rewards import credit_gm_story_reward  # noqa: PLC0415

    if story.primary_table is None:
        return
    gm = story.primary_table.gm
    config = GMRewardConfig.load()
    credit_gm_story_reward(
        resolved_by=gm,
        owner=story.owner,
        character_sheet=story.character_sheet,
        gm_table=story.primary_table,
        story=story,
        per_player_xp=config.story_completion_xp_per_player,
        event_cap=config.story_completion_xp_cap,
        label=f"story '{story.title}' completed",
    )


def _dissolve_linked_campaigns(story: Story) -> None:
    """Dissolve every still-active CAMPAIGN covenant this story's conclusion ends.

    Reuses the existing dissolve_covenant path (ends memberships + clears
    engagement). STANDING covenants are filtered out by battle_binding and so
    persist through their own stand-down lifecycle. Lazy imports keep the
    stories -> covenants dependency one-directional.
    """
    from world.covenants.constants import BattleBinding  # noqa: PLC0415
    from world.covenants.models import Covenant  # noqa: PLC0415
    from world.covenants.services import dissolve_covenant  # noqa: PLC0415

    campaigns = Covenant.objects.filter(
        campaign_story=story,
        battle_binding=BattleBinding.CAMPAIGN,
        dissolved_at__isnull=True,
    )
    for covenant in campaigns:
        dissolve_covenant(covenant=covenant)


@transaction.atomic
def resolve_foreclosed_progress(
    *,
    progress: AnyStoryProgress,
    resolved_by: GMProfile | None,
) -> AnyStoryProgress:
    """Wrap up a FORECLOSED progress record.

    Stamps ``resolved_at`` / ``resolved_by`` — an honest closure marker
    layered on the terminal FORECLOSED outcome, never a reclassification to
    COMPLETED. Idempotent: a no-op (no re-notify) if already resolved. Does
    not touch ``status`` or ``is_active``.

    ``resolved_by`` may be ``None`` when a staff user without a GMProfile
    performs the action (the closure still fires; the audit trail is carried
    by the NarrativeMessage's sender_account instead).

    Defensive programmer-error guard only: ``progress`` must be FORECLOSED.
    User-input validation (the record exists, is foreclosed, belongs to the
    resolved story) belongs in the serializer.
    """
    from world.stories.services.narrative import notify_foreclosed_resolved  # noqa: PLC0415

    if progress.status != ProgressStatus.FORECLOSED:
        msg = (
            f"Progress {progress.pk} is not FORECLOSED (status={progress.status!r}); "
            "ResolveForeclosureInputSerializer should have rejected this."
        )
        raise ValueError(msg)
    if progress.resolved_at is not None:
        return progress
    progress.resolved_at = timezone.now()
    progress.resolved_by = resolved_by
    progress.save(update_fields=["resolved_at", "resolved_by"])
    notify_foreclosed_resolved(progress=progress, resolved_by=resolved_by)
    return progress
