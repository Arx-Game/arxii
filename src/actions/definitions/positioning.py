"""Positioning-related actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError
from django.db import transaction
from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.errors import NOT_IN_ROOM_MESSAGE, TARGET_MISSING_MESSAGE
from actions.inputs.kinds import Flag, InputKind, Record, Target
from actions.inputs.shapes import NamedRow, Present, perceives
from actions.prerequisites import (
    CombatMovementPrerequisite,
    MinimumGMLevelPrerequisite,
    Prerequisite,
)
from actions.types import ActionContext, ActionResult, PersonInput, TargetType
from commands.utils.gm_resolution import resolve_account_or_none
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.communication import send_room_state
from world.areas.positioning.constants import (
    BLINK_CANNOT_CAST,
    BLINK_FAILED,
    BLINK_FAILED_FREE,
    BLINK_ROOM,
    BLINK_SHORT,
    BLINKED,
    BLINKED_PAID,
    STUNT_CANT_FROM_HERE,
    STUNT_CLEAN,
    STUNT_MISSED,
    STUNT_PARTIAL,
    STUNT_ROOM_CLEAN,
    STUNT_ROOM_MISSED,
    STUNT_ROOM_PARTIAL,
    CreatureTraversal,
    StuntOutcome,
)
from world.areas.positioning.exceptions import PositionError, PositionTransitionError
from world.areas.positioning.models import (
    FeatureType,
    Position,
    PositionBlueprint,
    PositionFeature,
)
from world.areas.positioning.services import (
    attach_feature,
    blink_landings,
    blink_to_position,
    check_move_to_position,
    detach_feature,
    edge_between,
    edge_blocks_crossing,
    enter_aerial,
    instantiate_blueprint,
    is_aerial,
    leave_aerial,
    move_to_position,
    place_in_position,
    position_of,
    step_to_square,
    take_position,
    validate_square,
)
from world.areas.positioning.stunts import perform_stunt
from world.areas.positioning.traversal import (
    MovementSource,
    best_crossing_cost,
    cheapest_crossing,
    reach_for_strength,
    traversals_of,
    turn_movement_sources,
)
from world.combat.constants import (
    HELD_GROUND_GOT_PAST,
    HELD_GROUND_GOT_PAST_PARTLY,
    HELD_GROUND_ROOM_GOT_PAST,
    HELD_GROUND_ROOM_GOT_PAST_PARTLY,
    HELD_GROUND_ROOM_STOPPED,
    HELD_GROUND_STOPS_YOU,
    HeldGroundPassOutcome,
)
from world.combat.services.held_ground import held_position_ids_against, holder_names
from world.combat.services.held_ground_pass import attempt_pass
from world.combat.services.movement_budget import (
    active_combat_participant,
    hops_for,
    hops_left,
    spend_combat_hop,
)
from world.combat.services.movement_use import MovementUse, use_movement_source
from world.gm.constants import GMLevel
from world.mechanics.models import ChallengeApproach
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from world.combat.models import CombatParticipant

STOPPED_BY_HOLDER = "You are stopped by {name}."
_ERR_SQUARE_PAIR = "Pick a square with both coordinates."


def _positions_here(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The places staged in the actor's room."""
    return Position.objects.filter(room=actor.location)


