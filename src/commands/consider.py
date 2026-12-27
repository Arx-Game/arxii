"""Telnet command for the narrative /consider threat readout (#2716).

``consider <opponent>`` is ``study <opponent> for threat``: its one form reaches
``ConsiderAction``, which reads the opponent with ``world.combat.consider.consider_opponent``,
the same service function the REST endpoint calls. No business logic in the command.
"""

from __future__ import annotations

from actions.definitions.consider import ConsiderAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdConsider(ArxCommand):
    """Judge how dangerous an opponent is compared with you.

    You get a description in words, without numbers. It depends on a Perception check, and if
    you fail it, what you learn may be wrong even though it sounds certain. You get one reading
    for each opponent in each encounter.
    """

    key = "consider"
    aliases = ["assess"]
    locks = "cmd:all()"
    help_category = "Combat"
    action = ConsiderAction()
    forms = (Form("<opponent>", ConsiderAction),)
