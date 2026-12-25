"""Opt-in round actions: start/join/leave/end a non-combat scene round (#520)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist
from django.db import models

from actions.base import Action
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.inputs.kinds import Choice, InputKind, Number, Target
from actions.inputs.shapes import PersonSeen
from actions.prerequisites import IsSceneGMPrerequisite, Prerequisite
from actions.types import ActionContext, ActionResult, TargetType, character_of
from world.scenes.constants import (
    ACTIVE_SCENE_ROUND_STATUSES,
    RoundStatus,
    SceneRoundParticipantStatus,
    SceneRoundStartReason,
)
from world.scenes.models import SceneActionDeclaration, SceneRound, SceneRoundParticipant
from world.scenes.round_services import (
    RoundModeError,
    active_round_for_room,
    end_scene_round,
    peril_rides_on,
    resolve_scene_round,
    round_holds_danger,
    seat_in_round,
    set_scene_round_mode,
    start_scene_round,
)

# Repeated ActionResult failure messages, extracted to satisfy S1192.
NO_CHARACTER_SHEET_MESSAGE = "No character sheet found."
NO_ACTIVE_ROUND_MESSAGE = "There is no active round here."

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet


def _sheet(actor: ObjectDB) -> CharacterSheet | None:
    """Return the actor's CharacterSheet, or None if not present."""
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _active_round_for_room(room: ObjectDB) -> SceneRound | None:
    """Return the active (non-completed) SceneRound for a room, or None."""
    return active_round_for_room(room)


DANGER_ROUND_MESSAGE = (
    "Somebody in this round is in danger, so only the scene's GM or staff can do that."
)
IN_DANGER_MESSAGE = "You are in danger, so you can't leave the round."


def _danger_round_refusal(actor: ObjectDB, rnd: SceneRound) -> ActionResult | None:
    """Refuse ending, forcing or resetting a round someone's peril rides on, unless a GM or
    staff asks.

    Each round of danger brings the peril closer or gives a friend the time to help, and the
    round ends by itself when the peril does (#5034).
    """
    if not round_holds_danger(rnd):
        return None
    may_act, _reason = IsSceneGMPrerequisite().is_met(actor)
    return None if may_act else ActionResult(success=False, message=DANGER_ROUND_MESSAGE)


def _resolve_guard_and_ally(
    actor: ObjectDB,
    *,
    ally_name: str | None,
    ally_persona_id: object,
    no_ally_message: str,
    ally_character: ObjectDB | None = None,
) -> tuple[SceneRoundParticipant, SceneRoundParticipant] | str:
    """The caller's and the ally's ACTIVE participants, or the refusal text (#1744, #4030).

    Shared by ``GuardAllyPrerequisite`` (so ``run()`` and the persona menu agree) and by
    the two ``execute()``s, which need the resolved pair. The ally is found by persona
    (``ally_persona_id``, the web menu's shape, which works under a mask) or, for telnet,
    by character key (``ally_name``).
    """
    room = actor.db_location
    if room is None:
        return NOT_IN_ROOM_MESSAGE
    scene_round = _active_round_for_room(room)
    if scene_round is None:
        return NO_ACTIVE_ROUND_MESSAGE
    sheet = _sheet(actor)
    if sheet is None:
        return NO_CHARACTER_SHEET_MESSAGE
    participant = SceneRoundParticipant.objects.filter(
        scene_round=scene_round,
        character_sheet=sheet,
        status=SceneRoundParticipantStatus.ACTIVE,
    ).first()
    if participant is None:
        return "You are not an active participant here."
    active_allies = SceneRoundParticipant.objects.filter(
        scene_round=scene_round, status=SceneRoundParticipantStatus.ACTIVE
    )
    ally = _find_ally(
        actor,
        active_allies,
        ally_name=ally_name,
        ally_persona_id=ally_persona_id,
        ally_character=ally_character,
    )
    if isinstance(ally, str):
        return no_ally_message if ally == _NO_ALLY_NAMED else ally
    return participant, ally


_NO_ALLY_NAMED = ""


