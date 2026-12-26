"""``gm ransom``: demand a crowdfundable ransom for a held captive (#1500, #5350).

Creates a RANSOM project in the captive's cell; anyone may then ``project/donate`` toward it,
and the captive is freed the instant it is fully funded. Thin over
``world.captivity.ransom_project.demand_ransom_project``, the service the web GM endpoint also
calls. Staff only for now; opening it to a GM permission is a later one-line change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.errors import TARGET_INVALID_MESSAGE
from actions.inputs.kinds import InputKind, Number, Target
from actions.inputs.shapes import RealPerson
from actions.prerequisites import StaffOnlyPrerequisite
from actions.types import ActionResult, PersonInput, TargetType
from world.gm.constants import GMLevel

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.prerequisites import Prerequisite
    from actions.types import ActionContext

NOT_HELD_MESSAGE = "That character is not being held captive."


@dataclass
class DemandRansomAction(Action):
    """Demand a ransom for a held captive: the default sum, or ``amount`` coppers."""

    key: str = "demand_ransom"
    name: str = "Demand ransom"
    icon: str = "coins"
    category: str = "gm"
    target_type: TargetType = TargetType.SINGLE

    # The captive is named as a GM tool names one, wherever she is held.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(RealPerson(GMLevel.JUNIOR)),
        "amount": Number(minimum=0, optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.captivity.constants import CaptivityStatus  # noqa: PLC0415
        from world.captivity.exceptions import CaptivityError  # noqa: PLC0415
        from world.captivity.models import Captivity  # noqa: PLC0415
        from world.captivity.ransom_project import demand_ransom_project  # noqa: PLC0415

        person = kwargs.get("target")
        sheet = person.character.character_sheet if isinstance(person, PersonInput) else None
        if sheet is None:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        captivity = Captivity.objects.filter(captive=sheet, status=CaptivityStatus.HELD).first()
        if captivity is None:
            return ActionResult(success=False, message=NOT_HELD_MESSAGE)
        try:
            project = demand_ransom_project(captivity, amount=kwargs.get("amount"))
        except CaptivityError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"Ransom demanded for {person.character.key}. Project #{project.pk} needs "
                f"{project.threshold_target} progress ({project.threshold_target * 100} coppers) "
                "to free them. Anyone may `project/donate` toward it."
            ),
        )
