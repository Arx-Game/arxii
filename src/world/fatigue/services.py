"""
Fatigue system service functions.

Handles capacity calculation, zone detection, penalty lookup, fatigue application,
collapse checks, and rest mechanics.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction

from world.action_points.models import ActionPointPool
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierLane
from world.checks.gm_words import gm_word_difficulty
from world.checks.models import CheckCategory, CheckType, CheckTypeTrait
from world.checks.modifier_values import load_baselines
from world.checks.services import difficulty_step_points, perform_check_with_modifiers
from world.fatigue.constants import (
    COLLAPSE_RISK_ZONES,
    EFFORT_COST_MULTIPLIER,
    ENDURANCE_BUILD_UP_FROM_PERCENT,
    ENDURANCE_TENTHS_PER_PERCENT,
    EXHAUSTION_DAMAGE_TYPE_NAME,
    FATIGUE_ENDURANCE_STAT,
    MIN_FATIGUE_COST,
    REST_AP_COST,
    STRAIN_TENTHS_PER_POINT,
    ZONE_PENALTIES,
    ZONE_THRESHOLDS,
    ActionCategory,
    FatigueZone,
)
from world.fatigue.models import FatigueConfig, FatiguePool
from world.fatigue.types import FatigueCollapseResult, RestResult
from world.mechanics.constants import FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME
from world.mechanics.levers import lever_total, scale_by_percent
from world.scenes.action_constants import DifficultyChoice
from world.scenes.level_services import level_for_character_scene
from world.traits.constants import PrimaryStat, whole_stat_points
from world.traits.services import ensure_stat_trait

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.conditions.models import DamageType


def get_or_create_fatigue_pool(character_sheet: CharacterSheet) -> FatiguePool:
    """Get or create a FatiguePool for a character sheet."""
    pool, _ = FatiguePool.objects.get_or_create(character_sheet=character_sheet)
    return pool


def _get_stat_points(character_sheet: CharacterSheet, stat_name: str) -> int:
    """A stat's whole stat points (stored value // 10) from the trait handler.

    Capacity constants are tuned per 10 points of a stat (#5091: an internal
    step, not a display scale; the sheet shows the stored value).
    """
    return whole_stat_points(character_sheet.character.traits.get_trait_value(stat_name))


def get_fatigue_capacity(
    character_sheet: CharacterSheet,
    category: str,
    *,
    well_rested: bool | None = None,
) -> int:
    """Calculate max fatigue capacity for a category.

    Formula, like health (stat terms plus a per-level row, #5093):
    endurance_stat * stat_multiplier + willpower * willpower_multiplier
    + the FATIGUE_LEVEL_BONUS lane's baseline at the character's level.
    The multipliers are the ``FatigueConfig`` row. If well_rested: multiply by the row's
    well-rested percent (150 = 1.5x, rounded down).

    Args:
        character_sheet: The character's sheet.
        category: ActionCategory value (physical/social/mental).
        well_rested: Optional pre-resolved well_rested flag. Pass it when the
            caller already has the FatiguePool loaded (e.g. via a prefetch) to
            avoid an extra ``get_or_create_fatigue_pool`` query. When ``None``
            (default) the pool is fetched/created and its flag is read.

    Returns:
        Integer fatigue capacity.
    """
    return get_fatigue_capacities(character_sheet, (category,), well_rested=well_rested)[category]


def get_fatigue_capacities(
    character_sheet: CharacterSheet,
    categories: Iterable[str] = tuple(FATIGUE_ENDURANCE_STAT),
    *,
    well_rested: bool | None = None,
) -> dict[str, int]:
    """Max fatigue capacity for each of ``categories``, reading the shared terms once.

    The ``FatigueConfig`` row, the character's level bonus and the well-rested flag are the
    same for every category, so a caller that needs several (a status block, a serializer)
    asks for them together instead of paying for each lookup per category. See
    ``get_fatigue_capacity`` for the formula and ``well_rested``.
    """
    config = FatigueConfig.get_singleton()
    level_bonus = _level_bonus(character_sheet)
    willpower_value = _get_stat_points(character_sheet, PrimaryStat.WILLPOWER.value)
    if well_rested is None:
        well_rested = get_or_create_fatigue_pool(character_sheet).well_rested

    capacities: dict[str, int] = {}
    for category in categories:
        endurance_value = _get_stat_points(character_sheet, FATIGUE_ENDURANCE_STAT[category])
        base_capacity = (
            endurance_value * config.stat_multiplier
            + willpower_value * config.willpower_multiplier
            + level_bonus
        )
        if well_rested:
            base_capacity = base_capacity * config.well_rested_percent // 100
        capacities[category] = base_capacity
    return capacities


def _level_bonus(character_sheet: CharacterSheet) -> int:
    """The capacity a character's level adds: the FATIGUE_LEVEL_BONUS lane's baseline (#5093).

    Read at the character's effective combat level, the level health reads. 0 when staff have
    authored no rows for the lane (a bonus nobody wrote adds nothing) or the level is below
    the lane's first row.
    """
    from world.covenants.mentorship import effective_combat_level  # noqa: PLC0415

    table = load_baselines(ModifierLane.FATIGUE_LEVEL_BONUS)
    if not table.levels:
        return 0
    level = effective_combat_level(character_sheet)
    if level < table.levels[0]:
        return 0
    return table.baseline(level)


def get_fatigue_percentage(character_sheet: CharacterSheet, category: str) -> float:
    """Return current fatigue as a percentage of capacity.

    Args:
        character_sheet: The character's sheet.
        category: ActionCategory value.

    Returns:
        Percentage (0.0 to potentially >100.0 if over capacity).
    """
    capacity = get_fatigue_capacity(character_sheet, category)
    pool = get_or_create_fatigue_pool(character_sheet)
    current = pool.get_current(category)

    if capacity <= 0:
        return 100.0 if current > 0 else 0.0

    return (current / capacity) * 100


def _fatigue_percentage(current: int, capacity: int) -> float:
    """Fill percentage, treating a zero capacity as full when anything is spent."""
    if capacity > 0:
        return current / capacity * 100
    return 100.0 if current > 0 else 0.0


def _zone_from_percentage(percentage: float) -> str:
    """Return the FatigueZone for a given fatigue percentage.

    Args:
        percentage: Fatigue as a percentage of capacity.

    Returns:
        FatigueZone value string.
    """
    for zone, _low, high in ZONE_THRESHOLDS:
        if high is None:
            return zone
        if percentage < high:
            return zone

    return FatigueZone.EXHAUSTED


def get_fatigue_zone_readonly(character_sheet: CharacterSheet, category: str) -> str:
    """Read a zone without materializing the default fatigue pool."""
    if category not in FatiguePool.VALID_CATEGORIES:
        message = f"Invalid fatigue category: {category!r}"
        raise ValueError(message)
    pool = FatiguePool.objects.filter(character_sheet=character_sheet).first()
    current = 0 if pool is None else pool.get_current(category)
    well_rested = False if pool is None else pool.well_rested
    capacity = get_fatigue_capacity(character_sheet, category, well_rested=well_rested)
    return _zone_from_percentage(_fatigue_percentage(current, capacity))


def get_fatigue_zone(character_sheet: CharacterSheet, category: str) -> str:
    """Return the FatigueZone based on current fatigue percentage.

    Args:
        character_sheet: The character's sheet.
        category: ActionCategory value.

    Returns:
        FatigueZone value string.
    """
    percentage = get_fatigue_percentage(character_sheet, category)
    return _zone_from_percentage(percentage)


def get_fatigue_penalty(character_sheet: CharacterSheet, category: str) -> int:
    """Return the check penalty for the current fatigue zone.

    Args:
        character_sheet: The character's sheet.
        category: ActionCategory value.

    Returns:
        Negative integer penalty (0 for FRESH).
    """
    zone = get_fatigue_zone(character_sheet, category)
    return ZONE_PENALTIES[zone]


def fatigue_cost_for(character_sheet: CharacterSheet, base_cost: int, effort_level: str) -> int:
    """What ``base_cost`` actually costs this character at ``effort_level``.

    ``base_cost`` times the effort multiplier, at least ``MIN_FATIGUE_COST``, then scaled by
    the character's fatigue-cost lever (#4394: a Tireless row's ``-10 fatigue_cost`` pays 9 of
    10; the floor holds, an action is never free). ``apply_fatigue`` charges exactly this, and
    a caller that must know the cost before charging it (a gain that shrinks to what its payer
    can still pay, #5327) reads it here so the lever applies once.
    """
    multiplier = EFFORT_COST_MULTIPLIER[effort_level]
    actual_cost = max(MIN_FATIGUE_COST, int(base_cost * multiplier))
    return scale_by_percent(
        actual_cost,
        lever_total(character_sheet, FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME),
        floor=MIN_FATIGUE_COST,
    )


def fatigue_room(character_sheet: CharacterSheet, category: str) -> int | None:
    """How much fatigue a gain can still add to this pool without reaching Exhausted (#5327).

    Capacity minus current fatigue minus 1, never below 0: the Exhausted zone starts at 100
    percent of capacity, and a gain someone else causes must never push them into it. None
    when the character's capacity is 0 (stats not set up): there is no ceiling to keep under,
    as ``apply_technique_fatigue`` skips its collapse check then.
    """
    capacity = get_fatigue_capacity(character_sheet, category)
    if capacity <= 0:
        return None
    current = get_or_create_fatigue_pool(character_sheet).get_current(category)
    return max(0, capacity - current - 1)


def add_fatigue_points(character_sheet: CharacterSheet, category: str, points: int) -> None:
    """Add ``points`` of fatigue to one pool as they stand, with no cost scaling."""
    pool = get_or_create_fatigue_pool(character_sheet)
    pool.set_current(category, pool.get_current(category) + points)
    pool.save()


def apply_fatigue(
    character_sheet: CharacterSheet,
    category: str,
    base_cost: int,
    effort_level: str,
) -> int:
    """Add fatigue to the pool.

    Calculates actual cost from base_cost * effort multiplier (``fatigue_cost_for``). Fatigue
    can exceed capacity (no cap).

    Args:
        character_sheet: The character's sheet.
        category: ActionCategory value.
        base_cost: Base fatigue cost of the action.
        effort_level: EffortLevel value.

    Returns:
        The actual fatigue cost applied.
    """
    actual_cost = fatigue_cost_for(character_sheet, base_cost, effort_level)
    add_fatigue_points(character_sheet, category, actual_cost)
    return actual_cost


def recover_fatigue(character_sheet: CharacterSheet, category: str, amount: int) -> int:
    """Reduce one fatigue pool by up to *amount*, floored at zero (#2852).

    The partial-recovery seam food and drink restore through — before this,
    fatigue only went up (``apply_fatigue``) or all the way to zero at dawn
    (``reset_fatigue``). Returns the amount actually recovered.
    """
    if amount <= 0:
        return 0
    pool = get_or_create_fatigue_pool(character_sheet)
    current = pool.get_current(category)
    recovered = min(current, amount)
    if recovered <= 0:
        return 0
    pool.set_current(category, current - recovered)
    pool.save()
    return recovered


_TECHNIQUE_COLLAPSE_ZONES = {FatigueZone.OVEREXERTED, FatigueZone.EXHAUSTED}
_DEFAULT_BASE_RATIO = 25
_DEFAULT_STRAIN_RATIO = 50


def apply_technique_fatigue(
    character_sheet: CharacterSheet,
    category: str,
    effective_anima_cost: int,
    strain_commitment: int,
    *,
    immune_to_fatigue_collapse: bool = False,
) -> int:
    """Accrue fatigue from a technique cast and conditionally check collapse.

    Fatigue = (base_portion * base_ratio + strain_portion * strain_ratio) // 100.
    base_portion = max(effective_anima_cost - strain_commitment, 0).
    strain_portion = max(strain_commitment, 0).
    Ratios are read from StrainConfig (pk=1); falls back to 25/50 if absent.

    Returns:
        Fatigue points applied (0 if effective_anima_cost == 0).
    """
    if effective_anima_cost <= 0:
        return 0

    from world.combat.models import StrainConfig  # noqa: PLC0415

    config = StrainConfig.objects.filter(pk=1).first()
    base_ratio = config.base_anima_fatigue_ratio if config else _DEFAULT_BASE_RATIO
    strain_ratio = config.strain_anima_fatigue_ratio if config else _DEFAULT_STRAIN_RATIO

    base_portion = max(effective_anima_cost - strain_commitment, 0)
    strain_portion = max(strain_commitment, 0)
    amount = (base_portion * base_ratio + strain_portion * strain_ratio) // 100

    pool = get_or_create_fatigue_pool(character_sheet)
    pool.set_current(category, pool.get_current(category) + amount)
    pool.save()

    if amount == 0 or immune_to_fatigue_collapse:
        return amount

    # Skip collapse check when capacity is unconfigured (no stats set up).
    if get_fatigue_capacity(character_sheet, category) <= 0:
        return amount

    zone = get_fatigue_zone(character_sheet, category)
    if zone not in _TECHNIQUE_COLLAPSE_ZONES:
        return amount

    resolve_fatigue_collapse(character_sheet, category)

    return amount


def resolve_fatigue_collapse(
    character_sheet: CharacterSheet,
    category: str,
) -> FatigueCollapseResult:
    """Run the fatigue collapse sequence for one category and apply strain damage.

    Shared by the technique-cast path (apply_technique_fatigue), the action
    pipeline (_execute_action_with_fatigue), and the round-resolution trigger so
    the endurance -> power-through -> health-damage sequence lives in one place.

    The caller is responsible for the *gate* (zone or effort) that decides whether
    collapse risk applies; this assumes risk applies and rolls it. On a failed
    endurance check the strain computed by attempt_power_through is applied to
    health via apply_exhaustion_damage regardless of the power-through outcome.

    #2290: when the character is dreamside (Sleeping/Unconscious) and the
    collapsing category is mental, the collapse routes through the Dream Peril
    consequence pool instead of the standard exhaustion damage path.
    """
    if attempt_endurance_check(character_sheet, category):
        return FatigueCollapseResult(collapsed=False, powered_through=False, strain_damage=0)

    # Branch: if dreamside and mental fatigue, route to Dream Peril pool (#2290)
    if category == ActionCategory.MENTAL:  # noqa: STRING_LITERAL
        from world.vitals.services import perceives_dreamside  # noqa: PLC0415

        if perceives_dreamside(character_sheet):
            from world.dreams.peril import resolve_dream_peril_collapse  # noqa: PLC0415

            result = resolve_dream_peril_collapse(character_sheet)
            character = character_sheet.character
            if character is not None and result.message:
                character.msg(result.message)
            return FatigueCollapseResult(
                collapsed=result.died,
                powered_through=not result.died,
                strain_damage=0,
                outcome_label=result.outcome_label,
                message=result.message,
            )

    power_success, strain_damage = attempt_power_through(character_sheet, category)
    apply_exhaustion_damage(character_sheet, strain_damage)
    return FatigueCollapseResult(
        collapsed=not power_success,
        powered_through=power_success,
        strain_damage=strain_damage,
    )


def should_check_collapse(
    character_sheet: CharacterSheet,
    category: str,
    effort_level: str,
) -> bool:
    """Return True if a collapse check is needed.

    Collapse risk depends on effort level:
    - VERY_LOW / LOW: never collapses
    - MEDIUM: collapses only when EXHAUSTED (100%+)
    - HIGH / EXTREME: collapses when OVEREXERTED (81%+) or EXHAUSTED

    Args:
        character_sheet: The character's sheet.
        category: ActionCategory value.
        effort_level: EffortLevel value.

    Returns:
        True if collapse check should be made.
    """
    min_collapse_zone = COLLAPSE_RISK_ZONES.get(effort_level)
    if min_collapse_zone is None:
        return False

    zone = get_fatigue_zone(character_sheet, category)
    zone_order = [
        FatigueZone.FRESH,
        FatigueZone.STRAINED,
        FatigueZone.TIRED,
        FatigueZone.OVEREXERTED,
        FatigueZone.EXHAUSTED,
    ]
    return zone_order.index(zone) >= zone_order.index(min_collapse_zone)


def _ensure_endurance_check_type(category: str) -> CheckType:
    """Ensure the endurance CheckType exists for a fatigue category, creating if needed.

    Also ensures the underlying stat Trait (stamina/composure/stability) via
    `ensure_stat_trait` — a config prerequisite (#2724) may call this before the
    content load populates Trait fixtures. Without populated CheckRank/ResultChart
    data, checks default to success_level=0 (treated as failure).
    """
    endurance_stat_name = FATIGUE_ENDURANCE_STAT[category]
    check_name = f"fatigue_endurance_{category}"

    fatigue_category, _ = CheckCategory.objects.get_or_create(
        name="Fatigue",
        defaults={"description": "Fatigue resistance checks", "display_order": 99},
    )
    check_type, _ = CheckType.objects.get_or_create(
        name=check_name,
        category=fatigue_category,
        defaults={"description": f"Endurance check against {category} fatigue"},
    )
    # Unconditional (not gated on `created`) so a pre-existing (e.g. fixture-supplied)
    # bare CheckType still gets its trait attached (#2724); get_or_create's defaults let
    # an authored weight survive a re-run. As a config prerequisite this can run before
    # the content load populates the stat Trait fixtures, so the Trait itself is also
    # ensured here — never left to lazily self-heal at first gameplay use, which would
    # reinstate the undeclared-dependency bug #2724 exists to close.
    trait = ensure_stat_trait(endurance_stat_name)
    CheckTypeTrait.objects.get_or_create(
        check_type=check_type, trait=trait, defaults={"weight": Decimal("1.0")}
    )
    return check_type


def _ensure_willpower_check_type() -> CheckType:
    """Ensure the willpower power-through CheckType exists, creating if needed.

    Also ensures the underlying willpower Trait via `ensure_stat_trait` — a config
    prerequisite (#2724) may call this before the content load populates Trait
    fixtures. Without populated CheckRank/ResultChart data, checks default to
    success_level=0 (treated as failure).
    """
    fatigue_category, _ = CheckCategory.objects.get_or_create(
        name="Fatigue",
        defaults={"description": "Fatigue resistance checks", "display_order": 99},
    )
    check_type, _ = CheckType.objects.get_or_create(
        name="fatigue_willpower",
        category=fatigue_category,
        defaults={"description": "Willpower check to power through fatigue collapse"},
    )
    # Unconditional (not gated on `created`) so a pre-existing (e.g. fixture-supplied)
    # bare CheckType still gets its trait attached (#2724); get_or_create's defaults let
    # an authored weight survive a re-run. As a config prerequisite this can run before
    # the content load populates the willpower Trait fixture, so the Trait itself is
    # also ensured here — never left to lazily self-heal at first gameplay use, which
    # would reinstate the undeclared-dependency bug #2724 exists to close.
    trait = ensure_stat_trait(PrimaryStat.WILLPOWER.value)
    CheckTypeTrait.objects.get_or_create(
        check_type=check_type, trait=trait, defaults={"weight": Decimal("1.0")}
    )
    return check_type


def attempt_endurance_check(character_sheet: CharacterSheet, category: str) -> bool:
    """Endurance check against fatigue via the unified check system.

    Target difficulty is Normal at the scene's level (#5405), harder for each percent of
    fatigue past where Overexerted starts. All modifiers (spells, conditions,
    relationships, GM adjustments) apply automatically through the check pipeline. GMs
    can also trigger this check directly via the check system.

    Requires populated CheckRank and ResultChart fixture data. Without it,
    ``success_level`` defaults to 0 and the check always counts as failure.
    """
    check_type = _ensure_endurance_check_type(category)
    percentage = get_fatigue_percentage(character_sheet, category)

    level = level_for_character_scene(character_sheet.character)
    excess = max(0, int(percentage - ENDURANCE_BUILD_UP_FROM_PERCENT))
    target_difficulty = gm_word_difficulty(DifficultyChoice.NORMAL, level) + difficulty_step_points(
        ENDURANCE_TENTHS_PER_PERCENT * excess, level
    )

    result = perform_check_with_modifiers(
        character=character_sheet.character,
        check_type=check_type,
        target_difficulty=target_difficulty,
    )
    return result.success_level > 0


def attempt_power_through(
    character_sheet: CharacterSheet,
    category: str,
) -> tuple[bool, int]:
    """Willpower check to power through collapse via the unified check system.

    Target difficulty is Normal at the scene's level (#5405), harder for each point of
    strain past the first. Strain damage scales with over-capacity ratio and is applied
    regardless of check outcome.

    All modifiers apply automatically. Intensity bonuses from combat or
    dramatic context should be passed as extra_modifiers when that
    integration is built.

    Requires populated CheckRank and ResultChart fixture data.

    TODO: Add intensity bonus from combat/dramatic context as extra_modifiers.
    """
    check_type = _ensure_willpower_check_type()

    capacity = get_fatigue_capacity(character_sheet, category)
    pool = get_or_create_fatigue_pool(character_sheet)
    current = pool.get_current(category)

    # Strain damage scales with how far past capacity
    over_ratio = max(0, (current - capacity)) / max(1, capacity)
    strain_damage = max(1, int(over_ratio * 10))

    level = level_for_character_scene(character_sheet.character)
    target_difficulty = gm_word_difficulty(DifficultyChoice.NORMAL, level) + difficulty_step_points(
        STRAIN_TENTHS_PER_POINT * (strain_damage - 1), level
    )

    result = perform_check_with_modifiers(
        character=character_sheet.character,
        check_type=check_type,
        target_difficulty=target_difficulty,
    )
    return result.success_level > 0, strain_damage


def _ensure_exhaustion_damage_type() -> DamageType:
    """Resolve (or create on demand) the authored 'exhaustion' DamageType.

    Engine-required reference data, seeded in-code like _ensure_*_check_type rather
    than via a fixture/data migration. Null wound/death pools fall back to the
    VitalsConsequenceConfig defaults in process_damage_consequences.
    """
    from world.conditions.models import DamageType  # noqa: PLC0415

    damage_type, _ = DamageType.objects.get_or_create(
        name=EXHAUSTION_DAMAGE_TYPE_NAME,
        defaults={
            "description": "Health lost to fatigue collapse when a character overexerts.",
        },
    )
    return damage_type


def apply_exhaustion_damage(character_sheet: CharacterSheet, amount: int) -> None:
    """Apply fatigue-collapse strain as actual health damage.

    Mirrors mechanics._deal_damage: decrement health, persist, then run the
    survivability pipeline (which may apply Unconscious/Bleeding-Out per the
    consequence pools — the acute exhaustion outcome). No-ops for non-positive
    strain or a sheet without a CharacterVitals row.
    """
    if amount <= 0:
        return

    from world.vitals.services import process_damage_consequences  # noqa: PLC0415

    try:
        vitals = character_sheet.vitals
    except (AttributeError, ObjectDoesNotExist):
        return

    vitals.health -= amount
    vitals.save(update_fields=["health"])

    process_damage_consequences(
        character_sheet=character_sheet,
        damage_dealt=amount,
        damage_type=_ensure_exhaustion_damage_type(),
    )


def _tick_fatigue_collapse_for_target(
    target: ObjectDB | None,  # noqa: OBJECTDB_PARAM
) -> None:
    """Evaluate non-cast over-capacity fatigue collapse for a single round target.

    Helper for ``tick_fatigue_collapse_for_targets``. No-ops for a ``None`` target,
    a target without a CharacterSheet, or one without a traits handler (NPCs /
    non-character objects in the round are not fatigue-tracked).
    """
    if target is None:
        return
    try:
        sheet = target.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return
    if sheet is None:
        return
    try:
        # Probe fatigue capability once; targets without a traits handler
        # (NPCs / non-character objects in the round) are not fatigue-tracked.
        capacities = get_fatigue_capacities(sheet)
    except AttributeError:
        return
    for category, capacity in capacities.items():
        if capacity <= 0:
            continue
        if get_fatigue_zone(sheet, category) in _TECHNIQUE_COLLAPSE_ZONES:
            resolve_fatigue_collapse(sheet, category)


def tick_fatigue_collapse_for_targets(
    targets: Iterable[ObjectDB],  # noqa: OBJECTDB_PARAM
) -> None:
    """Evaluate non-cast over-capacity fatigue collapse for each target.

    The acute, round-driven exhaustion trigger: a character sitting in the
    OVEREXERTED/EXHAUSTED zone risks collapse on round resolution even without
    casting. Reuses the technique-cast zone gate (_TECHNIQUE_COLLAPSE_ZONES) and
    the shared resolve_fatigue_collapse sequence, so collapse damage routes
    through the same acute path (can incapacitate/kill via the consequence pools).

    Empty ``targets`` is a no-op — the AFK-safety primitive (no participants ->
    no progression). Called by the shared round orchestrator
    (vitals.tick_round_for_targets) on round resolution.
    """
    for target in targets:
        _tick_fatigue_collapse_for_target(target)


def reset_fatigue(character_sheet: CharacterSheet) -> None:
    """Reset all fatigue pools to 0.

    Clears dawn_deferred flag and resets rested_today. If the character
    was well_rested, the bonus was already factored into capacity during
    the day; this clears it for the next day.
    """
    pool = get_or_create_fatigue_pool(character_sheet)
    pool.physical_current = 0
    pool.social_current = 0
    pool.mental_current = 0
    pool.dawn_deferred = False
    pool.rested_today = False
    pool.well_rested = False
    pool.save()


@transaction.atomic
def rest(character_sheet: CharacterSheet) -> RestResult:
    """Spend AP to rest, gaining well_rested for the next dawn reset.

    Checks:
    - Character has not already rested today
    - Character can afford the AP cost

    Args:
        character_sheet: The character's sheet.

    Returns:
        RestResult with success flag and message.
    """
    # TODO: Add location check — rest should only be available at character's home
    pool, _ = FatiguePool.objects.select_for_update().get_or_create(character_sheet=character_sheet)

    if pool.rested_today:
        return RestResult(success=False, message="You have already rested today.")

    ap_pool = ActionPointPool.get_or_create_for_character(character_sheet.character)
    if not ap_pool.spend(REST_AP_COST):
        return RestResult(
            success=False,
            message=f"Not enough action points. Resting costs {REST_AP_COST} AP.",
        )

    pool.well_rested = True
    pool.rested_today = True
    pool.save()

    return RestResult(
        success=True,
        message="You rest and feel refreshed. You will have increased stamina tomorrow.",
    )


def get_full_status(character_sheet: CharacterSheet, *, pool: FatiguePool | None) -> dict:
    """Get fatigue status for all three categories in one pass.

    Args:
        character_sheet: The character's sheet.
        pool: The character's FatiguePool, typically the instance-cached
            reverse accessor (``getattr(sheet, "fatigue", None)``). None means
            no row exists: zeros + False flags. A read path never creates rows.

    Returns:
        Dictionary with per-category status and global flags.
    """
    well_rested = pool.well_rested if pool else False
    status: dict = {}
    capacities = get_fatigue_capacities(character_sheet, well_rested=well_rested)
    for category in ActionCategory:
        cat = category.value
        capacity = capacities[cat]
        current = pool.get_current(cat) if pool else 0
        pct = _fatigue_percentage(current, capacity)
        zone = _zone_from_percentage(pct)
        status[cat] = {
            "current": current,
            "capacity": capacity,
            "percentage": round(pct, 1),
            "zone": zone,
        }
    status["well_rested"] = well_rested
    status["rested_today"] = pool.rested_today if pool else False
    return status
