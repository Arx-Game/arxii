"""Fuzz: the power a cast gains from a room charged with its own resonance (#3771).

The rules come from the module docstring of ``world.magic.services.resonance_match``: the power
comes from the band the room's charge in that exact resonance reaches, scaled by her Gift thread
in that resonance, and the sum is capped by ``resonance_match_power_cap``. "No band, no thread
or no room reads as no line." The thread scale is the spec's: "the multiplier runs from 0.1 at
the first rung to 1.0 at the tenth", a rung being ten thread levels with the first rung as the
floor.

Hypothesis picks the room's charge (including the edges of each band), the power each band is
worth, the thread's level, the amount imbued, and the cap. The expected line is worked here in
exact fractions from those numbers, never by asking the service. The docstring names no
rounding for a half, so a tie may round either way and the property accepts both neighbours.

Each example runs in its own transaction; the rows built once in ``setUp`` are changed in place
and every input is set again at the start of each example.
"""

from __future__ import annotations

from fractions import Fraction
from math import ceil, floor

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.constants import TargetKind
from world.magic.factories import (
    AffinityFactory,
    GiftFactory,
    ResonanceChargeStepFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadFactory,
)
from world.magic.models import ThreadResonance
from world.magic.services.gain import tag_room_resonance
from world.magic.services.resonance_environment import get_resonance_environment_config
from world.magic.services.resonance_match import resonance_match_lines
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin

#: Where each of the four bands starts, lowest first. The band power is drawn per example.
BAND_STARTS = (1, 25, 60, 100)
LABEL = "Your Ember answers the place"


def _expected(
    charge: int, powers: list[int], level: int, imbued: int, cap: int
) -> set[tuple[tuple[str, int], ...]]:
    """Every line the docstring allows: the nearest whole power to the exact one, capped."""
    if imbued == 0:
        return {()}
    band_power = None
    for starts_at, power in zip(BAND_STARTS, powers, strict=True):
        if charge >= starts_at:
            band_power = power
    if band_power is None:
        return {()}
    rung = max(level // 10, 1)
    exact = Fraction(band_power * rung, 10)
    nearest = {floor(exact + Fraction(1, 2)), ceil(exact - Fraction(1, 2))}
    allowed: set[tuple[tuple[str, int], ...]] = set()
    for whole in nearest:
        taken = min(whole, cap)
        allowed.add(((LABEL, taken),) if taken > 0 else ())
    return allowed


class MatchPowerFollowsItsDocstring(ResonanceCacheIsolationMixin, HypothesisTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.steps = [
            ResonanceChargeStepFactory(rank=rank, starts_at=starts_at, match_power=0)
            for rank, starts_at in enumerate(BAND_STARTS, start=1)
        ]
        sheet = CharacterSheetFactory()
        self.character = sheet.character
        primal = AffinityFactory(name="Primal")
        ember = ResonanceFactory(name="Ember", affinity=primal)
        self.ember = ember
        profile = RoomProfileFactory()
        self.room = profile.objectdb
        self.charge_row = tag_room_resonance(profile, ember)
        gift = GiftFactory(name="Pyrecraft")
        self.technique = TechniqueFactory(gift=gift)
        self.thread = ThreadFactory(
            owner=sheet,
            target_kind=TargetKind.GIFT,
            target_trait=None,
            target_gift=gift,
            resonance=ember,
            level=10,
            developed_points=10,
        )
        self.imbued_row = ThreadResonance.objects.get(thread=self.thread, resonance=ember)

    def arrange(self, charge: int, powers: list[int], level: int, imbued: int, cap: int) -> None:
        for step, power in zip(self.steps, powers, strict=True):
            step.match_power = power
            step.save(update_fields=["match_power"])
        self.charge_row.value = charge
        self.charge_row.save(update_fields=["value"])
        self.thread.level = level
        self.thread.save(update_fields=["level"])
        self.imbued_row.amount = imbued
        self.imbued_row.save(update_fields=["amount"])
        self.character.threads.invalidate()
        config = get_resonance_environment_config()
        config.resonance_match_power_cap = cap
        config.save(update_fields=["resonance_match_power_cap"])

    @settings(deadline=None)
    @given(
        charge=st.one_of(
            st.integers(0, 150), st.sampled_from([0, 1, 24, 25, 59, 60, 99, 100]).map(int)
        ),
        powers=st.lists(st.integers(0, 12), min_size=4, max_size=4),
        level=st.integers(0, 109),
        imbued=st.one_of(st.just(0), st.integers(1, 50)),
        cap=st.integers(0, 15),
    )
    # The top band of 12 at the first rung (0.1) is 1.2 and reads 1; at the fifth rung it is
    # exactly 6; a band of 5 at the third rung is 1.5, a tie.
    @example(charge=100, powers=[1, 2, 3, 12], level=10, imbued=5, cap=15)
    @example(charge=100, powers=[1, 2, 3, 12], level=50, imbued=5, cap=15)
    @example(charge=60, powers=[1, 2, 5, 12], level=30, imbued=5, cap=15)
    def test_the_line_is_the_band_scaled_by_the_thread_and_capped(
        self, charge: int, powers: list[int], level: int, imbued: int, cap: int
    ) -> None:
        self.arrange(charge, powers, level, imbued, cap)

        lines = resonance_match_lines(self.character, self.technique, self.room, self.ember)

        self.assertIn(tuple(lines), _expected(charge, powers, level, imbued, cap))
