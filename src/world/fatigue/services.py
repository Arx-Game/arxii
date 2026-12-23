"""
Fatigue system service functions.

Handles capacity calculation, zone detection, penalty lookup, fatigue application,
collapse checks, and how fatigue comes back: the regain every 8 in-character hours, the
first Sleep of an in-character day, and Rest (#5381).
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction

from core.table_cache import cached_table_rows
from world.action_points.models import ActionPointPool
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.gm_words import normal_plus_tenths
from world.checks.models import CheckCategory, CheckType, CheckTypeTrait
from world.checks.modifier_values import load_baselines
from world.checks.services import perform_check_with_modifiers
from world.fatigue.constants import (
    COLLAPSE_RISK_ZONES,
    EFFORT_COST_MULTIPLIER,
    ENDURANCE_BUILD_UP_FROM_PERCENT,
    ENDURANCE_TENTHS_PER_PERCENT,
    EXHAUSTION_DAMAGE_TYPE_NAME,
    FATIGUE_ENDURANCE_STAT,
    MIN_FATIGUE_COST,
    STRAIN_TENTHS_PER_POINT,
    ZONE_PENALTIES,
    ZONE_THRESHOLDS,
    ActionCategory,
    FatigueZone,
)
from world.fatigue.models import EffortCheckModifier, FatigueConfig, FatiguePool
from world.fatigue.types import FatigueCollapseResult, RestResult
from world.mechanics.constants import (
    FATIGUE_CAPACITY_CATEGORY_NAME,
    FATIGUE_COST_CATEGORY_NAME,
    FATIGUE_COST_TARGET_NAME,
    FATIGUE_REGAIN_CATEGORY_NAME,
)
from world.mechanics.levers import lever_targets, lever_totals, scale_by_percent
from world.scenes.level_services import level_for_character_scene
from world.traits.constants import PrimaryStat, whole_stat_points
from world.traits.services import ensure_stat_trait
from world.vitals.health import take_damage

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.conditions.models import DamageType
    from world.mechanics.models import ModifierTarget


def effort_check_modifier(effort_level: str) -> int:
    """The flat number a check at ``effort_level`` adds to its roll, from the level's row.

    Read once and served from memory until a row is written. Raises ``ModifierConfigError``
    when the effort level has no ``EffortCheckModifier`` row: nothing fills in a level's number.
    """
    rows = cached_table_rows(
        EffortCheckModifier,
        "all",
        lambda: EffortCheckModifier.objects.values_list("effort_level", "modifier_value"),
    )
    for row_level, modifier_value in rows:
        if row_level == effort_level:
            return modifier_value
    msg = f"The effort level {str(effort_level)!r} has no EffortCheckModifier row."
    raise ModifierConfigError(msg)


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


def get_fatigue_capacity(character_sheet: CharacterSheet, category: str) -> int:
    """Calculate max fatigue capacity for a category.

    Formula, like health (stat terms plus a per-level row, #5093):
    endurance_stat * stat_multiplier + willpower * willpower_multiplier
    + the FATIGUE_LEVEL_BONUS lane's baseline at the character's level
    + the pool's flat capacity lever (#5381 ruling 62: a card may raise capacity), never
    below 0. The multipliers are the ``FatigueConfig`` row. Resting no longer changes it
    (#5381). Reads no fatigue pool and creates none.

    Args:
        character_sheet: The character's sheet.
        category: ActionCategory value (physical/social/mental).

    Returns:
        Integer fatigue capacity.
    """
    return get_fatigue_capacities(character_sheet, (category,))[category]


def get_fatigue_capacities(
    character_sheet: CharacterSheet,
    categories: Iterable[str] = tuple(FATIGUE_ENDURANCE_STAT),
) -> dict[str, int]:
    """Max fatigue capacity for each of ``categories``, reading the shared terms once.

    The ``FatigueConfig`` row and the character's level bonus are the same for every
    category, so a caller that needs several (a status block, a serializer) asks for them
    together instead of paying for each lookup per category. See ``get_fatigue_capacity``
    for the formula. The capacity levers of the pools asked about (category
    ``fatigue_capacity``, one target named for each pool) are found in one query, which
    returns nothing while staff have authored none.
    """
    categories = tuple(categories)
    config = FatigueConfig.get_singleton()
    level_bonus = _level_bonus(character_sheet)
    willpower_value = _get_stat_points(character_sheet, PrimaryStat.WILLPOWER.value)
    levers = lever_totals(character_sheet, FATIGUE_CAPACITY_CATEGORY_NAME, categories)

    capacities: dict[str, int] = {}
    for category in categories:
        endurance_value = _get_stat_points(character_sheet, FATIGUE_ENDURANCE_STAT[category])
        capacities[category] = max(
            0,
            endurance_value * config.stat_multiplier
            + willpower_value * config.willpower_multiplier
            + level_bonus
            + levers[category],
        )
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
    capacity = get_fatigue_capacity(character_sheet, category)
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


def others_present(character_sheet: CharacterSheet) -> int:
    """How many other played characters are in the character's room right now (#5381).

    "Every other character in the room that has a sheet and is being played by someone at
    that moment. An NPC a GM is playing counts." The room is where the character's object
    stands; a character who is nowhere has nobody present.
    """
    from world.roster.services.npc_lending import played_sheets_in_room  # noqa: PLC0415

    room = character_sheet.character.location
    return sum(1 for sheet in played_sheets_in_room(room) if sheet.pk != character_sheet.pk)


def social_presence_percent(character_sheet: CharacterSheet) -> int:
    """The percent on social fatigue cost from who else is present (#5381).

    The sum of ``SocialFatiguePresenceRule.percent_for`` over the cards the character
    holds (``world.distinctions``; a cover story grants nothing, so its card is not read),
    each at the number of others present (``others_present``). 0 for a character who holds
    no such card, and the room is not counted then.
    """
    from world.distinctions.models import SocialFatiguePresenceRule  # noqa: PLC0415

    rules = list(
        SocialFatiguePresenceRule.objects.filter(
            distinction__character_grants__character=character_sheet,
            distinction__character_grants__is_cover=False,
        ).distinct()
    )
    if not rules:
        return 0
    others = others_present(character_sheet)
    return sum(rule.percent_for(others) for rule in rules)


def fatigue_cost_percent(character_sheet: CharacterSheet, category: str) -> int:
    """The percent more or less an action's fatigue costs this character in one pool.

    Percentages add (#5381): the general fatigue cost lever (#4394), the pool's own lever
    (category ``fatigue_cost``, the target named for the pool: Shy is +50 on ``social``),
    and for the social pool the presence rule of each card the character holds
    (``social_presence_percent``: Extrovert, Introvert). Shy and a 50 percent cut cancel.
    The two lever targets are found in one query.
    """
    levers = lever_totals(
        character_sheet, FATIGUE_COST_CATEGORY_NAME, (FATIGUE_COST_TARGET_NAME, category)
    )
    percent = levers[FATIGUE_COST_TARGET_NAME] + levers[category]
    if category == ActionCategory.SOCIAL:  # noqa: STRING_LITERAL
        percent += social_presence_percent(character_sheet)
    return percent


def fatigue_cost_for(
    character_sheet: CharacterSheet, category: str, base_cost: int, effort_level: str
) -> int:
    """What ``base_cost`` actually costs this character's ``category`` pool at ``effort_level``.

    ``base_cost`` times the effort multiplier, at least ``MIN_FATIGUE_COST``, then scaled by
    the character's fatigue cost percent for that pool (``fatigue_cost_percent``; #4394: a
    Tireless row's ``-10 fatigue_cost`` pays 9 of 10; the floor holds, an action is never
    free). With no lever and no presence rule authored the cost is the same number it was
    before either existed. ``apply_fatigue`` charges exactly this, and a caller that must
    know the cost before charging it (a gain that shrinks to what its payer can still pay,
    #5327) reads it here so the percent applies once.
    """
    multiplier = EFFORT_COST_MULTIPLIER[effort_level]
    actual_cost = max(MIN_FATIGUE_COST, int(base_cost * multiplier))
    return scale_by_percent(
        actual_cost,
        fatigue_cost_percent(character_sheet, category),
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
    actual_cost = fatigue_cost_for(character_sheet, category, base_cost, effort_level)
    add_fatigue_points(character_sheet, category, actual_cost)
    return actual_cost


def recover_fatigue(character_sheet: CharacterSheet, category: str, amount: int) -> int:
    """Reduce one fatigue pool by up to *amount*, floored at zero (#2852).

    The partial-recovery seam food and drink restore through, and the one the 8-hour
    regain uses (``regain_fatigue``, #5381). Returns the amount actually recovered.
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


def apply_technique_fatigue(
    character_sheet: CharacterSheet,
    category: str,
    effective_anima_cost: int,
    *,
    immune_to_fatigue_collapse: bool = False,
) -> int:
    """Accrue fatigue from a technique cast and conditionally check collapse.

    Fatigue = effective_anima_cost * base_ratio // 100. The ratio is read from StrainConfig
    (pk=1); falls back to 25 if absent. The player's extra-anima commitment is gone (#5424), so
    every anima paid counts at the base ratio.

    Returns:
        Fatigue points applied (0 if effective_anima_cost == 0).
    """
    if effective_anima_cost <= 0:
        return 0

    from world.combat.models import StrainConfig  # noqa: PLC0415

    config = StrainConfig.objects.filter(pk=1).first()
    base_ratio = config.base_anima_fatigue_ratio if config else _DEFAULT_BASE_RATIO
    amount = effective_anima_cost * base_ratio // 100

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

    #2290: when the character is dreamside (``perceives_dreamside``: Unconscious, or
    Sleeping while a condition opens the dream side, #5381) and the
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
                collapsed=result.collapsed,
                powered_through=not result.collapsed,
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
    target_difficulty = normal_plus_tenths(ENDURANCE_TENTHS_PER_PERCENT * excess, level)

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
    target_difficulty = normal_plus_tenths(STRAIN_TENTHS_PER_POINT * (strain_damage - 1), level)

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

    Mirrors mechanics._deal_damage: ``take_damage`` (anima may block the lethal part,
    #5664), then the survivability pipeline (which may apply Unconscious/Bleeding-Out per the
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

    taken = take_damage(vitals, amount)

    process_damage_consequences(
        character_sheet=character_sheet,
        damage_dealt=taken.dealt,
        damage_type=_ensure_exhaustion_damage_type(),
        spare_death=taken.got_through <= 0,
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


def regain_targets() -> dict[str, ModifierTarget]:
    """The authored regain target of each pool, by the pool's name; one query."""
    return lever_targets(FATIGUE_REGAIN_CATEGORY_NAME, tuple(FATIGUE_ENDURANCE_STAT))


def fatigue_regain_percent(
    character_sheet: CharacterSheet,
    category: str,
    *,
    targets: dict[str, ModifierTarget] | None = None,
) -> int:
    """The percent more or less of one pool's fatigue this character gets back (#5381).

    Two readings of the pool's regain target (category ``fatigue_regain``, one target named
    for each pool) added together: the card lever, the walk every lever makes
    (``get_modifier_total``), and the active conditions that carry a
    ``ConditionModifierEffect`` on that target (``get_condition_modifier_total``). That is
    how Dismay slows mental recovery by 25, 50 and 100 percent (ruling 66): rows staff
    author on its three levels, and no rule here that names Dismay. 0 while the target is
    not authored.

    ``targets`` is the result of ``regain_targets`` for a caller that asks about several
    pools or several characters.
    """
    from world.conditions.services import get_condition_modifier_total  # noqa: PLC0415
    from world.mechanics.services import get_modifier_total  # noqa: PLC0415

    if targets is None:
        targets = regain_targets()
    target = targets.get(category)
    if target is None:
        return 0
    return get_modifier_total(character_sheet, target) + get_condition_modifier_total(
        character_sheet, target
    )


def recovered_fatigue(amount: int, percent: int, current: int) -> int:
    """What a recovery of ``amount`` gives back at ``percent`` more or less, from a pool
    holding ``current`` fatigue (#5381).

    ``amount`` scaled by ``100 + percent`` percent, a part of a point dropped. Never below
    0, so a total of -100 or lower gives nothing back and never adds fatigue; never above
    ``current``, so fatigue never goes below 0.
    """
    return max(0, min(current, scale_by_percent(amount, percent)))


def regain_fatigue(
    character_sheet: CharacterSheet,
    *,
    targets: dict[str, ModifierTarget] | None = None,
) -> dict[str, int]:
    """One regain for one character: each pool gets back a share of its capacity (#5381).

    Ruling 56: every 8 in-character hours a character regains 30 percent of capacity.
    The share is ``FatigueConfig.regain_percent`` of the pool's capacity, rounded down,
    then more or less by ``fatigue_regain_percent`` for that pool, through
    ``recover_fatigue``. A pool with no fatigue is not touched, and no pool row is made for
    a character who has none. Returns what each pool got back, for the pools that got any.
    """
    pool = FatiguePool.objects.filter(character_sheet=character_sheet).first()
    if pool is None:
        return {}
    tired = [category for category in FATIGUE_ENDURANCE_STAT if pool.get_current(category) > 0]
    if not tired:
        return {}
    if targets is None:
        targets = regain_targets()
    regain_percent = FatigueConfig.get_singleton().regain_percent
    capacities = get_fatigue_capacities(character_sheet, tired)
    regained: dict[str, int] = {}
    for category in tired:
        amount = recovered_fatigue(
            capacities[category] * regain_percent // 100,
            fatigue_regain_percent(character_sheet, category, targets=targets),
            pool.get_current(category),
        )
        recovered = recover_fatigue(character_sheet, category, amount)
        if recovered:
            regained[category] = recovered
    return regained


def wipe_fatigue(character_sheet: CharacterSheet) -> dict[str, int]:
    """Wipe the character's fatigue: what Sleep and Rest do (#5381, rulings 57 and 60).

    Each pool gets back all the fatigue it holds, more or less by
    ``fatigue_regain_percent`` for that pool (``recovered_fatigue``). With nothing on a
    pool's regain target the pool goes to 0. A condition that cuts mental regain by 25
    percent leaves a quarter of the mental fatigue behind, and one that cuts it by 100
    leaves all of it (ruling 66: with Woe a Sleep restores no mental fatigue). Returns what
    each pool got back, for the pools that got any.
    """
    pool = get_or_create_fatigue_pool(character_sheet)
    targets = regain_targets()
    wiped: dict[str, int] = {}
    for category in FATIGUE_ENDURANCE_STAT:
        current = pool.get_current(category)
        if current <= 0:
            continue
        recovered = recovered_fatigue(
            current,
            fatigue_regain_percent(character_sheet, category, targets=targets),
            current,
        )
        if recovered:
            pool.set_current(category, current - recovered)
            wiped[category] = recovered
    if wiped:
        pool.save()
    return wiped


@transaction.atomic
def wipe_fatigue_on_sleep(character_sheet: CharacterSheet) -> bool:
    """The Sleep wipe: the first Sleep of an in-character day wipes fatigue (#5381).

    Ruling 57 and calls 99 and 106. The wipe happens when the character is not in a
    fight (``world.magic.services.perks.in_a_fight``: an active fighter in a combat
    encounter or a battle) and the in-character date differs from the date of the last
    Sleep wipe stored on the pool. It then stores today's in-character date. Any other
    Sleep sleeps and wipes nothing: a second one on the same in-character date, one in a
    fight (which does not use up the day's wipe), and one on a game with no clock, which
    has no in-character date. The date is compared for difference and not for "earlier",
    so a clock staff set back to an earlier date does not hold the wipe until the calendar
    passes the old date again. Returns whether the wipe happened.
    """
    from world.game_clock.services import get_ic_now  # noqa: PLC0415
    from world.magic.services.perks import in_a_fight  # noqa: PLC0415

    ic_now = get_ic_now()
    if ic_now is None or in_a_fight(character_sheet):
        return False
    today = ic_now.date()
    pool, _ = FatiguePool.objects.select_for_update().get_or_create(character_sheet=character_sheet)
    if pool.last_sleep_wipe_ic_date == today:
        return False
    wipe_fatigue(character_sheet)
    pool.last_sleep_wipe_ic_date = today
    pool.save(update_fields=["last_sleep_wipe_ic_date"])
    return True


@transaction.atomic
def rest(character_sheet: CharacterSheet) -> RestResult:
    """Spend action points to rest, which wipes fatigue (#5381, ruling 60).

    Costs ``FatigueConfig.rest_ap_cost`` action points (25), wipes fatigue
    (``wipe_fatigue``), has no daily limit and leaves capacity as it is. The action
    checks where the character is and that she is not in a fight
    (``actions.definitions.fatigue.CanRestPrerequisite``).

    Args:
        character_sheet: The character's sheet.

    Returns:
        RestResult with success flag and message.
    """
    FatiguePool.objects.select_for_update().get_or_create(character_sheet=character_sheet)
    cost = FatigueConfig.get_singleton().rest_ap_cost

    ap_pool = ActionPointPool.get_or_create_for_character(character_sheet.character)
    if not ap_pool.spend(cost):
        return RestResult(
            success=False,
            message=f"Not enough action points. Resting costs {cost} AP.",
        )

    wipe_fatigue(character_sheet)

    return RestResult(success=True, message="You rest and feel refreshed.")


def get_full_status(character_sheet: CharacterSheet, *, pool: FatiguePool | None) -> dict:
    """Get fatigue status for all three categories in one pass.

    Args:
        character_sheet: The character's sheet.
        pool: The character's FatiguePool, typically the instance-cached
            reverse accessor (``getattr(sheet, "fatigue", None)``). None means
            no row exists: zeros. A read path never creates rows.

    Returns:
        Dictionary with per-category status.
    """
    status: dict = {}
    capacities = get_fatigue_capacities(character_sheet)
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
    return status
