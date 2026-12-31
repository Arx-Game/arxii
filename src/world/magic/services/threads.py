"""Thread / weaving / cap / pull-routing service functions for the magic system.

Covers:
- Cap & lock math (Spec A §2.4): anchor/path/effective cap helpers
- Typeclass-registry lookup utility (_typeclass_path_in_registry)
- Weaving unlock eligibility + thread creation + narrative update
- Thread imbue/XP-lock-boundary queries for the Imbuing ritual UI
- ThreadWeaving teaching-offer acceptance (Spec A §6.1, §6.2)
- VITAL_BONUS routing (Spec A §3.8, §5.5, §5.8, §7.4): max-health recompute
  and damage-reduction helpers
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import logging
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction

from world.currency.constants import COPPERS_PER_GOLD, format_coppers
from world.magic.constants import (
    ANCHOR_CAP_COVENANT_DAYS_DIVISOR,
    ANCHOR_CAP_COVENANT_LEGEND_DIVISOR,
    ANCHOR_CAP_COVENANT_LEVEL_MULTIPLIER,
    ANCHOR_CAP_FACET_DIVISOR,
    PATH_LEVEL_CAP_MULTIPLIER,
    THREAD_MOVE_GOLD_PER_TEN_LEVELS,
    MagicActivity,
    TargetKind,
    VitalBonusTarget,
)
from world.magic.exceptions import (
    ANCHOR_ALREADY_WOVEN_MESSAGE,
    AnchorCapExceeded,
    InvalidImbueAmount,
    MantleNotClearedError,
    PullTierNotAvailable,
    RelationshipBondNotOwned,
    RelationshipTierTooLow,
    ThreadAnchorTakenError,
    ThreadCannotMove,
    WeavingUnlockMissing,
    XPInsufficient,
)
from world.magic.models import (
    CharacterResonance,
    CharacterThreadWeavingUnlock,
    Thread,
    ThreadLevelUnlock,
    ThreadPerkHolding,
    ThreadPullCost,
    ThreadXPLockedLevel,
)
from world.magic.services.thread_rows import write_resonance_rows
from world.magic.types import ThreadSurvivabilitySaves, ThreadXPLockProspect
from world.magic.types.pull import pull_payer
from world.magic.types.training import LessonPurchase
from world.progression.services.dev_cost import dp_cost_for_step

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.modifier_values import BaselineTable
    from world.conditions.models import DamageType
    from world.covenants.models import CovenantRole
    from world.magic.models import (
        Facet,
        Resonance as ResonanceModel,
        ThreadWeavingTeachingOffer,
        ThreadWeavingUnlock,
    )
    from world.magic.models.gifts import Gift
    from world.magic.models.techniques import Technique
    from world.relationships.models import CharacterRelationship, RelationshipCapstone

logger = logging.getLogger(__name__)

#: Stored thread levels per character level (a thread's cap is the character's level
#: times this), and the step ``thread_rung`` counts in.
THREAD_RUNG_SIZE = PATH_LEVEL_CAP_MULTIPLIER


def thread_level_multiplier(level: int) -> Decimal:
    """The shared level-bucketing multiplier for thread-pull-effect scaling (#1718).

    Only a pull effect with no ``size`` is scaled by it now; a sized one reads
    ``pull_effect_points`` (#5424).

    A freshly-provisioned thread (level 0) keeps today's floor of 1 — several
    consumers (e.g. _gift_thread_depth) document this as a deliberate
    guarantee for newly-provisioned threads, not part of the continuous
    investment curve. For level 1-9, a linear ramp from 0.1 (level 1) to 1.0
    (level 10) replaces the old flat floor of 1 for all of 1-9 — this is what
    #1718 asked for (a grant of 1 and a grant of 9 no longer feel identical),
    at the cost of levels 1-9 now scoring BELOW today's flat-1 floor rather
    than at or above it. That tradeoff is deliberate: the alternative (ramping
    above 1.0 and clipping back down at the level-10 anchor) creates a worse
    regression — level 9 would outscore level 10, which is a real gameplay
    regression at the exact milestone this feature should improve, and was
    caught in review. Level >= 10 is untouched: max(1, level // 10) exactly.
    """
    if level <= 0:
        return Decimal(1)
    if level >= 10:  # noqa: PLR2004 — the existing 10-per-tier thread-level scale
        return Decimal(level // 10)
    return Decimal(level) / Decimal(10)


def pull_effect_points(size: int | None, *, thread_level: int, holder_level: int) -> int | None:
    """The points a sized pull effect adds to a roll for this thread and holder (#5424).

    The effect's ``size`` is a share of a level at the thread's level (``level_share``: a
    thread below its holder is worth less), read as points at the holder's level width, so the
    boost counts once, at the holder's width, and passes through no curve of its own. This
    replaces ``thread_level_multiplier``, which still scales an effect with no size. None when
    the effect has no size or the check lane is not seeded, so the effect keeps its flat amount.
    """
    from world.checks.levels import levels_to_points  # noqa: PLC0415
    from world.mechanics.level_terms import try_level_share  # noqa: PLC0415

    share = try_level_share(
        size, modifier_level=max(1, thread_level), holder_level=max(1, holder_level)
    )
    if share is None:
        return None
    return levels_to_points(share, holder_level=max(1, holder_level))


def _typeclass_path_in_registry(path: str, registry: tuple[str, ...]) -> bool:
    """Return True iff ``path`` (or any of its MRO base paths) is in ``registry``.

    Honors typeclass inheritance: a registered base typeclass admits all
    subclasses (e.g. registering Sword admits LongSword).

    Empty registry rejects everything — callers explicitly want "no items
    registered" to mean "no items eligible".
    """
    if not registry:
        return False
    if path in registry:
        return True
    from evennia.utils.utils import class_from_module  # noqa: PLC0415

    cls = class_from_module(path)
    for base in cls.__mro__[1:]:
        base_path = f"{base.__module__}.{base.__qualname__}"
        if base_path in registry:
            return True
    return False


def thread_rung(level: int) -> int:
    """How many whole steps of 10 a stored thread ``level`` holds (``level // 10``).

    Threads show their stored level, like stats and skills (#5091, ADR-5091): a thread
    at 30 reads 30, and every authored thread threshold (crossings 30/60/110/160/210,
    variant ``unlock_thread_level``, signature ``min_crossing_level``,
    ``ThreadPullEffect.min_thread_level``, ``CREATION_PERSONALIZATION_MAX_LEVEL``) is a
    stored level compared directly. This step is only for formulas tuned "per 10 thread
    levels" (soul tether caps, facet bonuses, vow effect scaling, derived amounts); it
    is internal and never shown.
    """
    return level // THREAD_RUNG_SIZE


def is_thread_crossing_level(level: int) -> bool:
    """Whether a stored thread ``level`` is a crossing (30, 60, 110, 160, 210).

    A thread's level tracks its character's level ten to one (``compute_level_cap``),
    so its crossings are the Path crossings (``is_crossing_level``: 3, 6, 11, 16, 21)
    times ten.
    """
    from world.classes.services import is_crossing_level  # noqa: PLC0415

    return level % THREAD_RUNG_SIZE == 0 and is_crossing_level(level // THREAD_RUNG_SIZE)


# =============================================================================
# Resonance Pivot Spec A — Phase 10: Cap helpers (§2.4)
# =============================================================================


def _current_path_stage(character_sheet: CharacterSheet) -> int:
    """Return the stage of the most-recently-selected Path; 1 if none.

    Display only (the progression dashboard). No thread cap reads Path stage since
    #4585; threads are capped by character level (``compute_level_cap``).

    Reads the sheet's ``path_history`` reverse FK (CharacterPathHistory),
    ordered by -selected_at then -pk for deterministic
    tie-breaking. Returns path.stage as int.
    """
    history = (
        character_sheet.path_history.select_related("path").order_by("-selected_at", "-pk").first()
    )
    if history is None:
        return 1
    return int(history.path.stage)


def _bound_covenant_role_cap_by_court_grant(
    thread: Thread,
    base_cap: int,
    covenant_ids: list[int],
) -> int:
    """Bound a COVENANT_ROLE thread's anchor cap by the master's granted cap (#1589 Task 6).

    Durance/Battle roles return ``base_cap`` byte-for-byte unchanged. For a COURT
    role the cap is additionally bounded by what the servant's master granted them
    (``CourtPact.granted_pull_cap``): ONE query, reusing the already-warmed
    ``covenant_ids`` — no per-covenant loop.

    Semantics: a Court servant with NO active pact (master granted nothing) →
    ``granted = 0`` → cap ``0`` → they cannot pull their Court-role thread. This is
    intended; the grant is the gate.
    """
    from world.covenants.constants import CovenantType  # noqa: PLC0415

    if thread.target_covenant_role.covenant_type != CovenantType.COURT:
        return base_cap

    from world.covenants.models import CourtPact  # noqa: PLC0415

    granted = (
        CourtPact.objects.filter(
            covenant_id__in=covenant_ids,
            servant_sheet=thread.owner,
            released_at__isnull=True,
        )
        .order_by("-granted_pull_cap")
        .values_list("granted_pull_cap", flat=True)
        .first()
    )
    return min(base_cap, granted if granted is not None else 0)


#: Anchor kinds whose cap keys on a resonance, so an unsaved thread with none set (the
#: creation-time TECHNIQUE probe) never reads one it does not need.
_RESONANCE_KEYED_ANCHORS = frozenset({TargetKind.FACET, TargetKind.ORGANIZATION})


def compute_anchor_cap(thread: Thread, resonance: ResonanceModel | None = None) -> int:  # noqa: C901
    """Return the anchor-side cap for this thread (Spec A §2.4).

    Rules per target_kind:
    - TRAIT: CharacterTraitValue.value for (owner's ObjectDB, target_trait).
      CharacterTraitValue.character is a FK to ObjectDB, so we navigate
      thread.owner.character (CharacterSheet → ObjectDB) for the lookup.
    - TECHNIQUE: target_technique.level × 10
    - RELATIONSHIP_TRACK: the tie's pair depth (both sides).
    - RELATIONSHIP_CAPSTONE: the same tie's pair depth, read through
      target_capstone.relationship (#3957) — a capstone thread inherits its anchor
      from the RELATIONSHIP_TRACK it was formed on; RelationshipCapstone carries no
      cap value of its own (it's a receipt: tier_claimed, xp_spent, ritual).
    - FACET: lifetime_earned // ANCHOR_CAP_FACET_DIVISOR.
    - COVENANT_ROLE: max_covenant_level × ANCHOR_CAP_COVENANT_LEVEL_MULTIPLIER (covenant
      component) + legend_earned_in_role // ANCHOR_CAP_COVENANT_LEGEND_DIVISOR (personal
      deeds) + days_held_in_role // ANCHOR_CAP_COVENANT_DAYS_DIVISOR (personal tenure).
      Use-based (issue #517): personal investment adds on top of the covenant floor.
    - MANTLE: max cleared mantle level × 10 (Spec D §6.2). Cap grows as the
      character clears higher mantle ranks via codex research.
    - SANCTUM: target_sanctum_details.feature_instance.level × 10 (Plan 4 §F).
      Cap scales with the Sanctum's upgrade level (1–5 → 10–50).
    - GIFT: compute_level_cap(owner) (#1580, #4585). A gift has no value of its
      own, so a gift thread is held only by the character's level.
    - ORGANIZATION: the org's granted cap for the thread's resonance alone.

    The character-level cap is NOT applied here; ``compute_effective_cap`` takes the
    lower of this and ``compute_level_cap`` (#4585: every cap is "lower of").

    ``resonance`` is the resonance being imbued (#5123); the FACET and ORGANIZATION caps
    key on it. It defaults to the thread's leading resonance.
    """
    if resonance is None and thread.target_kind in _RESONANCE_KEYED_ANCHORS:
        resonance = thread.resonance
    match thread.target_kind:
        case TargetKind.TRAIT:
            value = (
                thread.target_trait.character_values.filter(character=thread.owner)
                .values_list("value", flat=True)
                .first()
            )
            return int(value or 0)
        case TargetKind.TECHNIQUE:
            return int(thread.target_technique.level * 10)
        case TargetKind.RELATIONSHIP_TRACK:
            return int(thread.target_relationship.pair_depth())
        case TargetKind.RELATIONSHIP_CAPSTONE:
            return int(thread.target_capstone.relationship.pair_depth())
        case TargetKind.FACET:
            lifetime = thread.owner.character.resonances.lifetime(resonance)
            return lifetime // ANCHOR_CAP_FACET_DIVISOR
        case TargetKind.COVENANT_ROLE:
            from world.societies.services import get_character_role_legend  # noqa: PLC0415

            role = thread.target_covenant_role
            handler = thread.owner.character.covenant_roles
            # covenant_ids come from the warmed handler cache (0 queries); reused by
            # both the legend lookup and the Court-pact bound below.
            covenant_ids = handler.covenant_ids_for_role(role)
            covenant_component = (
                handler.max_covenant_level_for_role(role) * ANCHOR_CAP_COVENANT_LEVEL_MULTIPLIER
            )
            # The legend lookup then needs only its own credit query rather than
            # re-fetching membership.
            legend = get_character_role_legend(
                character_sheet=thread.owner,
                role=role,
                covenant_ids=covenant_ids,
            )
            days = handler.days_held_in_role(role)
            base_cap = (
                covenant_component
                + legend // ANCHOR_CAP_COVENANT_LEGEND_DIVISOR
                + days // ANCHOR_CAP_COVENANT_DAYS_DIVISOR
            )
            return _bound_covenant_role_cap_by_court_grant(thread, base_cap, covenant_ids)
        case TargetKind.MANTLE:
            mantle = thread.target_mantle
            max_level = thread.owner.character.mantle_clearances.max_cleared_level(mantle)
            return max_level * 10
        case TargetKind.SANCTUM:
            return thread.target_sanctum_details.feature_instance.level * 10
        case TargetKind.GIFT:
            return compute_level_cap(thread.owner)
        case TargetKind.ORGANIZATION:
            org = thread.target_organization
            return int(org.gift_grants_handler.anchor_cap_for(resonance))
    return 0


def compute_level_cap(character_sheet: CharacterSheet) -> int:
    """Return the character-level cap on every thread this character owns (#4585).

    = ``get_character_path_level(character) × PATH_LEVEL_CAP_MULTIPLIER``: 10 thread
    levels per character level, so a level-3 character's threads stop at 30.
    ``get_character_path_level`` returns at least 1, so a
    sheet with no class level still has a cap of 10.
    """
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    return get_character_path_level(character_sheet.character) * PATH_LEVEL_CAP_MULTIPLIER


def cap_exceeded_error(
    thread: Thread, resonance: ResonanceModel | None = None
) -> type[AnchorCapExceeded]:
    """The refusal naming whichever cap binds ``thread`` (#4585).

    ``LevelCapExceeded`` when the character-level cap is at or below the anchor cap
    (a tie binds on level: a GIFT thread's anchor cap *is* the level cap, and only a
    higher level would let it grow), else ``AnchorCapExceeded``. The same test the
    imbue loop uses for its ``LEVEL_CAP`` / ``ANCHOR_CAP`` blocked reason.
    """
    from world.magic.exceptions import LevelCapExceeded  # noqa: PLC0415

    if compute_level_cap(thread.owner) <= compute_anchor_cap(thread, resonance):
        return LevelCapExceeded
    return AnchorCapExceeded


def compute_effective_cap(thread: Thread, resonance: ResonanceModel | None = None) -> int:
    """Return min(level cap, anchor cap), the binding limit on this thread (Spec A §2.4).

    The only place the character-level cap applies (#4585). ``resonance`` is the one being
    imbued (#5123), for the anchor kinds whose cap keys on a resonance.
    """
    return min(compute_level_cap(thread.owner), compute_anchor_cap(thread, resonance))


# =============================================================================
# Resonance Pivot Spec A — per-target-kind IMBUE premium (ADR-0051); pull cost is uniform
# =============================================================================


@dataclass(frozen=True)
class PullCostTotals:
    """What a pull of ``n`` threads costs in all: every thread pays its tier's share (#5066).

    A pull lasts until her next turn and boosts every use it relates to, so each pulled
    thread pays the tier's resonance cost and its anima share, the first one included.
    """

    resonance: int
    anima: int


def _never_below_one(base: int, changed: int) -> int:
    """``changed`` held where a card may not take it: a cost that was at least 1 stays at
    least 1, and no cost goes below 0 (#5381)."""
    return max(1 if base >= 1 else 0, changed)


def relationship_pull_extras(threads: Iterable[Thread]) -> dict[int, int]:
    """Resonance a card adds to pulling each relationship-anchored thread, by thread id (#5381).

    The one reader of the lever ``thread_cost`` / ``relationship_pull_flat`` (Cynical is
    +1: "Pulling a relationship thread costs the character one more point of resonance").
    Only a thread on a relationship or on a capstone of one is asked about, and the lever
    is read once per owner, so a pull with no such thread costs no query. A thread whose
    owner's lever is 0 is left out.
    """
    from world.magic.services.pull_modulation_relationship import (  # noqa: PLC0415
        is_relationship_thread,
    )
    from world.mechanics.constants import (  # noqa: PLC0415
        THREAD_COST_CATEGORY_NAME,
        THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME,
    )
    from world.mechanics.levers import lever_total  # noqa: PLC0415

    by_owner: dict[int, int] = {}
    extras: dict[int, int] = {}
    for thread in threads:
        if not is_relationship_thread(thread):
            continue
        if thread.owner_id not in by_owner:
            by_owner[thread.owner_id] = lever_total(
                thread.owner,
                THREAD_COST_CATEGORY_NAME,
                THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME,
            )
        if by_owner[thread.owner_id]:
            extras[thread.pk] = by_owner[thread.owner_id]
    return extras


def thread_pull_resonance_cost(each: int, extra: int) -> int:
    """What pulling one thread costs in resonance: the tier's cost plus a card's ``extra``.

    A cost that was at least 1 never drops below 1, whatever a card subtracts.
    """
    return _never_below_one(each, each + extra) if extra else each


def pull_cost_totals(
    tier: int, n_threads: int, *, threads: Iterable[Thread] = ()
) -> PullCostTotals:
    """The resonance and anima a pull of ``n_threads`` threads at ``tier`` costs.

    ``threads`` (#5381) are the threads pulled, for the resonance a card adds to each
    relationship-anchored one (``relationship_pull_extras``); the total then equals the
    sum of ``pull_resonance_costs``. Left out, every thread pays the tier's cost alone.
    """
    cost = get_pull_cost(tier, None)
    each = cost.resonance_cost
    added = sum(
        thread_pull_resonance_cost(each, extra) - each
        for extra in relationship_pull_extras(threads).values()
    )
    return PullCostTotals(
        resonance=each * n_threads + added,
        anima=cost.anima_per_thread * n_threads,
    )


def pull_resonance_costs(
    tier: int,
    threads: Iterable[Thread],
    payers: Mapping[int, ResonanceModel] | None = None,
) -> dict[int, int]:
    """What a pull at ``tier`` costs each paying resonance, keyed by resonance id (#5066).

    Each thread pays the tier's resonance cost from its payer: the resonance picked for it
    in ``payers`` (keyed by thread id), else its leading resonance (#5123; maintainer
    ruling 2026-11-11). Threads may be paid by different resonances. A relationship-anchored
    thread also pays what a card adds to it (#5381, ``relationship_pull_extras``), from the
    same payer.
    """
    threads = list(threads)
    each = get_pull_cost(tier, None).resonance_cost
    extras = relationship_pull_extras(threads)
    costs: dict[int, int] = {}
    for thread in threads:
        payer_id = pull_payer(thread, payers).pk
        costs[payer_id] = costs.get(payer_id, 0) + thread_pull_resonance_cost(
            each, extras.get(thread.pk, 0)
        )
    return costs


def relationship_imbue_percent(thread: Thread) -> int:
    """A card's percent on what ``thread`` costs to grow (#5381), 0 for any thread that is
    not anchored on a relationship or a capstone of one.

    The one reader of the lever ``thread_cost`` / ``relationship_imbue_percent``, read from
    the thread's owner: Paranoid is +25 ("the threads the character weaves into a
    relationship grow 25% slower") and Trusting -10. No query for another kind of thread.
    """
    from world.magic.services.pull_modulation_relationship import (  # noqa: PLC0415
        is_relationship_thread,
    )
    from world.mechanics.constants import (  # noqa: PLC0415
        THREAD_COST_CATEGORY_NAME,
        THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME,
    )
    from world.mechanics.levers import lever_total  # noqa: PLC0415

    if not is_relationship_thread(thread):
        return 0
    return lever_total(
        thread.owner,
        THREAD_COST_CATEGORY_NAME,
        THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME,
    )


def imbue_step_cost(level: int, imbue_multiplier: int, percent: int = 0) -> int:
    """The points a thread at ``level`` pays to reach the next level.

    ``dp_cost_for_step(level)``, the shared development cost curve, times the thread kind's
    imbue cost multiplier, then scaled by ``percent`` (#5381, ``relationship_imbue_percent``)
    with any part of a point dropped: 10 at +25 is 12, and 10 at -10 is 9. A cost that was
    at least 1 never drops below 1. With ``percent`` 0 it is the number it always was.
    """
    from world.mechanics.levers import scale_by_percent  # noqa: PLC0415

    cost = dp_cost_for_step(level) * imbue_multiplier
    return _never_below_one(cost, scale_by_percent(cost, percent))


def next_level_cost(thread: Thread) -> int:
    """The points this thread pays to reach its next level, the number an imbue charges."""
    return imbue_step_cost(
        thread.level,
        get_imbue_cost_multiplier(thread.target_kind),
        relationship_imbue_percent(thread),
    )


def get_pull_cost(tier: int, target_kind: str | None) -> ThreadPullCost:
    """Resolve the pull cost row for (tier, target_kind).

    Prefers a kind-specific row (``target_kind`` set); falls back to the
    universal default row (``target_kind=None``). Mirrors the
    ``get_pull_effects_for_thread`` gift-specific-then-null fallback pattern.

    ``target_kind`` is normalized through ``TargetKind(value)`` when not None
    to fail fast on garbage input rather than silently falling back.

    Args:
        tier: Pull intensity tier (1, 2, or 3).
        target_kind: A ``TargetKind`` value, or None for the universal default.

    Returns:
        The matching ``ThreadPullCost`` row.

    Raises:
        ValueError: If ``target_kind`` is not a valid ``TargetKind`` value.
        PullTierNotAvailable: If no universal row exists for ``tier`` (a player-facing
            refusal, "That pull tier is not available yet.").
    """
    if target_kind is not None:
        TargetKind(target_kind)  # validate; raises ValueError on bad input
        specific = ThreadPullCost.objects.filter(tier=tier, target_kind=target_kind).first()
        if specific is not None:
            return specific
    try:
        return ThreadPullCost.objects.get(tier=tier, target_kind__isnull=True)
    except ThreadPullCost.DoesNotExist:
        raise PullTierNotAvailable from None


def get_imbue_cost_multiplier(target_kind: str | None) -> int:
    """Resolve the imbue dp cost multiplier for a thread kind (ADR-0051).

    Reads the multiplier from the tier-1 cost row for ``target_kind`` (or the
    universal row). Defaults to 1 when no row is found. This keeps all tuning
    in the ``ThreadPullCost`` data surface rather than a module constant.

    Args:
        target_kind: A ``TargetKind`` value, or None for the universal default.

    Returns:
        The imbue cost multiplier (default 1).
    """
    try:
        return get_pull_cost(1, target_kind).imbue_cost_multiplier
    except PullTierNotAvailable:
        return 1


# =============================================================================
# XP-lock boundary payment (Phase 11 — Spec A §3.2)
# =============================================================================


@transaction.atomic
def cross_thread_xp_lock(
    character_sheet: CharacterSheet,
    thread: Thread,
    boundary_level: int,
) -> ThreadLevelUnlock:
    """Pay XP to unlock an XP-locked level boundary on a thread.

    Idempotent: if the unlock row already exists, returns it without spending XP.
    Spec A §3.2 lines 774-797.

    Args:
        character_sheet: Character paying XP (must own thread).
        thread: Thread to unlock the boundary on.
        boundary_level: XP-locked boundary level (must exist in ThreadXPLockedLevel).

    Returns:
        ThreadLevelUnlock instance (new or existing).

    Raises:
        InvalidImbueAmount: If ownership fails, boundary <= thread.level, or no price row.
        AnchorCapExceeded: If boundary_level > effective cap.
        XPInsufficient: If the character's locked XP and the account's cannot cover it.
    """
    from world.progression.exceptions import (  # noqa: PLC0415
        InsufficientXPError,
        NoAccountForCharacterError,
    )
    from world.progression.services.xp_ledger import spend_xp_for_character  # noqa: PLC0415

    if thread.owner_id != character_sheet.pk:
        msg = "Character does not own thread."
        raise InvalidImbueAmount(msg)
    if boundary_level <= thread.level:
        msg = "Boundary level must be above thread.level."
        raise InvalidImbueAmount(msg)
    if boundary_level > compute_effective_cap(thread):
        msg = "Boundary level exceeds effective cap."
        raise cap_exceeded_error(thread)(msg)

    locked = ThreadXPLockedLevel.objects.filter(level=boundary_level).first()
    if locked is None:
        msg = "No XP lock defined for this boundary level."
        raise InvalidImbueAmount(msg)

    # Idempotency: if unlock row already exists, return it (no-op).
    existing = ThreadLevelUnlock.objects.filter(
        thread=thread,
        unlocked_level=boundary_level,
    ).first()
    if existing is not None:
        return existing

    from world.magic.services.alterations import enforce_advancement_gate  # noqa: PLC0415

    enforce_advancement_gate(character_sheet)

    try:
        spend_xp_for_character(
            character_sheet, locked.xp_cost, f"Unlocked thread level {boundary_level}"
        )
    except NoAccountForCharacterError as exc:
        msg = "Need " + str(locked.xp_cost) + " XP, but no player holds this character."
        raise XPInsufficient(msg) from exc
    except InsufficientXPError as exc:
        msg = "Need " + str(locked.xp_cost) + " XP, have " + str(exc.available) + "."
        raise XPInsufficient(msg) from exc

    return ThreadLevelUnlock.objects.create(
        thread=thread,
        unlocked_level=boundary_level,
        xp_spent=locked.xp_cost,
    )


# =============================================================================
# Weaving — unlock eligibility + Thread creation
# =============================================================================


def _weave_gift_thread(
    character_sheet: CharacterSheet,
    gift: Gift,
    resonance: ResonanceModel,
    *,
    name: str = "",
    description: str = "",
) -> Thread:
    """GIFT weave: provision the character's one thread on ``gift`` at ``resonance``.

    A gift carries one thread per character (#5123); it holds every resonance on its
    rows. A character who already has a thread on the gift is told to imbue it instead.
    """
    # The gift's ``resonances`` list limits nothing here: a Gift is the substance and any
    # resonance the character holds can feed its thread (owner ruling 2026-11-14, #5123).

    # Read the existing threads through the cached ``character.threads``
    # handler (same cached queryset the resolver reads), not a fresh
    # ``Thread.objects.filter()``. The handler's list is already filtered to
    # retired_at__isnull=True.
    character = character_sheet.character
    if any(
        t.target_kind == TargetKind.GIFT and t.target_gift_id == gift.pk
        for t in character.threads.all()
    ):
        raise ThreadAnchorTakenError(ANCHOR_ALREADY_WOVEN_MESSAGE)

    from world.magic.specialization.services import (  # noqa: PLC0415
        provision_latent_gift_thread,
    )

    thread = provision_latent_gift_thread(character_sheet, gift, resonances=[resonance])
    if name or description:
        thread.name = name
        thread.description = description
        thread.save(update_fields=["name", "description"])
    return thread


def has_woven_a_thread(character_sheet: CharacterSheet) -> bool:
    """Whether the character holds a thread they wove in play.

    Two kinds of thread come with a new character, who did not weave them: the one to their
    Gift, and one for each perk picked in creation, which costs no perk points.
    """
    from_creation = ThreadPerkHolding.objects.held().filter(points_spent=0)
    woven = character_sheet.threads.filter(retired_at__isnull=True)
    woven = woven.exclude(target_kind=TargetKind.GIFT)
    return woven.exclude(pk__in=from_creation.values("thread_id")).exists()


def _satisfy_thread_woven(character_sheet: CharacterSheet) -> None:
    """Fire the THREAD_WOVEN external-act beat for ``weave_thread`` (#1035).

    Cheap-guarded, failure-isolated via ``notify_external_act`` (ADR-0112) — isolation
    from the caller's own ``@transaction.atomic`` block now lives in that shared wrapper.
    Shared by both ``weave_thread`` exit points (the GIFT early-return and the general
    tail) so a successful GIFT weave fires the beat too.
    """
    from world.missions.constants import ExternalAct  # noqa: PLC0415
    from world.missions.services.external_acts import notify_external_act  # noqa: PLC0415

    notify_external_act(character_sheet, ExternalAct.THREAD_WOVEN)


@transaction.atomic
def _has_weaving_unlock(
    character_sheet: CharacterSheet,
    target_kind: str,
    target: object,
) -> bool:
    """Check if a character has the required ThreadWeavingUnlock for a given anchor.

    Spec A §7.4 eligibility table (lines 449-457). Delegates to the cached
    CharacterWeavingUnlockHandler (ADR-0093) — no .filter()/.exists() queries.
    """
    from world.magic.constants import TargetKind  # noqa: PLC0415

    handler = character_sheet.character.weaving_unlocks
    match target_kind:
        case TargetKind.TRAIT:
            return handler.has_unlock_for_trait(target)
        case TargetKind.TECHNIQUE:
            return handler.has_unlock_for_gift(target.gift)  # type: ignore[union-attr]
        case TargetKind.RELATIONSHIP_TRACK:
            return handler.has_unlock_for_relationship(target)  # type: ignore[arg-type]
        case TargetKind.RELATIONSHIP_CAPSTONE:
            # RELATIONSHIP_CAPSTONE inherits from RELATIONSHIP_TRACK unlocks — there is
            # no CAPSTONE-kind unlock row (model constraint "threadweaving_no_capstone").
            # Any RELATIONSHIP_TRACK unlock suffices (#3957).
            return handler.has_unlock_for_kind(TargetKind.RELATIONSHIP_TRACK)
        # Kind-level unlocks: any unlock of that target_kind suffices.
        case TargetKind.FACET | TargetKind.SANCTUM | TargetKind.ORGANIZATION:
            return handler.has_unlock_for_kind(target_kind)
    return False


def _validate_covenant_role_anchor(
    character_sheet: CharacterSheet,
    target: object,
) -> None:
    """Raise ``CovenantRoleNeverHeldError`` when the character never held the role."""
    from world.covenants.exceptions import CovenantRoleNeverHeldError  # noqa: PLC0415

    if not character_sheet.character.covenant_roles.has_ever_held(target):
        raise CovenantRoleNeverHeldError


def _validate_mantle_anchor(
    character_sheet: CharacterSheet,
    target: object,
) -> None:
    """Record mantle clearances and raise ``MantleNotClearedError`` if uncleared."""
    from world.items.services.mantle import (  # noqa: PLC0415
        get_max_cleared_mantle_level,
        record_mantle_clearances,
    )

    record_mantle_clearances(character_sheet, target)  # type: ignore[invalid-argument-type]
    if get_max_cleared_mantle_level(character_sheet, target) < 1:  # type: ignore[invalid-argument-type]
        raise MantleNotClearedError


def _validate_organization_anchor(
    character_sheet: CharacterSheet,
    target: object,
) -> None:
    """Validate org membership + kind-level weaving unlock for ORGANIZATION threads."""
    from world.magic.constants import TargetKind  # noqa: PLC0415

    # Gate 1: active membership — the character's persona must be an active
    # member of the target org. Read through the persona's membership list.
    persona = character_sheet.primary_persona
    if persona is None:
        msg = "Character has no primary persona; cannot verify org membership."
        raise WeavingUnlockMissing(msg)
    memberships = list(persona.organization_memberships.all())
    is_member = any(
        m.organization_id == target.pk  # type: ignore[union-attr]
        and m.left_at is None
        and m.exiled_at is None
        for m in memberships
    )
    if not is_member:
        msg = "Character is not an active member of this organization."
        raise WeavingUnlockMissing(msg)
    # Gate 2: kind-level weaving unlock.
    if not character_sheet.character.weaving_unlocks.has_unlock_for_kind(TargetKind.ORGANIZATION):
        msg = "Character lacks the ORGANIZATION weaving unlock."
        raise WeavingUnlockMissing(msg)


def relationship_side_from_row(
    row: CharacterRelationship | RelationshipCapstone,
) -> CharacterRelationship:
    """Narrow a RELATIONSHIP_TRACK/RELATIONSHIP_CAPSTONE anchor row to its
    ``CharacterRelationship`` side (#3957).

    ``row`` is either a ``CharacterRelationship`` (RELATIONSHIP_TRACK — the side
    itself) or a ``RelationshipCapstone`` (RELATIONSHIP_CAPSTONE — exposes
    ``.relationship``). Shared by ``_validate_relationship_ownership`` (this module)
    and ``_relationship_target_present`` (``services/resonance.py``) so the two
    ``hasattr`` narrowing spellings can't drift (review Minor 12).
    """
    return row if hasattr(row, "source_id") else row.relationship  # type: ignore[union-attr]


def _validate_relationship_ownership(
    character_sheet: CharacterSheet,
    target: object,
) -> None:
    """Raise ``RelationshipBondNotOwned`` when the target's relationship is foreign.

    ``target`` is either a ``CharacterRelationship`` (RELATIONSHIP_TRACK — the side
    itself) or a ``RelationshipCapstone`` (RELATIONSHIP_CAPSTONE — exposes
    ``.relationship``); only the relationship's own source may weave a thread on it.
    Checked AFTER the unlock gate (#2033 adversarial review): defense-in-depth for
    direct service callers — the API and telnet resolvers are already scoped, so
    neither can reach this branch with a foreign row. Ordering it after the unlock
    check means an unlocked-but-unauthorized caller sees WeavingUnlockMissing first,
    never learning whether the foreign row even exists.
    """
    side = relationship_side_from_row(target)  # type: ignore[arg-type]
    if side.source_id != character_sheet.pk:
        raise RelationshipBondNotOwned


def _validate_technique_ownership(
    character_sheet: CharacterSheet,
    target: object,
) -> None:
    """Raise ``TechniqueNotOwned`` when the character doesn't know the technique (#1582)."""
    from world.magic.exceptions import TechniqueNotOwned  # noqa: PLC0415
    from world.magic.models import CharacterTechnique  # noqa: PLC0415

    if not CharacterTechnique.objects.filter(character=character_sheet, technique=target).exists():
        raise TechniqueNotOwned


def _validate_anchor(
    character_sheet: CharacterSheet,
    target_kind: str,
    target: object,
) -> None:
    """Dispatch anchor-specific validation before thread creation.

    COVENANT_ROLE, MANTLE, and ORGANIZATION have bespoke validation; all other
    kinds fall through to the generic ``_has_weaving_unlock`` gate.
    """
    from world.magic.constants import TargetKind  # noqa: PLC0415

    if target_kind == TargetKind.COVENANT_ROLE:
        _validate_covenant_role_anchor(character_sheet, target)
    elif target_kind == TargetKind.MANTLE:
        _validate_mantle_anchor(character_sheet, target)
    elif target_kind == TargetKind.ORGANIZATION:
        _validate_organization_anchor(character_sheet, target)
    elif not _has_weaving_unlock(character_sheet, target_kind, target):
        msg = "Character lacks the required ThreadWeavingUnlock for this anchor."
        raise WeavingUnlockMissing(msg)


_ANCHOR_FIELDS: dict[str, str] = {
    TargetKind.TRAIT: "target_trait",
    TargetKind.TECHNIQUE: "target_technique",
    TargetKind.RELATIONSHIP_TRACK: "target_relationship",
    TargetKind.RELATIONSHIP_CAPSTONE: "target_capstone",
    TargetKind.FACET: "target_facet",
    TargetKind.COVENANT_ROLE: "target_covenant_role",
    TargetKind.MANTLE: "target_mantle",
    TargetKind.ORGANIZATION: "target_organization",
}


def _refuse_taken_anchor(character_sheet: CharacterSheet, target_kind: str, target: object) -> None:
    """Raise ``ThreadAnchorTakenError`` when the character already has a live thread on it.

    One thread per anchor (#5123): a thread holds several resonances, so a second weave on
    the same anchor is an imbue on the first. The owner is locked and the table is read, so
    that a weave and a move made at the same moment cannot both take the anchor (#6164).
    """
    from world.magic.services.perks import lock_owner  # noqa: PLC0415

    lock_owner(character_sheet.pk)
    on_anchor = Thread.objects.filter(owner=character_sheet, target_kind=target_kind)
    if on_anchor.filter(retired_at__isnull=True, **{_ANCHOR_FIELDS[target_kind]: target}).exists():
        raise ThreadAnchorTakenError(ANCHOR_ALREADY_WOVEN_MESSAGE)


@transaction.atomic
def weave_thread(  # noqa: PLR0913
    character_sheet: CharacterSheet,
    target_kind: str,
    target: object,
    resonance: ResonanceModel,
    *,
    name: str = "",
    description: str = "",
) -> Thread:
    """Create a new Thread anchored to the given target.

    Spec A §7.4. Validates eligibility via CharacterThreadWeavingUnlock before
    creating the Thread.

    Args:
        character_sheet: Character creating the thread.
        target_kind: TargetKind discriminator string.
        target: The anchor object (Trait, Technique, CharacterRelationship (the
                weaver's own side), RelationshipCapstone, Facet, CovenantRole).
        resonance: Resonance this thread channels.
        name: Optional narrative name.
        description: Optional narrative description.

    Returns:
        Newly created Thread instance.

    Raises:
        WeavingUnlockMissing: If the character lacks the required weaving unlock.
        CovenantRoleNeverHeldError: If target_kind is COVENANT_ROLE and the
                character has never held the role.
        RelationshipBondNotOwned: If target_kind is RELATIONSHIP_TRACK or
                RELATIONSHIP_CAPSTONE and the target's relationship is not the
                weaving character's own (relationship.source != character_sheet).
        RelationshipTierTooLow: If target_kind is RELATIONSHIP_TRACK and the side's
                claimed tier is below ``RelationshipGrowthConfig.thread_min_tier``.
    """
    from world.magic.constants import TargetKind  # noqa: PLC0415

    if target_kind == TargetKind.GIFT:
        thread = _weave_gift_thread(
            character_sheet, target, resonance, name=name, description=description
        )
        _satisfy_thread_woven(character_sheet)
        return thread

    _validate_anchor(character_sheet, target_kind, target)
    _refuse_taken_anchor(character_sheet, target_kind, target)

    if target_kind in (TargetKind.RELATIONSHIP_TRACK, TargetKind.RELATIONSHIP_CAPSTONE):
        _validate_relationship_ownership(character_sheet, target)

    if target_kind == TargetKind.RELATIONSHIP_TRACK:
        from world.relationships.services import get_growth_config  # noqa: PLC0415

        needed = get_growth_config().thread_min_tier
        if target.tier < needed:  # type: ignore[union-attr]
            raise RelationshipTierTooLow(needed, target.tier)  # type: ignore[union-attr]

    # A signature (TECHNIQUE) thread requires that the character actually knows
    # the technique being signed (#1582).
    if target_kind == TargetKind.TECHNIQUE:
        _validate_technique_ownership(character_sheet, target)

    kwargs: dict[str, object] = {
        "owner": character_sheet,
        "resonance": resonance,
        "target_kind": target_kind,
        "name": name,
        "description": description,
        "level": 0,
        "developed_points": 0,
    }
    kwargs[_ANCHOR_FIELDS[target_kind]] = target
    thread = Thread.objects.create(**kwargs)
    write_resonance_rows(thread, [resonance])
    # Invalidate first: the weave's own checks may have loaded the handler's cache, and the
    # recompute reads the baseline from it (it must see the thread just woven).
    character_sheet.character.threads.invalidate()
    recompute_max_health_with_threads(character_sheet)

    # For ORGANIZATION threads, mint CharacterTechnique rows for the org's
    # acquired gifts whose supported-resonance set contains the thread's chosen
    # resonance. Idempotent — existing technique ownership is skipped.
    if target_kind == TargetKind.ORGANIZATION:
        from world.magic.constants import AcquisitionOrigin  # noqa: PLC0415
        from world.magic.models import CharacterTechnique  # noqa: PLC0415

        org = target  # type: ignore[assignment]
        handler = org.gift_grants_handler
        techniques = handler.acquired_techniques_for(resonance)
        for technique in techniques:
            CharacterTechnique.objects.get_or_create(
                character=character_sheet,
                technique=technique,
                defaults={"origin": AcquisitionOrigin.ORGANIZATION_GRANT},
            )

    _satisfy_thread_woven(character_sheet)

    return thread


@transaction.atomic
def weave_tether_bond_thread(
    character_sheet: CharacterSheet,
    capstone: RelationshipCapstone,
    resonance: ResonanceModel,
    *,
    name: str = "",
    description: str = "",
) -> Thread:
    """Weave the Sineater's half of a Soul Tether onto their own side's ritual capstone.

    The tether's formation grants this thread, so it skips the ThreadWeavingUnlock gate that
    ``weave_thread`` enforces in play (the Sineater paid nothing toward an unlock; the
    Sinner's unlock is checked by ``accept_soul_tether``). It still refuses a capstone that
    is not on the owner's own relationship side and an anchor the owner already holds.

    Call only from Soul Tether formation or ``ensure_sineater_thread``.
    """
    _validate_relationship_ownership(character_sheet, capstone)
    _refuse_taken_anchor(character_sheet, TargetKind.RELATIONSHIP_CAPSTONE, capstone)
    thread = Thread.objects.create(
        owner=character_sheet,
        resonance=resonance,
        target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
        target_capstone=capstone,
        name=name,
        description=description,
        level=0,
        developed_points=0,
    )
    write_resonance_rows(thread, [resonance])
    character_sheet.character.threads.invalidate()
    recompute_max_health_with_threads(character_sheet)
    return thread


@transaction.atomic
def weave_creation_technique_thread(
    character_sheet: CharacterSheet,
    technique: Technique,
    resonance: ResonanceModel,
    *,
    level: int,
) -> Thread:
    """Character creation weaves a TECHNIQUE thread at a starting level (#4099).

    Creation pays for this in CG points (the flourish's own cost), so it bypasses the
    ThreadWeavingUnlock gate ``weave_thread`` enforces in play. ``level`` is the stored
    level. It never starts a thread past ``CREATION_PERSONALIZATION_MAX_LEVEL`` (below
    the first crossing), so no crossing ceremony or threshold is skipped, and never past
    the effective cap.

    Call only from character-creation finalize.
    """
    from world.magic.constants import CREATION_PERSONALIZATION_MAX_LEVEL  # noqa: PLC0415
    from world.magic.exceptions import CreationThreadLevelTooHigh  # noqa: PLC0415

    if level > CREATION_PERSONALIZATION_MAX_LEVEL:
        raise CreationThreadLevelTooHigh
    _validate_technique_ownership(character_sheet, technique)
    thread = Thread(
        owner=character_sheet,
        resonance=resonance,
        target_kind=TargetKind.TECHNIQUE,
        target_technique=technique,
        level=level,
    )
    if level > compute_effective_cap(thread):
        msg = "Starting level exceeds the technique's anchor cap."
        raise AnchorCapExceeded(msg)
    thread.full_clean()
    thread.save()
    write_resonance_rows(thread, [resonance])
    character_sheet.character.threads.invalidate()
    recompute_max_health_with_threads(character_sheet)
    return thread


def thread_move_cost(thread: Thread) -> int:
    """What moving the thread to another facet costs, in coppers (#6164)."""
    return THREAD_MOVE_GOLD_PER_TEN_LEVELS * max(1, thread_rung(thread.level)) * COPPERS_PER_GOLD


@transaction.atomic
def move_thread_to_facet(thread: Thread, facet: Facet) -> Thread:
    """Move a facet thread, with its level and resonances, to another facet for gold (#6164).

    Raises:
        ThreadCannotMove: It is not a live facet thread, it holds a perk made for the facet it
            is on, or its owner cannot pay.
        ThreadAnchorTakenError: The owner already has a thread on ``facet``.
    """
    from world.currency.services import get_or_create_purse, transfer  # noqa: PLC0415
    from world.magic.services.perks import held_perks  # noqa: PLC0415

    owner = thread.owner
    # First, because it locks the owner: two moves at once would both pay.
    _refuse_taken_anchor(owner, TargetKind.FACET, facet)
    if thread.target_kind != TargetKind.FACET or thread.retired_at is not None:
        raise ThreadCannotMove
    if any(holding.perk.target_facet_id is not None for holding in held_perks(thread)):
        msg = f"This thread has a perk made for {thread.target_facet.name}. Refund that perk first."
        raise ThreadCannotMove(msg)
    cost = thread_move_cost(thread)
    try:
        transfer(
            amount=cost,
            reason=f"Moved a thread from {thread.target_facet.name} to {facet.name}",
            from_purse=get_or_create_purse(owner),
        )
    except ValidationError as exc:
        msg = f"Moving this thread costs {format_coppers(cost)}, more than you have."
        raise ThreadCannotMove(msg) from exc
    thread.target_facet = facet
    thread.save(update_fields=["target_facet", "updated_at"])
    owner.character.threads.invalidate()
    recompute_max_health_with_threads(owner)
    return thread


def update_thread_narrative(
    thread: Thread,
    *,
    name: str | None = None,
    description: str | None = None,
) -> Thread:
    """Update the narrative name and/or description of a thread.

    Only provided fields are updated. Spec A §3.6.

    Args:
        thread: Thread to update.
        name: New name (omit to leave unchanged).
        description: New description (omit to leave unchanged).

    Returns:
        The updated Thread instance.
    """
    if name is not None:
        thread.name = name
    if description is not None:
        thread.description = description
    thread.save(update_fields=["name", "description", "updated_at"])
    return thread


# =============================================================================
# Imbuing-ritual UI queries (Spec A §3.6)
# =============================================================================

# TODO(perf): The three prospect helpers below each fire a Thread.objects.filter(owner=...)
# query; ThreadHubSummaryView calls all three, so a hub render is 3 thread queries plus
# any per-kind anchor-cap queries (compute_anchor_cap hits CharacterTraitValue,
# current_tier traversal, etc.). Acceptable at low thread counts but worth profiling
# if a character grows past ~20 threads. RELATIONSHIP_TRACK/RELATIONSHIP_CAPSTONE anchor
# caps (#3957) additionally call CharacterRelationship.pair_depth(), which reads the
# OTHER side via CharacterRelationship.reverse — a fresh query per relationship-anchored
# thread that select_related cannot reach (it isn't an FK from the thread's own row).


def imbue_ready_threads(character_sheet: CharacterSheet) -> list[Thread]:
    """Return threads that any resonance the character holds can imbue (#5123).

    A thread is ready when some held resonance has a balance above zero and the thread's
    level is under the cap that resonance faces (the FACET and ORGANIZATION caps key on
    the resonance). Spec A §3.6.
    """
    threads = list(
        Thread.objects.filter(owner=character_sheet, retired_at__isnull=True).select_related(
            "resonance__affinity",
            "target_trait",
            "target_technique",
            "target_relationship",
            "target_capstone",
            "target_capstone__relationship",
        )
    )
    funded = [
        cr.resonance
        for cr in CharacterResonance.objects.filter(
            character_sheet=character_sheet, balance__gt=0
        ).select_related("resonance")
    ]
    level_cap = compute_level_cap(character_sheet)
    return [t for t in threads if _can_be_imbued_by_any(t, funded, level_cap)]


def _can_be_imbued_by_any(thread: Thread, funded: list[ResonanceModel], level_cap: int) -> bool:
    """Whether some funded resonance can raise the thread's level.

    Every funded resonance may feed any thread. The anchor cap is read once unless the
    anchor's cap keys on the resonance being spent (FACET, ORGANIZATION).
    """
    if not funded:
        return False
    if thread.target_kind in _RESONANCE_KEYED_ANCHORS:
        return any(thread.level < min(level_cap, compute_anchor_cap(thread, r)) for r in funded)
    return thread.level < min(level_cap, compute_anchor_cap(thread))


def near_xp_lock_threads(
    character_sheet: CharacterSheet,
    within: int = 100,
) -> list[ThreadXPLockProspect]:
    """Return threads whose dev_points are within `within` of the next XP-locked boundary.

    Only boundaries that aren't already unlocked are included. Spec A §3.6.
    """
    threads = list(Thread.objects.filter(owner=character_sheet, retired_at__isnull=True))
    if not threads:
        return []
    next_boundaries = {(thread_rung(t.level) + 1) * THREAD_RUNG_SIZE for t in threads}
    locked_map = {
        locked.level: locked
        for locked in ThreadXPLockedLevel.objects.filter(level__in=next_boundaries)
    }
    unlocked_pairs = set(
        ThreadLevelUnlock.objects.filter(
            thread__in=threads, unlocked_level__in=next_boundaries
        ).values_list("thread_id", "unlocked_level")
    )
    out: list[ThreadXPLockProspect] = []
    for t in threads:
        next_boundary = (thread_rung(t.level) + 1) * THREAD_RUNG_SIZE
        locked = locked_map.get(next_boundary)
        if locked is None:
            continue
        if (t.pk, next_boundary) in unlocked_pairs:
            continue
        dp_needed = sum(dp_cost_for_step(n) for n in range(t.level, next_boundary))
        dp_to_boundary = dp_needed - t.developed_points
        if dp_to_boundary <= within:
            out.append(
                ThreadXPLockProspect(
                    thread=t,
                    boundary_level=next_boundary,
                    xp_cost=locked.xp_cost,
                    dev_points_to_boundary=max(dp_to_boundary, 0),
                )
            )
    return out


def threads_blocked_by_cap(character_sheet: CharacterSheet) -> list[Thread]:
    """Return threads that are at their effective cap (no further imbuing helps).

    Spec A §3.6.
    """
    threads = list(Thread.objects.filter(owner=character_sheet, retired_at__isnull=True))
    level_cap = compute_level_cap(character_sheet)
    return [t for t in threads if t.level >= min(level_cap, compute_anchor_cap(t))]


def weaving_eligibility_for(character_sheet: CharacterSheet) -> dict[str, bool]:
    """Return whether the character has at least one weaving unlock per TargetKind.

    Returns a dict keyed by TargetKind values (strings), all False for a character
    with no unlocks. COVENANT_ROLE is special: it requires the character to have
    ever held any covenant role (no authored ThreadWeavingUnlock for this kind).
    """
    unlocks = list(
        CharacterThreadWeavingUnlock.objects.filter(
            character=character_sheet,
        ).select_related("unlock")
    )
    eligibility: dict[str, bool] = {kind.value: False for kind in TargetKind}
    for cu in unlocks:
        eligibility[cu.unlock.target_kind] = True

    # COVENANT_ROLE eligibility: character has ever held any covenant role.
    # The CharacterCovenantRoleHandler is accessed via character.covenant_roles.
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    eligibility[TargetKind.COVENANT_ROLE.value] = CharacterCovenantRole.objects.filter(
        character_sheet=character_sheet
    ).exists()

    return eligibility


# =============================================================================
# ThreadWeaving teaching-offer acceptance (Spec A §6.1, §6.2)
# =============================================================================


def compute_thread_weaving_xp_cost(
    unlock: ThreadWeavingUnlock,
    learner: CharacterSheet,
) -> int:
    """Compute the XP cost for a learner to acquire a ThreadWeavingUnlock (Spec A §6.2).

    Returns ``unlock.xp_cost`` for Path-neutral unlocks (no paths M2M set) and
    for learners whose path history intersects the unlock's paths.  Returns
    ``int(unlock.xp_cost * unlock.out_of_path_multiplier)`` for learners who
    have never walked any of the unlock's paths.
    """
    unlock_paths = set(unlock.paths.all())
    if not unlock_paths:
        return unlock.xp_cost  # Path-neutral

    learner_paths = {h.path for h in learner.path_history.select_related("path")}
    if learner_paths & unlock_paths:
        return unlock.xp_cost  # in-Path

    return int(unlock.xp_cost * unlock.out_of_path_multiplier)  # out-of-Path


@transaction.atomic
def accept_thread_weaving_unlock(
    learner: CharacterSheet,
    offer: ThreadWeavingTeachingOffer,
) -> LessonPurchase[CharacterThreadWeavingUnlock]:
    """Accept a ThreadWeavingTeachingOffer on behalf of a learner (Spec A §6.1).

    Mirrors ``CodexTeachingOffer.accept`` but implemented as a module-level
    service function (Spec A §3.6).  Steps (in order inside the atomic txn):

    1. Refuse an unlock the learner holds (``ValueError``), then compute the XP cost via
       ``compute_thread_weaving_xp_cost``.
    2. Verify learner has enough XP; raise ``XPInsufficient`` if not.
    3. Deduct learner XP and record an ``XPTransaction``.
    4. Consume teacher's banked AP.
    5. Create the ``CharacterThreadWeavingUnlock`` row.
    6. Roll the lesson's check for bonus development points (#4456). The roll never
       touches the XP price; it returns nothing when staff mapped no skill to weaving.

    Returns the row and the bonus together.

    Gold transfer is TODO (matching codex's deferred economy TODO).
    Learner AP is NOT spent — ``ThreadWeavingUnlock`` has no ``learn_cost``
    field, unlike ``CodexEntry``.
    """
    from world.magic.services.alterations import enforce_advancement_gate  # noqa: PLC0415

    enforce_advancement_gate(learner)

    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.progression.exceptions import (  # noqa: PLC0415
        InsufficientXPError,
        NoAccountForCharacterError,
    )
    from world.progression.services.xp_ledger import spend_xp_for_character  # noqa: PLC0415

    unlock = offer.unlock
    if CharacterThreadWeavingUnlock.objects.filter(character=learner, unlock=unlock).exists():
        msg = f"You have already learned to weave {unlock.display_name}."
        raise ValueError(msg)
    xp_cost = compute_thread_weaving_xp_cost(unlock, learner)

    # Debits the account pool and credits the learner's lifetime spend (#3748).
    try:
        spend_xp_for_character(learner, xp_cost, f"ThreadWeaving unlock: {unlock}")
    except NoAccountForCharacterError as exc:
        msg = "Learner character has no linked account; cannot spend XP."
        raise XPInsufficient(msg) from exc
    except InsufficientXPError as exc:
        msg = f"Need {xp_cost} XP to learn {unlock}, have {exc.available}."
        raise XPInsufficient(msg) from exc

    # Consume teacher's banked AP commitment.
    teacher_pool = ActionPointPool.get_or_create_for_character(offer.teacher.character)
    teacher_pool.consume_banked(offer.banked_ap)

    # TODO: Transfer gold when economy system exists (matching codex TODO).

    purchase = CharacterThreadWeavingUnlock.objects.create(
        character=learner,
        unlock=unlock,
        xp_spent=xp_cost,
        teacher=offer.teacher,
    )
    # Invalidate the cached handler so the next read sees the new unlock (ADR-0093).
    learner.character.weaving_unlocks.invalidate()

    from world.magic.services.lesson_bonus import award_lesson_bonus  # noqa: PLC0415

    bonus = award_lesson_bonus(
        learner,
        MagicActivity.THREAD_WEAVING,
        teacher=offer.teacher,
        label=f"Weaving lesson: {unlock}",
    )
    return LessonPurchase(receipt=purchase, bonus=bonus)


# =============================================================================
# Phase 14 — Thread survivability tuning (#1175)
# =============================================================================

THREAD_SURVIVABILITY_DEFAULTS: dict[str, tuple[int, int, int]] = {
    # vital_target: (coefficient, cap, half_saturation)
    VitalBonusTarget.DAMAGE_TAKEN_REDUCTION: (1, 20, 8),
    VitalBonusTarget.MAX_HEALTH: (1, 80, 10),
    VitalBonusTarget.DEATH_SAVE: (1, 15, 8),
    VitalBonusTarget.KNOCKOUT_RESIST: (1, 15, 8),
    VitalBonusTarget.PERMANENT_WOUND_RESIST: (1, 15, 8),
}


def seed_thread_survivability_tuning() -> None:
    """Idempotently author the default ThreadSurvivabilityTuning rows (#1175)."""
    from world.magic.models import ThreadSurvivabilityTuning  # noqa: PLC0415

    for target, (coefficient, cap, half) in THREAD_SURVIVABILITY_DEFAULTS.items():
        ThreadSurvivabilityTuning.objects.get_or_create(
            vital_target=target,
            defaults={"coefficient": coefficient, "cap": cap, "half_saturation": half},
        )


def get_thread_survivability_tuning(vital_target: str) -> "ThreadSurvivabilityTuning | None":  # noqa: F821, UP037
    """Return the tuning row for a target, or None if unseeded (baseline 0)."""
    from world.magic.models import ThreadSurvivabilityTuning  # noqa: PLC0415

    return ThreadSurvivabilityTuning.objects.filter(vital_target=vital_target).first()


def _soft_cap(score: Decimal | int, cap: int, half_saturation: int) -> int:
    """round(cap * score / (score + half)) with a 0 floor at score<=0."""
    if score <= 0:
        return 0
    return round(cap * score / (score + half_saturation))


def survivability_baseline(character: ObjectDB, vital_target: str) -> int:
    """Universal soft-capped survivability baseline from thread investment (#1175),
    amplified per-thread by the fashion/motif coherence of each thread's own
    resonance (#1252).

    S = coefficient × Σ depth(t) × coherence_factor(t) over owned (non-retired)
    threads, where depth(t) = thread_level_multiplier(thread.level) (#1718) and
    coherence_factor(t) = min(coherence_max_multiplier, 1 +
    motif_coherence_bonus(sheet, thread.resonance) / coherence_scale). An
    uncoordinated wardrobe yields factor 1.0 (no penalty).
    baseline = round(cap × S / (S + half_saturation)); 0 with no tuning row or
    no threads.
    """
    from world.mechanics.services import motif_coherence_bonus  # noqa: PLC0415

    tuning = get_thread_survivability_tuning(vital_target)
    if tuning is None:
        return 0
    threads = character.threads._all  # noqa: SLF001 — same handler used by passive_vital_bonuses
    sheet = character.sheet_data
    score = Decimal(0)
    coherence_by_resonance: dict[int, int] = {}
    for t in threads:
        depth = thread_level_multiplier(t.level)
        factor = Decimal(1)
        if tuning.coherence_scale:
            if t.resonance_id not in coherence_by_resonance:
                coherence_by_resonance[t.resonance_id] = motif_coherence_bonus(
                    sheet, t.resonance_id
                )
            bonus = coherence_by_resonance[t.resonance_id]
            factor = min(
                Decimal(str(tuning.coherence_max_multiplier)),
                Decimal(1) + Decimal(bonus) / Decimal(tuning.coherence_scale),
            )
        score += Decimal(depth) * factor
    scaled = tuning.coefficient * score
    return _soft_cap(scaled, tuning.cap, tuning.half_saturation)


def vow_thread_level(sheet: CharacterSheet, role: CovenantRole) -> int:
    """The stored level of ``sheet``'s live COVENANT_ROLE thread on ``role``'s anchor (#5093).

    The vow thread is the one thread vow perks and vow power read; a character's other
    threads add nothing to them (ruling 2026-11-15). Threads anchor on the anchor role, so a
    sub-role reads its parent's thread. 0 when she holds no live thread there, so a holder
    with no vow thread contributes nothing and never raises. Reads the cached
    ``character.threads`` handler, so it costs no query once the handler is warm.
    """
    anchor_id = role.parent_role_id or role.pk
    for thread in sheet.character.threads.threads_of_kind(TargetKind.COVENANT_ROLE):
        if thread.target_covenant_role_id == anchor_id:
            return thread.level
    return 0


def vow_thread_width(thread_level: int, table: BaselineTable | None = None) -> int:
    """One CHECK level's width at the rung of a vow thread stored at ``thread_level`` (#5093).

    The unit every vow perk and vow power term is a share of: ``thread_rung(thread_level)``
    is the level the vow acts at, and its width is the points one level spans there. 0 for
    a thread below rung 1 (no thread, or a thread still under 10), which is how a holder
    with no vow thread adds nothing, and 0 on a database with no CHECK baseline rows at all
    (nothing is authored to scale against, as ``level_points`` reads it). A caller summing
    many terms passes one loaded ``table`` (``load_baselines``) so the baseline rows are read
    once. Raises ``ModifierConfigError`` when the ladder has a single row and so no width.
    """
    rung = thread_rung(thread_level)
    if rung <= 0:
        return 0
    if table is None:
        from world.checks.modifier_values import load_baselines  # noqa: PLC0415

        table = load_baselines()
    if not table.levels:
        return 0
    return table.width(rung)


def _survivability_save(character: ObjectDB, vital_target: str) -> int:
    """One save's modifier: the thread investment baseline, plus the thread's own vital bonuses.

    The baseline is the soft-capped score of every owned thread (#1175). The passive tier-0
    ``VITAL_BONUS`` rows authored for this target and the paid pulls' snapshots of the same
    target add to it, the way they already add to max health and damage reduction (#5424).
    """
    return (
        survivability_baseline(character, vital_target)
        + character.threads.passive_vital_bonuses(vital_target)
        + character.combat_pulls.active_pull_vital_bonuses(vital_target)
    )


def survivability_save_baselines(character: ObjectDB) -> ThreadSurvivabilitySaves:
    """Per-tier survivability save modifiers from thread investment (#1250, #5424).

    Each is added to the character's rollmod in the matching tier of
    ``roll_injuries``: the soft-capped baseline of her threads, the passive
    ``VITAL_BONUS`` rows authored for that save, and what her pulled threads add this round.
    All 0 for a lone wolf.
    """
    return ThreadSurvivabilitySaves(
        wound=_survivability_save(character, VitalBonusTarget.PERMANENT_WOUND_RESIST),
        death=_survivability_save(character, VitalBonusTarget.DEATH_SAVE),
        knockout=_survivability_save(character, VitalBonusTarget.KNOCKOUT_RESIST),
    )


# =============================================================================
# Phase 13 — VITAL_BONUS routing (Spec A §3.8, §5.5, §5.8, §7.4)
# =============================================================================


def recompute_max_health_with_threads(character_sheet: CharacterSheet) -> int:
    """Recompute max_health folding in thread-derived VITAL_BONUS addends.

    Spec A §5.8 lines 1644–1657 + §7.4 lines 2011–2024. Sums two
    contribution sources and delegates to ``vitals.recompute_max_health``:

    - passive tier-0 VITAL_BONUS rows on every owned thread
      (via ``character.threads.passive_vital_bonuses(MAX_HEALTH)``)
    - active-pull tier 1+ contributions from any live ``CombatPull``
      (via ``character.combat_pulls.active_pull_vital_bonuses(MAX_HEALTH)``)

    Clamp-not-injure semantics (§3.8) live in ``recompute_max_health`` itself:
    when a pull expires and this is called from ``expire_pulls_for_round``,
    the new max may drop below the character's current health. Current is
    clamped to the new max — it never gets *pushed below* its existing
    value, so pull expiry cannot retroactively injure.

    Returns the new max_health value.
    """
    from world.vitals.services import recompute_max_health  # noqa: PLC0415

    character = character_sheet.character
    passive = character.threads.passive_vital_bonuses(VitalBonusTarget.MAX_HEALTH)
    pulled = character.combat_pulls.active_pull_vital_bonuses(VitalBonusTarget.MAX_HEALTH)
    baseline = survivability_baseline(character, VitalBonusTarget.MAX_HEALTH)
    return recompute_max_health(character_sheet, thread_addend=passive + pulled + baseline)


def apply_damage_reduction_from_threads(
    character: ObjectDB,
    incoming_damage: int,
) -> int:
    """Reduce incoming damage by thread-derived DAMAGE_TAKEN_REDUCTION.

    Spec A §5.8 lines 1658–1668 + §7.4 lines 2025–2030. Reads passive tier-0
    + active-pull tier 1+ DAMAGE_TAKEN_REDUCTION contributions and returns
    ``max(0, incoming_damage - total)``. Called inline from combat's
    damage pipeline (``apply_damage_to_participant``) between
    ``DAMAGE_PRE_APPLY`` event modification and the actual vitals debit.

    We call this directly from the service rather than registering as a
    flow subscriber: the flow/event system in this codebase routes through
    FlowDefinition DB rows and can't invoke arbitrary Python functions as
    subscribers (see Phase 13 Open Item 3). Thread DR is a read-only
    Python computation over per-character handler caches; inlining it is
    both simpler and cheaper than building subscriber infrastructure.
    """
    passive = character.threads.passive_vital_bonuses(VitalBonusTarget.DAMAGE_TAKEN_REDUCTION)
    pulled = character.combat_pulls.active_pull_vital_bonuses(
        VitalBonusTarget.DAMAGE_TAKEN_REDUCTION,
    )
    baseline = survivability_baseline(character, VitalBonusTarget.DAMAGE_TAKEN_REDUCTION)
    return max(0, incoming_damage - (passive + pulled + baseline))


def gift_thread_resistance(character: ObjectDB, damage_type: DamageType) -> int:
    """Total damage-type-specific resistance from gift threads (#1580).

    Mirrors ``conditions.resistance_modifier(damage_type)``: returns a POSITIVE
    value that is subtracted on the SAME incoming-damage computation in
    ``apply_damage_to_participant`` where the species drawback's negative
    ``ConditionResistanceModifier`` is applied, so the drawback vulnerability and
    the gift resistance net correctly. Combines:

    - passive tier-0 RESISTANCE rows on owned threads (flat ``resistance_amount``,
      gated by ``min_thread_level``); and
    - active paid-pull RESISTANCE snapshots (``scaled_value`` =
      ``resistance_amount × level_multiplier``), stronger at higher thread level.

    This is the damage-type-specific counterpart to
    ``apply_damage_reduction_from_threads`` (which is damage-type-agnostic). It is
    wired only at the combat damage seam — the same seam where the drawback
    vulnerability is read — because that is where the two must net; the DoT/trap
    seams apply neither the condition resistance nor this gift resistance.
    """
    passive = character.threads.passive_damage_type_resistance(damage_type)
    pulled = character.combat_pulls.active_pull_resistance(damage_type)
    return passive + pulled
