"""What an act needs, checked after its input is found (#5350).

A requirement is never part of finding an input: a wall that is not movable is still found by
name, and the player is told why they cannot lift it. A requirement answers with a shared
reason and the values that fill its template, or None when it holds.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from django.db.models import Q

from actions.errors import (
    NOT_ABLE_MESSAGE,
    TARGET_INVALID_MESSAGE,
    TARGET_UNAVAILABLE_MESSAGE,
    RefusalReason,
    property_refusal,
)
from actions.inputs.shapes import item_of, label_of
from actions.types import PersonInput

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.mechanics.property_reader import PropertyReading

# A miss: the reason, and the values that fill its template. A requirement whose line says it
# all (a thing that is no item) misses with no reason.
Miss = tuple[RefusalReason | None, dict[str, str]]


class Requirement(ABC):
    """One thing an act needs. ``line`` is the shared line a miss is refused with."""

    line: ClassVar[str]

    @abstractmethod
    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
    ) -> Miss | None:
        """None when it holds, else the reason and the values that fill its template."""

    def greys(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
    ) -> bool:
        """Whether a picker lists a missed entry greyed, with its reason.

        A requirement whose reason would show what the actor may not see says False: the
        entry is listed as it is for anyone, and the attempt is refused in the shared line.
        """
        return True


@dataclass(frozen=True)
class HasCapability(Requirement):
    """The actor's capability is at or above ``minimum``.

    Reads ``world.conditions.services.get_effective_capability_value``, as
    ``HoldsCapabilityPrerequisite`` does. A capability no row names is a value of 0, except a
    foundational one (``FoundationalCapability``: awareness, movement, limb use, speech, sight,
    hearing): those are every character's innate level, and with no row nothing can lower them,
    so the act is not refused. ``can_act`` reads a missing awareness row the same way.
    """

    name: str
    minimum: int = 1
    line: ClassVar[str] = NOT_ABLE_MESSAGE

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
    ) -> Miss | None:
        from world.conditions.constants import (  # noqa: PLC0415
            FOUNDATIONAL_CAPABILITY_NAMES,
            TENTHS_PER_LEVEL,
        )
        from world.conditions.models import CapabilityType  # noqa: PLC0415
        from world.conditions.services import (  # noqa: PLC0415
            capability_value_at_level,
            get_effective_capability_value,
        )

        sheet = actor.character_sheet
        # The catalog is kept whole in memory, so a repeat check costs no query.
        capability = next(
            (row for row in CapabilityType.objects.cached_all() if row.name == self.name), None
        )
        if capability is None and self.name in FOUNDATIONAL_CAPABILITY_NAMES:
            return None
        if capability is None:
            held = 0
        elif sheet is None:
            # Nothing can lower a character with no sheet (a staff avatar), so it holds the
            # capability at its innate level, as a character nothing impairs does.
            held = capability_value_at_level(
                Decimal(capability.innate_level_tenths) / TENTHS_PER_LEVEL
            )
        else:
            held = get_effective_capability_value(sheet, capability)
        if held >= self.minimum:
            return None
        return _lack_of(self.name)


def _lack_of(name: str) -> Miss:
    """The reason a missing capability is refused with: a foundational capability names its
    own lack ("Speaking needs a voice."), any other names the capability. Never a number."""
    from world.conditions.constants import FoundationalCapability  # noqa: PLC0415

    foundational = {
        FoundationalCapability.AWARENESS: RefusalReason.NEEDS_AWARENESS,
        FoundationalCapability.MOVEMENT: RefusalReason.NEEDS_MOVEMENT,
        FoundationalCapability.LIMB_USE: RefusalReason.NEEDS_HANDS,
        FoundationalCapability.SPEECH: RefusalReason.NEEDS_VOICE,
        FoundationalCapability.SIGHT: RefusalReason.NEEDS_SIGHT,
        FoundationalCapability.HEARING: RefusalReason.NEEDS_HEARING,
    }
    if name in foundational:
        return foundational[name], {}
    # ``act`` is filled by ``bind_inputs`` with the action's name.
    return RefusalReason.NEEDS_CAPABILITY, {"capability": name.replace("_", " ")}


@dataclass(frozen=True)
class HasWayOfPerceiving(Requirement):
    """The actor perceives: she holds ``name`` (sight, for ``look``), or any capability an
    ``Application`` marks as a way of perceiving (``way_of_perceiving``) is above 0 for her
    after the room's lighting (#5350).

    Any sense satisfies the act, and an alternative sense shows the ordinary view. A miss
    reads as the lack of ``name`` itself ("Looking needs sight."), so it never names a
    sense she has not got. Reads ``get_effective_capability_value``, so a lighting row on
    the alternative capability darkens it as it does sight.
    """

    name: str
    line: ClassVar[str] = NOT_ABLE_MESSAGE

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
    ) -> Miss | None:
        miss = HasCapability(self.name).check(actor, value)
        if miss is None:
            return None
        from world.conditions.services import get_effective_capability_value  # noqa: PLC0415
        from world.mechanics.services import perceiving_applications  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return miss
        for application in perceiving_applications():
            if get_effective_capability_value(sheet, application.capability) >= 1:
                return None
        return miss


@dataclass(frozen=True)
class HasProperty(Requirement):
    """The input holds the property at or above ``minimum``.

    Reads ``world.mechanics.property_reader.read_property``, the one reader every server-side
    property question asks: a stored row, a tag on the active persona, or an active condition.

    A property some hidden condition (``is_visible_to_others`` False) can grant is one a holder
    may carry unseen (owner ruling 2026-12-16, "show all as valid"). For it the picker greys
    nothing: greying only those that visibly lack it would single out the hidden holder, so
    every target is offered. Once the act is tried a miss still names its reason ("I think
    revealing it on use is probably appropriate. Once you've committed using the ability and
    it fails, it's probably appropriate to know why", 2026-12-16); a hidden source never shows
    a level (``property_refusal``). A property no hidden condition can grant is greyed with
    its reason as well.
    """

    name: str
    minimum: int = 1
    line: ClassVar[str] = TARGET_INVALID_MESSAGE

    def _reading(self, value: object) -> PropertyReading:
        from world.mechanics.models import Property  # noqa: PLC0415
        from world.mechanics.property_reader import NO_PROPERTY, read_property  # noqa: PLC0415

        holder = _holder_of(value)
        prop = Property.objects.filter(name=self.name).first()
        if holder is None or prop is None:
            return NO_PROPERTY
        return read_property(holder, prop)

    def _can_be_held_unseen(self) -> bool:
        """Whether a condition that does not show to others can grant this property, on its
        template or on one of its stages."""
        from world.mechanics.models import Property  # noqa: PLC0415

        return (
            Property.objects.filter(name=self.name)
            .filter(
                Q(condition_templates__is_visible_to_others=False)
                | Q(condition_stages_carrying__condition__is_visible_to_others=False)
            )
            .exists()
        )

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the rule reads the input alone
        value: object,
    ) -> Miss | None:
        reading = self._reading(value)
        if reading.value >= self.minimum:
            return None
        return property_refusal(
            label_of(value),
            self.name,
            self.minimum,
            reading.value,
            shows=reading.shows,
        )

    def greys(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the rule reads the input alone
        value: object,
    ) -> bool:
        return not self._can_be_held_unseen()


@dataclass(frozen=True)
class Open(Requirement):
    """The container is open: one that cannot be closed is always open, and a closed one is
    named as closed, never searched. The typed menu's ``resolve_menu_target`` is the same
    rule where it lists what a container holds."""

    line: ClassVar[str] = TARGET_UNAVAILABLE_MESSAGE

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the rule reads the input alone
        value: object,
    ) -> Miss | None:
        from world.items.models import ItemInstance  # noqa: PLC0415

        if not isinstance(value, ItemInstance):
            return None
        if not value.template.supports_open_close or value.is_open:
            return None
        return RefusalReason.CLOSED, {"target": label_of(value)}


@dataclass(frozen=True)
class IsItem(Requirement):
    """The input is an item, or the game object of one, not an object with no item behind it:
    the act works on items.

    A thing the actor holds is found whatever it is, so this is what refuses a pebble to a
    ``give`` in the shared line for a found target that cannot be used. A caller that holds
    an item's game object and not its row (a servant, a staged flow, a REST view) is read as
    the item the object is attached to, the way ``Carried`` reads it.
    """

    line: ClassVar[str] = TARGET_INVALID_MESSAGE

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the rule reads the input alone
        value: object,
    ) -> Miss | None:
        return None if item_of(value) is not None else (None, {})


def _holder_of(value: object) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM - a prop or a person
    """The game object a property of ``value`` is read from, or None when it has none."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from world.items.models import ItemInstance  # noqa: PLC0415

    if isinstance(value, PersonInput):
        return value.character
    if isinstance(value, ItemInstance):
        return value.game_object
    return value if isinstance(value, ObjectDB) else None
