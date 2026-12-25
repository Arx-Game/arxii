"""A copied sheet id never reaches a figure showing another face (#5403).

Alice wears a mask in the Lantern beside Bob. Carol is across town. Bob has read Alice's
sheet number off her roster page. Anything he sends back naming that number is answered with
the same words as for somebody who is not there, so the number tells him nothing about the
mask. What he can click is the face in front of him, and that works.

Expected values come from the owner's ruling: "Why would we return the real character in the
API response though? ... Should only have that data returned if you're cleared to see it."
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
import os
from pathlib import Path
from typing import Any
from unittest.mock import PropertyMock, patch

from django.apps import apps
from django.core.cache import cache
from django.db import connection, transaction
from django.test import tag
from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import SharedMemoryModel, flush_cache

from actions.constants import CANNOT_SEE_THEM_MESSAGE, ActionTargetType
from actions.errors import TARGET_MISSING_MESSAGE, ActionDispatchError
from actions.factories import ActionTemplateFactory, ConsequencePoolFactory
from actions.registry import get_action
from actions.target_resolution import character_for_web_ref
from evennia_extensions.factories import ObjectDBFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from integration_tests.route_sweep import (
    Asker,
    Hit,
    Marks,
    Reply,
    Sweep,
    all_routes,
)
from world.achievements.factories import AchievementFactory, PersonaTitleFactory
from world.achievements.services import grant_achievement
from world.areas.positioning.services import create_position, place_in_position
from world.areas.services import get_room_profile
from world.battles.factories import BattleParticipantFactory, BattleSideFactory
from world.boards.factories import LocationBoardFactory
from world.boards.services import create_board_post
from world.ceremonies.factories import CeremonyHonoreeFactory
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.combat.constants import OpponentTier
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.combat.models import CombatEncounter, CombatOpponent, CombatParticipant
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.services import apply_condition
from world.consent.factories import SocialConsentCategoryFactory
from world.covenants.factories import CharacterCovenantRoleFactory
from world.currency.services import get_or_create_purse, transfer
from world.events.factories import EventFactory, EventHostFactory, EventInvitationFactory
from world.events.models import Event
from world.game_clock.week_services import get_current_game_week
from world.items.factories import (
    EquippedItemFactory,
    FashionPresentationFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    MaterialCategoryFactory,
)
from world.items.models import ItemInstance, MaterialCategory
from world.items.trade.models import TradeSession
from world.journals.factories import JournalEntryFactory
from world.justice.factories import PersonaHeatFactory
from world.justice.models import PersonaHeat
from world.magic.constants import ParticipationRule, TechniqueReach
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    PendingAlterationFactory,
    PoseEndorsementFactory,
    RecordedActFactory,
    RitualFactory,
    RitualSessionParticipantFactory,
    SceneEntryEndorsementFactory,
    StylePresentationEndorsementFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
)
from world.magic.models import Ritual, RitualSessionParticipant
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    PropertyDetonationFactory,
    PropertyFactory,
    TraitCapabilityDerivationFactory,
)
from world.mechanics.models import ObjectProperty
from world.messengers.factories import TransmissionMethodFactory
from world.messengers.models import Missive
from world.missions.factories import MissionInstanceFactory, MissionParticipantFactory
from world.missions.models import MissionInstance, MissionInvite
from world.relationships.factories import CharacterRelationshipFactory, RelationshipTypeFactory
from world.roster.models import RosterEntry, RosterTenure
from world.scenes.action_models import SceneActionRequest
from world.scenes.constants import PersonaType, RoundStatus
from world.scenes.factories import (
    PersonaFactory,
    PlaceFactory,
    SceneFactory,
    SceneParticipationFactory,
    SceneSummaryRevisionFactory,
)
from world.scenes.models import Interaction, Persona, Scene
from world.scenes.persona_display import build_persona_display_map
from world.scenes.services import record_persona_discovery
from world.scenes.speaker_queue_models import SpeakerQueue, SpeakerQueueEntry
from world.scenes.tests.cast_test_helpers import (
    grant_technique,
    make_hostile_castable_technique,
)
from world.secrets.factories import SecretFactory, SecretKnowledgeFactory
from world.societies.factories import (
    LegendEntryFactory,
    OrganizationFactory,
    OrganizationMembershipFactory,
)
from world.societies.models import Organization
from world.stories.factories import StoryFactory, StoryParticipationFactory
from world.tavern_games.factories import GameSeatFactory, GameSessionFactory
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CharacterTraitValue
from world.vitals.constants import WoundKind
from world.vitals.models import Wound


@tag("regression")
class ASheetIdSentBackForAMaskedFigureIsRefused(JourneyCase):
    """Regression for #5403. The sheet number behind a mask was answered like the face."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.docks = self.make_room("The Docks")
        self.alice = self.make_player("Alice", room=self.lantern)
        self.bob = self.make_player("Bob", room=self.lantern)
        self.carol = self.make_player("Carol", room=self.docks)
        self.telnet(self.alice, "persona mask Owl Mask")
        self.mask = Persona.objects.get(character_sheet=self.alice.sheet_data, name="Owl Mask")
        transfer(amount=100, reason="seed", to_purse=get_or_create_purse(self.bob.sheet_data))

    def said_to_bob(self, key: str, **kwargs: Any) -> tuple[bool, str | None]:
        detail = self.web(self.bob, key, **kwargs).detail
        return detail.success, detail.message

    def _answer_like_nobody(
        self, key: str, spelling: str, number: object, away: object | None = None, **extra: Any
    ) -> None:
        """The number is answered word for word as Carol's, who is across town (spec leak table).

        A web id with no picker label is quoted back to the client that sent it, so the two
        replies differ only in the number each one echoes.
        """
        nobody = self.carol.pk if away is None else away
        asked = self.said_to_bob(key, **{spelling: number}, **extra)
        absent = self.said_to_bob(key, **{spelling: nobody}, **extra)
        self.assertFalse(asked[0])
        self.assertEqual(asked, (absent[0], absent[1].replace(str(nobody), str(number))))
        # An action with inputs quotes the id back; one still reading raw kwargs says the old line.
        self.assertIn(
            asked[1],
            (f"'{number}' not found.", TARGET_MISSING_MESSAGE, CANNOT_SEE_THEM_MESSAGE),
        )

    def test_the_sheet_number_is_answered_like_somebody_who_is_not_there(self) -> None:
        for key, name, extra in (
            ("look", "target", {}),
            ("glance", "target", {}),
            ("whisper", "target", {"text": "Psst."}),
            ("give_coins", "recipient", {"amount": 5}),
            ("propose_trade", "target", {}),
            ("look_at_item", "owner", {"item_name": "hat"}),
        ):
            for spelling in (name, f"{name}_id"):
                for number in (self.alice.pk, str(self.alice.pk), self.carol.pk):
                    with self.subTest(key=key, spelling=spelling, number=number):
                        self._answer_like_nobody(key, spelling, number, **extra)

    def test_two_masks_seen_to_be_one_figure_do_not_say_who_wears_them(self) -> None:
        fox = PersonaFactory(
            character_sheet=self.alice.sheet_data,
            name="Fox Mask",
            persona_type=PersonaType.TEMPORARY,
            is_fake_name=True,
        )
        record_persona_discovery(self.mask, fox, self.bob.sheet_data)

        def cleared() -> bool:
            shown = build_persona_display_map([self.mask], viewer_sheet=self.bob.sheet_data)
            return shown[self.mask.pk][2]

        self._answer_like_nobody("look", "target_id", self.alice.pk)
        self.assertFalse(cleared())
        # Learning whose face the other mask was settles both.
        record_persona_discovery(fox, self.alice.sheet_data.primary_persona, self.bob.sheet_data)
        self.assertTrue(self.said_to_bob("look", target_id=self.alice.pk)[0])
        self.assertTrue(cleared())

    def test_a_use_target_is_listed_and_sent_by_the_face_worn(self) -> None:
        salve = ItemTemplateFactory(
            name="<salve>", on_use_pool=ConsequencePoolFactory(), on_use_target_kind="character"
        )
        item = ItemInstanceFactory(
            template=salve,
            holder_character_sheet=self.bob.sheet_data,
            game_object=ObjectDBFactory(
                db_typeclass_path="typeclasses.objects.Object", location=self.bob
            ),
        )
        source = {"menu_target": {"kind": "items", "target_id": item.pk}}
        action = get_action("use_item")
        rows, _ = action.use_candidate_page(self.bob, kwargs=source, after=None, page_size=20)
        listed = [row["use_target"] for row in rows]
        self.assertIn({"kind": "personas", "target_id": self.mask.pk}, listed)
        self.assertNotIn(self.alice.pk, [w["target_id"] for w in listed if w["kind"] == "objects"])
        by_number = {**source, "use_target": {"kind": "objects", "target_id": self.alice.pk}}
        self.assertEqual(self.said_to_bob("use_item", **by_number)[0], False)
        by_face = {**source, "use_target": {"kind": "personas", "target_id": self.mask.pk}}
        self.assertTrue(action.check_availability(self.bob, context={"kwargs": by_face}).available)

    def test_the_number_puts_nobody_else_into_a_fight(self) -> None:
        fight = CombatEncounterFactory(room=self.lantern)
        said = self.said_to_bob(
            "combat_join", encounter_id=fight.pk, character_sheet_id=self.alice.pk
        )
        self.assertEqual(said, (False, "You have no character to join with."))
        self.assertFalse(CombatParticipant.objects.filter(encounter=fight).exists())

    def test_the_pages_that_read_a_body_answer_the_face_and_not_the_number(self) -> None:
        hat = ItemTemplateFactory(name="<hat>")
        worn = ItemInstanceFactory(
            template=hat,
            holder_character_sheet=self.alice.sheet_data,
            game_object=ObjectDBFactory(
                db_typeclass_path="typeclasses.objects.Object", location=self.alice
            ),
        )
        EquippedItemFactory(character=self.alice.sheet_data, item_instance=worn)
        client = self.api(self.account_of(self.bob))
        header = {"HTTP_X_CHARACTER_ID": str(self.bob.pk)}
        for path in ("visible-worn", "visible-markings"):
            url = f"/api/items/{path}/?character={self.alice.pk}"
            self.assertEqual(client.get(url, **header).json(), [])
        shown = client.get(f"/api/items/visible-worn/?persona={self.mask.pk}", **header).json()
        self.assertEqual([row["id"] for row in shown], [worn.pk])
        observed = "/api/conditions/character/observed/"
        by_number = client.get(f"{observed}?target_id={self.alice.pk}", **header)
        self.assertEqual(by_number.status_code, 404)
        by_face = client.get(f"{observed}?target_persona_id={self.mask.pk}", **header)
        self.assertEqual(by_face.status_code, 200)

    def test_the_list_of_treatments_does_not_carry_the_sheet_number(self) -> None:
        scar = PendingAlterationFactory(character=self.alice.sheet_data)
        TreatmentTemplateFactory(target_kind=TreatmentTargetKind.PENDING_ALTERATION)
        scene = SceneFactory(location=get_room_profile(self.lantern), is_active=True)
        for who in (self.bob, self.alice):
            SceneParticipationFactory(scene=scene, account=self.account_of(who))
        body = (
            self.api(self.account_of(self.bob))
            .get(
                f"/api/conditions/treatments/?target_persona_id={self.mask.pk}",
                HTTP_X_CHARACTER_ID=str(self.bob.pk),
            )
            .json()
        )
        (offer,) = body["candidates"]
        self.assertEqual(
            (
                offer["target_effect"]["id"],
                offer["target_effect"]["character_id"],
                offer["target_effect"]["character_name"],
            ),
            (scar.pk, None, "Owl Mask"),
        )

    def test_saving_a_record_with_no_face_does_not_put_her_own_name_on_it(self) -> None:
        """The release before this one writes these rows with no face on them."""

        def as_the_last_release_wrote_it(row: Any, **blank: Any) -> Any:
            type(row).objects.filter(pk=row.pk).update_with_reason(reason="test: old row", **blank)
            row.flush_from_cache(force=True)
            return type(row).objects.get(pk=row.pk)

        hers = self.alice.sheet_data
        invited = as_the_last_release_wrote_it(
            RitualSessionParticipantFactory(character_sheet=hers), persona=None, face_name=""
        )
        invited.save(update_fields=["state"])
        honored = as_the_last_release_wrote_it(
            CeremonyHonoreeFactory(honoree_sheet=hers), honoree_persona=None, honoree_face_name=""
        )
        honored.save(update_fields=["prestige_awarded"])
        trade = as_the_last_release_wrote_it(
            TradeSession.objects.create(
                initiator_sheet=self.bob.sheet_data, counterparty_sheet=hers
            ),
            counterparty_persona=None,
            counterparty_face_name="",
        )
        trade.save(update_fields=["status"])
        # A journal was written about her at some other time, so no face is guessed for it.
        entry = as_the_last_release_wrote_it(
            JournalEntryFactory(author=self.bob.sheet_data, about=hers),
            about_persona=None,
            about_face_name="",
        )
        entry.save(update_fields=["body"])

        self.assertEqual(
            (
                invited.name_shown(),
                honored.shown_name,
                trade.name_of(hers.pk),
                entry.about_shown_name,
            ),
            ("Owl Mask", "Owl Mask", "Owl Mask", None),
        )

    def test_a_wound_number_says_nothing_about_who_is_under_the_mask(self) -> None:
        hers = Wound.objects.create(
            character_sheet=self.alice.sheet_data, kind=WoundKind.MAJOR, damage_taken=10
        )
        SceneFactory(location=get_room_profile(self.lantern), is_active=True)
        technique = TechniqueFactory()
        refused = ActionDispatchError(ActionDispatchError.TARGET_INVALID).user_message
        for wound_id in (hers.pk, hers.pk + 1000):
            with self.subTest(wound_id=wound_id):
                said = self.said_to_bob(
                    "cast_technique",
                    technique_id=technique.pk,
                    target_persona_id=self.mask.pk,
                    focused_wound_id=wound_id,
                )
                self.assertEqual(said, (False, refused))

    def test_the_room_list_carries_no_number_for_anybody(self) -> None:
        self.make_player("Aaron", room=self.lantern)
        self.watch(self.bob)
        with patch.object(type(self.bob), "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            self.bob.send_room_state()
        frame = [
            kwargs["room_state"][1]
            for _args, kwargs in self.mailbox(self.bob).calls
            if "room_state" in kwargs
        ][-1]
        rows = [row for row in frame["characters"] + frame["objects"] if row["persona_id"]]
        self.assertIn(self.mask.pk, [row["persona_id"] for row in rows])
        self.assertEqual([row for row in rows if "dbref" in row], [])
        names = [row["name"].lower() for row in frame["characters"]]
        self.assertEqual(names, sorted(names))

    def test_an_item_is_handed_to_the_face(self) -> None:
        coin = ItemInstanceFactory(
            template=ItemTemplateFactory(name="<token>"),
            holder_character_sheet=self.bob.sheet_data,
            game_object=ObjectDBFactory(
                db_typeclass_path="typeclasses.objects.Object", location=self.bob
            ),
        )
        self._answer_like_nobody(
            "give", "recipient_id", self.alice.pk, target_id=coin.game_object.pk
        )
        said = self.said_to_bob(
            "give", target_id=coin.game_object.pk, recipient_persona_id=self.mask.pk
        )
        self.assertTrue(said[0], said)
        coin.refresh_from_db()
        self.assertEqual(coin.holder_character_sheet_id, self.alice.pk)

    def test_a_fight_names_the_face_and_carries_no_number(self) -> None:
        fight = CombatEncounterFactory(
            room=self.lantern, scene=SceneFactory(location=get_room_profile(self.lantern))
        )
        foe = CombatOpponent.objects.create(
            encounter=fight,
            tier=OpponentTier.ELITE,
            name=self.mask.name,
            health=20,
            max_health=20,
            objectdb=self.alice,
        )
        url = f"/api/combat/{fight.pk}/"
        payload = self.api(self.account_of(self.bob)).get(url).json()
        row = next(row for row in payload["opponents"] if row["id"] == foe.pk)
        self.assertEqual((row["objectdb_id"], row["persona_id"]), (None, self.mask.pk))
        self.telnet(self.alice, f"persona {self.alice.sheet_data.primary_persona.name}")
        payload = self.api(self.account_of(self.bob)).get(url).json()
        row = next(row for row in payload["opponents"] if row["id"] == foe.pk)
        self.assertEqual((row["objectdb_id"], row["persona_id"]), (None, None))

    def test_a_ritual_invitation_goes_to_the_face_and_its_page_carries_no_number(self) -> None:
        ritual = RitualFactory(participation_rule=ParticipationRule.BILATERAL)
        client = self.api(self.account_of(self.bob))
        url = "/api/magic/rituals/sessions/"
        by_number = client.post(
            url, {"ritual_id": ritual.pk, "invitee_ids": [self.alice.pk]}, format="json"
        )
        # The number is her roster page's, so the invitation goes to that face and to no mask.
        self.assertEqual(by_number.status_code, 201, by_number.content)
        rows = client.get(f"{url}{by_number.json()['id']}/").json()["participants"]
        self.assertEqual(
            {row["character_name"]: row["character_sheet_id"] for row in rows},
            {"Bob": self.bob.pk, "Alice": self.alice.pk},
        )
        drafted = client.post(
            url, {"ritual_id": ritual.pk, "invitee_persona_ids": [self.mask.pk]}, format="json"
        )
        self.assertEqual(drafted.status_code, 201, drafted.content)
        page = client.get(f"{url}{drafted.json()['id']}/").json()
        self.assertEqual(page["initiator_id"], self.bob.pk)
        self.assertEqual(
            {row["character_name"]: row["character_sheet_id"] for row in page["participants"]},
            {"Bob": self.bob.pk, "Owl Mask": None},
        )

    def test_a_ritual_keeps_naming_the_face_that_was_invited(self) -> None:
        ritual = RitualFactory(participation_rule=ParticipationRule.BILATERAL)
        url = "/api/magic/rituals/sessions/"
        bob = self.api(self.account_of(self.bob))
        alice = self.api(self.account_of(self.alice))
        invited = bob.post(
            url, {"ritual_id": ritual.pk, "invitee_persona_ids": [self.mask.pk]}, format="json"
        )
        led = alice.post(url, {"ritual_id": ritual.pk, "invitee_ids": [self.bob.pk]}, format="json")
        self.assertEqual((invited.status_code, led.status_code), (201, 201))
        self.telnet(self.alice, "persona Alice")

        shown = {"Bob": self.bob.pk, "Owl Mask": None}
        for drafted in (invited, led):
            page = bob.get(f"{url}{drafted.json()['id']}/").json()
            with self.subTest(session=drafted.json()["id"]):
                rows = page["participants"]
                self.assertEqual(
                    {row["character_name"]: row["character_sheet_id"] for row in rows}, shown
                )
        page = bob.get(f"{url}{led.json()['id']}/").json()
        self.assertEqual((page["initiator_name"], page["initiator_id"]), ("Owl Mask", None))
        listed = self.telnet(self.bob, "ritual sessions")
        self.assertIn("Owl Mask", listed)
        self.assertNotIn("Alice", listed)

    def test_a_trade_with_the_face_says_whose_side_is_whose_without_a_number(self) -> None:
        said = self.said_to_bob("propose_trade", target_persona_id=self.mask.pk)
        self.assertTrue(said[0], said)
        payload = self.api(self.account_of(self.bob)).get("/api/items/trade-sessions/").json()
        (session,) = payload
        self.assertTrue(session["viewer_is_initiator"])
        self.assertEqual(session["counterparty_name"], "Owl Mask")
        self.assertEqual([key for key in session if key.endswith("_sheet")], [])

    def test_a_dream_is_not_walked_into_by_the_number(self) -> None:
        with patch("world.vitals.services.perceives_dreamside", return_value=True):
            by_number = self.said_to_bob("dreamwalk", target=self.alice.pk)
        # What anybody gets who dreams elsewhere with no bond to the walker.
        self.assertEqual(
            by_number, (False, "You have no bond strong enough to reach that person in dreams.")
        )

    def test_an_action_aimed_at_her_is_listed_and_sent_by_the_face(self) -> None:
        # Something on her that Bob's strength can work on, so an action is aimed at her.
        CheckSystemSetupFactory.create()
        oiled = PropertyFactory(name="<oiled>")
        ObjectProperty.objects.create(object=self.alice, property=oiled)
        force = CapabilityTypeFactory(name="<force>", innate_level_tenths=0)
        template = ChallengeTemplateFactory(name="<set alight>", severity_level=0)
        application = ApplicationFactory(
            capability=force, target_property=oiled, default_template=template
        )
        check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check, trait=StatTraitFactory(name="<wits>"), weight=1)
        ChallengeApproachFactory(
            challenge_template=template, application=application, check_type=check
        )
        strength = StatTraitFactory(name="<strength>")
        TraitCapabilityDerivationFactory(
            trait=strength, capability=force, base_value=0, trait_multiplier=Decimal("1.00")
        )
        CharacterTraitValue.objects.create(character=self.bob.sheet_data, trait=strength, value=20)
        client = self.api(self.account_of(self.bob))
        base = f"/api/actions/characters/{self.bob.pk}"
        listed = client.get(f"{base}/available/?page_size=500").json()["results"]
        (aimed,) = [row for row in listed if row["ref"]["backend"] == "world_interaction"]
        self.assertEqual(
            (
                aimed["target_object_id"],
                aimed["ref"]["target_object_id"],
                aimed["ref"]["target_persona_id"],
            ),
            (None, None, self.mask.pk),
        )

        def sent(ref: dict[str, Any]) -> Any:
            return client.post(f"{base}/dispatch/", {"ref": ref, "kwargs": {}}, format="json")

        by_number = {**aimed["ref"], "target_object_id": self.alice.pk, "target_persona_id": None}
        self.assertEqual(sent(by_number).json()["message"], CANNOT_SEE_THEM_MESSAGE)
        by_face = sent(aimed["ref"])
        self.assertEqual(by_face.status_code, 200, by_face.content)
        self.assertNotEqual(by_face.json()["message"], CANNOT_SEE_THEM_MESSAGE)

    def test_the_face_in_front_of_him_still_works(self) -> None:
        self.assertTrue(self.said_to_bob("look", target_persona_id=self.mask.pk)[0])
        self.assertTrue(
            self.said_to_bob("whisper", target_persona_id=self.mask.pk, text="Psst.")[0]
        )
        self.assertTrue(
            self.said_to_bob("give_coins", recipient_persona_id=self.mask.pk, amount=5)[0]
        )
        self.assertEqual(get_or_create_purse(self.alice.sheet_data).balance, 5)

    def test_a_face_not_worn_reaches_nobody(self) -> None:
        primary = self.alice.sheet_data.primary_persona
        self._answer_like_nobody(
            "whisper",
            "target_persona_id",
            primary.pk,
            self.carol.sheet_data.primary_persona.pk,
            text="Psst.",
        )

    def test_a_scene_request_reaches_only_the_people_in_front_of_him(self) -> None:
        """Regression for #5431. A request named somebody who was not there and was opened.

        Carol is across town, Dorn is hidden in the Lantern, and Alice's own face is under the
        mask. Each is refused in the words an id nobody has gets, as the target and as somebody
        who is to hear a whispered action. The mask in front of him is
        asked, and so is she in a battle he has joined, whose scene stands in no room.
        """
        dorn = self.make_player("Dorn", room=self.lantern)
        shroud = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=dorn, condition=shroud)
        own = {who: who.sheet_data.primary_persona.pk for who in (self.bob, self.alice, self.carol)}
        not_there = {
            "across town": own[self.carol],
            "hidden here": dorn.sheet_data.primary_persona.pk,
            "under the mask": own[self.alice],
            "an id nobody has": HER_FACE,
        }
        lantern = SceneFactory(location=get_room_profile(self.lantern))
        battle = BattleParticipantFactory(character_sheet=self.bob.sheet_data).battle.scene
        self.assertIsNone(battle.location)
        blast = make_hostile_castable_technique()
        grant_technique(self.bob.sheet_data.primary_persona, blast)
        others = (self.alice, self.carol, dorn)
        heard = [self.said(who) for who in others]
        client = self.api(self.account_of(self.bob))
        requests = "/api/action-requests/"

        def ask(scene: Scene, face: int, kind: str, **body: Any) -> Any:
            named = {"scene": scene.pk, "initiator_persona": own[self.bob], **body}
            if "target_persona_ids" not in body:
                named["target_persona"] = face
            return client.post(f"{requests}{kind}", named, format="json")

        for scene in (lantern, battle):
            for why, face in not_there.items():
                answers = {
                    "request": ask(scene, face, "", action_key="intimidate"),
                    "entrance": ask(scene, face, "", action_key="entrance", technique_id=blast.pk),
                    "listener": ask(
                        scene,
                        self.mask.pk,
                        "",
                        action_key="intimidate",
                        delivery="whisper",
                        delivery_receiver_ids=[self.mask.pk, face],
                    ),
                    "cast": ask(scene, face, "cast/", technique_id=blast.pk),
                    "group cast": ask(
                        scene, face, "cast/", technique_id=blast.pk, target_persona_ids=[face]
                    ),
                    "boon options": client.get(
                        f"{requests}boon-options/",
                        {"initiator_persona": own[self.bob], "target_persona": face},
                    ),
                }
                for asked, answer in answers.items():
                    with self.subTest(scene=scene.name, target=why, asked=asked):
                        self.assertEqual(
                            (answer.status_code, answer.json()),
                            (400, {"detail": CANNOT_SEE_THEM_MESSAGE}),
                        )
        for why, face in not_there.items():
            with self.subTest(target=why, asked="cast sent as an action"):
                self.assertEqual(
                    self.said_to_bob(
                        "cast_technique", technique_id=blast.pk, target_persona_id=face
                    ),
                    (False, CANNOT_SEE_THEM_MESSAGE),
                )
        self.assertFalse(SceneActionRequest.objects.exists())
        self.assertFalse(CombatEncounter.objects.exists())
        self.assertEqual([self.said(who) for who in others], heard)

        for scene in (lantern, battle):
            with self.subTest(scene=scene.name, target="the mask in front of him"):
                opened = ask(scene, self.mask.pk, "", action_key="intimidate")
                self.assertEqual(opened.status_code, 201, opened.content)
                self.assertEqual(opened.json()["target_name"], "Owl Mask")

        # Two people who stand in no room are not together.
        for who in (self.bob, self.carol):
            who.location = None
        nowhere = ask(battle, own[self.carol], "", action_key="intimidate")
        self.assertEqual(
            (nowhere.status_code, nowhere.json()), (400, {"detail": CANNOT_SEE_THEM_MESSAGE})
        )

    @tag("regression")
    def test_staff_may_ask_the_hidden_person_their_list_offers(self) -> None:
        """Regression for #5431. The list offered staff a hidden person, and the request that
        named that person was refused."""
        dorn = self.make_player("Dorn", room=self.lantern)
        shroud = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=dorn, condition=shroud)
        scene = SceneFactory(location=get_room_profile(self.lantern))
        account = self.account_of(self.bob)
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        client = self.api(account)
        offered = client.get(f"/api/actions/characters/{self.bob.pk}/people-here/").json()
        faces = {row["name"]: row["persona_id"] for row in offered}
        self.assertIn("Dorn", faces)

        asked = client.post(
            "/api/action-requests/",
            {
                "scene": scene.pk,
                "initiator_persona": self.bob.sheet_data.primary_persona.pk,
                "target_persona": faces["Dorn"],
                "action_key": "intimidate",
            },
            format="json",
        )

        self.assertEqual(asked.status_code, 201, asked.content)

    def test_somebody_who_has_seen_through_the_mask_may_use_the_number(self) -> None:
        record_persona_discovery(
            self.mask, self.alice.sheet_data.primary_persona, self.bob.sheet_data
        )
        self.assertTrue(self.said_to_bob("look", target_id=self.alice.pk)[0])

    def test_her_tethered_partner_may_use_the_number(self) -> None:
        self.assertFalse(self.said_to_bob("look", target_id=self.alice.pk)[0])
        CharacterRelationshipFactory(
            source=self.bob.sheet_data, target=self.alice.sheet_data, is_soul_tether=True
        )
        self.assertTrue(self.said_to_bob("look", target_id=self.alice.pk)[0])

    def test_the_scenes_gm_may_use_the_number_and_its_owner_may_not(self) -> None:
        scene = SceneFactory(location=get_room_profile(self.lantern), is_active=True)
        participation = SceneParticipationFactory(
            scene=scene, account=self.account_of(self.bob), is_owner=True
        )
        self.assertFalse(self.said_to_bob("look", target_id=self.alice.pk)[0])
        participation.is_gm = True
        participation.save(update_fields=["is_gm"])
        self.assertTrue(self.said_to_bob("look", target_id=self.alice.pk)[0])

    def test_asking_again_costs_nothing(self) -> None:
        for _ in range(2):
            self.assertIsNone(character_for_web_ref(self.bob, object_id=self.alice.pk))
        with self.assertNumQueries(0):
            self.assertIsNone(character_for_web_ref(self.bob, object_id=self.alice.pk))
            self.assertEqual(character_for_web_ref(self.bob, persona_id=self.mask.pk), self.alice)


