"""A lane that values no sizes refuses the rows that size a modifier (#5093)."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.modifier_models import (
    ModifierSizeFraction,
    ModifierTaper,
    ModifierValue,
)


class SizedLaneOnlyTests(SimpleTestCase):
    """U-keep: staff form validation on rows, no player seam."""

    def test_a_lane_with_no_sizes_refuses_size_fractions_overrides_and_tapers(self) -> None:
        rows = (
            ModifierSizeFraction(lane=ModifierLane.ANIMA_POOL, size=3, fraction=Decimal("0.5")),
            ModifierValue(lane=ModifierLane.MOON_TUNING, level=1, size=3, value=4),
            ModifierTaper(
                lane=ModifierLane.HOLLOW_MAX,
                source_kind=ModifierSourceKind.CONDITION,
                ratio=Decimal("0.5"),
                floor=Decimal("0.5"),
            ),
        )
        for row in rows:
            with self.subTest(row=type(row).__name__), self.assertRaises(ValidationError) as caught:
                row.clean()
            self.assertIn("lane", caught.exception.message_dict)

    def test_a_sized_lane_is_accepted(self) -> None:
        ModifierSizeFraction(lane=ModifierLane.TO_HIT, size=3, fraction=Decimal("0.5")).clean()
