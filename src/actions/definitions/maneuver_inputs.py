"""What the ``combat`` maneuvers are typed with, and how bound inputs reach their bodies (#5350).

A maneuver declares the inputs its telnet line names (an ally, an opponent, a technique), each
with ``kwarg_for_web`` set to the id key the web already sends (``ally_participant_id``,
``opponent_id``, ``technique_id``). ``bind_inputs`` finds the row from a typed name or from that
id, and leaves it under the input's own name; the input's ``wire`` then writes the row's number back
under the id key, so each body reads one id from either client, as it always has.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.definitions.fight_shapes import ActiveAlly, ActiveOpponent, pk_of
from actions.inputs.kinds import IdUnder
from actions.inputs.shapes import NamedRow, Present, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import character_of

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

# The one word the player types for "no destination": the damage is simply turned aside.
AWAY = "away"
# What ``dodgewith`` takes for "my saved one".
DEFAULT_WORD = "default"
# What a Strike with no weapon is typed as.
BARE_HANDS_WORDS = frozenset({"hands", "bare hands", "fists", "fist", "bare"})


def fighter_wire(who: object) -> dict[str, int]:
    """The id key a fighter (an ally or an opponent) is read under by the maneuver bodies."""
    return fighter_ids(who)


def weapon_wire(weapon: object) -> dict[str, int]:
    """A weapon's number as ``weapon_id``; bare hands are no weapon."""
    if weapon is None or isinstance(weapon, BareHands):
        return {}
    return IdUnder("weapon_id")(weapon)


def item_wire(item: object) -> dict[str, int]:
    """The carried item's number as ``item_instance_id``."""
    from actions.definitions.item_helpers import resolve_item_instance  # noqa: PLC0415

    found = None if item is None else resolve_item_instance(item)
    return {} if found is None else {"item_instance_id": found.pk}


def soulfray_wire(consented: object) -> dict[str, bool]:
    """The ``soulfray`` switch is the consent to the Soulfray risk."""
    return {"confirm_soulfray_risk": True} if consented else {}


def destination_wire(destination: object) -> dict[str, int]:
    """Where a redirected blow lands, as the opponent or the object's number; away is none."""
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    if destination is None or destination == AWAY:
        return {}
    if isinstance(destination, CombatOpponent):
        return {"redirect_opponent_target_id": destination.pk}
    return {"redirect_object_target_id": character_of(destination).pk}


def dodge_technique_wire(technique: object) -> dict[str, Any]:
    """The technique of a fight's dodge: its number, or ``""`` for ``default`` (no technique)."""
    if technique == DEFAULT_WORD:
        return {"technique_id": ""}
    return IdUnder("technique_id")(technique)


def default_technique_wire(technique: object) -> dict[str, Any]:
    """The technique saved as the default dodge: its number, and that it is to be saved."""
    return {**IdUnder("technique_id")(technique), "save_default": True}


def autopull_off_wire(_switched: object) -> dict[str, bool]:
    """``off`` turns the defensive pull off; a tier turns it on (the action reads the tier)."""
    return {"auto_pull": False}


@dataclass(frozen=True)
class AnyFighter(Shape):
    """An active ally or an active opponent of the actor's fight, by name.

    What ``taunt`` and ``use ... on`` name: an ally is tried first, then an opponent. The value
    is a ``CombatParticipant`` or a ``CombatOpponent``.
    """

    def _shapes(self) -> tuple[Shape, ...]:
        return (ActiveAlly(), ActiveOpponent())

    def closed_to(self, actor: ObjectDB) -> str | None:
        """Why the actor's own fight takes no name now. In no fight, a name is just not found:
        ``taunt`` and ``use`` work there too, and a mistyped name must be named."""
        from actions.definitions.combat_maneuvers import (  # noqa: PLC0415
            NOT_IN_ACTIVE_ROUND_MESSAGE,
        )

        reason = ActiveAlly().closed_to(actor)
        return None if reason == NOT_IN_ACTIVE_ROUND_MESSAGE else reason

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(each.admits(actor, value, bound) for each in self._shapes())

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        found: list[Any] = []
        for each in self._shapes():
            found.extend(each.named(actor, text, bound))
        return found

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        rows: list[Any] = []
        for each in self._shapes():
            rows.extend(each.offered(actor, bound) or [])
        return rows

    def label(self, value: object) -> str:
        """An ally by the face worn, an opponent by its name."""
        return ActiveAlly().label(value)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


