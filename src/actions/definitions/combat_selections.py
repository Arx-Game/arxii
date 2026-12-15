"""Pending selections (#2665): the choices a combat round could not wait for a player to make.

The web resolves them through the combat endpoints; ``select`` is the telnet face, and both
reach ``resolve_weakness_selection`` and its siblings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.selection_inputs import PendingOption, pending_selections
from actions.errors import TARGET_INVALID_MESSAGE, TARGET_UNAVAILABLE_MESSAGE
from actions.inputs.kinds import InputKind, Record
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType
from world.combat.constants import SelectionType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class ListPendingSelectionsAction(Action):
    """List the actor's pending selections and the options of each."""

    key: str = "list_pending_selections"
    name: str = "Pending Selections"
    icon: str = "list"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        selections = pending_selections(actor)
        if not selections:
            return ActionResult(success=True, message="You have no pending selections.")
        lines = ["|wPending selections:|n"]
        for sel in selections:
            lines.append(f"\n|c[{sel.selection_type}]|n — Target: {sel.target_opponent}")
            for i, opt in enumerate(sel.options_json, 1):
                lines.append(f"  {i}. {opt['label']}")
                if opt.get("description"):
                    lines.append(f"     {opt['description']}")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class SelectOptionAction(Action):
    """Choose an option of a pending selection: the Sage's weakness reading and its kin."""

    key: str = "select_option"
    name: str = "Select"
    icon: str = "check"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"option": Record(PendingOption())}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        choice = kwargs["option"]
        if choice.selection.selection_type != SelectionType.WEAKNESS:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        from world.covenants.weakness import resolve_weakness_selection  # noqa: PLC0415

        if not resolve_weakness_selection(choice.selection, choice.option_id):
            return ActionResult(success=False, message=TARGET_UNAVAILABLE_MESSAGE)
        return ActionResult(success=True, message=f"You actualize: {choice.option_id}")
