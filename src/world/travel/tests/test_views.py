"""Tests for travel API views (#2352)."""

from django.test import tag
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.scenes.factories import PersonaFactory
from world.stories.tests.played_by import play_as
from world.travel.constants import TravelMode, VoyageStatus
from world.travel.factories import TravelHubFactory, TravelMethodFactory
from world.travel.models import Voyage, VoyageInvite, VoyageParticipant


def _voyage_led_by(leader) -> Voyage:
    return Voyage.objects.create(
        leader=leader,
        travel_method=TravelMethodFactory(name=f"Walking {leader.pk}", travel_mode=TravelMode.LAND),
        origin_hub=TravelHubFactory(name=f"Origin {leader.pk}"),
        destination_hub=TravelHubFactory(name=f"Destination {leader.pk}", travel_modes=["LAND"]),
        route_hubs=[],
        status=VoyageStatus.DRAFT,
    )


def _account_playing_two_characters():
    """An account on two characters, the second selected; nobody puppets either."""
    account = AccountFactory()
    first, second = CharacterSheetFactory(), CharacterSheetFactory()
    play_as(account, first)
    play_as(account, second, select=True)
    return account, PersonaFactory(character_sheet=first), PersonaFactory(character_sheet=second)


class TravelHubViewSetTests(APITestCase):
    def setUp(self):
        self.account = AccountFactory()

    def test_requires_auth(self):
        response = self.client.get("/api/travel/hubs/")
        self.assertIn(response.status_code, (401, 403))

    def test_returns_active_hubs(self):
        TravelHubFactory(name="Test Hub", is_active=True)
        self.client.force_authenticate(user=self.account)

        response = self.client.get("/api/travel/hubs/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["name"], "Test Hub")

    def test_excludes_inactive_hubs(self):
        TravelHubFactory(name="Active Hub", is_active=True)
        TravelHubFactory(name="Inactive Hub", is_active=False)
        self.client.force_authenticate(user=self.account)

        response = self.client.get("/api/travel/hubs/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["name"], "Active Hub")


class TravelMethodViewSetTests(APITestCase):
    def setUp(self):
        self.account = AccountFactory()

    def test_requires_auth(self):
        response = self.client.get("/api/travel/methods/")
        self.assertIn(response.status_code, (401, 403))

    def test_returns_methods(self):
        TravelMethodFactory(name="Walking")
        TravelMethodFactory(name="Sailing")
        self.client.force_authenticate(user=self.account)

        response = self.client.get("/api/travel/methods/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)


class VoyageViewSetTests(APITestCase):
    def setUp(self):
        self.account = AccountFactory()

    @tag("regression")
    def test_lists_the_selected_characters_voyages_only(self):
        """Regression for #5288. The endpoint read ``user.sheet_data``, which an account lacks."""
        account, other_persona, selected_persona = _account_playing_two_characters()
        mine = _voyage_led_by(selected_persona)
        VoyageParticipant.objects.create(voyage=mine, persona=selected_persona)
        theirs = _voyage_led_by(other_persona)
        VoyageParticipant.objects.create(voyage=theirs, persona=other_persona)
        self.client.force_authenticate(user=account)

        response = self.client.get("/api/travel/voyages/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data], [mine.pk])

    def test_requires_auth(self):
        response = self.client.get("/api/travel/voyages/")
        self.assertIn(response.status_code, (401, 403))

    def test_returns_empty_for_no_voyages(self):
        self.client.force_authenticate(user=self.account)

        response = self.client.get("/api/travel/voyages/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 0)


class VoyageInviteViewSetTests(APITestCase):
    def setUp(self):
        self.account = AccountFactory()

    @tag("regression")
    def test_lists_the_selected_characters_invites_only(self):
        """Regression for #5288. The endpoint read ``user.sheet_data``, which an account lacks."""
        account, other_persona, selected_persona = _account_playing_two_characters()
        leader, other_leader = PersonaFactory(), PersonaFactory()
        mine = VoyageInvite.objects.create(
            voyage=_voyage_led_by(leader), target_persona=selected_persona, invited_by=leader
        )
        VoyageInvite.objects.create(
            voyage=_voyage_led_by(other_leader),
            target_persona=other_persona,
            invited_by=other_leader,
        )
        self.client.force_authenticate(user=account)

        response = self.client.get("/api/travel/invites/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data], [mine.pk])

    def test_requires_auth(self):
        response = self.client.get("/api/travel/invites/")
        self.assertIn(response.status_code, (401, 403))

    def test_returns_empty_for_no_invites(self):
        self.client.force_authenticate(user=self.account)

        response = self.client.get("/api/travel/invites/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 0)
