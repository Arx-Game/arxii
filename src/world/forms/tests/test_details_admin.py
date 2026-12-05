"""Staff correcting a details box on its admin page (#5403)."""

from django.test import TestCase, tag
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import untouched_post
from world.forms.factories import FormTraitFactory
from world.forms.models import DetailsBox, HiddenFeature
from world.scenes.factories import PersonaFactory


@tag("regression")
class DeleteHiddenFeatureTests(TestCase):
    """Regression for #5403.

    A hidden feature whose target was deleted kept its persona from ever being removed,
    and no page let staff delete the row.
    """

    def setUp(self) -> None:
        self.box = DetailsBox.objects.create(persona=PersonaFactory())
        self.lost = HiddenFeature.objects.create(box=self.box, how="<words with no target>")
        self.kept = HiddenFeature.objects.create(
            box=self.box, trait=FormTraitFactory(), how="<words about a part>"
        )
        self.client.force_login(AccountFactory(is_staff=True, is_superuser=True))
        self.url = reverse("admin:arxii_detailsbox_change", args=[self.box.pk])

    def _post(self, *deleting: HiddenFeature):
        page = self.client.get(self.url)
        data = untouched_post(page)
        [inline] = page.context["inline_admin_formsets"]
        for form in inline.formset.forms:
            if form.instance in deleting:
                data[f"{form.prefix}-DELETE"] = "on"
        return self.client.post(self.url, data)

    def _words(self) -> set[str]:
        return set(HiddenFeature.objects.filter(box=self.box).values_list("how", flat=True))

    def test_saving_the_page_deletes_nothing(self) -> None:
        self.assertEqual(self._post().status_code, 302)
        self.assertEqual(self._words(), {"<words with no target>", "<words about a part>"})

    def test_staff_delete_a_row_that_lost_its_target(self) -> None:
        self.assertEqual(self._post(self.lost).status_code, 302)
        self.assertEqual(self._words(), {"<words about a part>"})

    def test_a_row_that_still_names_something_is_not_deleted(self) -> None:
        self.assertEqual(self._post(self.kept).status_code, 200)
        self.assertEqual(self._words(), {"<words with no target>", "<words about a part>"})
