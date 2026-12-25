"""Fuzz: what a character is paid, what a venture costs, and the weekly drain (#5697).

The rules come from ``world.currency``'s docstrings and constants, ``docs/systems/
mechanics.md`` (the Income lever) and ``docs/systems/distinctions.md`` (the purse drain and
the inheritance):

    run_weekly_employment: "The profession's AP allotment is locked first ... Wages mint on the
        AP actually reserved, and ONLY for a week the character was actively played", which is
        a login by the character's player within 8 days.
    work_chore: "success_level maps to the wage multiplier (fail 1x, success 1.5x, strong
        success 2x)".
    Business: the level is 1 plus one for each 50,000 invested; each level turns over 200 a
        week; "fortune IS the profit/loss percentage" and an owner "can't lose money you don't
        have".
    fund_fame_display: 10 coppers buy a point; "too little to make a splash" is refused.
    collect_asset_income: the bands are "110 critical, 100 clean, 85 skimmed, 35 waylaid",
        below them "nothing lands, the pool is gone"; no graft. The income lever is a percent
        with a floor of 0.
    The purse drain: "empties the purse down to opening_balance - outflows ... the holder keeps
        exactly that week's fresh income and nothing carried over"; ``drain_percent`` scales it
        and it "never dips below floor_coppers". A random week draws once and "a week run again
        takes the share it first drew"; ``takes_whole_purse`` takes it "from the whole balance,
        that week's income included; the floor still holds". Minted coin is
        "deliberately untouched".
    An inheritance "pays a flat sum into its holder's purse".
"""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.action_points.factories import ActionPointPoolFactory
from world.action_points.models import ActionPointPool
from world.assets.factories import NPCAssetFactory
from world.assets.models import NPCAsset
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.currency import services as currency_services
from world.currency.models import (
    Business,
    CharacterEmployment,
    CharacterPurse,
    CurrencyInstrumentDetails,
    CurrencyTransfer,
    DistinctionPurseDrain,
    DistinctionStartingGrant,
    Profession,
    PurseDrainWeek,
)
from world.currency.services import (
    apply_starting_grant,
    collect_asset_income,
    deliver_mission_money,
    fund_fame_display,
    get_or_create_purse,
    invest_in_business,
    mint_loose_cache,
    run_business_week,
    run_purse_drains,
    run_weekly_economy,
    snapshot_purse_drains,
    transfer,
    work_chore,
)
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.game_clock.models import GameSeason, GameWeek
from world.mechanics.constants import INCOME_CATEGORY_NAME, INCOME_TARGET_NAME
from world.mechanics.test_helpers import grant_lever
from world.scenes.factories import PersonaFactory
from world.scenes.models import Persona
from world.stories.tests.played_by import play_as
from world.traits.factories import CheckOutcomeFactory

#: The least success level of each band, best first, and the percent of the pool it lands.
BANDS = ((2, 110), (1, 100), (0, 85), (-1, 35))


def _purse_of(sheet: object) -> int:
    held = CharacterPurse.objects.filter(character_sheet=sheet).values_list("balance").first()
    return held[0] if held else 0


def _fund(sheet: object, amount: int) -> CharacterPurse:
    purse = get_or_create_purse(sheet)
    purse.balance = amount
    purse.save(update_fields=["balance"])
    return purse


def _outcome(level: int) -> object:
    return CheckOutcomeFactory(name=f"earned at {level}", success_level=level)


