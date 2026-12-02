"""View action tests for the covenant exit endpoints (leave + kick, #519).

Uses setUp (not setUpTestData) — see the pre-existing deepcopy issue with
Evennia DbHolder when SharedMemoryModel instances are stored on the class during
setUpTestData (mirrors test_engagement_views.py).
"""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework import status
from rest_framework.test import APIClient

from world.character_sheets.factories import CharacterSheetFactory
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantManagerRankFactory,
    CovenantRankFactory,
    CovenantRoleFactory,
)
from world.roster.services.selection import set_selected_entry
from world.stories.tests.played_by import play_as


def _make_user(username: str, *, is_staff: bool = False) -> object:
    # Must be the typeclassed Account (evennia.utils.create.create_account), not a
    # raw AccountDB row: request.user.cached_covenant_memberships (#3597) lives on
    # the Account typeclass, and every view in this suite reads it.
    from evennia_extensions.factories import AccountFactory

    return AccountFactory(username=username, email=f"{username}@test.com", is_staff=is_staff)


def _setup_user_with_sheet(user: object) -> object:
    """Create a CharacterSheet *user* plays and has selected as their acting character.

    Returns the CharacterSheet.
    """
    sheet = CharacterSheetFactory()
    play_as(user, sheet, select=True)
    return sheet


# ---------------------------------------------------------------------------
# leave action
# ---------------------------------------------------------------------------


