"""Telnet `directions` command (#6062): the way to a public place, a step at a time."""

from actions.definitions.directions import DirectionsAction, StopDirectionsAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdDirections(ArxCommand):
    """Show the way to a public place, or to someone listed by 'where'.

    Each room you enter then names the next exit, until you arrive or stop. If you take a
    wrong turn, you are shown the way from there. To see the next exit again, type
    'directions' by itself.
    """

    key = "directions"
    locks = "cmd:all()"
    action = DirectionsAction()
    forms = (
        Form("", DirectionsAction),
        Form("stop", StopDirectionsAction),
        Form("<place>", DirectionsAction),
    )
