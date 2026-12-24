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
from itertools import pairwise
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
    seed_kudos_difficulty_weights,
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
AWARD_XP = "world.progression.services.awards.award_xp"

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


class AKudosBalanceIsWhatWasPaidLessWhatWasClaimed(HypothesisTestCase):
    def _a_player(self, held: int = 0) -> None:
        """A player who holds ``held`` kudos, given in one award."""
        _flush()
        self.account = AccountFactory()
        self.source = KudosSourceCategoryFactory()
        if held:
            award_kudos(self.account, held, self.source, "For a kind scene")

    def _balance(self) -> int:
        """The balance the database holds."""
        _flush()
        points = KudosPointsData.objects.filter(account=self.account).first()
        return points.current_available if points else 0

    def _xp(self) -> int:
        pool = ExperiencePointsData.objects.filter(account=self.account).first()
        return pool.current_available if pool else 0

    @settings(max_examples=25, deadline=None)
    @given(awards=st.lists(st.integers(-5, 60), min_size=1, max_size=5))
    @example(awards=[25])
    @example(awards=[10, 15])
    @example(awards=[0])
    @example(awards=[-5])
    @example(awards=[10, 0, -5, 15])
    def test_an_award_adds_its_amount_and_one_that_is_not_positive_is_refused(
        self, awards: list[int]
    ) -> None:
        self._a_player()
        held = 0
        for amount in awards:
            if amount > 0:
                award_kudos(self.account, amount, self.source, "For a kind scene")
                held += amount
            else:
                with self.assertRaisesRegex(ValueError, "must be positive"):
                    award_kudos(self.account, amount, self.source, "For nothing")
            self.assertEqual(self._balance(), held)

    @settings(max_examples=30, deadline=None)
    @given(
        units=st.integers(1, 10),
        odd=st.integers(0, 11),
        cost=st.integers(1, 12),
        reward=st.integers(1, 6),
        left=st.integers(0, 60),
    )
    # 10, 25 and 50 at ten for five; 50 at one for one, all there is; 10 at two for one.
    @example(units=1, odd=0, cost=10, reward=5, left=0)
    @example(units=2, odd=5, cost=10, reward=5, left=0)
    @example(units=5, odd=0, cost=10, reward=5, left=50)
    @example(units=50, odd=0, cost=1, reward=1, left=0)
    @example(units=5, odd=0, cost=2, reward=1, left=0)
    def test_a_claim_takes_its_amount_and_pays_its_whole_units(
        self, units: int, odd: int, cost: int, reward: int, left: int
    ) -> None:
        """A claim pays ``reward`` XP for each whole ``cost`` in it, and takes the whole amount,
        the odd kudos too."""
        amount = units * cost + min(odd, cost - 1)
        self._a_player(held=amount + left)
        category = KudosClaimCategoryFactory(kudos_cost=cost, reward_amount=reward)
        self.assertEqual(
            claim_kudos_for_xp(self.account, amount, category).xp_awarded, units * reward
        )
        self.assertEqual(self._balance(), left)
        self.assertEqual(self._xp(), units * reward)

    @settings(max_examples=30, deadline=None)
    @given(
        earned=st.integers(0, 100), claimed=st.integers(0, 60), over=st.integers(1, 50) | st.just(0)
    )
    # 70 left of 100: 80 is too much and 70 is not. 50 of 30, 10 of 5, and one too many.
    @example(earned=100, claimed=30, over=10)
    @example(earned=100, claimed=30, over=0)
    @example(earned=30, claimed=0, over=20)
    @example(earned=5, claimed=0, over=5)
    @example(earned=5, claimed=0, over=1)
    def test_a_claim_over_the_balance_is_refused_and_takes_nothing(
        self, earned: int, claimed: int, over: int
    ) -> None:
        """What was earned less what was claimed can be claimed, and not one more."""
        claimed = min(claimed, earned)
        self._a_player()
        KudosPointsData.objects.create(
            account=self.account, total_earned=earned, total_claimed=claimed
        )
        category = KudosClaimCategoryFactory(kudos_cost=1, reward_amount=1)
        held = earned - claimed
        self.assertEqual(self._balance(), held)
        if over:
            with self.assertRaisesRegex(InsufficientKudosError, "Insufficient kudos"):
                claim_kudos(self.account, held + over, category, "Too much")
            with self.assertRaises(InsufficientKudosError):
                claim_kudos_for_xp(self.account, held + over, category)
        elif held:
            claim_kudos(self.account, held, category, "All of it")
        self.assertEqual(self._balance(), held if over else 0)

    def test_a_claim_too_small_to_pay_is_refused_and_takes_nothing(self) -> None:
        """Less than one unit's cost, with the kudos to pay for it."""
        for amount, cost, reward in ((9, 10, 5), (10, 100, 1), (50, 100, 1), (99, 100, 1)):
            with self.subTest(amount=amount, cost=cost):
                self._a_player(held=amount)
                category = KudosClaimCategoryFactory(kudos_cost=cost, reward_amount=reward)
                with self.assertRaisesRegex(ValueError, "not enough for any XP"):
                    claim_kudos_for_xp(self.account, amount, category)
                self.assertEqual(self._balance(), amount)
                self.assertEqual(self._xp(), 0)

    def test_a_claim_whose_xp_fails_is_undone(self) -> None:
        """The claim and the XP are "a single atomic transaction"."""
        self._a_player(held=10)
        category = KudosClaimCategoryFactory(kudos_cost=1, reward_amount=1)
        failure = patch(AWARD_XP, side_effect=RuntimeError("the XP could not be written"))
        with failure, self.assertRaises(RuntimeError):
            claim_kudos_for_xp(self.account, 10, category)
        self.assertEqual(self._balance(), 10)
        self.assertFalse(KudosTransaction.objects.filter(account=self.account, amount=-10).exists())

    def test_a_claim_of_nothing_is_refused(self) -> None:
        """ "Claim amount must be positive", with kudos to spare."""
        self._a_player(held=10)
        category = KudosClaimCategoryFactory(kudos_cost=1, reward_amount=1)
        for amount in (0, -1, -10):
            with self.subTest(amount=amount):
                with self.assertRaisesRegex(ValueError, "Claim amount must be positive"):
                    claim_kudos(self.account, amount, category, "For nothing")
                self.assertEqual(self._balance(), 10)

    @settings(max_examples=25, deadline=None)
    @given(
        moves=st.lists(
            st.tuples(st.sampled_from(["award", "claim"]), st.integers(1, 60)), max_size=8
        )
    )
    @example(moves=[("award", 50), ("claim", 20)])
    @example(moves=[("award", 10), ("claim", 10)])
    @example(moves=[("award", 25), ("claim", 9), ("claim", 25), ("claim", 1), ("award", 9)])
    def test_every_movement_leaves_one_record_that_names_what_it_was_for(
        self, moves: list[tuple[str, int]]
    ) -> None:
        """An award's record holds its amount, its source and who gave it; a claim's holds the
        amount taken and the category; the XP a claim bought is recorded as a kudos claim. A
        refused claim leaves no record."""
        self._a_player()
        giver = AccountFactory()
        category = KudosClaimCategoryFactory(kudos_cost=1, reward_amount=2)
        held = 0
        records = []
        for move, amount in moves:
            if move == "award":
                award_kudos(self.account, amount, self.source, "For a scene", awarded_by=giver)
                held += amount
                records.append((amount, self.source.pk, None, giver.pk))
            elif amount <= held:
                claim_kudos_for_xp(self.account, amount, category)
                held -= amount
                records.append((-amount, None, category.pk, None))
            else:
                with self.assertRaises(InsufficientKudosError):
                    claim_kudos_for_xp(self.account, amount, category)
        rows = KudosTransaction.objects.filter(account=self.account).order_by("pk")
        self.assertEqual(
            list(
                rows.values_list(
                    "amount", "source_category_id", "claim_category_id", "awarded_by_id"
                )
            ),
            records,
        )
        self.assertEqual(
            list(
                XPTransaction.objects.filter(account=self.account)
                .order_by("pk")
                .values_list("amount", "reason")
            ),
            [(-row[0] * 2, ProgressionReason.KUDOS_CLAIM) for row in records if row[0] < 0],
        )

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
    def test_an_award_has_a_source_a_claim_has_a_category_and_neither_is_zero(self) -> None:
        """A record is good only as an award with a source alone, or a claim with a claim
        category alone, and a bad one is refused in the sentence that names the reason."""
        zero = "amount cannot be zero"
        no_source = "must have a source_category"
        no_category = "must have a claim_category"
        both = "cannot have both"
        for amount, sourced, claimed, refusal in (
            (5, True, False, None),
            (5, False, False, no_source),
            (5, False, True, no_source),
            (5, True, True, both),
            (-10, False, True, None),
            (-10, False, False, no_category),
            (-10, True, False, no_category),
            (-10, True, True, both),
            (0, True, False, zero),
            (0, False, True, zero),
        ):
            with self.subTest(amount=amount, sourced=sourced, claimed=claimed):
                record = KudosTransaction(
                    account=AccountFactory(),
                    amount=amount,
                    source_category=KudosSourceCategoryFactory() if sourced else None,
                    claim_category=KudosClaimCategoryFactory() if claimed else None,
                    description="A record staff wrote",
                )
                if refusal is None:
                    record.full_clean()
                else:
                    with self.assertRaisesRegex(ValidationError, refusal):
                        record.full_clean()

    @settings(max_examples=25, deadline=None)
    @given(earned=st.integers(0, 60), claimed=st.integers(0, 60))
    @example(earned=50, claimed=60)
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
    @settings(max_examples=25, deadline=None)
    @given(
        weights=st.dictionaries(
            st.sampled_from(DifficultyChoice.values),
            st.decimals("0.05", "9.99", places=2),
        )
    )
    @example(weights={})
    @example(weights={"easy": Decimal("1.50")})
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

    def test_the_default_weights_fall_as_the_difficulty_rises(self) -> None:
        """ "Lower difficulty (trivial/easy) → higher multiplier", and seeding them again adds no
        row and leaves alone one staff changed."""
        _flush()
        KudosDifficultyWeight.objects.all().delete()
        seed_kudos_difficulty_weights()
        bands = ["trivial", "easy", "normal", "hard", "daunting"]
        weights = [KudosDifficultyWeight.weight_for(band) for band in bands]
        for easier, harder in pairwise(weights):
            self.assertGreater(easier, harder)

        tuned = KudosDifficultyWeight.objects.get(difficulty_choice="hard")
        tuned.multiplier = Decimal("0.75")
        tuned.save()
        seed_kudos_difficulty_weights()
        _flush()
        self.assertEqual(KudosDifficultyWeight.objects.count(), 5)
        self.assertEqual(KudosDifficultyWeight.weight_for("hard"), Decimal("0.75"))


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
    # One player twice, two players once, and a new week that starts from nothing.
    @example(weeks=[[(0, 5), (0, 3)], [(1, 4)]], runs=2)
    @example(weeks=[[(0, 7)], [(1, 4)]], runs=1)
    @example(weeks=[[(0, 1)] * 4], runs=2)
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

    def test_a_new_week_starts_from_nothing_even_when_the_last_was_never_paid(self) -> None:
        _flush()
        account, first, second = (AccountFactory() for _ in range(3))
        accrue(account, first, Decimal(7))

        advance_game_week()
        ledger = accrue(account, second, Decimal(4))

        ledger.refresh_from_db()
        self.assertEqual((ledger.pending_points, ledger.distinct_initiators), (4, 1))
