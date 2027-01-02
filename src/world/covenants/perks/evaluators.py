"""Situation evaluator registry for per-vow situational perks (#2536, Task 2;
parameterized #2623 Task 3).

Every registered evaluator has signature ``(ctx: SituationContext, params:
SituationParams) -> bool``, registered under a ``Situation`` value via
``@register(Situation.X)``. Rules (spec §1, enforced by convention here, not
by the type system):

- Pure read — no writes, ever.
- At most one query, or a small fixed number of BATCHED queries when a
  single query cannot express the read (documented per-evaluator below);
  never a query inside a Python loop (repo-wide "no queries in loops" rule).
- Missing required context (``None`` field, absent resolution shape) ->
  ``False``. A combat-positioning evaluator simply never holds outside
  combat; a DB-state evaluator evaluates anywhere.
- ``params`` (#2623 spec §2) carries the authored row's parameter columns —
  ``NO_PARAMS`` for every pre-#2623 row shape. A blank/``None`` field on
  ``params`` means "use this evaluator's documented module-constant default"
  UNLESS the situation's ``SITUATION_PARAM_SPECS`` entry marks the field
  required (``perks/constants.py``), in which case a blank value means the
  situation never holds — see ``attacker_affinity``'s required ``affinity``.
  Evaluators that read no params at all still accept the argument (signature
  uniformity across the registry) and simply ignore it.

Import direction (ADR-0010): this module is part of ``world.covenants`` and
reaches into ``world.combat`` / ``world.conditions`` / ``world.magic`` /
``world.npc_services`` / ``world.scenes`` — always at FUNCTION level
(``# noqa: PLC0415``), never at module level, so those apps never import back.

**No GM override exists here, deliberately (ADR-0240, #3387).** Every
evaluator above is a pure function of live state with no narration-only
bypass — a GM cannot force a Situation true by fiat. Before proposing one,
read ADR-0240: GMs are responsible for making the situation genuinely true
(positioning, encounter settings, an authored flag), not for asserting it
past these evaluators.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING

from world.covenants.perks.constants import (
    MOMENT_SITUATIONS,
    Situation,
    SituationOriginSide,
)
from world.covenants.perks.context import SituationContext, SituationParams
from world.magic.services.entity_affinity import entity_affinity

if TYPE_CHECKING:
    from django.db.models import Q
    from evennia.objects.models import ObjectDB

    from typeclasses.characters import Character
    from world.character_sheets.models import CharacterSheet
    from world.combat.models import (
        Clash,
        CombatEncounter,
        CombatOpponent,
        CombatParticipant,
        CombatRoundAction,
    )
    from world.conditions.models import ConditionInstance
    from world.magic.types.aura import ActingAura
    from world.mechanics.models import Property

SITUATION_EVALUATORS: dict[str, Callable[[SituationContext, SituationParams], bool]] = {}

#: Situations that can name the ally whose action made them true (#5092): each finder
#: returns that ally's CharacterSheet id (== their character's ObjectDB id) or None. A perk
#: whose announce line uses ``{ally}`` needs one of these among its situations
#: (``VowSituationalPerk.clean``); the announce asks the finder only when the line uses it.
#: Not here, deliberately: ALLY_LOW_HEALTH and BARRIER_CONTESTED (no ally acted to make
#: them true) and every situation that is not about an ally.
SITUATION_ALLY_FINDERS: dict[str, Callable[[SituationContext, SituationParams], int | None]] = {}

# --- Module-tuned thresholds (spec §1's "document the threshold as a module
# constant" instruction) ---

#: SURROUNDED fires at >= this many active EngagementLock rows on the subject.
SURROUNDED_LOCK_THRESHOLD = 2

#: ALLY_LOW_HEALTH fires when a covenant-mate's health_percentage falls below
#: this fraction (mirrors vitals.constants.PERMANENT_WOUND_THRESHOLD = 0.50 —
#: the "Last Bulwark" rung-1 calibration from the spec's worked examples).
ALLY_LOW_HEALTH_FRACTION = 0.5

#: TARGET_FAVORABLY_DISPOSED fires at NPCStanding.affection >= this value.
#: Any positive standing counts as "favorable" — apply_social_disposition_delta
#: (world/npc_services/social_disposition.py) only ever writes positive deltas
#: today (_TIER_DELTA has no negative entries), so 1 is the natural floor.
FAVORABLY_DISPOSED_MIN_AFFECTION = 1


def register(
    situation: str,
) -> Callable[
    [Callable[[SituationContext, SituationParams], bool]],
    Callable[[SituationContext, SituationParams], bool],
]:
    """Decorator registering an evaluator function under a ``Situation`` value."""

    def _decorator(
        func: Callable[[SituationContext, SituationParams], bool],
    ) -> Callable[[SituationContext, SituationParams], bool]:
        SITUATION_EVALUATORS[situation] = func
        return func

    return _decorator


def register_ally_finder(
    situation: str,
) -> Callable[
    [Callable[[SituationContext, SituationParams], int | None]],
    Callable[[SituationContext, SituationParams], int | None],
]:
    """Decorator registering an ally finder under a ``Situation`` value (#5092). The
    situation's boolean evaluator is ``finder(...) is not None``, so the two never drift."""

    def _decorator(
        func: Callable[[SituationContext, SituationParams], int | None],
    ) -> Callable[[SituationContext, SituationParams], int | None]:
        SITUATION_ALLY_FINDERS[situation] = func
        return func

    return _decorator


def _origin_side_matches(encounter: CombatEncounter, origin_side: str) -> bool:
    """Directed-origin gate (#2623 spec §3): blank = side-blind; a non-blank
    side with a NULL ``initiated_by_pc_side`` never holds (direction
    unprovable). v1 side model: the subject is always a PC, so PC side =
    "ours"."""
    if not origin_side:
        return True
    if encounter.initiated_by_pc_side is None:
        return False
    if origin_side == SituationOriginSide.OURS:
        return encounter.initiated_by_pc_side
    return not encounter.initiated_by_pc_side


def _resolution_participant(resolution: object | None) -> CombatParticipant | None:
    """Duck-read ``resolution.participant``, or None outside combat.

    ``SituationContext.resolution`` is deliberately typed loosely (``object |
    None`` — a ``CombatRoundContext`` in combat, a check-pipeline context
    otherwise, or ``None``; see the ``SituationContext`` docstring's "duck-
    read" convention) — there is no shared base class to type-narrow against.
    This is the SINGLE place every combat-positioning evaluator reads
    ``.participant`` off it, so one suppression covers every call site
    instead of repeating the raw ``getattr`` at each of them.
    """
    return getattr(resolution, "participant", None)  # noqa: GETATTR_LITERAL


def _resolve_companion_owner_character(objdb: ObjectDB | None) -> Character | None:
    """If objdb is a companion's ObjectDB, return the companion's owner's Character.

    Returns None when objdb is not a companion object or the companion has no
    owner. Used by provenance evaluators to bridge companion-applied conditions
    back to the owner for covenant-mate scoping (#2666).
    """
    if objdb is None:
        return None
    from world.companions.models import Companion  # noqa: PLC0415

    try:
        companion = Companion.objects.get(objectdb=objdb)
    except Companion.DoesNotExist:
        return None
    return companion.owner.character


def _companion_order_owner_matches_covenant(
    encounter: object,
    round_number: int,
    holder_covenant_ids: frozenset[int],
    target_opponent_id: int | None = None,
) -> bool:
    """Check if a companion ATTACK_TARGET order owner is a covenant-mate (#2666).

    Shared by ``enemy_held_by_ally`` and ``barrier_contested``. When
    ``target_opponent_id`` is set, filters to orders targeting that opponent;
    when None, checks any ATTACK_TARGET order in the encounter.
    """
    return (
        _companion_order_mate_owner_id(
            encounter, round_number, holder_covenant_ids, target_opponent_id
        )
        is not None
    )


def _companion_order_mate_owner_id(
    encounter: object,
    round_number: int,
    holder_covenant_ids: frozenset[int],
    target_opponent_id: int | None = None,
) -> int | None:
    """The sheet id of a covenant-mate whose companion holds an ATTACK_TARGET order, or
    None (#2666; the owner is the ally a perk names, #5092)."""
    from world.companions.constants import CompanionOrderKind  # noqa: PLC0415
    from world.companions.models import CompanionOrder  # noqa: PLC0415
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    filters = {
        "encounter": encounter,
        "round_number": round_number,
        "order_kind": CompanionOrderKind.ATTACK_TARGET,
    }
    if target_opponent_id is not None:
        filters["target_opponent_id"] = target_opponent_id

    companion_orders = list(
        CompanionOrder.objects.filter(**filters).select_related("companion__owner")
    )
    if not companion_orders:
        return None

    order_owner_ids = {order.companion.owner_id for order in companion_orders}
    return (
        CharacterCovenantRole.objects.filter(
            character_sheet_id__in=order_owner_ids,
            covenant_id__in=holder_covenant_ids,
            left_at__isnull=True,
        )
        .order_by("character_sheet_id")
        .values_list("character_sheet_id", flat=True)
        .first()
    )


def _melee_state(ctx: SituationContext) -> bool | None:
    """Shared read for AT_RANGE/IN_MELEE. Returns True (melee), False (range),
    or None (undetermined — no participant, unplaced, or no engaged enemy).

    Data source, verified: ``CombatParticipant.current_position``
    (``world/combat/models.py:1057``, a cached ``Position`` lookup via
    ``world.areas.positioning.services.position_of``), the subject's active
    ``EngagementLock`` rows (``world/combat/models.py:3011`` — the queryable
    "currently duelling me" relation; the position graph has no direct
    per-participant "who am I engaged with" edge of its own), and a single
    BATCHED ``ObjectPosition`` lookup (``world/areas/positioning/models.py:363``)
    for every locked opponent's position at once (never one query per lock —
    "no queries in loops"). Three total queries: current_position, the lock
    list, the batched opponent-position lookup.

    Caveat: ``EngagementLock.opponent`` FKs to ``CombatOpponent``, an
    NPC-only model (``world/combat/models.py:378``) — no PC-vs-PC
    ``EngagementLock`` row shape exists; PvP tracks engagement via the
    separate ``Clash``/``ClashContribution`` family instead. So AT_RANGE and
    IN_MELEE are silently NPC-opponent-only, matching how the combat
    engagement model works today.
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return None
    subject_position = participant.current_position
    if subject_position is None:
        return None

    from world.combat.constants import EngagementLockStatus  # noqa: PLC0415
    from world.combat.models import EngagementLock  # noqa: PLC0415

    opponent_objectdb_ids = list(
        EngagementLock.objects.filter(
            participant=participant,
            status=EngagementLockStatus.ACTIVE,
        ).values_list("opponent__objectdb_id", flat=True)
    )
    if not opponent_objectdb_ids:
        return None

    from world.areas.positioning.models import ObjectPosition  # noqa: PLC0415

    enemy_position_ids = set(
        ObjectPosition.objects.filter(objectdb_id__in=opponent_objectdb_ids).values_list(
            "position_id", flat=True
        )
    )
    return subject_position.pk in enemy_position_ids


@register(Situation.AT_RANGE)
def at_range(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """See ``_melee_state``. AT_RANGE holds when engaged but none are adjacent.

    Reads no params (absent from ``SITUATION_PARAM_SPECS``)."""
    return _melee_state(ctx) is False


@register(Situation.IN_MELEE)
def in_melee(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """See ``_melee_state``. IN_MELEE holds when an engaged enemy shares position.

    Reads no params (absent from ``SITUATION_PARAM_SPECS``)."""
    return _melee_state(ctx) is True


@register(Situation.SURROUNDED)
def surrounded(ctx: SituationContext, params: SituationParams) -> bool:
    """Subject has >= the authored (or ``SURROUNDED_LOCK_THRESHOLD`` default)
    count of active EngagementLock rows (#2623 spec §2: optional
    ``count_threshold`` param, ``SITUATION_PARAM_SPECS``).

    Data source, verified: ``EngagementLock`` (``world/combat/models.py:3011``),
    filtered on the subject's participant + ``status=ACTIVE``. Adjacency is
    approximated via lock count rather than the position graph — an
    EngagementLock IS the queryable "currently fighting me" relation and
    stays a single ``.count()`` query; the heavier position-graph batch that
    AT_RANGE/IN_MELEE already pay for is not duplicated here. One query.

    Caveat: like AT_RANGE/IN_MELEE (see ``_melee_state``), ``EngagementLock``
    only ever tracks PC-vs-NPC engagement (``.opponent`` FKs to the NPC-only
    ``CombatOpponent`` model) — PvP uses ``Clash`` instead. SURROUNDED is
    silently NPC-opponent-only, even though "surrounded" reads as a general
    term.
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False

    from world.combat.constants import EngagementLockStatus  # noqa: PLC0415
    from world.combat.models import EngagementLock  # noqa: PLC0415

    count = EngagementLock.objects.filter(
        participant=participant,
        status=EngagementLockStatus.ACTIVE,
    ).count()
    threshold = (
        params.count_threshold if params.count_threshold is not None else SURROUNDED_LOCK_THRESHOLD
    )
    return count >= threshold


def _distraction_condition_instance(bearer_id: int) -> ConditionInstance | None:
    """Shared lookup for TARGET_DISTRACTED / TARGET_SWAYED_BY_ALLY.

    *bearer_id* is the ObjectDB id that bears the target's conditions (see
    ``_target_bearer_id``): a sheet-backed target's character, or in combat the
    NPC opponent the subject declared as this round's target (#5020).

    Data source, verified: ``ConditionInstance.source_technique``
    (``world/conditions/models.py:1238``) + ``TechniqueFunctionTag``
    (``world/magic/models/techniques.py:609`` — "the SHARED vocabulary both
    per-vow specialties (#2443) and situational perks (#2536) target",
    ``world/magic/constants.py:20``). An active (``resolved_at`` null)
    condition on the bearer whose applying technique carries the
    DISTRACTION or CHARM ``TechniqueFunction`` tag. One query. ``.distinct()``
    guards against the M2M-shaped join (``function_tags``) returning
    duplicate ``ConditionInstance`` rows when a technique carries both tags.
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.magic.constants import TechniqueFunction  # noqa: PLC0415

    return (
        ConditionInstance.objects.filter(
            target_id=bearer_id,
            resolved_at__isnull=True,
            source_technique__function_tags__function__in=[
                TechniqueFunction.DISTRACTION,
                TechniqueFunction.CHARM,
            ],
        )
        .select_related("source_character")
        .distinct()
        .first()
    )


@register(Situation.TARGET_DISTRACTED)
def target_distracted(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """See ``_distraction_condition_instance``. The target is ``ctx.target``'s
    character, or in combat the NPC opponent the subject declared as this round's
    target (``_target_bearer_id``, #5020). False when there is neither.

    Reads no params (absent from ``SITUATION_PARAM_SPECS``)."""
    bearer_id = _target_bearer_id(ctx)
    if bearer_id is None:
        return False
    return _distraction_condition_instance(bearer_id) is not None


@register(Situation.TARGET_SWAYED_BY_ALLY)
def target_swayed_by_ally(ctx: SituationContext, params: SituationParams) -> bool:
    """See ``_target_swayed_by_ally_applier``."""
    return _target_swayed_by_ally_applier(ctx, params) is not None


@register_ally_finder(Situation.TARGET_SWAYED_BY_ALLY)
def _target_swayed_by_ally_applier(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
) -> int | None:
    """Same condition as TARGET_DISTRACTED, applied by holder or a covenant-mate.

    Deliberately reads HISTORY via ``shares_covenant_with`` (ACTIVE membership
    only), NOT the membership+co-presence "covenant-mate" rule
    ``perks.services`` uses for beneficiary group membership — see that
    module's docstring ("What counts as a covenant-mate") for why the two
    questions differ.

    Data source, verified: ``ConditionInstance.source_character``
    (``world/conditions/models.py:1230`` — "Character who applied this
    condition", an ``ObjectDB`` FK) + ``Character.shares_covenant_with``
    (``typeclasses/characters.py:247`` — reads the cached covenant-role
    handler, "used by the reactive-filter ``shares_covenant`` op"). One query
    for the condition instance; ``shares_covenant_with`` is a cached-handler
    read (no fresh query once the handler is warm). Reads no params (absent
    from ``SITUATION_PARAM_SPECS``). The target is resolved as in
    ``target_distracted`` (an NPC opponent counts, #5020).
    """
    bearer_id = _target_bearer_id(ctx)
    if ctx.holder is None or bearer_id is None:
        return None
    instance = _distraction_condition_instance(bearer_id)
    if instance is None or instance.source_character is None:
        return None
    return _applier_if_holder_or_mate(instance.source_character, ctx.holder.character)


def _applier_if_holder_or_mate(applier: ObjectDB, holder_character: object) -> int | None:
    """The id of whoever laid a condition, when it was the holder or a covenant-mate.

    Companion-as-mate bridge: a companion's condition counts as its owner's (#2666), and
    the owner is the one named.
    """
    if applier == holder_character:
        return applier.pk
    companion_owner = _resolve_companion_owner_character(applier)
    effective_applier = companion_owner if companion_owner is not None else applier
    if effective_applier.shares_covenant_with(holder_character):
        return effective_applier.pk
    return None


def _target_declared_action(ctx: SituationContext) -> CombatRoundAction | None:
    """Resolve the target's declared ``CombatRoundAction`` this round, or None.

    Split out of ``target_focused_elsewhere`` purely to keep that function's
    branch count under the repo's return-statement lint threshold — same
    single query described there.
    """
    if ctx.target is None or ctx.subject is None:
        return None
    participant = _resolution_participant(ctx.resolution)
    encounter_id = participant.encounter_id if participant is not None else None
    if encounter_id is None:
        return None

    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant, CombatRoundAction  # noqa: PLC0415

    target_participant = (
        CombatParticipant.objects.filter(
            character_sheet=ctx.target,
            encounter_id=encounter_id,
            status=ParticipantStatus.ACTIVE,
        )
        .select_related("encounter")
        .first()
    )
    if target_participant is None:
        return None

    return (
        CombatRoundAction.objects.filter(
            participant=target_participant,
            round_number=target_participant.encounter.round_number,
        )
        .select_related("focused_ally_target__character_sheet", "rally_target__character_sheet")
        .first()
    )


def _opponent_focused_elsewhere(opponent: CombatOpponent, striker: CombatParticipant) -> bool:
    """Is *opponent*'s plan this round aimed at someone other than *striker*? (#5020)

    The plan is fixed before anyone resolves (``resolve_round`` selects NPC
    actions and matures wind-ups first). An attack this round
    (``CombatOpponentAction``) wins: True when it has at least one target and
    *striker* is not among its participant targets; an attack that includes
    the striker is still on the striker (owner ruling 1). With no attack, an
    unmatured telegraphed wind-up (``PendingOpponentAttack``) at a specific
    participant other than *striker* counts (ruling 2); a place-covering
    wind-up (null ``target``) does not. No plan at all is not focus elsewhere
    (ruling 3). Two queries at most; ``values_list`` over the two target M2Ms
    reads ids without touching the shared action instances.
    """
    from world.combat.models import CombatOpponentAction, PendingOpponentAttack  # noqa: PLC0415

    round_number = striker.encounter.round_number
    rows = list(
        CombatOpponentAction.objects.filter(
            opponent=opponent, round_number=round_number
        ).values_list("targets", "opponent_targets")
    )
    if rows:
        participant_ids = {pid for pid, _ in rows if pid is not None}
        if striker.pk in participant_ids:
            return False
        return bool(participant_ids) or any(oid is not None for _, oid in rows)
    windup_target_ids = set(
        PendingOpponentAttack.objects.filter(
            opponent=opponent, resolves_round__gt=round_number
        ).values_list("target_id", flat=True)
    )
    windup_target_ids.discard(None)
    return bool(windup_target_ids) and striker.pk not in windup_target_ids


@register(Situation.TARGET_FOCUSED_ELSEWHERE)
def target_focused_elsewhere(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
) -> bool:
    """The target is busy with someone other than the subject this round.

    NPC target (#5020, the case #2536 wrote this situation for: "bonus
    attacking enemies focused on someone else"): when the subject declared an
    NPC opponent as this round's target (``_subject_focused_opponent``), the
    answer is that NPC's own plan for the round, read by
    ``_opponent_focused_elsewhere``. "Elsewhere" means not on the subject, the
    one striking, so a covenant-ally perk reads the mate's strike (ruling 4).
    Persona-linked NPCs take this branch too.

    Ally target (a sheet-backed ``ctx.target`` and no NPC opponent declared):
    the ally's own ``CombatRoundAction`` this round (``_target_declared_action``).
    A ``focused_opponent_target`` is an NPC, never the subject, so its presence
    alone means "elsewhere"; a ``focused_ally_target``, else the ally a declared
    Rally still names (#3771), is compared against the subject directly.

    Three queries at most. Reads no params (absent from
    ``SITUATION_PARAM_SPECS``). False outside combat.
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is not None:
        opponent = _subject_focused_opponent(participant)
        if opponent is not None:
            return _opponent_focused_elsewhere(opponent, participant)
    action = _target_declared_action(ctx)
    if action is None:
        return False
    if action.focused_opponent_target_id is not None:
        return True
    if action.focused_ally_target_id is not None:
        return action.focused_ally_target.character_sheet_id != ctx.subject.pk
    from world.combat.services.declarations.rally import rally_survives  # noqa: PLC0415

    if rally_survives(action):
        return action.rally_target.character_sheet_id != ctx.subject.pk
    return False


@register(Situation.ALLY_LOW_HEALTH)
def ally_low_health(ctx: SituationContext, params: SituationParams) -> bool:
    """Any covenant-mate of the holder is below the authored (or
    ``ALLY_LOW_HEALTH_FRACTION`` default) health fraction (#2623 spec §2:
    optional ``threshold_percent`` param — an authored percent, e.g. 25 means
    "below 25% health," converted to the same 0-1 fraction scale
    ``health_percentage`` uses).

    "Ally" scoping rule (Tehom's 2026-07-20 reversal of #2536's slice-1
    ruling): a candidate mate counts if they hold a non-departed
    (``CharacterCovenantRole.left_at__isnull=True``,
    ``world/covenants/models.py:649``) role in a covenant the HOLDER is also
    actively engaged in AND are co-present in the same encounter roster
    (below) — the mate's OWN ``engaged`` flag is irrelevant. A KO'd or
    disengaged covenant-mate still in the fight keeps counting toward this
    situation — Last Bulwark-style perks must fire hardest exactly when mates
    are going down, not stop firing the moment they do (no death-spiral). This
    matches ``services._ally_candidates``'s group definition, which this
    function deliberately mirrors. Leaving the encounter (FLED/REMOVED) still
    drops a mate — that's the co-presence half of the roster query below, not
    the covenant-membership query, and is unchanged by this reversal.

    Data source, verified: ``CharacterVitals.health_percentage``
    (``world/vitals/models.py:100``) for every ACTIVE ``CombatParticipant`` in
    the subject's resolution encounter (the only queryable roster available
    off ``resolution``). Membership is resolved with a FIXED number of
    queries regardless of roster size (never a query inside a Python loop —
    "no queries in loops"): one roster query (``select_related`` to avoid
    N+1 on vitals), one cached-handler read of the holder's active covenant
    ids (``Character.active_covenant_ids()`` — no query once the handler is
    warm), and one single BATCHED ``CharacterCovenantRole`` query across
    every candidate mate's ``character_sheet`` (filtered to the holder's
    covenant ids + non-departed) to build the mate set, compared in Python
    against each mate's health. Three queries total, fixed.
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None or ctx.holder is None:
        return False
    holder_character = ctx.holder.character
    if holder_character is None:
        return False

    holder_covenant_ids = holder_character.active_covenant_ids()
    if not holder_covenant_ids:
        return False

    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant as _CombatParticipant  # noqa: PLC0415
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    mates = list(
        _CombatParticipant.objects.filter(
            encounter_id=participant.encounter_id,
            status=ParticipantStatus.ACTIVE,
        )
        .exclude(character_sheet=ctx.holder)
        .select_related("character_sheet__vitals")
    )

    mate_sheet_ids = set(
        CharacterCovenantRole.objects.filter(
            character_sheet_id__in=[m.character_sheet_id for m in mates],
            covenant_id__in=holder_covenant_ids,
            left_at__isnull=True,
        ).values_list("character_sheet_id", flat=True)
    )
    if not mate_sheet_ids:
        return False

    fraction = (
        params.threshold_percent / 100
        if params.threshold_percent is not None
        else ALLY_LOW_HEALTH_FRACTION
    )
    for mate in mates:
        if mate.character_sheet_id not in mate_sheet_ids:
            continue
        try:
            vitals = mate.character_sheet.vitals
        except CharacterVitals.DoesNotExist:
            continue
        if vitals.health_percentage < fraction:
            return True
    return False


@register(Situation.DURING_NEGOTIATION)
def during_negotiation(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """Subject is in an active Scene and NOT resolving via a combat context.

    Simplest honest version per the plan (no dedicated social/parley scene
    marker exists yet): a subject currently inside a ``CombatRoundContext``
    (``resolution.participant`` present) is never "negotiating"; otherwise,
    an active room-scoped RP ``Scene`` at the subject's location — via
    ``get_active_scene`` (``world/scenes/interaction_services.py:38``) —
    counts as a negotiation/social context. ``get_active_scene`` already
    excludes Battle-backed scenes on its own, but that alone would NOT
    exclude an ordinary ``CombatEncounter``'s backing Scene (a
    ``CombatEncounter`` is not a ``Battle``) — the explicit
    ``resolution.participant`` check above is what actually guards against a
    false positive during real PC/NPC combat. One query (cached on the
    location after the first lookup). Reads no params (absent from
    ``SITUATION_PARAM_SPECS``).
    """
    if ctx.subject is None:
        return False
    if _resolution_participant(ctx.resolution) is not None:
        return False

    character = ctx.subject.character
    if character is None:
        return False

    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    return get_active_scene(character.location) is not None


@register(Situation.TARGET_FAVORABLY_DISPOSED)
def target_favorably_disposed(ctx: SituationContext, params: SituationParams) -> bool:
    """Target's NPCStanding.affection toward holder is >= the authored (or
    ``FAVORABLY_DISPOSED_MIN_AFFECTION`` default) minimum (#2623 spec §2:
    optional ``count_threshold`` param, ``SITUATION_PARAM_SPECS``).

    Data source, verified: ``NPCStanding`` (``world/npc_services/models.py:44``
    — "Per-(PC persona, NPC persona) durable disposition"), the exact ledger
    ``apply_social_disposition_delta`` (``world/npc_services/social_disposition.py``)
    mutates on a landed charm/flirt/social success — matching the spec's
    "favorable from a landed charm/flirt/social success" wording verbatim.
    Scoped to ``persona=holder's persona, npc_persona=target's persona``; a
    PC target (no matching row can exist by construction) correctly reads
    False rather than needing a special case. One query (plus persona
    resolution, itself a cached FK read via ``CharacterSheet.primary_persona``).
    """
    if ctx.holder is None or ctx.target is None:
        return False

    from world.npc_services.models import NPCStanding  # noqa: PLC0415
    from world.scenes.services import (  # noqa: PLC0415
        MissingPrimaryPersonaError,
        persona_for_character,
    )

    try:
        holder_persona = persona_for_character(ctx.holder.character)
        target_persona = persona_for_character(ctx.target.character)
    except MissingPrimaryPersonaError:
        return False

    minimum = (
        params.count_threshold
        if params.count_threshold is not None
        else FAVORABLY_DISPOSED_MIN_AFFECTION
    )
    return NPCStanding.objects.filter(
        persona=holder_persona,
        npc_persona=target_persona,
        affection__gte=minimum,
    ).exists()


@register(Situation.CHAMPION_DUEL)
def champion_duel(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """True when the SUBJECT is a participant in a Champion-duel combat encounter.

    ``is_champion_duel`` (#2536 slice 3) is stamped exclusively by
    ``world.battles.services.open_champion_duel`` on the ``CombatEncounter`` it
    creates — every other DUEL creation path, including the siege-engine
    skirmish opened by ``open_siege_engine_encounter`` (shares the same
    ``create_lethal_duel`` helper, no Champion-role requirement), leaves the
    flag False. Combat checks/casts already thread ``resolution`` (a
    ``CombatRoundContext``) into every ``SituationContext``, so no new
    threading is needed for this situation — one cached FK read
    (``participant.encounter``, idmapper-cached) and False outside combat.
    Reads no params (absent from ``SITUATION_PARAM_SPECS``).
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False
    return participant.encounter.is_champion_duel is True


@register(Situation.ON_CHOSEN_GROUND)
def on_chosen_ground(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """True when the SUBJECT is a participant in an encounter stamped chosen-ground.

    ``on_chosen_ground`` (#2646) is stamped exclusively at encounter-CREATE time by
    ``world.combat.chosen_ground.compute_on_chosen_ground``, called from the three
    PC-vs-NPC encounter-creation seams (``world.combat.cast_seed.
    seed_or_feed_encounter_from_cast``, ``world.combat.duels.create_lethal_duel``,
    ``world.battles.services.open_place_encounter``) — every other DUEL creation
    path (``world.combat.duels.create_pvp_duel``) leaves it False. Mirrors
    ``champion_duel``'s shape exactly: one cached FK read (``participant.encounter``,
    idmapper-cached) and False outside combat. Reads no params (absent from
    ``SITUATION_PARAM_SPECS``).
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False
    return participant.encounter.on_chosen_ground is True


@register(Situation.COMBAT_OPENED_FROM_PARLEY)
def combat_opened_from_parley(ctx: SituationContext, params: SituationParams) -> bool:
    """True for every combat resolution in an encounter that opened as a parley,
    gated by the optional directed ``origin_side`` param (#2623 spec §3 — blank
    = side-blind, today's behavior; ``ours``/``theirs`` requires
    ``CombatEncounter.initiated_by_pc_side`` to match, and NULL never holds a
    directed side — see ``_origin_side_matches``).

    ``opened_from_parley`` (#2536 slice 3, Task 4) is stamped by
    ``world.combat.cast_seed.seed_or_feed_encounter_from_cast`` when it CREATES a
    new encounter from a hostile cast landing inside an active, non-Battle-backed
    Scene (the same classification ``during_negotiation`` above documents) —
    feeding an existing encounter never flips the flag — and by
    ``end_standoff_into_fight`` when either side breaks a standoff (#5671). v1
    approximation (PR-body judgment call): the flag holds for the encounter's
    ENTIRE lifetime, not just its opening moment — "this fight started as a conversation that turned
    hostile" stays true throughout. One cached FK read (``participant.encounter``,
    idmapper-cached) and False outside combat; the origin-side gate reads an
    already-loaded field, no extra query.
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False
    encounter = participant.encounter
    if not encounter.opened_from_parley:
        return False
    return _origin_side_matches(encounter, params.origin_side)


@register(Situation.AMBUSH_UNDERWAY)
def ambush_underway(ctx: SituationContext, params: SituationParams) -> bool:
    """True only during ROUND 1 of an encounter that opened as a surprise,
    gated by the optional directed ``origin_side`` param (#2623 spec §3 — same
    gate ``combat_opened_from_parley`` documents, see ``_origin_side_matches``).

    v1 semantics (documented approximation, #2536 slice 3 Task 4): holds when
    the encounter's CURRENT round (``CombatEncounter.round_number``, the
    ``AbstractRound`` scalar shared with ``SceneRound``) is 1 AND either
    ``opened_from_parley`` is True (a parley that turned hostile IS a surprise
    — nobody was braced for combat) OR at least one ``CombatRoundAction`` in
    round 1 has ``from_entrance=True`` (a dramatic technique-entrance opener,
    #2183). False from round 2 on — the ambush window closes once a full round
    has passed, regardless of how the fight opened. Data source, verified:
    ``CombatRoundAction.from_entrance`` (``world/combat/models.py:1095``),
    filtered to the SUBJECT's encounter (not just their own actions — an
    ambush is a property of the encounter, any entrance-cast participant
    counts) + ``round_number=1``. Two queries at most: the cached
    ``participant.encounter`` FK read, plus (only when ``opened_from_parley``
    is False) a single ``CombatRoundAction.objects.filter(...).exists()``
    lookup — never a query inside a loop. False outside combat; the
    origin-side gate reads an already-loaded field, no extra query.
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False
    encounter = participant.encounter
    if encounter.round_number != 1:
        return False

    surprised = encounter.opened_from_parley
    if not surprised:
        from world.combat.models import CombatRoundAction  # noqa: PLC0415

        surprised = CombatRoundAction.objects.filter(
            participant__encounter_id=encounter.pk,
            round_number=1,
            from_entrance=True,
        ).exists()
    if not surprised:
        return False

    return _origin_side_matches(encounter, params.origin_side)


@register(Situation.ALLY_INTERCEPTED_FOR_ME)
def ally_intercepted_for_me(ctx: SituationContext, params: SituationParams) -> bool:
    """See ``_ally_intercepting_for_me``."""
    return _ally_intercepting_for_me(ctx, params) is not None


@register_ally_finder(Situation.ALLY_INTERCEPTED_FOR_ME)
def _ally_intercepting_for_me(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
) -> int | None:
    """A covenant-mate of the holder has an armed INTERPOSE guarding the subject.

    Ratified v1 judgment call (#2536 slice 3, Task 5): DECLARED-guard
    semantics — holds as soon as a covenant-mate's INTERPOSE declaration is
    armed (``is_ready=True``) this round, whether or not the interpose ever
    actually intercepts damage. "The guarded moment is the situation" — a
    perk keying off this fires the instant cover is committed, not later when
    it resolves.

    "Mate" scoping mirrors ``ally_low_health`` exactly (see that function's
    docstring, "Ally scoping rule"): a candidate counts if they hold a
    non-departed (``CharacterCovenantRole.left_at__isnull=True``) role in a
    covenant the HOLDER is also actively engaged in — the mate's own
    ``engaged``/participant status beyond being co-present is irrelevant,
    same reversal (Tehom 2026-07-20). The SUBJECT themself is excluded from
    the interpose-declaration pool (a character can never be their own
    intercepting ally — a subject's own guard-anyone INTERPOSE must not
    self-satisfy this situation).

    Data source, verified: ``CombatRoundAction`` (``world/combat/models.py``
    ~1094-1140) filtered to the SUBJECT's encounter (``ctx.resolution`` is
    always the SUBJECT's resolution — see ``SituationContext`` docstring) +
    the encounter's current ``round_number`` (the same ``AbstractRound``
    scalar ``ambush_underway`` reads) + ``maneuver=CombatManeuver.INTERPOSE``
    + ``is_ready=True``, restricted to ACTIVE participants. A declaration
    "guards" the subject when its ``focused_ally_target_id`` is either the
    subject's own participant id (a specific-ally guard) or ``None``
    (guard-anyone, ``declare_interpose`` — ``world/combat/services.py:1846``
    — allows either). Query budget: one declarations query (as above,
    ``select_related`` the interposer's character sheet) + one BATCHED
    ``CharacterCovenantRole`` membership query across every guarding
    interposer's sheet id (never one query per candidate — "no queries in
    loops"). Two queries total, fixed regardless of interposer count; then
    ``can_act`` is asked of the guarding mates in turn up to the first who can act
    (#6236: one knocked unconscious since she declared guards nobody). False
    outside combat. Reads no params (absent from ``SITUATION_PARAM_SPECS``).
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None or ctx.holder is None:
        return None
    holder_character = ctx.holder.character
    if holder_character is None:
        return None

    holder_covenant_ids = holder_character.active_covenant_ids()
    if not holder_covenant_ids:
        return None

    from world.combat.constants import CombatManeuver, ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatRoundAction  # noqa: PLC0415
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter
    declarations = list(
        CombatRoundAction.objects.filter(
            participant__encounter_id=encounter.pk,
            participant__status=ParticipantStatus.ACTIVE,
            round_number=encounter.round_number,
            maneuver=CombatManeuver.INTERPOSE,
            is_ready=True,
        )
        .exclude(participant_id=participant.pk)
        .select_related("participant__character_sheet")
    )
    if not declarations:
        return None

    guarding = [
        declaration
        for declaration in declarations
        if declaration.focused_ally_target_id is None
        or declaration.focused_ally_target_id == participant.pk
    ]
    if not guarding:
        return None

    mate_sheet_ids = set(
        CharacterCovenantRole.objects.filter(
            character_sheet_id__in=[d.participant.character_sheet_id for d in guarding],
            covenant_id__in=holder_covenant_ids,
            left_at__isnull=True,
        ).values_list("character_sheet_id", flat=True)
    )
    return next(
        (
            d.participant.character_sheet_id
            for d in guarding
            if d.participant.character_sheet_id in mate_sheet_ids
            and can_act(d.participant.character_sheet)
        ),
        None,
    )


def _attacker_aura(attacker: object) -> ActingAura | None:
    """The aura the attacker acts with: ``attacker.objectdb`` for a ``CombatOpponent``
    (``objectdb`` nullable), else the attacker itself as a bare ObjectDB. An active
    alternate self counts. ``None`` on any missing relation; never raises. Split out
    of ``attacker_affinity`` to keep that function's return-statement count under
    the repo's lint threshold.
    """
    try:
        objectdb = attacker.objectdb
    except AttributeError:
        # Not a CombatOpponent (no `.objectdb` indirection) - treat the
        # attacker itself as the ObjectDB.
        objectdb = attacker
    if objectdb is None:
        return None

    from world.magic.services.acting_aura import acting_aura  # noqa: PLC0415

    sheet = objectdb.character_sheet
    if sheet is None:
        return None
    return acting_aura(sheet)


@register(Situation.ATTACKER_AFFINITY)
def attacker_affinity(ctx: SituationContext, params: SituationParams) -> bool:
    """True when ``ctx.attacker`` is typed to ``params.affinity``, the required
    authored axis (#2536 slice 3 Task 6; renamed + parameterized #2623 spec §2 —
    required ``affinity``, optional ``threshold_percent``, ``SITUATION_PARAM_SPECS``).
    ``affinity`` is REQUIRED — ``NO_PARAMS`` (no ``affinity``) never holds,
    regardless of what data the attacker carries.

    ``ctx.attacker`` is populated ONLY on a defense-side resolution (see
    ``SituationContext``'s docstring, "attacker") — a ``CombatOpponent`` or an
    ObjectDB-backed attacker; ``None`` on every offense-side resolution, which
    this evaluator reads as False. Resolution order, never raising on missing
    relations:

    1. A ``CombatOpponent`` with a non-empty AUTHORED ``affinity``
       (``world/combat/models.py`` — #2536 slice 3 ``affinity`` FK, for non-persona/
       generic NPCs that carry no ``CharacterAura`` row to infer from) —
       compared directly against ``params.affinity``. Authored typing wins
       outright when present (``threshold_percent`` is IGNORED on this path —
       an authored type is definitional, not a percentage); the aura
       fallback below is never consulted.
    2. A reachable ``ObjectDB`` carrying a ``CharacterAura``
       (``world/magic/models/aura.py`` — a ``OneToOneField`` with
       ``related_name="aura"``) — read via ``attacker.objectdb.aura`` for a
       ``CombatOpponent`` (``objectdb`` is nullable — covers persona-backed
       story NPCs AND PvP attackers, see the PvP note below) or
       ``attacker.aura`` for a bare ``ObjectDB`` attacker. With
       ``params.threshold_percent`` set, holds when ``params.affinity``'s own
       axis percentage is >= the threshold; unset, holds when
       ``dominant_affinity`` is ``params.affinity``.
    3. Otherwise False — no attacker, no authored affinity, and no aura data
       reachable (an ephemeral/generic NPC with neither).

    PvP note (v1 scope): a PvP attacker is a ``CombatOpponent`` row with
    ``objectdb`` set to the attacking PC (never an authored ``affinity`` —
    that field is generic-NPC-only), so path (2) is what covers PvP.
    ``world.combat.services.resolve_npc_attack`` is the ONLY defense-check
    site threaded with ``ctx.attacker`` in v1 — the penetration-vs-ward PvP
    path has no defender roll to thread this into.

    At most one query (the ``CharacterAura`` OneToOne fetch, reached only
    when no authored affinity short-circuits path 1 first).
    """
    wanted = params.affinity
    if wanted is None:
        return False
    attacker = ctx.attacker
    if attacker is None:
        return False

    if params.threshold_percent is None:
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.combat.models import CombatOpponent  # noqa: PLC0415

        if not isinstance(attacker, CharacterSheet | CombatOpponent | ObjectDB):
            return False
        affinity = entity_affinity(attacker)
        return affinity is not None and affinity.pk == wanted.pk

    try:
        authored_id = attacker.affinity_id
    except AttributeError:
        authored_id = None
    if authored_id is not None:
        return authored_id == wanted.pk

    aura = _attacker_aura(attacker)
    if aura is None or not aura.has_shares:
        return False
    # A missing share reads as 0 and so misses; never raises.
    return aura.percent_for(wanted) >= params.threshold_percent


def _target_affinity_entity(
    ctx: SituationContext,
) -> CharacterSheet | CombatOpponent | None:
    """The thing a target situation reads an affinity off, or None.

    A sheet-backed ``ctx.target`` wins. Otherwise, in combat, it is the opponent the subject
    declared as this round's focused target: a plain NPC never populates ``ctx.target``, so
    without this read the situation could never hold against one (#5347). At most one query.
    """
    if ctx.target is not None:
        return ctx.target
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return None
    return _subject_focused_opponent(participant)


@register(Situation.TARGET_AFFINITY)
def target_affinity(ctx: SituationContext, params: SituationParams) -> bool:
    """True when the target is typed to ``params.affinity`` (#5347).

    The target is ``ctx.target`` or, for a plain NPC, the opponent the subject declared as
    this round's focused target. Its affinity is read through ``entity_affinity``: an
    opponent's authored ``affinity`` outright, else the leading affinity of the aura it acts
    with. With ``params.threshold_percent`` set it holds instead when the affinity's own share
    of that aura is at or above the threshold; an opponent with an authored affinity counts as
    100 percent of it, and a missing share reads as 0 and so misses. ``affinity`` is required:
    without it, or without a target, or with a target whose aura holds no shares, it never
    holds. Never raises on a missing relation.
    """
    wanted = params.affinity
    if wanted is None:
        return False
    entity = _target_affinity_entity(ctx)
    if entity is None:
        return False
    if params.threshold_percent is None:
        affinity = entity_affinity(entity)
        return affinity is not None and affinity.pk == wanted.pk

    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.magic.services.acting_aura import acting_aura  # noqa: PLC0415

    if isinstance(entity, CombatOpponent):
        if entity.affinity_id is not None:
            return entity.affinity_id == wanted.pk
        aura = _attacker_aura(entity)
    else:
        aura = acting_aura(entity)
    if aura is None or not aura.has_shares:
        return False
    return aura.percent_for(wanted) >= params.threshold_percent


@register(Situation.WOUND_SOURCE_AFFINITY)
def wound_source_affinity(ctx: SituationContext, params: SituationParams) -> bool:
    """True when ``ctx.target`` carries a wound caused by ``params.affinity`` (#5347).

    The wound's cause is the ``source_affinity`` stamped on its ``Wound`` the moment
    the wound was applied. This is what lets a healer's perk answer a wound by the affinity
    that made it. ``affinity`` is required; without it or without a target it never holds.
    One query, plus the tuning row the healable share reads.
    """
    from django.utils import timezone  # noqa: PLC0415

    from world.conditions.handlers import is_active_at  # noqa: PLC0415

    wanted = params.affinity
    if wanted is None or ctx.target is None:
        return False

    from world.vitals.models import Wound  # noqa: PLC0415
    from world.vitals.wounds import healable_left, is_filling  # noqa: PLC0415

    # The target still carries a wound while its condition is on and not suppressed, or while
    # a heal can still reach it (#5436): a minor wound, or a major one whose check was passed,
    # has no condition. A wound that is healed, or whose share has run out, is no longer one.
    wounds = Wound.objects.filter(
        character_sheet_id=ctx.target.character_id,
        source_affinity_id=wanted.pk,
    ).select_related("condition_instance", "created_encounter")
    for wound in wounds:
        condition = wound.condition_instance
        if condition is not None:
            if not condition.is_suppressed or is_active_at(condition, timezone.now()):
                return True
            continue
        if is_filling(wound) or healable_left(wound) > 0:
            return True
    return False


@register(Situation.ENEMY_WINDUP_UNDERWAY)
def enemy_windup_underway(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """A not-yet-matured enemy wind-up exists in the SUBJECT's encounter (#2637).

    Mirrors ``ally_intercepted_for_me``'s "declared is the situation" v1
    shape: holds the instant a ``PendingOpponentAttack`` is telegraphed,
    regardless of which opponent it belongs to or who it targets. One query.
    Reads ``resolution``; False outside combat. Reads no params (absent from
    ``SITUATION_PARAM_SPECS``).
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False

    from world.combat.models import PendingOpponentAttack  # noqa: PLC0415

    return PendingOpponentAttack.objects.filter(
        encounter_id=participant.encounter_id,
        resolves_round__gte=participant.encounter.round_number,
    ).exists()


@register(Situation.ENEMY_WINDUP_CALLED_OUT)
def enemy_windup_called_out(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """Same as ``enemy_windup_underway``, restricted to a called-out wind-up
    (#2637 design 6 — a flagged engaged CovenantRole auto-called it). One
    query. Reads ``resolution``; False outside combat. Reads no params
    (absent from ``SITUATION_PARAM_SPECS``).
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False

    from world.combat.models import PendingOpponentAttack  # noqa: PLC0415

    return PendingOpponentAttack.objects.filter(
        encounter_id=participant.encounter_id,
        resolves_round__gte=participant.encounter.round_number,
        called_out=True,
    ).exists()


@register(Situation.ALLY_SENT_FLYING)
def ally_sent_flying(ctx: SituationContext, params: SituationParams) -> bool:
    """See ``_ally_sent_flying_mate``."""
    return _ally_sent_flying_mate(ctx, params) is not None


@register_ally_finder(Situation.ALLY_SENT_FLYING)
def _ally_sent_flying_mate(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
) -> int | None:
    """A covenant-mate of the holder currently carries the Sent Flying marker (#2638).

    Mate scoping mirrors ``ally_low_health`` exactly (see that function's
    docstring, "Ally scoping rule"): a candidate mate counts if they hold a
    non-departed (``CharacterCovenantRole.left_at__isnull=True``) role in a
    covenant the HOLDER is also actively engaged in AND are co-present
    (an ACTIVE ``CombatParticipant``) in the SUBJECT's encounter roster — the
    mate's own engagement is irrelevant. The holder themself is excluded from
    the mate pool (mirrors ``ally_low_health``'s ``.exclude(character_sheet=
    ctx.holder)``).

    Data source, verified: one roster query (ACTIVE participants in the
    subject's encounter, excluding the holder), one BATCHED
    ``CharacterCovenantRole`` membership query across every candidate mate's
    sheet id, and one BATCHED ``ConditionInstance`` existence check (Sent
    Flying template) across the surviving mates' character ids — never a
    query per candidate ("no queries in loops"). Three queries total, fixed
    regardless of roster size. False outside combat. Reads no params (absent
    from ``SITUATION_PARAM_SPECS``).
    """
    from world.conditions.services import in_force_q  # noqa: PLC0415

    participant = _resolution_participant(ctx.resolution)
    if participant is None or ctx.holder is None:
        return None
    holder_character = ctx.holder.character
    if holder_character is None:
        return None

    holder_covenant_ids = holder_character.active_covenant_ids()
    if not holder_covenant_ids:
        return None

    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant as _CombatParticipant  # noqa: PLC0415
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    mates = list(
        _CombatParticipant.objects.filter(
            encounter_id=participant.encounter_id,
            status=ParticipantStatus.ACTIVE,
        )
        .exclude(character_sheet=ctx.holder)
        .select_related("character_sheet__character")
    )
    if not mates:
        return None

    mate_sheet_ids = set(
        CharacterCovenantRole.objects.filter(
            character_sheet_id__in=[m.character_sheet_id for m in mates],
            covenant_id__in=holder_covenant_ids,
            left_at__isnull=True,
        ).values_list("character_sheet_id", flat=True)
    )
    # No early return on an empty mate_sheet_ids: the final query below
    # naturally returns False against an empty target_id__in list, and
    # skipping the extra branch keeps this function's return count under the
    # repo's lint threshold.
    from world.combat.sent_flying_content import SENT_FLYING_CONDITION_NAME  # noqa: PLC0415
    from world.conditions.models import ConditionInstance, ConditionTemplate  # noqa: PLC0415

    try:
        template = ConditionTemplate.get_by_name(SENT_FLYING_CONDITION_NAME)
    except ConditionTemplate.DoesNotExist:
        return None

    mate_character_ids = [
        m.character_sheet.character_id for m in mates if m.character_sheet_id in mate_sheet_ids
    ]
    # The flying mate's character id is their sheet id (the sheet shares its pk).
    return (
        ConditionInstance.objects.filter(
            in_force_q(),
            condition=template,
            target_id__in=mate_character_ids,
        )
        .order_by("target_id")
        .values_list("target_id", flat=True)
        .first()
    )


def holds_on_opponent(
    encounter: CombatEncounter,
    opponent: CombatOpponent,
    *,
    except_clash: Clash | None = None,
) -> Counter[int]:
    """How many holds each PC has on *opponent*, by sheet id, across the three hold shapes.

    The shapes (#4759 slice 3 added the last two):

    - an ACTIVE ``EngagementLock`` on the opponent;
    - an active (unresolved, unsuppressed) clash-lock condition
      (``ConditionTemplate.is_clash_lock``) on the opponent's ObjectDB, read
      through ``ConditionInstance.source_character``. CharacterSheet shares
      ObjectDB's pk, so the source's id IS the sheet id; an NPC source simply
      matches no covenant role later;
    - an ACTIVE LOCK/SUSTAINING ``Clash`` on the opponent (the PCs hold, the NPC
      breaks; ESCAPING is the NPC holding a PC and does not count), held by its
      ``initiator`` and by everyone who made a ``ClashContribution`` to it. Each
      such clash is one hold for each of them.

    ``except_clash`` leaves one clash out, so a PC rolling for it can count the holds she has
    besides it (#5424: every extra hold raises the difficulty of keeping them all). Four
    queries, fixed: one per shape, the clash shape split into initiators and contributors.
    """
    from world.combat.constants import (  # noqa: PLC0415
        ClashFlavor,
        ClashStatus,
        EngagementLockStatus,
        LockPcRole,
    )
    from world.combat.models import Clash, ClashContribution, EngagementLock  # noqa: PLC0415
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.conditions.services import in_force_q  # noqa: PLC0415

    holds: Counter[int] = Counter(
        EngagementLock.objects.filter(
            encounter=encounter,
            opponent=opponent,
            status=EngagementLockStatus.ACTIVE,
        ).values_list("participant__character_sheet_id", flat=True)
    )
    if opponent.objectdb_id is not None:
        holds.update(
            ConditionInstance.objects.filter(
                in_force_q(),
                target_id=opponent.objectdb_id,
                condition__is_clash_lock=True,
                source_character__isnull=False,
            ).values_list("source_character_id", flat=True)
        )
    lock_clashes = Clash.objects.filter(
        encounter=encounter,
        npc_opponent=opponent,
        flavor=ClashFlavor.LOCK,
        lock_pc_role=LockPcRole.SUSTAINING,
        status=ClashStatus.ACTIVE,
    )
    if except_clash is not None:
        lock_clashes = lock_clashes.exclude(pk=except_clash.pk)
    holders_by_clash: dict[int, set[int]] = {}
    for clash_id, initiator_id in lock_clashes.filter(initiator__isnull=False).values_list(
        "pk", "initiator_id"
    ):
        holders_by_clash.setdefault(clash_id, set()).add(initiator_id)
    for clash_id, character_id in ClashContribution.objects.filter(
        clash_round__clash__in=lock_clashes
    ).values_list("clash_round__clash_id", "character_id"):
        holders_by_clash.setdefault(clash_id, set()).add(character_id)
    for holders in holders_by_clash.values():
        holds.update(holders)
    return holds


def _holder_sheet_ids_on_opponent(
    encounter: CombatEncounter,
    opponent: CombatOpponent,
    subject_participant: CombatParticipant,
) -> set[int]:
    """Sheet ids of every PC holding *opponent* by any of the three hold shapes
    (``holds_on_opponent``), the subject excluded."""
    sheet_ids = set(holds_on_opponent(encounter, opponent))
    sheet_ids.discard(subject_participant.character_sheet_id)
    return sheet_ids


@register(Situation.ENEMY_HELD_BY_ALLY)
def enemy_held_by_ally(ctx: SituationContext, params: SituationParams) -> bool:
    """See ``_enemy_held_by_ally_holder``."""
    return _enemy_held_by_ally_holder(ctx, params) is not None


@register_ally_finder(Situation.ENEMY_HELD_BY_ALLY)
def _enemy_held_by_ally_holder(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
) -> int | None:
    """A covenant-mate of the holder holds the opponent the subject is attacking
    this round.

    Reads the SUBJECT's declared ``CombatRoundAction.focused_opponent_target``
    (the NPC the subject is attacking), then checks whether a covenant-mate of
    the holder holds that opponent by an engagement lock, a clash-lock
    condition the mate laid, or a LOCK clash the mate started or contributed to
    (#4759 slice 3; see ``_holder_sheet_ids_on_opponent``).

    Mate-scoping mirrors ``ally_intercepted_for_me``: a candidate counts if
    they hold a non-departed ``CharacterCovenantRole`` in a covenant the
    holder is also actively engaged in. The subject themself is excluded.

    Data source, verified: the subject's declared action (one query), the
    four hold-shape reads, and one batched ``CharacterCovenantRole``
    membership query over every candidate. Six queries, fixed, plus the
    companion bridge below. Reads ``holder`` + ``resolution``; False outside
    combat or when the subject has no declared opponent target. No params
    (absent from ``SITUATION_PARAM_SPECS``).
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None or ctx.holder is None:
        return None
    holder_character = ctx.holder.character
    if holder_character is None:
        return None

    holder_covenant_ids = holder_character.active_covenant_ids()
    if not holder_covenant_ids:
        return None

    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    encounter = participant.encounter

    target_opponent = _subject_focused_opponent(participant)
    if target_opponent is None:
        return None
    target_opponent_id = target_opponent.pk

    candidate_sheet_ids = _holder_sheet_ids_on_opponent(encounter, target_opponent, participant)
    if candidate_sheet_ids:
        mate_id = (
            CharacterCovenantRole.objects.filter(
                character_sheet_id__in=candidate_sheet_ids,
                covenant_id__in=holder_covenant_ids,
                left_at__isnull=True,
            )
            .order_by("character_sheet_id")
            .values_list("character_sheet_id", flat=True)
            .first()
        )
        if mate_id is not None:
            return mate_id

    # Companion-as-mate bridge: a companion ordered ATTACK_TARGET on the
    # subject's declared enemy, owned by a covenant-mate, counts as the
    # mate holding that enemy (#2666); the owner is the ally named.
    return _companion_order_mate_owner_id(
        encounter, encounter.round_number, holder_covenant_ids, target_opponent_id
    )


@register(Situation.TARGET_IS_BOSS)
def target_is_boss(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """The opponent the subject declared as this round's focused target is a boss.

    Reads the SUBJECT's declared ``CombatRoundAction.focused_opponent_target``
    for the encounter's current ``round_number`` and compares that opponent's
    ``tier`` to ``OpponentTier.BOSS``. Elite and Hero Killer opponents do not
    count: the tier is the authored designation, never inferred from health or
    name.

    Data source, verified: the ``CombatRoundAction`` rows the participant keeps
    (``_subject_focused_opponent``). Reads ``resolution``; False
    outside combat or when the subject declared no opponent target. No params
    (absent from ``SITUATION_PARAM_SPECS``).
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False

    from world.combat.constants import OpponentTier  # noqa: PLC0415

    opponent = _subject_focused_opponent(participant)
    return opponent is not None and opponent.tier == OpponentTier.BOSS


@register(Situation.BARRIER_CONTESTED)
def barrier_contested(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """A covenant-mate of the holder has an active EngagementLock in the
    subject's encounter.

    v1 approximation: the "contested" qualifier is a positional read — the
    lock itself IS the contest. Checks if any covenant-mate (excluding the
    subject) has an active ``EngagementLock`` in the encounter, regardless
    of which opponent is locked. May be narrowed later without a schema
    change, mirroring ADR-0153's parley/ambush approximations.

    Mate-scoping mirrors ``ally_intercepted_for_me``: a candidate counts if
    they hold a non-departed ``CharacterCovenantRole`` in a covenant the
    holder is also actively engaged in.

    Data source, verified: ``EngagementLock`` (``world/combat/models.py``)
    filtered to the SUBJECT's encounter + ACTIVE status, excluding the
    subject's own participant. Two queries: the locks + one batched
    ``CharacterCovenantRole`` membership query. Reads ``holder`` +
    ``resolution``; False outside combat. No params.
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None or ctx.holder is None:
        return False
    holder_character = ctx.holder.character
    if holder_character is None:
        return False

    holder_covenant_ids = holder_character.active_covenant_ids()
    if not holder_covenant_ids:
        return False

    from world.combat.constants import EngagementLockStatus  # noqa: PLC0415
    from world.combat.models import EngagementLock  # noqa: PLC0415
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    encounter = participant.encounter

    locks = list(
        EngagementLock.objects.filter(
            encounter=encounter,
            status=EngagementLockStatus.ACTIVE,
        )
        .exclude(participant=participant)
        .select_related("participant__character_sheet")
    )
    if not locks:
        return False

    mate_sheet_ids = set(
        CharacterCovenantRole.objects.filter(
            character_sheet_id__in=[lock.participant.character_sheet_id for lock in locks],
            covenant_id__in=holder_covenant_ids,
            left_at__isnull=True,
        ).values_list("character_sheet_id", flat=True)
    )
    if any(lock.participant.character_sheet_id in mate_sheet_ids for lock in locks):
        return True

    # Companion-as-mate bridge: a companion ordered ATTACK_TARGET in the
    # encounter, owned by a covenant-mate, counts as contesting the barrier (#2666).
    return _companion_order_owner_matches_covenant(
        encounter, encounter.round_number, holder_covenant_ids
    )


@register(Situation.SHIELDED_BY_ALLY)
def shielded_by_ally(ctx: SituationContext, params: SituationParams) -> bool:
    """See ``_shielded_by_ally_applier``."""
    return _shielded_by_ally_applier(ctx, params) is not None


@register_ally_finder(Situation.SHIELDED_BY_ALLY)
def _shielded_by_ally_applier(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
) -> int | None:
    """The target carries a "Shielded" ConditionInstance applied by a
    covenant-mate of the holder.

    Mirrors ``target_swayed_by_ally``'s condition-reading pattern exactly
    (the closest existing analog — same condition, ally-applied): queries
    the target's active conditions for a "Shielded" template match, reads
    ``ConditionInstance.source_character``, and checks
    ``Character.shares_covenant_with`` (the cached covenant-role handler
    read) — NOT the batched ``CharacterCovenantRole`` query that
    ``ally_intercepted_for_me`` uses.

    Data source, verified: ``ConditionInstance.source_character``
    (``world/conditions/models.py:1230`` — an ``ObjectDB`` FK) +
    ``Character.shares_covenant_with``
    (``typeclasses/characters.py:247`` — reads the cached covenant-role
    handler). One query for the condition instance;
    ``shares_covenant_with`` is a cached-handler read (no fresh query once
    the handler is warm). Reads ``holder`` + ``target``; DB-state, evaluates
    anywhere (False when ``target`` is None). No params.
    """
    if ctx.holder is None or ctx.target is None:
        return None

    from world.combat.defend_content import SHIELDED_CONDITION_NAME  # noqa: PLC0415
    from world.conditions.models import ConditionInstance, ConditionTemplate  # noqa: PLC0415

    target_character = ctx.target.character
    if target_character is None:
        return None

    try:
        template = ConditionTemplate.get_by_name(SHIELDED_CONDITION_NAME)
    except ConditionTemplate.DoesNotExist:
        return None

    instance = (
        ConditionInstance.objects.filter(
            target=target_character,
            condition=template,
            resolved_at__isnull=True,
        )
        .select_related("source_character")
        .first()
    )
    if instance is None or instance.source_character is None:
        return None
    return _applier_if_holder_or_mate(instance.source_character, ctx.holder.character)


@register(Situation.TARGET_IS_MARKED_BY_ALLY)
def target_is_marked_by_ally(ctx: SituationContext, params: SituationParams) -> bool:
    """See ``_target_marked_by_ally_marker``."""
    return _target_marked_by_ally_marker(ctx, params) is not None


@register_ally_finder(Situation.TARGET_IS_MARKED_BY_ALLY)
def _target_marked_by_ally_marker(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
) -> int | None:
    """The opponent the subject is attacking matches a covenant-mate's
    CombatMark for this round.

    Reads the SUBJECT's declared ``CombatRoundAction.focused_opponent_target``
    (the NPC the subject is attacking), then checks whether a covenant-mate
    of the holder has a ``CombatMark`` on that opponent this round.

    Mate-scoping mirrors ``ally_intercepted_for_me``: a candidate counts if
    they hold a non-departed ``CharacterCovenantRole`` in a covenant the
    holder is also actively engaged in. The subject themself is excluded.

    Data source, verified: ``CombatRoundAction`` (``world/combat/models.py``)
    filtered to the SUBJECT's encounter + current ``round_number`` +
    ``focused_opponent_target_id`` + ``CombatMark`` on that opponent this
    round. Two queries: the subject's declared action + one batched
    ``CharacterCovenantRole`` membership query. Reads ``holder`` +
    ``resolution``; False outside combat or when the subject has no declared
    opponent target. No params.
    """
    participant = _resolution_participant(ctx.resolution)
    if participant is None or ctx.holder is None:
        return None
    holder_character = ctx.holder.character
    if holder_character is None:
        return None

    holder_covenant_ids = holder_character.active_covenant_ids()
    if not holder_covenant_ids:
        return None

    from world.combat.models import CombatMark, CombatRoundAction  # noqa: PLC0415
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    encounter = participant.encounter

    subject_action = CombatRoundAction.objects.filter(
        participant=participant,
        round_number=encounter.round_number,
    ).first()
    if subject_action is None or subject_action.focused_opponent_target_id is None:
        return None

    target_opponent_id = subject_action.focused_opponent_target_id

    marks = list(
        CombatMark.objects.filter(
            encounter=encounter,
            round_number=encounter.round_number,
            opponent_id=target_opponent_id,
        )
        .exclude(participant=participant)
        .select_related("participant__character_sheet")
    )
    if not marks:
        return None

    mate_sheet_ids = set(
        CharacterCovenantRole.objects.filter(
            character_sheet_id__in=[mark.participant.character_sheet_id for mark in marks],
            covenant_id__in=holder_covenant_ids,
            left_at__isnull=True,
        ).values_list("character_sheet_id", flat=True)
    )
    return next(
        (
            mark.participant.character_sheet_id
            for mark in marks
            if mark.participant.character_sheet_id in mate_sheet_ids
        ),
        None,
    )


# --- #4759 slice 3: situations that read the state a target is in ----------


def _subject_focused_opponent(participant: CombatParticipant) -> CombatOpponent | None:
    """The opponent the SUBJECT declared as this round's focused target, or None.

    Reads the subject's declared actions, which the participant keeps, for the
    encounter's current ``round_number``. No query once they are loaded.
    """
    round_number = participant.encounter.round_number
    return next(
        (
            action.focused_opponent_target
            for action in participant.cached_declared_actions
            if action.round_number == round_number
        ),
        None,
    )


def _target_bearer_id(ctx: SituationContext) -> int | None:
    """The ObjectDB id that bears the target's conditions, or None.

    A sheet-backed ``ctx.target`` (a PC, or a sheeted NPC) wins: its character
    is the bearer. Otherwise, in combat, the bearer is the ObjectDB of the
    opponent the subject declared as this round's focused target (an NPC
    ``CombatOpponent`` never populates ``ctx.target``). At most one query.
    """
    if ctx.target is not None:
        return ctx.target.character_id if ctx.target.character_id else None
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return None
    opponent = _subject_focused_opponent(participant)
    if opponent is None:
        return None
    return opponent.objectdb_id


def _carries_property_q(prop: Property) -> Q:
    """An active condition whose template, or whose current stage, has *prop*."""
    from django.db.models import Q  # noqa: PLC0415

    from world.conditions.services import in_force_q  # noqa: PLC0415

    return in_force_q() & (Q(condition__properties=prop) | Q(current_stage__properties=prop))


@register(Situation.TARGET_HAS_CONDITION_PROPERTY)
def target_has_condition_property(ctx: SituationContext, params: SituationParams) -> bool:
    """The target carries an active condition with the row's ``condition_property``,
    whoever laid it (#4759: "any condition with the Indulgence property").

    The property may sit on the condition's template
    (``ConditionTemplate.properties``) or on its current stage
    (``ConditionStage.properties``); either counts. Optional ``count_threshold``
    is the minimum ``effective_severity`` (stage multiplier applied) the
    condition must reach; blank means any severity.

    The target is ``ctx.target``'s character when the action has a sheet-backed
    target, otherwise the subject's declared focused opponent this round (see
    ``_target_bearer_id``). Required param ``condition_property``: blank means
    the situation never holds. Data source: ``ConditionInstance`` filtered on
    the bearer, active (unresolved, unsuppressed) and the property via template
    or stage, ``select_related("current_stage")`` for the severity read. Two
    queries at most (the bearer lookup, the condition read). DB-state when a
    sheet target is given; reads ``resolution`` only for an NPC target.
    """
    if params.condition_property is None:
        return False
    bearer_id = _target_bearer_id(ctx)
    if bearer_id is None:
        return False

    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    instances = ConditionInstance.objects.filter(
        _carries_property_q(params.condition_property),
        target_id=bearer_id,
        resolved_at__isnull=True,
    )
    if params.count_threshold is None:
        return instances.exists()
    return any(
        instance.effective_severity >= params.count_threshold
        for instance in instances.select_related("current_stage").distinct()
    )


@register(Situation.ENEMIES_WITH_CONDITION_PROPERTY_NEARBY)
def enemies_with_condition_property_nearby(ctx: SituationContext, params: SituationParams) -> bool:
    """At least ``count_threshold`` (default 1) enemies near the subject carry an
    active condition with the row's ``condition_property`` (#4759).

    "Near" is ``surrounded``'s scope: an opponent holding an ACTIVE
    ``EngagementLock`` on the subject's participant, and still ACTIVE itself.
    The property may sit on the template or the current stage, as in
    ``target_has_condition_property``. Required param ``condition_property``.

    Data source: one query. The engaged opponents' ObjectDB ids go in as a
    subquery, and the ``ConditionInstance`` read counts distinct bearers.
    Caveat (inherited from ``surrounded``): ``EngagementLock`` only tracks
    PC-vs-NPC engagement, so this is NPC-opponent-only. False outside combat.
    """
    if params.condition_property is None:
        return False
    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return False

    from world.combat.constants import EngagementLockStatus, OpponentStatus  # noqa: PLC0415
    from world.combat.models import EngagementLock  # noqa: PLC0415
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    nearby_objectdb_ids = EngagementLock.objects.filter(
        participant=participant,
        status=EngagementLockStatus.ACTIVE,
        opponent__status=OpponentStatus.ACTIVE,
        opponent__objectdb__isnull=False,
    ).values("opponent__objectdb_id")
    carrying = (
        ConditionInstance.objects.filter(
            _carries_property_q(params.condition_property),
            target_id__in=nearby_objectdb_ids,
            resolved_at__isnull=True,
        )
        .values("target_id")
        .distinct()
        .count()
    )
    threshold = params.count_threshold if params.count_threshold is not None else 1
    return carrying >= threshold


@register(Situation.TARGET_LOW_HEALTH)
def target_low_health(ctx: SituationContext, params: SituationParams) -> bool:
    """The target's health is below the authored (or ``ALLY_LOW_HEALTH_FRACTION``
    default) fraction (#4759; the target-side mirror of ``ally_low_health``).

    ``threshold_percent`` is an authored percent (25 = "below 25% health"),
    converted to the 0-1 scale both health reads use. The target is the
    subject's declared focused opponent this round
    (``CombatOpponent.health_percentage``); with no such opponent, a
    sheet-backed ``ctx.target`` is read through its
    ``CharacterVitals.health_percentage``. One or two queries. False when
    neither is available.
    """
    fraction = (
        params.threshold_percent / 100
        if params.threshold_percent is not None
        else ALLY_LOW_HEALTH_FRACTION
    )
    participant = _resolution_participant(ctx.resolution)
    opponent = _subject_focused_opponent(participant) if participant is not None else None
    if opponent is not None:
        return opponent.health_percentage < fraction
    if ctx.target is None:
        return False

    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    try:
        vitals = ctx.target.vitals
    except CharacterVitals.DoesNotExist:
        return False
    return vitals.health_percentage < fraction


# --- Kindling situations (#5124) ----------------------------------------------------------
# Each is ``bool(finder(...))``: the finder in ``world.magic.services.kindling`` returns what
# made the situation hold, and kindling reads the same finder for strength and reasons, so a
# vow perk and a kindled resonance can never disagree about whether it holds. With
# ``ctx.act`` set the finder answers "does this act feed it" (see ``SituationContext``).


def _kindling_holds(situation: str, ctx: SituationContext, params: SituationParams) -> bool:
    from world.magic.services.kindling import KINDLING_EVIDENCE_FINDERS  # noqa: PLC0415

    return bool(KINDLING_EVIDENCE_FINDERS[situation](ctx, params))


@register(Situation.THREAD_ANCHOR_PRESENT)
def thread_anchor_present(ctx: SituationContext, params: SituationParams) -> bool:
    """A person or organization one of the holder's threads is tied to is in the scene (an
    opponent in the fight with ``enemies_only``). With an act: aimed at that anchor.
    Optional param ``enemies_only``."""
    return _kindling_holds(Situation.THREAD_ANCHOR_PRESENT, ctx, params)


@register(Situation.OWN_FEELING)
def own_feeling(ctx: SituationContext, params: SituationParams) -> bool:
    """The holder bears an active condition carrying ``condition_property`` (for a kindling
    row, the resonance's ``feeling`` when the row sets none). Optional ``count_threshold``
    is the minimum severity. Any act while bearing it feeds it."""
    return _kindling_holds(Situation.OWN_FEELING, ctx, params)


@register(Situation.SHARED_FEELING)
def shared_feeling(ctx: SituationContext, params: SituationParams) -> bool:
    """Someone else here (not an opponent) bears a condition carrying ``condition_property``,
    other than one the holder laid that carries ``KindlingConfig.harm_property``."""
    return _kindling_holds(Situation.SHARED_FEELING, ctx, params)


@register(Situation.TARGET_IN_STATE_THEY_CAUSED)
def target_in_state_they_caused(ctx: SituationContext, params: SituationParams) -> bool:
    """The target (as ``target_has_condition_property`` reads it) bears a condition carrying
    ``condition_property`` whose ``source_character`` is the holder."""
    return _kindling_holds(Situation.TARGET_IN_STATE_THEY_CAUSED, ctx, params)


@register(Situation.SOMEONE_IN_TROUBLE)
def someone_in_trouble(ctx: SituationContext, params: SituationParams) -> bool:
    """Someone present (not an opponent) is in peril, badly hurt or held. With an act: the
    act aids. Reads no params."""
    return _kindling_holds(Situation.SOMEONE_IN_TROUBLE, ctx, params)


@register(Situation.THREAD_TIE_IN_DANGER)
def thread_tie_in_danger(ctx: SituationContext, params: SituationParams) -> bool:
    """Someone a thread of hers is tied to is here and in danger (#5347). Reads no params."""
    return _kindling_holds(Situation.THREAD_TIE_IN_DANGER, ctx, params)


@register(Situation.COVENANT_IN_BAD_SHAPE)
def covenant_in_bad_shape(ctx: SituationContext, params: SituationParams) -> bool:
    """Her covenant members here are below ``threshold_percent`` of their health (#5347)."""
    return _kindling_holds(Situation.COVENANT_IN_BAD_SHAPE, ctx, params)


@register(Situation.MISSION_THEME)
def mission_theme(ctx: SituationContext, params: SituationParams) -> bool:
    """The current mission carries ``mission_theme`` (with an act: the option taken does).
    Required param ``mission_theme``; False outside a mission."""
    return _kindling_holds(Situation.MISSION_THEME, ctx, params)


@register(Situation.PLACE_CHARGED)
def place_charged(ctx: SituationContext, params: SituationParams) -> bool:
    """The holder's place is charged with ``params.affinity`` at a charge step that has a
    kindled strength (#3771). Kindling supplies the affinity from the resonance it reads; a
    vow perk row carries none, so there it is False."""
    return _kindling_holds(Situation.PLACE_CHARGED, ctx, params)


def clear_moment(ctx: SituationContext, params: SituationParams) -> bool:  # noqa: ARG001
    """Never holds here (#5614, #5618): a moment is read as it happens, by
    ``kindle_situation``, and is not a state to be found from the scene."""
    return False


for _moment in MOMENT_SITUATIONS:
    register(_moment)(clear_moment)
