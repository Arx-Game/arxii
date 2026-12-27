"""Achievement reward application (#1522, #2037): title / bonus / prestige / distinction
granted on earn.

The reward-application engine: when an achievement is earned, its rewards attach to the
*character* — a PersonaTitle (cosmetic), a CharacterModifier on the bonus target (e.g. +5
allure), a flat prestige bump, and a Distinction grant/rank-up via the shared
``grant_distinction`` seam — all applied by grant_achievement.
"""

from django.test import TestCase

from world.achievements.constants import RewardType
from world.achievements.factories import (
    AchievementFactory,
    AchievementRewardFactory,
    RewardDefinitionFactory,
)
from world.achievements.models import PersonaTitle
from world.achievements.services import grant_achievement
from world.character_sheets.factories import CharacterSheetFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import CharacterDistinction
from world.roster.factories import grant_test_tenure


class DistinctionRewardApplicationTests(TestCase):
    """DISTINCTION reward type (#2037): grants/ranks-up via the shared grant_distinction seam."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        grant_test_tenure(self.sheet)
        self.achievement = AchievementFactory(name="Sample Distinction Achievement")
        self.distinction = DistinctionFactory(name="Silver Tongue", max_rank=5)

    def _add_reward(self, *, value="", distinction=None) -> None:
        reward = RewardDefinitionFactory(
            reward_type=RewardType.DISTINCTION,
            distinction=distinction if distinction is not None else self.distinction,
        )
        AchievementRewardFactory(achievement=self.achievement, reward=reward, reward_value=value)

    def test_exclusion_conflict_skips_the_distinction_leg_and_continues(self) -> None:
        # Sheet already holds a distinction mutually exclusive with the reward's.
        conflicting = DistinctionFactory(name="Iron Will")
        self.distinction.mutually_exclusive_with.add(conflicting)
        CharacterDistinctionFactory(character=self.sheet, distinction=conflicting, rank=1)
        self._add_reward()
        # A second, unrelated reward on the same achievement — proves the exclusion
        # conflict on the distinction leg doesn't crash the rest of the award.
        title_reward = RewardDefinitionFactory(reward_type=RewardType.TITLE)
        AchievementRewardFactory(achievement=self.achievement, reward=title_reward)

        grant_achievement(self.achievement, [self.sheet])

        assert not CharacterDistinction.objects.filter(
            character=self.sheet, distinction=self.distinction
        ).exists()
        assert PersonaTitle.objects.filter(persona=self.sheet.primary_persona).exists()