def _features_here(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The features of the place the actor stands in; none when she is placed nowhere."""
    current = position_of(actor)
    if current is None:
        return PositionFeature.objects.none()
    return PositionFeature.objects.filter(position=current).select_related(
        "feature_type__challenge_template", "position"
    )


@dataclass(frozen=True)
class RoomPosition(NamedRow):
    """A place staged in the actor's room, by its name (any case, else the start of one).

    ``placed`` narrows what a typed name finds to the state of the typer: ``False`` for one
    standing nowhere yet (she takes a place), ``True`` for one already placed (she moves). The
    web sends the place's number, which any place in the room answers to.
    """

    placed: bool | None = None
    needs_room: ClassVar[bool] = True

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        if self.placed is not None and (position_of(actor) is not None) != self.placed:
            return []
        return super().named(actor, text, bound)


def _place_in_room(*, placed: bool | None = None) -> Record:
    """The ``position`` input every place-naming action declares; the web sends ``position_id``."""
    return Record(
        RoomPosition(Position, _positions_here, placed=placed), kwarg_for_web="position_id"
    )


def _square_from(kwargs: dict[str, Any]) -> tuple[int, int] | None:
    """The optional ``square_x``/``square_y`` pair; both or neither (#4670)."""
    x, y = kwargs.get("square_x"), kwargs.get("square_y")
    if x is None and y is None:
        return None
    if x is None or y is None:
        raise PositionError(_ERR_SQUARE_PAIR)
    try:
        return int(x), int(y)
    except (TypeError, ValueError):
        raise PositionError(_ERR_SQUARE_PAIR) from None


@dataclass
class MoveToPositionAction(Action):
    """Move the actor to a different Position within the same room.

    Position is NOT an ObjectDB, so this action does not use the ObjectDB
    target resolution path. The destination is passed as ``position_id``
    (an int pk) in the action kwargs.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="move_to_position"``,
    ``position_id=<Position.pk>``.

    The dispatch layer passes the ref's ``position_id`` as a kwarg; this
    action resolves it to a ``Position`` instance and delegates to
    ``services.move_to_position``.
    """

    key: str = "move_to_position"
    name: str = "Move"
    icon: str = "walking"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"position": _place_in_room(placed=True)}

    def get_prerequisites(self) -> list[Prerequisite]:
        """In a live encounter a move costs a hop and is refused outside declaration (#4607)."""
        return [CombatMovementPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        target = kwargs.get("position")
        if target is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)

        try:
            square = _square_from(kwargs)
            if square is not None:
                # Deliberately early: runs before any hop is spent; the service re-checks.
                validate_square(target, square, mover=actor)
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        traversals = traversals_of(actor)
        unwalkable = _unwalkable_step(actor, target, traversals, square, context)
        if unwalkable is not None:
            return unwalkable

        cost = _move_cost(actor, target, traversals)
        participant = _declaring_participant(actor)
        if participant is not None and cost > 1:
            left = hops_left(participant)
            if cost > left:
                return ActionResult(
                    success=False,
                    message=f"That crossing takes {cost} hops; you have {left} left.",
                )

        # Read before the move: a mover's own place never counts as held against her.
        held = held_position_ids_against(actor) if participant is not None else frozenset()
        refused = _commit_step(actor, target, traversals, square)
        if refused is not None:
            return refused

        # The prerequisite let a DECLARING-round move through; it now costs its hops.
        message = None
        if participant is not None:
            spend_combat_hop(participant, cost)
            message = _stop_in_held_ground(actor, participant, target, held)

        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)
        send_room_state(actor_state)

        return ActionResult(success=True, message=message)


def _commit_step(
    actor: ObjectDB,
    target: Position,
    traversals: frozenset[str],
    square: tuple[int, int] | None,
) -> ActionResult | None:
    """Make the step and pay for a wall only a power crosses; a refusal, or None when done."""
    try:
        with transaction.atomic():
            origin = position_of(actor)
            move_to_position(actor, target, traversals=traversals, square=square)
            refusal = _pay_for_crossing(actor, origin, target, traversals)
            if refusal is not None:
                transaction.set_rollback(True)
                return ActionResult(success=False, message=refusal)
    except PositionError as exc:
        return ActionResult(success=False, message=exc.user_message)
    return None


def _unwalkable_step(
    actor: ObjectDB,
    target: Position,
    traversals: frozenset[str],
    square: tuple[int, int] | None,
    context: ActionContext | None,
) -> ActionResult | None:
    """None when she can walk (or climb, leap, fly, phase) to ``target``; else blink or refuse.

    Walking wins wherever it reaches. A place walking cannot reach this step may be one
    her blink reaches (#5019); otherwise the walk's refusal is the answer.
    """
    try:
        check_move_to_position(actor, target, traversals=traversals)
    except PositionTransitionError as refusal:
        blinks = CreatureTraversal.BLINKS in traversals
        blink = blink_source_to(actor, target) if blinks else None
        if blink is None:
            return ActionResult(success=False, message=refusal.user_message)
        return _blink(actor, target, blink, square, context)
    return None


def blink_source_to(actor: ObjectDB, target: Position) -> MovementSource | None:
    """Her strongest blink source whose standing reach lands on ``target``, or None (#5066)."""
    for movement in turn_movement_sources(actor, CreatureTraversal.BLINKS):
        reach = reach_for_strength(movement.standing_strength)
        if target in blink_landings(actor, reach):
            return movement
    return None


def _nearest_landing(actor: ObjectDB, target: Position, reach: str) -> Position | None:
    """The place within ``reach`` of her blink nearest ``target`` (``target`` itself when
    reached), counting steps across any edge; None when she reaches nowhere."""
    from collections import deque  # noqa: PLC0415

    from world.areas.positioning.models import PositionEdge  # noqa: PLC0415

    landings = {p.pk: p for p in blink_landings(actor, reach)}
    if not landings:
        return None
    if target.pk in landings:
        return target
    neighbours: dict[int, list[int]] = {}
    for a_id, b_id in PositionEdge.objects.filter(position_a__room_id=target.room_id).values_list(
        "position_a_id", "position_b_id"
    ):
        neighbours.setdefault(a_id, []).append(b_id)
        neighbours.setdefault(b_id, []).append(a_id)
    seen = {target.pk}
    frontier = deque([target.pk])
    while frontier:
        here = frontier.popleft()
        for other in sorted(neighbours.get(here, [])):
            if other in seen:
                continue
            if other in landings:
                return landings[other]
            seen.add(other)
            frontier.append(other)
    return None


