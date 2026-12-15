"""Door lock/unlock Actions (#1866) and pick/break Actions (#2176).

Lock state is a plain Evennia attribute on the Exit object (``db.locked``)
— no new Django model, no migration. Room-owner/tenant gated, not
key-item gated (user decision, spec #1866): the simplest option reusing the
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
from actions.errors import TARGET_INVALID_MESSAGE, InputRefused, RefusalReason
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import Shape, best_named, perceives
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import (
    HasCharacterSheetPrerequisite,
    IsExitRoomOwnerPrerequisite,
    Prerequisite,
)
from actions.types import ActionContext, ActionResult, TargetType
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.communication import message_location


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
        return [each for each in room.contents if each.destination and perceives(actor, each)]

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


def _not_locked(actor: ObjectDB, exit_obj: ObjectDB) -> ActionResult:
    """The refusal for an exit the act needs locked: the shared line and the property reason."""
    refused = InputRefused(
        TARGET_INVALID_MESSAGE,
        RefusalReason.LACKS_PROPERTY,
        {"target": f"The {exit_obj.get_display_name(actor)}", "property": "locked"},
    )
    return ActionResult(success=False, message=refused.user_message)


@dataclass
class LockAction(Action):
    """Lock an exit, blocking traversal for anyone but the room's owner/tenant."""

    key: str = "lock_exit"
    name: str = "Lock Exit"
    icon: str = "lock"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _EXIT_INPUT

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsExitRoomOwnerPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = kwargs["exit"]
        exit_obj.db.locked = True
        return ActionResult(success=True, message=f"You lock {exit_obj.key}.")


@dataclass
class UnlockAction(Action):
    """Unlock an exit."""

    key: str = "unlock_exit"
    name: str = "Unlock Exit"
    icon: str = "lock-open"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _EXIT_INPUT

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsExitRoomOwnerPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        exit_obj = kwargs["exit"]
        exit_obj.db.locked = False
        return ActionResult(success=True, message=f"You unlock {exit_obj.key}.")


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

    On success, unlocks the exit (``db.locked = False``). Either way,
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

        if not exit_obj.db.locked:
            return _not_locked(actor, exit_obj)

        from world.checks.models import CheckType  # noqa: PLC0415
        from world.checks.services import perform_check  # noqa: PLC0415

        check_type = CheckType.objects.filter(name="Lockpicking", is_active=True).first()
        if check_type is None:
            return ActionResult(success=False, message="Lockpicking isn't available right now.")

        check_result = perform_check(actor, check_type, target_difficulty=0)

        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)

        if check_result.outcome and check_result.outcome.success_level > 0:
            exit_obj.db.locked = False
            message_location(
                actor_state,
                "$You() $conj(pick) the lock on {target}.",
                mapping={"target": exit_obj},
            )
            success = True
            message = f"You pick the lock on {exit_obj.key}."
        else:
            message_location(
                actor_state,
                "$You() $conj(fumble) with the lock on {target}.",
                mapping={"target": exit_obj},
            )
            success = False
            message = f"You fail to pick the lock on {exit_obj.key}."

        _record_breakin_deed(
            actor, exit_obj, title_prefix="Lockpicking", concealed=True, base_value=0
        )

        return ActionResult(success=success, message=message)


@dataclass
class BreakExitAction(Action):
    """Break through a locked and/or barred exit — loud, always succeeds.

    Forces through either gate: unlocks the exit (``db.locked = False``) if
    locked, and/or drops any active ``ExitBarsDetails`` level by 1 (#2177),
    dissolving the bars entirely once the level would drop below 1. Also
    damages the building's condition tier by 1 (floored at DECAYED), emits
    a loud room echo, and creates a non-concealed Legend deed tagged with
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

        from evennia_extensions.models import ExitProfile  # noqa: PLC0415
        from world.room_features.models import ExitBarsDetails  # noqa: PLC0415

        exit_profile = ExitProfile.objects.filter(objectdb=exit_obj).first()
        bars = (
            ExitBarsDetails.objects.filter(exit_profile=exit_profile).active().first()
            if exit_profile is not None
            else None
        )
        was_locked = bool(exit_obj.db.locked)
        if not was_locked and bars is None:
            return _not_locked(actor, exit_obj)

        if was_locked:
            exit_obj.db.locked = False
        if bars is not None:
            from django.utils import timezone as _tz  # noqa: PLC0415

            if bars.level <= 1:
                bars.dissolved_at = _tz.now()
                bars.save(update_fields=["dissolved_at"])
            else:
                bars.level -= 1
                bars.save(update_fields=["level"])

        from world.buildings.constants import ConditionTier  # noqa: PLC0415
        from world.buildings.room_services import building_for_room  # noqa: PLC0415
        from world.buildings.upkeep_services import set_condition_tier  # noqa: PLC0415

        building = building_for_room(exit_obj.location)
        if building is not None:
            new_tier = max(ConditionTier.DECAYED, building.condition_tier - 1)
            set_condition_tier(building, new_tier)

        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)
        message_location(
            actor_state,
            "$You() $conj(break) through {target}! A loud crack echoes through the area.",
            mapping={"target": exit_obj},
        )

        _record_breakin_deed(
            actor, exit_obj, title_prefix="Break-in", concealed=False, base_value=0
        )

        return ActionResult(success=True, message=f"You break through {exit_obj.key}!")
