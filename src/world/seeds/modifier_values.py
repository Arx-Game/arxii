"""Example rows for modifier levels, sizes, fractions and the taper (#4594, #5093).

Clone-bootstrap and E2E scaffolding, never tuning: every number here is an example
for staff to replace after play with the tuning dashboard's modifier pile. Create-if-
missing on natural keys, so staff edits survive a re-seed.

A modifier's value is derived (#5093): its size's fraction times one level's width, where
a level's width is the step between two ``ModifierLevelBaseline`` rows. So each lane seeds
dense baseline rows (levels 1-30) and one fraction per size, and no per-level
``ModifierValue`` row: those are overrides staff add. The sizes are shares of a Large
modifier, which is half a level on every lane (0.5). Every size's fraction is its nominal
percent of a level divided by 100 (Moderate 0.25, Major 0.75, Full 1.0, up to Massive 3.0;
#5424), except Minor, which keeps its 0.125.

The check lane's rows and the level tiers are the rank ladder (rank N starts at level N's
baseline, 18 + 8 per level, plus its tier bonus), so a Large check buff is half a rank inside a
tier, less in the wider last rank before one, and ten tapered Large buffs move
a character about five ranks less the taper. The stat lane (#4726) values a buff to a stat
in internal stat units (stats are stored x10). The maneuver effect lanes (#4876) value a
sized modifier on a to-hit, damage or partial protection target. Each of those four lanes
seeds the level widths that make a Large modifier land on its example ladder
(``_LARGE_VALUES`` and the damage and partial protection ladders below) at levels 1, 6, 11,
16, 21 and 26: the width at a level is twice that ladder's Large value there, filled in a
straight line between the listed levels. The other sizes land within 1 of their old values.
The taper is the check lane's ratio and floor, for the kinds a read of that lane gathers.

The six pool and cap lanes (#5093) seed only dense baseline rows, in their own units. Five
reproduce the number each moved rule had as a coefficient times a level: the soul tether scene
cap 2 and the Hollow 10 a thread rung, the outfit trickle factor the rung and techniques per
gift 3 a depth. The anima pool has its own steep table by level (#5664). The fatigue level bonus
lane has no rows, which adds nothing until staff author them.
"""

from __future__ import annotations

from decimal import Decimal

from world.checks.constants import ModifierLane, ModifierSize, ModifierSourceKind
from world.checks.modifier_models import (
    LevelTier,
    ModifierLevelBaseline,
    ModifierSizeFraction,
    ModifierTaper,
)
from world.checks.scale_config import SINGLETON_PK, CheckScaleConfig
from world.checks.types import round_half_up
from world.combat.constants import DEFAULT_TIER_TEMPLATES
from world.combat.models import ImpactGradeShare, MitigationByGap, OpponentTierTemplate
from world.fatigue.constants import EffortLevel
from world.fatigue.models import (
    SINGLETON_PK as FATIGUE_SINGLETON_PK,
    EffortCheckModifier,
    FatigueConfig,
)
from world.locations.constants import StatKey
from world.locations.models import LocationStatBound
from world.magic.models.anima import AnimaCostMultiplier
from world.magic.models.modifier_level import CastOutcomeLevelShift, CastPowerLevel

_LEVELS = range(1, 31)

# The share of a level's baseline that a character's level adds to a roll (#5093).
_LEVEL_SHARE = Decimal("0.5")

# Typical check total of a character of each level on a check in their field (#5093): one
# row per level 1-30, 18 at level 1 and 8 more each level. These rows are the rank ladder
# (rank N starts at level N's baseline plus its tier bonus) and each level's width is the step
# between rows.
_LEVEL_BASELINE_START = 18
_LEVEL_BASELINE_STEP = 8
_LEVEL_BASELINES: tuple[tuple[int, int], ...] = tuple(
    (level, _LEVEL_BASELINE_START + _LEVEL_BASELINE_STEP * (level - 1)) for level in _LEVELS
)

