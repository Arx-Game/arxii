"""Block and mute (#1278, #2996): the controls a player keeps over who reaches her.

Thin over ``world.scenes.block_services`` and ``mute_services``, the same services the web
persona menu calls. A block or mute is about a face, so each act names the face the actor typed
(``PersonInput.persona``), never the identity under it (#5403). Both default to the whole
account; the persona switch narrows them to the one face.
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
    from world.scenes.models import Block  # noqa: PLC0415

    return Block.objects.filter(owner__account=actor.account).select_related("blocked_persona")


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


@dataclass
class BlockAction(Action):
    """Block a character's whole account, or with the persona switch only the one face."""

    key: str = "block"
    name: str = "Block"
    icon: str = "ban"
    category: str = "social"
    target_type: TargetType = TargetType.SINGLE
    # The block is about the face she named, worn now or not (#5403).
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset()

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen()),
        "reason": Text(),
        "persona": Flag(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.block_services import create_block  # noqa: PLC0415

        person: PersonInput = kwargs["target"]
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
        scope = "account" if account_level else "this character only"
        shown = person.persona.name
        message = (
            f"You have blocked {shown} ({scope}). "
            "After you lift the block, it stays in force for one to two hours."
        )
        if not account_level:
            message += f" Use block share {shown} to extend it account-wide."
        return ActionResult(success=True, message=message)


@dataclass
class LiftBlockAction(Action):
    """Lift a block. It stays in force for one to two hours."""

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
        from world.scenes.block_services import request_unblock  # noqa: PLC0415

        found: FaceRow = kwargs["blocked"]
        request_unblock(found.row)
        return ActionResult(
            success=True,
            message=f"Unblocking {found.persona.name}. The block clears in one to two hours.",
        )


@dataclass
class ShareBlockAction(Action):
    """Extend an existing block so ALL the actor's characters block them."""

    key: str = "share_block"
    name: str = "Share Block"
    icon: str = "users"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"blocked": Record(BLOCKED)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.block_services import share_block_account_wide  # noqa: PLC0415

        found: FaceRow = kwargs["blocked"]
        share_block_account_wide(found.row)
        return ActionResult(
            success=True, message=f"All of your characters now block {found.persona.name}."
        )


@dataclass
class MuteAction(Action):
    """Quietly filter a character's whole account out of the actor's own feed."""

    key: str = "mute"
    name: str = "Mute"
    icon: str = "volume-x"
    category: str = "social"
    target_type: TargetType = TargetType.SINGLE
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset()

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen()),
        "scope": Choice(MuteScope, optional=True),
        "persona": Flag(),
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
        account_level = not kwargs.get("persona")
        owner, _ = PlayerData.objects.get_or_create(account=actor.account)
        set_mute(
            owner=owner,
            muted_persona=person.persona,
            ic=ic,
            ooc=ooc,
            account_level=account_level,
        )
        scopes = "/".join(label for label, on in (("IC", ic), ("OOC", ooc)) if on)
        account_note = "account" if account_level else "this character only"
        return ActionResult(
            success=True, message=f"Muted {person.persona.name} ({scopes}; {account_note})."
        )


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
            + (" (all my characters)" if b.account_level else "")
            + (" - lifting" if b.pending_removal_at is not None else "")
            for b in _blocks_of(actor)
        ] or ["  (none)"]
        lines.append("|wMuted:|n")
        lines += [
            f"  {m.muted_persona.name}" + (" (all my characters)" if m.account_level else "")
            for m in _mutes_of(actor)
        ] or ["  (none)"]
        return ActionResult(success=True, message="\n".join(lines))
