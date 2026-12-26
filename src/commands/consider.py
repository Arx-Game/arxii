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
    """Assess a foe's threat level relative to your own.

    Produces a narrative reading: banded prose, not raw numbers. The
    reading can be inaccurate on a failed PERCEPTION check: you get
    confidently wrong information, not silence. One reading per opponent
    per encounter (no re-rolls).
    """

    key = "consider"
    aliases = ["assess"]
    locks = "cmd:all()"
    help_category = "Combat"
    action = ConsiderAction()
    forms = (Form("<opponent>", ConsiderAction),)
