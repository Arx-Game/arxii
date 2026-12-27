"""Journeys for the actions ledger (#3657, tranche 6): coins in hand and a trade
across the table. Each types what a player types or sends what the web client
sends, and asserts what the player was told and what the ledger holds."""

from __future__ import annotations

from unittest.mock import patch

from django.test import tag
from django.urls import reverse
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolFactory
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_check_outcome
from world.currency.models import CurrencyInstrumentDetails
from world.currency.services import get_or_create_purse, transfer
from world.items.constants import ContainerAccessPolicy
from world.items.crafting.models import CraftingRecipe
from world.items.factories import (
    CraftingMaterialRequirementFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    install_full_lab_station,
    wire_enchanting_crafting,
)
from world.items.models import ItemInstance, OwnershipEvent
from world.items.trade.exceptions import TradeNotReceptive
from world.items.trade.models import TradeSession
from world.items.trade.services import propose_trade
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.block_services import create_block
from world.scenes.models import BlockContactFlag
from world.scenes.services import create_mask, set_active_persona
from world.traits.factories import CharacterTraitValueFactory, CheckOutcomeFactory
from world.traits.models import Trait


def sheet_of(character):
    return character.sheet_data


def give_coppers(character, amount: int) -> None:
    transfer(
        amount=amount, reason="journey seed", to_purse=get_or_create_purse(sheet_of(character))
    )


def purse_balance(character) -> int:
    purse = get_or_create_purse(sheet_of(character))
    purse.refresh_from_db()
    return purse.balance


def held_item(character, name: str, **fields):
    """An item in *character*'s hands: a game object in their inventory and a row they hold.
    ``charges`` and ``quantity`` are the item's own, every other field its template's."""
    of_the_item = {key: fields.pop(key) for key in ("charges", "quantity") if key in fields}
    obj = ObjectDBFactory(db_key=name, location=character)
    return ItemInstanceFactory(
        template=ItemTemplateFactory(name=name, **fields),
        game_object=obj,
        holder_character_sheet=sheet_of(character),
        **of_the_item,
    )


def holder_of(item: ItemInstance):
    return ItemInstance.objects.filter(pk=item.pk).values_list("holder_character_sheet_id").get()[0]


