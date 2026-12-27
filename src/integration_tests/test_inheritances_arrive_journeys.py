"""Journeys through the other ways an item changes hands (#5775): an estate, a stolen thing
taken back, a gem pried out of a piece and the stones of a house's collection.

One evening in the Low Hall, varied per test. Marrow lies dead with a will: his Notched Sword
goes to Hobb and the rest to Ysmay. He wears a Plain Coat and carries a Satchel with a Ring in
it. Rook has the Silver Cup and the Red Cloak he stole from Ysmay. Ysmay heads House Coffers,
whose steward sends her to collect, and four stones wait at its mine.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import patch

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_handling_your_things_journeys import held_item, sheet_of, wearable
from typeclasses.objects import Object
from world.buildings.factories import (
    BuildingFactory,
    BuildingPermitDetailsFactory,
    DecorationKindFactory,
)
from world.buildings.handover_services import hand_over_building
from world.buildings.models import Building, BuildingPolish, PolishCategory, RoomDecoration
from world.buildings.services import place_decoration
from world.ceremonies.constants import CeremonyTypeKey
from world.ceremonies.factories import CeremonyTypeFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.consent.constants import ConsentMode
from world.consent.factories import SocialConsentCategoryFactory
from world.currency.models import OrgIncomeStream
from world.currency.services import get_or_create_economics, get_or_create_purse, transfer
from world.estates.constants import BequestKind, SettlementDoor, SettlementStatus
from world.estates.factories import BequestFactory, WillExecutorFactory, WillFactory
from world.estates.models import EstateSettlement, Will
from world.estates.services import open_settlement
from world.game_clock.task_registry import run_due_tasks
from world.items.constants import (
    BodyRegion,
    ClaimStatus,
    EquipmentLayer,
    OwnershipEventType,
    VaultTransitResolution,
)
from world.items.factories import (
    GemInstanceDetailsFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
)
from world.items.gems.models import Adornment, PendingRareFind
from world.items.gems.services import PryResult, adorn_item, pry_adornment
from world.items.models import EquippedItem, ItemInstance, OwnershipEvent, ReclamationClaim
from world.items.org_vault_models import VaultHolding, VaultTransit
from world.items.services.equip import equip_item
from world.locations.constants import LocationRole
from world.locations.models import LocationTenancy
from world.locations.services import grant_tenancy, set_primary_home
from world.messengers.factories import TransmissionMethodFactory
from world.npc_services.constants import OfferKind
from world.npc_services.factories import (
    FunctionaryFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
)
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.models import Organization
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.services import retire_character
from world.worship.factories import WorshipDeclarationFactory, WorshippedBeingFactory

if TYPE_CHECKING:
    from collections.abc import Iterator

    from rest_framework.response import Response

#: What she reads when an item she is owed cannot be brought to her.
OUT_OF_REACH = "That item is out of your reach for now. Your claim stays open."
#: What she reads when the item was hers again after the theft.
CAME_HOME = "That item already came back to you. The claim is settled."
CLAIMS = "/api/items/reclamation-claims/"
STONES = ("Garnet", "Jasper", "Opal", "Beryl")


def persona_of(character: ObjectDB):
    return sheet_of(character).primary_persona


def put_on(character: ObjectDB, item: ItemInstance) -> None:
    equip_item(
        character_sheet=sheet_of(character),
        item_instance=item,
        body_region=BodyRegion.TORSO,
        equipment_layer=EquipmentLayer.BASE,
    )


def put_inside(item: ItemInstance, container: ItemInstance) -> None:
    item.game_object.location = container.game_object
    item.contained_in = container
    item.save(update_fields=["contained_in"])


@contextmanager
def will_not_move(*items: ItemInstance) -> Iterator[None]:
    """The game objects of ``items`` refuse to move, as a typeclass hook may."""
    stuck = {item.game_object_id for item in items}

    def at_pre_move(self: Object, _destination: ObjectDB, **_kwargs: object) -> bool:
        return self.pk not in stuck

    with patch.object(Object, "at_pre_move", at_pre_move):
        yield


class WhatIsOwedArrives(JourneyCase):
    """The scenario of the module docstring, built once; the class holds keys only."""

    COIN = 120

    keys: dict[str, int]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        hall = cls.make_room("The Low Hall")
        profile = RoomProfileFactory(objectdb=hall)
        marrow, ysmay, hobb, rook = (
            cls.make_player(name, room=hall) for name in ("Marrow", "Ysmay", "Hobb", "Rook")
        )

        # Marrow's estate.
        sword = held_item(marrow, "Notched Sword")
        coat = wearable(marrow, "Plain Coat")
        put_on(marrow, coat)
        satchel = held_item(marrow, "Satchel", is_open=True, is_container=True)
        ring = held_item(marrow, "Ring")
        put_inside(ring, satchel)
        transfer(
            amount=cls.COIN,
            reason="journey seed",
            to_purse=get_or_create_purse(sheet_of(marrow)),
        )
        will = WillFactory(
            character_sheet=sheet_of(marrow), testament_text="My sword to Hobb, the rest to Ysmay."
        )
        BequestFactory(
            will=will,
            kind=BequestKind.SPECIFIC_ITEM,
            item=sword,
            recipient_persona=persona_of(hobb),
        )
        BequestFactory(will=will, kind=BequestKind.RESIDUARY, recipient_persona=persona_of(ysmay))
        WillExecutorFactory(will=will, persona=persona_of(hobb))
        CharacterVitalsFactory(character_sheet=sheet_of(marrow), life_state=CharacterLifeState.DEAD)
        open_settlement(sheet_of(marrow))
        CeremonyTypeFactory(key=CeremonyTypeKey.FUNERAL, name="Funeral")
        WorshipDeclarationFactory(
            character_sheet=sheet_of(hobb), public_being=WorshippedBeingFactory(name="The Shepherd")
        )

        # What Rook stole from Ysmay.
        cup = held_item(rook, "Silver Cup")
        cloak = wearable(rook, "Red Cloak")
        put_on(rook, cloak)
        for stolen in (cup, cloak):
            OwnershipEvent.objects.create(
                item_instance=stolen,
                event_type=OwnershipEventType.STOLEN,
                from_character_sheet=sheet_of(ysmay),
                to_character_sheet=sheet_of(rook),
            )

        # House Coffers, its steward, its bank and its mine.
        house = OrganizationFactory(name="House Coffers")
        OrganizationMembershipFactory(organization=house, persona=persona_of(ysmay), rank=1)
        OrganizationMembershipFactory(organization=house, persona=persona_of(hobb), rank=5)
        RoomFeatureInstanceFactory(
            room_profile=profile,
            feature_kind=RoomFeatureKindFactory(
                name="Bank Access", service_strategy=RoomFeatureServiceStrategy.BANK
            ),
            level=1,
        )
        steward = NPCRoleFactory(name="House Steward", faction_affiliation=house)
        FunctionaryFactory(role=steward, room=profile, name_override="Steward Pell")
        offer = NPCServiceOfferFactory(
            role=steward,
            kind=OfferKind.COLLECTION,
            label="Dispatch a collection",
            is_final=True,
            ap_cost=0,
        )
        CheckTypeFactory(name="Tax Collection")
        economics = get_or_create_economics(house)
        economics.graft_pct = 25  # three of the four stones come home
        economics.save(update_fields=["graft_pct"])
        mine = OrgIncomeStream.objects.create(
            organization=house, name="Gem Mine", kind="domain_tax", gross_amount=100
        )
        for name in STONES:
            PendingRareFind.objects.create(
                income_stream=mine,
                gem_instance=ItemInstanceFactory(template=ItemTemplateFactory(name=name)),
            )

        cls.keys = {
            "hall": hall.pk,
            "marrow": marrow.pk,
            "ysmay": ysmay.pk,
            "hobb": hobb.pk,
            "rook": rook.pk,
            "sword": sword.pk,
            "coat": coat.pk,
            "satchel": satchel.pk,
            "ring": ring.pk,
            "will": will.pk,
            "cup": cup.pk,
            "cloak": cloak.pk,
            "house": house.pk,
            "offer": offer.pk,
        }
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.marrow, self.ysmay, self.hobb, self.rook = (
            ObjectDB.objects.get(pk=self.keys[name]) for name in ("marrow", "ysmay", "hobb", "rook")
        )

    # -- the scenario, read fresh ---------------------------------------------

    def item(self, name: str) -> ItemInstance:
        return ItemInstance.objects.get(pk=self.keys[name])

    def pack(self, character: ObjectDB) -> list[str]:
        """What the inventory page lists for *character*, by name."""
        response = self.api(self.account_of(character)).get(
            f"/api/items/inventory/?character={character.pk}"
        )
        self.assertEqual(response.status_code, 200, response.data)
        return sorted(row["display_name"] for row in response.data["results"])

    def assertHeldBy(self, name: str, character: ObjectDB) -> None:  # noqa: N802
        self.assertEqual(self.item(name).holder_character_sheet_id, sheet_of(character).pk)

    def assertInheritedOnce(self, *names: str) -> None:  # noqa: N802
        for name in names:
            with self.subTest(item=name):
                events = OwnershipEvent.objects.filter(
                    item_instance_id=self.keys[name], event_type=OwnershipEventType.INHERITED
                )
                self.assertEqual(events.count(), 1)
                self.assertEqual(self.item(name).holding_event, events.get())

    # -- an estate ------------------------------------------------------------

    def read_the_will(self) -> None:
        result = self.web(self.hobb, "will_reading", target_name="Marrow")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("The will is read; the estate is settled.", result.detail.message)

    def assertEstateArrived(self, door: str) -> None:  # noqa: N802
        """Every item is with its heir, once, and nothing is left on the dead character."""
        settlement = EstateSettlement.objects.get(character_sheet_id=self.keys["marrow"])
        self.assertEqual(settlement.status, SettlementStatus.SETTLED)
        self.assertEqual(settlement.settled_via, door)
        self.assertEqual(self.pack(self.hobb), ["Notched Sword"])
        self.assertEqual(self.pack(self.ysmay), ["Plain Coat", "Satchel"])
        self.assertEqual(list(self.marrow.carried_items), [])
        self.assertFalse(EquippedItem.objects.filter(character=sheet_of(self.marrow)).exists())
        self.assertHeldBy("sword", self.hobb)
        for name in ("coat", "satchel", "ring"):
            self.assertHeldBy(name, self.ysmay)
        self.assertInheritedOnce("sword", "coat", "satchel", "ring")
        self.assertEqual(get_or_create_purse(sheet_of(self.ysmay)).balance, self.COIN)

    @tag("regression")
    def test_a_will_reading_puts_every_item_in_its_heirs_hands(self) -> None:
        """Regression for #5775. An inherited item stayed on the dead character."""
        self.assertEqual(
            sorted(item.display_name for item in self.marrow.carried_items),
            ["Notched Sword", "Plain Coat", "Satchel"],
        )
        self.read_the_will()
        self.assertEstateArrived(SettlementDoor.READING)

        # Each heir uses what came: the sword is dropped, the coat worn, the ring taken out.
        self.assertIn("Notched Sword", self.telnet(self.hobb, "inventory"))
        self.assertIn("You drop Notched Sword.", self.telnet(self.hobb, "drop Notched Sword"))
        self.assertEqual(self.pack(self.hobb), [])
        self.assertIn("You equip Plain Coat.", self.telnet(self.ysmay, "wear Plain Coat"))
        self.assertIn("You take Ring out.", self.telnet(self.ysmay, "get Ring from Satchel"))
        self.assertIn("You drop Ring.", self.telnet(self.ysmay, "drop Ring"))
        self.assertEqual(self.pack(self.ysmay), ["Plain Coat", "Satchel"])

    @tag("regression")
    def test_a_funeral_settles_for_a_retired_character_and_an_offline_heir(self) -> None:
        """Regression for #5775. An inherited item stayed on the dead character."""
        retire_character(sheet_of(self.marrow))
        self.ysmay.location = None
        self.assertIn("You open a funeral", self.telnet(self.hobb, "ceremony/funeral Marrow"))
        self.telnet(self.hobb, "ceremony/finish")
        self.assertEstateArrived(SettlementDoor.FUNERAL)

    @tag("regression")
    def test_the_hourly_sweep_settles_for_a_character_who_is_nowhere(self) -> None:
        """Regression for #5775. An inherited item stayed on the dead character."""
        self.marrow.location = None
        settlement = EstateSettlement.objects.get(character_sheet_id=self.keys["marrow"])
        settlement.deadline = timezone.now() - timedelta(hours=1)
        settlement.save(update_fields=["deadline"])
        self.assertIn("You are not carrying anything.", self.telnet(self.hobb, "inventory"))

        self.only_task("estates.auto_settle")
        self.assertEqual(run_due_tasks(), ["estates.auto_settle"])

        self.assertEstateArrived(SettlementDoor.AUTO)
        self.assertIn("Notched Sword", self.telnet(self.hobb, "inventory"))
        self.assertIn("Satchel", self.telnet(self.ysmay, "inventory"))
        # The hour is not over, so the next tick leaves the estates alone.
        self.assertEqual(run_due_tasks(), [])

    @tag("regression")
    def test_an_item_that_will_not_move_does_not_stop_the_estate(self) -> None:
        """Regression for #5775. The sword stays, staff can find it, and the rest arrives."""
        with (
            will_not_move(self.item("sword")),
            self.assertLogs("world.estates.services", level="ERROR") as logged,
        ):
            self.read_the_will()
        self.assertEqual(len(logged.records), 1)
        self.assertIn(f"item {self.keys['sword']} (Notched Sword)", logged.output[0])
        self.assertHeldBy("sword", self.marrow)
        self.assertFalse(
            OwnershipEvent.objects.filter(
                item_instance_id=self.keys["sword"], event_type=OwnershipEventType.INHERITED
            ).exists()
        )
        self.assertEqual(
            [item.display_name for item in self.marrow.carried_items], ["Notched Sword"]
        )
        self.assertEqual(self.pack(self.hobb), [])
        self.assertEqual(self.pack(self.ysmay), ["Plain Coat", "Satchel"])
        self.assertInheritedOnce("coat", "satchel", "ring")

    @tag("regression")
    def test_a_bequeathed_bag_goes_with_what_is_in_it(self) -> None:
        """Regression for #5775. The bag and the ring in it stayed on the dead character."""
        will = Will.objects.get(pk=self.keys["will"])
        coin = held_item(self.marrow, "Lucky Coin")
        put_inside(coin, self.item("satchel"))
        # The satchel is Hobb's by name. So is what it holds, but for the coin, Rook's by name.
        for item, heir in ((self.item("satchel"), self.hobb), (coin, self.rook)):
            BequestFactory(
                will=will,
                kind=BequestKind.SPECIFIC_ITEM,
                item=item,
                recipient_persona=persona_of(heir),
                order=item.pk,
            )
        self.read_the_will()
        self.assertEqual(self.pack(self.hobb), ["Notched Sword", "Satchel"])
        self.assertEqual(self.pack(self.rook), ["Lucky Coin", "Red Cloak", "Silver Cup"])
        self.assertEqual(self.pack(self.ysmay), ["Plain Coat"])
        self.assertInheritedOnce("satchel", "ring")
        self.assertHeldBy("ring", self.hobb)
        self.assertIn("You take Ring out.", self.telnet(self.hobb, "get Ring from Satchel"))

    @tag("regression")
    def test_a_bag_leaves_behind_what_is_not_the_heirs_to_have(self) -> None:
        """Regression for #5775. Found in review: a bag took along what was not Marrow's."""
        satchel, hall = self.item("satchel"), self.marrow.location
        satchel.game_object.location = hall  # it stands in the hall, still his
        whistle = held_item(self.rook, "Rook's Whistle")
        put_inside(whistle, satchel)
        self.rook.carried_items.invalidate()
        brooch = held_item(self.marrow, "Hot Brooch")
        put_inside(brooch, satchel)
        OwnershipEvent.objects.create(
            item_instance=brooch,
            event_type=OwnershipEventType.STOLEN,
            from_character_sheet=sheet_of(self.hobb),
            to_character_sheet=sheet_of(self.marrow),
        )
        self.read_the_will()
        self.assertEqual(self.pack(self.ysmay), ["Plain Coat", "Satchel"])
        self.assertHeldBy("ring", self.ysmay)
        # Ysmay takes no stolen goods, so the brooch is nobody's; the whistle is still Rook's.
        self.assertIsNone(brooch.holder_character_sheet)
        for left in (brooch, whistle):
            self.assertIsNone(left.contained_in)
            self.assertEqual(left.game_object.location, hall)
        self.assertIn("You pick up Rook's Whistle.", self.telnet(self.rook, "get Rook's Whistle"))

    @tag("regression")
    def test_a_house_counts_for_its_heir_and_no_more_for_the_dead(self) -> None:
        """Regression for an inherited house: neither the heir nor the dead owner was counted
        again. The house is worth 40 to an owner who lives in it. The lease of the dead owner
        still had a month to run."""
        house = BuildingFactory()
        BuildingPolish.objects.create(
            building=house, category=PolishCategory.objects.create(name="Splendor"), value=40
        )
        room = RoomProfileFactory(objectdb=self.make_room("The Long Room"), area=house.area)
        marrow, ysmay = persona_of(self.marrow), persona_of(self.ysmay)
        hand_over_building(house, marrow, notes="journey")
        lease = grant_tenancy(
            room_profile=room,
            tenant_persona=marrow,
            kind=LocationRole.TENANT,
            ends_at=timezone.now() + timedelta(days=30),
        )
        grant_tenancy(room_profile=room, tenant_persona=ysmay, kind=LocationRole.TENANT)
        for persona in (marrow, ysmay):
            set_primary_home(persona=persona, room=room.objectdb)
        worth = [persona.prestige_from_dwellings for persona in (marrow, ysmay)]
        self.assertEqual(worth, [40, 0])

        self.read_the_will()

        flush_cache()
        marrow, ysmay = persona_of(self.marrow), persona_of(self.ysmay)
        self.assertEqual(Building.objects.get(pk=house.pk).owner_persona, ysmay)
        worth = [persona.prestige_from_dwellings for persona in (marrow, ysmay)]
        self.assertEqual(worth, [0, 40])
        self.assertLessEqual(LocationTenancy.objects.get(pk=lease.pk).ends_at, timezone.now())

    def test_a_lent_coat_stays_on_the_heir_who_wears_it(self) -> None:
        """The hand-over leaves alone what the heir already has (#5775)."""
        coat = self.item("coat")
        coat.equipped_slots.all().delete()
        coat.game_object.location = self.ysmay
        self.ysmay.carried_items.invalidate()
        put_on(self.ysmay, coat)
        self.read_the_will()
        self.assertHeldBy("coat", self.ysmay)
        self.assertInheritedOnce("coat")
        self.assertEqual(
            list(
                EquippedItem.objects.filter(item_instance=coat).values_list("character", flat=True)
            ),
            [sheet_of(self.ysmay).pk],
        )

    def test_a_building_permit_is_inherited_without_an_object(self) -> None:
        """A permit is used from its own list and is in nobody's pack, an heir's either (#5775)."""
        permit = BuildingPermitDetailsFactory(
            item_instance__holder_character_sheet=sheet_of(self.marrow)
        ).item_instance
        self.read_the_will()
        self.assertEqual(permit.holder_character_sheet_id, sheet_of(self.ysmay).pk)
        self.assertIsNone(permit.game_object)
        self.assertEqual(self.pack(self.ysmay), ["Plain Coat", "Satchel"])

    # -- a stolen item taken back ---------------------------------------------

    def post(self, path: str, **data: object) -> Response:
        return self.api(self.account_of(self.ysmay)).post(f"{CLAIMS}{path}", data, format="json")

    def traced_claim(self, name: str) -> int:
        """Ysmay files her claim and follows the trail to its one hop, Rook."""
        filed = self.post("file/", item=self.keys[name])
        self.assertEqual(filed.status_code, 201, filed.data)
        self.assertEqual(filed.data["status_display"], "Open")
        advanced = self.post(f"{filed.data['id']}/advance/")
        self.assertTrue(advanced.data["claim"]["trace_complete"], advanced.data)
        return filed.data["id"]

    @tag("regression")
    def test_a_stolen_item_taken_back_leaves_the_thief(self) -> None:
        """Regression for #5775. A reclaimed item stayed with the thief."""
        for name in ("cup", "cloak"):  # carried, and worn
            response = self.post(f"{self.traced_claim(name)}/take-back/")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["status"], ClaimStatus.RECOVERED_TAKEN)
            self.assertEqual(response.data["status_display"], "Recovered (Taken Back)")
            self.assertHeldBy(name, self.ysmay)
        self.assertEqual(self.pack(self.rook), [])
        self.assertFalse(EquippedItem.objects.filter(character=sheet_of(self.rook)).exists())
        self.assertEqual(self.pack(self.ysmay), ["Red Cloak", "Silver Cup"])
        self.assertIn("You are not carrying anything.", self.telnet(self.rook, "inventory"))
        self.assertIn("You equip Red Cloak.", self.telnet(self.ysmay, "wear Red Cloak"))
        self.assertIn("You drop Silver Cup.", self.telnet(self.ysmay, "drop Silver Cup"))

    @tag("regression")
    def test_a_claim_ends_when_the_item_came_home(self) -> None:
        """Regression for #5775. Rook gave the cup back and Ysmay sold it to Hobb. The old claim
        took it from him."""
        SocialConsentCategoryFactory(
            key="receiving-stolen-goods", default_mode=ConsentMode.EVERYONE
        )
        claim_id = self.traced_claim("cup")
        self.assertIn("You give", self.telnet(self.rook, "give Silver Cup to Ysmay"))
        self.assertIn("You give", self.telnet(self.ysmay, "give Silver Cup to Hobb"))
        # She follows the rest of the trail, two hops, and takes it.
        first, _second = (self.post(f"{claim_id}/advance/") for _hop in range(2))
        refused = self.post(f"{claim_id}/take-back/")
        self.assertEqual(self.pack(self.hobb), ["Silver Cup"])
        self.assertHeldBy("cup", self.hobb)
        self.assertEqual((first.status_code, first.data["detail"]), (400, CAME_HOME))
        self.assertEqual(
            (refused.status_code, refused.data["detail"]), (400, "That claim is settled.")
        )
        self.assertEqual(ReclamationClaim.objects.get(pk=claim_id).status, ClaimStatus.RELEASED)

    @tag("regression")
    def test_a_claim_ends_when_the_item_came_home_through_the_vault(self) -> None:
        """Regression for #5775. Rook left the cup in the house vault, and Ysmay took it out and
        gave it to Hobb. The old claim took it from him."""
        SocialConsentCategoryFactory(
            key="receiving-stolen-goods", default_mode=ConsentMode.EVERYONE
        )
        house = Organization.objects.get(pk=self.keys["house"])
        OrganizationMembershipFactory(organization=house, persona=persona_of(self.rook), rank=5)
        claim_id = self.traced_claim("cup")
        for character, verb in ((self.rook, "vault_deposit"), (self.ysmay, "vault_withdraw")):
            moved = self.web(
                character, verb, organization_id=house.pk, item_instance_id=self.keys["cup"]
            )
            self.assertTrue(moved.detail.success, moved.detail.message)
        self.assertIn("You give", self.telnet(self.ysmay, "give Silver Cup to Hobb"))
        for step in ("advance/", "advance/", "take-back/"):
            refused = self.post(f"{claim_id}/{step}")
        self.assertHeldBy("cup", self.hobb)
        self.assertEqual(
            (refused.status_code, refused.data["detail"]), (400, "That claim is settled.")
        )
        self.assertEqual(ReclamationClaim.objects.get(pk=claim_id).status, ClaimStatus.RELEASED)

    @tag("regression")
    def test_a_reclaimed_bag_leaves_what_the_thief_keeps_in_it(self) -> None:
        """Regression for #5775. Rook's lockpick left with the bag he stole. Ysmay's comb, which
        was in it all along, goes home with the bag."""
        pouch = held_item(self.rook, "Pouch", is_open=True, is_container=True)
        OwnershipEvent.objects.create(
            item_instance=pouch,
            event_type=OwnershipEventType.STOLEN,
            from_character_sheet=sheet_of(self.ysmay),
            to_character_sheet=sheet_of(self.rook),
        )
        lockpick, comb = held_item(self.rook, "Lockpick"), held_item(self.ysmay, "Comb")
        put_inside(lockpick, pouch)
        put_inside(comb, pouch)
        self.ysmay.carried_items.invalidate()
        self.rook.carried_items.invalidate()
        self.keys = {**self.keys, "pouch": pouch.pk}
        response = self.post(f"{self.traced_claim('pouch')}/take-back/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.pack(self.ysmay), ["Pouch"])
        self.assertEqual(self.pack(self.rook), ["Lockpick", "Red Cloak", "Silver Cup"])
        self.assertEqual(lockpick.holder_character_sheet_id, sheet_of(self.rook).pk)
        self.assertIn("You take Comb out.", self.telnet(self.ysmay, "get Comb from Pouch"))

    def assertClaimStaysOpen(self, claim_id: int, refused: Response) -> None:  # noqa: N802
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.data["detail"], OUT_OF_REACH)
        self.assertEqual(ReclamationClaim.objects.get(pk=claim_id).status, ClaimStatus.OPEN)
        self.assertFalse(
            OwnershipEvent.objects.filter(event_type=OwnershipEventType.RECOVERED).exists()
        )

    @tag("regression")
    def test_an_item_in_a_house_vault_is_not_taken_back(self) -> None:
        """Regression for #5775. The claim closed and the item stayed in the vault."""
        house = Organization.objects.get(pk=self.keys["house"])
        OrganizationMembershipFactory(organization=house, persona=persona_of(self.rook), rank=5)
        claim_id = self.traced_claim("cup")
        stored = self.web(
            self.rook,
            "vault_deposit",
            organization_id=self.keys["house"],
            item_instance_id=self.keys["cup"],
        )
        self.assertTrue(stored.detail.success, stored.detail.message)
        self.assertClaimStaysOpen(claim_id, self.post(f"{claim_id}/take-back/"))
        self.assertTrue(VaultHolding.objects.filter(item_instance_id=self.keys["cup"]).exists())
        self.assertEqual(self.pack(self.ysmay), [])

    @tag("regression")
    def test_a_stolen_chair_set_in_a_room_is_taken_out_of_it(self) -> None:
        """Regression for #5775. The chair stayed in the room, and part of its furnishings."""
        chair = held_item(self.rook, "Carved Chair")
        OwnershipEvent.objects.create(
            item_instance=chair,
            event_type=OwnershipEventType.STOLEN,
            from_character_sheet=sheet_of(self.ysmay),
            to_character_sheet=sheet_of(self.rook),
        )
        self.keys = {**self.keys, "chair": chair.pk}
        claim_id = self.traced_claim("chair")
        place_decoration(
            room_profile=self.rook.location.room_profile,
            kind=DecorationKindFactory(crafted_item_template=chair.template),
            item_instance=chair,
            buyer_persona=persona_of(self.rook),
        )
        self.assertEqual(chair.game_object.location, self.rook.location)
        response = self.post(f"{claim_id}/take-back/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.pack(self.ysmay), ["Carved Chair"])
        self.assertFalse(RoomDecoration.objects.exists())

    @tag("regression")
    def test_an_item_in_a_letter_is_not_taken_back(self) -> None:
        """Regression for #5775. The claim closed and the item stayed with the letter."""
        TransmissionMethodFactory(name="Courier", ic_delay_minutes=60)
        claim_id = self.traced_claim("cup")
        self.assertIn(
            "Your missive to Hobb is on its way.",
            self.telnet(self.rook, "missive/send Hobb item=Silver Cup body=Keep this for me."),
        )
        self.assertClaimStaysOpen(claim_id, self.post(f"{claim_id}/take-back/"))
        self.assertIsNone(self.item("cup").holder_character_sheet)

    # -- a gem pried out of a piece -------------------------------------------

    def ruby_scepter(self) -> Adornment:
        """A Star Ruby set in a Scepter."""
        gem = ItemInstanceFactory(template=ItemTemplateFactory(name="Star Ruby", value=100))
        GemInstanceDetailsFactory(item_instance=gem)
        host = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Scepter", adornment_capacity=1), lore_value=0
        )
        return adorn_item(host_instance=host, gem_instance=gem)

    def pry(self, adornment: Adornment) -> PryResult:
        with force_check_outcome(CheckOutcomeFactory(name="Pried", success_level=2)):
            return pry_adornment(
                adornment=adornment,
                crafter_character=self.ysmay,
                crafter_character_sheet=sheet_of(self.ysmay),
                check_type=CheckTypeFactory(),
            )

    @tag("regression")
    def test_a_pried_gem_is_in_the_hands_that_pried_it(self) -> None:
        """Regression for #5775. A pried gem was in nobody's inventory."""
        result = self.pry(self.ruby_scepter())
        self.assertFalse(result.shattered)
        self.assertFalse(Adornment.objects.exists())
        self.assertEqual(self.pack(self.ysmay), ["Star Ruby"])
        self.assertIn("You drop Star Ruby.", self.telnet(self.ysmay, "drop Star Ruby"))

    # -- the stones of a collection -------------------------------------------

    def collect(self) -> None:
        self.telnet(self.ysmay, "hire Steward Pell")
        with force_check_outcome(CheckOutcomeFactory(name="Collected", success_level=1)):
            told = self.telnet(self.ysmay, f"hire offer {self.keys['offer']}")
        self.assertIn("The rounds went smoothly", told)

    def stones(self) -> list[ItemInstance]:
        """The stones Ysmay owes the vault."""
        return [
            transit.item_instance
            for transit in VaultTransit.objects.filter(resolved_at__isnull=True).order_by("pk")
        ]

    def deliver(self, **kwargs: object):
        return self.web(
            self.ysmay, "deliver_collection", organization_id=self.keys["house"], **kwargs
        ).detail

    @tag("regression")
    def test_collected_stones_are_carried_home_and_handed_in(self) -> None:
        """Regression for #5775. The stones were in nobody's inventory on the way home."""
        self.collect()
        stones = self.stones()
        names = sorted(stone.display_name for stone in stones)
        self.assertEqual(len(names), 3)
        self.assertEqual(self.pack(self.ysmay), names)
        self.assertIn(names[0], self.telnet(self.ysmay, "inventory"))
        objects = [stone.game_object_id for stone in stones]

        # One is dropped and picked up again on the way.
        self.assertIn(f"You drop {names[0]}.", self.telnet(self.ysmay, f"drop {names[0]}"))
        self.assertIn(f"You pick up {names[0]}.", self.telnet(self.ysmay, f"get {names[0]}"))

        result = self.deliver()
        self.assertTrue(result.success, result.message)
        self.assertIn("You deliver 3 item(s) to House Coffers's vault.", result.message)
        self.assertEqual(self.pack(self.ysmay), [])
        self.assertEqual(VaultHolding.objects.count(), 3)
        self.assertFalse(ObjectDB.objects.filter(pk__in=objects).exists())
        for stone in stones:
            self.assertIsNone(stone.holder_character_sheet)

    @tag("regression")
    def test_a_kept_stone_stays_in_her_hands(self) -> None:
        """Regression for #5775. The stones were in nobody's inventory on the way home."""
        SocialConsentCategoryFactory(key="embezzlement", default_mode=ConsentMode.ALLOWLIST)
        self.assertIn(
            "Ysmay", self.telnet(self.hobb, "consent whitelist add Ysmay to embezzlement")
        )
        self.collect()
        kept = self.stones()[0]
        result = self.deliver(keep_item_ids=[kept.pk])
        self.assertTrue(result.success, result.message)
        self.assertEqual(kept.vault_transit.resolution, VaultTransitResolution.KEPT)
        self.assertEqual(self.pack(self.ysmay), [kept.display_name])
        self.assertIn("You drop", self.telnet(self.ysmay, f"drop {kept.display_name}"))

    @tag("regression")
    def test_a_stone_given_away_is_not_taken_from_the_one_who_has_it(self) -> None:
        """Regression for #5775. A collected stone could not be given to anybody."""
        self.collect()
        given = self.stones()[0]
        name = given.display_name
        self.assertIn(name, self.telnet(self.ysmay, f"give {name} to Rook"))
        self.assertIn(name, self.pack(self.rook))
        result = self.deliver()
        self.assertFalse(result.success)
        self.assertIn("You must still be carrying all of the take", result.message)
        self.assertEqual(len(self.stones()), 3)
        self.assertEqual(given.holder_character_sheet_id, sheet_of(self.rook).pk)
        self.assertEqual(len(self.pack(self.ysmay)), 2)
