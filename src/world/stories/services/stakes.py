"""Stakes-contract engine: readiness validation, activation, effective risk.

#1770 PR1. The contract's data model lives in world.stories.models; this
module owns the rules: is the contract complete (readiness), what does it
actually pay for THIS party (effective risk), and the lock lifecycle
(activation -> resolution).
"""

from __future__ import annotations

import logging
from statistics import mean
from typing import TYPE_CHECKING

from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils import timezone

from world.societies.constants import (
    ImpactTier,
    RenownRisk,
    StakeSeverity,
    higher_risk,
    impact_tier_rank,
)
from world.stories.constants import (
    RISK_LADDER,
    BeatOutcome,
    StakeResolutionColumn,
    StakeSubjectKind,
    StoryMaturity,
)
from world.stories.models import (
    Beat,
    EpisodeScene,
    RiskCalibration,
    Stake,
    StakeContractActivation,
    StakeResolution,
    StakeRewardLine,
    Transition,
)
from world.stories.types import StakesReadinessReport

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from django.db.models import QuerySet

    from actions.models.consequence_pools import ConsequencePool
    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Scene

logger = logging.getLogger(__name__)

# Every this-many levels of over-level drops effective risk one tier;
# the same gap under-level raises it, capped at UNDER_LEVEL_MAX_UPGRADE.
# Starting curve per the #1770 spec — designer-tunable by code change only
# deliberately (the ladder shift is an invariant, not content).
LEVELS_PER_TIER = 2
UNDER_LEVEL_MAX_UPGRADE = 1

_OUTCOME_COLUMNS = (StakeResolutionColumn.WIN, StakeResolutionColumn.LOSS)


def risk_index(risk: str) -> int:
    """Position of a RenownRisk value on the weakest->strongest ladder."""
    return RISK_LADDER.index(risk)