class CoinsInHand(JourneyCase):
    """Ysmay turns purse money into coins she can carry, hand over, or lose."""

    def setUp(self) -> None:
        super().setUp()
        self.taproom = self.make_room("The Taproom")
        self.ysmay = self.make_player("Ysmay", room=self.taproom)
        self.hobb = self.make_player("Hobb", room=self.taproom)
        self.watch(self.hobb)

    def test_she_pulls_coin_from_her_purse_and_puts_it_back(self) -> None:
        give_coppers(self.ysmay, 1000)
        told = self.telnet(self.ysmay, "withdraw coins 3g 5s")
        self.assertIn("You withdraw 3g 5s in loose coins.", told)
        self.assertTold(self.hobb, "Ysmay withdraws 3g 5s in loose coins.")
        self.assertEqual(purse_balance(self.ysmay), 650)
        cache = ItemInstance.objects.get(holder_character_sheet=sheet_of(self.ysmay))
        self.assertEqual(cache.currency_instrument.face_value, 350)
        self.assertEqual(cache.game_object.location, self.ysmay)

        told = self.telnet(self.ysmay, f"deposit {cache.game_object.key}")
        self.assertIn("You deposit coins worth 3g 5s.", told)
        self.assertEqual(purse_balance(self.ysmay), 1000)
        self.assertFalse(CurrencyInstrumentDetails.objects.filter(pk=cache.pk).exists())

    def test_the_purse_and_the_coin_are_checked(self) -> None:
        give_coppers(self.ysmay, 10)
        usage = "withdraw coins <amount>"
        self.assertIn(usage, self.telnet(self.ysmay, "withdraw coins"))
        self.assertIn(
            "'amount' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "withdraw coins 0c"),
        )
        self.assertIn("Insufficient funds", self.telnet(self.ysmay, "withdraw coins 9g"))
        self.assertEqual(purse_balance(self.ysmay), 10)

        self.assertIn("deposit <target>", self.telnet(self.ysmay, "deposit"))
        held_item(self.ysmay, "Rock")
        self.assertIn("That isn't your coin.", self.telnet(self.ysmay, "deposit Rock"))
        self.assertEqual(purse_balance(self.ysmay), 10)

    def test_coins_change_hands_in_the_room(self) -> None:
        give_coppers(self.ysmay, 1000)
        told = self.telnet(self.ysmay, "give 2g 5s to Hobb")
        self.assertIn("You give Hobb 2g 5s.", told)
        self.assertTold(self.hobb, "Ysmay gives Hobb 2g 5s.")
        self.assertEqual(purse_balance(self.ysmay), 750)
        self.assertEqual(purse_balance(self.hobb), 250)

        self.assertIn("Insufficient funds", self.telnet(self.ysmay, "give 9g to Hobb"))
        usage = "give <amount> to <recipient>\ngive <item> to <recipient>"
        self.assertIn(usage, self.telnet(self.ysmay, "give"))
        self.assertIn(usage, self.telnet(self.ysmay, "give to Hobb"))
        self.assertEqual(purse_balance(self.ysmay), 750)

        # The web hands the action the recipient directly; the room is still checked.
        result = self.web(self.ysmay, "give_coins", recipient=self.hobb)
        self.assertFalse(result.detail.success)
        self.assertIn("'amount' must be a whole number of 1 or more.", result.detail.message)
        self.hobb.location = self.make_room("The Yard")
        result = self.web(self.ysmay, "give_coins", recipient=self.hobb, amount=100)
        self.assertFalse(result.detail.success)
        self.assertEqual("'Hobb' not found.", result.detail.message)
        self.assertEqual(purse_balance(self.ysmay), 750)

    def test_a_thief_takes_from_a_stranger_and_not_from_a_player(self) -> None:
        # Dorran is nobody's character: no player holds his tenure, so the ownership
        # gate is the only thing in the way, and steal is the verb that passes it.
        dorran = CharacterFactory(db_key="Dorran", location=self.taproom)
        CharacterSheetFactory(character=dorran)
        locket = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Silver Locket"),
            game_object=ObjectDBFactory(db_key="Silver Locket", location=self.taproom),
            holder_character_sheet=sheet_of(dorran),
        )
        told = self.telnet(self.ysmay, "steal Silver Locket")
        self.assertIn("You take Silver Locket.", told)
        self.assertTold(self.hobb, "Ysmay takes Silver Locket.")
        self.assertEqual(holder_of(locket), sheet_of(self.ysmay).pk)
        self.assertTrue(
            OwnershipEvent.objects.filter(item_instance=locket, event_type="stolen").exists()
        )

        # Hobb is a played character; his body-handling consent decides, and by default
        # it refuses.
        purse = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Leather Purse"),
            game_object=ObjectDBFactory(db_key="Leather Purse", location=self.taproom),
            holder_character_sheet=sheet_of(self.hobb),
        )
        told = self.telnet(self.ysmay, "steal Leather Purse")
        self.assertIn("You can't bring yourself to take that.", told)
        self.assertEqual(holder_of(purse), sheet_of(self.hobb).pk)
        self.assertIn("steal <target> from <container>", self.telnet(self.ysmay, "steal"))

    def test_she_decides_who_may_open_her_chest(self) -> None:
        chest = held_item(self.ysmay, "Chest", is_container=True)
        usage = "secure <target>=<open||friends||owner_only>"
        self.assertIn(usage, self.telnet(self.ysmay, "secure"))
        self.assertIn(usage, self.telnet(self.ysmay, "secure Chest"))
        self.assertIn(
            "'policy' must be one of: open, friends, owner_only.",
            self.telnet(self.ysmay, "secure Chest=bogus"),
        )

        told = self.telnet(self.ysmay, "secure Chest=owner_only")
        self.assertIn("You set Chest's access policy.", told)
        self.assertTold(self.hobb, "Ysmay sets Chest's access policy.")
        chest.refresh_from_db()
        self.assertEqual(chest.access_policy, ContainerAccessPolicy.OWNER_ONLY)

        # Hobb cannot reach a chest in her pack, and the action refuses him outright.
        result = self.web(
            self.hobb, "set_container_policy", target=chest.game_object, policy="open"
        )
        self.assertFalse(result.detail.success)
        self.assertIn("'Chest' not found.", result.detail.message)
        chest.refresh_from_db()
        self.assertEqual(chest.access_policy, ContainerAccessPolicy.OWNER_ONLY)


