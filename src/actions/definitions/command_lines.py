"""The base of the thin actions behind commands that tell the player a few lines (#5350).

A command such as ``story``, ``mission`` or ``gm technique`` used to call a service and write
its reply itself. The act is now an action: ``perform()`` does it and returns the lines the
player is told, and a ``CommandError`` it raises is the refusal, in the words the command
always used. ``execute()`` turns either into the ``ActionResult`` every command and the web
read, so a refusal is typed as an error and the lines are sent as one message.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.types import ActionContext, ActionResult, TargetType
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass
class CommandLinesAction(Action):
    """An action whose ``perform()`` returns the lines to tell the actor, or raises a refusal."""

    key: str = ""
    name: str = ""
    icon: str = "scroll"
    category: str = "command"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the acting character
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        try:
            lines = self.perform(actor, **kwargs)
        except CommandError as exc:
            return ActionResult(success=False, message=str(exc))
        return ActionResult(success=True, message="\n".join(lines))

    def perform(
        self,
        actor: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the acting character
        **kwargs: Any,
    ) -> list[str]:
        """The lines to tell the actor. Raise ``CommandError`` to refuse."""
        raise NotImplementedError
