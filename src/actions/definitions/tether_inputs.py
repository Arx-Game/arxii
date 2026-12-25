"""How the Sineater's lines name the Sinner they answer (#5350, #1343).

Declining a plea, bracing against a darkening and a rescue each answer a Sinner the Sineater has
something waiting from: a plea, an offer, a bond. The Sinner is named among those only, by the
face a person she can see wears; the web names one by the Sinner's character sheet number. With
nothing waiting at all the line is the shared state refusal and names the reason, so a name is
never reported not found when the real answer is that nothing is there to answer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused, RefusalReason
from actions.inputs.shapes import PersonSeen, Shape, label_of
from actions.kwarg_parsing import id_kwarg
from world.character_sheets.models import CharacterSheet
from world.relationships.faces import knows_who_wears
from world.scenes.name_search import worn_name

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass(frozen=True)
class SinnerWaiting(Shape):
    """A Sinner the actor has something waiting from.

    ``sinners`` reads the Sinner sheets the actor may answer, and ``nothing`` is the reason
    given when there are none. The value is the Sinner's ``CharacterSheet``.

    ``by_known_face`` leaves out a Sinner whose face the actor cannot place (#5765). It is for
    what the Sinner did not send, a bond: to list or accept the mask would say who wears it.
    """

    sinners: Callable[[ObjectDB], list[CharacterSheet]]
    nothing: RefusalReason
    by_known_face: bool = False

    def _nameable(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[CharacterSheet]:
        sinners = self.sinners(actor)
        if not self.by_known_face:
            return sinners
        return [sheet for sheet in sinners if knows_who_wears(actor.sheet_data, sheet)]

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return any(sheet == value for sheet in self._nameable(actor))

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        if not self.sinners(actor):
            raise InputRefused(TARGET_UNAVAILABLE_MESSAGE, self.nothing)
        seen = {person.character.pk for person in PersonSeen().named(actor, text, bound)}
        return [sheet for sheet in self._nameable(actor) if sheet.pk in seen]

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return self._nameable(actor)

    def label(self, value: object) -> str:
        """The face the Sinner wears, never the sheet's own name."""
        return worn_name(value) if isinstance(value, CharacterSheet) else label_of(value)

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        sheet_id = id_kwarg(raw_id)
        return next((sheet for sheet in self._nameable(actor) if sheet.pk == sheet_id), None)
