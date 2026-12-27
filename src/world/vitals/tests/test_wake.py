"""How hard waking is as the game ships it, and waking during a fight's round tick (#2287).

The ``wake`` command is in ``integration_tests.test_dying_and_waking_journeys``.

SQLite-compatible: ConditionInstances are created directly (not via
apply_condition, which uses a PG-only DISTINCT ON query path).
"""

from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.constants import (
    UNCONSCIOUS_CONDITION_NAME,
)
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import SECONDS_PER_ROUND
from world.seeds.modifier_values import seed_check_level_baselines
from world.traits.factories import CheckOutcomeFactory
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.services import (
    attempt_wake,
    calculate_wake_difficulty,
)


class CalculateWakeDifficultyTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_level_baselines()

    """The wake difficulty formula: injury scales up, elapsed rounds ease."""

    def test_injury_raises_difficulty(self) -> None:
        difficulty = calculate_wake_difficulty(health_pct=0.1, rounds_elapsed=0, level=1)
        # 90 missing points x 0.2 of a level's width (8) per point = 144 more
        self.assertEqual(difficulty, 18 + 144)

    def test_elapsed_rounds_ease_difficulty(self) -> None:
        at_zero = calculate_wake_difficulty(health_pct=0.5, rounds_elapsed=0, level=1)
        at_ten = calculate_wake_difficulty(health_pct=0.5, rounds_elapsed=10, level=1)
        # 10 rounds x 0.4 of a level's width (8) per round = 32
        self.assertEqual(at_zero - at_ten, 32)


@override_settings(SEED_SAMPLE_CONTENT=True)  # Endurance/Mortal Resolve CheckType gates on #2698
class AttemptWakeTests(TestCase):
    """The round tick rolls once a round, never in the round she went down."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=cls.sheet)
        cls.character = cls.sheet.character
        cls.unconscious = ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME)
        cls.success_outcome = CheckOutcomeFactory(name="Success", success_level=1)
        cls.failure_outcome = CheckOutcomeFactory(name="Failure", success_level=-1)

    def _make_unconscious(self) -> ConditionInstance:
        return ConditionInstanceFactory(target=self.character, condition=self.unconscious)

    def test_combat_tick_skips_rate_limit(self) -> None:
        instance = self._make_unconscious()
        # Backdate past the same-round guard: the KO landed a prior round.
        # Instance-level save, not queryset update — the identity map would
        # otherwise keep serving the stale applied_at.
        instance.applied_at = timezone.now() - timedelta(seconds=2 * SECONDS_PER_ROUND)
        instance.save(update_fields=["applied_at"])
        with force_check_outcome(self.failure_outcome):
            attempt_wake(self.sheet)
        with force_check_outcome(self.success_outcome):
            result = attempt_wake(self.sheet, in_combat_tick=True)
        self.assertTrue(result.woke)

    def test_combat_tick_no_same_round_roll(self) -> None:
        # Knocked out THIS round: the tick that applied Unconscious must not
        # also roll a wake attempt (regression: same-tick instant wake-ups).
        self._make_unconscious()
        result = attempt_wake(self.sheet, in_combat_tick=True)
        self.assertFalse(result.attempted)
        self.assertTrue(
            ConditionInstance.objects.filter(
                target=self.character, condition=self.unconscious
            ).exists()
        )
