"""Tests for the staff-contact petition system (#2288)."""

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.player_submissions.constants import (
    PetitionCategory,
    SubmissionStatus,
)
from world.player_submissions.factories import PetitionFactory
from world.player_submissions.models import SubmitterStanding
from world.player_submissions.services import (
    submit_petition,
)


class SubmitPetitionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory(username="petitioner")

    def test_description_truncated_to_limit(self) -> None:
        petition = submit_petition(
            self.account,
            category=PetitionCategory.OTHER_EMERGENCY,
            description="x" * 2000,
        )
        self.assertEqual(len(petition.description), 1000)


class PetitionViewSetTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = AccountFactory(username="vsplayer")
        cls.other = AccountFactory(username="vsother")
        cls.staff = AccountFactory(username="vsstaff", is_staff=True)

    def _client(self, account) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=account)
        return client

    def test_list_scopes_to_own_petitions(self) -> None:
        mine = PetitionFactory(account=self.player)
        PetitionFactory(account=self.other)
        response = self._client(self.player).get("/api/player-submissions/petitions/")
        self.assertEqual(response.status_code, 200)
        pks = [row["id"] for row in response.data["results"]]
        self.assertEqual(pks, [mine.pk])

    def test_staff_sees_all(self) -> None:
        PetitionFactory(account=self.player)
        PetitionFactory(account=self.other)
        response = self._client(self.staff).get("/api/player-submissions/petitions/")
        self.assertEqual(len(response.data["results"]), 2)

    def test_resolve_requires_staff(self) -> None:
        petition = PetitionFactory(account=self.player)
        response = self._client(self.player).post(
            f"/api/player-submissions/petitions/{petition.pk}/resolve/",
            {"status": SubmissionStatus.REVIEWED},
            format="json",
        )
        self.assertEqual(response.status_code, 403)


class PetitionStaffContextTests(TestCase):
    """Staff-only sender context + the silent perma-ignore action (#2288)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.player = AccountFactory(username="ctxplayer")
        cls.staff = AccountFactory(username="ctxstaff", is_staff=True)
        cls.petition = PetitionFactory(account=cls.player)

    def _client(self, account) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=account)
        return client

    def test_owner_detail_hides_sender_context(self) -> None:
        """The ignore bit must stay silent — owners never see their own standing."""
        response = self._client(self.player).get(
            f"/api/player-submissions/petitions/{self.petition.pk}/"
        )
        self.assertIsNone(response.data["sender_context"])

    def test_ignore_sender_flips_and_reveals_nothing_to_player(self) -> None:
        response = self._client(self.staff).post(
            f"/api/player-submissions/petitions/{self.petition.pk}/ignore-sender/",
            {"ignored": True},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["sender_context"]["is_ignored"])
        self.assertTrue(SubmitterStanding.objects.get(account=self.player).is_ignored)

    def test_ignore_sender_requires_staff(self) -> None:
        response = self._client(self.player).post(
            f"/api/player-submissions/petitions/{self.petition.pk}/ignore-sender/",
            {"ignored": True},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
