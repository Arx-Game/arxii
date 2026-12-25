"""Which tiers a table must cover, and a named tier kept at its level (#5381, #5660).

The lift itself and the rule for a tier with no row are properties in
``integration_tests/fuzz/test_reverie_properties.py`` and ``test_outcome_tier_properties.py``.
"""

from django.test import TestCase, tag

from world.checks.outcome_tiers import tiers_needing_a_row
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.models import CheckOutcome, ResultChart, ResultChartOutcome
from world.traits.services import ensure_canonical_check_outcome

LADDER = (
    "Critical Failure",
    "Failure",
    "Partial Success",
    "Success",
    "Critical Success",
    "Spectacular Success",
    "Inhumanly Successful",
)


class TheTwoTiers(TestCase):
    def test_a_drifted_row_is_put_back_at_its_level(self) -> None:
        CheckOutcome.objects.create(name="Spectacular Success", success_level=9)

        assert ensure_canonical_check_outcome("Spectacular Success").success_level == 3


class TheNearestLowerTierRule(TestCase):
    """A table keyed on a tier is asked for the tiers a roll can land on."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.tiers = {name: ensure_canonical_check_outcome(name) for name in LADDER}

    @tag("regression")
    def test_a_tier_no_roll_lands_on_needs_no_row(self) -> None:
        """Regression for #5660.

        The issue: "The function now returns the five named results, and any other result a
        chart can roll. A result that no roll reaches needs no award." A volatile object's
        "Detonation" goes off with no roll; staff put "Glancing" on a chart.
        """
        CheckOutcome.objects.create(name="Detonation", success_level=0)
        glancing = CheckOutcome.objects.create(name="Glancing", success_level=0)
        chart = ResultChart.objects.create(rank_difference=40, name="Trivial")
        for low, high in ((1, 50), (51, 100)):
            ResultChartOutcome.objects.create(
                chart=chart, outcome=glancing, min_roll=low, max_roll=high
            )

        names = list(tiers_needing_a_row().values_list("name", flat=True))

        assert sorted(names) == sorted([*CANONICAL_OUTCOME_LEVELS, "Glancing"])
