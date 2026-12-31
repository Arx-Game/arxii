"""Craft telnet command: the ``craft <subverb>`` namespace (#1866).

Routes ``facet``/``removefacet``/``style``/``quote``/``create``/``cut``/``set`` through the crafting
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
    SetGemAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdCraft(ArxCommand):
    """Add a facet or style to an item you are holding, or remove a facet.

    'craft create' makes a new item from a template. You can give it 'name=' and 'description=',
    and both may contain spaces and commas. 'for=' marks who the item is made for. 'from=' works
    an item you are holding into the new one. 'using=' picks the material. 'craft set' puts a
    gem into an item, and 'description=' says where it sits.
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
            " [for=<made_for>] [from=<worked_from>] [using=<material>]",
            CreateItemAction,
            sub_verb="create",
        ),
        Form("<item_instance>", CutGemAction, sub_verb="cut"),
        Form("<gem> into <item_instance> [description=<narration>]", SetGemAction, sub_verb="set"),
    )
