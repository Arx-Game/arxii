"""A player who gets an item from a GM is told."""

from unittest.mock import patch

from django.test import TestCase, tag
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.items.factories import ItemTemplateFactory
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

    @tag("regression")
    def test_the_receiver_reads_that_an_item_arrived(self) -> None:
        """Regression for #5995. The receiver was not told."""
        with patch.object(self.receiver, "msg") as heard:
            self.gm.execute_cmd("gm grant item Alice=Silver Ring")

        heard.assert_any_call(("You have a new item: Silver Ring.", {"type": "item"}))