#: High numbers unlike any other row's key, so one of them in a reply means that row.
HER_NUMBER = 7_654_321
HER_FACE = 7_754_321
HER_ENTRY = 7_854_321
HER_TENURE = 7_954_321
HER_ACCOUNT = 8_054_321
HER_PLAYER = 8_154_321
MASK_NUMBER = 8_254_321
WOUND_NUMBER = 8_354_321

#: Brennoch has a public life like hers and never comes to the Lantern. A request that names
#: her must be answered as the same request naming Brennoch is.
ELSEWHERE_NUMBER = 7_654_999
ELSEWHERE_FACE = 7_754_999
ELSEWHERE_ENTRY = 7_854_999
ELSEWHERE_TENURE = 7_954_999
ELSEWHERE_ACCOUNT = 8_054_999
ELSEWHERE_PLAYER = 8_154_999
ELSEWHERE_NAME = "Brennoch"

HER_NAME = "Quillivane"
HER_USERNAME = "zephyrine_ooc"
#: What a stranger can have read off her public pages and send back.
HER_VALUES = frozenset({HER_NUMBER, HER_FACE, HER_ENTRY, HER_TENURE, HER_ACCOUNT, HER_NAME})
#: What stands for each of them in the same request about somebody who is elsewhere.
INSTEAD = {
    HER_NUMBER: ELSEWHERE_NUMBER,
    HER_FACE: ELSEWHERE_FACE,
    HER_ENTRY: ELSEWHERE_ENTRY,
    HER_TENURE: ELSEWHERE_TENURE,
    HER_ACCOUNT: ELSEWHERE_ACCOUNT,
    HER_NAME: ELSEWHERE_NAME,
}


