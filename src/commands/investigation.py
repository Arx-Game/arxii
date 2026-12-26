"""Telnet face of SearchAction + StartInvestigationAction (#1866, #1825).

Bare ``search`` stays the room search it always was. ``search start`` opens the
research-lab door into the clue loop (#1825): it lists your held RESEARCH-mode leads,
and ``search start <lead>`` opens the collaborative investigation project (a lead is named by
its number in that list or by its name), the same ``start_investigation`` action the web
dispatches. No business logic in the command.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.investigation import (
    ListResearchLeadsAction,
    SearchAction,
    StartInvestigationAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSearch(ArxCommand):
    """Search your current room for clues, or open an investigation.

    `investigate` is an alias for `search`. Bare `search` searches the room for hidden clues.
    `search start` lists the leads you could research at a lab, and `search start <lead>`
    opens an investigation project on that lead (needs a Lab).
    """

    key = "search"
    aliases: ClassVar[list[str]] = ["investigate"]
    locks = "cmd:all()"
    help_category = "General"
    action = SearchAction()
    forms = (
        Form("", SearchAction),
        Form("", ListResearchLeadsAction, sub_verb="start"),
        Form("<lead>", StartInvestigationAction, sub_verb="start"),
    )
