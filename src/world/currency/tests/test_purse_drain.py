"""Somehow Always Broke: weekly purse-drain snapshot + drain (#2613)."""

from unittest import mock

from django.test import TestCase
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.currency import services as currency_services
from world.currency.models import (
    CurrencyInstrumentDetails,
    CurrencyTransfer,
    DistinctionPurseDrain,
    PurseDrainWeek,
)
from world.currency.services import (
    draw_drain_percent,
    get_or_create_purse,
    run_purse_drains,
    snapshot_purse_drains,
    transfer,
)
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.game_clock.models import GameSeason, GameWeek


class PurseDrainTests(TestCase):
    """The two-band drain leaves a holder with exactly this week's income."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.season = GameSeason.objects.create(number=1, name="Season 1")
        cls.week = GameWeek.objects.create(
            number=1, season=cls.season, is_current=True, started_at=timezone.now()
        )

    def _make_holder(self, *, balance: int, percent: int = 100, floor: int = 0):
        """A sheet holding a full-drain distinction, with a funded purse."""
        sheet = CharacterSheetFactory()
        distinction = DistinctionFactory(cost_per_rank=-50, max_rank=1)
        DistinctionPurseDrain.objects.create(
            distinction=distinction, drain_percent=percent, floor_coppers=floor
        )
        CharacterDistinctionFactory(character=sheet, distinction=distinction)
        purse = get_or_create_purse(sheet)
        purse.balance = balance
        purse.save(update_fields=["balance"])
        return sheet, purse

    def _run_week(self):
        """SNAPSHOT then DRAIN, the way the cron fires them in-tick."""
        snapshot_purse_drains()
        return run_purse_drains()

    def _balance(self, purse) -> int:
        purse.refresh_from_db()
        return purse.balance

    # --- core algebra ---

    def test_snapshot_records_opening_balance(self) -> None:
        sheet, _ = self._make_holder(balance=500)
        created = snapshot_purse_drains()
        self.assertEqual(created, 1)
        row = PurseDrainWeek.objects.get(character_sheet=sheet, game_week=self.week)
        self.assertEqual(row.opening_balance, 500)
        self.assertIsNone(row.drained_at)

    def test_full_drain_with_no_income_or_outflow_empties_purse(self) -> None:
        _, purse = self._make_holder(balance=500)
        self._run_week()
        self.assertEqual(self._balance(purse), 0)

    def test_income_after_snapshot_survives_the_drain(self) -> None:
        # S=500 hoard; +300 income lands after the snapshot. O=0.
        # drain = S - O = 500, leaving exactly the 300 income.
        _, purse = self._make_holder(balance=500)
        snapshot_purse_drains()
        transfer(amount=300, reason="wages", to_purse=purse)
        run_purse_drains()
        self.assertEqual(self._balance(purse), 300)

    def test_outflows_come_out_of_the_hoard_not_the_paycheck(self) -> None:
        # S=500, then 200 upkeep leaves, then 300 income lands.
        # O=200 so drain = 500 - 200 = 300; final balance = 500 - 200 + 300 - 300 = 300.
        _, purse = self._make_holder(balance=500)
        snapshot_purse_drains()
        transfer(amount=200, reason="upkeep", from_purse=purse)
        transfer(amount=300, reason="wages", to_purse=purse)
        run_purse_drains()
        self.assertEqual(self._balance(purse), 300)

    def test_voluntary_spend_and_upkeep_are_interchangeable(self) -> None:
        # Same numbers as above but the 200 is a purchase, not upkeep — identical result.
        _, purse = self._make_holder(balance=500)
        snapshot_purse_drains()
        transfer(amount=200, reason="bought a hat", from_purse=purse)
        transfer(amount=300, reason="wages", to_purse=purse)
        run_purse_drains()
        self.assertEqual(self._balance(purse), 300)

    def test_outspending_the_hoard_clamps_to_zero_drain(self) -> None:
        # S=500, spend 600 (income 400 first so the purse can afford it), O=600.
        # S - O = -100 → clamps to 0, no drain. Final = 500 + 400 - 600 = 300.
        _, purse = self._make_holder(balance=500)
        snapshot_purse_drains()
        transfer(amount=400, reason="wages", to_purse=purse)
        transfer(amount=600, reason="spree", from_purse=purse)
        drained = run_purse_drains()
        self.assertEqual(self._balance(purse), 300)
        self.assertEqual(drained, 0)

    # --- config knobs (sibling distinctions) ---

    def test_partial_percent_drains_a_fraction(self) -> None:
        _, purse = self._make_holder(balance=1000, percent=50)
        self._run_week()
        self.assertEqual(self._balance(purse), 500)

    def test_floor_is_never_breached(self) -> None:
        _, purse = self._make_holder(balance=1000, floor=200)
        self._run_week()
        self.assertEqual(self._balance(purse), 200)

    # --- ledger + non-goals ---

    def test_drain_writes_an_audited_sink_row(self) -> None:
        _, purse = self._make_holder(balance=500)
        self._run_week()
        sink = CurrencyTransfer.objects.filter(
            from_purse=purse, to_purse__isnull=True, to_treasury__isnull=True
        ).latest("created_at")
        self.assertEqual(sink.amount, 500)

    def test_drain_sink_does_not_inflate_next_weeks_outflows(self) -> None:
        # Week 1 drains 500. Week 2 snapshot opens a fresh window that must not
        # count last week's drain transfer as an outflow.
        sheet, purse = self._make_holder(balance=500)
        self._run_week()
        # Flip week 1 off before week 2 on — the is_current partial unique
        # constraint forbids two current weeks even momentarily.
        self.week.is_current = False
        self.week.save(update_fields=["is_current"])
        week2 = GameWeek.objects.create(
            number=2, season=self.season, is_current=True, started_at=timezone.now()
        )
        purse.balance = 800
        purse.save(update_fields=["balance"])
        self._run_week()
        row = PurseDrainWeek.objects.get(character_sheet=sheet, game_week=week2)
        self.assertEqual(row.outflows, 0)
        self.assertEqual(self._balance(purse), 0)

    def test_non_holder_is_untouched(self) -> None:
        sheet = CharacterSheetFactory()
        purse = get_or_create_purse(sheet)
        purse.balance = 500
        purse.save(update_fields=["balance"])
        self._run_week()
        self.assertEqual(self._balance(purse), 500)
        self.assertFalse(PurseDrainWeek.objects.filter(character_sheet=sheet).exists())

    def test_zero_balance_drains_cleanly_without_a_sink_row(self) -> None:
        _, purse = self._make_holder(balance=0)
        before = CurrencyTransfer.objects.count()
        self._run_week()
        self.assertEqual(self._balance(purse), 0)
        self.assertEqual(CurrencyTransfer.objects.count(), before)

    # --- lifecycle guards ---

    def test_distinction_acquired_after_snapshot_is_skipped_this_week(self) -> None:
        # No snapshot row exists for a holder who gained the distinction mid-week.
        _, purse = self._make_holder(balance=500)
        PurseDrainWeek.objects.all().delete()  # simulate: snapshot ran before they qualified
        drained = run_purse_drains()
        self.assertEqual(drained, 0)
        self.assertEqual(self._balance(purse), 500)

    def test_snapshot_is_idempotent(self) -> None:
        self._make_holder(balance=500)
        self.assertEqual(snapshot_purse_drains(), 1)
        self.assertEqual(snapshot_purse_drains(), 0)
        self.assertEqual(PurseDrainWeek.objects.count(), 1)

    def test_drain_is_not_repeated_on_a_second_run(self) -> None:
        _, purse = self._make_holder(balance=500)
        self._run_week()
        transfer(amount=200, reason="wages", to_purse=purse)
        # A second drain pass this week must be a no-op (row already drained).
        drained = run_purse_drains()
        self.assertEqual(drained, 0)
        self.assertEqual(self._balance(purse), 200)

    def test_physical_coin_instruments_are_not_drained(self) -> None:
        # CurrencyInstrumentDetails are ItemInstances (possessions) — the purse
        # drain must never touch them. Guards the deliberate laundering route.
        self._make_holder(balance=0)
        self._run_week()
        # No instrument rows created or destroyed by the drain path.
        self.assertEqual(CurrencyInstrumentDetails.objects.count(), 0)

    def test_snapshot_query_count_is_flat_across_holders(self) -> None:
        # The snapshot's holder/purse fetch must not be per-holder — same query
        # count for one holder as for five (bulk_create, no N+1). The drain
        # itself is unavoidably linear: each holder gets an atomic transfer and
        # a narrative message, which cannot be bulked.
        self._make_holder(balance=500)
        with self.assertNumQueries(7):
            snapshot_purse_drains()
        PurseDrainWeek.objects.all().delete()
        for _ in range(4):
            self._make_holder(balance=500)
        with self.assertNumQueries(7):
            snapshot_purse_drains()


class RandomWholePurseDrainTests(TestCase):
    """The two settings of #5381 on a drain.

    The card table's note: "Somehow Always Broke takes a random 1 to 100% each week from the
    whole purse, that week's income included."

    U-keep: module tests of the weekly drain's two settings; the cron's own journey covers
    the week.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.season = GameSeason.objects.create(number=1, name="Season 1")
        cls.week = GameWeek.objects.create(
            number=1, season=cls.season, is_current=True, started_at=timezone.now()
        )

    def _make_holder(
        self,
        *,
        balance: int,
        percent: int = 100,
        floor: int = 0,
        is_random: bool = False,
        takes_whole_purse: bool = False,
    ):
        sheet = CharacterSheetFactory()
        distinction = DistinctionFactory(cost_per_rank=-50, max_rank=1)
        DistinctionPurseDrain.objects.create(
            distinction=distinction,
            drain_percent=percent,
            floor_coppers=floor,
            is_random=is_random,
            takes_whole_purse=takes_whole_purse,
        )
        CharacterDistinctionFactory(character=sheet, distinction=distinction)
        purse = get_or_create_purse(sheet)
        purse.balance = balance
        purse.save(update_fields=["balance"])
        return sheet, purse

    def _balance(self, purse) -> int:
        purse.refresh_from_db()
        return purse.balance

    def _row(self, sheet) -> PurseDrainWeek:
        return PurseDrainWeek.objects.get(character_sheet=sheet, game_week=self.week)

    def _draws(self, *percents: int):
        """Pin the weekly dice to ``percents``, in order."""
        return mock.patch.object(currency_services._DRAIN_RNG, "randint", side_effect=percents)

    # --- neither setting: the drain it always was ---

    def test_with_neither_setting_only_the_carried_over_part_is_drained(self) -> None:
        sheet, purse = self._make_holder(balance=500)
        snapshot_purse_drains()
        transfer(amount=300, reason="wages", to_purse=purse)
        with self._draws() as dice:
            run_purse_drains()

        self.assertEqual(self._balance(purse), 300)
        self.assertIsNone(self._row(sheet).percent_drawn)
        dice.assert_not_called()

    # --- the whole purse ---

    def test_the_whole_purse_includes_the_weeks_income(self) -> None:
        # 500 carried over and 300 of wages: all 800 goes, where the plain drain left 300.
        _, purse = self._make_holder(balance=500, takes_whole_purse=True)
        snapshot_purse_drains()
        transfer(amount=300, reason="wages", to_purse=purse)
        run_purse_drains()

        self.assertEqual(self._balance(purse), 0)

    def test_the_whole_purse_at_a_fixed_percent(self) -> None:
        _, purse = self._make_holder(balance=500, percent=25, takes_whole_purse=True)
        snapshot_purse_drains()
        transfer(amount=300, reason="wages", to_purse=purse)
        run_purse_drains()

        # A quarter of the 800 held: 200.
        self.assertEqual(self._balance(purse), 600)

    def test_the_floor_still_holds_for_the_whole_purse(self) -> None:
        _, purse = self._make_holder(balance=500, floor=100, takes_whole_purse=True)
        snapshot_purse_drains()
        transfer(amount=300, reason="wages", to_purse=purse)
        run_purse_drains()

        self.assertEqual(self._balance(purse), 100)

    # --- the random share ---

    def test_a_random_week_takes_the_percent_it_drew(self) -> None:
        sheet, purse = self._make_holder(balance=500, is_random=True)
        snapshot_purse_drains()
        with self._draws(37) as dice:
            run_purse_drains()

        self.assertEqual(self._balance(purse), 500 - 500 * 37 // 100)
        self.assertEqual(self._row(sheet).percent_drawn, 37)
        dice.assert_called_once_with(1, 100)

    def test_the_draw_runs_from_one_to_the_configs_percent(self) -> None:
        self._make_holder(balance=500, percent=40, is_random=True)
        snapshot_purse_drains()
        with self._draws(12) as dice:
            run_purse_drains()

        dice.assert_called_once_with(1, 40)

    def test_each_holder_draws_their_own_percent(self) -> None:
        first_sheet, first = self._make_holder(balance=1000, is_random=True)
        second_sheet, second = self._make_holder(balance=1000, is_random=True)
        snapshot_purse_drains()
        with self._draws(10, 90):
            run_purse_drains()

        drawn = {self._row(first_sheet).percent_drawn, self._row(second_sheet).percent_drawn}
        self.assertEqual(drawn, {10, 90})
        self.assertEqual(sorted([self._balance(first), self._balance(second)]), [100, 900])

    def test_a_second_run_of_the_week_does_not_draw_again(self) -> None:
        _, purse = self._make_holder(balance=500, is_random=True)
        snapshot_purse_drains()
        with self._draws(20):
            run_purse_drains()
        with self._draws() as dice:
            run_purse_drains()

        dice.assert_not_called()
        self.assertEqual(self._balance(purse), 400)

    def test_a_week_that_failed_after_its_draw_keeps_the_percent_it_drew(self) -> None:
        sheet, purse = self._make_holder(balance=500, is_random=True)
        snapshot_purse_drains()
        # The first run draws 20 and then fails before anything is taken.
        with (
            self._draws(20),
            mock.patch.object(currency_services, "transfer", side_effect=RuntimeError("down")),
        ):
            run_purse_drains()
        self.assertEqual(self._balance(purse), 500)
        self.assertIsNone(self._row(sheet).drained_at)

        with self._draws() as dice:
            run_purse_drains()

        dice.assert_not_called()
        self.assertEqual(self._balance(purse), 400)
        self.assertEqual(self._row(sheet).percent_drawn, 20)

    # --- both: Somehow Always Broke ---

    def test_somehow_always_broke_takes_a_random_share_of_everything(self) -> None:
        _, purse = self._make_holder(balance=500, is_random=True, takes_whole_purse=True)
        snapshot_purse_drains()
        transfer(amount=300, reason="wages", to_purse=purse)
        with self._draws(50):
            run_purse_drains()

        # Half of the 800 held, the week's 300 included.
        self.assertEqual(self._balance(purse), 400)

    def test_a_draw_is_a_whole_percent_from_one_to_the_cap(self) -> None:
        for cap in (1, 2, 50, 100):
            for _ in range(50):
                self.assertIn(draw_drain_percent(cap), range(1, cap + 1))
