"""Exit command that delegates to TraverseExitAction."""

from __future__ import annotations

from typing import Any

from evennia.objects.models import ObjectDB

from actions.definitions.movement import TraverseExitAction
from commands.command import ArxCommand


class CmdExit(ArxCommand):  # noqa: COMMAND_FORMS - an exit's command takes no typed input; the exit it belongs to is the target
    """Traverse an exit.

    This command is dynamically created for each exit and allows characters
    to traverse exits using the action system.
    """

    action = TraverseExitAction()

    def access(self, srcobj: Any, access_type: str = "cmd", default: bool = False) -> bool:
        """Nobody can type the name of a secret exit they have not found (#6300).

        Refused here, the line is answered as one that names no command at all.
        """
        from evennia_extensions.services.exits import is_unfound_secret  # noqa: PLC0415

        if self.obj and isinstance(srcobj, ObjectDB) and is_unfound_secret(self.obj, srcobj):
            return False
        return super().access(srcobj, access_type=access_type, default=default)

    def resolve_action_args(self) -> dict[str, Any]:
        """Provide the exit object as the target."""
        if not self.obj:
            return {}
        return {"target": self.obj}
