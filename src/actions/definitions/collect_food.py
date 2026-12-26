"""CollectFoodAction — active food collection from a Field (#1864)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.types import ActionContext, ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.room_features.models import RoomFeatureInstance


def _field_here(actor: ObjectDB, field_instance_id: Any) -> RoomFeatureInstance | None:
    """The Field in the room ``actor`` stands in, or None (#5692).

    A room holds one feature. ``field_instance_id`` (web) only says which Field the player
    meant: an id that is not this room's finds nothing.
    """
    from world.room_features.constants import RoomFeatureServiceStrategy  # noqa: PLC0415
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    fields = RoomFeatureInstance.objects.active().filter(
        feature_kind__service_strategy=RoomFeatureServiceStrategy.FIELD,
        room_profile_id=actor.location.pk,
    )
    if field_instance_id is not None:
        fields = fields.filter(pk=field_instance_id)
    return fields.first()


@dataclass
class CollectFoodAction(Action):
    """Collect food from a Field's uncollected pool into the domain's stockpile.

    The single commit seam where telnet and web converge. Calls
    ``collect_field_food`` which zeroes the pool, rolls a Food Collection
    check, applies the band percentage, and lands food into the domain's
    ``FoodStockpile`` (capped at Granary capacity).

    The collector stands in the Field's room, on telnet (``harvest``) and the web alike.

    kwargs:
        field_instance_id: int — optional; the Field the web request names.
    """

    key: str = "collect_food"
    name: str = "Collect Food"
    icon: str = "wheat"
    category: str = "agriculture"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.agriculture.services import collect_field_food  # noqa: PLC0415

        if actor.location is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        field_instance = _field_here(actor, kwargs.get("field_instance_id"))
        if field_instance is None:
            return ActionResult(
                success=False,
                message="There's no field here to collect from.",
            )

        try:
            result = collect_field_food(actor, field_instance)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))

        if result.cancelled:
            return ActionResult(
                success=False,
                message="Your collection attempt was thwarted; the food remains in the field.",
                data={
                    "gathered": result.gathered,
                    "landed": result.landed,
                    "overflow": result.overflow,
                    "cancelled": True,
                },
            )

        if result.catastrophe:
            return ActionResult(
                success=True,
                message=(
                    f"You gathered {result.gathered} food, but lost it all "
                    f"on the way back — catastrophe."
                ),
                data={
                    "gathered": result.gathered,
                    "landed": result.landed,
                    "overflow": result.overflow,
                    "catastrophe": True,
                },
            )

        msg = f"You collected {result.landed} food"
        if result.overflow > 0:
            msg += f" ({result.overflow} lost to overflow — granary full)"
        msg += "."

        return ActionResult(
            success=True,
            message=msg,
            data={
                "gathered": result.gathered,
                "landed": result.landed,
                "overflow": result.overflow,
                "catastrophe": False,
            },
        )