class OnTheMarketSteps(JourneyCase):
    """The situation both trade classes vary: Ysmay with a brooch and Hobb with a whistle and
    100 coppers, in one place. Built once for a class; each test reads its rows by key."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        steps = cls.make_room("The Market Steps")
        ysmay = cls.make_player("Ysmay", room=steps)
        hobb = cls.make_player("Hobb", room=steps)
        give_coppers(hobb, 100)
        cls.object_keys = {"steps": steps.pk, "ysmay": ysmay.pk, "hobb": hobb.pk}
        cls.item_keys = {
            "brooch": held_item(ysmay, "Moth Brooch").pk,
            "whistle": held_item(hobb, "Tin Whistle").pk,
        }
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        for name, pk in self.object_keys.items():
            setattr(self, name, ObjectDB.objects.get(pk=pk))
        for name, pk in self.item_keys.items():
            setattr(self, name, ItemInstance.objects.get(pk=pk))
        self.watch(self.ysmay, self.hobb)


class TradingAcrossTheTable(OnTheMarketSteps):
    """Ysmay and Hobb swap a brooch for a whistle; the trade has no telnet verb, the
    web client dispatches each step."""

    def propose(self):
        result = self.web(self.ysmay, "propose_trade", target=self.hobb.pk)
        self.assertTrue(result.detail.success, result.detail.message)
        return result.detail.data["session_id"]

    def test_a_trade_from_offer_to_handshake(self) -> None:
        session_id = self.propose()
        self.assertIn("offers to trade with", self.said(self.hobb))

        result = self.web(self.hobb, "accept_trade", session_id=session_id)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("trade offer", self.said(self.ysmay))

        for character, item in ((self.ysmay, self.brooch), (self.hobb, self.whistle)):
            result = self.web(
                character, "stage_trade_item", session_id=session_id, target=item.game_object.pk
            )
            self.assertTrue(result.detail.success, result.detail.message)

        result = self.web(self.ysmay, "confirm_trade", session_id=session_id)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn(
            "You have confirmed. The other side has not confirmed yet.", result.detail.message
        )
        self.assertFalse(result.detail.data["completed"])
        self.assertEqual(holder_of(self.brooch), sheet_of(self.ysmay).pk)

        result = self.web(self.hobb, "confirm_trade", session_id=session_id)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertTrue(result.detail.data["completed"])
        self.assertIn("complete a trade", self.said(self.ysmay))
        self.assertEqual(holder_of(self.brooch), sheet_of(self.hobb).pk)
        self.assertEqual(holder_of(self.whistle), sheet_of(self.ysmay).pk)
        self.assertEqual(
            TradeSession.objects.get(pk=session_id).status, TradeSession.Status.COMPLETED
        )

    def test_what_the_table_refuses(self) -> None:
        result = self.web(self.ysmay, "propose_trade")
        self.assertFalse(result.detail.success)
        self.assertIn("Propose a trade with whom?", result.detail.message)
        result = self.web(self.ysmay, "propose_trade", target=self.ysmay.pk)
        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, "That is not a valid target.")

        session_id = self.propose()
        result = self.web(self.ysmay, "propose_trade", target=self.hobb.pk)
        self.assertFalse(result.detail.success)
        self.assertIn("You already have an open trade with them.", result.detail.message)
        result = self.web(
            self.hobb, "stage_trade_item", session_id=session_id, target=self.whistle.game_object.pk
        )
        self.assertFalse(result.detail.success)
        self.assertIn("That trade is not open for staging right now.", result.detail.message)
        result = self.web(self.hobb, "accept_trade", session_id=999999)
        self.assertFalse(result.detail.success)
        self.assertIn("That trade no longer exists.", result.detail.message)

        tam = self.make_player("Tam", room=self.steps)
        result = self.web(tam, "accept_trade", session_id=session_id)
        self.assertFalse(result.detail.success)
        self.assertIn("You are not part of that trade.", result.detail.message)
        result = self.web(self.hobb, "accept_trade", session_id=session_id)
        self.assertTrue(result.detail.success, result.detail.message)

        staged = self.web(
            self.ysmay, "stage_trade_item", session_id=session_id, target=self.brooch.game_object.pk
        )
        result = self.web(self.hobb, "unstage_trade_item", stake_id=staged.detail.data["stake_id"])
        self.assertFalse(result.detail.success)
        self.assertIn("You can only unstage your own items.", result.detail.message)
        result = self.web(self.hobb, "unstage_trade_item", stake_id=999999)
        self.assertFalse(result.detail.success)
        self.assertIn("That item is not on the table.", result.detail.message)

        give_coppers(self.ysmay, 10)
        result = self.web(self.ysmay, "set_trade_coin", session_id=session_id, amount=100)
        self.assertFalse(result.detail.success)
        self.assertIn("You don't have that much coin.", result.detail.message)
        result = self.web(self.ysmay, "set_trade_coin", session_id=session_id)
        self.assertFalse(result.detail.success)
        self.assertIn("Offer how much coin?", result.detail.message)

        result = self.web(self.hobb, "cancel_trade", session_id=session_id)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("calls off the trade", self.said(self.ysmay))
        self.assertEqual(
            TradeSession.objects.get(pk=session_id).status, TradeSession.Status.CANCELLED
        )
        result = self.web(self.ysmay, "confirm_trade", session_id=session_id)
        self.assertFalse(result.detail.success)
        self.assertIn("That trade is not open for staging right now.", result.detail.message)
        self.assertEqual(holder_of(self.brooch), sheet_of(self.ysmay).pk)


TRADE_FRAME = "trade_state"


@tag("regression")
class BothPagesFollowTheTrade(OnTheMarketSteps):
    """What the two browsers are given: the menu's Trade, the news of a proposal, and word of
    every change, so that neither page needs a reload."""

    def face_of(self, character):
        return character.sheet_data.primary_persona

    def client_of(self, character):
        client = self.api(self.account_of(character))
        client.credentials(HTTP_X_CHARACTER_ID=str(character.pk))
        return client

    def trade_row(self, viewer, face) -> dict | None:
        """The Trade entry of the menu ``viewer`` opens on ``face``, or None when it has none."""
        url = reverse("actions:persona-menu", args=[viewer.pk, face.pk])
        response = self.client_of(viewer).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        rows = [row for row in response.json()["items"] if row["key"] == "propose_trade"]
        return rows[0] if rows else None

    def frames(self, character) -> list[dict]:
        """The trade frames pushed to one character's browser since the last call."""
        calls = self.mailbox(character).calls
        sent = [kwargs for _args, kwargs in calls if TRADE_FRAME in kwargs]
        # Each keyword is a frame of its own on the wire, so the call holds this one alone.
        self.assertEqual([set(kwargs) for kwargs in sent], [{TRADE_FRAME}] * len(sent))
        frames = [kwargs[TRADE_FRAME] for kwargs in sent]
        calls.clear()
        # The payload sits in the kwargs slot the client reads.
        self.assertEqual([args for args, _payload in frames], [()] * len(frames))
        return [payload for _args, payload in frames]

    def act(self, character, key: str, **kwargs):
        """One step as the browser sends it, committed; the frames must wait for the commit."""
        self.frames(self.ysmay)
        self.frames(self.hobb)
        with self.captureOnCommitCallbacks(execute=False) as pending:
            detail = self.web(character, key, **kwargs).detail
        self.assertEqual((self.frames(self.ysmay), self.frames(self.hobb)), ([], []))
        for callback in pending:
            callback()
        return detail

    def both_hear(self, session_id: int, status: str) -> None:
        word = {"session_id": session_id, "status": status, "offered_by": ""}
        self.assertEqual(self.frames(self.ysmay), [word])
        self.assertEqual(self.frames(self.hobb), [word])

    def shown_to(self, character) -> list[dict]:
        """The open trades the page of ``character`` reads, after a reload too."""
        response = self.client_of(character).get(
            "/api/items/trade-sessions/?status=proposed&status=active"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def opened(self) -> int:
        detail = self.act(self.ysmay, "propose_trade", target_persona_id=self.face_of(self.hobb).pk)
        self.assertTrue(detail.success, detail.message)
        session_id = detail.data["session_id"]
        detail = self.act(self.hobb, "accept_trade", session_id=session_id)
        self.assertTrue(detail.success, detail.message)
        self.both_hear(session_id, "active")
        return session_id

    def test_the_menu_offers_what_the_action_would_take(self) -> None:
        """Regression for #5758. The menu on a name in the room offers a trade; one that
        would be refused shows the refusal, and somebody elsewhere has no entry."""
        hobbs_face = self.face_of(self.hobb)
        row = self.trade_row(self.ysmay, hobbs_face)
        self.assertIsNotNone(row)
        self.assertEqual((row["label"], row["available"], row["reason"]), ("Trade", True, ""))

        self.act(self.ysmay, "propose_trade", target_persona_id=hobbs_face.pk)
        refused = self.act(self.ysmay, "propose_trade", target_persona_id=hobbs_face.pk)
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "You already have an open trade with them.")
        for viewer, face in ((self.ysmay, hobbs_face), (self.hobb, self.face_of(self.ysmay))):
            row = self.trade_row(viewer, face)
            self.assertEqual((row["available"], row["reason"]), (False, refused.message))

        self.hobb.location = self.make_room("The Yard")
        self.assertIsNone(self.trade_row(self.ysmay, hobbs_face))

    def test_the_other_player_is_told_and_may_decline(self) -> None:
        """Regression for #5758. Hobb's page hears of the proposal and who made it; Ysmay's
        hears that it stands. Hobb may say no before the trade opens."""
        detail = self.act(self.ysmay, "propose_trade", target_persona_id=self.face_of(self.hobb).pk)
        session_id = detail.data["session_id"]
        self.assertEqual(
            self.frames(self.hobb),
            [{"session_id": session_id, "status": "proposed", "offered_by": "Ysmay"}],
        )
        self.assertEqual(
            self.frames(self.ysmay),
            [{"session_id": session_id, "status": "proposed", "offered_by": ""}],
        )
        for viewer, partner in ((self.ysmay, self.hobb), (self.hobb, self.ysmay)):
            (row,) = self.shown_to(viewer)
            self.assertEqual(row["id"], session_id)
            self.assertEqual(row["partner_persona_id"], self.face_of(partner).pk)

        self.assertTrue(self.act(self.hobb, "cancel_trade", session_id=session_id).success)
        self.both_hear(session_id, "cancelled")
        self.assertEqual((self.shown_to(self.ysmay), self.shown_to(self.hobb)), ([], []))

    def test_each_change_is_sent_to_both(self) -> None:
        """Regression for #5758. An item or coins put in or taken out, a confirmation and the
        swap each reach both pages, once each."""
        session_id = self.opened()
        self.assertEqual(self.shown_to(self.hobb)[0]["item_stakes"], [])
        staged = self.act(
            self.ysmay, "stage_trade_item", session_id=session_id, target=self.brooch.game_object.pk
        )
        self.both_hear(session_id, "active")
        self.act(self.hobb, "set_trade_coin", session_id=session_id, amount=40)
        self.both_hear(session_id, "active")
        self.act(self.ysmay, "confirm_trade", session_id=session_id)
        self.both_hear(session_id, "active")
        (row,) = self.shown_to(self.hobb)
        self.assertEqual(
            (row["initiator_confirmed"], row["counterparty_coppers"], len(row["item_stakes"])),
            (True, 40, 1),
        )

        # Hobb takes some coin back, which takes Ysmay's confirmation back.
        self.act(self.hobb, "set_trade_coin", session_id=session_id, amount=30)
        self.both_hear(session_id, "active")
        self.assertFalse(self.shown_to(self.ysmay)[0]["initiator_confirmed"])
        self.act(self.ysmay, "unstage_trade_item", stake_id=staged.data["stake_id"])
        self.both_hear(session_id, "active")
        self.assertEqual(self.shown_to(self.hobb)[0]["item_stakes"], [])

        self.act(self.ysmay, "confirm_trade", session_id=session_id)
        self.both_hear(session_id, "active")
        self.act(self.hobb, "confirm_trade", session_id=session_id)
        self.both_hear(session_id, "completed")
        self.assertEqual((purse_balance(self.ysmay), purse_balance(self.hobb)), (30, 70))
        self.assertEqual((self.shown_to(self.ysmay), self.shown_to(self.hobb)), ([], []))

    def test_a_trade_waits_when_one_of_them_walks_away(self) -> None:
        """Regression for #5758. The trade stays open when Hobb leaves the room. A swap tried
        then is refused, nothing moves, and both pages hear that the confirmations are gone."""
        session_id = self.opened()
        self.act(
            self.ysmay, "stage_trade_item", session_id=session_id, target=self.brooch.game_object.pk
        )
        self.act(self.ysmay, "confirm_trade", session_id=session_id)
        self.hobb.location = self.make_room("The Yard")
        detail = self.act(self.hobb, "confirm_trade", session_id=session_id)
        self.assertFalse(detail.success)
        self.assertEqual(detail.message, "They are not here to receive it.")
        self.both_hear(session_id, "active")
        (row,) = self.shown_to(self.ysmay)
        self.assertEqual((row["initiator_confirmed"], row["counterparty_confirmed"]), (False,) * 2)
        self.assertEqual(holder_of(self.brooch), sheet_of(self.ysmay).pk)

        self.hobb.location = self.steps
        for character in (self.ysmay, self.hobb):
            self.assertTrue(self.act(character, "confirm_trade", session_id=session_id).success)
        self.assertEqual(holder_of(self.brooch), sheet_of(self.hobb).pk)

    def test_a_swap_refused_for_want_of_coin_can_be_tried_again(self) -> None:
        """Regression for #5758. Hobb spends what he offered before the swap. It is refused,
        both still hold and read what they had, and the same trade goes through once he has
        the coin."""
        give_coppers(self.ysmay, 100)
        session_id = self.opened()
        self.act(
            self.ysmay, "stage_trade_item", session_id=session_id, target=self.brooch.game_object.pk
        )
        self.act(self.ysmay, "set_trade_coin", session_id=session_id, amount=20)
        self.act(self.hobb, "set_trade_coin", session_id=session_id, amount=90)
        hobbs_purse = get_or_create_purse(sheet_of(self.hobb))
        transfer(amount=100, reason="journey: spent", from_purse=hobbs_purse)
        self.act(self.ysmay, "confirm_trade", session_id=session_id)
        refused = self.act(self.hobb, "confirm_trade", session_id=session_id)
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "Hobb can't pay the coin they offered.")
        self.both_hear(session_id, "active")
        # What the running server holds, not only the rows: the pages read these.
        self.assertEqual(self.brooch.holder_character_sheet_id, sheet_of(self.ysmay).pk)
        for character, coppers in ((self.ysmay, 100), (self.hobb, 0)):
            purse = self.client_of(character).get(f"/api/currency/purse/{character.pk}/").json()
            self.assertEqual(purse["balance"], coppers)

        give_coppers(self.hobb, 90)
        for character in (self.ysmay, self.hobb):
            detail = self.act(character, "confirm_trade", session_id=session_id)
            self.assertTrue(detail.success, detail.message)
        self.assertEqual(holder_of(self.brooch), sheet_of(self.hobb).pk)
        self.assertEqual((purse_balance(self.ysmay), purse_balance(self.hobb)), (170, 20))

    def test_a_traded_bag_leaves_what_its_owner_keeps_in_it(self) -> None:
        """Regression for a traded bag that took along what was in it. The ring in it was not
        on the table, stayed Ysmay's on record, and neither of the two could get it out."""
        bag = {"is_container": True, "container_capacity": 5, "container_max_item_size": 5}
        satchel = held_item(self.ysmay, "Satchel", **bag)
        ring = held_item(self.ysmay, "Ring")
        self.telnet(self.ysmay, "put Ring in Satchel")
        self.assertEqual(ring.contained_in, satchel)

        session_id = self.opened()
        self.act(
            self.ysmay, "stage_trade_item", session_id=session_id, target=satchel.game_object.pk
        )
        for character in (self.ysmay, self.hobb):
            detail = self.act(character, "confirm_trade", session_id=session_id)
            self.assertTrue(detail.success, detail.message)
        self.assertEqual(holder_of(satchel), sheet_of(self.hobb).pk)
        self.assertEqual(satchel.game_object.location, self.hobb)
        self.assertIn("You drop Ring.", self.telnet(self.ysmay, "drop Ring"))

    def test_what_the_receiver_keeps_in_a_traded_bag_goes_along(self) -> None:
        """Regression for a traded bag that emptied out the receiver's own things. Hobb put his
        ring in Ysmay's bag, and trading him the bag put his ring in her pack."""
        bag = {"is_container": True, "container_capacity": 5, "container_max_item_size": 5}
        satchel = held_item(self.ysmay, "Satchel", **bag)
        ring = held_item(self.hobb, "Ring")
        self.telnet(self.ysmay, "drop Satchel")
        self.telnet(self.hobb, "put Ring in Satchel")
        self.assertEqual(ring.contained_in, satchel)
        self.telnet(self.ysmay, "get Satchel")

        session_id = self.opened()
        self.act(
            self.ysmay, "stage_trade_item", session_id=session_id, target=satchel.game_object.pk
        )
        for character in (self.ysmay, self.hobb):
            detail = self.act(character, "confirm_trade", session_id=session_id)
            self.assertTrue(detail.success, detail.message)
        self.assertEqual(holder_of(satchel), sheet_of(self.hobb).pk)
        self.assertEqual(ring.contained_in, satchel)
        self.assertIn("You take Ring out.", self.telnet(self.hobb, "get Ring from Satchel"))

    def test_the_one_who_can_pay_is_told_who_cannot_and_no_sum(self) -> None:
        """Regression for #5758. Hobb spends most of what he offered. Ysmay confirms last, and
        reads that Hobb can't pay, without what is left in his purse."""
        session_id = self.opened()
        self.act(self.hobb, "set_trade_coin", session_id=session_id, amount=90)
        hobbs_purse = get_or_create_purse(sheet_of(self.hobb))
        transfer(amount=63, reason="journey: spent", from_purse=hobbs_purse)
        self.act(self.hobb, "confirm_trade", session_id=session_id)
        refused = self.act(self.ysmay, "confirm_trade", session_id=session_id)
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "Hobb can't pay the coin they offered.")
        self.both_hear(session_id, "active")

    def table_loses(self, session_id: int, item: ItemInstance, use_some) -> None:
        """Ysmay stakes ``item`` for 40 of Hobb's coppers and Hobb confirms; then ``use_some``
        takes from it. It is off the table, nobody has confirmed, and no coin moves."""
        self.act(self.hobb, "set_trade_coin", session_id=session_id, amount=40)
        staged = self.act(
            self.ysmay, "stage_trade_item", session_id=session_id, target=item.game_object.pk
        )
        self.assertTrue(staged.success, staged.message)
        self.act(self.hobb, "confirm_trade", session_id=session_id)
        self.both_hear(session_id, "active")
        with self.captureOnCommitCallbacks(execute=True):
            use_some()
        self.both_hear(session_id, "active")
        (row,) = self.shown_to(self.hobb)
        self.assertEqual((row["item_stakes"], row["counterparty_confirmed"]), ([], False))
        waiting = self.act(self.ysmay, "confirm_trade", session_id=session_id)
        self.assertEqual(
            waiting.message, "You have confirmed. The other side has not confirmed yet."
        )
        self.assertEqual((purse_balance(self.ysmay), purse_balance(self.hobb)), (0, 100))

    def test_what_is_eaten_leaves_the_table(self) -> None:
        """Regression for #5758. A pie on the table is eaten, a bite or all of it."""
        session_id = self.opened()
        for uses in (2, 1):
            pie = held_item(
                self.ysmay,
                f"Hot Pie {uses}",
                is_consumable=True,
                max_charges=uses,
                on_use_pool=ConsequencePoolFactory(),
                on_use_check_type=None,
                charges=uses,
            )
            with self.subTest(uses=uses):
                self.table_loses(
                    session_id,
                    pie,
                    lambda pie=pie: self.assertIn(
                        f"You use {pie.display_name}.",
                        self.telnet(self.ysmay, f"use {pie.display_name}"),
                    ),
                )

    def test_what_a_craft_takes_from_leaves_the_table(self) -> None:
        """Regression for #5758. Ysmay works wool from the table into a piece, part of the
        stack or all of it."""
        install_full_lab_station(RoomProfileFactory(objectdb=self.steps))
        wire_enchanting_crafting(base_difficulty_level=0)
        CharacterTraitValueFactory(
            character=sheet_of(self.ysmay), trait=Trait.objects.get(name="Enchanting"), value=50
        )
        wool = held_item(self.ysmay, "Wool Bolt", quantity=3)
        CraftingMaterialRequirementFactory(
            recipe=CraftingRecipe.objects.get(output_item_template__name="Craftable Dagger"),
            item_template=wool.template,
            quantity=2,
        )
        session_id = self.opened()
        ok = CheckOutcomeFactory(name="Ok", success_level=2)

        def work_it() -> None:
            with force_check_outcome(ok):
                self.telnet(self.ysmay, "craft create Craftable Dagger")

        self.table_loses(session_id, wool, work_it)
        wool.refresh_from_db()
        self.assertEqual(wool.quantity, 1)
        wool.quantity = 2
        wool.save(update_fields=["quantity"])
        self.table_loses(session_id, wool, work_it)
        self.assertFalse(ItemInstance.objects.filter(pk=wool.pk, quantity__gt=0).exists())

    def test_a_block_closes_trade_between_two_players(self) -> None:
        """Regression for #5758. Hobb blocked Ysmay. Neither menu offers Trade, and a proposal
        reads the one neutral refusal and opens nothing on the other page."""
        hers, his = self.face_of(self.ysmay), self.face_of(self.hobb)
        create_block(
            blocker_account=self.account_of(self.hobb),
            blocker_persona=his,
            blocked_persona=hers,
            reason="journey",
        )
        for viewer, face in ((self.ysmay, his), (self.hobb, hers)):
            self.assertIsNone(self.trade_row(viewer, face))
            refused = self.act(viewer, "propose_trade", target_persona_id=face.pk)
            self.assertFalse(refused.success)
            self.assertEqual(refused.message, f"{face.name} is not receptive.")
            self.assertEqual((self.frames(self.ysmay), self.frames(self.hobb)), ([], []))
            self.assertEqual(self.shown_to(viewer), [])

    def test_the_refused_offer_leaves_its_note_for_staff(self) -> None:
        """Regression for an offer that the trade service itself refuses because of a block: the
        note for staff was undone with it."""
        create_block(
            blocker_account=self.account_of(self.hobb),
            blocker_persona=self.face_of(self.hobb),
            blocked_persona=self.face_of(self.ysmay),
            reason="journey",
        )
        with self.assertRaises(TradeNotReceptive):
            propose_trade(sheet_of(self.ysmay), sheet_of(self.hobb))
        self.assertEqual(BlockContactFlag.objects.count(), 1)
        self.assertFalse(TradeSession.objects.exists())

    def test_a_story_npc_trades_only_while_somebody_plays_it(self) -> None:
        """Regression for #5758. A story NPC stands here and its GM is away: no Trade, and a
        proposal is refused. While the GM plays it, a trade is offered as with anybody."""
        vael = self.make_player("Vael", room=self.steps)
        entry = sheet_of(vael).roster_entry
        entry.move_to_roster(RosterFactory(name="NPCs", roster_type=RosterType.NPC))
        vael.db_account = None
        vael.save()
        face = self.face_of(vael)
        self.assertIsNone(self.trade_row(self.ysmay, face))
        refused = self.act(self.ysmay, "propose_trade", target_persona_id=face.pk)
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "They can't trade.")
        self.assertEqual(self.shown_to(self.ysmay), [])

        with patch.object(vael.sessions, "count", return_value=1):
            self.assertTrue(self.trade_row(self.ysmay, face)["available"])
            detail = self.act(self.ysmay, "propose_trade", target_persona_id=face.pk)
            self.assertTrue(detail.success, detail.message)

    def test_no_line_of_a_trade_joins_the_mask_to_its_wearer(self) -> None:
        """Regression for #5758. Ysmay proposes as the Owl Mask. The news, the trade Hobb reads
        and every line he hears name the mask, also once she has taken it off."""
        mask = create_mask(sheet_of(self.ysmay), name="Owl Mask")
        detail = self.act(self.ysmay, "propose_trade", target_persona_id=self.face_of(self.hobb).pk)
        session_id = detail.data["session_id"]
        self.assertEqual(
            self.frames(self.hobb),
            [{"session_id": session_id, "status": "proposed", "offered_by": "Owl Mask"}],
        )
        (row,) = self.shown_to(self.hobb)
        self.assertEqual((row["initiator_name"], row["partner_persona_id"]), ("Owl Mask", mask.pk))
        self.assertNotIn("Ysmay", str(row))

        # Unmasked, she is somebody else to Hobb. No line of this trade may join the two.
        set_active_persona(sheet_of(self.ysmay), self.face_of(self.ysmay))
        self.mailbox(self.hobb).calls.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(
                self.web(self.hobb, "accept_trade", session_id=session_id).detail.success
            )
            self.assertTrue(
                self.web(self.ysmay, "cancel_trade", session_id=session_id).detail.success
            )
        self.assertIn("Owl Mask's trade offer", self.said(self.hobb))
        self.assertNotIn("Ysmay", str(self.mailbox(self.hobb).calls))
