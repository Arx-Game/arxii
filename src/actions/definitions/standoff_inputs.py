"""The inputs of the standoff verbs (#5350).

A group is one of the standoff the actor stands in, found by its name, the start of it, a word
of it, or its number. A read's focus, an angle and a technique to display are found the way the
old telnet command found them, so the web keeps sending ``group_id``, ``approach_id``,
``technique_id``, ``faction_rule_id`` and the ``focus_*`` keys and the verbs read the same kwargs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.definitions.fight_shapes import pk_of
from actions.inputs.shapes import KnownTechnique, NamedRow, Shape
from actions.kwarg_parsing import id_kwarg
from world.mechanics.models import Property
from world.standoffs.models import CreatureDrive, StandoffApproach, StandoffTerms

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.magic.models import Technique
    from world.standoffs.models import FactionRule, StandoffGroup

#: The word that reads a group for its cause.
CAUSE_WORD = "cause"


def _groups(actor: ObjectDB) -> list[StandoffGroup]:  # noqa: OBJECTDB_PARAM - the acting character
    """The groups of the standoff the actor stands in, none when they stand in none."""
    from actions.definitions.standoff import _standoff_participant  # noqa: PLC0415
    from world.standoffs.models import StandoffGroup  # noqa: PLC0415

    participant = _standoff_participant(actor)
    if participant is None:
        return []
    return list(
        StandoffGroup.objects.filter(encounter=participant.encounter).select_related(
            "creature_template", "persona"
        )
    )


@dataclass(frozen=True)
class StandoffGroupHere(Shape):
    """A group of the standoff the actor stands in: its whole name, else a name or a word it
    starts, or its number. The value is the ``StandoffGroup``; the web sends ``group_id``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(group.pk == pk_of(value) for group in _groups(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#").lower()
        groups = _groups(actor)
        if typed.isascii() and typed.isdigit():
            return [group for group in groups if group.pk == int(typed)]
        exact = [group for group in groups if group.name.lower() == typed]
        if exact or not typed:
            return exact
        return [
            group
            for group in groups
            if group.name.lower().startswith(typed) or typed in group.name.lower().split()
        ]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return _groups(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        group_id = id_kwarg(raw_id)
        return next((group for group in _groups(actor) if group.pk == group_id), None)


GROUP_HERE = StandoffGroupHere()


def _own_rules(actor: ObjectDB, group: object) -> list[FactionRule]:  # noqa: OBJECTDB_PARAM
    """The faction rules of ``group`` that apply to the actor: the angles they may feel."""
    from world.standoffs.models import StandoffGroup  # noqa: PLC0415
    from world.standoffs.services.faction_rules import faction_rule_matches  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None or not isinstance(group, StandoffGroup):
        return []
    return [match.rule for match in faction_rule_matches(group, sheet)]


@dataclass(frozen=True)
class AngleOfGroup(Shape):
    """An angle the actor feels about the ``group`` input, by the words it is written in.

    The value is the ``FactionRule``. The web sends ``faction_rule_id`` for any rule and the verb
    checks that it applies to the actor.
    """

    @property
    def reads(self) -> tuple[str, ...]:
        return ("group",)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.standoffs.models import FactionRule  # noqa: PLC0415

        return isinstance(value, FactionRule)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        wanted = text.strip().lower()
        return [rule for rule in _own_rules(actor, bound.get("group")) if _angle(rule) == wanted]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return _own_rules(actor, bound.get("group"))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.standoffs.models import FactionRule  # noqa: PLC0415

        rule_id = id_kwarg(raw_id)
        return None if rule_id is None else FactionRule.objects.filter(pk=rule_id).first()


def _angle(rule: FactionRule) -> str:
    return rule.angle_text.lower()


@dataclass(frozen=True)
class ReadFocus:
    """What a read is aimed at: the group's cause, one angle, or one drive."""

    kind: str
    faction_rule_id: int | None = None
    property_id: int | None = None


@dataclass(frozen=True)
class ReadFocusOfGroup(Shape):
    """What to read a group for: ``cause``, one of the actor's angles, or a drive by name.

    A drive is found among the whole catalog of properties, never among this group's drives, so
    a guess cannot show whether the group has it. The web sends the ``focus_*`` keys, which the
    read verb reads as they are.
    """

    @property
    def reads(self) -> tuple[str, ...]:
        return ("group",)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, ReadFocus)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.mechanics.models import Property  # noqa: PLC0415
        from world.standoffs.constants import RevealKind  # noqa: PLC0415

        wanted = text.strip().lower()
        if wanted == CAUSE_WORD:
            return [ReadFocus(kind=RevealKind.CAUSE)]
        for rule in _own_rules(actor, bound.get("group")):
            if _angle(rule) == wanted:
                return [ReadFocus(kind=RevealKind.FACTION_RULE, faction_rule_id=rule.pk)]
        prop = Property.objects.filter(name__iexact=wanted).first()
        if prop is None:
            return []
        return [ReadFocus(kind=RevealKind.DRIVE, property_id=prop.pk)]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return None

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


FOCUS_OF_GROUP = ReadFocusOfGroup()


def focus_wire(focus: object) -> dict[str, Any]:
    """The ``focus_*`` kwargs the read verb takes, from a bound focus."""
    if not isinstance(focus, ReadFocus):
        return {}
    wire: dict[str, Any] = {"focus_kind": focus.kind}
    if focus.faction_rule_id is not None:
        wire["focus_faction_rule_id"] = focus.faction_rule_id
    if focus.property_id is not None:
        wire["focus_property_id"] = focus.property_id
    return wire


@dataclass(frozen=True)
class CastableTechnique(KnownTechnique):
    """A technique the actor knows, else the ultimate their Audere has readied."""

    def _readied(self, actor: ObjectDB) -> Technique | None:  # noqa: OBJECTDB_PARAM
        from world.magic.services.ultimates import readied_ultimate  # noqa: PLC0415

        sheet = actor.character_sheet
        readied = None if sheet is None else readied_ultimate(sheet)
        return None if readied is None else readied.technique

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        readied = self._readied(actor)
        if readied is not None and pk_of(value) == readied.pk:
            return True
        return super().admits(actor, value, bound)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        found = super().named(actor, text, bound)
        readied = self._readied(actor)
        if found or readied is None or readied.name.lower() != text.strip().lower():
            return found
        return [readied]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        known = super().offered(actor, bound) or []
        readied = self._readied(actor)
        if readied is None or any(each.pk == readied.pk for each in known):
            return known
        return [*known, readied]


def drive_properties(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    """The properties a player may pick as a drive: those a creature template already has."""
    return Property.objects.filter(pk__in=CreatureDrive.objects.values("property_id")).order_by(
        "name"
    )


def _all_approaches(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return StandoffApproach.objects.all()


def _all_terms(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return StandoffTerms.objects.all()


#: A drive anyone can have, by its name or its number.
DRIVE = NamedRow(Property, drive_properties)
#: An approach, by its name or its number.
APPROACH = NamedRow(StandoffApproach, _all_approaches)
#: Terms to name, by their name or their number.
TERMS = NamedRow(StandoffTerms, _all_terms)
#: A technique to cast as a display of power.
CASTABLE_TECHNIQUE = CastableTechnique()
#: An angle the actor feels about the group.
ANGLE_OF_GROUP = AngleOfGroup()
