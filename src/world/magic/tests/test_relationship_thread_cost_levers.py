"""The two card levers on what a relationship-anchored thread costs (#5381).

From the card table: Paranoid "The threads the character weaves into a relationship grow
25% slower"; Trusting "grow 10% faster"; Cynical "Pulling a relationship thread costs the
character one more point of resonance. The card does not change what the thread costs to
grow." And the note: "A card changes what a relationship thread costs, never regard or a
tie's depth."

U-keep: module tests of two cost readers; imbuing and pulling have their own journeys.
"""

from __future__ import annotations

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadPullCostFactory,
)
from world.magic.models import Thread
from world.magic.services import preview_resonance_pull, spend_resonance_for_imbuing
from world.magic.services.threads import (
    imbue_step_cost,
    pull_cost_totals,
    pull_resonance_costs,
    relationship_imbue_percent,
    relationship_pull_extras,
    thread_pull_resonance_cost,
)
from world.mechanics.constants import (
    THREAD_COST_CATEGORY_NAME,
    THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME,
    THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.progression.services.dev_cost import dp_cost_for_step

PARANOID = 25
TRUSTING = -10
CYNICAL = 1

#: A level inside a band, so no XP boundary stands between it and the next level.
START_LEVEL = 11


class ImbueStepCostTests(TestCase):
    """``imbue_step_cost``: the curve, the kind's multiplier, then the card's percent."""

    def test_with_no_percent_it_is_the_curve_times_the_multiplier(self) -> None:
        self.assertEqual(imbue_step_cost(START_LEVEL, 1), dp_cost_for_step(START_LEVEL))
        self.assertEqual(imbue_step_cost(START_LEVEL, 2, 0), dp_cost_for_step(START_LEVEL) * 2)

    def test_a_quarter_more_and_a_tenth_less(self) -> None:
        base = dp_cost_for_step(START_LEVEL)

        self.assertEqual(imbue_step_cost(START_LEVEL, 1, PARANOID), base * 125 // 100)
        self.assertEqual(imbue_step_cost(START_LEVEL, 1, TRUSTING), base * 90 // 100)

    def test_the_two_cards_add(self) -> None:
        # The two exclude each other; the arithmetic still adds to +15.
        base = dp_cost_for_step(START_LEVEL)

        self.assertEqual(imbue_step_cost(START_LEVEL, 1, PARANOID + TRUSTING), base * 115 // 100)

    def test_a_cost_never_drops_below_one(self) -> None:
        self.assertEqual(imbue_step_cost(START_LEVEL, 1, -100), 1)
        self.assertEqual(imbue_step_cost(START_LEVEL, 1, -500), 1)


class RelationshipImbueLeverTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.fury = ResonanceFactory(name="Fury 5381")

    def setUp(self) -> None:
        # Level 10 owner (level cap 100), so only the bucket decides.
        self.sheet = CharacterSheetFactory(_class_level=10)
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=self.fury, balance=10000)
        self.base = dp_cost_for_step(START_LEVEL)
        # The percent has to show in whole points for these tests to mean anything.
        self.assertGreaterEqual(self.base, 4)

    def _card(self, percent: int) -> None:
        grant_lever(
            self.sheet,
            THREAD_COST_CATEGORY_NAME,
            THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME,
            percent,
        )

    def _track_thread(self) -> Thread:
        return ThreadFactory(
            owner=self.sheet,
            resonance=self.fury,
            level=START_LEVEL,
            as_track_thread=True,
            _invested_depth=90,
        )

    def _capstone_thread(self) -> Thread:
        return ThreadFactory(
            owner=self.sheet,
            resonance=self.fury,
            level=START_LEVEL,
            as_capstone_thread=True,
            _capstone_depth=90,
        )

    def _trait_thread(self) -> Thread:
        return ThreadFactory(
            owner=self.sheet, resonance=self.fury, level=START_LEVEL, _trait_value=999
        )

    def _levels_gained(self, thread: Thread, amount: int) -> int:
        return spend_resonance_for_imbuing(self.sheet, thread, self.fury, amount).levels_gained

    def test_with_no_card_the_plain_cost_buys_the_level(self) -> None:
        self.assertEqual(self._levels_gained(self._track_thread(), self.base), 1)

    def test_a_lever_at_zero_changes_nothing(self) -> None:
        self._card(0)

        self.assertEqual(self._levels_gained(self._track_thread(), self.base), 1)

    def test_paranoid_pays_a_quarter_more_for_a_relationship_thread(self) -> None:
        self._card(PARANOID)
        thread = self._track_thread()
        dearer = self.base * 125 // 100

        self.assertEqual(self._levels_gained(thread, self.base), 0)
        self.assertEqual(self._levels_gained(thread, dearer - self.base), 1)
        thread.refresh_from_db()
        self.assertEqual(thread.developed_points, 0)

    def test_trusting_pays_a_tenth_less(self) -> None:
        self._card(TRUSTING)
        thread = self._track_thread()
        cheaper = self.base * 90 // 100

        self.assertEqual(self._levels_gained(thread, cheaper), 1)
        thread.refresh_from_db()
        self.assertEqual(thread.developed_points, 0)

    def test_a_capstone_thread_is_a_relationship_thread_too(self) -> None:
        self._card(PARANOID)

        self.assertEqual(self._levels_gained(self._capstone_thread(), self.base), 0)

    def test_another_kind_of_thread_pays_what_it_paid(self) -> None:
        self._card(PARANOID)
        thread = self._trait_thread()

        with self.assertNumQueries(0):
            self.assertEqual(relationship_imbue_percent(thread), 0)
        self.assertEqual(self._levels_gained(thread, self.base), 1)

    def test_the_pull_card_does_not_change_what_a_thread_costs_to_grow(self) -> None:
        grant_lever(
            self.sheet,
            THREAD_COST_CATEGORY_NAME,
            THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME,
            CYNICAL,
        )

        self.assertEqual(self._levels_gained(self._track_thread(), self.base), 1)


class RelationshipPullLeverTests(TestCase):
    TIER_COST = 2

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.fury = ResonanceFactory(name="Fury 5381 pull")
        cls.guile = ResonanceFactory(name="Guile 5381 pull")
        ThreadPullCostFactory(tier=1, resonance_cost=cls.TIER_COST, anima_per_thread=1)
        CharacterResonanceFactory(character_sheet=cls.sheet, resonance=cls.fury, balance=10)
        CharacterResonanceFactory(character_sheet=cls.sheet, resonance=cls.guile, balance=10)
        CharacterAnimaFactory(character=cls.sheet, current=10, maximum=10)
        cls.trait = ThreadFactory(owner=cls.sheet, resonance=cls.fury)
        cls.track = ThreadFactory(owner=cls.sheet, resonance=cls.fury, as_track_thread=True)
        cls.capstone = ThreadFactory(owner=cls.sheet, resonance=cls.guile, as_capstone_thread=True)
        cls.threads = [cls.trait, cls.track, cls.capstone]

    def _card(self, flat: int = CYNICAL) -> None:
        grant_lever(
            self.sheet,
            THREAD_COST_CATEGORY_NAME,
            THREAD_COST_RELATIONSHIP_PULL_FLAT_TARGET_NAME,
            flat,
        )

    def test_with_no_card_every_thread_pays_the_tier(self) -> None:
        self.assertEqual(relationship_pull_extras(self.threads), {})
        self.assertEqual(
            pull_resonance_costs(1, self.threads),
            {self.fury.pk: 2 * self.TIER_COST, self.guile.pk: self.TIER_COST},
        )
        self.assertEqual(pull_cost_totals(1, 3, threads=self.threads).resonance, 3 * self.TIER_COST)

    def test_a_lever_at_zero_changes_nothing(self) -> None:
        self._card(0)

        self.assertEqual(relationship_pull_extras(self.threads), {})

    def test_cynical_pays_one_more_for_each_relationship_thread(self) -> None:
        self._card()

        self.assertEqual(
            relationship_pull_extras(self.threads), {self.track.pk: 1, self.capstone.pk: 1}
        )
        # Fury pays for the trait thread and the tie; Guile pays for the capstone.
        costs = pull_resonance_costs(1, self.threads)
        self.assertEqual(
            costs, {self.fury.pk: 2 * self.TIER_COST + 1, self.guile.pk: self.TIER_COST + 1}
        )
        self.assertEqual(
            pull_cost_totals(1, 3, threads=self.threads).resonance, sum(costs.values())
        )

    def test_a_pull_of_no_relationship_thread_costs_no_query_and_no_more(self) -> None:
        self._card()

        with self.assertNumQueries(0):
            self.assertEqual(relationship_pull_extras([self.trait]), {})
        self.assertEqual(pull_resonance_costs(1, [self.trait]), {self.fury.pk: self.TIER_COST})

    def test_the_preview_shows_the_same_cost(self) -> None:
        self._card()

        preview = preview_resonance_pull(self.sheet, 1, [self.trait, self.track])

        self.assertEqual(preview.resonance_cost, 2 * self.TIER_COST + 1)
        by_thread = {row.thread_id: row for row in preview.per_thread}
        self.assertEqual(
            {option.cost for option in by_thread[self.track.pk].options}, {self.TIER_COST + 1}
        )
        self.assertEqual(
            {option.cost for option in by_thread[self.trait.pk].options}, {self.TIER_COST}
        )

    def test_the_growth_card_does_not_change_a_pull(self) -> None:
        grant_lever(
            self.sheet,
            THREAD_COST_CATEGORY_NAME,
            THREAD_COST_RELATIONSHIP_IMBUE_PERCENT_TARGET_NAME,
            PARANOID,
        )

        self.assertEqual(relationship_pull_extras(self.threads), {})

    def test_a_cost_of_at_least_one_never_drops_below_one(self) -> None:
        self.assertEqual(thread_pull_resonance_cost(2, -5), 1)
        self.assertEqual(thread_pull_resonance_cost(1, -1), 1)
        self.assertEqual(thread_pull_resonance_cost(0, -1), 0)
        self.assertEqual(thread_pull_resonance_cost(2, 0), 2)
