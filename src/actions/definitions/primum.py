"""Extracting Primum from a lair or a slain creature (#5125): the ``harvest_primum`` action.

The harvester names a substance she perceives here, and for a slain creature the foe. The
service ``world.magic.services.harvest.harvest`` rolls the check and takes the Primum. A
dry lair and a harvested creature answer in the same words, and a substance she does not
perceive is not found, so no answer names Primum she has not sensed. The field-food
``harvest`` command is a different action and is not touched.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.combat.constants import OpponentStatus
from world.combat.models import CombatOpponent
from world.magic.exceptions import HarvestNotConfigured
from world.magic.models import Substance

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _perceived_substances(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The substances the actor perceives where she stands (her sightings of this room, and
    the substance of each gift she holds). One she does not perceive is not among them, so a
    name or a number for it behaves like an unknown one."""
    from world.magic.services.primum_perception import perceived_substance_ids  # noqa: PLC0415

    return Substance.objects.filter(pk__in=perceived_substance_ids(actor, actor.location))


def _slain_here(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The slain foes of fights in the actor's room."""
    return CombatOpponent.objects.filter(
        encounter__room=actor.location, status=OpponentStatus.DEFEATED
    ).order_by("pk")


# A substance she perceives here, by its name (any case, else the start of one) or its number.
PERCEIVED_SUBSTANCE = NamedRow(Substance, _perceived_substances)
# A slain foe of this room, by its name or its number.
SLAIN_FOE = NamedRow(CombatOpponent, _slain_here)


def _refresh_room_panels(actor: ObjectDB) -> None:  # noqa: OBJECTDB_PARAM - the acting character
    """Push a fresh ``room_state`` to everyone here: what the place holds has changed.

    Each occupant's block is built for her own eyes, so a harvester's neighbour sees the lair
    drop a step only if she perceives it.
    """
    room = actor.location
    if room is None:
        return
    for occupant in room.sentient_contents:
        if hasattr(occupant, "send_room_state"):
            occupant.send_room_state()


@dataclass
class ListPrimumOffersAction(Action):
    """List what the actor can extract here: a lair's Primum and each slain foe's."""

    key: str = "list_primum_offers"
    name: str = "List Primum"
    icon: str = "flask-conical"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.services.harvest import check_line, harvest_offers  # noqa: PLC0415

        offers = harvest_offers(actor)
        if not offers:
            return ActionResult(success=True, message="There is nothing here for you to extract.")
        lines: list[str] = []
        for offer in offers:
            step = f" ({offer.step_name})" if offer.step_name else ""
            source = "here" if offer.opponent_id is None else f"from {offer.opponent_name}"
            lines.append(f"You can extract {offer.substance_name} Primum{step} {source}.")
            if offer.check_name:
                lines.append(f"  {check_line(offer)}")
        if offers[0].ap_cost:
            lines.append(f"Each attempt costs {offers[0].ap_cost} AP, whatever you roll.")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class HarvestPrimumAction(Action):
    """Extract Primum of one substance from the lair she stands in or a slain creature."""

    key: str = "harvest_primum"
    name: str = "Extract Primum"
    icon: str = "flask-conical"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "substance": Record(PERCEIVED_SUBSTANCE),
        "opponent": Record(SLAIN_FOE, optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        substance: Substance,
        opponent: CombatOpponent | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.harvest import harvest  # noqa: PLC0415

        try:
            result = harvest(actor, substance=substance, opponent=opponent)
        except HarvestNotConfigured as err:
            return ActionResult(success=False, message=err.user_message)
        if not result.harvested:
            return ActionResult(success=False, message=result.message)
        _refresh_room_panels(actor)
        if opponent is not None:
            # The fight panel's offers come from the REST encounter; the same ping a round
            # sends makes every open panel refetch, so the harvested foe stops offering.
            from world.combat.services.encounter.state_ping import (  # noqa: PLC0415
                notify_encounter_changed_on_commit,
            )

            notify_encounter_changed_on_commit(opponent.encounter)
        return ActionResult(
            success=True,
            message=result.message,
            data={
                "substance": result.substance_name,
                "amount_taken": result.amount_taken,
                "quantity": result.quantity,
                "outcome": result.outcome_name,
                "remaining_line": result.remaining_line,
            },
        )
