"""The gemit action (#1450, #5350): staff broadcast a hand-authored message to a chosen reach.

A thin wrapper over ``world.narrative.services.broadcast_gemit``, the same service the web
gemit endpoint calls. The message goes out verbatim, colour codes and all, game-wide or to the
members of the named societies and organizations. Bodies are never generated; the sender
writes every word. Needs the Admin permission, read from the sender's account.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record, Text
from actions.inputs.shapes import NamedRow
from actions.prerequisites import HoldsPermissionPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType
from world.narrative.constants import GemitReach
from world.societies.models import Organization, Society

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

_ADMIN_PERM = "Admin"


def _every_society(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return Society.objects.all()


def _every_organization(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return Organization.objects.all()


def _broadcast(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the sending staff character
    message: str,
    societies: list[Society],
    organizations: list[Organization],
) -> ActionResult:
    """Send the gemit to its reach and say who it reached."""
    from world.narrative.services import broadcast_gemit  # noqa: PLC0415

    scoped = bool(societies or organizations)
    broadcast_gemit(
        body=message,
        sender_account=actor.account,
        reach=GemitReach.SPECIFIED if scoped else GemitReach.GAME_WIDE,
        societies=societies,
        organizations=organizations,
    )
    if not scoped:
        return ActionResult(success=True, message="Gemit sent game-wide.")
    sent = ", ".join(each.name for each in [*societies, *organizations])
    return ActionResult(success=True, message=f"Gemit sent to the members of: |c{sent}|n.")


@dataclass
class GemitAction(Action):
    """Broadcast a gemit game-wide."""

    key: str = "gemit"
    name: str = "Gemit"
    icon: str = "megaphone"
    category: str = "staff"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"message": Text()}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HoldsPermissionPrerequisite(_ADMIN_PERM)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _broadcast(actor, kwargs["message"], [], [])


@dataclass
class GemitToSocietiesAction(GemitAction):
    """Broadcast a gemit to the members of the named societies."""

    key: str = "gemit_societies"
    name: str = "Gemit to Societies"

    inputs: ClassVar[dict[str, InputKind]] = {
        "societies": Record(NamedRow(Society, _every_society), many=True),
        "message": Text(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _broadcast(actor, kwargs["message"], kwargs["societies"], [])


@dataclass
class GemitToOrganizationsAction(GemitAction):
    """Broadcast a gemit to the members of the named organizations."""

    key: str = "gemit_organizations"
    name: str = "Gemit to Organizations"

    inputs: ClassVar[dict[str, InputKind]] = {
        "organizations": Record(NamedRow(Organization, _every_organization), many=True),
        "message": Text(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _broadcast(actor, kwargs["message"], [], kwargs["organizations"])
