"""An add page's "Save and add another" opens the next add page filled in (#5594).

Through the admin's HTTP views as a superuser: the button saves the row and opens
the add page again holding the saved row's values and the rows under it, saving
that page makes a second row, and the "Add" link still opens an empty page.
"""

from typing import Any

from django.contrib import admin
from django.contrib.auth.models import Group, Permission
from django.test import TestCase, tag
from django.test.client import Client
from django.urls import reverse
from evennia.accounts.models import AccountDB

from web.admin.add_another import COPY_OF_VAR, AddAnotherKeepsFieldsMixin
from world.character_creation.factories import RealmFactory
from world.societies.factories import OrganizationTypeFactory
from world.societies.models import Organization, OrganizationType, Society

ORG_TYPE_ADD = "admin:arxii_organizationtype_add"
SOCIETY_ADD = "admin:arxii_society_add"
ADD_ANOTHER = "_addanother"


def _page_data(page: Any) -> dict[str, Any]:
    """Every value the rendered add page would post back, inline rows included."""
    data: dict[str, Any] = {}
    form = page.context["adminform"].form
    for name in form.fields:
        value = form[name].value()
        if value is not None:
            data[name] = value
    for formset in (f.formset for f in page.context["inline_admin_formsets"]):
        management = formset.management_form
        for name in management.fields:
            data[f"{formset.prefix}-{name}"] = management[name].value()
        for inline_form in formset.forms:
            for name in inline_form.fields:
                value = inline_form[name].value()
                if value is not None:
                    data[inline_form.add_prefix(name)] = value
    return data


def _society_post(realm_pk: int, org_type_pk: int) -> dict[str, Any]:
    """An add-page post for a society with one organization under it."""
    return {
        "name": "The Compact",
        "realm": realm_pk,
        "description": "Sworn houses.",
        "mercy": 2,
        "method": -1,
        "status": 0,
        "change": 0,
        "allegiance": 3,
        "power": 0,
        "organizations-TOTAL_FORMS": 1,
        "organizations-INITIAL_FORMS": 0,
        "organizations-MIN_NUM_FORMS": 0,
        "organizations-MAX_NUM_FORMS": 1000,
        "organizations-0-name": "House of Reeds",
        "organizations-0-org_type": org_type_pk,
        "organizations-0-description": "River barons.",
    }


