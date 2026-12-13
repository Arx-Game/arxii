"""A condition's meter preset key is checked when staff save it, not when a fight uses it."""

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.forms.models import model_to_dict
from django.test import RequestFactory, TestCase, tag

from world.conditions.admin import ConditionTemplateAdmin
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionTemplate


@tag("regression")
class ConditionMeterPresetValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = get_user_model().objects.create_superuser(
            username="meter-preset-staff", email="meter-preset@example.com", password="x"
        )
        cls.template_pk = ConditionTemplateFactory(name="Preset check 5517").pk

    def _form(self, meter_preset: str):
        """The admin's own change form for the condition, posted with ``meter_preset``."""
        template = ConditionTemplate.objects.get(pk=self.template_pk)
        request = RequestFactory().get("/")
        request.user = self.staff
        admin = ConditionTemplateAdmin(ConditionTemplate, AdminSite())
        form_class = admin.get_form(request, template)
        data = {
            name: value
            for name, value in model_to_dict(template).items()
            if name in form_class.base_fields and value not in (None, [])
        }
        data["meter_preset"] = meter_preset
        return form_class(data=data, instance=template)

    def test_unknown_preset_key_is_refused_naming_the_key(self) -> None:
        """Regression for #5517. A key no preset or published meter has is refused on save."""
        form = self._form("no-such-meter")
        self.assertFalse(form.is_valid())
        problems = " ".join(form.errors.get("meter_preset", []))
        self.assertIn("no-such-meter", problems)
        self.assertIn("Meter definitions", problems)

    def test_built_in_preset_key_and_blank_are_accepted(self) -> None:
        """Regression for #5517. The built-in grip preset and a blank key still save."""
        for key in ("grip", "severity", ""):
            with self.subTest(key=key):
                form = self._form(key)
                form.is_valid()
                self.assertNotIn("meter_preset", form.errors)
