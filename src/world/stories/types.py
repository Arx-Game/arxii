from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, TypedDict, Union

from django.db import models

if TYPE_CHECKING:
    from world.stories.constants import ClimaxScope
    from world.stories.models import (
        Beat,
        BeatCompletion,
        EpisodeResolution,
        GlobalStoryProgress,
        GroupStoryProgress,
        StoryProgress,
    )

AnyStoryProgress = Union["StoryProgress", "GroupStoryProgress", "GlobalStoryProgress"]


class StoryStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"


class StoryPrivacy(models.TextChoices):
    PUBLIC = "public", "Public"
    PRIVATE = "private", "Private"
    INVITE_ONLY = "invite_only", "Invite Only"


class ParticipationLevel(models.TextChoices):
    CRITICAL = (
        "critical",
        "Critical",
    )  # Character's participation is essential to the story
    IMPORTANT = (
        "important",
        "Important",
    )  # Character has significant role but story can continue without them
    OPTIONAL = "optional", "Optional"  # Character can drop in/out without major impact


class ConnectionType(models.TextChoices):
    THEREFORE = "therefore", "Therefore"
    BUT = "but", "But"


@dataclass
class StoryStatusSummary:
    """Structured status of a story's current episode, for dashboard consumption.

    Callers render their own presentation (player dashboard, GM queue,
    staff workload) from this structure — the service does not return
    rendered strings.
    """

    status: str  # StoryEpisodeStatus value
    chapter_order: int | None
    chapter_title: str | None
    episode_order: int | None
    episode_title: str | None
    open_session_request_id: int | None
    scheduled_event_id: int | None
    scheduled_real_time: datetime | None


@dataclass
class SceneConnection:
    """Represents how one scene connects to another using 'but'/'therefore' logic"""

    from_scene_id: int
    to_scene_id: int
    connection_type: str  # 'therefore' or 'but'
    summary: str  # Brief explanation of how they connect


@dataclass
class EpisodeSummary:
    """Summary of an episode's narrative beats and consequences"""

    episode_id: int
    summary: str
    consequences: list[str]
    next_episode_setup: str | None


@dataclass
class StoryLogBeatEntry:
    """One beat-completion entry in a story log.

    Carries the Beat and its BeatCompletion model instances directly so
    consumers can walk FKs as needed. The visibility-filtered text fields
    are pre-computed by serialize_story_log based on the viewer role:
    - Player viewer: visible_internal_description is None;
      visible_player_hint is empty for SECRET beats (still active)
      but visible_player_resolution_text is populated on completion.
    - Lead GM / Staff: all fields populated from the underlying models.
    """

    beat: Beat
    completion: BeatCompletion

    # Pre-filtered text the serializer will surface. These are NOT
    # denormalized copies of model fields — they are the post-filtering
    # view tailored to the requester's role.
    visible_player_hint: str
    visible_player_resolution_text: str
    visible_internal_description: str | None  # None hides it for player viewers
    visible_gm_notes: str | None  # None hides it for player viewers
    visible_danger_declared_after: str | None = None  # None hides it for player viewers


@dataclass
class StoryLogEpisodeEntry:
    """One episode-resolution entry in a story log.

    Carries the EpisodeResolution model instance directly; consumers walk
    FKs (resolution.episode, resolution.chosen_transition, etc.) rather
    than reading denormalized copies from this dataclass.
    """

    resolution: EpisodeResolution

    # Pre-filtered field: GM notes hidden from player viewers
    visible_internal_notes: str | None


# ---------------------------------------------------------------------------
# Dashboard / GM-queue wire shapes
#
# These TypedDicts pin the exact JSON object shapes the Wave 10 dashboard
# APIViews (MyActiveStoriesView / GMQueueView / StaffWorkloadView) emit.
# They are wire-serialisation records (the only sanctioned dict use per
# CLAUDE.md "Avoid Dict Returns"), so the producing helpers return these
# instead of ``dict[str, Any]``. Field types mirror the literals built in
# ``views.py`` one-for-one; changing a literal must change the matching
# TypedDict here.
# ---------------------------------------------------------------------------


