"""Fuzz: the word a GM picks is the word a roller of that level reads (#5373).

A GM's word stands for one rank gap, measured from a level. The property is generated over
every authored level and every word: a roller exactly as strong as the measuring level sits
that many ranks from the difficulty, unless the ladder ends first. Levels that have reached
a tier sit several ranks above the level before them, so the levels either side of each
tier start are named as examples. The seeded tables live once in ``setUpTestData`` (a
Hypothesis test's own ``setUp`` runs outside any transaction).
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.checks.display import difficulty_word
from world.checks.gm_words import gm_word_difficulty
from world.checks.services import level_strength, load_difficulty_tables
from world.checks.slide import load_ranks
from world.scenes.action_constants import GM_WORD_RANK_GAPS, DifficultyChoice
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckRank, ResultChart

levels = st.integers(min_value=1, max_value=30)
words = st.sampled_from(list(DifficultyChoice))


class AGMsWordIsTheWordTheRollerReads(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()

    @given(levels, words)
    @example(5, DifficultyChoice.HARD)
    @example(6, DifficultyChoice.EASY)
    @example(3, DifficultyChoice.DAUNTING)
    @example(1, DifficultyChoice.HARROWING)
    @example(25, DifficultyChoice.HARROWING)
    @settings(max_examples=120, deadline=None)
    def test_a_roller_as_strong_as_the_level_reads_the_word_that_was_picked(
        self, level: int, word: DifficultyChoice
    ) -> None:
        """A word is one rank gap from the measuring level's own rank (rules 30 and 31)."""
        tables = load_difficulty_tables()
        ranks = load_ranks(tables.baselines, tables.tiers)
        strength = level_strength(level, tables)
        gap = GM_WORD_RANK_GAPS[word]

        difficulty = gm_word_difficulty(word, level, tables)

        measured = max(step.rank for step in ranks if step.min_points <= strength)
        wanted = measured - gap
        if ranks[0].rank <= wanted <= ranks[-1].rank:
            assert CheckRank.get_rank_difference(strength, difficulty) == gap
            assert difficulty_word(gap) == difficulty_word(
                CheckRank.get_rank_difference(strength, difficulty)
            )
        else:
            held = min(max(wanted, ranks[0].rank), ranks[-1].rank)
            assert CheckRank.get_rank_difference(strength, difficulty) == measured - held
