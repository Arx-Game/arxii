"""The ``edit_details_box`` action: what one of the actor's faces shows (#5403).

The web persona editor converges here, opened also for the persona a worn kit disguise is
worn as. The write is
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


#: A trait entry's option key: sent empty it clears the option, left out it keeps it.
_OPTION_KEY = "option_id"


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


def _sent_words(entry: dict[str, Any], key: str) -> str | None:
    """The words an entry sends: None when it sends none, "" when it blanks them."""
    if key not in entry:
        return None
    return str(entry[key] or "")


def _trait_edits(value: Any) -> list[TraitEdit]:
    from world.forms.types import TraitEdit  # noqa: PLC0415

    return [
        TraitEdit(
            trait_id=_optional_id(entry.get("trait_id")),
            option_id=_optional_id(entry.get("option_id")),
            sends_option=_OPTION_KEY in entry,
            text=_sent_words(entry, "text"),
        )
        for entry in _entries(value)
    ]


def _hidden_edits(value: Any) -> list[HiddenEdit]:
    from world.forms.types import HiddenEdit  # noqa: PLC0415

    return [
        HiddenEdit(
            how=_sent_words(entry, "how"),
            trait_id=_optional_id(entry.get("trait_id")),
            marking_id=_optional_id(entry.get("marking_id")),
            scar_template_id=_optional_id(entry.get("scar_template_id")),
            corruption_condition_id=_optional_id(entry.get("corruption_condition_id")),
        )
        for entry in _entries(value)
    ]


@dataclass
class EditDetailsBoxAction(Action):
    """Save what one of the actor's personas shows.

    Kwargs: ``persona_id`` (empty for the persona the worn kit disguise is worn as); the
    claims ``species_id``, ``gender_id``, ``pronouns_id``, ``height_band_id`` and ``age``;
    ``traits`` (``trait_id``, ``option_id``, ``text``); ``hidden`` (one of ``trait_id``,
    ``marking_id``, ``scar_template_id`` or ``corruption_condition_id``, with ``how``). A
    claim, an ``option_id``, a ``text`` or a ``how`` left out is kept; an empty one clears it.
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
        from core_management.permissions import is_staff_observer  # noqa: PLC0415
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
                all_heights=is_staff_observer(actor),
            )
        except DetailsEditError as exc:
            return ActionResult(success=False, message=exc.user_message)
        message = f"Saved {box.persona.name}."
        return ActionResult(success=True, message=message, data={"persona_id": persona_id})
