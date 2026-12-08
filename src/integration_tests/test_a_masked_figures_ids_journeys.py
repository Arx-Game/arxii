"""A copied sheet id never reaches a figure showing another face (#5403).

Alice wears a mask in the Lantern beside Bob. Carol is across town. Bob has read Alice's
sheet number off her roster page. Anything he sends back naming that number is answered with
the same words as for somebody who is not there, so the number tells him nothing about the
mask. What he can click is the face in front of him, and that works.

Expected values come from the owner's ruling: "Why would we return the real character in the
API response though? ... Should only have that data returned if you're cleared to see it."
"""

from __future__ import annotations

from typing import Any
from unittest.mock import PropertyMock, patch

from django.test import tag

from actions.constants import CANNOT_SEE_THEM_MESSAGE, ActionBackend
from actions.errors import ActionDispatchError
from actions.factories import ConsequencePoolFactory
from actions.registry import get_action
from actions.target_resolution import character_for_web_ref
from actions.types import ActionRef
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from server.conf.inputfuncs import _resolve_registry_kwargs
from world.areas.services import get_room_profile
from world.combat.constants import OpponentTier
from world.combat.factories import CombatEncounterFactory
from world.combat.models import CombatOpponent, CombatParticipant
from world.currency.services import get_or_create_purse, transfer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
)
from world.magic.constants import ParticipationRule
from world.magic.factories import RitualFactory, TechniqueFactory
from world.relationships.factories import CharacterRelationshipFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import Persona
from world.scenes.services import record_persona_discovery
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

    def test_the_sheet_number_is_answered_like_somebody_who_is_not_there(self) -> None:
        refused = (False, CANNOT_SEE_THEM_MESSAGE)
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
                        self.assertEqual(
                            self.said_to_bob(key, **{spelling: number}, **extra), refused
                        )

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
            url = f"/api/items/{path}/?observer={self.bob.pk}"
            self.assertEqual(client.get(f"{url}&character={self.alice.pk}").json(), [])
        shown = client.get(
            f"/api/items/visible-worn/?observer={self.bob.pk}&persona={self.mask.pk}"
        ).json()
        self.assertEqual([row["id"] for row in shown], [worn.pk])
        observed = "/api/conditions/character/observed/"
        by_number = client.get(f"{observed}?target_id={self.alice.pk}", **header)
        self.assertEqual(by_number.status_code, 404)
        by_face = client.get(f"{observed}?target_persona_id={self.mask.pk}", **header)
        self.assertEqual(by_face.status_code, 200)
        not_worn = client.get(
            "/api/conditions/treatments/?target_persona_id="
            f"{self.alice.sheet_data.primary_persona.pk}",
            **header,
        )
        self.assertEqual(
            (not_worn.status_code, not_worn.json()), (404, {"detail": "Target persona not found."})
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
        by_number = self.said_to_bob("give", target=coin.game_object, recipient=self.alice.pk)
        self.assertEqual(by_number, (False, CANNOT_SEE_THEM_MESSAGE))
        said = self.said_to_bob("give", target=coin.game_object, recipient_persona_id=self.mask.pk)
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
        nobody = client.post(
            url, {"ritual_id": ritual.pk, "invitee_ids": [self.alice.pk + 999]}, format="json"
        )
        self.assertEqual(by_number.status_code, 400)
        self.assertEqual(by_number.json(), nobody.json())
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
        self.assertEqual(by_number, (False, "You cannot find that person in the dream."))

    def test_the_websocket_answers_it_like_a_number_nobody_has(self) -> None:
        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key="look")
        self.assertEqual(
            _resolve_registry_kwargs(ref, {"target_id": self.alice.pk}, self.bob),
            f"Object not found: target_id={self.alice.pk}.",
        )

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
        self.assertEqual(
            self.said_to_bob("whisper", target_persona_id=primary.pk, text="Psst."),
            (False, CANNOT_SEE_THEM_MESSAGE),
        )

    def test_somebody_who_has_seen_through_the_mask_may_use_the_number(self) -> None:
        record_persona_discovery(
            self.mask, self.alice.sheet_data.primary_persona, self.bob.sheet_data
        )
        self.assertTrue(self.said_to_bob("look", target=self.alice.pk)[0])

    def test_her_tethered_partner_may_use_the_number(self) -> None:
        self.assertFalse(self.said_to_bob("look", target=self.alice.pk)[0])
        CharacterRelationshipFactory(
            source=self.bob.sheet_data, target=self.alice.sheet_data, is_soul_tether=True
        )
        self.assertTrue(self.said_to_bob("look", target=self.alice.pk)[0])

    def test_the_scenes_gm_may_use_the_number_and_its_owner_may_not(self) -> None:
        scene = SceneFactory(location=get_room_profile(self.lantern), is_active=True)
        participation = SceneParticipationFactory(
            scene=scene, account=self.account_of(self.bob), is_owner=True
        )
        self.assertFalse(self.said_to_bob("look", target=self.alice.pk)[0])
        participation.is_gm = True
        participation.save(update_fields=["is_gm"])
        self.assertTrue(self.said_to_bob("look", target=self.alice.pk)[0])

    def test_asking_again_costs_nothing(self) -> None:
        for _ in range(2):
            self.assertIsNone(character_for_web_ref(self.bob, object_id=self.alice.pk))
        with self.assertNumQueries(0):
            self.assertIsNone(character_for_web_ref(self.bob, object_id=self.alice.pk))
            self.assertEqual(character_for_web_ref(self.bob, persona_id=self.mask.pk), self.alice)
