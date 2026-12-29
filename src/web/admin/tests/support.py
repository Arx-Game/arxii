"""Helpers shared by admin page tests."""

from pathlib import Path
import re

from django import forms
from django.conf import settings
from django.contrib.staticfiles import finders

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


def stylesheet_hrefs(body: str) -> list[str]:
    """Every stylesheet a rendered page links, in order."""
    hrefs = []
    for tag in re.findall(r"<link[^>]*>", body):
        if 'rel="stylesheet"' not in tag:
            continue
        match = re.search(r'href="([^"]+)"', tag)
        if match is not None:
            hrefs.append(match.group(1))
    return hrefs


def reachable_css(body: str) -> str:
    """The CSS that actually reaches a rendered page: its inline styles plus every
    linked stylesheet resolved off disk (#3667)."""
    css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", body, flags=re.DOTALL))
    missing: list[str] = []
    for href in stylesheet_hrefs(body):
        if not href.startswith(settings.STATIC_URL):
            continue
        found = finders.find(href[len(settings.STATIC_URL) :].partition("?")[0])
        if found is None:
            missing.append(href)
            continue
        css += "\n" + Path(found).read_text()
    if missing:
        msg = f"the page links stylesheets that do not resolve: {missing}"
        raise AssertionError(msg)
    return css


def emitted_classes(template_path: Path) -> set[str]:
    """Every class token a template emits, template tags stripped."""
    markup = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", "", template_path.read_text(), flags=re.DOTALL)
    emitted: set[str] = set()
    for attr in re.findall(r'class="([^"]*)"', markup):
        emitted.update(token for token in attr.split() if token)
    return emitted
