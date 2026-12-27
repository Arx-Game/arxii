"""
Mechanics Service Functions

Service layer for modifier aggregation, calculation, and management.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from contextlib import contextmanager
import contextvars
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Prefetch, Q, Sum

from typeclasses.characters import Character
from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.display import (
    CheckCard,
    describe_check,
    hidden_consequence_ids,
    killing_consequence_ids,
    pool_rows,
)
from world.checks.levels import LevelTerm, levels_to_points
from world.checks.modifier_values import ValueTable, load_baselines, load_value_table
from world.checks.services import difficulty_points, load_difficulty_tables
from world.conditions.services import (
    capability_points_for_tenths,
    condition_capability_contributions,
    thread_passive_capability_grants,
)
from world.distinctions.models import CharacterDistinction, DistinctionEffect
from world.magic.constants import EffectKind, TargetKind
from world.magic.models import (
    FacetEffectBonus,
    Motif,
    MotifResonance,
    StylePresentationEndorsement,
    TechniqueCapabilityGrant,
    ThreadPullEffect,
)
from world.mechanics.constants import (
    ASPECT_CATEGORY_NAME,
    EQUIPMENT_RELEVANT_CATEGORIES,
    FAVOR_CATEGORY_NAMES,
    FEATURE_SOURCE_LABEL,
    GEAR_PERCENT_CATEGORY_NAME,
    GEAR_PERCENT_TARGET_NAMES,
    MANEUVER_EFFECT_CATEGORY_NAME,
    POWER_CATEGORY_NAME,
    POWER_MULTIPLIER_TARGET_NAME,
    RESONANCE_CATEGORY_NAME,
    SOURCE_TYPE_DISTINCTION,
    SOURCE_TYPE_FEATURE,
    SOURCE_TYPE_UNKNOWN,
    STAT_CATEGORY_NAME,
    CapabilitySourceType,
)
from world.mechanics.derived_amounts import DerivedInputs, derived_amount
from world.mechanics.level_terms import (
    COVENANT_LEVEL_TARGETS,
    VOW_DEFENSE_TARGETS,
    holder_level_of,
    size_is_readable,
    try_level_share,
)
from world.mechanics.models import (
    AestheticAxisConfig,
    Application,
    ChallengeApproach,
    ChallengeInstance,
    ChallengeTemplate,
    ChallengeTemplateProperty,
    CharacterModifier,
    ModifierCategory,
    ModifierSource,
    ModifierTarget,
    ObjectProperty,
    Prerequisite,
    Property,
    PropertyDamageModifier,
    TraitCapabilityDerivation,
)
from world.mechanics.property_reader import read_properties
from world.mechanics.types import (
    AvailableAction,
    CapabilitySource,
    EquipmentWalkParts,
    HeldEffect,
    HeldEffectsValuation,
    ModifierBreakdown,
    ModifierSourceDetail,
    PrerequisiteEvaluation,
)
from world.traits.models import CharacterTraitValue, Trait

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import WeightedConsequence
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import (
        ExtraTraitTerm,
        ModifierBreakdown as CheckModifierBreakdown,
    )
    from world.classes.models import Aspect
    from world.conditions.models import DamageType
    from world.covenants.models import CovenantRole, CovenantRoleBonus
    from world.covenants.style_fit import StyleGearReach
    from world.items.models import EquippedItem, ItemCapabilityGrant, ItemInstance
    from world.mechanics.challenge_resolution import BreakdownKey
    from world.mechanics.engagement import CharacterEngagement


# ---------------------------------------------------------------------------
# Coherence memoization (#1267)
# ---------------------------------------------------------------------------

_coherence_cache: contextvars.ContextVar[dict[tuple[int, int], int] | None] = (
    contextvars.ContextVar("motif_coherence_cache", default=None)
)


@contextmanager
def coherence_cache_scope():
    """Context manager that memoizes ``motif_coherence_bonus`` per (sheet, resonance).

    Within this scope, ``motif_coherence_bonus`` results are cached by
    ``(sheet.pk, resonance_id)`` so that repeated calls for the same
    character+resonance — e.g. across ``survivability_baseline`` calls for DR +
    wound/death/knockout saves in one damage event — pay the wardrobe walk
    exactly once. The cache dies with the context manager: no invalidation
    needed, no stale-read risk across events.
    """
    token = _coherence_cache.set({})
    try:
        yield
    finally:
        _coherence_cache.reset(token)


def get_aesthetic_config() -> AestheticAxisConfig:
    """Lazy-create and return the singleton aesthetic-axis config (pk=1)."""
    config = AestheticAxisConfig.objects.cached_singleton()
    if config is None:
        config, _ = AestheticAxisConfig.objects.get_or_create(pk=1)
    return config


def _flat_source_contributions(
    other_mods: list, has_immunity: bool
) -> tuple[list[ModifierSourceDetail], int, int]:
    """Non-distinction modifiers as flat addends; immunity still blocks their negatives.

    Returns ``(source_details, total_delta, blocked_count)``. These sources are outside the
    distinction amplification graph — they neither amplify nor get amplified.
    """
    sources: list[ModifierSourceDetail] = []
    total = 0
    blocked_count = 0
    for mod in other_mods:
        base_value = mod.value
        blocked = has_immunity and base_value < 0
        if blocked:
            blocked_count += 1
        else:
            total += base_value
        # A roll's modifier lines are shown to everyone who sees the roll, so a striking
        # feature is named by its kind there, never by the feature (#5283).
        is_feature = mod.source.source_type == SOURCE_TYPE_FEATURE
        sources.append(
            ModifierSourceDetail(
                source_name=FEATURE_SOURCE_LABEL if is_feature else mod.source.source_display,
                base_value=base_value,
                amplification=0,
                final_value=0 if blocked else base_value,
                is_amplifier=False,
                blocked_by_immunity=blocked,
            )
        )
    return sources, total, blocked_count


DerivedAmountReader = Callable[[DistinctionEffect, int], int]
"""Gives a derived-amount effect's amount from its stored per-step value (#5206).

