"""A new credited row on a stock admin page starts credited to the operator.

Read through the real add and change pages: the form the page renders is the one a
person fills in, so its starting values are what the operator sees.
"""

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB

from web.admin.authoring.contributors import link_contributor
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.conditions.factories import ConditionTemplateFactory


class NewRowCreditTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = AccountDB.objects.create_superuser("owner", "owner@example.com", "pw-123456")
        cls.contributor = link_contributor(cls.owner, name="Owner")
        cls.unlinked = AccountDB.objects.create_superuser(
            "unlinked", "unlinked@example.com", "pw-123456"
        )
        cls.consequence = ConsequenceFactory()
        cls.effect = ConsequenceEffectFactory(
            consequence=cls.consequence, condition_template=ConditionTemplateFactory()
        )

    def _initial(self, form) -> dict:
        names = ("written_by", "written_on", "reviewed_by", "reviewed_on")
        return {name: form[name].value() for name in names}

    def test_add_form_starts_credited_to_the_operator_today(self) -> None:
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("admin:arxii_consequence_add"))

        today = timezone.localdate()
        self.assertEqual(
            self._initial(resp.context["adminform"].form),
            {
                "written_by": self.contributor.pk,
                "written_on": today,
                "reviewed_by": self.contributor.pk,
                "reviewed_on": today,
            },
        )

    def test_a_saved_row_keeps_its_own_blank_credit(self) -> None:
        self.client.force_login(self.owner)
        resp = self.client.get(
            reverse("admin:arxii_consequence_change", args=[self.consequence.pk])
        )

        main = self._initial(resp.context["adminform"].form)
        saved_inline, extra_inline = resp.context["inline_admin_formsets"][0].formset.forms

        self.assertEqual(set(main.values()), {None})
        self.assertEqual(set(self._initial(saved_inline).values()), {None})
        self.assertEqual(self._initial(extra_inline)["written_by"], self.contributor.pk)
        self.assertEqual(self._initial(extra_inline)["reviewed_on"], timezone.localdate())

    def test_saving_with_the_blank_inline_row_untouched_adds_no_row(self) -> None:
        """A pre-filled credit alone does not make the empty inline row a row to save."""
        self.client.force_login(self.owner)
        url = reverse("admin:arxii_consequence_change", args=[self.consequence.pk])
        resp = self.client.get(url)

        data: dict = {}
        forms = [resp.context["adminform"].form]
        for inline in resp.context["inline_admin_formsets"]:
            formset = inline.formset
            forms.extend(formset.forms)
            for field in formset.management_form:
                data[field.html_name] = field.value()
        for form in forms:
            for bound in form:
                value = bound.value()
                if value is None or value is False:
                    continue
                data[bound.html_name] = (
                    [str(v) for v in value] if isinstance(value, list) else str(value)
                )
        data["_continue"] = "Save and continue editing"
        resp = self.client.post(url, data)

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.consequence.effects.count(), 1)

    def test_an_operator_with_no_contributor_gets_blank_fields(self) -> None:
        self.client.force_login(self.unlinked)
        resp = self.client.get(reverse("admin:arxii_consequence_add"))

        self.assertEqual(set(self._initial(resp.context["adminform"].form).values()), {None})
