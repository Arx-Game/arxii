"""Quirk authoring actions: write, change and delete a like or a struggle, and write the
note on one use in an entry's record (#5381).

Thin REGISTRY Actions over ``world.quirks.services`` and ``world.quirks.check_context``;
the web ``QuirkViewSet`` / ``TaggedCheckViewSet`` and the telnet ``CmdQuirk`` / ``CmdGoal``
converge on ``action.run()`` (ADR-0001), as the goal actions do.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.quirks.models import Quirk

_QUIRK_ID = "quirk_id"
_TAGGED_CHECK_ID = "tagged_check_id"


def _own_quirk(sheet: CharacterSheet, quirk_id: object) -> Quirk | None:
    """The character's own quirk with this id, or None: another character's is not found."""
    from world.quirks.models import Quirk  # noqa: PLC0415

    if not isinstance(quirk_id, int):
        return None
    return Quirk.objects.filter(pk=quirk_id, character=sheet).first()


@dataclass
class CreateQuirkAction(Action):
    """Write a new like or struggle for the character (#5381)."""

    key: str = "create_quirk"
    name: str = "Add a Quirk"
    icon: str = "sparkles"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.quirks.services import clean_quirk_visibility, create_quirk  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        try:
            quirk = create_quirk(
                character=actor.sheet_data,
                kind=kwargs.get("kind") or "",
                name=kwargs.get("name") or "",
                description=kwargs.get("description") or "",
                visibility=clean_quirk_visibility(kwargs),
            )
        except QuirkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{quirk.get_kind_display()} added: {quirk.name}.",
            data={_QUIRK_ID: quirk.pk},
        )


@dataclass
class UpdateQuirkAction(Action):
    """Change one of the character's own quirks: its words, its status, who can see it."""

    key: str = "update_quirk"
    name: str = "Change a Quirk"
    icon: str = "pencil"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.quirks.services import clean_quirk_visibility, update_quirk  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        quirk = _own_quirk(actor.sheet_data, kwargs.get(_QUIRK_ID))
        try:
            if quirk is None:
                raise QuirkError.unknown_quirk()
            update_quirk(
                quirk,
                name=kwargs.get("name"),
                description=kwargs.get("description"),
                status=kwargs.get("status"),
                visibility=clean_quirk_visibility(kwargs),
            )
        except QuirkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{quirk.get_kind_display()} changed: {quirk.name}.",
            data={_QUIRK_ID: quirk.pk},
        )


@dataclass
class DeleteQuirkAction(Action):
    """Delete one of the character's own quirks, when it has no record on it (#5381)."""

    key: str = "delete_quirk"
    name: str = "Delete a Quirk"
    icon: str = "trash"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.quirks.services import delete_quirk  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        quirk = _own_quirk(actor.sheet_data, kwargs.get(_QUIRK_ID))
        try:
            if quirk is None:
                raise QuirkError.unknown_quirk()
            label, name = quirk.get_kind_display(), quirk.name
            delete_quirk(quirk)
        except QuirkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"{label} deleted: {name}.")


@dataclass
class AnnotateTaggedCheckAction(Action):
    """Write the player's note on one use in their own character's record (#5381 ruling 16).

    Kwargs: ``tagged_check_id`` and ``note`` (free text of any length, replaced whole; blank
    clears it). The record must be the actor's own: another character's is not found, the
    refusal a record that does not exist gets.
    """

    key: str = "annotate_tagged_check"
    name: str = "Write a Note on a Record"
    icon: str = "pencil"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.quirks.check_context import set_tagged_check_note  # noqa: PLC0415
        from world.quirks.models import TaggedCheck  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        record_id = kwargs.get(_TAGGED_CHECK_ID)
        record = (
            TaggedCheck.objects.filter(pk=record_id, character=actor.sheet_data).first()
            if isinstance(record_id, int)
            else None
        )
        if record is None:
            return ActionResult(success=False, message=QuirkError.unknown_record().user_message)
        note = kwargs.get("note")
        set_tagged_check_note(record, note if isinstance(note, str) else "")
        return ActionResult(
            success=True,
            message="Note written." if record.note else "Note cleared.",
            data={_TAGGED_CHECK_ID: record.pk},
        )
