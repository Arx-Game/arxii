"""A card's percent on one condition: how fast it builds and how hard it penalises (#5381).

The owner's rules, from the issue:

    97. "Shameless is immune through a build rate of minus 100% on Embarrassed, Humiliated
    and Shamed. The condition never gains a point on the character, so it never lands. The
    condition code's rule of 'no binary immunity' stays as written."

    "Vainglorious ... embarrassment advances twice as fast."

    Ledger: "A card's build rate for a condition", "A card's smaller penalty for a
    condition", and "The link from a lever to its condition: staff say which condition a
    rate applies to ... a rename would silently switch the card off."

The rules themselves are in ``integration_tests/fuzz/test_condition_rate_properties.py``;
this file keeps the regression test for a severity that mirrors another counter.
"""

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.magic.constants import PLACE_SECOND_STAGE_SEVERITY, PlaceStage
from world.magic.services.place_conditions import _move_to_stage
from world.mechanics.constants import (
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
)
from world.mechanics.models import ModifierTarget
from world.mechanics.test_helpers import grant_condition_percent
from world.species.services import _sync_condition_severity

BUILD = CONDITION_INTENSITY_PERCENT_CATEGORY_NAME


class ConditionPercentCase(TestCase):
    """A character, and one condition that lasts until cured and has no stages."""

    def setUp(self) -> None:
        # The lever map is a class-level cache; a row from a rolled-back test must not
        # answer for this one.
        ModifierTarget.clear_trait_cache()
        self.addCleanup(ModifierTarget.clear_trait_cache)
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.embarrassed = ConditionTemplateFactory(
            name="Embarrassed",
            default_duration_type=DurationType.UNTIL_CURED,
            default_duration_value=0,
        )


class BuildRateTests(ConditionPercentCase):
    @tag("regression")
    def test_a_condition_that_mirrors_a_counter_reaches_it_at_a_slower_build_rate(self) -> None:
        """Regression for #5381. A condition whose severity mirrors another counter (the
        sunlight a character stands in, the stage of a place) lands on the counter's value
        whatever the bearer's build rate: only a gain that is not a mirror is scaled."""
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -50)

        carried = _sync_condition_severity(self.character, self.embarrassed, None, 6)
        self.assertEqual(carried.severity, 6)

        other = CharacterSheetFactory()
        grant_condition_percent(other, BUILD, self.embarrassed, -100)
        placed = ConditionInstanceFactory(
            target=other.character, condition=self.embarrassed, severity=1
        )
        _move_to_stage(placed, PlaceStage.SECOND)
        self.assertEqual(placed.severity, PLACE_SECOND_STAGE_SEVERITY)
