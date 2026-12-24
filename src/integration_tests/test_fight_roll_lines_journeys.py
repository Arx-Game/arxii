"""Journeys for the check lines of every roll a fight, a standoff and an invocation write (#5373).

Each journey drives one kind of roll a player makes and reads what the people in the room are
sent for it: the browser's check line on the pushed row (and again on a refetch of the feed),
and on telnet the roll's line as text ahead of the narration.

- A Strike: Hobb Strikes a Bandit. Wren on telnet reads the hit roll's line and the damage
  roll's line, then the narration. The same holds in a scene that keeps nothing.
- A defended blow: a Blade hits Mira. She and Bram on telnet read her defence roll's line.
- A flee: Hobb flees and the room reads the roll's line.
- A technique cast: Hobb casts at the Hound. Wren in a browser is pushed a check line on the
  cast's row, reads the same on a refetch, and Bram on telnet reads it as text. In a scene that
  keeps nothing, the line is pushed live and nothing is stored.
- A standoff press: Ysmay presses Maud's group and the room reads the roll's line.
- The aftermath: the blow that ends a fight is followed by one roll for each fighter. Its line
  rides that fighter's private digest row, pushed live and read again on a refetch; it is not on
  the room's closing row. In a scene that keeps nothing it is pushed live and stored nowhere.

Expected values are worked out from the issue and the arrangement, not read from the display
code: the head of a line is the check's name, the name of the result chart the roll was read
on and the whole rank gap, written "+1", "0" or "-1".
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import timedelta
import re
from typing import Any
from unittest.mock import patch

from django.test import tag
from django.utils import timezone

from actions.constants import (
    ActionBackend,
    ActionCategory as SocialActionCategory,
    ActionTargetType,
)
from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_defense_style_journeys import _TheYard
from integration_tests.test_routine_rolls_journeys import (
    WORD_AT_GAP,
    _TheFeed,
    _TheSteading,
    interaction_payloads,
    live_lines,
)
from integration_tests.test_the_wheel_journeys import ROLL_WELL, persona_of
from integration_tests.test_vow_added_effects_in_combat_journeys import every_check_succeeds
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory, ConsequenceFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome
from world.combat.constants import (
    ActionCategory,
    EncounterOutcome,
    ParticipantStatus,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    EncounterAftermathRuleFactory,
    seed_scaling_defaults,
)
from world.combat.models import FleeConfig
from world.combat.services import resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import DamageTypeFactory
from world.consent.factories import SocialConsentCategoryFactory
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.scenes.constants import RoundStatus, ScenePrivacyMode
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import Interaction
from world.seeds.checks import seed_check_resolution_tables
from world.standoffs.factories import StandoffApproachFactory
from world.standoffs.models import StandoffConfig
from world.standoffs.services.state import open_standoff
from world.traits.factories import CheckOutcomeFactory, CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome, ResultChart
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.models import CharacterVitals

# The gap of a line, written the way a player reads it: "+1", "0" or "-1".
GAP = r"(?P<gap>\+\d+|0|-\d+)"


def head(check_name: str) -> str:
    """The pattern of a line's bracketed head for the named check."""
    return rf"\[{re.escape(check_name)} · (?P<word>[A-Za-z]+) \({GAP}\)\]"


def word_matches_gap(testcase: JourneyCase, found: re.Match[str]) -> None:
    """The word in a head is the name the seeded charts give that gap."""
    testcase.assertEqual(found["word"], WORD_AT_GAP[int(found["gap"])], found.group(0))


def make_ephemeral(encounter: CombatEncounterFactory, room: Any) -> None:
    """Make the encounter's scene one that keeps nothing."""
    RoomProfileFactory(objectdb=room, is_public=False)
    scene = encounter.scene
    scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
    scene.save(update_fields=["privacy_mode"])


