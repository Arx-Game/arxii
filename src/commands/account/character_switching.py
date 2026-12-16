"""
Character switching commands for ArxII multisession account system.
"""

from typing import ClassVar

from actions.definitions.account_commands import CharacterListAction, PuppetCharacterAction
from commands.account.base import AccountFormCommand
from commands.syntax.forms import Form


class CmdIC(AccountFormCommand):
    """
    Switch to controlling a character.

    Switch the current session to control one of your available characters.
    You can have multiple sessions each controlling different characters.
    A name is the character's whole name, or the start of one.

    Examples:
        @ic Ariel
        ic Lysander
    """

    key = "@ic"
    aliases: ClassVar[list[str]] = ["ic"]
    locks = "cmd:all()"
    help_category = "Account"
    forms = (Form("<character>", PuppetCharacterAction),)


class CmdCharacters(AccountFormCommand):
    """
    List your available characters.

    Shows all characters you have access to play, along with their current
    status (whether they're being controlled in another session).
    """

    key = "@characters"
    aliases: ClassVar[list[str]] = ["chars", "characters"]
    locks = "cmd:all()"
    help_category = "Account"
    forms = (Form("", CharacterListAction),)
