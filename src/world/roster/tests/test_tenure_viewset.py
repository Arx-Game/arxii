"""Tests for RosterTenureViewSet search."""

from datetime import timedelta

from django.test import TestCase, tag
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.roster.factories import (
    CharacterFactory,
    PlayerDataFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import RosterType


class RosterTenureViewSetTestCase(TestCase):
    """Test tenure search endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.player = PlayerDataFactory()
        self.client.force_authenticate(self.player.account)
        char = CharacterFactory(db_key="Ariel")
        self.tenure1 = RosterTenureFactory(
            roster_entry__character_sheet__character=char,
            start_date=timezone.now() - timedelta(days=2),
        )
        self.tenure2 = RosterTenureFactory(
            roster_entry=self.tenure1.roster_entry,
            player_number=2,
            start_date=timezone.now() - timedelta(days=1),
        )

    def test_search_orders_most_recent_first(self):
        url = reverse("roster:tenures-list") + "?search=Ariel"
        response = self.client.get(url)
        assert response.status_code == 200
        ids = [item["id"] for item in response.json()["results"]]
        assert ids == [self.tenure2.id, self.tenure1.id]

    @tag("regression")
    def test_a_story_npc_is_found_only_by_its_gm_and_staff(self):
        """Regression for #5692. The search skipped the roster list's NPC-shelf rule (#3426)."""
        shelf = RosterFactory(roster_type=RosterType.NPC, name="NPCs")
        npc = RosterTenureFactory(
            roster_entry=RosterEntryFactory(
                roster=shelf, character_sheet__character=CharacterFactory(db_key="Ariel's Ghost")
            )
        )
        url = reverse("roster:tenures-list") + "?search=Ghost"

        def found_by(account):
            self.client.force_authenticate(account)
            return [item["id"] for item in self.client.get(url).json()["results"]]

        assert found_by(self.player.account) == []
        assert found_by(npc.player_data.account) == [npc.pk]
        assert found_by(AccountFactory(is_staff=True)) == [npc.pk]
