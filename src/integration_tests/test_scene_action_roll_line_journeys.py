"""Journeys for the roll's line on telnet beside the feed's check line (#5373).

A scene action: Ysmay persuades Hobb in the Lantern. Wren, in a browser, is pushed the
action's row with a check line naming the check, a difficulty word and a rank gap. Bram, on
telnet, is sent the same head as text ahead of the narration.

A round challenge: Ysmay, wearing a mask, declares a climb in a strict scene round and the
round resolves. She and Bram, both on telnet, read the roll's line and then the narration,
and both name the mask.

An ephemeral scene: nothing is written to a feed, yet Bram reads the roll's line on telnet
and gets the wheel for an approach with a result that can kill. He also reads the line of a
check a GM invokes on Ysmay there. A climb declared in a strict round there resolves the same
way, with Wren in a browser pushed the roll's line and the wheel. So does the roll a bleeding
Ysmay makes to hold on: Bram reads it, Wren is pushed it, and no roll is stored.

The word a rank gap reads as is the name of the result chart staff authored for that gap.
"""

from __future__ import annotations

import re

from actions.constants import ActionCategory, ActionTargetType
from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from integration_tests.test_the_wheel_journeys import (
    ROLL_WELL,
    _TheLantern,
    _TheQuarryFace,
    persona_of,
)
from world.checks.factories import CheckTypeFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import (
    BleedingOutConditionFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
)
from world.consent.factories import SocialConsentCategoryFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.mechanics.models import ChallengeApproach, ChallengeInstance
from world.scenes.constants import InteractionMode, PersonaType, ScenePrivacyMode
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import Interaction
from world.scenes.services import set_active_persona
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome, ResultChart
from world.vitals.factories import CharacterVitalsFactory, create_bleed_out_terminal_pool
from world.vitals.services import advance_bleed_out

# The bracketed head of a roll's line: the check's name, a difficulty word and a signed gap.
HEAD = r"\[(?P<check><[A-Za-z]+>) · (?P<word>[^()\]]+) \((?P<gap>[+−]?\d+)\)\]"


