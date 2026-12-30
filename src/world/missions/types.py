"""Type declarations for mission-specific dataclasses.

Predicate-engine types (``ResolverContext``, ``LeafResolver``,
``LeafRegistry``, ``PredicateContext``) live in
``world.predicates.types`` — they were extracted from this module when
the engine became a shared utility (consumed by missions + npc_services
+ future systems).

This file now only carries types specific to mission deeds / rewards.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from datetime import datetime

    from evennia.objects.models import ObjectDB

    from world.checks.display import CheckCard
    from world.checks.models import CheckType
    from world.checks.types import CheckResult
    from world.mechanics.models import ChallengeApproach
    from world.missions.models import (
        MissionOption,
        MissionRewardQueue,
    )
    from world.worship.types import InvocationOutcome


@dataclass(frozen=True)
class DeedRewardLine:
    """One structured reward line emitted when a mission deed is recorded.

    This is the *in-memory / return* shape produced by the Phase 3 engine
    and consumed by the Phase 5 payout cron. Its persisted counterpart is
    :class:`~world.missions.models.MissionDeedRewardLine` (one row per line).
    Deliberately NOT a bare ``dict`` — ``kind``/``sink`` correspond to the
    ``DeedRewardKind``/``DeedRewardSink`` TextChoices and ``payload`` is a
    typed, hashable structure (an immutable tuple of key/value pairs), never
    free-form JSON.
    """

    kind: str  # DeedRewardKind value
    sink: str  # DeedRewardSink value
    payload: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ChallengeOption:
    """One challenge-contributed option surfaced at a node for a character.

    Built by
    ``world.missions.services.challenge_options.challenge_options_for_character``
    for each ``mechanics.ChallengeApproach`` of a node's attached challenges
    that the acting character qualifies for — they hold the approach's
    ``Application.capability`` (decided by the Phase-0 ``has_capability``
    resolver) — or that is ``is_default`` (offered to everyone). Fields are
    flattened off the approach/challenge so resolution callers never re-walk
    the FK side.

    The challenge↔missions integration is *data-source* (findings doc Q2): a
    challenge is consumed as authored data, never run as an engine. Of the
    ``ChallengeTemplate`` fields only ``severity`` rides along — it is
    ``difficulty`` here (design §8.4 Q4). ``auto_succeeds`` mirrors the
    approach flag; an auto-success option skips the roll at resolution time.
    """

    approach: ChallengeApproach
    check_type: CheckType
    auto_succeeds: bool
    difficulty: int
    owner: ObjectDB


@dataclass(frozen=True)
class JournalDeed:
    """One recorded deed within a journal entry — the player-facing slice.

    Mirrors a :class:`~world.missions.models.MissionDeedRecord` row, but
    flattened/frozen so the journal API is pure data (no ORM round-trips
    when callers walk the list). ``outcome_name`` is the tier name (or
    ``None`` for a BRANCH deed); ``option_id`` lets callers cross-reference
    the authored graph if they want.
    """

    node_key: str
    node_id: int
    option_id: int
    outcome_name: str | None
    applied_at: datetime
    unseen_count: int = 0


@dataclass(frozen=True)
class JournalInvite:
    """A pending mission invite addressed to the viewer's persona (#2049).

    Surfaced on the journal so the web can show incoming invites with
    accept/decline without a separate endpoint. Persona-scoped (not
    per-instance) — mirrors the telnet ``_append_pending_invites`` query
    (commands/missions.py). ``template_name`` is the invited-to mission's
    template name for display, ``invited_as`` the name of the face invited (#5403).
    """

    invite_id: int
    instance_id: int
    template_name: str
    invited_as: str


@dataclass(frozen=True)
class JournalSummons:
    """A pending summons directed at the viewer's persona (#2050).

    Persona-scoped (not per-instance). Mirrors the telnet
    ``_append_pending_summonses`` query (commands/missions.py).
    """

    summons_id: int
    role_name: str
    message: str
    expires_at: str | None


@dataclass(frozen=True)
class JournalEntry:
    """One mission run as seen by one character.

    Built by ``world.missions.services.journal.journal_for(character)`` —
    one entry per :class:`~world.missions.models.MissionParticipant` row
    the character owns. Deterministically ordered by ``instance_id``.

    The compass fields (#885) answer "where do I go to continue this":
    ``compass_rooms`` is the publicly-knowable places the current beat can
    happen — node-level locations always; per-option override rooms only
    when the option is UNGATED (empty visibility rule). A gated option's
    location is never leaked by the journal; if the author wants it known,
    they write it into the node's flavor text. ``compass_anywhere`` is True
    when at least one live-relevant option follows you (ANYWHERE).
    """

    instance_id: int
    template_name: str
    status: str  # MissionStatus value
    current_node_key: str | None
    is_contract_holder: bool
    deeds: tuple[JournalDeed, ...]
    summary: str = ""
    epilogue: str = ""  # MissionInstance.closing_text: "" until the run has ended
    current_node_flavor: str = ""
    compass_rooms: tuple[str, ...] = ()
    compass_anywhere: bool = False
    pending_invites: tuple[JournalInvite, ...] = ()
    pending_summons: tuple[JournalSummons, ...] = ()
    participant_count: int = 1
    target_project_name: str | None = None
    target_project_progress: int | None = None
    target_project_threshold: int | None = None
    target_project_granted: int = 0
    source_beat_story_title: str | None = None
    source_beat_hint: str | None = None
    tale: str | None = None  # the participant's authored epilogue, if any (#2047)
    can_tell_tale: bool = False  # run is terminal and tale hasn't been written (#2047)
    last_unseen_count: int = 0  # unseen approaches at the last resolved node (#2046)
    # Who takes the report of a RESOLVED run, and where, as "Old Marta in The Docks".
    report_to: tuple[str, ...] = ()


@dataclass(frozen=True)
class TrackView:
    """A track node's progress as the party sees it (#3568): counts only.

    Built by ``services.play._track_view`` off ``MissionNode.track_successes``/
    ``track_failures`` (the thresholds) and ``MissionTrackProgress`` (the
    per-run counter, 0/0 when the run hasn't logged a deed here yet). The
    leak boundary is deliberate: no opposition sheet, no check type, no
    difficulty number - the party sees pips, not the math behind them.
    """

    successes: int
    needed: int
    failures: int
    allowed: int


@dataclass(frozen=True)
class KindledFeed:
    """One kindled resonance an option would feed (#5124): names only, never an amount.

    ``strength_name`` is the staff-authored word for the kindled strength; ``reason`` is the
    line the player reads for why it is kindled here.
    """

    resonance_name: str
    strength_name: str
    reason: str


@dataclass(frozen=True)
class BeatOption:
    """One actionable option on the current beat, as the player sees it (#885).

    Flattened off :class:`PresentedOption` for the player API — pks and
    labels only, no ORM objects. ``approach_id`` is set for fanned-out
    CHALLENGE entries (it must be echoed back on resolve).
    """

    option_id: int
    approach_id: int | None
    label: str
    kind: str  # OptionKind value
    check_type_name: str | None
    base_risk: int
    reasons: tuple[str, ...] = ()  # why this character qualifies; viewer-owned options only
    # #4333: the option rolls a check, so a being's favor may be invoked on it
    # (False for branches, encounters, external acts and auto-succeeding approaches).
    rolls_check: bool = False
    # #5124: the viewer's kindled resonances this option would feed; viewer-owned options only.
    feeds: tuple[KindledFeed, ...] = ()
    # #5373: the option's check as its roller will roll it; None when nothing rolls.
    check_card: CheckCard | None = None


@dataclass(frozen=True)
class BeatView:
    """The current beat of one run, as the acting character sees it (#885).

    ``options`` carries only the LIVE options (location conjunct ∧
    visibility predicate already applied) — visibility=eligibility, never
    a greyed-out entry. Empty options with an active node means "nothing
    you can do HERE" (the journal compass says where to go). ``is_paused``
    (#3565) is true while a scenario ENCOUNTER option's fight is in
    progress - no option is pickable until it resolves.
    """

    instance_id: int
    template_name: str
    node_key: str
    flavor_text: str
    options: tuple[BeatOption, ...]
    is_paused: bool
    track: TrackView | None = None
    # The step waits for an act, where the character now stands (``step_waits_for_act``).
    waits_for_act: bool = False
    act_asked: str = ""  # that option's authored text: what the player has to do


@dataclass(frozen=True)
class BeatInvocation:
    """An invocation of favor made on a resolved option's check (#4333), as the
    acting player sees it: the mission log lines and the favor roll's check line.

    ``call_line`` is the player's own version (with their line even for a secret
    faith). ``check_line`` is the favor roll's check line, built by
    ``world.checks.serializers.rolled_check_line``: its check name, the difficulty word and
    rank gap of the chart it was read on (None with no chart), and its success level with
    that level's name and critical mark. Never the d100 roll. ``bonus_size`` is the size
    word the favor bonus reads as for the player ("" when it gave none or has no word).
    """

    call_line: str
    outcome_line: str
    bonus_size: str
    bonus_label: str
    check_line: dict[str, Any]


@dataclass
class OptionRollReport:
    """What ``resolve_option`` rolled, filled in for a caller that asks (#4333).

    Mutable on purpose: ``resolve_option`` returns the deed, and a caller that
    shows the roll (the solo result view) passes one of these to read the
    invocation and the check result back.
    """

    invocation: InvocationOutcome | None = None
    check_result: CheckResult | None = None


@dataclass(frozen=True)
class ResolvedBeat:
    """Typed result of resolving one beat option (#885).

    ``story_text`` is the actor-facing narrative (also delivered as a
    STORY NarrativeMessage); ``next_beat`` is None when the run completed
    (``epilogue`` is then populated from the template bookend). ``check_line`` is the check
    line of the option's own roll (None for an option that rolls nothing), the same fields
    the feed's lines carry.
    """

    instance_id: int
    outcome_name: str | None
    story_text: str
    is_terminal: bool
    next_beat: BeatView | None
    epilogue: str
    invocation: BeatInvocation | None = None
    check_line: dict[str, Any] | None = None


@dataclass(frozen=True)
class GroupBallotState:
    """One participant's pick/vote in the group-vote window (#1036)."""

    participant_id: int
    character_name: str
    picked_option_id: int | None
    voted_option_id: int | None


@dataclass(frozen=True)
class GroupMemberState:
    """One player on the mission and what they have done at this visit of the beat (#5786).

    ``answer`` is a ``GroupAnswer`` value. Everybody on the mission has a row, whether or not
    they have answered.
    """

    participant_id: int
    character_name: str
    answer: str


@dataclass(frozen=True)
class GroupBeatView:
    """The group-decision beat as one player sees it, with everybody on the mission (#1036).

    ``phase`` is ``"pick"`` until every participant has picked or helped, then ``"vote"``
    (``multiplayer.GroupAnswers``). ``options`` are the reader's own live options while the
    group picks, and the picked options, once each, while it votes (#5780).
    ``expires_at`` is the ISO deadline (None until the first pick opens the window).
    ``is_paused`` (#3565) is true while a scenario ENCOUNTER option's fight is in progress.
    ``asks_reader`` is false once the reader has helped, because help stands for their pick
    and vote, unless the beat would then wait for a pick that nobody makes
    (``multiplayer.GroupAnswers.asks``). ``support_moves`` are the ways the reader can still
    help, empty once they have, once the beat has all the help it takes, or during a fight.
    """

    instance_id: int
    node_key: str
    flavor_text: str
    conflict_mode: str
    phase: str
    options: tuple[BeatOption, ...]
    members: tuple[GroupMemberState, ...]
    asks_reader: bool
    expires_at: str | None
    is_paused: bool
    support_moves: tuple[SupportMove, ...] = ()
    declared_supports: tuple[SupportDeclarationView, ...] = ()
    track: TrackView | None = None
    waits_for_act: bool = False  # as on BeatView, for the reader
    act_asked: str = ""


@dataclass(frozen=True)
class GroupBeatResult:
    """A group pick/vote/beat response (#1036).

    Exactly one side is set: ``group_beat`` while the party is still
    collecting picks/votes, or ``resolved`` once the node resolved (all voted
    or the window timed out).
    """

    group_beat: GroupBeatView | None
    resolved: ResolvedBeat | None


@dataclass(frozen=True)
class StubCallRecord:
    """A summary of one stub-seam invocation during ``apply_deed_rewards``.

    Phase 5b.1 emits these for telemetry/tests so callers can verify that
    money / beat stubs fired without re-querying the in-memory stub logs.
    """

    sink: str  # DeedRewardSink value
    line_id: int


@dataclass(frozen=True)
class StubError:
    """A recorded stub-seam failure (Phase 5b.1).

    Reserved for the future where ``apply_deed_rewards`` may aggregate
    multiple failures instead of raising on the first. For now the function
    raises and this list is always empty — but the field is part of the
    typed result so callers can pattern-match without conditional shape.
    """

    sink: str  # DeedRewardSink value
    line_id: int
    message: str


@dataclass(frozen=True)
class ProjectSkipRecord:
    """A PROJECT reward line that was soft-skipped at payout (#2045).

    The project was non-ACTIVE or the FK had gone null (SET_NULL) by report
    time. The player already did the work; no-silent-drop is satisfied by
    the explicit notice text carried here.
    """

    line_id: int
    amount: int
    project_name: str | None
    reason: str


@dataclass(frozen=True)
class ApplyDeedRewardsResult:
    """Typed return of :func:`world.missions.services.rewards.apply_deed_rewards`.

    ``enqueued`` carries the persisted :class:`MissionRewardQueue` rows
    created/refreshed by the call; ``stub_calls`` summarises each stub-seam
    invocation; ``errors`` is reserved for aggregated stub failures and is
    always empty in Phase 5b.1 (the function raises on the first stub
    failure today). ``project_skips`` carries PROJECT lines that were
    soft-skipped because the bound project was non-ACTIVE or null (#2045).
    """

    enqueued: tuple[MissionRewardQueue, ...] = ()
    stub_calls: tuple[StubCallRecord, ...] = ()
    errors: tuple[StubError, ...] = ()
    project_skips: tuple[ProjectSkipRecord, ...] = ()


@dataclass(frozen=True)
class RewardBatchResult:
    """Typed return of :func:`world.missions.services.cron.apply_mission_reward_batch`.

    ``applied`` carries the queue rows that were granted downstream and
    flipped to ``applied=True`` during this batch; ``failed`` carries the
    rows whose helper raised (each row's ``failure_reason`` was populated
    in the row itself and the row stayed at ``applied=False``).

    In Phase 5b.2 ``applied`` is always empty because both LP and Resonance
    grant helpers are stub-sealed pending payload enrichment (see DESIGN
    §13.3). The dataclass shape is final so 5b.3+ (which fills in real
    grant helpers) does not need to change the public return type.
    """

    applied: tuple[MissionRewardQueue, ...] = ()
    failed: tuple[MissionRewardQueue, ...] = ()


@dataclass(frozen=True)
class MissionBeatTriggerRecord:
    """One recorded mission→Beat trigger emitted by ``_finish_terminal``.

    Phase 5b.3 stub-record carrier for the stories-missions seam. When a
    :class:`~world.missions.models.MissionInstance` with ``source_beat`` set
    reaches a terminal route, ``world.missions.services.beat.on_mission_complete_for_beat``
    appends one of these to its module-level log; tests assert the trigger
    was recorded. The actual "complete the Beat" engine is deferred — see
    the service module's docstring for the three deferred design questions.

    Mirrors the shape of :class:`BeatStubCall` (the reward-line BEAT sink's
    stub-record) so future engine work can converge them with no shape
    change. ``triggered_at`` is the wall-clock moment of the call (DB writes
    in 5b.3 are zero; this is a pure in-memory marker).
    """

    instance_pk: int
    beat_pk: int
    triggered_at: datetime


@dataclass(frozen=True)
class PresentedOption:
    """One player-facing option surfaced at a node for the acting participant.

    Built by ``world.missions.services.resolution.build_option_list``. A
    CHALLENGE-sourced :class:`~world.missions.models.MissionOption` fans out
    into one ``PresentedOption`` per qualifying ``ChallengeApproach``
    (``approach`` set); an AUTHORED option produces a single entry
    (``approach`` None) when its visibility predicate passes. Fields are
    flattened off the approach/option so resolution callers never re-walk
    the FK side. ``owner`` is the acting participant's character (Phase 4
    generalizes to per-participant owners in the multi-participant union).
    """

    option: MissionOption
    kind: str  # OptionKind value
    check_type: CheckType | None
    base_risk: int
    ic_framing: str
    owner: ObjectDB
    approach: ChallengeApproach | None = None
    # "Because" lines for an AUTHORED option gated on the owner's own traits
    # ("you are Cinderi"); empty for ungated and CHALLENGE fan-out options.
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class SupportMove:
    """One support move offered to a helper at a node (#2046).

    Built by ``world.missions.services.support.support_moves_for``. Fanned
    from the helper's own capabilities (via the capability oracle) and/or
    a predicate-tree leg, matched against the node's live CHECK options.
    ``rumored`` moves are offered as tease-only entries (the whole party
    sees them regardless of qualification). ``check_card`` is the helper's roll and
    ``casts`` the technique that helping this way casts, "" for none; a view fills both
    (``support.with_rolls``), and on a rumored move they stay empty.
    """

    source_id: int
    source_kind: str  # "pattern" or "gem"
    label: str
    capability_name: str | None
    check_type_name: str
    difficulty: int
    easing: int
    flavor: str
    rumored: bool
    rumor_text: str
    check_card: CheckCard | None = None
    casts: str = ""


@dataclass(frozen=True)
class SupportDeclarationView:
    """One participant's declared support at a node, for journal/beat display."""

    participant_id: int
    character_name: str
    label: str
    outcome_name: str | None
    easing_banked: int


@dataclass
class GraphProblem:
    """One thing the Mission Studio graph check found wrong (#4558).

    ``node_id`` / ``option_id`` / ``route_id`` locate it on the canvas;
    ``missing_tiers`` is set only for ``MISSING_TIERS`` (tier names, worst
    first), so the page can offer to add them.
    """

    kind: str
    message: str
    node_id: int | None
    option_id: int | None = None
    route_id: int | None = None
    missing_tiers: list[str] = field(default_factory=list)
