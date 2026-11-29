"""Fuzz: Celestial gain slows in a crowded aura, as properties (#5347).

The maintainer's rules, from the issue:

    32. "Everything, I think. Basically everything you can make a heroism check to boost.
    Redemption is probably slowed as well but we'd probably have a floor for this that would
    be tunable. Like maybe 5% or 10% of normal speed is the floor."

    32a. The slowdown compounds: as her aura grows less Celestial, Celestial comes more slowly.
    Celestial resonance is never removed from her aura.

One function, ``scale_earned_gain``, scales a gain by the affinity's earn rate and then by the
larger of her aura's share in that affinity and ``other_affinity_gain_floor_percent``. An
affinity whose floor is 100 never slows. A gain of at least 1 never drops to nothing. The last
property drives ``grant_resonance`` itself, so the ledger and the balance follow the same step.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.magic.constants import GainSource
from world.magic.factories import (
    CharacterAuraFactory,
    CharacterResonanceFactory,
    ResonanceFactory,
    ensure_conversion_pairs,
)
from world.magic.models import Affinity, CharacterResonance
from world.magic.services.earn_scaling import crowded_aura_percent, scale_earned_gain
from world.magic.services.resonance import grant_resonance
from world.magic.types.resonance_checks import NO_GAIN_BONUS

amounts = st.integers(1, 5000)
earn_rates = st.integers(1, 300)
floors = st.integers(1, 99)
shares = st.integers(0, 100)


class CrowdedAuraGainTests(HypothesisTestCase):
    """The gain a character is paid follows her aura's share, down to the staff-set floor."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.celestial, cls.primal, cls.abyssal = ensure_conversion_pairs()
        cls.resonance = ResonanceFactory(name="Crowded test", affinity=cls.celestial)

    def _configure(self, *, floor: int, earn_rate: int = 100) -> None:
        self.celestial.other_affinity_gain_floor_percent = floor
        self.celestial.earn_rate_percent = earn_rate
        self.celestial.save()
        Affinity.objects.clear_cache()

    def _sheet(self, celestial_share: int) -> CharacterSheet:
        """A character whose aura holds ``celestial_share`` percent Celestial, the rest Primal."""
        sheet = CharacterSheetFactory()
        CharacterAuraFactory(
            character=sheet,
            celestial=Decimal(celestial_share),
            primal=Decimal(100 - celestial_share),
            abyssal=Decimal(0),
        )
        return sheet

    @settings(max_examples=25, deadline=None)
    @given(amount=amounts, earn_rate=earn_rates, share=shares)
    def test_a_floor_of_100_never_slows(self, amount: int, earn_rate: int, share: int) -> None:
        """An affinity with floor 100 pays the earn-rate step alone, however crowded her aura."""
        self._configure(floor=100, earn_rate=earn_rate)
        sheet = self._sheet(share)

        paid = scale_earned_gain(sheet, self.resonance, amount)

        assert paid == max(amount * earn_rate // 100, 1)

    @settings(max_examples=25, deadline=None)
    @given(amount=amounts, earn_rate=earn_rates, floor=floors, share=shares)
    def test_gain_follows_the_larger_of_share_and_floor(
        self, amount: int, earn_rate: int, floor: int, share: int
    ) -> None:
        """Rule 32: gain pays her share of normal speed, and never less than the floor."""
        self._configure(floor=floor, earn_rate=earn_rate)
        sheet = self._sheet(share)

        paid = scale_earned_gain(sheet, self.resonance, amount)

        scaled = max(amount * earn_rate // 100, 1)
        assert paid == max(scaled * max(share, floor) // 100, 1)
        assert crowded_aura_percent(sheet, self.celestial) == max(share, floor)

    def test_a_tenth_celestial_pays_a_tenth_and_none_pays_the_floor(self) -> None:
        """Rule 32: at 10 percent Celestial a gain pays 10 percent; at 0 it pays the floor."""
        self._configure(floor=5)

        assert scale_earned_gain(self._sheet(10), self.resonance, 1000) == 100
        assert scale_earned_gain(self._sheet(0), self.resonance, 1000) == 50

    @settings(max_examples=25, deadline=None)
    @given(amount=amounts, earn_rate=earn_rates, floor=floors, share=shares)
    def test_gain_never_drops_to_zero(
        self, amount: int, earn_rate: int, floor: int, share: int
    ) -> None:
        """A deed worth at least 1 always pays at least 1, so its ledger row exists."""
        self._configure(floor=floor, earn_rate=earn_rate)

        assert scale_earned_gain(self._sheet(share), self.resonance, amount) >= 1

    @settings(max_examples=15, deadline=None)
    @given(amount=amounts, floor=floors, share=shares)
    def test_a_grant_pays_the_scaled_gain_and_a_staff_grant_pays_in_full(
        self, amount: int, floor: int, share: int
    ) -> None:
        """Rule 32 and 32a: a gain she earned is slowed, a staff grant is not, and nothing
        is taken from what she holds."""
        self._configure(floor=floor)
        sheet = self._sheet(share)
        held = CharacterResonanceFactory(
            character_sheet=sheet, resonance=self.resonance, balance=40, lifetime_earned=40
        )
        expected = scale_earned_gain(sheet, self.resonance, amount)

        grant_resonance(
            sheet,
            self.resonance,
            amount,
            source=GainSource.TRICKLE_HARVEST,
            gain_bonus=NO_GAIN_BONUS,
        )
        earned_balance = CharacterResonance.objects.get(pk=held.pk).balance
        grant_resonance(sheet, self.resonance, amount, source=GainSource.STAFF_GRANT)
        final_balance = CharacterResonance.objects.get(pk=held.pk).balance

        assert earned_balance == 40 + expected
        assert final_balance == earned_balance + amount
