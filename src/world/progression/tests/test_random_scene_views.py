"""The random scene API: a player reaches only their own targets."""

from django.test import TestCase
from evennia.accounts.models import AccountDB
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.game_clock.models import GameWeek
from world.game_clock.week_services import get_current_game_week
from world.progression.models import RandomSceneCompletion, RandomSceneTarget
from world.roster.factories import PlayerDataFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry


def _flush_caches() -> None:
    """Flush SharedMemoryModel caches for random scene models."""
    RandomSceneTarget.flush_instance_cache()
    RandomSceneCompletion.flush_instance_cache()
    GameWeek.flush_instance_cache()


def _make_active_character(account: AccountDB | None = None) -> tuple:
    """Helper: create a character with an active roster tenure and PRIMARY persona.

    Returns (persona, entry, tenure).
    """
    kwargs = {}
    if account is not None:
        kwargs["player_data"] = PlayerDataFactory(account=account)
    tenure = RosterTenureFactory(**kwargs)
    entry = tenure.roster_entry
    identity = CharacterSheetFactory(character=entry.character_sheet.character)
    persona = identity.primary_persona
    return persona, entry, tenure


class RandomSceneViewTestCase(TestCase):
    """Base test case with authenticated API client and random scene targets."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory(username="rs_view_user", email="rs_view@test.com")
        cls.game_week = get_current_game_week()

        # Create own character with active tenure
        cls.own_persona, cls.own_entry, own_tenure = _make_active_character(cls.account)
        set_selected_entry(own_tenure.player_data, cls.own_entry)

        # Create a target character with active tenure
        cls.target_account = AccountFactory(username="rs_target_user")
        cls.target_persona, cls.target_entry, _ = _make_active_character(cls.target_account)

        # Create a random scene target
        cls.target = RandomSceneTarget.objects.create(
            account=cls.account,
            target_persona=cls.target_persona,
            game_week=cls.game_week,
            slot_number=1,
            first_time=True,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)
        _flush_caches()


class ListRandomSceneTargetsTests(RandomSceneViewTestCase):
    """Tests for GET /api/progression/random-scenes/."""

    def test_list_excludes_other_users(self) -> None:
        """Does not include targets from other users."""
        other_user = AccountFactory(username="rs_other_list")
        other_persona, _other_entry, _ = _make_active_character()
        RandomSceneTarget.objects.create(
            account=other_user,
            target_persona=other_persona,
            game_week=self.game_week,
            slot_number=1,
            first_time=False,
        )
        _flush_caches()
        self.client.force_authenticate(user=other_user)
        response = self.client.get("/api/progression/random-scenes/")
        assert response.status_code == status.HTTP_200_OK
        # Should only see the other user's target, not cls.account's
        target_ids = {t["id"] for t in response.data}
        assert self.target.pk not in target_ids

    def test_list_unauthenticated_returns_403(self) -> None:
        """Unauthenticated requests are denied."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/progression/random-scenes/")
        assert response.status_code == status.HTTP_403_FORBIDDEN


class ClaimRandomSceneTests(RandomSceneViewTestCase):
    """Tests for POST /api/progression/random-scenes/<id>/claim/."""

    def test_claim_other_users_target_returns_400(self) -> None:
        """Cannot claim another user's target."""
        other_user = AccountFactory(username="rs_other_claim")
        other_persona, _other_entry, _ = _make_active_character()
        other_target = RandomSceneTarget.objects.create(
            account=other_user,
            target_persona=other_persona,
            game_week=self.game_week,
            slot_number=1,
            first_time=False,
        )
        _flush_caches()
        response = self.client.post(f"/api/progression/random-scenes/{other_target.pk}/claim/")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_claim_unauthenticated_returns_403(self) -> None:
        """Unauthenticated requests are denied."""
        self.client.force_authenticate(user=None)
        response = self.client.post(f"/api/progression/random-scenes/{self.target.pk}/claim/")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_claim_no_active_character_returns_400(self) -> None:
        """Returns 400 when the account has no active roster character."""
        no_char_user = AccountFactory(username="no_char_rs_claim")
        self.client.force_authenticate(user=no_char_user)
        response = self.client.post(f"/api/progression/random-scenes/{self.target.pk}/claim/")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == "No active character to act as."


class RerollRandomSceneTests(RandomSceneViewTestCase):
    """Tests for POST /api/progression/random-scenes/<id>/reroll/."""

    def test_reroll_other_users_target_returns_404(self) -> None:
        """Cannot reroll another user's target."""
        other_user = AccountFactory(username="rs_other_reroll")
        other_persona, _other_entry, _ = _make_active_character()
        other_target = RandomSceneTarget.objects.create(
            account=other_user,
            target_persona=other_persona,
            game_week=self.game_week,
            slot_number=1,
            first_time=False,
        )
        _flush_caches()
        response = self.client.post(f"/api/progression/random-scenes/{other_target.pk}/reroll/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_reroll_unauthenticated_returns_403(self) -> None:
        """Unauthenticated requests are denied."""
        self.client.force_authenticate(user=None)
        response = self.client.post(f"/api/progression/random-scenes/{self.target.pk}/reroll/")
        assert response.status_code == status.HTTP_403_FORBIDDEN