def _next_row_gets(model: type, number: int) -> None:
    """Move the key counter, so the next row made in ``model``'s table takes ``number``."""
    table = model._meta.db_table
    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute(
                "SELECT setval(pg_get_serial_sequence(%s, %s), %s)",
                [table, model._meta.pk.column, number - 1],
            )
        else:
            cursor.execute("DELETE FROM sqlite_sequence WHERE name = %s", [table])
            cursor.execute(
                "INSERT INTO sqlite_sequence (name, seq) VALUES (%s, %s)", [table, number - 1]
            )


@dataclass
class _Doubt:
    """A reply that says her name to a request that did not name her."""

    reply: Reply
    found: dict[str, set[str]]
    #: The rows the same request still gets with made-up values; None if it sent none.
    with_made_up_values: set[str] | None

    def joins(
        self, by_route: dict[str, set[str]], by_url: dict[str, set[str]]
    ) -> dict[str, set[str]]:
        """The rows that join the figure to her, given what was said before the mask.

        Her name may be said only where the route already said it, and a row that some room,
        scene or face now brings up, which a made-up one does not, is a join even so.
        """
        public = by_route.get(self.reply.route.pattern, set())
        joined = {row: labels for row, labels in self.found.items() if row not in public}
        if self.with_made_up_values is not None:
            said_here = by_url.get(self.reply.url, set())
            joined |= {
                row: labels
                for row, labels in self.found.items()
                if row not in said_here and row not in self.with_made_up_values
            }
        return joined


