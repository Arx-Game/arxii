"""Staff can set every editable ``ConditionTemplate`` field on its admin page (#5233).

``ConditionTemplateAdmin`` lists its fields by hand, so a model field that no fieldset
names is left off the form without any error.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase, tag
from django.urls import reverse

from web.admin.checks import CREDIT_FIELD_NAMES
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionTemplate


def _editable_field_names() -> set[str]:
    """Every field of the model that a ModelForm can write."""
    opts = ConditionTemplate._meta
    return {
        field.name
        for field in (*opts.concrete_fields, *opts.many_to_many)
        if field.editable and not field.auto_created
    }


@tag("regression")
class ConditionTemplateAdminFieldsTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = get_user_model().objects.create_superuser(
            username="cond-fields-staff", email="cond-fields@example.com", password="x"
        )
        cls.template = ConditionTemplateFactory(name="Shadowed 5233")

    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def _assert_offers_every_field(self, url: str) -> None:
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        offered = set(resp.context["adminform"].form.fields)
        # Credit is on no admin form: it is set on save (#5596).
        expected = _editable_field_names() - set(CREDIT_FIELD_NAMES)
        self.assertEqual(sorted(expected - offered), [])

    def test_add_form_offers_every_editable_field(self) -> None:
        """Regression for #5233."""
        self._assert_offers_every_field(reverse("admin:arxii_conditiontemplate_add"))

    def test_change_form_offers_every_editable_field(self) -> None:
        """Regression for #5233."""
        self._assert_offers_every_field(
            reverse("admin:arxii_conditiontemplate_change", args=[self.template.pk])
        )
