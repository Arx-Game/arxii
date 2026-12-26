"""Fuzz: the XP an account holds, what each character earned and cost, and what a level costs.

The rules come from the text beside the services (#3748, ADR-0053, ADR-0288):

- "XP is earned, held and spent by the account"; every movement also "says which character it
  was about". "The character ledger is attribution, not a second pool": a character's spend
  "may exceed" what was earned on them, "because a player can pour XP earned on one character
  into another". A story reward "pays the GM's account for running a scene, not a character",
  so it is credited to nobody.
- "Returns None for a free purchase, so callers can keep authoring zero-cost unlocks without a
  phantom transaction", and a purchase the pool cannot cover is refused with what it needed and
  what there was.
- Unspent creation points become XP at the rate, in "a pool locked to its character", which is
  never overdrawn (``world/progression/services/cg_conversion.py``).
- A class level costs its chart's entry times the class's modifier: "100 = normal, 150 = 50%
  more expensive, 80 = 20% cheaper" (``ClassXPCost``).

The oracles keep their own running totals and never read them back from the code.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.progression.exceptions import InsufficientXPError
from world.progression.models import (
    CharacterXP,
    CharacterXPTransaction,
    ClassLevelUnlock,
    ClassXPCost,
    ExperiencePointsData,
    XPCostChart,
    XPCostEntry,
    XPTransaction,
)
from world.progression.selectors import character_xp_ledger
from world.progression.services import (
    award_cg_conversion_xp,
    award_xp,
    calculate_level_up_requirements,
    spend_xp_for_character,
)
from world.progression.types import ProgressionReason
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory

few = settings(max_examples=25, deadline=None)


def _flush() -> None:
    """Drop the rows an earlier example left in memory; its database rows are gone."""
    for model in (
        CharacterXP,
        CharacterXPTransaction,
        ClassLevelUnlock,
        ClassXPCost,
        ExperiencePointsData,
        XPCostChart,
        XPCostEntry,
        XPTransaction,
    ):
        model.flush_instance_cache()


#: One movement: an award to the player, or a purchase, and which of the player's two
#: characters it was about. An award may be about neither.
xp_moves = st.lists(
    st.one_of(
        st.tuples(st.just("award"), st.integers(-2, 60), st.sampled_from([0, 1, None])),
        st.tuples(st.just("spend"), st.integers(-2, 60), st.sampled_from([0, 1])),
    ),
    max_size=8,
)


class XPIsTheAccountsAndEachCharacterKeepsItsTally(HypothesisTestCase):
    @few
    @given(moves=xp_moves)
    # Earned on one character and all of it spent on the other, then one point too many.
    @example(moves=[("award", 40, 0), ("spend", 40, 1), ("spend", 1, 0)])
    # A story reward is nobody's, and still buys.
    @example(moves=[("award", 25, None), ("spend", 26, 0), ("spend", 25, 0)])
    @example(moves=[("award", 0, 0), ("award", -2, 0), ("spend", 0, 0), ("spend", -2, 1)])
    def test_the_pool_and_the_two_tallies_follow_every_movement(
        self, moves: list[tuple[str, int, int | None]]
    ) -> None:
        """Given any order of awards and purchases for a player of two characters: the pool is
        what was awarded less what was spent, whichever character either was about; each
        character's tally holds what was earned on them and what was spent on them, and
        spending is not held to earning; an award about no character is in no tally. An award
        of nothing is refused, a purchase of nothing leaves no record, and a purchase over the
        pool is refused, says what it needed and what there was, and changes nothing."""
        _flush()
        account = AccountFactory()
        sheets = [CharacterSheetFactory(), CharacterSheetFactory()]
        player = PlayerDataFactory(account=account)
        for sheet in sheets:
            entry = RosterEntryFactory(character_sheet=sheet)
            RosterTenureFactory(roster_entry=entry, player_data=player)
        pool = 0
        earned = [0, 0]
        spent = [0, 0]
        records: list[tuple[int, int | None, str]] = []
        for move, amount, about in moves:
            sheet = None if about is None else sheets[about]
            if move == "award" and amount <= 0:
                with self.assertRaisesRegex(ValueError, "must be positive"):
                    award_xp(account, amount, character=sheet)
            elif move == "award":
                award_xp(
                    account, amount, ProgressionReason.GM_AWARD, "Well played", character=sheet
                )
                pool += amount
                if about is not None:
                    earned[about] += amount
                records.append((amount, about, ProgressionReason.GM_AWARD))
            elif amount <= 0:
                self.assertIsNone(spend_xp_for_character(sheet, amount, "A gift"))
            elif amount > pool:
                with self.assertRaises(InsufficientXPError) as refused:
                    spend_xp_for_character(sheet, amount, "Too dear")
                self.assertEqual(
                    (refused.exception.required, refused.exception.available), (amount, pool)
                )
            else:
                spend_xp_for_character(sheet, amount, "A new level")
                pool -= amount
                spent[about] += amount
                records.append((-amount, about, ProgressionReason.XP_PURCHASE))

            tracker = ExperiencePointsData.objects.filter(account=account).first()
            self.assertEqual(tracker.current_available if tracker else 0, pool, moves)

        rows = XPTransaction.objects.filter(account=account).order_by("pk")
        pks = [sheet.pk for sheet in sheets]
        self.assertEqual(
            list(rows.values_list("amount", "character_id", "reason")),
            [
                (amount, None if about is None else pks[about], reason)
                for amount, about, reason in records
            ],
        )
        for index, sheet in enumerate(sheets):
            ledger = character_xp_ledger(sheet)
            self.assertEqual(
                (ledger.earned, ledger.spent, ledger.locked), (earned[index], spent[index], 0)
            )
            self.assertEqual(
                list(
                    CharacterXPTransaction.objects.filter(character=sheet)
                    .order_by("pk")
                    .values_list("amount", "reason")
                ),
                [(amount, reason) for amount, about, reason in records if about == index],
            )
        # An award about nobody is in no tally at all, not only in neither of these two.
        self.assertEqual(
            CharacterXPTransaction.objects.count(),
            sum(1 for _amount, about, _reason in records if about is not None),
        )


class APoolIsNeverOverdrawn(HypothesisTestCase):
    @few
    @given(
        locked=st.booleans(),
        opening=st.integers(0, 40),
        moves=st.lists(st.tuples(st.booleans(), st.integers(1, 40)), max_size=6),
    )
    @example(locked=True, opening=30, moves=[(False, 31), (False, 30), (False, 1)])
    @example(locked=True, opening=20, moves=[(False, 21), (False, 20)])
    @example(locked=True, opening=10, moves=[(True, 20), (False, 10)])
    @example(locked=False, opening=30, moves=[(False, 31), (True, 1), (False, 31)])
    @example(locked=False, opening=100, moves=[(False, 50), (False, 20), (False, 40)])
    @example(locked=False, opening=100, moves=[(False, 50), (True, 25), (False, 60)])
    def test_a_spend_past_the_pool_is_refused_and_takes_nothing(
        self, locked: bool, opening: int, moves: list[tuple[bool, int]]
    ) -> None:
        """Both pools of XP, the account's and the one creation points lock to a character,
        pay a spend they hold in full and refuse one they do not, untouched. What was ever
        earned only grows by an award, and what was ever spent only by a spend."""
        _flush()
        if locked:
            pool = CharacterXP.objects.create(
                character=CharacterSheetFactory(), total_earned=opening, transferable=False
            )
        else:
            pool = ExperiencePointsData.objects.create(
                account=AccountFactory(), total_earned=opening
            )
        earned, spent = opening, 0
        for is_award, amount in moves:
            if is_award:
                pool.award_xp(amount)
                earned += amount
            else:
                covered = amount <= earned - spent
                self.assertEqual(pool.can_spend(amount), covered)
                self.assertEqual(pool.spend_xp(amount), covered)
                spent += amount if covered else 0
            pool.refresh_from_db()
            self.assertEqual((pool.total_earned, pool.total_spent), (earned, spent))
            self.assertEqual(pool.current_available, earned - spent)

    @few
    @given(earned=st.integers(0, 60), spent=st.integers(0, 60))
    @example(earned=5, spent=5)
    @example(earned=5, spent=6)
    @example(earned=5, spent=10)
    @example(earned=50, spent=60)
    def test_a_row_staff_edit_by_hand_keeps_the_same_rule(self, earned: int, spent: int) -> None:
        """An account's row and a locked row spent past what they earned are refused. A
        character's tally is no pool, so the same numbers are good there."""
        sheet = CharacterSheetFactory()
        numbers = {"total_earned": earned, "total_spent": spent}
        pools = (
            ExperiencePointsData(account=AccountFactory(), **numbers),
            CharacterXP(character=sheet, transferable=False, **numbers),
        )
        for pool in pools:
            if spent <= earned:
                pool.full_clean()
            else:
                with self.assertRaises(ValidationError):
                    pool.full_clean()
        CharacterXP(character=sheet, transferable=True, **numbers).full_clean()

    @few
    @given(unspent=st.integers(-5, 60), rate=st.integers(1, 5))
    @example(unspent=0, rate=2)
    @example(unspent=-5, rate=2)
    @example(unspent=1, rate=2)
    @example(unspent=15, rate=2)
    @example(unspent=10, rate=3)
    def test_unspent_creation_points_become_locked_xp_at_the_rate(
        self, unspent: int, rate: int
    ) -> None:
        """Each point left over becomes ``rate`` XP that only this character can use, with one
        record of the conversion. Nothing left over leaves nothing."""
        _flush()
        sheet = CharacterSheetFactory()
        award_cg_conversion_xp(sheet.character, remaining_cg_points=unspent, conversion_rate=rate)

        owed = sum(rate for _point in range(unspent))
        ledger = character_xp_ledger(sheet)
        self.assertEqual((ledger.earned, ledger.spent, ledger.locked), (0, 0, owed))
        self.assertEqual(CharacterXP.objects.filter(character=sheet).count(), 1 if owed else 0)
        self.assertEqual(
            list(
                CharacterXPTransaction.objects.filter(character=sheet).values_list(
                    "amount", "reason", "transferable"
                )
            ),
            [(owed, ProgressionReason.CG_CONVERSION, False)] if owed else [],
        )


