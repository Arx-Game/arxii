"""Fuzz: the picture of an aura always covers the whole aura, as properties (#5642).

The rules, from the issue's spec:

    12. "Each affinity's share is split among its resonances by how much each one has earned."

    15. "When every resonance of an affinity has earned nothing, they split that affinity's
    share evenly."

    17. "A resonance that has earned nothing is left out of the picture and the list, unless
    it is kindled."

    "An affinity share with no resonance behind it draws nothing, and the other shares grow to
    fill the picture."
"""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

from hypothesis import assume, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.magic.factories import (
    AffinityFactory,
    KindledStrengthTierFactory,
    ResonanceFactory,
)
from world.magic.models import KindledStrengthTier, Resonance
from world.magic.services.aura_picture import picture_from

#: Each color is rounded to a hundredth, so nine of them can be off by this much together.
ROUNDING = 0.05

earned_amounts = st.lists(st.one_of(st.none(), st.integers(0, 5_000)), min_size=9, max_size=9)
affinity_weights = st.lists(st.integers(0, 100), min_size=3, max_size=3)
held_index = st.integers(0, 8)


class AuraPictureProperties(HypothesisTestCase):
    """Three affinities with three resonances each; an amount of None means not held."""

    resonances: ClassVar[list[Resonance]]
    tier: ClassVar[KindledStrengthTier]

    @classmethod
    def setUpTestData(cls) -> None:
        affinities = [AffinityFactory() for _ in range(3)]
        cls.resonances = [ResonanceFactory(affinity=affinities[i // 3]) for i in range(9)]
        cls.tier = KindledStrengthTierFactory(rank=3, name="blazing")

    def _percents(self, weights: list[int]) -> dict[int, Decimal]:
        total = sum(weights)
        assume(total > 0)
        return {
            self.resonances[i * 3].affinity_id: Decimal(weight) * 100 / total
            for i, weight in enumerate(weights)
        }

    def _held(self, amounts: list[int | None]) -> list[tuple[Resonance, int]]:
        return [
            (resonance, amount)
            for resonance, amount in zip(self.resonances, amounts, strict=True)
            if amount is not None
        ]

    @given(weights=affinity_weights, amounts=earned_amounts)
    def test_the_colors_cover_the_whole_aura(
        self, weights: list[int], amounts: list[int | None]
    ) -> None:
        percents, held = self._percents(weights), self._held(amounts)
        picture = picture_from(percents, held)
        backed = {resonance.affinity_id for resonance, _amount in held}
        if not any(percents[pk] > 0 for pk in backed):
            self.assertIsNone(picture)
            return
        assert picture is not None
        self.assertAlmostEqual(sum(c.percent for c in picture.colors), 100, delta=ROUNDING)

        if all(pk in backed for pk, percent in percents.items() if percent > 0):
            for pk, percent in percents.items():
                name = next(r for r in self.resonances if r.affinity_id == pk).affinity.name
                drawn = sum(c.percent for c in picture.colors if c.affinity_name == name)
                self.assertAlmostEqual(drawn, float(percent), delta=ROUNDING)

    @given(weights=affinity_weights, amounts=earned_amounts)
    def test_an_affinity_is_split_by_what_each_resonance_earned(
        self, weights: list[int], amounts: list[int | None]
    ) -> None:
        held = self._held(amounts)
        picture = picture_from(self._percents(weights), held)
        drawn = {c.name: c.percent for c in picture.colors} if picture else {}
        for affinity_id in {resonance.affinity_id for resonance, _amount in held}:
            rows = [(r.name, amount) for r, amount in held if r.affinity_id == affinity_id]
            covered = sum(drawn.get(name, 0) for name, _amount in rows)
            total = sum(amount for _name, amount in rows)
            for name, amount in rows:
                part = amount / total if total else 1 / len(rows)
                self.assertAlmostEqual(drawn.get(name, 0), covered * part, delta=ROUNDING)
                if total and not amount:
                    self.assertNotIn(name, drawn)

    @given(weights=affinity_weights, amounts=earned_amounts, index=held_index)
    def test_a_kindled_resonance_is_always_in_the_picture(
        self, weights: list[int], amounts: list[int | None], index: int
    ) -> None:
        assume(amounts[index] is not None)
        kindled = self.resonances[index]
        picture = picture_from(
            self._percents(weights), self._held(amounts), kindled={kindled.pk: self.tier}
        )
        assert picture is not None
        glowing = [c for c in picture.colors if c.strength]
        self.assertEqual(
            [(c.name, c.strength, c.strength_name) for c in glowing],
            [(kindled.name, 3, "blazing")],
        )