# The tier jumps (#5093): a tier starts at each of these levels and adds this many points to
# every level from there up, in full: three times the 8-point level width. Rank N rises with
# level N (#6080), so a tier never moves a level off its own rank. Level 3, the first path
# change, has a row at 0 points: it changes no number, and a jump there is one edit away. Each
# row is its own number so staff set the tiers separately.
_LEVEL_TIERS: tuple[tuple[int, int], ...] = (
    (3, 0),
    (6, 24),
    (11, 24),
    (16, 24),
    (21, 24),
    (26, 24),
)

# The pool, cap and rung lanes (#5093): the baseline each seeds per unit of its level (a
# character level, a thread rung or a gift depth), the number its old coefficient had. The
# rescue budget lane is in hundredths of a multiplier (0.05 a thread level, so 50 a rung), the
# moon tuning lane 1 tuning a thread level (10 a rung), and the facet and vow effect lanes 10 a
# rung, so an authored 1 tenth is one point a rung as the old per-rung columns were. The fatigue
# level bonus lane is not seeded: fatigue capacity had no level term before, and a lane with no
# rows adds nothing until staff author it.
_POOL_LANE_PER_LEVEL: tuple[tuple[str, int], ...] = (
    (ModifierLane.SOUL_TETHER_SCENE_CAP, 2),
    (ModifierLane.HOLLOW_MAX, 10),
    (ModifierLane.OUTFIT_TRICKLE, 1),
    (ModifierLane.TECHNIQUES_PER_GIFT, 3),
    (ModifierLane.RESCUE_BUDGET_THREAD, 50),
    (ModifierLane.MOON_TUNING, 10),
    (ModifierLane.FACET_EFFECT_BONUS, 10),
    (ModifierLane.VOW_EFFECT_SEVERITY, 10),
    (ModifierLane.VOW_EFFECT_DURATION, 10),
    (ModifierLane.VOW_EFFECT_DAMAGE, 10),
)

#: Maximum anima at levels 1 to 30 (#5664): it rises inside a tier, and each new tier starts
#: from a higher floor. The default rows button writes the same numbers over 100 a level.
ANIMA_POOL_BY_LEVEL: tuple[tuple[int, int], ...] = tuple(
    enumerate(
        (
            *(100, 150, 300, 400, 500),
            *(1000, 1300, 1600, 1900, 2200),
            *(5000, 6500, 8000, 9500, 11000),
            *(25000, 30000, 35000, 40000, 45000),
            *range(100000, 280001, 20000),
        ),
        start=1,
    )
)

#: Anima against lethal damage, per roll result (#5664): the result's name, the percent of
#: the lethal damage blocked, and the anima spent for every 10 points blocked.
LETHAL_DAMAGE_ANIMA_BY_RESULT: tuple[tuple[str, int, int], ...] = (
    ("Critical Success", 100, 2),
    ("Success", 100, 5),
    ("Partial Success", 100, 10),
    ("Failure", 50, 10),
    ("Critical Failure", 0, 0),
)

# Minor keeps the 0.125 it always had (an eighth of a level), so a database seeded before the
# ladder was refined and one seeded after it read the same number.
_SIZE_FRACTION_OVERRIDES: dict[int, Decimal] = {ModifierSize.MINOR: Decimal("0.125")}

# Each size's share of one level's width, on every lane: a size's value is its nominal
# percent of a level, so Large is half a level (#5424). Sizes above Major exist because a
# vow's size step (#4551 section 5.4) reaches them; no technique authors them.
_SIZE_FRACTIONS: tuple[tuple[int, Decimal], ...] = tuple(
    (size.value, _SIZE_FRACTION_OVERRIDES.get(size, Decimal(size.value) / 100))
    for size in ModifierSize
)

