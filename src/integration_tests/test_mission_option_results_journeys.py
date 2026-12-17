"""Journeys for what a mission option shows about the check it rolls (#5373).

Ysmay's mission beat offers a climb. The route for a Failure ends in a fall that can kill,
and the route for a Success ends in a safe landing. Before she picks, the option's check card
lists each level the check can land on with the outcome its route leads to, and marks the
level that can kill.
"""

from __future__ import annotations

import re
from unittest.mock import patch

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.missions.constants import ConflictMode, OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.services.play import settle_mission_pause
from world.missions.services.run import share_mission, staff_assign_mission
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome, ResultChart


class AMissionOptionWhoseFailureCanKill(JourneyCase):
    """Ysmay is on a mission whose climb falls to a fatal Failure route."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        room = self.make_room("The Quarry")
        self.ysmay = self.make_player("Ysmay", room=room)
        success = CheckOutcome.objects.get(name="Success")
        failure = CheckOutcome.objects.get(name="Failure")
        template = MissionTemplateFactory(name="The Quarry Climb")
        entry = MissionNodeFactory(template=template, key="entry", is_entry=True)
        dest = MissionNodeFactory(template=template, key="dest")
        self.option = option = MissionOptionFactory(
            node=entry,
            order=0,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=CheckTypeFactory(name="<Climb>"),
            authored_ic_framing="[Climb the face]",
        )
        MissionOptionRouteFactory(
            option=option,
            outcome_tier=success,
            target_node=dest,
            consequence=ConsequenceFactory(
                outcome_tier=success, label="<Safe landing>", character_loss=False
            ),
        )
        critical = CheckOutcome.objects.get(name="Critical Success")
        MissionOptionRouteFactory(
            option=option,
            outcome_tier=critical,
            target_node=dest,
            consequence=ConsequenceFactory(
                outcome_tier=critical, label="<Clean summit>", character_loss=False
            ),
        )
        MissionOptionRouteFactory(
            option=option,
            outcome_tier=failure,
            target_node=dest,
            consequence=ConsequenceFactory(
                outcome_tier=failure, label="<The fall>", character_loss=True
            ),
        )
        self.instance = staff_assign_mission(template, self.ysmay)

    def card(self) -> dict:
        response = self.api(self.account_of(self.ysmay)).get(
            f"/api/missions/journal/{self.instance.pk}/beat/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        (option,) = response.json()["options"]
        return option["check_card"]

    def test_the_card_lists_each_level_with_its_outcome_and_marks_the_one_that_can_kill(
        self,
    ) -> None:
        """Regression for #5373."""
        card = self.card()

        by_level = {result["name"]: result for result in card["results"]}
        self.assertTrue(card["can_kill"])
        self.assertTrue(by_level["Failure"]["can_kill"])
        self.assertEqual([row["label"] for row in by_level["Failure"]["outcomes"]], ["<The fall>"])
        self.assertTrue(by_level["Failure"]["outcomes"][0]["can_kill"])
        self.assertFalse(by_level["Success"]["can_kill"])
        self.assertEqual(
            [row["label"] for row in by_level["Success"]["outcomes"]], ["<Safe landing>"]
        )

    def test_telnet_lists_the_option_with_its_check_word_gap_and_what_can_kill(self) -> None:
        """Regression for #5373."""
        beat = self.telnet(self.ysmay, f"mission beat {self.instance.pk}")

        (line,) = [row for row in beat.splitlines() if "Climb the face" in row]
        self.assertRegex(
            line.strip(),
            r"^1\) \[<Climb> · [^()\]]+ \([+-]?\d+\)\] \[Climb the face\]\. "
            r"A Failure can kill\.$",
        )

    def test_a_mission_paused_by_a_disconnect_does_not_say_a_fight_is_on(self) -> None:
        """Regression for #5373."""
        settle_mission_pause(self.ysmay.sheet_data)

        told = self.telnet(self.ysmay, f"mission resolve {self.instance.pk} option=1")

        self.assertNotIn("fight", told.lower())
        self.assertIn("paused", told.lower())

    def test_resolving_the_option_returns_the_check_line_of_its_roll(self) -> None:
        """Regression for #5373. The result carried an outcome name and no line for the roll."""
        with patch("world.checks.services.random.randint", return_value=95):
            response = self.api(self.account_of(self.ysmay)).post(
                f"/api/missions/journal/{self.instance.pk}/resolve/",
                {"option_id": self.option.pk},
                format="json",
            )

        self.assertEqual(response.status_code, 200, response.content)
        line = response.json()["check_line"]
        self.assertEqual(line["check_name"], "<Climb>")
        self.assertIsInstance(line["difficulty_word"], str)
        self.assertIsInstance(line["rank_gap"], int)
        self.assertEqual(line["roller_name"], "Ysmay")
        self.assertEqual(
            line["is_critical"],
            line["success_level_name"] in ("Critical Success", "Critical Failure"),
        )

    def test_telnet_prints_the_check_line_of_the_roll_before_the_story(self) -> None:
        """Regression for #5373. Telnet printed an outcome name and no line for the roll."""
        with patch("world.checks.services.random.randint", return_value=95):
            told = self.telnet(self.ysmay, f"mission resolve {self.instance.pk} option=1")

        self.assertRegex(told, re.compile(r"\[<Climb> · [^()\]]+ \([+-]?\d+\)\] You: [A-Za-z ]+\."))


class AGroupMissionOptionRolledByOneOfTheParty(JourneyCase):
    """Ysmay and Hobb pick and vote for the climb; Ysmay, a picker, performs it."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        room = self.make_room("The Quarry")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        template = MissionTemplateFactory(name="The Quarry Climb Together")
        entry = MissionNodeFactory(
            template=template, key="entry", is_entry=True, conflict_mode=ConflictMode.GROUP_VOTE
        )
        dest = MissionNodeFactory(template=template, key="dest")
        option = MissionOptionFactory(
            node=entry,
            order=0,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=CheckTypeFactory(name="<Climb>"),
            authored_ic_framing="[Climb the face]",
        )
        for outcome in CheckOutcome.objects.all():
            MissionOptionRouteFactory(
                option=option,
                outcome_tier=outcome,
                target_node=dest,
                consequence=ConsequenceFactory(outcome_tier=outcome, label="<Landing>"),
            )
        self.instance = staff_assign_mission(template, self.ysmay)
        share_mission(self.instance, self.hobb)

    def climb_together(self) -> None:
        for player in (self.ysmay, self.hobb):
            self.telnet(player, f"mission pick {self.instance.pk} option=1")
        with patch("world.checks.services.random.randint", return_value=95):
            for player in (self.ysmay, self.hobb):
                self.telnet(player, f"mission vote {self.instance.pk} option=1")

    def test_every_member_of_the_party_reads_the_roll_naming_who_rolled(self) -> None:
        """Regression for #5373. A group option's roll showed no check line to anyone."""
        self.connect_telnet(self.hobb)
        self.connect_telnet(self.ysmay)

        with self.captureOnCommitCallbacks(execute=True):
            self.climb_together()

        for player in (self.ysmay, self.hobb):
            self.assertRegex(
                self.said(player), r"\[<Climb>[^\]]*\] Ysmay: [A-Za-z ]+\.", player.key
            )
