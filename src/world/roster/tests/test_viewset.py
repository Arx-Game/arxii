"""
Tests for roster API viewsets.
"""

from django.test import TestCase
from rest_framework.test import APIClient

from world.roster.factories import (
    MediaFactory,
    PlayerDataFactory,
    RosterTenureFactory,
)
from world.roster.models import (
    TenureMedia,
)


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
