"""A shape is one rule for what an input may be (#5350).

``admits`` is the rule. ``named`` matches typed text among what ``admits`` passes, so a
concealed character is never listed or counted. ``offered`` is the web picker's list, built
from the same rule, and None for a shape with no local list. ``lookup_id`` reads a web id; the
check that follows is always ``admits``, so an id for something the actor may not reach reads
like an id nobody has. A fourth rule method is a warning sign.

``bound`` holds the inputs already resolved, so ``WornBy("owner")`` can read the owner.
The person shapes wrap the three person services of ADR-5403-C and never reimplement them:
``PersonSeen`` wraps ``world.scenes.name_search``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.kwarg_parsing import id_kwarg
from actions.types import PersonInput
from world.conditions.services import can_perceive
from world.items.models import ItemInstance
from world.items.services.appearance import visible_worn_items_for
from world.scenes.known_faces import known_persona
from world.scenes.name_search import (
    face_called,
    face_reaches,
    finds_by_real_name,
    matches_typed_name,
    shown_name,
    worn_persona,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from world.magic.models import Technique


def _web_ref(actor: ObjectDB, raw_id: object) -> ObjectDB | None:
    """The object a web id reaches for ``actor`` (``character_for_web_ref``), or None."""
    from actions.target_resolution import character_for_web_ref  # noqa: PLC0415

    return character_for_web_ref(actor, object_id=raw_id)


def perceives(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a thing or character near the actor
) -> bool:
    """``can_perceive``, with the exemption today's room search gives (``_perceived_by``).

    Staff, and a GM acting as one, find a concealed character as they find one by real name,
    so their tools can name a hidden character. Where the target is is still checked.
    """
    if finds_by_real_name(actor):
        return target.location in (actor.location, actor)
    return can_perceive(actor, target)


def label_of(value: object) -> str:
    """What the actor sees ``value`` called: the face worn, an item's name, a technique's."""
    if isinstance(value, PersonInput):
        return value.persona.name
    if isinstance(value, ObjectDB):
        return shown_name(value)
    if isinstance(value, ItemInstance):
        return value.display_name
    from world.magic.models import Technique  # noqa: PLC0415

    return value.name if isinstance(value, Technique) else str(value)


def best_named[T](wanted: str, rows: Iterable[T], names: Callable[[T], Iterable[str]]) -> list[T]:
    """The rows called ``wanted`` (any case), else the rows with a name it starts."""
    wanted = wanted.strip().lower()
    if not wanted:
        return []
    listed = [(row, [name.lower() for name in names(row)]) for row in rows]
    exact = [row for row, called in listed if wanted in called]
    if exact:
        return exact
    return [row for row, called in listed if any(name.startswith(wanted) for name in called)]


class Shape(ABC):
    """The rule for one kind of target or tool."""

    # The suffix the web sends an id under: ``<input name>_<suffix>``.
    web_suffix: ClassVar[str] = "id"
    # Whether the shape reads the actor's room, so an actor in none is refused.
    needs_room: ClassVar[bool] = False

    @property
    def reads(self) -> tuple[str, ...]:
        """The names of the inputs this shape reads from ``bound``. An action declares each
        of them before the input that holds this shape."""
        return ()

    @abstractmethod
    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        """Whether ``value`` is something this input may be for ``actor``."""

    @abstractmethod
    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        """What typed ``text`` names among what ``admits`` passes."""

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        """The web picker's list, or None for a shape with no local list."""
        return None

    @abstractmethod
    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
    ) -> object | None:
        """The row a web id names, or None for an id nobody has. Not yet checked by
        ``admits``."""


@dataclass(frozen=True)
class Here(Shape):
    """The actor's own room."""

    needs_room: ClassVar[bool] = True

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        room = actor.location
        return room is not None and isinstance(value, ObjectDB) and value.pk == room.pk

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        room = actor.location
        if room is None:
            return []
        return best_named(text, [room], lambda each: ["here", each.key])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        room = actor.location
        return [] if room is None else [room]

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> object | None:
        return _web_ref(actor, raw_id)


def _characters_in_view(actor: ObjectDB) -> list[ObjectDB]:
    """Characters in the actor's room the actor perceives, themself included."""
    room = actor.location
    if room is None:
        return []
    return [
        each
        for each in room.contents
        if worn_persona(each) is not None and (each.pk == actor.pk or perceives(actor, each))
    ]


def _called(actor: ObjectDB, typed: str, character: ObjectDB) -> bool:
    """Whether ``typed`` is a name of ``character`` for ``actor``, or the start of one.

    The face worn always answers to its name. The real name answers only where
    ``matches_typed_name`` lets the whole name reach the actor.
    """
    wanted = typed.strip().lower()
    face = worn_persona(character)
    if face is not None and face.name.lower().startswith(wanted):
        return True
    return character.key.lower().startswith(wanted) and matches_typed_name(
        actor, character, character.key
    )


@dataclass(frozen=True)
class Present(Shape):
    """Anything in the actor's room the actor perceives, themself included."""

    needs_room: ClassVar[bool] = True

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        room = actor.location
        if room is None or not isinstance(value, ObjectDB) or value.pk == room.pk:
            return False
        return value.pk == actor.pk or (value.location == room and perceives(actor, value))

    def _in_view(self, actor: ObjectDB, bound: dict[str, Any]) -> list[ObjectDB]:
        room = actor.location
        if room is None:
            return []
        return [each for each in room.contents if self.admits(actor, each, bound)]

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        wanted = text.strip().lower()
        if not wanted:
            return []
        rows = self._in_view(actor, bound)
        people = [each for each in rows if each.character_sheet is not None]
        things = [each for each in rows if each.character_sheet is None]
        exact = [each for each in people if matches_typed_name(actor, each, text)]
        if exact:
            return exact
        found_things = best_named(text, things, lambda each: [each.key, *each.aliases.all()])
        return found_things or [each for each in people if _called(actor, text, each)]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return [each for each in self._in_view(actor, bound) if each.pk != actor.pk]

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> object | None:
        return _web_ref(actor, raw_id)


