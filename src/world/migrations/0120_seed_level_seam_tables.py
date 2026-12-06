"""Seed the placeholder level seam tables where they are empty (#5424).

Data only. The level shape reads the damage and healing ranges, health, toughness and the
barrier pool from ``ModifierLevelBaseline`` rows of seven lanes, the share a roll's success level
adds from ``ImpactGradeShare``, the percent mitigation takes off from ``MitigationByGap``, and
the anima cost multiplier from ``AnimaCostMultiplier``. A database that never ran the seed has
none of them, and every damage path then raises ``ModifierConfigError``. This migration
writes each lane or table only while it holds no row, so a staff retune is never overwritten, and
it adds every modifier size's fraction to each sized lane where the (lane, size) row is
missing. It touches no row that exists.

The values are copied as literals from ``world/seeds/modifier_values.py``
(``seed_level_seam_tables`` and ``seed_anima_cost_multipliers``, with ``_SIZE_FRACTIONS``), so
the migration reads the same as the seed did when it was written and does not change when the
seed does. Every number is a placeholder for staff to tune. The reverse deletes only what has no
place before this migration: the baselines of the new lanes and the fractions of the new sizes.
Rows of the older lanes and tables stay, because a row staff may have edited cannot be told
apart from one this wrote.
"""

# seed-data-ok: carries the level tables the level shape reads into a database that never ran
# the seed, and writes only where a lane or table is empty.
from decimal import Decimal

from django.db import migrations

# (level, baseline) at levels 1-30, from ``_damage_range_baselines``.
_DAMAGE_MIN = (
    (1, 10),
    (2, 15),
    (3, 22),
    (4, 34),
    (5, 51),
    (6, 76),
    (7, 114),
    (8, 171),
    (9, 257),
    (10, 385),
    (11, 577),
    (12, 866),
    (13, 1299),
    (14, 1948),
    (15, 2922),
    (16, 4383),
    (17, 6574),
    (18, 9861),
    (19, 14791),
    (20, 22187),
    (21, 33280),
    (22, 49920),
    (23, 74880),
    (24, 112320),
    (25, 168480),
    (26, 252720),
    (27, 379079),
    (28, 568619),
    (29, 852928),
    (30, 1279393),
)
_DAMAGE_MAX = (
    (1, 15),
    (2, 22),
    (3, 34),
    (4, 51),
    (5, 76),
    (6, 114),
    (7, 171),
    (8, 256),
    (9, 384),
    (10, 576),
    (11, 864),
    (12, 1296),
    (13, 1944),
    (14, 2916),
    (15, 4374),
    (16, 6561),
    (17, 9842),
    (18, 14762),
    (19, 22143),
    (20, 33215),
    (21, 49823),
    (22, 74734),
    (23, 112101),
    (24, 168151),
    (25, 252227),
    (26, 378340),
    (27, 567510),
    (28, 851266),
    (29, 1276899),
    (30, 1915348),
)
# From ``_health_baselines``.
_HEALTH = (
    (1, 20),
    (2, 25),
    (3, 30),
    (4, 38),
    (5, 47),
    (6, 59),
    (7, 73),
    (8, 92),
    (9, 114),
    (10, 143),
    (11, 179),
    (12, 224),
    (13, 279),
    (14, 349),
    (15, 437),
    (16, 546),
    (17, 682),
    (18, 853),
    (19, 1066),
    (20, 1332),
    (21, 1665),
    (22, 2082),
    (23, 2602),
    (24, 3253),
    (25, 4066),
    (26, 5082),
    (27, 6353),
    (28, 7941),
    (29, 9926),
    (30, 12408),
)
# From ``_barrier_baselines``.
_BARRIER_POOL = (
    (1, 18),
    (2, 27),
    (3, 40),
    (4, 60),
    (5, 90),
    (6, 135),
    (7, 203),
    (8, 304),
    (9, 456),
    (10, 683),
    (11, 1025),
    (12, 1538),
    (13, 2307),
    (14, 3460),
    (15, 5190),
    (16, 7785),
    (17, 11677),
    (18, 17516),
    (19, 26274),
    (20, 39410),
    (21, 59116),
    (22, 88674),
    (23, 133010),
    (24, 199515),
    (25, 299273),
    (26, 448910),
    (27, 673364),
    (28, 1010047),
    (29, 1515070),
    (30, 2272605),
)
# The check lane's rank ladder (``_LEVEL_BASELINES``), which toughness equals.
_TOUGHNESS = (
    (1, 18),
    (2, 26),
    (3, 34),
    (4, 42),
    (5, 50),
    (6, 58),
    (7, 66),
    (8, 74),
    (9, 82),
    (10, 90),
    (11, 98),
    (12, 106),
    (13, 114),
    (14, 122),
    (15, 130),
    (16, 138),
    (17, 146),
    (18, 154),
    (19, 162),
    (20, 170),
    (21, 178),
    (22, 186),
    (23, 194),
    (24, 202),
    (25, 210),
    (26, 218),
    (27, 226),
    (28, 234),
    (29, 242),
    (30, 250),
)

