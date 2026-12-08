"""A copied sheet id never reaches a figure showing another face (#5403).

Alice wears a mask in the Lantern beside Bob. Carol is across town. Bob has read Alice's
sheet number off her roster page. Anything he sends back naming that number is answered with
the same words as for somebody who is not there, so the number tells him nothing about the
mask. What he can click is the face in front of him, and that works.

Expected values come from the owner's ruling: "Why would we return the real character in the
API response though? ... Should only have that data returned if you're cleared to see it."
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from unittest.mock import PropertyMock, patch

from django.db import connection
from django.test import tag
from evennia.objects.models import ObjectDB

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
from world.ceremonies.factories import CeremonyHonoreeFactory
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.combat.constants import OpponentTier
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.combat.models import CombatOpponent, CombatParticipant
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import CapabilityTypeFactory, TreatmentTemplateFactory
from world.currency.services import get_or_create_purse, transfer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
)
from world.items.trade.models import TradeSession
from world.journals.factories import JournalEntryFactory
from world.magic.constants import ParticipationRule
from world.magic.factories import (
    PendingAlterationFactory,
    RitualFactory,
    RitualSessionParticipantFactory,
    TechniqueFactory,
)
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    PropertyFactory,
    TraitCapabilityDerivationFactory,
)
from world.mechanics.models import ObjectProperty
from world.relationships.factories import CharacterRelationshipFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import Persona
from world.scenes.persona_display import build_persona_display_map
from world.scenes.services import record_persona_discovery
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

    def test_two_masks_seen_to_be_one_figure_do_not_say_who_wears_them(self) -> None:
        refused = (False, CANNOT_SEE_THEM_MESSAGE)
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

        self.assertEqual(self.said_to_bob("look", target=self.alice.pk), refused)
        self.assertFalse(cleared())
        # Learning whose face the other mask was settles both.
        record_persona_discovery(fox, self.alice.sheet_data.primary_persona, self.bob.sheet_data)
        self.assertTrue(self.said_to_bob("look", target=self.alice.pk)[0])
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
        self.assertEqual(by_number, (False, "You cannot find that person in the dream."))

    def test_an_action_aimed_at_her_is_listed_and_sent_by_the_face(self) -> None:
        # Something on her that Bob's strength can work on, so an action is aimed at her.
        CheckSystemSetupFactory.create()
        oiled = PropertyFactory(name="<oiled>")
        ObjectProperty.objects.create(object=self.alice, property=oiled)
        force = CapabilityTypeFactory(name="<force>", innate_baseline=0)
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

    def test_a_number_for_someone_elsewhere_is_read_as_one_nobody_has(self) -> None:
        nobody = self.said_to_bob("death_kudos", target=self.alice.pk + 999)
        self.assertEqual(self.said_to_bob("death_kudos", target=self.alice.pk), nobody)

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


#: High and unlike any other row's key, so finding it anywhere in a reply means it is hers.
HER_NUMBER = 7_654_321


def _next_object_gets(number: int) -> None:
    """Move the key counter, so the next object made takes ``number``."""
    table = ObjectDB._meta.db_table
    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute(
                "SELECT setval(pg_get_serial_sequence(%s, 'id'), %s)", [table, number - 1]
            )
        else:
            cursor.execute(
                "UPDATE sqlite_sequence SET seq = %s WHERE name = %s", [number - 1, table]
            )


class AStrangersReadsCarryNoNumber(JourneyCase):
    """The pages Bob can open about the room hold the face and never the number under it."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.bob = self.make_player("Bob", room=self.lantern)
        _next_object_gets(HER_NUMBER)
        self.alice = self.make_player("Alice", room=self.lantern)
        self.assertEqual(self.alice.pk, HER_NUMBER)
        self.telnet(self.alice, "persona mask Owl Mask")
        self.mask = Persona.objects.get(character_sheet=self.alice.sheet_data, name="Owl Mask")
        self.scene = SceneFactory(location=get_room_profile(self.lantern))
        for character in (self.alice, self.bob):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(character))
        self.telnet(self.alice, "pose waves.")
        self.telnet(self.bob, "pose nods.")

    def test_no_reply_to_him_holds_her_number(self) -> None:
        fight = CombatEncounterFactory(room=self.lantern, scene=self.scene)
        CombatParticipantFactory(encounter=fight, character_sheet=self.alice.sheet_data)
        CombatOpponent.objects.create(
            encounter=fight,
            tier=OpponentTier.ELITE,
            name=self.mask.name,
            health=20,
            max_health=20,
            objectdb=self.alice,
        )
        self.assertTrue(self.web(self.bob, "propose_trade", target_persona_id=self.mask.pk))
        client = self.api(self.account_of(self.bob))
        ritual = RitualFactory(participation_rule=ParticipationRule.BILATERAL)
        drafted = client.post(
            "/api/magic/rituals/sessions/",
            {"ritual_id": ritual.pk, "invitee_persona_ids": [self.mask.pk]},
            format="json",
        )
        self.assertEqual(drafted.status_code, 201, drafted.content)
        actions = f"/api/actions/characters/{self.bob.pk}"
        header = {"HTTP_X_CHARACTER_ID": str(self.bob.pk)}
        for url in (
            f"/api/scenes/{self.scene.pk}/",
            f"/api/interactions/?scene={self.scene.pk}",
            f"/api/personas/?scene={self.scene.pk}",
            f"/api/combat/{fight.pk}/",
            f"{actions}/available/?page_size=500",
            f"{actions}/personas/{self.mask.pk}/menu/",
            "/api/items/trade-sessions/",
            f"/api/magic/rituals/sessions/{drafted.json()['id']}/",
            "/api/magic/rituals/sessions/",
            f"/api/characters/room/?observer={self.bob.pk}",
            f"/api/items/visible-worn/?observer={self.bob.pk}&persona={self.mask.pk}",
            f"/api/conditions/character/observed/?target_persona_id={self.mask.pk}",
        ):
            with self.subTest(url=url):
                response = client.get(url, **header)
                self.assertEqual(response.status_code, 200, response.content[:300])
                self.assertNotIn(str(HER_NUMBER), response.content.decode())
