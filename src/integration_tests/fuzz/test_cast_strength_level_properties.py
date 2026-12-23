"""Fuzz: whatever makes a cast stronger also makes it hit harder and heal more (#5671).

The maintainer's ruling (2026-12-23): "Anything that makes a cast stronger also makes it hit
harder, each worth its share of a level." A cast's power ledger lists what made it strong, and
``power_ledger_level_terms`` turns each line into a share of a damage or healing level. The
properties state the ruling over any mix of lines:

- a line of power is worth the same share of a level as a pull's points are, and a cast with
  more of it never has a lower level;
- a percentage on the cast is worth the points it gave or took;
- a line the levels already count by themselves (her own level, kindling) adds nothing a second
  time;
- a kindled resonance is worth what its affinity check rolled, in damage as in power.
"""

from __future__ import annotations

from decimal import Decimal

from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierSize
from world.classes.factories import CharacterClassLevelFactory
from world.magic.constants import PowerStage
from world.magic.factories import (
    CharacterResonanceFactory,
    KindledStrengthTierFactory,
    ResonanceFactory,
    ensure_canonical_affinities,
    kindle_resonance,
)
from world.magic.models import Resonance
from world.magic.types.power_ledger import PowerLedger, PowerLedgerBuilder
from world.mechanics.level_terms import (
    LevelTermContext,
    kindled_level_terms,
    power_ledger_level_terms,
)
from world.seeds.modifier_values import seed_modifier_value_tables

#: A level is 8 points wide on the check lane (18 at level 1 and 8 more at each level after).
#: The caster is level 10, so the most a percentage takes away here stays above level 1.
LEVEL_WIDTH = 8
CASTER_LEVEL = 10
_points = st.integers(min_value=1, max_value=40)
_lines = st.lists(st.tuples(_points, st.booleans()), max_size=6)


class CastStrengthLevelProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_modifier_value_tables()
        ensure_canonical_affinities()
        sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(character=sheet, level=CASTER_LEVEL, is_primary=True)
        resonance = ResonanceFactory(name="Strength Ember")
        CharacterResonanceFactory(character_sheet=sheet, resonance=resonance)
        tier = KindledStrengthTierFactory(rank=1, cast_power=10, size=ModifierSize.FULL)
        kindle_resonance(sheet, resonance, tier)
        cls.sheet_pk, cls.resonance_pk = sheet.pk, resonance.pk
        flush_cache()

    @property
    def sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.sheet_pk)

    @property
    def resonance(self) -> Resonance:
        return Resonance.objects.get(pk=self.resonance_pk)

    def ledger(self, lines: list[tuple[int, bool]], *, base: int = 5) -> PowerLedger:
        builder = PowerLedgerBuilder(base=base)
        for index, (points, raises_level) in enumerate(lines):
            builder.add(PowerStage.TERM, f"line {index}", points, raises_level=raises_level)
        return builder.build()

    def levels(self, ledger: PowerLedger) -> Decimal:
        terms = power_ledger_level_terms(self.sheet, ledger=ledger)
        return sum((term.levels for term in terms), Decimal(0))

    @settings(max_examples=40, deadline=None)
    @given(lines=_lines, more=_points)
    def test_more_power_is_more_levels_and_no_line_counts_twice(
        self, lines: list[tuple[int, bool]], more: int
    ) -> None:
        """The levels are the uncounted lines' points over a level's width, and one more line of
        power is worth exactly its own points on top."""
        uncounted = sum(points for points, raises_level in lines if raises_level)
        before = self.levels(self.ledger(lines))
        after = self.levels(self.ledger([*lines, (more, True)]))
        self.assertAlmostEqual(before, Decimal(uncounted) / LEVEL_WIDTH, places=6)
        self.assertAlmostEqual(after - before, Decimal(more) / LEVEL_WIDTH, places=6)

    @settings(max_examples=40, deadline=None)
    @given(base=st.integers(0, 60), percent=st.integers(-90, 200))
    def test_a_percentage_is_worth_the_points_it_moved(self, base: int, percent: int) -> None:
        """The points are whole, so the levels are within half a point of the exact share."""
        ledger = PowerLedgerBuilder(base=base).multiply(PowerStage.MULTIPLIER, "aid", percent)
        self.assertAlmostEqual(
            self.levels(ledger.build()),
            Decimal(base * percent) / 100 / LEVEL_WIDTH,
            delta=Decimal(1) / (2 * LEVEL_WIDTH) + Decimal("0.000001"),
        )

    @settings(max_examples=40, deadline=None)
    @given(worth=st.integers(0, 200))
    def test_a_kindled_resonance_is_worth_what_its_check_rolled(self, worth: int) -> None:
        """A Full tier is one level at 100 percent, half a level at 50 and two at 200."""
        terms = kindled_level_terms(
            self.sheet,
            context=LevelTermContext(
                cast_resonance=self.resonance,
                power_ledger=PowerLedgerBuilder(base=0, resonance_worth_percent=worth).build(),
            ),
        )
        self.assertAlmostEqual(
            sum((term.levels for term in terms), Decimal(0)), Decimal(worth) / 100, places=6
        )
