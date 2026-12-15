"""What an act needs, checked after its input is found (#5350).

A requirement is never part of finding an input: a wall that is not movable is still found by
name, and the player is told why they cannot lift it. A requirement answers with a shared
reason and the values that fill its template, or None when it holds.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from django.db.models import Q

from actions.errors import (
    NOT_ABLE_MESSAGE,
    TARGET_INVALID_MESSAGE,
    TARGET_UNAVAILABLE_MESSAGE,
    RefusalReason,
)
from actions.inputs.shapes import item_of, label_of
from actions.types import PersonInput

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

# A miss: the reason, and the values that fill its template. A requirement whose line says it
# all (a thing that is no item) misses with no reason.
Miss = tuple[RefusalReason | None, dict[str, str]]


def read_property(obj: ObjectDB, name: str) -> int:  # noqa: OBJECTDB_PARAM - any prop or person
    """What ``obj`` holds of the property called ``name``, 0 when it holds none.

    The same read as ``world.mechanics.models.Prerequisite.evaluate``: the stored
    ``ObjectProperty`` value, or 1 when an active condition on it grants the property (its
    template's or its current stage's ``properties``), whichever is higher. A granted
    property carries no magnitude, so it meets a presence check and nothing above it.
    Step 8 of #5350 replaces this with the one shared reader.
    """
    from world.conditions.services import _active_matching_instances  # noqa: PLC0415
    from world.mechanics.models import ObjectProperty  # noqa: PLC0415

    stored = ObjectProperty.objects.filter(object=obj, property__name=name).first()
    value = stored.value if stored is not None else 0
    granted = _active_matching_instances(
        [obj],
        Q(condition__properties__name=name) | Q(current_stage__properties__name=name),
    ).exists()
    return max(value, 1) if granted else value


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
        )
        from world.conditions.models import CapabilityType  # noqa: PLC0415
        from world.conditions.services import get_effective_capability_value  # noqa: PLC0415

        sheet = actor.character_sheet
        capability = CapabilityType.objects.filter(name=self.name).first()
        if capability is None and self.name in FOUNDATIONAL_CAPABILITY_NAMES:
            return None
        held = (
            0
            if sheet is None or capability is None
            else get_effective_capability_value(sheet, capability)
        )
        if held >= self.minimum:
            return None
        # ``act`` is filled by ``bind_inputs`` with the action's name.
        return RefusalReason.NEEDS_CAPABILITY, {
            "capability": self.name,
            "level": str(self.minimum),
        }


@dataclass(frozen=True)
class HasProperty(Requirement):
    """The input holds the property at or above ``minimum``."""

    name: str
    minimum: int = 1
    line: ClassVar[str] = TARGET_INVALID_MESSAGE

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the rule reads the input alone
        value: object,
    ) -> Miss | None:
        holder = _holder_of(value)
        if holder is not None and read_property(holder, self.name) >= self.minimum:
            return None
        return RefusalReason.LACKS_PROPERTY, {
            "target": label_of(value),
            "property": self.name,
        }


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
