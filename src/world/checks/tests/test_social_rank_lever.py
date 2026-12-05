"""The rank lever on social checks (#5381 call 102).

The card table's row for Insufferably Smug: the character "makes every social check one
rank higher". Call 102: "'One rank higher' ... raises the roller's rank by one on a social
check. The rank is raised before it is compared with the difficulty." Call 96: "A check is
social when its category says so."

U-keep: module tests of where a check works out the roller's rank; a social roll's own
journeys cover the roll.
"""

from unittest.mock import MagicMock

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.services import (
    _compute_check_breakdown,
    compute_check_rating,
    preview_check_difficulty,
    social_rank_shift,
)
from world.checks.slide import RankStep, band_position, resolve_standing, shifted_position
from world.mechanics.constants import CHECK_RANK_CATEGORY_NAME, CHECK_RANK_SOCIAL_TARGET_NAME
from world.mechanics.test_helpers import grant_lever
from world.traits.factories import ensure_level_ladder

INSUFFERABLY_SMUG = 1

#: Four ranks ten points apart, so a total of 15 is rank 1, half way to rank 2.
LADDER = [
    RankStep(rank=number, name=f"Rank {number}", min_points=number * 10) for number in range(4)
]


class ShiftedPositionTests(TestCase):
    def test_one_rank_higher_keeps_the_share_and_the_points(self) -> None:
        raised = shifted_position(band_position(15, LADDER), LADDER, 1)

        assert raised.rank.rank == 2
        assert raised.next_rank.rank == 3
        assert raised.share == 0.5
        assert raised.points == 15
        assert raised.value == 2.5

    def test_no_shift_is_the_same_position(self) -> None:
        position = band_position(15, LADDER)

        assert shifted_position(position, LADDER, 0) is position

    def test_the_top_of_the_ladder_holds(self) -> None:
        raised = shifted_position(band_position(25, LADDER), LADDER, 5)

        assert raised.rank.rank == 3
        assert raised.next_rank is None
        assert raised.share == 0.0

    def test_below_the_ladder_has_no_rank(self) -> None:
        lowered = shifted_position(band_position(5, LADDER), LADDER, -1)

        assert lowered.rank is None
        assert lowered.value == 0

    def test_a_total_below_every_rank_counts_from_rank_zero(self) -> None:
        raised = shifted_position(band_position(-5, LADDER), LADDER, 1)

        assert raised.rank.rank == 1

    def test_the_rank_is_raised_before_it_is_compared_with_the_difficulty(self) -> None:
        plain = resolve_standing(15, 15, ranks=LADDER)
        raised = resolve_standing(15, 15, ranks=LADDER, roller_rank_shift=1)

        assert plain.difference == 0
        assert raised.difference == 1
        # The difficulty's own rank is not moved.
        assert raised.target.rank.rank == 1


class SocialRankLeverTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        cls.social = CheckTypeFactory(category=CheckCategoryFactory(is_social=True))
        cls.other = CheckTypeFactory(category=CheckCategoryFactory(is_social=False))

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character

    def _card(self, ranks: int = INSUFFERABLY_SMUG) -> None:
        grant_lever(self.sheet, CHECK_RANK_CATEGORY_NAME, CHECK_RANK_SOCIAL_TARGET_NAME, ranks)

    def _breakdown(self, check_type: object) -> object:
        return _compute_check_breakdown(
            self.character,
            check_type,
            target_difficulty=40,
            extra_modifiers=60,
            effort_level=None,
            fatigue_penalty=0,
            specialization=None,
        )

    def test_with_no_card_nothing_is_added(self) -> None:
        assert social_rank_shift(self.character, self.social) == 0
        assert self._breakdown(self.social).rank_shift == 0

    def test_a_lever_at_zero_changes_nothing(self) -> None:
        before = self._breakdown(self.social)
        self._card(0)
        after = self._breakdown(self.social)

        assert after.roller_rank == before.roller_rank
        assert after.rank_difference == before.rank_difference

    def test_a_social_check_is_rolled_one_rank_higher(self) -> None:
        before = self._breakdown(self.social)
        self._card()
        after = self._breakdown(self.social)

        assert after.rank_shift == 1
        assert after.roller_rank.rank == before.roller_rank.rank + 1
        assert after.rank_difference == before.rank_difference + 1
        # The points of the roll and the difficulty's rank are what they were.
        assert after.total_points == before.total_points
        assert after.target_rank == before.target_rank

    def test_the_preview_shows_the_same_gap_as_the_roll(self) -> None:
        before = preview_check_difficulty(self.character, self.social, 40, 60)
        self._card()

        assert preview_check_difficulty(self.character, self.social, 40, 60) == before + 1

    def test_a_check_that_is_not_social_is_unchanged(self) -> None:
        before = self._breakdown(self.other)
        self._card()

        with self.assertNumQueries(0):
            assert social_rank_shift(self.character, self.other) == 0
        assert self._breakdown(self.other).roller_rank == before.roller_rank

    def test_what_the_character_brings_as_an_obstacle_is_points_and_is_unchanged(self) -> None:
        before = compute_check_rating(self.character, self.social)
        self._card()

        assert compute_check_rating(self.character, self.social) == before

    def test_a_mocked_check_type_reads_no_lever(self) -> None:
        self._card()

        with self.assertNumQueries(0):
            assert social_rank_shift(self.character, MagicMock()) == 0