@tag("regression")
class EveryPageKeepsTheMaskOn(JourneyCase):
    """Regression for #5403. The covenant roster and an achievement row said who she was.

    Quillivane has a public page. She puts on the Owl Mask and joins Bob in the Lantern,
    where they talk, fight, trade, begin rites, take a job and write about each other. Bob is
    then answered every GET the URLconf has. Nothing he is told may join the figure beside
    him to Quillivane. Expected values come from the owner's ruling: "Should only have that
    data returned if you're cleared to see it."
    """

    @classmethod
    def setUpTestData(cls) -> None:
        """Her public life. The mask and the evening come in the test, so it can be undone."""
        super().setUpTestData()
        lantern = cls.make_room("The Lantern")
        docks = cls.make_room("The Docks")
        bob = cls.make_player("Bob", room=lantern)
        bobs = bob.sheet_data
        story = StoryFactory()
        StoryParticipationFactory(story=story, character=bobs)
        made = []
        for name, username, numbers in (
            (
                HER_NAME,
                HER_USERNAME,
                (HER_NUMBER, HER_FACE, HER_ENTRY, HER_TENURE, HER_ACCOUNT, HER_PLAYER),
            ),
            (
                ELSEWHERE_NAME,
                "brennoch_ooc",
                (
                    ELSEWHERE_NUMBER,
                    ELSEWHERE_FACE,
                    ELSEWHERE_ENTRY,
                    ELSEWHERE_TENURE,
                    ELSEWHERE_ACCOUNT,
                    ELSEWHERE_PLAYER,
                ),
            ),
        ):
            models = (ObjectDB, Persona, RosterEntry, RosterTenure, AccountDB, PlayerData)
            for model, number in zip(models, numbers, strict=True):
                _next_row_gets(model, number)
            character = cls.make_player(name, room=docks)
            account = cls.account_of(character)
            account.username = username
            account.save(update_fields=["username"])
            made.append(character)
            sheet = character.sheet_data
            JournalEntryFactory(author=sheet, is_public=True, title="<a public page>")
            OrganizationMembershipFactory(persona=sheet.primary_persona)
            sworn = CharacterCovenantRoleFactory(character_sheet=sheet)
            CharacterCovenantRoleFactory(
                character_sheet=bobs,
                covenant=sworn.covenant,
                covenant_role=sworn.covenant_role,
            )
            LegendEntryFactory(persona=sheet.primary_persona, title="<a public deed>")
            StoryParticipationFactory(story=story, character=sheet)
            story.owners.add(account)  # a story names its character, and she owns this one
        cls.bob_pk, cls.her_pk, cls.lantern_pk = bob.pk, made[0].pk, lantern.pk
        flush_cache()

    def _put_on_the_mask(self) -> None:
        bob = ObjectDB.objects.get(pk=self.bob_pk)
        her = ObjectDB.objects.get(pk=self.her_pk)
        lantern = ObjectDB.objects.get(pk=self.lantern_pk)
        self._log_in(self, bob, her)
        _next_row_gets(Persona, MASK_NUMBER)
        self.telnet(her, "persona mask Owl Mask")
        mask = Persona.objects.get(pk=MASK_NUMBER)
        her.move_to(lantern, quiet=True)
        self._share_a_scene(self, bob, her, mask, lantern)

    @classmethod
    def _log_in(cls, case: JourneyCase, *characters: ObjectDB) -> None:
        """Each of them has a browser tab open, puppeting their character."""
        for character in characters:
            case.connect_session(cls.account_of(character)).puppet = character

    @classmethod
    def _share_a_scene(
        cls,
        driver: JourneyCase,
        bob: ObjectDB,
        her: ObjectDB,
        mask: Persona,
        lantern: ObjectDB,
    ) -> None:
        get_current_game_week()  # prose is nominated in the week it was written
        scene = SceneFactory(location=get_room_profile(lantern), is_active=True)
        for character in (her, bob):
            SceneParticipationFactory(scene=scene, account=cls.account_of(character))
        cls._talk(driver, bob, her, mask, lantern)
        cls._deal(driver, bob, her, mask)
        cls._fight_and_work(bob, her, mask, lantern, scene)

    @classmethod
    def _does(cls, character: ObjectDB, key: str, **kwargs: Any) -> None:
        result = cls.web(character, key, **kwargs)
        assert result.detail.success, (key, result.detail.message)

    @classmethod
    def _posts(cls, character: ObjectDB, url: str, body: dict[str, Any]) -> None:
        response = cls.api(cls.account_of(character)).post(
            url, body, format="json", HTTP_X_CHARACTER_ID=str(character.pk)
        )
        assert response.status_code < 300, (url, response.content)

    @classmethod
    def _talk(
        cls,
        driver: JourneyCase,
        bob: ObjectDB,
        her: ObjectDB,
        mask: Persona,
        lantern: ObjectDB,
    ) -> None:
        driver.telnet(her, "pose <masked pose> waves.")
        driver.telnet(her, "say <masked pose> good evening.")
        driver.telnet(bob, "pose nods.")
        driver.telnet(her, "whisper Bob=<masked pose> a word.")
        cls._does(bob, "whisper", target_persona_id=mask.pk, text="Psst.")
        driver.telnet(bob, "react favorite Owl Mask")
        driver.telnet(her, "react favorite Bob")
        PlaceFactory(room=get_room_profile(lantern), name="<corner table>")
        for character in (her, bob):
            driver.telnet(character, "places join <corner table>")
        RelationshipTypeFactory(name="Friend")
        driver.telnet(bob, "relationship declare Owl Mask=Friend awareness=public")
        driver.telnet(her, "relationship declare Bob=Friend awareness=public")
        driver.telnet(bob, "friend Owl Mask")
        driver.telnet(her, "friend Bob")
        SocialConsentCategoryFactory(key="romantic")
        driver.telnet(bob, "consent whitelist add Owl Mask to romantic")
        cls._posts(
            bob,
            "/api/journals/entries/",
            {"title": "<about them>", "body": "Seen.", "is_public": True, "about_persona": mask.pk},
        )
        TransmissionMethodFactory(is_universal=True)
        driver.telnet(her, "missive/send Bob body=<masked pose> a letter.")
        for letter in Missive.objects.all():  # the messenger has arrived
            letter.available_at = timezone.now() - timedelta(days=1)
            letter.save(update_fields=["available_at"])
        SocialConsentCategoryFactory(key="hostile")
        driver.telnet(bob, "consent blacklist add Owl Mask to hostile")
        cls._posts(bob, "/api/mutes/", {"muted_persona": mask.pk, "mute_ic": False})
        pose = Interaction.objects.filter(persona=mask).order_by("pk").first()
        driver.telnet(bob, f"nominate pose={pose.pk}")

    @classmethod
    def _deal(cls, driver: JourneyCase, bob: ObjectDB, her: ObjectDB, mask: Persona) -> None:
        bobs_face = bob.sheet_data.primary_persona
        token, brooch = (
            ItemInstanceFactory(
                template=ItemTemplateFactory(name=name),
                holder_character_sheet=her.sheet_data,
                game_object=ObjectDBFactory(
                    db_typeclass_path="typeclasses.objects.Object", location=her
                ),
            )
            for name in ("<owl token>", "<owl brooch>")
        )
        EquippedItemFactory(character=her.sheet_data, item_instance=brooch)
        cls._does(her, "give", target_id=token.game_object.pk, recipient_persona_id=bobs_face.pk)
        transfer(amount=100, reason="seed", to_purse=get_or_create_purse(her.sheet_data))
        cls._does(her, "give_coins", recipient_persona_id=bobs_face.pk, amount=5)
        cls._does(bob, "propose_trade", target_persona_id=mask.pk)

        ritual = RitualFactory(participation_rule=ParticipationRule.BILATERAL)
        sessions = "/api/magic/rituals/sessions/"
        cls._posts(bob, sessions, {"ritual_id": ritual.pk, "invitee_persona_ids": [mask.pk]})
        cls._posts(her, sessions, {"ritual_id": ritual.pk, "invitee_ids": [bob.pk]})
        driver.telnet(bob, "duel challenge Owl Mask")
        driver.telnet(her, "intimidate Bob")
        driver.telnet(bob, "intimidate Owl Mask")
        cls._posts(
            bob,
            "/api/player-submissions/player-reports/",
            {
                "reporter_persona": bobs_face.pk,
                "reported_persona": mask.pk,
                "behavior_description": "<a report>",
                "asked_to_stop": False,
                "blocked_or_muted": False,
            },
        )

    @classmethod
    def _fight_and_work(
        cls, bob: ObjectDB, her: ObjectDB, mask: Persona, lantern: ObjectDB, scene: Scene
    ) -> None:
        room = get_room_profile(lantern)
        bobs_face = bob.sheet_data.primary_persona
        fight = CombatEncounterFactory(
            room=lantern, scene=scene, status=RoundStatus.DECLARING, round_number=1
        )
        for character in (her, bob):
            CombatParticipantFactory(encounter=fight, character_sheet=character.sheet_data)
        cls._let_bob_set_her_off(bob, her, lantern)
        CombatOpponent.objects.create(
            encounter=fight,
            tier=OpponentTier.ELITE,
            name=mask.name,
            health=20,
            max_health=20,
            objectdb=her,
        )

        instance = MissionInstanceFactory(accepted_as_persona=mask)
        MissionParticipantFactory(
            instance=instance, character=her.sheet_data, is_contract_holder=True
        )
        MissionParticipantFactory(instance=instance, character=bob.sheet_data)
        MissionInvite.objects.create(instance=instance, target_persona=bobs_face, invited_by=mask)

        event = EventFactory(location=room, is_public=True)
        EventHostFactory(event=event, persona=mask)
        EventInvitationFactory(event=event, target_persona=bobs_face, invited_by=mask)
        create_board_post(
            board=LocationBoardFactory(room_profile=room),
            author_persona=mask,
            title="<notice>",
            body="<masked pose>",
            actor_room_profile=room,
        )
        game = GameSessionFactory(place=PlaceFactory(room=room), opened_by=mask)
        GameSeatFactory(session=game, persona=mask)
        GameSeatFactory(session=game, persona=bobs_face)
        side = BattleSideFactory()
        for character in (her, bob):
            BattleParticipantFactory(
                battle=side.battle, side=side, character_sheet=character.sheet_data
            )

        apply_condition(bob, ConditionTemplateFactory(name="<a chill>"), source_character=her)
        apply_condition(her, ConditionTemplateFactory(name="<a flush>", is_visible_to_others=True))
        _next_row_gets(Wound, WOUND_NUMBER)
        Wound.objects.create(character_sheet=her.sheet_data, kind=WoundKind.MAJOR, damage_taken=10)
        PendingAlterationFactory(character=her.sheet_data)
        TreatmentTemplateFactory(target_kind=TreatmentTargetKind.PENDING_ALTERATION)
        cls._leave_records(bob, her, mask, scene, event)

    @classmethod
    def _let_bob_set_her_off(cls, bob: ObjectDB, her: ObjectDB, lantern: ObjectDB) -> None:
        """Something on her catches, and a technique Bob knows can set it off."""
        floor = create_position(lantern, "<the floor>")
        for character in (her, bob):
            place_in_position(character, floor)
        tinder = PropertyFactory(name="<tinder>")
        PropertyDetonationFactory(property=tinder, consequence_pool=ConsequencePoolFactory())
        ObjectProperty.objects.create(object=her, property=tinder)
        heat = CapabilityTypeFactory(name="<heat>", innate_level_tenths=0)
        ApplicationFactory(
            capability=heat,
            target_property=tinder,
            default_template=ChallengeTemplateFactory(name="<catch light>", severity_level=0),
        )
        check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check, trait=StatTraitFactory(name="<nerve>"), weight=1)
        spark = TechniqueFactory(
            name="<spark>",
            target_type=ActionTargetType.SINGLE,
            reach=TechniqueReach.ADJACENT,
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check),
        )
        CharacterTechniqueFactory(character=bob.sheet_data, technique=spark)
        TechniqueCapabilityGrantFactory(technique=spark, capability=heat)
        CharacterAnimaFactory(character=bob.sheet_data, current=20, maximum=30)

    @classmethod
    def _leave_records(
        cls, bob: ObjectDB, her: ObjectDB, mask: Persona, scene: Scene, event: Event
    ) -> None:
        """What the evening leaves behind, each about the face that was there."""
        room = scene.location
        alt = PersonaFactory(
            character_sheet=her.sheet_data,
            name="Mara Vell",
            persona_type=PersonaType.ESTABLISHED,
        )
        oath = CharacterCovenantRoleFactory(character_sheet=her.sheet_data, sworn_as=alt)
        CharacterCovenantRoleFactory(
            character_sheet=bob.sheet_data,
            covenant=oath.covenant,
            covenant_role=oath.covenant_role,
        )
        LegendEntryFactory(persona=alt, title="<other deed>", scene=scene)
        OrganizationMembershipFactory(persona=alt)
        deed = LegendEntryFactory(persona=mask, title="<masked deed>", scene=scene)
        PersonaTitleFactory(persona=mask, legend_entry=deed, reward=None)
        PersonaHeatFactory(persona=mask)
        SceneSummaryRevisionFactory(scene=scene, persona=mask, content="<masked pose> summary")
        queue = SpeakerQueue.objects.create(room=room, scene=scene)
        SpeakerQueueEntry.objects.create(speaker_queue=queue, persona=mask, position=1)
        secret = SecretFactory(
            subject_sheet=her.sheet_data, subject_persona=mask, content="<a secret>"
        )
        SecretKnowledgeFactory(roster_entry=bob.sheet_data.roster_entry, secret=secret)
        CeremonyHonoreeFactory(honoree_sheet=her.sheet_data)
        FashionPresentationFactory(event=event, presenter=her.sheet_data)
        pose = Interaction.objects.filter(persona=mask).order_by("pk").first()
        PoseEndorsementFactory(
            endorser_sheet=bob.sheet_data, endorsee_sheet=her.sheet_data, interaction=pose
        )
        SceneEntryEndorsementFactory(
            endorser_sheet=bob.sheet_data, endorsee_sheet=her.sheet_data, scene=scene
        )
        StylePresentationEndorsementFactory(
            endorser_sheet=her.sheet_data, endorsee_sheet=bob.sheet_data, scene=scene
        )
        grant_achievement(AchievementFactory(name="<a first>"), [her.sheet_data])
        RecordedActFactory(
            character_sheet=bob.sheet_data,
            target_sheet=her.sheet_data,
            target_persona=mask,
            act_phrase="Struck",
            label="Struck Owl Mask",
        )

    @classmethod
    def _asker(cls) -> Asker:
        bob = ObjectDB.objects.get(pk=cls.bob_pk)
        account = cls.account_of(bob)
        persona = bob.sheet_data.primary_persona.pk
        scenes = list(Scene.objects.order_by("-location_id", "pk").values_list("pk", flat=True))
        scenes.sort(key=lambda pk: Scene.objects.get(pk=pk).location_id != cls.lantern_pk)
        items = list(ItemInstance.objects.values_list("pk", flat=True))
        own = ["character_id", "character", "observer", "viewer", "viewer_id", "actor", "a", "b"]
        own += ["character_sheet", "character_sheet_id", "sheet", "sheet_id", "sheet_pk"]
        hers = ["character_id", "character", "character_sheet", "character_sheet_id", "sheet"]
        hers += ["sheet_id", "sheet_pk", "target_id", "target", "object_id", "owner", "pk"]
        theirs: dict[str, list[Any]] = {name: [HER_NUMBER] for name in hers}
        theirs["pk"] = []
        for name in ("persona_id", "persona", "target_persona_id", "target_persona"):
            theirs[name] = [HER_FACE]
        theirs.update(
            a=[HER_NUMBER],
            account_id=[HER_ACCOUNT],
            tenure_id=[HER_TENURE],
            roster_entry=[HER_ENTRY],
            entry_id=[HER_ENTRY],
            search=[HER_NAME],
            q=[HER_NAME],
            name=[HER_NAME],
        )
        theirs["character"] = [HER_NUMBER, HER_NAME]
        for name in ("presenter", "about", "author", "subject_sheet", "other_character_sheet_id"):
            theirs[name] = [HER_NUMBER]
        theirs.update(subject=[HER_NUMBER], writer=[HER_NAME])
        for name in ("participant", "gm", "player"):
            theirs[name] = [HER_ACCOUNT]
        faces = ["persona_id", "persona", "target_persona_id", "target_persona"]
        seen: dict[str, list[Any]] = {name: [MASK_NUMBER, persona] for name in faces}
        seen.update(
            scene=scenes,
            scene_id=scenes,
            room=[cls.lantern_pk],
            room_id=[cls.lantern_pk],
            room_profile_id=[cls.lantern_pk],
            location=[cls.lantern_pk],
            target_kind=["personas", "items", "exits"],
            target_id=[MASK_NUMBER, *items],
            search=["Owl"],
            q=["Owl"],
            name=["Owl"],
        )
        face_rows = list(CombatParticipant.objects.values_list("pk", flat=True))
        poses = list(Interaction.objects.values_list("pk", flat=True))
        seen.update(
            conversation=[f"scene:{pk}" for pk in scenes],
            q=["Owl", "masked pose"],
            participant=face_rows,
            ally=face_rows,
            id=poses,
            area=list(PersonaHeat.objects.values_list("area_id", flat=True)),
        )
        return Asker(
            account=account,
            character_id=bob.pk,
            own={name: [bob.pk] for name in own}
            | {
                "viewer": [bob.pk, bob.sheet_data.roster_entry.pk],
                "account_id": [account.pk],
                "tenure_id": [bob.sheet_data.roster_entry.current_tenure.pk],
                "roster_entry": [bob.sheet_data.roster_entry.pk],
                "tenure": [bob.sheet_data.roster_entry.current_tenure.pk],
                "initiator_persona": [persona],
                "persona": [persona],
                "persona_id": [persona],
                "viewer_persona": [persona],
                "owner": [bob.sheet_data.roster_entry.current_tenure.pk],
                "difficulty": ["normal"],
                "item_instance": list(
                    ItemInstance.objects.filter(holder_character_sheet=bob.sheet_data).values_list(
                        "pk", flat=True
                    )
                ),
            },
            seen=seen,
            theirs=theirs,
        )

    @staticmethod
    def _marks() -> tuple[Marks, Marks]:
        """(what says it is her, what only the figure and her other face carry)."""
        hers = Marks(
            numbers={
                "her sheet number": HER_NUMBER,
                "her own face": HER_FACE,
                "her roster entry": HER_ENTRY,
                "her tenure": HER_TENURE,
                "her account": HER_ACCOUNT,
                "her player record": HER_PLAYER,
            },
            words={"her name": HER_NAME, "her username": HER_USERNAME},
        )
        figures = Marks(
            numbers={"the mask": MASK_NUMBER, "her wound": WOUND_NUMBER},
            words={
                "her other face": "Mara Vell",
                "a deed of her other face": "<other deed>",
                "the mask's name": "Owl Mask",
                "what the figure wears": "<owl brooch>",
                "what the figure said": "<masked pose>",
            },
        )
        return hers, figures

    def _read(self, sweep: Sweep, reply: Reply) -> tuple[dict[str, set[str]], _Doubt | None]:
        """The rows of ``reply`` that join the figure to her, and what is still in doubt.

        A request that named her may be answered about her, never about the figure: whatever
        her name or number brought up that nobody's would not. It is also answered as the same
        request about somebody elsewhere is. Any other request that says her name is in doubt
        until the server is asked what it said before there was a mask.
        """
        hers, figures = self._marks()
        named_her = frozenset(reply.sent) & HER_VALUES
        sought = figures if named_her else hers
        found = reply.rows_holding(sought)
        if named_her:
            joined = {}
            if found:
                without = sweep.ask_nobody(reply, named_her).rows_holding(sought)
                joined = {row: labels for row, labels in found.items() if row not in without}
            # A record number in the address belongs to one of the two, so only an address
            # made of what names them can be asked about the other.
            if not set(reply.combo) <= HER_VALUES:
                return joined, None
            twin = sweep.send(
                reply.route,
                tuple(INSTEAD.get(value, value) for value in reply.combo),
                {name: INSTEAD.get(value, value) for name, value in reply.query.items()},
            )
            if twin.status != reply.status:
                row = f"{reply.status} naming her, {twin.status} naming somebody elsewhere"
                joined[row] = {"answered differently"}
            return joined, None
        if not found:
            return {}, None
        # Asked now, while the mask is on: the same request with made-up values.
        without = None
        if reply.sent:
            without = set(sweep.ask_nobody(reply, frozenset(reply.sent)).rows_holding(sought))
        return {}, _Doubt(reply, found, without)

    def _before_the_mask(
        self, doubts: list[_Doubt], answered: dict[str, list[Reply]]
    ) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        """What the doubtful routes said about her while there was no mask and she was away.

        Asked of every address of theirs that answered. Kept twice: by route, and by address.
        """
        hers, _figures = self._marks()
        bob = ObjectDB.objects.get(pk=self.bob_pk)
        self._log_in(self, bob, ObjectDB.objects.get(pk=self.her_pk))
        sweep = Sweep(replace(self.asker, account=self.account_of(bob)))
        by_route: dict[str, set[str]] = {}
        by_url: dict[str, set[str]] = {}
        for pattern in {doubt.reply.route.pattern for doubt in doubts}:
            for reply in answered[pattern]:
                rows = set(sweep.send(reply.route, reply.combo, reply.query).rows_holding(hers))
                by_route.setdefault(pattern, set()).update(rows)
                by_url[reply.url] = rows
        return by_route, by_url

    def _everything_that_can_name_somebody_elsewhere(
        self, bob: ObjectDB, name: str, face: int, number: int
    ) -> dict[str, str]:
        """What Bob is answered when he names a person from the Lantern, request by request."""
        house = Organization.objects.get(name="<bob's house>")
        timber = MaterialCategory.objects.get(name="<timber>")
        job = MissionInstance.objects.get(
            participants__character_id=bob.pk, accepted_as_persona=None
        )
        rite = Ritual.objects.filter(participation_rule=ParticipationRule.BILATERAL).first()
        rite_for_many = RitualFactory(participation_rule=ParticipationRule.FORMATION)
        client = self.api(self.account_of(bob))
        header = {"HTTP_X_CHARACTER_ID": str(bob.pk)}
        said: dict[str, str] = {}

        def ask(key: str, request: Callable[[], str]) -> None:
            savepoint = transaction.savepoint()
            before = len(self.said(bob))
            try:
                answer = request()
            finally:
                heard = self.said(bob)[before:]
                transaction.savepoint_rollback(savepoint)
                transaction.savepoint_commit(savepoint)  # release it, or they nest
            text = f"{heard}|{answer}"
            for word, stands_for in ((name, "<them>"), (str(face), "<face>")):
                text = text.replace(word, stands_for)
            said[key] = text.replace(str(number), "<number>")

        def act(key: str, **kwargs: Any) -> str:
            result = self.web(bob, key, **kwargs).detail
            return f"{result.success} {result.message}"

        def post(url: str, body: dict[str, Any]) -> str:
            response = client.post(url, body, format="json", **header)
            if response.status_code < 300:
                return str(response.status_code)
            return f"{response.status_code} {response.content.decode()}"

        for key, kwargs in (
            ("org_invite", {"target_persona_id": face, "organization_id": house.pk}),
            ("org_promote", {"target_persona_id": face, "organization_id": house.pk}),
            ("invite_to_voyage", {"target_persona_id": face}),
            ("dreamwalk", {"target_persona_id": face}),
            ("dreamwalk", {"target": number}),
            ("charm_asset", {"target_persona_id": face}),
            ("death_kudos", {"target": number}),
            ("death_kudos", {"target_name": name}),
            ("will_reading", {"target_name": name}),
            (
                "grant_materials",
                {
                    "organization_id": house.pk,
                    "material_category_id": timber.pk,
                    "amount": 1,
                    "recipient_sheet_id": number,
                },
            ),
        ):
            ask(f"{key} {sorted(kwargs)}", lambda k=key, kw=kwargs: act(k, **kw))
        for line in (
            "@sheet {}",
            "travel {}",
            "network plant 1 about {} = a lie",
            "kudos death {}",
            "sheet/secrets {}",
            "mission invite {} to {job}",
            "ritual draft {rite} invite={}",
        ):
            typed = line.format(name, job=job.pk, rite=rite.name)
            ask(line, lambda t=typed: self.telnet(bob, t) and "")
        sessions = "/api/magic/rituals/sessions/"
        ask(
            "ritual by number",
            lambda: post(sessions, {"ritual_id": rite.pk, "invitee_ids": [number]}),
        )
        ask(
            "ritual by face",
            lambda: post(sessions, {"ritual_id": rite.pk, "invitee_persona_ids": [face]}),
        )

        def figure_and_face() -> str:
            body = {"ritual_id": rite_for_many.pk, "invitee_persona_ids": [MASK_NUMBER, face]}
            response = client.post(sessions, body, format="json", **header)
            listed = (row["character_name"] for row in response.json()["participants"])
            # Named alike before sorting, so her name and the other's sort in one place.
            invited = sorted("<them>" if row == name else row for row in listed)
            return f"{response.status_code} {invited}"

        ask("ritual by the figure and a face", figure_and_face)
        invite = f"/api/missions/journal/{job.pk}/invite/"
        ask("mission by number", lambda: post(invite, {"invitee_character_id": number}))
        ask("mission by face", lambda: post(invite, {"invitee_persona_id": face}))

        def treatments() -> str:
            url = f"/api/conditions/treatments/?target_persona_id={face}"
            response = client.get(url, **header)
            return f"{response.status_code} {response.json().get('candidates')}"

        ask("treatments", treatments)
        return said

    def test_naming_her_is_answered_as_naming_somebody_elsewhere(self) -> None:
        self._put_on_the_mask()
        bob = ObjectDB.objects.get(pk=self.bob_pk)
        house = OrganizationFactory(name="<bob's house>")
        OrganizationMembershipFactory(
            organization=house, persona=bob.sheet_data.primary_persona, rank__tier=1
        )
        MaterialCategoryFactory(name="<timber>")
        job = MissionInstanceFactory(accepted_as_persona=None)
        MissionParticipantFactory(instance=job, character=bob.sheet_data, is_contract_holder=True)
        hers = self._everything_that_can_name_somebody_elsewhere(
            bob, HER_NAME, HER_FACE, HER_NUMBER
        )
        theirs = self._everything_that_can_name_somebody_elsewhere(
            bob, ELSEWHERE_NAME, ELSEWHERE_FACE, ELSEWHERE_NUMBER
        )
        self.maxDiff = None
        self.assertEqual(hers, theirs)
        # A face named is the face the invitation is kept under.
        client = self.api(self.account_of(bob))
        rite = Ritual.objects.filter(participation_rule=ParticipationRule.BILATERAL).first()
        client.post(
            "/api/magic/rituals/sessions/",
            {"ritual_id": rite.pk, "invitee_ids": [HER_NUMBER]},
            format="json",
        )
        invited = RitualSessionParticipant.objects.filter(character_sheet_id=HER_NUMBER).latest(
            "pk"
        )
        self.assertEqual(invited.persona_id, HER_FACE)
        client.post(
            f"/api/missions/journal/{job.pk}/invite/",
            {"invitee_character_id": HER_NUMBER},
            format="json",
            HTTP_X_CHARACTER_ID=str(bob.pk),
        )
        self.assertEqual(MissionInvite.objects.get(instance=job).target_persona_id, HER_FACE)

    def test_no_reply_joins_the_figure_to_her(self) -> None:
        mask_off = transaction.savepoint()
        self._put_on_the_mask()
        _hers, figures = self._marks()
        self.asker = self._asker()
        sweep = Sweep(self.asker)
        routes = all_routes()
        leaks: dict[tuple[str, tuple[str, ...]], Hit] = {}
        statuses: dict[str, set[int]] = {
            route.pattern: set() for route in routes if route.takes_get
        }
        answered: dict[str, list[Reply]] = {}
        about_the_figure: set[str] = set()
        broken: dict[str, str] = {}
        doubts: list[_Doubt] = []
        owner_named: dict[str, str] = {}
        username = Marks(numbers={}, words={"her username": HER_USERNAME})

        def leaked(reply: Reply, rows: dict[str, set[str]]) -> None:
            for row, labels in rows.items():
                hit = Hit(reply.route.pattern, reply.url, tuple(sorted(labels)), row)
                leaks.setdefault((hit.route, hit.marks), hit)

        for reply in sweep.ask(routes):
            pattern = reply.route.pattern
            statuses[pattern].add(reply.status)
            if reply.status >= 500:
                broken.setdefault(pattern, f"{reply.url}: {reply.error}")
            if reply.answered:
                answered.setdefault(pattern, []).append(reply)
            if reply.rows_holding(figures):
                about_the_figure.add(pattern)
            if reply.rows_holding(username):
                owner_named.setdefault(pattern, reply.url)
            joined, doubt = self._read(sweep, reply)
            leaked(reply, joined)
            if doubt is not None:
                doubts.append(doubt)

        # Take the mask and the whole evening back, and ask again where there is a doubt.
        self.doCleanups()
        self._account_sessions.clear()
        transaction.savepoint_rollback(mask_off)
        _forget_everything()
        by_route, by_url = self._before_the_mask(doubts, answered)
        for doubt in doubts:
            leaked(doubt.reply, doubt.joins(by_route, by_url))
        _write_sweep_report(statuses, set(answered), about_the_figure, broken, leaks)

        self.assertEqual(
            [str(hit) for hit in leaks.values()], [], "\n\n".join(map(str, leaks.values()))
        )
        self.assertEqual(owner_named, {})
        # The sweep must not go quietly empty. It reaches 524 and 67 on SQLite now.
        self.assertGreater(len(answered), 450)
        self.assertGreater(len(about_the_figure), 50)


