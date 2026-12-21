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
    """Add something your character feels for the current scene.

    A feeling can have magical significance if it has depth. A feeling with
    depth kindles the resonances that respond to it, and each level of depth
    costs fatigue.

    Give a reason to add the feeling at depth 1, or give a depth with the
    reason to start deeper. Feeling it again with a reason adds to its depth.
    A deeper feeling can kindle more strongly.

    Feelings with no depth can be cleared with 'feel clear'. Lowering a
    feeling with depth requires the 'calm' command.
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
