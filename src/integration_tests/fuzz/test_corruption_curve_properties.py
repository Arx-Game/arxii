"""Fuzz: the share of a cast's corruption a caster takes, and who has an affinity (#5347).

The maintainer's rule (rule 40): "The more Abyssal she is, the more of the corruption she
takes. A little Abyss is a warning, not the full price, and once the Abyss is half of her, she
takes her share of it."

``cast_corruption_part`` turns the Abyssal share of a caster's true aura into the percent of a
cast's corruption she takes. Below the switch share she takes the larger of the light floor and
her share times the ratio; from the switch she takes her share itself. A caster with no aura
counts whole. The shared catalog lives once in ``setUpTestData`` (a Hypothesis test's own
``setUp`` runs outside any transaction, so it would leak rows between examples). The
configuration is an unsaved ``CorruptionConfig``, so no example rewrites the singleton row.

The last property is the fifth Review Focus input of the plan: an opponent with no authored
affinity and no sheet has no affinity, so no edge or defence edge applies to it.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.models import CombatOpponent
from world.magic.factories import CharacterAuraFactory, ensure_conversion_pairs
from world.magic.models import Affinity
from world.magic.models.corruption_config import CorruptionConfig
from world.magic.services.corruption import cast_corruption_part
from world.magic.services.entity_affinity import entity_affinity

SWITCH = 50
RATIO = 50
FLOOR = 10


def _config() -> CorruptionConfig:
    """An unsaved config with the starting numbers: floor 10, ratio 50, switch at 50."""
    return CorruptionConfig(
        light_corruption_percent=FLOOR,
        light_corruption_ratio_percent=RATIO,
        full_corruption_from_share=SWITCH,
    )


class CorruptionCurveProperties(HypothesisTestCase):
    """Rule 40: the part a caster takes follows how Abyssal she is."""

    @classmethod
    def setUpTestData(cls) -> None:
        Affinity.objects.clear_cache()
        cls.celestial, cls.primal, cls.abyssal = ensure_conversion_pairs()

    def _caster(self, abyssal: int):
        """A caster whose true aura is ``abyssal`` percent Abyssal and the rest Primal."""
        sheet = CharacterSheetFactory()
        CharacterAuraFactory(
            character=sheet,
            celestial=Decimal(0),
            primal=Decimal(100 - abyssal),
            abyssal=Decimal(abyssal),
        )
        return sheet

    @given(share=st.integers(0, SWITCH - 1))
    @example(share=20)
    @example(share=40)
    @example(share=49)
    def test_below_the_switch_takes_the_larger_of_floor_and_ratio(self, share: int) -> None:
        """Below the switch she takes ``max(floor, share * ratio // 100)``: a warning, growing."""
        part = cast_corruption_part(self._caster(share), _config())
        self.assertEqual(part, max(FLOOR, share * RATIO // 100))

    @given(share=st.integers(SWITCH, 100))
    @example(share=50)
    @example(share=60)
    def test_from_the_switch_takes_the_share(self, share: int) -> None:
        """From the switch she takes her own share of the corruption, never the whole of it."""
        self.assertEqual(cast_corruption_part(self._caster(share), _config()), share)

    @given(
        floor=st.integers(0, 100),
        ratio=st.integers(0, 100),
        switch=st.integers(1, 100),
    )
    def test_no_aura_counts_whole(self, floor: int, ratio: int, switch: int) -> None:
        """A caster with no aura counts as fully Abyssal and takes all of it, whatever the
        three numbers staff set."""
        config = CorruptionConfig(
            light_corruption_percent=floor,
            light_corruption_ratio_percent=ratio,
            full_corruption_from_share=switch,
        )
        self.assertEqual(cast_corruption_part(CharacterSheetFactory(), config), 100)

    @given(share=st.integers(0, 100), added=st.integers(0, 100))
    @example(share=60, added=60)
    def test_a_place_raised_share_never_takes_more_than_all_of_it(
        self, share: int, added: int
    ) -> None:
        """A charged place adds to her Abyssal share (#3771), and the part "never passes 100"
        (``cast_corruption_part``'s docstring): she takes at most all of a cast's corruption."""
        sheet = self._caster(share)
        with patch("world.magic.services.resonance_charge.place_added_share", return_value=added):
            part = cast_corruption_part(sheet, _config())
        self.assertLessEqual(part, 100)
        if share + added >= SWITCH:
            self.assertEqual(part, min(100, share + added))


class AffinityReadProperties(HypothesisTestCase):
    """The one affinity read answers None where nothing types the entity (Review Focus 5)."""

    @classmethod
    def setUpTestData(cls) -> None:
        Affinity.objects.clear_cache()
        cls.celestial, cls.primal, cls.abyssal = ensure_conversion_pairs()

    @given(acting=st.booleans())
    def test_an_opponent_with_no_affinity_and_no_sheet_reads_none(self, acting: bool) -> None:
        """An NPC opponent with no authored affinity and no sheet has no affinity."""
        opponent = CombatOpponent(affinity=None, objectdb=None)
        self.assertIsNone(entity_affinity(opponent, acting=acting))
        self.assertIsNone(entity_affinity(ObjectDBFactory(), acting=acting))
        self.assertIsNone(entity_affinity(None, acting=acting))
