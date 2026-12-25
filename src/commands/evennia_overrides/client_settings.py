"""``nick`` and ``option``: a player's own settings for the line they type and the screen they read.

Both are Evennia's commands. What a nick may be is decided in ``evennia_extensions.nicks`` and
the range of a screen size in ``server.conf.screen_size`` (#5699).
"""

from __future__ import annotations

from evennia.commands.default.account import CmdOption as EvenniaCmdOption
from evennia.commands.default.general import CmdNick as EvenniaCmdNick

from evennia_extensions.nicks import NickRefused
from server.conf.screen_size import size_in_range


class CmdNick(EvenniaCmdNick):  # noqa: COMMAND_FORMS - Evennia's command with no Arx action; it keeps Evennia's = grammar, where \= is a typed equals sign
    __doc__ = EvenniaCmdNick.__doc__

    def func(self) -> None:
        """Run Evennia's command, and tell the player when a nick is past a limit."""
        try:
            super().func()
        except NickRefused as refused:
            self.msg((refused.user_message, {"type": "error"}))


class CmdOption(EvenniaCmdOption):  # noqa: COMMAND_FORMS - Evennia's command with no Arx action; it keeps Evennia's name = value grammar
    __doc__ = EvenniaCmdOption.__doc__

    def parse(self) -> None:
        """Move a typed screen size into range, so the reply names the size that was set."""
        super().parse()
        if self.lhs and self.rhs:
            self.rhs = str(size_in_range(self.lhs.strip(), self.rhs))
