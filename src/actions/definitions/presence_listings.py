"""The ``who`` and ``where`` listings as thin actions (#1463, #5350).

Each reads one service, ``world.scenes.presence.who_listing`` and
``world.areas.services.where_listing``, for the viewer's account, so quiet mode exempts the
people on her allowlist the same way for a typed line and for the web.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class WhoAction(Action):
    """List the characters who are online, each with a coarse idle indicator.

    The web runs it for a character. The telnet command runs it for the account
    (``actor=None, account=...``), which may have no character in play (#5699).
    """

    key: str = "who"
    name: str = "Who"
    icon: str = "users"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.definitions.account_commands import account_of  # noqa: PLC0415
        from world.scenes.presence import who_listing  # noqa: PLC0415

        # Viewer's account drives quiet-mode exemptions: people on your allowlist still show.
        entries = who_listing(account_of(kwargs) if actor is None else actor.active_account)
        if not entries:
            return ActionResult(success=True, message="No one is online.")
        lines = ["|wOnline:|n"]
        for entry in entries:
            suffix = f"  |x({entry.idle})|n" if entry.idle else ""
            lines.append(f"  |w{entry.name}|n{suffix}")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class WhereAction(Action):
    """List who is out in the public rooms, each with the path to their room."""

    key: str = "where"
    name: str = "Where"
    icon: str = "map-pin"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.services import where_listing  # noqa: PLC0415

        # Viewer's account drives quiet-mode exemptions: people on your allowlist still show.
        entries = where_listing(actor.active_account)
        if not entries:
            return ActionResult(
                success=True, message="No one is out and about in public spaces right now."
            )
        lines = [
            "|wWho's about:|n",
            *(f"  |w{entry.persona_name}|n: {entry.room_path}" for entry in entries),
        ]
        return ActionResult(success=True, message="\n".join(lines))
