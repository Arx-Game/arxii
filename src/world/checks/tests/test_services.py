"""Tests for check resolution services."""

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import (
    CheckCategoryFactory,
    CheckTypeAspectFactory,
    CheckTypeCapabilityModifierFactory,
    CheckTypeFactory,
    CheckTypeTraitFactory,
    create_resistance_check_types,
)
from world.checks.services import (
    _calculate_aspect_bonus,
    _calculate_capability_points,
    _compute_check_breakdown,
    chart_has_success_outcomes,
    compute_resist_increment,
    perform_check,
    perform_check_with_modifiers,
    preview_check_difficulty,
)
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import PathFactory
from world.classes.models import Aspect, PathAspect, PathStage
from world.conditions.factories import CapabilityTypeFactory
from world.fatigue.constants import EffortLevel
from world.progression.models import CharacterPathHistory, DevelopmentPoints, WeeklySkillUsage
from world.progression.services.skill_development import calculate_check_dev_points
from world.traits.factories import CheckSystemSetupFactory, ensure_check_rank, ensure_level_ladder
from world.traits.models import (
    CharacterTraitValue,
    PointConversionRange,
    ResultChart,
    Trait,
    TraitCategory,
    TraitType,
)

# Half of level 1's 18-point baseline: the level term of a character with no class level row
# on the standard ladder (``ensure_level_ladder``, level share 0.5).
LEVEL_ONE_TERM = 9


class CalculateAspectBonusTests(TestCase):
    """Test aspect bonus calculation from path weights, sized by a level's width (#5093)."""

    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()
        cls.character = CharacterSheetFactory().character
        cls.path = PathFactory(name="TestSpyPath", stage=PathStage.PROSPECT, minimum_level=1)
        cls.intrigue = Aspect.objects.create(name="test_svc_intrigue")
        cls.subterfuge = Aspect.objects.create(name="test_svc_subterfuge")
        PathAspect.objects.create(character_path=cls.path, aspect=cls.intrigue, weight=2)
        PathAspect.objects.create(character_path=cls.path, aspect=cls.subterfuge, weight=1)
        CharacterPathHistory.objects.create(character=cls.character.sheet_data, path=cls.path)
        cls.check_type = CheckTypeFactory(name="TestSpyCheck")

    def test_aspect_bonus_with_matching_path(self):
        """The best match (check_weight * path_weight * level's width) in full, plus the
        average of the others, rounded half up (#4775). With two matches that is both."""
        CheckTypeAspectFactory(
            check_type=self.check_type,
            aspect=self.intrigue,
            weight=Decimal("1.0"),
        )
        CheckTypeAspectFactory(
            check_type=self.check_type,
            aspect=self.subterfuge,
            weight=Decimal("0.5"),
        )
        # Level 3 is 8 points wide on the standard ladder: intrigue = 1.0 * 2 * 8 = 16,
        # subterfuge = 0.5 * 1 * 8 = 4
        bonus = _calculate_aspect_bonus(self.character, self.check_type, level=3)
        assert bonus == 20

    @tag("regression")
    def test_highest_aspect_counts_in_full_and_the_others_are_averaged(self):
        """Regression for #4775. The owner's rule: the best matching aspect counts in full,
        plus the average of the other matching aspects. An aspect the path does not weight,
        and a row worth nothing, are left out of the average."""
        disguise = Aspect.objects.create(name="test_svc_disguise")
        performance = Aspect.objects.create(name="test_svc_performance")
        PathAspect.objects.create(character_path=self.path, aspect=disguise, weight=1)
        check = CheckTypeFactory(name="CommandLikeCheck")
        CheckTypeAspectFactory(check_type=check, aspect=self.intrigue, weight=Decimal("1.0"))
        CheckTypeAspectFactory(check_type=check, aspect=self.subterfuge, weight=Decimal("0.5"))
        CheckTypeAspectFactory(check_type=check, aspect=disguise, weight=Decimal("1.0"))
        # The path does not weight performance, so it is not one of the character's aspects.
        CheckTypeAspectFactory(check_type=check, aspect=performance, weight=Decimal("1.0"))
        # Level 3 is 8 wide: intrigue 1.0 * 2 * 8 = 16 in full, then the average of
        # subterfuge 0.5 * 1 * 8 = 4 and disguise 1.0 * 1 * 8 = 8, which is 6. The sum was 28.
        assert _calculate_aspect_bonus(self.character, check, level=3) == 22

    @tag("regression")
    def test_a_single_matching_aspect_counts_alone(self):
        """Regression for #4775: one match is that match, with nothing averaged in."""
        check = CheckTypeFactory(name="OneAspectCheck")
        CheckTypeAspectFactory(check_type=check, aspect=self.intrigue, weight=Decimal("1.0"))
        CheckTypeAspectFactory(check_type=check, aspect=self.subterfuge, weight=Decimal(0))
        # 1.0 * 2 * 8 = 16; the zero-weight subterfuge row is not averaged in as a 0.
        assert _calculate_aspect_bonus(self.character, check, level=3) == 16

    def test_aspect_bonus_zero_with_no_path(self):
        other_char = CharacterFactory()
        CheckTypeAspectFactory(
            check_type=self.check_type,
            aspect=self.intrigue,
            weight=Decimal("1.0"),
        )
        bonus = _calculate_aspect_bonus(other_char, self.check_type, level=1)
        assert bonus == 0

    def test_aspect_bonus_zero_with_no_matching_aspects(self):
        unrelated = Aspect.objects.create(name="test_svc_unrelated")
        check = CheckTypeFactory(name="UnrelatedCheck")
        CheckTypeAspectFactory(check_type=check, aspect=unrelated, weight=Decimal("1.0"))
        bonus = _calculate_aspect_bonus(self.character, self.check_type, level=3)
        # self.check_type has no aspects at this point (other tests use setUpTestData
        # but this test uses a different check_type)
        assert bonus == 0

    def test_aspect_bonus_rounds_half_up(self):
        check = CheckTypeFactory(name="RoundingCheck")
        CheckTypeAspectFactory(
            check_type=check,
            aspect=self.subterfuge,
            weight=Decimal("0.35"),
        )
        # 0.35 * 1 * 8 = 2.8 -> 3 (a truncating sum would read 2)
        bonus = _calculate_aspect_bonus(self.character, check, level=3)
        assert bonus == 3

    def test_aspect_bonus_zero_below_level_one(self):
        CheckTypeAspectFactory(
            check_type=self.check_type,
            aspect=self.intrigue,
            weight=Decimal("1.0"),
        )
        assert _calculate_aspect_bonus(self.character, self.check_type, level=0) == 0


