"""Episode resolution service for the stories system.

Public API:
    resolve_episode(*, progress, gm_notes="", resolved_by=None)
        - evaluates eligibility, selects the transition, creates an
          EpisodeResolution row, and advances progress.
    start_refusal(episode)
        - why the story cannot start on this episode, or None.
    start_story(episode)
        - places a story that stands on no episode on this one.
"""

from typing import Any, cast

from django.db import transaction

from world.gm.models import GMProfile
from world.stories.constants import ProgressStatus, StoryMaturity, StoryOwner
from world.stories.exceptions import NoEligibleTransitionError, StoryNotStartableError
from world.stories.models import Episode, EpisodeResolution, Era, Transition
from world.stories.services.progress import (
    advance_progress_to_episode,
    get_active_progress_for_story,
)
from world.stories.services.transitions import get_eligible_transitions
from world.stories.types import AnyStoryProgress, StoryStatus


def _select_transition(progress: AnyStoryProgress) -> Transition:
    """The transition that fires now: the lowest (order, pk) eligible edge.

    Zero eligible edges: a genuine frontier (no outbound transitions) resolves
    through resolve_frontier; otherwise NoEligibleTransitionError. Several
    eligible edges resolve by authored order (#3565): routing is decided when
    the episode is written, never by a GM after the players act.
    """
    eligible = get_eligible_transitions(progress)
    if not eligible:
        if not progress.current_episode.outbound_transitions.exists():
            from world.stories.services.frontier import resolve_frontier  # noqa: PLC0415

            resolve_frontier(progress)
        raise NoEligibleTransitionError
    return eligible[0]  # get_eligible_transitions orders by (order, pk)


def resolve_episode(
    *,
    progress: AnyStoryProgress,
    gm_notes: str = "",
    resolved_by: GMProfile | None = None,
) -> EpisodeResolution:
    """Resolve the current episode for a story progress record.

    Works for CHARACTER, GROUP, and GLOBAL owner progress types.

    Algorithm:
        1. Call get_eligible_transitions(progress).
           - If ProgressionRequirementNotMetError is raised, it propagates to the caller.
        2. If empty → raise NoEligibleTransitionError. Side effect: if the
           current episode has NO outbound transitions at all (a genuine
           authoring frontier), route through resolve_frontier first
           (status → WAITING_FOR_GM / RESTING). If outbound transitions
           exist but none are routable yet (a transient routing block — the
           next step is authored, just not unlocked), status stays ACTIVE
           and only the exception is raised.
        3. Otherwise the lowest (order, pk) eligible transition fires (#3565):
           routing is decided by the author, never by a GM after the fact.
        4. Atomically:
               a. Create EpisodeResolution, populating the owner-appropriate FK:
                  - CHARACTER → character_sheet
                  - GROUP     → gm_table
                  - GLOBAL    → both null
               b. Advance progress.current_episode to transition.target_episode (may be None).
           Then reconcile status: a non-PLOT target routes through
           resolve_frontier (not runnable yet); a PLOT target restores
           ACTIVE if a stale frontier status was set; a None target is
           left untouched (documented follow-up).
        5. Return the EpisodeResolution instance.
    """
    from world.stories.services.scheduling import maybe_create_session_request  # noqa: PLC0415

    selected = _select_transition(progress)

    era = Era.objects.get_active()
    episode = progress.current_episode
    owner = progress.story.owner

    resolution_kwargs: dict[str, Any] = {
        "episode": episode,
        "chosen_transition": selected,
        "resolved_by": resolved_by,
        "era": era,
        "gm_notes": gm_notes,
    }
    if owner == StoryOwner.CHARACTER:
        resolution_kwargs["character_sheet"] = progress.character_sheet
    elif owner == StoryOwner.GROUP:
        resolution_kwargs["gm_table"] = progress.gm_table
    # GLOBAL: both character_sheet and gm_table stay null.

    with transaction.atomic():
        resolution = EpisodeResolution.objects.create(**resolution_kwargs)
        advance_progress_to_episode(progress, selected.target_episode)
        # Reconcile status inside the same atomic block as the advance it
        # reconciles: if this save failed post-commit the advance would be
        # durably committed but the status left stale.
        _reconcile_status_after_advance(progress)
        maybe_create_session_request(progress)

    # Stamp GM activity (#2004) — the resolution succeeded.
    if resolved_by is not None:
        from world.gm.models import GMRewardConfig  # noqa: PLC0415
        from world.gm.services import touch_gm_activity  # noqa: PLC0415
        from world.stories.services.gm_rewards import credit_gm_story_reward  # noqa: PLC0415

        touch_gm_activity(resolved_by)

        # Credit GM Story Reward XP (#2123) — same owner-derived anchor used
        # to build resolution_kwargs above.
        reward_character_sheet = progress.character_sheet if owner == StoryOwner.CHARACTER else None
        reward_gm_table = progress.gm_table if owner == StoryOwner.GROUP else None
        config = GMRewardConfig.load()
        credit_gm_story_reward(
            resolved_by=resolved_by,
            owner=owner,
            character_sheet=reward_character_sheet,
            gm_table=reward_gm_table,
            story=progress.story,
            per_player_xp=config.episode_xp_per_player,
            event_cap=config.episode_xp_cap,
            label=f"episode '{episode.title}' resolved",
        )

    # Narrative notification — fans out a NarrativeMessage per recipient.
    from world.stories.services.narrative import notify_episode_resolution  # noqa: PLC0415

    notify_episode_resolution(resolution, progress)

    # Internal cascade: any other story's beat with STORY_AT_MILESTONE
    # referencing the advanced story should re-evaluate now. The hook is
    # idempotent and safe to call after commit.
    from world.stories.services.reactivity import on_story_advanced  # noqa: PLC0415

    on_story_advanced(progress.story)

    return resolution


