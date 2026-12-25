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

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.checks.constants import ModifierLane, ModifierSize
from world.checks.exceptions import ModifierConfigError
from world.checks.factories import CheckTypeFactory
from world.checks.modifier_models import (
    LevelTier,
    ModifierLevelBaseline,
    ModifierSizeFraction,
)
from world.checks.modifier_values import (
    level_baseline,
    level_width,
    rank_band_share,
    tier_bonus,
)
from world.checks.scale_config import CheckScaleConfig
from world.checks.services import (
    compute_obstacle_rating,
    difficulty_level_for_points,
    difficulty_points,
    difficulty_step_points,
    level_opposition,
    level_points,
    level_strength,
)
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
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
        # Each test writes the tier rows it is about, and several start from none.
        LevelTier.objects.all().delete()

    @staticmethod
    def _tiers(tiers: dict[int, int]) -> None:
        for start, bonus in tiers.items():
            LevelTier.objects.create(start_level=start, bonus_points=bonus)

    @staticmethod
    def _share(share: Decimal) -> None:
        CheckScaleConfig.objects.update_or_create(pk=1, defaults={"level_share": share})

    def test_a_tier_is_worth_its_own_row_and_every_one_below_it(self) -> None:
        self.assertEqual([tier_bonus(level) for level in (1, 30)], [0, 0], "no tiers yet")
        self._tiers(SEEDED_TIERS)
        for level, bonus in ((1, 0), (5, 0), (6, 24), (10, 24), (11, 48), (30, 120), (45, 120)):
            with self.subTest(level=level):
                self.assertEqual(tier_bonus(level), bonus)

        raised = LevelTier.objects.get(start_level=11)
        raised.bonus_points = 40
        raised.save()
        self.assertEqual([tier_bonus(level) for level in (10, 11, 30)], [24, 64, 136])

    @settings(max_examples=30)
    @given(level=levels, tiers=tier_rows)
    # 18, 42, 50, 58 and 74 with no tiers; the jump at level 6 makes 58 into 82.
    @example(level=1, tiers={})
    @example(level=4, tiers={})
    @example(level=5, tiers={})
    @example(level=6, tiers={})
    @example(level=8, tiers={})
    @example(level=5, tiers=SEEDED_TIERS)
    @example(level=6, tiers=SEEDED_TIERS)
    def test_a_level_reads_the_same_strength_wherever_it_opposes(
        self, level: int, tiers: dict[int, int]
    ) -> None:
        self._tiers(tiers)
        strength = _baseline(level) + _jumps(level, tiers)

        self.assertEqual(level_strength(level), strength)
        self.assertEqual(difficulty_points(level), strength)
        self.assertEqual(level_opposition(CheckTypeFactory(), level=level), strength)

    def test_the_strengths_are_the_published_ones(self) -> None:
        opposed = CheckTypeFactory()
        for tiers, strengths in (
            ({}, {1: 18, 4: 42, 5: 50, 6: 58, 8: 74}),
            (SEEDED_TIERS, {5: 50, 6: 82}),
        ):
            self._tiers(tiers)
            for level, strength in strengths.items():
                with self.subTest(level=level, tiered=bool(tiers)):
                    self.assertEqual(difficulty_points(level), strength)
                    self.assertEqual(level_opposition(opposed, level=level), strength)

    @settings(max_examples=30)
    @given(level=levels, tiers=tier_rows, share=st.integers(min_value=0, max_value=1000))
    @example(level=30, tiers=SEEDED_TIERS, share=500)
    def test_a_level_she_rolls_with_adds_its_share_and_the_whole_jump(
        self, level: int, tiers: dict[int, int], share: int
    ) -> None:
        self._tiers(tiers)
        level_share = Decimal(share) / 1000
        self._share(level_share)

        self.assertEqual(
            level_points(level), _half_up(level_share * _baseline(level)) + _jumps(level, tiers)
        )

    def test_the_level_terms_are_the_published_ones(self) -> None:
        half = Decimal("0.5")
        self._share(half)
        for level, points in ((1, 9), (6, 29), (11, 49), (30, 125)):
            with self.subTest(level=level):
                self.assertEqual(level_points(level), points)
        # A quarter of 98 is 24.5, which rounds up.
        self._share(Decimal("0.25"))
        self.assertEqual(level_points(11), 25)
        # Half of 58 is 29, and the jump of 24 is not halved.
        self._share(half)
        self._tiers(SEEDED_TIERS)
        self.assertEqual([level_points(5), level_points(6)], [25, 53])

    def test_ordinary_skills_make_her_even_with_an_npc_of_her_level(self) -> None:
        """Her skills supply the half of the baseline her level leaves (#5093)."""
        self._share(Decimal("0.5"))
        self._tiers(SEEDED_TIERS)
        opposed = CheckTypeFactory()
        for level, skills in ((5, 25), (6, 29), (11, 49), (26, 109), (30, 125)):
            with self.subTest(level=level):
                self.assertEqual(
                    level_points(level) + skills, level_opposition(opposed, level=level)
                )

    def test_a_weakened_obstacle_stands_half_a_level_lower(self) -> None:
        """A Large debuff laid at level 11 is worth half of its 8 points: 98 less 4 (#5093)."""
        ModifierSizeFraction.objects.update_or_create(
            lane=ModifierLane.CHECK, size=ModifierSize.LARGE, defaults={"fraction": Decimal("0.5")}
        )
        npc, check_type, weakened = (
            CharacterFactory(),
            CheckTypeFactory(),
            ConditionTemplateFactory(),
        )
        ConditionCheckModifierFactory(condition=weakened, check_type=check_type, modifier_value=-1)
        self.assertEqual(compute_obstacle_rating(npc, check_type, level_override=11), 98)

        ConditionInstanceFactory(
            target=npc, condition=weakened, modifier_level=11, modifier_size=ModifierSize.LARGE
        )
        self.assertEqual(compute_obstacle_rating(npc, check_type, level_override=11), 94)

    def test_level_zero_asks_nothing_and_adds_nothing(self) -> None:
        self._tiers(SEEDED_TIERS)
        check_type = CheckTypeFactory(name="<level strength>")
        self.assertEqual(difficulty_points(0), 0)
        self.assertEqual(level_opposition(check_type, level=0), 0)
        self.assertEqual(level_points(0), 0)
        self.assertEqual(difficulty_level_for_points(0), 0)
        self.assertEqual(difficulty_step_points(0, 0), 0)

    def test_each_level_reads_its_own_row_and_the_step_to_the_next(self) -> None:
        """The ladder's rows are 18 and 8 more a level; below 0 they are read negated (#5350)."""
        for level, baseline in (
            (0, 0),
            (4, 42),
            (11, 98),
            (30, 250),
            (-1, -18),
            (-3, -34),
            (-30, -250),
        ):
            with self.subTest(level=level):
                self.assertEqual(level_baseline(level), baseline)
        self.assertEqual([level_width(level) for level in (0, 1, 11, 29, -1)], [18, 8, 8, 8, 8])

    def test_the_top_row_has_no_step_and_no_level_stands_in_for_a_missing_one(self) -> None:
        for read, level in (
            (level_baseline, 31),
            (level_baseline, -31),
            (level_width, 30),
            (level_width, 45),
        ):
            with (
                self.subTest(read=read.__name__, level=level),
                self.assertRaises(ModifierConfigError),
            ):
                read(level)
        # A lane with one row, and one with none.
        ModifierLevelBaseline.objects.filter(
            lane__in=(ModifierLane.STAT, ModifierLane.DAMAGE)
        ).delete()
        ModifierLevelBaseline.objects.create(lane=ModifierLane.STAT, level=1, baseline=5)
        with self.assertRaises(ModifierConfigError):
            level_width(1, ModifierLane.STAT)
        with self.assertRaises(ModifierConfigError):
            level_baseline(3, ModifierLane.DAMAGE)

    @settings(max_examples=30)
    @given(past=st.integers(min_value=1, max_value=20))
    @example(past=3)
    def test_a_level_past_the_ladder_is_an_error(self, past: int) -> None:
        for read in (difficulty_points, level_points, level_width):
            with self.assertRaises(ModifierConfigError):
                read(TOP + past)

    def test_the_steps_are_the_published_ones(self) -> None:
        for tenths, points in ((10, 8), (5, 4), (3, 2), (Decimal("1.5"), 1), (-10, -8)):
            with self.subTest(tenths=tenths):
                self.assertEqual(difficulty_step_points(tenths, 5), points)

    @settings(max_examples=30)
    @given(tiers=tier_rows, level=st.integers(min_value=1, max_value=TOP - 1), tenths=st.integers())
    @example(tiers=SEEDED_TIERS, level=5, tenths=10)
    @example(tiers=SEEDED_TIERS, level=6, tenths=10)
    def test_a_step_is_tenths_of_a_plain_level_whatever_the_tiers(
        self, tiers: dict[int, int], level: int, tenths: int
    ) -> None:
        """A tier jump makes a level stronger, and never makes a level wider."""
        tenths = max(-1000, min(1000, tenths))
        self._tiers(tiers)
        self.assertEqual(level_width(level), 8)
        for asked in (tenths, Decimal(tenths) / 4):
            self.assertEqual(
                difficulty_step_points(asked, level), _half_up(Decimal(asked) * 8 / 10)
            )

    @settings(max_examples=30)
    @given(points=st.integers(min_value=-50, max_value=1000), tiered=st.booleans())
    def test_points_read_as_the_nearest_level_and_the_lower_on_a_tie(
        self, points: int, tiered: bool
    ) -> None:
        tiers = SEEDED_TIERS if tiered else {}
        self._tiers(tiers)
        gaps = [abs(points - (_baseline(level) + _jumps(level, tiers))) for level in range(TOP + 1)]
        self.assertEqual(difficulty_level_for_points(points), gaps.index(min(gaps)))

    def test_the_nearest_levels_are_the_published_ones(self) -> None:
        # 9 is as far from level 0 as from level 1; 46 is as far from level 4 as from level 5.
        plain = {5: 0, 9: 0, 10: 1, 15: 1, 45: 4, 46: 4, 47: 5, 50: 5, 58: 6, 10_000: 30}
        for points, level in plain.items():
            with self.subTest(points=points):
                self.assertEqual(difficulty_level_for_points(points), level)
        # Across a tier start level 5 is 50 and level 6 is 82, so 66 is the tie.
        self._tiers(SEEDED_TIERS)
        for points, level in ((65, 5), (66, 5), (67, 6)):
            with self.subTest(points=points, tiered=True):
                self.assertEqual(difficulty_level_for_points(points), level)

    def test_every_level_reads_back_from_its_own_strength(self) -> None:
        self._tiers(SEEDED_TIERS)
        self.assertEqual(
            [difficulty_level_for_points(difficulty_points(level)) for level in range(1, TOP + 1)],
            list(range(1, TOP + 1)),
        )

    def test_a_half_rank_is_half_of_the_width_a_total_stands_in(self) -> None:
        half = Decimal("0.50")
        # 245 is rank 29, and nothing past the last row at 250 has a width.
        for total, share in ((58, half), (245, half), (250, None), (262, None), (370, None)):
            with self.subTest(total=total):
                self.assertEqual(rank_band_share(4, total), share)

    @settings(max_examples=30)
    @given(points=st.integers(min_value=-40, max_value=40), total=st.integers(0, 400))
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
    @classmethod
    def setUpTestData(cls) -> None:
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK).delete()
        LevelTier.objects.all().delete()

    @settings(max_examples=30)
    @given(level=st.integers(min_value=0, max_value=60), points=st.integers(0, 500))
    @example(level=5, points=50)
    @example(level=6, points=50)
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
