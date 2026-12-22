"""The web client's payloads still reach the actions that read them (#5350).

Moving the commands onto the shared syntax renamed the keys some actions read. The web contract
did not change: each test here sends exactly the keys a ``.tsx`` file sends, through the
websocket's ``execute_action`` inputfunc (or the REST view the page calls), and asserts what the
player is told and what the rows hold. The comment above each test names the sender.

The tests live in one mixin so the same assertions run twice: once as journeys on PostgreSQL
(``WebPayloadContractJourneys``) and once on the SQLite fast tier
(``WebPayloadContractFastTests``), which the journey tier skips.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock
import uuid

from django.test import TestCase
from django.urls import reverse
from evennia.objects.models import ObjectDB
from rest_framework.test import APIClient

from commands import pending_actions
from evennia_extensions.factories import ObjectDBFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from integration_tests.test_conditions_journeys import ROLL_WELL, fresh_check_system, severity_of
from server.conf.inputfuncs import execute_action
from world.action_points.models import ActionPointPool
from world.areas.factories import AreaFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.constants import BreakFreeMode
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionTemplate
from world.consent.constants import ConsentMode
from world.consent.services import (
    add_social_consent_whitelist,
    set_social_consent_category_rule,
    set_social_consent_preference,
    theft_category,
)
from world.currency.services import get_or_create_purse, mint_loose_cache, transfer
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.items.constants import (
    BodyRegion,
    ContainerAccessPolicy,
    EquipmentLayer,
    OwnershipEventType,
)
from world.items.crafting.models import LabStationDetails
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory, TemplateSlotFactory
from world.items.market.models import FinishingPass, MarketSquare, MarketStall, WareListing
from world.items.models import EquippedItem, ItemInstance, Keepsake, OwnershipEvent
from world.items.services.equip import equip_item
from world.locations.factories import LocationOwnershipFactory
from world.magic.factories import ResonanceFactory
from world.mechanics.factories import ChallengeTemplateFactory, SituationTemplateFactory
from world.mechanics.models import ChallengeInstance, SituationInstance
from world.projects.models import Project
from world.room_features.constants import DefenseKind, RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.roster.models import RosterTenure
from world.scenes.action_models import SceneActionRequest
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.scenes.name_search import worn_persona
from world.scenes.services import create_mask
from world.societies.factories import (
    LegendEntryFactory,
    OrganizationFactory,
    OrganizationMembershipFactory,
)
from world.societies.models import LegendDeedStory, LegendSpread, StandingDeclaration
from world.societies.spread_services import SPREAD_TALE_ACTION_KEY
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


def socket_send(character: ObjectDB, action: str, **kwargs: Any) -> tuple[bool, str | None]:
    """What the page's ``executeAction(character, action, kwargs)`` does: the websocket
    ``execute_action`` inputfunc on the character's session. Returns the ``action_result``
    frame's ``success`` and ``message``."""
    session = MagicMock()
    session.puppet = character
    execute_action(session, action=action, kwargs=kwargs)
    ((_name, (_args, payload)),) = session.msg.call_args.kwargs.items()
    return payload["success"], payload["message"]


def rest_dispatch(character: ObjectDB, key: str, **kwargs: Any) -> dict[str, Any]:
    """What ``useDispatchPlayerAction`` does: ``POST /api/actions/characters/<id>/dispatch/``
    as the character's own account. Returns the reply's ``success`` and ``message``."""
    client = APIClient()
    client.force_authenticate(user=character.db_account)
    response = client.post(
        f"/api/actions/characters/{character.pk}/dispatch/",
        {"ref": {"backend": "registry", "registry_key": key}, "kwargs": kwargs},
        format="json",
    )
    assert response.status_code == 200, response.data
    return response.data


def junior_gm(character: ObjectDB) -> None:
    """``character``'s account holds a Junior GM profile."""
    GMProfileFactory(account=character.db_account, level=GMLevel.JUNIOR)


