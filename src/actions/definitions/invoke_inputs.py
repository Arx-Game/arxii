"""What calling on a being's favor is typed with (#4333, #5350).

``invoke=<being>`` names the being to call on and ``line=<words>`` is what the player says to
it. A check that takes the call spreads ``invoke_inputs()`` into its ``inputs``. The web names
the being by ``invoke_being_id`` and the line by ``invoke_line``, the keys the checks already
read, so each input's ``kwarg_for_web`` keeps them. ``invocation_choice`` turns the bound pair
into the ``InvocationChoice`` the request service takes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.inputs.kinds import InputKind, Record, Text
from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.worship.types import InvocationChoice


@dataclass(frozen=True)
class InvocableBeing(Shape):
    """A being the actor may name to call on: one she holds a standing with first (the exact
    name, then the start of one), else any being of exactly that name, so the refusal that
    follows can name it. The value is the ``WorshippedBeing``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.worship.models import WorshippedBeing  # noqa: PLC0415

        return isinstance(value, WorshippedBeing) and value.pk is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.worship.invocation_services import find_being_to_invoke  # noqa: PLC0415

        sheet = actor.character_sheet
        being = None if sheet is None else find_being_to_invoke(sheet, text)
        return [] if being is None else [being]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.worship.models import WorshippedBeing  # noqa: PLC0415

        being_id = id_kwarg(raw_id)
        return None if being_id is None else WorshippedBeing.objects.filter(pk=being_id).first()


def invoke_inputs() -> dict[str, InputKind]:
    """The two inputs of a call on favor. Declared in this order, so ``invoke`` binds first."""
    return {
        "invoke": Record(InvocableBeing(), optional=True, kwarg_for_web="invoke_being_id"),
        "line": Text(optional=True, kwarg_for_web="invoke_line"),
    }


def invocation_choice(kwargs: dict[str, Any]) -> InvocationChoice | None:
    """The choice the bound ``invoke`` and ``line`` make, or None when no being is named."""
    from world.worship.types import InvocationChoice  # noqa: PLC0415

    being = kwargs.get("invoke")
    if being is None:
        return None
    return InvocationChoice(being_id=being.pk, player_line=str(kwargs.get("line") or ""))