class CalculateCapabilityPointsTests(TestCase):
    """Test _calculate_capability_points: authored CheckTypeCapabilityModifier folding (#2505)."""

    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()
        cls.check_type = CheckTypeFactory(name="test_svc_capability_check")
        cls.capability = CapabilityTypeFactory(name="test_svc_fire_control", innate_level_tenths=10)

    def test_authored_row_shifts_points_by_weighted_deviation(self):
        """An authored row contributes weight * the points between the innate level and the
        effective level, walking the ladder (18 + 8 per level) from the holder's level 1."""
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        target = ModifierTargetFactory(target_capability=self.capability)
        CharacterModifierFactory(character=sheet, target=target, value=5)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=self.capability,
            weight=Decimal("2.0"),
        )
        # +5 points is 5/18 of the first step: level 1.2778. The walk from level 1 (18 points)
        # reaches 18 + 5/18 * 8 = 20.22, so 2.22 points -> 2; weight 2.0 -> 4
        points = _calculate_capability_points(character, self.check_type)
        assert points == 4

    def test_no_authored_row_returns_zero_even_with_huge_capability_value(self):
        """CURATED GATE: a huge capability value has zero effect with no authored row."""
        character = CharacterFactory()
        CharacterSheetFactory(character=character)
        huge_capability = CapabilityTypeFactory(
            name="test_svc_huge_unlisted_capability", innate_level_tenths=199998
        )
        # No CheckTypeCapabilityModifier links huge_capability to self.check_type.
        assert huge_capability.innate_level_tenths == 199998
        points = _calculate_capability_points(character, self.check_type)
        assert points == 0

    def test_weight_rounding_truncates_toward_zero(self):
        """weight=0.5 truncates the product toward zero."""
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        odd_capability = CapabilityTypeFactory(
            name="test_svc_odd_capability", innate_level_tenths=0
        )
        target = ModifierTargetFactory(target_capability=odd_capability)
        CharacterModifierFactory(character=sheet, target=target, value=12)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=odd_capability,
            weight=Decimal("0.5"),
        )
        # 12 points is 12/18 of the first step; from level 1 the walk is 12/18 * 8 = 5.33 -> 5;
        # 0.5 * 5 = 2.5 -> int = 2
        points = _calculate_capability_points(character, self.check_type)
        assert points == 2

    def test_sheetless_character_returns_zero_without_raising(self):
        """A character with no CharacterSheet (sheet_data) contributes 0, never raises."""
        character = CharacterFactory()
        # No CharacterSheetFactory(character=character) — sheet_data is absent.
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=self.capability,
            weight=Decimal("2.0"),
        )
        points = _calculate_capability_points(character, self.check_type)
        assert points == 0

    def test_folds_into_compute_check_breakdown_total_points(self):
        """capability_points is folded into total_points exactly like trait_points."""
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        target = ModifierTargetFactory(target_capability=self.capability)
        CharacterModifierFactory(character=sheet, target=target, value=5)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=self.capability,
            weight=Decimal("2.0"),
        )
        breakdown = _compute_check_breakdown(
            character,
            self.check_type,
            target_difficulty=0,
            extra_modifiers=0,
            effort_level=None,
            fatigue_penalty=0,
            specialization=None,
        )
        assert breakdown.capability_points == 4
        # total = capability_points(4) + level_points(9: half of level 1's baseline, the
        # default level for a character with no CharacterClassLevel row) (#2707, #5093)
        assert breakdown.total_points == 4 + LEVEL_ONE_TERM

    def test_unimpaired_character_contributes_zero(self):
        """D3: an unimpaired level contributes exactly 0 — no inflation."""
        character = CharacterFactory()
        CharacterSheetFactory(character=character)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=self.capability,
            weight=Decimal("2.0"),
        )
        # unimpaired: level == innate level -> gap 0 -> 2.0 * 0 == 0
        points = _calculate_capability_points(character, self.check_type)
        assert points == 0

    def test_impaired_character_contributes_negative(self):
        """D3: a condition-free character with a negative CharacterModifier goes negative."""
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        impaired = CapabilityTypeFactory(name="test_svc_impaired_sense", innate_level_tenths=10)
        target = ModifierTargetFactory(target_capability=impaired)
        CharacterModifierFactory(character=sheet, target=target, value=-5)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=impaired,
            weight=Decimal("2.0"),
        )
        # -5 points off level 1 stays below it, where the ladder is 18 points a level, so it
        # walks 0.7222 * 18 = 13 -> -5 points from level 1; 2.0 * -5 == -10
        points = _calculate_capability_points(character, self.check_type)
        assert points == -10

    def test_superhuman_capability_contributes_large_positive(self):
        """D1: an uncapped ladder means a huge value produces a huge bonus."""
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        mythic = CapabilityTypeFactory(name="test_svc_mythic_endurance", innate_level_tenths=10)
        target = ModifierTargetFactory(target_capability=mythic)
        CharacterModifierFactory(character=sheet, target=target, value=195)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=mythic,
            weight=Decimal("1.0"),
        )
        # +195 points reaches level 23.125 on the ladder, so the capability stands at level
        # 24.125 (baseline 203 at 24.125) against level 1's 18: 185 points; 1.0 * 185
        points = _calculate_capability_points(character, self.check_type)
        assert points == 185

    def test_baseline_zero_capability_math_is_unchanged(self):
        """D3 is a no-op for a capability with no innate level: the gap is the whole level."""
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        granted = CapabilityTypeFactory(name="test_svc_granted_only", innate_level_tenths=0)
        target = ModifierTargetFactory(target_capability=granted)
        CharacterModifierFactory(character=sheet, target=target, value=5)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type,
            capability=granted,
            weight=Decimal("2.0"),
        )
        # +5 points is 5/18 of a level; the walk from level 1 reaches 2.22 points -> 2; 2.0 * 2
        points = _calculate_capability_points(character, self.check_type)
        assert points == 4

    def test_mixed_sign_rows_allocation_sums_to_total(self):
        """Provenance rows must sum EXACTLY to the roll total when signs are mixed."""
        from world.checks.constants import ModifierSourceKind
        from world.checks.services import collect_check_modifiers
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        up = CapabilityTypeFactory(name="test_svc_mixed_up", innate_level_tenths=10)
        down = CapabilityTypeFactory(name="test_svc_mixed_down", innate_level_tenths=10)
        up_target = ModifierTargetFactory(target_capability=up)
        down_target = ModifierTargetFactory(target_capability=down)
        CharacterModifierFactory(character=sheet, target=up_target, value=3)
        CharacterModifierFactory(character=sheet, target=down_target, value=-2)
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=up, weight=Decimal("0.5")
        )
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=down, weight=Decimal("0.5")
        )

        roll_total = _calculate_capability_points(character, self.check_type)
        breakdown = collect_check_modifiers(sheet, self.check_type)
        contribs = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CAPABILITY
        ]
        # up: +3 points walks 1.33 -> 1, 0.5 * 1 = 0.5 ; down: -2 points walks -2, 0.5 * -2
        # = -1.0 ; sum -0.5 -> truncates toward zero to 0
        assert roll_total == 0
        assert sum(c.value for c in contribs) == roll_total


