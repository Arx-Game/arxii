"""Quirk authoring actions: write, change and delete a like or a hang-up (#5381).

Thin REGISTRY Actions over ``world.quirks.services``; the web ``QuirkViewSet`` and the
telnet ``CmdQuirk`` converge on ``action.run()`` (ADR-0001), as the goal actions do.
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


def _own_quirk(sheet: CharacterSheet, quirk_id: object) -> Quirk | None:
    """The character's own quirk with this id, or None: another character's is not found."""
    from world.quirks.models import Quirk  # noqa: PLC0415

    if not isinstance(quirk_id, int):
        return None
    return Quirk.objects.filter(pk=quirk_id, character=sheet).first()


@dataclass
class CreateQuirkAction(Action):
    """Write a new like or hang-up for the character (#5381)."""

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
