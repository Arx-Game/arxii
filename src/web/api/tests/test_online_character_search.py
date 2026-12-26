"""Tests for OnlineCharacterSearchAPIView (GET /api/characters/online/).

Regression for #5363: a logged-in player's request to the online character list
answered 500, because the view asked RosterEntry for a ``character`` field it does
not have. Regression for #5692: the list did not use the presence rules ``who`` uses.
These tests call the endpoint as a logged-in account, with the game sessions the
Server would hold.
"""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, tag
from django.utils import timezone

from evennia_extensions.factories import AccountFactory, CharacterFactory
from evennia_extensions.models import PlayerAllowList, PlayerData
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
    TenureDisplaySettingsFactory,
)


class OnlineCharacterSearchTests(TestCase):
    """The online list names the faces ``who`` names, for the same viewer."""

    URL = "/api/characters/online/"

    def setUp(self) -> None:
        # ObjectDB rows are identity-mapped and cannot be deep-copied by setUpTestData,
        # so the characters and accounts are created per test here.
        self.account = AccountFactory(username="online-search-player")
        self.player_data = PlayerDataFactory(account=self.account)
        self.bob = self._character("Bob", self.player_data)
        self.viewer = AccountFactory(username="online-search-viewer")
        self.playing = [self.bob]

    def _character(self, name: str, player_data: PlayerData, *, quiet: bool = False):
        character = CharacterFactory(db_key=name)
        entry = RosterEntryFactory(character_sheet__character=character)
        tenure = RosterTenureFactory(roster_entry=entry, player_data=player_data)
        TenureDisplaySettingsFactory(tenure=tenure, appear_offline=quiet)
        return character

    def _online(self, search: str = "", *, viewer=None) -> list[str]:
        """The names the list gives while ``self.playing`` are in the game."""
        self.client.force_login(viewer or self.viewer)
        sessions = [
            SimpleNamespace(puppet=character, cmd_last_visible=None) for character in self.playing
        ]
        with patch("evennia.SESSION_HANDLER") as handler:
            handler.get_sessions.return_value = sessions
            response = self.client.get(self.URL, {"search": search})
        self.assertEqual(response.status_code, 200)
        rows = response.json()
        self.assertEqual([row["value"] for row in rows], [row["label"] for row in rows])
        return [row["value"] for row in rows]

    @tag("regression")
    def test_a_character_in_the_game_is_listed(self) -> None:
        """Regression for #5363."""
        self.assertEqual(self._online(), ["Bob"])

    @tag("regression")
    def test_search_term_narrows_the_online_characters(self) -> None:
        """Regression for #5363."""
        self.assertEqual(self._online("bo"), ["Bob"])
        self.assertEqual(self._online("Zed"), [])

    @tag("regression")
    def test_a_character_whose_tenure_ended_is_not_listed(self) -> None:
        """Regression for #5363. A connected player's ended tenure still listed its character."""
        RosterTenureFactory(
            roster_entry__character_sheet__character=CharacterFactory(db_key="Oldname"),
            player_data=self.player_data,
            end_date=timezone.now() - timedelta(days=1),
        )
        self.assertEqual(self._online(), ["Bob"])

    @tag("regression")
    def test_a_player_in_the_game_is_listed_only_as_who_they_are_playing(self) -> None:
        """Regression for #5692. The list names only the character being played."""
        self._character("Bertram", self.player_data)
        self.account.is_connected = True
        self.account.save()
        self.assertEqual(self._online(), ["Bob"])

    @tag("regression")
    def test_quiet_mode_is_honored(self) -> None:
        """Regression for #5692. Only the player and their allowlist see a quiet character."""
        quiet = self._character("Quill", self.player_data, quiet=True)
        self.playing = [self.bob, quiet]
        self.account.is_connected = True
        self.account.save()
        self.assertEqual(self._online(), ["Bob"])
        self.assertEqual(self._online(viewer=self.account), ["Bob", "Quill"])

        friend = PlayerDataFactory()
        PlayerAllowList.objects.create(owner=self.player_data, allowed_player=friend)
        self.assertEqual(self._online(viewer=friend.account), ["Bob", "Quill"])

    @tag("regression")
    def test_a_concealed_character_is_left_out(self) -> None:
        """Regression for #5692. ``who`` leaves out a character concealed by a condition."""
        self.account.is_connected = True
        self.account.save()
        ConditionInstanceFactory(
            target=self.bob,
            condition=ConditionTemplateFactory(
                category=ConditionCategoryFactory(conceals_from_perception=True)
            ),
        )
        self.assertEqual(self._online(), [])
