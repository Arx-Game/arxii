"""Telnet pact/betrothal namespace command (#2999), and pacts with beings (#4341).

The command declares where each action's inputs sit in the typed line and the shared parser
reads it; every sub-verb dispatches a thin action over ``world.societies.houses.pact_services``
and, for a character's own pacts with beings, ``world.pacts.services``. No business logic
here; authorization is re-checked in the services.
"""

from __future__ import annotations

from actions.definitions.divorce import InitiateDivorceAction
from actions.definitions.pacts import (
    BetrothAction,
    BreakVowAction,
    DissolveOrgPactAction,
    ListPactsAction,
    ProposeOrgPactAction,
    RatifyOrgPactAction,
    RenouncePactAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdPact(ArxCommand):
    """Your pacts with beings, diplomacy between organizations, and promised unions.

    Typed alone it lists your pacts with beings, then the pacts that stand. To propose, ratify
    or dissolve a pact for an organization you need a leadership rank in it. A betrothal gives
    part of the alliance, and the wedding ceremony completes it. Either spouse may divorce
    without the other's consent. Both lose prestige, and the one who asked for the divorce loses
    more.

    You accept a pact with a being when you close a pledge. If you renounce it, the pact ends,
    and its cost gets smaller each period until there is none.
    """

    key = "pact"
    locks = "cmd:all()"
    help_category = "Organizations"
    forms = (
        Form("", ListPactsAction),
        Form("", ListPactsAction, sub_verb="list"),
        Form("<being>", RenouncePactAction, sub_verb="renounce"),
        Form("<mine> to <theirs> [kind=<kind>]", ProposeOrgPactAction, sub_verb="propose"),
        Form("<pact>", RatifyOrgPactAction, sub_verb="ratify"),
        Form("<pact>", DissolveOrgPactAction, sub_verb="dissolve"),
        Form(
            "[a=<first>] [b=<second>] [senior=<senior>] [junior=<junior>]",
            BetrothAction,
            sub_verb="betroth",
        ),
        Form("<vow> [house=<house>]", BreakVowAction, sub_verb="breakvow"),
        Form("<union>", InitiateDivorceAction, sub_verb="divorce"),
    )
