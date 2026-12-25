"""Tests for voyage party formation services (#2352)."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.travel.constants import TravelMode, VoyageStatus
from world.travel.factories import TravelHubFactory, TravelMethodFactory
from world.travel.models import Voyage, VoyageParticipant
from world.travel.services import (
    NotVoyageLeaderError,
    VoyageError,
    depart_voyage,
    invite_to_voyage,
)


def _make_persona():
    """The face a character wears, which is what an invitation in a room can name."""
    return CharacterSheetFactory().primary_persona


class InviteToVoyageTests(TestCase):
    """Unit tests for ``invite_to_voyage``."""

    def setUp(self):
        self.hub_a = TravelHubFactory(name="Hub A")
        self.hub_b = TravelHubFactory(name="Hub B", travel_modes=["LAND"])
        self.method = TravelMethodFactory(name="Walking", travel_mode=TravelMode.LAND)
        self.leader = _make_persona()
        self.invitee = _make_persona()
        self.voyage = Voyage.objects.create(
            leader=self.leader,
            travel_method=self.method,
            origin_hub=self.hub_a,
            destination_hub=self.hub_b,
            route_hubs=[],
            status=VoyageStatus.DRAFT,
        )

    @patch("world.travel.services._check_colocated", return_value=True)
    def test_rejects_non_leader(self, _mock):  # noqa: PT019
        """Non-leader cannot invite."""
        non_leader = _make_persona()
        with self.assertRaises(NotVoyageLeaderError):
            invite_to_voyage(self.voyage, non_leader, self.invitee)

    @patch("world.travel.services._check_colocated", return_value=False)
    def test_rejects_not_colocated(self, _mock):  # noqa: PT019
        """Cannot invite someone who isn't in the same room."""
        with self.assertRaises(VoyageError) as refused:
            invite_to_voyage(self.voyage, self.leader, self.invitee)
        self.assertEqual(refused.exception.user_message, "They aren't here with you.")

    @patch("world.travel.services._check_colocated", return_value=True)
    def test_rejects_existing_participant(self, _mock):  # noqa: PT019
        """Cannot invite someone who's already a participant."""
        VoyageParticipant.objects.create(voyage=self.voyage, persona=self.invitee)
        with self.assertRaises(VoyageError):
            invite_to_voyage(self.voyage, self.leader, self.invitee)


class DepartVoyageTests(TestCase):
    """Unit tests for ``depart_voyage``."""

    def setUp(self):
        self.hub_a = TravelHubFactory(name="Hub A")
        self.hub_b = TravelHubFactory(name="Hub B", travel_modes=["LAND"])
        self.method = TravelMethodFactory(name="Walking", travel_mode=TravelMode.LAND)
        self.leader = _make_persona()
        self.voyage = Voyage.objects.create(
            leader=self.leader,
            travel_method=self.method,
            origin_hub=self.hub_a,
            destination_hub=self.hub_b,
            route_hubs=[],
            status=VoyageStatus.DRAFT,
        )
        # Auto-enroll leader as participant (like start_voyage does)
        VoyageParticipant.objects.create(voyage=self.voyage, persona=self.leader)
        self.origin_room = self.hub_a.room_profile.objectdb

    @patch("world.travel.services._resolve_character_object")
    def test_depart_rejects_non_leader(self, mock_resolve):
        """Non-leader cannot depart."""
        mock_resolve.return_value = MagicMock(location=self.origin_room)
        non_leader = _make_persona()
        with self.assertRaises(NotVoyageLeaderError):
            depart_voyage(self.voyage, non_leader)
