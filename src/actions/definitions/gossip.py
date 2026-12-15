"""Gossip actions (#1572, #5350): work the rumor mill at a social hub.

Thin over ``world.secrets.gossip``: **list** the secrets a character may spread, **seek** (roll
to overhear a hot secret not yet known), **plant** (spread a Level-1 secret) and **suppress**
(talk a secret's heat down). The services enforce Gossip >= 1 and standing in a social hub; the
listing, which calls no service that does, checks the skill itself. ``smear`` is in
``accusations.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.secret_shapes import NumberedSecret
from actions.errors import NOT_IN_ROOM_MESSAGE, TARGET_MISSING_MESSAGE
from actions.inputs.kinds import InputKind, Record
from actions.prerequisites import Prerequisite
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.secrets.models import Secret

FALLS_FLAT = "Your effort falls flat; the rumor doesn't take."
NO_GOSSIP_SKILL = "You don't have the ear for it (requires Gossip 1+)."


def spreadable_secrets_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[Secret]:
    """The Level-1 secrets the actor may spread, in the order ``gossip`` numbers them."""
    from world.secrets.gossip import spreadable_secrets  # noqa: PLC0415

    return spreadable_secrets(actor)


# The secret, by its number in ``gossip``'s list; the web sends ``secret_id``.
_SPREADABLE = Record(NumberedSecret(spreadable_secrets_of), kwarg_for_web="secret_id")


@dataclass
class HasGossipSkillPrerequisite(Prerequisite):
    """The actor has Gossip 1 or more."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        from world.secrets.gossip import has_gossip_skill  # noqa: PLC0415

        return (True, "") if has_gossip_skill(actor) else (False, NO_GOSSIP_SKILL)


@dataclass
class ListGossipAction(Action):
    """List the secrets the actor may spread, with their heat in this hub's region."""

    key: str = "list_gossip"
    name: str = "Gossip"
    icon: str = "list"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasGossipSkillPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.secrets.gossip import heat_for  # noqa: PLC0415

        secrets = spreadable_secrets_of(actor)
        if not secrets:
            return ActionResult(success=True, message="You hold no idle gossip worth spreading.")
        room = actor.location
        lines = ["|wGossip you could spread:|n"]
        for index, secret in enumerate(secrets, 1):
            heat = heat_for(secret, room=room) if room is not None else 0
            lines.append(f"  {index}. {secret.content}  |x(heat here: {heat})|n")
        lines.append("Use |wgossip plant <#>|n to spread, or |wgossip suppress <#>|n to quiet it.")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class SeekGossipAction(Action):
    """Roll to overhear a hot secret the actor does not yet know."""

    key: str = "seek_gossip"
    name: str = "Seek gossip"
    icon: str = "ear"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasGossipSkillPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.secrets.gossip import GossipError, seek_gossip  # noqa: PLC0415
        from world.secrets.models import Secret  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        try:
            result = seek_gossip(actor, room=room)
        except GossipError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if not result.success or result.surfaced_secret_id is None:
            return ActionResult(success=True, message="You catch nothing worth repeating.")
        secret = Secret.objects.get(pk=result.surfaced_secret_id)
        return ActionResult(success=True, message=f"|yYou overhear a rumor:|n {secret.content}")


@dataclass
class PlantGossipAction(Action):
    """Spread a secret, raising its heat in this hub's region."""

    key: str = "plant_gossip"
    name: str = "Spread gossip"
    icon: str = "comment"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"secret": _SPREADABLE}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasGossipSkillPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.secrets.gossip import GossipError, plant_gossip  # noqa: PLC0415

        secret = kwargs.get("secret")
        if secret is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        try:
            result = plant_gossip(actor, secret, room=room)
        except GossipError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if not result.success:
            return ActionResult(success=True, message=FALLS_FLAT)
        extra = " |R(now public knowledge!)|n" if result.went_public else ""
        return ActionResult(
            success=True,
            message=f"You spread the rumor. Heat in this region: {result.heat}.{extra}",
        )


@dataclass
class SuppressGossipAction(Action):
    """Talk a secret's heat down."""

    key: str = "suppress_gossip"
    name: str = "Quiet gossip"
    icon: str = "comment-slash"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"secret": _SPREADABLE}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasGossipSkillPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.secrets.gossip import GossipError, suppress_gossip  # noqa: PLC0415

        secret = kwargs.get("secret")
        if secret is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        try:
            result = suppress_gossip(actor, secret, room=room)
        except GossipError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if not result.success:
            return ActionResult(success=True, message=FALLS_FLAT)
        extra = " |R(now public knowledge!)|n" if result.went_public else ""
        return ActionResult(
            success=True,
            message=f"You quieted the rumor. Heat in this region: {result.heat}.{extra}",
        )
