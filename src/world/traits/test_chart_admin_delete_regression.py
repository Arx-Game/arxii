"""Deleting result charts from the admin list drops the chart cache (#5373)."""

from django.contrib.admin.sites import site
from django.test import RequestFactory, TestCase, tag

from world.traits.models import ResultChart


@tag("regression")
class ChartAdminDeleteRegressionTests(TestCase):
    def test_a_chart_deleted_by_the_list_action_is_not_read_again(self) -> None:
        """Regression for #5373."""
        self.addCleanup(ResultChart.clear_cache)
        chart = ResultChart.objects.create(rank_difference=0, name="<Doomed chart>")
        self.assertEqual(ResultChart.get_chart_for_difference(0), chart)

        site.get_model_admin(ResultChart).delete_queryset(
            RequestFactory().post("/"), ResultChart.objects.filter(pk=chart.pk)
        )

        self.assertIsNone(ResultChart.get_chart_for_difference(0))
