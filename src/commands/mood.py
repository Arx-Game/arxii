"""Telnet face of what a character feels (#2994, #5614).

A thin `ArxCommand` shell over the actions in `actions/definitions/mood.py`. `feel` is
INTERNAL and SILENT (see `SetMoodAction`'s docstring). Reading another's mood is a study:
`sense <name>` is an alias of `study <name> for mood` (`commands/study.py`, #5423).
"""

from __future__ import annotations

from actions.definitions.mood import ClearMoodAction, ListFeelingsAction, SetMoodAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdFeel(ArxCommand):
    """Say what your character feels.

    A feeling with no reason is free. A feeling with a reason has depth: it kindles its
    resonance and costs fatigue for each level. Depth is 1 unless you give a number, and saying
    the feeling again adds to it. You can carry several feelings at once, and together they are
    your mood.

    With no mood, the command lists what you feel. "clear" drops the feelings that have no
    depth. The calm command lowers a feeling that has depth. A feeling needs a scene, and every
    feeling ends when the scene ends.

    Nothing is shown to the room. Another character learns your mood only by studying you.
    """

    key = "feel"
    locks = "cmd:all()"
    action = SetMoodAction()
    forms = (
        Form("", ListFeelingsAction),
        Form("", ClearMoodAction, sub_verb="clear"),
        # Shortest first: when the word is not on the list, the refusal comes from the last
        # form whose words matched, and that form is the one that split the word from the
        # rest, so the line quotes the word alone.
        Form("<mood>", SetMoodAction),
        Form("<mood> because <reason>", SetMoodAction),
        Form("<mood> depth <depth> because <reason>", SetMoodAction),
    )
