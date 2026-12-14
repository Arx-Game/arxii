"""Telnet face of the mundane-stealth stance (#3288): ``sneak`` / ``unsneak``.

Thin over ``SneakAction``/``UnsneakAction`` (``actions/definitions/stealth.py``) —
the same seam the web action dispatch uses. Mirrors ``CmdHide``'s verb-branch
shape (``commands/presence.py``); distinct from it entirely: ``offline`` is OOC
presence privacy, ``sneak`` is IC concealment with mandatory OOC presence
disclosure. No business logic in the command.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.stealth import RevealToAction, SneakAction, UnsneakAction
from commands.command import ArxCommand

# The command verb that drops the stance (vs. ``sneak`` which attempts it).
CMD_UNSNEAK = "unsneak"
# ``sneak/reveal <name>``: let one person here see you (#5534).
SWITCH_REVEAL = "reveal"


class CmdSneak(ArxCommand):
    """Slip into the shadows, or step back out of them.

    While sneaking, other characters can't see you — but everyone in the room
    always knows an unseen presence is there, and your arrival in each new room
    is announced anonymously. One attempt per room: fail, and you must move on
    before trying again. Guards contest your stealth when you enter their turf.

    You can let an ally see you. They stay able to see you until your hiding ends.

    Usage:
      sneak                - attempt to hide (one roll per room)
      sneak/reveal <name>  - let someone here see you
      unsneak              - step out of the shadows
    """

    key = "sneak"
    aliases: ClassVar[list[str]] = [CMD_UNSNEAK]
    locks = "cmd:all()"
    help_category = "General"
    action = None

    takes_switches: ClassVar[bool] = True

    def func(self) -> None:
        if SWITCH_REVEAL in self.switches:
            name = self.require_args("Let whom see you?")
            target = self.search_or_raise(name)
            result = RevealToAction().run(actor=self.caller, target=target)
        elif self.cmdstring == CMD_UNSNEAK:
            result = UnsneakAction().run(actor=self.caller)
        else:
            result = SneakAction().run(actor=self.caller)
        if result.message:
            self.msg(result.message)