def compute_effective_risk(declared_risk: str, target_level: int, party_average_level: int) -> str:
    """What the declared risk is actually worth to this party (#1770 pillar 4).

    'Highly risky to level 4 is not risky at all to level 10 — no chance
    they'd lose, so no stakes.' Over-leveled parties decay toward NONE;
    under-leveled parties get a bounded upgrade. NONE is a fixed point.
    """
    if declared_risk == RenownRisk.NONE:
        return RenownRisk.NONE
    gap = party_average_level - target_level
    if gap >= 0:
        shift = -(gap // LEVELS_PER_TIER)
    else:
        shift = min(UNDER_LEVEL_MAX_UPGRADE, (-gap) // LEVELS_PER_TIER)
    idx = risk_index(declared_risk) + shift
    idx = max(0, min(len(RISK_LADDER) - 1, idx))
    return RISK_LADDER[idx]


def _beat_offers_removal(beat: Beat) -> bool:
    """The chain rule's terminal condition: this beat can remove a character.

    True when the beat wagers a REMOVAL-severity stake, or its failure pool
    contains a character_loss consequence (world.checks.Consequence bool).
    """
    from world.checks.consequence_resolution import resolve_pool_consequences  # noqa: PLC0415

    if beat.stakes.filter(severity=StakeSeverity.REMOVAL).exists():
        return True
    pool = beat.failure_consequences
    if pool is None:
        return False
    return any(c.character_loss for c in resolve_pool_consequences(pool))


def _transition_follows_failure(transition: Transition, episode_id: int) -> bool:
    """Whether a transition is part of the failure cascade from this episode.

    A transition with no required outcome on any of this episode's beats is
    unconditioned (follows both columns); otherwise it must require FAILURE
    on at least one of them. A stake-level requirement (#1770 PR2) counts as
    failure-following iff it requires the LOSS column.
    """
    reqs = [r for r in transition.cached_required_outcomes if r.beat.episode_id == episode_id]
    if not reqs:
        return True
    return any(
        (r.required_stake_column == StakeResolutionColumn.LOSS)
        if r.stake_id is not None
        else (r.required_outcome == BeatOutcome.FAILURE)
        for r in reqs
    )


def scope_problem(scope: str, *, story_scope: str, cap: str | None) -> str | None:
    """Why a scope may not be authored, or None when it may (#4599, rule 30).

    A stake's scope is never wider than its story's scope, and, for a GM who is not staff,
    never wider than their level's ``GMLevelCap.max_impact_tier`` (``cap`` None for staff).
    """
    if impact_tier_rank(scope) > impact_tier_rank(story_scope):
        return f"A stake's scope of {scope} is wider than this story's scope of {story_scope}."
    if cap is not None and impact_tier_rank(scope) > impact_tier_rank(cap):
        return (
            f"A GM's level does not permit stories or stakes wider than {cap}. "
            f"Stories and stakes up to {cap} are allowed."
        )
    return None


def _beat_danger(beat: Beat) -> tuple[bool, str]:
    """Whether this beat can remove a character, and the worst danger it puts forward (#4599).

    The beat counts at its own risk, or at the risk of a fight linked to it when that is
    worse (rule 9): "if a failure leads to a lethal fight, the roll's lethal risk even if it
    succeeds". A removal being reachable is the readiness gate every risk tier already
    requires, so it does not raise the grade by itself: were it Extreme, every ready
    contract would lock at Extreme.
    """
    from world.combat.constants import COMBAT_RISK_TO_LEGEND  # noqa: PLC0415
    from world.combat.models import CombatEncounter  # noqa: PLC0415

    removal = _beat_offers_removal(beat)
    danger = str(beat.risk)
    for risk_level in CombatEncounter.objects.filter(story_beat=beat).values_list(
        "risk_level", flat=True
    ):
        danger = higher_risk(danger, COMBAT_RISK_TO_LEGEND[risk_level])
    return removal, danger


def _walk_failure_cascade(beat: Beat, max_hops: int) -> tuple[bool, str]:
    """BFS the failure cascade up to max_hops episode-edges (#1770 pillar 3, graded by #4599).

    Hop 0 is the beat itself. Downstream episodes count only at OUTLINE or PLOT
    maturity (a PITCH node is an idea, not an authored branch). Returns whether a
    removal is reachable, and the worst danger anywhere on the walk: a later beat counts
    at its risk, and a fight linked to a later beat counts at its risk level. Bounded by
    max_fuse_hops (<= 3 in the seeded calibration), so the per-episode queries stay small;
    revisit with a prefetch if calibration ever grows.
    """
    removal, worst = _beat_danger(beat)
    frontier: set[int] = {beat.episode_id}
    visited: set[int] = set()
    for _hop in range(max_hops):
        next_frontier: set[int] = set()
        for episode_id in frontier - visited:
            visited.add(episode_id)
            episode_removal, episode_worst, onward = _follow_episode_transitions(episode_id)
            removal = removal or episode_removal
            worst = higher_risk(worst, episode_worst)
            next_frontier |= onward
        frontier = next_frontier
        if not frontier:
            break
    return removal, worst


def _jeopardy_reachable(beat: Beat, max_hops: int) -> bool:
    """Whether a removal from play is reachable within max_hops failure hops."""
    return _walk_failure_cascade(beat, max_hops)[0]


def worst_cascade_risk(beat: Beat) -> str:
    """The worst danger on the beat's failure cascade, for the hops its own risk allows.

    The contract locks at the higher of the beat's own risk and this (#4599, rule 9).
    A beat with no calibration row (risk None) reads the widest fuse any row allows.
    """
    from django.db.models import Max  # noqa: PLC0415

    calibration = RiskCalibration.objects.filter(risk=beat.risk).first()
    if calibration is not None:
        hops = calibration.max_fuse_hops
    else:
        hops = RiskCalibration.objects.aggregate(widest=Max("max_fuse_hops"))["widest"] or 0
    return _walk_failure_cascade(beat, hops)[1]


def _follow_episode_transitions(episode_id: int) -> tuple[bool, str, set[int]]:
    """Walk one episode's outgoing transitions.

    Returns whether any reaches a removal, the worst danger among the beats of the
    episodes they lead to, and the episode ids to visit on the next hop.
    """
    onward: set[int] = set()
    removal = False
    worst = RenownRisk.NONE
    transitions = Transition.objects.filter(source_episode_id=episode_id).select_related(
        "target_episode"
    )
    for transition in transitions:
        target = transition.target_episode
        if target is None or target.maturity == StoryMaturity.PITCH:
            continue
        if not _transition_follows_failure(transition, episode_id):
            continue
        for downstream in target.beats.all():
            offers_removal, danger = _beat_danger(downstream)
            removal = removal or offers_removal
            worst = higher_risk(worst, danger)
        onward.add(target.pk)
    return removal, worst, onward


def _stake_column_problems(stakes: list[Stake]) -> list[str]:
    """Every stake must say what happens for both the WIN and LOSS columns (#6146)."""
    return [
        f'stake "{stake.player_summary}" does not say what happens on a {column}'
        for stake in stakes
        for column in _OUTCOME_COLUMNS
        if not outcome_is_written(stake, column)
    ]


def outcome_is_written(stake: Stake, column: str) -> bool:
    """Whether the GM wrote what happens in every branch of ``column``. A blank one is not."""
    branches = [branch for branch in stake.prefetched_resolutions if branch.column == column]
    return bool(branches) and all(branch.narrative_summary.strip() for branch in branches)


def beats_without_outcomes(beats: Iterable[Beat]) -> set[int]:
    """The open beats that should say what a win and a loss lead to and do not (#6146).

    The larger the reach, the sooner a beat has to: any risk, an episode that ends the story,
    or a story wider than Local. A beat with none of these may stay unwritten.
    """
    asked = {
        beat.pk
        for beat in beats
        if beat.outcome == BeatOutcome.UNSATISFIED and _should_have_outcomes(beat)
    }
    if not asked:
        return set()
    written: dict[int, bool] = {}
    for stake in _with_authored_branches(Stake.objects.filter(beat__in=asked)):
        complete = all(outcome_is_written(stake, column) for column in _OUTCOME_COLUMNS)
        written[stake.beat_id] = written.get(stake.beat_id, True) and complete
    return {pk for pk in asked if not written.get(pk, False)}


def _should_have_outcomes(beat: Beat) -> bool:
    story = beat.episode.chapter.story
    if beat.risk != RenownRisk.NONE:
        return True
    if story.is_non_lethal:
        return False
    return beat.episode.is_ending or impact_tier_rank(story.scope) > impact_tier_rank(
        ImpactTier.LOCAL
    )


def _named_branch_problems(beat: Beat, stakes: list[Stake]) -> list[str]:
    """Every column with a named branch (non-blank outcome_key) needs a default
    (blank outcome_key) branch for the machine-grading fallback (#3561); when
    the beat requires a mission, a named outcome_key must also match an option
    key its scenario actually declares.

    Scenario keys are fetched once (not per stake) via a single query keyed
    off ``beat.required_mission_id`` - a beat with no required mission skips
    the declared-key check entirely (there is no scenario to check against).
    """
    problems: list[str] = []
    scenario_keys: set[str] | None = None
    if beat.required_mission_id is not None:
        from world.missions.models import MissionOption  # noqa: PLC0415

        scenario_keys = set(
            MissionOption.objects.filter(node__template_id=beat.required_mission_id).values_list(
                "key", flat=True
            )
        )

    for stake in stakes:
        outcome_keys_by_column: dict[str, set[str]] = {}
        for resolution in stake.prefetched_resolutions:
            outcome_keys_by_column.setdefault(resolution.column, set()).add(resolution.outcome_key)
        for column, outcome_keys in outcome_keys_by_column.items():
            named_keys = outcome_keys - {""}
            if named_keys and "" not in outcome_keys:
                problems.append(
                    f"{column} on stake #{stake.pk} has a named branch but no default branch"
                )
            if scenario_keys is not None:
                problems.extend(
                    f"stake #{stake.pk} names branch '{key}' that no option of "
                    "the beat's scenario declares"
                    for key in sorted(named_keys)
                    if key not in scenario_keys
                )
    return problems


def _calibration_band_problems(
    beat: Beat, calibration: RiskCalibration, stakes: list[Stake]
) -> list[str]:
    """Total/ceiling severity bands plus the jeopardy-reachability fuse walk."""
    problems: list[str] = []
    total = sum(stake.severity for stake in stakes)
    if total < calibration.severity_floor_total:
        problems.append(
            f"total severity {total} is under the "
            f"{beat.risk} floor {calibration.severity_floor_total}"
        )
    worst = max(stake.severity for stake in stakes)
    if worst > calibration.severity_ceiling:
        problems.append(
            f"a stake at severity {worst} exceeds the "
            f"{beat.risk} ceiling {calibration.severity_ceiling}"
        )
    problems.extend(_reward_band_problems(beat, calibration, stakes))
    if _must_reach_removal(beat, calibration) and not _jeopardy_reachable(
        beat, calibration.max_fuse_hops
    ):
        problems.append(
            f"removal-from-play is not reachable within {calibration.max_fuse_hops} failure hop(s)"
        )
    return problems


def _must_reach_removal(beat: Beat, calibration: RiskCalibration) -> bool:
    """Whether a removal from play has to be ahead for this beat's risk to be real.

    Not in a non-lethal story. Nor in an ending at a risk too low to wager one: it has no
    later episode to put the removal in, so it could never be ready (#6146).
    """
    if beat.episode.chapter.story.is_non_lethal:
        return False
    return not (beat.episode.is_ending and calibration.severity_ceiling < StakeSeverity.REMOVAL)


def _reward_band_problems(
    beat: Beat, calibration: RiskCalibration, stakes: list[Stake]
) -> list[str]:
    """Band the total declared WIN-column reward value (#1770 PR3, pillar 6).

    Sums every reward line hanging off the stakes' WIN resolutions (the lines
    ride the nested ``prefetched_reward_lines`` to_attr, so no queries in the
    loop).
    ``reward_ceiling == 0`` means banding is unconfigured for this tier —
    both checks are skipped so pre-PR3 calibration rows keep their meaning.
    Out-of-band rewards make the contract UNREADY (auto-downgrade, pillar 7);
    they are never rejected at authoring time.
    """
    if calibration.reward_ceiling <= 0:
        return []
    total = sum(
        line.amount
        for stake in stakes
        for resolution in stake.prefetched_resolutions
        if resolution.column == StakeResolutionColumn.WIN
        for line in resolution.prefetched_reward_lines
    )
    problems: list[str] = []
    if total < calibration.reward_floor:
        problems.append(
            f"declared win reward {total} is under the {beat.risk} floor {calibration.reward_floor}"
        )
    if total > calibration.reward_ceiling:
        problems.append(
            f"declared win reward {total} exceeds the "
            f"{beat.risk} ceiling {calibration.reward_ceiling}"
        )
    return problems


def stakes_with_authored_branches(beat: Beat) -> list[Stake]:
    """The beat's stakes with resolutions + reward lines prefetched (to_attr)."""
    return _with_authored_branches(beat.stakes.all())


def _with_authored_branches(stakes: QuerySet[Stake]) -> list[Stake]:
    return list(
        stakes.prefetch_related(
            Prefetch(
                "resolutions",
                queryset=StakeResolution.objects.prefetch_related(
                    Prefetch(
                        "reward_lines",
                        queryset=StakeRewardLine.objects.all(),
                        to_attr="prefetched_reward_lines",
                    )
                ),
                to_attr="prefetched_resolutions",
            )
        )
    )


def reward_band_problems_for_beat(beat: Beat) -> list[str]:
    """Re-runnable reward-band check for a beat's whole contract (#1770 PR3).

    Used by ``validate_stakes_readiness`` (via ``_calibration_band_problems``,
    which passes its own prefetch) AND re-run at pay time by
    ``stake_resolution._apply_stake_rewards`` - the readiness verdict frozen
    on the activation can go stale if reward lines changed earlier in the
    activation's life; every stake now resolves synchronously inside the
    same atomic completion tail that closes the activation, so there is no
    post-completion pending-decision window, and this re-check exists for
    staleness from before that tail ran. Missing calibration / no stakes /
    risk NONE return [] here (those are readiness problems, not band
    problems).
    """
    if beat.risk == RenownRisk.NONE:
        return []
    calibration = RiskCalibration.objects.filter(risk=beat.risk).first()
    if calibration is None:
        return []
    stakes = stakes_with_authored_branches(beat)
    if not stakes:
        return []
    return _reward_band_problems(beat, calibration, stakes)


def _pool_polarities(pool: ConsequencePool) -> tuple[bool, bool]:
    """(has_success_row, has_failure_row) among the pool's resolved consequences.

    Used to flag an advisory (#3559) when clamp_tier_to_pool would find nothing
    to fire on one side of an outcome, not to block readiness - a pool can be
    one-sided by design (e.g. a success-only reward pool).
    """
    from world.checks.consequence_resolution import resolve_pool_consequences  # noqa: PLC0415

    consequences = resolve_pool_consequences(pool)
    has_success = any(c.outcome_tier.success_level > 0 for c in consequences)
    has_failure = any(c.outcome_tier.success_level <= 0 for c in consequences)
    return has_success, has_failure


def _lasting_loss_advisories(stakes: list[Stake]) -> list[str]:
    """A note for each stake whose loss changes nothing in the game (#6146).

    A stake on the characters' own lives needs none: what happens to them is the loss.
    """
    return [
        f'losing the stake "{stake.player_summary}" changes nothing in the game yet'
        for stake in stakes
        if stake.subject_kind != StakeSubjectKind.PERSONAL_JEOPARDY
        and not any(
            branch.has_lasting_effect
            for branch in stake.prefetched_resolutions
            if branch.column == StakeResolutionColumn.LOSS
        )
    ]


def _readiness_advisories(beat: Beat) -> tuple[str, ...]:
    """Informational (non-blocking) readiness notes for a beat's pools (#3559).

    A roll clamps to the best authored tier of matching polarity; when a pool
    has no row of the rolled polarity at all, nothing fires for that side.
    This never flips is_ready - it's a heads-up for the author, not a gate.
    """
    advisories: list[str] = []
    success_pool = beat.success_consequences
    if success_pool is not None:
        has_success, _ = _pool_polarities(success_pool)
        if not has_success:
            advisories.append("success pool has no success-polarity row")
    failure_pool = beat.failure_consequences
    if failure_pool is not None:
        _, has_failure = _pool_polarities(failure_pool)
        if not has_failure:
            advisories.append("failure pool has no failure-polarity row")
    return tuple(advisories)


def validate_stakes_readiness(beat: Beat) -> StakesReadinessReport:
    """Is this beat's contract complete enough to run at its declared risk?

    Unready never blocks play (#1770 pillar 7) - activation downgrades
    effective risk to NONE instead. Rules: target_level declared; >=1 stake;
    every stake authored for WIN and LOSS; severity within the tier's
    calibration bands; removal-from-play reachable within max_fuse_hops.

    Also carries non-blocking ``advisories`` (#3559) about a beat's pools
    regardless of staked status - a pool missing a row of one polarity never
    flips ``is_ready``.
    """
    if beat.risk == RenownRisk.NONE:
        has_pool = (
            beat.success_consequences_id is not None or beat.failure_consequences_id is not None
        )
        advisories = _readiness_advisories(beat) if has_pool else ()
        return StakesReadinessReport(is_staked=False, is_ready=True, advisories=advisories)

    problems: list[str] = []
    if not beat.target_level:
        problems.append("target_level is not declared")

    calibration = RiskCalibration.objects.filter(risk=beat.risk).first()
    if calibration is None:
        problems.append(f"no RiskCalibration row for risk {beat.risk!r}")

    stakes = stakes_with_authored_branches(beat)
    if not stakes:
        problems.append("no stakes declared")
    problems.extend(_stake_column_problems(stakes))
    problems.extend(_named_branch_problems(beat, stakes))

    if calibration is not None and stakes:
        problems.extend(_calibration_band_problems(beat, calibration, stakes))

    # --- canon-impact review gate (#2003) ---
    # A WORLD-tier story whose staked beats would touch the shared world must
    # carry a CLEARED CanonReview before its stakes pay. Auto-downgrade, never
    # hard-block: the beat still activates (effective NONE) and the scene runs.
    problems.extend(_canon_review_problems(beat))

    return StakesReadinessReport(
        is_staked=True,
        is_ready=not problems,
        problems=tuple(problems),
        advisories=(*_readiness_advisories(beat), *_lasting_loss_advisories(stakes)),
    )


def _canon_review_problems(beat: Beat) -> list[str]:
    """Readiness problems caused by an uncleared canon-impact review (#2003).

    Only WORLD-tier stories are gated (blocked) here: TABLE is never
    reviewed, and REGIONAL auto-clears for EXPERIENCED+ GMs (so it never
    blocks readiness at this seam — the auto-clear decision is a separate
    concern handled when a review is requested/decided, not at activation
    time).

    Before checking the WORLD gate, this also ensures a review exists for
    the beat's *effective* (escalation-aware) tier via
    ``ensure_canon_review_for_story`` (#3304) — so a GROUP/GLOBAL story whose
    beats trigger the escalation heuristic (EXTREME risk / society-FACTION
    stake) cannot dodge review just because its authored ``scope`` was
    never manually raised to REGIONAL/WORLD.
    """
    from world.societies.constants import ImpactTier, canon_review_class  # noqa: PLC0415
    from world.stories.services.canon_review import (  # noqa: PLC0415
        ensure_canon_review_for_story,
        story_is_cleared,
    )

    story = beat.episode.chapter.story
    gm_profile = story.primary_table.gm if story.primary_table_id else None
    ensure_canon_review_for_story(story, gm_profile)

    if canon_review_class(story.scope) != ImpactTier.WORLD:
        return []
    if story_is_cleared(story):
        return []
    return ["story has a WORLD scope but no cleared canon review (effective risk NONE)"]


def get_open_activation(beat: Beat) -> StakeContractActivation | None:
    """The single open (unresolved) activation for this beat, if any."""
    return beat.stake_activations.filter(resolved_at__isnull=True).first()


def beat_readiness_payload(beat: Beat) -> dict:
    """Build the GM readiness payload for a beat (#3562).

    Combines ``validate_stakes_readiness`` (is the contract complete),
    ``effective_risk_for_beat`` (locked-vs-declared risk), and
    ``get_open_activation`` (lock state) into the single read the readiness
    endpoint and ``BeatReadinessSerializer`` share. Unlike
    ``stakes_summary_for_beat`` (player-safe, pillar 9), ``problems`` here is
    GM planning detail and is never surfaced to players.
    """
    from world.stories.services.climax import (  # noqa: PLC0415
        climax_line,
        climax_of,
        is_fight_ahead,
    )

    report = validate_stakes_readiness(beat)
    activation = get_open_activation(beat)
    advisories = list(report.advisories)
    if is_fight_ahead(beat):
        advisories.insert(0, climax_line(climax_of(beat)))
    return {
        "is_staked": report.is_staked,
        "is_ready": report.is_ready,
        "problems": list(report.problems),
        "advisories": advisories,
        "declared_risk": beat.risk,
        "effective_risk": effective_risk_for_beat(beat),
        "locked": activation is not None,
        "locked_at": activation.locked_at if activation is not None else None,
    }


def staked_unsatisfied_beats_for_scene(scene: Scene) -> list[Beat]:
    """Staked, still-open beats on episodes linked to this scene (#1770 PR4).

    A beat is staked when its declared risk is above NONE; only UNSATISFIED
    beats can still be wagered on. Scene -> EpisodeScene -> Episode -> Beat
    discovery (any predicate type — not just OUTCOME_TIER; any predicate type
    can carry a stakes contract).
    """
    episode_ids = EpisodeScene.objects.filter(scene=scene).values_list("episode_id", flat=True)
    return list(
        Beat.objects.filter(
            episode_id__in=episode_ids,
            outcome=BeatOutcome.UNSATISFIED,
        ).exclude(risk=RenownRisk.NONE)
    )


def activate_stakes_contract(
    beat: Beat,
    participants: Sequence[CharacterSheet],
    *,
    scale_by_party_level: bool = True,
) -> StakeContractActivation:
    """Lock the contract at scene start and price it for this party.

    Idempotent while open: a second activation attempt (e.g. two encounter
    starts racing) returns the existing open row unchanged. Unready contracts
    activate at effective NONE — the scene runs, nothing pays (#1770 pillar 7).
    The idempotency check-then-create has a race window; the partial unique
    constraint `unique_open_activation_per_beat` is the real backstop, and a
    losing concurrent create re-fetches and returns the winner's row instead
    of raising.

    ``scale_by_party_level`` — when False, skips the party-level-gap
    adjustment (``compute_effective_risk``) entirely: a ready contract's
    effective risk equals its declared risk, unconditionally. Used by
    war-scale Battle stakes (#1785), whose objective doesn't get less real
    because strong PCs happened to be enlisted — unlike scene-level stakes,
    which do scale by party level (ADR-0077; see ADR-0080 for this carve-out).
    ``party_average_level`` is still computed and stored on the activation row
    as an audit value even when this is False.
    """
    from world.stories.services.beats import _character_level  # noqa: PLC0415

    if not participants:
        msg = f"activate_stakes_contract(beat={beat.pk}): participants must be non-empty"
        raise ValueError(msg)

    existing = get_open_activation(beat)
    if existing is not None:
        # A party may join after the first commit. Preserve all committed
        # provenance without reopening or repricing the locked contract.
        existing.participant_sheets.add(*participants)
        return existing

    report = validate_stakes_readiness(beat)
    party_average = round(mean(_character_level(sheet) for sheet in participants))
    target = beat.target_level or 0
    # #4599, rule 9: a roll's risk is the worst place its failure could lead.
    lock_risk = higher_risk(str(beat.risk), worst_cascade_risk(beat))
    if report.is_staked and report.is_ready:
        effective = (
            compute_effective_risk(lock_risk, target, party_average)
            if scale_by_party_level
            else lock_risk
        )
    else:
        effective = RenownRisk.NONE
    try:
        with transaction.atomic():
            activation = StakeContractActivation.objects.create(
                beat=beat,
                party_average_level=party_average,
                declared_target_level=target,
                declared_risk=lock_risk,
                effective_risk=effective,
                is_ready=report.is_ready,
                readiness_notes="; ".join(report.problems),
            )
    except IntegrityError:
        activation = get_open_activation(beat)
        if activation is None:
            raise
        activation.participant_sheets.add(*participants)
        return activation
    activation.participant_sheets.set(participants)
    if report.is_staked and not report.is_ready:
        logger.warning(
            "Stakes contract on beat %s activated UNREADY (effective NONE): %s",
            beat.pk,
            activation.readiness_notes,
        )
    return activation


def effective_risk_for_beat(beat: Beat) -> str:
    """Risk to DISPLAY: open activation's locked value, else the declared risk.

    This is the consent-prompt / stakes-summary read (``stakes_summary_for_beat``).
    Before a contract locks there is no priced value yet, so the declared risk is
    the honest forecast to show a player deciding whether to opt in — reporting
    NONE there would read as "nothing is at stake" when the truth is "nothing is
    locked yet".

    **Never pay Legend on this.** Use ``settled_risk_for_beat`` (#3463).
    """
    activation = get_open_activation(beat)
    return activation.effective_risk if activation is not None else beat.risk


def settled_risk_for_beat(beat: Beat) -> str:
    """Risk to PAY on: open activation's locked value, else NONE (#3463).

    The payout counterpart to ``effective_risk_for_beat``. A beat completed
    without ever locking a contract has had nothing priced against its
    ``target_level`` and nothing jeopardy-checked, so it pays nothing —
    previously this path fell back to the raw declared ``Beat.risk`` and paid
    the full authored tier ungated, which is the same "trust the authored
    number" hole ADR-0249 closes on the Renown side.
    """
    activation = get_open_activation(beat)
    return activation.effective_risk if activation is not None else RenownRisk.NONE


def resolve_open_activation(beat: Beat) -> None:
    """Close the open activation (if any) — called by the completion tail."""
    activation = get_open_activation(beat)
    if activation is not None:
        activation.resolved_at = timezone.now()
        activation.save(update_fields=["resolved_at"])
