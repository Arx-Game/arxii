"""The admin's front page and sidebar list the pages a staff member uses (#5600).

Through the admin's HTTP views: the page list each response was drawn from, and the
markup the style rules key on.
"""

from datetime import timedelta
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Any

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, override_settings, tag
from django.test.client import Client
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache

from typeclasses.accounts import Account
from web.admin.models import AdminPinnedModel
from web.admin.pages_in_use import RECENTLY_USED_DAYS, recently_saved_on
from world.boards.models import Board
from world.checks.models import Consequence
from world.contributors.models import ContentContributor
from world.forms.models import FormTrait
from world.mechanics.models import Property
from world.skills.models import Skill

FRONT_PAGE = "admin:index"
LIST_PAGE = "admin:arxii_property_changelist"


def _saved(account_pk: int, model: type, days_ago: int, action: int = CHANGE) -> None:
    """Record that the account saved a row of ``model`` on its admin page, ``days_ago``."""
    LogEntry.objects.create(
        user_id=account_pk,
        content_type=ContentType.objects.get_for_model(model, for_concrete_model=False),
        object_id="1",
        object_repr="a row",
        action_flag=action,
        change_message="",
        action_time=timezone.now() - timedelta(days=days_ago),
    )


class PagesInUseTests(TestCase):
    """One scenario: Boards is pinned, and three accounts with different saves.

    ``owner`` saved a Consequence five days ago and a Property just outside the window.
    ``other`` saved a Skill yesterday. ``newcomer`` has saved nothing.
    """

    client: Client

    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner_pk = AccountDB.objects.create_superuser("owner", "o@example.com", "pw-1").pk
        cls.other_pk = AccountDB.objects.create_superuser("other", "t@example.com", "pw-1").pk
        cls.newcomer_pk = AccountDB.objects.create_superuser("newcomer", "n@example.com", "pw-1").pk
        _saved(cls.owner_pk, Consequence, days_ago=5)
        _saved(cls.owner_pk, Property, days_ago=RECENTLY_USED_DAYS + 1)
        _saved(cls.other_pk, Skill, days_ago=1, action=ADDITION)
        flush_cache()

    def setUp(self) -> None:
        flush_cache()
        # The pin is keyed by the model's domain, as the Pin button stores it.
        AdminPinnedModel.objects.create(app_label="boards", model_name="board")

    def _get(self, account_pk: int, page: str, query: str = "") -> Any:
        self.client.force_login(AccountDB.objects.get(pk=account_pk))
        resp = self.client.get(reverse(page) + query)
        self.assertEqual(resp.status_code, 200)
        return resp

    def _in_use(self, resp: Any, key: str) -> dict[type, bool]:
        """Whether each page of the list behind ``resp`` is marked in use."""
        return {
            page["model"]: page["in_use"]
            for app in resp.context[key]
            if app["app_label"] != "_recent"
            for page in app["models"]
        }

    def test_the_front_page_lists_pinned_pages_and_the_accounts_own_recent_saves(self) -> None:
        resp = self._get(self.owner_pk, FRONT_PAGE)

        in_use = self._in_use(resp, "app_list")
        self.assertEqual({model for model, used in in_use.items() if used}, {Board, Consequence})
        # Saved on too long ago, and saved on by another account.
        self.assertFalse(in_use[Property])
        self.assertFalse(in_use[Skill])
        self.assertContains(resp, '<div id="page-list" class="only-in-use">')
        self.assertContains(resp, '<tr class="model-consequence page-row page-in-use">')
        self.assertContains(resp, '<tr class="model-property page-row">')
        self.assertContains(resp, '<a href="?all=1" id="page-list-toggle">All pages</a>')
        self.assertContains(resp, 'id="page-search"')

    def test_the_search_box_is_drawn_above_every_group(self) -> None:
        """The matches are listed right under the box, so it has to be first (#5623)."""
        page = self._get(self.owner_pk, FRONT_PAGE).content.decode()

        self.assertLess(page.index('id="page-search"'), page.index('class="app-group"'))
        self.assertLess(page.index('id="page-search"'), page.index('id="page-list"'))

    @tag("regression")
    def test_a_page_row_names_its_models_code_name_for_the_search(self) -> None:
        """Regression for #6063. A page is found by its code name, not only its title.

        "Form traits" is the page of the model ``FormTrait``. Typing ``formtrait`` found
        nothing, because the search had only the title to compare. The search script
        reads the code name off the row, on the front page and in the sidebar.
        """
        self.assertEqual(FormTrait._meta.verbose_name_plural, "form traits")
        form_traits = reverse("admin:arxii_formtrait_changelist")

        front = self._get(self.owner_pk, FRONT_PAGE)
        side = self._get(self.owner_pk, LIST_PAGE)

        self.assertContains(
            front, f'<th scope="row" data-model="FormTrait"><a href="{form_traits}">Form traits</a>'
        )
        self.assertContains(side, '-formtrait" data-model="FormTrait">')

    def _versions(self) -> dict[str, str]:
        """The version on each of the two links every admin page carries."""
        page = self._get(self.owner_pk, LIST_PAGE).content.decode()
        link = r'"/static/admin/(css/arx_admin\.css|js/arx_admin\.js)\?v=(\w+)"'
        found = dict(re.findall(link, page))
        self.assertEqual(sorted(found), ["css/arx_admin.css", "js/arx_admin.js"], page[:1500])
        return found

    @tag("regression")
    def test_a_changed_admin_stylesheet_gets_a_new_address(self) -> None:
        """Regression for #6093. A changed file has a new address, so no old copy answers.

        The sidebar's search is the work of ``arx_admin.js`` and ``arx_admin.css``
        together. Both were served under one unchanging address with no cache rule, so
        after a deploy a browser paired the new script with the stylesheet it still held,
        and the search showed every page. The link now carries a version made from the
        file's content.
        """
        before = self._versions()

        with TemporaryDirectory() as folder:
            changed = Path(folder, "admin", "css", "arx_admin.css")
            changed.parent.mkdir(parents=True)
            changed.write_text("/* a stylesheet from another deploy */")
            with override_settings(STATICFILES_DIRS=[folder, *settings.STATICFILES_DIRS]):
                after = self._versions()

        self.assertNotEqual(after["css/arx_admin.css"], before["css/arx_admin.css"])
        self.assertEqual(after["js/arx_admin.js"], before["js/arx_admin.js"])
        self.assertEqual(self._versions(), before)

    def test_all_pages_draws_the_whole_list(self) -> None:
        resp = self._get(self.owner_pk, FRONT_PAGE, "?all=1")

        self.assertContains(resp, '<div id="page-list">')
        self.assertNotContains(resp, "only-in-use")
        self.assertContains(resp, 'id="page-list-toggle">Pages I use</a>')

    def test_each_account_sees_its_own_saves(self) -> None:
        in_use = self._in_use(self._get(self.other_pk, FRONT_PAGE), "app_list")

        self.assertEqual({model for model, used in in_use.items() if used}, {Board, Skill})

    def test_an_account_with_nothing_pinned_or_saved_sees_every_page(self) -> None:
        AdminPinnedModel.objects.all().delete()

        resp = self._get(self.newcomer_pk, FRONT_PAGE)

        self.assertTrue(all(self._in_use(resp, "app_list").values()))
        self.assertContains(resp, '<div id="page-list">')
        self.assertNotContains(resp, 'id="page-list-toggle"')

    def test_saving_on_a_page_puts_it_in_the_list(self) -> None:
        before = self._in_use(self._get(self.owner_pk, FRONT_PAGE), "app_list")
        self.assertFalse(before[ContentContributor])

        saved = self.client.post(
            reverse("admin:arxii_contentcontributor_add"), {"name": "Outside Writer", "notes": ""}
        )
        self.assertEqual(saved.status_code, 302, saved.content[:300])

        after = self._in_use(self._get(self.owner_pk, FRONT_PAGE), "app_list")
        self.assertTrue(after[ContentContributor])

    def test_the_sidebar_lists_the_short_list_and_the_page_it_is_on(self) -> None:
        resp = self._get(self.owner_pk, LIST_PAGE)

        in_use = self._in_use(resp, "available_apps")
        self.assertEqual({model for model, used in in_use.items() if used}, {Board, Consequence})
        self.assertContains(resp, '<nav class="sticky only-in-use" id="nav-sidebar"')
        self.assertContains(
            resp, f'<p id="nav-all-pages"><a href="{reverse(FRONT_PAGE)}?all=1">All pages</a></p>'
        )
        self.assertContains(resp, '<tr class="model-consequence page-row page-in-use">')
        # The page it is on is not in use, and its row is marked so it still shows.
        self.assertContains(resp, '<tr class="model-property page-row current-model">')
        self.assertContains(resp, '<tr class="model-skill page-row">')

    def test_reading_what_an_account_saved_on_is_one_query(self) -> None:
        owner = AccountDB.objects.get(pk=self.owner_pk)

        with self.assertNumQueries(1):
            saved = recently_saved_on(owner)

        self.assertEqual(saved, {Consequence})

    def test_saving_a_typeclassed_row_counts_for_its_tables_page(self) -> None:
        """An account is saved as its typeclass, which has no admin page of its own."""
        self.assertTrue(Account._meta.proxy)
        self.assertNotIn(Account, admin.site._registry)
        _saved(self.owner_pk, Account, days_ago=1)

        in_use = self._in_use(self._get(self.owner_pk, FRONT_PAGE), "app_list")

        self.assertTrue(in_use[AccountDB])

    def test_the_pinned_block_is_headed_pinned(self) -> None:
        resp = self._get(self.owner_pk, FRONT_PAGE)

        (pinned,) = [app for app in resp.context["app_list"] if app["app_label"] == "_recent"]
        self.assertEqual((pinned["name"], pinned["app_group_name"]), ("Pinned", "Pinned"))
        self.assertEqual([page["model"] for page in pinned["models"]], [Board])
        self.assertTrue(pinned["models"][0]["in_use"])
