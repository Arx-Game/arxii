"""Craft telnet command: the ``craft <subverb>`` namespace (#1866).

Routes ``facet``/``removefacet``/``style``/``quote``/``create``/``cut`` through the crafting
Actions (``actions/definitions/crafting.py``), the same seam the web ItemFacetViewSet and
ItemStyleCraftViewSet use. No business logic here: each sub-verb is one form of the command.
"""

from __future__ import annotations

from actions.definitions.crafting import (
    AttachFacetAction,
    AttachStyleAction,
    CraftQuoteAction,
    CreateItemAction,
    CutGemAction,
    DetachFacetAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdCraft(ArxCommand):
    """Attach a facet or style to an item you're holding, or detach a facet.

    ``craft create`` makes a new piece from a template. Its name and description are typed
    ``name=`` and ``description=`` and run to the next ``name=`` word, so they may hold spaces
    and commas; ``for=`` marks the piece as made for someone, ``from=`` works an item you hold
    into it.
    """

    key = "craft"
    locks = "cmd:all()"
    forms = (
        Form("<facet> on <item_instance>", AttachFacetAction, sub_verb="facet"),
        Form("<item_facet>", DetachFacetAction, sub_verb="removefacet"),
        Form("<style> on <item_instance>", AttachStyleAction, sub_verb="style"),
        Form(
            "[facet=<facet>] [style=<style>] [item=<item_instance>]",
            CraftQuoteAction,
            sub_verb="quote",
        ),
        Form(
            "<output_template> [name=<custom_name>] [description=<custom_description>]"
            " [for=<made_for>] [from=<worked_from>]",
            CreateItemAction,
            sub_verb="create",
        ),
        Form("<item_instance>", CutGemAction, sub_verb="cut"),
    )
