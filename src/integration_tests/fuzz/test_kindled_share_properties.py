"""Fuzz: kindled power on a pulled thread comes by share, free, as properties (#5347).

The maintainer's rules, from the issue:

    44. "Kindled resonance is right there for the taking: she gets its power without
    spending resonance."

    45. "Every kindled resonance on a thread her cast uses adds its kindled power in
    proportion to its share of that thread, and burning more resonance is a bonus on top of
    kindling."

    46. "A player who makes no choice and accepts the defaults is never weaker in a situation
    where she would expect to be stronger."

    47. "Grabbing a kindled Abyss for free earns no corruption."

``_kindled_share_boost`` sums every kindled resonance on a thread other than the payer, each
by its share of what was imbued. It replaced the old rule that counted only the largest
second resonance of the other kind, so the sum is never below what that rule gave. The cast
term adds the same shares to the cast resonance's own kindled power, which stays whole, and
a resonance that is only kindled is never listed as an involvement, so it earns no
corruption.
"""

from __future__ import annotations

from collections.abc import Sequence

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.magic.factories import (
    CharacterResonanceFactory,
    KindledStrengthTierFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadResonanceFactory,
    ensure_canonical_affinities,
    kindle_resonance,
)
from world.magic.models import KindledStrengthTier, Resonance, Thread
from world.magic.services.power_terms import (
    PowerTermContext,
    kindled_cast_power_term,
    kindled_cast_strength,
)
from world.magic.services.resonance import _kindled_share_boost, kindled_boost_levels
from world.magic.services.techniques import _build_resonance_involvements

RESONANCE_COUNT = 4
amounts = st.integers(0, 40)
amount_lists = st.lists(amounts, min_size=RESONANCE_COUNT, max_size=RESONANCE_COUNT)
kindled_flags = st.lists(st.booleans(), min_size=RESONANCE_COUNT, max_size=RESONANCE_COUNT)
payer_indexes = st.integers(0, RESONANCE_COUNT - 1)
tier_indexes = st.lists(st.integers(0, 2), min_size=RESONANCE_COUNT, max_size=RESONANCE_COUNT)
PULL_LEVELS = (3, 6, 10)
CAST_POWER = (4, 7, 10)


def _thread_holding(sheet: CharacterSheet, resonances: Sequence[Resonance], held: Sequence[int]):
    """A thread of ``sheet`` led by the first resonance, holding ``held[i]`` of the i-th."""
    thread = ThreadFactory(owner=sheet, resonance=resonances[0])
    for resonance, amount in zip(resonances, held, strict=True):
        ThreadResonanceFactory(thread=thread, resonance=resonance, amount=amount)
    sheet.character.threads.invalidate()
    return thread


