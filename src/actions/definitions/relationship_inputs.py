"""Shapes for the person a tie verb names (#5350).

A tie is between faces (#5403). ``TieWithFace`` is the person in front of the actor, or a bonded
companion: what ``declare``, ``plus`` and ``neg`` act on. ``OwnTie`` is one of the actor's own ties
by the name written on it, worn now or not, falling back to the person in front when no tie
exists yet: what every other verb names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist

from actions.inputs.shapes import Shape
from core.plain_names import called

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.companions.models import Companion
    from world.relationships.models import CharacterRelationship
    from world.scenes.models import Persona


@dataclass(frozen=True)
class TieSubject:
    """Who a tie verb is about: the actor's own tie when one exists, and the face in front or the
    companion the line names."""

    label: str
    side: CharacterRelationship | None = None
    persona: Persona | None = None
    companion: Companion | None = None

    def __str__(self) -> str:
        return self.label


def _face_of(target: Any) -> tuple[Persona | None, Companion | None] | None:
    """The face ``target`` shows, or the companion it is; None when it is neither."""
    from world.relationships.faces import presented_face  # noqa: PLC0415

    companion = target.companion_rows.filter(released_at__isnull=True).first()
    if companion is not None:
        return None, companion
    try:
        sheet = target.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None
    face = None if sheet is None else presented_face(sheet)
    return None if face is None else (face, None)


def _in_front(actor: ObjectDB, text: str) -> tuple[Persona | None, Companion | None] | None:
    """The one person here that ``text`` names, as a face or a companion."""
    found = actor.search(text, quiet=True)
    return _face_of(found[0]) if len(found) == 1 else None


@dataclass(frozen=True)
class TieWithFace(Shape):
    """The person in front of the actor: the face they wear now, or a bonded companion."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, TieSubject) and value.side is None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        found = _in_front(actor, text)
        if found is None:
            return []
        persona, companion = found
        return [TieSubject(text.strip(), persona=persona, companion=companion)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


@dataclass(frozen=True)
class OwnTie(Shape):
    """One of the actor's own ties by the name written on it, even when that face is not worn or
    not here. Between two ties, the one about the face in front wins, then the one held by the
    face the actor wears. With no tie, the face in front is returned so a verb that starts a tie
    can. A number names the tie by its row, as ``relationship`` lists it for ``show``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, TieSubject)

    def _sides(self, actor: ObjectDB) -> list[CharacterRelationship]:
        from world.relationships.faces import presented_face  # noqa: PLC0415
        from world.relationships.models import CharacterRelationship  # noqa: PLC0415

        sheet = actor.sheet_data
        worn = presented_face(sheet)
        return sorted(
            CharacterRelationship.objects.filter(source=sheet)
            .select_related("target_persona", "target_companion")
            .order_by("-updated_at"),
            key=lambda side: worn is None or side.source_persona_id != worn.pk,
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().removeprefix("#")
        sides = self._sides(actor)
        if typed.isascii() and typed.isdigit():
            row = next((side for side in sides if side.pk == int(typed)), None)
            return [] if row is None else [TieSubject(row.target_name, side=row)]
        found = _in_front(actor, typed)
        persona, companion = found if found is not None else (None, None)
        if companion is not None:
            side = next((s for s in sides if s.target_companion_id == companion.pk), None)
            return [TieSubject(typed, side=side, companion=companion)]
        in_front = [s for s in sides if persona is not None and s.target_persona_id == persona.pk]
        named = called(sides, typed, lambda s: [s.target_name])
        both = [s for s in named if s in in_front]
        side = next(iter(both or named or in_front), None)
        if side is None and persona is None:
            return []
        return [TieSubject(typed, side=side, persona=persona)]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return [TieSubject(side.target_name, side=side) for side in self._sides(actor)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None
