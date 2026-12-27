"""Power term providers for _derive_power (#637).

Each provider is a callable ``(PowerTermContext) -> int`` registered in
``_PROVIDERS``. ``_derive_power`` calls every provider and sums their
contributions on top of the CharacterModifier/condition modifier totals.

Adding a new term: write a function, register it below.  The function owns
its own config query (a singleton model or constants) and returns 0 when
unconfigured so the term is opt-in for staff.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from world.magic.services.kindled_math import scale_by_kindled_boost
from world.magic.services.resonance_checks import FULL_WORTH_PERCENT
from world.magic.services.technique_functions import functions_of

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import (
        Affinity,
        AuraPowerConfig,
        CovenantRoleBlendConfig,
        KindledStrengthTier,
        LevelPowerConfig,
        Resonance,
        Technique,
        Thread,
    )
    from world.magic.services.edges import EdgeLine, EdgePart
    from world.magic.types.kindling import KindledResonance
    from world.magic.types.personalization import PricePayment
    from world.missions.models import MissionInstance


@dataclass(frozen=True)
class ApplicableThread:
    """A thread that is in-scope for a given cast, with its pull tier.

    ``pull_tier`` is 0 when the thread is passive (not actively pulled),
    or 1–3 when the caster has pulled it at that tier for this action.
    """

    thread: Thread
    pull_tier: int  # 0 = passive, 1–3 = actively pulled
    payer: Resonance | None = None  # the resonance paying a pull (#5123); None = leading


@dataclass(frozen=True)
class PowerTermContext:
    """Immutable snapshot of cast context passed to every power term provider.

    ``situation_ctx`` (#2536, Task 4): the SUBJECT's live resolution context —
    a ``CombatRoundContext`` (``world/combat/round_context.py``) when the cast
    is resolving inside combat, or ``None`` for a non-combat/standalone cast.
    Threaded straight through from ``_derive_power``'s own ``situation_ctx``
    parameter to ``perks.services.applicable_perks`` via
    ``vow_situational_power_term`` below — combat-positioning situations
    (``AT_RANGE``/``IN_MELEE``/...) only ever hold when this is a real
    ``CombatRoundContext``; DB-state situations (``TARGET_DISTRACTED``,
    ``DURING_NEGOTIATION``, ...) hold regardless. Defaulted so every existing
    constructor (non-combat call sites, every test fixture) stays valid
    unchanged.

    ``target_sheet`` (#2536, Task 4 review fix): the cast's primary target's
    ``CharacterSheet``, or ``None`` when the cast has no target (SELF casts,
    non-combat casts, an NPC-only opponent with no linked ``CharacterSheet``).
    Threaded straight through to ``perks.services.applicable_perks``'s
    ``target=`` kwarg via ``vow_situational_power_term`` below — this is what
    lets the sheet-keyed target situations fire for ``POWER_BONUS``
    (``TARGET_FAVORABLY_DISPOSED`` needs it; ``TARGET_DISTRACTED``,
    ``TARGET_SWAYED_BY_ALLY`` and ``TARGET_FOCUSED_ELSEWHERE`` read a bare NPC
    opponent from ``situation_ctx`` instead, #5020). For a
    multi-target/AoE cast, only the FIRST/primary resolved target is threaded
    — per-target perk evaluation for AoE casts is a legitimate slice-2+
    refinement, not built here. Defaulted so every existing constructor stays
    valid unchanged.
    """

    sheet: CharacterSheet
    technique: Technique | None
    applicable_threads: Sequence[ApplicableThread]
    situation_ctx: object | None = None
    target_sheet: object | None = None
    #: The cast's one price decision (#4099), made by ``price_paid_for_cast`` inside
    #: ``use_technique``. ``None`` = this cast pays no price, so the price term adds
    #: nothing. Never re-derived here: the power, narration, consumption and condition
    #: must all follow the same decision.
    price_payment: PricePayment | None = None
    #: The one resonance this cast is worked in (#5231), resolved once by ``use_technique``
    #: through ``cast_resonance_for``. ``None`` = a cast with no resonance (no Gift).
    cast_resonance: Resonance | None = None
    #: What the cast resonance's affinity check made a kindled cast worth, in percent (#5308),
    #: rolled once by ``use_technique``. 100 = full strength: a preview, and every cast that
    #: neither pulls nor is kindled, never rolls.
    resonance_worth_percent: int = 100
    #: The threads this cast pulls (#5347), so every other kindled resonance on them adds its
    #: power by its share of the thread. Empty = no pull, which adds nothing beyond the cast
    #: resonance's own. ``use_technique`` passes it from the cast's pulled threads.
    pulled_threads: tuple[Thread, ...] = ()
    #: The cast's edge inputs (#5347): its power split by affinity, what it is measured against,
    #: the worth rolled for each edged affinity and the target's skill that shrinks a hostile
    #: edge. Empty = no edge. ``use_technique`` builds them; a preview rolls nothing.
    edge_parts: tuple[EdgePart, ...] = ()
    edge_target_affinity: Affinity | None = None
    edge_target_is_wound: bool = False
    edge_worth_by_affinity: Mapping[int, int] = field(default_factory=dict)
    edge_target_skill_rank: int = 0
    #: False for a preview (#5347): a vow perk that fires is then counted but not announced to
    #: the room, so a preview writes nothing and tells nobody. Every real cast announces.
    announce: bool = True


PowerTermProvider = Callable[[PowerTermContext], int]


# ---------------------------------------------------------------------------
# Singleton accessor
# ---------------------------------------------------------------------------


def get_level_power_config() -> LevelPowerConfig | None:
    """Return the LevelPowerConfig singleton, or None if no row exists yet."""
    from world.magic.models import LevelPowerConfig  # noqa: PLC0415

    return LevelPowerConfig.objects.filter(pk=1).first()


def get_aura_power_config() -> AuraPowerConfig | None:
    """Return the AuraPowerConfig singleton, or None if no row exists yet."""
    from world.magic.models import AuraPowerConfig  # noqa: PLC0415

    return AuraPowerConfig.objects.filter(pk=1).first()


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


def level_power_term(ctx: PowerTermContext) -> int:
    """Flat bonus from character level and technique level per LevelPowerConfig."""
    config = get_level_power_config()
    if config is None:
        return 0
    char_contribution = ctx.sheet.current_level * config.character_level_bonus
    tech_contribution = 0
    if ctx.technique is not None:
        tech_contribution = ctx.technique.level * config.technique_level_bonus
    return char_contribution + tech_contribution


def _apply_standing_cap(standing: int, current_level: int) -> int:
    """Apply the per-level StandingCapBand to a raw resonance-standing value (#853).

    Selects the band with the greatest ``min_level`` <= ``current_level``. No
    matching band returns ``standing`` unchanged (uncapped). HARD clamps to the
    band cap; SOFT keeps ``diminish_pct`` percent of the excess above the cap.
    """
    from world.magic.constants import StandingCapMode  # noqa: PLC0415
    from world.magic.models import StandingCapBand  # noqa: PLC0415

    band = (
        StandingCapBand.objects.filter(min_level__lte=current_level).order_by("-min_level").first()
    )
    if band is None or standing <= band.cap:
        return standing
    if band.mode == StandingCapMode.HARD:
        return band.cap
    return band.cap + (standing - band.cap) * band.diminish_pct // 100


def _payer_affinities(ctx: PowerTermContext) -> list:
    """The distinct affinities of the resonances paying this cast's pulled threads.

    A pulled thread is paid by its ``payer`` (the leading resonance when none was named).
    Empty when the cast pulls nothing.
    """
    seen: set[int] = set()
    affinities = []
    for applicable in ctx.applicable_threads:
        if applicable.pull_tier < 1:
            continue
        resonance = applicable.payer or applicable.thread.resonance
        if resonance.affinity_id not in seen:
            seen.add(resonance.affinity_id)
            affinities.append(resonance.affinity)
    return affinities


def _aura_alignment(ctx: PowerTermContext, config: AuraPowerConfig, resonances: list) -> int:
    """Affinity-alignment contribution: one bonus, the best over the cast's affinities.

    A worn alternate self keeps its acting-aura reading: the aura's percent in the
    affinity she acts in. Otherwise the cast works in the affinity of the resonance it is
    worked in and those of the resonances paying its pulled threads, so pulling never lowers
    the bonus, and a mixed character is never penalised for it (#5123, ruling 26): the bonus is the
    largest over those affinities, the full ``affinity_alignment_bonus`` for an affinity
    that is part of who she is (a settled share above zero), else her current percent of it.
    """
    from world.magic.services.acting_aura import (  # noqa: PLC0415
        acting_aura,
        working_affinities,
    )
    from world.magic.specialization.services import active_alt_self_resonance  # noqa: PLC0415

    if not config.affinity_alignment_bonus:
        return 0
    if active_alt_self_resonance(ctx.sheet) is not None:
        aura = acting_aura(ctx.sheet)
        if aura is None:
            return 0
        return sum(
            int(aura.percent_for(affinity) / 100 * config.affinity_alignment_bonus)
            for affinity in working_affinities(ctx.sheet, resonances)
        )
    true_aura = ctx.sheet.aura_or_none
    if true_aura is None:
        return 0
    # Pulling never lowers the bonus below the unpulled cast: the payers' affinities join
    # the cast's own working affinities, and the best of them counts.
    affinities = {a.pk: a for a in working_affinities(ctx.sheet, resonances)}
    affinities.update({a.pk: a for a in _payer_affinities(ctx)})
    settled = {share.affinity_id: share.settled_percent for share in true_aura.cached_shares}
    best = 0
    for affinity in affinities.values():
        if settled.get(affinity.pk, 0) > 0:
            return config.affinity_alignment_bonus
        best = max(
            best, int(true_aura.percent_for(affinity) / 100 * config.affinity_alignment_bonus)
        )
    return best


def _aura_standing(ctx: PowerTermContext, config: AuraPowerConfig, resonances: list) -> int:
    """Resonance-standing contribution: summed lifetime_earned x bonus, per-level cap-banded."""
    from world.magic.models.aura import CharacterResonance  # noqa: PLC0415

    if not config.resonance_standing_bonus:
        return 0
    resonance_ids = [r.pk for r in resonances]
    total_earned = sum(
        cr.lifetime_earned
        for cr in CharacterResonance.objects.filter(
            character_sheet=ctx.sheet, resonance_id__in=resonance_ids
        )
    )
    standing = total_earned * config.resonance_standing_bonus
    return _apply_standing_cap(standing, ctx.sheet.current_level)


def aura_power_term(ctx: PowerTermContext) -> int:
    """Aura contribution to power: affinity-alignment + resonance standing (#768).

    Affinity axis: the caster's acting aura % in each working affinity of the cast
    (the one resonance the cast is worked in, #5231, or the worn alternate self's resonance,
    #4731, with the payers of any pulled threads joining), proportional to
    ``affinity_alignment_bonus``.
    Standing axis ("aura farming"): summed CharacterResonance.lifetime_earned
    in the cast's resonance x ``resonance_standing_bonus``, then capped per character
    level by the applicable ``StandingCapBand`` (HARD clamp / SOFT diminish; #853).
    Returns 0 when unconfigured or when the cast has no technique.
    """
    config = get_aura_power_config()
    if config is None or ctx.technique is None:
        return 0

    from world.magic.specialization.services import cast_working_resonances  # noqa: PLC0415

    resonances = cast_working_resonances(ctx.sheet.character, ctx.technique, ctx.cast_resonance)
    if not resonances:
        return 0

    alignment = _aura_alignment(ctx, config, resonances)
    standing = _aura_standing(ctx, config, resonances)

    return int(alignment + standing)


def thread_power_term(ctx: PowerTermContext) -> int:
    """Out-of-combat per-thread INTENSITY_BUMP contribution (#768).

    For each applicable thread that is passive (not pulled), resolve its tier-0
    effects (the existing charge-free ``resolve_pull_effects`` scaler) and sum
    INTENSITY_BUMP scaled values. A pulled thread contributes nothing here: the pull is
    charged by ``_charge_cast_pull``, whose resolved effects (tier 0 through the pull's
    tier) the cast adds to its power and its ledger once.
    """
    from world.magic.constants import EffectKind  # noqa: PLC0415
    from world.magic.services.resonance import resolve_pull_effects  # noqa: PLC0415

    total = 0
    for applicable in ctx.applicable_threads:
        if applicable.pull_tier > 0:
            # A pulled thread's effects (tier 0 through the pull's tier, read at the payer's
            # level, with any beseech or kindled boost) are resolved once, when the pull is
            # charged, and added to the ledger there (``_prepare_technique_cast``); counting
            # them here too would count the same bump twice.
            continue
        total += sum(
            r.scaled_value
            for r in resolve_pull_effects([applicable.thread], 0, in_combat=False)
            if r.kind == EffectKind.INTENSITY_BUMP and r.scaled_value
        )
    return total


def price_power_term(ctx: PowerTermContext) -> int:
    """The caster's chosen price for this technique buys power (#4099, ruling 6).

    A PRICE ``Restriction`` adds its ``power_bonus`` to every cast that PAYS it, read
    raw (cast-power units), never through the builder's refund multiplier. Whether this
    cast pays is the context's ``price_payment`` (decided once in ``use_technique``);
    an unpaid price, e.g. a missing component, adds nothing.
    """
    if ctx.price_payment is None:
        return 0
    return ctx.price_payment.price.power_bonus


def touchstone_power_term(ctx: PowerTermContext) -> int:
    """Flat bonus from attuned touchstones matching the resonance the cast is worked in (#2023).

    Scans the character's equipped items for touchstones whose ``tied_resonance``
    matches the cast's resonance (#5231; every Gift resonance only when the cast has none).
    The bonus is modest and tier-scaled via ``TouchstoneCastConfig``.
    """
    if ctx.technique is None:
        return 0
    from world.magic.services.touchstone import touchstone_cast_bonus  # noqa: PLC0415
    from world.magic.specialization.services import cast_working_resonances  # noqa: PLC0415

    resonances = cast_working_resonances(ctx.sheet.character, ctx.technique, ctx.cast_resonance)
    if not resonances:
        return 0
    return sum(touchstone_cast_bonus(ctx.sheet, resonance) for resonance in resonances)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def enhancement_overlap_term(ctx: PowerTermContext) -> int:
    """Flat bonus when an enhancement technique overlaps the character's existing kit (#2022).

    Enhancement techniques (``Technique.enhances_effect_type`` is set) are primarily
    passive boosts to the character's existing techniques that serve the same
    function. When the character also has a technique whose ``effect_type`` matches
    this technique's ``enhances_effect_type``, the cast gains a flat intensity
    bonus — the enhancement amplifies what the character already does. Note this
    term is acquisition-agnostic: it performs no covenant-role/vow check, so it
    fires for an overlapping enhancement technique however it was learned (in
    practice most enhancement techniques arrive via role grants, #2022).

    Returns 0 when the technique has no ``enhances_effect_type`` or when the
    character has no matching technique. The bonus amount is a fixed constant
    (the enhancement is a rider, not a replacement).
    """
    from world.magic.models import CharacterTechnique  # noqa: PLC0415

    if ctx.technique is None or ctx.technique.enhances_effect_type_id is None:
        return 0
    has_overlap = CharacterTechnique.objects.filter(
        character_id=ctx.sheet.pk,
        technique__effect_type_id=ctx.technique.enhances_effect_type_id,
    ).exists()
    if not has_overlap:
        return 0
    return _ENHANCEMENT_OVERLAP_BONUS


# Flat intensity bonus when an enhancement technique overlaps existing kit.
# Tunable — a small rider that makes a well-matched vow feel rewarding without
# being a replacement for a standalone technique.
_ENHANCEMENT_OVERLAP_BONUS: int = 2


def get_covenant_role_blend_config() -> CovenantRoleBlendConfig:
    """Return the CovenantRoleBlendConfig singleton, lazy-creating pk=1."""
    from world.magic.models import CovenantRoleBlendConfig  # noqa: PLC0415

    config, _ = CovenantRoleBlendConfig.objects.get_or_create(pk=1)
    return config


def blend_power_contribution(
    level_width: int, blend_weight: Decimal, multiplier_tenths: int
) -> Decimal:
    """Per-role blend arithmetic (#2529, extracted #3279): level_width x
    blend_weight x multiplier_tenths / 10, ``level_width`` being one CHECK level's width at
    the rung of the vow thread (``vow_thread_width``, #5093).

    Pure helper shared by the live ``covenant_role_blend_power_term`` provider
    (summed over every engaged role, then int-truncated) and the technique
    combat-power evaluator (``world.magic.services.technique_power_eval``),
    which calls this with ``blend_weight=Decimal(1)`` — the "fully matched
    anchor" case — to compute the amplified-power comparison. Never
    duplicate this formula elsewhere; both callers must go through here.
    """
    return Decimal(level_width) * blend_weight * multiplier_tenths / 10


def covenant_role_blend_power_term(ctx: PowerTermContext) -> int:
    """Baseline blend boost for engaged covenant roles (#2529, Layer 1).

    Always-on floor: Σ over engaged roles of
    ``vow-thread level width × blend_weight[technique.archetype_alignment]
    × multiplier``, the width being one level's width at the rung of that role's own vow
    thread (#5093; a character's other threads add nothing). A thread below its first rung,
    or none, reads as the first: a vow counts from the day it is sworn (#5967). Situational perks
    (Layer 4, #2536) layer on top; this
    term is the floor that keeps every engaged vow relevant, not the fantasy.
    Kept as its own provider so the contribution stays attributable
    (#2536's presentation contract). PRIMARY-only (#2641): a secondary vow
    never contributes to the combat-identity blend — this is the chassis.
    """
    from world.checks.modifier_values import load_baselines  # noqa: PLC0415
    from world.magic.services.threads import (  # noqa: PLC0415
        THREAD_RUNG_SIZE,
        vow_thread_level,
        vow_thread_width,
    )

    if ctx.technique is None:
        return 0
    character = ctx.sheet.character
    if not hasattr(character, "covenant_roles"):
        return 0
    engaged_roles = character.covenant_roles.currently_engaged_primary_roles()
    if not engaged_roles:
        return 0
    config = get_covenant_role_blend_config()
    alignment = ctx.technique.archetype_alignment
    baselines = None
    total = Decimal(0)
    for role in engaged_roles:
        weight = role.blend_weight_for(alignment)
        if not weight:
            continue
        thread_level = max(vow_thread_level(ctx.sheet, role), THREAD_RUNG_SIZE)
        if baselines is None:
            baselines = load_baselines()
        width = vow_thread_width(thread_level, baselines)
        total += blend_power_contribution(width, weight, config.multiplier_tenths)
    return int(total)


def _partition_role_ids_by_secondary(
    engaged_pairs: Sequence[tuple[object, bool]],
) -> tuple[set[int], set[int]]:
    """Split ``(role, is_secondary)`` pairs into (primary_role_ids, secondary_role_ids)
    (#2641), each role's own pk + its anchor's pk going to that flag's side. Shared by
    every Layer 2/4 seam that needs to bucket engaged roles by membership standing.
    """
    primary_role_ids: set[int] = set()
    secondary_role_ids: set[int] = set()
    for role, is_secondary in engaged_pairs:
        bucket = secondary_role_ids if is_secondary else primary_role_ids
        bucket.add(role.pk)
        if role.parent_role_id is not None:
            bucket.add(role.parent_role_id)
    return primary_role_ids, secondary_role_ids


def _scale_secondary_contribution(secondary_total: Decimal) -> Decimal:
    """Scale a secondary-sourced Decimal total by ``SecondaryVowConfig
    .potency_tenths / 10`` (#2641) — a no-op (zero query) when the total is zero, so
    the common all-primary case costs nothing extra.
    """
    if not secondary_total:
        return secondary_total
    from world.covenants.services import secondary_vow_config  # noqa: PLC0415

    potency_tenths = secondary_vow_config().potency_tenths
    return secondary_total * Decimal(potency_tenths) / 10


def specialty_power_contribution(level_width: int, multiplier_tenths: int) -> Decimal:
    """Per-row specialty arithmetic (#2443, extracted #3279): level_width x
    multiplier_tenths / 10, ``level_width`` being one CHECK level's width at the rung of
    the vow thread (``vow_thread_width``, #5093).

    Pure helper shared by the live ``covenant_role_specialty_power_term``
    provider (summed over every matching specialty row, secondary-scaled,
    then int-truncated) and the technique combat-power evaluator
    (``world.magic.services.technique_power_eval``), which calls this with
    ``multiplier_tenths=10`` (x1.0, primary side only) for the amplified-power
    comparison. Never duplicate this formula elsewhere; both callers must go
    through here.
    """
    return Decimal(level_width) * multiplier_tenths / 10


def covenant_role_specialty_power_term(ctx: PowerTermContext) -> int:
    """Per-vow technique-specialty boost (#2443, Layer 2).

    Always-on flat bonus when the cast technique carries a TechniqueFunction
    the engaged vow specializes in: Σ over engaged roles, over matching
    specialty rows, of one level's width at the rung of the row's own vow thread ×
    row.multiplier_tenths / 10 (#5093; a character's other threads add nothing). A thread
    below its first rung, or none, reads as the first (#5967).

    Row collection per engaged (resolved) role: the ANCHOR role's rows PLUS
    the resolved sub-role's own rows when it differs — sub-roles build upward
    (add), never replace (#2443 spec §3; ``vow_stat_scaling_bonus`` follows the same
    rule).

    **Secondary-vow potency scaling (#2641):** role ids are partitioned by
    their membership's ``is_secondary`` flag (``_partition_role_ids_by_secondary``
    — a secondary role never contributes a resolved-sub-role id, since
    ``currently_engaged_roles_with_flags`` resolves secondaries at the anchor
    only). The secondary-side specialty sum is scaled by
    ``SecondaryVowConfig.potency_tenths / 10`` (``_scale_secondary_contribution``)
    BEFORE being added to the primary-side sum and int-truncated — a secondary
    vow's specialty reward is real but always situational, never raw.
    """
    from world.checks.modifier_values import load_baselines  # noqa: PLC0415
    from world.covenants.models import CovenantRoleTechniqueSpecialty  # noqa: PLC0415
    from world.magic.services.threads import (  # noqa: PLC0415
        THREAD_RUNG_SIZE,
        vow_thread_level,
        vow_thread_width,
    )

    if ctx.technique is None:
        return 0
    character = ctx.sheet.character
    if not hasattr(character, "covenant_roles"):
        return 0
    engaged_pairs = character.covenant_roles.currently_engaged_roles_with_flags()
    if not engaged_pairs:
        return 0
    functions = functions_of(ctx.technique)
    if not functions:
        return 0

    primary_role_ids, secondary_role_ids = _partition_role_ids_by_secondary(engaged_pairs)
    rows = CovenantRoleTechniqueSpecialty.objects.filter(
        covenant_role_id__in=(primary_role_ids | secondary_role_ids),
        function__in=functions,
    ).select_related("covenant_role")
    baselines = None
    primary_total = Decimal(0)
    secondary_total = Decimal(0)
    for row in rows:
        thread_level = max(vow_thread_level(ctx.sheet, row.covenant_role), THREAD_RUNG_SIZE)
        if baselines is None:
            baselines = load_baselines()
        width = vow_thread_width(thread_level, baselines)
        contribution = specialty_power_contribution(width, row.multiplier_tenths)
        if row.covenant_role_id in secondary_role_ids:
            secondary_total += contribution
        else:
            primary_total += contribution

    return int(primary_total + _scale_secondary_contribution(secondary_total))


def vow_situational_power_term(ctx: PowerTermContext) -> int:
    """Per-vow situational-perk power boost (#2536 slice 1, Layer 4).

    Σ over every fired ``POWER_BONUS`` perk (self + co-present covenant-mate
    beneficiaries — see ``perks.services.applicable_perks``) of
    ``magnitude_tenths / 10 × one level's width`` at the rung of the perk HOLDER's vow
    thread (#5093; ``sum_potency_scaled_magnitudes``), int-truncated — mirrors
    ``covenant_role_specialty_power_term``'s arithmetic (same vow-thread sizing, same
    integer truncation after summing in ``Decimal``).

    Guards: no technique → 0 (perks are cast-scoped); no engaged role on the
    subject → 0 (cheap exit before the resolution query —
    ``applicable_perks``'s own ``_ally_candidates`` also requires the subject
    to hold at least one engaged role before an ally's ``WHOLE_GROUP``/
    ``COVENANT_ALLIES`` perk can reach them, so this guard never skips a case
    ``applicable_perks`` would otherwise have fired).

    ``resolution=ctx.situation_ctx`` — the live ``CombatRoundContext`` in
    combat (threaded by ``resolve_combat_technique``,
    ``world/combat/services.py``, and by ``commit_to_clash``,
    ``world/combat/clash.py``), or ``None`` outside combat; DB-state
    situations still evaluate correctly with ``None`` (see
    ``SituationContext``'s docstring).

    ``target=ctx.target_sheet`` (#2536 Task 4 review fix): the cast's primary
    target's ``CharacterSheet``, threaded from the combat round path
    (``resolve_combat_technique`` resolves it from ``action
    .focused_ally_target``/``.focused_opponent_target.persona`` — see
    ``world/combat/services.py``'s ``_resolve_primary_target_sheet``) or
    ``None`` outside combat / for a SELF cast / for an NPC-only opponent with
    no linked ``CharacterSheet``. This is what lets the four target-keyed
    situations (``TARGET_DISTRACTED``, ``TARGET_SWAYED_BY_ALLY``,
    ``TARGET_FOCUSED_ELSEWHERE``, ``TARGET_FAVORABLY_DISPOSED``) fire for
    ``POWER_BONUS`` — previously hard-inert with ``target=None`` always
    passed, now live whenever the resolver can name a PC/sheet-backed
    primary target. With ``target=None`` against a bare NPC opponent, the
    first three still read that NPC through ``situation_ctx`` (#5020). For a
    multi-target/AoE cast only the FIRST/primary
    resolved target is threaded (see ``PowerTermContext.target_sheet``'s
    docstring) — per-target perk evaluation for AoE is deferred to a future
    slice. Non-target situations (``AT_RANGE``/``IN_MELEE``/``SURROUNDED``/
    ``ALLY_LOW_HEALTH``/``DURING_NEGOTIATION``) are unaffected either way.

    **Clash contributions (#2536 Task 4 review fix):** ``commit_to_clash``
    threads ``situation_ctx`` (a real ``CombatRoundContext`` built from the
    clash's resolved ``CombatParticipant``) but NOT ``target_sheet`` — a
    clash contribution's production caller (``run_clash_round``) never
    supplies an explicit target (a clash is a PC-vs-clash-meter contribution
    against an NPC threat, not a cast at a specific character), so
    target-keyed situations correctly read ``False`` there via
    ``target=None``, exactly as they do for any other targetless cast.
    ``commit_to_clash``'s pre-existing ``targets:`` parameter is forwarded to
    ``use_technique`` unchanged (reactive-event purposes only) but does not
    feed ``target_sheet`` — no production caller populates it, so wiring it
    up now would be speculative; a future clash target concept can extend
    this the same way the round path was extended here.

    ATTRIBUTABILITY (ruling 1): this provider's ledger TERM-stage label is its
    ``VOW_TERM_NAMES`` entry, which names the engaged vow and not the perk,
    the SAME limitation every other multi-source provider in this file has
    (the TERM loop in ``_derive_power`` calls ``power_term_name``
    once per provider function, not per return value — there is no channel
    for a provider to report which of its several internal contributions
    produced the total). The per-perk NAME the player sees comes from the
    announce path (#2536 Task 6: ``perks.services.announce_fired_perks``,
    called below right after ``fired`` is known — not the power ledger).
    See ADR-0151 (the slice-1 machinery ADR) for the precise slice-2
    refactor this implies if the ledger ever needs dynamic per-source TERM
    labels.

    **Dormant pass (#2536 slice 3, Task 7 — ruling 2's "loud OFF state"):**
    right after resolving ``battle_action_kind``, makes ONE
    ``dormant_perk_firings`` call and announces the result via
    ``announce_dormant_perks`` — BEFORE the "subject has an engaged role"
    early-exit below, since a subject whose entire vow is disengaged has no
    engaged role at all and is exactly the case this pass exists to catch.

    **Secondary-vow potency scaling (#2641):** each ``FiredPerk.is_secondary``
    firing's contribution (after the usual vow-thread sizing) is further
    multiplied by ``SecondaryVowConfig.potency_tenths / 10`` before summing —
    a secondary vow's situational perks are real but always weaker than a
    primary's. See ``sum_potency_scaled_magnitudes``
    (``world.covenants.perks.services``) for the exact scaling arithmetic — the
    config is fetched lazily there (only when a secondary firing is actually
    present) so the common all-primary case costs no extra query.
    """
    from world.covenants.perks.constants import PerkEffectKind  # noqa: PLC0415
    from world.covenants.perks.context import SituationContext  # noqa: PLC0415
    from world.covenants.perks.services import (  # noqa: PLC0415
        announce_dormant_perks,
        announce_fired_perks,
        applicable_perks,
        dormant_perk_firings,
        mission_category_ids_for,
        perk_scope_matches,
    )

    if ctx.technique is None:
        return 0
    character = ctx.sheet.character
    if not hasattr(character, "covenant_roles"):
        return 0

    # #2536 slice 3: battle_action_kind is the only scope column clean()
    # permits on a POWER_BONUS row (mission scopes are CHECK_BONUS-only),
    # but this runs through the SAME shared perk_scope_matches helper the
    # CHECK_BONUS seam uses — one rule, one place. ``ctx.situation_ctx``
    # carries ``battle_action_kind`` when a caller threads a real
    # ``SituationContext`` through as the resolution (Battle warfare
    # casts, slice 3 Task 3, via typed attribute access — not a duck
    # read); an ordinary combat ``CombatRoundContext`` or ``None`` is
    # not a ``SituationContext``, so the isinstance guard leaves
    # ``battle_action_kind`` at ``None`` and every battle_action_kind
    # scope column simply no-ops there.
    battle_action_kind = None
    if isinstance(ctx.situation_ctx, SituationContext):
        battle_action_kind = ctx.situation_ctx.battle_action_kind

    # #2536 slice 3, Task 7 (ruling 2's "loud OFF state"): the dormant pass
    # runs BEFORE the "subject has an engaged role" guard below — a subject
    # whose ENTIRE vow is disengaged has no engaged role at all, which is
    # exactly the case this pass must still catch. ``dormant_perk_firings``
    # reads the same cached ``covenant_roles`` handler list this guard does,
    # so running it first costs no extra query either way.
    dormant = dormant_perk_firings(
        ctx.sheet,
        effect_kind=PerkEffectKind.POWER_BONUS,
        resolution=ctx.situation_ctx,
        target=ctx.target_sheet,
        battle_action_kind=battle_action_kind,
    )
    if dormant and ctx.announce:
        announce_dormant_perks(dormant, subject=ctx.sheet)

    if not character.covenant_roles.currently_engaged_roles():
        return 0

    fired = applicable_perks(
        ctx.sheet,
        effect_kind=PerkEffectKind.POWER_BONUS,
        resolution=ctx.situation_ctx,
        target=ctx.target_sheet,
    )
    if fired:
        scope_ctx = SituationContext(
            holder=ctx.sheet,
            subject=ctx.sheet,
            target=ctx.target_sheet,
            resolution=ctx.situation_ctx,
            battle_action_kind=battle_action_kind,
        )
        # #2536 slice 3 review fix: hoist the mission-category set ONCE for
        # this resolution (mirrors ``_situational_perk_check_bonus`` in
        # ``checks.services``) rather than re-querying it per scoped perk
        # below. ``scope_ctx.mission`` is always ``None`` here today (POWER_BONUS
        # rows can only author ``battle_action_kind`` scope — see the comment
        # above), so this call issues no query; hoisting anyway keeps both
        # seams sharing the identical contract if that ever changes. Folded
        # into the SAME truthiness check as the fetch above (rather than a
        # second early return) to keep this provider's return count within
        # the lint budget — see the empty-``fired`` guard below.
        mission_category_ids = mission_category_ids_for(scope_ctx)
        fired = [
            firing
            for firing in fired
            if perk_scope_matches(firing.perk, scope_ctx, mission_category_ids=mission_category_ids)
        ]
    if not fired:
        return 0

    # #2536 Task 6: announce here, not inside applicable_perks — this
    # provider is the single production entry point for a cast's power
    # derivation (use_technique calls _derive_power exactly once), so this
    # is the ONE place a POWER_BONUS firing can be announced without risking
    # a double-announce. See announce_fired_perks's docstring.
    if ctx.announce:
        announce_fired_perks(fired, subject=ctx.sheet, location=character.location)

    from world.covenants.perks.services import sum_potency_scaled_magnitudes  # noqa: PLC0415

    return sum_potency_scaled_magnitudes(fired)


def kindled_cast_strength(resonance: Resonance, tier: KindledStrengthTier | None) -> int:
    """Cast power a kindled ``resonance`` at ``tier`` adds to a cast worked in it (#5231).

    The strength row's ``cast_power`` scaled by the resonance's own affinity's staff-set
    ``kindled_boost_percent`` (rounded down), so an Abyssal resonance can pay more than a
    Primal one at the same strength. 0 when it is not kindled, or when the row has a ``size``:
    that strength is a share of a level (#5424), not flat power. The cast options show this
    number as it stands.
    """
    from world.mechanics.level_terms import size_is_readable  # noqa: PLC0415

    if tier is None:
        return 0
    if tier.size is not None and size_is_readable(tier.size):
        # A sized tier is a share of a level (``kindled_level_strength``), never flat power.
        return 0
    return scale_by_kindled_boost(resonance, tier.cast_power)


def kindled_cast_strength_here(sheet: CharacterSheet, answer: KindledResonance) -> int:
    """``kindled_cast_strength`` of one kindling answer, where the character stands (#3771).

    The part a charged place adds (``tier`` over ``unplaced_tier``) counts at her share of the
    resonance's affinity there (``place_share_percent``). The rest counts in full, and so
    does the whole strength where the place adds no share.
    """
    from world.magic.services.resonance_charge import (  # noqa: PLC0415
        place_share_percent,
        scale_place_part,
    )

    resonance = answer.resonance
    strength = kindled_cast_strength(resonance, answer.tier)
    if answer.tier == answer.unplaced_tier:
        return strength
    share = place_share_percent(sheet, resonance.affinity)
    if share is None:
        return strength
    unplaced = kindled_cast_strength(resonance, answer.unplaced_tier)
    return scale_place_part(unplaced, strength, share)


@dataclass(frozen=True)
class KindledPart:
    """One kindled resonance's share of a cast's free kindled power (#5347).

    ``share_percent`` is None for the cast's own resonance, which adds its strength whole, and
    otherwise the percent of the pulled threads' imbued points that the resonance holds.
    """

    resonance: Resonance
    power: int
    share_percent: int | None = None


def _kindled_cast_resonance_power(
    ctx: PowerTermContext, resolution: object | None, mission: MissionInstance | None
) -> int:
    """The cast resonance's own kindled power, where she stands and at its worth (#3771, #5308).

    0 for a resonance she does not hold or one that is not kindled.
    """
    from world.magic.services.kindling import holds_resonance, kindled_for  # noqa: PLC0415

    resonance = ctx.cast_resonance
    if resonance is None or not holds_resonance(ctx.sheet, resonance):
        return 0
    answer = kindled_for(ctx.sheet, resonance, resolution=resolution, mission=mission)
    strength = kindled_cast_strength_here(ctx.sheet, answer)
    return strength * ctx.resonance_worth_percent // FULL_WORTH_PERCENT


def kindled_place_power(ctx: PowerTermContext) -> int:
    """The part of the cast resonance's own kindled power a charged place adds (#3771, #5347).

    ``kindled_cast_strength_here`` less the strength without the place's part, both at the
    worth the cast's affinity check gave the resonance. 0 when the place adds nothing, she
    does not hold the resonance, or the cast has none. A cast result shows it as its own row
    ("{Resonance} here"), apart from the rest of the kindled power.
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.magic.services.kindling import (  # noqa: PLC0415
        active_mission_for,
        holds_resonance,
        kindled_for,
        kindling_context_for,
    )

    resonance = ctx.cast_resonance
    if resonance is None or not holds_resonance(ctx.sheet, resonance):
        return 0
    if isinstance(ctx.situation_ctx, CombatRoundContext):
        resolution, mission = ctx.situation_ctx, active_mission_for(ctx.sheet)
    else:
        context = kindling_context_for(ctx.sheet)
        resolution, mission = context.resolution, context.mission
    answer = kindled_for(ctx.sheet, resonance, resolution=resolution, mission=mission)
    if answer.tier == answer.unplaced_tier:
        return 0
    worth = ctx.resonance_worth_percent
    here = kindled_cast_strength_here(ctx.sheet, answer) * worth // FULL_WORTH_PERCENT
    unplaced = kindled_cast_strength(resonance, answer.unplaced_tier) * worth // FULL_WORTH_PERCENT
    return max(here - unplaced, 0)


def kindled_cast_parts(ctx: PowerTermContext) -> tuple[KindledPart, ...]:
    """Each kindled resonance's free power on a cast, the cast's own resonance first (#5347).

    The cast's resonance adds ``kindled_cast_strength`` whole, scaled by the worth its check
    gave it (#5308); in a charged place the part the place adds counts at her share there
    (``kindled_cast_strength_here``, #3771), and a resonance she does not hold adds nothing.
    Every other kindled resonance on a pulled thread adds its own strength by its share of that
    thread (floored per thread, then summed). A resonance that adds nothing is left out.
    Empty for a cast with no resonance or one that is not kindled.
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.magic.services.kindling import (  # noqa: PLC0415
        active_mission_for,
        kindled_tiers,
        kindling_context_for,
    )

    if ctx.cast_resonance is None:
        return ()
    # In a fight the cast's own round context is the resolution: no second lookup of it.
    if isinstance(ctx.situation_ctx, CombatRoundContext):
        resolution, mission = ctx.situation_ctx, active_mission_for(ctx.sheet)
    else:
        context = kindling_context_for(ctx.sheet)
        resolution, mission = context.resolution, context.mission
    parts: list[KindledPart] = []
    cast_power = _kindled_cast_resonance_power(ctx, resolution, mission)
    if cast_power > 0:
        parts.append(KindledPart(resonance=ctx.cast_resonance, power=cast_power))
    if not ctx.pulled_threads:
        return tuple(parts)
    tiers = kindled_tiers(ctx.sheet, resolution=resolution, mission=mission)
    if not tiers:
        return tuple(parts)
    threads = ctx.sheet.character.threads
    power_by_resonance: dict[int, int] = {}
    amount_by_resonance: dict[int, int] = {}
    resonances: dict[int, Resonance] = {}
    total_in_threads = 0
    for thread in ctx.pulled_threads:
        rows = threads.rows_of(thread)
        total = sum(amount for _resonance, amount in rows)
        if total == 0:
            continue
        total_in_threads += total
        for resonance, amount in rows:
            if resonance.pk == ctx.cast_resonance.pk:
                continue
            power = kindled_cast_strength(resonance, tiers.get(resonance.pk)) * amount // total
            resonances[resonance.pk] = resonance
            amount_by_resonance[resonance.pk] = amount_by_resonance.get(resonance.pk, 0) + amount
            power_by_resonance[resonance.pk] = power_by_resonance.get(resonance.pk, 0) + power
    parts.extend(
        KindledPart(
            resonance=resonances[pk],
            power=power,
            share_percent=amount_by_resonance[pk] * FULL_WORTH_PERCENT // total_in_threads,
        )
        for pk, power in power_by_resonance.items()
        if power > 0
    )
    return tuple(parts)


@dataclass(frozen=True)
class KindledLevelPart:
    """One kindled resonance's levels on a cast: its strength tier's size, as a share of a level."""

    resonance: Resonance
    levels: Decimal


def kindled_level_strength(
    resonance: Resonance, tier: KindledStrengthTier | None, *, holder_level: int
) -> Decimal:
    """Levels a kindled ``resonance`` at ``tier`` adds to a cast worked in it (#5424).

    The strength row's ``size`` as a share of a level at the holder's own level, scaled by the
    resonance's own affinity's staff-set ``kindled_boost_percent``, so an Abyssal resonance can
    give more than a Primal one at the same size. 0 when it is not kindled, the row has no size
    or the check lane is not seeded.
    """
    from world.mechanics.level_terms import try_level_share  # noqa: PLC0415

    if tier is None:
        return Decimal(0)
    share = try_level_share(tier.size, modifier_level=holder_level, holder_level=holder_level)
    if share is None:
        return Decimal(0)
    return share * Decimal(resonance.affinity.kindled_boost_percent) / FULL_WORTH_PERCENT


def kindled_cast_level_parts(ctx: PowerTermContext) -> tuple[KindledLevelPart, ...]:
    """Each kindled resonance's levels on a cast, the cast's own resonance first (#5424).

    The levels counterpart of ``kindled_cast_parts``, by the same rules: the cast's resonance
    adds its tier whole at the worth its affinity check gave it, with a charged place's part at
    her share there; every other kindled resonance on a pulled thread adds its tier by its
    share of that thread. A resonance that adds nothing is left out. Nothing for a tier with no
    size: it keeps its flat ``cast_power`` until that column goes.
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.magic.services.kindling import (  # noqa: PLC0415
        active_mission_for,
        holds_resonance,
        kindled_for,
        kindled_tiers,
        kindling_context_for,
    )
    from world.mechanics.level_terms import holder_level_of  # noqa: PLC0415

    resonance = ctx.cast_resonance
    if resonance is None:
        return ()
    holder_level = holder_level_of(ctx.sheet)
    if isinstance(ctx.situation_ctx, CombatRoundContext):
        resolution, mission = ctx.situation_ctx, active_mission_for(ctx.sheet)
    else:
        context = kindling_context_for(ctx.sheet)
        resolution, mission = context.resolution, context.mission
    parts: list[KindledLevelPart] = []
    if holds_resonance(ctx.sheet, resonance):
        answer = kindled_for(ctx.sheet, resonance, resolution=resolution, mission=mission)
        levels = kindled_level_strength_here(ctx.sheet, answer, holder_level=holder_level)
        levels = levels * ctx.resonance_worth_percent / FULL_WORTH_PERCENT
        if levels > 0:
            parts.append(KindledLevelPart(resonance=resonance, levels=levels))
    if not ctx.pulled_threads:
        return tuple(parts)
    tiers = kindled_tiers(ctx.sheet, resolution=resolution, mission=mission)
    if not tiers:
        return tuple(parts)
    parts.extend(_kindled_thread_level_parts(ctx, resonance, tiers, holder_level))
    return tuple(parts)


def _kindled_thread_level_parts(
    ctx: PowerTermContext,
    cast_resonance: Resonance,
    tiers: Mapping[int, KindledStrengthTier],
    holder_level: int,
) -> list[KindledLevelPart]:
    """Every other kindled resonance on the pulled threads, each at its share of a thread."""
    threads = ctx.sheet.character.threads
    levels_by_resonance: dict[int, Decimal] = {}
    resonances: dict[int, Resonance] = {}
    for thread in ctx.pulled_threads:
        rows = threads.rows_of(thread)
        total = sum(amount for _resonance, amount in rows)
        if total == 0:
            continue
        for other, amount in rows:
            if other.pk == cast_resonance.pk:
                continue
            share = (
                kindled_level_strength(other, tiers.get(other.pk), holder_level=holder_level)
                * amount
                / total
            )
            resonances[other.pk] = other
            levels_by_resonance[other.pk] = levels_by_resonance.get(other.pk, Decimal(0)) + share
    return [
        KindledLevelPart(resonance=resonances[pk], levels=levels)
        for pk, levels in levels_by_resonance.items()
        if levels > 0
    ]


def kindled_level_strength_here(
    sheet: CharacterSheet, answer: KindledResonance, *, holder_level: int
) -> Decimal:
    """``kindled_level_strength`` of one kindling answer, where the character stands (#5424).

    The part a charged place adds counts at her share of the resonance's affinity there, as
    ``kindled_cast_strength_here`` counts it for power.
    """
    from world.magic.services.resonance_charge import place_share_percent  # noqa: PLC0415

    resonance = answer.resonance
    strength = kindled_level_strength(resonance, answer.tier, holder_level=holder_level)
    if answer.tier == answer.unplaced_tier:
        return strength
    share = place_share_percent(sheet, resonance.affinity)
    if share is None:
        return strength
    unplaced = kindled_level_strength(resonance, answer.unplaced_tier, holder_level=holder_level)
    return unplaced + (strength - unplaced) * share / FULL_WORTH_PERCENT


def kindled_cast_power_term(ctx: PowerTermContext) -> int:
    """A kindled cast is stronger, more for an Abyssal one, and a pulled thread adds more (#5231).

    The cast's resonance adds ``kindled_cast_strength`` whole, whether or not the cast pulls a
    thread, so a default cast is never weaker than it was. On top of that, every other kindled
    resonance on a thread the cast pulls adds its own ``kindled_cast_strength`` in proportion to
    its share of that thread (#5347), at no cost in resonance and with no corruption: burning
    is a bonus beside it. 0 for a cast with no resonance or one that is not kindled. The cast
    resonance's strength is scaled by the worth the cast's affinity check gave it (#5308). The
    parts are ``kindled_cast_parts``; this is their sum.
    """
    return sum(part.power for part in kindled_cast_parts(ctx))


def affinity_edge_lines(ctx: PowerTermContext) -> tuple[EdgeLine, ...]:
    """One line per part of the cast whose affinity beats the cast's target affinity (#5347).

    "Each affinity gets an edge over the one it beats." Each part of the power takes its own
    affinity's edge: its power times the staff-set edge percent times that affinity's worth roll.
    A target the affinity does not beat gives nothing, a beneficial cast never takes a penalty,
    and a heal reads the wound's affinity (``edge_target_affinity``), not the patient's. Empty
    when the cast has no edge inputs or staff set no ``AuraPowerConfig`` row.
    """
    from world.magic.services.edges import CastEdge, edge_lines  # noqa: PLC0415

    if not ctx.edge_parts or ctx.edge_target_affinity is None:
        return ()
    config = get_aura_power_config()
    if config is None:
        return ()
    return edge_lines(
        edge=CastEdge(
            parts=ctx.edge_parts,
            target_affinity=ctx.edge_target_affinity,
            target_is_wound=ctx.edge_target_is_wound,
            worth_by_affinity=ctx.edge_worth_by_affinity,
            target_skill_rank=ctx.edge_target_skill_rank,
        ),
        config=config,
    )


def affinity_edge_term(ctx: PowerTermContext) -> int:
    """The cast's whole affinity edge: the sum of its lines, never negative (#5347).

    An additive power term (ADR-0158), never a multiplier. ``_derive_power`` adds the lines
    one by one so each part's edge is named in the ledger; this is the same total.
    """
    return sum(line.amount for line in affinity_edge_lines(ctx))


_PROVIDERS: list[PowerTermProvider] = [
    level_power_term,
    aura_power_term,
    thread_power_term,
    touchstone_power_term,
    enhancement_overlap_term,
    covenant_role_blend_power_term,
    covenant_role_specialty_power_term,
    vow_situational_power_term,
    price_power_term,
    kindled_cast_power_term,
]


#: The terms a hit's damage level and a heal's level already count by themselves: the
#: caster's and the technique's levels, and kindling (``kindled_level_terms``). Their ledger
#: lines raise no level, so neither counts twice (#5671). Every other term raises both.
PROVIDERS_COUNTED_IN_LEVELS: frozenset[PowerTermProvider] = frozenset(
    {level_power_term, kindled_cast_power_term}
)


def get_power_term_providers() -> list[PowerTermProvider]:
    return list(_PROVIDERS)


#: The name a player reads for each term.
POWER_TERM_NAMES: dict[PowerTermProvider, str] = {
    level_power_term: "level power",
    aura_power_term: "aura power",
    thread_power_term: "thread power",
    touchstone_power_term: "touchstone power",
    enhancement_overlap_term: "matching technique",
    covenant_role_blend_power_term: "vow power",
    covenant_role_specialty_power_term: "vow specialty",
    vow_situational_power_term: "vow perks",
    price_power_term: "price power",
    kindled_cast_power_term: "kindled cast power",
}

#: The vow terms' names once a vow is engaged. A perk may come from a covenant mate, so the
#: perk line says which vow is engaged and not whose perk it is.
VOW_TERM_NAMES: dict[PowerTermProvider, str] = {
    covenant_role_blend_power_term: "{vow} vow power",
    covenant_role_specialty_power_term: "{vow} vow specialty",
    vow_situational_power_term: "vow perks with {vow} engaged",
}


def power_term_name(provider: PowerTermProvider, sheet: CharacterSheet | None = None) -> str:
    """The written name of ``provider``'s line on a cast's power, cut to what the row holds."""
    from world.scenes.models import InteractionPowerLedgerEntry  # noqa: PLC0415

    if provider not in VOW_TERM_NAMES or sheet is None:
        return POWER_TERM_NAMES[provider]
    if not hasattr(sheet.character, "covenant_roles"):
        return POWER_TERM_NAMES[provider]
    vows = sheet.character.covenant_roles
    roles = (
        vows.currently_engaged_primary_roles()
        if provider is covenant_role_blend_power_term
        else vows.currently_engaged_roles()
    )
    if not roles:
        return POWER_TERM_NAMES[provider]
    name = VOW_TERM_NAMES[provider].format(vow=" and ".join(role.name for role in roles))
    return name[: InteractionPowerLedgerEntry._meta.get_field("source_label").max_length]  # noqa: SLF001
