"""Fuzz: which deeds count toward a class level (#3463, ADR-0249).

The rule, from ``LegendRequirement`` and ``docs/systems/progression.md``: "only deeds whose
station is at or above target_level - counts_from_level_offset" count, "1 = the step you're
taking plus the one below it"; each is "a deed won at station 5 advances you five times as far
as one won at station 1"; and "deeds with station 0 (won outside a perilous stakes contract)
never qualify", however large, which is how "safe play cannot advance you" holds.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassFactory
from world.progression.models import ClassLevelUnlock, LegendRequirement
from world.progression.services import check_requirements_for_unlock
from world.societies.factories import LegendEntryFactory
from world.societies.models import LegendEntry

deeds_won = st.lists(st.tuples(st.integers(0, 7), st.integers(1, 40)), max_size=4)


class OnlyRecentPerilCountsTowardALevel(HypothesisTestCase):
    @settings(max_examples=25, deadline=None)
    @given(deeds=deeds_won, target=st.integers(2, 7), offset=st.integers(0, 3), short=st.booleans())
    # The band's floor and the station under it, and safe play worth a fortune.
    @example(deeds=[(4, 10)], target=5, offset=1, short=False)
    @example(deeds=[(3, 10)], target=5, offset=1, short=False)
    @example(deeds=[(1, 5_000)], target=3, offset=1, short=False)  # a bank won lower down
    @example(deeds=[(5, 10)], target=5, offset=1, short=True)
    @example(deeds=[(0, 100_000)], target=2, offset=3, short=False)
    @example(deeds=[(1, 9)], target=2, offset=3, short=False)
    @example(deeds=[], target=5, offset=1, short=False)
    def test_a_level_needs_the_worth_of_the_deeds_in_its_band(
        self, deeds: list[tuple[int, int]], target: int, offset: int, short: bool
    ) -> None:
        """Given a character's deeds, each won at a station and worth something: they meet a
        requirement of exactly what the deeds in the band are worth, each times its station,
        and not one of a point more. With no such deed they meet nothing, and the refusal says
        what is required. Another character's deeds are not theirs."""
        LegendEntry.flush_instance_cache()
        sheet = CharacterSheetFactory()
        band = [station for station in range(1, 8) if station + offset >= target]
        worth = 0
        for station, value in deeds:
            LegendEntryFactory(
                persona=sheet.primary_persona, base_value=value, earned_at_level=station
            )
            worth += sum(value for _time in range(station)) if station in band else 0
        LegendEntryFactory(
            persona=CharacterSheetFactory().primary_persona, base_value=500, earned_at_level=7
        )
        unlock = ClassLevelUnlock.objects.create(
            character_class=CharacterClassFactory(), target_level=target
        )
        needed = max(worth + (1 if short else 0), 1)
        LegendRequirement.objects.create(
            class_level_unlock=unlock, minimum_legend=needed, counts_from_level_offset=offset
        )

        met, reasons = check_requirements_for_unlock(sheet.character, unlock)

        self.assertEqual(met, worth >= needed, reasons)
        if not met:
            self.assertEqual(len(reasons), 1)
            self.assertIn(f"Legend {worth} of {needed}, ", reasons[0])
