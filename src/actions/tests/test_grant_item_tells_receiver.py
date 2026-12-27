"""A player who gets an item from a GM is told."""

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from django.test import TestCase, tag
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.items.factories import ItemTemplateFactory
from world.narrative.services import deliver_queued_messages
from world.roster.factories import RosterEntryFactory, grant_test_tenure


class GrantItemTellsReceiverTests(TestCase):
    def setUp(self) -> None:
        flush_cache()
        room = RoomProfileFactory().objectdb
        self.gm = self._player("Gwen", room)
        GMProfileFactory(account=self.gm.active_account, level=GMLevel.JUNIOR)
        self.receiver = self._player("Alice", room)
        ItemTemplateFactory(name="Silver Ring")

    def _player(self, key: str, room):
        sheet = RosterEntryFactory(character_sheet__character__db_key=key).character_sheet
        account = AccountFactory()
        grant_test_tenure(sheet, account)
        sheet.character.db_account = account
        sheet.character.save(update_fields=["db_account"])
        sheet.character.move_to(room, quiet=True)
        return sheet.character

    @contextmanager
    def _receiver_is_playing(self) -> Iterator[MagicMock]:
        with (
            patch.object(self.receiver.sessions, "all", return_value=[MagicMock()]),
            patch.object(self.receiver, "msg") as heard,
        ):
            yield heard

    @tag("regression")
    def test_the_receiver_reads_that_an_item_arrived(self) -> None:
        """Regression for #5995. The receiver was not told."""
        with self._receiver_is_playing() as heard:
            self.gm.execute_cmd("gm grant item Alice=Silver Ring")

        [line, frame] = heard.call_args_list[0].args[0]
        self.assertIn("You have a new item: Silver Ring.", line)
        self.assertIs(frame["inventory_changed"], True)

    @tag("regression")
    def test_a_receiver_who_is_away_reads_it_at_the_next_login(self) -> None:
        """Regression for #5995. The line went out once, to nobody."""
        self.gm.execute_cmd("gm grant item Alice=Silver Ring")
        with self._receiver_is_playing() as heard:
            deliver_queued_messages(self.receiver.character_sheet)

        self.assertIn("You have a new item: Silver Ring.", str(heard.call_args_list))
