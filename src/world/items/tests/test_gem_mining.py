"""Tests for the gem mining haul engine (Build 0b slice 4)."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
import random

from django.test import TestCase, tag

from world.items.factories import (
    GemDetailsFactory,
    GemGradeFactory,
    ItemTemplateFactory,
)
from world.items.gems.constants import COMMON_VALUE_PER_QUALITY, GemAxis
from world.items.gems.mining import roll_gem_haul
from world.items.gems.models import GemGrade


def _roll(*values):
    """A deterministic d100 source returning ``values`` in order."""
    it = iter(values)
    return lambda: next(it)


class RollGemHaulTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i in range(1, 5):
            GemGradeFactory(axis=GemAxis.SIZE, sort_order=i, label=f"s{i}", multiplier=Decimal(i))
            GemGradeFactory(axis=GemAxis.PURITY, sort_order=i, label=f"p{i}", multiplier=Decimal(i))
        cls.uncut = GemGradeFactory(
            axis=GemAxis.CUT, sort_order=1, label="uncut", multiplier=Decimal("1.0")
        )
        GemGradeFactory(axis=GemAxis.CUT, sort_order=2, label="fine", multiplier=Decimal("1.5"))
        for lvl in (1, 3, 6):
            tmpl = ItemTemplateFactory(name=f"gem-{lvl}", value=100)
            GemDetailsFactory(item_template=tmpl, quality_level=lvl)

    def test_no_rare_find_yields_common_value_only(self):
        # mine_quality 3 → chance 1+3=4; occurrence roll 99 > 4 → no find.
        haul = roll_gem_haul(mine_quality=3, roll=_roll(99))
        self.assertEqual(haul.rare_finds, [])
        self.assertEqual(haul.common_value, 3 * COMMON_VALUE_PER_QUALITY)

    def test_rare_find_is_minted_uncut_with_floored_axes(self):
        # mine_quality 10 → chance 11; occurrence 5 → find; count roll 1 → one find;
        # six rolls per find: two each for type, size and purity.
        haul = roll_gem_haul(mine_quality=10, roll=_roll(5, 1, *[10] * 6))
        self.assertEqual(len(haul.rare_finds), 1)
        gem = haul.rare_finds[0].gem_or_none
        self.assertIsNotNone(gem)
        self.assertEqual(gem.cut_grade, self.uncut)  # born uncut
        self.assertGreaterEqual(gem.size_grade.sort_order, 2)  # floored above the bottom band
        self.assertGreaterEqual(gem.purity_grade.sort_order, 2)
        # loose — no holder; the caller (cron) places it
        self.assertIsNone(haul.rare_finds[0].holder_character_sheet_id)

    def test_count_is_bounded_one_to_four(self):
        # count roll 100 → 1 + (100-1) % 4 = 4 finds. Need 1(occ)+1(count)+4*6 rolls.
        rolls = [5, 100, *([10] * 24)]
        haul = roll_gem_haul(mine_quality=10, roll=_roll(*rolls))
        self.assertEqual(len(haul.rare_finds), 4)

    def test_type_is_not_floored(self):
        # A low type roll can still yield the cheapest gem type (level 1).
        haul = roll_gem_haul(mine_quality=0, minister_bonus=20, roll=_roll(1, 1, *[1] * 6))
        gem = haul.rare_finds[0].gem_or_none
        self.assertEqual(gem.item_instance.template.gem_details.quality_level, 1)

    def test_minister_bonus_raises_chance(self):
        # mine_quality 0 alone → chance 1 (a 5 would miss); minister +20 → chance 21, 5 hits.
        haul = roll_gem_haul(mine_quality=0, minister_bonus=20, roll=_roll(5, 1, *[50] * 6))
        self.assertEqual(len(haul.rare_finds), 1)

    def test_an_axis_with_one_grade_still_gives_it(self):
        GemGrade.objects.filter(axis=GemAxis.SIZE, sort_order__gt=1).delete()
        haul = roll_gem_haul(mine_quality=10, roll=_roll(5, 1, *[77] * 6))
        self.assertEqual(haul.rare_finds[0].gem_or_none.size_grade.sort_order, 1)

    @tag("regression")
    def test_a_good_mine_does_not_find_the_rarest_stone_most(self):
        """Regression for #6172. A mine of quality 25 found the top gem type more often than
        any other, and the top size and purity too."""
        for level in (2, 4, 5, 7, 8, 9, 10):
            template = ItemTemplateFactory(name=f"gem-{level}", value=100)
            GemDetailsFactory(item_template=template, quality_level=level)
        # Many cheap stones at one level leave each of them likelier than the one at the top.
        for number in range(20):
            template = ItemTemplateFactory(name=f"cheap-{number}", value=100)
            GemDetailsFactory(item_template=template, quality_level=1)
        dice = random.Random(6172)  # noqa: S311
        names, sizes = Counter(), Counter()
        for _ in range(300):
            for stone in roll_gem_haul(
                mine_quality=25, roll=lambda: dice.randint(1, 100)
            ).rare_finds:
                names[stone.template.name] += 1
                sizes[stone.gem_or_none.size_grade.sort_order] += 1
        self.assertGreater(names["gem-1"], names["gem-10"])
        self.assertLess(names["gem-10"], names.total() / 50)
        self.assertGreater(sizes[2], sizes[4])
