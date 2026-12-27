"""Open/close window actions (#2175).

Owner/tenant-gated, mirroring the #1866 door-lock pattern. Uses
``IsExitRoomOwnerPrerequisite`` which checks owner OR tenant standing
on the exit's source room.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.doors import ExitHere
from actions.errors import TARGET_INVALID_MESSAGE, InputRefused, RefusalReason
from actions.inputs.kinds import InputKind, Target
from actions.prerequisites import IsExitRoomOwnerPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

# The exit is found as a door's is: one that stands in her room and that she perceives.
_EXIT_INPUT: dict[str, InputKind] = {"exit": Target(ExitHere())}


def _not_a_window(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    exit_obj: ObjectDB,  # noqa: OBJECTDB_PARAM - the exit she named, found already
) -> ActionResult:
    """The refusal for an exit that is no window: the shared line and the property reason."""
    refused = InputRefused(
        TARGET_INVALID_MESSAGE,
        RefusalReason.LACKS_PROPERTY,
        {"target": f"The {exit_obj.get_display_name(actor)}", "property": "a window"},
    )
    return ActionResult(success=False, message=refused.user_message)


@dataclass
class OpenWindowAction(Action):
    """Open a window exit, allowing traversal and lowering room enclosure."""

    key: str = "open_window"
    name: str = "Open Window"
    icon: str = "square-arrow-out-up-right"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _EXIT_INPUT

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsExitRoomOwnerPrerequisite(door=False)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.services.exits import is_window, set_window_open  # noqa: PLC0415

        exit_obj = kwargs["exit"]
        if not is_window(exit_obj):
            return _not_a_window(actor, exit_obj)
        set_window_open(exit_obj, True)
        return ActionResult(success=True, message=f"You open {exit_obj.key}.")


@dataclass
class CloseWindowAction(Action):
    """Close a window exit, blocking traversal and restoring room enclosure."""

    key: str = "close_window"
    name: str = "Close Window"
    icon: str = "square"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _EXIT_INPUT

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsExitRoomOwnerPrerequisite(door=False)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.services.exits import is_window, set_window_open  # noqa: PLC0415

        exit_obj = kwargs["exit"]
        if not is_window(exit_obj):
            return _not_a_window(actor, exit_obj)
        set_window_open(exit_obj, False)
        return ActionResult(success=True, message=f"You close {exit_obj.key}.")