# A Large modifier's example value at levels 1, 6, 11, 16, 21 and 26 on the lanes whose
# baselines are derived from it. Check points for to-hit; stat units for the stat lane
# (the seeded STAT ``PointConversionRange`` gives 1 check point per internal stat unit
# across 1-100, ``world.seeds.checks._CONVERSION_RANGES``, so the same numbers); damage
# points against Charge's base 5 damage; percentage points against Succor's base 50%
# protection (examples, #4876).
_LARGE_VALUES: tuple[tuple[int, int], ...] = (
    (1, 3),
    (6, 10),
    (11, 16),
    (16, 23),
    (21, 30),
    (26, 36),
)
_DAMAGE_LARGE_VALUES: tuple[tuple[int, int], ...] = (
    (1, 2),
    (6, 4),
    (11, 6),
    (16, 8),
    (21, 10),
    (26, 12),
)
_PARTIAL_PROTECTION_LARGE_VALUES: tuple[tuple[int, int], ...] = (
    (1, 5),
    (6, 8),
    (11, 10),
    (16, 13),
    (21, 16),
    (26, 20),
)

# Each derived lane: its level-1 baseline total (an example, a typical stat of 20, a to-hit
# total like the check lane's, Charge's 5 damage, Succor's 50%) and the Large ladder its
# level widths are drawn from.
_LANE_SCALES: tuple[tuple[str, int, tuple[tuple[int, int], ...]], ...] = (
    (ModifierLane.STAT, 20, _LARGE_VALUES),
    (ModifierLane.TO_HIT, 18, _LARGE_VALUES),
    (ModifierLane.DAMAGE, 5, _DAMAGE_LARGE_VALUES),
    (ModifierLane.PARTIAL_PROTECTION, 50, _PARTIAL_PROTECTION_LARGE_VALUES),
)

# The Large fraction (``_SIZE_FRACTIONS``) times a width is the Large value, so a width is
# twice the Large value it must produce.
_LARGE_FRACTION_INVERSE = 2

# The owner's light taper (#4551 decision 1): each extra at 7/8, never below 2/3. The
# character's own standing (rollmod, effort, fatigue, strain, soulfray, capability) and
# combat's own-magic tilts (affinity, pull) get no row.
TAPER_RATIO = Decimal("0.8750")
TAPER_FLOOR = Decimal("0.6667")
_TAPERED_KINDS: tuple[str, ...] = (
    ModifierSourceKind.CONDITION,
    ModifierSourceKind.SCENE,
    ModifierSourceKind.EQUIPMENT,
    ModifierSourceKind.FASHION,
    ModifierSourceKind.CHARACTER,
    ModifierSourceKind.RELATIONSHIP,
    ModifierSourceKind.FAVOR,
)
# The kinds a stat read gathers (``TraitHandler._get_stat_modifier``): no scene, fashion,
# relationship or favor source reaches a stat. The maneuver effect read gathers the same.
_STAT_TAPERED_KINDS: tuple[str, ...] = (
    ModifierSourceKind.CONDITION,
    ModifierSourceKind.EQUIPMENT,
    ModifierSourceKind.CHARACTER,
)

# Effective cast power to modifier level, against the tier budgets (20/40/60/80/100
# power for tiers 1-5, representative levels 1/6/11/16/21).
_CAST_POWER_LEVELS: tuple[tuple[int, int], ...] = (
    (0, 1),
    (8, 3),
    (16, 6),
    (30, 11),
    (45, 16),
    (60, 21),
    (80, 26),
)
# A Critical Success casts its buff two levels higher; a Partial Success one lower.
_CAST_OUTCOME_SHIFTS: tuple[tuple[int, int], ...] = ((0, -1), (2, 2))


# The damage range at each level (#5424): the spec table's first eight levels, then each
# level one and a half times the one before. Healing copies it.
_DAMAGE_RANGE_START: tuple[tuple[int, int], ...] = (
    (10, 15),
    (15, 22),
    (22, 34),
    (34, 51),
    (51, 76),
    (76, 114),
    (114, 171),
    (171, 256),
)
_DAMAGE_RANGE_GROWTH = Decimal("1.5")

