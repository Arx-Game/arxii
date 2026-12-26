"""Journeys for a block or a mute closing requests, not only social actions (#5846).

Maren and Tobin stand in the Lantern, and Wren stands beside them with no block. The Block
window says "You won't see or be targeted by them", so a trade, an offer of treatment, an
invitation to a ritual and a cast from one side of a block are refused before they are sent.
An in-character mute does the same in one direction.

Expected values come from issue #5846:

- the refusal is the line a closed social action reads, "<target> is not receptive.", under
  the face the sender is shown, so nothing tells a block from a closed setting;
- nothing is written or paid, and the other player is told nothing;
- the menu on a name leaves the row out;
- a request that was waiting is left out of the target's lists, stays in the database, and
  stays in the sender's list;
- a fight both are in goes on, and healing an ally in it still works;
- the staff flag is written when the target blocked the sender.
"""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.test import override_settings, tag
from django.urls import reverse
from evennia.objects.models import ObjectDB

from actions.constants import ActionTargetType
from actions.definitions.conditions import TreatConditionAction
from actions.factories import ActionTemplateFactory
from commands import pending_actions
from integration_tests.harness import JourneyCase
from integration_tests.test_walking_the_durance_journeys import DuranceCase
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.models import CombatEncounter
from world.combat.test_helpers import make_fight
from world.conditions.constants import DurationType, TreatmentTargetKind
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.services import get_treatment_candidates, has_condition
from world.items.trade.models import TradeSession
from world.magic.constants import ParticipationRule, RitualExecutionKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    RitualCheckConfigFactory,
    RitualFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima, RitualSession, Technique, TechniqueTreatment
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.anima_ritual_action import ANIMA_RITUAL_ACTION_KEY
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.missions.models import MissionInvite
from world.missions.services.run import staff_assign_mission
from world.progression.exceptions import NoDuranceSiteError
from world.roster.factories import RosterEntryFactory, RosterFactory, RosterTenureFactory
from world.roster.models.choices import RosterType
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest, SceneActionTarget
from world.scenes.block_services import create_block
from world.scenes.constants import PersonaType, RoundStatus
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.models import Block, BlockContactFlag, Mute, Persona, Scene
from world.scenes.services import create_mask
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.modifier_values import seed_level_seam_tables
from world.traits.factories import ensure_level_ladder
from world.traits.models import CheckOutcome, ResultChart
from world.travel.factories import TravelHubFactory, TravelMethodFactory
from world.travel.models import VoyageInvite
from world.vitals.constants import WoundKind
from world.vitals.models import CharacterVitals, Wound

REQUESTS = "/api/action-requests/"
CAST = "/api/action-requests/cast/"
SESSIONS = "/api/magic/rituals/sessions/"
TRADES = "/api/items/trade-sessions/?status=proposed"
TARGETS = "/api/action-targets/?status=pending"
TOBIN_REFUSES = "Tobin is not receptive."
NO_PENDING = "You have no pending action to respond to."
ANIMA = 20


def persona_of(character: ObjectDB) -> Persona:
    return character.sheet_data.primary_persona


