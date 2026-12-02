"""Tests for GET /api/covenants/roles/sphinx/ — the Sphinx of Black Quartz (#2640).

Self-character only, read-only. Mirrors the tenure-chain auth setup in
``test_covenant_powers_endpoint.py``.
"""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework import status
from rest_framework.test import APIClient

from world.roster.services.selection import set_selected_entry


class SphinxEndpointTestCase(TestCase):
    """Base: an authenticated user with an active tenure on a character sheet."""

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.factories import AccountFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.covenants.factories import (
            CovenantRoleFactory,
            CovenantRoleTechniqueSpecialtyFactory,
        )
        from world.magic.constants import TechniqueFunction
        from world.magic.factories import CharacterTechniqueFactory, TechniqueFactory
        from world.roster.factories import (
            PlayerDataFactory,
            RosterEntryFactory,
            RosterTenureFactory,
        )

        # The typeclassed Account: the selection cache lives on it, not on a raw AccountDB.
        cls.user = AccountFactory(username="sphinx_user", email="sphinx@test.com")
        cls.sheet = CharacterSheetFactory()
        cls.roster_entry = RosterEntryFactory(character_sheet=cls.sheet)
        cls.player_data = PlayerDataFactory(account=cls.user)
        cls.tenure = RosterTenureFactory(
            roster_entry=cls.roster_entry,
            player_data=cls.player_data,
            end_date=None,
        )
        set_selected_entry(cls.player_data, cls.roster_entry)

        cls.role = CovenantRoleFactory(name="Sphinx Test Vow")
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=cls.role, function=TechniqueFunction.WEAKEN
        )
        technique = TechniqueFactory()
        CharacterTechniqueFactory(character=cls.sheet, technique=technique)

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _url(self, role_id: int) -> str:
        return f"/api/covenants/roles/sphinx/?role={role_id}"


class SphinxEndpointShapeTests(SphinxEndpointTestCase):
    def test_returns_verdict_shape(self) -> None:
        response = self.client.get(self._url(self.role.pk))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("tier", response.data)
        self.assertIn("role_name", response.data)
        self.assertIn("demands", response.data)
        self.assertIn("shopping_list", response.data)
        self.assertEqual(response.data["role_name"], self.role.name)

    def test_role_lookup_by_slug(self) -> None:
        response = self.client.get(f"/api/covenants/roles/sphinx/?role={self.role.slug}")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["role_name"], self.role.name)

    def test_missing_role_param_is_400(self) -> None:
        response = self.client.get("/api/covenants/roles/sphinx/")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unknown_role_is_404(self) -> None:
        response = self.client.get("/api/covenants/roles/sphinx/?role=999999")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class SphinxEndpointAuthTests(SphinxEndpointTestCase):
    def test_unauthenticated_denied(self) -> None:
        unauthenticated = APIClient()
        response = unauthenticated.get(self._url(self.role.pk))
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )

    def test_no_active_character_is_400(self) -> None:
        from evennia_extensions.factories import AccountFactory

        no_char_user = AccountFactory(username="sphinx_no_char", email="sphinx_no_char@test.com")
        client = APIClient()
        client.force_authenticate(user=no_char_user)
        response = client.get(self._url(self.role.pk))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class SphinxEndpointActingCharacterTests(TestCase):
    """The verdict is about the character the request acts as."""

    @tag("regression")
    def test_verdict_is_for_the_selected_character_not_the_accounts_first(self) -> None:
        """Regression for #5288. The account's first character knows the technique the
        vow demands; the selected one does not, so the verdict is "not yet"."""
        from evennia_extensions.factories import AccountFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.covenants.constants import SphinxTier
        from world.covenants.factories import (
            CovenantRoleFactory,
            CovenantRoleTechniqueSpecialtyFactory,
        )
        from world.magic.constants import TechniqueFunction
        from world.magic.factories import (
            CharacterTechniqueFactory,
            TechniqueFactory,
            TechniqueFunctionTagFactory,
        )
        from world.stories.tests.played_by import play_as

        account = AccountFactory(username="sphinx_two_chars", email="sphinx2@test.com")
        knowing_sheet = CharacterSheetFactory()
        play_as(account, knowing_sheet)
        selected_sheet = CharacterSheetFactory()
        play_as(account, selected_sheet, select=True)
        role = CovenantRoleFactory(name="Sphinx Acting Vow")
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=role, function=TechniqueFunction.WEAKEN)
        technique = TechniqueFactory()
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.WEAKEN)
        CharacterTechniqueFactory(character=knowing_sheet, technique=technique)
        client = APIClient()
        client.force_authenticate(user=account)

        response = client.get(f"/api/covenants/roles/sphinx/?role={role.pk}")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["tier"], SphinxTier.NOT_YET)
