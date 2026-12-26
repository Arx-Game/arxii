"""Shapes for what a fight names: its opponents, its allies and the objects in its room (#5350).

A fight here is the DECLARING combat encounter the actor is an active participant in. These are
local to the actions that name a fighter (``cast``, ``clash`` and the ``combat`` maneuvers), so
they live beside those actions and not in ``actions.inputs``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.inputs.shapes import Present, Shape, best_named, label_of, perceives
from actions.kwarg_parsing import id_kwarg
from world.conditions.services import passes_concealment_check
from world.scenes.name_search import names_reaching, worn_name

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.combat.models import CombatEncounter, CombatOpponent, CombatParticipant


def pk_of(value: object) -> int | None:
    """The number of a row, or None for a value that is no row."""
    return value.pk if hasattr(value, "pk") else None


def declaring_participant(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> CombatParticipant | None:
    """The actor's active participant in a DECLARING encounter, or None.

    None when the actor is not in a combat round that is taking declarations, which is how a
    cast outside a fight is told from one in it.
    """
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return None
    return (
        CombatParticipant.objects.filter(
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
            encounter__status=RoundStatus.DECLARING,
        )
        .select_related("encounter")
        .order_by("-encounter__created_at")
        .first()
    )


def _no_round(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> str | None:
    """Why no fighter can be named now, or None while a round takes the actor's declarations.

    The line the maneuvers' own gates give, so a closed round never reads as a name not found.
    """
    from actions.definitions.combat_maneuvers import not_in_round_message  # noqa: PLC0415

    return None if declaring_participant(actor) else not_in_round_message(actor)


def _encounter(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> CombatEncounter | None:
    participant = declaring_participant(actor)
    return None if participant is None else participant.encounter


@dataclass(frozen=True)
class ActiveOpponent(Shape):
    """An opponent of the actor's DECLARING fight that is still standing, by name or by a
    word of it ("thug" for Wharf Thug).

    The value is the ``CombatOpponent`` row. The web names one by ``<name>_id``.
    """

    def closed_to(self, actor: ObjectDB) -> str | None:
        return _no_round(actor)

    def _rows(self, actor: ObjectDB) -> list[CombatOpponent]:
        from world.combat.constants import OpponentStatus  # noqa: PLC0415
        from world.combat.models import CombatOpponent  # noqa: PLC0415

        encounter = _encounter(actor)
        if encounter is None:
            return []
        return list(
            CombatOpponent.objects.filter(encounter=encounter, status=OpponentStatus.ACTIVE)
        )

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row.pk == pk_of(value) for row in self._rows(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._rows(actor), lambda row: [row.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.combat.models import CombatOpponent  # noqa: PLC0415

        opponent_id = id_kwarg(raw_id)
        return (
            None if opponent_id is None else CombatOpponent.objects.filter(pk=opponent_id).first()
        )


@dataclass(frozen=True)
class ActiveAlly(Shape):
    """An active participant of the actor's DECLARING fight, by the name the actor may use.

    Typed, only a name that reaches the ally for the actor counts (``names_reaching``), so a
    masked ally answers only to the face worn. The start of a name or of a word of it is
    enough. The value is the ``CombatParticipant`` row.
    """

    def closed_to(self, actor: ObjectDB) -> str | None:
        return _no_round(actor)

    def _rows(self, actor: ObjectDB) -> list[CombatParticipant]:
        from world.combat.constants import ParticipantStatus  # noqa: PLC0415
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        encounter = _encounter(actor)
        if encounter is None:
            return []
        return list(
            CombatParticipant.objects.filter(
                encounter=encounter, status=ParticipantStatus.ACTIVE
            ).select_related("character_sheet__character")
        )

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row.pk == pk_of(value) for row in self._rows(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(
            text,
            self._rows(actor),
            lambda row: names_reaching(actor, row.character_sheet.character),
        )

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor)

    def label(self, value: object) -> str:
        """The face the ally wears, never ``str`` of the participant (which names the sheet)."""
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        if isinstance(value, CombatParticipant):
            return worn_name(value.character_sheet)
        return label_of(value)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        participant_id = id_kwarg(raw_id)
        return (
            None
            if participant_id is None
            else CombatParticipant.objects.filter(pk=participant_id).first()
        )


@dataclass(frozen=True)
class VolatileObject(Shape):
    """A volatile object (one that can be set off) in the actor's room, by name.

    Found as any object here is found, so ``keg-2`` picks the second keg; only one that carries
    the property that lets it detonate counts. The value is the object.
    """

    needs_room: ClassVar[bool] = True

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        from world.mechanics.services import volatile_object_property  # noqa: PLC0415

        return (
            isinstance(value, ObjectDB)
            and value.location == actor.location
            and volatile_object_property(value) is not None
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        return [
            each
            for each in Present().named(actor, text, bound)
            if isinstance(each, ObjectDB) and self.admits(actor, each, bound)
        ]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        room = actor.location
        if room is None:
            return []
        return [each for each in room.contents if self.admits(actor, each, bound)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return Present().lookup_id(actor, raw_id, suffix)


_ARTICLES = frozenset({"a", "an", "the"})


def _names_of_thing(thing: ObjectDB) -> list[str]:  # noqa: OBJECTDB_PARAM - any object
    """What a thing answers to: its key, the key without a leading article ("conjured wall"
    for "a conjured wall"), and each word of it, so ``wall`` finds it."""
    words = thing.key.split()
    bare = [word for word in words if word.lower() not in _ARTICLES]
    return [thing.key, " ".join(bare), *bare]


@dataclass(frozen=True)
class StrikeableThing(Shape):
    """A thing a fighter can strike in her room, by name: one that holds a durability property
    and has not broken (``things_to_strike``), such as a conjured wall.

    The value is the object. A thing with no durability is never offered, so a strike names
    only what can take damage, and a thing the fighter cannot perceive is not found.
    """

    needs_room: ClassVar[bool] = True

    def _things(self, actor: ObjectDB) -> list[ObjectDB]:
        from world.combat.services.thing_damage import things_to_strike  # noqa: PLC0415

        room = actor.location
        if room is None:
            return []
        in_room = {each.pk for each in room.contents}
        # A thing in the room is found as any thing is (``perceives``). A conjured wall's prop
        # has no place of its own: the challenge placed in this room is how it is reached, so
        # only the concealment on it is read.
        return [
            each
            for each in things_to_strike(room)
            if (
                perceives(actor, each)
                if each.pk in in_room
                else passes_concealment_check(actor, each)
            )
        ]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(each.pk == pk_of(value) for each in self._things(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._things(actor), _names_of_thing)

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._things(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        thing_id = id_kwarg(raw_id)
        return next((each for each in self._things(actor) if each.pk == thing_id), None)


@dataclass(frozen=True)
class ActiveClash(Shape):
    """A clash of the actor's DECLARING fight that is still going, named by the opponent in it.

    The value is the ``Clash`` row.
    """

    def closed_to(self, actor: ObjectDB) -> str | None:
        return _no_round(actor)

    def _rows(self, actor: ObjectDB) -> list[Any]:
        from world.combat.constants import ClashStatus  # noqa: PLC0415
        from world.combat.models import Clash  # noqa: PLC0415

        encounter = _encounter(actor)
        if encounter is None:
            return []
        return list(
            Clash.objects.filter(encounter=encounter, status=ClashStatus.ACTIVE).select_related(
                "npc_opponent"
            )
        )

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row.pk == pk_of(value) for row in self._rows(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._rows(actor), lambda row: [row.npc_opponent.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.combat.models import Clash  # noqa: PLC0415

        clash_id = id_kwarg(raw_id)
        return None if clash_id is None else Clash.objects.filter(pk=clash_id).first()
