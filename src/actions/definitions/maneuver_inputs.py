"""What the ``combat`` maneuvers are typed with, and how bound inputs reach their bodies (#5350).

A maneuver declares the inputs its telnet line names (an ally, an opponent, a technique), each
with ``kwarg_for_web`` set to the id key the web already sends (``ally_participant_id``,
``opponent_id``, ``technique_id``). ``bind_inputs`` finds the row from a typed name or from that
id, and leaves it under the input's own name; ``legacy_ids`` then writes the row's number back
under the id key, so each body reads one id from either client, as it always has.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.definitions.fight_shapes import ActiveAlly, ActiveOpponent, pk_of
from actions.inputs.shapes import NamedRow, Present, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import character_of

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

# The bound input name -> the id key the maneuver bodies (and the web) read.
ID_KEYS: dict[str, str] = {
    "ally": "ally_participant_id",
    "opponent": "opponent_id",
    "technique": "technique_id",
    "resonance": "resonance_id",
    "combo": "combo_id",
}

# The one word the player types for "no destination": the damage is simply turned aside.
AWAY = "away"
# What ``dodgewith`` takes for "my saved one".
DEFAULT_WORD = "default"
# What ``autopull`` takes for "no defensive pull".
OFF_WORD = "off"
# What a Strike with no weapon is typed as.
BARE_HANDS_WORDS = frozenset({"hands", "bare hands", "fists", "fist", "bare"})


def _read_ids(kwargs: dict[str, Any]) -> None:
    for name, key in ID_KEYS.items():
        value = kwargs.get(name)
        if value is not None and pk_of(value) is not None:
            kwargs[key] = value.pk


def _read_dodge_settings(kwargs: dict[str, Any]) -> None:
    default_technique = kwargs.get("default_technique")
    if default_technique is not None:
        kwargs["technique_id"] = default_technique.pk
        kwargs["save_default"] = True
    if kwargs.get("technique") == DEFAULT_WORD:
        kwargs["technique_id"] = ""
    autopull = kwargs.get("autopull")
    if autopull is not None:
        kwargs["auto_pull"] = autopull > 0
        if autopull > 0:
            kwargs["pull_tier"] = autopull


def _read_redirect(kwargs: dict[str, Any]) -> None:
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    destination = kwargs.get("destination")
    if destination is None or destination == AWAY:
        return
    if isinstance(destination, CombatOpponent):
        kwargs["redirect_opponent_target_id"] = destination.pk
    else:
        kwargs["redirect_object_target_id"] = character_of(destination).pk


def _read_bound(kwargs: dict[str, Any]) -> None:
    """Write what the bound inputs mean under the keys the maneuver bodies read."""
    from actions.definitions.item_helpers import resolve_item_instance  # noqa: PLC0415

    _read_ids(kwargs)
    _read_dodge_settings(kwargs)
    _read_redirect(kwargs)
    if kwargs.get("soulfray"):
        kwargs["confirm_soulfray_risk"] = True
    kwargs.update(fighter_ids(kwargs.get("who")))
    weapon = kwargs.get("weapon")
    if weapon is not None and not isinstance(weapon, BareHands):
        kwargs["weapon_id"] = weapon.pk
    item = kwargs.get("item")
    found = None if item is None else resolve_item_instance(item)
    if found is not None:
        kwargs["item_instance_id"] = found.pk


class LegacyIdInputs:
    """Mixin for an action whose inputs are read by a body that takes ids.

    After the inputs are bound, writes each bound row's number under the id key the body (and
    the web) read, before the intent event and the prerequisites run.
    """

    def _bind_inputs(self, context: Any, actor: ObjectDB | None) -> Any:
        refusal = super()._bind_inputs(context, actor)  # ty: ignore[unresolved-attribute]
        if refusal is None:
            _read_bound(context.kwargs)
        return refusal


@dataclass(frozen=True)
class AnyFighter(Shape):
    """An active ally or an active opponent of the actor's fight, by name.

    What ``taunt`` and ``use ... on`` name: an ally is tried first, then an opponent. The value
    is a ``CombatParticipant`` or a ``CombatOpponent``.
    """

    def _shapes(self) -> tuple[Shape, ...]:
        return (ActiveAlly(), ActiveOpponent())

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

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


@dataclass(frozen=True)
class RedirectDestination(Shape):
    """Where a redirected blow lands: ``away``, an opponent of the fight, or an object here.

    The value is ``AWAY``, a ``CombatOpponent`` or an object of the room.
    """

    needs_room = True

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

        return [
            option.item_instance
            for option in strike_weapon_options(actor)
            if option.item_instance is not None
        ]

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


@dataclass(frozen=True)
class AutoPullTier(Shape):
    """The tier of the saved defensive pull: ``1`` to ``3``, or ``off`` for none (0).

    The value is the whole number. The action's own check keeps it between 0 and 3.
    """

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, int) and 0 <= value <= MAX_AUTOPULL_TIER

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        wanted = text.strip().lower()
        if wanted == OFF_WORD:
            return [0]
        if wanted.isascii() and wanted.isdigit() and int(wanted) <= MAX_AUTOPULL_TIER:
            return [int(wanted)]
        return []

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


MAX_AUTOPULL_TIER = 3
