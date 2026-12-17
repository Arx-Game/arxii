"""Servant pampering + expulsion actions (#2989).

``ServantPrepareMealAction``/``ServantPrepareBathAction`` wrap
``world.npc_services.servant_ambience`` (delay+echo pampering, mirroring
``GetAction``'s servant-fetch interception idiom). ``ExpelCharacterAction``/
``LiftExpulsionBarAction`` wrap ``world.npc_services.expulsion_services`` —
the unresistable OOC soft gate for showing a disruptive character out.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.expulsion_inputs import BarHere
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from actions.inputs.kinds import InputKind, Record, Target
from actions.inputs.shapes import PersonSeen
from actions.prerequisites import IsRoomOwnerPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType, character_of

if TYPE_CHECKING:
    from actions.types import ActionContext


def _actor_persona_or_none(actor: ObjectDB):
    """Resolve the actor's active persona, or None if unavailable."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None
    return active_persona_for_sheet(sheet)


@dataclass
class ServantPrepareMealAction(Action):
    """Have the household servant prepare a meal — pure pampering ambience (#2989).

    Gated like servant fetch (owner/tenant standing + an active SERVANT in
    reach), not owner-only — any resident with standing may be pampered.
    """

    key: str = "servant_prepare_meal"
    name: str = "Servant: Prepare Meal"
    icon: str = "utensils"
    category: str = "npc_services"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.servant_ambience import (  # noqa: PLC0415
            can_servant_pamper,
            prepare_meal,
        )

        if not can_servant_pamper(actor=actor):
            return cannot_now(RefusalReason.NO_SERVANT)

        prepare_meal(actor)
        return ActionResult(success=True, message="A servant bows and departs to prepare a meal.")


@dataclass
class ServantPrepareBathAction(Action):
    """Have the household servant draw a bath — ambience + a flat fatigue recovery (#2989).

    Gated like servant fetch (owner/tenant standing + an active SERVANT in
    reach), not owner-only — any resident with standing may be pampered.
    """

    key: str = "servant_prepare_bath"
    name: str = "Servant: Draw Bath"
    icon: str = "bath"
    category: str = "npc_services"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.servant_ambience import (  # noqa: PLC0415
            can_servant_pamper,
            prepare_bath,
        )

        if not can_servant_pamper(actor=actor):
            return cannot_now(RefusalReason.NO_SERVANT)

        prepare_bath(actor)
        return ActionResult(success=True, message="A servant bows and departs to draw a bath.")


@dataclass
class ExpelCharacterAction(Action):
    """Show a disruptive character out and bar their re-entry (#2989).

    OOC soft gate — CANNOT be resisted: no check, no roll, no prerequisite
    bypass on the target, regardless of the target's character power.

    Inputs:
        target: The person to expel, who must be here (``PersonSeen``).
    """

    key: str = "expel_character"
    name: str = "Expel"
    icon: str = "door-open"
    category: str = "npc_services"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE
    inputs: ClassVar[dict[str, InputKind]] = {"target": Target(PersonSeen(not_self=True))}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsRoomOwnerPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        target = character_of(kwargs["target"])
        persona = _actor_persona_or_none(actor)
        if persona is None:
            return ActionResult(success=False, message="You have no active persona.")

        from world.npc_services.expulsion_services import expel_character  # noqa: PLC0415

        success, message = expel_character(actor=actor, target=target, imposed_by=persona)
        return ActionResult(success=success, message=message)


@dataclass
class LiftExpulsionBarAction(Action):
    """Lift an active expulsion bar in the actor's room (#2989).

    Inputs:
        bar: The bar to lift, named by the one it holds out (``BarHere``).
    """

    key: str = "lift_expulsion_bar"
    name: str = "Lift Expulsion Bar"
    icon: str = "door-open"
    category: str = "npc_services"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"bar": Record(BarHere())}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsRoomOwnerPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.expulsion_services import lift_bar  # noqa: PLC0415

        success, message = lift_bar(actor=actor, bar=kwargs["bar"].bar)
        return ActionResult(success=success, message=message)