# Health at levels 1 and 3 are the placeholder anchors, each later level a quarter more than
# the one before; level 2 sits halfway between its neighbours.
_HEALTH_LEVEL_1 = 20
_HEALTH_LEVEL_2 = 25
_HEALTH_LEVEL_3 = 30
_HEALTH_GROWTH = Decimal("1.25")

# The barrier pool is 40 at level 3 and a half more each level above it; the levels below
# run the same ratio back down.
_BARRIER_LEVEL_3 = 40
_BARRIER_GROWTH = Decimal("1.5")
_BARRIER_ANCHOR_LEVEL = 3

# The share of a level an impact roll's success level adds (#5424): Partial Success (0) adds
# nothing, Success (1) three tenths and Critical Success (2) a whole level.
_IMPACT_GRADE_SHARES: tuple[tuple[int, Decimal], ...] = (
    (0, Decimal(0)),
    (1, Decimal("0.3")),
    (2, Decimal(1)),
)

# The percent of damage mitigation takes off at each gap between toughness and damage level.
_MITIGATION_BY_GAP: tuple[tuple[Decimal, Decimal], ...] = (
    (Decimal(-2), Decimal(80)),
    (Decimal(-1), Decimal(60)),
    (Decimal(0), Decimal(40)),
    (Decimal(1), Decimal(25)),
    (Decimal(2), Decimal(15)),
    (Decimal(3), Decimal(5)),
    (Decimal(4), Decimal(0)),
)

# What the base anima cost is multiplied by at each gap of intensity level over control level.
_ANIMA_COST_MULTIPLIERS: tuple[tuple[int, Decimal], ...] = (
    (-4, Decimal(0)),
    (-3, Decimal("0.25")),
    (-2, Decimal("0.5")),
    (-1, Decimal("0.75")),
    (0, Decimal(1)),
    (1, Decimal("1.5")),
    (2, Decimal("2.25")),
    (3, Decimal("3.5")),
    (4, Decimal(5)),
)


def _grow(first: Decimal, growth: Decimal, count: int) -> list[int]:
    """``count`` whole numbers, each ``growth`` times the one before, from ``first``."""
    values: list[int] = []
    current = first
    for _ in range(count):
        values.append(round_half_up(current))
        current *= growth
    return values


def _damage_range_baselines() -> tuple[dict[int, int], dict[int, int]]:
    """The damage minimum and maximum at levels 1-30."""
    minimums = {level: low for level, (low, _) in enumerate(_DAMAGE_RANGE_START, start=1)}
    maximums = {level: high for level, (_, high) in enumerate(_DAMAGE_RANGE_START, start=1)}
    last = len(_DAMAGE_RANGE_START)
    low, high = Decimal(minimums[last]), Decimal(maximums[last])
    for level in range(last + 1, _LEVELS[-1] + 1):
        low *= _DAMAGE_RANGE_GROWTH
        high *= _DAMAGE_RANGE_GROWTH
        minimums[level] = round_half_up(low)
        maximums[level] = round_half_up(high)
    return minimums, maximums


def _health_baselines() -> dict[int, int]:
    """The health lane at levels 1-30."""
    health = {1: _HEALTH_LEVEL_1, 2: _HEALTH_LEVEL_2, 3: _HEALTH_LEVEL_3}
    health.update(
        zip(
            range(4, _LEVELS[-1] + 1),
            _grow(Decimal(_HEALTH_LEVEL_3) * _HEALTH_GROWTH, _HEALTH_GROWTH, _LEVELS[-1] - 3),
            strict=True,
        )
    )
    return health


def _barrier_baselines() -> dict[int, int]:
    """The barrier pool lane at levels 1-30, 40 at level 3 and growing by half a level."""
    return {
        level: round_half_up(
            Decimal(_BARRIER_LEVEL_3) * _BARRIER_GROWTH ** (level - _BARRIER_ANCHOR_LEVEL)
        )
        for level in _LEVELS
    }


