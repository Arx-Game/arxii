from django.test import TestCase

from world.achievements.factories import (
    CharacterAchievementFactory,
)


class CharacterAchievementModelTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.char_achievement = CharacterAchievementFactory()

    def test_is_discoverer_false_when_no_discovery_exists(self) -> None:
        char_achievement = CharacterAchievementFactory()
        self.assertFalse(char_achievement.is_discoverer())