class ALevelCostsItsChartTimesTheClass(HypothesisTestCase):
    @few
    @given(
        level=st.integers(0, 4),
        wanted=st.integers(1, 5),
        authored=st.booleans(),
        hundreds=st.integers(0, 5),
        percent=st.integers(50, 200),
    )
    # The level she has, the next one, and the next with nothing authored for it.
    @example(level=2, wanted=2, authored=True, hundreds=1, percent=100)
    @example(level=2, wanted=1, authored=True, hundreds=1, percent=100)
    @example(level=2, wanted=3, authored=True, hundreds=1, percent=100)
    @example(level=2, wanted=3, authored=True, hundreds=1, percent=150)
    @example(level=2, wanted=3, authored=False, hundreds=1, percent=100)
    @example(level=0, wanted=1, authored=True, hundreds=3, percent=80)
    @example(level=0, wanted=2, authored=False, hundreds=1, percent=100)
    def test_a_level_names_its_price_or_why_it_has_none(
        self, level: int, wanted: int, authored: bool, hundreds: int, percent: int
    ) -> None:
        """A level a character already has is refused as that, a level staff authored no unlock
        for as that, and any other costs ``percent`` of what the chart says. Level 0 is a
        character with no level in the class."""
        _flush()
        sheet = CharacterSheetFactory()
        character_class = CharacterClassFactory()
        if level:
            CharacterClassLevelFactory(
                character=sheet, character_class=character_class, level=level
            )
        if authored:
            ClassLevelUnlock.objects.create(character_class=character_class, target_level=wanted)
        chart = XPCostChart.objects.create(name="Levels")
        XPCostEntry.objects.create(chart=chart, level=wanted, xp_cost=hundreds * 100)
        ClassXPCost.objects.create(
            character_class=character_class, cost_chart=chart, cost_modifier=percent
        )

        answer = calculate_level_up_requirements(sheet.character, character_class, wanted)

        if wanted <= level:
            self.assertIn(f"already level {level}", answer["error"])
        elif not authored:
            self.assertIn("No unlock found", answer["error"])
        else:
            self.assertEqual(answer["xp_cost"], hundreds * percent)
            self.assertTrue(answer["requirements_met"])