@dataclass(frozen=True)
class RedirectDestination(Shape):
    """Where a redirected blow lands: ``away``, an opponent of the fight, or an object here.

    The value is ``AWAY``, a ``CombatOpponent`` or an object of the room.
    """

    needs_room: ClassVar[bool] = True

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if value == AWAY:
            return True
        if ActiveOpponent().admits(actor, value, bound):
            return True
        return Present().admits(actor, value, bound)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        if text.strip().lower() == AWAY:
            return [AWAY]
        found = ActiveOpponent().named(actor, text, bound)
        return found or Present().named(actor, text, bound)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


@dataclass(frozen=True)
class StrikeWeapon(Shape):
    """A weapon the actor has equipped, by the name it shows; or bare hands.

    The value is the ``ItemInstance``, or ``BARE`` for her hands. The web sends an
    item's number as ``weapon_id``.
    """

    def _items(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[Any]:
        from world.combat.services import strike_weapon_options  # noqa: PLC0415

        # A weapon that can be thrown is offered twice (as itself and thrown); the throw is the
        # ``thrown`` flag, so the weapon is one entry here and a name finds it once.
        held = {
            option.item_instance.pk: option.item_instance
            for option in strike_weapon_options(actor)
            if option.item_instance is not None
        }
        return list(held.values())

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if value == AWAY:
            return False
        if isinstance(value, BareHands):
            return True
        return any(item.pk == pk_of(value) for item in self._items(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        if text.strip().lower() in BARE_HANDS_WORDS:
            return [BARE]
        return best_named(text, self._items(actor), lambda item: [item.display_name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._items(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        weapon_id = id_kwarg(raw_id)
        return next((item for item in self._items(actor) if item.pk == weapon_id), None)


@dataclass(frozen=True)
class BareHands:
    """A Strike with no weapon in the hand."""


BARE = BareHands()


def fighter_ids(who: object) -> dict[str, int]:
    """The id key a fighter (an ally or an opponent) is read under by the maneuver bodies."""
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    if who is None:
        return {}
    key = "opponent_id" if isinstance(who, CombatOpponent) else "ally_participant_id"
    return {key: who.pk}  # ty: ignore[unresolved-attribute]


def _all_combos(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - every combo is open to name
) -> Any:
    from world.combat.models import ComboDefinition  # noqa: PLC0415

    return ComboDefinition.objects.all()


def combo_named() -> NamedRow:
    """A combo definition, by name or number."""
    from world.combat.models import ComboDefinition  # noqa: PLC0415

    return NamedRow(ComboDefinition, _all_combos)


@dataclass(frozen=True)
class DodgeTechnique(Shape):
    """A technique of the actor's that dodges, by name; or ``default``, her saved one.

    The value is a ``Technique``, or ``DEFAULT_WORD``. Which techniques dodge is the action's
    call (it refuses a technique that does not), so any technique she knows is found here.
    """

    def _known(self) -> Shape:
        from actions.inputs.shapes import KnownTechnique  # noqa: PLC0415

        return KnownTechnique()

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return value == DEFAULT_WORD or self._known().admits(actor, value, bound)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        if text.strip().lower() == DEFAULT_WORD:
            return [DEFAULT_WORD]
        return self._known().named(actor, text, bound)

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._known().offered(actor, bound)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return self._known().lookup_id(actor, raw_id, suffix)
