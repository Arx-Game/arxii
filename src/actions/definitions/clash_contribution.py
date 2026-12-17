"""What ``clash`` is typed with (#5350).

A clash contribution is declared through the COMBAT backend (``_dispatch_clash_contribution``),
which never reaches ``Action.run()``, and its web controls send raw ids. This action is not in the
registry: it carries the inputs the telnet ``clash`` command declares its form against, so the
line is read, found and refused as every other command's is. ``clash_engine_kwargs`` turns the
bound inputs into the kwargs the clash dispatch reads.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from actions.base import Action
from actions.definitions.fight_shapes import ActiveClash
from actions.definitions.pull_inputs import PULL_INPUT_NAMES, pull_declaration, pull_inputs
from actions.errors import ActionDispatchError
from actions.inputs.kinds import InputKind, Number, Target, Tool
from actions.inputs.shapes import KnownTechnique
from actions.types import ActionResult, TargetType
from world.combat.clash import MAX_CLASH_EFFORT


@dataclass
class ClashContributionAction(Action):
    """Commit a technique to an active clash. Declared through the COMBAT backend."""

    key: str = "clash_contribution"
    name: str = "Clash"
    icon: str = "swords"
    category: str = "combat"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        # The clash, named by the opponent in it.
        "opponent": Target(ActiveClash()),
        "technique": Tool(KnownTechnique()),
        **pull_inputs(),
        # Steps of effort put into the roll and into its anima cost.
        "effort": Number(minimum=0, maximum=MAX_CLASH_EFFORT, optional=True),
    }

    def execute(self, actor: Any, context: Any = None, **kwargs: Any) -> ActionResult:
        """Never run: the contribution is declared through the COMBAT backend."""
        return ActionResult(
            success=False,
            message=ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF).user_message,
        )


def clash_engine_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """The kwargs ``_dispatch_clash_contribution`` reads, from the bound inputs.

    Raises:
        ActionDispatchError: A burn that is invalid or has no pull.
    """
    out = {
        key: value
        for key, value in kwargs.items()
        if key not in ("opponent", "technique", "effort", *PULL_INPUT_NAMES)
    }
    out["technique_id"] = kwargs["technique"].pk
    if kwargs.get("effort"):
        out["effort_level"] = kwargs["effort"]
    declaration = pull_declaration(kwargs)
    if declaration is not None:
        out["cast_pull"] = declaration
    return out
