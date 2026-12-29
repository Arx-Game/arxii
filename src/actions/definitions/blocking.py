"""Block and mute (#1278, #2996): the controls a player keeps over who reaches her.

Thin over ``world.scenes.block_services`` and ``mute_services``, the same services the web
persona menu calls. A block or mute is about a face, so each act names the face the actor typed
(``PersonInput.persona``), never the identity under it (#5403). A mute stays on that one
character. A block covers the whole player and asks to be confirmed (ADR-6074); its persona
switch narrows it to the one face.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError

from actions.base import Action
from actions.definitions.social_inputs import FaceRow, OwnFaceRow
from actions.errors import NOT_ABLE_MESSAGE
from actions.inputs.kinds import Choice, Flag, InputKind, Record, Target, Text
from actions.inputs.shapes import PersonSeen
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, PersonInput, TargetType
from world.scenes.constants import MuteScope

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.scenes.models import Block, Mute, Persona


def _blocks_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[Block]:
    from world.scenes.block_services import active_blocks  # noqa: PLC0415

    return active_blocks().filter(owner__account=actor.account).select_related("blocked_persona")


def _mutes_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[Mute]:
    from world.scenes.models import Mute  # noqa: PLC0415

    return Mute.objects.filter(owner__account=actor.account).select_related("muted_persona")


def _blocked_face(row: Block) -> Persona:
    return row.blocked_persona


def _muted_face(row: Mute) -> Persona:
    return row.muted_persona


# A block or mute she holds, named by the face it is about.
BLOCKED = OwnFaceRow(_blocks_of, _blocked_face)
MUTED = OwnFaceRow(_mutes_of, _muted_face)

_BLOCK_WARNING = (
    "You have not blocked {name}{whose} yet. A block is for harassment and abuse. Blocking "
    "somebody because you are annoyed with them, or to find out who else they play, is itself "
    "abuse of this command. Staff can read every block and its reason. After you lift a block, you "
    "cannot block the same character again for a week.\n"
    "To stop seeing what {name} writes, use mute {name} instead.\n"
    "To block them, type {command}"
)


@dataclass
class BlockAction(Action):
    """Block a character's whole account, or with the persona switch only the one face.

    Without ``confirm`` it blocks nobody and answers with what a block is for.
    """

    key: str = "block"
    name: str = "Block"
    icon: str = "ban"
    category: str = "social"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen()),
        "reason": Text(),
        "persona": Flag(),
        "confirm": Flag(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.block_services import create_block  # noqa: PLC0415

        person: PersonInput = kwargs["target"]
        if not kwargs.get("confirm"):
            shown = person.persona.name
            switches = "/persona/confirm" if kwargs.get("persona") else "/confirm"
            return ActionResult(
                success=False,
                message=_BLOCK_WARNING.format(
                    name=shown,
                    whose="",
                    command=f"block{switches} {shown}=<reason>",
                ),
            )
        account_level = not kwargs.get("persona")
        try:
            create_block(
                blocker_account=actor.account,
                blocker_persona=actor.sheet_data.primary_persona,
                blocked_persona=person.persona,
                reason=kwargs["reason"].strip(),
                account_level=account_level,
            )
        except ValidationError as exc:
            return ActionResult(success=False, message=exc.messages[0])
        shown = person.persona.name
        if account_level:
            message = f"You have blocked {shown}. You and their player no longer see each other."
        else:
            message = (
                f"You have blocked {shown} (this character only). "
                f"Use block share {shown} to block their player."
            )
        message += " Staff can read your reason."
        return ActionResult(success=True, message=message)


@dataclass
class LiftBlockAction(Action):
    """Lift a block. It stays in force for another hour, and then the cooldown starts."""

    key: str = "lift_block"
    name: str = "Lift Block"
    icon: str = "unlock"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"blocked": Record(BLOCKED)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.block_services import REBLOCK_COOLDOWN, request_unblock  # noqa: PLC0415

        found: FaceRow = kwargs["blocked"]
        request_unblock(found.row)
        return ActionResult(
            success=True,
            message=(
                f"Unblocking {found.persona.name}. The block ends in an hour. "
                f"You cannot block them again for {REBLOCK_COOLDOWN.days} days after that."
            ),
        )


@dataclass
class ShareBlockAction(Action):
    """Extend a block on one face to a block between the two players.

    Without ``confirm`` it changes nothing and answers with what a block is for.
    """

    key: str = "share_block"
    name: str = "Share Block"
    icon: str = "users"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"blocked": Record(BLOCKED), "confirm": Flag()}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.block_services import share_block_account_wide  # noqa: PLC0415

        found: FaceRow = kwargs["blocked"]
        if not kwargs.get("confirm"):
            shown = found.persona.name
            return ActionResult(
                success=False,
                message=_BLOCK_WARNING.format(
                    name=shown, whose="'s player", command=f"block share/confirm {shown}"
                ),
            )
        share_block_account_wide(found.row)
        return ActionResult(
            success=True,
            message=f"You and the player of {found.persona.name} no longer see each other.",
        )


@dataclass
class MuteAction(Action):
    """Quietly filter one character out of the actor's own feed."""

    key: str = "mute"
    name: str = "Mute"
    icon: str = "volume-x"
    category: str = "social"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen()),
        "scope": Choice(MuteScope, optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from evennia_extensions.models import PlayerData  # noqa: PLC0415
        from world.scenes.mute_services import set_mute  # noqa: PLC0415

        person: PersonInput = kwargs["target"]
        scope = MuteScope(kwargs.get("scope") or MuteScope.BOTH)
        ic = scope in (MuteScope.IC, MuteScope.BOTH)
        ooc = scope in (MuteScope.OOC, MuteScope.BOTH)
        owner, _ = PlayerData.objects.get_or_create(account=actor.account)
        set_mute(owner=owner, muted_persona=person.persona, ic=ic, ooc=ooc)
        scopes = "/".join(label for label, on in (("IC", ic), ("OOC", ooc)) if on)
        return ActionResult(success=True, message=f"Muted {person.persona.name} ({scopes}).")


@dataclass
class LiftMuteAction(Action):
    """Stop muting a character."""

    key: str = "lift_mute"
    name: str = "Lift Mute"
    icon: str = "volume-2"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"muted": Record(MUTED)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from evennia_extensions.models import PlayerData  # noqa: PLC0415
        from world.scenes.mute_services import unmute  # noqa: PLC0415

        found: FaceRow = kwargs["muted"]
        owner, _ = PlayerData.objects.get_or_create(account=actor.account)
        unmute(owner=owner, muted_persona=found.persona)
        return ActionResult(success=True, message=f"Unmuted {found.persona.name}.")


@dataclass
class ListBlocksAction(Action):
    """List the characters the actor has blocked and muted."""

    key: str = "list_blocks"
    name: str = "Blocks and Mutes"
    icon: str = "list"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        if actor.account is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
        lines = ["|wBlocked:|n"]
        lines += [
            f"  {b.blocked_persona.name}"
            + ("" if b.account_level else " (this character only)")
            + (" (lifting)" if b.pending_removal_at is not None else "")
            for b in _blocks_of(actor)
        ] or ["  (none)"]
        lines.append("|wMuted:|n")
        lines += [f"  {m.muted_persona.name}" for m in _mutes_of(actor)] or ["  (none)"]
        return ActionResult(success=True, message="\n".join(lines))
