"""Effect rows for a condition and for one of its stages save from the admin (#5555).

An effect row belongs to a condition or to one stage, never both (the
``exactly_one_target`` check on every ``ConditionOrStageEffect`` table). The Condition
template page used to offer a "Stage" box on each effect table, and an inline always
sets its parent, so a row that named a stage was saved with both and the database
refused the whole page. Each test here goes through the page's own POST, because the
form's validation never sees a rule that includes the inline's parent.
"""

import re

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db.models import Model
from django.forms import ModelMultipleChoiceField
from django.test import TestCase, tag
from django.urls import reverse

from world.admin_utils import OneRowPerFormSet
from world.conditions.factories import ConditionStageFactory, ConditionTemplateFactory
from world.conditions.models import (
    ConditionModifierEffect,
    ConditionOrStageEffect,
    ConditionStage,
    ConditionTemplate,
)
from world.mechanics.factories import ModifierTargetFactory


def _effect_models() -> list[type[Model]]:
    """Every concrete table that holds a row for a condition or for one stage."""
    found: list[type[Model]] = []
    pending = list(ConditionOrStageEffect.__subclasses__())
    while pending:
        model = pending.pop()
        pending.extend(model.__subclasses__())
        if not model._meta.abstract:
            found.append(model)
    return sorted(found, key=lambda model: model.__name__)


def _form_data(response) -> dict:
    """Every field of the rendered change form and its inline rows, as a browser posts them."""
    forms = [response.context["adminform"].form]
    for inline in response.context["inline_admin_formsets"]:
        forms.append(inline.formset.management_form)
        forms.extend(inline.formset.forms)
    data = {}
    for form in forms:
        for name, field in form.fields.items():
            value = form.initial.get(name, field.initial)
            if callable(value):
                value = value()
            if value is None:
                value = ""
            elif isinstance(value, bool):
                value = "on" if value else ""
            elif isinstance(value, list):
                value = [str(v.pk) if isinstance(v, Model) else str(v) for v in value]
            elif isinstance(value, Model):
                value = str(value.pk)
            if value == "" and isinstance(field, ModelMultipleChoiceField):
                continue  # a browser sends nothing for a multi-select with no pick
            data[form.add_prefix(name)] = value
    return data


def _formset_for(case: TestCase, response, model: type[Model]):
    """The page's inline formset for ``model``; fails the test when the page has none."""
    found = [
        inline.formset
        for inline in response.context["inline_admin_formsets"]
        if inline.formset.model is model
    ]
    case.assertEqual(len(found), 1, f"the page must offer one table of {model.__name__}")
    return found[0]


def _add_row(data: dict, formset, **fields: str) -> None:
    """Add one new row to ``formset`` in the posted ``data``."""
    prefix = formset.prefix
    index = int(data[f"{prefix}-TOTAL_FORMS"])
    for name, value in fields.items():
        data[f"{prefix}-{index}-{name}"] = value
    data[f"{prefix}-TOTAL_FORMS"] = str(index + 1)


def _browser_pick(bound_field) -> str:
    """The value a browser posts for a select box left as the page rendered it.

    A select with no option marked ``selected`` shows, and posts, its first option.
    """
    html = str(bound_field)
    selected = re.search(r'<option value="([^"]*)" selected', html)
    if selected:
        return selected.group(1)
    return re.search(r'<option value="([^"]*)"', html).group(1)