def held_item(
    character: ObjectDB,
    name: str,
    *,
    container: bool = False,
    slots: bool = False,
) -> ItemInstance:
    """An item in ``character``'s hands: an object in their inventory and a row they hold."""
    template = ItemTemplateFactory(
        name=name,
        size=1,
        is_container=container,
        supports_open_close=container,
        container_capacity=4 if container else 0,
        container_max_item_size=5 if container else 0,
    )
    if slots:
        for region in (BodyRegion.TORSO, BodyRegion.HEAD):
            TemplateSlotFactory(
                template=template, body_region=region, equipment_layer=EquipmentLayer.BASE
            )
    item = ItemInstanceFactory(
        template=template,
        game_object=ObjectDBFactory(
            db_key=name, location=character, db_typeclass_path="typeclasses.objects.Object"
        ),
        holder_character_sheet=character.sheet_data,
        is_open=True,
    )
    # A row made mid-test is read by the carried-items cache the shapes consult.
    character.carried_items.invalidate()
    return item


class WebPayloadContract:
    """Mixed into a ``JourneyCase`` and a plain ``TestCase``: one body, two tiers."""

    def setUp(self) -> None:
        super().setUp()
        self.room = JourneyCase.make_room("The Wardrobe Room")
        self.ysmay = JourneyCase.make_player("Ysmay", room=self.room)
        self.hobb = JourneyCase.make_player("Hobb", room=self.room)

    def test_wear_sends_the_items_object_number_as_target_id(self) -> None:
        """WardrobePage.tsx handleWear: ``equip`` with ``{target_id}``."""
        coat = held_item(self.ysmay, "Exact coat", slots=True)
        success, message = socket_send(self.ysmay, "equip", target_id=coat.game_object_id)
        self.assertTrue(success, message)
        self.assertTrue(EquippedItem.objects.filter(item_instance=coat).exists())

    def test_remove_sends_target_id(self) -> None:
        """WardrobePage.tsx handleRemove: ``unequip`` with ``{target_id}``."""
        coat = held_item(self.ysmay, "Worn coat", slots=True)
        equip_item(
            character_sheet=self.ysmay.sheet_data,
            item_instance=coat,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.assertTrue(EquippedItem.objects.filter(item_instance=coat).exists())
        success, message = socket_send(self.ysmay, "unequip", target_id=coat.game_object_id)
        self.assertTrue(success, message)
        self.assertFalse(EquippedItem.objects.filter(item_instance=coat).exists())

    def test_drop_sends_target_id(self) -> None:
        """WardrobePage.tsx handleDrop: ``drop`` with ``{target_id}``."""
        lamp = held_item(self.ysmay, "Brass lamp")
        success, message = socket_send(self.ysmay, "drop", target_id=lamp.game_object_id)
        self.assertTrue(success, message)
        lamp.game_object.refresh_from_db()
        self.assertEqual(lamp.game_object.location, self.room)

    def test_deposit_sends_target_id(self) -> None:
        """WardrobePage.tsx handleDeposit: ``deposit_coins`` with ``{target_id}``."""
        sheet = self.ysmay.sheet_data
        transfer(amount=500, reason="journey seed", to_purse=get_or_create_purse(sheet))
        cache = mint_loose_cache(
            amount=300, holder_sheet=sheet, from_purse=get_or_create_purse(sheet)
        )
        self.ysmay.carried_items.invalidate()
        success, message = socket_send(self.ysmay, "deposit_coins", target_id=cache.game_object_id)
        self.assertTrue(success, message)
        purse = get_or_create_purse(sheet)
        purse.refresh_from_db()
        self.assertEqual(purse.balance, 500)

    def test_put_in_sends_target_id_and_container_id(self) -> None:
        """WardrobePage.tsx handlePutInConfirm: ``put_in`` with ``{target_id, container_id}``."""
        pebble = held_item(self.ysmay, "Smooth pebble")
        bag = held_item(self.ysmay, "Leather bag", container=True)
        success, message = socket_send(
            self.ysmay,
            "put_in",
            target_id=pebble.game_object_id,
            container_id=bag.game_object_id,
        )
        self.assertTrue(success, message)
        pebble.refresh_from_db()
        self.assertEqual(pebble.contained_in_id, bag.pk)

    def test_give_sends_target_id_and_the_recipients_face(self) -> None:
        """WardrobePage.tsx handleGiveConfirm: ``give`` with the item's ``target_id`` and the
        recipient's ``recipient_persona_id``."""
        ring = held_item(self.ysmay, "Silver ring")
        face = worn_persona(self.hobb)
        success, message = socket_send(
            self.ysmay,
            "give",
            target_id=ring.game_object_id,
            recipient_persona_id=face.pk,
        )
        self.assertTrue(success, message)
        ring.refresh_from_db()
        self.assertEqual(ring.holder_character_sheet_id, self.hobb.sheet_data.pk)

    def test_give_to_a_row_with_no_face_sends_recipient_id(self) -> None:
        """CommandInput.tsx ``roomRowKwarg`` and WardrobePage.tsx: a recipient row with no
        persona is sent as ``{recipient_id}``, beside ``target_id``."""
        ring = held_item(self.ysmay, "Gold ring")
        success, message = socket_send(
            self.ysmay, "give", target_id=ring.game_object_id, recipient_id=self.hobb.pk
        )
        self.assertTrue(success, message)
        ring.refresh_from_db()
        self.assertEqual(ring.holder_character_sheet_id, self.hobb.sheet_data.pk)

    def test_container_policy_sends_target_id_and_policy(self) -> None:
        """WardrobePage.tsx handleSetContainerPolicy: ``{target_id, policy}``."""
        bag = held_item(self.ysmay, "Policy bag", container=True)
        success, message = socket_send(
            self.ysmay,
            "set_container_policy",
            target_id=bag.game_object_id,
            policy=ContainerAccessPolicy.OWNER_ONLY.value,
        )
        self.assertTrue(success, message)
        bag.refresh_from_db()
        self.assertEqual(bag.access_policy, ContainerAccessPolicy.OWNER_ONLY)

    def test_steal_sends_target_id(self) -> None:
        """ItemFocusView.tsx handleSteal: ``steal`` with ``{target_id: game_object_id}``."""

        def tenure_of(character: ObjectDB) -> RosterTenure:
            return RosterTenure.objects.get(
                roster_entry__character_sheet=character.sheet_data, end_date__isnull=True
            )

        preference = set_social_consent_preference(tenure_of(self.hobb), allow_social_actions=True)
        set_social_consent_category_rule(preference, theft_category(), ConsentMode.ALLOWLIST)
        add_social_consent_whitelist(tenure_of(self.hobb), tenure_of(self.ysmay), theft_category())
        candle = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Tallow candle"),
            game_object=ObjectDBFactory(
                db_key="Tallow candle",
                location=self.room,
                db_typeclass_path="typeclasses.objects.Object",
            ),
            holder_character_sheet=self.hobb.sheet_data,
        )
        success, message = socket_send(self.ysmay, "steal", target_id=candle.game_object_id)
        self.assertTrue(success, message)
        candle.refresh_from_db()
        self.assertEqual(candle.holder_character_sheet_id, self.ysmay.sheet_data.pk)
        self.assertTrue(
            OwnershipEvent.objects.filter(
                item_instance=candle, event_type=OwnershipEventType.STOLEN
            ).exists()
        )

    def test_gm_grant_item_sends_the_faces_name_and_the_templates_name(self) -> None:
        """GMAdjudicationPanel.tsx GrantItemTab: ``grant_item`` with
        ``{target_name, template_name}``."""
        junior_gm(self.ysmay)
        locket = ItemTemplateFactory(name="Silver Locket")
        reply = rest_dispatch(
            self.ysmay,
            "grant_item",
            target_name=worn_persona(self.hobb).name,
            template_name="Silver Locket",
        )
        self.assertTrue(reply["success"], reply["message"])
        self.assertEqual(reply["message"], "Granted 'Silver Locket' to Hobb.")
        self.assertTrue(
            ItemInstance.objects.filter(
                template=locket, holder_character_sheet=self.hobb.sheet_data
            ).exists()
        )

    def test_gm_place_situation_sends_situation_template_id(self) -> None:
        """GMAdjudicationPanel.tsx placeSituation: ``set_situation`` with
        ``{situation_template_id}``."""
        junior_gm(self.ysmay)
        water = SituationTemplateFactory(name="Rising Water")
        reply = rest_dispatch(self.ysmay, "set_situation", situation_template_id=water.pk)
        self.assertTrue(reply["success"], reply["message"])
        self.assertTrue(SituationInstance.objects.filter(template=water, location=self.room))

    def test_gm_place_challenge_sends_challenge_template_id_and_target_object_name(self) -> None:
        """GMAdjudicationPanel.tsx placeChallenge: ``place_challenge`` with
        ``{challenge_template_id, target_object_name, setback_reason}``."""
        ensure_level_ladder()
        junior_gm(self.ysmay)
        gate = ChallengeTemplateFactory(name="Barred Gate", severity_level=2)
        reply = rest_dispatch(
            self.ysmay,
            "place_challenge",
            challenge_template_id=gate.pk,
            target_object_name="the far gate",
            setback_reason="they braced it",
        )
        self.assertTrue(reply["success"], reply["message"])
        placed = ChallengeInstance.objects.get(template=gate)
        self.assertEqual(placed.target_object.db_key, "the far gate")
        self.assertEqual(placed.adjustment_reason, "they braced it")

    def test_break_free_sends_the_name_of_the_condition_clicked(self) -> None:
        """ConditionRow.tsx breakFree: ``break_free`` with ``{condition_name}``. The row
        clicked is the one fought, not the most severe condition she carries."""
        fresh_check_system()
        charm = ConditionCategoryFactory(name="Charm", alters_behavior=True)
        resolve = CheckTypeFactory(name="Resolve")

        def template(name: str) -> ConditionTemplate:
            return ConditionTemplateFactory(
                name=name,
                category=charm,
                break_free_mode=BreakFreeMode.SELF_INITIATED,
                break_free_check_type=resolve,
                break_free_difficulty_tenths=20,
            )

        honeyed = ConditionInstanceFactory(
            target=self.ysmay, condition=template("Honeyed Words"), severity=3
        )
        gloom = ConditionInstanceFactory(target=self.ysmay, condition=template("Gloom"), severity=2)
        with ROLL_WELL:
            reply = rest_dispatch(self.ysmay, "break_free", condition_name="Gloom")
        self.assertTrue(reply["success"], reply["message"])
        self.assertEqual(severity_of(gloom), 1)
        self.assertEqual(severity_of(honeyed), 3)

    # -- REST views the pages call: spread a tale and write a deed's story ---------------

    def _tale_world(self) -> tuple[Any, Any]:
        """A scene in the room both players are in, and a deed Ysmay's own face knows."""
        scene = SceneFactory(
            room=self.room,
            participants=[JourneyCase.account_of(self.ysmay), JourneyCase.account_of(self.hobb)],
        )
        deed = LegendEntryFactory(
            persona=self.ysmay.sheet_data.primary_persona,
            title="The Sinking of the Argent",
            base_value=50,
        )
        pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        pool.current = 200
        pool.save()
        pending_actions._LAST_ACTED.pop(self.ysmay.sheet_data.pk, None)
        return scene, deed

    def _post(self, character: ObjectDB, route: str, persona: Any, payload: dict[str, Any]) -> Any:
        client = APIClient()
        client.force_authenticate(user=character.db_account)
        return client.post(reverse(route, args=[persona.pk]), payload, format="json")

    def test_spread_sends_effort_level_and_pose_text(self) -> None:
        """SpreadTaleDialog.tsx submit: POST ``/api/personas/<id>/spread/`` with
        ``{scene, deed, pose_text, effort_level, specialization}``."""
        scene, deed = self._tale_world()
        face = self.ysmay.sheet_data.primary_persona
        with force_check_outcome(CheckOutcomeFactory(name="Told well", success_level=2)):
            response = self._post(
                self.ysmay,
                "persona-spread",
                face,
                {
                    "scene": scene.pk,
                    "deed": deed.pk,
                    "pose_text": "She sings of the Argent going down.",
                    "effort_level": "extreme",
                    "specialization": None,
                },
            )
        self.assertEqual(response.status_code, 200, response.data)
        request = SceneActionRequest.objects.get(scene=scene, action_key=SPREAD_TALE_ACTION_KEY)
        self.assertEqual(request.effort_level, "extreme")
        self.assertEqual(request.pose_text, "She sings of the Argent going down.")
        self.assertTrue(
            Interaction.objects.filter(scene=scene, content__icontains="Argent going down")
        )

    def test_spread_as_the_face_the_page_names_not_the_one_she_wears(self) -> None:
        """The same POST names its persona in the URL: she wears a mask, and the tale is told
        by the face the page chose."""
        scene, deed = self._tale_world()
        face = self.ysmay.sheet_data.primary_persona
        create_mask(self.ysmay.sheet_data, name="A Grey Hood")
        self.assertNotEqual(worn_persona(self.ysmay), face)
        with force_check_outcome(CheckOutcomeFactory(name="Told well", success_level=2)):
            response = self._post(
                self.ysmay, "persona-spread", face, {"scene": scene.pk, "deed": deed.pk}
            )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(LegendSpread.objects.get(legend_entry=deed).spreader_persona_id, face.pk)

    def test_spread_in_the_scene_the_page_names(self) -> None:
        """The same POST names its scene: the tale is told in that scene, not the room's."""
        _room_scene, deed = self._tale_world()
        other_room = JourneyCase.make_room("The Far Hall")
        far_scene = SceneFactory(room=other_room, participants=[JourneyCase.account_of(self.ysmay)])
        face = self.ysmay.sheet_data.primary_persona
        with force_check_outcome(CheckOutcomeFactory(name="Told well", success_level=2)):
            response = self._post(
                self.ysmay, "persona-spread", face, {"scene": far_scene.pk, "deed": deed.pk}
            )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(SceneActionRequest.objects.filter(scene=far_scene).exists())

    def test_deed_story_is_saved_under_the_persona_in_the_url(self) -> None:
        """AccountPage deed story save: POST ``/api/personas/<id>/deed-story/`` with
        ``{deed, text}``; she wears a mask and the account is saved under the face named."""
        _scene, deed = self._tale_world()
        face = self.ysmay.sheet_data.primary_persona
        create_mask(self.ysmay.sheet_data, name="A Grey Hood")
        response = self._post(
            self.ysmay, "persona-deed-story", face, {"deed": deed.pk, "text": "I sang of it."}
        )
        self.assertEqual(response.status_code, 201, response.data)
        story = LegendDeedStory.objects.get(deed=deed)
        self.assertEqual((story.author_id, story.text), (face.pk, "I sang of it."))

    # -- REST views that call an action for the page ---------------------------------------

    def _owner_of_the_room(self, room: ObjectDB | None = None) -> RoomProfile:
        """Ysmay holds standing over the room she stands in, or over ``room``."""
        profile, _ = RoomProfile.objects.get_or_create(objectdb=room or self.room)
        LocationOwnershipFactory(
            on_room=True,
            room_profile=profile,
            holder_persona=self.ysmay.sheet_data.primary_persona,
        )
        return profile

    def _rest_post(self, character: ObjectDB, path: str, payload: dict[str, Any]) -> Any:
        client = APIClient()
        client.force_authenticate(user=character.db_account)
        client.credentials(HTTP_X_CHARACTER_ID=str(character.pk))
        return client.post(path, payload, format="json")

    def test_lab_repair_sends_restore_points(self) -> None:
        """inventory/api.ts repairLabStation: POST ``/api/items/lab-stations/<id>/repair/``
        with ``{restore_points}``."""
        profile = self._owner_of_the_room()
        kind = RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.LAB)
        instance = RoomFeatureInstanceFactory(room_profile=profile, feature_kind=kind, level=2)
        station = LabStationDetails.objects.create(
            feature_instance=instance, durability=10, max_durability=40
        )
        transfer(
            amount=10_000,
            reason="journey seed",
            to_purse=get_or_create_purse(self.ysmay.sheet_data),
        )
        response = self._rest_post(
            self.ysmay,
            f"/api/items/lab-stations/{instance.pk}/repair/",
            {"restore_points": 5},
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["durability"], 15)
        self.assertEqual(LabStationDetails.objects.get(pk=station.pk).durability, 15)

    def test_lab_repair_works_from_another_room_where_she_has_standing(self) -> None:
        """The lab view repairs the station of the room it names, wherever she stands, as it
        did before the action read its room as an input; a room she holds no standing over
        is refused as before."""
        far = JourneyCase.make_room("The Far Workshop")
        other = JourneyCase.make_room("Someone Else's Workshop")
        stations = {}
        for room, own in ((far, True), (other, False)):
            if own:
                profile = self._owner_of_the_room(room)
            else:
                profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
            kind = RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.LAB)
            instance = RoomFeatureInstanceFactory(room_profile=profile, feature_kind=kind, level=2)
            LabStationDetails.objects.create(
                feature_instance=instance, durability=10, max_durability=40
            )
            stations[own] = instance
        transfer(
            amount=10_000,
            reason="journey seed",
            to_purse=get_or_create_purse(self.ysmay.sheet_data),
        )
        mine = self._rest_post(
            self.ysmay,
            f"/api/items/lab-stations/{stations[True].pk}/repair/",
            {"restore_points": 5},
        )
        self.assertEqual(mine.status_code, 200, mine.data)
        self.assertEqual(mine.data["durability"], 15)
        theirs = self._rest_post(
            self.ysmay,
            f"/api/items/lab-stations/{stations[False].pk}/repair/",
            {"restore_points": 5},
        )
        self.assertEqual(theirs.status_code, 400, theirs.data)
        self.assertEqual(
            LabStationDetails.objects.get(feature_instance=stations[False]).durability, 10
        )

    def test_defense_install_sends_the_kind_level_and_ward_reaction(self) -> None:
        """``POST /api/room-features/defenses/install/`` with ``{defense_kind, target_level,
        resonance_id, reaction_condition_id, reaction_damage_amount}``."""
        self._owner_of_the_room()
        resonance = ResonanceFactory()
        burn = ConditionTemplateFactory(is_negative=True)
        response = self._rest_post(
            self.ysmay,
            "/api/room-features/defenses/install/",
            {
                "defense_kind": "ROOM_WARD",
                "target_level": 2,
                "resonance_id": resonance.pk,
                "reaction_condition_id": burn.pk,
                "reaction_damage_amount": 3,
            },
        )
        self.assertEqual(response.status_code, 201, response.data)
        details = Project.objects.get(pk=response.data["project_id"]).defense_progression_details
        self.assertEqual(details.defense_kind, DefenseKind.ROOM_WARD)
        self.assertEqual(details.target_level, 2)
        self.assertEqual(details.resonance_id, resonance.pk)
        self.assertEqual(details.reaction_condition_id, burn.pk)
        self.assertEqual(details.reaction_damage_amount, 3)

    def test_defense_upgrade_sends_the_exit_bars_and_their_exit(self) -> None:
        """``POST /api/room-features/defenses/upgrade/`` with
        ``{defense_kind: EXIT_BARS, target_level, exit_id}``."""
        self._owner_of_the_room()
        exit_obj = ObjectDBFactory(
            db_key="north",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.room,
            destination=JourneyCase.make_room("The Far Room"),
        )
        response = self._rest_post(
            self.ysmay,
            "/api/room-features/defenses/upgrade/",
            {"defense_kind": "EXIT_BARS", "target_level": 1, "exit_id": exit_obj.pk},
        )
        self.assertEqual(response.status_code, 201, response.data)
        details = Project.objects.get(pk=response.data["project_id"]).defense_progression_details
        self.assertEqual(details.defense_kind, DefenseKind.EXIT_BARS)
        self.assertEqual(details.target_exit_profile.objectdb_id, exit_obj.pk)

    def test_whisper_to_a_row_with_no_persona_sends_target_id(self) -> None:
        """CommandInput.tsx whisper: ``roomRowKwarg(row, 'target')`` is ``{target_id}`` for a
        room row that carries no ``persona_id``, beside ``{text, client_request_id}``."""
        success, message = socket_send(
            self.ysmay,
            "whisper",
            text="Meet me at the gate.",
            target_id=self.hobb.pk,
            client_request_id=str(uuid.uuid4()),
        )
        self.assertTrue(success, message)
        self.assertTrue(
            Interaction.objects.filter(
                content__icontains="Meet me at the gate.",
                target_personas=worn_persona(self.hobb),
            ).exists()
        )

    # A browser tab left open across the deploy still sends the keys the page sent before the
    # commands moved onto the shared syntax. These are the keys of ``origin/main``'s frontend.

    def test_a_tab_from_before_keepsake_declare_sends_subject_kind(
        self,
    ) -> None:
        """inventory/api.ts ``declareKeepsake`` before the move: ``item_id``, ``subject_kind``,
        ``subject_label``, ``text``, ``shown_on_examine`` and ``treasured``."""
        rope = held_item(self.ysmay, "Old rope")
        success, message = socket_send(
            self.ysmay,
            "keepsake_declare",
            item_id=rope.pk,
            subject_kind="place",
            subject_label="The old mill",
            text="Tied to the mill door.",
            shown_on_examine=True,
            treasured=False,
        )
        self.assertTrue(success, message)
        keepsake = Keepsake.objects.get(item_instance=rope)
        self.assertEqual(keepsake.subject_kind, "place")
        self.assertTrue(keepsake.shown_on_examine)

    def test_a_tab_from_before_market_finish_ware_sends_item_name(self) -> None:
        """MarketPage.tsx before the move: ``market_finish_ware`` with ``finishing_pass_id``,
        ``item_name`` and ``description``."""
        stall = MarketStall.objects.create(
            square=MarketSquare.objects.create(name="Lantern Square", area=AreaFactory()),
            name="Ysmay's Bench",
        )
        ring = held_item(self.hobb, "Plain ring")
        listing = WareListing.objects.create(
            stall=stall,
            item_instance=ring,
            seller_persona=worn_persona(self.ysmay),
            price=40,
        )
        finishing_pass = FinishingPass.objects.create(
            listing=listing, buyer_persona=worn_persona(self.hobb)
        )
        success, message = socket_send(
            self.hobb,
            "market_finish_ware",
            finishing_pass_id=finishing_pass.pk,
            item_name="The Moth Ring",
            description="A ring stamped with a moth.",
        )
        self.assertTrue(success, message)
        ring.refresh_from_db()
        self.assertEqual(ring.custom_name, "The Moth Ring")

    def test_a_tab_from_before_look_sends_an_objects_number_as_target(self) -> None:
        """room-panel/ObjectsList.tsx before the move: ``look`` with ``{target: <object id>}``."""
        lamp = ObjectDBFactory(
            db_key="Brass lamp", location=self.room, db_typeclass_path="typeclasses.objects.Object"
        )
        success, message = socket_send(self.ysmay, "look", target=lamp.pk)
        self.assertTrue(success, message)
        self.assertIn("Brass lamp", message)

    def test_a_tab_from_before_challenge_sends_a_personas_number_as_target(self) -> None:
        """PersonaMenu.tsx handleChallenge before the move: ``challenge`` with
        ``{target: <persona id>}``."""
        success, message = socket_send(self.ysmay, "challenge", target=worn_persona(self.hobb).pk)
        self.assertTrue(success, message)
        self.assertIn("You issue a duel challenge to Hobb.", message)

    def test_a_tab_from_before_declare_standing_sends_a_personas_number_as_target(self) -> None:
        """DeclareStandingDialog.tsx before the move: ``declare_standing`` with
        ``{target: <persona id>, organization_id, direction, citation}``."""
        guild = OrganizationFactory()
        OrganizationMembershipFactory(organization=guild, persona=worn_persona(self.ysmay), rank=1)
        success, message = socket_send(
            self.ysmay,
            "declare_standing",
            target=worn_persona(self.hobb).pk,
            organization_id=guild.pk,
            direction="favor",
            citation="For tireless service to the guild.",
        )
        self.assertTrue(success, message)
        self.assertTrue(
            StandingDeclaration.objects.filter(
                organization=guild, target_persona=worn_persona(self.hobb)
            ).exists()
        )


class WebPayloadContractJourneys(WebPayloadContract, JourneyCase):
    """The web payloads on PostgreSQL, where the journeys run."""


class WebPayloadContractFastTests(WebPayloadContract, TestCase):
    """The same assertions on the SQLite fast tier."""
