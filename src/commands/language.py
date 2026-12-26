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
    """Choose the language you speak by default.

    'speak <language>' makes you speak that language from now on. You must already know it.
    'speak' by itself returns you to the universal tongue.
    """

    key = "speak"
    locks = "cmd:all()"
    action = SetLanguageAction()
    forms = (
        Form("", SetLanguageAction),
        Form("<language>", SetLanguageAction),
    )


class CmdTrainLanguage(ArxCommand):
    """Spend one session this week studying a language.

    You learn more with a fluent teacher in the same room than on your own. You get one session
    for each language each game week.
    """

    key = "train language"
    locks = "cmd:all()"
    action = TrainLanguageAction()
    forms = (Form("<language>[=<teacher>]", TrainLanguageAction),)