class BlindedSightBridgeTests(TestCase):
    """#2704 end-to-end: a sense-blocking condition moves a sense-weighted check."""

    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()

    def test_blocked_sense_penalizes_a_sight_weighted_check(self):
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        character = CharacterFactory()
        sheet = CharacterSheetFactory(character=character)
        check_type = CheckTypeFactory(name="test_2704_sight_check")
        sight = CapabilityTypeFactory(name="test_2704_sight", innate_level_tenths=10)
        CheckTypeCapabilityModifierFactory(
            check_type=check_type, capability=sight, weight=Decimal("6.0")
        )

        # Unimpaired: contributes nothing.
        assert _calculate_capability_points(character, check_type) == 0

        # A potent block drives the capability to level 0: one whole level below level 1,
        # which is the 18 points of level 1 -> -18; weight 6.0 -> -108.
        target = ModifierTargetFactory(target_capability=sight)
        CharacterModifierFactory(character=sheet, target=target, value=-100)
        assert _calculate_capability_points(character, check_type) == -108


class PerformCheckTests(TestCase):
    """Test the full check resolution pipeline."""

    @classmethod
    def setUpTestData(cls):
        Trait.flush_instance_cache()
        CheckSystemSetupFactory.create()
        # Create PointConversionRange for stats (CheckSystemSetupFactory only creates
        # outcomes and charts, not conversion ranges or ranks)
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        # Create CheckRank entries for the point-to-rank pipeline
        for rank_val, min_pts, name in [
            (0, 0, "TestNone"),
            (1, 10, "TestNovice"),
            (2, 25, "TestCompetent"),
            (3, 50, "TestExpert"),
        ]:
            ensure_check_rank(rank_val, min_pts, name)
        cls.character = CharacterSheetFactory().character
        cls.strength, _ = Trait.objects.get_or_create(
            name="check_test_strength",
            defaults={
                "trait_type": TraitType.STAT,
                "category": TraitCategory.PHYSICAL,
            },
        )
        cls.category = CheckCategoryFactory(name="check_test_combat")
        cls.check_type = CheckTypeFactory(name="check_test_power_strike", category=cls.category)
        CheckTypeTraitFactory(
            check_type=cls.check_type,
            trait=cls.strength,
            weight=Decimal("1.0"),
        )

    def setUp(self):
        Trait.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        ResultChart.clear_cache()

    def test_perform_check_returns_check_result(self):
        from world.checks.types import CheckResult

        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result = perform_check(self.character, self.check_type, target_difficulty=0)
        assert isinstance(result, CheckResult)
        assert result.check_type == self.check_type
        assert result.trait_points > 0

    def test_a_matching_path_aspect_adds_its_share_of_one_levels_width(self):
        """The acting side sizes the aspect match like the opposing side (#5093)."""
        path = PathFactory(name="PerformCheckAspectPath", stage=PathStage.PROSPECT)
        aspect = Aspect.objects.create(name="perform_check_aspect")
        PathAspect.objects.create(character_path=path, aspect=aspect, weight=2)
        CharacterPathHistory.objects.create(character=self.character.sheet_data, path=path)
        CheckTypeAspectFactory(check_type=self.check_type, aspect=aspect, weight=Decimal("0.5"))

        result = perform_check(self.character, self.check_type, target_difficulty=0)

        # 0.5 x 2 = one whole width of level 1 (a character with no class level row acts at
        # level 1). This class's ladder starts its ranks at 10, 25 and 50 points, so level 1's
        # baseline is 10 and its width the 15 to level 2's.
        assert result.aspect_bonus == 15

    @patch("world.checks.services.random.randint", return_value=50)
    def test_perform_check_with_fixed_roll(self, mock_randint):
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result = perform_check(self.character, self.check_type, target_difficulty=0)
        assert result.outcome is not None
        mock_randint.assert_called_once_with(1, 100)

    def test_perform_check_with_extra_modifiers(self):
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_base = perform_check(self.character, self.check_type, target_difficulty=0)
        result_boosted = perform_check(
            self.character,
            self.check_type,
            target_difficulty=0,
            extra_modifiers=50,
        )
        assert result_boosted.total_points > result_base.total_points


