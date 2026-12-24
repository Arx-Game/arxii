"""Fuzz: the kudos a player is paid, what they buy, and the weekly good-sport grant.

The rules come from the text beside the models and services, not from what they return:

- "Kudos can be claimed/converted to XP": a claim category says "how many kudos required for
  one unit of reward" and "how much reward is granted per kudos_cost spent", so only whole
  units pay. A claim that would pay nothing, that is not a positive number or that is larger
  than the balance is refused, and "balance updates and audit trail creation happen together"
  (``world/progression/services/kudos.py``).
- An award "must have a source_category" and a claim "must have a claim_category", never both,
  and no transaction is zero (``KudosTransaction``).
- "Staff-tunable multiplier applied to base kudos amounts per difficulty band", 1 where staff
  wrote none (``KudosDifficultyWeight``).
- The good-sport grant (#1698): "The FIRST point of the week is guaranteed (100%); each further
  point is rolled at a lower chance, indexed by how many are already locked in this week; a
  FAILED roll does NOT lower the chance". The chances are 100, 80, 60, 40, 20 and then 10 for
  every later point, one roll for each act, ten points a week at most.

The oracles below write those numbers out and never ask the code for them.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.game_clock.week_services import advance_game_week
from world.progression.factories import (
    KudosClaimCategoryFactory,
    KudosDifficultyWeightFactory,
    KudosSourceCategoryFactory,
    WeeklySocialEngagementFactory,
)
from world.progression.models import (
    ExperiencePointsData,
    KudosDifficultyWeight,
    KudosPointsData,
    KudosTransaction,
    WeeklySocialEngagement,
    XPTransaction,
)
from world.progression.seeds import seed_social_engagement_kudos_category
from world.progression.services import (
    InsufficientKudosError,
    award_kudos,
    claim_kudos,
    claim_kudos_for_xp,
)
from world.progression.services.engagement import accrue, grant_social_engagement_kudos
from world.progression.types import ProgressionReason
from world.scenes.action_constants import DifficultyChoice

ROLL = "world.progression.services.engagement.random.random"

#: The chance in percent of each good-sport point of a week, first to tenth and last.
POINT_CHANCES = (100, 80, 60, 40, 20, 10, 10, 10, 10, 10)


def _flush() -> None:
    """Drop the rows an earlier example left in memory; its database rows are gone."""
    for model in (
        ExperiencePointsData,
        KudosDifficultyWeight,
        KudosPointsData,
        KudosTransaction,
        WeeklySocialEngagement,
        XPTransaction,
    ):
        model.flush_instance_cache()


amounts = st.integers(-3, 60)
kudos_moves = st.lists(st.tuples(st.sampled_from(["award", "claim"]), amounts), max_size=8)


class AKudosBalanceIsWhatWasPaidLessWhatWasClaimed(HypothesisTestCase):
    @settings(deadline=None)
    @given(moves=kudos_moves, cost=st.integers(1, 12), reward=st.integers(1, 6))
    # The whole balance, one more than is left, and one unit short of paying anything.
    @example(
        moves=[("award", 25), ("claim", 9), ("claim", 25), ("claim", 1), ("award", 9)],
        cost=10,
        reward=5,
    )
    @example(moves=[("award", 30), ("claim", 31), ("claim", 30)], cost=10, reward=5)
    @example(moves=[("award", 0), ("award", -5), ("claim", 0), ("claim", -10)], cost=1, reward=1)
    def test_a_claim_pays_whole_units_or_is_refused_and_moves_nothing(
        self, moves: list[tuple[str, int]], cost: int, reward: int
    ) -> None:
        """Given any order of awards and claims against a category that pays ``reward`` XP for
        every ``cost`` kudos: an award of a positive amount adds it, any other is refused. A
        claim pays ``reward`` for each whole ``cost`` in it and takes the whole amount. It is
        refused when it holds no whole unit or is more than the balance, and a refusal
        changes neither balance. The records of the two ledgers always sum to the two
        balances, and each record names what it was for."""
        _flush()
        account = AccountFactory()
        giver = AccountFactory()
        source = KudosSourceCategoryFactory()
        category = KudosClaimCategoryFactory(kudos_cost=cost, reward_amount=reward)
        held = 0
        xp = 0
        records: list[int] = []
        for move, amount in moves:
            if move == "award" and amount > 0:
                award_kudos(account, amount, source, "For a kind scene", awarded_by=giver)
                held += amount
                records.append(amount)
            elif move == "award":
                with self.assertRaisesRegex(ValueError, "must be positive"):
                    award_kudos(account, amount, source, "For nothing")
            elif amount < cost:
                with self.assertRaises(ValueError):
                    claim_kudos_for_xp(account, amount, category)
            elif amount > held:
                with self.assertRaises(InsufficientKudosError):
                    claim_kudos_for_xp(account, amount, category)
            else:
                units = len(range(cost, amount + 1, cost))
                self.assertEqual(
                    claim_kudos_for_xp(account, amount, category).xp_awarded, units * reward
                )
                held -= amount
                xp += units * reward
                records.append(-amount)

            points = KudosPointsData.objects.filter(account=account).first()
            self.assertEqual(points.current_available if points else 0, held)

        rows = list(KudosTransaction.objects.filter(account=account).order_by("pk"))
        self.assertEqual([row.amount for row in rows], records)
        for row in rows:
            paid_in = row.amount > 0
            self.assertEqual(row.source_category, source if paid_in else None)
            self.assertEqual(row.awarded_by, giver if paid_in else None)
            self.assertEqual(row.claim_category, None if paid_in else category)
        pool = ExperiencePointsData.objects.filter(account=account).first()
        self.assertEqual(pool.current_available if pool else 0, xp)
        xp_rows = XPTransaction.objects.filter(account=account)
        self.assertEqual(sum(row.amount for row in xp_rows), xp)
        self.assertTrue(all(row.reason == ProgressionReason.KUDOS_CLAIM for row in xp_rows))

    @settings(deadline=None)
    @given(amount=st.integers(-5, 0))
    @example(amount=0)
    def test_a_claim_of_nothing_is_refused(self, amount: int) -> None:
        """ "Claim amount must be positive", with kudos to spare."""
        _flush()
        account = AccountFactory()
        award_kudos(account, 10, KudosSourceCategoryFactory(), "For a kind scene")
        with self.assertRaisesRegex(ValueError, "must be positive"):
            claim_kudos(account, amount, KudosClaimCategoryFactory(), "For nothing")
        self.assertEqual(KudosPointsData.objects.get(account=account).current_available, 10)

    @settings(deadline=None)
    @given(wanted=st.integers(1, 200), cost=st.integers(1, 30), reward=st.integers(1, 30))
    @example(wanted=5, cost=10, reward=5)
    @example(wanted=6, cost=10, reward=5)
    def test_the_kudos_a_reward_needs_are_the_fewest_whole_units_that_reach_it(
        self, wanted: int, cost: int, reward: int
    ) -> None:
        """What a category asks for a wanted reward is a whole number of ``cost``, its units
        pay at least what is wanted, and one unit fewer would not."""
        needed = KudosClaimCategoryFactory.build(
            kudos_cost=cost, reward_amount=reward
        ).calculate_kudos_needed(wanted)
        units, left_over = divmod(needed, cost)
        self.assertEqual(left_over, 0)
        self.assertGreaterEqual(units * reward, wanted)
        self.assertLess((units - 1) * reward, wanted)


class AKudosRecordNamesWhatItWasFor(HypothesisTestCase):
    @settings(deadline=None)
    @given(amount=st.integers(-20, 20), sourced=st.booleans(), claimed=st.booleans())
    @example(amount=0, sourced=True, claimed=False)
    @example(amount=5, sourced=False, claimed=False)
    @example(amount=5, sourced=True, claimed=True)
    @example(amount=-10, sourced=False, claimed=False)
    @example(amount=-10, sourced=False, claimed=True)
    def test_an_award_has_a_source_a_claim_has_a_category_and_neither_is_zero(
        self, amount: int, sourced: bool, claimed: bool
    ) -> None:
        """A record is good only as an award with a source alone, or a claim with a claim
        category alone."""
        record = KudosTransaction(
            account=AccountFactory(),
            amount=amount,
            source_category=KudosSourceCategoryFactory() if sourced else None,
            claim_category=KudosClaimCategoryFactory() if claimed else None,
            description="A record staff wrote",
        )
        if (amount > 0 and sourced and not claimed) or (amount < 0 and claimed and not sourced):
            record.full_clean()
        else:
            with self.assertRaises(ValidationError):
                record.full_clean()

    @settings(deadline=None)
    @given(earned=st.integers(0, 50), claimed=st.integers(0, 50))
    @example(earned=50, claimed=50)
    @example(earned=50, claimed=51)
    def test_no_balance_is_claimed_past_what_was_earned(self, earned: int, claimed: int) -> None:
        """ "Total claimed cannot exceed total earned kudos", on a row staff edit by hand."""
        balance = KudosPointsData(
            account=AccountFactory(), total_earned=earned, total_claimed=claimed
        )
        if claimed <= earned:
            balance.full_clean()
        else:
            with self.assertRaises(ValidationError):
                balance.full_clean()


class ADifficultyBandWeighsWhatStaffWrote(HypothesisTestCase):
    @settings(deadline=None)
    @given(
        weights=st.dictionaries(
            st.sampled_from(DifficultyChoice.values),
            st.decimals("0.05", "9.99", places=2),
        )
    )
    @example(weights={})
    def test_a_band_reads_its_own_row_or_one(self, weights: dict[str, Decimal]) -> None:
        """Each band reads the multiplier staff wrote for it, and 1 where they wrote none."""
        _flush()
        KudosDifficultyWeight.objects.all().delete()
        for band, multiplier in weights.items():
            KudosDifficultyWeightFactory(difficulty_choice=band, multiplier=multiplier)
        for band in DifficultyChoice.values:
            self.assertEqual(
                KudosDifficultyWeight.weight_for(band), weights.get(band, Decimal(1)), band
            )


def _chance(points: int) -> int:
    """The chance of the next point of a week that already holds ``points``."""
    return POINT_CHANCES[min(points, len(POINT_CHANCES) - 1)]


def _rolls(misses_before_each_point: list[int]) -> list[float]:
    """The rolls of a week: before each point, that many rolls that only just miss its
    chance, then one that only just makes it. Nothing misses the guaranteed first point."""
    rolls: list[float] = []
    for index, misses in enumerate(misses_before_each_point):
        chance = _chance(index)
        if chance < 100:
            rolls.extend([chance / 100] * misses)
        rolls.append((chance - 1) / 100)
    return rolls


def _dice(rolls: list[float]) -> Iterator[float]:
    yield from rolls
    while True:  # every roll the week should not have made would pay
        yield 0.0


class AGoodSportIsPaidOnTheWeeklyCurve(HypothesisTestCase):
    def _account_with_acts(self, acts: int) -> object:
        account = AccountFactory()
        antagonist = AccountFactory()
        for _ in range(acts):
            accrue(account, antagonist, Decimal(1))
        return account

    def _kudos(self, account: object) -> int:
        points = KudosPointsData.objects.filter(account=account).first()
        return points.total_earned if points else 0

    @settings(max_examples=30, deadline=None)
    @given(misses=st.lists(st.integers(0, 2), max_size=13), unlucky_end=st.integers(0, 2))
    # The first point needs no luck, even in a week of the worst rolls.
    @example(misses=[0], unlucky_end=2)
    # A week that ends one hair short of each later point, down the curve.
    @example(misses=[0] * 2, unlucky_end=1)
    @example(misses=[0] * 3, unlucky_end=1)
    @example(misses=[0] * 4, unlucky_end=1)
    @example(misses=[0] * 5, unlucky_end=1)
    @example(misses=[0] * 9, unlucky_end=1)
    # Missing the second point twice leaves its chance at 80.
    @example(misses=[0, 2, 0], unlucky_end=0)
    # Three more acts than the week can pay for.
    @example(misses=[0] * 13, unlucky_end=0)
    @example(misses=[], unlucky_end=0)
    def test_each_point_lands_at_its_own_chance_however_often_it_was_missed(
        self, misses: list[int], unlucky_end: int
    ) -> None:
        """Given a week in which each point was missed any number of times by a roll of
        exactly its chance and then made by a roll one percent under it, and that ended on
        rolls that just miss the next: every made point is paid, up to ten, and no missed one.
        A week with no act pays nothing and is not marked paid."""
        _flush()
        seed_social_engagement_kudos_category()
        rolls = [*_rolls(misses), *([_chance(len(misses)) / 100] * unlucky_end if misses else [])]
        account = self._account_with_acts(len(rolls))
        if not rolls:
            WeeklySocialEngagementFactory(account=account)

        with patch(ROLL, side_effect=_dice(rolls)):
            paid = grant_social_engagement_kudos()

        self.assertEqual(self._kudos(account), min(len(misses), 10), rolls)
        self.assertEqual(paid, 1 if rolls else 0)
        ledger = WeeklySocialEngagement.objects.get(account=account)
        self.assertEqual(ledger.granted, bool(rolls))

    @settings(max_examples=30, deadline=None)
    @given(
        weeks=st.lists(
            st.lists(st.tuples(st.integers(0, 2), st.integers(1, 9)), max_size=12),
            min_size=1,
            max_size=3,
        ),
        runs=st.integers(1, 2),
    )
    @example(weeks=[[(0, 5), (0, 3)], [(1, 4)]], runs=2)
    @example(weeks=[[(0, 5), (1, 3)], []], runs=1)
    def test_a_week_counts_its_own_acts_and_is_paid_once(
        self, weeks: list[list[tuple[int, int]]], runs: int
    ) -> None:
        """Given weeks of acts, each from one of three other players and worth some credit,
        with the best luck and the weekly run made once or twice as each week closes: a
        week's ledger holds that week's credit and that week's different players only, a
        player who acted twice is one player, and the week pays a point an act up to ten,
        once."""
        _flush()
        seed_social_engagement_kudos_category()
        account = AccountFactory()
        others = [AccountFactory() for _ in range(3)]
        owed = 0
        for acts in weeks:
            for other, credit in acts:
                ledger = accrue(account, others[other], Decimal(credit))
            if acts:
                ledger.refresh_from_db()
                self.assertEqual(ledger.pending_points, sum(credit for _other, credit in acts))
                self.assertEqual(ledger.distinct_initiators, len({other for other, _c in acts}))
                self.assertFalse(ledger.granted)
            owed += min(len(acts), 10)
            with patch(ROLL, return_value=0.0):
                for _ in range(runs):
                    grant_social_engagement_kudos()
            self.assertEqual(self._kudos(account), owed, weeks)
            advance_game_week()
