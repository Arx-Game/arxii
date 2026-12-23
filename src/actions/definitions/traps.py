"""Trap interaction actions (#1051, #520 Phase 6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.db.models import Q

from actions.base import Action
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.inputs.kinds import InputKind, Number, Record, sent_as
from actions.inputs.shapes import NamedRow
from actions.prerequisites import (
    IsSceneGMPrerequisite,
    MinimumGMLevelPrerequisite,
    Prerequisite,
)
from actions.types import ActionResult, TargetType
from world.checks.announce import roll_and_announce, unread_roll_line
from world.checks.consequence_resolution import apply_resolution, resolve_pool_consequences
from world.checks.services import difficulty_points
from world.checks.types import ResolutionContext
from world.gm.constants import GMLevel
from world.room_features.models import Trap

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def visible_traps(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, as ``Action.run`` takes it
) -> Any:
    """Every armed trap ``actor`` can currently see in their own room.

    Mirrors ``RoomTrapViewSet``'s leak table: not-hidden, or already recorded in the actor's own
    ``detected_by``. An actor with no location or no character sheet sees none.
    """
    sheet = actor.character_sheet
    if actor.location is None or sheet is None:
        return Trap.objects.none()
    return (
        Trap.objects.filter(room_profile_id=actor.location.pk, is_armed=True)
        .filter(Q(is_hidden=False) | Q(detected_by=sheet))
        .distinct()
    )


@dataclass
class DisarmTrapAction(Action):
    """Attempt to disarm an armed trap in the actor's current room.

    Routes the trap's ``consequence_pool`` through ``disarm_check_type``: a
    success-tier roll disarms the trap (it carries no damage consequence at that
    tier), while a failure-tier roll fires the authored damage on the would-be
    disarmer — failing to disarm sets the trap off.
    """

    # A trap the actor sees here, by its name or its number (``trap_id`` on the web).
    inputs: ClassVar[dict[str, InputKind]] = {"trap": Record(NamedRow(Trap, visible_traps))}

    key: str = "disarm_trap"
    name: str = "Disarm Trap"
    icon: str = "bomb"
    category: str = "exploration"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        # ``bind_inputs`` found the trap among those the actor sees here, armed.
        trap = kwargs["trap"]

        consequences = resolve_pool_consequences(trap.consequence_pool)
        # Everyone in the room reads the roll: its row and wheel reach the room, and outside a
        # scene the line comes back to the roller in this answer.
        pending, announced = roll_and_announce(
            actor,
            trap.disarm_check_type,
            difficulty_points(trap.disarm_difficulty_level),
            consequences,
            pool=trap.consequence_pool,
        )
        line = unread_roll_line(announced)
        outcome = pending.check_result.outcome
        disarmed = outcome is not None and outcome.success_level > 0

        trap.detected_by.add(actor.sheet_data)
        if disarmed:
            trap.is_armed = False
            trap.save(update_fields=["is_armed"])
            return ActionResult(
                success=True, message="\n".join(filter(None, (line, f"You disarm {trap.name}.")))
            )

        # Failed disarm - the trap goes off on the would-be disarmer.
        apply_resolution(
            pending,
            ResolutionContext(character=actor, target=actor, source_character=trap.cause),
        )
        return ActionResult(
            success=False,
            message="\n".join(
                filter(None, (line, f"You trigger {trap.name} while trying to disarm it!"))
            ),
        )


_MSG_NO_ROOM = NOT_IN_ROOM_MESSAGE
_MSG_WHICH_TRAP = "Which trap? (try `gm trap list`)"
_MSG_NO_SUCH_TRAP = "There is no such trap here."


def _gm_trap_prerequisites() -> list[Prerequisite]:
    """The gate every GM trap action shares.

    JUNIOR matches ``SetSituationAction``, which already mints armed traps, so
    acting on one that already exists is strictly less powerful. There is no
    scene gate here: ``SetSituationAction`` (the action that places traps) is
    legitimately used before a scene exists (staging a room ahead of players
    arriving, ``docs/roadmap/gm-system.md``), and a pure scene gate would have
    let a GM place an armed trap they could then never list, arm or disarm.
    Instead, WHICH traps an actor may act on is decided per-row in
    ``_room_traps`` (staff, the active scene's GM, or the trap's own placer) -
    see that function's docstring for the anti-metagaming reasoning it
    preserves.
    """
    return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]


def _may_manage_every_trap(actor: ObjectDB) -> bool:
    """Whether the actor may manage every trap in their room, not just their own.

    True for staff, or for the GM of the active scene at the actor's location.
    Delegates to ``IsSceneGMPrerequisite`` rather than restating its staff-bypass
    plus ``get_active_scene``/``scene.is_gm`` logic, so the two can never drift.
    It is used here as a per-row predicate instead of an entry gate: failing it
    narrows the actor to traps they placed themselves rather than refusing the
    action outright.
    """
    return IsSceneGMPrerequisite().is_met(actor)[0]


def _room_traps(actor: ObjectDB):
    """Every trap in the actor's room this actor may manage.

    Staff and the GM of the active scene at the actor's location may manage
    every trap in the room. Everyone else - a JUNIOR GM staging a room before a
    scene starts, or one with no standing over this room's scene - may only
    manage traps they placed themselves (``created_by_sheet`` matches their own
    sheet). This is the anti-metagaming property the old scene-only gate
    provided: a JUNIOR GM standing in someone else's dungeon, who placed none
    of its traps and runs no scene there, still can't reach them (#3002 review
    finding 1).

    ``RoomProfile`` is a ``primary_key=True`` OneToOne onto ``ObjectDB``
    (``evennia_extensions/models.py:549``), so ``room_profile_id`` is the room's
    own pk and this needs no join.
    """

    if actor.location is None:
        return Trap.objects.none()
    traps = Trap.objects.filter(room_profile_id=actor.location.pk).select_related("position")
    if _may_manage_every_trap(actor):
        return traps
    sheet = actor.character_sheet
    if sheet is None:
        return Trap.objects.none()
    return traps.filter(created_by_sheet=sheet)


def _resolve_trap_in_room(actor: ObjectDB, trap_id: Any) -> tuple[Any, str | None]:
    """Resolve ``trap_id`` to a Trap in the actor's room, or return a refusal.

    Room-scoped so a GM cannot reach a trap they are not standing with, mirroring
    ``StagePropertyAction``'s ``db_location`` scoping.
    """
    if actor.location is None:
        return None, _MSG_NO_ROOM
    if trap_id is None:
        return None, _MSG_WHICH_TRAP
    try:
        pk = int(trap_id)
    except (TypeError, ValueError):
        return None, _MSG_NO_SUCH_TRAP
    trap = _room_traps(actor).filter(pk=pk).first()
    if trap is None:
        return None, _MSG_NO_SUCH_TRAP
    return trap, None


def _set_armed(actor: ObjectDB, trap_id: Any, *, armed: bool, verb: str) -> ActionResult:
    """Shared body for arm/disarm: resolve in-room, flip the flag, report.

    Refuses to arm a zone hazard whose duration is already spent
    (``duration_rounds`` not null and 0) - ``tick_zone_hazards``
    (``world/room_features/trap_services.py``) decrements ``duration_rounds`` with
    no floor once a hazard is armed, so re-arming a spent one would drive it
    negative and crash the Postgres ``PositiveIntegerField`` check constraint
    (#3002 review finding 2). Disarm is never blocked by this.
    """
    trap, error = _resolve_trap_in_room(actor, trap_id)
    if error is not None:
        return ActionResult(success=False, message=error)
    if armed and trap.duration_rounds is not None and trap.duration_rounds <= 0:
        return ActionResult(
            success=False,
            message=f"{trap.name}'s duration is spent - it cannot be re-armed.",
        )
    trap.is_armed = armed
    trap.save(update_fields=["is_armed"])
    return ActionResult(
        success=True,
        message=f"You {verb} {trap.name}.",
        data={"trap_id": trap.pk, "is_armed": armed},
    )


@dataclass
class ListRoomTrapsAction(Action):
    """GM: list every trap in the actor's room this actor may manage (#3002).

    A filtered list, not a refusal: staff and the active scene's GM see every
    trap in the room; anyone else (e.g. a JUNIOR GM staging a room before a
    scene starts) sees only the traps they placed themselves. See
    ``_room_traps`` for the full rule. The prerequisite for the other two
    verbs, and for trap management at all: nothing else anywhere hands out a
    trap id.
    """

    key: str = "list_room_traps"
    name: str = "List Room Traps"
    icon: str = "list"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return _gm_trap_prerequisites()

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        if actor.location is None:
            return ActionResult(success=False, message=_MSG_NO_ROOM)
        rows = [
            {
                "id": trap.pk,
                "name": trap.name,
                "is_armed": trap.is_armed,
                "position": trap.position.name if trap.position_id else None,
            }
            for trap in _room_traps(actor)
        ]
        if not rows:
            return ActionResult(success=True, message="No traps here.", data={"traps": []})
        lines = [
            f"[{row['id']}] {row['name']} - {'armed' if row['is_armed'] else 'disarmed'}"
            + (f" @ {row['position']}" if row["position"] else "")
            for row in rows
        ]
        return ActionResult(success=True, message="\n".join(lines), data={"traps": rows})


@dataclass
class ArmTrapAction(Action):
    """GM: arm or re-arm a trap in the actor's room (#3002).

    Deliberately does NOT clear ``detected_by``. A character who already found
    this trap knows where it is; clearing that would silently re-hide a hazard
    from someone who earned the knowledge. A re-armed trap fires for newcomers
    and stays inert for those who already resolved it.

    Refuses a zone hazard whose ``duration_rounds`` has already ticked to 0 -
    see ``_set_armed`` for why.
    """

    key: str = "arm_trap"
    name: str = "Arm Trap"
    icon: str = "bomb"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF
    # The number ``gm trap list`` prints; the web sends the same number.
    inputs: ClassVar[dict[str, InputKind]] = {"trap": sent_as("trap_id", Number(minimum=1))}

    def get_prerequisites(self) -> list[Prerequisite]:
        return _gm_trap_prerequisites()

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _set_armed(actor, kwargs.get("trap_id"), armed=True, verb="arm")


@dataclass
class GmDisarmTrapAction(Action):
    """GM: switch a trap off with no roll (#3002).

    Distinct from the player's ``DisarmTrapAction``, which rolls
    ``disarm_check_type`` and fires the trap on the roller when it fails. A GM
    turning a hazard off mid-scene needs a switch, not a gamble.
    """

    key: str = "gm_disarm_trap"
    name: str = "GM Disarm Trap"
    icon: str = "shield-check"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"trap": sent_as("trap_id", Number(minimum=1))}

    def get_prerequisites(self) -> list[Prerequisite]:
        return _gm_trap_prerequisites()

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _set_armed(actor, kwargs.get("trap_id"), armed=False, verb="disarm")
