"""Telnet face of IC missives (#3289): the line's layout only, every rule lives in the actions."""

from __future__ import annotations

from actions.definitions.missives import (
    AcceptMissiveAction,
    ListMissivesAction,
    ReadMissiveAction,
    RefuseMissiveAction,
    ReplyMissiveAction,
    SendMissiveAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_LETTER = "[coin=<coin_amount>] [item=<items>] [body=<body>]"


class CmdMissive(ArxCommand):
    """Write, read and answer missives: letters carried to another persona.

    Typed alone it lists your missives, newest first. A missive goes out under the face you
    are wearing, and a reply under the face the letter was written to. A * marks one you have
    not read. Coin is written as for give, e.g. coin=5s or coin=3g 2s, and several items are
    separated by commas.
    """

    key = "missive"
    locks = "cmd:all()"
    help_category = "Social"
    forms = (
        Form("", ListMissivesAction),
        Form("", ListMissivesAction, sub_verb="list"),
        Form("<missive>", ReadMissiveAction, sub_verb="read"),
        Form(f"<recipient> {_LETTER}", SendMissiveAction, sub_verb="send"),
        Form(f"<missive> {_LETTER}", ReplyMissiveAction, sub_verb="reply"),
        Form("<missive>", AcceptMissiveAction, sub_verb="accept"),
        Form("<missive>", RefuseMissiveAction, sub_verb="refuse"),
    )
