"""Telnet face of the turf war (#2862 gap close).

``start_gang_turf`` shipped with no telnet, no REST, and no frontend, so the opening move of
the whole turf war was reachable only through the generic dispatch seam. This is the missing
surface, plus the read that makes the system legible from inside the fiction: standing on a
corner should tell you whose corner it is. The line is read through forms; the read and the
push are ``ListTurfAction`` and ``StartGangTurfAction``.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.turf import ListTurfAction, StartGangTurfAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdTurf(ArxCommand):
    """See who runs this neighborhood, or push your crew's claim on it.

    A push opens a turf project against the neighborhood you are standing
    in; feed it (and run turf jobs) and the corners change hands. Pushing
    against a crew that already holds ground will be noticed by them.
    """

    key = "turf"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    action = ListTurfAction()
    forms = (
        Form("", ListTurfAction),
        Form("<crew>", StartGangTurfAction, sub_verb="push"),
    )