# The lane value (``ModifierLane``) and the rows it is seeded with. Healing copies the damage
# range.
_LANE_ROWS: tuple[tuple[str, tuple[tuple[int, int], ...]], ...] = (
    ("damage_min", _DAMAGE_MIN),
    ("damage_max", _DAMAGE_MAX),
    ("healing_min", _DAMAGE_MIN),
    ("healing_max", _DAMAGE_MAX),
    ("health", _HEALTH),
    ("toughness", _TOUGHNESS),
    ("barrier_pool", _BARRIER_POOL),
)

# (success level, share of a level), from ``_IMPACT_GRADE_SHARES``.
_IMPACT_GRADE_SHARES = ((0, Decimal(0)), (1, Decimal("0.3")), (2, Decimal(1)))

# (gap, percent taken off), from ``_MITIGATION_BY_GAP``.
_MITIGATION_BY_GAP = (
    (Decimal(-2), Decimal(80)),
    (Decimal(-1), Decimal(60)),
    (Decimal(0), Decimal(40)),
    (Decimal(1), Decimal(25)),
    (Decimal(2), Decimal(15)),
    (Decimal(3), Decimal(5)),
    (Decimal(4), Decimal(0)),
)

# (gap, multiplier), from ``_ANIMA_COST_MULTIPLIERS``.
_ANIMA_COST_MULTIPLIERS = (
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

# The sized lanes (``ModifierLane`` values) and every size's fraction, from ``_SIZE_FRACTIONS``
# (Minor keeps its 0.125; every other size is its percent of a level). Only a missing
# (lane, size) pair is written, so a staff retune of an existing row stands and a lane that
# holds no fraction at all gets the whole ladder.
_SIZED_LANES = ("check", "stat", "damage", "to_hit", "partial_protection")
_SIZE_FRACTIONS = (
    (1, Decimal("0.01")),
    (3, Decimal("0.03")),
    (6, Decimal("0.06")),
    (12, Decimal("0.125")),
    (18, Decimal("0.18")),
    (25, Decimal("0.25")),
    (37, Decimal("0.37")),
    (50, Decimal("0.5")),
    (75, Decimal("0.75")),
    (100, Decimal(1)),
    (150, Decimal("1.5")),
    (200, Decimal(2)),
    (300, Decimal(3)),
)


def seed_level_seam_tables(apps, schema_editor) -> None:
    baseline = apps.get_model("arxii", "ModifierLevelBaseline")
    for lane, rows in _LANE_ROWS:
        if baseline.objects.filter(lane=lane).exists():
            continue
        baseline.objects.bulk_create(
            [baseline(lane=lane, level=level, baseline=value) for level, value in rows]
        )

    impact = apps.get_model("arxii", "ImpactGradeShare")
    if not impact.objects.exists():
        impact.objects.bulk_create(
            [impact(success_level=level, share=share) for level, share in _IMPACT_GRADE_SHARES]
        )
    mitigation = apps.get_model("arxii", "MitigationByGap")
    if not mitigation.objects.exists():
        mitigation.objects.bulk_create(
            [mitigation(gap=gap, percent=percent) for gap, percent in _MITIGATION_BY_GAP]
        )
    anima = apps.get_model("arxii", "AnimaCostMultiplier")
    if not anima.objects.exists():
        anima.objects.bulk_create(
            [anima(gap=gap, multiplier=value) for gap, value in _ANIMA_COST_MULTIPLIERS]
        )

    fraction = apps.get_model("arxii", "ModifierSizeFraction")
    held = set(fraction.objects.values_list("lane", "size"))
    fraction.objects.bulk_create(
        [
            fraction(lane=lane, size=size, fraction=value)
            for lane in _SIZED_LANES
            for size, value in _SIZE_FRACTIONS
            if (lane, size) not in held
        ]
    )


_OLD_SIZES = (12, 25, 50, 75, 100)
_NEW_LANES = (
    "damage_min",
    "damage_max",
    "toughness",
    "healing_min",
    "healing_max",
    "barrier_pool",
    "health",
)


def unseed_level_seam_tables(apps, schema_editor) -> None:
    fraction = apps.get_model("arxii", "ModifierSizeFraction")
    fraction.objects.exclude(size__in=_OLD_SIZES).delete()
    baseline = apps.get_model("arxii", "ModifierLevelBaseline")
    baseline.objects.filter(lane__in=_NEW_LANES).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0119_remove_damage_budget_and_strain"),
    ]

    operations = [
        migrations.RunPython(seed_level_seam_tables, unseed_level_seam_tables),
    ]
