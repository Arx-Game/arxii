"""Telnet ``market`` command family (#2066).

The line is read through forms and runs the matching REGISTRY action, the same seam the web
market center uses. No business logic in the command.
"""

from __future__ import annotations

from actions.definitions.market import (
    BuyStockAction,
    BuyWareAction,
    FinishWareAction,
    ListMarketAction,
    ListWareAction,
    SellToFenceAction,
    ServiceCraftAction,
    SetServiceOfferAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdMarket(ArxCommand):
    """Trade in the market square: stock, unfinished wares, crafting services.

    `market` lists the stalls and listings in your square. `market/buy <listing>` buys NPC
    stock, and `market/buyware <listing>` buys an unfinished PC ware. A listing, stall or item
    is found by its number or its name.

    `market/list <stall>=<item> price=<coppers>` lists your unfinished craftwork.
    `market/finish <pass> name=<name> description=<description>` finishes a purchased ware.
    `market/offer <recipe kind>=<fee>` sets your service offer here.
    `market/commission <offer>=<item> target=<facet or style>` crafts through a service;
    `name=`, `description=` and `for=<made for>` are optional.
    `market/fence <item>` sells a held item to a fence.
    """

    key = "market"
    takes_switches = True
    locks = "cmd:all()"
    help_category = "Economy"
    action = ListMarketAction()
    forms = (
        Form("", ListMarketAction),
        Form("<listing>", BuyStockAction, sub_verb="buy"),
        Form("<listing>", BuyWareAction, sub_verb="buyware"),
        Form("<stall>=<item>", ListWareAction, sub_verb="list"),
        Form(
            "<finishing_pass> [name=<name>] [description=<description>]",
            FinishWareAction,
            sub_verb="finish",
        ),
        Form("<recipe_kind>=<fee>", SetServiceOfferAction, sub_verb="offer"),
        Form(
            "<offer>=<item> [target=<target>] [name=<name>] [description=<description>]"
            " [for=<made_for>]",
            ServiceCraftAction,
            sub_verb="commission",
        ),
        Form("<item>", SellToFenceAction, sub_verb="fence"),
    )
