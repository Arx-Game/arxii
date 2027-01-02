"""Door Actions: lock/unlock (#1866), pick/break (#2176) and knock (#5819).

Lock state is two columns on the exit's ``ExitProfile``: ``is_locked`` and ``lock_level``
(#5350). Locking and unlocking flip ``is_locked`` and leave the level as it was. Room-owner/tenant
gated, not key-item gated (user decision, spec #1866): the simplest option reusing the
existing room-ownership substrate.

``PickLockAction`` and ``BreakExitAction`` (#2176) are the intruder path past
those locks: pick is quiet and check-gated (Wits + Skulduggery), break is loud
and always succeeds but damages building condition. Both leave crime-tagged
Legend deeds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.room_target_helpers import MENU_TARGET_KEY, current_persona, room_target
from actions.errors import (
    TARGET_INVALID_MESSAGE,
    TARGET_UNAVAILABLE_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import Shape, best_named, perceives
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import (
    HasCharacterSheetPrerequisite,
    IsExitRoomOwnerPrerequisite,
    Prerequisite,
)
from actions.target_menu_types import MenuTargetKind
from actions.types import ActionContext, ActionResult, TargetType
from core.message_text import as_written
from evennia_extensions.models import ExitProfile
from evennia_extensions.services.exits import is_locked, is_open_way, is_secret, set_locked
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.communication import message_location
from flows.service_functions.perception_registry import resolve_broadcast_exclusions
from world.apartments.constants import DOOR_NOT_FORCEABLE_MESSAGE
from world.apartments.doors import (
    apartment_behind,
    apartment_left_by,
    door_is_withheld,
    exits_a_lock_moves,
    forcing_refused,
    hidden_door_ids,
    holding_halves,
    room_the_lock_guards,
    rooms_the_door_opens_to,
)
from world.scenes.models import Persona


@dataclass(frozen=True)
class ExitHere(Shape):
    """An exit that stands in the actor's room and that she perceives, by its name or an alias.

    The value is the exit object. The web sends its number under ``exit_id``.
    """

    needs_room: ClassVar[bool] = True

    @staticmethod
    def _exits(
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[ObjectDB]:
        """The exits of the room she stands in that she perceives."""
        room = actor.location
        if room is None:
            return []
        # An absent resident's apartment door is not named to a stranger (#5819).
        doors = hidden_door_ids(room, actor)
        return [
            each
            for each in room.contents
            if each.destination and each.pk not in doors and perceives(actor, each)
        ]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, ObjectDB) and any(
            each.pk == value.pk for each in self._exits(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._exits(actor), lambda each: [each.key, *each.aliases.all()])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._exits(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        exit_id = id_kwarg(raw_id)
        return next((each for each in self._exits(actor) if each.pk == exit_id), None)


_EXIT_INPUT: dict[str, InputKind] = {"exit": Target(ExitHere())}
# Optional, because the web's exit menu names the exit under ``menu_target`` instead.
_MENU_EXIT_INPUT: dict[str, InputKind] = {"exit": Target(ExitHere(), optional=True)}


_UNNAMED_DOOR = "a door"
OPEN_WAY_MESSAGE = "There is no door there."
KNOCK_WHERE_MESSAGE = "Knock at one of the exits in this room."


def _door_words(exit_obj: ObjectDB | None) -> str:
    """How a knock names a door: by its exit, or not at all.

    Not when the exit is secret (#6300), nor when its resident is away."""
    if exit_obj is None or is_secret(exit_obj) or door_is_withheld(exit_obj):
        return _UNNAMED_DOOR
    if apartment_left_by(exit_obj) is not None:
        return "the door"
    if apartment_behind(exit_obj) is not None:
        return f"{exit_obj.key}'s door"
    return f"the door ({exit_obj.key})"


def _named_to_the_room(exit_obj: ObjectDB) -> ObjectDB | str:
    """What a line the whole room reads calls an exit: some there may not have found it."""
    return _UNNAMED_DOOR if is_secret(exit_obj) else exit_obj


def _heard_inside(exit_obj: ObjectDB, room: ObjectDB) -> None:
    """Tell the room behind ``exit_obj`` of a knock, never who knocked.

    Sent from no one, so no listener's line or message data carries the knocker.
    """
    destination = exit_obj.destination
    way_back = next(
        (each for each in destination.contents if each.destination == room),
        None,
    )
    line = f"Someone knocks at {_door_words(way_back)}."
    destination.msg_contents(
        as_written(line), exclude=resolve_broadcast_exclusions(destination) or None
    )


_EXIT_MENU: frozenset[MenuTargetKind] = frozenset({MenuTargetKind.EXITS})


def _exit_named(actor: ObjectDB | None, kwargs: dict[str, Any]) -> ObjectDB | None:
    """The exit meant, from the typed line or the web's exit menu."""
    if MENU_TARGET_KEY not in kwargs:
        return kwargs.get("exit")
    resolved = room_target(actor, kwargs, _EXIT_MENU)
    if resolved is None or not ExitHere().admits(actor, resolved.game_object, {}):
        return None
    return resolved.game_object


@dataclass
class KnockAction(Action):
    """Knock at an exit: the room behind it hears, and nothing comes back (#5819).

    What the knocker and those beside them are told is the same whether or not anyone is
    behind the door.
    """

    key: str = "knock"
    name: str = "Knock"
    icon: str = "door"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE
    menu_kinds: ClassVar[frozenset[MenuTargetKind]] = _EXIT_MENU

    inputs: ClassVar[dict[str, InputKind]] = _MENU_EXIT_INPUT

    def is_applicable(self, actor: ObjectDB | None, *, kwargs: dict[str, Any]) -> bool:
        if MENU_TARGET_KEY not in kwargs:
            return True
        exit_obj = _exit_named(actor, kwargs)
        return exit_obj is not None and not is_open_way(exit_obj)

    def get_prerequisites(self) -> list[Prerequisite]:
        return [*super().get_prerequisites(), HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = _exit_named(actor, kwargs)
        if exit_obj is None:
            return ActionResult(success=False, message=KNOCK_WHERE_MESSAGE)
        if is_open_way(exit_obj):
            return ActionResult(success=False, message=OPEN_WAY_MESSAGE)
        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)
        words = as_written(_door_words(exit_obj))
        message_location(actor_state, f"$You() $conj(knock) at {words}.")
        _heard_inside(exit_obj, actor.location)
        return ActionResult(success=True)


def _not_locked(actor: ObjectDB, exit_obj: ObjectDB) -> ActionResult:
    """The refusal for an exit the act needs locked: the shared line and the property reason."""
    refused = InputRefused(
        TARGET_INVALID_MESSAGE,
        RefusalReason.LACKS_PROPERTY,
        {"target": f"The {exit_obj.get_display_name(actor)}", "property": "locked"},
    )
    return ActionResult(success=False, message=refused.user_message)


class _MayMoveLock(IsExitRoomOwnerPrerequisite):
    """Standing at the door, for an exit named by the typed line or by the exit menu."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        kwargs = (context or {}).get("kwargs", {})
        named = {"kwargs": {**kwargs, "exit": _exit_named(actor, kwargs)}}
        return super().is_met(actor, target, named)


@dataclass
class _LockMoveAction(Action):
    """What locking and unlocking share: the exit, who may, and when the exit menu offers it."""

    category: str = "locations"
    target_type: TargetType = TargetType.SELF
    menu_kinds: ClassVar[frozenset[MenuTargetKind]] = _EXIT_MENU
    inputs: ClassVar[dict[str, InputKind]] = _MENU_EXIT_INPUT
    locks: ClassVar[bool]
    done: ClassVar[str]

    def get_prerequisites(self) -> list[Prerequisite]:
        return [_MayMoveLock()]

    def is_applicable(self, actor: ObjectDB | None, *, kwargs: dict[str, Any]) -> bool:
        if MENU_TARGET_KEY not in kwargs:
            return True
        exit_obj = _exit_named(actor, kwargs)
        persona = current_persona(actor)
        if exit_obj is None or persona is None or is_open_way(exit_obj):
            return False
        opens = rooms_the_door_opens_to(exit_obj, persona)
        # A lock on either exit of the door shuts the room it guards.
        shut = {room.pk for half, room in opens if is_locked(half)}
        if not self.locks:
            return bool(shut)
        moved = self._halves(exit_obj, persona)
        return any(room.pk not in shut for half, room in opens if half in moved)

    def _halves(self, exit_obj: ObjectDB, persona: Persona | None) -> list[ObjectDB]:
        """The exits of this door that the act moves; none where the persona has no say."""
        if persona is None:
            return []
        opens = rooms_the_door_opens_to(exit_obj, persona)
        if self.locks and opens:
            return exits_a_lock_moves(exit_obj, persona)
        return [half for half, _ in opens]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = _exit_named(actor, kwargs)
        if self.locks and is_open_way(exit_obj):
            return ActionResult(success=False, message=OPEN_WAY_MESSAGE)
        for half in self._halves(exit_obj, current_persona(actor)):
            set_locked(half, self.locks)
        return ActionResult(success=True, message=self.done.format(exit=exit_obj.key))


@dataclass
class LockAction(_LockMoveAction):
    """Lock an exit, blocking traversal for anyone but the room's owner/tenant."""

    key: str = "lock_exit"
    name: str = "Lock Exit"
    icon: str = "lock"
    locks: ClassVar[bool] = True
    done: ClassVar[str] = "You lock {exit}."


@dataclass
class UnlockAction(_LockMoveAction):
    """Unlock an exit."""

    key: str = "unlock_exit"
    name: str = "Unlock Exit"
    icon: str = "lock-open"
    locks: ClassVar[bool] = False
    done: ClassVar[str] = "You unlock {exit}."


# ---------------------------------------------------------------------------
# Intruder Actions (#2176)
# ---------------------------------------------------------------------------


def _burglary_crime_kind():
    """Lazy CrimeKind row for break-ins (mirrors _theft_crime_kind idiom)."""
    from world.justice.models import CrimeKind  # noqa: PLC0415

    kind, _ = CrimeKind.objects.get_or_create(
        slug="burglary",
        defaults={
            "name": "Burglary",
            "description": "Breaking in to take: walls breached, locks forced.",
        },
    )
    return kind


def _crime_source_type():
    """Lazy LegendSourceType row (mirrors _theft_source_type idiom)."""
    from world.societies.models import LegendSourceType  # noqa: PLC0415

    source_type, _ = LegendSourceType.objects.get_or_create(
        name="Crime",
        defaults={"description": "Personal antagonistic acts against another persona."},
    )
    return source_type


def _record_breakin_deed(
    actor: ObjectDB,
    exit_obj: ObjectDB,
    *,
    title_prefix: str,
    concealed: bool,
    base_value: int,
) -> None:
    """Create a crime-tagged deed for a pick/break attempt.

    ``base_value`` is 0 per #3463: Legend is settled at the END of a story unit
    from what was at stake, never minted at the act. The deed row survives
    because it carries the crime tag, its evidence, its witnesses and knowledge
    spread — none of which read ``base_value`` — but it is worth no Legend on
    its own. A heist full of dangerous acts pays at the heist's settlement.

    Mirrors ``_record_theft_deed`` in ``flows/service_functions/inventory.py``:
    resolve persona + scene from the actor, then call ``create_solo_deed``
    with ``crime_kinds=[burglary]`` and the requested concealment.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.societies.services import create_solo_deed  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return

    persona = active_persona_for_sheet(sheet)
    scene = get_active_scene(actor.location)
    create_solo_deed(
        persona,
        f"{title_prefix} at {exit_obj.key}",
        _crime_source_type(),
        base_value,
        scene=scene,
        crime_kinds=[_burglary_crime_kind()],
        concealed=concealed,
    )


@dataclass
class PickLockAction(Action):
    """Pick a locked exit — quiet, check-gated (Wits + Skulduggery).

    The roll is against the difficulty of the lock's level (``ExitProfile.lock_level``). On
    success, unlocks the exit. Either way,
    creates a concealed Legend deed tagged with the ``burglary`` CrimeKind
    so the justice/heat system tracks the attempt.
    """

    key: str = "pick_lock"
    name: str = "Pick Lock"
    icon: str = "key"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _EXIT_INPUT

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = kwargs["exit"]

        # The lock may be on either side of the door (#5829).
        locked = [each for each in holding_halves(exit_obj) if is_locked(each)]
        if any(forcing_refused(each) for each in [exit_obj, *locked]):
            return ActionResult(success=False, message=DOOR_NOT_FORCEABLE_MESSAGE)
        if not locked:
            return _not_locked(actor, exit_obj)

        from world.checks.models import CheckType  # noqa: PLC0415
        from world.checks.services import difficulty_points, perform_check  # noqa: PLC0415

        check_type = CheckType.objects.filter(name="Lockpicking", is_active=True).first()
        if check_type is None:
            return ActionResult(success=False, message="Lockpicking isn't available right now.")

        lock_level = max(ExitProfile.get_or_create_for_exit(each).lock_level for each in locked)
        check_result = perform_check(
            actor, check_type, target_difficulty=difficulty_points(lock_level)
        )

        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)

        if check_result.outcome and check_result.outcome.success_level > 0:
            for each in locked:
                set_locked(each, False)
            message_location(
                actor_state,
                "$You() $conj(pick) the lock on {target}.",
                mapping={"target": _named_to_the_room(exit_obj)},
            )
            success = True
            message = f"You pick the lock on {exit_obj.key}."
        else:
            message_location(
                actor_state,
                "$You() $conj(fumble) with the lock on {target}.",
                mapping={"target": _named_to_the_room(exit_obj)},
            )
            success = False
            message = f"You fail to pick the lock on {exit_obj.key}."

        _record_breakin_deed(
            actor, exit_obj, title_prefix="Lockpicking", concealed=True, base_value=0
        )

        return ActionResult(success=success, message=message)


@dataclass
class BreakExitAction(Action):
    """Strike a locked and/or barred exit: damage against it, loud, and it may hold.

    A strike is a blow to the exit's pool (``strike_thing``). While bars stand their level is
    the exit's toughness; when the blows empty the pool the bars dissolve and the pool starts
    over, so the next strike works on the door behind. With no bars the door's durability
    property is its toughness (the default durability row when it holds none), and an emptied
    pool breaks the lock (``is_locked`` cleared). Every strike echoes loud through the room.
    When one breaks something (the bars or the lock) it also damages the building's condition
    tier by 1 (floored at DECAYED) and creates a non-concealed Legend deed tagged with
    ``burglary``.
    """

    key: str = "break_exit"
    name: str = "Break Exit"
    icon: str = "hammer"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _EXIT_INPUT

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = kwargs["exit"]

        from world.combat.services.declarations.strike import (  # noqa: PLC0415
            strike_weapon_options,
        )
        from world.combat.services.thing_damage import (  # noqa: PLC0415
            StrikeNotSetUp,
            strike_thing,
        )
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        held = holding_halves(exit_obj)
        if any(forcing_refused(each) for each in [exit_obj, *held]):
            return ActionResult(success=False, message=DOOR_NOT_FORCEABLE_MESSAGE)
        if not held:
            return _not_locked(actor, exit_obj)

        # The bars' level, the dissolving of the bars and the breaking of the lock are
        # strike_thing's, so a Strike at this exit in a fight breaks it the same way.
        try:
            struck = strike_thing(
                actor.sheet_data,
                exit_obj,
                weapon=strike_weapon_options(actor)[0].item_instance,
                technique=None,
                scene=get_active_scene(actor.location),
            )
        except StrikeNotSetUp:
            return ActionResult(success=False, message=TARGET_UNAVAILABLE_MESSAGE)

        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)
        if not struck.broken:
            message_location(
                actor_state,
                "$You() $conj(batter) {target} and it holds. A loud crack echoes through the area.",
                mapping={"target": _named_to_the_room(exit_obj)},
            )
            return ActionResult(success=True, message=f"You batter {exit_obj.key} and it holds.")

        from world.buildings.constants import ConditionTier  # noqa: PLC0415
        from world.buildings.room_services import building_for_room  # noqa: PLC0415
        from world.buildings.upkeep_services import set_condition_tier  # noqa: PLC0415

        # From outside, the exit struck stands in no building: ask the room it guards.
        building = building_for_room(room_the_lock_guards(exit_obj))
        if building is not None:
            new_tier = max(ConditionTier.DECAYED, building.condition_tier - 1)
            set_condition_tier(building, new_tier)

        message_location(
            actor_state,
            "$You() $conj(break) through {target}! A loud crack echoes through the area.",
            mapping={"target": _named_to_the_room(exit_obj)},
        )

        _record_breakin_deed(
            actor, exit_obj, title_prefix="Break-in", concealed=False, base_value=0
        )

        return ActionResult(success=True, message=f"You break through {exit_obj.key}!")
