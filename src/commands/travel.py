"""Telnet `travel` command (#2163): TravelToPersonAction and StopTravelAction."""

from actions.definitions.movement import StopTravelAction, TravelToPersonAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdTravel(ArxCommand):
    """Auto-walk to a character's location, or stop an in-progress walk."""

    key = "travel"
    locks = "cmd:all()"
    action = TravelToPersonAction()
    forms = (
        Form("stop", StopTravelAction),
        Form("<person>", TravelToPersonAction),
    )