def _blink(
    actor: ObjectDB,
    target: Position,
    movement: MovementSource,
    square: tuple[int, int] | None,
    context: ActionContext | None,
) -> ActionResult:
    """Blink toward ``target`` with ``movement`` (#5019, #5066).

    Each blink is one use of its source (``use_movement_source``): with a technique it is a
    cast of it, in a fight or out of one (out of a fight her control usually makes it
    free; intensity brings the cost back), and the roll's strength sets how far she
    reaches. She lands on her choice when it is within reach, else at the reachable place
    nearest it; a failed roll leaves her where she is, paid. Anything else costs physical
    fatigue in a fight. In a declaring round it also costs one hop; it is not a reaction.
    Too little anima never stops her: the cast overspends into Soulfray. Landing in held
    ground stops her there.
    """
    participant = _declaring_participant(actor)
    lethal = participant.encounter.is_lethal if participant is not None else False
    # Read before the move: her own place never counts as held against her.
    held = held_position_ids_against(actor) if participant is not None else frozenset()
    try:
        with transaction.atomic():
            use = use_movement_source(actor, movement, participant=participant, lethal=lethal)
            if not use.went_off:
                refusal = BLINK_CANNOT_CAST.format(name=movement.name)
                return ActionResult(success=False, message=refusal)
            cost = _use_cost_text(use)
            landing = _nearest_landing(actor, target, use.reach)
            if participant is not None:
                spend_combat_hop(participant)
            if landing is None:
                message = BLINK_FAILED.format(cost=cost) if cost else BLINK_FAILED_FREE
                return ActionResult(success=True, message=message)
            blink_to_position(
                actor,
                landing,
                reach=use.reach,
                square=square if landing.pk == target.pk else None,
            )
            message = (
                BLINKED_PAID.format(place=landing.name, cost=cost)
                if cost
                else BLINKED.format(place=landing.name)
            )
            if landing.pk != target.pk:
                message = f"{message} {BLINK_SHORT.format(place=target.name)}"
            if participant is not None:
                stopped = _stop_in_held_ground(actor, participant, landing, held)
                if stopped:
                    message = f"{message} {stopped}"
    except PositionError as exc:
        return ActionResult(success=False, message=exc.user_message)

    _narrate_blink(actor, landing)
    sdm = context.scene_data if context else SceneDataManager()
    send_room_state(sdm.initialize_state_for_object(actor))
    return ActionResult(success=True, message=message)


def _use_cost_text(use: MovementUse) -> str:
    """What a use cost, for her message: "4 anima", "1 fatigue", or "" when free."""
    if use.anima_paid:
        return f"{use.anima_paid} anima"
    if use.fatigue_paid:
        return f"{use.fatigue_paid} fatigue"
    return ""


def _pay_for_crossing(
    actor: ObjectDB,
    current: Position | None,
    target: Position,
    traversals: frozenset[str],
) -> str | None:
    """Pay for a step only a power makes: a wall crossed by climbing, leaping or phasing.

    One use of the source that gives the way of moving (#5066): a technique's cast, else
    physical fatigue in a fight. None when the step needed no power or was paid; a
    refusal line when a technique source could not be cast.
    """
    edge = edge_between(current, target) if current is not None else None
    if edge is None or not edge_blocks_crossing(edge):
        return None
    crossing = cheapest_crossing(edge, traversals)
    if crossing is None:
        return None
    sources = turn_movement_sources(actor, crossing[1])
    if not sources:
        return None
    participant = _declaring_participant(actor)
    lethal = participant.encounter.is_lethal if participant is not None else False
    use = use_movement_source(actor, sources[0], participant=participant, lethal=lethal)
    if not use.went_off:
        return BLINK_CANNOT_CAST.format(name=sources[0].name)
    return None


def _narrate_blink(actor: ObjectDB, target: Position) -> None:
    """Tell the room she blinked, naming her by persona (#5019)."""
    from world.scenes.narrator import narrate_room_outcome  # noqa: PLC0415
    from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

    room = actor.location
    if room is None:
        return
    name = persona_names_for_sheets([actor.pk]).get(actor.pk, actor.key)
    narrate_room_outcome(room, BLINK_ROOM.format(name=name, place=target.name))


_PASS_MESSAGES = {
    HeldGroundPassOutcome.CLEAN: HELD_GROUND_GOT_PAST,
    HeldGroundPassOutcome.PARTIAL: HELD_GROUND_GOT_PAST_PARTLY,
    HeldGroundPassOutcome.STOPPED: HELD_GROUND_STOPS_YOU,
}
_PASS_ROOM_LINES = {
    HeldGroundPassOutcome.CLEAN: HELD_GROUND_ROOM_GOT_PAST,
    HeldGroundPassOutcome.PARTIAL: HELD_GROUND_ROOM_GOT_PAST_PARTLY,
    HeldGroundPassOutcome.STOPPED: HELD_GROUND_ROOM_STOPPED,
}


