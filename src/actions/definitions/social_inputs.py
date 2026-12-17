"""How the block, mute and friends lists name a face (#5350).

A row the actor already holds about a face (a block, a mute, a friendship) is named by the face
it is about: the name the row shows, in any case, even after a mask has come off, else a person
she can see, whose row about the face she named is the one meant. A person she can see but holds
no row about is not found, the same line as a name nobody bears.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.inputs.shapes import PersonSeen, Shape
from world.scenes.known_faces import rows_with_face_named

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Persona


@dataclass(frozen=True)
class FaceRow:
    """One row the actor holds about a face, and that face."""

    row: Any
    persona: Persona

    def __str__(self) -> str:
        return self.persona.name


@dataclass(frozen=True)
class OwnFaceRow(Shape):
    """A row the actor holds about a face, named by that face.

    ``scope`` reads the actor's own rows and ``face`` the face a row is about. The value is a
    ``FaceRow``. Two rows about one face are one: the first is kept.
    """

    scope: Callable[[ObjectDB], Any]
    face: Callable[[Any], Persona | None]

    def _rows(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[FaceRow]:
        found: dict[int, FaceRow] = {}
        for row in self.scope(actor):
            persona = self.face(row)
            if persona is not None:
                found.setdefault(persona.pk, FaceRow(row, persona))
        return list(found.values())

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return isinstance(value, FaceRow) and any(
            each.row.pk == value.row.pk for each in self._rows(actor)
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        mine = self._rows(actor)
        listed = rows_with_face_named(mine, text, face=lambda each: each.persona)
        if listed:
            return listed
        seen = {person.persona.pk for person in PersonSeen().named(actor, text, bound)}
        return [each for each in mine if each.persona.pk in seen]

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return self._rows(actor)

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        return None
