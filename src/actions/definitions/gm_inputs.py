"""What the ``gm`` command is typed with (#2004, #5350).

``GMStandoffGroup`` finds a group of the standoff in the GM's room, and only for a GM of
that encounter, so a typed name cannot be used to learn who stands in a fight. The web sends
the same rows by number under the input's usual key.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import acting_account, id_kwarg
from world.standoffs.models import StandoffGroup

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


def as_target(value: Any) -> dict[str, Any]:
    """The character a ``RealPerson`` input found, under ``target``: the key a GM action's
    body (and the web GM panel, which sends the character's number there) reads."""
    return {"target": value.character}


def _groups_run_by(actor: ObjectDB) -> list[StandoffGroup]:  # noqa: OBJECTDB_PARAM - the actor
    """The groups of the standoff in the actor's room, when the actor may rule on it."""
    from actions.definitions.standoff_views import room_standoff_encounter  # noqa: PLC0415
    from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415

    encounter = room_standoff_encounter(actor)
    account = acting_account(actor, {}) or resolve_account_or_none(actor)
    if encounter is None or account is None:
        return []
    scene = encounter.scene
    if not account.is_staff and not (scene is not None and scene.is_gm(account)):
        return []
    return list(encounter.standoff_groups.select_related("creature_template"))


@dataclass(frozen=True)
class GMStandoffGroup(Shape):
    """A group of the standoff here, by its number or its creature's name."""

    needs_room: ClassVar[bool] = True

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return isinstance(value, StandoffGroup) and any(
            group.pk == value.pk for group in _groups_run_by(actor)
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        typed = text.strip().lstrip("#")
        groups = _groups_run_by(actor)
        if typed.isascii() and typed.isdigit():
            by_number = [group for group in groups if group.pk == int(typed)]
            if by_number:
                return by_number
        return best_named(text, groups, lambda group: [group.creature_template.name])

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return _groups_run_by(actor)

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        group_id = id_kwarg(raw_id)
        return next((group for group in _groups_run_by(actor) if group.pk == group_id), None)
