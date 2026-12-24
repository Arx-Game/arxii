"""Fuzz: how strong a level is, with its tier jumps, and the level nearest a number (#5093).

The rules, from ADR-5093 and the spec:

- a level's strength is its baseline (18 points at level 1, 8 more each level) plus the bonus of
  every tier it has reached, added in full;
- an NPC opposes with its level's strength, and a difficulty staff write as a level asks the same;
- a character's level adds a share of the baseline to every roll, and the whole of the tier bonus:
  the share never cuts the jump;
- level 0 is no difficulty and adds nothing, and a database with no ladder reads 0;
- a level past the authored ladder is an error, never a guess;
- a number of points reads as the level whose strength is nearest, the lower one on a tie.

Every expected number is worked from those sentences.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.factories import CheckTypeFactory
from world.checks.modifier_models import LevelTier, ModifierLevelBaseline
from world.checks.modifier_values import level_width, rank_band_share, tier_bonus
from world.checks.scale_config import CheckScaleConfig
from world.checks.services import (
    difficulty_level_for_points,
    difficulty_points,
    difficulty_step_points,
    level_opposition,
    level_points,
    level_strength,
)
from world.seeds.modifier_values import seed_level_tiers
from world.traits.factories import ensure_level_ladder

TOP = 30
#: The seeded jumps: 24 points at each of these levels (#5093).
SEEDED_TIERS = dict.fromkeys((6, 11, 16, 21, 26), 24)

levels = st.integers(min_value=1, max_value=TOP)
tier_rows = st.dictionaries(
    st.integers(min_value=1, max_value=TOP), st.integers(min_value=0, max_value=60), max_size=5
)


def _half_up(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def _baseline(level: int) -> int:
    return 18 + 8 * (level - 1) if level else 0


def _jumps(level: int, tiers: dict[int, int]) -> int:
    return sum(bonus for start, bonus in tiers.items() if start <= level)


class ALevelIsItsBaselineAndTheTiersItHasReached(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()

    @staticmethod
    def _tiers(tiers: dict[int, int]) -> None:
        for start, bonus in tiers.items():
            LevelTier.objects.create(start_level=start, bonus_points=bonus)

    @given(level=levels, tiers=tier_rows, share=st.integers(min_value=0, max_value=1000))
    @example(level=5, tiers=SEEDED_TIERS, share=500)
    @example(level=6, tiers=SEEDED_TIERS, share=500)
    @example(level=30, tiers=SEEDED_TIERS, share=500)
    # A quarter of 98 is 24.5, which rounds up.
    @example(level=11, tiers={}, share=250)
    def test_a_level_reads_the_same_strength_wherever_it_opposes_and_a_share_when_it_rolls(
        self, level: int, tiers: dict[int, int], share: int
    ) -> None:
        self._tiers(tiers)
        jumps = _jumps(level, tiers)
        strength = _baseline(level) + jumps
        check_type = CheckTypeFactory(name="<level strength>")

        self.assertEqual(tier_bonus(level), jumps)
        self.assertEqual(level_strength(level), strength)
        self.assertEqual(difficulty_points(level), strength)
        self.assertEqual(level_opposition(check_type, level=level), strength)

        level_share = Decimal(share) / 1000
        CheckScaleConfig.objects.update_or_create(pk=1, defaults={"level_share": level_share})
        self.assertEqual(level_points(level), _half_up(level_share * _baseline(level)) + jumps)

    def test_level_zero_asks_nothing_and_adds_nothing(self) -> None:
        self._tiers(SEEDED_TIERS)
        check_type = CheckTypeFactory(name="<level strength>")
        self.assertEqual(difficulty_points(0), 0)
        self.assertEqual(level_opposition(check_type, level=0), 0)
        self.assertEqual(level_points(0), 0)
        self.assertEqual(difficulty_level_for_points(0), 0)

    @given(past=st.integers(min_value=1, max_value=20))
    def test_a_level_past_the_ladder_is_an_error(self, past: int) -> None:
        for read in (difficulty_points, level_points, level_width):
            with self.assertRaises(ModifierConfigError):
                read(TOP + past)

    @given(tiers=tier_rows, level=st.integers(min_value=1, max_value=TOP - 1), tenths=st.integers())
    @example(tiers=SEEDED_TIERS, level=5, tenths=3)
    @example(tiers=SEEDED_TIERS, level=5, tenths=-10)
    def test_a_step_is_tenths_of_a_plain_level_whatever_the_tiers(
        self, tiers: dict[int, int], level: int, tenths: int
    ) -> None:
        """A tier jump makes a level stronger, and never makes a level wider."""
        tenths = max(-1000, min(1000, tenths))
        self._tiers(tiers)
        for asked in (tenths, Decimal(tenths) / 4):
            self.assertEqual(
                difficulty_step_points(asked, level), _half_up(Decimal(asked) * 8 / 10)
            )

    @given(points=st.integers(min_value=-50, max_value=1000), tiered=st.booleans())
    # 9 is as far from level 0 as from level 1; 46 is as far from level 4 as from level 5.
    @example(points=9, tiered=False)
    @example(points=46, tiered=False)
    # Across a tier start level 5 is 50 and level 6 is 82, so 66 is the tie.
    @example(points=66, tiered=True)
    @example(points=67, tiered=True)
    @example(points=1000, tiered=True)
    def test_points_read_as_the_nearest_level_and_the_lower_on_a_tie(
        self, points: int, tiered: bool
    ) -> None:
        tiers = SEEDED_TIERS if tiered else {}
        self._tiers(tiers)
        gaps = [abs(points - (_baseline(level) + _jumps(level, tiers))) for level in range(TOP + 1)]
        self.assertEqual(difficulty_level_for_points(points), gaps.index(min(gaps)))

    @given(points=st.integers(min_value=-40, max_value=40), total=st.integers(0, 400))
    @example(points=4, total=245)
    @example(points=4, total=250)
    @example(points=9, total=5)
    def test_a_modifier_reads_as_a_share_of_the_level_a_total_stands_at(
        self, points: int, total: int
    ) -> None:
        """Rank 0 is 18 points wide, every rank above it 8, and the top rank has no width."""
        share = rank_band_share(points, total)
        if total >= _baseline(TOP):
            self.assertIsNone(share)
        else:
            width = 18 if total < 18 else 8
            self.assertEqual(share, (Decimal(points) / width).quantize(Decimal("0.01")))


class WithNoLadderNothingScales(HypothesisTestCase):
    @given(level=st.integers(min_value=0, max_value=60), points=st.integers(0, 500))
    def test_a_database_with_no_ladder_reads_zero_even_with_tiers(
        self, level: int, points: int
    ) -> None:
        self.assertFalse(ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK).exists())
        LevelTier.objects.create(start_level=1, bonus_points=24)

        self.assertEqual(level_points(level), 0)
        self.assertEqual(difficulty_points(level), 0)
        self.assertEqual(difficulty_step_points(10, level), 0)
        self.assertEqual(difficulty_level_for_points(points), 0)


class TheSeededTiers(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_level_tiers()

    def test_level_three_has_a_row_at_zero_for_staff_to_raise(self) -> None:
        self.assertEqual(
            list(LevelTier.objects.values_list("start_level", "bonus_points")),
            [(3, 0), (6, 24), (11, 24), (16, 24), (21, 24), (26, 24)],
        )

    @given(level=st.integers(min_value=1, max_value=60))
    @example(level=5)
    @example(level=6)
    def test_each_tier_from_level_six_is_worth_twenty_four(self, level: int) -> None:
        self.assertEqual(tier_bonus(level), _jumps(level, SEEDED_TIERS))
