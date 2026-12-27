"""Telnet ``thread imbue`` command — finisher for the Rite of Imbuing ceremony.

Reads its line through its form; the rules live in ``ImbueAction``.
"""

from __future__ import annotations

from actions.definitions.imbue import ImbueAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdImbue(ArxCommand):
    """Spend resonance to raise a thread's level.

    You must first perform 'ritual Rite of Imbuing'. This command completes it.

    You can name a thread by its own name, by the name of what it is tied to (a Gift thread by
    the Gift's name) or by its number. 'threads' lists the names. 'resonance=' chooses the
    resonance that pays, and you must hold it. If you leave it out, the thread's main resonance
    pays.

    Example:
        thread imbue thread=Ember of Endurance amount=5 resonance=Domination
    """

    key = "thread imbue"
    locks = "cmd:all()"
    action = ImbueAction()
    forms = (Form("[thread=<thread>] [resonance=<resonance>]", ImbueAction),)