@dataclass
class PassHeldGroundAction(Action):
    """Roll to get past the enemy holding an adjacent place (#4663).

    A character whose capability matches an approach on the designated pass challenge
    (``MovementConfig.held_ground_challenge``) rolls instead of being stopped
    (``held_ground_pass.attempt_pass``). The step must be one a walk could take; it costs
    the step's hops (one for an open edge). Past cleanly or partly, she keeps the rest;
    stopped, she is in the held place with no movement left this round.

    Dispatch convention: REGISTRY ActionRef ``registry_key="pass_held_ground"``,
    ``position_id=<Position.pk>``, optional ``approach_id=<ChallengeApproach.pk>``.
    """

    key: str = "pass_held_ground"
    name: str = "Get past"
    icon: str = "running"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"position": _place_in_room()}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [CombatMovementPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        target = kwargs.get("position")
        if target is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)

        cost = _move_cost(actor, target, traversals_of(actor))
        participant = _declaring_participant(actor)
        if participant is not None and cost > hops_left(participant):
            return ActionResult(
                success=False,
                message=f"That crossing takes {cost} hops; you have {hops_left(participant)} left.",
            )
        try:
            result = attempt_pass(actor, target, approach_id=kwargs.get("approach_id"))
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        if participant is not None:
            spend_combat_hop(participant, cost)
            if result.outcome == HeldGroundPassOutcome.STOPPED:
                participant.hops_used = hops_for(participant.character_sheet)
                participant.save(update_fields=["hops_used"])

        _narrate_pass(actor, target, result.outcome, result.holder_name)
        sdm = context.scene_data if context else SceneDataManager()
        send_room_state(sdm.initialize_state_for_object(actor))
        message = _PASS_MESSAGES[result.outcome].format(name=result.holder_name)
        return ActionResult(success=True, message=message)


_STUNT_MESSAGES = {
    StuntOutcome.CLEAN: STUNT_CLEAN,
    StuntOutcome.PARTIAL: STUNT_PARTIAL,
    StuntOutcome.MISSED: STUNT_MISSED,
}
_STUNT_ROOM_LINES = {
    StuntOutcome.CLEAN: STUNT_ROOM_CLEAN,
    StuntOutcome.PARTIAL: STUNT_ROOM_PARTIAL,
    StuntOutcome.MISSED: STUNT_ROOM_MISSED,
}


def _resolve_stunt(
    kwargs: dict[str, Any],
) -> tuple[PositionFeature, Position, ChallengeApproach | None] | ActionResult:
    """The feature, destination and optional approach a stunt names, or a refusal."""
    feature, destination = kwargs.get("feature"), kwargs.get("position")
    if feature is None or destination is None:
        return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
    approach = None
    approach_id = kwargs.get("approach_id")
    if approach_id is not None:
        approach = ChallengeApproach.objects.filter(pk=approach_id).first()
        if approach is None:
            return ActionResult(success=False, message=STUNT_CANT_FROM_HERE)
    return feature, destination, approach


