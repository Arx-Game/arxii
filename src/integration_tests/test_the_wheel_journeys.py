"""Journeys for the shared two-level wheel (#5373).

Journey 3: Ysmay takes a social action on Hobb in the Lantern while Bram looks on, none of
them in a fight. The roller, the target and the onlooker each get one wheel for a public
action, in the two-level shape: the success levels with their weights, and the one that
came up. A whispered action gives the wheel to the roller and the target only.

Journey 4: Ysmay climbs the quarry face. One approach has a result that can kill, the other
has none. The check card the web client lists marks the result that can kill. On telnet the
first send of the approach prints the card and the instruction to send it again, and the
second send rolls. Telnet prints no wheel and no "vs" with a number. The web client gets a
wheel for the approach with a result that can kill whichever result comes up, and none for
the approach with nothing ticked. Everyone in the scene reads one feed line for each roll,
and telnet prints the same line to the roller after the second send.

The telnet journey types ``take_approach``, a command that dispatches the approach. No
player command reaches a challenge approach today, so the journey adds one to the
character's own command set and types it through the command handler.

A third face has one result ticked "Spin the wheel" and nothing that can kill: the wheel
spins when that result comes up and not when another does. When building the wheel fails,
the climb still resolves, its line still reaches the room, and the failure is logged.

A fourth face is climbed through a gated action template: its own pool holds nothing that
can kill and its activation gate's pool does. The listed card marks it as able to kill, and
the first telnet send rolls nothing.
"""

from __future__ import annotations

from decimal import Decimal
import re
from unittest.mock import patch

from django.test import tag
from evennia.commands.cmdset import CmdSet
from evennia.objects.models import ObjectDB

