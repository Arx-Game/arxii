"""Who may read the check catalog API (#3070).

What it lists and finds is ``integration_tests/test_browsing_the_check_catalog_journeys.py``.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory, CheckTypeTraitFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.traits.constants import TraitCategory, TraitType
from world.traits.factories import TraitFactory


class CheckTypeAPISetupMixin:
    @classmethod
    def setUpTestData(cls) -> None:
        cls.category = CheckCategoryFactory(name="AdjudicationCombat")
        cls.check_type = CheckTypeFactory(
            name="Power Strike",
            category=cls.category,
            description="A heavy blow",
        )
        cls.trait = TraitFactory(
            name="adj_api_strength", trait_type=TraitType.STAT, category=TraitCategory.PHYSICAL
        )
        CheckTypeTraitFactory(check_type=cls.check_type, trait=cls.trait, weight=Decimal("1.0"))
        cls.inactive_check_type = CheckTypeFactory(
            name="Retired Check", category=cls.category, is_active=False
        )

        cls.owner_char = CharacterFactory()
        cls.owner_sheet = CharacterSheetFactory(character=cls.owner_char)
        cls.synthesized_check_type = CheckTypeFactory(
            name="Signature Magic Check", category=cls.category, owner_sheet=cls.owner_sheet
        )

        cls.gm_account = AccountFactory()
        GMProfileFactory(account=cls.gm_account, level=GMLevel.JUNIOR)
        cls.staff_account = AccountFactory(is_staff=True)
        cls.player_account = AccountFactory()


class CheckTypeAPIPermissionTests(CheckTypeAPISetupMixin, TestCase):
    def test_anonymous_is_refused(self) -> None:
        client = APIClient()
        response = client.get("/api/checks/check-types/")
        self.assertEqual(response.status_code, 403)

    def test_non_gm_player_is_refused(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.player_account)
        response = client.get("/api/checks/check-types/")
        self.assertEqual(response.status_code, 403)

    def test_gm_may_list(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.gm_account)
        response = client.get("/api/checks/check-types/")
        self.assertEqual(response.status_code, 200)

    def test_staff_may_list(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.staff_account)
        response = client.get("/api/checks/check-types/")
        self.assertEqual(response.status_code, 200)
