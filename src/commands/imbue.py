"""Telnet ``thread imbue`` command — finisher for the Rite of Imbuing ceremony.

Reads its line through its form; the rules live in ``ImbueAction``.
"""

from __future__ import annotations

from actions.definitions.imbue import ImbueAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdImbue(ArxCommand):
    """Advance a thread's level by spending resonance (finisher for Rite of Imbuing).

    Must have performed ``ritual Rite of Imbuing`` first.

    A thread is named by its own name or its anchor's (a Gift thread by the Gift's name), or by
    its number; ``threads`` lists the names. ``resonance=`` names the resonance that pays; left
    out, the thread's leading resonance pays (#5123). It must be one you hold.

    Example:
        ``thread imbue thread=Ember of Endurance amount=5 resonance=Domination``
    """

    key = "thread imbue"
    locks = "cmd:all()"
    action = ImbueAction()
    forms = (Form("[thread=<thread>] [resonance=<resonance>]", ImbueAction),)