def _find_ally(
    actor: ObjectDB,
    active_allies: Any,
    *,
    ally_name: str | None,
    ally_persona_id: object,
    ally_character: ObjectDB | None,
) -> SceneRoundParticipant | str:
    """The ACTIVE participant the ally is, or the refusal text (``_NO_ALLY_NAMED`` for none)."""
    if ally_character is not None:
        ally = active_allies.filter(character_sheet__character=ally_character).first()
        return ally or "They aren't an active participant here."
    if ally_persona_id is not None:
        from actions.target_resolution import resolve_persona_pk_to_character  # noqa: PLC0415

        ally_character = resolve_persona_pk_to_character(ally_persona_id)
        ally = (
            active_allies.filter(character_sheet__character=ally_character).first()
            if ally_character is not None
            else None
        )
        return ally or "They aren't an active participant here."
    if not ally_name:
        return _NO_ALLY_NAMED
    from world.scenes.name_search import rows_named  # noqa: PLC0415

    named = rows_named(
        actor,
        active_allies.select_related("character_sheet__character"),
        ally_name,
        character=lambda row: row.character_sheet.character,
    )
    return named[0] if named else f"No active ally named '{ally_name}' here."


@dataclass
class GuardAllyPrerequisite(Prerequisite):
    """The guard and the named ally must both be ACTIVE in the room's round."""

    no_ally_message: str = ""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        del target
        kwargs = (context or {}).get("kwargs", {})
        resolved = _resolve_guard_and_ally(
            actor,
            ally_name=kwargs.get("ally_name"),
            ally_persona_id=kwargs.get("target_persona_id"),
            no_ally_message=self.no_ally_message,
            ally_character=character_of(kwargs.get("ally")),
        )
        if isinstance(resolved, str):
            return False, resolved
        return True, ""