class LeaveActionTests(TestCase):
    """Tests for the /character-roles/{id}/leave/ self-leave action."""

    def setUp(self) -> None:
        self.owner = _make_user("exit_leave_owner")
        self.other = _make_user("exit_leave_other")
        self.sheet = _setup_user_with_sheet(self.owner)
        self.other_sheet = _setup_user_with_sheet(self.other)

        # Three-member covenant (covenants never dissolve from attrition — #2992),
        # keeping the soft-end visible without dissolution side effects.
        self.cov = CovenantFactory(covenant_type=CovenantType.DURANCE)
        role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        self.membership = CharacterCovenantRoleFactory(
            character_sheet=self.sheet,
            covenant=self.cov,
            covenant_role=role,
        )
        CharacterCovenantRoleFactory(
            character_sheet=self.other_sheet,
            covenant=self.cov,
            covenant_role=role,
        )
        CharacterCovenantRoleFactory(
            character_sheet=CharacterSheetFactory(),
            covenant=self.cov,
            covenant_role=role,
        )

        self.owner_client = APIClient()
        self.owner_client.force_authenticate(user=self.owner)
        self.other_client = APIClient()
        self.other_client.force_authenticate(user=self.other)

    def test_leave_self_soft_ends_membership(self) -> None:
        """Leaving one's own membership returns 200 and soft-ends the row."""
        response = self.owner_client.post(
            f"/api/covenants/character-roles/{self.membership.pk}/leave/"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["is_active"])
        self.assertIsNotNone(response.data["left_at"])
        self.membership.refresh_from_db()
        self.assertIsNotNone(self.membership.left_at)

    def test_leave_someone_elses_membership_denied(self) -> None:
        """A user cannot leave a membership they do not play.

        The membership-scoped get_queryset hides it, so get_object() 404s before
        IsOwnMembership is consulted.
        """
        response = self.other_client.post(
            f"/api/covenants/character-roles/{self.membership.pk}/leave/"
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.membership.refresh_from_db()
        self.assertIsNone(self.membership.left_at)


# ---------------------------------------------------------------------------
# kick action
# ---------------------------------------------------------------------------


class KickActionTests(TestCase):
    """Tests for the /character-roles/{id}/kick/ leader-removes-member action.

    Uses rank-capability flags (can_kick=True on the top rank) instead of the
    removed is_leadership field. A tier-1 rank (can_kick=True) can kick tier-2
    members but not other tier-1 members (equal/higher rank → 400).
    """

    def setUp(self) -> None:
        self.leader_user = _make_user("exit_kick_leader")
        self.target_user = _make_user("exit_kick_target")
        self.nonleader_user = _make_user("exit_kick_nonleader")

        self.leader_sheet = _setup_user_with_sheet(self.leader_user)
        self.target_sheet = _setup_user_with_sheet(self.target_user)
        self.nonleader_sheet = _setup_user_with_sheet(self.nonleader_user)

        self.cov = CovenantFactory(covenant_type=CovenantType.DURANCE)
        self.role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)

        # Rank ladder: tier 1 (leader, can_kick) > tier 2 (member, no caps).
        self.leader_rank = CovenantManagerRankFactory(covenant=self.cov, tier=1)
        self.member_rank = CovenantRankFactory(
            covenant=self.cov, tier=2, can_kick=False, can_invite=False, can_manage_ranks=False
        )

        self.leader_membership = CharacterCovenantRoleFactory(
            character_sheet=self.leader_sheet,
            covenant=self.cov,
            covenant_role=self.role,
            rank=self.leader_rank,
        )
        self.target_membership = CharacterCovenantRoleFactory(
            character_sheet=self.target_sheet,
            covenant=self.cov,
            covenant_role=self.role,
            rank=self.member_rank,
        )
        self.nonleader_membership = CharacterCovenantRoleFactory(
            character_sheet=self.nonleader_sheet,
            covenant=self.cov,
            covenant_role=self.role,
            rank=self.member_rank,
        )

        self.leader_client = APIClient()
        self.leader_client.force_authenticate(user=self.leader_user)
        self.target_client = APIClient()
        self.target_client.force_authenticate(user=self.target_user)
        self.nonleader_client = APIClient()
        self.nonleader_client.force_authenticate(user=self.nonleader_user)

    def test_leader_kicks_nonleader_soft_ends_target(self) -> None:
        """A leader (can_kick, tier 1) removing a tier-2 member returns 200 and soft-ends."""
        response = self.leader_client.post(
            f"/api/covenants/character-roles/{self.target_membership.pk}/kick/"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["is_active"])
        self.target_membership.refresh_from_db()
        self.assertIsNotNone(self.target_membership.left_at)

    def test_nonleader_cannot_kick(self) -> None:
        """A member without can_kick rank is denied (403) and the target is untouched."""
        response = self.nonleader_client.post(
            f"/api/covenants/character-roles/{self.target_membership.pk}/kick/"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.target_membership.refresh_from_db()
        self.assertIsNone(self.target_membership.left_at)

    def test_leader_cannot_kick_equal_rank(self) -> None:
        """Kicking a member of equal rank (tier 1) is denied — service raises 400 with message."""
        second_leader_user = _make_user("exit_kick_leader2")
        second_leader_sheet = _setup_user_with_sheet(second_leader_user)
        second_leader_membership = CharacterCovenantRoleFactory(
            character_sheet=second_leader_sheet,
            covenant=self.cov,
            covenant_role=self.role,
            rank=self.leader_rank,
        )
        response = self.leader_client.post(
            f"/api/covenants/character-roles/{second_leader_membership.pk}/kick/"
        )
        # Equal rank tier: permission passes (requester is a kicker), but the service
        # raises CannotKickEqualOrHigherRankError → 400 with the specific user_message.
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("detail", response.data)
        self.assertEqual(response.data["detail"], "You can only remove members ranked below you.")
        second_leader_membership.refresh_from_db()
        self.assertIsNone(second_leader_membership.left_at)

    @tag("regression")
    def test_only_the_acting_character_holds_kick_authority(self) -> None:
        """Regression for #5288. The account's other character holds the kick rank, but
        the request acts as a second character with no kick rank, so the kick is refused.
        """
        alt_sheet = CharacterSheetFactory()
        alt_entry = play_as(self.nonleader_user, alt_sheet)
        CharacterCovenantRoleFactory(
            character_sheet=alt_sheet,
            covenant=self.cov,
            covenant_role=self.role,
            rank=self.leader_rank,
        )
        url = f"/api/covenants/character-roles/{self.target_membership.pk}/kick/"

        # The nonleader's selected character is the member with no kick rank.
        self.assertEqual(self.nonleader_client.post(url).status_code, status.HTTP_403_FORBIDDEN)

        # Selecting the character who holds the rank hands the authority over.
        set_selected_entry(self.nonleader_user.player_data, alt_entry)
        self.assertEqual(self.nonleader_client.post(url).status_code, status.HTTP_200_OK)

    def test_kick_nonexistent_target_404(self) -> None:
        """Kicking a nonexistent pk returns 404 (get_object_or_404)."""
        response = self.leader_client.post("/api/covenants/character-roles/999999/kick/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class LeaveLastManagerViewTests(TestCase):
    """The leave action returns 400 (not 500) when LastManagerRankError fires."""

    def setUp(self) -> None:
        self.manager_user = _make_user("leave_mgr_user")
        self.manager_sheet = _setup_user_with_sheet(self.manager_user)

        self.cov = CovenantFactory(covenant_type=CovenantType.DURANCE)
        self.role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)

        # Sole can_manage_ranks rank for the covenant.
        self.manager_rank = CovenantManagerRankFactory(covenant=self.cov, tier=1)
        self.non_manager_rank = CovenantRankFactory(
            covenant=self.cov,
            tier=2,
            can_kick=False,
            can_invite=False,
            can_manage_ranks=False,
        )

        # 3-member covenant so it survives a departure and the guard fires.
        self.sole_manager_membership = CharacterCovenantRoleFactory(
            character_sheet=self.manager_sheet,
            covenant=self.cov,
            covenant_role=self.role,
            rank=self.manager_rank,
        )
        CharacterCovenantRoleFactory(
            character_sheet=CharacterSheetFactory(),
            covenant=self.cov,
            covenant_role=self.role,
            rank=self.non_manager_rank,
        )
        CharacterCovenantRoleFactory(
            character_sheet=CharacterSheetFactory(),
            covenant=self.cov,
            covenant_role=self.role,
            rank=self.non_manager_rank,
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.manager_user)

    def test_leave_last_manager_returns_400_not_500(self) -> None:
        """Leaving as the sole manager when the covenant survives returns 400 with
        LastManagerRankError.user_message rather than a 500 server error."""
        from world.covenants.exceptions import LastManagerRankError

        response = self.client.post(
            f"/api/covenants/character-roles/{self.sole_manager_membership.pk}/leave/"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("detail", response.data)
        self.assertEqual(response.data["detail"], LastManagerRankError.user_message)