class KindledShareBoostTests(HypothesisTestCase):
    """What a pull adds from the other kindled resonances on the thread."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.celestial, cls.primal, cls.abyssal = ensure_canonical_affinities()
        for affinity in (cls.celestial, cls.primal, cls.abyssal):
            affinity.kindled_boost_percent = 100
            affinity.save(update_fields=["kindled_boost_percent"])
        cls.tiers = [
            KindledStrengthTierFactory(rank=rank, pull_levels=levels, cast_power=power)
            for rank, levels, power in zip((1, 2, 3), PULL_LEVELS, CAST_POWER, strict=True)
        ]
        cls.resonances = [
            ResonanceFactory(name="Share Devotion", affinity=cls.primal),
            ResonanceFactory(name="Share Cruelty", affinity=cls.abyssal),
            ResonanceFactory(name="Share Wonder", affinity=cls.primal),
            ResonanceFactory(name="Share Mercy", affinity=cls.celestial),
        ]

    def _kindled(
        self, flags: Sequence[bool], tiers: Sequence[int]
    ) -> dict[int, KindledStrengthTier]:
        return {
            resonance.pk: self.tiers[tier]
            for resonance, flag, tier in zip(self.resonances, flags, tiers, strict=True)
            if flag
        }

    @settings(max_examples=40, deadline=None)
    @given(
        held=amount_lists,
        flags=kindled_flags,
        tiers=tier_indexes,
        payer_index=payer_indexes,
    )
    def test_the_sum_is_at_least_the_old_boost(
        self, held: list[int], flags: list[bool], tiers: list[int], payer_index: int
    ) -> None:
        """Rule 46: no thread reads lower than the old largest-second-resonance rule gave.

        The old rule took only the largest boost of one kindled second resonance of the
        other kind (Primal against not Primal) by its share of the thread. Adding every
        kindled resonance by its share can only add to that, so a default pull is never
        weaker than it was.
        """
        sheet = CharacterSheetFactory()
        thread = _thread_holding(sheet, self.resonances, held)
        kindled = self._kindled(flags, tiers)
        payer = self.resonances[payer_index]
        total = sum(held)
        payer_is_primal = payer.affinity_id == self.primal.pk
        old = 0
        if total:
            for resonance, amount in zip(self.resonances, held, strict=True):
                other_kind = (resonance.affinity_id == self.primal.pk) != payer_is_primal
                if resonance.pk in kindled and other_kind:
                    old = max(old, kindled_boost_levels(resonance, kindled) * amount // total)
        self.assertGreaterEqual(_kindled_share_boost(payer, kindled, thread), old)

    @settings(max_examples=40, deadline=None)
    @given(
        held=amount_lists,
        flags=kindled_flags,
        tiers=tier_indexes,
        payer_index=payer_indexes,
    )
    def test_each_kindled_resonance_adds_by_its_share(
        self, held: list[int], flags: list[bool], tiers: list[int], payer_index: int
    ) -> None:
        """Rule 45: every kindled resonance on the thread adds its power by its share.

        The payer's own kindled power is not in this sum (it stays whole elsewhere), a
        resonance that is not kindled adds nothing, and the shares are each rounded down.
        """
        sheet = CharacterSheetFactory()
        thread = _thread_holding(sheet, self.resonances, held)
        kindled = self._kindled(flags, tiers)
        payer = self.resonances[payer_index]
        total = sum(held)
        expected = 0
        for index, amount in enumerate(held):
            if index != payer_index and flags[index] and total:
                expected += PULL_LEVELS[tiers[index]] * amount // total
        self.assertEqual(_kindled_share_boost(payer, kindled, thread), expected)

    def test_a_fifth_of_the_thread_adds_one_level(self) -> None:
        """Rule 45, the demo's first screen: Cruelty at 20 percent of the thread adds +1.

        A thread of 8 Devotion and 2 Cruelty, with Cruelty kindled at five pull levels, gives
        the Devotion payer one level for the Cruelty's fifth of the thread.
        """
        tier = KindledStrengthTierFactory(rank=4, pull_levels=5, cast_power=5)
        sheet = CharacterSheetFactory()
        thread = _thread_holding(sheet, self.resonances[:2], [8, 2])
        boost = _kindled_share_boost(self.resonances[0], {self.resonances[1].pk: tier}, thread)
        self.assertEqual(boost, 1)


class KindledCastPowerTermTests(HypothesisTestCase):
    """The cast term adds each other kindled resonance on a pulled thread, free of cost."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.celestial, cls.primal, cls.abyssal = ensure_canonical_affinities()
        for affinity in (cls.primal, cls.abyssal):
            affinity.kindled_boost_percent = 100
            affinity.save(update_fields=["kindled_boost_percent"])
        cls.tier = KindledStrengthTierFactory(rank=1, pull_levels=5, cast_power=10)
        cls.cast = ResonanceFactory(name="Term Devotion", affinity=cls.primal)
        cls.other = ResonanceFactory(name="Term Cruelty", affinity=cls.abyssal)
        # A holds only the other resonance kindled; B holds both kindled.
        cls.only_other = CharacterSheetFactory()
        CharacterResonanceFactory(character_sheet=cls.only_other, resonance=cls.cast)
        kindle_resonance(cls.only_other, cls.other, cls.tier)
        cls.both = CharacterSheetFactory()
        kindle_resonance(cls.both, cls.cast, cls.tier)
        kindle_resonance(cls.both, cls.other, cls.tier)

    def _term(self, sheet: CharacterSheet, threads: tuple[Thread, ...]) -> int:
        return kindled_cast_power_term(
            PowerTermContext(
                sheet=sheet,
                technique=None,
                applicable_threads=(),
                cast_resonance=self.cast,
                pulled_threads=threads,
            )
        )

    @settings(max_examples=15, deadline=None)
    @given(cast_held=st.integers(0, 40), other_held=st.integers(0, 40))
    def test_a_pulled_thread_adds_by_share_and_never_takes_away(
        self, cast_held: int, other_held: int
    ) -> None:
        """Rules 44 to 46: the cast resonance's power stays whole and the shares add on top.

        With no pull the term is the cast resonance's kindled power alone (nothing for a
        cast resonance that is not kindled). A pulled thread adds the other resonance's
        kindled power by its share, and never lowers the term.
        """
        whole = kindled_cast_strength(self.cast, self.tier)
        share_of = self.tier.cast_power * other_held // (cast_held + other_held or 1)
        for sheet, base in ((self.only_other, 0), (self.both, whole)):
            thread = _thread_holding(sheet, [self.cast, self.other], [cast_held, other_held])
            self.assertEqual(self._term(sheet, ()), base)
            pulled = self._term(sheet, (thread,))
            self.assertGreaterEqual(pulled, base)
            if cast_held + other_held:
                self.assertEqual(pulled, base + share_of)

    @settings(max_examples=15, deadline=None)
    @given(runtime_intensity=st.integers(0, 60))
    def test_kindled_power_is_never_an_involvement(self, runtime_intensity: int) -> None:
        """Rule 47: a resonance that is only kindled is no involvement, so it earns nothing.

        Only the cast resonance, a pull payer and a burn part are involvements, and corruption
        accrues from involvements. Kindled Cruelty on the thread adds power and is never listed.
        """
        _thread_holding(self.only_other, [self.cast, self.other], [8, 2])
        involved = _build_resonance_involvements(
            character=self.only_other.character,
            runtime_intensity=runtime_intensity,
            cast_resonance=self.cast,
        )
        self.assertEqual([row.resonance.pk for row in involved], [self.cast.pk])
