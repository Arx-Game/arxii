"""The Mage Scar admin page's sight text, which its condition holds (#5403)."""

from unittest.mock import patch

from django.test import TestCase, tag
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import untouched_post
from world.magic.admin import MagicalAlterationTemplateAdmin
from world.magic.factories import MagicalAlterationTemplateFactory


@tag("regression")
class FailedSightTextSaveTests(TestCase):
    """Regression for #5403.

    A save that failed after the sight text was written left the new text on the shared
    condition, which the game then read though the database never held it.
    """

    def test_a_save_that_fails_leaves_the_stored_text(self) -> None:
        scar = MagicalAlterationTemplateFactory()
        condition = scar.condition_template
        condition.sight_text = "<stored text>"
        condition.save(update_fields=["sight_text"])
        self.client.force_login(AccountFactory(is_staff=True, is_superuser=True))
        self.client.raise_request_exception = False
        url = reverse("admin:arxii_magicalalterationtemplate_change", args=[scar.pk])
        posted = untouched_post(self.client.get(url))
        posted["sight_text"] = "<refused text>"

        with patch.object(
            MagicalAlterationTemplateAdmin, "save_related", side_effect=RuntimeError
        ) as save_related:
            response = self.client.post(url, posted)

        save_related.assert_called_once()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(condition.sight_text, "<stored text>")
