"""Telnet ``sheet`` typed out of character shows the selected character (#5288)."""

from unittest.mock import MagicMock

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.stories.tests.played_by import play_as


def _type_sheet(account) -> str:
    """Type ``sheet`` at the account through the command handler; return what it was told.

    The journey harness is Postgres-only, so this keeps to ``execute_cmd`` on the SQLite tier.
    """
    account.msg = MagicMock()
    try:
        account.execute_cmd("sheet")
        return "\n".join(str(call.args[0]) for call in account.msg.call_args_list if call.args)
    finally:
        del account.msg


class SheetOutOfCharacterTests(TestCase):
    @tag("regression")
    def test_sheet_with_nobody_puppeted_shows_the_selected_character(self) -> None:
        """Regression for #5288. The account plays two characters and has neither puppeted.

        ``sheet`` out of character read ``account.puppet`` (a list under multisession mode)
        and fell back to the first of the account's characters, whichever was selected.
        """
        account = AccountFactory()
        selected = CharacterSheetFactory(character__db_key="Selected Hero")
        other = CharacterSheetFactory(character__db_key="Other Hero")
        play_as(account, selected, select=True)
        play_as(account, other)

        told = _type_sheet(account)

        self.assertIn("Selected Hero", told)
        self.assertNotIn("Other Hero", told)

    @tag("regression")
    def test_sheet_with_no_selected_character_says_so(self) -> None:
        """Regression for #5288. With no selection ``sheet`` showed the first character."""
        account = AccountFactory()
        play_as(account, CharacterSheetFactory())

        self.assertIn("don't have any characters", _type_sheet(account))

    @tag("regression")
    def test_a_sheet_section_out_of_character_reads_the_selected_character(self) -> None:
        """Regression for #5288. ``sheet/<section>`` read ``caller.puppet.sheet_data``; out of
        character ``puppet`` is a list under multisession mode, so every section refused."""
        account = AccountFactory()
        play_as(account, CharacterSheetFactory(), select=True)

        account.msg = MagicMock()
        try:
            account.execute_cmd("sheet/secrets")
            told = "\n".join(str(call.args[0]) for call in account.msg.call_args_list if call.args)
        finally:
            del account.msg

        self.assertNotIn("no active character", told)