class PerformCheckEffortFatigueTests(TestCase):
    """Test effort level and fatigue penalty integration with perform_check."""

    @classmethod
    def setUpTestData(cls):
        Trait.flush_instance_cache()
        CheckSystemSetupFactory.create()
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        for rank_val, min_pts, name in [
            (0, 0, "EffortNone"),
            (1, 10, "EffortNovice"),
            (2, 25, "EffortCompetent"),
            (3, 50, "EffortExpert"),
        ]:
            ensure_check_rank(rank_val, min_pts, name)
        cls.character = CharacterSheetFactory().character
        cls.strength, _ = Trait.objects.get_or_create(
            name="effort_test_strength",
            defaults={
                "trait_type": TraitType.STAT,
                "category": TraitCategory.PHYSICAL,
            },
        )
        cls.category = CheckCategoryFactory(name="effort_test_combat")
        cls.check_type = CheckTypeFactory(name="effort_test_strike", category=cls.category)
        CheckTypeTraitFactory(
            check_type=cls.check_type,
            trait=cls.strength,
            weight=Decimal("1.0"),
        )

    def setUp(self):
        Trait.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        ResultChart.clear_cache()

    def test_very_low_applies_minus_three(self):
        """Very low effort applies -3 modifier to total points."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_base = perform_check(self.character, self.check_type, target_difficulty=0)
        result_very_low = perform_check(
            self.character, self.check_type, target_difficulty=0, effort_level="very_low"
        )
        assert result_very_low.total_points == result_base.total_points - 3

    def test_low_applies_minus_one(self):
        """Low effort applies -1 modifier to total points."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_base = perform_check(self.character, self.check_type, target_difficulty=0)
        result_low = perform_check(
            self.character, self.check_type, target_difficulty=0, effort_level="low"
        )
        assert result_low.total_points == result_base.total_points - 1

    def test_medium_effort_no_modifier(self):
        """Medium effort applies 0 modifier to total points."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_base = perform_check(self.character, self.check_type, target_difficulty=0)
        result_medium = perform_check(
            self.character, self.check_type, target_difficulty=0, effort_level="medium"
        )
        assert result_medium.total_points == result_base.total_points

    def test_high_applies_plus_two(self):
        """High effort applies +2 modifier to total points."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_base = perform_check(self.character, self.check_type, target_difficulty=0)
        result_high = perform_check(
            self.character, self.check_type, target_difficulty=0, effort_level="high"
        )
        assert result_high.total_points == result_base.total_points + 2

    def test_extreme_applies_plus_four(self):
        """Extreme effort applies +4 modifier to total points."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_base = perform_check(self.character, self.check_type, target_difficulty=0)
        result_extreme = perform_check(
            self.character, self.check_type, target_difficulty=0, effort_level="extreme"
        )
        assert result_extreme.total_points == result_base.total_points + 4

    def test_fatigue_penalty_applied(self):
        """Fatigue penalty is subtracted from total points."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_base = perform_check(self.character, self.check_type, target_difficulty=0)
        result_fatigued = perform_check(
            self.character, self.check_type, target_difficulty=0, fatigue_penalty=-3
        )
        assert result_fatigued.total_points == result_base.total_points - 3

    def test_effort_and_fatigue_combined(self):
        """Both effort modifier and fatigue penalty apply together."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_base = perform_check(self.character, self.check_type, target_difficulty=0)
        result_combined = perform_check(
            self.character,
            self.check_type,
            target_difficulty=0,
            effort_level="extreme",
            fatigue_penalty=-3,
        )
        # +4 from extreme, -3 from fatigue = net +1
        assert result_combined.total_points == result_base.total_points + 1

    def test_no_effort_level_preserves_behavior(self):
        """Omitting effort_level preserves existing behavior (no modifier)."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=30
        )
        result_default = perform_check(self.character, self.check_type, target_difficulty=0)
        result_none = perform_check(
            self.character, self.check_type, target_difficulty=0, effort_level=None
        )
        assert result_none.total_points == result_default.total_points