def resolve_refusal(progress: AnyStoryProgress, episode: Episode) -> str | None:
    """Why ``progress`` cannot be resolved as ``episode``, or None.

    The one check the web's input serializer and the telnet action ask before
    ``resolve_episode``, which resolves whatever episode the run stands on.
    """
    if progress.current_episode_id is None:
        return "This story is not on an episode."
    if progress.current_episode_id != episode.pk:
        return f'The story is on the episode "{progress.current_episode.title}", not this one.'
    return None


def start_refusal(episode: Episode) -> str | None:
    """Why the story of ``episode`` cannot start on it, or None: ``start_story``'s one rule.

    The web's input serializer asks it first, so the page gets the sentence as a refused
    request; ``start_story`` asks it again for every caller.
    """
    story = episode.chapter.story
    progress = get_active_progress_for_story(story)
    if story.status in (StoryStatus.COMPLETED, StoryStatus.CANCELLED):
        return StoryNotStartableError.ENDED
    if progress is None or not progress.is_active:
        return StoryNotStartableError.NO_PROGRESS
    if progress.current_episode_id is not None:
        return StoryNotStartableError.UNDER_WAY
    if episode.resolutions.exists():
        return StoryNotStartableError.PLAYED
    return None


def start_story(episode: Episode) -> AnyStoryProgress:
    """Place the story of ``episode`` on it: how every kind of story starts (#5764).

    Works for CHARACTER, GROUP and GLOBAL owners. Only a story that stands on no episode is
    started; from there ``resolve_episode`` moves it on. The story becomes active in
    ``advance_progress_to_episode``, and the episode's beats are evaluated as they are when a
    run is created on an episode, which also opens the session request when one is due.

    A run that paused at the frontier stands on no episode either, so it goes on from here on
    an episode written since, and no longer waits.

    Raises ``StoryNotStartableError`` when the story ended, has no active run or is under way,
    or when the episode was already resolved (its rewards are paid once).
    """
    from world.stories.services.beats import evaluate_auto_beats  # noqa: PLC0415
    from world.stories.services.frontier import set_progress_status  # noqa: PLC0415
    from world.stories.services.reactivity import on_story_advanced  # noqa: PLC0415

    refusal = start_refusal(episode)
    if refusal is not None:
        raise StoryNotStartableError(refusal)
    story = episode.chapter.story
    progress = cast(AnyStoryProgress, get_active_progress_for_story(story))
    with transaction.atomic():
        advance_progress_to_episode(progress, episode)
        if progress.status != ProgressStatus.ACTIVE:
            set_progress_status(progress, ProgressStatus.ACTIVE)
        evaluate_auto_beats(progress)
    on_story_advanced(story)
    return progress


def _reconcile_status_after_advance(progress: AnyStoryProgress) -> None:
    """Reconcile progress.status after a successful episode advance.

    - target exists but is still being authored (PITCH/OUTLINE): the player
      cannot run it yet — route through the frontier (WAITING_FOR_GM /
      RESTING) rather than leaving status ACTIVE.
    - target exists and is PLOT: the story is genuinely moving on, so clear
      any stale frontier status left from an earlier pause. The != ACTIVE
      guard avoids a spurious write / last_advanced_at bump on a normal
      advance that was already ACTIVE.
    - target is None (null-target frontier): left untouched here (documented
      follow-up — out of scope).
    """
    if progress.current_episode is None:
        return

    from world.stories.constants import ProgressStatus  # noqa: PLC0415
    from world.stories.services.frontier import (  # noqa: PLC0415
        resolve_frontier,
        set_progress_status,
    )

    if progress.current_episode.maturity != StoryMaturity.PLOT:
        resolve_frontier(progress)
    elif progress.status != ProgressStatus.ACTIVE:
        set_progress_status(progress, ProgressStatus.ACTIVE)
