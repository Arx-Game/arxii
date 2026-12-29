"""OOC friends-list API (#1727)."""

from django.urls import reverse
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from web.api.test_helpers import ApiClientMixin
from world.roster.factories import PlayerDataFactory, RosterTenureFactory
from world.scenes.friend_services import add_friend
from world.scenes.models import Block, Friendship


class FriendApiTests(ApiClientMixin, APITestCase):
    def setUp(self) -> None:
        self.account = AccountFactory()
        self.player = PlayerDataFactory(account=self.account)
        self.my_tenure = RosterTenureFactory(player_data=self.player)
        self.target_tenure = RosterTenureFactory()
        # The friending character is who the request acts as, never a request field.
        self.client = self.api_as(self.my_tenure.roster_entry.character_sheet.character)

    def test_create_lists_and_delete(self) -> None:
        # Add.
        res = self.client.post(
            reverse("friend-list"),
            {"friend": self.target_tenure.roster_entry.pk},
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        friendship = Friendship.objects.get(friender_tenure=self.my_tenure)

        # List (only mine).
        rows = self.client.get(reverse("friend-list")).data["results"]
        self.assertEqual(len(rows), 1)

        # Remove.
        res = self.client.delete(reverse("friend-detail", args=[friendship.pk]))
        self.assertIn(res.status_code, (200, 204))
        self.assertFalse(Friendship.objects.exists())

    def test_cannot_friend_as_someone_elses_character(self) -> None:
        other_tenure = RosterTenureFactory()  # not owned by self.account
        self.client.credentials(
            HTTP_X_CHARACTER_ID=str(other_tenure.roster_entry.character_sheet_id)
        )
        res = self.client.post(
            reverse("friend-list"),
            {"friend": self.target_tenure.roster_entry.pk},
            format="json",
        )
        self.assertEqual(res.status_code, 403)
        self.assertFalse(Friendship.objects.exists())

    def test_list_excludes_other_players_friendships(self) -> None:
        # Another player's friendship must not appear in my list.
        other_player = PlayerDataFactory(account=AccountFactory())
        other_friender = RosterTenureFactory(player_data=other_player)
        add_friend(friender_tenure=other_friender, friend_tenure=self.target_tenure)
        self.assertEqual(self.client.get(reverse("friend-list")).data["results"], [])

    def test_blocked_pair_rejected_with_a_neutral_failure(self) -> None:
        """#2996 Decision 2 — a block prevents the add, both single and all_characters paths."""
        target_player = self.target_tenure.player_data
        Block.objects.create(
            owner=self.player,
            blocked_player=target_player,
            blocked_persona=self.target_tenure.roster_entry.character_sheet.primary_persona,
            account_level=True,
        )

        res = self.client.post(
            reverse("friend-list"),
            {"friend": self.target_tenure.roster_entry.pk},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertFalse(Friendship.objects.exists())

    def test_blocked_pair_rejected_on_the_all_characters_path(self) -> None:
        target_player = self.target_tenure.player_data
        Block.objects.create(
            owner=self.player,
            blocked_player=target_player,
            blocked_persona=self.target_tenure.roster_entry.character_sheet.primary_persona,
            account_level=True,
        )

        res = self.client.post(
            reverse("friend-list"),
            {"friend": self.target_tenure.roster_entry.pk, "all_characters": True},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertFalse(Friendship.objects.exists())
