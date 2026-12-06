"""Journey test: a target's level and Path-aspect match raise the difficulty of an
opposed social action through the resist path (#2707 Task 4).

``compute_resist_increment`` now routes through ``compute_check_rating``, so a
defender's Composure rating -- and therefore the difficulty a resisting target adds
-- carries the defender's OWN level points (via ``get_character_path_level``) and any
aspect match on their Path, not trait points alone. This mirrors
``test_action_services.py``'s ``TestActiveResistanceRaisesDifficultyAndChargesFatigue``
setup, but varies the TARGET across three defenders instead of asserting a single
fixed increment. The difficulty is the chosen word read at the target's level, plus what the
resist rating carries above that level (#5405).
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import TestCase, tag

from actions.constants import ResolutionPhase
from actions.factories import ActionTemplateFactory
from actions.types import PendingActionResolution, StepResult
from world.checks.factories import CheckTypeAspectFactory, create_resistance_check_types
from world.checks.gm_words import gm_word_difficulty
from world.checks.test_helpers import make_check_double_recordable
from world.classes.factories import (
    AspectFactory,
    CharacterClassFactory,
    CharacterClassLevelFactory,
    PathAspectFactory,
    PathFactory,
)
from world.progression.factories import CharacterPathHistoryFactory
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import (
    ActionRequestStatus,
    ConsentDecision,
    DifficultyChoice,
)
from world.scenes.action_services import respond_to_action_request
from world.scenes.factories import PersonaFactory, SceneActionRequestFactory, SceneFactory
from world.traits.factories import StatTraitFactory, ensure_level_ladder
from world.traits.models import CharacterTraitValue, PointConversionRange, Trait, TraitType


def _make_pending_resolution(success: bool = True) -> PendingActionResolution:
    """Build a minimal PendingActionResolution for mocking (mirrors test_action_services.py)."""
    check_result = MagicMock()
    check_result.success_level = 1 if success else -1
    check_result.outcome = None
    check_result.outcome_name = "Success" if success else "Failure"
    make_check_double_recordable(check_result)
    main_result = StepResult(
        step_label="main",
        check_result=check_result,
        consequence_id=None,
    )
    return PendingActionResolution(
        template_id=1,
        character_id=1,
        target_difficulty=45,
        resolution_context_data={"character_id": 1, "challenge_instance_id": None},
        current_phase=ResolutionPhase.COMPLETE,
        main_result=main_result,
    )


class LevelOpposedSocialJourneyTests(TestCase):
    """A higher-level, then aspect-matched, target raises the resist difficulty."""

    @classmethod
    def setUpTestData(cls) -> None:
        Trait.flush_instance_cache()
        ensure_level_ladder()
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )

        cls.scene = SceneFactory()
        cls.initiator = PersonaFactory()
        cls.action_template = ActionTemplateFactory()

        check_types = create_resistance_check_types()
        cls.composure_check_type = check_types["Composure"]
        cls.willpower_trait = StatTraitFactory(name="willpower")

        cls.character_class = CharacterClassFactory()

        # Aspect wired onto Composure -- a defender whose Path matches it resists harder.
        cls.aspect_path = PathFactory(name="JourneyAspectPath")
        aspect = AspectFactory(name="JourneyComposureAspect")
        PathAspectFactory(character_path=cls.aspect_path, aspect=aspect, weight=2)
        CheckTypeAspectFactory(
            check_type=cls.composure_check_type, aspect=aspect, weight=Decimal("1.0")
        )

        # Three targets, identical willpower, differing only in level / aspect match.
        cls.low_level_target = PersonaFactory()
        cls.high_level_target = PersonaFactory()
        cls.matched_target = PersonaFactory()

        for persona in (cls.low_level_target, cls.high_level_target, cls.matched_target):
            CharacterTraitValue.objects.create(
                character=persona.character_sheet, trait=cls.willpower_trait, value=10
            )

        CharacterClassLevelFactory(
            character=cls.low_level_target.character_sheet,
            character_class=cls.character_class,
            level=1,
            is_primary=True,
        )
        CharacterClassLevelFactory(
            character=cls.high_level_target.character_sheet,
            character_class=cls.character_class,
            level=5,
            is_primary=True,
        )
        CharacterClassLevelFactory(
            character=cls.matched_target.character_sheet,
            character_class=cls.character_class,
            level=5,
            is_primary=True,
        )
        CharacterPathHistoryFactory(
            character=cls.matched_target.character_sheet, path=cls.aspect_path
        )

        # #4775: Composure as production authors it, three aspects at 2, 1 and 1, and a
        # defender whose Path weights all three.
        cls.three_aspect_path = PathFactory(name="JourneyThreeAspectPath")
        for name, check_weight in (
            ("JourneyDiplomacy", Decimal("2.0")),
            ("JourneySubterfuge", Decimal("1.0")),
            ("JourneyPerformance", Decimal("1.0")),
        ):
            three = AspectFactory(name=name)
            PathAspectFactory(character_path=cls.three_aspect_path, aspect=three, weight=1)
            CheckTypeAspectFactory(
                check_type=cls.composure_check_type, aspect=three, weight=check_weight
            )
        cls.three_aspect_target = PersonaFactory()
        CharacterTraitValue.objects.create(
            character=cls.three_aspect_target.character_sheet, trait=cls.willpower_trait, value=10
        )
        CharacterClassLevelFactory(
            character=cls.three_aspect_target.character_sheet,
            character_class=cls.character_class,
            level=5,
            is_primary=True,
        )
        CharacterPathHistoryFactory(
            character=cls.three_aspect_target.character_sheet, path=cls.three_aspect_path
        )

    def setUp(self) -> None:
        from world.checks.models import CheckType
        from world.mechanics.models import ModifierTarget

        CharacterTraitValue.flush_instance_cache()
        CheckType.flush_instance_cache()
        # Class-level trait->target map left dangling by earlier suites' rolled-back rows.
        ModifierTarget.clear_trait_cache()

        self.accrue_patcher = patch("world.scenes.action_services.accrue")
        self.accrue_patcher.start()

    def tearDown(self) -> None:
        self.accrue_patcher.stop()

    def _resolved_difficulty_against(self, target) -> int:
        request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=target,
            action_key="intimidate",
            status=ActionRequestStatus.PENDING,
        )
        from world.scenes.action_models import SceneActionRequest

        SceneActionRequest.objects.filter(pk=request.pk).update_with_reason(
            reason="test fixture: simulate stale row",
            action_template=self.action_template,
        )
        request.action_template = self.action_template

        with patch("world.scenes.action_services.start_action_resolution") as mock_resolve:
            mock_resolve.return_value = _make_pending_resolution(success=True)
            respond_to_action_request(
                action_request=request,
                decision=ConsentDecision.ACCEPT,
                difficulty=DifficultyChoice.NORMAL,
                resist_effort="medium",
            )

        request.refresh_from_db()
        return request.resolved_difficulty

    def test_higher_level_target_raises_difficulty(self) -> None:
        low = self._resolved_difficulty_against(self.low_level_target)
        high = self._resolved_difficulty_against(self.high_level_target)
        self.assertGreater(high, low)

    def test_aspect_matched_target_raises_difficulty_further(self) -> None:
        high = self._resolved_difficulty_against(self.high_level_target)
        matched = self._resolved_difficulty_against(self.matched_target)
        self.assertGreater(matched, high)

    @tag("regression")
    def test_a_target_matching_three_aspects_resists_with_the_best_plus_the_average(
        self,
    ) -> None:
        """Regression for #4775. A target whose Path matches all three of Composure's
        aspects resists by the best match in full plus the average of the other two, not
        by the sum of all three."""
        from world.checks.modifier_values import load_baselines

        width = load_baselines().width(5)
        high = self._resolved_difficulty_against(self.high_level_target)
        three = self._resolved_difficulty_against(self.three_aspect_target)
        # Diplomacy 2 x 1, then the average of Subterfuge 1 x 1 and Performance 1 x 1:
        # 3 widths. The sum of all three was 4 widths.
        self.assertEqual(three - high, 3 * width)

    @tag("regression")
    def test_the_rollers_own_check_counts_the_best_plus_the_average(self) -> None:
        """Regression for #4775. The same character rolling Composure herself, through
        ``perform_check``, uses the best match plus the average of the other two."""
        from world.checks.modifier_values import load_baselines
        from world.checks.services import perform_check

        width = load_baselines().width(5)
        character = self.three_aspect_target.character_sheet.character
        result = perform_check(character, self.composure_check_type, target_difficulty=0)
        self.assertEqual(result.aspect_bonus, 3 * width)

    @tag("regression")
    def test_a_single_matching_aspect_counts_alone(self) -> None:
        """Regression for #4775. A target whose Path matches one Composure aspect (path
        weight 2, check weight 1.0) resists by that match alone, 2 level widths, with
        nothing averaged in beside it."""
        from world.checks.modifier_values import load_baselines

        width = load_baselines().width(5)
        high = self._resolved_difficulty_against(self.high_level_target)
        matched = self._resolved_difficulty_against(self.matched_target)
        self.assertEqual(matched - high, 2 * width)

    @tag("regression")
    def test_a_match_worth_nothing_is_not_averaged_in(self) -> None:
        """Regression for #4775. A fourth Composure aspect the target's Path weights, listed
        on the check at weight 0, leaves the resist where it was: it is not a 0 in the
        average, which would lower the average of 1 and 1 to two thirds."""
        without = self._resolved_difficulty_against(self.three_aspect_target)
        nothing = AspectFactory(name="JourneyWorthNothing")
        PathAspectFactory(character_path=self.three_aspect_path, aspect=nothing, weight=1)
        CheckTypeAspectFactory(
            check_type=self.composure_check_type, aspect=nothing, weight=Decimal(0)
        )
        self.assertEqual(self._resolved_difficulty_against(self.three_aspect_target), without)

    @tag("regression")
    def test_the_bonus_is_rounded_once_after_the_average(self) -> None:
        """Regression for #4775. At level 5 a level is 8 points wide. Matches of 2.56 and
        2.4 points beside the best one (16) average 2.48, so the bonus is 18.48 rounded half
        up once: 18. Rounding each match first would give 3 and 2, an average of 2.5, and
        19."""
        from world.checks.factories import CheckTypeFactory
        from world.checks.modifier_values import load_baselines
        from world.checks.services import perform_check

        self.assertEqual(load_baselines().width(5), 8)
        check = CheckTypeFactory(name="JourneyRoundingCheck")
        for name, check_weight in (
            ("JourneyRoundBest", Decimal("2.00")),
            ("JourneyRoundUp", Decimal("0.32")),
            ("JourneyRoundDown", Decimal("0.30")),
        ):
            aspect = AspectFactory(name=name)
            PathAspectFactory(character_path=self.three_aspect_path, aspect=aspect, weight=1)
            CheckTypeAspectFactory(check_type=check, aspect=aspect, weight=check_weight)
        character = self.three_aspect_target.character_sheet.character

        result = perform_check(character, check, target_difficulty=0)

        self.assertEqual(result.aspect_bonus, 18)

    def test_base_difficulty_is_the_floor(self) -> None:
        """Sanity check: resistance never takes the difficulty below the word at the level."""
        character = self.low_level_target.character_sheet.character
        base = gm_word_difficulty(DifficultyChoice.NORMAL, get_character_path_level(character))
        low = self._resolved_difficulty_against(self.low_level_target)
        self.assertGreaterEqual(low, base)
