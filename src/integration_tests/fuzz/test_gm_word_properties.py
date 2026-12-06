"""Fuzz: a difficulty word reads the same at every level (#5373, #5405).

A word stands for one rank gap, measured from a level. The property is generated over every
authored level and every word: a roller exactly as strong as the level lands on the word's
result chart, with no exception at either end of the ladder. Levels that have reached a tier
sit several ranks above the level before them, so the levels either side of each tier start
are named as examples. The seeded tables live once in ``setUpTestData`` (a Hypothesis test's
own ``setUp`` runs outside any transaction).
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.checks.gm_words import gm_word_difficulty
from world.checks.services import level_strength, load_difficulty_tables
from world.checks.slide import resolve_standing
from world.scenes.action_constants import GM_WORD_RANK_GAPS, DifficultyChoice
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckRank, ResultChart

levels = st.integers(min_value=1, max_value=30)
words = st.sampled_from(list(DifficultyChoice))


class AWordReadsTheSameAtEveryLevel(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()

    @given(levels, words)
    @example(5, DifficultyChoice.HARD)
    @example(6, DifficultyChoice.EASY)
    @example(3, DifficultyChoice.DAUNTING)
    @example(1, DifficultyChoice.TRIVIAL)
    @example(1, DifficultyChoice.HARROWING)
    @example(30, DifficultyChoice.HARROWING)
    @settings(max_examples=200, deadline=None)
    def test_a_roller_of_the_level_lands_on_the_words_chart(
        self, level: int, word: DifficultyChoice
    ) -> None:
        """Rule 5 of #5405: each word leads to the same result chart at every level."""
        tables = load_difficulty_tables()
        strength = level_strength(level, tables)
        gap = GM_WORD_RANK_GAPS[word]

        difficulty = gm_word_difficulty(word, level, tables)

        assert CheckRank.get_rank_difference(strength, difficulty) == gap
        assert resolve_standing(strength, difficulty).chart == (
            ResultChart.get_chart_for_difference(gap)
        )

    @given(st.lists(words, min_size=2, max_size=2, unique=True))
    @settings(max_examples=60, deadline=None)
    def test_two_words_give_two_charts_at_level_one(self, pair: list[DifficultyChoice]) -> None:
        """Rule 5 of #5405: at level 1 the six words give six different result charts."""
        tables = load_difficulty_tables()
        strength = level_strength(1, tables)

        first, second = (
            resolve_standing(strength, gm_word_difficulty(word, 1, tables)).chart for word in pair
        )

        assert first != second
