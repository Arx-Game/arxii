"""Fuzz: what social fatigue costs by who is present, and how fatigue comes back (#5381 step 6).

The maintainer's rules, from the issue:

    Extrovert: "Social fatigue costs 10% less for each other character present, up to 90%."
    Introvert: "Social fatigue costs 50% less with nobody else or one other present, 40%
        less with two, 30% with three, 20% with four, 10% with five, and nothing beyond."
    Shy: "Social fatigue costs 50% more. Percentages add, so Shy and a 50% cut cancel."
    Present: "every other character in the room that has a sheet and is being played by
        someone at that moment."
    56. "Every 8 in-character hours a character regains 30% of capacity."
    57. "The first sleep of an in-character day wipes all fatigue."
    60. "Rest costs 25 action points and wipes all fatigue."
    66. "While the condition is on a character, the character regains 25%, 50% or 100%
        less mental fatigue. That covers the 8-hour regain, Sleep and Rest."

The schema note writes the two presence rows: "Extrovert is 10 a head up to 90, and
Introvert is 60 less 10 a head, held between 0 and 50." Each row here is authored as staff
would author it; the oracles are the card sentences above, never the row's own arithmetic
read back.

A wipe or a regain gives fatigue back and never takes it: whatever cards and conditions
a character has, no pool ends below 0 and no pool ends above where it began.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.constants import ActionCategory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionTemplateFactory,
)
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import SocialFatiguePresenceRule
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatigueConfig, FatiguePool
from world.fatigue.services import (
    fatigue_cost_for,
    recovered_fatigue,
    regain_fatigue,
    wipe_fatigue,
)
from world.fatigue.tests import setup_stat
from world.mechanics.constants import FATIGUE_COST_CATEGORY_NAME, FATIGUE_REGAIN_CATEGORY_NAME
from world.mechanics.test_helpers import grant_lever, lever_target
from world.quirks.tests.roll_setup import make_player, make_room
from world.traits.models import TraitCategory

POOLS = (ActionCategory.PHYSICAL, ActionCategory.SOCIAL, ActionCategory.MENTAL)

#: The two rows as the schema note writes them, in signed percents on the cost.
EXTROVERT = {"percent_alone": 0, "percent_per_other": -10, "least_percent": -90, "most_percent": 0}
INTROVERT = {"percent_alone": -60, "percent_per_other": 10, "least_percent": -50, "most_percent": 0}

#: Introvert's sentence, head count by head count; "nothing beyond" five.
INTROVERT_CUT = {0: 50, 1: 50, 2: 40, 3: 30, 4: 20, 5: 10}

heads = st.integers(0, 40)


def extrovert_cut(others: int) -> int:
    """ "10% less for each other character present, up to 90%." """
    return min(10 * others, 90)


def introvert_cut(others: int) -> int:
    return INTROVERT_CUT.get(others, 0)


def _forget_rolled_back_rows() -> None:
    """Drop the cached rows an earlier example wrote and its rollback took away."""
    FatiguePool.flush_instance_cache(force=True)
    FatigueConfig.flush_instance_cache(force=True)


class ThePresenceRowsAlone(HypothesisTestCase):
    """The row's percent for any head count, with no database: an unsaved row."""

    @given(others=heads)
    @example(others=0)
    @example(others=9)
    @example(others=10)
    def test_extrovert_is_ten_a_head_up_to_ninety(self, others: int) -> None:
        percent = SocialFatiguePresenceRule(**EXTROVERT).percent_for(others)

        assert percent == -extrovert_cut(others)
        assert -90 <= percent <= 0

    @given(others=heads)
    @example(others=0)
    @example(others=1)
    @example(others=5)
    @example(others=6)
    @example(others=9)
    def test_introvert_is_sixty_less_ten_a_head_held_between_nothing_and_fifty(
        self, others: int
    ) -> None:
        percent = SocialFatiguePresenceRule(**INTROVERT).percent_for(others)

        assert percent == -introvert_cut(others)
        assert -50 <= percent <= 0

    @given(others=heads, more=st.integers(1, 10))
    def test_more_company_never_costs_an_extrovert_more_or_an_introvert_less(
        self, others: int, more: int
    ) -> None:
        extrovert = SocialFatiguePresenceRule(**EXTROVERT)
        introvert = SocialFatiguePresenceRule(**INTROVERT)

        assert extrovert.percent_for(others + more) <= extrovert.percent_for(others)
        assert introvert.percent_for(others + more) >= introvert.percent_for(others)

    @given(
        alone=st.integers(-200, 200),
        each=st.integers(-50, 50),
        bounds=st.tuples(st.integers(-200, 200), st.integers(-200, 200)).map(sorted),
        others=heads,
    )
    def test_any_row_stays_between_its_least_and_its_most(
        self, alone: int, each: int, bounds: list[int], others: int
    ) -> None:
        least, most = bounds
        rule = SocialFatiguePresenceRule(
            percent_alone=alone, percent_per_other=each, least_percent=least, most_percent=most
        )

        assert least <= rule.percent_for(others) <= most