class AStrikeReadOnTelnet(_TheSteading):
    """Hobb Strikes the Bandit; Wren and Hobb are on telnet."""

    def setUp(self) -> None:
        super().setUp()
        self.connect_telnet(self.wren)
        self.connect_telnet(self.hobb)

    @contextmanager
    def forced_rolls(self, *outcome_names: str) -> Iterator[None]:
        """Each Strike roll lands at the next named success level, hit roll then impact roll.

        The hit roll goes through the combat services' name for ``perform_check`` and the
        impact roll through the check services' own, so both are patched; a roll left to the
        dice would read as a different word on some runs.
        """
        outcomes = [ensure_canonical_check_outcome(name) for name in outcome_names]
        rolled: list[object] = []

        def forced(character, check_type, *args, **kwargs):
            rolled.append(check_type)
            outcome = outcomes[min(len(rolled), len(outcomes)) - 1]
            with force_check_outcome(outcome):
                return perform_check(character, check_type, *args, **kwargs)

        with (
            patch("world.combat.services.perform_check", side_effect=forced),
            patch("world.checks.services.perform_check", side_effect=forced),
        ):
            yield

    @tag("regression")
    def test_telnet_reads_the_hit_roll_and_the_damage_roll_ahead_of_the_narration(self) -> None:
        """Regression for #5373. A fight's rolls were recorded but telnet was sent only the
        narration."""
        self.strike_and_resolve()

        for who in (self.wren, self.hobb):
            told = self.said(who)
            lines = list(re.finditer(head("Unarmed Attack") + r" Hobb: Success\.", told))
            self.assertEqual(len(lines), 2, f"{who.key} was told:\n{told}")
            for found in lines:
                word_matches_gap(self, found)
            narration = re.search(r"Hobb strikes Bandit|You strike Bandit", told)
            self.assertIsNotNone(narration, told)
            self.assertLess(lines[-1].start(), narration.start(), told)

    @tag("regression")
    def test_telnet_reads_them_in_a_scene_that_keeps_nothing(self) -> None:
        """Regression for #5373. The same lines reach telnet when the scene stores no row."""
        make_ephemeral(self.encounter, self.steading)

        self.strike_and_resolve()

        told = self.said(self.wren)
        lines = list(re.finditer(head("Unarmed Attack") + r" Hobb: Success\.", told))
        self.assertEqual(len(lines), 2, told)
        self.assertEqual(Interaction.objects.count(), 0)


class ADefendedBlowReadOnTelnet(_TheYard):
    """A Blade hits Mira in the Yard; Mira and Bram are on telnet."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    @tag("regression")
    def test_the_defence_roll_is_read_by_the_target_and_the_onlooker(self) -> None:
        """Regression for #5373. A defence roll was recorded but telnet got only the blow."""
        mira = self.fighter("Mira")
        bram = self.make_player("Bram", room=self.room)
        self.watch(mira, bram)
        self.connect_telnet(mira)
        self.connect_telnet(bram)
        self.blade()
        failure = ensure_canonical_check_outcome("Failure")

        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(failure):
            resolve_round(self.encounter)

        for who in (mira, bram):
            told = self.said(who)
            found = re.search(head("Parry") + r" Mira: Failure\.", told)
            self.assertIsNotNone(found, f"{who.key} was told:\n{told}")
            word_matches_gap(self, found)


class AFleeReadOnTelnet(_TheSteading):
    """Hobb flees the fight; Wren is on telnet."""

    @tag("regression")
    def test_the_flee_roll_is_read_by_the_room(self) -> None:
        """Regression for #5373. The flee roll was recorded but telnet got only the line."""
        flee_check = CheckTypeFactory(name="Run for it")
        FleeConfig.objects.filter(pk=1).delete()
        FleeConfig.objects.create(pk=1, check_type=flee_check)
        self.connect_telnet(self.wren)

        # He fights alone in a scene with no GM, so his choice resolves the round (#5753). It
        # does so once the choice has committed, so the forced roll has to outlast the commit.
        success = ensure_canonical_check_outcome("Success")
        with force_check_outcome(success), self.captureOnCommitCallbacks(execute=True):
            declared = self.web(self.hobb, "combat_flee")
        self.assertTrue(declared.detail.success, declared.detail.message)

        told = self.said(self.wren)
        found = re.search(head("Run for it") + r" Hobb: Success\.", told)
        self.assertIsNotNone(found, told)
        word_matches_gap(self, found)


