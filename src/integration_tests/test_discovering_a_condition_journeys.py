"""Journeys for discovering a condition through a check (#5373).

Ysmay and Hobb stand in the Old Hollow with a scene running. A check they can both take has one
outcome on its Success level that gives a condition nobody has discovered yet, and ordinary
outcomes on its other levels that give ordinary conditions. Staff gave the condition a
discovery achievement named in the fixtures.

What the issue's rules say, and what these journeys check against it:

- An outcome that gives a condition with an undiscovered discovery achievement is shown as
  hidden until someone discovers it: the web client reads it as a question mark, with no name.
- Outcomes whose conditions have no discovery achievement are never hidden.
- When the hidden outcome lands, the wheel names it, carries the discovery and who found it,
  and the roller's line names it.
- From then on both players read the outcome by name, and one Discovery exists.
- A second roll that lands on it makes no second Discovery and the wheel carries no discovery.
- When the condition lands on someone who cannot earn achievements, such as an NPC, the roller
  gets the discovery.

The condition and consequence names are written here as fixtures, so the expected values come
from the arrangement and the rules, never from reading the display code back.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import json
from typing import Any

from rest_framework import status

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.achievements.factories import AchievementFactory
from world.achievements.models import Discovery
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import CheckTypeFactory, ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import CapabilityTypeFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.magic.factories import (
    CharacterAnimaFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
)
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateConsequenceFactory,
    ChallengeTemplateFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeApproach, ChallengeInstance
from world.roster.models import RosterTenure
from world.scenes.models import Scene
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome, ResultChart

HIDDEN_CONDITION = "<Hidden condition>"
HIDDEN_ACHIEVEMENT = "<Found: hidden condition>"
HIDDEN_LABEL = "<Hollow Secret>"


@dataclass(frozen=True)
class PoolRow:
    """One outcome of the check: its success level, label, condition and who it lands on."""

    outcome: CheckOutcome
    label: str
    condition: ConditionTemplate
    target: str = EffectTarget.SELF
    theater: bool = False


def persona_of(character: Any) -> Any:
    return character.sheet_data.primary_persona


def payload_text(payload: object) -> str:
    """The whole payload as the JSON a web client receives."""
    return json.dumps(payload, sort_keys=True)


class _TheOldHollow(JourneyCase):
    """Ysmay and Hobb are in the Old Hollow, both can take the check, and a scene runs."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.room = self.make_room("The Old Hollow")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.watch(self.ysmay, self.hobb)
        self.telnet(self.ysmay, "scene start")
        self.scene = Scene.objects.active_for_room(self.room).first()
        self.assertIsNotNone(self.scene)
        self.telnet(self.ysmay, "say Hello.")
        self.telnet(self.hobb, "say Hello.")

        self.probing = CheckTypeFactory(name="<Probing>")
        self.scaling = CapabilityTypeFactory(name="<Scaling>")
        technique = TechniqueFactory(name="<Spider Step>", damage_profile=False)
        TechniqueCapabilityGrantFactory(
            technique=technique,
            capability=self.scaling,
            base_value=5,
            intensity_multiplier=Decimal(0),
        )
        for player in (self.ysmay, self.hobb):
            grant_technique(persona_of(player), technique)
            # Probing by Spider Step casts it (#5503), paid from their anima.
            CharacterAnimaFactory(character=player.sheet_data, current=20, maximum=20)

        self.success = CheckOutcome.objects.get(name="Success")
        self.failure = CheckOutcome.objects.get(name="Failure")
        self.botch = CheckOutcome.objects.get(name="Critical Failure")
        self.ordinary_a = ConditionTemplateFactory(name="<Ordinary condition A>")
        self.ordinary_b = ConditionTemplateFactory(name="<Ordinary condition B>")
        self.achievement = AchievementFactory(name=HIDDEN_ACHIEVEMENT, slug="found-hidden")
        self.hidden = ConditionTemplateFactory(
            name=HIDDEN_CONDITION, discovery_achievement=self.achievement
        )

    # -- arranging --------------------------------------------------------------

    def make_check(self, name: str, rows: list[PoolRow]) -> ChallengeApproach:
        """A check Ysmay and Hobb can take through the Scaling they both have.

        Each row is an outcome of the check with an effect that gives its condition.
        """
        template = ChallengeTemplateFactory(name=name, severity_level=1)
        prop = PropertyFactory(name=f"{name} stone")
        template.properties.add(prop)
        application = ApplicationFactory(
            name=f"{name} way", capability=self.scaling, target_property=prop
        )
        for row in rows:
            consequence = ConsequenceFactory(
                outcome_tier=row.outcome, label=row.label, theater=row.theater
            )
            ConsequenceEffectFactory(
                consequence=consequence,
                effect_type=EffectType.APPLY_CONDITION,
                condition_template=row.condition,
                target=row.target,
            )
            ChallengeTemplateConsequenceFactory(
                challenge_template=template, consequence=consequence
            )
        return ChallengeApproachFactory(
            challenge_template=template,
            application=application,
            check_type=self.probing,
            display_name=f"<Probe {name}>",
            action_template=None,
        )

    def make_face(self, approach: ChallengeApproach, *, target: Any = None) -> ChallengeInstance:
        """A fresh copy of the check's challenge in the room, on ``target`` when given."""
        return ChallengeInstance.objects.create(
            template=approach.challenge_template,
            location=self.room,
            target_object=target or ObjectDBFactory(db_key="<a hollow stone>", location=self.room),
            is_active=True,
            is_revealed=True,
        )

    # -- reading ----------------------------------------------------------------

    def card_read_by(
        self, character: Any, approach: ChallengeApproach, face: ChallengeInstance
    ) -> dict[str, Any]:
        """The check card of ``approach`` on ``face`` in the action listing the web client
        reads for ``character``."""
        response = self.api(self.account_of(character)).get(
            f"/api/actions/characters/{character.pk}/available/", {"page_size": 100}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        listed = [
            action
            for action in response.json()["results"]
            if action["ref"]["approach_id"] == approach.pk
            and action["ref"]["challenge_instance_id"] == face.pk
        ]
        self.assertEqual(len(listed), 1, f"{character.key} was listed {len(listed)} copies")
        card = listed[0]["check_card"]
        self.assertIsNotNone(card)
        return card

    def outcomes_at(self, card: dict[str, Any], level_name: str) -> list[dict[str, Any]]:
        """The outcomes the card lists under the result called ``level_name``."""
        (result,) = [row for row in card["results"] if row["name"] == level_name]
        return result["outcomes"]

    def wheels_sent_to(self, character: Any) -> list[dict[str, Any]]:
        """Every ``roulette_result`` payload ``character`` was sent, oldest first."""
        return [
            kwargs["roulette_result"][1]
            for _args, kwargs in self.mailbox(character).calls
            if "roulette_result" in kwargs
        ]

    def feed_lines_read_by(self, character: Any) -> list[dict[str, Any]]:
        """The check lines of every row of the scene's feed, as ``character`` reads it."""
        response = self.api(self.account_of(character)).get(
            "/api/interactions/", {"scene": self.scene.pk}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) else data
        return [line for row in rows for line in row["check_lines"]]

    def tenure_of(self, character: Any) -> RosterTenure:
        return RosterTenure.objects.get(
            roster_entry__character_sheet=character.sheet_data, end_date=None
        )

    # -- acting -----------------------------------------------------------------

    def take(
        self,
        character: Any,
        approach: ChallengeApproach,
        outcome: CheckOutcome,
        *,
        target: Any = None,
    ) -> dict[str, Any]:
        """``character`` takes the check on a fresh copy on the web, the outcome forced."""
        face = self.make_face(approach, target=target)
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(outcome):
            response = self.api(self.account_of(character)).post(
                f"/api/actions/characters/{character.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "challenge",
                        "challenge_instance_id": face.pk,
                        "approach_id": approach.pk,
                    },
                    "kwargs": {},
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()

    def assert_hidden_nowhere(self, payload: object, where: str) -> None:
        text = payload_text(payload)
        for name in (HIDDEN_CONDITION, HIDDEN_ACHIEVEMENT, HIDDEN_LABEL):
            self.assertNotIn(name, text, f"{name} is in {where}")


class _TheHollowCheck(_TheOldHollow):
    """The check has three outcomes: a hidden one on Success, an ordinary one on Failure and
    an ordinary one on Critical Failure."""

    def setUp(self) -> None:
        super().setUp()
        self.approach = self.make_check(
            "<Old Hollow>",
            [
                PoolRow(self.success, HIDDEN_LABEL, self.hidden, theater=True),
                PoolRow(self.failure, "<Slip>", self.ordinary_a),
                PoolRow(self.botch, "<Bruise>", self.ordinary_b),
            ],
        )
        self.reading_face = self.make_face(self.approach)

    def card_of(self, character: Any) -> dict[str, Any]:
        return self.card_read_by(character, self.approach, self.reading_face)

    def land_on_the_hidden_outcome(self, character: Any) -> dict[str, Any]:
        return self.take(character, self.approach, self.success)


class ACheckWithAnOutcomeNobodyHasFound(_TheHollowCheck):
    """Ysmay and Hobb read the card before anyone has gained the condition."""

    def test_both_players_read_the_outcome_as_a_question_mark(self) -> None:
        for player in (self.ysmay, self.hobb):
            card = self.card_of(player)

            outcomes = self.outcomes_at(card, "Success")
            self.assertEqual(len(outcomes), 1, player.key)
            self.assertTrue(outcomes[0]["hidden"], player.key)
            self.assertIsNone(outcomes[0]["label"], player.key)
            self.assert_hidden_nowhere(card, f"{player.key}'s card")

    def test_the_ordinary_outcomes_are_named_for_both_players(self) -> None:
        for player in (self.ysmay, self.hobb):
            card = self.card_of(player)

            self.assertEqual(
                [(row["label"], row["hidden"]) for row in self.outcomes_at(card, "Failure")],
                [("<Slip>", False)],
                player.key,
            )
            self.assertEqual(
                [
                    (row["label"], row["hidden"])
                    for row in self.outcomes_at(card, "Critical Failure")
                ],
                [("<Bruise>", False)],
                player.key,
            )


class ARollThatLandsOnTheHiddenOutcome(_TheHollowCheck):
    """Ysmay takes the check and lands on the outcome nobody has found."""

    def test_the_wheel_names_it_and_carries_the_discovery_for_both_players(self) -> None:
        self.land_on_the_hidden_outcome(self.ysmay)

        for player in (self.ysmay, self.hobb):
            wheels = self.wheels_sent_to(player)
            self.assertEqual(len(wheels), 1, f"{player.key} was sent {len(wheels)} wheels")
            frame = wheels[0]
            levels = {level["success_level"]: level for level in frame["levels"]}
            self.assertEqual(frame["landed_level"], self.success.success_level)
            self.assertEqual(
                [
                    (row["label"], row["hidden"])
                    for row in levels[self.success.success_level]["outcomes"]
                ],
                [(None, True)],
                player.key,
            )
            self.assertEqual(frame["revealed_label"], HIDDEN_LABEL, player.key)
            self.assertEqual(
                frame["discovery"],
                {"name": HIDDEN_CONDITION, "found_by": persona_of(self.ysmay).name},
                player.key,
            )

    def test_the_levels_of_the_wheel_do_not_name_the_hidden_outcome(self) -> None:
        self.land_on_the_hidden_outcome(self.ysmay)

        for player in (self.ysmay, self.hobb):
            (frame,) = self.wheels_sent_to(player)
            self.assert_hidden_nowhere(frame["levels"], f"{player.key}'s wheel levels")
            listed = [row for level in frame["levels"] for row in level["outcomes"]]
            self.assertTrue(
                all(row["label"] in ("<Slip>", "<Bruise>", None) for row in listed), listed
            )
            self.assertEqual([row["label"] for row in listed if row["hidden"]], [None], player.key)

    def test_the_roller_reads_the_outcome_in_her_own_line(self) -> None:
        body = self.land_on_the_hidden_outcome(self.ysmay)

        self.assertIn(f"{persona_of(self.ysmay).name}: Success. {HIDDEN_LABEL}", body["message"])
        (line,) = self.feed_lines_read_by(self.ysmay)
        self.assertEqual(line["outcome_label"], HIDDEN_LABEL)
        self.assertEqual(line["success_level_name"], "Success")

    def test_hobb_reads_the_outcome_in_the_feed(self) -> None:
        self.land_on_the_hidden_outcome(self.ysmay)

        self.assertShownRow(self.hobb, f"{persona_of(self.ysmay).name}: Success. {HIDDEN_LABEL}")
        (line,) = self.feed_lines_read_by(self.hobb)
        self.assertEqual(line["outcome_label"], HIDDEN_LABEL)


class AfterTheOutcomeHasLanded(_TheHollowCheck):
    """Ysmay has landed on the hidden outcome and gained its condition."""

    def setUp(self) -> None:
        super().setUp()
        self.land_on_the_hidden_outcome(self.ysmay)

    def test_exactly_one_discovery_exists_and_it_is_the_rollers(self) -> None:
        discoveries = Discovery.objects.filter(achievement=self.achievement)

        self.assertEqual(discoveries.count(), 1)
        self.assertEqual(discoveries.get().discovered_by_tenure, self.tenure_of(self.ysmay))

    def test_the_roller_holds_the_condition(self) -> None:
        self.assertTrue(
            ConditionInstance.objects.filter(target=self.ysmay, condition=self.hidden).exists()
        )

    def test_both_players_now_read_the_outcome_by_name_on_the_card(self) -> None:
        for player in (self.ysmay, self.hobb):
            card = self.card_of(player)

            self.assertEqual(
                [(row["label"], row["hidden"]) for row in self.outcomes_at(card, "Success")],
                [(HIDDEN_LABEL, False)],
                player.key,
            )

    def test_a_second_roll_that_lands_on_it_makes_no_second_discovery(self) -> None:
        wheels_before = len(self.wheels_sent_to(self.hobb))

        self.land_on_the_hidden_outcome(self.hobb)

        self.assertEqual(Discovery.objects.filter(achievement=self.achievement).count(), 1)
        self.assertEqual(
            Discovery.objects.get(achievement=self.achievement).discovered_by_tenure,
            self.tenure_of(self.ysmay),
        )
        wheels = self.wheels_sent_to(self.hobb)
        self.assertEqual(len(wheels), wheels_before + 1)
        frame = wheels[-1]
        self.assertEqual(frame["landed_level"], self.success.success_level)
        self.assertIsNone(frame["discovery"])
        self.assertIsNone(frame["revealed_label"])
        levels = {level["success_level"]: level for level in frame["levels"]}
        self.assertEqual(
            [
                (row["label"], row["hidden"])
                for row in levels[self.success.success_level]["outcomes"]
            ],
            [(HIDDEN_LABEL, False)],
        )
        (first_frame, *_later) = self.wheels_sent_to(self.ysmay)
        self.assertIsNotNone(first_frame["discovery"])
        self.assertEqual(
            [frame for frame in self.wheels_sent_to(self.ysmay) if frame["discovery"]],
            [first_frame],
        )


class AConditionLandingOnSomeoneWhoCannotEarnIt(_TheOldHollow):
    """Ysmay's check puts a hidden condition on the guard, whom nobody plays."""

    MARKED = "<Marked condition>"
    MARKED_ACHIEVEMENT = "<Found: marked condition>"
    MARKED_LABEL = "<Guard Struck>"

    def setUp(self) -> None:
        super().setUp()
        self.guard = CharacterFactory(db_key="<Guard>", location=self.room)
        self.marked = ConditionTemplateFactory(
            name=self.MARKED,
            discovery_achievement=AchievementFactory(
                name=self.MARKED_ACHIEVEMENT, slug="found-marked"
            ),
        )
        self.approach = self.make_check(
            "<Guard Post>",
            [
                PoolRow(
                    self.success,
                    self.MARKED_LABEL,
                    self.marked,
                    target=EffectTarget.TARGET,
                    theater=True,
                )
            ],
        )
        self.reading_face = self.make_face(self.approach, target=self.guard)

    def test_both_players_read_the_outcome_as_a_question_mark(self) -> None:
        for player in (self.ysmay, self.hobb):
            card = self.card_read_by(player, self.approach, self.reading_face)

            outcomes = self.outcomes_at(card, "Success")
            self.assertEqual([(row["label"], row["hidden"]) for row in outcomes], [(None, True)])
            text = payload_text(card)
            for name in (self.MARKED, self.MARKED_ACHIEVEMENT, self.MARKED_LABEL):
                self.assertNotIn(name, text, f"{name} is in {player.key}'s card")

    def test_the_guard_holds_the_condition_and_the_roller_gets_the_discovery(self) -> None:
        self.take(self.ysmay, self.approach, self.success, target=self.guard)

        self.assertTrue(
            ConditionInstance.objects.filter(target=self.guard, condition=self.marked).exists()
        )
        self.assertFalse(
            ConditionInstance.objects.filter(target=self.ysmay, condition=self.marked).exists()
        )
        discoveries = Discovery.objects.filter(achievement=self.marked.discovery_achievement)
        self.assertEqual(discoveries.count(), 1)
        self.assertEqual(discoveries.get().discovered_by_tenure, self.tenure_of(self.ysmay))

    def test_the_wheel_names_the_outcome_and_who_found_it_for_both_players(self) -> None:
        self.take(self.ysmay, self.approach, self.success, target=self.guard)

        for player in (self.ysmay, self.hobb):
            (frame,) = self.wheels_sent_to(player)
            self.assertEqual(frame["revealed_label"], self.MARKED_LABEL, player.key)
            self.assertEqual(
                frame["discovery"],
                {"name": self.MARKED, "found_by": persona_of(self.ysmay).name},
                player.key,
            )

    def test_the_line_names_the_outcome_for_both_players(self) -> None:
        self.take(self.ysmay, self.approach, self.success, target=self.guard)

        for player in (self.ysmay, self.hobb):
            (line,) = self.feed_lines_read_by(player)
            self.assertEqual(line["outcome_label"], self.MARKED_LABEL, player.key)