def _forget_everything() -> None:
    """Drop every row held in memory, so what was rolled back cannot be read from it."""
    for model in apps.get_models():
        if issubclass(model, SharedMemoryModel):
            model.flush_instance_cache(force=True)
    cache.clear()


def _write_sweep_report(
    statuses: dict[str, set[int]],
    answered: set[str],
    about_the_figure: set[str],
    broken: dict[str, str],
    leaks: dict[tuple[str, tuple[str, ...]], Hit],
) -> None:
    """Write what the sweep reached to the file ``ARX_SWEEP_REPORT`` names, if it is set."""
    path = os.environ.get("ARX_SWEEP_REPORT")
    if not path:
        return
    lines = [
        f"routes that take a GET: {sum(seen != {405} for seen in statuses.values())}",
        f"answered 2xx: {len(answered)}",
        f"carried something of the figure: {len(about_the_figure)}",
        f"broken (5xx): {len(broken)}",
        f"hits: {len(leaks)}",
        "",
        "== hits",
        *(str(hit) for hit in leaks.values()),
        "",
        "== broken",
        *(f"{pattern}\n    {error}" for pattern, error in broken.items()),
        "",
        "== never answered 2xx (statuses)",
        *(
            f"{sorted(seen)} {pattern}"
            for pattern, seen in statuses.items()
            if pattern not in answered
        ),
        "",
        "== carried something of the figure",
        *sorted(about_the_figure),
    ]
    Path(path).write_text("\n".join(lines) + "\n")
