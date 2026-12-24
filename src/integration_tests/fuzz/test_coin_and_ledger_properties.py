"""Fuzz: coins as text, coins in the ledger, coins in the hand (#5697).

The rules come from the docstrings of ``world.currency``:

    One integer base unit, the copper; a silver is 10 of them and a gold 100. ``1234`` reads
        "12g 3s 4c": "Zero components are omitted except the all-zero case (0c). Negative
        amounts keep a single leading sign."
    parse_coppers: "Tokens may appear in any order, case-insensitively, but each unit may only
        appear once. Rejects item-ish text, negative amounts, and an all-zero total."
    transfer: "null source = mint (faucet), null dest = sink"; it refuses "a non-positive
        amount, a void transfer, double sources or destinations, or insufficient funds". Every
        movement leaves one audit row, and each side "snapshots who its holder was"; a mint's
        source and a sink's destination are blank.
    mint_instrument: the Gold Knight is 10 gold and each coin is "x10 the last"; the bank takes
        a fee of 1% on top of face value. mint_loose_cache: "the face value is arbitrary and
        there is NO mint fee".
    redeem_instrument: fee-free. "A coin that changed hands is soft-destroyed and keeps its
        history, a bare one is removed with its physical ObjectDB", and "a destroyed coin
        cannot be redeemed again".
    withdraw_from_treasury: "an active membership at rank tier <= spend_rank_max".
    Golden Hares: "Only the issuing organization can redeem its own Hare", once, whoever
        carries it; "deed-provenance is never hard-deleted".
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.currency.constants import Denomination, HolderKind, format_coppers, parse_coppers
from world.currency.models import (
    CharacterPurse,
    CurrencyInstrumentDetails,
    CurrencyTransfer,
    FavorTokenDetails,
    OrganizationTreasury,
)
from world.currency.services import (
    count_unredeemed_favor_tokens,
    get_or_create_purse,
    get_or_create_treasury,
    mint_favor_token,
    mint_instrument,
    mint_loose_cache,
    redeem_favor_token,
    redeem_instrument,
    transfer,
    withdraw_from_treasury,
)
from world.items.constants import OwnershipEventType
from world.items.models import ItemInstance, ItemTemplate, OwnershipEvent
from world.scenes.factories import PersonaFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory

ANNA, BORIS, HOUSE = "anna", "boris", "house"
#: The minted coins in the order of the ladder: the first is 10 gold, each ten times the last.
LADDER = (
    Denomination.GOLD_KNIGHT,
    Denomination.BARONESS,
    Denomination.COUNTESS,
    Denomination.DUCHESS,
    Denomination.QUEEN,
    Denomination.EMPRESS,
)


def _purse_of(sheet: object) -> int:
    return CharacterPurse.objects.filter(character_sheet=sheet).values_list("balance").get()[0]


def _treasury_of(organization: object) -> int:
    rows = OrganizationTreasury.objects.filter(organization=organization)
    return rows.values_list("balance").get()[0]


class CoinsAsText(HypothesisTestCase):
    @given(gold=st.integers(0, 10**6), silver=st.integers(0, 9), copper=st.integers(0, 9))
    @example(gold=12, silver=3, copper=4)
    @example(gold=12, silver=0, copper=0)
    @example(gold=1, silver=0, copper=5)
    @example(gold=0, silver=3, copper=0)
    @example(gold=0, silver=0, copper=0)
    def test_an_amount_reads_as_its_coins_and_is_read_back(
        self, gold: int, silver: int, copper: int
    ) -> None:
        amount = 100 * gold + 10 * silver + copper
        parts = [f"{n}{unit}" for n, unit in ((gold, "g"), (silver, "s"), (copper, "c")) if n]
        text = " ".join(parts)

        assert format_coppers(amount) == (text or "0c")
        if amount:
            assert format_coppers(-amount) == f"-{text}"
            assert parse_coppers(text) == amount

    @given(
        coins=st.lists(
            st.tuples(st.integers(0, 10**6), st.sampled_from("gsc")),
            min_size=1,
            max_size=3,
            unique_by=lambda coin: coin[1],
        ),
        upper=st.booleans(),
    )
    @example(coins=[(3, "s"), (5, "c")], upper=False)
    @example(coins=[(2, "g")], upper=False)
    @example(coins=[(35, "c")], upper=False)
    @example(coins=[(1, "g"), (2, "s"), (3, "c")], upper=False)
    @example(coins=[(3, "c"), (1, "g"), (2, "s")], upper=False)
    @example(coins=[(1, "g"), (2, "s"), (3, "c")], upper=True)
    @example(coins=[(1, "g")], upper=False)
    @example(coins=[(3, "c")], upper=False)
    @example(coins=[(0, "c")], upper=False)
    def test_typed_coins_add_up_in_any_order_and_case(
        self, coins: list[tuple[int, str]], upper: bool
    ) -> None:
        typed = " ".join(f"{n}{unit}" for n, unit in coins)
        total = sum(n * {"g": 100, "s": 10, "c": 1}[unit] for n, unit in coins)

        assert parse_coppers(typed.upper() if upper else typed) == (total or None)
        # A unit named twice, a sign, or a word that is no coin makes the line no amount.
        assert parse_coppers(f"{typed} 2{coins[0][1]}") is None
        assert parse_coppers(f"-{typed}") is None
        assert parse_coppers(f"{typed} sword") is None

    def test_a_line_with_no_unit_is_the_name_of_a_thing(self) -> None:
        for typed in ("", "   ", "sword", "3 swords", "3"):
            assert parse_coppers(typed) is None, typed


ends = st.sampled_from([None, ANNA, BORIS, HOUSE])


class MoneyIsNeverMadeOrLostOnTheWay(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        opening=st.integers(0, 60),
        steps=st.lists(st.tuples(st.integers(-5, 90), ends, ends), min_size=1, max_size=6),
    )
    @example(opening=50, steps=[(50, ANNA, BORIS), (1, ANNA, BORIS)])  # all she has, then none
    @example(opening=50, steps=[(20, ANNA, None), (30, None, ANNA)])  # a sink and a mint
    @example(opening=50, steps=[(20, HOUSE, BORIS), (0, ANNA, BORIS), (10, None, None)])
    def test_every_transfer_moves_its_amount_or_nothing(
        self, opening: int, steps: list[tuple[int, str | None, str | None]]
    ) -> None:
        flush_cache()
        anna, boris = CharacterSheetFactory(), CharacterSheetFactory()
        house = OrganizationFactory()
        holders = {
            ANNA: ("purse", get_or_create_purse(anna)),
            BORIS: ("purse", get_or_create_purse(boris)),
            HOUSE: ("treasury", get_or_create_treasury(house)),
        }
        written_as = {
            None: ("", ""),
            ANNA: (HolderKind.PURSE, anna.primary_persona.name),
            BORIS: (HolderKind.PURSE, boris.primary_persona.name),
            HOUSE: (HolderKind.TREASURY, house.name),
        }
        held = dict.fromkeys(holders, opening)
        for kind, row in holders.values():
            if opening:
                transfer(amount=opening, reason="seed", **{f"to_{kind}": row})
        rows = CurrencyTransfer.objects.count()

        for amount, source, destination in steps:
            sides = {}
            for name, end in (("from", source), ("to", destination)):
                if end is not None:
                    kind, row = holders[end]
                    sides[f"{name}_{kind}"] = row
            allowed = (
                amount > 0
                and (source is not None or destination is not None)
                and (source is None or held[source] >= amount)
            )
            if allowed:
                entry = transfer(amount=amount, reason="a movement", **sides)
                rows += 1
                if source is not None:
                    held[source] -= amount
                if destination is not None:
                    held[destination] += amount
                entry = CurrencyTransfer.objects.get(pk=entry.pk)
                assert entry.amount == amount
                assert (entry.from_holder_kind, entry.from_holder_name) == written_as[source]
                assert (entry.to_holder_kind, entry.to_holder_name) == written_as[destination]
            else:
                with self.assertRaises(ValidationError):
                    transfer(amount=amount, reason="a movement", **sides)
            assert CurrencyTransfer.objects.count() == rows
            assert held == {
                ANNA: _purse_of(anna),
                BORIS: _purse_of(boris),
                HOUSE: _treasury_of(house),
            }

    def test_money_has_one_source_and_one_destination(self) -> None:
        purse = get_or_create_purse(CharacterSheetFactory())
        treasury = get_or_create_treasury(OrganizationFactory())
        for row in ({"to_purse": purse}, {"to_treasury": treasury}):
            transfer(amount=10, reason="seed", **row)

        for sides in (
            {"from_purse": purse, "from_treasury": treasury},
            {"to_purse": purse, "to_treasury": treasury},
        ):
            with self.assertRaises(ValidationError):
                transfer(amount=5, reason="two ends", **sides)

        assert (CurrencyTransfer.objects.count(), purse.balance, treasury.balance) == (2, 10, 10)


class WhoMaySpendTheTreasury(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        # Mostly a serving member who has the standing, so most draws reach the treasury.
        tier=st.sampled_from([1, 1, 2, 3, 5, None]),
        limit=st.none() | st.integers(1, 5),
        gone=st.sampled_from([None, None, None, None, "left_at", "exiled_at"]),
        held=st.integers(20, 90),
        amount=st.integers(1, 60),
    )
    @example(tier=1, limit=None, gone=None, held=1_000, amount=300)
    @example(tier=1, limit=None, gone=None, held=1_000, amount=5_000)
    @example(tier=2, limit=None, gone=None, held=1_000, amount=100)
    @example(tier=5, limit=None, gone=None, held=1_000, amount=100)
    @example(tier=1, limit=1, gone=None, held=50, amount=50)
    @example(tier=1, limit=1, gone=None, held=50, amount=51)
    @example(tier=2, limit=1, gone=None, held=50, amount=10)
    @example(tier=2, limit=2, gone=None, held=50, amount=10)
    @example(tier=None, limit=5, gone=None, held=50, amount=10)
    @example(tier=1, limit=5, gone="left_at", held=50, amount=10)
    @example(tier=1, limit=5, gone="exiled_at", held=50, amount=10)
    def test_a_serving_member_of_rank_draws_what_is_there(
        self, tier: int | None, limit: int | None, gone: str | None, held: int, amount: int
    ) -> None:
        """A treasury nobody has set a limit on is the top rank's alone."""
        flush_cache()
        house, member = OrganizationFactory(), PersonaFactory()
        # The house always has a head who may spend; her standing is nobody else's.
        OrganizationMembershipFactory(persona=PersonaFactory(), organization=house, rank=1)
        if tier is not None:
            left = {gone: timezone.now()} if gone else {}
            OrganizationMembershipFactory(persona=member, organization=house, rank=tier, **left)
        treasury = get_or_create_treasury(house)
        treasury.balance = held
        if limit is None:
            limit = 1
        else:
            treasury.spend_rank_max = limit
        treasury.save(update_fields=["balance", "spend_rank_max"])
        purse = get_or_create_purse(member.character_sheet)

        may_draw = tier is not None and tier <= limit and gone is None and amount <= held
        if may_draw:
            withdraw_from_treasury(organization=house, persona=member, amount=amount)
        else:
            with self.assertRaises(ValidationError):
                withdraw_from_treasury(organization=house, persona=member, amount=amount)

        drawn = amount if may_draw else 0
        assert _treasury_of(house) == held - drawn
        assert _purse_of(purse.character_sheet) == drawn