@dataclass
class StartRoundAction(Action):
    """Start a non-combat round in the actor's current room.

    Reuses an existing active round if present; creates one otherwise.
    Advances a BETWEEN_ROUNDS round to DECLARING.
    """

    key: str = "start_round"
    name: str = "Start Round"
    icon: str = "clock"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    @staticmethod
    def _create_new_round(  # noqa: PLR0913
        actor: ObjectDB,
        room: ObjectDB,
        *,
        mode: str | None,
        advance_quorum_pct: int | None,
        max_actions_per_round: int | None,
        per_target_repeat_lock: bool | None,
    ) -> tuple[SceneRound | None, str | None]:
        """Create a fresh round; return (round, error_message).

        With no knob overrides, create a round from config defaults. With overrides,
        require an active scene and scene-admin permission, then apply the overrides.
        """
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.scenes.models import get_scene_round_defaults_config  # noqa: PLC0415

        # SceneRound.room is a RoomProfile (#2608); the caller holds actor.location.
        room_profile = RoomProfile.objects.filter(objectdb=room).first()
        if room_profile is None:
            return None, "Rounds can only be started in a room."

        cfg = get_scene_round_defaults_config()
        has_override = any(
            v is not None
            for v in (mode, advance_quorum_pct, max_actions_per_round, per_target_repeat_lock)
        )

        if not has_override:
            rnd = SceneRound.objects.create(
                room=room_profile,
                status=RoundStatus.DECLARING,
                round_number=1,
                start_reason=SceneRoundStartReason.OPT_IN,
                mode=cfg.default_mode,
                advance_quorum_pct=cfg.advance_quorum_pct,
                max_actions_per_round=cfg.max_actions_per_round,
                per_target_repeat_lock=cfg.per_target_repeat_lock,
            )
            return rnd, None

        # Gate: overrides require an active scene + admin permission.
        from world.scenes.models import Scene as _Scene  # noqa: PLC0415
        from world.scenes.scene_admin_services import (  # noqa: PLC0415
            actor_can_administer_scene,
        )

        scene = _Scene.objects.active_for_room(room).first()
        if scene is None or not actor_can_administer_scene(actor, scene):
            return None, (
                "Only a scene GM/owner can choose the round mode at start (start a scene first)."
            )

        rnd = SceneRound.objects.create(
            room=room_profile,
            status=RoundStatus.DECLARING,
            round_number=1,
            start_reason=SceneRoundStartReason.OPT_IN,
            mode=mode if mode is not None else cfg.default_mode,
            advance_quorum_pct=(
                advance_quorum_pct if advance_quorum_pct is not None else cfg.advance_quorum_pct
            ),
            max_actions_per_round=(
                max_actions_per_round
                if max_actions_per_round is not None
                else cfg.max_actions_per_round
            ),
            per_target_repeat_lock=(
                per_target_repeat_lock
                if per_target_repeat_lock is not None
                else cfg.per_target_repeat_lock
            ),
            scene=scene,
        )
        return rnd, None

    def execute(  # noqa: PLR0913
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        mode: str | None = None,
        advance_quorum_pct: int | None = None,
        max_actions_per_round: int | None = None,
        per_target_repeat_lock: bool | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sheet = _sheet(actor)
        room = actor.location

        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        if sheet is None:
            return ActionResult(success=False, message=NO_CHARACTER_SHEET_MESSAGE)

        rnd = _active_round_for_room(room)
        if rnd is None:
            rnd, error = self._create_new_round(
                actor,
                room,
                mode=mode,
                advance_quorum_pct=advance_quorum_pct,
                max_actions_per_round=max_actions_per_round,
                per_target_repeat_lock=per_target_repeat_lock,
            )
            if error is not None:
                return ActionResult(success=False, message=error)
        elif rnd.status == RoundStatus.BETWEEN_ROUNDS:
            rnd = start_scene_round(rnd)

        SceneRoundParticipant.objects.get_or_create(
            scene_round=rnd,
            character_sheet=sheet,
        )
        return ActionResult(success=True, message="A round begins.")


@dataclass
class SetRoundModeAction(Action):
    """Change the mode and/or knobs of the active scene round.

    Only the scene's GM or a co-owner may invoke this, and only the GM or staff while somebody
    in the round is in danger. A guard order applies:
    1. Actor must be in a room.
    2. The room must have an active scene (mode control requires scene context).
    3. The actor must be a scene admin (GM, staff, or co-owner).
    4. The room must have an active round to modify.
    5. A round that holds danger is the GM's or staff's (``_danger_round_refusal``, #5034).
    6. The service validates the mode transition (STRICT-exit blocked by pending declarations).
    """

    key: str = "set_round_mode"
    name: str = "Set Round Mode"
    icon: str = "sliders"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA
    costs_turn: bool = False

    def execute(  # noqa: PLR0913
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        mode: str | None = None,
        advance_quorum_pct: int | None = None,
        max_actions_per_round: int | None = None,
        per_target_repeat_lock: bool | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.models import Scene as _Scene  # noqa: PLC0415
        from world.scenes.scene_admin_services import actor_can_administer_scene  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        scene = _Scene.objects.active_for_room(room).first()
        if scene is None:
            return ActionResult(
                success=False,
                message="Mode ordering needs an active scene here; start one first.",
            )

        if not actor_can_administer_scene(actor, scene):
            return ActionResult(
                success=False,
                message="Only the scene's GM or an owner can set the round mode.",
            )

        rnd = _active_round_for_room(room)
        if rnd is None:
            return ActionResult(success=False, message=NO_ACTIVE_ROUND_MESSAGE)

        refusal = _danger_round_refusal(actor, rnd)
        if refusal is not None:
            return refusal

        # Opportunistically link the round to the scene if not already linked.
        if rnd.scene_id is None:
            rnd.scene = scene
            rnd.save(update_fields=["scene"])

        try:
            set_scene_round_mode(
                rnd,
                mode=mode,
                advance_quorum_pct=advance_quorum_pct,
                max_actions_per_round=max_actions_per_round,
                per_target_repeat_lock=per_target_repeat_lock,
            )
        except RoundModeError as exc:
            return ActionResult(success=False, message=str(exc))

        if mode is not None:
            return ActionResult(success=True, message=f"Round mode set to {mode}.")
        return ActionResult(success=True, message="Round settings updated.")


@dataclass
class JoinRoundAction(Action):
    """Join an active round in the actor's current room."""

    key: str = "join_round"
    name: str = "Join Round"
    icon: str = "user-plus"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sheet = _sheet(actor)
        room = actor.location

        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        if sheet is None:
            return ActionResult(success=False, message=NO_CHARACTER_SHEET_MESSAGE)

        rnd = _active_round_for_room(room)
        if rnd is None:
            return ActionResult(success=False, message=NO_ACTIVE_ROUND_MESSAGE)

        seat_in_round(rnd, sheet)
        return ActionResult(success=True, message="You join the round.")


@dataclass
class LeaveRoundAction(Action):
    """Leave the active round in the actor's current room.

    Not while the actor is the one in danger there: the round is what moves their peril.
    """

    key: str = "leave_round"
    name: str = "Leave Round"
    icon: str = "user-minus"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sheet = _sheet(actor)
        room = actor.location

        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        if sheet is None:
            return ActionResult(success=False, message=NO_CHARACTER_SHEET_MESSAGE)

        seats = SceneRoundParticipant.objects.filter(
            scene_round__room_id=room.pk,
            scene_round__status__in=ACTIVE_SCENE_ROUND_STATUSES,
            character_sheet=sheet,
        ).select_related("scene_round")
        for seat in seats:
            if peril_rides_on(seat):
                return ActionResult(success=False, message=IN_DANGER_MESSAGE)
            seat.status = SceneRoundParticipantStatus.LEFT
            seat.save(update_fields=["status"])

        return ActionResult(success=True, message="You leave the round.")


@dataclass
class EndRoundAction(Action):
    """End the active round in the actor's current room.

    A round people opened by choice is anyone's to end, until somebody in it is in danger
    (``_danger_round_refusal``).
    """

    key: str = "end_round"
    name: str = "End Round"
    icon: str = "flag"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        room = actor.location

        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        rnd = _active_round_for_room(room)
        if rnd is None:
            return ActionResult(success=False, message=NO_ACTIVE_ROUND_MESSAGE)

        refusal = _danger_round_refusal(actor, rnd)
        if refusal is not None:
            return refusal

        end_scene_round(rnd)
        return ActionResult(success=True, message="The round ends.")


@dataclass
class PassRoundAction(Action):
    """Pass for the current scene round — record an explicit no-action declaration.

    Costs a turn: dispatching this inside an active social round records the pass
    and lets ``dispatch_player_action`` drive presence-gated resolution. Do not
    resolve here.
    """

    key: str = "pass_round"
    name: str = "Pass"
    icon: str = "forward"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA
    costs_turn: bool = True

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sheet = _sheet(actor)
        room = actor.location

        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        if sheet is None:
            return ActionResult(success=False, message=NO_CHARACTER_SHEET_MESSAGE)

        rnd = _active_round_for_room(room)
        if rnd is None:
            return ActionResult(success=False, message=NO_ACTIVE_ROUND_MESSAGE)

        participant = SceneRoundParticipant.objects.filter(
            scene_round=rnd,
            character_sheet=sheet,
            status=SceneRoundParticipantStatus.ACTIVE,
        ).first()
        if participant is None:
            return ActionResult(success=False, message="You are not in this round.")

        SceneActionDeclaration.objects.update_or_create(
            scene_round=rnd,
            round_number=rnd.round_number,
            participant=participant,
            is_immediate=False,
            defaults={
                "is_pass": True,
                "challenge_instance": None,
                "challenge_approach": None,
            },
        )
        return ActionResult(success=True, message="You pass.")


@dataclass
class ForceResolveRoundAction(Action):
    """Force the active round to resolve now, sweeping undeclared participants as passes.

    Not a participant's turn, so ``costs_turn`` stays False. Anyone may do it in a round people
    opened by choice, until somebody in it is in danger (``_danger_round_refusal``).
    """

    key: str = "force_resolve_round"
    name: str = "Force Resolve Round"
    icon: str = "fast-forward"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        room = actor.location

        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        rnd = _active_round_for_room(room)
        if rnd is None:
            return ActionResult(success=False, message=NO_ACTIVE_ROUND_MESSAGE)

        if rnd.status != RoundStatus.DECLARING:
            return ActionResult(success=False, message="The round is not gathering declarations.")

        refusal = _danger_round_refusal(actor, rnd)
        if refusal is not None:
            return refusal

        resolve_scene_round(rnd)
        return ActionResult(success=True, message="You force the round to resolve.")


SUCCOR_NO_ALLY_MESSAGE = "Succor requires an ally to shelter."
INTERPOSE_NO_ALLY_MESSAGE = "Interpose requires an ally to guard."


class RoundModeWord(models.TextChoices):
    """The round modes a scene's owner may set by typing."""

    OPEN = "open", "open"
    POSE_ORDER = "pose_order", "pose order"
    STRICT = "strict", "strict"


class OnOff(models.TextChoices):
    """A setting typed as on or off."""

    ON = "on", "on"
    OFF = "off", "off"


@dataclass
class SetSceneRoundAction(SetRoundModeAction):
    """Change the mode and the knobs of the scene's round: the telnet verb, over the web's
    ``set_round_mode``."""

    key: str = "set_scene_round"

    inputs: ClassVar[dict[str, InputKind]] = {
        "mode": Choice(RoundModeWord, optional=True),
        "quorum": Number(minimum=1, maximum=100, optional=True),
        "cap": Number(minimum=1, optional=True),
        "lock": Choice(OnOff, optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        lock = kwargs.get("lock")
        return SetRoundModeAction.execute(
            self,
            actor,
            context,
            mode=None if kwargs.get("mode") is None else RoundModeWord(kwargs["mode"]).value,
            advance_quorum_pct=kwargs.get("quorum"),
            max_actions_per_round=kwargs.get("cap"),
            per_target_repeat_lock=None if lock is None else OnOff(lock) == OnOff.ON,
        )


@dataclass
class SuccorSceneAction(Action):
    """Shelter a specific ally from environmental hazards in a non-combat scene round.

    The scene-round sibling of world.actions.definitions.combat_maneuvers.SuccorAction —
    wraps declare_succor_scene the same way that wraps declare_succor (#1744).
    """

    key: str = "scene_succor"
    name: str = "Succor"
    icon: str = "umbrella"
    category: str = "scene"
    target_type: TargetType = TargetType.SINGLE
    # The web persona menu sends the ally as ``target_persona_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "ally": Target(PersonSeen(), optional=True, kwarg_for_web="target_persona_id")
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [GuardAllyPrerequisite(no_ally_message=SUCCOR_NO_ALLY_MESSAGE)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        ally_name: str | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.round_services import declare_succor_scene  # noqa: PLC0415

        resolved = _resolve_guard_and_ally(
            actor,
            ally_name=ally_name,
            ally_persona_id=kwargs.get("target_persona_id"),
            no_ally_message=SUCCOR_NO_ALLY_MESSAGE,
            ally_character=character_of(kwargs.get("ally")),
        )
        if isinstance(resolved, str):
            return ActionResult(success=False, message=resolved)
        participant, ally = resolved
        try:
            declare_succor_scene(participant, ally)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You move to shelter your ally.")


@dataclass
class InterposeSceneAction(Action):
    """Ready to block harm aimed at a specific ally in a non-combat scene round.

    The scene-round sibling of world.actions.definitions.combat_maneuvers.InterposeAction —
    wraps declare_interpose_scene the same way SuccorSceneAction wraps declare_succor_scene
    (#1316). Named-ally only (no "any ally" path) for this first non-combat cut.
    """

    key: str = "scene_interpose"
    name: str = "Interpose"
    icon: str = "shield"
    category: str = "scene"
    target_type: TargetType = TargetType.SINGLE
    # The web persona menu sends the ally as ``target_persona_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "ally": Target(PersonSeen(), optional=True, kwarg_for_web="target_persona_id")
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [GuardAllyPrerequisite(no_ally_message=INTERPOSE_NO_ALLY_MESSAGE)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        ally_name: str | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.round_services import declare_interpose_scene  # noqa: PLC0415

        resolved = _resolve_guard_and_ally(
            actor,
            ally_name=ally_name,
            ally_persona_id=kwargs.get("target_persona_id"),
            no_ally_message=INTERPOSE_NO_ALLY_MESSAGE,
            ally_character=character_of(kwargs.get("ally")),
        )
        if isinstance(resolved, str):
            return ActionResult(success=False, message=resolved)
        participant, ally = resolved
        try:
            declare_interpose_scene(participant, ally)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You ready yourself to guard your ally.")


@dataclass
class SuccorAllyAction(SuccorSceneAction):
    """Shelter an ally who is here from a hazard this round: the telnet verb, over
    ``scene_succor``."""

    key: str = "succor_ally"

    inputs: ClassVar[dict[str, InputKind]] = {"ally": Target(PersonSeen())}


@dataclass
class InterposeForAllyAction(InterposeSceneAction):
    """Guard an ally who is here from sudden harm this round: the telnet verb, over
    ``scene_interpose``."""

    key: str = "interpose_for_ally"

    inputs: ClassVar[dict[str, InputKind]] = {"ally": Target(PersonSeen())}
