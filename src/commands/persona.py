"""Persona telnet command: list, create, describe and switch faces (#1347, #1127).

The command declares where each action's inputs sit in the line and the shared parser reads it.
Bare ``persona`` lists the caller's faces, ``persona create <name>`` mints a durable one,
``persona mask <name>`` a temporary one worn at once, ``persona profile <name>`` shows or
authors a cover identity's bio, and ``persona <name>`` switches the worn face. Every verb
dispatches through ``dispatch_player_action``, the seam the web ``PersonaViewSet`` uses.
"""

from __future__ import annotations

from actions.definitions.personas import (
    CreateMaskAction,
    CreatePersonaAction,
    ListPersonasAction,
    PersonaProfileAction,
    SetActivePersonaAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdPersona(ArxCommand):
    """List, create, or switch your faces.

    Typed alone it lists your personas and marks the active one. `create` makes a new
    established (durable) identity, `mask` a temporary anonymous mask you wear at once,
    `profile` views or authors a cover identity's own (fabricated) bio, and a name alone
    switches your active face to that persona.
    """

    key = "persona"
    aliases = []
    locks = "cmd:all()"
    forms = (
        Form("", ListPersonasAction),
        Form("", ListPersonasAction, sub_verb="list"),
        Form("<name>", CreatePersonaAction, sub_verb="create"),
        Form("<name>", CreateMaskAction, sub_verb="mask"),
        Form(
            "<persona> [concept=<concept>] [quote=<quote>] [background=<background>]",
            PersonaProfileAction,
            sub_verb="profile",
        ),
        Form("<persona>", SetActivePersonaAction),
    )
