"""Per-stake resolution: machine grading, world-state writers.

#1770 PR2. stakes.py owns readiness/activation; this module owns what happens
when a staked beat completes — grading each stake to a column, firing the
authored branch's consequence pool, applying its structured world-state
writers, and writing the StakeOutcome audit/routing row. #3561 retired the GM
constrained pick (resolve_stake_by_gm_pick); every outcome is machine-graded.
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from typing import TYPE_CHECKING

from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Prefetch

from world.assets.constants import AssetStatus
from world.character_sheets.types import LifecycleState
from world.clues.services import grant_clue_target
from world.codex.services import grant_codex_entry
from world.items.services.narrative_grants import grant_touchstone_item_to_character
from world.scenes.name_search import worn_persona_of_sheet
from world.societies.constants import RenownRisk
from world.stories.constants import (
    BeatOutcome,
    CustodyScope,
    StakeOutcomeMethod,
    StakeResolutionColumn,
    StakeRewardSink,
    StakeSubjectKind,
    StoryOwner,
)
from world.stories.models import StakeOutcome, StakeResolution, StakeRewardLine
from world.stories.services.lethality import beat_is_non_lethal
from world.stories.types import StakePayloadProblem

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.character_sheets.models import CharacterSheet
    from world.gm.models import GMProfile
    from world.items.models import ItemInstance
    from world.scenes.models import Persona
    from world.stories.models import Beat, BeatCompletion, Stake, StakeContractActivation, Story
    from world.stories.types import AnyStoryProgress
    from world.traits.models import CheckOutcome

logger = logging.getLogger(__name__)

_PILLAR_12_LIFECYCLE_MSG = (
    "sets_subject_lifecycle is only allowed for NPC_FATE stakes whose subject "
    "sheet is not player-held (pillar 12: removal is mechanically mediated — "
    "route into peril via escalates_to_risk + consequence pools instead)."
)

_MACHINE_MATCH_LIFECYCLE_MSG = (
    "machine_match_lifecycle_state is only allowed for NPC_FATE stakes — it "
    "would otherwise never match anything (#1760)."
)

# The authored-branch target statuses (#1905, #3561 Task 3 review). ACTIVE is
# a legal transition target too (COMPROMISED -> ACTIVE recovery, and the
# ACTIVE -> ACTIVE no-op), but transition_asset_status's legality is a
# runtime fact about the asset's CURRENT status at fire time, which authoring
# time can't know - the model field's own help_text restricts authored
# branches to these three story-negative outcomes; recovery back to ACTIVE
# is never something a stake branch authors directly.
_TRANSITIONABLE_ASSET_STATUSES = frozenset(
    {AssetStatus.COMPROMISED, AssetStatus.LOST, AssetStatus.DISMISSED}
)


def sheet_is_player_held(sheet: CharacterSheet) -> bool:
    """Whether a character sheet is currently held by a player (pillar 12 gate).

    Player-held = the sheet has a RosterEntry with a current (open-ended)
    tenure. A branch payload may never write lifecycle state onto such a
    sheet — PC removal must be mechanically mediated (peril -> vitals ->
    deal_harm), never GM fiat.
    """
    from world.roster.services.activity import current_roster_entry  # noqa: PLC0415

    entry = current_roster_entry(sheet)
    return entry is not None and entry.current_tenure is not None


def kills_in_non_lethal_story(stake: Stake, sets_subject_lifecycle: str) -> bool:
    """Whether a branch would kill its subject in a story its GM marked non-lethal (#6146)."""
    return sets_subject_lifecycle == LifecycleState.DEAD and beat_is_non_lethal(stake.beat)


def _subject_standing_delta_problems(
    stake: Stake,
    subject_standing_delta: int,
) -> list[StakePayloadProblem]:
    """Return problems for ``subject_standing_delta`` when the stake can't support it."""
    if subject_standing_delta == 0:
        return []
    npc_ok = stake.subject_kind == StakeSubjectKind.NPC_FATE and stake.subject_sheet_id
    faction_ok = stake.subject_kind == StakeSubjectKind.FACTION and (
        stake.subject_society_id or stake.subject_organization_id
    )
    if npc_ok or faction_ok:
        return []
    return [
        StakePayloadProblem(
            field="subject_standing_delta",
            message=(
                "subject_standing_delta requires an NPC_FATE stake with "
                "subject_sheet set, or a FACTION stake with subject_society "
                "or subject_organization set."
            ),
        )
    ]


def stake_resolution_payload_problems(  # noqa: PLR0913
    *,
    stake: Stake,
    forfeits_subject_item: bool,
    subject_standing_delta: int,
    sets_subject_lifecycle: str,
    machine_match_lifecycle_state: str = "",
    npc_regard_delta: int = 0,
    transitions_subject_asset: str = "",
) -> list[StakePayloadProblem]:
    """Validate a StakeResolution's writer payloads against its stake (pillar 12).

    Shared by StakeResolution.clean (admin defense) and
    StakeResolutionSerializer.validate (the user-input gate). Returns an empty
    list when the payload combination is legal.
    """
    problems: list[StakePayloadProblem] = []

    if sets_subject_lifecycle and (
        stake.subject_kind != StakeSubjectKind.NPC_FATE
        or stake.subject_sheet_id is None
        or sheet_is_player_held(stake.subject_sheet)
    ):
        problems.append(
            StakePayloadProblem(field="sets_subject_lifecycle", message=_PILLAR_12_LIFECYCLE_MSG)
        )

    if kills_in_non_lethal_story(stake, sets_subject_lifecycle):
        problems.append(
            StakePayloadProblem(
                field="sets_subject_lifecycle",
                message="Nobody can die in a non-lethal story.",
            )
        )

    if machine_match_lifecycle_state and stake.subject_kind != StakeSubjectKind.NPC_FATE:
        problems.append(
            StakePayloadProblem(
                field="machine_match_lifecycle_state",
                message=_MACHINE_MATCH_LIFECYCLE_MSG,
            )
        )

    if forfeits_subject_item and (
        stake.subject_kind != StakeSubjectKind.ITEM or stake.subject_item_id is None
    ):
        problems.append(
            StakePayloadProblem(
                field="forfeits_subject_item",
                message=("forfeits_subject_item requires an ITEM stake with subject_item set."),
            )
        )

    problems.extend(_subject_standing_delta_problems(stake, subject_standing_delta))

    if npc_regard_delta != 0 and stake.subject_kind != StakeSubjectKind.NPC_FATE:
        problems.append(
            StakePayloadProblem(
                field="npc_regard_delta",
                message="npc_regard_delta requires subject_kind=NPC_FATE.",
            )
        )

    if transitions_subject_asset:
        if stake.subject_kind != StakeSubjectKind.ASSET or stake.subject_asset_id is None:
            problems.append(
                StakePayloadProblem(
                    field="transitions_subject_asset",
                    message=(
                        "transitions_subject_asset requires an ASSET stake with subject_asset set."
                    ),
                )
            )
        elif transitions_subject_asset not in _TRANSITIONABLE_ASSET_STATUSES:
            problems.append(
                StakePayloadProblem(
                    field="transitions_subject_asset",
                    message=(
                        "transitions_subject_asset must be one of COMPROMISED/LOST/"
                        f"DISMISSED (got {transitions_subject_asset!r})."
                    ),
                )
            )

    return problems


# ---------------------------------------------------------------------------
# Per-stake resolution (machine grading)
# ---------------------------------------------------------------------------


def _open_stakes_for(beat: Beat) -> list[Stake]:
    """Every stake on this beat still needing a grade, prefetched for firing.

    The prefetch (resolutions + their reward lines) and the "already has a
    StakeOutcome" idempotency filter are shared by resolve_stakes_for_completion
    and resolve_stakes_for_withdrawal (#3559) - both callers enumerate open
    stakes the same way.
    """
    stakes = list(
        beat.stakes.prefetch_related(
            Prefetch(
                "resolutions",
                queryset=StakeResolution.objects.prefetch_related(
                    Prefetch(
                        "reward_lines",
                        queryset=StakeRewardLine.objects.select_related("resonance"),
                        to_attr="prefetched_reward_lines",
                    )
                ),
                to_attr="prefetched_resolutions",
            )
        )
    )
    if not stakes:
        return []
    already_resolved = set(
        StakeOutcome.objects.filter(stake__in=stakes).values_list("stake_id", flat=True)
    )
    return [stake for stake in stakes if stake.pk not in already_resolved]


def resolve_stakes_for_completion(  # noqa: PLR0913
    *,
    beat: Beat,
    outcome: BeatOutcome,
    completion: BeatCompletion,
    progress: AnyStoryProgress | None,
    owner: str,
    explicit_participants: list[Persona] | None = None,
    outcome_tier: CheckOutcome | None = None,
    outcome_key: str = "",
    skip_effect_types: frozenset[str] = frozenset(),
    granted_items: list[ItemInstance] | None = None,
) -> list[StakeOutcome]:
    """Grade every open stake on a completing beat and fire the chosen branches.

    Called inside the atomic completion tail
    (world.stories.services.beats._create_completion_and_fire_pool), between
    the beat-level pool fire and resolve_open_activation - so the open
    activation is still readable for the audit FK.

    Participant resolution (same derivation as the beat-level pool fire,
    ``beats._resolve_participants_for_pool``, then everybody under the open
    contract when that names nobody) happens INSIDE this function,
    after the early return - an unstaked completion never pays the
    participant-derivation queries and can never be rolled back by a
    participant-resolution edge case.

    Semantics (#1770 pillars 11-12; #3559):
      - No stakes -> []. Idempotent: any stake that already has a StakeOutcome
        row is skipped.
      - Withdrawal (the party walked away) never reaches this function - it
        resolves through the separate resolve_stakes_for_withdrawal, which
        leaves the beat's own outcome untouched.
      - Otherwise the beat's outcome maps to a column (SUCCESS -> WIN,
        FAILURE/EXPIRED -> LOSS), with a data-where-it-exists override: an
        NPC_FATE stake whose subject's vitals read DEAD grades LOSS even on a
        beat-level SUCCESS (pillar 11 - the vitals write IS the grade).
      - ``outcome_key`` (#3561) - the authored option key the party's chosen
        route ended on (e.g. a mission scenario's terminal MissionOption.key)
        - selects a named branch within the graded column when one is
        authored for it; blank, or a key naming no branch, falls back to the
        column's plain default, same as before #3561.
      - The chosen column's authored branch fires its consequence pool
        (tier-aware, same guards/context as beat pools) and applies its writer
        payloads. A missing branch still writes a StakeOutcome with
        resolution=None (audit honesty - an unready contract that ran anyway).
      - escalates_to_risk stays recorded on the fired resolution for authoring;
        no automatic scene-spawn here (the fuse walk validates reachability).
      - ``granted_items`` (#4530) collects the items the WIN branches' reward lines minted, so
        the caller can link them to the deed settlement mints afterwards (a trophy).
    """
    from world.stories.services.beats import _resolve_participants_for_pool  # noqa: PLC0415
    from world.stories.services.stakes import get_open_activation  # noqa: PLC0415

    stakes = _open_stakes_for(beat)
    if not stakes:
        return []

    activation = get_open_activation(beat)
    participants = _resolve_participants_for_pool(
        completion=completion,
        progress=progress,
        owner=owner,
        explicit_participants=explicit_participants,
    )
    if not participants and activation is not None:
        # A table's fight names nobody: the contract has its own list of who took part.
        faces = [worn_persona_of_sheet(sheet) for sheet in activation.participant_sheets.all()]
        participants = [face for face in faces if face is not None]
    withdrawn_stake_ids = _withdrawn_consent_stake_ids(beat, stakes)

    outcomes: list[StakeOutcome] = []
    for stake in stakes:
        resolution, column = _select_stake_resolution(
            stake, outcome, withdrawn_stake_ids, outcome_key=outcome_key
        )
        outcomes.append(
            _fire_branch_and_record(
                stake=stake,
                resolution=resolution,
                column=column,
                method=StakeOutcomeMethod.MACHINE,
                activation=activation,
                progress=progress,
                owner=owner,
                participants=participants,
                outcome_tier=outcome_tier,
                skip_effect_types=skip_effect_types,
                granted_items=granted_items,
            )
        )
    return outcomes


@transaction.atomic
def resolve_stakes_for_withdrawal(
    beat: Beat,
    progress: AnyStoryProgress,
    participants: list[Persona],
) -> list[StakeOutcome]:
    """The party walked away (a fled or abandoned fight, #3559).

    Fires each open stake's authored WITHDRAWAL branch, records an empty
    outcome for stakes with none, and closes the contract. The beat's own
    outcome is not touched: walking away is neither success nor failure of
    the objective; the story routes on the beat as it stands.
    """
    from world.stories.services.stakes import (  # noqa: PLC0415
        get_open_activation,
        resolve_open_activation,
    )

    activation = get_open_activation(beat)
    if activation is None:
        return []
    owner = progress.story.owner
    branches = [
        (stake, _branch_for_column(stake, StakeResolutionColumn.WITHDRAWAL))
        for stake in _open_stakes_for(beat)
    ]
    # A fled or abandoned fight must end too: legend nobody can get is left out (#5849).
    skip_effect_types = _unpayable_legend_skip(beat, branches, owner, participants)
    outcomes = [
        _fire_branch_and_record(
            stake=stake,
            resolution=resolution,
            column=StakeResolutionColumn.WITHDRAWAL,
            method=StakeOutcomeMethod.MACHINE,
            activation=activation,
            progress=progress,
            owner=owner,
            participants=participants,
            outcome_tier=None,
            skip_effect_types=skip_effect_types,
        )
        for stake, resolution in branches
    ]
    resolve_open_activation(beat)
    return outcomes


def _unpayable_legend_skip(
    beat: Beat,
    branches: list[tuple[Stake, StakeResolution | None]],
    owner: str,
    participants: list[Persona],
) -> frozenset[str]:
    """LEGEND_AWARD, logged, when a branch awards legend that nobody can be given."""
    from world.checks.constants import EffectType  # noqa: PLC0415
    from world.stories.services.beats import _pool_has_legend_award  # noqa: PLC0415

    if owner != StoryOwner.GLOBAL and participants:
        return frozenset()
    if any(
        resolution is not None
        and resolution.consequence_pool_id is not None
        and _pool_has_legend_award(resolution.consequence_pool)
        for _stake, resolution in branches
    ):
        logger.warning("Beat %s: walking away pays no legend, nobody can be given it.", beat.pk)
    return frozenset({EffectType.LEGEND_AWARD})


def _select_stake_resolution(
    stake: Stake,
    outcome: BeatOutcome,
    withdrawn_stake_ids: set[int],
    *,
    outcome_key: str = "",
) -> tuple[StakeResolution | None, StakeResolutionColumn]:
    """Pick the (resolution, column) for a single open stake.

    A missing authored branch still returns its column with resolution=None -
    _fire_branch_and_record then writes an audit-honest StakeOutcome rather
    than skipping (#3559: withdrawal now resolves through its own function,
    so this never needs to leave a stake pending). The two branches mirror
    ``resolve_stakes_for_completion``:

    - revoked-consent subject (#1771 story 5): a WITHDRAWAL column is forced.
    - otherwise the beat outcome maps to a column (WIN/LOSS), with a
      lifecycle-state match (#1760) potentially selecting the other column,
      and ``outcome_key`` (#3561) potentially selecting a named branch within
      the chosen column.
    """
    if stake.pk in withdrawn_stake_ids:
        # #1771 story 5: the stake's treasured subject had its sign-off
        # withdrawn on this beat - a revoked-consent wager never grades
        # WIN/LOSS, even though the beat itself resolves normally.
        column = StakeResolutionColumn.WITHDRAWAL
        resolution = _branch_for_column(stake, column, outcome_key=outcome_key)
        return resolution, column
    column = _machine_column_for_stake(stake, outcome)
    resolution = _branch_for_column(
        stake,
        column,
        prefer_lifecycle_state=_subject_lifecycle_state(stake),
        outcome_key=outcome_key,
    )
    if resolution is not None:
        # A lifecycle-state match may have selected a branch on the
        # OTHER column (#1760 - e.g. a DEAD/CAPTURED override firing
        # LOSS on a beat-level SUCCESS); record the branch's actual
        # column, not the outcome-derived default.
        column = resolution.column
    return resolution, column


def _machine_column_for_stake(
    stake: Stake,  # noqa: ARG001
    outcome: BeatOutcome,
) -> StakeResolutionColumn:
    """Map the beat outcome to this stake's column (the polarity default).

    The specific branch within that polarity is selected separately by
    _branch_for_column's lifecycle-state match (#1760); this function only
    picks WIN vs LOSS. ``stake`` is unused now that the old is-dead override
    moved into _branch_for_column, but kept in the signature - callers pass
    it uniformly with the withdrawal branch lookups.
    """
    if outcome == BeatOutcome.SUCCESS:
        return StakeResolutionColumn.WIN
    return StakeResolutionColumn.LOSS


def _subject_lifecycle_state(stake: Stake) -> str | None:
    """The stake's NPC_FATE subject's current lifecycle_state, or None.

    None when the stake isn't NPC_FATE or has no resolvable subject sheet —
    callers treat None as "no machine-match signal available."
    """
    if stake.subject_kind != StakeSubjectKind.NPC_FATE or stake.subject_sheet_id is None:
        return None
    return stake.subject_sheet.lifecycle_state


def _withdrawn_consent_stake_ids(beat: Beat, stakes: list[Stake]) -> set[int]:
    """Ids of ``stakes`` whose treasured subject has a WITHDRAWN sign-off on ``beat``.

    #1771 story 5 (per-stake override, distinct from the whole-encounter
    ``resolve_stakes_for_withdrawal`` FLED/ABANDONED path, #3559): a player
    who withdraws a ``TreasuredSignoff`` mid-story must never have that
    stake grade WIN/LOSS at a later ordinary completion, even though
    sibling stakes grade normally. Batched — one query for the beat's
    withdrawn ``TreasuredSignoff`` rows, one for the ``TreasuredSubject``
    rows they point at — no query inside the loop over ``stakes``. Reuses
    ``boundaries._subject_identity`` (#1771 task 3) as the single identity-key
    definition also used by ``check_stake_boundaries``.
    """
    from world.boundaries.models import TreasuredSubject  # noqa: PLC0415
    from world.stories.models import TreasuredSignoff  # noqa: PLC0415
    from world.stories.services.boundaries import _subject_identity  # noqa: PLC0415

    treasured_ids = set(
        TreasuredSignoff.objects.filter(beat=beat, withdrawn_at__isnull=False).values_list(
            "treasured_subject_id", flat=True
        )
    )
    if not treasured_ids:
        return set()

    withdrawn_identities = {
        _subject_identity(
            subject_kind,
            subject_sheet_id,
            subject_item_id,
            subject_society_id,
            subject_organization_id,
            subject_label,
        )
        for (
            subject_kind,
            subject_sheet_id,
            subject_item_id,
            subject_society_id,
            subject_organization_id,
            subject_label,
        ) in TreasuredSubject.objects.filter(pk__in=treasured_ids).values_list(
            "subject_kind",
            "subject_sheet_id",
            "subject_item_id",
            "subject_society_id",
            "subject_organization_id",
            "subject_label",
        )
    }
    if not withdrawn_identities:
        return set()

    return {
        stake.pk
        for stake in stakes
        if _subject_identity(
            stake.subject_kind,
            stake.subject_sheet_id,
            stake.subject_item_id,
            stake.subject_society_id,
            stake.subject_organization_id,
            stake.subject_label,
        )
        in withdrawn_identities
    }


def _branch_for_column(
    stake: Stake,
    column: str,
    *,
    prefer_lifecycle_state: str | None = None,
    outcome_key: str = "",
) -> StakeResolution | None:
    """The stake's authored resolution for `column`, from the prefetch when present.

    #1760: when prefer_lifecycle_state is set, a branch whose
    machine_match_lifecycle_state equals it wins over everything else,
    including outcome_key, and over the outcome-derived column itself,
    searched across ALL of the stake's authored branches (not just `column`).
    This generalizes the old is-dead-only override (which forced LOSS
    regardless of the beat's WIN/LOSS polarity) to the full LifecycleState
    ladder: an authored branch's own column wins when its
    machine_match_lifecycle_state matches the subject's actual state, same as
    a dead NPC always graded LOSS even on a beat-level SUCCESS.

    #3561: absent a lifecycle match, a non-blank ``outcome_key`` (the
    authored option key the party's chosen route ended on, e.g. a mission
    scenario's terminal MissionOption.key) selects the branch in `column`
    whose own outcome_key equals it. Falls back to the plain (outcome_key="")
    default within `column` when outcome_key is blank or names no authored
    branch (preserves pre-#3561 single-branch-per-column content unchanged),
    and finally to the first authored branch in `column` when even the plain
    default is missing.
    """
    resolutions = stake.prefetched_resolutions
    if prefer_lifecycle_state:
        matched = next(
            (r for r in resolutions if r.machine_match_lifecycle_state == prefer_lifecycle_state),
            None,
        )
        if matched is not None:
            return matched
    candidates = [r for r in resolutions if r.column == column]
    if outcome_key:
        keyed = next((r for r in candidates if r.outcome_key == outcome_key), None)
        if keyed is not None:
            return keyed
    return next((r for r in candidates if r.outcome_key == ""), None) or next(
        iter(candidates), None
    )


def _fire_branch_and_record(  # noqa: PLR0913
    *,
    stake: Stake,
    resolution: StakeResolution | None,
    column: str,
    method: str,
    activation: StakeContractActivation | None,
    progress: AnyStoryProgress | None,
    owner: str,
    participants: list[Persona],
    outcome_tier: CheckOutcome | None = None,
    skip_effect_types: frozenset[str] = frozenset(),
    resolved_by: GMProfile | None = None,
    gm_notes: str = "",
    granted_items: list[ItemInstance] | None = None,
) -> StakeOutcome:
    """Claim one stake's audit row, then fire its branch (pool + writer payloads).

    Shared by the completion machine path and the withdrawal path.
    ``resolved_by``/``gm_notes`` are historical audit params from before #3561
    retired the GM constrained pick; no live caller passes them now, but the
    StakeOutcome fields they write remain (see StakeOutcome.resolved_by).

    Claim-before-pay (#1770 PR3 review): the StakeOutcome row is created
    FIRST — winning the ``unique_outcome_per_stake`` constraint is the claim.
    A losing concurrent create refetches and returns the winner's row WITHOUT
    firing anything, so two racing resolutions can never both pay the WIN
    rewards (or double-fire the pool/writers). The callers' ``.exists()``
    pre-checks remain the fast path. The caller's enclosing transaction still
    rolls the claim and its effects back together on a genuine error.
    """
    from world.stories.services.beats import _fire_pool_with_context  # noqa: PLC0415

    try:
        with transaction.atomic():
            outcome = StakeOutcome.objects.create(
                stake=stake,
                activation=activation,
                resolution=resolution,
                column=column,
                method=method,
                resolved_by=resolved_by,
                gm_notes=gm_notes,
            )
    except IntegrityError:
        existing = StakeOutcome.objects.filter(stake=stake).first()
        if existing is None:
            raise
        logger.info(
            "Stake %s already claimed by a concurrent resolution (outcome %s); "
            "not firing this branch again.",
            stake.pk,
            existing.pk,
        )
        return existing

    if resolution is not None:
        if resolution.consequence_pool_id is not None:
            _fire_pool_with_context(
                pool=resolution.consequence_pool,
                beat=stake.beat,
                progress=progress,
                owner=owner,
                participants=participants,
                outcome_tier=outcome_tier,
                skip_effect_types=skip_effect_types,
            )
        _apply_branch_writers(resolution, stake, participants)
        if column == StakeResolutionColumn.WIN:
            _apply_stake_rewards(resolution, stake, participants, activation, granted_items)
    else:
        logger.warning(
            "Stake %s resolved at column %r with no authored branch "
            "(unready contract ran anyway); recording resolution=None.",
            stake.pk,
            column,
        )
    _route_stake_outcome(stake, outcome, resolution)
    return outcome


def _route_stake_outcome(
    stake: Stake, outcome: StakeOutcome, resolution: StakeResolution | None
) -> None:
    """The resolved branch's story line goes to the story's Lead GM (#4101 decision 11).

    Scene-less by design: it reaches that GM wherever the stake resolved. An
    orphaned story (no primary table) prompts no one, as before. A blank
    ``narrative_summary`` still prompts (#4101 fix round 1, ruling R8-2) -- it
    is a "this stake resolved" notice even with nothing authored to read aloud,
    so there is no gate on ``room_text`` being non-empty. There is no authored
    fallback line to broadcast when nobody is listening at all (a muted Lead
    GM, or a Lead GM who is also the event's own subject) -- ``_deliver`` is a
    no-op, kept only for shape consistency with its siblings
    (``_route_miracle``/``_route_death``/``_route_ultimate_chosen``/
    ``_route_crossing``).

    The Lead GM lookup (``_fire_time_custody_actor``) runs INSIDE the same
    ``transaction.atomic()`` as ``route_narratable_event`` (#4101 fix round 1,
    ruling R8-1 shape) -- a ``DatabaseError`` from either is caught by the one
    ``except`` below, matching ``_route_miracle``'s scene-lookup placement. A
    bare ``return`` from inside that ``with`` block is a normal, non-exceptional
    exit (nothing was written yet) and leaves the function via the same path
    whether or not a GM was found.

    The concurrent-loser branch (``except IntegrityError: ... return existing``
    in ``_fire_branch_and_record``) returns before this ever runs, so a stake
    is routed at most once.
    """
    from world.gm.constants import GMPromptKind  # noqa: PLC0415
    from world.gm.prompt_services import route_narratable_event  # noqa: PLC0415
    from world.gm.types import NarratableEvent  # noqa: PLC0415

    def _deliver() -> None:
        return

    try:
        with transaction.atomic():
            lead_gm = _fire_time_custody_actor(stake.beat.episode.chapter.story)
            if lead_gm is None:
                return
            prompts = route_narratable_event(
                NarratableEvent(
                    kind=GMPromptKind.STAKE_OUTCOME,
                    scene=None,
                    character_sheet=None,
                    room_text=resolution.narrative_summary if resolution is not None else "",
                    stake_outcome=outcome,
                ),
                candidates=[lead_gm],
            )
    except DatabaseError:
        logger.exception(
            "Stake outcome routing failed to create GM prompts for stake %s (#4101).",
            stake.pk,
        )
        prompts = []
    if not prompts:
        _deliver()


# ---------------------------------------------------------------------------
# World-state writers
# ---------------------------------------------------------------------------


def _fire_time_custody_actor(story: Story) -> AccountDB | None:
    """Lead GM account of ``story``, the acting authority for fire-time custody (#2001 Task 4).

    Branch writers fire with no request user — the acting authority is the
    completing beat's own story's Lead GM account, so a ``CustodyClearance``
    THAT GM requested (and was granted) is honored. An orphaned story (no
    ``primary_table``) has no one to name — treated as no clearance possible,
    matching ``check_subject_custody``'s ``custodian_gm_username=None`` posture
    for orphaned protecting stories.

    If this Lead GM account also happens to be Django staff, the staff bypass
    inside ``check_subject_custody`` applies at fire time exactly as it would
    at authoring/writer-payload time — this is intended, not an oversight.
    Staff are unrestricted across the whole custody design (every enforcement
    point funnels through the same ``check_subject_custody`` seam, and staff
    is the first check inside it); fire time gets no separate, narrower rule
    just because there is no request user to inspect.
    """
    table = story.primary_table
    if table is None:
        return None
    return table.gm.account


def _custody_allows_fire_time_write(stake: Stake, scope: str) -> bool:
    """Cross-story custody re-check at branch-fire time (#2001 Task 4).

    ``acting_story`` is the completing beat's own story (``stake.beat.episode
    .chapter.story``) — a protection declared BY that same story never blocks
    it (``check_subject_custody``'s acting-story exemption); this only bites
    when a DIFFERENT story's ``StoryProtectedSubject`` guards the wagered
    subject and neither participation nor an active clearance covers the
    acting story's Lead GM. Mirrors ``custody_verdict_for_stake``'s identity
    derivation, but resolves the identity + acting story directly since the
    caller already has ``scope`` pinned to the specific writer about to fire.
    """
    from world.stories.services.boundaries import _subject_identity  # noqa: PLC0415
    from world.stories.services.custody import check_subject_custody  # noqa: PLC0415

    story = stake.beat.episode.chapter.story
    subject_identity = _subject_identity(
        stake.subject_kind,
        stake.subject_sheet_id,
        stake.subject_item_id,
        stake.subject_society_id,
        stake.subject_organization_id,
        stake.subject_label,
    )
    verdict = check_subject_custody(
        subject_identity=subject_identity,
        actor_account=_fire_time_custody_actor(story),
        scope=scope,
        acting_story=story,
    )
    return verdict.allowed


def _fire_writer_or_skip(  # noqa: PLR0913
    *,
    resolution: StakeResolution,
    stake: Stake,
    should_fire: bool,
    allowed: bool,
    write_fn: Callable[[], None],
    field_label: str,
    blocked_value: object,
) -> None:
    """Fire a branch writer when custody allows it; otherwise log and skip.

    Each writer skips-and-logs when blocked by cross-story custody rather than
    raising — a half-applicable branch must not roll back the completion.
    """
    if not should_fire:
        return
    if allowed:
        write_fn()
        return
    logger.warning(
        "StakeResolution %s: %s=%s blocked by cross-story custody on stake %s's subject; skipping.",
        resolution.pk,
        field_label,
        blocked_value,
        stake.pk,
    )


def _apply_branch_writers(
    resolution: StakeResolution,
    stake: Stake,
    participants: list[Persona] | None,
) -> None:
    """Apply a fired branch's structured world-state payloads (#1770 PR2).

    Each writer skips-and-logs when its subject is unresolvable rather than
    raising — a half-applicable branch must not roll back the completion.
    Captivity of a PC is deliberately NOT a branch write (pillar 12): capture
    arrives via terminal consequence pools / EffectType.CAPTURE.

    #2001 Task 4: before the lifecycle/forfeit (REMOVE) and standing (HARM)
    writers fire, re-check custody for the RESOLVING context — a stake on
    story A resolving writers against a subject protected by story B without
    clearance skips-and-logs that writer (mirroring this same function's
    unresolvable-subject skip-and-log posture); the StakeOutcome audit row is
    still recorded by the caller regardless.
    """
    needs_remove = (
        resolution.sets_subject_lifecycle
        or resolution.forfeits_subject_item
        or bool(resolution.transitions_subject_asset)
    )
    remove_allowed = (
        _custody_allows_fire_time_write(stake, CustodyScope.REMOVE) if needs_remove else True
    )
    harm_allowed = _custody_allows_fire_time_write(stake, CustodyScope.HARM)

    _fire_writer_or_skip(
        resolution=resolution,
        stake=stake,
        should_fire=bool(resolution.sets_subject_lifecycle),
        allowed=remove_allowed,
        write_fn=lambda: _write_subject_lifecycle(resolution, stake),
        field_label="sets_subject_lifecycle",
        blocked_value=resolution.sets_subject_lifecycle,
    )
    _fire_writer_or_skip(
        resolution=resolution,
        stake=stake,
        should_fire=resolution.forfeits_subject_item,
        allowed=remove_allowed,
        write_fn=lambda: _write_item_forfeit(resolution, stake),
        field_label="forfeits_subject_item",
        blocked_value=resolution.forfeits_subject_item,
    )
    _fire_writer_or_skip(
        resolution=resolution,
        stake=stake,
        should_fire=bool(resolution.transitions_subject_asset),
        allowed=remove_allowed,
        write_fn=lambda: _write_asset_transition(resolution, stake),
        field_label="transitions_subject_asset",
        blocked_value=resolution.transitions_subject_asset,
    )
    _fire_writer_or_skip(
        resolution=resolution,
        stake=stake,
        should_fire=resolution.subject_standing_delta != 0,
        allowed=harm_allowed,
        write_fn=lambda: _write_subject_standing(resolution, stake, participants),
        field_label="subject_standing_delta",
        blocked_value=resolution.subject_standing_delta,
    )
    _fire_writer_or_skip(
        resolution=resolution,
        stake=stake,
        should_fire=resolution.npc_regard_delta != 0,
        allowed=harm_allowed,
        write_fn=lambda: _write_npc_regard(resolution, stake, participants),
        field_label="npc_regard_delta",
        blocked_value=resolution.npc_regard_delta,
    )


def _write_subject_lifecycle(resolution: StakeResolution, stake: Stake) -> None:
    """set_lifecycle_state on the stake's subject sheet (NPC_FATE, non-player-held).

    Defense in depth on top of the serializer/clean validation: skip+log when
    the sheet is missing or player-held (pillar 12 — a PC's lifecycle is only
    ever written downstream of deal_harm).
    """
    from world.roster.services.activity import set_lifecycle_state  # noqa: PLC0415

    sheet = stake.subject_sheet
    if kills_in_non_lethal_story(stake, resolution.sets_subject_lifecycle):
        logger.warning(
            "StakeResolution %s: nobody dies in a non-lethal story; skipping.", resolution.pk
        )
        return
    if sheet is None:
        logger.warning(
            "StakeResolution %s: sets_subject_lifecycle=%r but stake %s has no "
            "subject_sheet; skipping.",
            resolution.pk,
            resolution.sets_subject_lifecycle,
            stake.pk,
        )
        return
    if sheet_is_player_held(sheet):
        logger.warning(
            "StakeResolution %s: refusing lifecycle write on player-held sheet %s "
            "(pillar 12); skipping.",
            resolution.pk,
            sheet.pk,
        )
        return
    set_lifecycle_state(sheet, resolution.sets_subject_lifecycle)


def _write_item_forfeit(resolution: StakeResolution, stake: Stake) -> None:
    """Soft-forfeit the stake's subject item (never hard-delete)."""
    from world.items.services.usage import forfeit_item_instance  # noqa: PLC0415

    item = stake.subject_item
    if item is None:
        logger.warning(
            "StakeResolution %s: forfeits_subject_item but stake %s has no subject_item; skipping.",
            resolution.pk,
            stake.pk,
        )
        return
    from world.items.services.natural_weapons import is_natural_weapon  # noqa: PLC0415

    if is_natural_weapon(item):
        # A natural weapon (#4898) is part of the body and cannot be lost on a stake.
        logger.warning(
            "StakeResolution %s: stake %s's subject_item is a natural weapon; skipping.",
            resolution.pk,
            stake.pk,
        )
        return
    forfeit_item_instance(
        item_instance=item,
        note=f"Forfeited — stake {stake.pk} resolved at {resolution.column}.",
    )


def _write_asset_transition(resolution: StakeResolution, stake: Stake) -> None:
    """Transition the stake's subject_asset to the authored status (#1905).

    Direct world-state writer mirroring sets_subject_lifecycle — fires when
    the resolution column resolves, guaranteed (not check-gated within a pool).
    For check-gated asset transitions, use the consequence_pool instead.
    Custody check is handled by the caller (_apply_branch_writers).
    """
    from world.assets.constants import AssetTransitionReason  # noqa: PLC0415
    from world.assets.services import transition_asset_status  # noqa: PLC0415

    asset = stake.subject_asset
    if asset is None:
        logger.warning(
            "StakeResolution %s: transitions_subject_asset=%r but stake %s has no "
            "subject_asset; skipping.",
            resolution.pk,
            resolution.transitions_subject_asset,
            stake.pk,
        )
        return
    transition_asset_status(
        asset,
        resolution.transitions_subject_asset,
        reason=AssetTransitionReason.CONSEQUENCE,
    )


def _apply_stake_rewards(
    resolution: StakeResolution,
    stake: Stake,
    participants: list[Persona] | None,
    activation: StakeContractActivation | None,
    granted_items: list[ItemInstance] | None = None,
) -> None:
    """Pay the WIN branch's authored reward lines (#1770 PR3, two-sided contract).

    The anti-farming gate (pillars 4/7/8): rewards fire ONLY from a locked
    activation that was ready and priced above effective NONE — no activation,
    an unready contract, or an over-leveled party (effective NONE) skips the
    payout entirely. Loss/withdrawal consequences are ungated (reality doesn't
    care; only the payout math does).

    The reward band is re-verified at pay time (#1770 PR3 review): the
    ``is_ready`` verdict frozen on the activation can go stale between
    activation and the beat's completion, so an out-of-band live total also
    skips the payout (banding bypass closed at both ends - the serializer
    refuses completed-beat edits, and the payout re-checks the band
    regardless).

    Delivery is per line x participant (ALL_EQUAL, mirroring mission reward
    distribution) through the SAME sink services the missions deed router
    dispatches to — never the deed-anchored router itself (it reads
    MissionDeedRecord rows, and stories must not depend on missions,
    ADR-0010). Same contract as the other writers: skip-and-log, never raise.
    Each line x participant delivery is wrapped so one line's unexpected
    failure (a downstream service error) never stops the beat's other reward
    lines or participants from being paid (#3566).
    """
    from world.stories.services.stakes import reward_band_problems_for_beat  # noqa: PLC0415

    lines = _reward_lines_for(resolution)
    if not lines:
        return
    if activation is None:
        logger.info(
            "Stake %s WIN: skipping %d reward line(s) — no contract activation recorded.",
            stake.pk,
            len(lines),
        )
        return
    if not activation.is_ready:
        logger.info(
            "Stake %s WIN: skipping %d reward line(s) — activation %s was not ready (%s).",
            stake.pk,
            len(lines),
            activation.pk,
            activation.readiness_notes,
        )
        return
    if activation.effective_risk == RenownRisk.NONE:
        logger.info(
            "Stake %s WIN: skipping %d reward line(s) — activation %s priced at "
            "effective NONE (over-leveled party pays nothing, pillar 4).",
            stake.pk,
            len(lines),
            activation.pk,
        )
        return
    if not participants:
        logger.info(
            "Stake %s WIN: skipping %d reward line(s) — no participants resolved "
            "for the completion.",
            stake.pk,
            len(lines),
        )
        return
    band_problems = reward_band_problems_for_beat(stake.beat)
    if band_problems:
        logger.warning(
            "Stake %s WIN: skipping %d reward line(s) — reward band violated at "
            "pay time (lines changed after activation?): %s",
            stake.pk,
            len(lines),
            "; ".join(band_problems),
        )
        return
    _deliver_all_lines(lines, participants, stake, granted_items)


def _deliver_all_lines(
    lines: list[StakeRewardLine],
    participants: list[Persona],
    stake: Stake,
    granted_items: list[ItemInstance] | None,
) -> None:
    """Deliver every line to every participant, one failure never stopping the rest, and
    collect the items ITEM lines minted into ``granted_items`` (#4530)."""
    for line in lines:
        for participant in participants:
            try:
                item = _deliver_reward_line(line, participant, stake)
                if item is not None and granted_items is not None:
                    granted_items.append(item)
            except Exception:
                logger.exception(
                    "StakeRewardLine %s: delivery to %s failed; continuing.",
                    line.pk,
                    participant.pk,
                )


def _reward_lines_for(resolution: StakeResolution) -> list[StakeRewardLine]:
    """The branch's reward lines — prefetched_reward_lines is the shared
    Prefetch/query interface (a cached_property, never None; #2386)."""
    return resolution.prefetched_reward_lines


def _deliver_reward_line(
    line: StakeRewardLine, participant: Persona, stake: Stake
) -> ItemInstance | None:
    """Deliver one reward line to one participant's sheet (skip-and-log).

    Returns the item an ITEM line minted (#4530), else None.

    ITEM mints a touchstone item on the participant's sheet directly; items
    have no roster-entry dependency (a held ItemInstance is a sheet fact).
    CLUE/CODEX both grant *knowledge*, which is a roster-entry fact (#3566):
    an NPC participant whose sheet carries no roster entry is skipped for
    those two sinks (logged, not raised) while MONEY/RESONANCE/ITEM still pay
    that same participant on other lines.
    """
    from world.currency.services import deliver_mission_money  # noqa: PLC0415
    from world.magic.constants import GainSource  # noqa: PLC0415
    from world.magic.services.resonance import grant_resonance  # noqa: PLC0415

    # Persona -> CharacterSheet is the _write_npc_standing bridge in reverse
    # (Persona.character_sheet is a non-null FK).
    sheet = participant.character_sheet
    if line.sink == StakeRewardSink.MONEY:
        deliver_mission_money(
            recipient_sheet=sheet,
            amount=line.amount,
            ref=f"stake:{stake.pk}",
            reason_label="stake reward",
        )
        return None
    if line.sink == StakeRewardSink.RESONANCE:
        if line.resonance is None:
            logger.warning(
                "StakeRewardLine %s: sink=RESONANCE but resonance is null "
                "(deleted after authoring?); skipping.",
                line.pk,
            )
            return None
        grant_resonance(sheet, line.resonance, line.amount, source=GainSource.STAKE_REWARD)
        return None
    if line.sink == StakeRewardSink.ITEM:
        if line.item_template is None:
            logger.warning(
                "StakeRewardLine %s: sink=ITEM but item_template is null "
                "(deleted after authoring?); skipping.",
                line.pk,
            )
            return None
        return grant_touchstone_item_to_character(
            character_sheet=sheet, template=line.item_template
        )
    if line.sink in (StakeRewardSink.CLUE, StakeRewardSink.CODEX):
        _deliver_knowledge_reward_line(line, participant, sheet)
        return None
    logger.warning(
        "StakeRewardLine %s: unknown sink %r; skipping.",
        line.pk,
        line.sink,
    )
    return None


def _deliver_knowledge_reward_line(
    line: StakeRewardLine, participant: Persona, sheet: CharacterSheet
) -> None:
    """Deliver a CLUE or CODEX reward line: both grant knowledge to a roster entry.

    Split out of ``_deliver_reward_line`` to keep that dispatcher's cyclomatic
    complexity in bounds (#3566). An NPC participant's sheet with no roster
    entry is skipped (logged, not raised); knowledge is a roster-entry fact.
    """
    roster_entry = sheet.roster_entry_or_none
    if roster_entry is None:
        logger.info(
            "StakeRewardLine %s: participant %s's sheet has no roster entry "
            "(NPC?); skipping knowledge delivery.",
            line.pk,
            participant.pk,
        )
        return
    if line.sink == StakeRewardSink.CLUE:
        if line.clue is None:
            logger.warning(
                "StakeRewardLine %s: sink=CLUE but clue is null "
                "(deleted after authoring?); skipping.",
                line.pk,
            )
            return
        grant_clue_target(line.clue, roster_entry)
        return
    if line.codex_entry is None:
        logger.warning(
            "StakeRewardLine %s: sink=CODEX but codex_entry is null "
            "(deleted after authoring?); skipping.",
            line.pk,
        )
        return
    grant_codex_entry(roster_entry, line.codex_entry)


def _write_subject_standing(
    resolution: StakeResolution,
    stake: Stake,
    participants: list[Persona] | None,
) -> None:
    """Adjust standing between the stake's subject and each participant (#1760).

    Dispatches on subject_kind: NPC_FATE writes NPCStanding via
    subject_sheet's primary persona (unchanged). FACTION writes
    SocietyReputation or OrganizationReputation via the participant's OWN
    persona (a society/org doesn't have a "primary persona" to be the other
    side of a pairwise standing row — reputation is persona-to-faction, not
    persona-to-persona).
    """
    if stake.subject_kind == StakeSubjectKind.NPC_FATE:
        _write_npc_standing(resolution, stake, participants)
    elif stake.subject_kind == StakeSubjectKind.FACTION:
        _write_faction_standing(resolution, stake, participants)


def _write_npc_standing(
    resolution: StakeResolution,
    stake: Stake,
    participants: list[Persona] | None,
) -> None:
    """Adjust NPCStanding between the subject's primary persona and each participant."""
    from world.npc_services.services import adjust_npc_affection  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    sheet = stake.subject_sheet
    if sheet is None:
        logger.warning(
            "StakeResolution %s: subject_standing_delta=%s but stake %s has no "
            "subject_sheet; skipping.",
            resolution.pk,
            resolution.subject_standing_delta,
            stake.pk,
        )
        return
    try:
        npc_persona = sheet.primary_persona
    except Persona.DoesNotExist:
        logger.warning(
            "StakeResolution %s: subject sheet %s has no primary persona; skipping standing delta.",
            resolution.pk,
            sheet.pk,
        )
        return
    if not participants:
        logger.warning(
            "StakeResolution %s: subject_standing_delta=%s but no participants "
            "resolved for the completion; skipping.",
            resolution.pk,
            resolution.subject_standing_delta,
        )
        return
    for participant in participants:
        adjust_npc_affection(participant, npc_persona, delta=resolution.subject_standing_delta)


def _write_npc_regard(
    resolution: StakeResolution,
    stake: Stake,
    participants: list[Persona] | None,
) -> None:
    """Fire the subject's primary persona's pre-authored NpcRegard delta against each
    participant (#2039)."""
    from world.npc_services.constants import NpcRegardEventReason  # noqa: PLC0415
    from world.npc_services.regard import record_npc_regard_event  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    sheet = stake.subject_sheet
    if sheet is None:
        logger.warning(
            "StakeResolution %s: npc_regard_delta=%s but stake %s has no subject_sheet; skipping.",
            resolution.pk,
            resolution.npc_regard_delta,
            stake.pk,
        )
        return
    try:
        npc_persona = sheet.primary_persona
    except Persona.DoesNotExist:
        logger.warning(
            "StakeResolution %s: subject sheet %s has no primary persona; skipping regard delta.",
            resolution.pk,
            sheet.pk,
        )
        return
    if not participants:
        logger.warning(
            "StakeResolution %s: npc_regard_delta=%s but no participants "
            "resolved for the completion; skipping.",
            resolution.pk,
            resolution.npc_regard_delta,
        )
        return
    for participant in participants:
        record_npc_regard_event(
            holder_persona=npc_persona,
            target=participant,
            amount=resolution.npc_regard_delta,
            reason=NpcRegardEventReason.STAKE_RESOLUTION,
            source_stake_resolution=resolution,
        )


def _write_faction_standing(
    resolution: StakeResolution,
    stake: Stake,
    participants: list[Persona] | None,
) -> None:
    """Adjust SocietyReputation/OrganizationReputation for each participant (#1760).

    Exactly one of subject_society/subject_organization is set per the
    payload validation gate — checks society first, matching how Stake's own
    FACTION-kind serializer validation orders the pair.
    """
    from world.societies.constants import OrganizationReputationCause  # noqa: PLC0415
    from world.societies.renown import (  # noqa: PLC0415
        bump_organization_reputation,
        bump_society_reputation,
    )

    if not participants:
        logger.warning(
            "StakeResolution %s: subject_standing_delta=%s but no participants "
            "resolved for the completion; skipping.",
            resolution.pk,
            resolution.subject_standing_delta,
        )
        return
    if stake.subject_society_id is not None:
        for participant in participants:
            bump_society_reputation(
                participant, stake.subject_society, resolution.subject_standing_delta
            )
    elif stake.subject_organization_id is not None:
        for participant in participants:
            bump_organization_reputation(
                participant,
                stake.subject_organization,
                resolution.subject_standing_delta,
                cause=OrganizationReputationCause.STAKE_RESOLVED,
                stake_resolution=resolution,
            )
    else:
        logger.warning(
            "StakeResolution %s: FACTION stake %s has neither subject_society "
            "nor subject_organization set; skipping.",
            resolution.pk,
            stake.pk,
        )