class MyActiveStoryEntry(TypedDict):
    """One active-story row in MyActiveStoriesView (any owner)."""

    story_id: int
    story_title: str
    owner: str
    current_episode_id: int | None
    current_episode_title: str | None
    chapter_title: str | None
    status: str  # StoryEpisodeStatus value (frontier proxy)
    status_label: str
    progress_status: str  # ProgressStatus value (authoritative pointer state)
    chapter_order: int | None
    episode_order: int | None
    open_session_request_id: int | None
    scheduled_event_id: int | None
    scheduled_real_time: datetime | None


class MyActiveStoriesResult(TypedDict):
    """Response shape for MyActiveStoriesView / active_stories_for_sheet_ids (#1853)."""

    character_stories: list[MyActiveStoryEntry]
    group_stories: list[MyActiveStoryEntry]
    global_stories: list[MyActiveStoryEntry]


class EligibleTransitionEntry(TypedDict):
    """A single eligible Transition surfaced in the GM queue."""

    transition_id: int


class EpisodeReadyEntry(TypedDict):
    """An episode ready to run in GMQueueView.episodes_ready_to_run."""

    story_id: int
    story_title: str
    owner: str
    episode_id: int
    episode_title: str
    progress_type: str
    progress_id: int
    eligible_transitions: list[EligibleTransitionEntry]
    open_session_request_id: int | None


class PendingClaimEntry(TypedDict):
    """A pending Assistant-GM claim in GMQueueView.pending_agm_claims."""

    claim_id: int
    beat_id: int
    beat_internal_description: str
    story_title: str
    assistant_gm_id: int
    requested_at: datetime


class AssignedRequestEntry(TypedDict):
    """An assigned SessionRequest in GMQueueView.assigned_session_requests."""

    session_request_id: int
    episode_id: int
    episode_title: str
    story_title: str
    status: str
    event_id: int | None


class OpenGroupRequestEntry(TypedDict):
    """An open (PENDING) GroupStoryRequest in GMQueueView.open_group_requests (#2119)."""

    request_id: int
    covenant_id: int
    covenant_name: str
    message: str
    created_at: datetime


class WaitingForGMEntry(TypedDict):
    """A WAITING_FOR_GM progress row in GMQueueView.waiting_for_gm."""

    story_id: int
    story_title: str
    owner: str
    progress_type: str
    progress_id: int
    episode_id: int | None
    episode_title: str | None
    last_advanced_at: datetime
    days_waiting: int


class PerGMQueueDepthEntry(TypedDict):
    """One GM's queue depth in StaffWorkloadView.per_gm_queue_depth."""

    gm_profile_id: int
    gm_name: str
    episodes_ready: int
    pending_claims: int


class StaleStoryEntry(TypedDict):
    """A stale story row in StaffWorkloadView.stale_stories."""

    story_id: int
    story_title: str
    last_advanced_at: datetime
    days_stale: int


class WaitingStoryEntry(TypedDict):
    """A waiting-on-GM story row in StaffWorkloadView.stories_waiting_for_gm."""

    story_id: int
    story_title: str
    owner: str
    last_advanced_at: datetime
    days_waiting: int


class FrontierStoryEntry(TypedDict):
    """A frontier story row in StaffWorkloadView.stories_at_frontier."""

    story_id: int
    story_title: str
    owner: str


class PendingCanonReviewEntry(TypedDict):
    """A PENDING canon review in StaffWorkloadView.pending_canon_reviews (#2003)."""

    review_id: int
    story_id: int
    story_title: str
    tier: str
    created_at: datetime
    days_aging: int


@dataclass(frozen=True)
class StakeBoundaryReport:
    """Result of check_stake_boundaries (world.stories.services.boundaries).

    allowed: the stakes may be presented to this party. False when a
        participant's hard line (a ContentTheme on the stake's template)
        matches; the boundary registry (#1771) consults per-player limits.
    requires_signoff: character_sheet ids that need an explicit pre-scene
        sign-off before the contract can activate for them.
    blocked_reason_private: why the check blocked, for staff/audit logging
        ONLY. This is MVP-gating privacy (ADR-0033): a player's boundary is
        never surfaced to the GM or other players — callers must show a
        generic "stakes could not be presented" message and keep this
        string out of every player- and GM-facing surface.
    """

    allowed: bool
    requires_signoff: tuple[int, ...] = ()
    blocked_reason_private: str = ""

    @property
    def cleared(self) -> bool:
        """Allowed AND no pending sign-off — the one predicate call sites gate on.

        A pending sign-off is treated as not-yet-allowed, so the #1771
        registry can start returning ``requires_signoff`` without any call
        site changing.
        """
        return self.allowed and not self.requires_signoff