class ASceneActionReadOnTelnetAndInABrowser(_TheLantern):
    """Ysmay persuades Hobb with Wren in a browser and Bram on telnet looking on."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.seed_social_engagement()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        self.bram = self.make_player("Bram", room=self.room)
        self.watch(self.wren, self.bram)
        self.connect_telnet(self.bram)
        self.scene = SceneFactory(room=self.room)
        template = ActionTemplateFactory(
            name="Persuade",
            category=ActionCategory.SOCIAL,
            target_type=ActionTargetType.SINGLE,
            check_type=CheckTypeFactory(name="<Persuasion>"),
            consent_category=SocialConsentCategoryFactory(key="antagonism", name="<Antagonism>"),
        )
        template.category = ActionCategory.SOCIAL
        template.save(update_fields=["category"])

    def test_the_browser_gets_a_check_line_and_telnet_gets_its_head_as_text(self) -> None:
        asked = self.api(self.account_of(self.ysmay)).post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": persona_of(self.ysmay).pk,
                "target_persona": persona_of(self.hobb).pk,
                "action_key": "persuade",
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
        pushed = [
            kwargs["interaction"][1]
            for _args, kwargs in self.mailbox(self.wren).calls
            if "interaction" in kwargs
        ]
        (line,) = [line for payload in pushed for line in payload["check_lines"]]
        self.assertEqual(line["check_name"], "<Persuasion>")
        self.assertIsInstance(line["rank_gap"], int)
        self.assertEqual(
            line["difficulty_word"],
            ResultChart.objects.get(rank_difference=line["rank_gap"]).name,
        )
        told = self.said(self.bram)
        heard = re.search(HEAD + r" " + persona_of(self.ysmay).name + r": ", told)
        self.assertIsNotNone(heard, told)
        self.assertEqual(
            (heard["check"], heard["word"], int(heard["gap"].replace("−", "-"))),
            ("<Persuasion>", line["difficulty_word"], line["rank_gap"]),
        )
        self.assertLess(heard.start(), told.index("attempts to persuade"), told)


class _AStrictRoundAtTheQuarry(_TheQuarryFace):
    """Ysmay owns the scene, so she can open a round in it and resolve it."""

    def declare_and_resolve(self, approach: ChallengeApproach, face: ChallengeInstance) -> None:
        """Ysmay declares ``approach`` in a strict round with Bram in it, then resolves it."""
        self.assertTrue(self.web(self.ysmay, "start_round").detail.success)
        self.assertIn("Round mode set to strict.", self.telnet(self.ysmay, "scene round strict"))
        # Both players are in the round, so Ysmay's declaration alone does not resolve it.
        self.assertTrue(self.web(self.bram, "join_round").detail.success)
        declared = self.api(self.account_of(self.ysmay)).post(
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
        self.assertEqual(declared.status_code, 200, declared.content)
        self.assertTrue(declared.json()["deferred"], declared.json())
        with self.captureOnCommitCallbacks(execute=True):
            forced = self.web(self.ysmay, "force_resolve_round")
        self.assertTrue(forced.detail.success, forced.detail.message)


class AClimbDeclaredInARound(_AStrictRoundAtTheQuarry):
    """Ysmay, wearing a mask, climbs in a strict round with Bram on telnet looking on."""

    def setUp(self) -> None:
        super().setUp()
        self.bram = self.make_player("Bram", room=self.room)
        self.watch(self.bram)
        self.connect_telnet(self.ysmay)
        self.connect_telnet(self.bram)
        sheet = self.ysmay.sheet_data
        self.mask = PersonaFactory(
            character_sheet=sheet,
            name="<The Grey Mask>",
            persona_type=PersonaType.TEMPORARY,
            is_fake_name=True,
        )
        set_active_persona(sheet, self.mask)
        SceneParticipationFactory(
            scene=self.scene, account=self.account_of(self.ysmay), is_owner=True
        )

    def test_the_roller_and_the_bystander_read_the_line_then_the_narration(self) -> None:
        with force_check_outcome(self.success):
            self.declare_and_resolve(self.smooth_approach, self.smooth_face)

        for who in (self.ysmay, self.bram):
            told = self.said(who)
            heard = re.search(HEAD + r" <The Grey Mask>: Success\.", told)
            self.assertIsNotNone(heard, f"{who.key} was told:\n{told}")
            narration = re.search(r"<The Grey Mask> attempts [^\n]*<Smooth Wall>", told)
            self.assertIsNotNone(narration, f"{who.key} was told:\n{told}")
            self.assertLess(heard.start(), narration.start(), told)
        row = Interaction.objects.get(mode=InteractionMode.OUTCOME)
        self.assertIn("<The Grey Mask>", row.content)
        self.assertNotIn("Ysmay", row.content)


class AClimbInAnEphemeralScene(_TheQuarryFace):
    """Ysmay climbs the sheer face in a scene that keeps nothing."""

    def setUp(self) -> None:
        super().setUp()
        self.bram = self.make_player("Bram", room=self.room)
        self.watch(self.bram)
        self.connect_telnet(self.bram)
        # An ephemeral scene can be held only in a room that is not publicly listed.
        RoomProfileFactory(objectdb=self.room, is_public=False)
        self.scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
        self.scene.save(update_fields=["privacy_mode"])

    def test_the_room_reads_the_line_and_gets_the_wheel_and_no_row_is_written(self) -> None:
        rows_before = Interaction.objects.count()

        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.failure):
            response = self.api(self.account_of(self.ysmay)).post(
                f"/api/actions/characters/{self.ysmay.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "challenge",
                        "challenge_instance_id": self.sheer_face.pk,
                        "approach_id": self.sheer_approach.pk,
                    },
                    "kwargs": {},
                },
                format="json",
            )

        self.assertEqual(response.status_code, 200, response.content)
        told = self.said(self.bram)
        self.assertRegex(told, HEAD + r" " + persona_of(self.ysmay).name + r": Failure\. <Slip>")
        wheels = self.wheels_sent_to(self.bram)
        self.assertEqual(len(wheels), 1)
        self.assertEqual(wheels[0]["landed_level"], self.failure.success_level)
        self.assertEqual(Interaction.objects.count(), rows_before)
        # The stored roll still keeps its result, though it has no feed row.
        roll = ConsequenceOutcome.objects.get(character=self.ysmay.sheet_data)
        self.assertEqual(roll.outcome, self.failure)
        self.assertIsNotNone(roll.rank_gap)

    def test_a_check_a_gm_invokes_is_read_in_the_room(self) -> None:
        wren = self.make_player("Wren", room=self.room)
        GMProfileFactory(account=self.account_of(wren), level=GMLevel.SENIOR)
        rows_before = Interaction.objects.count()

        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.success):
            result = self.web(
                wren,
                "gm_invoke_check",
                target=self.ysmay,
                check_type_ref=self.climbing.pk,
                difficulty="hard",
            )

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertRegex(
            self.said(self.bram), HEAD + r" " + persona_of(self.ysmay).name + r": Success\."
        )
        self.assertEqual(Interaction.objects.count(), rows_before)


def _keeps_nothing(case: _TheLantern, room, scene) -> None:
    """Make ``scene`` ephemeral; an ephemeral scene needs a room that is not publicly listed."""
    RoomProfileFactory(objectdb=room, is_public=False)
    scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
    scene.save(update_fields=["privacy_mode"])


def _pushed_lines(case: _TheLantern, character) -> list[str]:
    """The text of every interaction frame ``character``'s browser was pushed."""
    return [
        kwargs["interaction"][1]["content"]
        for _args, kwargs in case.mailbox(character).calls
        if "interaction" in kwargs
    ]


