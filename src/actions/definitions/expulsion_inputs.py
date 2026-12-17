"""What ``expel/lift`` is typed with (#2989, #5350).

``BarHere`` finds one of the active re-entry bars of the actor's room by the name of the one it
holds out: the face it was made against, whatever that character wears now, and the character's
own name only where the actor may know it (``world.npc_services.expulsion_services``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.npc_services.models import ExpulsionBar


@dataclass(frozen=True)
class BarredOne:
    """An active bar and what the actor calls the one it holds out.

    A list of several prints the label, never the bar, so a face is never named by its
    character's real name.
    """

    bar: ExpulsionBar
    label: str

    def __str__(self) -> str:
        return self.label


def _active_bar_here(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    bar_id: int,
) -> ExpulsionBar | None:
    from world.npc_services.models import ExpulsionBar  # noqa: PLC0415

    room = actor.location
    if room is None:
        return None
    return (
        ExpulsionBar.objects.filter(pk=bar_id, lifted_at__isnull=True, room__objectdb=room)
        .select_related("barred_sheet")
        .first()
    )


@dataclass(frozen=True)
class BarHere(Shape):
    """An active expulsion bar in the actor's room, named by the one it holds out.

    The value is a ``BarredOne``. The web sends the bar's number under ``<name>_id``.
    """

    needs_room: ClassVar[bool] = True

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if not isinstance(value, BarredOne) or value.bar.pk is None:
            return False
        return _active_bar_here(actor, value.bar.pk) is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.npc_services.expulsion_services import bars_named  # noqa: PLC0415

        room = actor.location
        if room is None or not text.strip():
            return []
        return [BarredOne(bar, label) for bar, label in bars_named(actor, room, text)]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.npc_services.expulsion_services import bar_label  # noqa: PLC0415
        from world.npc_services.models import ExpulsionBar  # noqa: PLC0415

        room = actor.location
        profile = RoomProfile.objects.filter(objectdb=room).first() if room is not None else None
        if profile is None:
            return []
        bars = ExpulsionBar.objects.filter(room=profile, lifted_at__isnull=True).select_related(
            "barred_sheet"
        )
        return [BarredOne(bar, bar_label(actor, bar)) for bar in bars]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.npc_services.expulsion_services import bar_label  # noqa: PLC0415

        bar_id = id_kwarg(raw_id)
        bar = None if bar_id is None else _active_bar_here(actor, bar_id)
        return None if bar is None else BarredOne(bar, bar_label(actor, bar))
