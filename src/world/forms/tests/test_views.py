"""The forms and builds lists over REST. Shifting and reverting are in
``integration_tests/test_baring_a_marking_journeys.py``."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.forms.factories import (
    BuildFactory,
    CharacterFormFactory,
)
from world.forms.views import CharacterFormViewSet
from world.stories.tests.played_by import play_as


def _sheet():
    character = CharacterFactory()
    sheet = CharacterSheetFactory(character=character)
    return character, sheet


class CharacterFormListEndpointTests(TestCase):
    @tag("regression")
    def test_list_shows_selected_characters_forms_while_logged_out(self):
        """Regression for #5288. The list shows the forms of the character the account has
        selected with nobody logged in as her, and not those of another character the same
        account plays."""
        _, selected_sheet = _sheet()
        _, other_sheet = _sheet()
        account = AccountFactory()
        play_as(account, other_sheet)
        play_as(account, selected_sheet, select=True)
        self.assertIsNone(selected_sheet.character.db_account)
        mine = CharacterFormFactory(character=selected_sheet, name="Mine")
        CharacterFormFactory(character=other_sheet, name="Other")
        request = APIRequestFactory().get("/api/forms/character-forms/")
        force_authenticate(request, user=account)

        resp = CharacterFormViewSet.as_view({"get": "list"})(request)

        self.assertEqual(resp.status_code, 200)
        self.assertEqual([row["id"] for row in resp.data], [mine.pk])


@tag("regression")
class StaffBuildListTests(TestCase):
    """Regression for #5448: the staff sheet editor reads its build picker from
    ``/api/forms/builds/?all=true``, and a sheet may hold any build."""

    @classmethod
    def setUpTestData(cls):
        cls.average_pk = BuildFactory(name="b5448_average", is_cg_selectable=True).pk
        cls.hulking_pk = BuildFactory(name="b5448_hulking", is_cg_selectable=False).pk

    def _listed(self, account, url):
        client = APIClient()
        client.force_authenticate(user=account)
        return {row["id"] for row in client.get(url).json()}

    def test_staff_asking_for_every_build_get_the_unselectable_ones(self):
        listed = self._listed(AccountFactory(is_staff=True), "/api/forms/builds/?all=true")
        self.assertIn(self.average_pk, listed)
        self.assertIn(self.hulking_pk, listed)

    def test_character_creation_lists_only_selectable_builds_for_staff_and_players(self):
        for account in (AccountFactory(is_staff=True), AccountFactory()):
            listed = self._listed(account, "/api/forms/builds/")
            self.assertIn(self.average_pk, listed)
            self.assertNotIn(self.hulking_pk, listed)

    def test_a_player_asking_for_every_build_gets_only_selectable_ones(self):
        listed = self._listed(AccountFactory(), "/api/forms/builds/?all=true")
        self.assertNotIn(self.hulking_pk, listed)
