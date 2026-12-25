"""API tests for the /api/consent/ endpoints."""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from world.consent.constants import ConsentMode
from world.consent.factories import (
    SocialConsentBlacklistFactory,
    SocialConsentCategoryFactory,
    SocialConsentCategoryRuleFactory,
    SocialConsentPreferenceFactory,
    SocialConsentWhitelistFactory,
)
from world.consent.models import (
    SocialConsentPreference,
)
from world.roster.factories import PlayerDataFactory, RosterTenureFactory
from world.roster.models import RosterEntry
from world.roster.services.selection import set_selected_entry


def _force_api_user(client: APIClient, player_data, character) -> None:
    """Authenticate the client with a real account and selected roster entry.

    The viewset dispatches consent actions through the shared player-action seam, which
    needs an ObjectDB character whose account matches the owning player. The selected
    roster entry mirrors the web identity path used in production; ``Account.puppet``
    is intentionally not part of this fixture because it is list-shaped in multi-session
    mode.
    """
    character.account = player_data.account
    entry = RosterEntry.objects.get(character_sheet__character=character)
    set_selected_entry(player_data, entry)
    client.force_authenticate(user=player_data.account)


class SocialConsentCategoryViewSetTests(TestCase):
    """Tests for /api/consent/categories/."""

    @classmethod
    def setUpTestData(cls):
        cls.player = PlayerDataFactory()
        cls.category_a = SocialConsentCategoryFactory(
            key="romantic", name="Romantic", display_order=1
        )
        cls.category_b = SocialConsentCategoryFactory(
            key="hostile", name="Hostile", display_order=2
        )

    def setUp(self):
        self.client = APIClient()
        _force_api_user(self.client, self.player, self._character_for(self.player))

    def _character_for(self, player_data):
        tenure = RosterTenureFactory(player_data=player_data)
        character = tenure.roster_entry.character_sheet.character
        character.account = player_data.account
        set_selected_entry(player_data, tenure.roster_entry)
        return character

    def test_unauthenticated_returns_401_or_403(self):
        """Unauthenticated requests are rejected."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/consent/categories/")
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


class SocialConsentPreferenceViewSetTests(TestCase):
    """Tests for /api/consent/preferences/."""

    @classmethod
    def setUpTestData(cls):
        cls.player_a = PlayerDataFactory()
        cls.player_b = PlayerDataFactory()
        cls.tenure_a = RosterTenureFactory(player_data=cls.player_a)
        cls.tenure_b = RosterTenureFactory(player_data=cls.player_b)
        cls.pref_a = SocialConsentPreferenceFactory(tenure=cls.tenure_a, allow_social_actions=True)
        cls.pref_b = SocialConsentPreferenceFactory(tenure=cls.tenure_b, allow_social_actions=False)
        cls.character_a = cls.tenure_a.roster_entry.character_sheet.character
        cls.character_a.account = cls.player_a.account

    def setUp(self):
        self.client = APIClient()
        _force_api_user(self.client, self.player_a, self.character_a)

    def test_unauthenticated_returns_401_or_403(self):
        """Unauthenticated requests are rejected."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/consent/preferences/")
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_list_returns_only_own_preferences(self):
        """Listing scopes results to the requesting player's tenures."""
        response = self.client.get("/api/consent/preferences/")
        assert response.status_code == status.HTTP_200_OK
        ids = [p["id"] for p in response.data["results"]]
        assert self.pref_a.id in ids
        assert self.pref_b.id not in ids

    def test_cross_player_retrieve_returns_404(self):
        """Player A cannot retrieve player B's preference."""
        response = self.client.get(f"/api/consent/preferences/{self.pref_b.id}/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_cross_player_patch_returns_404(self):
        """Player A cannot patch player B's preference."""
        response = self.client.patch(
            f"/api/consent/preferences/{self.pref_b.id}/",
            {"allow_social_actions": True},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_for_tenure_cross_player_returns_404(self):
        """for-tenure action does not expose another player's tenure."""
        response = self.client.get(f"/api/consent/preferences/for-tenure/{self.tenure_b.id}/")
        # 404 comes from the RosterTenure ownership guard (exists() check) — the view
        # never reaches the preference lookup.  The synthesized default would otherwise
        # leak tenure existence.
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_post_with_other_players_tenure_rejected(self):
        """POST with another player's tenure id is rejected and no row is created."""
        response = self.client.post(
            "/api/consent/preferences/",
            {"tenure": self.tenure_b.id, "allow_social_actions": True},
            format="json",
        )
        assert response.status_code in (status.HTTP_400_BAD_REQUEST, status.HTTP_403_FORBIDDEN)
        # No preference row must have been created for the other player's tenure.
        assert not SocialConsentPreference.objects.filter(
            tenure=self.tenure_b,
            tenure__player_data=self.player_a,
        ).exists()


class SocialConsentCategoryRuleViewSetTests(TestCase):
    """Tests for /api/consent/category-rules/."""

    @classmethod
    def setUpTestData(cls):
        cls.player_a = PlayerDataFactory()
        cls.player_b = PlayerDataFactory()
        cls.tenure_a = RosterTenureFactory(player_data=cls.player_a)
        cls.tenure_b = RosterTenureFactory(player_data=cls.player_b)
        cls.pref_a = SocialConsentPreferenceFactory(tenure=cls.tenure_a)
        cls.pref_b = SocialConsentPreferenceFactory(tenure=cls.tenure_b)
        cls.category = SocialConsentCategoryFactory(key="hostile-test")
        cls.rule_a = SocialConsentCategoryRuleFactory(
            preference=cls.pref_a,
            category=cls.category,
            mode=ConsentMode.ALLOWLIST,
        )
        cls.rule_b = SocialConsentCategoryRuleFactory(
            preference=cls.pref_b,
            category=cls.category,
            mode=ConsentMode.EVERYONE,
        )
        cls.character_a = cls.tenure_a.roster_entry.character_sheet.character
        cls.character_a.account = cls.player_a.account

    def setUp(self):
        self.client = APIClient()
        _force_api_user(self.client, self.player_a, self.character_a)

    def test_unauthenticated_returns_401_or_403(self):
        """Unauthenticated requests are rejected."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/consent/category-rules/")
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_list_returns_only_own_rules(self):
        """Listing scopes results to the requesting player's rules."""
        response = self.client.get("/api/consent/category-rules/")
        assert response.status_code == status.HTTP_200_OK
        ids = [r["id"] for r in response.data["results"]]
        assert self.rule_a.id in ids
        assert self.rule_b.id not in ids

    def test_cross_player_retrieve_returns_404(self):
        """Player A cannot retrieve player B's rule."""
        response = self.client.get(f"/api/consent/category-rules/{self.rule_b.id}/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_cross_player_patch_returns_404(self):
        """Player A cannot patch player B's rule."""
        response = self.client.patch(
            f"/api/consent/category-rules/{self.rule_b.id}/",
            {"mode": ConsentMode.ALLOWLIST},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_create_rule_for_other_player_preference_rejected(self):
        """Serializer validation rejects referencing another player's preference."""
        new_category = SocialConsentCategoryFactory(key="xplayer-test")
        response = self.client.post(
            "/api/consent/category-rules/",
            {
                "preference": self.pref_b.id,
                "category": new_category.id,
                "mode": ConsentMode.EVERYONE,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST


class SocialConsentWhitelistViewSetTests(TestCase):
    """Tests for /api/consent/whitelist/."""

    @classmethod
    def setUpTestData(cls):
        cls.player_a = PlayerDataFactory()
        cls.player_b = PlayerDataFactory()
        cls.tenure_a = RosterTenureFactory(player_data=cls.player_a)
        cls.tenure_b = RosterTenureFactory(player_data=cls.player_b)
        cls.tenure_other = RosterTenureFactory(player_data=PlayerDataFactory())
        cls.category = SocialConsentCategoryFactory(key="whitelist-test-cat")
        cls.entry_a = SocialConsentWhitelistFactory(
            owner_tenure=cls.tenure_a,
            allowed_tenure=cls.tenure_other,
            category=cls.category,
        )
        cls.entry_b = SocialConsentWhitelistFactory(
            owner_tenure=cls.tenure_b,
            allowed_tenure=cls.tenure_other,
            category=cls.category,
        )
        cls.character_a = cls.tenure_a.roster_entry.character_sheet.character
        cls.character_a.account = cls.player_a.account

    def setUp(self):
        self.client = APIClient()
        _force_api_user(self.client, self.player_a, self.character_a)

    def test_unauthenticated_returns_401_or_403(self):
        """Unauthenticated requests are rejected."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/consent/whitelist/")
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_list_returns_only_own_entries(self):
        """Listing scopes results to the requesting player's owner tenures."""
        response = self.client.get("/api/consent/whitelist/")
        assert response.status_code == status.HTTP_200_OK
        ids = [e["id"] for e in response.data["results"]]
        assert self.entry_a.id in ids
        assert self.entry_b.id not in ids

    def test_cross_player_retrieve_returns_404(self):
        """Player A cannot retrieve player B's whitelist entry."""
        response = self.client.get(f"/api/consent/whitelist/{self.entry_b.id}/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_cross_player_delete_returns_404(self):
        """Player A cannot delete player B's whitelist entry."""
        response = self.client.delete(f"/api/consent/whitelist/{self.entry_b.id}/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_add_entry_for_other_player_owner_tenure_rejected(self):
        """Serializer validation rejects adding entry for another player's owner_tenure."""
        response = self.client.post(
            "/api/consent/whitelist/",
            {
                "owner_tenure": self.tenure_b.id,
                "allowed_tenure": self.tenure_other.id,
                "category": self.category.id,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST


class SocialConsentBlacklistViewSetTests(TestCase):
    """Tests for /api/consent/blacklist/ (#1698)."""

    @classmethod
    def setUpTestData(cls):
        cls.player_a = PlayerDataFactory()
        cls.player_b = PlayerDataFactory()
        cls.tenure_a = RosterTenureFactory(player_data=cls.player_a)
        cls.tenure_b = RosterTenureFactory(player_data=cls.player_b)
        cls.tenure_other = RosterTenureFactory(player_data=PlayerDataFactory())
        cls.category = SocialConsentCategoryFactory(key="blacklist-test-cat")
        cls.entry_a = SocialConsentBlacklistFactory(
            owner_tenure=cls.tenure_a,
            blocked_tenure=cls.tenure_other,
            category=cls.category,
        )
        cls.entry_b = SocialConsentBlacklistFactory(
            owner_tenure=cls.tenure_b,
            blocked_tenure=cls.tenure_other,
            category=cls.category,
        )
        cls.character_a = cls.tenure_a.roster_entry.character_sheet.character
        cls.character_a.account = cls.player_a.account

    def setUp(self):
        self.client = APIClient()
        _force_api_user(self.client, self.player_a, self.character_a)

    def test_list_returns_only_own_entries(self):
        response = self.client.get("/api/consent/blacklist/")
        assert response.status_code == status.HTTP_200_OK
        ids = [e["id"] for e in response.data["results"]]
        assert self.entry_a.id in ids
        assert self.entry_b.id not in ids

    def test_cross_player_delete_returns_404(self):
        response = self.client.delete(f"/api/consent/blacklist/{self.entry_b.id}/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_add_entry_for_other_player_owner_tenure_rejected(self):
        response = self.client.post(
            "/api/consent/blacklist/",
            {
                "owner_tenure": self.tenure_b.id,
                "blocked_tenure": self.tenure_other.id,
                "category": self.category.id,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
