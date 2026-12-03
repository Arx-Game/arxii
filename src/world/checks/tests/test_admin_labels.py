"""The result chart and consequence admin pages read the way players and staff do (#5373)."""

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from world.checks.admin import ConsequenceAdmin
from world.checks.factories import ConsequenceFactory
from world.traits.admin import ResultChartAdmin
from world.traits.factories import (
    CheckOutcomeFactory,
    ResultChartFactory,
    ResultChartOutcomeFactory,
)
from world.traits.models import ResultChart


class ResultChartListTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = get_user_model().objects.create_user(
            username="chartkeeper", password="pw", is_staff=True, is_superuser=True
        )
        cls.chart = ResultChartFactory(rank_difference=-40, name="<Daunting chart>")
        failure = CheckOutcomeFactory(name="<Failure here>", success_level=-1)
        success = CheckOutcomeFactory(name="<Success here>", success_level=1)
        great = CheckOutcomeFactory(name="<Great here>", success_level=2)
        ResultChartOutcomeFactory(chart=cls.chart, outcome=failure, min_roll=1, max_roll=70)
        ResultChartOutcomeFactory(chart=cls.chart, outcome=success, min_roll=71, max_roll=90)
        ResultChartOutcomeFactory(chart=cls.chart, outcome=great, min_roll=91, max_roll=100)

    def test_the_list_edits_the_name_and_links_the_rank_difference(self) -> None:
        chart_admin = admin.site._registry[ResultChart]
        self.assertIsInstance(chart_admin, ResultChartAdmin)
        self.assertEqual(chart_admin.list_editable, ["name"])
        self.assertEqual(chart_admin.list_display_links, ["rank_difference"])
        self.assertEqual(
            list(chart_admin.list_display), ["rank_difference", "name", "success_or_better"]
        )

    def test_the_list_shows_the_share_that_is_success_or_better(self) -> None:
        self.client.force_login(self.staff)
        page = self.client.get(reverse("admin:arxii_resultchart_changelist"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Success or better")
        self.assertContains(page, "30%")

    def test_a_name_changed_in_the_list_is_saved(self) -> None:
        self.client.force_login(self.staff)
        url = reverse("admin:arxii_resultchart_changelist")
        page = self.client.get(url)
        formset = page.context["cl"].formset
        data = {
            formset.management_form.add_prefix(key): str(formset.management_form[key].value())
            for key in formset.management_form.fields
        }
        for form in formset.forms:
            prefix = form.prefix
            data[f"{prefix}-id"] = str(form.instance.pk)
            data[f"{prefix}-name"] = (
                "<Renamed chart>" if form.instance.pk == self.chart.pk else form.instance.name
            )
        data["_save"] = "Save"
        self.client.post(url, data)
        self.assertEqual(ResultChart.objects.get(pk=self.chart.pk).name, "<Renamed chart>")


class ConsequenceLabelTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = get_user_model().objects.create_user(
            username="consequencekeeper", password="pw", is_staff=True, is_superuser=True
        )
        cls.consequence = ConsequenceFactory(label="<A fall>", character_loss=True)

    def test_the_form_labels_the_two_fields_as_staff_read_them(self) -> None:
        self.client.force_login(self.staff)
        page = self.client.get(
            reverse("admin:arxii_consequence_change", args=[self.consequence.pk])
        )
        fields = page.context["adminform"].form.fields
        self.assertEqual(fields["character_loss"].label, "Can kill")
        self.assertEqual(fields["theater"].label, "Spin the wheel")
        self.assertTrue(fields["character_loss"].help_text)
        self.assertTrue(fields["theater"].help_text)

    def test_the_list_headers_use_the_same_words(self) -> None:
        consequence_admin = admin.site._registry[type(self.consequence)]
        self.assertIsInstance(consequence_admin, ConsequenceAdmin)
        self.client.force_login(self.staff)
        page = self.client.get(reverse("admin:arxii_consequence_changelist"))
        self.assertContains(page, "Can kill")
        self.assertContains(page, "Spin the wheel")
        self.assertNotContains(page, "Character loss")
        self.assertNotContains(page, "Theater")
