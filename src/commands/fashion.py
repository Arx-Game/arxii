"""Telnet fashion commands: thin shells over fashion Actions (#1340).

CmdJudgePresentation: ``showcase judge <presentation>``

Delegates entirely to ``JudgePresentationAction``: no business logic here.
"""

from __future__ import annotations

from actions.definitions.fashion import JudgePresentationAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdJudgePresentation(ArxCommand):
    """Endorse a fashion presentation at an event.

    Judges (endorses) the given fashion presentation. You must not be the
    presenter or share an account with the presenter. Each judge may
    endorse a given presentation only once.
    """

    key = "showcase judge"
    locks = "cmd:all()"
    action = JudgePresentationAction()
    forms = (Form("<presentation>", JudgePresentationAction),)