class ACoinInTheHand(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        coin=st.sampled_from(LADDER) | st.integers(-3, 5000),
        spare=st.integers(-20, 500),
        changed_hands=st.booleans(),
    )
    @example(coin=Denomination.GOLD_KNIGHT, spare=0, changed_hands=False)
    @example(coin=Denomination.GOLD_KNIGHT, spare=-1, changed_hands=False)
    @example(coin=Denomination.EMPRESS, spare=0, changed_hands=True)
    @example(coin=350, spare=650, changed_hands=False)
    @example(coin=350, spare=650, changed_hands=True)
    @example(coin=350, spare=-1, changed_hands=False)
    @example(coin=0, spare=5, changed_hands=False)
    def test_a_coin_costs_its_face_and_fee_and_gives_back_its_face(
        self, coin: Denomination | int, spare: int, changed_hands: bool
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        purse = get_or_create_purse(sheet)
        if isinstance(coin, Denomination):
            face = 1_000 * 10 ** LADDER.index(coin)
            cost = face + face // 100
        else:
            face = cost = coin
        purse.balance = opening = max(0, cost + spare)
        purse.save(update_fields=["balance"])

        def minted() -> ItemInstance:
            if isinstance(coin, Denomination):
                return mint_instrument(denomination=coin, holder_sheet=sheet, from_purse=purse)
            return mint_loose_cache(amount=coin, holder_sheet=sheet, from_purse=purse)

        if face <= 0 or cost > opening:
            with self.assertRaises(ValidationError):
                minted()
            assert _purse_of(sheet) == opening
            assert not CurrencyInstrumentDetails.objects.exists()
            return

        instance = minted()
        assert _purse_of(sheet) == opening - cost
        details = CurrencyInstrumentDetails.objects.get(item_instance=instance)
        assert details.face_value == face
        assert details.denomination == (
            coin if isinstance(coin, Denomination) else Denomination.LOOSE
        )
        assert instance.holder_character_sheet == sheet
        body = instance.game_object
        assert body.location == sheet.character  # a real thing in her hands
        event, giver = None, CharacterSheetFactory()
        if changed_hands:
            event = OwnershipEvent.objects.create(
                item_instance=instance,
                event_type=OwnershipEventType.GIVEN,
                from_character_sheet=giver,
                to_character_sheet=sheet,
            )

        instance_pk, body_pk = instance.pk, body.pk
        redeem_instrument(instance=instance, to_purse=purse)

        assert _purse_of(sheet) == opening - cost + face
        assert not CurrencyInstrumentDetails.objects.exists()
        if event is None:
            assert not ItemInstance.objects.filter(pk=instance_pk).exists()
            assert not ObjectDB.objects.filter(pk=body_pk).exists()
            return
        # Its history outlives it, and it never pays twice.
        gone = ItemInstance.objects.get(pk=instance_pk)
        assert gone.destroyed_at is not None
        assert ObjectDB.objects.get(pk=body_pk).location is None
        kept = OwnershipEvent.objects.filter(pk=event.pk).values_list(
            "item_instance_id", "event_type", "from_character_sheet_id", "to_character_sheet_id"
        )
        assert kept.get() == (instance_pk, OwnershipEventType.GIVEN, giver.pk, sheet.pk)
        with self.assertRaises(ValidationError):
            redeem_instrument(instance=gone, to_purse=purse)
        assert _purse_of(sheet) == opening - cost + face


class AGoldenHareIsCalledInOnce(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        hares=st.lists(st.tuples(st.booleans(), st.booleans(), st.booleans()), max_size=4),
    )
    @example(hares=[(True, False, False), (True, False, True), (False, False, False)])
    @example(hares=[(True, True, True)])
    @example(hares=[(True, True, False)])
    @example(hares=[])
    def test_only_the_issuer_redeems_it_whoever_carries_it(
        self, hares: list[tuple[bool, bool, bool]]
    ) -> None:
        """Each hare is (the house's own, given on to another holder, redeemed)."""
        flush_cache()
        house, rival = OrganizationFactory(), OrganizationFactory()
        earner, buyer = CharacterSheetFactory(), CharacterSheetFactory()
        outstanding = {earner.pk: 0, buyer.pk: 0}

        for own, given_on, redeemed in hares:
            issuer, stranger = (house, rival) if own else (rival, house)
            token = mint_favor_token(issuer, earner, provenance_note="Held the bridge")
            item = token.item_instance
            assert item.template.name == "Golden Hare"
            assert item.holder_character_sheet == earner
            assert item.game_object.location == earner.character
            if given_on:
                item.holder_character_sheet = buyer
                item.save(update_fields=["holder_character_sheet"])
            holder = buyer if given_on else earner

            with self.assertRaises(ValidationError):
                redeem_favor_token(token, redeemer_org=stranger)
            assert FavorTokenDetails.objects.get(pk=token.pk).redeemed_at is None
            if own and not redeemed:
                outstanding[holder.pk] += 1
            if redeemed:
                body_pk = item.game_object.pk
                redeem_favor_token(token, redeemer_org=issuer)
                with self.assertRaises(ValidationError):
                    redeem_favor_token(token, redeemer_org=issuer)
                assert ItemInstance.objects.get(pk=item.pk).destroyed_at is not None
                assert ObjectDB.objects.get(pk=body_pk).location is None
                assert OwnershipEvent.objects.filter(
                    item_instance=item, event_type=OwnershipEventType.CONSUMED
                ).exists()
            # The deed it was given for is on record either way.
            row = FavorTokenDetails.objects.get(pk=token.pk)
            assert (row.redeemed_at is not None) == redeemed
            assert (row.issuing_organization, row.provenance_note) == (issuer, "Held the bridge")

        # However many are struck, they are one kind of thing.
        assert ItemTemplate.objects.filter(name="Golden Hare").count() == min(1, len(hares))
        for sheet in (earner, buyer):
            assert count_unredeemed_favor_tokens(sheet=sheet, org=house) == outstanding[sheet.pk]
