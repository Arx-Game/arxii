"""Shapes for what a cast names: techniques, threads, resonances, targets and positions (#5350).

Local to the actions that cast, clash and pull, so they live beside those actions and not in
``actions.inputs``. Each one wraps a rule that already existed in a command or a service
(``commands.utils.thread_lookup``, ``castable_technique_named``, the held-resonance lookup); none
writes a refusal, because ``bind_inputs`` words the shared lines.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.definitions.fight_shapes import (
    ActiveAlly,
    ActiveOpponent,
    VolatileObject,
    declaring_participant,
    pk_of,
)
from actions.inputs.shapes import KnownTechnique, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from world.scenes.known_faces import known_persona, rows_with_face_named
from world.scenes.name_search import names_reaching, people_here, worn_persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.magic.models import Resonance, Technique, Thread


@dataclass(frozen=True)
class CastableTechnique(KnownTechnique):
    """A technique the actor can cast now: one she knows, and in a fight she is declaring in,
    the Audere ultimate she has readied (#4098).

    Outside a declaring round an ultimate is not castable, so it is not found there.
    """

    def _ultimate(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> Technique | None:
        from world.magic.services.ultimates import readied_ultimate  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None or declaring_participant(actor) is None:
            return None
        readied = readied_ultimate(sheet)
        return None if readied is None else readied.technique

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        ultimate = self._ultimate(actor)
        if ultimate is not None and pk_of(value) == ultimate.pk:
            return True
        return super().admits(actor, value, bound)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        found = super().named(actor, text, bound)
        if found:
            return found
        ultimate = self._ultimate(actor)
        wanted = text.strip().lower()
        if ultimate is not None and wanted and ultimate.name.lower() == wanted:
            return [ultimate]
        return []


def _active_threads(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[Thread]:
    from commands.utils.thread_lookup import active_threads  # noqa: PLC0415

    sheet = actor.character_sheet
    return [] if sheet is None else active_threads(sheet)


@dataclass(frozen=True)
class OwnThread(Shape):
    """A live thread of the actor, by its own name, its anchor's name or its number.

    The names a thread answers to are those ``threads`` prints (``find_thread``). Several threads
    sharing a name are all returned, so the player is given the numbered list and can narrow by
    number. The value is the ``Thread``.
    """

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row.pk == pk_of(value) for row in _active_threads(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from commands.utils.thread_lookup import _names_of, anchor_labels  # noqa: PLC0415

        typed = text.strip()
        threads = _active_threads(actor)
        if typed.isdigit():
            return [row for row in threads if row.pk == int(typed)]
        anchors = anchor_labels(threads)
        return [row for row in threads if typed.lower() in _names_of(row, anchors[row.pk])]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return _active_threads(actor)

    def label(self, value: object) -> str:
        """The thread as ``threads`` lists it, so a list of matches prints names it answers to."""
        from commands.utils.thread_lookup import anchor_labels, thread_label  # noqa: PLC0415
        from world.magic.models import Thread  # noqa: PLC0415

        if not isinstance(value, Thread):
            return super().label(value)
        return thread_label(value, anchor_labels([value])[value.pk])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        thread_id = id_kwarg(raw_id)
        return next((row for row in _active_threads(actor) if row.pk == thread_id), None)


@dataclass(frozen=True)
class HeldResonance(Shape):
    """A resonance in the actor's aura, by name. The value is the ``Resonance``."""

    def _held(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[Resonance]:
        from world.magic.models import CharacterResonance  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return []
        return [
            row.resonance
            for row in CharacterResonance.objects.filter(character_sheet=sheet).select_related(
                "resonance"
            )
        ]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row.pk == pk_of(value) for row in self._held(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        wanted = text.strip().lower()
        return [row for row in self._held(actor) if row.name.lower() == wanted]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._held(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.magic.models import Resonance  # noqa: PLC0415

        resonance_id = id_kwarg(raw_id)
        return None if resonance_id is None else Resonance.objects.filter(pk=resonance_id).first()


@dataclass(frozen=True)
class AnyResonance(Shape):
    """A resonance by name or number, held or not: whether she may use it is the rules' call.

    ``variant=<resonance>`` and the resonance a ``givein`` names read it; the cast refuses a
    resonance its Gift's thread lacks, and giving in refuses one that is not kindled.
    """

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.magic.models import Resonance  # noqa: PLC0415

        return isinstance(value, Resonance)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.magic.models import Resonance  # noqa: PLC0415

        wanted = text.strip().lstrip("#")
        if not wanted:
            return []
        if wanted.isascii() and wanted.isdigit():
            by_number = list(Resonance.objects.filter(pk=int(wanted)))
            if by_number:
                return by_number
        return list(Resonance.objects.filter(name__iexact=wanted))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.magic.models import Resonance  # noqa: PLC0415

        resonance_id = id_kwarg(raw_id)
        return None if resonance_id is None else Resonance.objects.filter(pk=resonance_id).first()


@dataclass(frozen=True)
class FuryTierNamed(Shape):
    """A fury tier by its name (spaces as typed) or its depth. The value is the ``FuryTier``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.magic.models import FuryTier  # noqa: PLC0415

        return isinstance(value, FuryTier)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.magic.models import FuryTier  # noqa: PLC0415

        wanted = text.strip()
        if not wanted:
            return []
        # An underscore for a space (lose_yourself) is the spelling this took before spaces were
        # read as typed.
        tier = FuryTier.objects.filter(name__iexact=wanted.replace("_", " ")).first()
        if tier is None and wanted.isdigit():
            tier = FuryTier.objects.filter(depth=int(wanted)).first()
        return [] if tier is None else [tier]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        from world.magic.models import FuryTier  # noqa: PLC0415

        return list(FuryTier.objects.order_by("depth"))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.magic.models import FuryTier  # noqa: PLC0415

        tier_id = id_kwarg(raw_id)
        return None if tier_id is None else FuryTier.objects.filter(pk=tier_id).first()


@dataclass(frozen=True)
class PositionHere(Shape):
    """A position in the actor's room, by name. The value is the ``Position``."""

    needs_room: ClassVar[bool] = True

    def _rows(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[Any]:
        from world.areas.positioning.models import Position  # noqa: PLC0415

        room = actor.location
        return [] if room is None else list(Position.objects.filter(room=room))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row.pk == pk_of(value) for row in self._rows(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        wanted = text.strip().lower()
        return [row for row in self._rows(actor) if row.name.lower() == wanted]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        position_id = id_kwarg(raw_id)
        return next((row for row in self._rows(actor) if row.pk == position_id), None)


@dataclass(frozen=True)
class ScenePersona(Shape):
    """A face that took part in the active scene of the actor's room (#5288).

    What ``cast ... at <name>`` names outside a fight: a character who has not posed is not
    addressable yet. The value is the ``Persona``.
    """

    needs_room: ClassVar[bool] = True
    web_suffixes: ClassVar[tuple[str, ...]] = ("persona_id",)

    def _faces(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[Any]:
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        scene = get_active_scene(actor.location)
        return [] if scene is None else scene.persona_handler.took_part_personas()

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row.pk == pk_of(value) for row in self._faces(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        faces = self._faces(actor)
        named = rows_with_face_named(faces, text, face=lambda row: row)
        if named:
            return named
        # A part of a name reaches only somebody here, by the face worn now.
        here = {
            worn.pk: person
            for person in people_here(actor, actor.location)
            if (worn := worn_persona(person)) is not None
        }
        return best_named(
            text,
            [row for row in faces if row.pk in here],
            lambda row: names_reaching(actor, here[row.pk]),
        )

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._faces(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return known_persona(id_kwarg(raw_id))


@dataclass(frozen=True)
class CastTarget(Shape):
    """What a cast is aimed at, read from the technique and from where the actor is.

    In a fight she is declaring in, the technique's own targeting relationship decides: an
    enemy technique takes an opponent (``CombatOpponent``), else a volatile object in the room;
    an ally or self technique takes a fellow fighter (``CombatParticipant``). Out of a fight it
    takes a face that took part in the scene (``Persona``). The web names each kind under its own
    key: ``<name>_opponent_id``, ``<name>_ally_id``, ``<name>_object_id``, ``<name>_persona_id``.
    """

    technique_input: str = "technique"
    web_suffixes: ClassVar[tuple[str, ...]] = ("opponent_id", "ally_id", "object_id", "persona_id")

    @property
    def reads(self) -> tuple[str, ...]:
        return (self.technique_input,)

    def _enemy(self, bound: dict[str, Any]) -> bool:
        from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415
        from world.magic.services.targeting import derive_target_relationship  # noqa: PLC0415

        technique = bound.get(self.technique_input)
        if technique is None:
            return False
        return derive_target_relationship(technique) == ConditionTargetKind.ENEMY

    def _shapes(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Shape]:
        if declaring_participant(actor) is None:
            return [ScenePersona()]
        if self._enemy(bound):
            return [ActiveOpponent(), VolatileObject()]
        return [ActiveAlly()]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(each.admits(actor, value, bound) for each in self._shapes(actor, bound))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        for each in self._shapes(actor, bound):
            found = each.named(actor, text, bound)
            if found:
                return found
        return []

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        rows: list[Any] = []
        for each in self._shapes(actor, bound):
            rows.extend(each.offered(actor, bound) or [])
        return rows

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        by_suffix: dict[str, Shape] = {
            "opponent_id": ActiveOpponent(),
            "ally_id": ActiveAlly(),
            "object_id": VolatileObject(),
            "persona_id": ScenePersona(),
        }
        return by_suffix[suffix].lookup_id(actor, raw_id, "id")


__all__ = [
    "AnyResonance",
    "CastTarget",
    "CastableTechnique",
    "FuryTierNamed",
    "HeldResonance",
    "OwnThread",
    "PositionHere",
    "ScenePersona",
]