class AClimbDeclaredInARoundInAnEphemeralScene(_AStrictRoundAtTheQuarry):
    """Ysmay climbs the sheer face in a strict round of a scene that keeps nothing."""

    def setUp(self) -> None:
        super().setUp()
        self.bram = self.make_player("Bram", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        self.watch(self.bram, self.wren)
        self.connect_telnet(self.bram)
        SceneParticipationFactory(
            scene=self.scene, account=self.account_of(self.ysmay), is_owner=True
        )
        _keeps_nothing(self, self.room, self.scene)

    def test_the_roll_reaches_telnet_and_the_room_and_no_row_is_written(self) -> None:
        rows_before = Interaction.objects.count()

        with force_check_outcome(self.failure):
            self.declare_and_resolve(self.sheer_approach, self.sheer_face)

        name = persona_of(self.ysmay).name
        told = self.said(self.bram)
        self.assertRegex(told, HEAD + r" " + name + r": Failure\. <Slip>")
        pushed = _pushed_lines(self, self.wren)
        self.assertTrue(
            any(re.search(HEAD + r" " + name + r": Failure\. <Slip>", line) for line in pushed),
            pushed,
        )
        for watcher in (self.bram, self.wren):
            wheels = self.wheels_sent_to(watcher)
            self.assertEqual(len(wheels), 1, f"{watcher.key} was sent {len(wheels)} wheels")
            self.assertEqual(wheels[0]["landed_level"], self.failure.success_level)
        self.assertEqual(Interaction.objects.count(), rows_before)
        # The stored roll keeps its result and no text.
        roll = ConsequenceOutcome.objects.get(character=self.ysmay.sheet_data)
        self.assertEqual(roll.outcome, self.failure)
        self.assertEqual(roll.summary, "")


class ARollToHoldOnInAnEphemeralScene(_TheLantern):
    """Ysmay is bleeding out, from a blow no player struck, in a scene that keeps nothing."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.room = self.make_room("The Cellar")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.bram = self.make_player("Bram", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        self.watch(self.bram, self.wren)
        self.connect_telnet(self.bram)
        scene = SceneFactory(room=self.room)
        _keeps_nothing(self, self.room, scene)
        bleeding = BleedingOutConditionFactory()
        dying = ConditionStageFactory(
            condition=bleeding,
            stage_order=1,
            name="Dying",
            resist_check_type=CheckTypeFactory(name="<Endurance>"),
            resist_difficulty_level=2,
            rounds_to_next=None,
        )
        create_bleed_out_terminal_pool()
        CharacterVitalsFactory(character_sheet=self.ysmay.sheet_data, health=-5, max_health=100)
        ConditionInstanceFactory(
            target=self.ysmay,
            condition=bleeding,
            current_stage=dying,
            source_character=CharacterFactory(db_key="<Cutthroat>"),
        )

    def test_the_roll_reaches_telnet_and_the_room_and_nothing_is_stored(self) -> None:
        rows_before = Interaction.objects.count()
        success = CheckOutcome.objects.get(name="Success")

        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(success):
            died = advance_bleed_out(self.ysmay.sheet_data)

        self.assertFalse(died)
        line = HEAD + r" " + persona_of(self.ysmay).name + r": Success\."
        self.assertRegex(self.said(self.bram), line)
        pushed = _pushed_lines(self, self.wren)
        self.assertTrue(any(re.search(line, text) for text in pushed), pushed)
        for watcher in (self.bram, self.wren):
            wheels = self.wheels_sent_to(watcher)
            self.assertEqual(len(wheels), 1, f"{watcher.key} was sent {len(wheels)} wheels")
            self.assertEqual(wheels[0]["landed_level"], success.success_level)
        self.assertEqual(Interaction.objects.count(), rows_before)
        self.assertFalse(
            ConsequenceOutcome.objects.filter(character=self.ysmay.sheet_data).exists()
        )