class _TheYardCast(_TheFeed):
    """Hobb casts a Fire technique at the Hound; Wren is in the scene, Bram is on telnet."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.yard = self.make_room("The Yard")
        self.hobb = self.make_player("Hobb", room=self.yard)
        self.wren = self.make_player("Wren", room=self.yard)
        self.bram = self.make_player("Bram", room=self.yard)
        self.sheet = self.hobb.sheet_data
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=self.sheet, current=20, maximum=30)
        self.check_type = CheckTypeFactory(name="<Sweeping>")
        CheckTypeTraitFactory(check_type=self.check_type, trait=StatTraitFactory(), weight=1)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.yard
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )
        self.hound = CombatOpponentFactory(
            encounter=self.encounter, name="Hound", health=200, max_health=200, soak_value=0
        )
        SceneParticipationFactory(scene=self.encounter.scene, account=self.account_of(self.wren))
        self.technique = TechniqueFactory(
            gift=GiftFactory(name="Ember"),
            name="Sweep",
            target_type=ActionTargetType.SINGLE,
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=self.check_type),
        )
        TechniqueDamageProfileFactory(
            technique=self.technique,
            damage_type=None,
            minimum_success_level=1,
            uses_equipped_weapon=False,
        )
        CharacterTechniqueFactory(character=self.sheet, technique=self.technique)
        DamageTypeFactory(name="Fire")
        self.watch(self.wren, self.bram)
        self.connect_telnet(self.bram)

    def cast_and_resolve(self) -> None:
        """Hobb casts at the Hound and the round resolves with every roll a Success."""
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=self.technique.pk, action_slot="focused"
        )
        declared = dispatch_player_action(
            self.hobb,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": self.hound.pk},
        )
        self.assertTrue(declared.deferred, declared)
        with self.captureOnCommitCallbacks(execute=True), every_check_succeeds():
            resolve_round(self.encounter)

    def cast_lines(self, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [line for line in lines if line["check_name"] == "<Sweeping>"]


class ATechniqueCastInAFight(_TheYardCast):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    @tag("regression")
    def test_the_browser_is_pushed_the_cast_roll_and_reads_it_again_on_a_refetch(self) -> None:
        """Regression for #5373. A technique cast wrote a row and recorded no roll."""
        self.cast_and_resolve()

        live = self.cast_lines(live_lines(self.wren_box_of()))
        self.assertEqual(len(live), 1, interaction_payloads(self.wren_box_of()))
        self.assert_plain_line(live[0], check_name="<Sweeping>", where="Wren's live push")
        self.assertEqual(live[0]["success_level_name"], "Success")
        self.assertEqual(live[0]["roller_persona_id"], self.sheet.primary_persona.pk)
        read = self.cast_lines(self.feed_lines(self.account_of(self.wren), self.encounter.scene_id))
        self.assertEqual(read, live)

    @tag("regression")
    def test_telnet_reads_the_cast_roll_ahead_of_the_narration(self) -> None:
        """Regression for #5373. Telnet was sent the cast's narration and no roll line."""
        self.cast_and_resolve()

        told = self.said(self.bram)
        found = re.search(head("<Sweeping>") + r" Hobb: Success\.", told)
        self.assertIsNotNone(found, told)
        word_matches_gap(self, found)
        self.assertLess(found.start(), told.index("Sweep strikes"), told)

    def wren_box_of(self) -> Any:
        return self.mailbox(self.wren)


class ATechniqueCastInAnEphemeralFight(_TheYardCast):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        make_ephemeral(self.encounter, self.yard)

    @tag("regression")
    def test_the_line_is_pushed_live_and_no_row_or_text_is_stored(self) -> None:
        """Regression for #5373. A cast in a scene that keeps nothing still shows its roll."""
        self.cast_and_resolve()

        live = self.cast_lines(live_lines(self.mailbox(self.wren)))
        self.assertEqual(len(live), 1, interaction_payloads(self.mailbox(self.wren)))
        self.assertEqual(live[0]["success_level_name"], "Success")
        told = self.said(self.bram)
        self.assertIsNotNone(re.search(head("<Sweeping>") + r" Hobb: Success\.", told), told)
        self.assertEqual(Interaction.objects.count(), 0)
        stored = ConsequenceOutcome.objects.filter(check_type=self.check_type)
        self.assertEqual(list(stored.exclude(summary="").values_list("summary", flat=True)), [])