def _seed_baseline_rows(lane: str, baselines: dict[int, int]) -> None:
    for level, baseline in baselines.items():
        ModifierLevelBaseline.objects.get_or_create(
            lane=lane, level=level, defaults={"baseline": baseline}
        )


def seed_level_seam_tables() -> None:
    """Create the placeholder rows the level seam and the damage ladder read (#5424).

    The damage and healing ranges, health, toughness (equal to the check lane) and the
    barrier pool lanes at levels 1-30, the impact grade shares, the mitigation by gap rows and
    the anima cost multipliers. Every number is a placeholder for staff to tune. Written from
    explicit values, never a factory, and create-if-missing so a staff retune survives.
    """
    minimums, maximums = _damage_range_baselines()
    _seed_baseline_rows(ModifierLane.DAMAGE_MIN, minimums)
    _seed_baseline_rows(ModifierLane.DAMAGE_MAX, maximums)
    _seed_baseline_rows(ModifierLane.HEALING_MIN, minimums)
    _seed_baseline_rows(ModifierLane.HEALING_MAX, maximums)
    _seed_baseline_rows(ModifierLane.HEALTH, _health_baselines())
    _seed_baseline_rows(ModifierLane.TOUGHNESS, dict(_LEVEL_BASELINES))
    _seed_baseline_rows(ModifierLane.BARRIER_POOL, _barrier_baselines())
    for success_level, share in _IMPACT_GRADE_SHARES:
        ImpactGradeShare.objects.get_or_create(
            success_level=success_level, defaults={"share": share}
        )
    for gap, percent in _MITIGATION_BY_GAP:
        MitigationByGap.objects.get_or_create(gap=gap, defaults={"percent": percent})
    seed_anima_cost_multipliers()


def seed_anima_cost_multipliers() -> None:
    """Create the placeholder anima cost multipliers, one row per gap of -4 to 4 (#5424).

    A gap is the cast's intensity level minus its control level. Create-if-missing, so a staff
    retune survives. Written from explicit values, never a factory.
    """
    for gap, multiplier in _ANIMA_COST_MULTIPLIERS:
        AnimaCostMultiplier.objects.get_or_create(gap=gap, defaults={"multiplier": multiplier})


def _level_widths(large_values: tuple[tuple[int, int], ...]) -> dict[int, int]:
    """One level's width at each of levels 1-29, from a Large ladder's example values.

    Twice the Large value at each listed level, a straight line between them, and the last
    listed level's width above it.
    """
    anchors = [(level, _LARGE_FRACTION_INVERSE * large) for level, large in large_values]
    widths: dict[int, int] = {}
    for level in range(1, _LEVELS[-1]):
        below = [(at, width) for at, width in anchors if at <= level]
        above = [(at, width) for at, width in anchors if at > level]
        if not above:
            widths[level] = below[-1][1]
            continue
        (low_level, low_width), (high_level, high_width) = below[-1], above[0]
        widths[level] = low_width + round(
            (high_width - low_width) * (level - low_level) / (high_level - low_level)
        )
    return widths


def _seed_fractions(lane: str) -> None:
    for size, fraction in _SIZE_FRACTIONS:
        ModifierSizeFraction.objects.get_or_create(
            lane=lane, size=size, defaults={"fraction": fraction}
        )


