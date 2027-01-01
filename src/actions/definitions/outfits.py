"""Outfit-related actions: apply_outfit, undress."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.item_helpers import HELD_ITEM, OWN_OUTFIT
from actions.errors import TARGET_INVALID_MESSAGE, TARGET_MISSING_MESSAGE
from actions.inputs.kinds import Choice, InputKind, Target, Text, sent_as
from actions.inputs.shapes import ItemSeen
from actions.prerequisites import OwnsOutfitPrerequisite, Prerequisite
from actions.types import ActionContext, ActionResult, TargetType
from flows.object_states.outfit_state import OutfitState
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.communication import message_location
from flows.service_functions.outfits import (
    add_outfit_slot as add_outfit_slot_service,
    apply_outfit as apply_outfit_service,
    delete_outfit as delete_outfit_service,
    remove_outfit_slot as remove_outfit_slot_service,
    rename_outfit as rename_outfit_service,
    save_outfit as save_outfit_service,
    undress as undress_service,
)
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.exceptions import InventoryError, ItemError, NotReachable
from world.items.models import Outfit

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass
class ApplyOutfitAction(Action):
    """Wear a saved outfit. Equips all of the outfit's slots atomically."""

    key: str = "apply_outfit"
    name: str = "Wear Outfit"
    icon: str = "wardrobe"
    category: str = "items"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {"outfit": Target(OWN_OUTFIT)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        outfit = kwargs.get("outfit")
        if outfit is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)

        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)
        outfit_state = OutfitState(outfit, context=sdm)

        try:
            missing = apply_outfit_service(actor_state, outfit_state)
        except NotReachable:
            from world.npc_services.servant_fetch import (  # noqa: PLC0415
                can_servant_fetch,
                servant_fetch_outfit,
            )

            # The wardrobe is the unreachable item — check eligibility with it.
            if outfit.wardrobe is not None and can_servant_fetch(
                actor=actor, item_instance=outfit.wardrobe
            ):
                servant_fetch_outfit(actor=actor, outfit=outfit)
                return ActionResult(
                    success=True,
                    message="A servant bows and departs to fetch your outfit.",
                )
            return ActionResult(success=False, message=NotReachable.user_message)
        except InventoryError as exc:
            return ActionResult(success=False, message=exc.user_message)

        message_location(
            actor_state,
            "$You() $conj(change) into {outfit}.",
            mapping={"outfit": outfit.name},
        )
        if missing:
            names = ", ".join(item.display_name for item in missing)
            return ActionResult(success=True, message=f"You are not carrying: {names}.")
        return ActionResult(success=True)


@dataclass
class UndressAction(Action):
    """Remove all currently-worn items. Items go back to inventory."""

    key: str = "undress"
    name: str = "Undress"
    icon: str = "shirt-off"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)

        try:
            undress_service(actor_state)
        except InventoryError as exc:
            return ActionResult(success=False, message=exc.user_message)

        message_location(actor_state, "$You() $conj(undress).")
        return ActionResult(success=True)


@dataclass
class SaveOutfitAction(Action):
    """Snapshot the actor's currently-equipped items into a new Outfit."""

    key: str = "save_outfit"
    name: str = "Save Outfit"
    icon: str = "content-save"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "wardrobe": Target(ItemSeen("", None)),
        "name": Text(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        wardrobe = kwargs.get("wardrobe")
        name = kwargs.get("name")
        description = kwargs.get("description", "")
        if wardrobe is None or not name:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            sheet = actor.sheet_data
        except AttributeError:
            return ActionResult(success=False, message="No active character.")
        try:
            outfit = save_outfit_service(
                character_sheet=sheet, wardrobe=wardrobe, name=name, description=description
            )
        except ItemError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=f"Saved outfit '{name}'.", data={"outfit": outfit}
        )


