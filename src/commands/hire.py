"""Telnet face of the NPC-service hire/commission loop (#1493).

Thin command: reads the line through forms and runs the matching registry action, so telnet
players reach the same seam as the web. The open conversation lives on the character's ``ndb``,
which the actions keep.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.npc_services import (
    AcceptSummonsAction,
    DeclineSummonsAction,
    EndNPCInteractionAction,
    HireStatusAction,
    ResolveNPCOfferAction,
    StartNPCInteractionAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdHire(ArxCommand):
    """Hire or commission services from an NPC.

    `hire` shows the current interaction and its offers. `hire <role> [as <npc>]` starts an
    interaction with that NPC role. `hire offer <offer>` resolves an available offer, and a
    risky job needs `hire/acknowledge_risk offer <offer>`. `hire end` ends the interaction.
    `hire accept <summons>` and `hire decline <summons>` answer a summons directed at you; a
    risky one is accepted with `hire/confirm accept <summons>`.

    The optional `as <npc>` clause selects a named Persona for class-2+ NPCs.

    ``hire`` is intentionally a single-word, domain-specific key - the verb only
    makes sense for NPC-service transactions and mirrors other economy/action verbs
    such as ``cast`` / ``clash`` / ``flee``. Namespacing it behind ``npc`` would add
    friction without reducing collision risk.
    """

    key = "hire"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    action = HireStatusAction()
    forms = (
        Form("", HireStatusAction),
        Form("", EndNPCInteractionAction, sub_verb="end"),
        Form("<offer>", ResolveNPCOfferAction, sub_verb="offer"),
        Form("<summons>", AcceptSummonsAction, sub_verb="accept"),
        Form("<summons>", DeclineSummonsAction, sub_verb="decline"),
        Form("<role> as <npc>", StartNPCInteractionAction),
        Form("<role>", StartNPCInteractionAction),
    )
