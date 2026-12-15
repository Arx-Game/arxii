"""Divorce action (#2358): unilateral union dissolution + prestige hits.

Thin wrapper over ``world.societies.houses.pact_services.initiate_divorce`` —
either spouse may end a living marriage unilaterally; the service applies
both spouses' prestige hits (initiator steeper) and dissolves the bound
MarriagePact under ``PactDissolutionReason.DIVORCE``.
"""

from dataclasses import dataclass
from typing import Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action, ActionResult
from actions.definitions.row_inputs import RowByNumber
from actions.inputs.kinds import InputKind, Record
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionContext, TargetType
from world.roster.models import Union


def _own_unions(actor: ObjectDB):  # noqa: OBJECTDB_PARAM - the acting character
    """The unions the actor's own kinsperson is a member of, ended ones too, so the service
    can say that a marriage has already ended."""
    return Union.objects.filter(members__sheet_id=actor.pk).distinct()


# A union of the actor's own, by its number. The web sends ``union_id``.
OWN_UNION = RowByNumber(Union, _own_unions)


@dataclass
class InitiateDivorceAction(Action):
    """End your own marriage unilaterally (``pact divorce <union>``)."""

    key: str = "initiate_divorce"
    name: str = "Initiate Divorce"
    icon: str = "heart-crack"
    category: str = "houses"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"union": Record(OWN_UNION)}

    def get_prerequisites(self) -> list["Prerequisite"]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.pact_services import initiate_divorce  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        try:
            initiate_divorce(actor.sheet_data, kwargs["union"])
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="The marriage is ended. Word of it will spread.")
