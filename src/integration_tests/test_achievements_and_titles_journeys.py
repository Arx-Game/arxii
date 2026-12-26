"""Journeys for what a player sees of an achievement (#5697).

The rules, from ``world/achievements/CLAUDE.md``: achievements are hidden until earned, so a
hidden one appears in a player's list only once their own character holds it; an inactive one
is never listed; a first discovery made together reads as shared for everyone in it (#3063);
and a title is worn by the face that earned it and reads the same on telnet and on the web,
whether it came from an achievement or from a deed's own name (#1522, #3466).
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.achievements.constants import RewardType
from world.achievements.factories import (
    AchievementFactory,
    AchievementRewardFactory,
    AchievementStatRequirementFactory,
    RewardDefinitionFactory,
    StatDefinitionFactory,
)
from world.achievements.models import Achievement
from world.achievements.services import increment_stat_for_group, maybe_grant_deed_title
from world.societies.factories import LegendEntryFactory, LegendLevelCalibrationFactory

ACHIEVEMENTS = "/api/achievements/achievements/"
EARNED = "/api/achievements/character-achievements/"
TITLES = "/api/achievements/persona-titles/"


class EarningAnAchievement(JourneyCase):
    """Ysmay and Hobb win their tenth bout together; Odo never fights."""

    def setUp(self) -> None:
        super().setUp()
        self.yard = self.make_room("The Yard")
        self.ysmay = self.make_player("Ysmay", room=self.yard)
        self.hobb = self.make_player("Hobb", room=self.yard)
        self.odo = self.make_player("Odo", room=self.yard)
        self.bouts = StatDefinitionFactory(key="bouts.won", name="Bouts Won")
        # Made as staff make one, saying nothing of it being hidden: it is unless they say not.
        self.tenth = Achievement.objects.create(
            name="Ten Bouts", slug="ten-bouts", description="Outlast everyone who comes."
        )
        AchievementStatRequirementFactory(achievement=self.tenth, stat=self.bouts, threshold=10)
        AchievementRewardFactory(
            achievement=self.tenth,
            reward=RewardDefinitionFactory(
                key="title.ten", name="Champion of the Yard", reward_type=RewardType.TITLE
            ),
        )
        AchievementFactory(name="Well Known", hidden=False)
        AchievementFactory(name="Long Retired", hidden=False, is_active=False)

    def listed(self, who, **params) -> list[str]:
        response = self.api(self.account_of(who)).get(ACHIEVEMENTS, params)
        self.assertEqual(response.status_code, 200, response.content)
        return sorted(row["name"] for row in response.json())

    def earned_by(self, who) -> list[dict]:
        """``who``'s earned achievements, as Odo reads them."""
        response = self.api(self.account_of(self.odo)).get(
            EARNED, {"character_sheet": who.sheet_data.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]

    def titles_of(self, who) -> list[tuple[str, str | None]]:
        response = self.api(self.account_of(self.odo)).get(
            TITLES, {"persona": who.sheet_data.primary_persona.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return [(row["title"], row["reward_key"]) for row in response.json()]

    def win_together(self, amount: int) -> None:
        pair = [self.ysmay.sheet_data, self.hobb.sheet_data]
        increment_stat_for_group(pair, self.bouts, amount=amount)

    def test_a_hidden_achievement_appears_when_her_character_earns_it(self) -> None:
        self.assertEqual(self.listed(self.ysmay), ["Well Known"])
        self.win_together(9)
        self.assertEqual(self.listed(self.ysmay), ["Well Known"])
        self.win_together(1)

        self.assertEqual(self.listed(self.ysmay), ["Ten Bouts", "Well Known"])
        self.assertEqual(self.listed(self.ysmay, search="Bouts"), ["Ten Bouts"])
        self.assertEqual(self.listed(self.odo), ["Well Known"])
        detail = self.api(self.account_of(self.ysmay)).get(f"{ACHIEVEMENTS}{self.tenth.pk}/").json()
        self.assertEqual(detail["name"], "Ten Bouts")
        self.assertEqual(
            [reward["reward_name"] for reward in detail["rewards"]], ["Champion of the Yard"]
        )

    def test_a_discovery_made_together_reads_as_shared_for_both(self) -> None:
        self.win_together(10)

        # Both found it first, and it reads as shared whichever of them is looked up.
        for finder in (self.ysmay, self.hobb):
            (row,) = self.earned_by(finder)
            self.assertEqual(row["achievement"]["name"], "Ten Bouts")
            self.assertIs(row["is_discoverer"], True)
            self.assertIs(row["achievement"]["discovery"]["shared"], True)
        self.assertEqual(self.earned_by(self.odo), [])

        # Odo wins his tenth long after: he holds it, and discovered nothing.
        increment_stat_for_group([self.odo.sheet_data], self.bouts, amount=10)
        (row,) = self.earned_by(self.odo)
        self.assertIs(row["is_discoverer"], False)
        # With no character named, the list holds everyone's.
        everyone = self.api(self.account_of(self.odo)).get(EARNED).json()["results"]
        self.assertEqual(len(everyone), 3)

    def test_an_achievements_title_reads_the_same_on_telnet_and_on_the_web(self) -> None:
        self.assertIn("You have earned no titles.", self.telnet(self.ysmay, "sheet/titles"))
        self.assertEqual(self.titles_of(self.ysmay), [])

        self.win_together(10)

        self.assertIn("Champion of the Yard", self.telnet(self.ysmay, "sheet/titles"))
        self.assertEqual(self.titles_of(self.ysmay), [("Champion of the Yard", "title.ten")])

    def test_a_discovery_made_alone_is_not_shared(self) -> None:
        increment_stat_for_group([self.ysmay.sheet_data], self.bouts, amount=10)

        (row,) = self.earned_by(self.ysmay)

        self.assertIs(row["is_discoverer"], True)
        self.assertIs(row["achievement"]["discovery"]["shared"], False)

    def test_a_great_deed_titles_her_with_its_own_name(self) -> None:
        LegendLevelCalibrationFactory(level=2, deed_title_threshold=50)
        deed = LegendEntryFactory(
            persona=self.ysmay.sheet_data.primary_persona,
            title="Slew the Wyrm",
            base_value=50,
            earned_at_level=2,
        )

        maybe_grant_deed_title(deed)

        self.assertIn("Slew the Wyrm", self.telnet(self.ysmay, "sheet/titles"))
        self.assertEqual(self.titles_of(self.ysmay), [("Slew the Wyrm", None)])
        self.assertEqual(self.titles_of(self.hobb), [])
