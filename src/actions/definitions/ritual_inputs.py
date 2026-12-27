"""Shapes for the rituals a character names (#5350)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.db.models import Q

from actions.definitions.row_inputs import RowByNumber
from actions.inputs.shapes import NamedRow, Shape
from actions.kwarg_parsing import id_kwarg
from world.magic.constants import ParticipationRule, RitualExecutionKind
from world.magic.models import AnimaRitualPerformance, Resonance, Ritual, Tradition
from world.magic.models.affinity import Affinity
from world.magic.models.sessions import RitualSession

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB


_ANIMA_WORD = "anima"
NONE_WORD = "none"


def _performable(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[Ritual]:
    """The rituals one character may perform alone: a rite, a ceremony, or her own anima ritual.

    A SCENE_ACTION ritual is somebody's personal anima ritual (#4451): only the character who
    knows it finds it here (#5280), so another character's ritual name never resolves.
    """
    return Ritual.objects.filter(
        Q(execution_kind__in=[RitualExecutionKind.SERVICE, RitualExecutionKind.CEREMONY])
        | Q(
            execution_kind=RitualExecutionKind.SCENE_ACTION,
            known_by_records__roster_entry__character_sheet_id=actor.pk,
        )
    )


def _session_rituals(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - a scope takes the actor
) -> QuerySet[Ritual]:
    """The rituals that take several people: formations, inductions and bilateral rites."""
    return Ritual.objects.filter(
        execution_kind__in=[RitualExecutionKind.SERVICE, RitualExecutionKind.FLOW],
        participation_rule__in=[
            ParticipationRule.FORMATION,
            ParticipationRule.INDUCTION,
            ParticipationRule.BILATERAL,
        ],
    )


@dataclass(frozen=True)
class RitualRow(NamedRow):
    """A ritual, by the name players are shown or the name on its row. The shown name comes
    first, so a numbered pick list prints it."""

    def _names(self, row: Any) -> list[str]:
        return list(dict.fromkeys([row.player_name, row.name]))


@dataclass(frozen=True)
class PerformableRitual(RitualRow):
    """A ritual the actor may perform alone, by name. Her own anima ritual also answers to
    ``anima``, whatever its authored name is."""

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        found = super().named(actor, text, bound)
        if found or text.strip().lower() != _ANIMA_WORD:
            return found
        from world.magic.services.anima import get_character_anima_ritual  # noqa: PLC0415

        own = get_character_anima_ritual(actor)
        return [] if own is None else [own]


PERFORMABLE_RITUAL = PerformableRitual(Ritual, _performable)
SESSION_RITUAL = RitualRow(Ritual, _session_rituals)
TRADITION = NamedRow(Tradition, lambda _actor: Tradition.objects.filter(is_active=True))
AFFINITY = NamedRow(Affinity, lambda _actor: Affinity.objects.all())
ANY_RESONANCE = NamedRow(Resonance, lambda _actor: Resonance.objects.all())


def _sheet_sessions(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[RitualSession]:
    """The sessions the actor leads or is invited to."""
    return RitualSession.objects.filter(
        Q(initiator_id=actor.pk) | Q(participants__character_sheet_id=actor.pk)
    ).distinct()


def _led_sessions(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[RitualSession]:
    return RitualSession.objects.filter(initiator_id=actor.pk)


ANY_SESSION = RowByNumber(RitualSession, _sheet_sessions)
LED_SESSION = RowByNumber(RitualSession, _led_sessions)


@dataclass(frozen=True)
class NoPick:
    """``none`` typed for a resonance slot: the slot is left empty."""

    pk: None = None

    def __str__(self) -> str:
        return NONE_WORD


@dataclass(frozen=True)
class ResonanceOrNone(Shape):
    """A resonance by name or number, or ``none`` for an empty slot. The value is the
    ``Resonance``, or ``NoPick``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, (Resonance, NoPick))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip()
        if typed.lower() == NONE_WORD:
            return [NoPick()]
        return ANY_RESONANCE.named(actor, text, bound)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        pk = id_kwarg(raw_id)
        return None if pk is None else Resonance.objects.filter(pk=pk).first()


@dataclass(frozen=True)
class WaitingRitual(Shape):
    """The newest ritual of a performer, named by the face worn in it, that waits for the actor's
    answer. The value is the ``AnimaRitualPerformance``."""

    def _waiting(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[AnimaRitualPerformance]:
        from world.magic.services.anima_ritual_endorsement import (  # noqa: PLC0415
            pending_endorsements_for,
        )

        sheet = actor.character_sheet
        return [] if sheet is None else list(pending_endorsements_for(sheet))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if not isinstance(value, AnimaRitualPerformance):
            return False
        return any(row.pk == value.pk for row in self._waiting(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.scenes.known_faces import rows_with_face_named  # noqa: PLC0415

        waiting = rows_with_face_named(
            self._waiting(actor), text, face=lambda row: row.performer_persona
        )
        return waiting[:1]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._waiting(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        pk = id_kwarg(raw_id)
        return next((row for row in self._waiting(actor) if row.pk == pk), None)


@dataclass(frozen=True)
class HonoredFace(Shape):
    """The face a rite honors, by its name, held by anyone and in any state: honoring is not
    limited by presence or life, so a posthumous honoree is found. The value is the
    ``Persona``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.scenes.models import Persona  # noqa: PLC0415

        return isinstance(value, Persona) and value.pk is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.scenes.known_faces import faces_named  # noqa: PLC0415

        return faces_named(text)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.scenes.models import Persona  # noqa: PLC0415

        pk = id_kwarg(raw_id)
        return None if pk is None else Persona.objects.filter(pk=pk).first()