@tag("regression")
class AddAnotherKeepsFieldsTests(TestCase):
    """Regression for #5594. "Save and add another" opened an empty add page."""

    client: Client

    @classmethod
    def setUpTestData(cls) -> None:
        cls.root = AccountDB.objects.create_superuser("rootadmin", "root@example.com", "pw-1")
        cls.realm = RealmFactory(name="Arvum")
        cls.org_type = OrganizationTypeFactory(name="Noble family")

    def setUp(self) -> None:
        self.client.force_login(self.root)

    def test_every_first_party_admin_keeps_fields_and_others_do_not(self) -> None:
        first_party = [m for m in admin.site._registry if m._meta.app_label == "arxii"]
        self.assertTrue(first_party)
        without = [
            m.__name__
            for m in first_party
            if not isinstance(admin.site._registry[m], AddAnotherKeepsFieldsMixin)
        ]
        self.assertEqual(without, [])
        self.assertNotIsInstance(admin.site._registry[Group], AddAnotherKeepsFieldsMixin)

    def test_add_another_opens_the_add_page_holding_the_saved_values(self) -> None:
        """Regression for #5594. The next add page holds what the saved row holds."""
        resp = self.client.post(
            reverse(ORG_TYPE_ADD),
            {
                "name": "Merchant house",
                "reach": OrganizationType._meta.get_field("reach").get_default(),
                "rank_1_title": "Guildmaster",
                "rank_2_title": "Factor",
                "rank_3_title": "Journeyman",
                "rank_4_title": "Apprentice",
                "rank_5_title": "Porter",
                ADD_ANOTHER: "Save and add another",
            },
            follow=True,
        )
        saved = OrganizationType.objects.get(name="Merchant house")
        self.assertEqual(
            resp.redirect_chain, [(f"{reverse(ORG_TYPE_ADD)}?{COPY_OF_VAR}={saved.pk}", 302)]
        )
        form = resp.context["adminform"].form
        self.assertFalse(form.is_bound)
        self.assertIsNone(form.instance.pk)
        self.assertEqual(form["name"].value(), "Merchant house")
        self.assertEqual(form["rank_1_title"].value(), "Guildmaster")
        self.assertEqual(form["rank_5_title"].value(), "Porter")

    def test_saving_the_filled_in_page_with_one_change_makes_a_second_row(self) -> None:
        """Regression for #5594. One changed field and a save is a whole new row."""
        first = OrganizationTypeFactory(name="Merchant house", rank_1_title="Guildmaster")
        url = f"{reverse(ORG_TYPE_ADD)}?{COPY_OF_VAR}={first.pk}"
        data = _page_data(self.client.get(url))
        data["name"] = "Trading company"
        data["_save"] = "Save"
        resp = self.client.post(url, data)
        self.assertEqual(resp.status_code, 302, resp.content[:300])
        second = OrganizationType.objects.get(name="Trading company")
        self.assertNotEqual(second.pk, first.pk)
        self.assertEqual(second.rank_1_title, "Guildmaster")
        first.refresh_from_db()
        self.assertEqual(first.name, "Merchant house")

    def test_the_rows_under_the_saved_row_are_filled_in_and_saved_with_the_next(self) -> None:
        """Regression for #5594. Inline rows come along and are saved under the new row."""
        post = _society_post(self.realm.pk, self.org_type.pk)
        post[ADD_ANOTHER] = "Save and add another"
        page = self.client.post(reverse(SOCIETY_ADD), post, follow=True)
        self.assertEqual(page.status_code, 200, page.content[:300])
        first = Society.objects.get(name="The Compact")

        form = page.context["adminform"].form
        self.assertEqual(form["description"].value(), "Sworn houses.")
        self.assertEqual(form["realm"].value(), self.realm.pk)
        self.assertEqual(form["allegiance"].value(), 3)
        formset = page.context["inline_admin_formsets"][0].formset
        self.assertEqual(formset.initial_form_count(), 0)
        self.assertEqual(len(formset.forms), 1)
        row = formset.forms[0]
        self.assertIsNone(row.instance.pk)
        self.assertEqual(row["name"].value(), "House of Reeds")
        self.assertEqual(row["org_type"].value(), self.org_type.pk)

        data = _page_data(page)
        data["name"] = "The Concord"
        data["organizations-0-name"] = "House of Rushes"
        data["_save"] = "Save"
        resp = self.client.post(f"{reverse(SOCIETY_ADD)}?{COPY_OF_VAR}={first.pk}", data)
        self.assertEqual(resp.status_code, 302, resp.content[:300])
        second = Society.objects.get(name="The Concord")
        self.assertEqual(second.description, "Sworn houses.")
        self.assertEqual(second.allegiance, 3)
        copied = Organization.objects.get(society=second)
        self.assertEqual(copied.name, "House of Rushes")
        self.assertEqual(copied.org_type, self.org_type)
        self.assertEqual(copied.description, "River barons.")
        # The first society keeps its own organization.
        self.assertEqual(
            list(Organization.objects.filter(society=first).values_list("name", flat=True)),
            ["House of Reeds"],
        )

    def test_the_add_link_and_an_unknown_row_open_an_empty_page(self) -> None:
        OrganizationTypeFactory(name="Merchant house", rank_1_title="Guildmaster")
        default_title = OrganizationType._meta.get_field("rank_1_title").get_default()
        for url in (reverse(ORG_TYPE_ADD), f"{reverse(ORG_TYPE_ADD)}?{COPY_OF_VAR}=999999"):
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)
                form = resp.context["adminform"].form
                self.assertIsNone(form["name"].value())
                self.assertEqual(form["rank_1_title"].value(), default_title)

    def test_a_viewer_who_may_not_open_the_saved_row_gets_an_empty_page(self) -> None:
        """A staff account allowed to add but not to view reads nothing off another row."""
        first = OrganizationTypeFactory(name="Merchant house", rank_1_title="Guildmaster")
        clerk = AccountDB.objects.create_user("clerk", "clerk@example.com", "pw-2")
        clerk.is_staff = True
        clerk.save()
        clerk.user_permissions.add(Permission.objects.get(codename="add_organizationtype"))
        self.client.force_login(clerk)
        resp = self.client.get(f"{reverse(ORG_TYPE_ADD)}?{COPY_OF_VAR}={first.pk}")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.context["adminform"].form["name"].value())