class AJobPaysForTheActionPointsItLocks(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        wage=st.integers(1, 30),
        allotment=st.integers(0, 60),
        held=st.integers(0, 80),
        days_away=st.none() | st.integers(0, 7) | st.integers(9, 40),
    )
    @example(wage=10, allotment=40, held=200, days_away=1)
    @example(wage=10, allotment=40, held=15, days_away=1)  # adventured most of it away
    @example(wage=10, allotment=40, held=200, days_away=30)
    @example(wage=10, allotment=40, held=200, days_away=None)  # nobody plays them
    def test_a_played_week_locks_the_allotment_and_pays_for_it(
        self, wage: int, allotment: int, held: int, days_away: int | None
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        job = Profession.objects.create(
            name="Dockhand", wage_per_ap=wage, ap_reservation_weekly=allotment
        )
        CharacterEmployment.objects.create(character_sheet=sheet, profession=job)
        ActionPointPoolFactory(character=sheet, current=held, banked=0, maximum=200)
        if days_away is not None:
            player = AccountFactory()
            player.last_login = timezone.now() - timedelta(days=days_away)
            player.save(update_fields=["last_login"])
            play_as(player, sheet)

        run_weekly_economy()

        played = days_away is not None and days_away < 8
        locked = min(allotment, held) if played else 0
        assert _purse_of(sheet) == locked * wage
        left = ActionPointPool.objects.filter(character=sheet).values_list("current").get()
        assert left == (held - locked,)

    @settings(max_examples=25)
    @given(
        wage=st.integers(1, 30),
        held=st.integers(0, 40),
        spent=st.integers(-2, 50),
        rolled=st.none() | st.integers(-3, 4),
    )
    @example(wage=10, held=50, spent=10, rolled=None)
    @example(wage=10, held=5, spent=10, rolled=None)
    @example(wage=10, held=10, spent=10, rolled=1)
    @example(wage=10, held=10, spent=10, rolled=2)
    @example(wage=10, held=10, spent=10, rolled=-1)
    def test_a_chore_pays_more_for_better_work(
        self, wage: int, held: int, spent: int, rolled: int | None
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        check = CheckTypeFactory(name="Chore") if rolled is not None else None
        job = Profession.objects.create(name="Dockhand", wage_per_ap=wage, chore_check_type=check)
        employment = CharacterEmployment.objects.create(character_sheet=sheet, profession=job)
        ActionPointPoolFactory(character=sheet, current=held, banked=0, maximum=200)
        grade = rolled or 0

        def work() -> int:
            with force_check_outcome(_outcome(grade)):
                return work_chore(employment, ap_spent=spent)

        if not 0 < spent <= held:
            with self.assertRaises(ValidationError):
                work()
            assert _purse_of(sheet) == 0
            return

        half_steps = 2 if grade < 1 else (3 if grade == 1 else 4)
        assert work() == spent * wage * half_steps // 2
        assert _purse_of(sheet) == spent * wage * half_steps // 2
        left = ActionPointPool.objects.filter(character=sheet).values_list("current").get()
        assert left == (held - spent,)


class AVentureCanLoseMoney(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        invested=st.integers(0, 260_000),
        purse=st.integers(0, 2_000),
        fortune=st.integers(-100, 100),
    )
    @example(invested=0, purse=0, fortune=50)
    @example(invested=0, purse=1_000, fortune=-50)
    @example(invested=0, purse=30, fortune=-100)
    @example(invested=100_000, purse=0, fortune=100)
    @example(invested=49_999, purse=0, fortune=100)
    @example(invested=50_000, purse=0, fortune=100)
    def test_the_week_moves_the_purse_by_its_fortune(
        self, invested: int, purse: int, fortune: int
    ) -> None:
        flush_cache()
        owner = PersonaFactory()
        venture = Business.objects.create(owner_persona=owner, name="The Gilded Anchor")
        _fund(owner.character_sheet, invested + purse)
        if invested:
            invest_in_business(venture, amount=invested)
        assert _purse_of(owner.character_sheet) == purse
        level = 1 + invested // 50_000
        assert venture.level == level

        net = run_business_week(venture, fortune=fortune)

        # Each level's turnover is 200, so a percent of it is a whole number of coppers.
        assert net == max(level * 2 * fortune, -purse)
        assert _purse_of(owner.character_sheet) == purse + net

    @settings(max_examples=25)
    @given(purse=st.integers(0, 600), spent=st.integers(-5, 700))
    @example(purse=1_000, spent=500)
    @example(purse=1_000, spent=0)
    @example(purse=1_000, spent=9)
    @example(purse=1_000, spent=10)
    @example(purse=9, spent=10)
    def test_money_buys_fame_ten_coppers_a_point(self, purse: int, spent: int) -> None:
        flush_cache()
        persona = PersonaFactory()
        _fund(persona.character_sheet, purse)
        before = persona.fame_points

        points = 0
        if 10 <= spent <= purse:
            points = spent // 10
            assert fund_fame_display(persona, amount=spent) == points
        else:
            with self.assertRaises(ValidationError):
                fund_fame_display(persona, amount=spent)
            spent = 0

        assert _purse_of(persona.character_sheet) == purse - spent
        fame = Persona.objects.filter(pk=persona.pk).values_list("fame_points", flat=True).get()
        assert fame == before + points


class WhatAnAssetBringsIn(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        weekly=st.integers(1, 1_000),
        weeks=st.integers(0, 3),
        rolled=st.integers(-3, 4),
        lever=st.integers(-150, 80),
    )
    @example(weekly=500, weeks=1, rolled=1, lever=0)
    @example(weekly=1_000, weeks=1, rolled=2, lever=0)
    @example(weekly=1_000, weeks=1, rolled=1, lever=0)
    @example(weekly=1_000, weeks=1, rolled=0, lever=0)
    @example(weekly=1_000, weeks=1, rolled=-1, lever=0)
    @example(weekly=1_000, weeks=1, rolled=-2, lever=0)
    @example(weekly=1_000, weeks=0, rolled=1, lever=0)
    @example(weekly=1_000, weeks=1, rolled=1, lever=25)
    @example(weekly=1_000, weeks=1, rolled=1, lever=-100)
    def test_the_pool_lands_by_its_band_and_the_collectors_lever(
        self, weekly: int, weeks: int, rolled: int, lever: int
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        CheckTypeFactory(name="Tax Collection")
        asset = NPCAssetFactory(weekly_income=weekly)
        if lever:
            grant_lever(sheet, INCOME_CATEGORY_NAME, INCOME_TARGET_NAME, lever)
        for _ in range(weeks):
            run_weekly_economy()
        pool = NPCAsset.objects.filter(pk=asset.pk).values_list("uncollected_pool", flat=True)
        assert pool.get() == weekly * weeks
        assert _purse_of(sheet) == 0  # nothing lands until she collects it

        if weeks == 0:
            with self.assertRaises(ValidationError):
                collect_asset_income(asset=asset, character_sheet=sheet)
            return
        with force_check_outcome(_outcome(rolled)):
            result = collect_asset_income(asset=asset, character_sheet=sheet)

        percent = next((pct for floor, pct in BANDS if rolled >= floor), 0)
        reached = weekly * weeks * percent // 100
        landed = max(0, reached * (100 + lever) // 100)
        assert (result.gathered, result.landed, result.graft_leak) == (weekly * weeks, landed, 0)
        assert result.stolen == max(0, weekly * weeks - landed)
        assert result.catastrophe == (rolled < -1)
        assert pool.get() == 0
        assert _purse_of(sheet) == landed
        written = CurrencyTransfer.objects.filter(
            to_purse__character_sheet=sheet, reason="asset income collection"
        )
        assert list(written.values_list("amount", flat=True)) == ([landed] if landed else [])


class MoneyGivenOutright(HypothesisTestCase):
    @settings(max_examples=25)
    @given(coppers=st.none() | st.integers(1, 10**6), reward=st.integers(-5, 500))
    @example(coppers=12_345, reward=300)
    @example(coppers=None, reward=0)
    def test_an_inheritance_and_a_mission_reward_land_whole(
        self, coppers: int | None, reward: int
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        card = DistinctionFactory()
        if coppers is not None:
            DistinctionStartingGrant.objects.create(distinction=card, coppers=coppers)

        paid = apply_starting_grant(CharacterDistinctionFactory(character=sheet, distinction=card))

        if coppers is None:
            assert paid is None
            assert not CharacterPurse.objects.filter(character_sheet=sheet).exists()
        else:
            assert CurrencyTransfer.objects.filter(pk=paid.pk, amount=coppers).exists()
        inherited = coppers or 0
        assert _purse_of(sheet) == inherited

        deliver_mission_money(recipient_sheet=sheet, amount=reward, ref="route-7")
        assert _purse_of(sheet) == inherited + max(0, reward)


movements = st.lists(st.integers(-400, 400).filter(bool), max_size=4)


class TheWeeklyDrainTakesWhatWasCarriedOver(HypothesisTestCase):
    def _week(self, number: int) -> None:
        # Two current weeks are refused even for a moment.
        for week in GameWeek.objects.filter(is_current=True):
            week.is_current = False
            week.save(update_fields=["is_current"])
        season, _ = GameSeason.objects.get_or_create(number=1, defaults={"name": "Season 1"})
        GameWeek.objects.create(
            number=number, season=season, is_current=True, started_at=timezone.now()
        )

    @settings(max_examples=25)
    @given(
        opening=st.integers(0, 1_000),
        moves=movements,
        percent=st.integers(1, 100),
        floor=st.integers(0, 300),
        whole=st.booleans(),
    )
    @example(opening=500, moves=[], percent=100, floor=0, whole=False)
    @example(opening=500, moves=[300], percent=100, floor=0, whole=False)
    @example(opening=500, moves=[-200, 300], percent=100, floor=0, whole=False)
    @example(opening=500, moves=[300, -200], percent=100, floor=0, whole=False)
    @example(opening=500, moves=[400, -400, -200], percent=100, floor=0, whole=False)
    @example(opening=1_000, moves=[], percent=50, floor=0, whole=False)
    @example(opening=1_000, moves=[], percent=100, floor=200, whole=False)
    @example(opening=0, moves=[], percent=100, floor=0, whole=False)
    @example(opening=500, moves=[300], percent=100, floor=0, whole=True)
    @example(opening=500, moves=[300], percent=25, floor=0, whole=True)
    @example(opening=500, moves=[300], percent=100, floor=100, whole=True)
    def test_the_holder_keeps_the_weeks_own_income(
        self, opening: int, moves: list[int], percent: int, floor: int, whole: bool
    ) -> None:
        flush_cache()
        self._week(1)
        holder, neighbour = CharacterSheetFactory(), CharacterSheetFactory()
        card = DistinctionFactory(cost_per_rank=-50, max_rank=1)
        DistinctionPurseDrain.objects.create(
            distinction=card,
            drain_percent=percent,
            floor_coppers=floor,
            takes_whole_purse=whole,
        )
        CharacterDistinctionFactory(character=holder, distinction=card)
        purse = _fund(holder, opening + 70)
        mint_loose_cache(amount=70, holder_sheet=holder, from_purse=purse)
        _fund(neighbour, opening)

        assert snapshot_purse_drains() == 1
        assert snapshot_purse_drains() == 0  # a second snapshot changes nothing
        held, spent = opening, 0
        for index, move in enumerate(moves):
            if move > 0:
                transfer(amount=move, reason="wages", to_purse=purse)
            elif held + move >= 0:
                # A bought hat and a week's upkeep count the same.
                spent_on = "upkeep" if index % 2 else "bought a hat"
                transfer(amount=-move, reason=spent_on, from_purse=purse)
                spent -= move
            else:
                continue
            held += move
        rows = CurrencyTransfer.objects.count()

        drained = run_purse_drains()

        carried = held if whole else min(max(0, opening - spent), held)
        taken = min(carried * percent // 100, max(0, held - floor))
        assert _purse_of(holder) == held - taken
        assert drained == (1 if taken else 0)
        assert CurrencyTransfer.objects.count() == rows + drained
        if taken:
            sink = CurrencyTransfer.objects.order_by("-pk").first()
            assert (sink.amount, sink.from_purse, sink.to_holder_kind) == (taken, purse, "")
        # Nobody without the card is touched, nor the coin she carries.
        assert _purse_of(neighbour) == opening
        assert CurrencyInstrumentDetails.objects.get().face_value == 70
        # One row, the holder's, and no dice thrown for a drain that is not a random one.
        weeks = PurseDrainWeek.objects.values_list("character_sheet", "percent_drawn")
        assert list(weeks) == [(holder.pk, None)]

        # The week is over: later coin is safe until the next one opens.
        transfer(amount=50, reason="wages", to_purse=purse)
        assert run_purse_drains() == 0
        assert _purse_of(holder) == held - taken + 50
        self._week(2)
        assert snapshot_purse_drains() == 1
        run_purse_drains()
        carried = held - taken + 50  # last week's drain is not counted as spending
        assert _purse_of(holder) == carried - min(carried * percent // 100, max(0, carried - floor))

    @settings(max_examples=25)
    @given(
        opening=st.integers(100, 1_000),
        income=st.integers(0, 500),
        cap=st.integers(1, 100),
        whole=st.booleans(),
        dice=st.tuples(st.integers(1, 100), st.integers(1, 100)),
    )
    @example(opening=500, income=0, cap=100, whole=False, dice=(37, 20))
    @example(opening=1_000, income=0, cap=100, whole=False, dice=(10, 90))
    @example(opening=500, income=0, cap=40, whole=False, dice=(12, 40))
    @example(opening=500, income=300, cap=100, whole=True, dice=(50, 1))
    def test_a_failed_random_week_takes_the_share_each_holder_first_drew(
        self, opening: int, income: int, cap: int, whole: bool, dice: tuple[int, int]
    ) -> None:
        flush_cache()
        self._week(1)
        holders = [CharacterSheetFactory(), CharacterSheetFactory()]
        late = CharacterSheetFactory()
        card = DistinctionFactory(cost_per_rank=-50, max_rank=1)
        DistinctionPurseDrain.objects.create(
            distinction=card, drain_percent=cap, is_random=True, takes_whole_purse=whole
        )
        for holder in holders:
            CharacterDistinctionFactory(character=holder, distinction=card)
            _fund(holder, opening)
        snapshot_purse_drains()
        # Who takes the card after the week opened is left alone until the next.
        CharacterDistinctionFactory(character=late, distinction=card)
        _fund(late, opening)
        for holder in holders:
            if income:
                transfer(amount=income, reason="wages", to_purse=get_or_create_purse(holder))
        draws = [min(drawn, cap) for drawn in dice]

        with (
            mock.patch.object(currency_services._DRAIN_RNG, "randint", side_effect=draws) as thrown,
            mock.patch.object(currency_services, "transfer", side_effect=RuntimeError),
            self.assertLogs("world.currency.services", level="ERROR"),
        ):
            run_purse_drains()
        # Each holder throws once, for a whole percent from 1 to the card's own.
        assert thrown.call_args_list == [mock.call(1, cap)] * 2
        assert [_purse_of(holder) for holder in holders] == [opening + income] * 2
        # Run again, and once more after that, the week throws no dice and takes its share once.
        with mock.patch.object(currency_services._DRAIN_RNG, "randint", return_value=1) as thrown:
            assert (run_purse_drains(), run_purse_drains()) == (2, 0)
        assert thrown.call_args_list == []

        kept = {row.character_sheet_id: row.percent_drawn for row in PurseDrainWeek.objects.all()}
        assert sorted(kept.values()) == sorted(draws)
        base = opening + income if whole else opening
        for holder in holders:
            assert _purse_of(holder) == opening + income - base * kept[holder.pk] // 100
        assert _purse_of(late) == opening