@dataclass(frozen=True)
class PersonSeen(Shape):
    """A person the actor can see: the face worn here, by its name or its persona id.

    Wraps ``world.scenes.name_search`` (ADR-5403-C). A typed name finds a character by the
    face worn now, and by the real name only where the actor may know it. A concealed
    character is not found and is not counted. ``not_self`` keeps the actor out of a picker's
    list; a typed or sent self is found, and ``bind_inputs`` refuses it as not a valid target.
    The value is a ``PersonInput``.
    """

    not_self: bool = False
    web_suffix: ClassVar[str] = "persona_id"
    needs_room: ClassVar[bool] = True

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        person = self._person(value)
        if person is None:
            return False
        character = person.character
        if person.persona.character_sheet_id != character.pk:
            return False
        room = actor.location
        if room is None or character.location != room:
            return False
        if character.pk != actor.pk and not perceives(actor, character):
            return False
        return face_reaches(actor, person.persona)

    @staticmethod
    def _person(value: object) -> PersonInput | None:
        """``value`` as a person: a ``PersonInput``, or a character wearing a face now."""
        if isinstance(value, PersonInput):
            return value
        if isinstance(value, ObjectDB):
            face = worn_persona(value)
            return None if face is None else PersonInput(character=value, persona=face)
        return None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        wanted = text.strip().lower()
        if not wanted:
            return []
        people = _characters_in_view(actor)
        exact = [each for each in people if matches_typed_name(actor, each, text)]
        found = exact or [each for each in people if _called(actor, text, each)]
        persons = [
            PersonInput(character=each, persona=face_called(actor, each, text)) for each in found
        ]
        return [each for each in persons if self.admits(actor, each, bound)]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        persons = [
            self._person(each)
            for each in _characters_in_view(actor)
            if not (self.not_self and each.pk == actor.pk)
        ]
        return [each for each in persons if each is not None and self.admits(actor, each, bound)]

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> object | None:
        persona = known_persona(id_kwarg(raw_id))
        if persona is None:
            return None
        return PersonInput(character=persona.character_sheet.character, persona=persona)


@dataclass(frozen=True)
class Carried(Shape):
    """An item the actor carries."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, ItemInstance) and actor.carried_items.get(value.pk) is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, actor.carried_items.all(), lambda each: [each.display_name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return actor.carried_items.all()

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> object | None:
        item_id = id_kwarg(raw_id)
        return None if item_id is None else actor.carried_items.get(item_id)


@dataclass(frozen=True)
class WornBy(Shape):
    """An item the actor can see on the person already bound under ``owner_input``.

    The scope is ``resolve_worn_menu_items``, the one worn-equipment rule: the face worn now,
    the wearer here and perceived, the item equipped, not concealed and not under a layer.
    """

    owner_input: str

    @property
    def reads(self) -> tuple[str, ...]:
        return (self.owner_input,)

    def _owner(self, bound: dict[str, Any]) -> PersonInput | None:
        owner = bound.get(self.owner_input)
        if isinstance(owner, PersonInput):
            return owner
        if isinstance(owner, ObjectDB):
            face = worn_persona(owner)
            return None if face is None else PersonInput(character=owner, persona=face)
        return None

    def _items(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
        wanted: list[int] | None = None,
    ) -> list[ItemInstance]:
        """The items of the bound owner the actor reaches, among ``wanted`` or all worn."""
        owner = self._owner(bound)
        if owner is None:
            return []
        if wanted is None:
            wanted = [
                row.item_instance.pk
                for row in visible_worn_items_for(owner.character, observer=actor)
            ]
        from actions.target_resolution import resolve_worn_menu_items  # noqa: PLC0415

        reached = resolve_worn_menu_items(actor, owner.persona.pk, wanted)
        return [reached[pk] for pk in wanted if pk in reached]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, ItemInstance) and bool(self._items(actor, bound, [value.pk]))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._items(actor, bound), lambda each: [each.display_name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._items(actor, bound)

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> object | None:
        item_id = id_kwarg(raw_id)
        if item_id is None:
            return None
        return ItemInstance.objects.in_play().filter(pk=item_id).first()


@dataclass(frozen=True)
class KnownTechnique(Shape):
    """A technique the actor knows. ``sight_only`` keeps those that put a sight on the caster."""

    sight_only: bool = False

    def _known(self, actor: ObjectDB) -> list[Any]:
        """The actor's ``CharacterTechnique`` rows this shape passes."""
        sheet = actor.character_sheet
        if sheet is None:
            return []
        rows = sheet.cached_techniques
        if not self.sight_only:
            return rows
        from world.magic.services.sight_reading import known_sight_techniques  # noqa: PLC0415

        sights = {sight.technique_id for sight in known_sight_techniques(sheet)}
        return [row for row in rows if row.technique_id in sights]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.magic.models import Technique  # noqa: PLC0415

        return isinstance(value, Technique) and any(
            row.technique_id == value.pk for row in self._known(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        rows = best_named(text, self._known(actor), lambda row: [row.display_name])
        return [row.technique for row in rows]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        rows = sorted(self._known(actor), key=lambda row: (row.display_name.lower(), row.pk))
        return [row.technique for row in rows]

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> Technique | None:
        from world.magic.models import Technique  # noqa: PLC0415

        technique_id = id_kwarg(raw_id)
        return None if technique_id is None else Technique.objects.filter(pk=technique_id).first()
