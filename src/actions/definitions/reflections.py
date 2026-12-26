"""The reflection listing (#5124, #5350): what a character can reflect on. A listing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.types import ActionResult, TargetType
from world.magic.constants import BURDEN_REFLECTION_CHOICES, DEED_REFLECTION_CHOICES
from world.magic.services.reflection import BURDEN_PREFIX, reflectable_for

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

NO_SHEET = "You have no character sheet."
NOTHING_TO_REFLECT_ON = "You have nothing to reflect on."


def _warning(has_waiting: bool) -> str:
    return (
        " (you already have a reflection waiting and a new one replaces it)" if has_waiting else ""
    )


def _words(choices: tuple[str, ...]) -> str:
    return "|".join(choice.lower() for choice in choices)


@dataclass
class ListReflectablesAction(Action):
    """List the resonance unsettling you, each deed not yet reflected on, and the Mire you
    carry for each Sinner. Nothing changes."""

    key: str = "list_reflectables"
    name: str = "What You Can Reflect On"
    icon: str = "feather"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=NO_SHEET)
        reflectable = reflectable_for(sheet)
        lines = [f"|w#{deed.grant.pk}|n {deed.label}" for deed in reflectable.deeds]
        if reflectable.unsettling is not None:
            waiting = _warning(reflectable.unsettling_has_waiting)
            lines.append(f"|w{reflectable.unsettling.name}|n - unsettling you{waiting}")
        lines.extend(
            f"|w{BURDEN_PREFIX}{burden.tether.target.primary_persona.name}|n - "
            f"{burden.label}{_warning(burden.has_waiting)}"
            for burden in reflectable.burdens
        )
        if not lines:
            return ActionResult(success=True, message=NOTHING_TO_REFLECT_ON)
        if reflectable.burdens:
            lines.append(f"The Mire takes {_words(BURDEN_REFLECTION_CHOICES)}.")
        lines.append(
            f"Reflect with pose/reflect <name or #>:<{_words(DEED_REFLECTION_CHOICES)}>=<text>."
        )
        return ActionResult(success=True, message="\n".join(lines))