from actions.constants import (
    ActionBackend,
    ActionCategory,
    ActionTargetType,
    GateRole,
    Pipeline,
)
from actions.factories import (
    ActionTemplateFactory,
    ActionTemplateGateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from actions.types import ActionRef
from commands import pending_actions
from commands.command import DispatchCommand
from evennia_extensions.factories import ObjectDBFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import CapabilityTypeFactory
from world.consent.factories import SocialConsentCategoryFactory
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
from world.mechanics.models import ChallengeApproach, ChallengeInstance, CharacterChallengeRecord
from world.scenes.block_services import create_block
from world.scenes.constants import InteractionMode
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.scenes.mute_services import set_mute
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome, ResultChart

# A roll of 95 lands in the top band of every chart CheckSystemSetupFactory builds.
ROLL_WELL = patch("world.checks.services.random.randint", return_value=95)

# What a two-level wheel frame holds, and what the old shape held.
FRAME_KEYS = {
    "levels",
    "landed_level",
    "check_name",
    "difficulty_word",
    "rank_gap",
    "roller_name",
}
LEVEL_KEYS = {"success_level", "name", "weight", "can_kill", "outcomes"}
OLD_FRAME_KEYS = {"template_name", "consequences", "stage_label"}
WHEEL_TOTAL = 1000


def persona_of(character: ObjectDB):
    return character.sheet_data.primary_persona


class _TheLantern(JourneyCase):
    """Ysmay, Hobb and Bram are in the Lantern, and none of them is in a fight."""

    def wheels_sent_to(self, character: ObjectDB) -> list[dict]:
        """Every ``roulette_result`` payload ``character`` was sent, oldest first."""
        return [
            kwargs["roulette_result"][1]
            for _args, kwargs in self.mailbox(character).calls
            if "roulette_result" in kwargs
        ]


class ASocialActionOutsideAFight(_TheLantern):
    """Ysmay persuades Hobb with Bram looking on."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.seed_social_engagement()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.bram = self.make_player("Bram", room=self.room)
        self.watch(self.ysmay, self.hobb, self.bram)
        self.scene = SceneFactory(room=self.room)
        self.check_type = CheckTypeFactory(name="<Persuasion>")
        template = ActionTemplateFactory(
            name="Persuade",
            category=ActionCategory.SOCIAL,
            target_type=ActionTargetType.SINGLE,
            check_type=self.check_type,
            consent_category=SocialConsentCategoryFactory(key="antagonism", name="<Antagonism>"),
        )
        template.category = ActionCategory.SOCIAL
        template.save(update_fields=["category"])

    def persuade(self, **extra: object) -> dict:
        """Ysmay persuades Hobb and Hobb accepts, the way the browser sends both."""
        asked = self.api(self.account_of(self.ysmay)).post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": persona_of(self.ysmay).pk,
                "target_persona": persona_of(self.hobb).pk,
                "action_key": "persuade",
                **extra,
            },
            format="json",
        )
        self.assertEqual(asked.status_code, 201, asked.content)
        with self.captureOnCommitCallbacks(execute=True), ROLL_WELL:
            answered = self.api(self.account_of(self.hobb)).post(
                f"/api/action-requests/{asked.json()['id']}/respond/",
                {"decision": "accept"},
                format="json",
            )
        self.assertEqual(answered.status_code, 200, answered.content)
        self.assertEqual(answered.json()["status"], "resolved")
        return answered.json()

    def feed_level(self, mode: str) -> int:
        """The success level the feed line of the action reports, from its outcome name.

        The line is "<actor> attempts to persuade <target>: <outcome> <the contest's bar>",
        so the outcome is the longest outcome name the text after the colon opens with.
        """
        line = Interaction.objects.get(scene=self.scene, mode=mode)
        told = line.content.split(": ", 1)[1]
        named = [o for o in CheckOutcome.objects.all() if told.startswith(o.name)]
        return max(named, key=lambda outcome: len(outcome.name)).success_level

    def assert_two_level_frame(self, frame: dict) -> None:
        self.assertTrue(set(frame) >= FRAME_KEYS, sorted(frame))
        self.assertFalse(OLD_FRAME_KEYS & set(frame), sorted(frame))
        self.assertTrue(frame["levels"])
        for level in frame["levels"]:
            self.assertTrue(set(level) >= LEVEL_KEYS, sorted(level))
            self.assertFalse(level["can_kill"])
        self.assertEqual(sum(level["weight"] for level in frame["levels"]), WHEEL_TOTAL)
        self.assertIn(frame["landed_level"], [level["success_level"] for level in frame["levels"]])
        self.assertEqual(frame["check_name"], "<Persuasion>")
        self.assertEqual(frame["roller_name"], persona_of(self.ysmay).name)
        # The word is the name of the chart staff authored for the gap, and the gap is one
        # of the charts the arrangement built.
        self.assertIn(frame["rank_gap"], range(-2, 3))
        self.assertEqual(
            frame["difficulty_word"],
            ResultChart.objects.get(rank_difference=frame["rank_gap"]).name,
        )

    def test_the_room_watches_one_wheel_for_a_public_action(self) -> None:
        self.persuade()

        for watcher in (self.ysmay, self.hobb, self.bram):
            wheels = self.wheels_sent_to(watcher)
            self.assertEqual(len(wheels), 1, f"{watcher.key} was sent {len(wheels)} wheels")
            self.assert_two_level_frame(wheels[0])
        self.assertEqual(
            self.wheels_sent_to(self.bram)[0]["landed_level"],
            self.feed_level(InteractionMode.ACTION),
        )
        self.assertShownRow(self.bram, "attempts to persuade")

    def test_a_viewer_who_blocked_or_muted_the_roller_is_sent_no_wheel(self) -> None:
        """Regression for #5373. Their feed hides the roller's row, but the live wheel
        still opened for them."""
        wren = self.make_player("Wren", room=self.room)
        self.watch(wren)
        create_block(
            blocker_account=self.account_of(self.bram),
            blocker_persona=persona_of(self.bram),
            blocked_persona=persona_of(self.ysmay),
            reason="<test>",
        )
        set_mute(
            owner=PlayerData.objects.get(account=self.account_of(wren)),
            muted_persona=persona_of(self.ysmay),
        )

        self.persuade()

        self.assertEqual(self.wheels_sent_to(self.bram), [])
        self.assertEqual(self.wheels_sent_to(wren), [])
        for watcher in (self.ysmay, self.hobb):
            self.assertEqual(len(self.wheels_sent_to(watcher)), 1, watcher.key)

    def test_a_whispered_action_gives_the_wheel_to_the_two_it_is_between(self) -> None:
        self.persuade(delivery="whisper")

        for party in (self.ysmay, self.hobb):
            wheels = self.wheels_sent_to(party)
            self.assertEqual(len(wheels), 1, f"{party.key} was sent {len(wheels)} wheels")
            self.assert_two_level_frame(wheels[0])
            self.assertShownRow(party, "attempts to persuade")
        self.assertEqual(
            self.wheels_sent_to(self.ysmay)[0]["landed_level"],
            self.feed_level(InteractionMode.WHISPER),
        )
        self.assertEqual(self.wheels_sent_to(self.bram), [])
        self.assertNotShownRow(self.bram, "attempts to persuade")
        whisper = Interaction.objects.get(scene=self.scene, mode=InteractionMode.WHISPER)
        for party in (self.ysmay, self.hobb):
            self.assertTrue(
                Interaction.objects.visible_to(self.account_of(party)).filter(id=whisper.id)
            )
        self.assertFalse(
            Interaction.objects.visible_to(self.account_of(self.bram)).filter(id=whisper.id)
        )


class _TheQuarryFace(_TheLantern):
    """Ysmay can climb two faces at the quarry through a technique that grants Scaling.

    The sheer face has a Critical Failure ticked "Can kill". The smooth face has nothing
    ticked.
    """

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.addCleanup(pending_actions._PENDING.clear)
        self.room = self.make_room("The Old Quarry")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.watch(self.ysmay)
        self.scene = SceneFactory(room=self.room)
        self.climbing = CheckTypeFactory(name="<Climbing>")
        scaling = CapabilityTypeFactory(name="<Scaling>")
        self.scaling = scaling
        climber = TechniqueFactory(name="<Spider Step>", damage_profile=False)
        TechniqueCapabilityGrantFactory(
            technique=climber,
            capability=scaling,
            base_value=5,
            intensity_multiplier=Decimal(0),
        )
        grant_technique(persona_of(self.ysmay), climber)
        # Climbing by Spider Step casts it (#5503), paid from her anima.
        CharacterAnimaFactory(character=self.ysmay.sheet_data, current=20, maximum=20)
        self.success = CheckOutcome.objects.get(name="Success")
        self.failure = CheckOutcome.objects.get(name="Failure")
        self.botch = CheckOutcome.objects.get(name="Critical Failure")
        self.sheer_approach, self.sheer_face = self.face(
            "<Quarry Face>", "<Climb the face>", lethal=True
        )
        self.smooth_approach, self.smooth_face = self.face(
            "<Smooth Wall>", "<Climb the wall>", lethal=False
        )

    def face(
        self,
        name: str,
        approach_name: str,
        *,
        lethal: bool,
        spins_on: CheckOutcome | None = None,
    ) -> tuple[ChallengeApproach, ChallengeInstance]:
        template = ChallengeTemplateFactory(name=name, severity_level=1)
        prop = PropertyFactory(name=f"{name} stone")
        template.properties.add(prop)
        application = ApplicationFactory(
            name=f"{approach_name} way", capability=self.scaling, target_property=prop
        )
        rows = [
            ConsequenceFactory(outcome_tier=self.success, label="<Clean Climb>"),
            ConsequenceFactory(outcome_tier=self.failure, label="<Slip>"),
            ConsequenceFactory(
                outcome_tier=self.botch,
                label="<Fall>" if lethal else "<Hard Fall>",
                character_loss=lethal,
            ),
        ]
        for row in rows:
            if row.outcome_tier == spins_on:
                row.theater = True
                row.save(update_fields=["theater"])
            ChallengeTemplateConsequenceFactory(challenge_template=template, consequence=row)
        approach = ChallengeApproachFactory(
            challenge_template=template,
            application=application,
            check_type=self.climbing,
            display_name=approach_name,
            action_template=None,
        )
        face = ChallengeInstance.objects.create(
            template=template,
            location=self.room,
            target_object=ObjectDBFactory(db_key=f"{name} rock", location=self.room),
            is_active=True,
            is_revealed=True,
        )
        return approach, face

    def ref_of(self, approach: ChallengeApproach, face: ChallengeInstance) -> ActionRef:
        return ActionRef(
            backend=ActionBackend.CHALLENGE,
            challenge_instance_id=face.pk,
            approach_id=approach.pk,
        )

    def add_take_approach(self, approach: ChallengeApproach, face: ChallengeInstance) -> None:
        """Give Ysmay ``take_approach``, which dispatches ``approach`` on ``face``."""
        ref = self.ref_of(approach, face)

        class TakeApproach(DispatchCommand):
            key = "take_approach"
            locks = "cmd:all()"

            def resolve_action_ref(self) -> ActionRef:
                return ref

            def resolve_action_args(self) -> dict:
                return {}

        class ApproachCmdSet(CmdSet):
            key = "approach_probe"

            def at_cmdset_creation(self) -> None:
                self.add(TakeApproach())

        self.ysmay.cmdset.add(ApproachCmdSet, persistent=False)
        self.addCleanup(self.ysmay.cmdset.remove, ApproachCmdSet)

    def listed_card(self, approach: ChallengeApproach) -> dict:
        """The check card of ``approach`` in the action listing the web client reads."""
        response = self.api(self.account_of(self.ysmay)).get(
            f"/api/actions/characters/{self.ysmay.pk}/available/", {"page_size": 100}
        )
        self.assertEqual(response.status_code, 200, response.content)
        listed = [
            action
            for action in response.json()["results"]
            if action["ref"]["approach_id"] == approach.pk
        ]
        self.assertEqual(len(listed), 1)
        return listed[0]["check_card"]

    def climb(
        self, approach: ChallengeApproach, original: ChallengeInstance, outcome: CheckOutcome
    ):
        """Ysmay climbs a fresh copy of the face on the web, the success level forced."""
        face = ChallengeInstance.objects.create(
            template=original.template,
            location=self.room,
            target_object=ObjectDBFactory(db_key="a fresh rock", location=self.room),
            is_active=True,
            is_revealed=True,
        )
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(outcome):
            response = self.api(self.account_of(self.ysmay)).post(
                f"/api/actions/characters/{self.ysmay.pk}/dispatch/",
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
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def feed_lines_read_by(self, character: ObjectDB) -> list[dict]:
        """The check lines of every row of the scene's feed, as ``character`` reads it."""
        response = self.api(self.account_of(character)).get(
            "/api/interactions/", {"scene": self.scene.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) else data
        return [line for row in rows for line in row["check_lines"]]


class AChallengeWithAResultThatCanKill(_TheQuarryFace):
    """Ysmay climbs with Bram looking on."""

    def setUp(self) -> None:
        super().setUp()
        self.bram = self.make_player("Bram", room=self.room)
        self.watch(self.bram)

    def test_the_card_marks_the_result_that_can_kill_and_names_what_it_leads_to(self) -> None:
        card = self.listed_card(self.sheer_approach)

        self.assertTrue(card["can_kill"])
        results = {result["name"]: result for result in card["results"]}
        fall = results["Critical Failure"]
        self.assertTrue(fall["can_kill"])
        self.assertEqual(
            [(row["label"], row["hidden"], row["can_kill"]) for row in fall["outcomes"]],
            [("<Fall>", False, True)],
        )
        for name in ("Success", "Failure"):
            self.assertFalse(results[name]["can_kill"], name)
            self.assertFalse(any(row["can_kill"] for row in results[name]["outcomes"]), name)

    def test_a_face_with_nothing_ticked_has_no_mark_on_its_card(self) -> None:
        card = self.listed_card(self.smooth_approach)

        self.assertFalse(card["can_kill"])
        self.assertFalse(any(result["can_kill"] for result in card["results"]))
        labels = {row["label"] for result in card["results"] for row in result["outcomes"]}
        self.assertIn("<Hard Fall>", labels)

    def test_the_wheel_spins_whichever_level_comes_up(self) -> None:
        for sent, outcome in enumerate((self.success, self.failure), start=1):
            with self.subTest(outcome=outcome.name):
                self.climb(self.sheer_approach, self.sheer_face, outcome)

                wheels = self.wheels_sent_to(self.ysmay)
                self.assertEqual(len(wheels), sent)
                frame = wheels[-1]
                self.assertEqual(frame["landed_level"], outcome.success_level)
                self.assertEqual(frame["check_name"], "<Climbing>")
                levels = {level["success_level"]: level for level in frame["levels"]}
                self.assertTrue(levels[self.botch.success_level]["can_kill"])
                self.assertEqual(
                    [level["success_level"] for level in frame["levels"] if level["can_kill"]],
                    [self.botch.success_level],
                )

    @tag("regression")
    def test_the_wheel_names_an_outcome_without_effect(self) -> None:
        """Regression for #5994. The wheel showed the seeded key ``no_effect``."""
        template = self.sheer_approach.challenge_template
        clean = template.consequences.get(label="<Clean Climb>")
        clean.label = "no_effect"
        clean.save(update_fields=["label"])

        self.climb(self.sheer_approach, self.sheer_face, self.success)

        for player in (self.ysmay, self.bram):
            [frame] = self.wheels_sent_to(player)
            landed = next(
                level
                for level in frame["levels"]
                if level["success_level"] == frame["landed_level"]
            )
            self.assertEqual([row["label"] for row in landed["outcomes"]], ["Nothing happens."])

    def test_a_player_watching_the_scene_gets_the_wheel_and_the_line(self) -> None:
        self.climb(self.sheer_approach, self.sheer_face, self.failure)

        wheels = self.wheels_sent_to(self.bram)
        self.assertEqual(len(wheels), 1)
        self.assertEqual(wheels[0]["landed_level"], self.failure.success_level)
        self.assertEqual(wheels[0]["roller_name"], persona_of(self.ysmay).name)
        self.assertShownRow(
            self.bram, f"{persona_of(self.ysmay).name}: {self.failure.name}. <Slip>"
        )
        lines = self.feed_lines_read_by(self.bram)
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertEqual(line["check_name"], "<Climbing>")
        self.assertIsNotNone(line["difficulty_word"])
        self.assertIsInstance(line["rank_gap"], int)
        self.assertEqual(line["success_level_name"], self.failure.name)
        self.assertEqual(line["outcome_label"], "<Slip>")
        self.assertNotIn("modifiers", line)
        self.assertNotIn("modifier_total", line)

    def test_the_line_is_the_one_stored_roll(self) -> None:
        self.climb(self.sheer_approach, self.sheer_face, self.success)

        outcome = ConsequenceOutcome.objects.get(character=self.ysmay.sheet_data)
        self.assertIsNone(outcome.challenge_record_id)
        self.assertIsNotNone(outcome.action_interaction_id)
        self.assertEqual(outcome.outcome, self.success)
        self.assertEqual(
            Interaction.objects.filter(scene=self.scene, mode=InteractionMode.OUTCOME).count(), 1
        )

    def test_a_routine_climb_gets_no_wheel_on_the_web(self) -> None:
        body = self.climb(self.smooth_approach, self.smooth_face, self.success)

        self.assertTrue(
            CharacterChallengeRecord.objects.filter(
                character=self.ysmay.sheet_data,
                challenge_instance__template=self.smooth_face.template,
            ).exists()
        )
        self.assertRegex(body["message"], r"^\[<Climbing> · \S[^\]]* \([+-]\d+\)\] ")
        self.assertEqual(self.wheels_sent_to(self.ysmay), [])
        self.assertEqual(self.wheels_sent_to(self.bram), [])
        self.assertShownRow(self.bram, f"{persona_of(self.ysmay).name}: Success. <Clean Climb>")

        self.climb(self.sheer_approach, self.sheer_face, self.success)

        self.assertEqual(len(self.wheels_sent_to(self.ysmay)), 1)
        self.assertEqual(len(self.wheels_sent_to(self.bram)), 1)


class AResultTickedSpinTheWheel(_TheQuarryFace):
    """Ysmay crosses the scree with Bram looking on.

    The Failure is ticked "Spin the wheel" and nothing on the scree can kill.
    """

    def setUp(self) -> None:
        super().setUp()
        self.bram = self.make_player("Bram", room=self.room)
        self.watch(self.bram)
        self.scree_approach, self.scree = self.face(
            "<Loose Scree>", "<Cross the scree>", lethal=False, spins_on=self.failure
        )

    def test_the_wheel_spins_only_when_the_ticked_result_comes_up(self) -> None:
        self.climb(self.scree_approach, self.scree, self.success)

        self.assertEqual(self.wheels_sent_to(self.ysmay), [])
        self.assertEqual(self.wheels_sent_to(self.bram), [])

        self.climb(self.scree_approach, self.scree, self.failure)

        for watcher in (self.ysmay, self.bram):
            wheels = self.wheels_sent_to(watcher)
            self.assertEqual(len(wheels), 1, f"{watcher.key} was sent {len(wheels)} wheels")
            self.assertEqual(wheels[0]["landed_level"], self.failure.success_level)
            self.assertFalse(any(level["can_kill"] for level in wheels[0]["levels"]))


class AWheelThatCannotBeSent(_TheQuarryFace):
    """Building the wheel raises while Ysmay climbs the sheer face, with Bram looking on."""

    def setUp(self) -> None:
        super().setUp()
        self.bram = self.make_player("Bram", room=self.room)
        self.watch(self.bram)

    def test_the_roll_resolves_and_the_room_reads_its_line(self) -> None:
        broken_wheel = patch(
            "world.checks.theater.build_wheel_payload",
            autospec=True,
            side_effect=RuntimeError("<the wheel broke>"),
        )

        with broken_wheel as built, self.assertLogs("django.test", level="ERROR") as logged:
            body = self.climb(self.sheer_approach, self.sheer_face, self.failure)

        built.assert_called_once()
        self.assertIn("<the wheel broke>", "\n".join(logged.output))
        self.assertEqual(self.wheels_sent_to(self.ysmay), [])
        self.assertEqual(self.wheels_sent_to(self.bram), [])
        self.assertRegex(body["message"], r"^\[<Climbing> · \S[^\]]* \([+-]\d+\)\] ")
        record = CharacterChallengeRecord.objects.get(character=self.ysmay.sheet_data)
        self.assertEqual(record.outcome, self.failure)
        self.assertShownRow(
            self.bram, f"{persona_of(self.ysmay).name}: {self.failure.name}. <Slip>"
        )
        lines = self.feed_lines_read_by(self.bram)
        self.assertEqual([line["outcome_label"] for line in lines], ["<Slip>"])


class ATelnetPlayerFacingAResultThatCanKill(_TheQuarryFace):
    """Ysmay types ``take_approach`` for the sheer face."""

    def setUp(self) -> None:
        super().setUp()
        self.add_take_approach(self.sheer_approach, self.sheer_face)

    def test_the_first_send_shows_the_card_and_rolls_nothing(self) -> None:
        feed_before = Interaction.objects.count()

        told = self.telnet(self.ysmay, "take_approach")

        self.assertRegex(told, r"\[<Climbing> · \S[^\]]* \([+-]\d+\)\]")
        self.assertIn("<Quarry Face>", told)
        self.assertIn("A Critical Failure can kill.", told)
        self.assertIn("Send the command again to go ahead.", told)
        self.assertFalse(
            CharacterChallengeRecord.objects.filter(character=self.ysmay.sheet_data).exists()
        )
        self.assertFalse(
            ConsequenceOutcome.objects.filter(character=self.ysmay.sheet_data).exists()
        )
        self.assertEqual(Interaction.objects.count(), feed_before)

    def test_the_second_send_rolls_and_telnet_prints_no_wheel(self) -> None:
        self.telnet(self.ysmay, "take_approach")

        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.success):
            told = self.telnet(self.ysmay, "take_approach")

        self.assertRegex(told, r"\[<Climbing> · \S[^\]]* \([+-]\d+\)\] ")
        self.assertEqual(told.count(f"{persona_of(self.ysmay).name}: Success."), 1)
        self.assertIn("<Clean Climb>", told)
        record = CharacterChallengeRecord.objects.get(character=self.ysmay.sheet_data)
        self.assertEqual(record.challenge_instance, self.sheer_face)
        self.assertEqual(record.outcome, self.success)
        self.assertTrue(ConsequenceOutcome.objects.filter(character=self.ysmay.sheet_data).exists())
        self.assertNotIn("roulette_result", told)
        everything = self.said(self.ysmay)
        self.assertNotIn("roulette_result", everything)
        self.assertNotIn(" vs ", everything)
        self.assertIsNone(re.search(r"\bvs\b\s*\d", everything))


class AGatedApproachThatCanKillBeforeItsMainRoll(_TheQuarryFace):
    """The crumbling face is climbed through a gated template.

    Only the activation gate's pool holds a result that can kill.
    """

    def setUp(self) -> None:
        super().setUp()
        self.approach, self.crumbling = self.face(
            "<Crumbling Face>", "<Test the holds>", lethal=False
        )
        main_pool = ConsequencePoolFactory(name="<crumbling main>")
        ConsequencePoolEntryFactory(
            pool=main_pool,
            consequence=ConsequenceFactory(outcome_tier=self.success, label="<Up>"),
        )
        gate_pool = ConsequencePoolFactory(name="<crumbling gate>")
        ConsequencePoolEntryFactory(
            pool=gate_pool,
            consequence=ConsequenceFactory(
                outcome_tier=self.botch, label="<Rockfall>", character_loss=True
            ),
        )
        template = ActionTemplateFactory(
            name="<Test the holds>",
            check_type=self.climbing,
            consequence_pool=main_pool,
            pipeline=Pipeline.GATED,
        )
        ActionTemplateGateFactory(
            action_template=template,
            gate_role=GateRole.ACTIVATION,
            check_type=self.climbing,
            consequence_pool=gate_pool,
        )
        self.approach.action_template = template
        self.approach.save(update_fields=["action_template"])

    def test_the_listed_card_says_the_approach_can_kill(self) -> None:
        self.assertTrue(self.listed_card(self.approach)["can_kill"])

    def test_the_first_telnet_send_warns_and_rolls_nothing(self) -> None:
        self.add_take_approach(self.approach, self.crumbling)

        told = self.telnet(self.ysmay, "take_approach")

        self.assertIn("can kill.", told)
        self.assertIn("Send the command again to go ahead.", told)
        self.assertFalse(
            CharacterChallengeRecord.objects.filter(character=self.ysmay.sheet_data).exists()
        )