class APressInAStandoff(JourneyCase):
    """Ysmay presses Maud's group at a gate; Hobb watches on telnet and in a browser."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        seed_scaling_defaults()
        self.gate = self.make_room("The River Gate")
        self.ysmay = self.make_player("Ysmay", room=self.gate)
        self.maud = self.make_player("Maud", room=self.gate)
        self.hobb = self.make_player("Hobb", room=self.gate)
        config = StandoffConfig.load()
        config.read_check_type = CheckTypeFactory()
        config.terms_check_type = CheckTypeFactory()
        config.save()
        self.bribe = StandoffApproachFactory(
            name="Bribe (journey)", check_type=CheckTypeFactory(name="<Bribery>")
        )
        self.encounter = CombatEncounterFactory(room=self.gate)
        CombatParticipantFactory(encounter=self.encounter, character_sheet=self.ysmay.sheet_data)
        self.telnet(self.maud, "standoff profile optin")
        CombatOpponentFactory(
            encounter=self.encounter,
            persona=self.maud.sheet_data.primary_persona,
            name="Maud",
        )
        self.groups = open_standoff(self.encounter)
        self.connect_telnet(self.hobb)
        self.watch(self.hobb)

    @tag("regression")
    def test_the_room_reads_the_press_roll_as_a_line_and_as_text(self) -> None:
        """Regression for #5373. A press wrote a room row and stored no roll."""
        success = ensure_canonical_check_outcome("Success")
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(success):
            told = self.telnet(self.ysmay, "standoff press Bribe (journey) on Maud")

        self.assertIn("Success", told)
        lines = [
            line
            for payload in interaction_payloads(self.mailbox(self.hobb))
            for line in payload["check_lines"]
        ]
        press = [line for line in lines if line["check_name"] == "<Bribery>"]
        self.assertEqual(len(press), 1, lines)
        (line,) = press
        self.assertEqual(line["success_level_name"], "Success")
        self.assertEqual(line["roller_persona_id"], self.ysmay.sheet_data.primary_persona.pk)
        heard = re.search(head("<Bribery>") + r" Ysmay: Success\.", self.said(self.hobb))
        self.assertIsNotNone(heard, self.said(self.hobb))
        stored = ConsequenceOutcome.objects.get(check_type=self.bribe.check_type)
        self.assertEqual(stored.outcome, success)


class _TheAftermath(_TheSteading):
    """Hobb's blow ends the fight and the victory aftermath rolls once for him."""

    def setUp(self) -> None:
        super().setUp()
        self.aftermath_check = CheckTypeFactory(name="<Aftermath>")
        tier = CheckOutcomeFactory(name="<Aftermath tier>", success_level=3)
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(
            pool=pool, consequence=ConsequenceFactory(outcome_tier=tier, label="<Bruised>")
        )
        EncounterAftermathRuleFactory(
            outcome=EncounterOutcome.VICTORY,
            risk_level=self.encounter.risk_level,
            check_type=self.aftermath_check,
            consequence_pool=pool,
        )
        self.bandit.health = 1
        self.bandit.save(update_fields=["health"])
        self.connect_telnet(self.hobb)

    def end_the_fight(self) -> None:
        success = ensure_canonical_check_outcome("Success")
        declared = self.web(self.hobb, "combat_strike", opponent_id=self.bandit.pk)
        self.assertTrue(declared.detail.success, declared.detail.message)
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(success):
            resolve_round(self.encounter)

    def aftermath_lines(self, box: Any) -> list[dict[str, Any]]:
        return [line for line in live_lines(box) if line["check_name"] == "<Aftermath>"]


class TheAftermathRollOfAStoredFight(_TheAftermath):
    @tag("regression")
    def test_the_line_rides_the_fighters_digest_and_not_the_closing_row(self) -> None:
        """Regression for #5373. Both closing rows were pushed with no check line, and the
        aftermath roll's line sat on the room's closing row, found only on a refetch."""
        self.end_the_fight()

        pushed = interaction_payloads(self.hobb_box)
        digest = [p for p in pushed if p["content"].startswith("Aftermath:")]
        closing = [p for p in pushed if "The field falls silent" in p["content"]]
        self.assertEqual(len(digest), 1, [p["content"] for p in pushed])
        self.assertEqual(len(closing), 1, [p["content"] for p in pushed])
        self.assertEqual([line["check_name"] for line in digest[0]["check_lines"]], ["<Aftermath>"])
        self.assertEqual(closing[0]["check_lines"], [])
        # Wren, who rolled nothing, is sent no aftermath line.
        self.assertEqual(self.aftermath_lines(self.wren_box), [])

        read = self.feed_rows(self.account_of(self.hobb), self.encounter.scene_id)
        by_content = {row["content"]: row for row in read}
        digest_row = next(
            row for content, row in by_content.items() if content.startswith("Aftermath:")
        )
        closing_row = next(row for content, row in by_content.items() if "falls silent" in content)
        self.assertEqual(digest_row["check_lines"], digest[0]["check_lines"])
        self.assertEqual(closing_row["check_lines"], [])

    @tag("regression")
    def test_telnet_reads_the_line_ahead_of_the_digest(self) -> None:
        """Regression for #5373. The fighter on telnet is sent the roll's line, then the digest."""
        self.end_the_fight()

        told = self.said(self.hobb)
        found = re.search(head("<Aftermath>") + r" Hobb: ", told)
        self.assertIsNotNone(found, told)
        self.assertLess(found.start(), told.index("Aftermath: "), told)