class WhatSocialFatigueCostsInARoom(HypothesisTestCase):
    """The charge itself, with real characters standing in the room."""

    def _kathryn(self, others: int, **cards: bool):
        room = make_room("The Gilded Hall")
        kathryn = make_player("Kathryn", room=room)
        sheet = kathryn.sheet_data
        for number in range(others):
            make_player(f"Guest {number}", room=room)
        for name, row in (("extrovert", EXTROVERT), ("introvert", INTROVERT)):
            if cards.get(name):
                card = DistinctionFactory(name=name.title())
                CharacterDistinctionFactory(character=sheet, distinction=card)
                SocialFatiguePresenceRule.objects.create(distinction=card, **row)
        if cards.get("shy"):
            grant_lever(sheet, FATIGUE_COST_CATEGORY_NAME, ActionCategory.SOCIAL, 50)
        return sheet

    def _social(self, sheet, base: int = 100) -> int:
        return fatigue_cost_for(sheet, ActionCategory.SOCIAL, base, EffortLevel.MEDIUM)

    @settings(max_examples=15)
    @given(others=st.integers(0, 12))
    @example(others=0)
    @example(others=9)
    @example(others=12)
    def test_an_extrovert_pays_ten_percent_less_a_head_up_to_ninety(self, others: int) -> None:
        sheet = self._kathryn(others, extrovert=True)

        assert self._social(sheet) == 100 - extrovert_cut(others)

    @settings(max_examples=15)
    @given(others=st.integers(0, 9))
    @example(others=0)
    @example(others=1)
    @example(others=5)
    @example(others=6)
    @example(others=9)
    def test_an_introvert_pays_by_her_sentence(self, others: int) -> None:
        sheet = self._kathryn(others, introvert=True)

        assert self._social(sheet) == 100 - introvert_cut(others)

    @settings(max_examples=15)
    @given(
        base=st.integers(1, 400),
        effort=st.sampled_from(list(EffortLevel)),
        company=st.sampled_from([("introvert", 0), ("introvert", 1), ("extrovert", 5)]),
    )
    @example(base=100, effort=EffortLevel.MEDIUM, company=("introvert", 0))
    @example(base=100, effort=EffortLevel.MEDIUM, company=("introvert", 1))
    @example(base=100, effort=EffortLevel.MEDIUM, company=("extrovert", 5))
    def test_shy_and_a_fifty_percent_cut_cancel(
        self, base: int, effort: str, company: tuple[str, int]
    ) -> None:
        """With Shy and a card cutting 50 percent, a charge is what it is with neither."""
        card, others = company
        with_both = self._kathryn(others, shy=True, **{card: True})
        with_neither = self._kathryn(others)

        assert fatigue_cost_for(with_both, ActionCategory.SOCIAL, base, effort) == fatigue_cost_for(
            with_neither, ActionCategory.SOCIAL, base, effort
        )
        assert self._social(with_both) == 100

    @settings(max_examples=15)
    @given(others=st.integers(0, 6), extrovert=st.booleans(), introvert=st.booleans())
    @example(others=5, extrovert=True, introvert=False)
    def test_the_room_never_changes_what_the_other_pools_pay(
        self, others: int, extrovert: bool, introvert: bool
    ) -> None:
        sheet = self._kathryn(others, extrovert=extrovert, introvert=introvert, shy=True)

        for pool in (ActionCategory.PHYSICAL, ActionCategory.MENTAL):
            assert fatigue_cost_for(sheet, pool, 100, EffortLevel.MEDIUM) == 100


percents = st.integers(-300, 300)
pool_state = st.tuples(st.integers(0, 500), st.integers(0, 500), st.integers(0, 500))


