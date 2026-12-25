"""Who may change a GM table and its members (#5693).

One table, its GM, a seated player, another GM and staff. Each test sends its request through
the real URL as the account that should not get through, then as the one that should.
"""

from django.test import TestCase, tag
from django.urls import reverse
from evennia.accounts.models import AccountDB
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.gm.models import GMTable, GMTableMembership
from world.gm.services import join_table
from world.stories.tests.played_by import play_as


class TableAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.gm = AccountFactory()
        cls.gm_profile = GMProfileFactory(account=cls.gm)
        cls.table = GMTableFactory(gm=cls.gm_profile, name="The Lantern")
        cls.other_gm = AccountFactory()
        cls.other_gm_profile = GMProfileFactory(account=cls.other_gm)
        cls.staff = AccountFactory(is_staff=True)
        cls.player = AccountFactory()
        cls.sheet = CharacterSheetFactory()
        play_as(cls.player, cls.sheet, select=True)
        cls.second_player = AccountFactory()
        cls.second_sheet = CharacterSheetFactory()
        play_as(cls.second_player, cls.second_sheet, select=True)

    def api(self, account: AccountDB) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=account)
        return client

    def seat(self, sheet: CharacterSheet) -> GMTableMembership:
        return join_table(self.table, sheet.primary_persona)

    # --- the table ---------------------------------------------------------------

    @tag("regression")
    def test_only_a_gm_opens_a_table_and_it_is_their_own(self) -> None:
        """Regression for #5693."""
        url = reverse("gm:gm-table-list")
        body = {"gm": self.gm_profile.pk, "name": "The Borrowed Table", "description": ""}
        self.assertEqual(self.api(self.player).post(url, body, format="json").status_code, 403)
        self.assertFalse(GMTable.objects.filter(name="The Borrowed Table").exists())

        response = self.api(self.other_gm).post(url, body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["gm"], self.other_gm_profile.pk)

    @tag("regression")
    def test_only_its_gm_or_staff_changes_a_table_and_nobody_reassigns_it_here(self) -> None:
        """Regression for #5693."""
        self.seat(self.sheet)
        url = reverse("gm:gm-table-detail", args=[self.table.pk])
        self.assertEqual(
            self.api(self.player).patch(url, {"name": "Mine"}, format="json").status_code, 403
        )

        response = self.api(self.gm).patch(
            url, {"name": "The Lamp", "gm": self.other_gm_profile.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["name"], "The Lamp")
        self.assertEqual(response.data["gm"], self.gm_profile.pk)
        self.assertEqual(
            self.api(self.staff).patch(url, {"name": "Lit"}, format="json").status_code, 200
        )

    @tag("regression")
    def test_only_staff_deletes_a_table(self) -> None:
        """Regression for #5693."""
        self.seat(self.sheet)
        url = reverse("gm:gm-table-detail", args=[self.table.pk])
        self.assertEqual(self.api(self.player).delete(url).status_code, 403)
        self.assertEqual(self.api(self.gm).delete(url).status_code, 403)
        self.assertTrue(GMTable.objects.filter(pk=self.table.pk).exists())
        self.assertEqual(self.api(self.staff).delete(url).status_code, 204)

    # --- its members ---------------------------------------------------------------

    @tag("regression")
    def test_only_the_tables_gm_or_staff_adds_a_member(self) -> None:
        """Regression for #5693."""
        url = reverse("gm:gm-table-membership-list")
        body = {"table": self.table.pk, "persona": self.sheet.primary_persona.pk}
        self.assertEqual(self.api(self.player).post(url, body, format="json").status_code, 403)
        self.assertEqual(self.api(self.other_gm).post(url, body, format="json").status_code, 400)
        self.assertFalse(GMTableMembership.objects.filter(table=self.table).exists())

        self.assertEqual(self.api(self.gm).post(url, body, format="json").status_code, 201)
        body["persona"] = self.second_sheet.primary_persona.pk
        self.assertEqual(self.api(self.staff).post(url, body, format="json").status_code, 201)

    @tag("regression")
    def test_a_membership_is_never_changed_only_ended(self) -> None:
        """Regression for #5693."""
        membership = self.seat(self.sheet)
        url = reverse("gm:gm-table-membership-detail", args=[membership.pk])
        response = self.api(self.gm).patch(
            url, {"persona": self.second_sheet.primary_persona.pk}, format="json"
        )
        self.assertEqual(response.status_code, 405)
        membership.refresh_from_db()
        self.assertEqual(membership.persona_id, self.sheet.primary_persona.pk)

    @tag("regression")
    def test_a_member_is_removed_by_the_gm_staff_or_their_own_player(self) -> None:
        """Regression for #5693."""
        self.seat(self.second_sheet)
        for account, allowed in (
            (self.second_player, False),
            (self.player, True),
            (self.gm, True),
            (self.staff, True),
        ):
            with self.subTest(account=account.username):
                membership = self.seat(self.sheet)
                url = reverse("gm:gm-table-membership-detail", args=[membership.pk])
                response = self.api(account).delete(url)
                self.assertEqual(response.status_code, 204 if allowed else 403)
                membership.refresh_from_db()
                self.assertEqual(membership.left_at is not None, allowed)
