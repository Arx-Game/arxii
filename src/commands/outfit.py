"""Outfit telnet command: the ``outfit <subverb>`` namespace (#1866).

Routes save/rename/delete/addslot/removeslot through the outfit CRUD Actions, and
wear/undress/present through ApplyOutfitAction/UndressAction/PresentOutfitAction, the same
Actions the web ViewSets dispatch through. Each sub-verb is one form of the command.
"""

from __future__ import annotations

from actions.definitions.fashion import PresentOutfitAction
from actions.definitions.outfits import (
    AddOutfitSlotAction,
    ApplyOutfitAction,
    DeleteOutfitAction,
    ListOutfitsAction,
    RemoveOutfitSlotAction,
    RenameOutfitAction,
    SaveOutfitAction,
    UndressAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdOutfit(ArxCommand):
    """Manage saved outfits: save, rename, delete, edit slots, wear, present."""

    key = "outfit"
    locks = "cmd:all()"
    action = ListOutfitsAction()
    forms = (
        Form("", ListOutfitsAction, sub_verb="list"),
        Form("", ListOutfitsAction),
        Form("<wardrobe> as <name>", SaveOutfitAction, sub_verb="save"),
        Form("<outfit>=<name>", RenameOutfitAction, sub_verb="rename"),
        Form("<outfit>", DeleteOutfitAction, sub_verb="delete"),
        Form("<item_instance> to <outfit>", AddOutfitSlotAction, sub_verb="addslot"),
        Form("<outfit>", RemoveOutfitSlotAction, sub_verb="removeslot"),
        Form("<outfit>", ApplyOutfitAction, sub_verb="wear"),
        Form("", UndressAction, sub_verb="undress"),
        Form("<outfit> at <event>", PresentOutfitAction, sub_verb="present"),
    )