@dataclass
class PerformStuntAction(Action):
    """Use a feature in her place to reach another place (#4675, slice 3 of #4651).

    ``stunts.perform_stunt`` rolls the feature's challenge with her strongest matching
    approach (or ``approach_id``). Clean or partial, she is in the destination; missed,
    she stays and the template's consequences are what happen. In a declaring round it
    costs one hop whatever the outcome, and landing in held ground stops her there like
    any entry. Outside a fight it costs nothing.

    Dispatch convention: REGISTRY ActionRef ``registry_key="perform_stunt"``,
    ``feature_id=<PositionFeature.pk>``, ``position_id=<Position.pk>``, optional
    ``approach_id=<ChallengeApproach.pk>``.
    """

    key: str = "perform_stunt"
    name: str = "Stunt"
    icon: str = "running"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    # The feature in her place and the place it reaches; the web sends ``feature_id`` and
    # ``position_id``. The approach is the strongest she has unless the web names one.
    inputs: ClassVar[dict[str, InputKind]] = {
        "feature": Record(
            NamedRow(PositionFeature, _features_here, name_field="feature_type.name"),
            kwarg_for_web="feature_id",
        ),
        "position": _place_in_room(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [CombatMovementPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        resolved = _resolve_stunt(kwargs)
        if isinstance(resolved, ActionResult):
            return resolved
        feature, destination, approach = resolved

        participant = _declaring_participant(actor)
        # Read before the move: her own place never counts as held against her.
        held = held_position_ids_against(actor) if participant is not None else frozenset()
        feature_name = feature.feature_type.name
        try:
            # The roll, the move, the hop and the held-ground stop land together or not at all.
            with transaction.atomic():
                outcome = perform_stunt(actor, feature, destination, approach)
                message = _STUNT_MESSAGES[outcome].format(
                    feature=feature_name, place=destination.name
                )
                if participant is not None:
                    spend_combat_hop(participant)  # a miss still spends the hop
                    if outcome != StuntOutcome.MISSED:
                        stopped = _stop_in_held_ground(actor, participant, destination, held)
                        if stopped:
                            message = f"{message} {stopped}"
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        _narrate_stunt(actor, feature_name, destination, outcome)
        sdm = context.scene_data if context else SceneDataManager()
        send_room_state(sdm.initialize_state_for_object(actor))
        return ActionResult(success=True, message=message)


def _narrate_stunt(actor: ObjectDB, feature_name: str, destination: Position, outcome: str) -> None:
    """Tell the room how the stunt went, naming her by persona (#4675)."""
    from world.scenes.narrator import narrate_room_outcome  # noqa: PLC0415
    from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

    room = actor.location
    if room is None:
        return
    name = persona_names_for_sheets([actor.pk]).get(actor.pk, actor.key)
    narrate_room_outcome(
        room,
        _STUNT_ROOM_LINES[outcome].format(name=name, feature=feature_name, place=destination.name),
    )


def _narrate_pass(actor: ObjectDB, target: Position, outcome: str, holder_name: str) -> None:
    """Tell the room how the roll to get past went: a Narrator line in the scene (#4663)."""
    from world.scenes.narrator import narrate_room_outcome  # noqa: PLC0415
    from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

    room = actor.location
    if room is None:
        return
    # Her presented persona's name, as the scene shows her; never str(model).
    name = persona_names_for_sheets([actor.pk]).get(actor.pk, actor.key)
    narrate_room_outcome(
        room,
        _PASS_ROOM_LINES[outcome].format(name=name, holder=holder_name, place=target.name),
    )


def _stop_in_held_ground(
    actor: ObjectDB, participant: CombatParticipant, target: Position, held: frozenset[int]
) -> str | None:
    """Entering a place a ready enemy holds ends the actor's movement this round (#4663).

    Spends every hop she has left and returns "You are stopped by <enemy>.", or None when
    ``target`` is not in ``held`` (``held_position_ids_against`` read before the move).
    """
    if target.pk not in held:
        return None
    participant.hops_used = hops_for(participant.character_sheet)
    participant.save(update_fields=["hops_used"])
    return STOPPED_BY_HOLDER.format(name=holder_names(actor).get(target.pk, ""))


def _declaring_participant(actor: ObjectDB) -> CombatParticipant | None:
    """The actor's participant row while its encounter is declaring a round, else None."""
    participant = active_combat_participant(actor)
    if participant is None or participant.encounter.status != RoundStatus.DECLARING:
        return None
    return participant


def _move_cost(actor: ObjectDB, target: Position, traversals: frozenset[str]) -> int:
    """Hops the step to ``target`` costs: one, or a wall's crossing cost for a climber.

    A step ``move_to_position`` will refuse is costed at one; the refusal is its to give.
    """
    current = position_of(actor)
    edge = edge_between(current, target) if current is not None else None
    if edge is None or not edge_blocks_crossing(edge):
        return 1
    return best_crossing_cost(edge, traversals) or 1


class CanFlyPrerequisite(Prerequisite):
    """The actor holds a flight capability above its baseline, is on the ground, and has
    open sky above her (#4663). A roof closes the vertical edge to everyone (#4608)."""

    def is_met(self, actor, target=None, context=None) -> tuple[bool, str]:
        if CreatureTraversal.FLIES not in traversals_of(actor):
            return False, _ERR_CANNOT_FLY
        if is_aerial(actor):
            return False, _ERR_ALREADY_AIRBORNE
        ground = position_of(actor)
        if ground is not None and ground.is_roofed:
            return False, _ERR_MOVE_ROOFED
        return True, ""


class AirbornePrerequisite(Prerequisite):
    """The actor is in the air, over ground with no roof between (#4663, #4608)."""

    def is_met(self, actor, target=None, context=None) -> tuple[bool, str]:
        if not is_aerial(actor):
            return False, _ERR_NOT_AIRBORNE
        current = position_of(actor)
        below = current.elevation_anchor if current is not None else None
        if below is not None and below.is_roofed:
            return False, _ERR_MOVE_ROOFED
        return True, ""


def _spend_one_hop(actor: ObjectDB) -> None:
    participant = _declaring_participant(actor)
    if participant is not None:
        spend_combat_hop(participant)


@dataclass
class TakeFlightAction(Action):
    """Rise into the air above the actor's position (#4663).

    A character with a flight capability above its baseline takes off into the AERIAL
    twin of where she stands (``enter_aerial``). In a live encounter it costs one hop in
    a declaring round, as a step does.

    Dispatch convention: REGISTRY ActionRef ``registry_key="take_flight"``.
    """

    key: str = "take_flight"
    name: str = "Take flight"
    icon: str = "feather"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [CombatMovementPrerequisite(), CanFlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sources = turn_movement_sources(actor, CreatureTraversal.FLIES)
        participant = _declaring_participant(actor)
        lethal = participant.encounter.is_lethal if participant is not None else False
        try:
            with transaction.atomic():
                enter_aerial(actor)
                # Taking off is one use of her flight (#5066): a technique's cast, else
                # physical fatigue in a fight. Flying from place to place after is free.
                if sources:
                    use = use_movement_source(
                        actor, sources[0], participant=participant, lethal=lethal
                    )
                    if not use.went_off:
                        transaction.set_rollback(True)
                        return ActionResult(
                            success=False, message=BLINK_CANNOT_CAST.format(name=sources[0].name)
                        )
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        _spend_one_hop(actor)

        sdm = context.scene_data if context else SceneDataManager()
        send_room_state(sdm.initialize_state_for_object(actor))
        return ActionResult(success=True, message="You take flight.")


@dataclass
class LandAction(Action):
    """Come down from the air onto the ground below (#4663).

    ``leave_aerial`` sets the actor down on the position she was flying over. In a live
    encounter it costs one hop in a declaring round, and landing in a place a ready enemy
    holds stops her there like any entry (``_stop_in_held_ground``).

    Dispatch convention: REGISTRY ActionRef ``registry_key="land"``.
    """

    key: str = "land"
    name: str = "Land"
    icon: str = "arrow-down"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [CombatMovementPrerequisite(), AirbornePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        participant = _declaring_participant(actor)
        # Read before landing, as a step does: landing into held ground stops her (#4663).
        held = held_position_ids_against(actor) if participant is not None else frozenset()
        try:
            ground = leave_aerial(actor)
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        message = f"You land at {ground.position.name}."
        if participant is not None:
            spend_combat_hop(participant)
            stopped = _stop_in_held_ground(actor, participant, ground.position, held)
            if stopped:
                message = f"{message} {stopped}"

        sdm = context.scene_data if context else SceneDataManager()
        send_room_state(sdm.initialize_state_for_object(actor))
        return ActionResult(success=True, message=message)


@dataclass
class TakePositionAction(Action):
    """Voluntary entry onto the position graph for an UNPLACED actor (#2005).

    Position is NOT an ObjectDB, so this action does not use the ObjectDB
    target resolution path. The destination is passed as ``position_id``
    (an int pk) in the action kwargs, mirroring ``MoveToPositionAction``.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="take_position"``,
    ``position_id=<Position.pk>``.

    The dispatch layer passes the ref's ``position_id`` as a kwarg; this
    action resolves it to a ``Position`` instance and delegates to
    ``services.take_position``. Restricted to PRIMARY/FEATURE entry-point
    kinds by the service; ELEVATED/AERIAL/etc. are unreachable this way.
    """

    key: str = "take_position"
    name: str = "Take position"
    icon: str = "map-marker"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"position": _place_in_room(placed=False)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        target = kwargs.get("position")
        if target is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)

        try:
            take_position(actor, target, square=_square_from(kwargs))
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)
        send_room_state(actor_state)

        return ActionResult(success=True)


@dataclass
class StepToSquareAction(Action):
    """Stand on another square of the place the actor already holds (#4670).

    Free: no hop, no combat movement prerequisite. The battle map dispatches it directly
    by registry key with ``square_x``/``square_y``; it is not in the available-actions
    list, and the dispatch path accepts any registry key.
    """

    key: str = "step_to_square"
    name: str = "Stand here"
    icon: str = "map-marker"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        try:
            square = _square_from(kwargs)
            if square is None:
                raise PositionError(_ERR_SQUARE_PAIR)
            step_to_square(actor, square)
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        sdm = context.scene_data if context else SceneDataManager()
        send_room_state(sdm.initialize_state_for_object(actor))
        return ActionResult(success=True)


_ERR_NO_GM_PERMISSION = "Only staff or the scene's GM can do that."
_ERR_NO_POSITION = "Place at which position?"
_ERR_POSITION_NOT_FOUND = "That position does not exist."
_ERR_CANNOT_FLY = "You cannot fly."
_ERR_MOVE_ROOFED = "A roof is in the way."
_ERR_ALREADY_AIRBORNE = "You are already in the air."
_ERR_NOT_AIRBORNE = "You are not in the air."


def _actor_may_gm_place(actor: ObjectDB) -> bool:
    """True when *actor* is staff, or the GM of the active scene in their room.

    Mirrors ``_actor_may_gm_battle`` (``actions/definitions/battles.py``), but
    the scene is derived from the actor's current room rather than an
    existing Battle. No active scene in the room means staff-only.
    """
    from actions.definitions.scenes import _active_scene_for_room  # noqa: PLC0415

    account = resolve_account_or_none(actor)
    if account is None:
        return False
    if account.is_staff:
        return True
    room = actor.location
    if room is None:
        return False
    scene = _active_scene_for_room(room)
    return scene is not None and scene.is_gm(account)


@dataclass
class GMPlaceInPositionAction(Action):
    """GM/staff unchecked placement of a co-located object (#2005).

    Wraps ``place_in_position`` — the UNCHECKED primitive that bypasses
    entry-kind and mobility validation by design. This is the staging /
    staff-teleport counterpart to the validated ``TakePositionAction``.

    Gate: staff OR the GM of the active scene in the actor's current room
    (mirrors ``_actor_may_gm_battle``). No active scene means staff-only.
    Deliberately does NOT use ``StaffOnlyPrerequisite`` — placement is a
    GM verb, not a staff-exclusive one.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="gm_place_in_position"``,
    ``position_id=<Position.pk>``, ``target_object_id=<ObjectDB.pk>``.

    ``target_object_id`` must resolve to an ObjectDB co-located with the
    actor (same ``db_location``); this action does not use the ObjectDB
    target-resolution path (``target_type=SELF``, mirroring
    ``MoveToPositionAction``/``TakePositionAction``), since ``position_id``
    also needs manual resolution.
    """

    key: str = "gm_place_in_position"
    name: str = "Place in Position"
    icon: str = "crosshairs"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    # What is placed (anything in the room) and where; the web sends ``target_object_id`` and
    # ``position_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(Present(), kwarg_for_web="target_object_id"),
        "position": _place_in_room(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        if not _actor_may_gm_place(actor):
            return ActionResult(success=False, message=_ERR_NO_GM_PERMISSION)

        target, position = kwargs.get("target"), kwargs.get("position")
        if isinstance(target, PersonInput):
            target = target.character
        if target is None or position is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)

        try:
            place_in_position(target, position)
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        sdm = context.scene_data if context else SceneDataManager()
        target_state = sdm.initialize_state_for_object(target)
        send_room_state(target_state)

        return ActionResult(success=True)


_ERR_NO_FEATURE_TYPE = "Add which feature?"
_ERR_FEATURE_TYPE_NOT_FOUND = "That feature does not exist."
_ERR_NO_FEATURE = "Remove which feature?"


@dataclass
class GMAttachFeatureAction(Action):
    """GM/staff: put a feature (a chandelier, a rope) in a live place (#4675).

    Gated like ``GMPlaceInPositionAction``: staff, or the GM of the active scene in the
    actor's room, checked in ``execute``. The place must be in the actor's room.

    Dispatch convention: REGISTRY ActionRef ``registry_key="gm_attach_feature"``,
    ``position_id=<Position.pk>``, kwargs ``feature_type_id`` and optional
    ``square_x``/``square_y``.
    """

    key: str = "gm_attach_feature"
    name: str = "Add feature"
    icon: str = "map-marker"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        if not _actor_may_gm_place(actor):
            return ActionResult(success=False, message=_ERR_NO_GM_PERMISSION)
        position_id = kwargs.get("position_id")
        if position_id is None:
            return ActionResult(success=False, message=_ERR_NO_POSITION)
        position = Position.objects.filter(pk=position_id, room=actor.location).first()
        if position is None:
            return ActionResult(success=False, message=_ERR_POSITION_NOT_FOUND)
        feature_type_id = kwargs.get("feature_type_id")
        if feature_type_id is None:
            return ActionResult(success=False, message=_ERR_NO_FEATURE_TYPE)
        feature_type = FeatureType.objects.filter(pk=feature_type_id).first()
        if feature_type is None:
            return ActionResult(success=False, message=_ERR_FEATURE_TYPE_NOT_FOUND)
        try:
            attach_feature(position, feature_type, square=_square_from(kwargs))
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValidationError as exc:
            return ActionResult(success=False, message=" ".join(exc.messages))

        sdm = context.scene_data if context else SceneDataManager()
        send_room_state(sdm.initialize_state_for_object(actor))
        return ActionResult(
            success=True, message=f"You add the {feature_type.name} to {position.name}."
        )


@dataclass
class GMDetachFeatureAction(Action):
    """GM/staff: take a feature out of a live place in the actor's room (#4675).

    Gated like ``GMAttachFeatureAction``. Dispatch convention: REGISTRY ActionRef
    ``registry_key="gm_detach_feature"``, ``feature_id=<PositionFeature.pk>``.
    """

    key: str = "gm_detach_feature"
    name: str = "Remove feature"
    icon: str = "map-marker"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        if not _actor_may_gm_place(actor):
            return ActionResult(success=False, message=_ERR_NO_GM_PERMISSION)
        feature_id = kwargs.get("feature_id")
        if feature_id is None:
            return ActionResult(success=False, message=_ERR_NO_FEATURE)
        feature = (
            PositionFeature.objects.filter(pk=feature_id, position__room=actor.location)
            .select_related("feature_type", "position")
            .first()
        )
        if feature is None:
            return ActionResult(success=False, message=_ERR_NO_FEATURE)
        name, place = feature.feature_type.name, feature.position.name
        detach_feature(feature)

        sdm = context.scene_data if context else SceneDataManager()
        send_room_state(sdm.initialize_state_for_object(actor))
        return ActionResult(success=True, message=f"You remove the {name} from {place}.")


@dataclass
class SetTheStageAction(Action):
    """STARTING-tier GM action: instantiate a PositionBlueprint into the actor's current room.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="set_the_stage"``,
    ``blueprint_id=<PositionBlueprint.pk>``, optional ``replace`` kwarg (bool).

    The dispatch layer passes ``ref.blueprint_id`` as a kwarg; this action
    resolves it to a ``PositionBlueprint`` instance and delegates to
    ``services.instantiate_blueprint``.

    Gated on ``MinimumGMLevelPrerequisite(GMLevel.STARTING)`` (#2117; staff
    bypass preserved) rather than staff alone -- a position blueprint carries
    no mechanical consequence, so any approved GM may stage one.
    """

    key: str = "set_the_stage"
    name: str = "Set the Stage"
    icon: str = "map"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    # The blueprint, by name or number, and whether it replaces the places already staged; the
    # web sends ``blueprint_id`` and ``replace``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "blueprint": Record(
            NamedRow(PositionBlueprint, lambda _actor: PositionBlueprint.objects.all()),
            kwarg_for_web="blueprint_id",
        ),
        "replace": Flag(),
    }

    def get_prerequisites(self) -> list:
        return [MinimumGMLevelPrerequisite(GMLevel.STARTING)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        blueprint = kwargs.get("blueprint")
        if blueprint is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        if actor.location is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        replace = bool(kwargs.get("replace", False))

        try:
            positions = instantiate_blueprint(blueprint, actor.location, replace=replace)
        except PositionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        sdm = context.scene_data if context else SceneDataManager()
        actor_state = sdm.initialize_state_for_object(actor)
        send_room_state(actor_state)

        # Name what was staged: with data alone, telnet said nothing (#3657 tranche 15).
        names = ", ".join(position.name for position in positions) or "no positions"
        return ActionResult(
            success=True, message=f"You set the stage with {blueprint.name}: {names}."
        )


@dataclass
class ListPositionsAction(Action):
    """List the places staged in the actor's room, who stands in each and what is held (#2005).

    Each place shows its occupants and the places next to it; in a fight, a place an enemy
    holds against her says so (#4663), and a place's features are named (#4675).
    """

    key: str = "list_positions"
    name: str = "Positions here"
    icon: str = "list"
    category: str = "movement"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.positioning.models import ObjectPosition  # noqa: PLC0415
        from world.areas.positioning.services import room_position_adjacency  # noqa: PLC0415
        from world.combat.services.held_ground import held_place_holders  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        positions = list(Position.objects.filter(room=room).order_by("pk"))
        if not positions:
            return ActionResult(success=True, message="This room has no positions staged.")

        name_by_id = {p.pk: p.name for p in positions}
        adjacency = {a.position_id: a.adjacent_position_ids for a in room_position_adjacency(room)}
        occupants_by_position: dict[int, list[str]] = {p.pk: [] for p in positions}
        for obj_pos in ObjectPosition.objects.filter(position__room=room).select_related(
            "objectdb", "position"
        ):
            # Each occupant by the face she wears to this viewer; one the viewer cannot
            # perceive is a nameless someone, never her real name.
            occupant = obj_pos.objectdb
            shown = occupant.get_display_name(actor) if perceives(actor, occupant) else "someone"
            occupants_by_position.setdefault(obj_pos.position_id, []).append(shown)

        # Places an enemy holds against her in a live fight, read once (#4663).
        holders = held_place_holders(actor)
        # Each place's features, read once (#4675).
        features_by_position: dict[int, list[str]] = {}
        for feature in (
            PositionFeature.objects.filter(position__room=room)
            .select_related("feature_type")
            .order_by("pk")
        ):
            features_by_position.setdefault(feature.position_id, []).append(
                feature.feature_type.name
            )

        lines = ["Positions here:"]
        for p in positions:
            occupants = occupants_by_position.get(p.pk, [])
            occupants_text = ", ".join(occupants) if occupants else "empty"
            adjacent_names = [
                name_by_id[pid] for pid in adjacency.get(p.pk, []) if pid in name_by_id
            ]
            adjacent_text = ", ".join(adjacent_names) if adjacent_names else "none"
            held_text = f"; held by {holders[p.pk]}" if p.pk in holders else ""
            features = features_by_position.get(p.pk)
            features_text = f"; features: {', '.join(features)}" if features else ""
            lines.append(
                f"  {p.name} ({p.get_kind_display()}) — "
                f"occupants: {occupants_text}; adjacent: {adjacent_text}{held_text}"
                f"{features_text}"
            )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ListStagedPositionsAction(Action):
    """Show the places staged in the actor's room and its default blueprint (#1498)."""

    key: str = "list_staged_positions"
    name: str = "Staged positions"
    icon: str = "list"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        positions = Position.objects.filter(room=room).order_by("name")
        if positions:
            lines = ["Positions here:"]
            lines += [f"  {p.name}" for p in positions]
        else:
            lines = ["No positions are set in this room yet."]
        profile = room.room_profile_or_none
        default = profile.default_blueprint if profile is not None else None
        if default is not None:
            lines.append(f"Default blueprint here: {default.name} (pk {default.pk})")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ListBlueprintsAction(Action):
    """List every position blueprint that could be staged (#1498)."""

    key: str = "list_blueprints"
    name: str = "Position blueprints"
    icon: str = "list"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        blueprints = PositionBlueprint.objects.all().order_by("name")
        if blueprints:
            lines = ["Position blueprints:"]
            lines += [f"  {bp.pk}: {bp.name}" for bp in blueprints]
        else:
            lines = ["No position blueprints are defined."]
        return ActionResult(success=True, message="\n".join(lines))
