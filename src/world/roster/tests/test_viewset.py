"""
Tests for roster API viewsets.
"""

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from world.roster.factories import (
    MediaFactory,
    PlayerDataFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models import (
    RosterType,
    TenureMedia,
)


class TestRosterViewSet(TestCase):
    """Tests for RosterViewSet API endpoints."""

    def setUp(self):
        """Set up test data."""
        self.client = APIClient()

        # Create test rosters
        self.active_roster = RosterFactory(
            roster_type=RosterType.ACTIVE,
            name="Noble Houses",
            description="Characters from noble families",
            is_active=True,
            sort_order=1,
        )

    def test_anonymous_caller_does_not_see_non_public_roster(self):
        """is_public gates listing (#2728) — FROZEN/NPC are is_active but not public."""
        RosterFactory(
            roster_type=RosterType.NPC,
            name="NPCs",
            is_active=True,
            is_public=False,
        )

        url = reverse("roster:rosters-list")
        response = self.client.get(url)

        assert response.status_code == 200
        names = [row["name"] for row in response.json()]
        assert "NPCs" not in names
        assert "Noble Houses" in names


class TestMediaViewSet(TestCase):
    """Tests for MediaViewSet API endpoints."""

    def setUp(self):
        self.client = APIClient()
        self.player = PlayerDataFactory()
        self.client.force_authenticate(user=self.player.account)
        self.tenure = RosterTenureFactory(player_data=self.player)
        self.media = MediaFactory(player_data=self.player)

    def test_list_media_is_paginated(self):
        """A player's media library is paginated (ADR-0138); the FE walks pages."""
        # setUp made 1; add two more for this player (3 total).
        MediaFactory(player_data=self.player)
        MediaFactory(player_data=self.player)

        url = "/api/roster/media/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["count"] == 3
        assert response.data["next"] is None
        assert len(response.data["results"]) == 3

        # A small page splits the library and hands back a next link.
        response = self.client.get(f"{url}?page_size=2")
        assert len(response.data["results"]) == 2
        assert response.data["next"] is not None

    def test_create_media_requires_image_file(self):
        """No image_file means the serializer never reaches the service."""
        url = "/api/roster/media/"
        response = self.client.post(url, {"media_type": "photo"}, format="multipart")
        assert response.status_code == 400
        assert "image_file" in response.data

    def test_associate_tenure(self):
        url = f"/api/roster/media/{self.media.id}/associate_tenure/"
        response = self.client.post(url, {"tenure_id": self.tenure.id}, format="json")
        assert response.status_code == 201
        assert TenureMedia.objects.filter(tenure=self.tenure, media=self.media).exists()

    def test_set_profile_picture(self):
        url = f"/api/roster/media/{self.media.id}/set_profile_picture/"
        response = self.client.post(url)
        assert response.status_code == 204
        self.player.refresh_from_db()
        assert self.player.profile_picture == self.media
