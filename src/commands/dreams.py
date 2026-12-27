"""Telnet face of the sleep action (#2290).

Thin command: its one form takes no input and reaches the REGISTRY ``SleepAction`` through
the dispatcher, so a player can voluntarily sleep to enter the dream realm.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.dreams import SleepAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSleep(ArxCommand):
    """Sleep. The first sleep of an in-character day wipes your fatigue.

    Sleeping in a fight wipes nothing, and neither does a second sleep on the
    same in-character day. While asleep, you see the dream world
    only if a condition has opened it to you. Type 'wake' to return to the waking world.
    You cannot wake while you are in a fight or an event inside the dream.
    """

    key = "sleep"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    action = SleepAction()
    forms = (Form("", SleepAction),)
