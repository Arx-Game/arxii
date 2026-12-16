"""Staff ``@reboot``: stop and restart both Evennia daemons (#4001)."""

from typing import ClassVar

from actions.definitions.account_commands import RebootAction
from commands.account.base import AccountFormCommand
from commands.syntax.forms import Form


class CmdReboot(AccountFormCommand):
    """
    Restart the whole game: both the Server and the Portal.

    Everyone is told, both daemons stop, and the box's watchdog starts the
    game again within about a minute. Use this when the Portal has to reload
    its code or the whole process needs a clean start.

    This is not @reload, which restarts only the Server and keeps players
    connected (Evennia's @restart is an alias of @reload). It is not
    @shutdown either: @shutdown stops the game and leaves it down, on
    purpose, for work that needs the game off.
    """

    key = "@reboot"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:perm(reboot) or perm(Developer)"
    help_category = "System"
    forms = (Form("", RebootAction),)
