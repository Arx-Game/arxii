"""Fuzz: a roll converts an authored difficulty level to points once (#5583).

The rule, from the docstring of ``world.checks.services.perform_check``: a caller holding an
authored level hands it to the roll as ``difficulty_level`` and the roll converts it; a
caller whose rule computes points passes ``target_difficulty``. The two spellings of one
difficulty resolve against the same points, and giving a roll both a level and non-zero
points is a programming error that raises ``ValueError``.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.services import (
    difficulty_points,
    perform_check,
    perform_check_with_modifiers,
)
from world.checks.test_helpers import force_check_outcome
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import ResultChart

#: The levels the seeded CHECK baselines cover (1 to 30); a negative level mirrors its twin.
levels = st.integers(min_value=-30, max_value=30)
nonzero_points = st.integers(min_value=-600, max_value=600).filter(bool)
rolls = st.sampled_from((perform_check, perform_check_with_modifiers))


class RollDifficultyLevelIsPoints(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        cls.character = CharacterFactory(db_key="Kell")
        CharacterSheetFactory(character=cls.character)
        cls.check_type = CheckTypeFactory(name="<test check>")
        cls.outcome = CheckOutcomeFactory(name="<test outcome>", success_level=1)

    @given(levels, rolls)
    @example(0, perform_check)
    @example(1, perform_check_with_modifiers)
    @example(30, perform_check)
    @settings(max_examples=60, deadline=None)
    def test_a_level_resolves_against_the_points_of_that_level(self, level: int, roll) -> None:
        """A roll given ``difficulty_level=n`` meets the same points and rank as points."""
        points = difficulty_points(level)

        with force_check_outcome(self.outcome) as by_level:
            roll(self.character, self.check_type, difficulty_level=level)
        with force_check_outcome(self.outcome) as by_points:
            roll(self.character, self.check_type, target_difficulty=points)
        self.assertEqual(by_level.target_difficulty, points)
        self.assertEqual(by_points.target_difficulty, points)

        from_level = roll(self.character, self.check_type, difficulty_level=level)
        from_points = roll(self.character, self.check_type, target_difficulty=points)
        self.assertEqual(from_level.target_rank, from_points.target_rank)
        self.assertEqual(from_level.standing.target, from_points.standing.target)

    @given(levels, nonzero_points, rolls)
    @example(1, 18, perform_check)
    @example(0, 1, perform_check_with_modifiers)
    @settings(max_examples=40, deadline=None)
    def test_a_level_together_with_points_is_refused(self, level: int, points: int, roll) -> None:
        """A roll never takes a level and non-zero points at once."""
        with self.assertRaises(ValueError):
            roll(
                self.character,
                self.check_type,
                target_difficulty=points,
                difficulty_level=level,
            )
