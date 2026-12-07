"""A fight simulation leaves nothing it rolled back in the check caches."""

from __future__ import annotations

from django.test import TestCase, tag

from world.checks.slide import load_ranks
from world.combat.constants import OpponentTier
from world.combat.simulation import SimulationParams, run_party_vs_boss_simulation
from world.combat.test_helpers import seed_damage_levels
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckRank, ResultChart, ResultChartOutcome


@tag("regression")
class SimulationLeavesNoRolledBackRowsCached(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_live_reads_after_a_run_are_the_stored_rows(self) -> None:
        """Regression for #5373. Rows seeded inside the rolled-back batch stayed cached."""
        seed_check_resolution_tables()
        # Staff removed the top rank and moved the first band of every chart, so the
        # batch's seeder adds the rank back and a second first band.
        CheckRank.objects.filter(pk=CheckRank.objects.order_by("-rank").first().pk).delete()
        for chart in ResultChart.objects.all():
            band = ResultChartOutcome.objects.filter(chart=chart).order_by("min_roll").first()
            band.min_roll += 1
            band.save()
        ranks = load_ranks()

        run_party_vs_boss_simulation(
            SimulationParams(party_size=2, tier=OpponentTier.MOOK, iterations=2, round_cap=10)
        )

        self.assertEqual(load_ranks(), ranks)
        for chart in ResultChart.objects.all():
            live = ResultChart.get_chart_for_difference(chart.rank_difference)
            self.assertEqual(
                sorted((row.pk, row.min_roll) for row in live.cached_outcome_rows),
                sorted(
                    ResultChartOutcome.objects.filter(chart=chart).values_list("pk", "min_roll")
                ),
                chart.name,
            )
