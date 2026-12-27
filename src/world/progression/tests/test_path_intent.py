"""Who may read and declare a path intent over the web (#543).

Declaring one is ``integration_tests/test_choosing_a_path_journeys``.
"""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import PathFactory
from world.progression.factories import CharacterPathHistoryFactory
from world.progression.models import PathIntent
from world.stories.tests.played_by import play_as

URL = "/api/progression/path-intent/"


class PathIntentAPIBaseTests(TestCase):
    """Base class: authenticated client + one character sheet."""

    def setUp(self) -> None:
        # NOTE: Never create Evennia characters in setUpTestData.
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.sheet = CharacterSheetFactory(character=self.character, primary_persona=False)
        self.path = PathFactory(is_active=True)
        # Only a next-stage path of her current one may be declared.
        self.current_path = PathFactory(is_active=True)
        self.current_path.child_paths.add(self.path)
        CharacterPathHistoryFactory(character=self.sheet, path=self.current_path)

        play_as(self.account, self.sheet)
        self.url = f"{URL}?character_sheet={self.sheet.pk}"

        self.client = APIClient()
        self.client.force_authenticate(user=self.account)  # type: ignore[arg-type]
        PathIntent.flush_instance_cache()


class PathIntentGetTests(PathIntentAPIBaseTests):
    """Tests for GET /api/progression/path-intent/."""

    def test_get_unauthenticated_returns_403(self) -> None:
        """Unauthenticated GET is forbidden."""
        self.client.force_authenticate(user=None)
        response = self.client.get(self.url)
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


class PathIntentPutTests(PathIntentAPIBaseTests):
    """Tests for PUT /api/progression/path-intent/."""

    def test_put_unauthenticated_returns_403(self) -> None:
        """Unauthenticated PUT is forbidden."""
        self.client.force_authenticate(user=None)
        response = self.client.put(self.url, {"path_id": self.path.pk}, format="json")
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


class PathIntentDeleteTests(PathIntentAPIBaseTests):
    """Tests for DELETE /api/progression/path-intent/."""

    def test_delete_unauthenticated_returns_403(self) -> None:
        """Unauthenticated DELETE is forbidden."""
        self.client.force_authenticate(user=None)
        response = self.client.delete(self.url)
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


class PathIntentDifferentAccountTests(TestCase):
    """Verify that a character belonging to a different account is not accessible."""

    def setUp(self) -> None:
        # Account A owns character A.
        self.account_a = AccountFactory()
        self.character_a = CharacterFactory()
        self.sheet_a = CharacterSheetFactory(character=self.character_a, primary_persona=False)
        self.path = PathFactory(is_active=True)

        # Account B tries to use character A's ID.
        self.account_b = AccountFactory()

        self.client = APIClient()
        self.client.force_authenticate(user=self.account_b)  # type: ignore[arg-type]
        PathIntent.flush_instance_cache()

    def test_get_with_unowned_character_is_not_found(self) -> None:
        """GET names a character the account does not play: 404, as another account's sheet."""
        response = self.client.get(URL, {"character_sheet": self.sheet_a.pk})
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_put_with_unowned_character_is_not_found(self) -> None:
        """PUT names a character the account does not play: 404, and nothing is written."""
        response = self.client.put(
            f"{URL}?character_sheet={self.sheet_a.pk}",
            {"path_id": self.path.pk},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert not PathIntent.objects.filter(character_sheet=self.sheet_a).exists()
