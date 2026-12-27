"""Journeys through a house's week of money and a member's own coin (#5697).

Ysmay heads House Ledgerly, which owes Blighton Bank. The week's income gathers in the pools,
the bank takes its interest from them first, her steward sends out the collector, and the
books on the web say where every copper went.

The figures are worked by hand from the docstrings of ``world.currency.services``. The loan of
100,000 at 50 basis points a month owes 500 a month and 125 a week. The house's 1,000 of land
tax is left with 875 in the pool. A clean collection lands it less graft of 10 percent (87),
so 788. The bank then takes 13 percent of the 875 off the principal (113), and half of the 675
left goes to the one member played this week (337).
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_coins_and_trades_journeys import give_coppers, held_item, purse_balance
from world.areas.factories import AreaFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.currency.constants import IncomeStreamKind
from world.currency.models import OrgIncomeStream, OrgObligation
from world.currency.services import extend_loan, record_contribution, run_weekly_economy
from world.items.constants import MaterialSourceKind
from world.items.factories import MaterialCategoryFactory
from world.items.gems.buckets import material_value
from world.items.materials_models import StreamMaterialPool
from world.items.models import ItemInstance
from world.npc_services.constants import OfferKind
from world.npc_services.factories import (
    FunctionaryFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
)
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.factories import HoldingMaterialSourceFactory
from world.societies.houses.models import HoldingKind
from world.societies.houses.services import add_holding, create_domain
from world.traits.factories import CheckOutcomeFactory


class AWeekOnTheHousesBooks(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Ledger Hall")
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.house = OrganizationFactory(name="House Ledgerly")
        self.bank = OrganizationFactory(name="Blighton Bank")
        for character, rank in ((self.ysmay, 1), (self.hobb, 4)):
            OrganizationMembershipFactory(
                persona=character.sheet_data.primary_persona, organization=self.house, rank=rank
            )
        for character, days_away in ((self.ysmay, 0), (self.hobb, 30)):
            account = self.account_of(character)
            account.last_login = timezone.now() - timedelta(days=days_away)
            account.save(update_fields=["last_login"])
        self.steward = NPCRoleFactory(name="Steward", faction_affiliation=self.house)
        FunctionaryFactory(
            role=self.steward,
            room=RoomProfileFactory(objectdb=self.hall),
            name_override="Old Marta",
        )
        self.rounds = NPCServiceOfferFactory(
            role=self.steward, kind=OfferKind.COLLECTION, label="Send out the collector"
        )
        CheckTypeFactory(name="Tax Collection")
        self.taxes = OrgIncomeStream.objects.create(
            organization=self.house,
            name="Land taxes",
            kind=IncomeStreamKind.DOMAIN_TAX,
            gross_amount=1_000,
        )
        extend_loan(creditor=self.bank, debtor=self.house, principal=100_000, fiat=True)

    def books(self, character) -> dict:
        client = self.api(self.account_of(character))
        response = client.get(f"/api/currency/org-books/{self.house.pk}/")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_the_books_follow_the_coin_from_pool_to_purse(self) -> None:
        OrgObligation.objects.create(
            from_organization=self.house,
            to_organization=OrganizationFactory(name="The Crown"),
            name="Crown taxes",
            percent=20,
        )
        run_weekly_economy()

        books = self.books(self.ysmay)
        self.assertEqual(books["balance"], 100_000)  # the loan; no income lands by itself
        self.assertEqual(books["uncollected_total"], 875)
        self.assertEqual(books["graft_pct"], 10)
        [taxes] = books["income_streams"]
        self.assertEqual((taxes["name"], taxes["uncollected_pool"]), ("Land taxes", 875))
        self.assertEqual(taxes["kind"], "Domain Tax")
        [debt] = books["debts"]
        self.assertEqual((debt["creditor"], debt["principal"]), ("Blighton Bank", 100_000))
        self.assertEqual((debt["arrears"], debt["in_default"]), (0, False))
        self.assertEqual(self.bank.treasury.balance, 125)  # the week's interest, from the pool
        [obligation] = books["obligations"]
        self.assertEqual((obligation["to_organization"], obligation["percent"]), ("The Crown", 20))

        self.telnet(self.ysmay, "hire Old Marta")
        with force_check_outcome(CheckOutcomeFactory(name="A clean run", success_level=1)):
            told = self.telnet(self.ysmay, f"hire offer {self.rounds.pk}")
        self.assertIn("7g 8s 8c banked after the usual leakage.", told)
        self.assertIn("1g 1s 3c went to the house's creditors.", told)
        self.assertIn("Allowances went out to 1 members.", told)
        self.assertEqual((purse_balance(self.ysmay), purse_balance(self.hobb)), (337, 0))
        purse = self.api(self.account_of(self.ysmay)).get(
            f"/api/currency/purse/{self.ysmay.sheet_data.pk}/"
        )
        self.assertEqual(purse.json()["balance"], 337)

        # No command or endpoint pays into a house treasury yet, so the coin is given directly.
        record_contribution(
            persona=self.ysmay.sheet_data.primary_persona,
            organization=self.house,
            amount=37,
            reason="war chest",
        )
        # Any member reads the same books, whatever their rank.
        books = self.books(self.hobb)
        self.assertEqual(books["uncollected_total"], 0)
        self.assertEqual(books["debts"][0]["principal"], 100_000 - 113)
        self.assertEqual(books["balance"], 100_000 + 788 - 113 - 337 + 37)
        [contribution] = books["contributions"]
        self.assertEqual(contribution["persona_name"], "Ysmay")
        self.assertEqual((contribution["amount"], contribution["reason"]), (37, "war chest"))
        self.assertEqual(
            [(row["direction"], row["amount"]) for row in books["ledger"]],
            [("in", 37), ("out", 337), ("out", 113), ("in", 788), ("in", 100_000)],
        )

    def test_the_books_name_who_can_be_summoned(self) -> None:
        """An enabled NPC role of the house or its creditor is the face a line can summon."""
        books = self.books(self.ysmay)
        self.assertEqual(books["steward_role_id"], self.steward.pk)
        self.assertIsNone(books["debts"][0]["summon_role_id"])

        lender = NPCRoleFactory(faction_affiliation=self.bank, is_active=False)
        self.assertIsNone(self.books(self.ysmay)["debts"][0]["summon_role_id"])
        lender.is_active = True
        lender.save(update_fields=["is_active"])
        self.steward.is_active = False
        self.steward.save(update_fields=["is_active"])
        books = self.books(self.ysmay)
        self.assertIsNone(books["steward_role_id"])
        self.assertEqual(books["debts"][0]["summon_role_id"], lender.pk)

    def test_only_a_holding_that_yields_materials_stores_them(self) -> None:
        domain = create_domain(area=AreaFactory(), name="Ironvale", owner_org=self.house)
        kind = HoldingKind.objects.create(
            name="Works", stream_kind=IncomeStreamKind.DOMAIN_TAX, base_gross=100
        )
        mine = add_holding(domain=domain, kind=kind, name="North Shaft")
        add_holding(domain=domain, kind=kind, name="South Fields")
        iron = MaterialCategoryFactory(name="Iron Ore")
        HoldingMaterialSourceFactory(
            holding=mine, material_category=iron, source_kind=MaterialSourceKind.BULK, quality=3
        )
        for _ in range(2):
            run_weekly_economy()
        # Bulk yield is flat: 100 a week for each point of quality, and the quality is 3.
        [pool] = StreamMaterialPool.objects.all()
        self.assertEqual((pool.income_stream, pool.material_category), (mine.income_stream, iron))
        self.assertEqual(pool.uncollected_value, 600)

        self.telnet(self.ysmay, "hire Old Marta")
        with force_check_outcome(CheckOutcomeFactory(name="A clean run", success_level=1)):
            told = self.telnet(self.ysmay, f"hire offer {self.rounds.pk}")
        self.assertIn("Raw materials went out to 1 members.", told)
        self.assertGreater(material_value(self.ysmay.sheet_data, iron), 0)


class CoinInAChest(JourneyCase):
    def test_loose_coins_go_into_a_chest_and_come_out_worth_the_same(self) -> None:
        room = self.make_room("The Strongroom")
        ysmay = self.make_player("Ysmay", room=room)
        give_coppers(ysmay, 1_000)
        chest = held_item(ysmay, "Oak Chest", is_container=True)
        self.telnet(ysmay, "withdraw coins 3g 5s")
        coins = ItemInstance.objects.get(currency_instrument__face_value=350)
        name = coins.game_object.key

        self.assertIn("into Oak Chest.", self.telnet(ysmay, f"put {name} in Oak Chest"))
        coins.refresh_from_db()
        self.assertEqual(coins.contained_in, chest)
        self.assertEqual(coins.game_object.location, chest.game_object)

        self.telnet(ysmay, f"get {name} from Oak Chest")
        coins.refresh_from_db()
        self.assertIsNone(coins.contained_in)
        self.assertEqual(coins.game_object.location, ysmay)
        self.assertIn("worth 3g 5s.", self.telnet(ysmay, f"deposit {name}"))
        self.assertEqual(purse_balance(ysmay), 1_000)
