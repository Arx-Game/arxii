"""Tests for custom Arx admin site."""

import re

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import RequestFactory, TestCase, tag
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from web.admin import ArxAdminSite, arx_admin_site
from world.covenants.factories import VowFocusPickConfigFactory


class ArxAdminSiteTestCase(TestCase):
    """Test cases for the custom ArxAdminSite."""

    def setUp(self):
        self.site = arx_admin_site
        self.factory = RequestFactory()

    def test_site_is_instance_of_admin_site(self):
        """ArxAdminSite should be a proper AdminSite subclass."""
        self.assertIsInstance(self.site, AdminSite)
        self.assertIsInstance(self.site, ArxAdminSite)

    def test_site_branding(self):
        """Site should have custom Arx II branding."""
        self.assertEqual(self.site.site_header, "Arx II Administration")
        self.assertEqual(self.site.site_title, "Arx II Admin")
        self.assertEqual(self.site.index_title, "Game Management")

    def test_every_group_has_a_heading(self):
        """Each group in APP_GROUPS has a heading, and Recent and Other have theirs."""
        for group in self.site.APP_GROUPS:
            self.assertTrue(self.site.GROUP_NAMES.get(group), f"{group} has no heading")
        self.assertEqual(self.site.GROUP_NAMES["recent"], "Recent")
        self.assertEqual(self.site.GROUP_NAMES["other"], "Other")

    def test_get_app_list_returns_list(self):
        """get_app_list should return a list."""
        User = get_user_model()
        request = self.factory.get("/admin/")
        request.user = User(username="test", is_staff=True, is_superuser=True)
        app_list = self.site.get_app_list(request)
        self.assertIsInstance(app_list, list)

    def test_get_app_list_adds_group_metadata(self):
        """
        get_app_list should add app_group and app_group_name to each app.

        This test uses the actual installed apps to verify metadata is added.
        """
        request = self.factory.get("/admin/")
        # Create a mock user with appropriate permissions
        User = get_user_model()
        request.user = User(username="test", is_staff=True, is_superuser=True)

        app_list = self.site.get_app_list(request)

        # Check that apps have group metadata
        for app in app_list:
            self.assertIn("app_group", app)
            self.assertIn("app_group_name", app)
            # Verify group name is one of our defined groups
            self.assertIn(app["app_group"], self.site.GROUP_NAMES)
            self.assertEqual(app["app_group_name"], self.site.GROUP_NAMES[app["app_group"]])

    def test_get_app_list_sorts_models_alphabetically(self):
        """Models within each app are sorted by name, or by their admin's index_sort_key.

        The key lets related pages sit together (the item template family pages
        beside Item templates, #5041); every other model sorts by its own name.
        """
        request = self.factory.get("/admin/")
        User = get_user_model()
        request.user = User(username="test", is_staff=True, is_superuser=True)

        app_list = self.site.get_app_list(request)

        for app in app_list:
            if app.get("models"):
                model_names = [self.site._index_sort_key(model) for model in app["models"]]
                sorted_names = sorted(model_names)
                self.assertEqual(
                    model_names,
                    sorted_names,
                    f"Models in {app['name']} app are not sorted alphabetically",
                )

    def test_get_app_list_groups_apps_in_correct_order(self):
        """The groups are drawn in GROUP_NAMES order, each group's blocks together."""
        app_list = self._superuser_app_list()

        seen_groups = []
        for app in app_list:
            group = app["app_group"]
            if group not in seen_groups:
                seen_groups.append(group)

        expected = [group for group in self.site.GROUP_NAMES if group in seen_groups]
        self.assertEqual(seen_groups, expected)
        self.assertGreater(len(seen_groups), 5, "the front page should draw most of its groups")

    def test_every_block_on_the_front_page_has_a_group(self):
        """No block is left in "Other".

        A new sub-package with an admin page lands in "Other" until it is given a
        group. To fix a failure here, add the named block to a group in
        ``ArxAdminSite.APP_GROUPS``, or fold it into a neighbour's block through
        ``ArxAdminSite.BLOCK_MERGES`` (``src/web/admin/__init__.py``).
        """
        ungrouped = sorted(
            app["app_label"] for app in self._superuser_app_list() if app["app_group"] == "other"
        )
        self.assertEqual(ungrouped, [], f"blocks with no group: {ungrouped}")

    def _superuser_app_list(self):
        """Return ``get_app_list`` output for a fully-privileged request."""
        request = self.factory.get("/admin/")
        User = get_user_model()
        request.user = User(username="test", is_staff=True, is_superuser=True)
        return self.site.get_app_list(request)

    def test_a_folded_block_is_drawn_inside_the_block_that_holds_it(self):
        """A folded block has no block of its own; its models sit in the holding block,
        each still carrying its own domain for the export tick and the pin."""
        app_list = self._superuser_app_list()
        by_label = {app["app_label"]: app for app in app_list}

        for folded in self.site.BLOCK_MERGES:
            self.assertNotIn(folded, by_label, f"{folded} should be drawn inside another block")

        communication = by_label["channels"]
        self.assertEqual(communication["name"], "Communication")
        self.assertEqual(communication["app_url"], "")
        domains = {model["object_name"]: model["domain"] for model in communication["models"]}
        self.assertEqual(domains["Channel"], "channels")
        self.assertEqual(domains["Board"], "boards")
        self.assertEqual(domains["TransmissionMethod"], "messengers")
        self.assertNotIn("ChannelDB", domains)

    def test_arxii_mega_entry_is_split_by_domain(self):
        """The collapsed ``arxii`` app_dict entry must not survive as one bucket.

        #2906 merged 66 world.* apps onto one Django app_label ("arxii"),
        which collapsed the admin index into a single 539-model list. This
        pins the regression: the index must expose many first-party entries,
        never a single merged one.
        """
        app_list = self._superuser_app_list()

        first_party_labels = {app["app_label"] for app in app_list if app["app_label"] != "_recent"}

        self.assertNotIn(
            "arxii",
            first_party_labels,
            "the collapsed app_label should never appear directly in the admin index",
        )
        # Well above 1: a regression back to a single merged bucket must fail loudly.
        self.assertGreater(
            len(first_party_labels),
            20,
            "admin index should list many per-domain entries, not one merged bucket",
        )

    def test_distinct_domains_land_in_separate_entries(self):
        """Models from distinct authoring domains must not share an app_dict entry."""
        app_list = self._superuser_app_list()
        by_label = {app["app_label"]: app for app in app_list}

        for domain in ("magic", "roster", "progression"):
            self.assertIn(domain, by_label, f"expected a distinct {domain!r} admin entry")

        magic_models = {m["object_name"] for m in by_label["magic"]["models"]}
        roster_models = {m["object_name"] for m in by_label["roster"]["models"]}
        progression_models = {m["object_name"] for m in by_label["progression"]["models"]}

        self.assertTrue(magic_models, "magic entry should have models")
        self.assertTrue(roster_models, "roster entry should have models")
        self.assertTrue(progression_models, "progression entry should have models")
        self.assertFalse(magic_models & roster_models, "magic/roster entries should not overlap")
        self.assertFalse(
            roster_models & progression_models,
            "roster/progression entries should not overlap",
        )

    def test_blocks_land_in_the_group_that_lists_them(self):
        """A block is drawn in the group APP_GROUPS lists its key under."""
        app_list = self._superuser_app_list()
        by_label = {app["app_label"]: app for app in app_list}

        self.assertEqual(by_label["roster"]["app_group"], "characters")
        self.assertEqual(by_label["progression"]["app_group"], "characters")
        self.assertEqual(by_label["magic"]["app_group"], "magic")
        self.assertEqual(by_label["combat"]["app_group"], "rules")
        self.assertEqual(by_label["societies"]["app_group"], "society")
        self.assertEqual(by_label["areas"]["app_group"], "grid")
        self.assertEqual(by_label["stories"]["app_group"], "stories")
        self.assertEqual(by_label["evennia_extensions"]["app_group"], "players")
        self.assertEqual(by_label["server"]["app_group"], "system")

    def test_non_first_party_apps_still_present_and_grouped(self):
        """Genuinely separate installed apps (never touched by #2906) keep their pages:
        allauth's, Django's and Evennia's models are drawn in the block that holds them."""
        app_list = self._superuser_app_list()
        by_label = {app["app_label"]: app for app in app_list}

        accounts = {
            model["object_name"]: model["domain"] for model in by_label["accounts"]["models"]
        }
        self.assertEqual(accounts["SocialAccount"], "socialaccount")
        self.assertEqual(accounts["Group"], "auth")
        self.assertEqual(accounts["AccountDB"], "accounts")
        server = {model["object_name"]: model["domain"] for model in by_label["server"]["models"]}
        self.assertEqual(server["Site"], "sites")
        self.assertEqual(server["ObjectDB"], "objects")

    def test_split_entry_model_urls_still_resolve(self):
        """A split pseudo-entry's models must keep working change-list links.

        The pseudo-entry's own app_label is a domain (not a real Django app
        label), but each model's admin_url is built by Django's own
        _build_app_dict from the real (collapsed) app_label, so it must
        still point at a real, non-empty URL.
        """
        app_list = self._superuser_app_list()
        by_label = {app["app_label"]: app for app in app_list}

        roster_models = by_label["roster"]["models"]
        self.assertTrue(roster_models)
        for model in roster_models:
            if model.get("admin_url"):
                # Built from the real (collapsed) app_label, not the domain
                # pseudo-label -- links must resolve under /admin/arxii/...
                self.assertIn("/admin/arxii/", model["admin_url"])