A character's reader is ``derived_amount`` on its sheet; a caller with no sheet (a
character-creation draft) passes one that reads the numbers it has.
"""


def distinction_effect_value(  # noqa: PLR0913 - the valuation's whole input, keyword-only
    effect: DistinctionEffect,
    *,
    rank: int,
    value: int,
    level: int | None,
    value_table: ValueTable | None,
    derived_reader: DerivedAmountReader,
) -> tuple[int, tuple[int, int] | None]:
    """One held effect's base value, and its table (value, size) when it was sized (#5206).

    A derived amount (#4878) is ``derived_reader(effect, value)``, the stored per-step value
    times its input, and is never sized. A sized effect (#4638) reads ``value_table`` at
    ``level`` and the size the held ``rank`` names (#4660: ``size_at_rank``; rank steps the
    size and never multiplies the table's number, ADR-4660-A), signed like the effect's
    rank-1 value. Anything else, or a sized effect with no table, no level or no table row,
    keeps the stored ``value``.
    """
    if effect.has_amount_input:
        return derived_reader(effect, value), None
    if value_table is None or effect.modifier_size is None:
        return value, None
    size = effect.size_at_rank(rank)
    magnitude = value_table.signed_value(effect.get_value_at_rank(1), level, size)
    if magnitude is None:
        return value, None
    return magnitude, (magnitude, size)


def value_held_effects(
    held: Sequence[HeldEffect],
    *,
    level: int | None,
    value_table: ValueTable | None,
    derived_reader: DerivedAmountReader,
) -> HeldEffectsValuation:
    """Value one target's held distinction effects as a roll does (#5206).

    Each effect's base value is ``distinction_effect_value``. A source is amplified by
    every OTHER amplifying effect (``amplifies_sources_by``), never by itself. Any effect
    granting immunity to negatives blocks every source whose amplified value ends up
    negative; a blocked source is still reported, with ``blocked_by_immunity`` set, but adds
    nothing to the total. ``get_modifier_breakdown`` calls this with a character's rows; a
    caller without rows (a character-creation draft) calls it with the cards it holds.
    """
    amplifiers = [
        (index, item.effect.amplifies_sources_by)
        for index, item in enumerate(held)
        if item.effect.amplifies_sources_by
    ]
    has_immunity = any(item.effect.grants_immunity_to_negative for item in held)
    sources: list[ModifierSourceDetail] = []
    total = 0
    negatives_blocked = 0
    for index, item in enumerate(held):
        effect = item.effect
        base_value, sized = distinction_effect_value(
            effect,
            rank=item.rank,
            value=item.value,
            level=level,
            value_table=value_table,
            derived_reader=derived_reader,
        )
        amplification = sum(bonus for amp_index, bonus in amplifiers if amp_index != index)
        final_value = base_value + amplification
        blocked = has_immunity and final_value < 0
        if blocked:
            negatives_blocked += 1
        else:
            total += final_value
        sources.append(
            ModifierSourceDetail(
                source_name=effect.distinction.name,
                base_value=base_value,
                amplification=amplification,
                final_value=final_value,
                is_amplifier=bool(effect.amplifies_sources_by),
                blocked_by_immunity=blocked,
                # Level and size travel only with a table value, so provenance never
                # claims the table priced a row it had no cell for.
                level=level if sized is not None else None,
                size=sized[1] if sized is not None else None,
            )
        )
    return HeldEffectsValuation(
        sources=sources,
        total=total,
        has_immunity=has_immunity,
        negatives_blocked=negatives_blocked,
    )


def held_effect_for(mod: CharacterModifier) -> HeldEffect:
    """A distinction-sourced modifier row as the effect, held rank and stored value."""
    held = mod.source.character_distinction
    return HeldEffect(
        effect=mod.source.distinction_effect,
        rank=held.rank if held is not None else 1,
        value=mod.value,
    )


def sheet_derived_reader(sheet, inputs: DerivedInputs | None = None) -> DerivedAmountReader:
    """The derived-amount reader for a character's sheet: ``derived_amount`` on it."""
    shared = inputs if inputs is not None else DerivedInputs()
    return lambda effect, per_step: derived_amount(sheet, effect, per_step, shared)


def sheet_valuation_level(sheet, value_table: ValueTable | None) -> int | None:
    """The level a sheet's sized effects read the table at; None without a table."""
    return (sheet.current_level or None) if value_table is not None else None


def modifier_rank_sizes_prefetch() -> Prefetch:
    """The prefetch a read of ``CharacterModifier`` rows uses for their effects' rank sizes.

    #4660: a sized effect reads its rank sizes (``size_at_rank``); one query for every row,
    not one each. ``cached_rank_sizes`` is the effect's ``PrunedCachedProperty``, so a warm
    (identity-mapped) effect already holding the list is skipped. Shared by
    ``get_modifier_breakdown`` and the Bonuses band (#5206).
    """
    return Prefetch("source__distinction_effect__rank_sizes", to_attr="cached_rank_sizes")


def get_modifier_breakdown(
    character,
    modifier_target: ModifierTarget,
    *,
    value_lane: str | None = None,
    inputs: DerivedInputs | None = None,
) -> ModifierBreakdown:
    """
    Get detailed breakdown of all modifiers for a target.

    Applies amplification and immunity rules:
    - Amplifying sources add their bonus to all OTHER sources
    - Immunity blocks all negative modifiers

    Args:
        character: CharacterSheet instance
        modifier_target: The ModifierTarget to aggregate
        value_lane: (#4638) a ``ModifierLane`` whose value table prices sized
            distinction effects at the holder's ``current_level``. The check seam
            passes the check lane; every other caller passes nothing and reads the
            flat authored values, as before. The table loads only when a row is sized.
        inputs: (#4892) derived-amount inputs only the caller knows, the soak of the
            opponent a technique damage hit lands on. Omitted, a soak row reads 0.

    Returns:
        ModifierBreakdown with sources, calculations, and total
    """
    # Get all modifiers for this character and target. Materialize once: the rows are
    # iterated twice below, so a bare ``.exists()`` pre-check would add a needless query.
    modifiers = list(
        CharacterModifier.objects.filter(
            character=character,
            target=modifier_target,
        )
        .select_related(
            "source__distinction_effect__distinction",
            "source__character_distinction__distinction__path_aspect_grant",
            "source__feature_marking",
            "source__feature_trait",
        )
        # #4660: a sized effect reads its rank sizes; one query for every row, not one each.
        # A warm (identity-mapped) effect already holds the list and is skipped.
        .prefetch_related(modifier_rank_sizes_prefetch())
    )
    modifiers = visible_feature_modifiers(character, modifiers)

    # Distinction-sourced rows carry the amplify/immunity semantics (they dereference
    # ``distinction_effect``); *recognized* non-distinction sources — residence comfort,
    # achievement rewards, future equipment — contribute a flat value. Rows that are neither
    # (an UNKNOWN source: an orphaned distinction whose effect was SET_NULL, or a bare marker-less
    # source) still contribute nothing, preserving #909 — they're in neither list. A path
    # aspect grant's row (Capable Mentor, #5316) names its pick and no effect, like an
    # orphan, and is a flat addend because its card carries the grant.
    distinction_mods = [mod for mod in modifiers if mod.source.distinction_effect is not None]
    other_mods = [
        mod
        for mod in modifiers
        if mod.source.source_type not in (SOURCE_TYPE_DISTINCTION, SOURCE_TYPE_UNKNOWN)
        or mod.source.is_path_aspect_grant
    ]

    if not distinction_mods and not other_mods:
        return ModifierBreakdown(
            modifier_target_name=modifier_target.name,
            sources=[],
            total=0,
            has_immunity=False,
            negatives_blocked=0,
        )

    value_table = None
    if value_lane is not None and any(
        mod.source.distinction_effect.modifier_size is not None for mod in distinction_mods
    ):
        value_table = load_value_table(value_lane)
    valuation = value_held_effects(
        [held_effect_for(mod) for mod in distinction_mods],
        level=sheet_valuation_level(character, value_table),
        value_table=value_table,
        derived_reader=sheet_derived_reader(character, inputs),
    )
    sources = valuation.sources
    total = valuation.total
    has_immunity = valuation.has_immunity
    negatives_blocked = valuation.negatives_blocked

    # Non-distinction sources are flat addends (outside the amplification graph).
    flat_sources, flat_total, flat_blocked = _flat_source_contributions(other_mods, has_immunity)
    sources.extend(flat_sources)
    total += flat_total
    negatives_blocked += flat_blocked

    return ModifierBreakdown(
        modifier_target_name=modifier_target.name,
        sources=sources,
        total=total,
        has_immunity=has_immunity,
        negatives_blocked=negatives_blocked,
    )


def visible_feature_modifiers(character, modifiers: list) -> list:
    """Drop the rows a covered feature grants (#3739, #5283): a hidden feature gives no bonus.

    Called by ``get_modifier_breakdown`` on every read. A striking feature is paid for
    by that feature being *seen* (the scar that makes you menacing does nothing under a
    sleeve), so a modifier whose source names a ``FormMarking`` drops out while the worn
    layers cover that marking's region. ``covered_regions`` reads the cached equipment
    handler and runs no query, and the whole check is skipped unless some row actually
    names a marking, so the ordinary modifier read is unchanged.

    Trait features (hair, eyes, horns) have no covering rule today: nothing in the
    form layer conceals a trait row the way clothing conceals a region, and the
    descriptor-concealment path (``get_presented_appearance``) hides the player's
    *words* about a trait, never the trait. When a covering rule for those lands,
    this is the seam it extends.
    """
    marking_rows = [m for m in modifiers if m.source.feature_marking_id]
    if not marking_rows:
        return modifiers

    from world.items.services.appearance import covered_regions  # noqa: PLC0415

    try:
        char = character.character
        covered = covered_regions(char) if char is not None else set()
    except AttributeError:
        # A raw ObjectDB fixture carries no equipment handler; nothing is worn, so
        # nothing is covered (same fallback as ``_crafted_modifier_total``).
        return modifiers
    if not covered:
        return modifiers
    hidden = {m.pk for m in marking_rows if m.source.feature_marking.body_region in covered}
    return [m for m in modifiers if m.pk not in hidden]


def _crafted_modifier_total(character: object, modifier_target: ModifierTarget) -> int:
    """Sum per-instance crafted item modifiers for equipped items (#1567).

    ``character`` is a CharacterSheet; ``character.character`` is the ObjectDB
    Character whose ``equipped_items`` handler caches the crafted recipe rows.
    Returns 0 when the character has no typeclass handler (raw ObjectDB fixtures).
    """
    char = character.character
    if char is None:
        return 0
    try:
        return char.equipped_items.crafted_modifier_total(modifier_target)
    except AttributeError:
        return 0


def gear_percent_bonus(
    character: CharacterSheet, modifier_target: ModifierTarget, gear_total: int
) -> int:
    """What a card's gear percent adds to ``gear_total`` on allure or majesty (#5381).

    ``gear_total`` is what the character's worn crafted pieces give ``modifier_target``
    together. A target named for one of ``GEAR_PERCENT_TARGET_NAMES`` (without regard to
    case: staff capitalise authored names) grows by the character's ``gear_percent`` lever
    for that quality, on the summed total and rounded down: 5 from gear at +50 is 7, so
    this returns 2. Cleans Up Well is +50. Returns 0, with no query, for any other target,
    for a total of 0 or less (a card makes gear give more; it never deepens a penalty) and
    for the lever targets themselves. With no lever authored it returns 0 too.

    Every reader of the crafted term adds this once: ``get_modifier_total``, the sheet's
    Bonuses band (``world.mechanics.bonuses``) and a roll's contributions
    (``world.checks.services.modifier_target_contributions``).
    """
    if gear_total <= 0:
        return 0
    quality = modifier_target.name.lower()
    if (
        quality not in GEAR_PERCENT_TARGET_NAMES
        or modifier_target.category.name == GEAR_PERCENT_CATEGORY_NAME
    ):
        return 0
    from world.mechanics.levers import lever_total, scale_by_percent  # noqa: PLC0415

    percent = lever_total(character, GEAR_PERCENT_CATEGORY_NAME, quality)
    return scale_by_percent(gear_total, percent, floor=0) - gear_total


def get_modifier_total(
    character,
    modifier_target: ModifierTarget,
    *,
    perceiving_society: object | None = None,
    level_override: int | None = None,
) -> int:
    """Get total modifier value for a target.

    Combines the eager modifier total (CharacterModifier rows, distinctions, etc.) with the
    equipment walk (Spec D §5.5) for equipment-relevant categories. The equipment walk adds
    passive_facet_bonuses and covenant_role_bonus when the target's category is in
    EQUIPMENT_RELEVANT_CATEGORIES.

    When ``perceiving_society`` is provided, the perception-relative fashion outfit bonus
    (#513) for that society is also added. The fashion bonus reflects how well the
    character's worn items align with the society's current FashionStyle. When omitted
    (the default), fashion contributes nothing and behavior is identical to before —
    all existing society-blind callers are 100% unaffected.

    When ``level_override`` is provided, the covenant-role bonus uses that level instead
    of ``character.current_level``. Only the combat path supplies this (bond-adjusted
    level for mentor/sidekick pairs, #1165). All non-combat callers omit it → unchanged.

    Args:
        character: CharacterSheet instance
        modifier_target: The ModifierTarget to aggregate
        perceiving_society: Optional Society instance. When supplied, the outfit-vs-fashion
            bonus for that society is included in the total. Defaults to None (no fashion
            contribution).
        level_override: Optional integer. When supplied, overrides sheet.current_level for
            the covenant-role bonus calculation. Defaults to None (use current_level).

    Returns:
        Total modifier value (eager + equipment + optional fashion contributions,
        amplification/immunity applied to the eager portion)
    """
    eager_total = get_modifier_breakdown(character, modifier_target).total
    equipment_total = equipment_walk_total(
        character, modifier_target, level_override=level_override
    )
    crafted_total = _crafted_modifier_total(character, modifier_target)
    # #5381: a card's percent on what gear gives allure or majesty; this term only.
    crafted_total += gear_percent_bonus(character, modifier_target, crafted_total)
    fashion_total = 0
    if perceiving_society is not None:
        fashion_total = fashion_outfit_bonus(character, modifier_target, perceiving_society)
    return eager_total + equipment_total + crafted_total + fashion_total


def power_flat_bonus_for_resonance(
    sheet: object, resonance_id: int | None, *, scoped_only: bool = False
) -> int:
    """Sum POWER-category flat modifiers (distinctions) applicable to ``resonance_id``.

    A distinction expresses "potency" for a resonance by authoring a ``DistinctionEffect`` on
    a POWER-category ``ModifierTarget`` gated by ``target_resonance`` — the same seam a
    technique cast reads via ``_partition_power_targets``/``_derive_power``'s FLAT stage
    (``magic/services/techniques.py``). This helper lets a standalone thread-pull fold those
    modifiers into its own magnitude (#1834 Task 7). Mirrors cast semantics exactly: a target
    matches when ``target_resonance_id`` is null (unscoped — applies to every resonance) OR
    equals ``resonance_id`` (scoped to this resonance specifically); a target scoped to a
    *different* resonance never matches. The unscoped ``power_multiplier`` target is excluded —
    its percent-delta semantics don't apply to a flat pull bonus. "power" is not an
    equipment-relevant category, so ``get_modifier_total`` here is always just the eager
    CharacterModifier total.

    Not full parity with a cast: this only sums the distinction-authored ``CharacterModifier``
    side. ``_derive_power``'s FLAT stage also sums condition-sourced POWER contributions
    (``get_condition_modifier_breakdown``), which a standalone pull never sees.

    A pull may mix resonances (#5066): its caller sums the unscoped targets once
    (``resonance_id=None``) and each pulled resonance's scoped targets
    (``scoped_only=True``), so an unscoped bonus never counts once per resonance.

    Args:
        sheet: CharacterSheet instance.
        resonance_id: PK of the Resonance the pull is keyed to; None for the unscoped
            targets alone.
        scoped_only: Sum only the targets scoped to ``resonance_id``.

    Returns:
        Integer total (0 if no matching POWER-category target or no modifier).
    """
    if resonance_id is None:
        scope = Q(target_resonance_id__isnull=True)
    elif scoped_only:
        scope = Q(target_resonance_id=resonance_id)
    else:
        scope = Q(target_resonance_id=resonance_id) | Q(target_resonance_id__isnull=True)
    targets = (
        ModifierTarget.objects.filter(category__name=POWER_CATEGORY_NAME)
        .filter(scope)
        .exclude(name=POWER_MULTIPLIER_TARGET_NAME)
    )
    return sum(get_modifier_total(sheet, target) for target in targets)


def equipment_walk_total(
    character: object, target: ModifierTarget, level_override: int | None = None
) -> int:
    """Sum facet + covenant-role + covenant-level + mantle passive bonuses (Spec D §5.5).

    Returns 0 unless target.category is equipment-relevant. The eager CharacterModifier
    total is NOT included here — callers add that separately (avoids double counting).

    When ``level_override`` is provided, the covenant-role bonus uses that level instead
    of ``character.current_level``. Only the combat path supplies this (bond-adjusted
    level for mentor/sidekick pairs, #1165). All other components are unaffected.
    """
    return equipment_walk_parts(character, target, level_override=level_override).total


def equipment_walk_parts(
    character: object, target: ModifierTarget, level_override: int | None = None
) -> EquipmentWalkParts:
    """``equipment_walk_total``'s terms, split into the worn-item part and the vow part.

    The check seam (#4628) tapers the item part with the EQUIPMENT pile and counts the
    vow part (covenant role, covenant level, vow stat scaling) whole. Same terms, same
    gates and the same ``level_override`` as ``equipment_walk_total``, which sums this.
    """
    if target.category.name not in EQUIPMENT_RELEVANT_CATEGORIES:
        return EquipmentWalkParts()
    # #4333: a favor target has no gear stat to blend against, so the per-item
    # covenant_role_bonus would count the role once per equipped item. Count the
    # role's bonus once instead.
    if target.category.name in FAVOR_CATEGORY_NAMES:
        role_total = covenant_role_base_total(character, target)
    else:
        role_total = covenant_role_bonus(character, target, level_override=level_override)
    return EquipmentWalkParts(
        item_part=(
            passive_facet_bonuses(character, target)
            + passive_mantle_bonuses(character, target)
            + passive_motif_style_bonuses(character, target)
        ),
        vow_part=(
            role_total
            + covenant_level_bonus(character, target)
            + vow_stat_scaling_bonus(character, target)
        ),
    )


def equipment_walk_target_ids(sheet: CharacterSheet) -> set[int]:
    """The targets ``equipment_walk_parts`` can give ``sheet`` a non-zero amount on (#5206).

    A superset, read in a bounded number of queries however many targets the game has, so
    a caller listing every bonus (the sheet's Bonuses band) walks only these targets instead
    of every one. Keep it in step with ``equipment_walk_parts``'s terms:

    * worn facets' and mantles' tier-0 pulls, and the motif's style coherence, reach only a
      target whose ``target_resonance`` is one of those threads' or the motif's resonances;
    * a worn facet's ``FacetEffectBonus`` rows name their own targets;
    * engaged primary covenant roles reach the targets of their ``CovenantRoleBonus`` and
      ``VowStatScaling`` rows (the anchor role's too) and of any ``CovenantLevelBonus`` row.

    The cached thread, equipment and covenant handlers decide which of these reads run, so a
    character with no thread, worn style or engaged role runs none.
    """
    from world.covenants.models import (  # noqa: PLC0415
        CovenantLevelBonus,
        CovenantRoleBonus,
        VowStatScaling,
    )

    char = sheet.character
    if not isinstance(char, Character):  # threads/equipped_items are Character-only
        return set()
    facet_threads = [
        thread
        for thread in char.threads.threads_of_kind(TargetKind.FACET)
        if char.equipped_items.item_facets_for(thread.target_facet)
    ]
    threads = facet_threads + char.threads.threads_of_kind(TargetKind.MANTLE)
    resonance_ids = {thread.resonance_id for thread in threads}
    target_ids: set[int] = set()
    if any(item.item_instance.cached_item_styles for item in char.equipped_items):
        resonance_ids.update(
            MotifResonance.objects.filter(motif__character=sheet).values_list(
                "resonance_id", flat=True
            )
        )
    if facet_threads:
        target_ids.update(
            FacetEffectBonus.objects.filter(
                facet_id__in={thread.target_facet_id for thread in facet_threads}
            ).values_list("target_id", flat=True)
        )
    roles = char.covenant_roles.currently_engaged_primary_roles()
    if roles:
        role_ids = {role.pk for role in roles} | {
            role.parent_role_id for role in roles if role.parent_role_id is not None
        }
        target_ids.update(
            CovenantRoleBonus.objects.filter(covenant_role__in=roles).values_list(
                "modifier_target_id", flat=True
            )
        )
        target_ids.update(
            VowStatScaling.objects.filter(covenant_role_id__in=role_ids).values_list(
                "modifier_target_id", flat=True
            )
        )
        target_ids.update(CovenantLevelBonus.objects.values_list("modifier_target_id", flat=True))
    if resonance_ids:
        target_ids.update(
            ModifierTarget.objects.filter(target_resonance_id__in=resonance_ids).values_list(
                "pk", flat=True
            )
        )
    return target_ids


# =============================================================================
# Passive Facet Bonuses (Spec D §5.2)
# =============================================================================


def passive_facet_bonuses(sheet: object, target: ModifierTarget) -> int:
    """Sum tier-0 FLAT_BONUS contributions from equipped item facets (Spec D §5.2).

    For each FACET-kind thread the character owns, look up equipped items that
    carry the thread's anchor facet. For each matching (item, item_facet) pair,
    compute the contribution from every tier-0 FLAT_BONUS ThreadPullEffect that
    maps this thread's resonance to ``target`` via the ModifierTarget.target_resonance
    OneToOne. Sum all contributions and return the integer total. A maneuver-effect
    target has no resonance; it is reached by the facet's own ``FacetEffectBonus`` rows
    instead, which scale the same way (#4815).

    This composes with the existing ``passive_vital_bonuses`` pattern — same shape,
    keyed by ModifierTarget instead of vital_target. See CharacterThreadHandler in
    world/magic/handlers.py for the parallel.

    Args:
        sheet: CharacterSheet instance (the character whose threads and items are used).
        target: The ModifierTarget to aggregate bonuses for.

    Returns:
        Integer total of all passive facet contributions for ``target``.
    """
    char = sheet.character
    # Defensive: raw ObjectDB fixtures (without _typeclass_path) don't have
    # Character typeclass handlers. Skip the walk gracefully.
    if not isinstance(char, Character):  # threads/equipped_items are Character-only
        return 0
    total = 0
    worn: list[tuple[object, list[object]]] = []
    for thread in char.threads.threads_of_kind(TargetKind.FACET):
        matching = char.equipped_items.item_facets_for(thread.target_facet)
        if not matching:
            continue
        worn.append((thread, matching))
        effects = _thread_pull_effects_for(
            thread.resonance, target, target_kind=TargetKind.FACET, tier=0
        )
        for effect in effects:
            for item_facet in matching:
                total += _facet_effect_contribution(
                    base=effect.flat_bonus_amount or 0,
                    level=thread.level,
                    item=item_facet.item_instance,
                    item_facet=item_facet,
                )
    return total + _facet_effect_bonus_total(worn, target)


def _facet_effect_bonus_total(
    worn: list[tuple[object, list[object]]], target: ModifierTarget
) -> int:
    """The ``FacetEffectBonus`` rows of worn, threaded facets naming ``target`` (#4815).

    The facet names the maneuver effect, whatever its thread's resonance. Each (worn item
    facet, row) pair scales by the item's and the attachment's quality, and by the
    ``FACET_EFFECT_BONUS`` lane's baseline at the facet thread's rung (``thread_rung``, steps
    of 10 thread levels; rung 0 reads as rung 1, the floor a resonance passive has):
    ``amount_tenths`` is a share of that baseline in tenths, so the seeded 10 a rung reads
    "+1 per 10 levels" as +1 at rung 1 and +3 at thread level 30 (#5093), as a vow's stat
    scaling on a maneuver effect reads it. One query for every thread's facet, one for the
    lane's rows, and none for a target outside the maneuver-effect category, which no row can
    name.
    """
    from world.magic.services.threads import thread_rung  # noqa: PLC0415

    if not worn or target.category.name != MANEUVER_EFFECT_CATEGORY_NAME:
        return 0
    amounts = dict(
        FacetEffectBonus.objects.filter(
            facet_id__in={thread.target_facet_id for thread, _ in worn}, target=target
        ).values_list("facet_id", "amount_tenths")
    )
    if not amounts:
        return 0
    rung_values = load_baselines(ModifierLane.FACET_EFFECT_BONUS)
    total = 0
    for thread, matching in worn:
        amount_tenths = amounts.get(thread.target_facet_id)
        if amount_tenths is None:
            continue
        rung_value = rung_values.baseline(max(1, thread_rung(thread.level)))
        for item_facet in matching:
            total += _facet_effect_contribution(
                base=Decimal(amount_tenths) * rung_value / 10,
                level=1,
                item=item_facet.item_instance,
                item_facet=item_facet,
            )
    return total


def passive_mantle_bonuses(sheet: object, target: ModifierTarget) -> int:
    """Sum tier-0 FLAT_BONUS contributions from attuned mantle threads (Spec D §5.2).

    The MANTLE analogue of ``passive_facet_bonuses``. For each MANTLE-kind thread
    the character owns, look up every tier-0 FLAT_BONUS ThreadPullEffect that maps
    the thread's resonance to ``target`` via the ModifierTarget.target_resonance
    OneToOne, then sum the contributions.

    Unlike facets, a mantle thread has no ItemFacet / equipped item to join — the
    bonus comes from the thread itself. The contribution is therefore
    ``flat_bonus_amount × max(1, thread.level)`` with NO item-quality or
    attachment-quality multipliers.

    Args:
        sheet: CharacterSheet instance (the character whose threads are walked).
        target: The ModifierTarget to aggregate bonuses for.

    Returns:
        Integer total of all passive mantle contributions for ``target``.
    """
    char = sheet.character
    # Defensive: raw ObjectDB fixtures (without _typeclass_path) don't have
    # Character typeclass handlers. Skip the walk gracefully.
    if not isinstance(char, Character):  # threads/equipped_items are Character-only
        return 0
    total = 0
    for thread in char.threads.threads_of_kind(TargetKind.MANTLE):
        effects = _thread_pull_effects_for(
            thread.resonance, target, target_kind=TargetKind.MANTLE, tier=0
        )
        for effect in effects:
            base = effect.flat_bonus_amount or 0
            total += base * max(1, thread.level)
    return total


def motif_coherence_bonus(sheet: object, resonance_id: int) -> int:
    """Per-resonance fashion-coherence bonus from worn styles bound to the character's Motif.

    Computes coverage × quality × full-combo × perception-breadth for ``resonance_id``.
    Decoupled from ``ModifierTarget`` so it can be called by the survivability amplifier
    (and any other caller) with a bare resonance pk.

    **Composition rule — style × facet coexistence:** An item that carries both an
    ``ItemStyle`` and an ``ItemFacet`` contributes to this walker (style coherence)
    AND to ``passive_facet_bonuses`` (facet resonance) simultaneously. The two walkers
    are independent; their results are summed by ``equipment_walk_total``.

    **Dilution-only rule — unbound styles are inert:** The walker iterates only the
    character's ``MotifResonanceStyle`` bindings for ``resonance_id``. A worn
    ``ItemStyle`` that does not appear in those bindings is completely invisible to this
    walker — it neither increases coverage nor applies any penalty. Characters may freely
    wear items tagged with unrelated styles without degrading their coherence bonus.

    Args:
        sheet: CharacterSheet instance.
        resonance_id: PK of the Resonance to compute coherence for.

    Returns:
        Integer bonus (truncated), or 0 if no binding or no matching worn styles.
    """
    cache = _coherence_cache.get()
    if cache is not None:
        key = (sheet.pk, resonance_id)
        if key in cache:
            return cache[key]
    result = _compute_motif_coherence_bonus(sheet, resonance_id)
    if cache is not None:
        cache[(sheet.pk, resonance_id)] = result
    return result


def _compute_motif_coherence_bonus(sheet: object, resonance_id: int) -> int:
    """Compute the per-resonance coherence bonus without caching (see ``motif_coherence_bonus``).

    Computes coverage × quality × full-combo × perception-breadth for ``resonance_id``.
    Returns 0 if no binding or no matching worn styles.
    """
    from world.items.services.styles import audacity_multiplier_for  # noqa: PLC0415

    char = sheet.character
    # Defensive: raw ObjectDB fixtures (without _typeclass_path) don't have
    # Character typeclass handlers. Skip the walk gracefully.
    if not hasattr(char, "equipped_items"):
        return 0
    try:
        motif = sheet.motif  # CharacterSheet OneToOne, related_name "motif"
    except Motif.DoesNotExist:
        # Reverse OneToOne raises DoesNotExist, NOT AttributeError — getattr default won't catch it.
        return 0
    try:
        mr = motif.resonances.get(resonance_id=resonance_id)
    except MotifResonance.DoesNotExist:
        return 0
    bound = list(mr.style_assignments.all())
    config = get_aesthetic_config()
    covered = 0
    quality_aggregate = Decimal(0)
    for binding in bound:
        worn = char.equipped_items.item_styles_for(binding.style)
        if worn:
            covered += 1
            # Daring styles are mechanically, not just narratively, rewarded (#2029):
            # each matched binding's quality contribution is scaled by its style's
            # audacity multiplier before being aggregated.
            quality_aggregate += worn_quality_aggregate(worn) * audacity_multiplier_for(
                binding.style
            )
    if not bound or covered == 0:
        return 0
    coverage = Decimal(covered) / Decimal(len(bound))
    bonus = Decimal(config.base_magnitude) * coverage * quality_aggregate
    if covered == len(bound):
        bonus *= Decimal(str(config.full_combination_bonus))
    # Perception-breadth amplification: distinct STYLE_PRESENTATION endorsers for this
    # resonance scale the bonus from factor=1 (0 endorsers) to factor=perception_multiplier
    # (n >= perception_breadth_cap). Computed in a single aggregate query — no N+1.
    cap = config.perception_breadth_cap
    if cap > 0:
        n = (
            StylePresentationEndorsement.objects.filter(
                endorsee_sheet=sheet,
                resonance_id=resonance_id,
            )
            .values("endorser_sheet")
            .distinct()
            .count()
        )
        factor = Decimal(1) + (Decimal(str(config.perception_multiplier)) - Decimal(1)) * (
            Decimal(min(n, cap)) / Decimal(cap)
        )
        bonus *= factor
    return int(bonus)


def passive_motif_style_bonuses(sheet: object, target: ModifierTarget) -> int:
    """Coherence bonus for ``target``'s resonance (Spec D §5.3). Thin wrapper over
    ``motif_coherence_bonus`` — see it for the dilution-only and style×facet rules.

    Args:
        sheet: CharacterSheet instance.
        target: The ModifierTarget to aggregate the style coherence bonus for.

    Returns:
        Integer bonus (truncated), or 0 if no binding or no matching worn styles.
    """
    if target.target_resonance_id is None:
        return 0
    return motif_coherence_bonus(sheet, target.target_resonance_id)


def _thread_pull_effects_for(
    resonance: object,
    target: ModifierTarget,
    *,
    target_kind: str,
    tier: int,
) -> list[ThreadPullEffect]:
    """Return tier FLAT_BONUS pull effects for an anchor kind, gated by resonance→target link.

    Gate: a ModifierTarget contributes only when its ``target_resonance`` OneToOne
    points to ``resonance``. Targets in the stat/magic/affinity categories lack this
    link and return [] — other linking mechanisms may be added later. Shared by the
    FACET and MANTLE passive walks (``target_kind`` selects which).

    Args:
        resonance: The Resonance instance from the thread.
        target: The ModifierTarget being aggregated.
        target_kind: The TargetKind to filter on (FACET or MANTLE).
        tier: Effect tier to filter on (0 = passive always-on).

    Returns:
        List of ThreadPullEffect rows (may be empty).
    """
    # ModifierTarget owns the FK; .target_resonance_id is the FK column, so
    # this is a direct PK compare with no extra query.
    if target.target_resonance_id is None or target.target_resonance_id != resonance.pk:
        return []
    return list(
        ThreadPullEffect.objects.filter(
            target_kind=target_kind,
            resonance=resonance,
            tier=tier,
            effect_kind=EffectKind.FLAT_BONUS,
            target_gift__isnull=True,  # FACET/MANTLE kinds only; exclude gift-specific rows
        ).exclude(flat_bonus_amount__isnull=True)
    )


def worn_quality_aggregate(rows: Iterable[object]) -> Decimal:
    """Sum (item_quality_multiplier × attachment_quality_multiplier) over worn rows.

    Works for any row type that exposes ``item_instance`` (with an optional
    ``quality_tier.stat_multiplier``) and ``attachment_quality_tier.stat_multiplier``
    — including ``ItemFacet`` and ``ItemStyle`` rows. Returns Decimal(0) for an
    empty iterable.

    Decimal(str(...)) coercion guards against float stat_multiplier values from
    factories or .values() queries; DecimalField normally returns Decimal, but
    this is belt-and-suspenders consistent with the surrounding arithmetic.
    """
    total = Decimal(0)
    for row in rows:
        item = row.item_instance
        item_mult = (
            Decimal(str(item.quality_tier.stat_multiplier))
            if item.quality_tier is not None
            else Decimal(1)
        )
        attach_mult = Decimal(str(row.attachment_quality_tier.stat_multiplier))
        total += item_mult * attach_mult
    return total


def fashion_outfit_bonus(sheet: object, target: ModifierTarget, society: object) -> int:
    """Perception-relative outfit bonus vs. a society's current fashion (#513).

    Worn items carrying facets that are in vogue for ``society.current_fashion_style``
    contribute, scaled by item + attachment quality and the authored
    FashionStyleBonus.weight for ``target``. Society-parameterized; consumers
    (events #514, combat #512) supply the perceiving society. Returns 0 when no
    current style, no FashionStyleBonus row for ``target``, or no worn matches.
    """
    from world.items.constants import FASHION_MATCH_BASE  # noqa: PLC0415
    from world.items.models import FashionStyleBonus  # noqa: PLC0415

    style = society.current_fashion_style
    if style is None:
        return 0
    try:
        bonus = style.bonuses.get(target=target)
    except FashionStyleBonus.DoesNotExist:
        return 0
    char = sheet.character
    if not hasattr(char, "equipped_items"):
        return 0
    match_value = Decimal(0)
    for facet in style.in_vogue_facets.all():
        match_value += Decimal(FASHION_MATCH_BASE) * worn_quality_aggregate(
            char.equipped_items.item_facets_for(facet)
        )
    for s in style.in_vogue_styles.all():
        match_value += Decimal(FASHION_MATCH_BASE) * worn_quality_aggregate(
            char.equipped_items.item_styles_for(s)
        )
    return int(match_value * Decimal(str(bonus.weight)))


def _facet_effect_contribution(
    *,
    base: int | Decimal,
    level: int,
    item: object,
    item_facet: object,
) -> int:
    """Compute one (item, facet) contribution of a facet bonus worth ``base``.

    ``base`` is a tier-0 FLAT_BONUS pull effect's amount, or a ``FacetEffectBonus``'s amount
    already sized at the facet thread's rung (#4815, #5093, the caller passes level 1).

    Formula: base × item_quality_multiplier × attachment_quality_multiplier × max(1, level).

    Decimal(str(...)) coercion guards against float stat_multiplier values from
    factories or .values() queries; DecimalField normally returns Decimal, but
    this is belt-and-suspenders consistent with the resonance.py FACET branch.

    Args:
        base: The authored amount before scaling.
        level: The thread level the bonus scales by (the level for a pull effect; 1 for a
            ``FacetEffectBonus``, whose rung is already in ``base``).
        item: The ItemInstance (supplies ``quality_tier.stat_multiplier``).
        item_facet: The ItemFacet (supplies ``attachment_quality_tier.stat_multiplier``).

    Returns:
        Integer contribution (truncated via int()).
    """
    item_mult = (
        Decimal(str(item.quality_tier.stat_multiplier))
        if item.quality_tier is not None
        else Decimal(1)
    )
    # Non-nullable FK — always present
    attach_mult = Decimal(str(item_facet.attachment_quality_tier.stat_multiplier))
    level_mult = max(1, level)
    return int(base * item_mult * attach_mult * level_mult)


# =============================================================================
# Covenant Role Bonus (Spec D §5.6)
# =============================================================================


def _carries_gear_stat(item: ItemInstance, target: ModifierTarget) -> bool:
    """Whether a worn item is gear that carries ``target``'s mundane stat (#4757).

    weapon_damage and armor_soak blend the role bonus per carrying item: a weapon for
    weapon damage, armor for soak. A ring or cloak carries neither, so it adds no role
    bonus; counting it repeated the bonus once per worn item. Other targets have no gear
    stat and keep the per-item walk unchanged.
    """
    from world.items.constants import (  # noqa: PLC0415
        ARMOR_ARCHETYPES,
        ARMOR_SOAK_TARGET_NAME,
        WEAPON_ARCHETYPES,
        WEAPON_DAMAGE_TARGET_NAME,
    )

    template = item.template
    # The damage and toughness a piece gives are read from its item level (#5424), so a piece
    # with a level and no flat stat still carries the stat.
    if target.name == WEAPON_DAMAGE_TARGET_NAME:
        leveled = template.item_level is not None and template.gear_archetype in WEAPON_ARCHETYPES
        return template.base_weapon_damage > 0 or leveled
    if target.name == ARMOR_SOAK_TARGET_NAME:
        leveled = template.item_level is not None and template.gear_archetype in ARMOR_ARCHETYPES
        return template.base_armor_soak > 0 or leveled
    return True


def _vows_reaching(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the typeclass whose handlers are read
    roles: Sequence[CovenantRole],
    target_name: str,
) -> Sequence[CovenantRole]:
    """The engaged ``roles`` whose bonuses on ``target_name`` count now.

    All of them, except on a target that is a vow's defense while she wears armor her style
    does not list: there none do (``armor_fits_style``, #5967).
    """
    if COVENANT_LEVEL_TARGETS.get(target_name) not in VOW_DEFENSE_TARGETS or not roles:
        return roles
    from world.covenants.style_fit import armor_fits_style  # noqa: PLC0415

    return roles if armor_fits_style(character) else []


def covenant_role_bonus(
    sheet: object, target: ModifierTarget, level_override: int | None = None
) -> int:
    """Sum covenant-role contributions across equipped items, gated on engagement.

    Per spec 2026-05-09 §3.6: role bonuses apply only when the character is
    "engaged" with the covenant where they hold the role. Multiple engaged
    roles (e.g., one Durance + one Battle) stack additively.

    Per slot for armor, per piece for a weapon (#4898), as a marginal blend (combat already
    counts the gear's base stat directly):
    - Compatible gear (clothing, jewelry and other kinds always; a weapon or armor kind when
      the character's combat style fights with it and lists the vow, #4975): role_bonus
      stacks on top.
    - Incompatible gear (a weapon or armor kind the style or vow does not cover, or no
      style): max(0, role_bonus - gear_stat) — only the role's
      surplus beyond what the gear already provides; never negative.
    - A target that is the vow's defense, such as armor soak, counts nothing at all while she
      wears armor the style does not list (``_vows_reaching``, #5967).
    A vow the style does not list is not among the engaged roles at all.

    At low character levels an incompatible item may fully suppress the role bonus;
    at high levels role_bonus dominates and the incompatibility cost shrinks.

    When ``level_override`` is provided, it replaces ``sheet.current_level`` for the
    role bonus calculation. Only the combat path supplies this (bond-adjusted level
    for mentor/sidekick pairs, #1165). All non-combat callers omit it → unchanged.

    PRIMARY-only (#2641, Layer 1 — chassis): a secondary vow never contributes
    equipment-blended role bonuses.

    Args:
        sheet: CharacterSheet instance.
        target: The ModifierTarget to aggregate bonuses for.
        level_override: Optional integer. When supplied, overrides sheet.current_level
            for the role bonus scaling. Defaults to None (use current_level).

    Returns:
        Integer total of all engaged-primary-covenant-role contributions across
        equipped items.
    """
    char = sheet.character
    # Defensive: raw ObjectDB fixtures (without _typeclass_path) don't have
    # Character typeclass handlers. Skip the walk gracefully.
    if not hasattr(char, "covenant_roles") or not hasattr(char, "equipped_items"):
        return 0
    engaged_roles = _vows_reaching(
        char, char.covenant_roles.currently_engaged_primary_roles(), target.name
    )
    if not engaged_roles:
        return 0

    counted = _role_bonus_gear(char.equipped_items, target)
    if not counted:
        return 0

    from world.covenants.style_fit import style_gear_reach  # noqa: PLC0415

    character_level = level_override if level_override is not None else sheet.current_level
    reach = style_gear_reach(char)
    total = 0
    for role in engaged_roles:
        role_bonus = role_base_bonus_for_target(role, target, character_level)
        total += sum(_role_gear_share(role, role_bonus, item, target, reach) for item in counted)
    return total


def _role_bonus_gear(
    equipped_items: Iterable[EquippedItem], target: ModifierTarget
) -> list[ItemInstance]:
    """The worn items a covenant role's bonus for ``target`` is blended over, in wear order.

    Only gear carrying ``target``'s stat counts: a ring or cloak adds no weapon damage or
    soak, so it repeats no bonus (#4757). A weapon counts once however many slots it fills
    (#4898): claws on both hands or a two-handed greatsword are one weapon. Armor stays per
    slot, as its soak is (``effective_soak_from_armor`` sums worn rows).
    """
    from world.items.constants import WEAPON_DAMAGE_TARGET_NAME  # noqa: PLC0415

    once_per_piece = target.name == WEAPON_DAMAGE_TARGET_NAME
    counted: list[ItemInstance] = []
    seen: set[int] = set()
    for equipped in equipped_items:
        item = equipped.item_instance
        if not _carries_gear_stat(item, target):
            continue
        if once_per_piece:
            if item.pk in seen:
                continue
            seen.add(item.pk)
        counted.append(item)
    return counted


def _role_gear_share(
    role: CovenantRole,
    role_bonus: int,
    item: ItemInstance,
    target: ModifierTarget,
    reach: StyleGearReach,
) -> int:
    """One worn item's share of ``role``'s bonus: the whole bonus on compatible gear, which
    combat already counts the stat of, else only the role's surplus over the gear's stat.
    ``reach`` is the character's style reach, read once for the whole walk."""
    gear_stat = item_mundane_stat_for_target(item, target)
    if reach.allows(role, item.template.gear_archetype):
        return role_bonus
    return max(0, role_bonus - gear_stat)


def covenant_role_base_total(sheet: object, target: ModifierTarget) -> int:
    """Raw engaged-PRIMARY-covenant-role bonus for ``target`` — no per-gear marginal
    blend (#1174).

    Σ over engaged PRIMARY roles of ``current_level * bonus_per_level``. Unlike
    ``covenant_role_bonus`` (which subtracts the equipped gear stat per slot), this is
    the role's intrinsic resonant contribution, used by the armor-soak seam to pool all
    resonant soak before its compatible-additive / incompatible-max blend. PRIMARY-only
    (#2641, Layer 3 — chassis): a secondary vow never contributes resonant soak.
    """
    char = sheet.character
    if not hasattr(char, "covenant_roles"):
        return 0
    engaged_roles = _vows_reaching(
        char, char.covenant_roles.currently_engaged_primary_roles(), target.name
    )
    if not engaged_roles:
        return 0
    return sum(
        role_base_bonus_for_target(role, target, sheet.current_level) for role in engaged_roles
    )


def equipment_walk_total_unblended(sheet: object, target: ModifierTarget) -> int:
    """``equipment_walk_total`` with the covenant-role component as its raw base (#1174).

    Mirrors ``equipment_walk_total`` source-for-source EXCEPT it swaps the per-slot-blended
    ``covenant_role_bonus`` for ``covenant_role_base_total``. The armor-soak seam needs the
    un-blended resonant pool so it can run its own compatible-additive / incompatible-max
    blend over the whole pool. Keep the source list in sync with ``equipment_walk_total``.
    """
    if target.category.name not in EQUIPMENT_RELEVANT_CATEGORIES:
        return 0
    return (
        passive_facet_bonuses(sheet, target)
        + covenant_role_base_total(sheet, target)
        + covenant_level_bonus(sheet, target)
        + vow_stat_scaling_bonus(sheet, target)
        + passive_mantle_bonuses(sheet, target)
        + passive_motif_style_bonuses(sheet, target)
    )


def covenant_level_bonus(sheet: object, target: ModifierTarget) -> int:
    """Sum the authored covenant-level passive bonus across engaged PRIMARY
    memberships (#762).

    A ``CovenantLevelBonus`` row authored against ``target`` grants each engaged
    member a derive-on-read modifier of ``covenant.level * bonus_per_level``.
    Bonuses stack additively across the character's engaged covenants, mirroring
    ``covenant_role_bonus`` (spec 2026-05-09 §3.6). No CharacterModifier rows are
    persisted. Most targets have no row → returns 0.

    PRIMARY-only (#2641, conservative — flagged): the memberships below
    leave secondaries out alongside the existing engagement gate. This
    bonus isn't one of the four vow-power layers proper (it keys on covenant
    LEVEL, not covenant ROLE), but it is chassis-shaped (a flat passive that
    stacks with gear/stat scaling), so it stays primary-only rather than open
    a fifth exception to "secondary never touches the chassis."

    Args:
        sheet: CharacterSheet instance.
        target: The ModifierTarget to aggregate the level bonus for.

    Returns:
        Integer total of the engaged-primary-covenant level bonus for ``target``.
    """
    char = sheet.character
    # Defensive: raw ObjectDB fixtures (without _typeclass_path) lack the
    # Character typeclass handlers. Skip gracefully.
    if not hasattr(char, "covenant_roles"):
        return 0
    # Engagement gate FIRST, via the (already-warm) cached handler — adds no
    # new query when the character isn't engaged, so get_modifier_total's query
    # budget stays flat for the common case. The authored-config lookup only
    # fires for engaged members. Mirrors covenant_role_bonus's early-out.
    if not char.covenant_roles.currently_engaged_primary_roles():
        return 0

    from world.covenants.models import CovenantLevelBonus  # noqa: PLC0415

    config = CovenantLevelBonus.objects.filter(modifier_target=target).first()
    if config is None:
        return 0

    # A vow that does not list her style brings no covenant bonus either (#5967).
    memberships = [m for m in char.covenant_roles.working_memberships if not m.is_secondary]
    if config.size is not None:
        # A sized bonus is a share of a level at the covenant's level (#5424), worth less to
        # a holder above it. One on a combat target is a level term, not points.
        if target.name in COVENANT_LEVEL_TARGETS and size_is_readable(config.size):
            return 0
        holder_level = holder_level_of(sheet)
        shares = [
            try_level_share(
                config.size, modifier_level=max(1, m.covenant.level), holder_level=holder_level
            )
            for m in memberships
        ]
        if all(share is not None for share in shares):
            return sum(levels_to_points(share, holder_level=holder_level) for share in shares)
    return sum(m.covenant.level * config.bonus_per_level for m in memberships)


def _blended_levels(
    row: CovenantRoleBonus,
    share: Decimal,
    points: int,
    counted: Sequence[ItemInstance],
    reach: StyleGearReach,
) -> Decimal:
    """``share`` averaged over what counts of it on each piece of the ``counted`` gear."""
    if points > 0:
        counted_points = sum(
            _role_gear_share(row.covenant_role, points, item, row.modifier_target, reach)
            for item in counted
        )
        return share * Decimal(counted_points) / Decimal(points * len(counted))
    # A share too small to be a whole point still counts in gear the vow covers.
    covered = sum(reach.allows(row.covenant_role, item.template.gear_archetype) for item in counted)
    return share * Decimal(covered) / Decimal(len(counted))


def covenant_role_level_terms(sheet: CharacterSheet, *, target: str) -> list[LevelTerm]:
    """The engaged vow's role bonuses on ``target`` as level terms (#5424).

    One term for each sized ``CovenantRoleBonus`` of an engaged PRIMARY role whose modifier
    target is a combat target (``COVENANT_LEVEL_TARGETS``) reaching ``target``. The bonus is a
    share of a level at the holder's own level.

    A target that is the vow's defense (``VOW_DEFENSE_TARGETS``) counts the whole share while
    her style lists all the armor she wears, with no armor on too, and nothing otherwise
    (#5967). An ``armor_soak`` bonus also needs a worn piece with soak.

    Every other target is scaled by the gear blend: the average over the worn gear of what
    ``covenant_role_bonus`` counts of the bonus on each piece (all of it on gear the vow and
    style cover, only the surplus over the piece's own stat on gear they do not). Naked, a
    character has no gear to blend and no such term. Empty for a character who is not engaged.
    """
    from world.covenants.models import CovenantRoleBonus  # noqa: PLC0415
    from world.covenants.style_fit import style_gear_reach  # noqa: PLC0415
    from world.items.constants import ARMOR_SOAK_TARGET_NAME  # noqa: PLC0415

    char = sheet.character
    if not hasattr(char, "covenant_roles") or not hasattr(char, "equipped_items"):
        return []
    names = [name for name, reaches in COVENANT_LEVEL_TARGETS.items() if reaches == target]
    if not names:
        return []
    engaged_roles = _vows_reaching(
        char, char.covenant_roles.currently_engaged_primary_roles(), names[0]
    )
    if not engaged_roles:
        return []
    rows = list(
        CovenantRoleBonus.objects.filter(
            covenant_role__in=engaged_roles,
            modifier_target__name__in=names,
            size__isnull=False,
        ).select_related("covenant_role", "modifier_target")
    )
    if not rows:
        return []
    holder_level = holder_level_of(sheet)
    reach = style_gear_reach(char)
    terms: list[LevelTerm] = []
    for row in rows:
        share = try_level_share(row.size, modifier_level=holder_level, holder_level=holder_level)
        counted = _role_bonus_gear(char.equipped_items, row.modifier_target)
        defends = target in VOW_DEFENSE_TARGETS
        needs_gear = not defends or row.modifier_target.name == ARMOR_SOAK_TARGET_NAME
        if share is None or (needs_gear and not counted):
            continue
        levels = (
            share
            if defends
            else _blended_levels(
                row, share, levels_to_points(share, holder_level=holder_level), counted, reach
            )
        )
        if levels:
            terms.append(
                LevelTerm(
                    label=f"Vow: {row.covenant_role.name}",
                    levels=levels,
                    source_kind=ModifierSourceKind.CHARACTER,
                )
            )
    return terms


def covenant_level_level_terms(sheet: CharacterSheet, *, target: str) -> list[LevelTerm]:
    """The engaged covenants' level bonuses on ``target`` as level terms (#5424).

    One term for each sized ``CovenantLevelBonus`` on a combat target reaching ``target``, for
    each engaged PRIMARY membership: a share of a level at the covenant's level, so a covenant
    above its holder is worth more than its fraction and one below is worth less. Empty for a
    character who is not engaged.
    """
    from world.covenants.models import CovenantLevelBonus  # noqa: PLC0415

    char = sheet.character
    if not hasattr(char, "covenant_roles"):
        return []
    if not char.covenant_roles.currently_engaged_primary_roles():
        return []
    names = [name for name, reaches in COVENANT_LEVEL_TARGETS.items() if reaches == target]
    if not names:
        return []
    bonuses = list(
        CovenantLevelBonus.objects.filter(
            modifier_target__name__in=names, size__isnull=False
        ).select_related("modifier_target")
    )
    if not bonuses:
        return []
    memberships = [m for m in char.covenant_roles.working_memberships if not m.is_secondary]
    holder_level = holder_level_of(sheet)
    terms: list[LevelTerm] = []
    for bonus in bonuses:
        for membership in memberships:
            share = try_level_share(
                bonus.size,
                modifier_level=max(1, membership.covenant.level),
                holder_level=holder_level,
            )
            if share:
                terms.append(
                    LevelTerm(
                        label="Covenant level",
                        levels=share,
                        source_kind=ModifierSourceKind.CHARACTER,
                    )
                )
    return terms


def role_base_bonus_for_target(
    role: CovenantRole,
    target: ModifierTarget,
    character_level: int,
) -> int:
    """Authored covenant-role bonus for ``target``, scaled by character level (#985).

    Reads the ``CovenantRoleBonus`` row for ``(role, target)`` and returns
    ``character_level * bonus_per_level``. No row → 0 (most targets). Mirrors
    ``covenant_level_bonus``'s authored-config lookup; reached only after
    ``covenant_role_bonus``'s engaged-roles early-out.
    """
    from world.covenants.models import CovenantRoleBonus  # noqa: PLC0415

    config = CovenantRoleBonus.objects.filter(covenant_role=role, modifier_target=target).first()
    if config is None:
        return 0
    if config.size is not None:
        # A sized bonus is a share of a level (#5424). One on a combat target is a level term
        # (``covenant_role_level_terms``) and adds no points here; one on any other target is
        # that share read as points at the holder's level width.
        if target.name in COVENANT_LEVEL_TARGETS and size_is_readable(config.size):
            return 0
        holder_level = max(1, character_level)
        share = try_level_share(config.size, modifier_level=holder_level, holder_level=holder_level)
        if share is not None:
            return levels_to_points(share, holder_level=holder_level)
    return character_level * config.bonus_per_level


def vow_stat_scaling_bonus(sheet: object, target: ModifierTarget) -> int:
    """Sum the vow-driven stat scaling across engaged PRIMARY roles (#2022).

    Unlike ``covenant_role_bonus`` (which scales by ``character_level``), this
    scales by the character's **COVENANT_ROLE thread level** — so a deepened
    vow is a substantially stronger character. For each engaged role, reads
    the ``VowStatScaling`` row for ``(role, target)`` and returns
    ``thread_level * bonus_per_level``. No row → 0 (most targets). PRIMARY-only
    (#2641, Layer 3 — chassis): a secondary vow never scales a stat.

    Gated on engagement (the #2051 continuous enforcement ensures the engaged
    flag tracks co-presence). When the vow dims, the stat scaling drops — the
    character's stats collapse toward their base.

    A row whose ``focus_pick`` is set counts only for a holder who chose that
    pick; a row with no pick is the base vow and counts for every holder. The
    chosen picks are read only when a fetched row carries a pick.
    """
    from world.covenants.models import (  # noqa: PLC0415
        VowStatScaling,
    )
    from world.covenants.services import (  # noqa: PLC0415
        _anchor_role_id,
        _covenant_role_thread_level,
    )
    from world.magic.services.threads import thread_rung  # noqa: PLC0415

    char = sheet.character
    if not hasattr(char, "covenant_roles"):
        return 0
    engaged_roles = _vows_reaching(
        char, char.covenant_roles.currently_engaged_primary_roles(), target.name
    )
    if not engaged_roles:
        return 0

    # Threads key on the ANCHOR (parent) role, while an engaged role is the resolved
    # sub-role once the holder graduates (ADR-0055). A row authored on either the
    # anchor or the sub-role applies, and both read the thread level from the anchor.
    applicable_roles = {role.pk for role in engaged_roles}
    applicable_roles.update(
        role.parent_role_id for role in engaged_roles if role.parent_role_id is not None
    )

    configs = VowStatScaling.objects.filter(
        covenant_role__in=applicable_roles,
        modifier_target=target,
    ).select_related("covenant_role__parent_role")
    configs = list(configs)
    if any(config.focus_pick_id is not None for config in configs):
        from world.covenants.focus_picks import (  # noqa: PLC0415
            chosen_pick_ids_by_holder,
            holder_has_pick,
        )

        chosen = chosen_pick_ids_by_holder({sheet.pk})
        configs = [c for c in configs if holder_has_pick(c.focus_pick_id, sheet.pk, chosen)]
    # A stat's points match the thread's levels, so the level times the per-level bonus
    # lands in stat units. A maneuver effect is in natural units (damage, percent, hops,
    # morale), so there the bonus counts per 10 thread levels (``thread_rung``).
    in_natural_units = target.category.name == MANEUVER_EFFECT_CATEGORY_NAME
    total = 0
    anchor_levels: dict[int, int] = {}
    for config in configs:
        role = config.covenant_role
        anchor_id = _anchor_role_id(role)
        if anchor_id not in anchor_levels:
            anchor = role.parent_role if role.parent_role_id is not None else role
            level = _covenant_role_thread_level(sheet, anchor)
            anchor_levels[anchor_id] = thread_rung(level) if in_natural_units else level
        total += anchor_levels[anchor_id] * config.bonus_per_level
    return total


def item_mundane_stat_for_target(item: ItemInstance, target: ModifierTarget) -> int:
    """Mundane combat stat an equipped item contributes to ``target`` (#985, §5.6).

    Reads the per-instance derived combat stats shipped by #508 — quality-scaled
    and already 0 for the wrong archetype. weapon_damage / armor_soak targets only;
    every other target → 0. (No ItemCombatStat model exists — #508 put these
    directly on ItemTemplate/ItemInstance.)
    """
    from world.items.constants import (  # noqa: PLC0415
        ARMOR_SOAK_TARGET_NAME,
        WEAPON_DAMAGE_TARGET_NAME,
    )

    if target.name == WEAPON_DAMAGE_TARGET_NAME:
        return item.effective_weapon_damage
    if target.name == ARMOR_SOAK_TARGET_NAME:
        return item.effective_armor_soak
    return 0


def create_distinction_modifiers(
    character_distinction: CharacterDistinction,
) -> list[CharacterModifier]:
    """
    Create ModifierSource + CharacterModifier records for all effects of a distinction.

    Called when a CharacterDistinction is created.

    Resonance-CATEGORY effects are skipped here — distinction resonance now flows
    through ``reconcile_distinction_resonance_grants`` (the ``DistinctionResonanceGrant``
    sidecar), not a resonance-targeted ``CharacterModifier`` row (#1834). Every other
    effect still materializes a modifier as before.

    Args:
        character_distinction: The character's distinction instance

    Returns:
        List of created CharacterModifier records
    """
    from world.magic.services.distinction_resonance import (  # noqa: PLC0415
        reconcile_distinction_resonance_grants,
    )

    distinction = character_distinction.distinction
    rank = character_distinction.rank
    character = character_distinction.character

    created_modifiers = []

    for effect in distinction.effects.select_related("target__category").all():
        if effect.target.category.name == RESONANCE_CATEGORY_NAME:
            continue

        # Create the source linking effect template to character instance
        source = ModifierSource.objects.create(
            distinction_effect=effect,
            character_distinction=character_distinction,
        )

        # Calculate value at current rank
        value = effect.get_value_at_rank(rank)

        modifier = CharacterModifier.objects.create(
            character=character,
            target=effect.target,
            value=value,
            source=source,
        )
        created_modifiers.append(modifier)

    reconcile_distinction_resonance_grants(character_distinction)

    return created_modifiers


@transaction.atomic
def delete_distinction_modifiers(character_distinction: CharacterDistinction) -> int:
    """
    Delete all modifier records for a distinction.

    Called when a CharacterDistinction is removed.

    Args:
        character_distinction: The character's distinction instance

    Returns:
        Count of deleted CharacterModifier records
    """
    # Get modifiers BEFORE deleting (evaluate queryset once) so the caller gets an
    # accurate count. Aura no longer reads these rows — it derives from
    # CharacterResonance.lifetime_earned via magic.services.recompute_aura instead
    # (the CharacterModifier reader was removed in #1836); distinction resonance is
    # tracked separately via DistinctionResonanceGrant + reconcile (#1834).
    modifiers = list(
        CharacterModifier.objects.filter(
            source__character_distinction=character_distinction
        ).select_related("target__category", "source__distinction_effect")
    )

    # Delete sources (which cascades to modifiers)
    sources = ModifierSource.objects.filter(character_distinction=character_distinction)
    sources.delete()
    return len(modifiers)


@transaction.atomic
def update_distinction_rank(character_distinction: CharacterDistinction) -> None:
    """
    Update CharacterModifier values when rank changes.

    Recalculates value for each effect using the new rank. Also reconciles the
    distinction's resonance grants at the new rank (#1834) — resonance-CATEGORY
    effects never get a CharacterModifier row (skipped at create time), so this
    is the only path that tops off the rank-scaled resonance seed on a rank change.

    Args:
        character_distinction: The character's distinction instance (with updated rank)
    """
    from world.magic.services.distinction_resonance import (  # noqa: PLC0415
        reconcile_distinction_resonance_grants,
    )

    new_rank = character_distinction.rank

    # Get all modifiers for this distinction
    modifiers = CharacterModifier.objects.filter(
        source__character_distinction=character_distinction
    ).select_related("target__category", "source__distinction_effect")

    for modifier in modifiers:
        effect = modifier.source.distinction_effect
        new_value = effect.get_value_at_rank(new_rank)

        # Update the modifier — aura no longer reads these rows directly (see
        # delete_distinction_modifiers); no denormalized resonance-total adjustment
        # is required either way.
        modifier.value = new_value
        modifier.save()

    reconcile_distinction_resonance_grants(character_distinction)


# =============================================================================
# Capability Source Aggregation
# =============================================================================


def get_capability_sources_for_character(
    character: ObjectDB,
) -> list[CapabilitySource]:
    """Collect all Capability sources for a character (per-source, not aggregated)."""
    sources: list[CapabilitySource] = []
    sources.extend(_get_technique_sources(character))
    sources.extend(_get_trait_sources(character))
    condition_sources, debuffs = _get_condition_sources(character)
    sources.extend(condition_sources)
    sources.extend(_get_modifier_sources(character))
    # A debuff impairs what she carries as it impairs a condition's power, so the two
    # oracles agree (the agency oracle sums both).
    for source in _get_item_sources(character):
        source.value += debuffs.get(source.capability_id, 0)
        if source.value > 0:
            sources.append(source)
    return sources


def castable_technique_sources(
    character: ObjectDB,
    capability_id: int,
    *,
    sources: list[CapabilitySource] | None = None,
) -> list[CapabilitySource]:
    """The known techniques ``character`` could cast for ``capability_id``, strongest first.

    The one answer to "which technique could she cast for this capability" (#5503): a
    reader that qualifies a character on a capability (a mission option, a support move)
    offers it when her standing value is 0 but a technique she knows grants it, and the
    roll it opens then casts that technique. Reads the technique sources the availability
    oracle builds; a grant with a prerequisite is left out, since a prerequisite names a
    target and these readers have none. A caller asking for several capabilities passes
    the ``sources`` it already read, so the sweep runs once.
    """
    if sources is None:
        sources = _get_technique_sources(character)
    matching = [
        source
        for source in sources
        if source.source_type == CapabilitySourceType.TECHNIQUE
        and source.capability_id == capability_id
        and source.prerequisite is None
    ]
    return sorted(matching, key=lambda source: -source.value)


def _get_technique_sources(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM — pre-existing signature (world.mechanics
    # is not yet in the objectdb-param lint scope); `.threads` is reached directly off
    # the ObjectDB the same way `_passive_capability_grants` reaches it off a CharacterSheet.
) -> list[CapabilitySource]:
    """Get Capability sources from character's known Techniques.

    A technique source is something she could cast for (#5503, ADR-5503): each grant is
    what one cast of the technique can do, and taking an action this source opens casts
    the technique (``world.mechanics.technique_casts``). Its ``value`` here is a preview
    at ambient power, used to rank sources and preview reach; the cast's own power then
    sets the value the use rolls with.

    #2708: the preview power is ``technique.intensity + context_free_power +
    contextual_thread_power(...)`` (spec decision 9: combat's ``effective_power`` pull
    bumps are deliberately NOT threaded in, so availability doesn't flicker based on
    whether combat is running). The technique->gift mapping ``contextual_thread_power``
    needs is resolved ONCE for every technique in this sweep, never per grant, to keep
    the sweep constant-query.

    ``CapabilityPowerConfig`` is likewise fetched ONCE for the whole sweep and threaded
    through every ``calculate_value(config=...)`` call, mirroring ``power_by_technique``
    below (Task 5 review finding 1/2 — left to its own single-fetch default,
    ``calculate_value`` issues one query per grant).
    """
    grants = list(
        TechniqueCapabilityGrant.objects.filter(
            technique__character_grants__character__character=character,
        ).select_related(
            "technique",
            "technique__gift",
            "capability",
            "prerequisite",
            "prerequisite__property",
        )
    )
    if not grants:
        return []

    from world.magic.services.capability_curve import get_capability_power_config  # noqa: PLC0415
    from world.magic.services.resonance import resolve_gift_ids_by_technique  # noqa: PLC0415
    from world.magic.services.technique_marks import (  # noqa: PLC0415
        effect_property_ids_by_technique,
    )
    from world.magic.types.pull import PullActionContext  # noqa: PLC0415

    power_config = get_capability_power_config()
    marks = effect_property_ids_by_technique(grant.technique_id for grant in grants)
    if power_config is None:
        # Inert invariant (#2708 C1): no config row means the curve is disabled
        # EVERYWHERE. Skip the thread/power derivation entirely. See
        # ``_inert_technique_capability_sources`` for why bare
        # ``calculate_value()`` reproduces the pre-#2708 output exactly.
        return _inert_technique_capability_sources(grants, marks)

    try:
        handler = character.threads
    except AttributeError:
        from world.magic.handlers import CharacterThreadHandler  # noqa: PLC0415

        handler = CharacterThreadHandler(character)

    # The technique->gift mapping only matters to GIFT-thread ambient bumps; a
    # character owning no threads at all can never have one, so skip the query.
    gift_id_by_technique: dict[int, int] = {}
    if handler.all():
        gift_id_by_technique = resolve_gift_ids_by_technique(
            tuple({grant.technique_id for grant in grants})
        )

    power_by_technique: dict[int, int] = {}
    sources: list[CapabilitySource] = []
    for grant in grants:
        technique_id = grant.technique_id
        power = power_by_technique.get(technique_id)
        if power is None:
            ctx = PullActionContext(involved_techniques=(technique_id,))
            power = (
                grant.technique.intensity
                + handler.context_free_power
                + handler.contextual_thread_power(ctx, gift_id_by_technique=gift_id_by_technique)
            )
            power_by_technique[technique_id] = power
        value = grant.calculate_value(effective_power=power, config=power_config)
        if value <= 0:
            continue

        # Effect property IDs are the technique's own marks (#5066).
        effect_property_ids = list(marks[technique_id])

        sources.append(
            CapabilitySource(
                capability_name=grant.capability.name,
                capability_id=grant.capability_id,
                value=value,
                source_type=CapabilitySourceType.TECHNIQUE,
                source_name=grant.technique.name,
                source_id=grant.technique_id,
                effect_property_ids=effect_property_ids,
                prerequisite=grant.prerequisite,
            )
        )

    return sources


def _inert_technique_capability_sources(
    grants: list[TechniqueCapabilityGrant],
    marks: dict[int, frozenset[int]],
) -> list[CapabilitySource]:
    """Availability-oracle sources with ``calculate_value()`` called bare.

    The inert branch of the #2708 C1 fix: with no ``CapabilityPowerConfig`` row,
    the curve is disabled everywhere, so ``calculate_value()`` (no ``effective_power``
    passed) falls back to ``self.technique.intensity`` and returns the RETIRED
    additive formula unchanged — byte-identical to the pre-#2708 value. Extracted to a
    module-level helper purely to keep ``_get_technique_sources``'s cyclomatic
    complexity under the lint ceiling.
    """
    sources: list[CapabilitySource] = []
    for grant in grants:
        value = grant.calculate_value(config=None)
        if value <= 0:
            continue
        effect_property_ids = list(marks[grant.technique_id])
        sources.append(
            CapabilitySource(
                capability_name=grant.capability.name,
                capability_id=grant.capability_id,
                value=value,
                source_type=CapabilitySourceType.TECHNIQUE,
                source_name=grant.technique.name,
                source_id=grant.technique_id,
                effect_property_ids=effect_property_ids,
                prerequisite=grant.prerequisite,
            )
        )
    return sources


def _get_trait_sources(character: ObjectDB) -> list[CapabilitySource]:
    """Get Capability sources derived from character traits."""
    derivations = TraitCapabilityDerivation.objects.select_related("trait", "capability").all()

    if not derivations:
        return []

    trait_ids = [d.trait_id for d in derivations]
    trait_values = dict(
        CharacterTraitValue.objects.filter(
            character_id=character.pk,
            trait_id__in=trait_ids,
        ).values_list("trait_id", "value")
    )

    sources: list[CapabilitySource] = []
    for derivation in derivations:
        tv = trait_values.get(derivation.trait_id)
        if not tv or tv <= 0:
            continue

        value = derivation.calculate_value(tv)
        if value <= 0:
            continue

        sources.append(
            CapabilitySource(
                capability_name=derivation.capability.name,
                capability_id=derivation.capability_id,
                value=value,
                source_type=CapabilitySourceType.TRAIT,
                source_name=derivation.trait.name,
                source_id=derivation.trait_id,
            )
        )

    return sources


def _get_condition_sources(
    character: ObjectDB,
) -> tuple[list[CapabilitySource], dict[int, int]]:
    """One source per active condition per capability it raises, with its marks (#5066).

    A condition reaches an application by what it carries: its template's and current
    stage's properties ride the source as ``effect_property_ids``. Thread-passive
    capability grants (engaged tier-0 CAPABILITY_GRANT rows) follow as one source per
    capability with no marks. A condition that lowers a capability (a debuff) is not a
    source: its total is taken off each of these sources of that capability, so it
    impairs them as the summed value did before (#5066 review). Returns the sources and
    those debuff totals by capability pk, which the caller takes off item sources too.
    """
    try:
        sheet = character.sheet_data
    except ObjectDoesNotExist:
        # No CharacterSheet → no capability mods from conditions can be derived;
        # capabilities are character-specific and conditions on a sheet-less
        # object don't materialize as CharacterModifier rows.
        return [], {}
    contributions = condition_capability_contributions(sheet)
    debuff_tenths: dict[int, int] = {}
    for contribution in contributions:
        if contribution.level_tenths < 0:
            debuff_tenths[contribution.capability_id] = (
                debuff_tenths.get(contribution.capability_id, 0) + contribution.level_tenths
            )
    # A source's value is in check points, so a condition's tenths of a level are read on the
    # CHECK curve here, once, and the sources of other kinds are weakened by the same points.
    debuffs = {cap_id: capability_points_for_tenths(t) for cap_id, t in debuff_tenths.items()}
    sources = [
        CapabilitySource(
            capability_name="",  # Not needed for PK-based matching
            capability_id=contribution.capability_id,
            value=capability_points_for_tenths(contribution.level_tenths)
            + debuffs.get(contribution.capability_id, 0),
            source_type=CapabilitySourceType.CONDITION,
            source_name=contribution.condition_name,
            source_id=contribution.instance_id,
            effect_property_ids=sorted(contribution.property_ids),
        )
        for contribution in contributions
        if contribution.level_tenths > 0
    ]
    sources.extend(
        CapabilitySource(
            capability_name="",
            capability_id=cap_id,
            value=value + debuffs.get(cap_id, 0),
            source_type=CapabilitySourceType.CONDITION,
            source_name="",  # thread grants aggregate; no single source name
            source_id=0,
        )
        for cap_id, value in thread_passive_capability_grants(sheet).items()
        if value > 0
    )
    return [source for source in sources if source.value > 0], debuffs


def _get_modifier_sources(character: ObjectDB) -> list[CapabilitySource]:
    """One source per capability raised by the sheet's CharacterModifier rows (#4663).

    A species gift, a distinction or an alternate form raises a capability through a
    ``CharacterModifier`` aimed at that capability's ``ModifierTarget`` (an item gives a
    capability through its own ``ITEM`` source, ``_get_item_sources``); the agency oracle
    (``get_effective_capability_value``) already counts these, and this is the same
    reading for the availability oracle, so the capability is offered as an approach.
    Rows are summed per capability in one query (all modifiers stack), expired rows left
    out; a sum above zero is one MODIFIER source, carrying no marks (#5066). The condition
    sources do not read these rows, so nothing is counted twice.
    """
    try:
        sheet = character.sheet_data
    except ObjectDoesNotExist:
        return []
    rows = (
        CharacterModifier.objects.active()
        .filter(character=sheet, target__target_capability__isnull=False)
        .values("target__target_capability_id", "target__target_capability__name")
        .annotate(total=Sum("value"))
        .order_by("target__target_capability_id")
    )
    return [
        CapabilitySource(
            capability_name=row["target__target_capability__name"],
            capability_id=row["target__target_capability_id"],
            value=row["total"],
            source_type=CapabilitySourceType.MODIFIER,
            source_name="",  # Modifiers aggregate; no single source name
            source_id=0,
        )
        for row in rows
        if row["total"] > 0
    ]


def _get_item_sources(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the carrier's game object, as its siblings
) -> list[CapabilitySource]:
    """One ``ITEM`` source per kind of item (or one item) and capability she carries (#4445).

    Every item she carries counts, a bag's contents included
    (``CharacterCarriedItemsHandler.everything``). A grant on a kind of item counts once
    however many of that kind she carries, at the best item's quality-scaled value, and the
    source is named for that item. The source carries the template's properties as marks.
    A capability a condition gives, such as gear that makes its wearer Shadowed, is not an
    item grant: it stays a ``CONDITION`` source (``_get_condition_sources``, #5074).

    Reads cached rows only: a repeat read makes no query.
    """
    try:
        carried = character.carried_items
    except AttributeError:
        return []  # only a character carries things; another object gives nothing
    items = [item for item in carried.everything() if item.destroyed_at is None]
    best: dict[tuple[str, int, int], CapabilitySource] = {}
    for item in items:
        for grant in (*item.template.cached_capability_grants, *item.cached_capability_grants):
            source = _item_source(item, grant)
            if source is None:
                continue
            owner = (
                ("template", grant.item_template_id)
                if grant.item_template_id is not None
                else ("item", item.pk)
            )
            key = (*owner, grant.capability_id)
            if key not in best or source.value > best[key].value:
                best[key] = source
    return list(best.values())


def _item_source(item: ItemInstance, grant: ItemCapabilityGrant) -> CapabilitySource | None:
    """The source ``grant`` gives on ``item``, or None when it gives nothing now.

    A broken item (durability worn to 0) gives nothing, as a broken weapon deals no damage.
    """
    if item.is_broken:
        return None
    value = item.capability_grant_value(grant)
    if value <= 0:
        return None
    return CapabilitySource(
        capability_name=grant.capability.name,
        capability_id=grant.capability_id,
        value=value,
        source_type=CapabilitySourceType.ITEM,
        source_name=item.display_name,
        source_id=item.pk,
        effect_property_ids=sorted(
            row.property_id for row in item.template.cached_default_properties
        ),
    )


def perceiving_applications() -> list[Application]:
    """Every application that says its capability is a way of perceiving (#5350): one with
    ``way_of_perceiving`` set (seeing, following speech), the way ``movement_applications``
    reads the ways of moving. Each carries its capability."""
    return list(
        Application.objects.exclude(way_of_perceiving="")
        .select_related("capability")
        .order_by("pk")
    )


def item_capability_values(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the carrier's game object
) -> dict[int, int]:
    """The best item value per capability pk she carries (#4445): the agency oracle's item
    term. The best, never the sum."""
    values: dict[int, int] = {}
    for source in _get_item_sources(character):
        values[source.capability_id] = max(values.get(source.capability_id, 0), source.value)
    return values


# =============================================================================
# Action Generation
# =============================================================================


def get_available_actions(
    character: ObjectDB,
    location: ObjectDB,
    capability_sources: list[CapabilitySource] | None = None,
    *,
    extra_modifiers: int = 0,
    with_cards: bool = False,
) -> list[AvailableAction]:
    """Generate available Actions for a character at a location.

    ``with_cards`` fills each listed action's ``check_card`` (:func:`attach_check_cards`);
    a caller that only matches an action leaves it off and reads nothing for cards.
    ``extra_modifiers`` is the points the caller will pass ``resolve_challenge`` as its own
    ``extra_modifiers``, so every card in the list reads the chart that roll will use.
    """
    if capability_sources is None:
        capability_sources = get_capability_sources_for_character(character)

    if not capability_sources:
        return []

    # Build lookup: capability_id -> list of sources
    cap_id_to_sources: dict[int, list[CapabilitySource]] = {}
    for src in capability_sources:
        cap_id_to_sources.setdefault(src.capability_id, []).append(src)

    challenge_instances = (
        ChallengeInstance.objects.filter(
            location=location,
            is_active=True,
            is_revealed=True,
        )
        .select_related("template", "target_object")
        .prefetch_related(
            # The through rows, not the Property rows: Property is identity-mapped, so
            # prefetching the M2M puts one shared Property under every template that has
            # it and only the last template keeps it (#5373).
            Prefetch(  # noqa: PREFETCH_STRING - read back as .all(); no to_attr on a template
                "template__challenge_template_properties",
                queryset=ChallengeTemplateProperty.objects.all(),
            ),
            Prefetch(
                "template__approaches",
                queryset=ChallengeApproach.objects.select_related(
                    "application__capability",
                    "application__capability__prerequisite",
                    "application__capability__prerequisite__property",
                    "application__target_property",
                    "application__required_effect_property",
                    "check_type",
                    "required_effect_property",
                    "action_template",
                    "action_template__check_type",
                ),
                to_attr="cached_approaches",
            ),
        )
    )

    actions: list[AvailableAction] = []

    for ci in challenge_instances:
        property_ids = challenge_property_ids(ci.template)
        _match_approaches(character, ci, ci.template, property_ids, cap_id_to_sources, actions)

    actions.extend(_bare_object_actions(character, location, cap_id_to_sources))

    listed = _strongest_source_per_action(actions)
    if with_cards:
        # After the dedupe: only the entries the caller will show get a card.
        attach_check_cards(character, listed, location, extra_modifiers=extra_modifiers)
    return listed


def _strongest_source_per_action(actions: list[AvailableAction]) -> list[AvailableAction]:
    """One action per approach on a challenge (or per application on a bare object) (#4663).

    A capability can come from several sources (a technique, a condition, a modifier), and
    each source matches the same approach. The player gets one entry per approach, carrying
    the source the roll should use: one whose prerequisite is met before one whose is not,
    then the highest value, then the first built. CHALLENGE dispatch and deferred round
    resolution both look the action up by approach, so they roll this same source. Order
    is otherwise kept.
    """
    best: dict[tuple[int | None, ...], AvailableAction] = {}
    for action in actions:
        if action.challenge_instance_id is not None:
            key: tuple[int | None, ...] = (action.challenge_instance_id, action.approach_id)
        else:
            target_id = action.target_object.pk if action.target_object is not None else None
            key = (None, action.application_id, target_id)
        held = best.get(key)
        if held is None or _source_rank(action) > _source_rank(held):
            best[key] = action
    return list(best.values())


def _source_rank(action: AvailableAction) -> tuple[bool, int]:
    """How strongly an action's source should win: prerequisite met first, then value."""
    return (action.prerequisite_met, action.capability_source.value)


def _build_action_for_source(  # noqa: PLR0913
    character: ObjectDB,
    ci: ChallengeInstance,
    template: ChallengeTemplate,
    approach: ChallengeApproach,
    app: Application,
    source: CapabilitySource,
    cap_prereq_cache: dict[int, PrerequisiteEvaluation | None],
) -> AvailableAction:
    """Build the AvailableAction for one (approach, source) pair the gate already passed."""
    reasons: list[str] = []
    prereq_met = _evaluate_prerequisites(
        character,
        ci.target_object,
        ci.location,
        app,
        source,
        cap_prereq_cache,
        reasons,
    )

    # Resolve check_type and action_template from the already-loaded approach.
    # If the approach has an action_template override, that template's check_type
    # is authoritative; otherwise fall back to the approach's own check_type.
    override_template = approach.action_template  # may be None (null FK)
    if override_template is not None:
        resolved_check_type = override_template.check_type
        resolved_action_template = override_template
    else:
        resolved_check_type = approach.check_type
        resolved_action_template = None

    return AvailableAction(
        application_id=app.id,
        application_name=app.name,
        capability_source=source,
        challenge_instance_id=ci.id,
        challenge_name=template.name,
        approach_id=approach.id,
        check_type_name=approach.check_type.name,
        display_name=approach.display_name or app.name,
        custom_description=approach.custom_description,
        prerequisite_met=prereq_met,
        prerequisite_reasons=reasons,
        resolved_check_type=resolved_check_type,
        resolved_action_template=resolved_action_template,
        # Carry the already-loaded instances for dispatch_player_action
        # — no additional queries; ci and approach are from prefetched data.
        resolved_challenge_instance=ci,
        resolved_challenge_approach=approach,
    )


def challenge_property_ids(template: ChallengeTemplate) -> set[int]:
    """The properties a challenge carries: what an approach's target property is matched to."""
    return {row.property_id for row in template.challenge_template_properties.all()}


def approach_sources(
    approach: ChallengeApproach,
    property_ids: set[int],
    cap_id_to_sources: dict[int, list[CapabilitySource]],
) -> list[CapabilitySource]:
    """The capability sources that open ``approach`` on a challenge carrying those properties.

    The one gate on an approach, for a challenge in a room and for a mission's challenge option
    alike: the approach's application has to aim at a property the challenge carries, and a
    source of its capability (every kind the availability oracle lists, trained ability
    included) has to meet the application's and the approach's effect-property requirements.
    """
    app = approach.application
    if app.target_property_id not in property_ids:
        return []
    return [
        source
        for source in cap_id_to_sources.get(app.capability_id, [])
        if _source_meets_effect_requirements(app, approach, source)
    ]


def _match_approaches(  # noqa: PLR0913
    character: ObjectDB,
    ci: ChallengeInstance,
    template: ChallengeTemplate,
    challenge_property_ids: set[int],
    cap_id_to_sources: dict[int, list[CapabilitySource]],
    actions: list[AvailableAction],
) -> None:
    """Match approaches on a challenge to capability sources and append actions."""
    cap_prereq_cache: dict[int, PrerequisiteEvaluation | None] = {}

    for approach in template.cached_approaches:
        app = approach.application
        actions.extend(
            _build_action_for_source(
                character, ci, template, approach, app, source, cap_prereq_cache
            )
            for source in approach_sources(approach, challenge_property_ids, cap_id_to_sources)
        )


def _bare_object_actions(
    character: ObjectDB,
    location: ObjectDB,
    cap_id_to_sources: dict[int, list[CapabilitySource]],
) -> list[AvailableAction]:
    """Synthesize AvailableActions from the properties of objects at *location*.

    A property counts however an object has it (``world.mechanics.property_reader``): a
    stored ``ObjectProperty``, a persona tag, or a condition that grants it.

    The second availability source (#2503): a flammable torch with no authored
    ChallengeInstance still presents "Ignite" to a character with a generation
    capability source, via ``Application.default_template`` (Task 1's curated
    gate — only Applications an author explicitly wired to a world-interaction
    template synthesize a bare-object action). Candidate objects are
    ``location.contents`` plus the location itself (a room can carry its own
    properties, e.g. "dark").

    Query discipline: one property read (the shared reader), one Application fetch (with the
    default_template's approaches prefetched), one ChallengeInstance fetch for
    dedup — none of them inside a loop over objects/applications.
    """
    candidate_objs = [*location.contents, location]
    objects_by_id = {obj.id: obj for obj in candidate_objs}

    property_ids_by_object = {
        obj_id: set(readings)
        for obj_id, readings in read_properties(candidate_objs).items()
        if readings
    }
    if not property_ids_by_object:
        return []

    all_property_ids = {pid for prop_ids in property_ids_by_object.values() for pid in prop_ids}
    applications = _bare_object_candidate_applications(cap_id_to_sources, all_property_ids)
    if not applications:
        return []

    active_pairs = set(
        ChallengeInstance.objects.filter(
            location=location,
            is_active=True,
            target_object_id__in=objects_by_id,
        ).values_list("target_object_id", "template_id")
    )

    actions: list[AvailableAction] = []
    for obj_id, prop_ids in property_ids_by_object.items():
        actions.extend(
            _bare_object_actions_for_object(
                character,
                location,
                objects_by_id[obj_id],
                prop_ids,
                applications,
                active_pairs,
                cap_id_to_sources,
            )
        )

    return actions


def _bare_object_candidate_applications(
    cap_id_to_sources: dict[int, list[CapabilitySource]],
    property_ids: set[int],
) -> list[Application]:
    """Fetch Applications eligible for bare-object synthesis, one query + prefetch.

    Gated to Applications with a curated ``default_template`` (Task 1), whose
    ``target_property`` is present among *property_ids*, and whose capability
    the character has a source for.
    """
    return list(
        Application.objects.filter(
            default_template__isnull=False,
            target_property_id__in=property_ids,
            capability_id__in=list(cap_id_to_sources),
        )
        .select_related(
            "default_template",
            "capability",
            "target_property",
            "required_effect_property",
        )
        .prefetch_related(
            Prefetch(
                "default_template__approaches",
                queryset=ChallengeApproach.objects.select_related(
                    "application__capability",
                    "application__target_property",
                    "application__required_effect_property",
                    "check_type",
                    "required_effect_property",
                    "action_template",
                    "action_template__check_type",
                ),
                to_attr="cached_approaches",
            ),
        )
    )


def _bare_object_actions_for_object(  # noqa: PLR0913
    character: ObjectDB,
    location: ObjectDB,
    obj: ObjectDB,
    prop_ids: set[int],
    applications: list[Application],
    active_pairs: set[tuple[int, int]],
    cap_id_to_sources: dict[int, list[CapabilitySource]],
) -> list[AvailableAction]:
    """Match one candidate object's properties against candidate Applications."""
    # Fresh per-object cache: capability-level prerequisites evaluate against the
    # real target object, so a cache shared across objects would be wrong.
    cap_prereq_cache: dict[int, PrerequisiteEvaluation | None] = {}
    actions: list[AvailableAction] = []

    for app in applications:
        if app.target_property_id not in prop_ids:
            continue

        template = app.default_template
        if (obj.id, template.id) in active_pairs:
            continue  # an authored ChallengeInstance already covers this affordance

        matching_approach = next(
            (a for a in template.cached_approaches if a.application_id == app.id),
            None,
        )
        if matching_approach is None:
            continue

        for source in cap_id_to_sources.get(app.capability_id, []):
            action = _build_bare_object_action(
                character,
                location,
                obj,
                template,
                matching_approach,
                app,
                source,
                cap_prereq_cache,
            )
            if action is not None:
                actions.append(action)

    return actions


def _build_bare_object_action(  # noqa: PLR0913
    character: ObjectDB,
    location: ObjectDB,
    target_object: ObjectDB,
    template: ChallengeTemplate,
    approach: ChallengeApproach,
    app: Application,
    source: CapabilitySource,
    cap_prereq_cache: dict[int, PrerequisiteEvaluation | None],
) -> AvailableAction | None:
    """Build the synthesized AvailableAction for one (object, approach, source), or None.

    Mirrors ``_build_action_for_source`` (same effect-requirement/prerequisite/
    difficulty evaluation) but has no ChallengeInstance yet — dispatch mints one
    via ``instantiate_challenge(template, location, target_object)`` (Task 4).
    """
    if not _source_meets_effect_requirements(app, approach, source):
        return None

    reasons: list[str] = []
    prereq_met = _evaluate_prerequisites(
        character,
        target_object,
        location,
        app,
        source,
        cap_prereq_cache,
        reasons,
    )

    override_template = approach.action_template  # may be None (null FK)
    if override_template is not None:
        resolved_check_type = override_template.check_type
        resolved_action_template = override_template
    else:
        resolved_check_type = approach.check_type
        resolved_action_template = None

    return AvailableAction(
        application_id=app.id,
        application_name=app.name,
        capability_source=source,
        challenge_instance_id=None,
        challenge_name=template.name,
        approach_id=approach.id,
        check_type_name=approach.check_type.name,
        display_name=approach.display_name or app.name,
        custom_description=approach.custom_description,
        prerequisite_met=prereq_met,
        prerequisite_reasons=reasons,
        resolved_check_type=resolved_check_type,
        resolved_action_template=resolved_action_template,
        # No ChallengeInstance yet — dispatch mints one from the fields below.
        resolved_challenge_instance=None,
        resolved_challenge_approach=approach,
        target_object=target_object,
        resolved_default_template=template,
    )


def _evaluate_prerequisites(  # noqa: PLR0913
    character: ObjectDB,
    target_object: ObjectDB,
    location: ObjectDB,
    app: Application,
    source: CapabilitySource,
    cap_prereq_cache: dict[int, PrerequisiteEvaluation | None],
    reasons: list[str],
) -> bool:
    """Evaluate capability-level and source-level prerequisites.

    Returns True if all prerequisites are met. Appends failure reasons.
    Uses cap_prereq_cache to avoid re-evaluating the same capability prerequisite.
    ``cap_prereq_cache`` must be scoped to a single ``target_object``/``location``
    pair (capability-level prerequisites evaluate against the real target, so a
    cache shared across different targets would be incorrect) — callers with
    a fixed ``ci`` (one target per challenge) or a fixed bare object (one target
    per outer loop iteration) already satisfy this.

    Note: source-level prerequisites each trigger an ObjectProperty query.
    For future optimization, consider bulk-fetching ObjectProperty records
    for all relevant entities upfront.
    """
    all_met = True

    # Capability-level prerequisite (shared across all sources of this capability)
    cap_id = app.capability_id
    if cap_id not in cap_prereq_cache:
        cap_prereq = app.capability.prerequisite
        if cap_prereq is not None:
            cap_prereq_cache[cap_id] = cap_prereq.evaluate(
                character,
                target_object,
                location,
            )
        else:
            cap_prereq_cache[cap_id] = None

    cap_result = cap_prereq_cache[cap_id]
    if cap_result is not None and not cap_result.met:
        reasons.append(cap_result.reason)
        all_met = False

    # Source-level prerequisite (specific to this technique grant)
    if source.prerequisite is not None:
        src_result = source.prerequisite.evaluate(
            character,
            target_object,
            location,
        )
        if not src_result.met:
            reasons.append(src_result.reason)
            all_met = False

    return all_met


def source_carries_required_mark(source: CapabilitySource, app: Application) -> bool:
    """Whether ``source`` carries the effect property ``app`` needs (or it needs none)."""
    return (
        not app.required_effect_property_id
        or app.required_effect_property_id in source.effect_property_ids
    )


def source_matches_application(source: CapabilitySource, app: Application) -> bool:
    """Whether ``source`` reaches ``app`` (#5066): the same capability, held above the
    capability's innate baseline (a source's value is what it adds on top of it), and
    carrying the effect property the application needs, if any.

    The one test movement, dodging and challenge approaches share; a technique's effect
    properties are its own marks, a condition's its template's and stage's, and trained
    ability, species and distinctions carry none.
    """
    return (
        source.capability_id == app.capability_id
        and source.value > 0
        and source_carries_required_mark(source, app)
    )


def _source_meets_effect_requirements(
    app: Application,
    approach: ChallengeApproach,
    source: CapabilitySource,
) -> bool:
    """Check if a source meets the effect property requirements of app and approach."""
    if not source_carries_required_mark(source, app):
        return False

    if (
        approach.required_effect_property_id
        and approach.required_effect_property_id not in source.effect_property_ids
    ):
        return False

    return True


@dataclass(frozen=True)
class ChallengeCardLoads:
    """The lookups the cards of one listing share (:func:`load_challenge_cards`).

    ``rows`` holds each approach's consequence rows by approach id, ``hidden_ids`` is
    ``hidden_consequence_ids`` over all of them, ``gate_rows`` the consequences of a gated
    action template's gates by approach id, and ``value_table`` is what each modifier
    size is worth. ``extra_modifiers`` is the points the listing's caller will add to the
    roll, so each card reads them too. ``skill_terms`` (by capability source) and
    ``base_breakdowns`` (the gathered modifiers by check type, scene and skill terms) are
    filled as the cards are built; both live and die with the listing.
    """

    value_table: ValueTable
    hidden_ids: frozenset[int]
    rows: dict[int, list[WeightedConsequence]]
    # Character pk to ``killing_consequence_ids`` over every row, filled by their first card.
    killing_ids: dict[int, frozenset[int]] = field(default_factory=dict)
    gate_rows: dict[int, list[WeightedConsequence]] = field(default_factory=dict)
    extra_modifiers: int = 0
    skill_terms: dict[tuple[str, int], tuple[ExtraTraitTerm, ...]] = field(default_factory=dict)
    base_breakdowns: dict[BreakdownKey, CheckModifierBreakdown] = field(default_factory=dict)


def load_challenge_cards(
    pairs: Sequence[tuple[ChallengeApproach, ChallengeTemplate]],
    *,
    extra_modifiers: int = 0,
) -> ChallengeCardLoads:
    """The shared loads for the cards of ``pairs`` (each approach with its template).

    One read of the value table, one of each kind of consequence row however many
    approaches share a template, one of each consequence pool and one hidden-outcome read
    over every row.
    """
    from actions.services import gate_consequences  # noqa: PLC0415
    from world.mechanics.challenge_resolution import challenge_rows_by_approach  # noqa: PLC0415

    unique = {approach.pk: (approach, template) for approach, template in pairs}
    rows = challenge_rows_by_approach(
        [pair for pair in unique.values() if pair[0].action_template is None]
    )
    pools: dict[int | None, list[WeightedConsequence]] = {}
    gates: dict[int, list[WeightedConsequence]] = {}
    gate_rows: dict[int, list[WeightedConsequence]] = {}
    for approach, _template in unique.values():
        action_template = approach.action_template
        if action_template is None:
            continue
        pool_id = action_template.consequence_pool_id
        if pool_id not in pools:
            pools[pool_id] = pool_rows(action_template.consequence_pool)
        rows[approach.pk] = pools[pool_id]
        if action_template.pk not in gates:
            gates[action_template.pk] = gate_consequences(action_template)
        gate_rows[approach.pk] = gates[action_template.pk]
    return ChallengeCardLoads(
        value_table=load_value_table(),
        hidden_ids=hidden_consequence_ids([row for rows_ in rows.values() for row in rows_]),
        rows=rows,
        gate_rows=gate_rows,
        extra_modifiers=extra_modifiers,
    )


def attach_check_cards(
    character: ObjectDB,
    actions: Sequence[AvailableAction],
    location: ObjectDB,
    *,
    extra_modifiers: int = 0,
) -> None:
    """Fill ``check_card`` on each of ``actions`` whose prerequisite is met.

    ``location`` is the place the actions were listed at: a bare-object action has no
    challenge instance yet, so its card reads that place. An action whose prerequisite is
    not met gets no card and nothing is read for it. An IMPOSSIBLE grade stays listed with
    its card (#4593, #4551 decision 6): the player sees the approach and why it is hopeless.
    """
    carded: list[tuple[AvailableAction, ChallengeApproach, ChallengeTemplate]] = []
    for action in actions:
        approach = action.resolved_challenge_approach
        if not action.prerequisite_met or approach is None:
            continue
        instance = action.resolved_challenge_instance
        template = instance.template if instance is not None else action.resolved_default_template
        if template is not None:
            carded.append((action, approach, template))
    if not carded:
        return
    # One read of the baseline and tier rows for every card's difficulty (#5093).
    tables = load_difficulty_tables()
    loads = load_challenge_cards(
        [(approach, template) for _action, approach, template in carded],
        extra_modifiers=extra_modifiers,
    )
    for action, approach, template in carded:
        instance = action.resolved_challenge_instance
        # severity_points, not template.severity_level (#2865): a GM who placed this
        # instance may have shifted it one band, and the card is read before committing.
        points = (
            instance.severity_points(tables)
            if instance is not None
            else difficulty_points(template.severity_level, tables)
        )
        action.check_card = describe_challenge_check(
            character,
            approach,
            template,
            points,
            action.capability_source,
            instance,
            location=location,
            loads=loads,
        )


def _roll_check_type(approach: ChallengeApproach) -> CheckType:
    """The check an approach is rolled on: its action template's, else its own."""
    action_template = approach.action_template
    return action_template.check_type if action_template is not None else approach.check_type


def _approach_rows(
    approach: ChallengeApproach, template: ChallengeTemplate
) -> list[WeightedConsequence]:
    """The consequence rows an approach's roll can land on.

    An approach with an action template draws from its consequence pool; any other reads
    ``challenge_rows(approach, template)``.
    """
    from world.mechanics.challenge_resolution import challenge_rows  # noqa: PLC0415

    action_template = approach.action_template
    if action_template is not None:
        return pool_rows(action_template.consequence_pool)
    return challenge_rows(approach, template)


def describe_challenge_check(  # noqa: PLR0913 - the roll's inputs, as the roll takes them
    character: ObjectDB,
    approach: ChallengeApproach,
    template: ChallengeTemplate,
    points: int,
    capability_source: CapabilitySource,
    instance: ChallengeInstance | None = None,
    *,
    location: ObjectDB | None = None,
    extra_modifiers: int = 0,
    loads: ChallengeCardLoads | None = None,
) -> CheckCard:
    """The check card for a challenge approach, read on the chart its roll will be read on.

    Takes the inputs ``resolve_challenge`` takes: the modifiers gathered by
    ``_gather_challenge_modifiers`` (read at the active scene of ``instance``'s location,
    else of ``location``, else of the character's own), the caller's own ``extra_modifiers``
    (the points a reaction passes ``resolve_challenge``), and the source's skill terms. An
    approach with an action template is rolled on that template's check type, drawing from its
    consequence pool, so the card reads those; any other approach reads its own check type and
    ``challenge_rows(approach, template)``. Gathering reads only; no condition is spent and
    nothing is announced.

    A caller listing several cards passes one ``loads`` (:func:`load_challenge_cards` over
    every approach it lists), whose ``extra_modifiers`` replace this call's; without it the
    lookups are read here.
    """
    from actions.services import gate_consequences  # noqa: PLC0415
    from world.mechanics.challenge_resolution import (  # noqa: PLC0415
        _gather_challenge_modifiers,
        capability_skill_terms,
    )
    from world.mechanics.technique_casts import cast_link_points  # noqa: PLC0415

    check_type = _roll_check_type(approach)
    if loads is None:
        rows = _approach_rows(approach, template)
        action_template = approach.action_template
        earlier_rows = gate_consequences(action_template) if action_template is not None else []
        extra_traits = capability_skill_terms(character, capability_source)
    else:
        rows = loads.rows[approach.pk]
        earlier_rows = loads.gate_rows.get(approach.pk, [])
        extra_modifiers = loads.extra_modifiers
        source_key = (capability_source.source_type, capability_source.source_id)
        if source_key not in loads.skill_terms:
            loads.skill_terms[source_key] = capability_skill_terms(character, capability_source)
        extra_traits = loads.skill_terms[source_key]
    if instance is None:
        # Unsaved: the gather reads only the location a minted instance would hold.
        instance = ChallengeInstance(location=location or character.location)
    breakdown = _gather_challenge_modifiers(
        character,
        check_type,
        instance,
        extra_traits=extra_traits,
        bases=loads.base_breakdowns if loads is not None else None,
    )
    if capability_source.source_type == CapabilitySourceType.TECHNIQUE:
        # A cast's value is weighed by the check's authored links, as the roll weighs it.
        extra_modifiers += cast_link_points(
            check_type, capability_source.capability_id, capability_source.value
        )
    killing_ids = None
    if loads is not None:
        killing_ids = loads.killing_ids.get(character.pk)
        if killing_ids is None:
            listed = [*loads.rows.values(), *loads.gate_rows.values()]
            # A challenge always has its object as the target.
            killing_ids = killing_consequence_ids(
                character, [row for group in listed for row in group], has_target=True
            )
            loads.killing_ids[character.pk] = killing_ids
    return describe_check(
        character,
        check_type,
        points,
        rows,
        killing_ids=killing_ids,
        has_target=True,
        extra_modifiers=extra_modifiers,
        breakdown=breakdown,
        extra_traits=extra_traits,
        value_table=loads.value_table if loads is not None else None,
        hidden_ids=loads.hidden_ids if loads is not None else None,
        earlier_rows=earlier_rows,
    )


# =============================================================================
# Engagement Lifecycle
# =============================================================================


def begin_engagement(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    engagement_type: str,
    *,
    source: object,
) -> CharacterEngagement:
    """Ensure the character has an engagement; create one if none exists.

    Looks up by character only (the OneToOne makes any narrower get_or_create
    raise IntegrityError). An existing engagement of ANY type is returned
    unchanged — a character already in stakes (challenge/mission) is not
    re-engaged by combat. ``source`` must be a saved Django model instance
    (it must have a valid ``.pk``).
    """
    from django.contrib.contenttypes.models import ContentType  # noqa: PLC0415

    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415

    engagement, _ = CharacterEngagement.objects.get_or_create(
        character=character.sheet_data,
        defaults={
            "engagement_type": engagement_type,
            "source_content_type": ContentType.objects.get_for_model(source),
            "source_id": source.pk,
        },
    )
    return engagement


def end_engagement(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    engagement_type: str,
    *,
    source: object,
) -> None:
    """Delete the character's engagement iff it matches type AND source.

    Deleting the engagement discards its transient process modifiers
    (intensity/control) by design. No-op when no matching row exists.
    """
    from django.contrib.contenttypes.models import ContentType  # noqa: PLC0415

    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415

    CharacterEngagement.objects.filter(
        character_id=character.pk,
        engagement_type=engagement_type,
        source_content_type=ContentType.objects.get_for_model(source),
        source_id=source.pk,
    ).delete()


def property_damage_bonus(target: ObjectDB | None, damage_type: DamageType | None) -> int:
    """Sum PropertyDamageModifier.modifier_value for target's active Properties.

    A property counts however the target has it: stored, tagged on its persona or granted by
    an active condition (``world.mechanics.property_reader``).

    Matches rows keyed on the specific damage_type plus rows with a null
    damage_type (applies to all types). Returns 0 when target carries no
    matching Property (may be negative when a modifier reduces damage). An opponent with no
    game object (a boss phase's) carries none.
    """
    if target is None:
        return 0
    property_ids = list(read_properties([target])[target.pk])
    if not property_ids:
        return 0
    modifiers = PropertyDamageModifier.objects.filter(property_id__in=property_ids).filter(
        Q(damage_type=damage_type) | Q(damage_type__isnull=True)
    )
    return sum(m.modifier_value for m in modifiers)


def volatile_object_property(target: ObjectDB) -> ObjectProperty | None:
    """Return the ``ObjectProperty`` making *target* volatile (detonatable), or None.

    An object is volatile when it carries an ``ObjectProperty`` whose ``property``
    has a ``PropertyDetonation`` row (#2210 — combat redirect resolution). Returns
    the first matching row (an object is expected to carry at most one detonatable
    property in practice; no ordering guarantee beyond pk if more than one exists).
    """
    return (
        ObjectProperty.objects.filter(object=target, property__detonation__isnull=False)
        .select_related("property__detonation__consequence_pool")
        .first()
    )


def stage_property(target: ObjectDB, property_: Property, value: int = 1) -> ObjectProperty:
    """GM improv: attach or refresh a Property on ``target`` (#2503).

    Mirrors ``actions.effects.effect_handlers._add_property``'s upsert convention
    (``update_or_create`` keyed on ``object``+``property``) as a directly-callable
    service — a GM narrating "this door looks locked" outside any authored
    consequence chain. Idempotent: re-staging the same property on the same
    target updates its value rather than duplicating the row.
    """
    obj_prop, _ = ObjectProperty.objects.update_or_create(
        object=target,
        property=property_,
        defaults={"value": value},
    )
    return obj_prop


def ensure_aspect_target(aspect: Aspect) -> ModifierTarget | None:
    """The aspect-category ``ModifierTarget`` an Aspect's bonuses land on, made if missing (#4827).

    A distinction's ``+10 diplomacy`` is a modifier on every check that weights Diplomacy
    (the modifier seam's ASPECT block), and an effect can only name a ``ModifierTarget``,
    so each Aspect row needs one with ``target_aspect`` set. The Aspect admin's save and
    the seed call this. Idempotent. Named the way the paste spells an effect (lowercase,
    spaces to underscores); a target of that name in another category is left alone and
    ``None`` is returned, since two categories sharing a name would make the paste refuse
    it, so staff resolve that by hand.
    """
    try:
        existing = aspect.modifier_target
    except ObjectDoesNotExist:
        existing = None
    if existing is not None:
        return existing
    name = aspect.name.lower().replace(" ", "_")
    same_name = ModifierTarget.objects.filter(name__iexact=name).first()
    if same_name is not None:
        if same_name.category.name != ASPECT_CATEGORY_NAME or same_name.target_aspect_id:
            return None
        same_name.target_aspect = aspect
        same_name.save()
        return same_name
    category, _ = ModifierCategory.objects.get_or_create(
        name=ASPECT_CATEGORY_NAME,
        defaults={
            "description": (
                "An Aspect: a bonus here reaches every check that weights the Aspect, "
                "scaled by the check's aspect weight."
            )
        },
    )
    return ModifierTarget.objects.create(
        name=name,
        category=category,
        target_aspect=aspect,
        description=f"Bonuses and penalties on every check that weights {aspect.name}.",
    )


def _skill_target_name(skill_name: str) -> str:
    """The name a skill's bonus row takes: the way the paste spells an effect."""
    return skill_name.lower().replace(" ", "_")


def _skill_target_description(skill_name: str) -> str:
    return f"Bonuses and penalties to the {skill_name} skill."


def ensure_skill_target(trait: Trait) -> ModifierTarget | None:
    """The stat-category ``ModifierTarget`` a skill's bonuses land on, created if missing (#4820).

    A skill rolls a bonus only through a target whose ``target_trait`` is its trait
    (``TraitHandler.get_trait_modifier``); production had one for every stat and none
    for any skill, so ``+10 sailing`` was refused by the paste and would have reached no
    roll if authored by hand. The Skill admin's save and the Distinction Builder's paste
    call this, so a new skill takes a bonus the first time a card names it. Idempotent.

    The target is named the way the paste spells an effect (lowercase, spaces to
    underscores). A target of that name in another category (the ``stealth`` roll
    modifier that predates the Stealth skill) is left alone and ``None`` is returned:
    two categories sharing a name would make the paste refuse the name, so staff
    retarget that row by hand instead.
    """
    existing = ModifierTarget.get_for_trait(trait)
    if existing is not None:
        return existing
    name = _skill_target_name(trait.name)
    same_name = ModifierTarget.objects.filter(name__iexact=name).first()
    if same_name is not None:
        if same_name.category.name != STAT_CATEGORY_NAME or same_name.target_trait_id:
            return None
        same_name.target_trait = trait
        same_name.save()
        return same_name
    category, _ = ModifierCategory.objects.get_or_create(
        name=STAT_CATEGORY_NAME,
        defaults={"description": "A character's stats and skills, read by rolls and the sheet."},
    )
    return ModifierTarget.objects.create(
        name=name,
        category=category,
        target_trait=trait,
        description=_skill_target_description(trait.name),
    )


def rename_skill_target(skill: Trait, old_name: str) -> ModifierTarget | None:
    """Give a renamed skill's bonus row the skill's new name (#5669).

    A crafter reads the row's name when they work the skill into a piece. Only a row that
    still has the automatic name of ``old_name`` changes, and its automatic description with
    it; one staff named is left alone. Returns the row when another row already has the new
    name, because two of one name would make the paste refuse it, and ``None`` otherwise.
    """
    target = ModifierTarget.get_for_trait(skill)
    if target is None or target.name.casefold() != _skill_target_name(old_name):
        return None
    name = _skill_target_name(skill.name)
    if ModifierTarget.objects.filter(name__iexact=name).exclude(pk=target.pk).exists():
        return target
    target.name = name
    if target.description == _skill_target_description(old_name):
        target.description = _skill_target_description(skill.name)
    target.save()
    return None


def trait_modifiers_for_sheet(
    character_sheet: CharacterSheet, traits: Iterable[Trait], *, lasting_only: bool = False
) -> dict[int, int]:
    """``trait.pk`` to the modifier a roll on that stat or skill gets, for the sheet.

    Built for skills (#4820); the sheet's stats read it too (#4730). Picks the traits
    worth pricing from every source ``get_trait_modifier`` reads: the sheet's
    ``CharacterModifier`` rows on any of their targets, the active conditions' effects on
    them (three queries whatever the trait count), and the equipment the roll counts, a
    worn crafted piece or the equipment walk (facet, covenant-role, mantle and motif
    passives), read per target from the character's cached equipment and thread handlers.
    Each picked trait then reads ``TraitHandler.get_trait_modifier`` (character, equipment
    and condition contributions, tapered in the stat lane), so the sheet and the roll
    agree. A trait with no source is left out and shows its stored value. ``lasting_only``
    counts only the sheet's own ``CharacterModifier`` rows, nothing worn and no condition
    (#5403, a roster page while the face is covered).
    """
    from world.conditions.models import ConditionModifierEffect  # noqa: PLC0415
    from world.conditions.services import get_active_conditions  # noqa: PLC0415

    by_target: dict[int, Trait] = {}
    targets: dict[int, ModifierTarget] = {}
    for trait in traits:
        target = ModifierTarget.get_for_trait(trait)
        if target is not None:
            by_target[target.pk] = trait
            targets[target.pk] = target
    character = character_sheet.character
    if not by_target or character is None:
        return {}
    hit = set(
        CharacterModifier.objects.filter(
            character=character_sheet, target_id__in=by_target
        ).values_list("target_id", flat=True)
    )
    active = [] if lasting_only else list(get_active_conditions(character))
    if active:
        hit.update(
            ConditionModifierEffect.objects.filter(
                Q(condition__in=[row.condition_id for row in active])
                | Q(stage__in=[row.current_stage_id for row in active if row.current_stage_id]),
                modifier_target_id__in=by_target,
            ).values_list("modifier_target_id", flat=True)
        )
    for target_id, target in targets.items():
        if lasting_only or target_id in hit:
            continue
        if equipment_walk_parts(character_sheet, target).total or _crafted_pieces_on(
            character_sheet, target
        ):
            hit.add(target_id)
    handler = character.traits
    return {
        by_target[target_id].pk: handler.get_trait_modifier(
            by_target[target_id], lasting_only=lasting_only
        )
        for target_id in hit
    }


def _crafted_pieces_on(character_sheet: CharacterSheet, target: ModifierTarget) -> bool:
    """Whether a worn crafted piece carries a modifier for ``target`` (#4820).

    The guard mirrors ``modifier_target_contributions``: a character without the
    equipped-items handler (a raw ObjectDB fixture) wears nothing.
    """
    character = character_sheet.character
    if character is None:
        return False
    try:
        return bool(character.equipped_items.crafted_modifier_by_piece(target))
    except AttributeError:
        return False


def prerequisites_met(prereqs: Iterable[Prerequisite], caster: ObjectDB, target: ObjectDB) -> bool:
    """True if target satisfies every one of prereqs (all() semantics; empty = True).

    Shared by both cast paths' target-prerequisite checks (#1793 second-pass dedup):
    magic's non-combat ``_target_meets_prerequisites``/``_check_target_prerequisites``
    and combat's ``_check_combat_target_prerequisites``/
    ``_filter_by_target_prerequisites`` (all in ``world/magic/services/targeting.py``
    / ``world/combat/services.py`` respectively). For a SELF-relationship caller,
    pass ``caster`` as both ``caster`` and ``target``.
    """
    return all(prereq.evaluate(caster, target, target.location).met for prereq in prereqs)