class TheAftermathRollOfAnEphemeralFight(_TheAftermath):
    def setUp(self) -> None:
        super().setUp()
        make_ephemeral(self.encounter, self.steading)

    @tag("regression")
    def test_the_line_reaches_the_feed_live_and_nothing_is_stored(self) -> None:
        """Regression for #5373. In a scene that keeps nothing the aftermath line never
        reached the feed; only the fighter's digest text showed it."""
        self.end_the_fight()

        digest = [
            p for p in interaction_payloads(self.hobb_box) if p["content"].startswith("Aftermath:")
        ]
        self.assertEqual(len(digest), 1)
        self.assertEqual([line["check_name"] for line in digest[0]["check_lines"]], ["<Aftermath>"])
        self.assertEqual(Interaction.objects.count(), 0)
        self.assertEqual(
            list(ConsequenceOutcome.objects.exclude(summary="").values_list("summary", flat=True)),
            [],
        )


class ABystanderReadsAPersuasionAgain(_TheFeed):
    """Ysmay persuades Hobb with Wren, a bystander in a browser, looking on."""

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
        self.watch(self.wren)
        self.scene = SceneFactory(room=self.room)
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.wren))
        template = ActionTemplateFactory(
            name="Persuade",
            category=SocialActionCategory.SOCIAL,
            target_type=ActionTargetType.SINGLE,
            check_type=CheckTypeFactory(name="<Persuasion>"),
            consent_category=SocialConsentCategoryFactory(key="antagonism", name="<Antagonism>"),
            consequence_pool=self.pool_labelled_for_every_result("<The captain nods>"),
        )
        template.category = SocialActionCategory.SOCIAL
        template.save(update_fields=["category"])

    @staticmethod
    def pool_labelled_for_every_result(label: str) -> ConsequencePoolFactory:
        pool = ConsequencePoolFactory()
        for outcome in CheckOutcome.objects.all():
            ConsequencePoolEntryFactory(
                pool=pool, consequence=ConsequenceFactory(outcome_tier=outcome, label=label)
            )
        return pool

    def persuade(self, *, attempts: int = 1) -> None:
        """Ysmay persuades Hobb, and again a minute on for each further attempt (#5495)."""
        for attempt in range(attempts):
            later = timezone.now() + timedelta(seconds=61 * attempt)
            with (
                patch("django.utils.timezone.now", return_value=later) if attempt else nullcontext()
            ):
                self.persuade_once()

    def persuade_once(self) -> None:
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

    @tag("regression")
    def test_telnet_reads_the_roll_line_with_the_outcome_the_web_line_has(self) -> None:
        """Regression for #5373. Telnet's line for a scene action left out the label of the
        outcome the roll led to, which the web's check line carries.

        A persuasion is a contest and only the attempt that reaches its edge draws the
        outcome's consequence (#5495), so the second attempt, a minute on, is the one read.
        """
        self.connect_telnet(self.wren)

        self.persuade(attempts=2)

        self.assertRegex(
            self.said(self.wren),
            r"\[<Persuasion>[^\]]*\] Ysmay: [A-Za-z ]+\. <The captain nods>",
        )

    @tag("regression")
    def test_the_row_the_bystander_was_pushed_is_still_there_on_a_refetch(self) -> None:
        """Regression for #5373. The result row stored its target as a receiver, so a refetch
        hid it from a bystander the live push had reached, and marking it read was refused."""
        self.persuade()

        pushed = [
            payload
            for payload in interaction_payloads(self.mailbox(self.wren))
            if "attempts to persuade" in payload["content"]
        ]
        self.assertEqual(len(pushed), 1)
        read = [
            row
            for row in self.feed_rows(self.account_of(self.wren), self.scene.pk)
            if "attempts to persuade" in row["content"]
        ]
        self.assertEqual([row["id"] for row in read], [pushed[0]["id"]])
        self.assertEqual(read[0]["check_lines"], pushed[0]["check_lines"])
        marked = self.api(self.account_of(self.wren)).post(
            "/api/play/read/",
            {"poses": [{"id": read[0]["id"], "timestamp": read[0]["timestamp"]}]},
            format="json",
        )
        self.assertEqual(marked.status_code, 200, marked.content)
