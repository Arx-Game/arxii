"""A shape is one rule for what an input may be (#5350).

``admits`` is the rule. ``named`` matches typed text among what ``admits`` passes, so a
concealed character is never listed or counted. ``offered`` is the web picker's list, built
from the same rule, and None for a shape with no local list. ``lookup_id`` reads a web id; the
check that follows is always ``admits``, so an id for something the actor may not reach reads
like an id nobody has. A fourth rule method is a warning sign.

``bound`` holds the inputs already resolved, so ``ItemSeen("owner")`` can read the owner; a
shape lists what it reads in ``reads``. An input has one rule: when one typed slot must take
things of more than one kind (``look <target>`` takes a person or a thing), the shape covers
those kinds, and ``web_suffixes`` lists each id the web may send for them. The person shapes
wrap the three person services of ADR-5403-C and never reimplement them: ``PersonSeen`` wraps
``world.scenes.name_search``, and ``Present`` finds its people through the same helpers.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.kwarg_parsing import id_kwarg, wire_item_id
from actions.target_menu_types import MenuTargetKind, MenuTargetRequest
from actions.types import PersonInput
from core.plain_names import SPELLINGS, plain
from world.character_sheets.models import CharacterSheet
from world.items.models import ItemInstance
from world.items.services.appearance import visible_worn_items_for
from world.scenes.known_faces import known_persona
from world.scenes.models import Persona
from world.scenes.name_search import (
    face_called,
    face_reaches,
    finds_by_real_name,
    matches_typed_name,
    people_here,
    perceives,
    rows_named,
    shown_name,
    worn_name,
    worn_persona,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from actions.errors import RefusalReason
    from world.magic.models import Technique


def _web_ref(actor: ObjectDB, raw_id: object) -> ObjectDB | None:
    """The object a web id reaches for ``actor`` (``character_for_web_ref``), or None."""
    from actions.target_resolution import character_for_web_ref  # noqa: PLC0415

    return character_for_web_ref(actor, object_id=raw_id)


def _game_object_item(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    raw_id: object,
) -> object | None:
    """What a game object number reaches: the item it is the body of, else the object itself.

    A character the actor may not name by number is not reached (``character_for_web_ref``).
    The shape's own ``admits`` then decides whether the actor may use what was found.
    """
    found = _web_ref(actor, raw_id)
    return found if found is None else item_of(found) or found


def _face_of_row(row: Any) -> str | None:
    """The face a row about a person is called by, or None for a row that is not about one.

    A row holds the person as a sheet (a fight's participant), a character or a persona.
    Each is read to the face worn now, the name everyone sees, never the real key.
    """
    if isinstance(row, CharacterSheet):
        return worn_name(row)
    for held in ("character_sheet", "character", "persona"):
        person = getattr(row, held, None)
        if isinstance(person, CharacterSheet):
            return worn_name(person)
        if isinstance(person, ObjectDB):
            return shown_name(person)
        if isinstance(person, Persona):
            return person.name
    return None


def label_of(value: object) -> str:
    """What the actor sees ``value`` called: the face worn, an item's name, a row's own name.

    A row about a person (a sheet, a fight's participant) is called by the face worn, never by
    its ``str``: a sheet prints as "Sheet for <real name>", which a masked person's viewer may
    not read.
    """
    if isinstance(value, PersonInput):
        return value.persona.name
    if isinstance(value, ObjectDB):
        return shown_name(value)
    if isinstance(value, ItemInstance):
        return value.display_name
    if isinstance(value, CharacterSheet):
        return worn_name(value)
    # A row with a name of its own is called by it, never by its ``str`` (a resonance prints
    # with its affinity, a trait with its kind), which is no name a player types.
    row: Any = value
    try:
        name = row.name
    except AttributeError:
        name = None
    if isinstance(name, str) and name.strip():
        return name
    face = _face_of_row(row)
    return str(value) if face is None else face


def best_named[T](wanted: str, rows: Iterable[T], names: Callable[[T], Iterable[str]]) -> list[T]:
    """The rows called ``wanted`` (any case), else the rows with a name it starts, else the rows
    with a name that has a word it starts (``coin`` finds "Brass Coin"). Accents matter only
    where the name as typed finds something (#6285)."""
    if not wanted.strip():
        return []
    named = [(row, list(names(row))) for row in rows]
    for spelling in SPELLINGS:
        found = _best_of([(row, [*map(spelling, each)]) for row, each in named], spelling(wanted))
        if found:
            return found
    return []


def _best_of[T](listed: list[tuple[T, list[str]]], wanted: str) -> list[T]:
    wanted = wanted.strip()
    exact = [row for row, called in listed if wanted in called]
    if exact:
        return exact
    whole = [row for row, called in listed if any(name.startswith(wanted) for name in called)]
    if whole:
        return whole
    return [
        row
        for row, called in listed
        if any(word.startswith(wanted) for name in called for word in name.split())
    ]


class Shape(ABC):
    """The rule for one kind of target or tool."""

    # The suffixes the web sends an id under: ``<input name>_<suffix>``. A shape that takes
    # more than one kind of thing lists one per kind, and ``lookup_id`` is told which was sent.
    web_suffixes: ClassVar[tuple[str, ...]] = ("id",)
    # Whether the shape reads the actor's room, so an actor in none is refused.
    needs_room: ClassVar[bool] = False
    # Whether a typed name that finds nothing is answered with the names it could have been
    # (owner ruling 2026-12-21, #5614). Only for a short list every player may read: the line
    # prints what ``offered`` returns. A shape opts in; the default prints nothing.
    lists_choices: bool = False

    def closed_to(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> str | None:
        """Why the actor cannot name anything of this shape now, or None when they can.

        ``bind_inputs`` refuses with it before looking anything up, so a closed moment never
        reads as a name not found. An optional input with no default that was left out is not
        asked, so an action that also works without it is not refused.
        """
        return None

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

    def empty_reason(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> RefusalReason | None:
        """Why a default shape offers nothing, when the state of things is the cause.

        A left-out input reads its default shape's first offer. With no offer, a shape whose
        emptiness is a state (no vote is open, she runs no domain) names it here, and the act is
        refused as "cannot be done now" with that reason, never as a target left out. None
        for a shape whose emptiness is a choice she did not make.
        """
        return None

    def as_value(self, raw: object) -> Any:
        """``raw``, an object a caller passed in process and ``admits`` has passed, as the
        value this shape binds when the same thing is typed or sent by id. Identity unless the
        shape's value is not the object itself (a person is a ``PersonInput``)."""
        return raw

    def label(self, value: object) -> str:
        """The name a player types for ``value``: what the numbered list and the picker print.

        Rows that share a name share a label, so the list numbers them under it and ``2-name``
        binds the second. A shape whose rows read as something else under ``str`` (a trait's
        type, an organization's society) answers with the row's own name.
        """
        return label_of(value)

    @abstractmethod
    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        """The row a web id sent under ``suffix`` names, or None for an id nobody has. Not yet
        checked by ``admits``."""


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

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return _web_ref(actor, raw_id)


# The suffix the web sends a persona id under, as against ``id`` for an object.
PERSONA_ID_SUFFIX = "persona_id"
# What an input's ``object_id_keys`` stand for: the number of a thing's game object.
GAME_OBJECT_ID_SUFFIX = "game_object_id"
_SELF_WORDS = ("me", "self")
_HERE_WORD = "here"


def _names_self(text: str) -> bool:
    """Whether typed ``text`` is one of the words that name the actor: ``me`` and ``self``."""
    return text.strip().lower() in _SELF_WORDS


def _as_person(value: object) -> PersonInput | None:
    """``value`` as a person: a ``PersonInput``, or a character wearing a face now."""
    if isinstance(value, PersonInput):
        return value
    if isinstance(value, ObjectDB):
        face = worn_persona(value)
        return None if face is None else PersonInput(character=value, persona=face)
    return None


def _person_by_persona(raw_id: object) -> PersonInput | None:
    """The person a persona id names, not yet checked by ``_person_admitted``."""
    persona = known_persona(id_kwarg(raw_id))
    if persona is None:
        return None
    return PersonInput(character=persona.character_sheet.character, persona=persona)


def _person_admitted(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    person: PersonInput,
) -> bool:
    """Whether ``actor`` may name ``person``: here, perceived, and the face reaches them."""
    character = person.character
    # A face deleted since the cache last read it has no number any more.
    if person.persona.pk is None or person.persona.character_sheet_id != character.pk:
        return False
    room = actor.location
    if room is None or character.location != room:
        return False
    if character.pk != actor.pk and not perceives(actor, character):
        return False
    return face_reaches(actor, person.persona)


def _characters_in_view(actor: ObjectDB) -> list[ObjectDB]:
    """The ``people_here`` who wear a face, the actor included.

    A companion animal is a character with no sheet, so it has no face to be named by.
    """
    room = actor.location
    if room is None:
        return []
    return [each for each in people_here(actor, room) if worn_persona(each) is not None]


def _called(actor: ObjectDB, typed: str, character: ObjectDB) -> bool:
    """Whether ``typed`` is a name of ``character`` for ``actor``, or the start of one.

    The face worn always answers to its name. The real name answers only where
    ``matches_typed_name`` lets the whole name reach the actor.
    """
    wanted = plain(typed.strip())
    face = worn_persona(character)
    if face is not None and plain(face.name).startswith(wanted):
        return True
    return plain(character.key).startswith(wanted) and matches_typed_name(
        actor, character, character.key
    )


def _persons(actor: ObjectDB, characters: list[ObjectDB], typed: str) -> list[PersonInput]:
    """``characters`` as the people ``typed`` names, each by the face the actor typed."""
    persons = [
        PersonInput(character=each, persona=face_called(actor, each, typed)) for each in characters
    ]
    return [each for each in persons if _person_admitted(actor, each)]


def _people_called(actor: ObjectDB, text: str) -> list[PersonInput]:
    """The people in view whose name is ``text``, any case."""
    people = _characters_in_view(actor)
    return _persons(actor, rows_named(actor, people, text, character=lambda each: each), text)


def _people_starting(actor: ObjectDB, text: str) -> list[PersonInput]:
    """The people in view with a name ``text`` starts."""
    people = _characters_in_view(actor)
    return _persons(actor, [each for each in people if _called(actor, text, each)], text)


def _self_person(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> PersonInput | None:
    """The actor as the person ``me`` and ``self`` name."""
    return _as_person(actor)


@dataclass(frozen=True)
class Present(Shape):
    """Anything in the actor's room the actor perceives, and the people there, themself included.

    ``held`` also admits what the actor holds and perceives, and ``room`` the actor's room,
    which ``here`` names. ``me`` and ``self`` name the actor. A person is a ``PersonInput``,
    found as ``PersonSeen`` finds them; a thing is the object. The web sends a thing by
    ``<name>_id`` and a person by ``<name>_persona_id``. A typed name finds an exact person,
    then a thing, then the start of a person's name.
    """

    held: bool = False
    room: bool = False
    needs_room: ClassVar[bool] = True
    web_suffixes: ClassVar[tuple[str, ...]] = ("id", PERSONA_ID_SUFFIX)

    def _thing_admitted(
        self,
        actor: ObjectDB,
        value: ObjectDB,  # noqa: OBJECTDB_PARAM - a prop in the room or in the actor's hands
    ) -> bool:
        room = actor.location
        if value.pk == room.pk:
            return self.room
        if value.location == room:
            return perceives(actor, value)
        return self.held and value.location == actor and perceives(actor, value)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if actor.location is None:
            return False
        if isinstance(value, PersonInput):
            return _person_admitted(actor, value)
        if not isinstance(value, ObjectDB):
            return False
        if value.pk == actor.pk:
            return True
        person = _as_person(value) if value.character_sheet is not None else None
        if person is not None:
            return _person_admitted(actor, person)
        return self._thing_admitted(actor, value)

    def as_value(self, raw: object) -> Any:
        person = _as_person(raw) if isinstance(raw, ObjectDB) and raw.character_sheet else None
        return person or raw

    def _things(self, actor: ObjectDB, where: Iterable[ObjectDB]) -> list[ObjectDB]:
        from world.apartments.doors import hidden_door_ids  # noqa: PLC0415

        # An absent resident's apartment door is not named to a stranger (#5819).
        doors = hidden_door_ids(actor.location, actor)
        return [
            each
            for each in where
            if each.character_sheet is None
            and each.pk not in doors
            and self._thing_admitted(actor, each)
        ]

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        room = actor.location
        if not text.strip() or room is None:
            return []
        if _names_self(text):
            return [_self_person(actor) or actor]
        if self.room and text.strip().lower() == _HERE_WORD:
            return [room]
        exact = _people_called(actor, text)
        if exact:
            return exact

        def names(each: ObjectDB) -> list[str]:
            return [each.key, *each.aliases.all()]

        found = best_named(text, self._things(actor, room.contents), names)
        if not found and self.held:
            found = best_named(text, self._things(actor, actor.contents), names)
        return found or _people_starting(actor, text)

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        room = actor.location
        if room is None:
            return []
        from world.apartments.doors import hidden_door_ids  # noqa: PLC0415

        rows: list[Any] = []
        doors = hidden_door_ids(room, actor)
        for each in room.contents:
            if each.pk == actor.pk or each.pk in doors:
                continue
            person = _as_person(each) if each.character_sheet is not None else None
            if person is not None:
                if _person_admitted(actor, person):
                    rows.append(person)
            elif each.character_sheet is None and self._thing_admitted(actor, each):
                rows.append(each)
        if self.held:
            rows.extend(self._things(actor, actor.contents))
        return rows

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        if suffix == PERSONA_ID_SUFFIX:
            return _person_by_persona(raw_id)
        found = _web_ref(actor, raw_id)
        if found is None:
            return None
        person = _as_person(found) if found.character_sheet is not None else None
        return person or found


@dataclass(frozen=True)
class PersonSeen(Shape):
    """A person the actor can see: the face worn here, by its name or its persona id.

    Wraps ``world.scenes.name_search`` (ADR-5403-C). A typed name finds a character by the
    face worn now, and by the real name only where the actor may know it. A concealed
    character is not found and is not counted. ``not_self`` keeps the actor out of a picker's
    list; a typed or sent self is found (``me`` and ``self`` name them), and ``bind_inputs``
    refuses it as not a valid target. The value is a ``PersonInput``.
    """

    not_self: bool = False
    web_suffixes: ClassVar[tuple[str, ...]] = (PERSONA_ID_SUFFIX,)
    needs_room: ClassVar[bool] = True

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        person = _as_person(value)
        return person is not None and _person_admitted(actor, person)

    def as_value(self, raw: object) -> Any:
        return _as_person(raw) or raw

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        if not text.strip():
            return []
        if _names_self(text):
            me = _self_person(actor)
            return [me] if me is not None and self.admits(actor, me, bound) else []
        return _people_called(actor, text) or _people_starting(actor, text)

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        persons = [
            _as_person(each)
            for each in _characters_in_view(actor)
            if not (self.not_self and each.pk == actor.pk)
        ]
        return [each for each in persons if each is not None and self.admits(actor, each, bound)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        if suffix == GAME_OBJECT_ID_SUFFIX:
            found = _web_ref(actor, raw_id)
            return None if found is None else _as_person(found)
        return _person_by_persona(raw_id)


@dataclass(frozen=True)
class Carried(Shape):
    """A thing the actor holds: an item she carries, one inside an open container she carries,
    or any other object in her hands.

    Typed, it is named among what she holds. A held object with no item behind it (a pebble)
    is found like the rest, so an act that needs an item says that is not a valid target, and
    never that the thing is not there (``IsItem``). The web names an item by the typed menu's
    items wire, which may name a thing in a carried container.
    """

    @staticmethod
    def _carried(
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        item: ItemInstance,
    ) -> bool:
        if actor.carried_items.get(item.pk) is not None:
            return True
        container = item.contained_in
        return (
            container is not None
            and actor.carried_items.get(container.pk) is not None
            and (not container.template.supports_open_close or container.is_open)
        )

    @staticmethod
    def _bare_held(
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[ObjectDB]:
        """The objects in the actor's hands that are no item and no person."""
        return [
            each
            for each in actor.contents
            if each.character_sheet is None and item_of(each) is None
        ]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if isinstance(value, ObjectDB):
            if value in self._bare_held(actor):
                return True
            # An item's game object, as a caller that holds the object and not the row sends it:
            # the same rule reads the row it belongs to.
            value = item_of(value)
        return (
            isinstance(value, ItemInstance)
            and self._carried(actor, value)
            and self._not_hidden(actor, value)
        )

    @staticmethod
    def _not_hidden(
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        item: ItemInstance,
    ) -> bool:
        """A piece in her hands or at her feet that a condition hides from her is not there;
        inside a carried container it is read through the container."""
        game_object = item.game_object
        if game_object is None or game_object.location not in (actor, actor.location):
            return True
        return perceives(actor, game_object)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        def names(each: ItemInstance | ObjectDB) -> list[str]:
            if isinstance(each, ItemInstance):
                return [each.display_name]
            return [each.key, *each.aliases.all()]

        held: list[ItemInstance | ObjectDB] = [*actor.carried_items.all(), *self._bare_held(actor)]
        return [each for each in best_named(text, held, names) if self.admits(actor, each, bound)]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return [each for each in actor.carried_items.all() if self.admits(actor, each, bound)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        if suffix == GAME_OBJECT_ID_SUFFIX:
            return _game_object_item(actor, raw_id)
        item_id = wire_item_id(raw_id)
        if item_id is None:
            return None
        return ItemInstance.objects.in_play().filter(pk=item_id).first()


def item_of(
    value: object,  # noqa: OBJECTDB_PARAM - an item's row, or the object a row is attached to
) -> ItemInstance | None:
    """The item a value is: the row itself, or the row the object is attached to."""
    if isinstance(value, ItemInstance):
        return value
    if isinstance(value, ObjectDB):
        try:
            return value.item_instance
        except ObjectDB.item_instance.RelatedObjectDoesNotExist:  # type: ignore[attr-defined]
            return None
    return None


def _items_near(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[ItemInstance]:
    """The items the actor holds or sees in the room, outside any container, and perceives."""
    room = actor.location
    here: Iterable[ObjectDB] = [*actor.contents, *(room.contents if room is not None else [])]
    rows = {
        row.pk: row
        for each in here
        if (row := item_of(each)) is not None
        and row.contained_in_id is None
        and perceives(actor, each)
    }
    for row in actor.carried_items.all():
        rows.setdefault(row.pk, row)
    return list(rows.values())


@dataclass(frozen=True)
class ItemSeen(Shape):
    """An item the actor can see, where the line says it is.

    One rule, ``actions.target_resolution.resolve_menu_target``, which the typed menu already
    uses. With an owner bound under ``owner_input`` it is a worn piece of that person (the face
    worn now, the wearer here and perceived, the item equipped, not concealed and not under a
    layer). With a container bound under ``container_input`` it is inside that container, which
    must be open; staff, and a GM acting as one, reach what an open container holds wherever it
    is. With neither it is an item the actor carries or one on the floor. A web client sends the
    typed menu's items wire, or a bare id.
    """

    owner_input: str = "owner"
    container_input: str | None = "container"

    @property
    def reads(self) -> tuple[str, ...]:
        return tuple(name for name in (self.owner_input, self.container_input) if name)

    def _owner(self, bound: dict[str, Any]) -> PersonInput | None:
        return _as_person(bound.get(self.owner_input))

    def _container(self, bound: dict[str, Any]) -> ItemInstance | None:
        if self.container_input is None:
            return None
        return item_of(bound.get(self.container_input))

    def _context_given(self, bound: dict[str, Any]) -> bool:
        """Whether the line gave an owner or a container, usable or not."""
        names = [self.owner_input, self.container_input]
        return any(bound.get(name) is not None for name in names if name)

    def _request(self, item: ItemInstance, bound: dict[str, Any]) -> MenuTargetRequest | None:
        owner, container = self._owner(bound), self._container(bound)
        unusable = self._context_given(bound) and owner is None and container is None
        if unusable:
            return None
        return MenuTargetRequest(
            MenuTargetKind.ITEMS,
            item.pk,
            owner_persona_id=None if owner is None else owner.persona.pk,
            container_item_id=None if container is None else container.pk,
        )

    def _inside(self, value: ItemInstance, bound: dict[str, Any]) -> bool:
        """Whether ``value`` is inside the container bound, which is open."""
        container = self._container(bound)
        return (
            container is not None
            and value.destroyed_at is None
            and value.contained_in_id == container.pk
            and container.template.is_container
            and (not container.template.supports_open_close or container.is_open)
        )

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from actions.target_resolution import resolve_menu_target  # noqa: PLC0415

        if isinstance(value, ObjectDB):
            # An item's game object, as a caller that holds the object and not the row sends it.
            value = item_of(value)
        if not isinstance(value, ItemInstance):
            return False
        if finds_by_real_name(actor) and self._inside(value, bound):
            # Staff and a GM acting as one reach what a container holds wherever it is.
            return True
        request = self._request(value, bound)
        return request is not None and resolve_menu_target(actor, request) is not None

    def _candidates(self, actor: ObjectDB, bound: dict[str, Any]) -> list[ItemInstance]:
        container, owner = self._container(bound), self._owner(bound)
        if container is not None:
            return list(container.contents.all())
        if owner is not None:
            return [
                row.item_instance for row in visible_worn_items_for(owner.character, observer=actor)
            ]
        return [] if self._context_given(bound) else _items_near(actor)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        rows = best_named(text, self._candidates(actor, bound), lambda each: [each.display_name])
        return [each for each in rows if self.admits(actor, each, bound)]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return [each for each in self._candidates(actor, bound) if self.admits(actor, each, bound)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        if suffix == GAME_OBJECT_ID_SUFFIX:
            return _game_object_item(actor, raw_id)
        item_id = wire_item_id(raw_id)
        return (
            None if item_id is None else ItemInstance.objects.in_play().filter(pk=item_id).first()
        )


@dataclass(frozen=True)
class ContainerInReach(Shape):
    """A container the actor holds or sees here: an item whose template holds other items.

    The value is the container's ``ItemInstance``. The web names it by its item number under
    ``<name>_item_id``, as the typed menu's ``container_item_id``. Staff, and a GM acting as
    one (``finds_by_real_name``), are admitted any container in play, wherever it is.
    """

    web_suffixes: ClassVar[tuple[str, ...]] = ("item_id",)

    @staticmethod
    def _reachable(
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[ItemInstance]:
        return [row for row in _items_near(actor) if row.template.is_container]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        row = item_of(value)
        if row is None:
            return False
        if finds_by_real_name(actor):
            # Staff, and a GM acting as one, reach a container wherever it is, as they find a
            # concealed character; a typed name still lists only what is near.
            return row.template.is_container and row.destroyed_at is None
        return any(row.pk == each.pk for each in self._reachable(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._reachable(actor), lambda each: [each.display_name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._reachable(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        if suffix == GAME_OBJECT_ID_SUFFIX:
            return _game_object_item(actor, raw_id)
        item_id = id_kwarg(raw_id)
        return (
            None if item_id is None else ItemInstance.objects.in_play().filter(pk=item_id).first()
        )


@dataclass(frozen=True)
class OpponentInFight(Shape):
    """An opponent in the fight in the actor's room that the actor is a participant in.

    Typed as the opponent's name (``study <opponent> for threat``), sent on the web as
    ``<name>_id``. The value is the ``CombatOpponent`` row.
    """

    @staticmethod
    def _fighting(
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[Any]:
        from world.combat.models import CombatEncounter, CombatOpponent  # noqa: PLC0415

        room = actor.location
        sheet = actor.character_sheet
        if room is None or sheet is None:
            return []
        encounter = (
            CombatEncounter.objects.filter(room=room, participants__character_sheet=sheet)
            .exclude(status="completed")
            .order_by("-created_at")
            .first()
        )
        if encounter is None:
            return []
        return list(CombatOpponent.objects.filter(encounter=encounter))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row == value for row in self._fighting(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        wanted = text.strip().lower()
        return [row for row in self._fighting(actor) if row.name.lower() == wanted]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._fighting(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.combat.models import CombatOpponent  # noqa: PLC0415

        opponent_id = id_kwarg(raw_id)
        return (
            None if opponent_id is None else CombatOpponent.objects.filter(pk=opponent_id).first()
        )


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

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> Technique | None:
        from world.magic.models import Technique  # noqa: PLC0415

        technique_id = id_kwarg(raw_id)
        return None if technique_id is None else Technique.objects.filter(pk=technique_id).first()


class FaceScope(StrEnum):
    """Which known-face service a ``KnownFace`` reads (ADR-5403-C, ``world.scenes.known_faces``).

    ``RECORD`` is any face called so, for a record about a person (``faces_named``).
    ``CONTACT`` is a face that can be contacted now (``contact_faces_named``).
    ``LISTED`` is a primary or established face a list or a letter may reach
    (``listed_faces_named``). ``ANYWHERE`` is whom the actor's own game-wide search finds, and
    then a listed face, for a command that goes to somebody wherever they are
    (``person_named_anywhere``).
    """

    RECORD = "record"
    CONTACT = "contact"
    LISTED = "listed"
    ANYWHERE = "anywhere"


def _person_of_face(persona: Any) -> PersonInput:
    """The person a face names: the character behind it, and the face."""
    return PersonInput(character=persona.character_sheet.character, persona=persona)


@dataclass(frozen=True)
class KnownFace(Shape):
    """A face the actor knows, wherever its wearer is.

    Wraps ``world.scenes.known_faces`` and never filters by name itself. The value is a
    ``PersonInput`` naming exactly the face typed: a command that acts on a face never says
    what its character shows now. The web sends a face by ``<name>_persona_id``.
    """

    scope: FaceScope = FaceScope.RECORD
    web_suffixes: ClassVar[tuple[str, ...]] = (PERSONA_ID_SUFFIX,)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.scenes.known_faces import contact_face, is_listed_face  # noqa: PLC0415

        if not isinstance(value, PersonInput) or value.persona.pk is None:
            return False
        persona = value.persona
        if persona.character_sheet_id != value.character.pk:
            return False
        if self.scope is FaceScope.CONTACT:
            return contact_face(persona.pk) is not None
        if self.scope is FaceScope.LISTED:
            return is_listed_face(persona)
        if self.scope is FaceScope.ANYWHERE:
            return is_listed_face(persona) or persona == worn_persona(value.character)
        return True

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.scenes.known_faces import (  # noqa: PLC0415
            contact_faces_named,
            faces_named,
            listed_faces_named,
        )

        if not text.strip():
            return []
        if self.scope is FaceScope.ANYWHERE:
            found = actor.search(text, global_search=True, quiet=True)
            people = [person for each in found if (person := _as_person(each)) is not None]
            if not people:
                people = [_person_of_face(face) for face in listed_faces_named(text)]
            return [each for each in people if self.admits(actor, each, bound)]
        service = {
            FaceScope.RECORD: faces_named,
            FaceScope.CONTACT: contact_faces_named,
            FaceScope.LISTED: listed_faces_named,
        }[self.scope]
        persons = [_person_of_face(face) for face in service(text)]
        return [each for each in persons if self.admits(actor, each, bound)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return _person_by_persona(raw_id)


@dataclass(frozen=True)
class RealPerson(Shape):
    """The character behind a name, for a GM tool whose standing the actor holds.

    Wraps ``world.scenes.real_person.find_for_gm_tool`` (ADR-5403-C). Inputs are bound before
    the action's own gate runs, so the shape checks the standing itself: an actor below
    ``minimum_level`` (staff pass) is answered as any player's search is, in the room and
    without the real name of a masked character, and the action's gate then refuses. The value
    is a ``PersonInput`` of the character and the face worn now; the web sends the face by
    ``<name>_persona_id``.
    """

    minimum_level: str
    # False finds only a character in the actor's own room (a GM tool aimed at who is here).
    anywhere: bool = True
    web_suffixes: ClassVar[tuple[str, ...]] = (PERSONA_ID_SUFFIX,)

    @property
    def needs_room(self) -> bool:  # type: ignore[override]
        return not self.anywhere

    def _standing(self, actor: ObjectDB) -> bool:
        from actions.prerequisites import MinimumGMLevelPrerequisite  # noqa: PLC0415

        return MinimumGMLevelPrerequisite(self.minimum_level).is_met(actor)[0]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return (
            isinstance(value, PersonInput)
            and value.persona.pk is not None
            and value.persona.character_sheet_id == value.character.pk
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.scenes.real_person import find_for_gm_tool  # noqa: PLC0415

        if not text.strip():
            return []
        standing = self._standing(actor)
        found = find_for_gm_tool(
            actor, text, gate_passed=standing, global_search=standing and self.anywhere, quiet=True
        )
        people = [person for each in found if (person := _as_person(each)) is not None]
        return [each for each in people if self.admits(actor, each, bound)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return _person_by_persona(raw_id)


@dataclass(frozen=True)
class ItemOrRoomObject(ItemSeen):
    """``ItemSeen`` that also reads the typed menu's objects wire (``kind: objects``) and finds
    an object in the room that is no item, as ``get`` and ``steal`` take them. Such an object is
    found and then refused by the act as not a valid target (``IsItem``), never as not there."""

    @staticmethod
    def _bare(
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[ObjectDB]:
        """The things in the actor's room that are no item, no person and no exit."""
        room = actor.location
        if room is None:
            return []
        return [
            each
            for each in room.contents
            if each.character_sheet is None
            and item_of(each) is None
            and not each.destination
            and perceives(actor, each)
        ]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if isinstance(value, ObjectDB) and value in self._bare(actor):
            return True
        return super().admits(actor, value, bound)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        found = super().named(actor, text, bound)
        if found or self._context_given(bound):
            return found
        return best_named(text, self._bare(actor), lambda each: [each.key, *each.aliases.all()])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from actions.target_resolution import resolve_menu_target  # noqa: PLC0415

        if isinstance(raw_id, dict) and raw_id.get("kind") == MenuTargetKind.OBJECTS.value:
            request = MenuTargetRequest(MenuTargetKind.OBJECTS, raw_id.get("target_id"))
            resolved = resolve_menu_target(actor, request)
            if resolved is None:
                return None
            return resolved.item if resolved.item is not None else resolved.game_object
        return super().lookup_id(actor, raw_id, suffix)


@dataclass(frozen=True)
class NamedRow(Shape):
    """A row of one model, found by its name (any case, else the start of one) or its number.

    ``scope`` reads the rows this actor may name (a queryset, so a name never reaches a row the
    actor has no claim on): the catalog for a facet or a style, the actor's own rows for an
    outfit. The value is the row. The web sends its number under ``<name>_id``. Several rows
    with one name are the pick rule's numbered list.
    """

    model: type[Any]
    scope: Callable[[ObjectDB], Any]
    name_field: str = "name"
    lists_choices: bool = False

    def _names(self, row: Any) -> list[str]:
        """The row's name: ``name_field`` may walk a relation (``facet.name``)."""
        value = row
        for part in self.name_field.split("."):
            value = getattr(value, part)
        return [str(value)]

    def _is_row(self, value: Any) -> bool:
        """Whether ``value`` is a row of the model's table. A row of a proxy model may be held
        in memory as its base class (a ``Skill`` as its ``Trait``), so that class is asked for."""
        return isinstance(value, self.model._meta.concrete_model)  # noqa: SLF001

    def label(self, value: object) -> str:
        return self._names(value)[0] if self._is_row(value) else label_of(value)

    def admits(self, actor: ObjectDB, value: Any, bound: dict[str, Any]) -> bool:
        return (
            self._is_row(value)
            and value.pk is not None
            and self.scope(actor).filter(pk=value.pk).exists()
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        if not typed:
            return []
        rows = list(self.scope(actor))
        if typed.isascii() and typed.isdigit():
            by_number = [row for row in rows if row.pk == int(typed)]
            if by_number:
                return by_number
        return best_named(text, rows, self._names)

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return list(self.scope(actor))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else self.scope(actor).filter(pk=row_id).first()
