"""GM table actions: the staff listing of idle tables (#2004, #5350)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.prerequisites import Prerequisite, StaffOnlyPrerequisite
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

NO_IDLE_TABLES = "No idle tables."


@dataclass
class ListIdleTablesAction(Action):
    """List the GM tables whose GM has not been active recently. Staff only."""

    key: str = "list_idle_tables"
    name: str = "Idle tables"
    icon: str = "list"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import idle_tables  # noqa: PLC0415

        tables = list(idle_tables())
        if not tables:
            return ActionResult(success=True, message=NO_IDLE_TABLES)
        lines = [f"Idle tables ({len(tables)}):"]
        for table in tables:
            last = table.gm.last_active_at
            last_str = last.strftime("%Y-%m-%d") if last else "never"
            lines.append(
                f"  [{table.pk}] {table.name} — GM: {table.gm.account.username}"
                f" (last active: {last_str})"
            )
        return ActionResult(success=True, message="\n".join(lines))
