"""Telnet face of the sticky declared-mood switch (#2994).

A thin `ArxCommand` shell over `SetMoodAction` (`actions/definitions/mood.py`). `feel` is
INTERNAL and SILENT (see `SetMoodAction`'s docstring). Reading another's mood is a study:
`sense <name>` is an alias of `study <name> for mood` (`commands/study.py`, #5423).
"""

from __future__ import annotations

from actions.definitions.mood import SetMoodAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdFeel(ArxCommand):
    """Declare (or clear) your internal mood.

    Silent and internal -- nothing is shown to the room. Others learn your mood
    only if they can read it via an earned empathy sense.
    """

    key = "feel"
    locks = "cmd:all()"
    action = SetMoodAction()
    forms = (
        Form("", SetMoodAction),
        Form("<mood>", SetMoodAction),
    )
