"""Two people who pay each other at the same moment both pay (one order for the locks).

A payment locks the purse it leaves and the purse it reaches. Two payments in opposite
directions, each with its first lock, would each wait for the other, and the database would
refuse one of them. These tests run two real payments on two PostgreSQL connections. The test
holds every purse until both payments stand in line, then lets go, so the order is the same on
each run.
"""

from __future__ import annotations

from collections.abc import Callable
import threading
import time

from django.db import connection, transaction
from django.test import TransactionTestCase, tag

from evennia_extensions.factories import ObjectDBFactory
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.currency.models import CharacterPurse, OrganizationTreasury
from world.currency.services import get_or_create_purse, get_or_create_treasury, transfer
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.market.models import MarketSquare, MarketStall, WareListing
from world.items.market.services import purchase_ware
from world.items.trade.models import TradeSession
from world.items.trade.services import execute_trade
from world.societies.factories import OrganizationFactory

START = 1000
#: How long the two payments get to stand in line, and then to finish.
PATIENCE_SECONDS = 20


@tag("postgres", "regression")
class TwoPaymentsAtOnceTests(TransactionTestCase):
    """Regression for two people who pay each other at the same moment."""

    def setUp(self) -> None:
        room = ObjectDBFactory(db_key="The Square", db_typeclass_path="typeclasses.rooms.Room")
        self.sheets = [CharacterSheetFactory() for _ in range(2)]
        for sheet in self.sheets:
            sheet.character.location = room
            transfer(amount=START, reason="a purse", to_purse=get_or_create_purse(sheet))
        self.sheets.sort(key=lambda sheet: get_or_create_purse(sheet).pk)
        self.treasury = get_or_create_treasury(OrganizationFactory())
        transfer(amount=START, reason="a treasury", to_treasury=self.treasury)

    def at_once(self, *payments: Callable[[], object]) -> None:
        """Run ``payments`` together, each in line for its first lock before either has one."""
        failures: list[BaseException] = []

        def pay(payment: Callable[[], object]) -> None:
            try:
                payment()
            except BaseException as exc:  # noqa: BLE001 - re-raised on the test thread
                failures.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=pay, args=(payment,)) for payment in payments]
        try:
            with transaction.atomic():
                list(CharacterPurse.objects.select_for_update().order_by("pk"))
                list(OrganizationTreasury.objects.select_for_update().order_by("pk"))
                for thread in threads:
                    thread.start()
                self._wait_until_in_line(len(threads))
        finally:
            for thread in threads:
                thread.join(timeout=PATIENCE_SECONDS)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        if failures:
            raise failures[0]

    def _wait_until_in_line(self, count: int) -> None:
        deadline = time.monotonic() + PATIENCE_SECONDS
        while time.monotonic() < deadline:
            with connection.cursor() as cursor:
                # A transaction reads one snapshot of pg_stat_activity until it drops it.
                cursor.execute("SELECT pg_stat_clear_snapshot()")
                cursor.execute(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
                if cursor.fetchone()[0] == count:
                    return
            time.sleep(0.02)
        self.fail("The payments never stood in line for a lock.")

    def coins(self) -> list[int]:
        """What the two hold, as the database has it."""
        return [
            CharacterPurse.objects.filter(character_sheet=sheet).values_list("balance").get()[0]
            for sheet in self.sheets
        ]

    @staticmethod
    def pays(payer: CharacterSheet, payee: CharacterSheet, amount: int) -> Callable[[], object]:
        return lambda: transfer(
            amount=amount,
            reason="a payment",
            from_purse=get_or_create_purse(payer),
            to_purse=get_or_create_purse(payee),
        )

    def sells(self, seller: CharacterSheet, buyer: CharacterSheet) -> Callable[[], object]:
        """``buyer`` buys a piece from ``seller``'s stall for 100, and the host takes 10."""
        square = MarketSquare.objects.create(name=f"Market {seller.pk}", area=AreaFactory())
        stall = MarketStall.objects.create(
            square=square,
            name=f"Stall {seller.pk}",
            owner_persona=seller.primary_persona,
            host_org=self.treasury.organization,
            cut_percent=10,
        )
        prop = ObjectDBFactory(db_key=f"Cup {seller.pk}", location=seller.character)
        listing = WareListing.objects.create(
            stall=stall,
            seller_persona=seller.primary_persona,
            item_instance=ItemInstanceFactory(
                template=ItemTemplateFactory(name=f"Cup {seller.pk}"),
                game_object=prop,
                holder_character_sheet=seller,
            ),
            price=100,
        )
        return lambda: purchase_ware(listing=listing, buyer=buyer.primary_persona)

    def test_two_people_pay_each_other(self) -> None:
        """Regression for two people who pay each other: the database refused one of them."""
        first, second = self.sheets
        self.at_once(self.pays(first, second, 30), self.pays(second, first, 5))
        self.assertEqual(self.coins(), [START - 25, START + 25])

    def test_a_member_pays_the_treasury_that_pays_them(self) -> None:
        """Regression for a gift to a treasury while the treasury pays the giver."""
        purse = get_or_create_purse(self.sheets[0])
        self.at_once(
            lambda: transfer(
                amount=30, reason="a gift", from_purse=purse, to_treasury=self.treasury
            ),
            lambda: transfer(
                amount=5, reason="a wage", from_treasury=self.treasury, to_purse=purse
            ),
        )
        self.assertEqual(self.coins(), [START - 25, START])

    def test_two_sellers_buy_from_each_other(self) -> None:
        """Regression for two sellers who buy from each other: one purchase was refused."""
        first, second = self.sheets
        self.at_once(self.sells(first, second), self.sells(second, first))
        self.assertEqual(self.coins(), [START - 10, START - 10])

    def test_a_trade_and_a_payment_between_the_same_two(self) -> None:
        """Regression for a trade with coin on both sides while one side also pays the other."""
        first, second = self.sheets
        session = TradeSession.objects.create(
            initiator_sheet=second,
            initiator_persona=second.primary_persona,
            counterparty_sheet=first,
            counterparty_persona=first.primary_persona,
            status=TradeSession.Status.ACTIVE,
            initiator_coppers=50,
            counterparty_coppers=20,
            initiator_confirmed=True,
            counterparty_confirmed=True,
        )
        self.at_once(lambda: execute_trade(session), self.pays(first, second, 7))
        self.assertEqual(self.coins(), [START + 23, START - 23])
