"""Telnet ``+grievance`` command (#1429).

The telnet face of the secret-victim grievance prompt: two thin actions over
``world.secrets.services.register_secret_grievance``. When a secret you're the wronged party to
becomes known to you, this is how you register your chosen response toward the perpetrator. The
web frontend offers the same choice; both converge on the one service.
"""

from __future__ import annotations

from actions.definitions.grievances import ListGrievancesAction, RegisterGrievanceAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGrievance(ArxCommand):
    """Register a grievance against someone whose secret wronged you.

    When a secret in which you are the wronged party comes to light, you decide how it lands on
    your regard for whoever's responsible, from a quiet hurt to an unforgivable betrayal. Typed
    alone it lists the secrets you may answer and the responses. Name the secret by its number
    and the response by its number or name.

    Examples:
      +grievance
      +grievance 7 = Furious Revelation
    """

    key = "+grievance"
    aliases = ["grievance"]
    locks = "cmd:all()"
    forms = (
        Form("", ListGrievancesAction),
        Form("<secret>=<response>", RegisterGrievanceAction),
    )