@override_settings(SEED_SAMPLE_CONTENT=True)
class _ThreeInTheLantern(JourneyCase):
    """Maren and what she can ask of somebody; Tobin, who is asked; Wren, with no block."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        pending_actions._LAST_ACTED.clear()
        self.seed_social_engagement()
        self.success = CheckOutcome.objects.get(name="Success")
        self.hall = self.make_room("The Lantern")
        self.maren = self.make_player("Maren", room=self.hall)
        self.tobin = self.make_player("Tobin", room=self.hall)
        self.wren = self.make_player("Wren", room=self.hall)
        self.scene = SceneFactory(
            room=self.hall,
            participants=[self.account_of(c) for c in (self.maren, self.tobin, self.wren)],
        )
        CharacterAnimaFactory(character=self.maren.sheet_data, current=ANIMA, maximum=ANIMA)
        fever = ConditionTemplateFactory(name="Marsh Fever")
        TreatmentTemplateFactory(
            name="Willow Poultice",
            target_condition=fever,
            target_kind=TreatmentTargetKind.PRIMARY,
        )
        for person in (self.maren, self.tobin, self.wren):
            CharacterClassLevelFactory(
                character=person.sheet_data,
                character_class=CharacterClassFactory(),
                level=1,
                is_primary=True,
            )
            CharacterVitals.objects.create(
                character_sheet=person.sheet_data, health=50, max_health=50, base_max_health=50
            )
            if person != self.maren:
                ConditionInstanceFactory(target=person, condition=fever, severity=5)
        self.warded = ConditionTemplateFactory(
            name="Ash-Warded", default_duration_type=DurationType.SCENE
        )
        self.ward = self._technique("Ash Ward")
        TechniqueAppliedConditionFactory(
            technique=self.ward, condition=self.warded, target_kind=ConditionTargetKind.ALLY
        )
        self.lash = self._technique("Cinder Lash", hostile=True)
        ritual = RitualFactory(
            execution_kind=RitualExecutionKind.SCENE_ACTION,
            service_function_path="",
            flow=None,
            author_account=self.account_of(self.maren),
            known_by=self.maren.sheet_data,
        )
        RitualCheckConfigFactory(ritual=ritual, check_type=CheckTypeFactory())
        self.circle = RitualFactory(name="Circle", participation_rule=ParticipationRule.FORMATION)
        for person in (self.maren, self.tobin, self.wren):
            self.watch(person)
            self.connect_telnet(person)
        # A typed cast reaches a face that has taken part in the scene.
        for person in (self.tobin, self.wren):
            self.telnet(person, "pose waits.")

    def _technique(self, name: str, *, hostile: bool = False) -> Technique:
        effect = {} if hostile else {"effect_type": BinaryEffectTypeFactory()}
        technique = TechniqueFactory(
            name=name,
            damage_profile=hostile,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory(name=f"{name} cast")),
            **effect,
        )
        grant_technique(persona_of(self.maren), technique)
        return technique

    # -- the block ------------------------------------------------------------------------

    def tobin_blocks_maren(self, *, his: Persona | None = None, account_level: bool = True):
        create_block(
            blocker_account=self.account_of(self.tobin),
            blocker_persona=his or persona_of(self.tobin),
            blocked_persona=persona_of(self.maren),
            reason="journey",
            account_level=account_level,
        )

    def maren_blocks_tobin(self) -> None:
        create_block(
            blocker_account=self.account_of(self.maren),
            blocker_persona=persona_of(self.maren),
            blocked_persona=persona_of(self.tobin),
            reason="journey",
            account_level=True,
        )

    def tobin_mutes_maren(self) -> None:
        Mute.objects.create(
            owner=self.account_of(self.tobin).player_data,
            muted_persona=persona_of(self.maren),
            mute_ic=True,
        )

    # -- what Maren does, on each seam ----------------------------------------------------

    def post(self, url: str, **body: Any):
        with force_every_check_outcome(self.success):
            return self.api_as(self.maren).post(url, body, format="json")

    def action_body(self, **more: Any) -> dict[str, Any]:
        return {"scene": self.scene.pk, "initiator_persona": persona_of(self.maren).pk, **more}

    def treat_body(self, target: ObjectDB, face: Persona) -> dict[str, Any]:
        candidate = get_treatment_candidates(
            self.maren.sheet_data, target.sheet_data, Scene.objects.get(pk=self.scene.pk)
        )[0]
        return self.action_body(
            action_key=TreatConditionAction.key,
            target_persona=face.pk,
            treatment_id=candidate["treatment"].pk,
            target_condition_instance_id=candidate["target_effect"].pk,
        )

    def web_request(self, kind: str, target: ObjectDB, face: Persona) -> Any:
        """One request the web client sends at ``face``, and the answer it got."""
        if kind == "treatment":
            return self.post(REQUESTS, **self.treat_body(target, face))
        if kind == "anima ritual":
            body = self.action_body(action_key=ANIMA_RITUAL_ACTION_KEY, target_persona=face.pk)
            return self.post(REQUESTS, **body)
        if kind == "ritual invitation":
            return self.post(SESSIONS, ritual_id=self.circle.pk, invitee_persona_ids=[face.pk])
        technique = self.ward if kind == "helpful cast" else self.lash
        body = self.action_body(technique_id=technique.pk, target_persona=face.pk)
        return self.post(CAST, **body)

    def typed_request(self, kind: str, name: str) -> str:
        line = {
            "treatment": f"treat {name}=1",
            "anima ritual": f"ritual anima {name}",
            "ritual invitation": f"ritual draft Circle invite={name}",
            "helpful cast": f"cast Ash Ward at {name}",
            "hostile cast": f"cast Cinder Lash at {name}",
        }[kind]
        pending_actions._LAST_ACTED.clear()
        with force_every_check_outcome(self.success):
            return self.telnet(self.maren, line)

    def trade(self, face: Persona):
        return self.web(self.maren, "propose_trade", target_persona_id=face.pk).detail

    def menu(self, face: Persona) -> dict[str, Any]:
        url = reverse("actions:persona-menu", args=[self.maren.pk, face.pk])
        response = self.api_as(self.maren).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    # -- what must hold -------------------------------------------------------------------

    def rows_written(self) -> tuple[int, int, int, int]:
        return (
            SceneActionRequest.objects.count(),
            TradeSession.objects.count(),
            RitualSession.objects.count(),
            CombatEncounter.objects.count(),
        )

    def anima(self) -> int:
        return CharacterAnima.objects.get(character=self.maren.sheet_data).current

    def assert_all_refused(self, face: Persona, name: str, *, shown: str = "") -> None:
        """``name`` is the face's name; ``shown`` is how the trade line shows it, where the
        room knows a mask by its description."""
        refusal = f"{name} is not receptive."
        self.mailbox(self.tobin).lines.clear()
        with self.subTest(web="trade"):
            result = self.trade(face)
            self.assertFalse(result.success)
            self.assertEqual(result.message, f"{shown or name} is not receptive.")
        with self.subTest(web="cast through dispatch"):
            pending_actions._LAST_ACTED.clear()
            result = self.web(
                self.maren, "cast_technique", technique_id=self.ward.pk, target_persona_id=face.pk
            ).detail
            self.assertFalse(result.success)
            self.assertEqual(result.message, refusal)
        # The hostile cast comes last: one that went through would start a fight, and every
        # line after it would be read inside that fight.
        for kind in ("treatment", "anima ritual", "ritual invitation", "helpful cast"):
            with self.subTest(telnet=kind):
                self.assertIn(refusal, self.typed_request(kind, name))
            with self.subTest(web=kind):
                response = self.web_request(kind, self.tobin, face)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(refusal, str(response.json()))
        with self.subTest(web="hostile cast"):
            response = self.web_request("hostile cast", self.tobin, face)
            self.assertEqual(response.status_code, 400, response.content)
            self.assertIn(refusal, str(response.json()))
        with self.subTest(telnet="hostile cast"):
            self.assertIn(refusal, self.typed_request("hostile cast", name))
        self.assertEqual(self.rows_written(), (0, 0, 0, 0))
        self.assertEqual(self.anima(), ANIMA)
        self.assertFalse(has_condition(self.tobin, self.warded))
        self.assertEqual(self.said(self.tobin), "")

    def assert_menu_closed(self, face: Persona) -> None:
        menu = self.menu(face)
        keys = {row["key"] for row in menu["items"]}
        self.assertNotIn("propose_trade", keys)
        self.assertNotIn("treat", keys)
        self.assertFalse(menu["anima_ritual_available"])


@tag("regression")
class ARequestAcrossABlockIsNotSent(_ThreeInTheLantern):
    """Regression for #5846."""

    def test_the_target_has_blocked_her(self) -> None:
        """Regression for #5846."""
        self.tobin_blocks_maren()
        self.assert_all_refused(persona_of(self.tobin), "Tobin")
        self.assert_menu_closed(persona_of(self.tobin))
        keys = {row["key"] for row in self.menu(persona_of(self.tobin))["items"]}
        self.assertNotIn("challenge", keys)
        self.assertEqual(BlockContactFlag.objects.count(), 1)

    def test_she_has_blocked_the_target(self) -> None:
        """Regression for #5846."""
        self.maren_blocks_tobin()
        self.assert_all_refused(persona_of(self.tobin), "Tobin")
        self.assert_menu_closed(persona_of(self.tobin))
        keys = {row["key"] for row in self.menu(persona_of(self.tobin))["items"]}
        self.assertNotIn("challenge", keys)
        self.assertEqual(BlockContactFlag.objects.count(), 0)

    def test_the_target_has_muted_her(self) -> None:
        """Regression for #5846."""
        self.tobin_mutes_maren()
        self.assert_all_refused(persona_of(self.tobin), "Tobin")
        self.assert_menu_closed(persona_of(self.tobin))
        self.assertEqual(BlockContactFlag.objects.count(), 0)

    def test_a_masked_target_stays_masked(self) -> None:
        """Regression for #5846. The refusal and the menu name the mask and nothing else."""
        mask = create_mask(self.tobin.sheet_data, name="Figure")
        self.telnet(self.tobin, "pose waits.")
        self.tobin_blocks_maren(his=mask)
        self.assert_all_refused(mask, "Figure", shown="a person wearing a Figure")
        self.assert_menu_closed(mask)

    def test_an_invitation_is_answered_for_the_face_it_names(self) -> None:
        """Regression for an invitation judged by the face Tobin wore that day. The refusal
        of one face for a block on another tied the two together."""
        template = MissionTemplateFactory(name="<a job>")
        MissionNodeFactory(template=template, key="entry", is_entry=True)
        job = staff_assign_mission(template, self.maren)
        own, mask = persona_of(self.tobin), create_mask(self.tobin.sheet_data, name="Figure")

        def invite(face: Persona) -> list[int]:
            return [
                self.web_request("ritual invitation", self.tobin, face).status_code,
                self.post(
                    f"/api/missions/journal/{job.pk}/invite/", invitee_persona_id=face.pk
                ).status_code,
            ]

        for closed, still_open in ((mask, own), (own, mask)):
            with self.subTest(blocked_from=closed.name, worn="Figure"):
                Block.objects.all().delete()
                MissionInvite.objects.all().delete()
                BlockContactFlag.objects.all().delete()
                self.tobin_blocks_maren(his=closed, account_level=False)
                self.assertEqual(invite(still_open), [201, 201])
                self.assertTrue(BlockContactFlag.objects.exists())
                self.assertEqual(invite(closed), [400, 400])

    def test_an_area_technique_aimed_at_him_names_him(self) -> None:
        """Regression for #5846. An area technique may be aimed at one person."""
        self.tobin_blocks_maren()
        for technique in (self.ward, self.lash):
            technique.target_type = ActionTargetType.AREA
            technique.save(update_fields=["target_type"])
            with self.subTest(technique=technique.name):
                body = self.action_body(
                    technique_id=technique.pk, target_persona=persona_of(self.tobin).pk
                )
                response = self.post(CAST, **body)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(TOBIN_REFUSES, str(response.json()))
        self.assertEqual(self.rows_written(), (0, 0, 0, 0))

    def test_a_second_target_list_does_not_hide_the_one_aimed_at(self) -> None:
        """Regression for #5846. A request naming him and, beside him, only herself."""
        self.tobin_blocks_maren()
        body = self.action_body(
            technique_id=self.ward.pk,
            target_persona=persona_of(self.tobin).pk,
            target_persona_ids=[persona_of(self.maren).pk],
        )
        response = self.post(CAST, **body)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(self.rows_written(), (0, 0, 0, 0))
        self.assertFalse(has_condition(self.tobin, self.warded))

    def test_somebody_with_no_block_is_asked_as_before(self) -> None:
        self.tobin_blocks_maren()
        face = persona_of(self.wren)
        keys = {row["key"] for row in self.menu(face)["items"]}
        self.assertLessEqual({"propose_trade", "treat", "challenge"}, keys)
        self.assertTrue(self.menu(face)["anima_ritual_available"])
        self.assertTrue(self.trade(face).success)
        response = self.post(REQUESTS, **self.treat_body(self.wren, face))
        self.assertEqual(response.status_code, 201, response.content)
        self.assertIn("drafted", self.telnet(self.maren, "ritual draft Circle invite=Wren"))
        with force_every_check_outcome(self.success):
            response = self.post(
                CAST, **self.action_body(technique_id=self.ward.pk, target_persona=face.pk)
            )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(has_condition(self.wren, self.warded))
        self.assertEqual(BlockContactFlag.objects.count(), 0)

    def test_a_cast_on_herself_is_as_before(self) -> None:
        self.tobin_blocks_maren()
        response = self.post(CAST, **self.action_body(technique_id=self.ward.pk))
        self.assertEqual(response.status_code, 201, response.content)

    def test_a_block_on_one_face_leaves_a_trade_between_the_others(self) -> None:
        """Regression for #5846. Tobin blocked her under a second name only, and she trades
        with the one he wears, whom that block does not name. Staff are told."""
        other = PersonaFactory(
            character_sheet=self.tobin.sheet_data,
            name="Ferryman",
            persona_type=PersonaType.ESTABLISHED,
        )
        self.tobin_blocks_maren(his=other, account_level=False)
        self.assertTrue(self.menu(persona_of(self.tobin))["items"])
        self.assertFalse(BlockContactFlag.objects.exists())
        result = self.trade(persona_of(self.tobin))
        self.assertTrue(result.success, result.message)
        self.assertEqual(TradeSession.objects.count(), 1)
        self.assertEqual(
            BlockContactFlag.objects.get().blocked_account_id, self.account_of(self.maren).pk
        )

    def test_a_character_that_does_not_answer_for_itself_takes_them(self) -> None:
        """Regression for #5846. Tobin is a story character no staff member plays, so a
        treatment and a cast reach them across a block as before."""
        entry = self.tobin.sheet_data.roster_entry
        entry.roster = RosterFactory(roster_type=RosterType.NPC)
        entry.save(update_fields=["roster"])
        self.maren_blocks_tobin()
        face = persona_of(self.tobin)
        response = self.post(REQUESTS, **self.treat_body(self.tobin, face))
        self.assertEqual(response.status_code, 201, response.content)
        response = self.post(
            CAST, **self.action_body(technique_id=self.ward.pk, target_persona=face.pk)
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(has_condition(self.tobin, self.warded))

    def test_a_fight_both_are_in_goes_on(self) -> None:
        make_fight(
            pcs=[self.maren.sheet_data, self.tobin.sheet_data],
            pc_health=None,
            opponents=0,
            scene=self.scene,
            room=self.hall,
        )
        mend = self._mend_for(self.tobin, health=20)
        self.tobin_blocks_maren()
        for technique in (self.ward, mend):
            body = self.action_body(
                technique_id=technique.pk, target_persona=persona_of(self.tobin).pk
            )
            response = self.post(CAST, **body)
            self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(has_condition(self.tobin, self.warded))
        vitals = CharacterVitals.objects.get(character_sheet=self.tobin.sheet_data)
        self.assertGreater(vitals.health, 20)

    def test_only_a_fight_that_holds_both_goes_on(self) -> None:
        """He may be in it as the one a hostile cast was aimed at. A fight of hers without him,
        or one that is over, leaves her cast refused."""
        self.tobin_blocks_maren()
        seats = {"pc_health": None, "scene": self.scene, "room": self.hall}
        hers = [self.maren.sheet_data]
        both = [*hers, self.tobin.sheet_data]
        body = self.action_body(technique_id=self.ward.pk, target_persona=persona_of(self.tobin).pk)
        for held, fight, status in (
            ("she fights alone", {"pcs": hers, "opponents": 0}, 400),
            (
                "it is over",
                {"pcs": both, "opponents": 0, "status": RoundStatus.COMPLETED},
                400,
            ),
            (
                "he is her opponent",
                {"pcs": hers, "opponent_fields": {"persona": persona_of(self.tobin)}},
                201,
            ),
        ):
            with self.subTest(held), transaction.atomic():
                make_fight(**fight, **seats)
                pending_actions._LAST_ACTED.clear()
                response = self.post(CAST, **body)
                self.assertEqual(response.status_code, status, response.content)
                transaction.set_rollback(True)

    def _mend_for(self, target: ObjectDB, *, health: int) -> Technique:
        """A healing technique Maren knows, and a wound on ``target`` for it to mend."""
        seed_level_seam_tables()
        ensure_level_ladder()
        torn = ConditionTemplateFactory(name="Torn Shoulder")
        binding = TreatmentTemplateFactory(
            name="Binding the Wound",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=torn,
            check_type=CheckTypeFactory(),
            target_difficulty_level=0,
            scene_required=False,
            once_per_scene_per_helper=False,
            mend_on_success=5,
        )
        mend = self._technique("Field Mend")
        TechniqueTreatment.objects.create(
            technique=mend, treatment_template=binding, target_kind=ConditionTargetKind.ALLY
        )
        wound = ConditionInstanceFactory(target=target, condition=torn, severity=1)
        Wound.objects.create(
            character_sheet=target.sheet_data,
            kind=WoundKind.MAJOR,
            condition_instance=wound,
            damage_taken=30,
        )
        vitals = CharacterVitals.objects.get(character_sheet=target.sheet_data)
        vitals.health = health
        vitals.save(update_fields=["health"])
        return mend


@tag("regression")
class AWaitingRequestLeavesTheTargetsLists(_ThreeInTheLantern):
    """Regression for #5846."""

    def setUp(self) -> None:
        super().setUp()
        face = persona_of(self.tobin)
        response = self.post(REQUESTS, **self.treat_body(self.tobin, face))
        self.assertEqual(response.status_code, 201, response.content)
        self.asked = response.json()["id"]
        response = self.post(SESSIONS, ritual_id=self.circle.pk, invitee_persona_ids=[face.pk])
        self.assertEqual(response.status_code, 201, response.content)
        self.session = response.json()["id"]
        self.assertTrue(self.trade(face).success)
        # And as the second person named by a request aimed first at Wren.
        SceneActionTarget.objects.create(
            action_request=SceneActionRequest.objects.create(
                scene=self.scene,
                initiator_persona=persona_of(self.maren),
                target_persona=persona_of(self.wren),
                action_key="intimidate",
            ),
            target_persona=face,
        )

    def extra_targets_of_tobin(self) -> list[dict[str, Any]]:
        return self.api_as(self.tobin).get(TARGETS).json()["results"]

    def waiting_for(self, character: ObjectDB) -> dict[str, list[int]]:
        client = self.api_as(character)
        role = "incoming" if character == self.tobin else "outgoing"
        invited = "?as_invitee=me" if character == self.tobin else ""
        return {
            "requests": [
                row["id"]
                for row in client.get(f"{REQUESTS}?status=pending&role={role}").json()["results"]
            ],
            "rituals": [row["id"] for row in client.get(f"{SESSIONS}{invited}").json()],
            "trades": [row["id"] for row in client.get(TRADES).json()],
        }

    def assert_left_out(self) -> None:
        self.assertEqual(
            self.waiting_for(self.tobin), {"requests": [], "rituals": [], "trades": []}
        )
        self.assertEqual(self.extra_targets_of_tobin(), [])
        self.assertNotIn("Circle", self.telnet(self.tobin, "ritual sessions"))
        self.assertIn(NO_PENDING, self.telnet(self.tobin, "accept"))
        hers = self.waiting_for(self.maren)
        self.assertIn(self.asked, hers["requests"])
        self.assertEqual(hers["rituals"], [self.session])
        self.assertEqual(len(hers["trades"]), 1)
        self.assertEqual(
            SceneActionRequest.objects.get(pk=self.asked).status, ActionRequestStatus.PENDING
        )

    def test_before_the_block_he_is_shown_them(self) -> None:
        mine = self.waiting_for(self.tobin)
        self.assertEqual(mine["requests"], [self.asked])
        self.assertEqual(len(self.extra_targets_of_tobin()), 1)
        self.assertEqual(mine["rituals"], [self.session])
        self.assertEqual(len(mine["trades"]), 1)
        self.assertIn("Circle", self.telnet(self.tobin, "ritual sessions"))

    def test_after_a_block_they_are_left_out(self) -> None:
        """Regression for #5846."""
        self.tobin_blocks_maren()
        self.assert_left_out()
        # One she sent before the block is still answered by its number.
        with force_every_check_outcome(self.success):
            self.telnet(self.tobin, f"accept {self.asked}")
        self.assertNotEqual(
            SceneActionRequest.objects.get(pk=self.asked).status, ActionRequestStatus.PENDING
        )

    def test_after_a_mute_they_are_left_out(self) -> None:
        """Regression for #5846."""
        self.tobin_mutes_maren()
        self.assert_left_out()


@tag("regression")
class AnInvitationAcrossABlockIsNotSent(JourneyCase):
    """Regression for #5846. A voyage, a job and a training site, each asked across a block."""

    def setUp(self) -> None:
        super().setUp()
        harbor = TravelHubFactory(name="Harbor")
        TravelHubFactory(name="Stonebridge")
        TravelMethodFactory(name="Walking", is_default=True)
        self.room = harbor.room_profile.objectdb
        self.maren = self.make_player("Maren", room=self.room)
        self.tobin = self.make_player("Tobin", room=self.room)

    def tobin_blocks_maren(self) -> None:
        create_block(
            blocker_account=self.account_of(self.tobin),
            blocker_persona=persona_of(self.tobin),
            blocked_persona=persona_of(self.maren),
            reason="journey",
        )

    def invitations_shown_to_tobin(self) -> dict[str, Any]:
        client = self.api_as(self.tobin)
        return {
            "voyage": len(client.get("/api/travel/invites/").json()),
            "job": len(client.get("/api/missions/journal/pending-invites/").json()),
            "typed voyage": "invited by" in self.telnet(self.tobin, "voyage status"),
            "typed job": "[invite #" in self.telnet(self.tobin, "mission"),
        }

    def test_waiting_invitations_leave_the_targets_lists(self) -> None:
        """Regression for #5846."""
        template = MissionTemplateFactory(name="<a job>")
        MissionNodeFactory(template=template, key="entry", is_entry=True)
        job = staff_assign_mission(template, self.maren)
        self.telnet(self.maren, "voyage Stonebridge")
        self.telnet(self.maren, "voyage invite Tobin")
        response = self.api_as(self.maren).post(
            f"/api/missions/journal/{job.pk}/invite/",
            {"invitee_persona_id": persona_of(self.tobin).pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(
            self.invitations_shown_to_tobin(),
            {"voyage": 1, "job": 1, "typed voyage": True, "typed job": True},
        )
        self.tobin_blocks_maren()
        self.assertEqual(
            self.invitations_shown_to_tobin(),
            {"voyage": 0, "job": 0, "typed voyage": False, "typed job": False},
        )
        self.assertEqual((VoyageInvite.objects.count(), MissionInvite.objects.count()), (1, 1))

    def test_a_voyage_invitation(self) -> None:
        """Regression for #5846."""
        self.tobin_blocks_maren()
        self.telnet(self.maren, "voyage Stonebridge")
        self.assertIn(TOBIN_REFUSES, self.telnet(self.maren, "voyage invite Tobin"))
        sent = self.web(
            self.maren, "invite_to_voyage", target_persona_id=persona_of(self.tobin).pk
        ).detail
        self.assertEqual((sent.success, sent.message), (False, TOBIN_REFUSES))
        self.assertEqual(VoyageInvite.objects.count(), 0)

    def test_a_job_invitation(self) -> None:
        """Regression for #5846."""
        template = MissionTemplateFactory(name="<a job>")
        MissionNodeFactory(template=template, key="entry", is_entry=True)
        job = staff_assign_mission(template, self.maren)
        self.tobin_blocks_maren()
        response = self.api_as(self.maren).post(
            f"/api/missions/journal/{job.pk}/invite/",
            {"invitee_persona_id": persona_of(self.tobin).pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json(), [TOBIN_REFUSES])
        self.assertEqual(MissionInvite.objects.count(), 0)


@tag("regression")
class ATrainerWhoBlockedHerIsNotAsked(DuranceCase):
    """Regression for #5846. The training site drafts the rite with its trainer."""

    def block_between_them(self, *, by_the_trainer: bool) -> None:
        trainer = CharacterSheet.objects.get(pk=self.tamsin_pk).character
        tenure = RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=trainer.sheet_data), end_date=None
        )
        sides = [
            (tenure.player_data.account, persona_of(trainer)),
            (self.account_of(self.wren), persona_of(self.wren)),
        ]
        (account, own), (_other, theirs) = sides if by_the_trainer else sides[::-1]
        create_block(
            blocker_account=account, blocker_persona=own, blocked_persona=theirs, reason="journey"
        )

    def assert_no_rite_and_nothing_names_them(self) -> None:
        told = self.telnet(self.wren, "durance convene")
        self.assertIn(NoDuranceSiteError.user_message, told)
        self.assertNotIn("Tamsin", told)
        self.assertFalse(RitualSession.objects.exists())

    def test_the_site_opens_no_rite_with_them(self) -> None:
        """Regression for #5846. It reads as a hall with no trainer, and staff are told that
        she reached somebody who blocked her."""
        self.buy(self.wren)
        self.block_between_them(by_the_trainer=True)
        self.assert_no_rite_and_nothing_names_them()
        flag = BlockContactFlag.objects.get()
        self.assertEqual(flag.blocked_account_id, self.account_of(self.wren).pk)

    def test_a_trainer_she_blocked_is_not_flagged_for_reaching_her(self) -> None:
        """Regression for #5846. She asked, so the trainer contacted nobody."""
        self.buy(self.wren)
        self.block_between_them(by_the_trainer=False)
        self.assert_no_rite_and_nothing_names_them()
        self.assertEqual(BlockContactFlag.objects.count(), 0)
