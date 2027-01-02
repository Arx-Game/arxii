"""The ``who`` and ``where`` listings as thin actions (#1463, #5350).

Each reads one service, ``world.scenes.presence.who_listing`` and
``world.areas.services.where_listing``, for the viewer's account, so quiet mode exempts the
people on her allowlist the same way for a typed line and for the web.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.friends import tenure_of
from actions.inputs.kinds import Flag, InputKind, Text
from actions.types import ActionResult, TargetType
from core.plain_names import plain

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
    """List the public rooms with people in them (#6062).

    Kwargs: ``friends`` keeps the rooms that hold a friend, ``name`` the rooms that hold
    somebody whose name has these words in it.
    """

    key: str = "where"
    name: str = "Where"
    icon: str = "map-pin"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"name": Text(optional=True), "friends": Flag()}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.services import where_listing  # noqa: PLC0415

        # Viewer's account drives quiet-mode exemptions: people on your allowlist still show.
        rooms = where_listing(actor.active_account, tenure_of(actor))
        name = plain(str(kwargs.get("name") or "").strip())
        if kwargs.get("friends"):
            rooms = [room for room in rooms if any(p.is_friend for p in room.people)]
            nobody = "None of your friends are out in public spaces right now."
        elif name:
            rooms = [room for room in rooms if any(name in plain(p.name) for p in room.people)]
            nobody = "Nobody of that name is out in public spaces right now."
        else:
            nobody = "No one is out and about in public spaces right now."
        if not rooms:
            return ActionResult(success=True, message=nobody)
        lines = ["|wWho's about:|n"]
        for room in rooms:
            names = (f"|g{p.first_name}|n" if p.is_friend else p.first_name for p in room.people)
            lines.append(f"  {room.path}: {', '.join(names)}")
        return ActionResult(success=True, message="\n".join(lines))
