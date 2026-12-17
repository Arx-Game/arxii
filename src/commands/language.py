"""Telnet face of the sticky-language switch + weekly language training (#2993).

Thin `ArxCommand` shells over `SetLanguageAction`/`TrainLanguageAction`
(`actions/definitions/language.py`): each reads its line through its forms, and no business
logic lives here.
"""

from __future__ import annotations

from actions.definitions.language import SetLanguageAction, TrainLanguageAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSpeak(ArxCommand):
    """Switch your sticky spoken language.

    Bare `speak` resets to the universal tongue. `speak <language>` speaks that language by
    default from now on; you must already know it.
    """

    key = "speak"
    locks = "cmd:all()"
    action = SetLanguageAction()
    forms = (
        Form("", SetLanguageAction),
        Form("<language>", SetLanguageAction),
    )


class CmdTrainLanguage(ArxCommand):
    """Invest a weekly session studying a language.

    A co-located, FLUENT teacher yields a bigger session than self-study.
    Only one session per language per game week.
    """

    key = "train language"
    locks = "cmd:all()"
    action = TrainLanguageAction()
    forms = (Form("<language>[=<teacher>]", TrainLanguageAction),)
