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
    """Hire an NPC or order work from them.

    'hire' by itself shows your current conversation and what is on offer. 'hire <role>' starts
    a conversation with an NPC in that role, and you can add 'as <npc>' to choose a particular
    named one. 'hire offer <offer>' takes up an offer, and a risky job needs 'hire/confirm offer
    <offer>'. 'hire end' ends the conversation.

    'hire accept <summons>' and 'hire decline <summons>' answer a summons sent to you. To accept
    a risky one, type 'hire/confirm accept <summons>'.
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
