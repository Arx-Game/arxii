"""Who is refused a first path (#2121): a signed-out client, and a character with no sheet.

Picking one is ``integration_tests/test_choosing_a_path_journeys``.
"""

from __future__ import annotations

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from actions.definitions.progression_rewards import SelectPathAction
from evennia_extensions.factories import CharacterFactory
from world.classes.factories import PathFactory
from world.classes.models import PathStage

URL = "/api/progression/select-path/"


class SelectPathRefusalTests(TestCase):
    def setUp(self) -> None:
        self.path = PathFactory(stage=PathStage.PROSPECT)
        self.client = APIClient()

    def test_fails_without_a_character_sheet(self) -> None:
        sheetless = CharacterFactory()
        result = SelectPathAction().run(actor=sheetless, path_id=self.path.pk)
        self.assertFalse(result.success)

    def test_get_unauthenticated_returns_403(self) -> None:
        response = self.client.get(URL)
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_post_unauthenticated_returns_403(self) -> None:
        response = self.client.post(URL, {"path_id": self.path.pk}, format="json")
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
