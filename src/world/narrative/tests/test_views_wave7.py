"""Tests for Wave 7 narrative API endpoints.

Task 7.1: POST /api/stories/{id}/send-ooc/
Task 7.2: GET/POST /api/narrative/gemits/
Task 7.3: GET/POST/DELETE /api/narrative/story-mutes/
"""

from __future__ import annotations

from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core_management.test_utils import suppress_permission_errors
from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.narrative.factories import UserStoryMuteFactory
from world.narrative.models import Gemit
from world.stories.constants import StoryOwner
from world.stories.factories import StoryFactory


def _make_sheet_for_account(account):
    """Create a character + sheet attached to the given account."""
    char = CharacterFactory()
    char.db_account = account
    char.save()
    return CharacterSheetFactory(character=char)


# ---------------------------------------------------------------------------
# Task 7.1: Story-scoped OOC sender
# ---------------------------------------------------------------------------


class SendOOCPermissionTest(APITestCase):
    """Permission tests for POST /api/stories/{id}/send-ooc/."""

    @classmethod
    def setUpTestData(cls):
        cls.lead_gm_account = AccountFactory()
        cls.lead_gm_profile = GMProfileFactory(account=cls.lead_gm_account)
        cls.gm_table = GMTableFactory(gm=cls.lead_gm_profile)

        cls.player_account = AccountFactory()
        cls.other_account = AccountFactory()
        cls.staff_account = AccountFactory(is_staff=True)

        # CHARACTER-owned story linked to gm_table
        cls.char_sheet = _make_sheet_for_account(cls.player_account)
        cls.story = StoryFactory(
            owner=StoryOwner.CHARACTER,
            character_sheet=cls.char_sheet,
            primary_table=cls.gm_table,
        )

    def _url(self):
        return reverse("story-detail", kwargs={"pk": self.story.pk}) + "send-ooc/"

    @suppress_permission_errors
    def test_non_lead_gm_player_rejected(self):
        self.client.force_authenticate(user=self.other_account)
        response = self.client.post(self._url(), {"body": "Hacker OOC."}, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @suppress_permission_errors
    def test_unauthenticated_rejected(self):
        response = self.client.post(self._url(), {"body": "Anon OOC."}, format="json")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


class SendOOCDispatchTest(APITestCase):
    """Content tests for POST /api/stories/{id}/send-ooc/.

    Uses setUp (not setUpTestData) so each test starts with a clean story
    — NarrativeMessage.objects.get(related_story=...) won't find multiple rows.
    """

    def setUp(self):
        self.lead_gm_account = AccountFactory()
        self.lead_gm_profile = GMProfileFactory(account=self.lead_gm_account)
        self.gm_table = GMTableFactory(gm=self.lead_gm_profile)

        self.player_account = AccountFactory()
        self.char_sheet = _make_sheet_for_account(self.player_account)

        self.story = StoryFactory(
            owner=StoryOwner.CHARACTER,
            character_sheet=self.char_sheet,
            primary_table=self.gm_table,
        )

    def _url(self):
        return reverse("story-detail", kwargs={"pk": self.story.pk}) + "send-ooc/"

    def test_no_primary_table_rejects_non_staff(self):
        """Story without a primary_table cannot have a Lead GM — non-staff rejected."""
        story_no_table = StoryFactory(owner=StoryOwner.CHARACTER, primary_table=None)
        other_gm_account = AccountFactory()
        GMProfileFactory(account=other_gm_account)
        url = reverse("story-detail", kwargs={"pk": story_no_table.pk}) + "send-ooc/"
        self.client.force_authenticate(user=other_gm_account)
        response = self.client.post(url, {"body": "Notice."}, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN


# ---------------------------------------------------------------------------
# Task 7.2: Gemit ViewSet
# ---------------------------------------------------------------------------


GEMITS_URL = "/api/narrative/gemits/"


class GemitListTest(APITestCase):
    """GET /api/narrative/gemits/ — any authenticated user can list."""

    @classmethod
    def setUpTestData(cls):
        cls.user = AccountFactory()
        cls.staff = AccountFactory(is_staff=True)

    @suppress_permission_errors
    def test_unauthenticated_rejected(self):
        response = self.client.get(GEMITS_URL)
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


class GemitBroadcastTest(APITestCase):
    """POST /api/narrative/gemits/ — staff-only broadcast."""

    def setUp(self):
        self.staff = AccountFactory(is_staff=True)
        self.regular = AccountFactory()

    @suppress_permission_errors
    def test_non_staff_rejected(self):
        self.client.force_authenticate(user=self.regular)
        response = self.client.post(GEMITS_URL, {"body": "Hacker broadcast."}, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_related_story_optional(self):
        story = StoryFactory()
        self.client.force_authenticate(user=self.staff)
        response = self.client.post(
            GEMITS_URL,
            {"body": "Story-linked broadcast.", "related_story": story.pk},
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        gemit = Gemit.objects.get(pk=response.data["id"])
        assert gemit.related_story == story


# ---------------------------------------------------------------------------
# Task 7.3: UserStoryMute ViewSet
# ---------------------------------------------------------------------------


MUTES_URL = "/api/narrative/story-mutes/"


class UserStoryMuteListTest(APITestCase):
    """GET /api/narrative/story-mutes/ — list own mutes."""

    @classmethod
    def setUpTestData(cls):
        cls.user = AccountFactory()
        cls.other = AccountFactory()
        cls.story = StoryFactory()

    def test_lists_own_mutes(self):
        UserStoryMuteFactory(account=self.user, story=self.story)
        UserStoryMuteFactory(account=self.other)  # different user
        self.client.force_authenticate(user=self.user)
        response = self.client.get(MUTES_URL)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 1
        assert response.data["results"][0]["story"] == self.story.pk

    @suppress_permission_errors
    def test_unauthenticated_rejected(self):
        response = self.client.get(MUTES_URL)
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


class UserStoryMuteDeleteTest(APITestCase):
    """DELETE /api/narrative/story-mutes/{id}/ — unmute."""

    @classmethod
    def setUpTestData(cls):
        cls.user = AccountFactory()
        cls.other = AccountFactory()
        cls.story = StoryFactory()

    def setUp(self):
        self.mute = UserStoryMuteFactory(account=self.user, story=self.story)

    def _url(self):
        return f"{MUTES_URL}{self.mute.pk}/"

    @suppress_permission_errors
    def test_non_owner_rejected(self):
        self.client.force_authenticate(user=self.other)
        response = self.client.delete(self._url())
        assert response.status_code in (
            status.HTTP_403_FORBIDDEN,
            status.HTTP_404_NOT_FOUND,
        )


# ---------------------------------------------------------------------------
# Task 7.3: Mute suppression in send_narrative_message
# ---------------------------------------------------------------------------
