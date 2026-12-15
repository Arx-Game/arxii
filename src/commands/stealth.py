"""Telnet face of the mundane-stealth stance (#3288): ``sneak`` and ``unsneak``.

Thin over ``SneakAction``, ``UnsneakAction`` and ``RevealToAction``
(``actions/definitions/stealth.py``), the same seam the web action dispatch uses. Distinct
from ``hide``: ``offline`` is OOC presence privacy, ``sneak`` is IC concealment with
mandatory OOC presence disclosure. No business logic in the command.
"""

from __future__ import annotations

from actions.definitions.stealth import RevealToAction, SneakAction, UnsneakAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSneak(ArxCommand):
    """Slip into the shadows, or step back out of them.

    While sneaking, other characters can't see you, but everyone in the room
    always knows an unseen presence is there, and your arrival in each new room
    is announced anonymously. One attempt per room: fail, and you must move on
    before trying again. Guards contest your stealth when you enter their turf.

    You can let an ally see you. They stay able to see you until your hiding ends.
    """

    key = "sneak"
    locks = "cmd:all()"
    help_category = "General"
    action = SneakAction()
    forms = (
        Form("", SneakAction),
        Form("<target>", RevealToAction, sub_verb="reveal"),
    )


class CmdUnsneak(ArxCommand):
    """Step out of the shadows, revealing yourself to the room."""

    key = "unsneak"
    locks = "cmd:all()"
    help_category = "General"
    action = UnsneakAction()
    forms = (Form("", UnsneakAction),)
