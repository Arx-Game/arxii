"""Helpers shared by admin page tests."""

from django import forms

from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckRankFactory,
    ResultChartFactory,
    ResultChartOutcomeFactory,
)
from world.traits.models import ResultChart


def form_data(response) -> dict[str, str]:
    """What a browser would post back from a rendered change page: every field as shown."""
    context = response.context
    forms_on_page: list[forms.BaseForm] = [context["adminform"].form]
    data: dict[str, str] = {}
    for inline in context["inline_admin_formsets"]:
        formset = inline.formset
        forms_on_page.append(formset.management_form)
        forms_on_page.extend(formset.forms)
    for form in forms_on_page:
        for name in form.fields:
            bound = form[name]
            value = bound.value()
            if value is None or value is False:
                continue
            data[bound.html_name] = value if isinstance(value, list) else str(value)
    return data


def even_chart() -> None:
    """A two-band chart (SL 1 and SL 3, half each) and the seeded level tables."""
    CheckRankFactory(rank=0, min_points=0)
    seed_modifier_value_tables()
    chart = ResultChartFactory(rank_difference=0, name="Preview even")
    for success_level, low, high in ((1, 1, 50), (3, 51, 100)):
        outcome = CheckOutcomeFactory(
            name=f"Preview SL {success_level}", success_level=success_level
        )
        ResultChartOutcomeFactory(chart=chart, outcome=outcome, min_roll=low, max_roll=high)
    ResultChart.clear_cache()