class AdminFrontPageGroupsTest(TestCase):
    """The front page as a superuser's browser gets it: the groups, a folded block and
    the pieces that key on a model's own domain."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.root = get_user_model().objects.create_superuser(
            username="front-page-root", email="front-page@example.com", password="x"
        )

    def setUp(self) -> None:
        self.client.force_login(self.root)

    def _front_page(self) -> str:
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_groups_are_drawn_in_order_with_their_headings(self) -> None:
        page = self._front_page()

        drawn = re.findall(r'<div class="app-group" data-group="([a-z-]+)">', page)

        expected = [g for g in arx_admin_site.GROUP_NAMES if g not in ("recent", "other")]
        self.assertEqual([g for g in drawn if g != "combat-roles"], expected)
        for group in expected:
            self.assertIn(f'aria-controls="group-{group}"', page)
            self.assertIn(f'id="group-{group}"', page)
        self.assertIn("Magic and faith", page)
        self.assertIn("Society and economy", page)

    def test_a_folded_model_sits_under_its_holding_block_and_keeps_its_domain(self) -> None:
        page = self._front_page()

        block = re.search(r'<div class="app-channels module">(.*?)</table>', page, flags=re.DOTALL)

        self.assertIsNotNone(block)
        communication = block.group(1)
        self.assertIn("Communication", communication)
        self.assertIn(reverse("admin:arxii_board_changelist"), communication)
        self.assertIn(reverse("admin:arxii_channel_changelist"), communication)
        self.assertIn('data-app-label="boards"', communication)
        self.assertIn('data-app-label="channels"', communication)
        self.assertNotIn('class="app-boards module"', page)

    def test_a_pinned_folded_model_is_listed_under_recent(self) -> None:
        pinned = self.client.post(
            reverse("admin_toggle_pin"), {"app_label": "arxii", "model_name": "board"}
        )
        self.assertEqual(pinned.json(), {"pinned": True})

        page = self._front_page()

        recent = re.search(r'<div class="app-_recent module">(.*?)</table>', page, flags=re.DOTALL)
        self.assertIsNotNone(recent)
        self.assertIn(reverse("admin:arxii_board_changelist"), recent.group(1))
        self.assertIn('data-app-label="boards"', recent.group(1))

    def test_the_export_tick_of_a_folded_model_is_stored_and_read_by_its_domain(self) -> None:
        toggled = self.client.post(
            reverse("admin_toggle_exclude"),
            {"app_label": "boards", "model_name": "board"},
        )
        self.assertEqual(toggled.json(), {"excluded": True})

        page = self._front_page()

        tick = re.search(r"<input[^>]*data-model-name=\"board\"[^>]*>", page, flags=re.DOTALL)
        self.assertIsNotNone(tick)
        self.assertNotIn("checked", tick.group(0))

    def test_every_registered_model_is_linked_from_the_front_page_once(self) -> None:
        """Folding and grouping drop no page and list none twice: each model with an
        admin page a superuser may open has one link among the blocks."""
        response = self.client.get(reverse("admin:index"))
        request = response.wsgi_request
        expected = sorted(
            reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist")
            for model, model_admin in arx_admin_site._registry.items()
            if model_admin.has_module_permission(request)
            and model_admin.has_view_or_change_permission(request)
        )

        shown = sorted(
            model["admin_url"]
            for app in response.context["app_list"]
            if app["app_label"] != "_recent"
            for model in app["models"]
        )

        self.assertGreater(len(expected), 500)
        self.assertEqual(shown, expected)
        # Two rows with one name in one block cannot be told apart, which is why
        # Evennia's "Channels" sits in Server and not beside ours in Communication.
        for app in response.context["app_list"]:
            names = [model["name"] for model in app["models"]]
            repeated = sorted({name for name in names if names.count(name) > 1})
            self.assertEqual(repeated, [], f"{app['name']} lists these names twice: {repeated}")

    def test_staff_who_may_open_only_a_folded_page_still_get_its_holding_block(self) -> None:
        """A staff account allowed to view Boards and nothing else in Communication is
        shown the Communication block holding the Boards link alone."""
        clerk = get_user_model().objects.create_user(
            username="board-clerk", email="clerk@example.com", password="x", is_staff=True
        )
        clerk.user_permissions.add(Permission.objects.get(codename="view_board"))
        self.client.force_login(clerk)

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 200)
        blocks = {app["app_label"]: app for app in response.context["app_list"]}
        self.assertNotIn("boards", blocks)
        communication = blocks["channels"]
        self.assertEqual(communication["name"], "Communication")
        self.assertEqual(communication["app_group_name"], "Players and safety")
        self.assertEqual(
            [model["admin_url"] for model in communication["models"]],
            [reverse("admin:arxii_board_changelist")],
        )
        page = response.content.decode()
        self.assertIn('<div class="app-channels module">', page)
        self.assertIn(reverse("admin:arxii_board_changelist"), page)

    def test_the_app_page_of_a_folded_app_still_opens(self) -> None:
        """Evennia's comms app is drawn inside Server; its own app page lists it."""
        response = self.client.get(reverse("admin:app_list", kwargs={"app_label": "comms"}))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Server")
        self.assertContains(response, reverse("admin:comms_channeldb_changelist"))