@dataclass(frozen=True)
class StakeAvailability:
    """GM-facing tally of how a beat's candidate stakes screen for a party (#1771).

    Produced by ``world.stories.services.boundaries.stake_availability``, one
    ``check_stake_boundaries`` call per candidate stake. COUNTS ONLY — no
    reason, no player/theme identifier (ADR-0033): a GM sees "3 available, 1
    blocked, 2 need sign-off", never which stake or why.
    """

    available: int = 0
    blocked: int = 0
    needs_signoff: int = 0


@dataclass(frozen=True)
class PendingTreasuredSignoffs:
    """Player-safe pending-signoff tally for one beat (#1853).

    Produced by ``world.stories.services.boundaries.player_pending_treasured_signoffs``.
    Player-safe (ADR-0033): ``treasured_subject_ids`` names only the REQUESTING
    player's own TreasuredSubjects that are staked on this beat without an
    active sign-off — never another player's, never the GM's broader stake
    plan, never a reason.
    """

    beat_id: int
    treasured_subject_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class StakesReadinessReport:
    """Result of validate_stakes_readiness (world.stories.services.stakes).

    is_staked: beat.risk != NONE (an unstaked beat is trivially ready).
    is_ready: the contract is complete enough to activate at declared risk;
        False means activation auto-downgrades effective risk to NONE.
    problems: human-readable reasons is_ready is False (empty when ready).
    advisories: informational notes that never affect is_ready - e.g. a pool
        with no row of one polarity, so an in-range clamp still fires nothing
        on that side (#3559). Empty when there's nothing to flag.
    """

    is_staked: bool
    is_ready: bool
    problems: tuple[str, ...] = ()
    # Consumer: the GM readiness endpoint #3562 adds. This branch (#3559)
    # deliberately adds only the data - no endpoint surfaces it yet.
    advisories: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClimaxReport:
    """Whether a fight decides something in a story (world.stories.services.climax).

    scope: what it decides; None when it counts as an ordinary fight.
    missing: for its GM, everything that keeps it ordinary. Empty when it decides something.
    """

    scope: ClimaxScope | None
    missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class RoutingReport:
    """Authoring-time routing report for one episode (#3563). Advisory only.

    ``dead_ends``: failure-shaped outcomes (FAILURE, EXPIRED with a deadline,
    a stake's LOSS) that no outbound transition accepts, one line each.
    ``ambiguities``: pairs of outbound transitions whose rules never
    contradict, so both could be eligible at once (lowest (order, pk) wins,
    #3565). ``ambiguous_pairs`` carries the same pairs as ids.
    """

    dead_ends: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    ambiguous_pairs: tuple[tuple[int, int], ...] = ()

    @property
    def problems(self) -> tuple[str, ...]:
        return self.dead_ends + self.ambiguities

    @property
    def is_ambiguous(self) -> bool:
        return bool(self.ambiguous_pairs)


@dataclass(frozen=True)
class CustodyVerdict:
    """Result of check_subject_custody (world.stories.services.custody, #2001).

    allowed: the actor may act on the subject at the requested scope — no
        active StoryProtectedSubject matches, OR the actor is staff, OR the
        actor clears EVERY matching protection (own-story / participant /
        clearance — see check_subject_custody's docstring).
    requires_scope: the CustodyScope the actor lacks (mirrors the requested
        scope — an active protection has no per-scope grain of its own until
        a CustodyClearance narrows it). None when allowed.
    custodian_gm_username: the FIRST blocking protection's story's
        primary_table GM, for the disclosure message ("request clearance
        from GM <name>"). None when allowed, or when that story is orphaned
        (no primary_table).
    protecting_subject_id: the FIRST blocking StoryProtectedSubject's pk —
        internal/audit only, never player-serialized (mirrors the ADR-0033
        privacy posture: never the story, beat, or reason).
    """

    allowed: bool
    requires_scope: str | None = None
    custodian_gm_username: str | None = None
    protecting_subject_id: int | None = None


@dataclass(frozen=True)
class StakePayloadProblem:
    """One invalid StakeResolution writer-payload combination (#1770 pillar 12).

    Produced by stake_resolution_payload_problems
    (world.stories.services.stake_resolution); consumed by both
    StakeResolution.clean and StakeResolutionSerializer.validate.
    """

    field: str
    message: str
