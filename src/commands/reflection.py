"""Telnet reflections (#5124): ``reflect`` lists what you can reflect on, and the pose and
journal commands take the reflection with their text.

    pose/reflect <deed, resonance or mire:Sinner>:<choice>=<text>
    journal/reflect on=<deed, resonance or mire:Sinner> choice=<choice> title=<text> body=<text> ...

A deed is named by the number ``reflect`` shows beside it; the resonance that is unsettling
you is named by its name; the Mire you carry for a Sinner is named ``mire:`` and the Sinner's
name (``mire:Kalen``). A deed or a resonance takes ``embrace`` or ``disown``; the Mire takes
``absolve``, ``condemn`` or ``succumb``. No game logic lives here: the service resolves the
name and the action records the reflection.
"""

from __future__ import annotations

from actions.definitions.reflections import ListReflectablesAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdReflect(ArxCommand):
    """See what you can reflect on.

    Lists the resonance that is unsettling you (named by its name), each deed you have not
    reflected on yet (named by its number), and the Mire you carry for each Sinner (named
    ``mire:`` and the Sinner's name). Write the reflection with a pose or a journal entry:

        pose/reflect <deed number or resonance>:<embrace|disown>=<text>
        pose/reflect mire:<Sinner>:<absolve|condemn|succumb>=<text>
        journal/reflect on=<deed number or resonance> choice=<embrace|disown> title=<text>
            body=<text>
        journal/reflect on=mire:<Sinner> choice=<absolve|condemn|succumb> title=<text> body=<text>

    Posting records the reflection and changes nothing yet. The room sees only the pose.
    """

    key = "reflect"
    locks = "cmd:all()"
    help_category = "Magic"
    action = ListReflectablesAction()
    forms = (Form("", ListReflectablesAction),)
