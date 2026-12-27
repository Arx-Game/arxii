"""API tests for GET /api/achievements/persona-titles/ (#1522, #3466).

A persona's earned titles are cosmetic and public — any authenticated user can read any
persona's titles, filtered by ``persona``. Deliberately NOT filterable by character sheet:
that would traverse from a sheet to all of its personas, including masks (#3466). ``persona``
is required (not merely optional): with ``pagination_class = None``, an unfiltered GET would
otherwise return every ``PersonaTitle`` row in the database.
"""

from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.achievements.models import PersonaTitle
from world.character_sheets.factories import CharacterSheetFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.societies.factories import LegendEntryFactory

TITLES_URL = "/api/achievements/persona-titles/"


class PersonaTitleApiTest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = AccountFactory()
        cls.sheet = CharacterSheetFactory()

    def test_requires_authentication(self) -> None:
        response = self.client.get(TITLES_URL, {"persona": self.sheet.primary_persona.pk})
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_requires_persona_query_param(self) -> None:
        """An unfiltered GET must 400, not return every title in the game (#3466)."""
        self.client.force_authenticate(user=self.user)
        response = self.client.get(TITLES_URL)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "persona" in response.data

    def test_a_masked_personas_title_is_not_reachable_via_the_sheets_other_personas(self) -> None:
        """No ``character_sheet`` filter exists, so a mask's title is only reachable by its
        own persona id - never by asking for anything derived from the shared sheet (#3466).
        """
        mask = PersonaFactory(character_sheet=self.sheet, persona_type=PersonaType.ESTABLISHED)
        deed = LegendEntryFactory(persona=mask, title="The Masked Blade's Feat")
        PersonaTitle.objects.create(persona=mask, legend_entry=deed)
        self.client.force_authenticate(user=self.user)
        response = self.client.get(TITLES_URL, {"persona": self.sheet.primary_persona.pk})
        assert response.status_code == status.HTTP_200_OK
        rows = response.data["results"] if isinstance(response.data, dict) else response.data
        assert rows == []
        # But it IS reachable by its own persona id — the honest, safe parameter.
        response = self.client.get(TITLES_URL, {"persona": mask.pk})
        rows = response.data["results"] if isinstance(response.data, dict) else response.data
        assert len(rows) == 1
        assert rows[0]["title"] == "The Masked Blade's Feat"