#: The most queries a repeat load of each page may make for a superuser. The front page
#: holds the Combat roles panel (its counts, pickers and flags); the other two hold little
#: beyond the session, the sidebar's app list and their own rows.
FRONT_PAGE_QUERIES = 40
MISSING_COMBAT_CONTENT_QUERIES = 20
CHANGELIST_QUERIES = 15


class AdminPageQueryCountTest(TestCase):
    """What a repeat load of an admin page costs (#5352).

    One config table has its row and the rest have none, so both answers to "may staff
    add the one row" are asked.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.root = get_user_model().objects.create_superuser(
            username="page-count-root", email="page-count@example.com", password="x"
        )
        VowFocusPickConfigFactory()

    def _repeat_load(self, url: str) -> int:
        self.client.force_login(self.root)
        self.assertEqual(self.client.get(url).status_code, 200)
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(queries)

    @tag("regression")
    def test_a_repeat_load_of_an_admin_page_makes_few_queries(self) -> None:
        """Regression for #5352. Every admin page asked the database, for each one-row
        config table, whether its row exists, to decide whether to offer Add: 51 queries
        on any page that draws the sidebar and twice that on the front page."""
        pages = (
            (reverse("admin:index"), FRONT_PAGE_QUERIES),
            (reverse("admin_combat_content"), MISSING_COMBAT_CONTENT_QUERIES),
            (reverse("admin:arxii_property_changelist"), CHANGELIST_QUERIES),
        )
        for url, most in pages:
            with self.subTest(page=url):
                self.assertLessEqual(self._repeat_load(url), most)

    @tag("regression")
    def test_no_admin_asks_the_database_whether_staff_may_add_on_a_repeat_load(self) -> None:
        """Regression for #5352. Names each admin whose Add check still makes a query
        once the page has been loaded before."""
        request = RequestFactory().get("/admin/")
        request.user = self.root
        asking: list[str] = []
        for _warm in (True, False):
            asking = []
            for model, model_admin in arx_admin_site._registry.items():
                with CaptureQueriesContext(connection) as queries:
                    model_admin.has_add_permission(request)
                if queries:
                    asking.append(model.__name__)
        self.assertEqual(asking, [])