class PreviewCheckDifficultyTests(TestCase):
    """Test preview_check_difficulty returns rank difference without rolling."""

    @classmethod
    def setUpTestData(cls):
        Trait.flush_instance_cache()
        CheckSystemSetupFactory.create()
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        for rank_val, min_pts, name in [
            (0, 0, "PrevNone"),
            (1, 10, "PrevNovice"),
            (2, 25, "PrevCompetent"),
            (3, 50, "PrevExpert"),
        ]:
            ensure_check_rank(rank_val, min_pts, name)
        cls.character = CharacterSheetFactory().character
        cls.strength, _ = Trait.objects.get_or_create(
            name="preview_strength",
            defaults={
                "trait_type": TraitType.STAT,
                "category": TraitCategory.PHYSICAL,
            },
        )
        cls.category = CheckCategoryFactory(name="preview_combat")
        cls.check_type = CheckTypeFactory(name="preview_strike", category=cls.category)
        CheckTypeTraitFactory(
            check_type=cls.check_type,
            trait=cls.strength,
            weight=Decimal("1.0"),
        )

    def setUp(self):
        Trait.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()

    def test_preview_returns_positive_when_strong(self):
        """Character with high trait points gets positive rank difference."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=60
        )
        rank_diff = preview_check_difficulty(self.character, self.check_type, target_difficulty=0)
        assert rank_diff > 0

    def test_preview_returns_zero_when_equal(self):
        """Character with no traits vs zero difficulty gives rank diff 0."""
        rank_diff = preview_check_difficulty(self.character, self.check_type, target_difficulty=0)
        assert rank_diff == 0

    def test_preview_returns_negative_when_weak(self):
        """Character with low traits vs high difficulty gives negative rank diff."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=5
        )
        rank_diff = preview_check_difficulty(self.character, self.check_type, target_difficulty=50)
        assert rank_diff < 0

    def test_extra_modifiers_increase_rank_diff(self):
        """Extra modifiers boost the character's side of the calculation."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.strength, value=5
        )
        base = preview_check_difficulty(self.character, self.check_type, target_difficulty=0)
        boosted = preview_check_difficulty(
            self.character, self.check_type, target_difficulty=0, extra_modifiers=100
        )
        assert boosted >= base


class ChartHasSuccessOutcomesTests(TestCase):
    """Test chart_has_success_outcomes checks for positive success_level."""

    @classmethod
    def setUpTestData(cls):
        CheckSystemSetupFactory.create()

    def setUp(self):
        ResultChart.clear_cache()

    def test_chart_with_success(self):
        """Charts that include success outcomes return True."""
        # CheckSystemSetupFactory creates charts at -2, -1, 0, 1, 2 — all have successes
        assert chart_has_success_outcomes(0) is True

    def test_chart_with_success_at_hard_difficulty(self):
        """Hard difficulty charts still have success outcomes."""
        assert chart_has_success_outcomes(2) is True

    def test_no_chart_returns_false(self):
        """Rank differences with no chart at all return False."""
        # Clear cache and remove all charts to test missing chart
        ResultChart.clear_cache()
        ResultChart.objects.all().delete()
        assert chart_has_success_outcomes(999) is False


class ComputeResistIncrementTests(TestCase):
    """Test compute_resist_increment: Composure check type + effort level → resist increment."""

    @classmethod
    def setUpTestData(cls):
        Trait.flush_instance_cache()
        # PointConversionRange is required for _calculate_trait_points to convert trait
        # values into points. weight=1.0 on willpower, so we need STAT conversion.
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        # Seed the Composure CheckType + willpower trait weight via the factory helper.
        create_resistance_check_types()
        cls.character = CharacterSheetFactory().character
        # Resolve the willpower trait seeded by create_resistance_check_types().
        cls.willpower_trait, _ = Trait.objects.get_or_create(
            name="willpower",
            defaults={
                "trait_type": TraitType.STAT,
                "category": TraitCategory.GENERAL,
            },
        )

    def setUp(self):
        Trait.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()

    def test_high_effort_greater_than_low_effort(self):
        """A defender with willpower gets more resist increment at high effort than low."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.willpower_trait, value=20
        )
        increment_high = compute_resist_increment(self.character, resist_effort_level="high")
        increment_low = compute_resist_increment(self.character, resist_effort_level="low")
        assert increment_high > 0
        assert increment_high > increment_low

    def test_returns_zero_when_no_composure_check_type(self):
        """When Composure CheckType does not exist, compute_resist_increment returns 0."""
        from world.checks.models import CheckType

        CheckType.objects.filter(name="Composure").delete()
        result = compute_resist_increment(self.character, resist_effort_level="high")
        assert result == 0

    def test_award_development_false_writes_nothing(self):
        """award_development defaults False -- byte-identical to pre-#3066 behavior,
        including for combat's _social_combat_difficulty call, which never opts in."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.willpower_trait, value=20
        )
        compute_resist_increment(self.character, resist_effort_level="high")

        assert not WeeklySkillUsage.objects.filter(
            character_sheet=self.character.sheet_data, trait=self.willpower_trait
        ).exists()
        assert not DevelopmentPoints.objects.filter(
            character_sheet=self.character.sheet_data, trait=self.willpower_trait
        ).exists()

    def test_award_development_true_awards_resister_dev_points(self):
        """#3066: the two scene call sites that charge the defender real resist
        fatigue for a player-declared effort pass award_development=True, so the
        resister earns Composure development points too (#3039's intent covers
        both sides of an opposed check)."""
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.willpower_trait, value=20
        )
        compute_resist_increment(
            self.character, resist_effort_level=EffortLevel.HIGH, award_development=True
        )

        expected_dp = calculate_check_dev_points(EffortLevel.HIGH, path_level=1)
        assert expected_dp > 0
        usage = WeeklySkillUsage.objects.get(
            character_sheet=self.character.sheet_data, trait=self.willpower_trait
        )
        assert usage.check_count == 1
        assert usage.points_earned == expected_dp

        dev = DevelopmentPoints.objects.get(
            character_sheet=self.character.sheet_data, trait=self.willpower_trait
        )
        assert dev.total_earned == expected_dp


class PerformCheckDevelopmentAwardTests(TestCase):
    """#3039: perform_check is the sole chokepoint for check-based dp accrual.

    Previously this only happened inside world.fatigue.action_pipeline
    ._execute_action_with_fatigue, whose public wrapper had zero production
    callers -- no character ever accrued WeeklySkillUsage/DevelopmentPoints.
    """

    @classmethod
    def setUpTestData(cls):
        Trait.flush_instance_cache()
        cls.setup = CheckSystemSetupFactory.create()
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        for rank_val, min_pts, name in [
            (0, 0, "DpEffortNone"),
            (1, 10, "DpEffortNovice"),
            (2, 25, "DpEffortCompetent"),
            (3, 50, "DpEffortExpert"),
        ]:
            ensure_check_rank(rank_val, min_pts, name)
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        cls.trait, _ = Trait.objects.get_or_create(
            name="dp_award_test_strength",
            defaults={
                "trait_type": TraitType.STAT,
                "category": TraitCategory.PHYSICAL,
            },
        )
        cls.category = CheckCategoryFactory(name="dp_award_test_category")
        cls.check_type = CheckTypeFactory(name="dp_award_test_strike", category=cls.category)
        CheckTypeTraitFactory(
            check_type=cls.check_type,
            trait=cls.trait,
            weight=Decimal("1.0"),
        )

    def setUp(self):
        Trait.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        WeeklySkillUsage.flush_instance_cache()
        DevelopmentPoints.flush_instance_cache()
        ResultChart.clear_cache()
        WeeklySkillUsage.objects.filter(character_sheet=self.sheet).delete()
        DevelopmentPoints.objects.filter(character_sheet=self.sheet).delete()
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.trait, value=30
        )

    def test_medium_effort_creates_usage_and_dev_points(self):
        """A check with effort_level creates WeeklySkillUsage + DevelopmentPoints."""
        perform_check(
            self.character,
            self.check_type,
            target_difficulty=0,
            effort_level=EffortLevel.MEDIUM,
        )

        expected_dp = calculate_check_dev_points(EffortLevel.MEDIUM, path_level=1)
        usage = WeeklySkillUsage.objects.get(character_sheet=self.sheet, trait=self.trait)
        assert usage.check_count == 1
        assert usage.points_earned == expected_dp

        dev = DevelopmentPoints.objects.get(character_sheet=self.sheet, trait=self.trait)
        assert dev.total_earned == expected_dp

    def test_none_effort_writes_nothing(self):
        """A check with no effort_level writes no accrual rows."""
        perform_check(
            self.character,
            self.check_type,
            target_difficulty=0,
            effort_level=None,
        )

        assert not WeeklySkillUsage.objects.filter(character_sheet=self.sheet).exists()
        assert not DevelopmentPoints.objects.filter(character_sheet=self.sheet).exists()

    def test_no_character_sheet_does_not_crash(self):
        """A sheetless character (object/ephemeral opponent) is skipped silently."""
        sheetless = CharacterFactory()

        result = perform_check(
            sheetless,
            self.check_type,
            target_difficulty=0,
            effort_level=EffortLevel.MEDIUM,
        )

        assert result is not None
        assert not WeeklySkillUsage.objects.filter(trait=self.trait).exists()
        assert not DevelopmentPoints.objects.filter(trait=self.trait).exists()

    def test_second_check_same_week_increments(self):
        """A second check in the same game week upserts via the F() increment path,
        rather than duplicating the WeeklySkillUsage row."""
        perform_check(
            self.character,
            self.check_type,
            target_difficulty=0,
            effort_level=EffortLevel.MEDIUM,
        )
        perform_check(
            self.character,
            self.check_type,
            target_difficulty=0,
            effort_level=EffortLevel.MEDIUM,
        )

        expected_dp = calculate_check_dev_points(EffortLevel.MEDIUM, path_level=1)
        usages = WeeklySkillUsage.objects.filter(character_sheet=self.sheet, trait=self.trait)
        assert usages.count() == 1
        usage_data = usages.values("check_count", "points_earned").first()
        assert usage_data["check_count"] == 2
        assert usage_data["points_earned"] == expected_dp * 2

    def test_forced_outcome_path_also_awards(self):
        """The test-rig forced-outcome path (force_check_outcome) awards too --
        deliberate: integration tests that force an outcome should observe the
        same accrual production checks do (#3039)."""
        success_outcome = self.setup["outcomes"]["success"]
        with force_check_outcome(success_outcome):
            perform_check(
                self.character,
                self.check_type,
                target_difficulty=0,
                effort_level=EffortLevel.MEDIUM,
            )

        expected_dp = calculate_check_dev_points(EffortLevel.MEDIUM, path_level=1)
        usage = WeeklySkillUsage.objects.get(character_sheet=self.sheet, trait=self.trait)
        assert usage.check_count == 1
        assert usage.points_earned == expected_dp

        dev = DevelopmentPoints.objects.get(character_sheet=self.sheet, trait=self.trait)
        assert dev.total_earned == expected_dp

    def test_threading_effort_level_matches_pre_3066_manual_fold(self):
        """Regression (#3066): production callers used to fold the effort check modifier
        into extra_modifiers themselves and always pass effort_level=None. #3066
        moved every one of those call sites to pass effort_level directly instead
        (so DP actually accrues) and delete the manual fold. This pins that the two
        calling conventions produce byte-identical total_points -- i.e. the roll
        math is unchanged, only DP accrual differs."""
        from world.fatigue.services import effort_check_modifier

        pre_3066_style = perform_check(
            self.character,
            self.check_type,
            target_difficulty=0,
            extra_modifiers=effort_check_modifier(EffortLevel.HIGH),
            effort_level=None,
        )
        post_3066_style = perform_check(
            self.character,
            self.check_type,
            target_difficulty=0,
            extra_modifiers=0,
            effort_level=EffortLevel.HIGH,
        )

        assert pre_3066_style.total_points == post_3066_style.total_points

        # Only the post-#3066 style (effort_level threaded, not folded) awards DP --
        # the pre-#3066 style passed effort_level=None so it wrote nothing.
        usage = WeeklySkillUsage.objects.get(character_sheet=self.sheet, trait=self.trait)
        assert usage.check_count == 1
        expected_dp = calculate_check_dev_points(EffortLevel.HIGH, path_level=1)
        assert usage.points_earned == expected_dp


class CapabilityCountedOnceTests(TestCase):
    """A capability deviation moves a check's total once, never twice (#4453).

    ``perform_check`` adds authored capability points itself; the aggregator
    records the same points as CAPABILITY provenance. ``perform_check_with_modifiers``
    feeds the aggregator into ``extra_modifiers``, so only the non-capability part
    may be fed.
    """

    def setUp(self):
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        ensure_level_ladder()
        self.character = CharacterFactory()
        self.sheet = CharacterSheetFactory(character=self.character)
        self.check_type = CheckTypeFactory(name="test_svc_capability_counted_once")
        capability = CapabilityTypeFactory(
            name="test_svc_counted_once_fire", innate_level_tenths=10
        )
        target = ModifierTargetFactory(target_capability=capability)
        CharacterModifierFactory(character=self.sheet, target=target, value=5)
        # +5 points walks 2 points above level 1, weight 2.0 -> +4, once.
        CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=capability, weight=Decimal("2.0")
        )

    def test_wrapper_total_equals_perform_check_total(self):
        bare = perform_check(self.character, self.check_type)
        wrapped = perform_check_with_modifiers(self.character, self.check_type)
        # Pinned: level 1's term (9) + capability 4, counted once.
        assert bare.total_points == LEVEL_ONE_TERM + 4
        assert wrapped.total_points == LEVEL_ONE_TERM + 4

    def test_impairment_is_counted_once(self):
        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        impaired = CapabilityTypeFactory(
            name="test_svc_counted_once_impaired", innate_level_tenths=10
        )
        target = ModifierTargetFactory(target_capability=impaired)
        CharacterModifierFactory(character=self.sheet, target=target, value=-5)
        impaired_check = CheckTypeFactory(name="test_svc_counted_once_impaired_check")
        CheckTypeCapabilityModifierFactory(
            check_type=impaired_check, capability=impaired, weight=Decimal("2.0")
        )
        # -5 points below level 1 walks -5 points, weight 2.0 -> -10, once.
        bare = perform_check(self.character, impaired_check)
        wrapped = perform_check_with_modifiers(self.character, impaired_check)
        assert bare.total_points == LEVEL_ONE_TERM - 10
        assert wrapped.total_points == LEVEL_ONE_TERM - 10

    def test_wrapper_adds_only_kinds_the_roll_does_not_count(self):
        self.sheet.rollmod = 3
        self.sheet.save(update_fields=["rollmod"])
        bare = perform_check(self.character, self.check_type)
        wrapped = perform_check_with_modifiers(self.character, self.check_type)
        assert wrapped.total_points == bare.total_points

    def test_breakdown_records_capability_but_does_not_feed_it(self):
        from world.checks.constants import ModifierSourceKind
        from world.checks.services import collect_check_modifiers

        self.sheet.rollmod = 3
        self.sheet.save(update_fields=["rollmod"])
        breakdown = collect_check_modifiers(self.sheet, self.check_type)
        capability = [
            c for c in breakdown.contributions if c.source_kind == ModifierSourceKind.CAPABILITY
        ]
        assert [c.value for c in capability] == [4]
        assert breakdown.total == 7
        assert breakdown.extra_modifiers_total == 0