@tag("regression")
class ConditionEffectRowAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = get_user_model().objects.create_superuser(
            username="effect-rows-staff", email="effect-rows@example.com", password="x"
        )
        cls.template = ConditionTemplateFactory(name="Dismay 5555", has_progression=True)
        cls.stage = ConditionStageFactory(
            condition=cls.template, stage_order=1, name="Alas", rounds_to_next=None
        )
        cls.target = ModifierTargetFactory(name="mental_5555")
        cls.template_url = reverse("admin:arxii_conditiontemplate_change", args=[cls.template.pk])
        cls.stage_url = reverse("admin:arxii_conditionstage_change", args=[cls.stage.pk])

    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def test_condition_page_never_saves_a_row_for_both_a_condition_and_a_stage(self) -> None:
        """Regression for #5555.

        The post carries a stage on the row, as the old "Stage" box sent it. The page
        must save the row for the condition alone and must not end on a database error.
        """
        page = self.client.get(self.template_url)
        data = _form_data(page)
        _add_row(
            data,
            _formset_for(self, page, ConditionModifierEffect),
            stage=str(self.stage.pk),
            modifier_target=str(self.target.pk),
            value="-25",
            amount_per="1",
        )

        response = self.client.post(self.template_url, data)

        self.assertEqual(response.status_code, 302)
        row = ConditionModifierEffect.objects.get(modifier_target=self.target)
        self.assertEqual((row.condition_id, row.stage_id), (self.template.pk, None))

    def test_stage_page_saves_a_stat_modifier_for_that_stage(self) -> None:
        """Regression for #5555."""
        page = self.client.get(self.stage_url)
        data = _form_data(page)
        _add_row(
            data,
            _formset_for(self, page, ConditionModifierEffect),
            modifier_target=str(self.target.pk),
            value="-25",
            amount_per="1",
        )

        response = self.client.post(self.stage_url, data)

        self.assertEqual(response.status_code, 302)
        row = ConditionModifierEffect.objects.get(modifier_target=self.target)
        self.assertEqual((row.condition_id, row.stage_id, row.value), (None, self.stage.pk, -25))

    def test_two_rows_on_one_target_are_refused_with_a_message(self) -> None:
        """Regression for #5555.

        One stat modifier per condition and target is a partial unique rule, which
        neither Django's formset check nor a row's own validation reads.
        """
        page = self.client.get(self.template_url)
        data = _form_data(page)
        formset = _formset_for(self, page, ConditionModifierEffect)
        for value in ("-25", "-50"):
            _add_row(
                data, formset, modifier_target=str(self.target.pk), value=value, amount_per="1"
            )

        response = self.client.post(self.template_url, data)

        self.assertEqual(response.status_code, 200)
        self.assertIn("is already on another row", str(response.context["errors"]))
        self.assertFalse(ConditionModifierEffect.objects.filter(modifier_target=self.target))

    def test_each_effect_table_has_one_owner_on_each_page(self) -> None:
        """Regression for #5555.

        A page whose inline offered the other owner could save a row with both. Every
        effect table is on the condition's page without "stage" and on the stage's page
        without "condition", and each checks its own doubled rows.
        """
        request = self.client.get(self.template_url).wsgi_request
        pages = (
            (ConditionTemplate, self.template, "stage"),
            (ConditionStage, self.stage, "condition"),
        )
        for parent_model, parent, other_owner in pages:
            model_admin = admin.site._registry[parent_model]
            inlines = {
                inline.model: inline for inline in model_admin.get_inline_instances(request, parent)
            }
            for model in _effect_models():
                with self.subTest(page=parent_model.__name__, table=model.__name__):
                    self.assertIn(model, inlines)
                    formset = inlines[model].get_formset(request, parent)
                    self.assertNotIn(other_owner, formset.form.base_fields)
                    self.assertTrue(issubclass(formset, OneRowPerFormSet))


@tag("regression")
class RetiredChoiceAdminTests(TestCase):
    """A stored value the form no longer offers is shown as stored, and is never replaced
    by the first choice without the staff member choosing (#5555)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = get_user_model().objects.create_superuser(
            username="retired-choice-staff", email="retired-choice@example.com", password="x"
        )
        cls.template = ConditionTemplateFactory(name="Embarrassed 5555")
        # ``save`` does not validate choices, which is how these values reached production.
        cls.template.default_duration_type = "hours"
        cls.template.stack_behavior = "refresh"
        cls.template.save()
        cls.url = reverse("admin:arxii_conditiontemplate_change", args=[cls.template.pk])

    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def test_saving_the_page_as_rendered_keeps_the_stored_values(self) -> None:
        """Regression for #5555."""
        page = self.client.get(self.url)
        form = page.context["adminform"].form
        data = _form_data(page)
        for name in ("default_duration_type", "stack_behavior"):
            data[name] = _browser_pick(form[name])

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 200)
        errors = response.context["adminform"].form.errors
        self.assertIn("default_duration_type", errors)
        self.assertIn("stack_behavior", errors)
        stored = ConditionTemplate.objects.filter(pk=self.template.pk).values_list(
            "default_duration_type", "stack_behavior"
        )
        self.assertEqual(list(stored), [("hours", "refresh")])

    def test_the_form_names_the_stored_value(self) -> None:
        """Regression for #5555."""
        page = self.client.get(self.url)
        form = page.context["adminform"].form

        self.assertIn("hours", str(form["default_duration_type"]))
        self.assertIn("refresh", str(form["stack_behavior"]))