class RecoveryNeverTakesFatigueBelowNothing(HypothesisTestCase):
    """A wipe or a regain: every pool ends between 0 and where it began."""

    @given(
        amount=st.integers(0, 1000), percent=st.integers(-1000, 1000), current=st.integers(0, 1000)
    )
    def test_what_comes_back_is_between_nothing_and_what_the_pool_holds(
        self, amount: int, percent: int, current: int
    ) -> None:
        back = recovered_fatigue(amount, percent, current)

        assert 0 <= back <= current

    def _character(
        self,
        before: tuple[int, int, int],
        stats: tuple[int, int, int],
        cards: tuple[int, int, int],
        conditions: tuple[int, int, int],
    ):
        """A character with ``before`` fatigue, capacity from ``stats``, and a card and a
        condition each carrying a percent on each pool's regain target."""
        _forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        character = sheet.character
        for stat, value, category in (
            ("stamina", stats[0], TraitCategory.PHYSICAL),
            ("composure", stats[1], TraitCategory.SOCIAL),
            ("stability", stats[2], TraitCategory.MENTAL),
        ):
            setup_stat(character, stat, value, category)
        condition = ConditionTemplateFactory()
        for pool, card, cut in zip(POOLS, cards, conditions, strict=True):
            if card:
                grant_lever(sheet, FATIGUE_REGAIN_CATEGORY_NAME, pool, card)
            if cut:
                ConditionModifierEffectFactory(
                    condition=condition,
                    modifier_target=lever_target(FATIGUE_REGAIN_CATEGORY_NAME, pool),
                    value=cut,
                )
        ConditionInstanceFactory(target=character, condition=condition)
        FatiguePool.objects.create(
            character_sheet=sheet,
            physical_current=before[0],
            social_current=before[1],
            mental_current=before[2],
        )
        return sheet

    def _after(self, sheet) -> tuple[int, int, int]:
        return FatiguePool.objects.filter(character_sheet=sheet).values_list(
            "physical_current", "social_current", "mental_current"
        )[0]

    @settings(max_examples=30)
    @given(
        before=pool_state,
        stats=st.tuples(st.integers(0, 300), st.integers(0, 300), st.integers(0, 300)),
        cards=st.tuples(percents, percents, percents),
        conditions=st.tuples(percents, percents, percents),
    )
    def test_a_regain_never_takes_a_pool_below_nothing_or_adds_to_it(
        self,
        before: tuple[int, int, int],
        stats: tuple[int, int, int],
        cards: tuple[int, int, int],
        conditions: tuple[int, int, int],
    ) -> None:
        sheet = self._character(before, stats, cards, conditions)

        regained = regain_fatigue(sheet)

        after = self._after(sheet)
        for pool, was, now, card, cut in zip(POOLS, before, after, cards, conditions, strict=True):
            assert 0 <= now <= was
            assert was - now == regained.get(pool, 0)
            if card + cut <= -100:
                # A cut of all of it, or past it: nothing comes back.
                assert now == was

    @settings(max_examples=30)
    @given(
        before=pool_state,
        stats=st.tuples(st.integers(0, 300), st.integers(0, 300), st.integers(0, 300)),
        cards=st.tuples(percents, percents, percents),
        conditions=st.tuples(percents, percents, percents),
    )
    def test_a_wipe_never_takes_a_pool_below_nothing_or_adds_to_it(
        self,
        before: tuple[int, int, int],
        stats: tuple[int, int, int],
        cards: tuple[int, int, int],
        conditions: tuple[int, int, int],
    ) -> None:
        sheet = self._character(before, stats, cards, conditions)

        wiped = wipe_fatigue(sheet)

        after = self._after(sheet)
        for pool, was, now, card, cut in zip(POOLS, before, after, cards, conditions, strict=True):
            assert 0 <= now <= was
            assert was - now == wiped.get(pool, 0)
            if card + cut >= 0:
                # Nothing slows this pool: "wipes all fatigue".
                assert now == 0
            if card + cut <= -100:
                assert now == was

    @settings(max_examples=30)
    @given(before=pool_state, stat=st.integers(0, 300))
    # Thirty percent of no capacity is nothing.
    @example(before=(20, 20, 20), stat=0)
    def test_with_nothing_authored_a_regain_is_thirty_percent_of_capacity(
        self, before: tuple[int, int, int], stat: int
    ) -> None:
        """Ruling 56, for any capacity: 10 capacity for each whole 10 points of the stat,
        30 percent of it back with a part of a point dropped, and never below nothing."""
        sheet = self._character(before, (stat, stat, stat), (0, 0, 0), (0, 0, 0))
        capacity = (stat // 10) * 10
        thirty_percent = capacity * 30 // 100

        regain_fatigue(sheet)

        assert self._after(sheet) == tuple(max(0, was - thirty_percent) for was in before)
