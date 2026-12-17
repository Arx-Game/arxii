"""Telnet ``functionary`` command (#1766) — list, place, or remove room functionaries.

A Functionary is a non-piloted class-1 NPC that anchors a room's gameplay loops (you
``hire`` it to reach its services). Listing is open; placing/removing is staff-only. Thin
over ``actions.definitions.functionaries``, which calls ``world.npc_services.functionaries``.
"""

from __future__ import annotations

from actions.definitions.functionaries import (
    ListFunctionariesAction,
    PlaceFunctionaryAction,
    RemoveFunctionaryAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdFunctionary(ArxCommand):
    """List, place, or remove the Functionaries standing in your current room (#1766).

    A Functionary is a non-piloted NPC that anchors a room's gameplay loops; ``hire`` it to
    reach its services. ``<role>`` is an ``NPCRole`` name or id; the optional ``=<name>``
    gives the placement its own display name (e.g. 'Old Marta' for a Barkeep role). Placing
    and removing are for staff.
    """

    key = "functionary"
    locks = "cmd:all()"
    help_category = "Building"
    action = ListFunctionariesAction()
    forms = (
        Form("", ListFunctionariesAction),
        Form("", ListFunctionariesAction, sub_verb="list"),
        Form("<role>=<name>", PlaceFunctionaryAction, sub_verb="place"),
        Form("<role>", PlaceFunctionaryAction, sub_verb="place"),
        Form("<role>", RemoveFunctionaryAction, sub_verb="remove"),
    )