@dataclass
class RenameOutfitAction(Action):
    """Rename/redescribe a saved outfit."""

    key: str = "rename_outfit"
    name: str = "Rename Outfit"
    icon: str = "pencil"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "outfit": Target(OWN_OUTFIT),
        "name": Text(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsOutfitPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        outfit = kwargs.get("outfit")
        name = kwargs.get("name")
        if outfit is None or not name:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        rename_outfit_service(outfit=outfit, name=name, description=kwargs.get("description", ""))
        return ActionResult(success=True, message=f"Renamed to '{name}'.")


@dataclass
class DeleteOutfitAction(Action):
    """Delete a saved outfit definition (items are unaffected)."""

    key: str = "delete_outfit"
    name: str = "Delete Outfit"
    icon: str = "delete"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"outfit": Target(OWN_OUTFIT)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsOutfitPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        outfit = kwargs.get("outfit")
        if outfit is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            delete_outfit_service(outfit)
        except InventoryError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Outfit deleted.")


def _new_outfit_line(original: Outfit, edited: Outfit) -> str:
    """What to say when an edit was too large to be the same outfit (#6160)."""
    if edited == original:
        return ""
    return (
        f"This changes more than half of {original.name}. "
        f"It is saved as a new outfit named {edited.name}."
    )


@dataclass
class AddOutfitSlotAction(Action):
    """Add or replace a slot in a saved outfit."""

    key: str = "add_outfit_slot"
    name: str = "Add Outfit Slot"
    icon: str = "plus"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "item_instance": Target(HELD_ITEM, label="item"),
        "outfit": Target(OWN_OUTFIT),
        "region": sent_as("body_region", Choice(BodyRegion)),
        "layer": sent_as("equipment_layer", Choice(EquipmentLayer)),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsOutfitPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        outfit = kwargs.get("outfit")
        item_instance = kwargs.get("item_instance")
        body_region = kwargs.get("body_region")
        equipment_layer = kwargs.get("equipment_layer")
        if outfit is None or item_instance is None or not body_region or not equipment_layer:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            slot = add_outfit_slot_service(
                outfit=outfit,
                item_instance=item_instance,
                body_region=body_region,
                equipment_layer=equipment_layer,
            )
        except ItemError as exc:
            return ActionResult(success=False, message=exc.user_message)
        message = _new_outfit_line(outfit, slot.outfit) or "Slot added."
        return ActionResult(success=True, message=message, data={"slot": slot})


@dataclass
class RemoveOutfitSlotAction(Action):
    """Remove a slot from a saved outfit (idempotent)."""

    key: str = "remove_outfit_slot"
    name: str = "Remove Outfit Slot"
    icon: str = "minus"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "outfit": Target(OWN_OUTFIT),
        "region": sent_as("body_region", Choice(BodyRegion)),
        "layer": sent_as("equipment_layer", Choice(EquipmentLayer)),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsOutfitPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        outfit = kwargs.get("outfit")
        body_region = kwargs.get("body_region")
        equipment_layer = kwargs.get("equipment_layer")
        if outfit is None or not body_region or not equipment_layer:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        edited = remove_outfit_slot_service(
            outfit=outfit, body_region=body_region, equipment_layer=equipment_layer
        )
        message = _new_outfit_line(outfit, edited) or "Slot removed."
        return ActionResult(success=True, message=message)


@dataclass
class ListOutfitsAction(Action):
    """Say which saved outfits the actor has (``outfit`` with nothing after it)."""

    key: str = "list_outfits"
    name: str = "List Outfits"
    icon: str = "wardrobe"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        outfits = list(Outfit.objects.filter(character_sheet=sheet).order_by("name"))
        if not outfits:
            return ActionResult(success=True, message="You have no saved outfits.")
        lines = ["Your saved outfits:"]
        worn = actor.equipped_items.outfit_in_effect()
        for outfit in outfits:
            notes = [f"acclaim {outfit.acclaim}"] if outfit.acclaim else []
            if outfit == worn:
                notes.append("worn")
            suffix = f" ({', '.join(notes)})" if notes else ""
            lines.append(f"  #{outfit.pk} - {outfit.name}{suffix}")
        return ActionResult(success=True, message="\n".join(lines))
