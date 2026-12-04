"""The ``edit_details_box`` action: what one of the actor's faces shows (#5403).

The web persona editor and kit disguise editor converge here. The write is
``world.forms.services.details_editor.edit_details``, which scopes every id to the actor's own
character sheet; a ``DetailsEditError`` becomes the refusal, carrying its own ``user_message``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import HasCharacterSheetPrerequisite
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.forms.types import HiddenEdit, TraitEdit


def _optional_id(value: Any) -> int | None:
    """An id kwarg that may be empty. Anything else that is no id is refused."""
    from world.forms.services.details_editor import UnknownDetail  # noqa: PLC0415

    if value is None or value == "":
        return None
    number = id_kwarg(value)
    if number is None:
        raise UnknownDetail
    return number


def _entries(value: Any) -> list[dict[str, Any]]:
    from world.forms.services.details_editor import UnknownDetail  # noqa: PLC0415

    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
        raise UnknownDetail
    return value


def _trait_edits(value: Any) -> list[TraitEdit]:
    from world.forms.types import TraitEdit  # noqa: PLC0415

    return [
        TraitEdit(
            trait_id=_optional_id(entry.get("trait_id")),
            option_id=_optional_id(entry.get("option_id")),
            text=str(entry.get("text") or ""),
        )
        for entry in _entries(value)
    ]


def _hidden_edits(value: Any) -> list[HiddenEdit]:
    from world.forms.types import HiddenEdit  # noqa: PLC0415

    return [
        HiddenEdit(
            how=str(entry.get("how") or ""),
            trait_id=_optional_id(entry.get("trait_id")),
            marking_id=_optional_id(entry.get("marking_id")),
            scar_template_id=_optional_id(entry.get("scar_template_id")),
        )
        for entry in _entries(value)
    ]


@dataclass
class EditDetailsBoxAction(Action):
    """Save what one of the actor's personas, or its worn kit disguise, shows.

    Kwargs: ``persona_id`` (empty for the worn kit disguise); the claims ``species_id``,
    ``gender_id``, ``pronouns_id``, ``height_band_id`` and ``age``, where one left out is
    kept and an empty one unfills the line; ``traits`` (``trait_id``, ``option_id``,
    ``text``); ``hidden`` (one of ``trait_id``, ``marking_id`` or ``scar_template_id``,
    with ``how``).
    """

    key: str = "edit_details_box"
    name: str = "Edit Details"
    icon: str = "eye"
    category: str = "identity"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.forms.services.details_editor import (  # noqa: PLC0415
            CLAIM_NAMES,
            DetailsEditError,
            edit_details,
        )

        try:
            persona_id = _optional_id(kwargs.get("persona_id"))
            box = edit_details(
                actor.sheet_data,
                persona_id=persona_id,
                claims={name: _optional_id(kwargs[name]) for name in CLAIM_NAMES if name in kwargs},
                traits=_trait_edits(kwargs.get("traits")),
                hidden=_hidden_edits(kwargs.get("hidden")),
            )
        except DetailsEditError as exc:
            return ActionResult(success=False, message=exc.user_message)
        message = "Saved the kit disguise." if box.persona is None else f"Saved {box.persona.name}."
        return ActionResult(success=True, message=message, data={"persona_id": persona_id})
