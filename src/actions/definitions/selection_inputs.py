"""What a pending selection's option is typed as (#2665, #5350).

``select <option>`` names an option of one of the actor's unresolved selections by its number in
the list (``select`` prints it) or by its id or label. The value is the selection and the option
id, so an act that resolves it never reads the options a second time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused, RefusalReason
from actions.inputs.shapes import Shape, best_named
from world.combat.models import PendingSelection

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass(frozen=True)
class SelectionChoice:
    """One option of one pending selection."""

    selection: PendingSelection
    option_id: str
    label: str

    def __str__(self) -> str:
        return self.label


def pending_selections(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[PendingSelection]:
    """The actor's unresolved selections, oldest first."""
    sheet = actor.character_sheet
    if sheet is None:
        return []
    return list(
        PendingSelection.objects.filter(
            participant__character_sheet=sheet, resolved_at__isnull=True
        ).select_related("target_opponent", "encounter", "participant")
    )


class PendingOption(Shape):
    """An option of one of the actor's pending selections, by its number or its id or label.

    A number counts the options of each selection from one, and the first selection that has
    that many answers. With nothing pending the typed word is refused as a state, never as a
    name that was not found.
    """

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        if not isinstance(value, SelectionChoice):
            return False
        mine = {each.pk for each in pending_selections(actor)}
        return value.selection.pk in mine

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        selections = pending_selections(actor)
        if not selections:
            raise InputRefused(TARGET_UNAVAILABLE_MESSAGE, RefusalReason.NO_PENDING_SELECTION)
        typed = text.strip()
        choices = [
            SelectionChoice(sel, str(option["id"]), str(option["label"]))
            for sel in selections
            for option in sel.options_json
        ]
        if typed.isascii() and typed.isdigit():
            for sel in selections:
                if 1 <= int(typed) <= len(sel.options_json):
                    option = sel.options_json[int(typed) - 1]
                    return [SelectionChoice(sel, str(option["id"]), str(option["label"]))]
            return []
        return best_named(typed, choices, lambda each: [each.option_id, each.label])

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        return None
