"""The progression API: who may read and claim, and what it never shows."""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.progression.factories import KudosClaimCategoryFactory, KudosSourceCategoryFactory
from world.progression.services import award_kudos
from world.roster.factories import PlayerDataFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry

# awarded_by must never reach the wire — recipients cannot see who awarded kudos
# (ADR-0033 structural guard, #2161).
AWARDED_BY_KEYS = {"awarded_by", "awarded_by_name"}


class ProgressionViewTestCase(TestCase):
    """Base test case with authenticated API client."""

    @classmethod
    def setUpTestData(cls):
        cls.user = AccountFactory(username="testuser")

    def setUp(self):
        # SharedMemoryModel idmap hygiene: progression-API responses are
        # built by re-querying ``KudosPointsData`` / ``ExperiencePointsData``
        # after a mutation. The idmap returns the cached Python instance
        # if its pk is in the cache, ignoring fresh field values from the
        # DB row — so a prior test's KudosPointsData at the same pk leaks
        # stale ``total_claimed`` / ``total_earned`` values into this
        # test's response. On PG, pk reuse can't happen because the
        # sequence is not rolled back; on SQLite it's the default.
        from world.progression.models import (
            ExperiencePointsData,
            KudosPointsData,
            KudosTransaction,
            XPTransaction,
        )
        from world.roster.models import RosterEntry

        KudosPointsData.flush_instance_cache()
        ExperiencePointsData.flush_instance_cache()
        KudosTransaction.flush_instance_cache()
        XPTransaction.flush_instance_cache()
        RosterEntry.flush_instance_cache()
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)


class AccountProgressionViewTests(ProgressionViewTestCase):
    """Tests for GET /api/progression/account/."""

    def test_unauthenticated_denied(self):
        """Unauthenticated requests are denied."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/progression/account/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_kudos_transactions_omit_awarded_by(self):
        """A staff-awarded transaction's payload carries no awarded_by identity."""
        awarder = AccountFactory(username="awarder")
        source_category = KudosSourceCategoryFactory(name="staff_award")
        award_kudos(
            account=self.user,
            amount=5,
            source_category=source_category,
            description="Staff award",
            awarded_by=awarder,
        )

        response = self.client.get("/api/progression/account/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        kudos_transactions = response.data["kudos_transactions"]
        self.assertTrue(kudos_transactions)
        for transaction in kudos_transactions:
            self.assertFalse(AWARDED_BY_KEYS & set(transaction.keys()))


class ClaimKudosViewTests(ProgressionViewTestCase):
    """Tests for POST /api/progression/claim-kudos/."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.source_category = KudosSourceCategoryFactory(name="test_source")
        cls.claim_category = KudosClaimCategoryFactory(
            name="xp_convert", kudos_cost=1, reward_amount=1
        )
        # Views now dispatch through ClaimKudosAction which requires an actor;
        # save a selected character so the view's acting persona resolves.
        pd = PlayerDataFactory(account=cls.user)
        tenure = RosterTenureFactory(player_data=pd)
        set_selected_entry(pd, tenure.roster_entry)

    def _seed_kudos(self, amount: int) -> None:
        award_kudos(
            account=self.user,
            amount=amount,
            source_category=self.source_category,
            description="Seed",
        )

    def test_unauthenticated_denied(self):
        """Unauthenticated requests are denied."""
        self.client.force_authenticate(user=None)
        response = self.client.post(
            "/api/progression/claim-kudos/",
            {"claim_category_id": self.claim_category.id, "amount": 10},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_no_active_character_returns_400(self):
        """Returns 400 when the account has no active roster character."""
        no_char_user = AccountFactory(username="no_char_kudos")
        self.client.force_authenticate(user=no_char_user)
        self._seed_kudos(10)
        response = self.client.post(
            "/api/progression/claim-kudos/",
            {"claim_category_id": self.claim_category.id, "amount": 1},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], "No active character to act as.")