def taper_kinds_by_lane() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Each lane with the source kinds that get a taper row: the check lane's kinds, then
    the kinds a stat read gathers for every derived lane. The one place the rule lives;
    ``seed_modifier_value_tables`` and the default rows page (#5607) both read it."""
    return (
        (ModifierLane.CHECK, _TAPERED_KINDS),
        *((lane, _STAT_TAPERED_KINDS) for lane, _, _ in _LANE_SCALES),
    )


def _seed_taper(lane: str, kinds: tuple[str, ...]) -> None:
    for kind in kinds:
        ModifierTaper.objects.get_or_create(
            lane=lane,
            source_kind=kind,
            defaults={"ratio": TAPER_RATIO, "floor": TAPER_FLOOR},
        )


def _seed_derived_lane(lane: str, start: int, large_values: tuple[tuple[int, int], ...]) -> None:
    """Dense baselines (levels 1-30) and size fractions for one derived lane."""
    widths = _level_widths(large_values)
    baseline = start
    for level in _LEVELS:
        ModifierLevelBaseline.objects.get_or_create(
            lane=lane, level=level, defaults={"baseline": baseline}
        )
        baseline += widths.get(level, 0)
    _seed_fractions(lane)


def seed_check_scale_config() -> None:
    """Create the check scale's singleton row, level share 0.5, if missing (#5093).

    A character's level adds half of that level's baseline to a roll; skills and stats supply
    the rest. Written from an explicit value, never a factory.
    """
    CheckScaleConfig.objects.get_or_create(pk=SINGLETON_PK, defaults={"level_share": _LEVEL_SHARE})


def seed_level_tiers() -> None:
    """Create the tier rows (level 3 at 0 points, levels 6 to 26 at 24) on an empty table.

    Written from explicit values, never a factory. Only an empty table is seeded: a tier's
    start level is its identity, so a row staff moved to another level, or deleted, would
    otherwise come back as a second jump on the next re-seed. Any row at all means staff own
    the tiers.
    """
    if LevelTier.objects.exists():
        return
    for start_level, bonus_points in _LEVEL_TIERS:
        LevelTier.objects.create(start_level=start_level, bonus_points=bonus_points)


def seed_check_level_baselines() -> None:
    """Create the CHECK lane's dense level baseline rows (levels 1-30) and the tier jumps.

    The rank ladder and every level width read the baseline rows, and a level's strength adds
    its tier jump, so ``seed_check_resolution_tables`` seeds both with the ranks.
    """
    for level, baseline in _LEVEL_BASELINES:
        ModifierLevelBaseline.objects.get_or_create(
            lane=ModifierLane.CHECK, level=level, defaults={"baseline": baseline}
        )
    seed_level_tiers()


def seed_pool_and_cap_lanes() -> None:
    """Create the pool and cap lanes' dense baseline rows (levels 1-30) and the fatigue row.

    The anima pool takes ``ANIMA_POOL_BY_LEVEL``. Each other row is the lane's per-level number
    times the level, so a moved rule reads the value it had as a coefficient. Create-if-missing,
    so a staff retune survives a re-seed. The ``FatigueConfig`` singleton is written from its
    shipped stat terms: 10 per 10 points of the endurance stat, 3 per 10 of willpower, 30
    percent of capacity regained every 8 in-character hours, and 25 action points for a Rest.
    """
    for level, pool in ANIMA_POOL_BY_LEVEL:
        ModifierLevelBaseline.objects.get_or_create(
            lane=ModifierLane.ANIMA_POOL, level=level, defaults={"baseline": pool}
        )
    for lane, per_level in _POOL_LANE_PER_LEVEL:
        for level in _LEVELS:
            ModifierLevelBaseline.objects.get_or_create(
                lane=lane, level=level, defaults={"baseline": per_level * level}
            )
    FatigueConfig.objects.get_or_create(
        pk=FATIGUE_SINGLETON_PK,
        defaults={
            "stat_multiplier": 10,
            "willpower_multiplier": 3,
            "regain_percent": 30,
            "rest_ap_cost": 25,
        },
    )


# The percent of a rank a check at each effort level adds to its roll (#5350, #6099).
# Placeholders for staff.
_EFFORT_CHECK_MODIFIERS: tuple[tuple[str, int], ...] = (
    (EffortLevel.VERY_LOW, -30),
    (EffortLevel.LOW, -10),
    (EffortLevel.MEDIUM, 0),
    (EffortLevel.HIGH, 20),
    (EffortLevel.EXTREME, 40),
)

# The inclusive (minimum, maximum) each location stat's final value is held to (#5350).
# Lighting is signed (-2 pitch dark to +2 blinding); every other stat is non-negative, and its
# floor of 0 is the "counters never harm" guarantee (#1514). The weather and comfort axes run
# to tens of thousands because weather, wounds and magic all pour into one pool. Placeholders.
_STAT_BOUNDS: tuple[tuple[str, int, int], ...] = (
    (StatKey.CRIME, 0, 100),
    (StatKey.ORDER, 0, 100),
    (StatKey.CLEANLINESS, 0, 100),
    (StatKey.LIGHTING, -2, 2),
    (StatKey.NOISE, 0, 100),
    (StatKey.TRAFFIC, 0, 100),
    (StatKey.COLD, 0, 100_000),
    (StatKey.HEAT, 0, 100_000),
    (StatKey.WET, 0, 100_000),
    (StatKey.WIND, 0, 100_000),
    (StatKey.DRY, 0, 100_000),
    (StatKey.AMENITY, 0, 1_000_000),
    (StatKey.SUN, 0, 100_000),
)


def seed_opponent_tier_templates() -> None:
    """Create one ``OpponentTierTemplate`` per opponent tier, if missing (#5350).

    The tier's toughness offset is the point (a missing row raises where it is read); the
    other stats are the authored scaling defaults. Written from explicit values, never a
    factory, and create-if-missing so a staff retune survives.
    """
    for tier, stats in DEFAULT_TIER_TEMPLATES.items():
        OpponentTierTemplate.objects.get_or_create(tier=tier, defaults=stats)


def seed_effort_check_modifiers() -> None:
    """Create one ``EffortCheckModifier`` per effort level, if missing (#5350).

    A check at an effort level with no row raises, so every level needs one. Written from
    explicit values, never a factory, and create-if-missing so a staff retune survives.
    """
    for effort_level, modifier_value in _EFFORT_CHECK_MODIFIERS:
        EffortCheckModifier.objects.get_or_create(
            effort_level=effort_level, defaults={"modifier_value": modifier_value}
        )


def seed_location_stat_bounds() -> None:
    """Create one ``LocationStatBound`` per location stat, if missing (#5350).

    Reading a stat with no row raises, so every stat needs one. Written from explicit values,
    never a factory, and create-if-missing so a staff retune survives.
    """
    for stat_key, minimum, maximum in _STAT_BOUNDS:
        LocationStatBound.objects.get_or_create(
            stat_key=stat_key, defaults={"minimum": minimum, "maximum": maximum}
        )


def seed_value_rows() -> None:
    """Create the rows that hold tuning numbers the code used to hardcode (#5350).

    The tier, effort and stat bound rows. A missing row raises where it is read, and bootstrap,
    E2E and test databases run no migrations, so each needs them seeded.
    """
    seed_opponent_tier_templates()
    seed_effort_check_modifiers()
    seed_location_stat_bounds()


def seed_modifier_value_tables() -> None:
    """Create the example baseline, size fraction and taper rows for the check, stat and
    maneuver effect lanes, the pool and cap lanes' baselines, the cast-level rows and the
    tier toughness, effort and stat bound rows, if missing.

    No ``ModifierValue`` row is seeded: values are derived from the fractions and the
    baselines, and an override row is staff's to add.
    """
    seed_check_level_baselines()
    seed_pool_and_cap_lanes()
    seed_level_seam_tables()
    seed_value_rows()
    _seed_fractions(ModifierLane.CHECK)
    for lane, start, large_values in _LANE_SCALES:
        _seed_derived_lane(lane, start, large_values)
    for lane, kinds in taper_kinds_by_lane():
        _seed_taper(lane, kinds)
    for min_power, level in _CAST_POWER_LEVELS:
        CastPowerLevel.objects.get_or_create(min_power=min_power, defaults={"level": level})
    for success_level, shift in _CAST_OUTCOME_SHIFTS:
        CastOutcomeLevelShift.objects.get_or_create(
            success_level=success_level, defaults={"level_shift": shift}
        )
