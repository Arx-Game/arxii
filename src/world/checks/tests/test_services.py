"""Bug-fix evidence for the points of a check (#4775, #3066).

The rules themselves are ``integration_tests/fuzz/test_check_points_properties.py``.
"""

from decimal import Decimal

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import (
    CheckCategoryFactory,
    CheckTypeAspectFactory,
    CheckTypeFactory,
    CheckTypeTraitFactory,
)
from world.checks.services import (
    _calculate_aspect_bonus,
    perform_check,
)
from world.classes.factories import PathFactory
from world.classes.models import Aspect, PathAspect, PathStage
from world.fatigue.constants import EffortLevel
from world.progression.models import CharacterPathHistory, WeeklySkillUsage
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


class PerformCheckDevelopmentAwardTests(TestCase):
    """#3039: perform_check is the sole chokepoint for check-based dp accrual.

    Previously this only happened inside world.fatigue.action_pipeline
    ._execute_action_with_fatigue, whose public wrapper had zero production
    callers -- no character ever accrued WeeklySkillUsage/DevelopmentPoints.
    """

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
        ResultChart.clear_cache()
        CharacterTraitValue.objects.create(
            character=self.character.sheet_data, trait=self.trait, value=30
        )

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
