"""Following someone from room to room (#6004): follow, unfollow and ditch.

``Character.move_to`` takes the followers along; these actions only start and end it.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.movement import TraverseExitAction
from actions.errors import TARGET_MISSING_MESSAGE
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import PersonSeen
from actions.prerequisites import Prerequisite
from actions.target_resolution import resolve_persona_pk_to_character
from actions.types import ActionContext, ActionResult, TargetType, character_of
from commands.exceptions import CommandError
from evennia_extensions.services.exits import learn_exit
from world.conditions.services import can_perceive, is_concealed
from world.magic.services.perks import in_a_fight
from world.npc_services.expulsion_services import active_bar_for
from world.scenes.action_services import NOT_RECEPTIVE_REFUSAL
from world.scenes.follow_services import (
    followed_by,
    following_is_closed,
    is_following,
    start_following,
    stop_following,
)
from world.scenes.name_search import shown_name, worn_persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

HIDDEN_REFUSAL = "You can't follow anyone while you are hidden."
NOT_FOLLOWING = "You aren't following anyone."


def settle_following_after_move(
    mover: ObjectDB,
    followers: list[ObjectDB],
    going: list[ObjectDB],
    *,
    exit_obj: ObjectDB | None,
    landed: ObjectDB,
) -> None:
    """Bring ``mover``'s followers along, and end the following that a move ends (#6004).

    ``followers`` were in the room ``mover`` left; ``going`` are those of them who saw the
    departure. A move through no exit (a portal, staff) brings nobody.

    ``landed`` is the room the walk led to. Something waiting there may have sent ``mover``
    on, to a cell for one, and the followers do not go with them.
    """
    from world.player_submissions.services import run_safely  # noqa: PLC0415

    for follower in followers:
        if exit_obj is not None and follower in going:
            run_safely(
                "bring_follower",
                partial(_bring, follower, exit_obj, landed),
                actor=follower,
            )
            if mover.location != landed:
                stop_following(follower)
        else:
            stop_following(follower, tell=follower in going)


def _bring(follower: ObjectDB, exit_obj: ObjectDB, landed: ObjectDB) -> None:
    """Walk ``follower`` through ``exit_obj`` to the room their leader landed in.

    The walk is the ordinary exit action, so whatever stops them alone stops them here.
    """
    if follower.location != exit_obj.location:
        return
    refusal = _kept_back(follower, landed)
    if refusal is not None:
        _leave_behind(follower, refusal)
        return
    learn_exit(exit_obj, follower)  # they watch their leader go through (#6300)
    follower.ndb.led_to = landed
    try:
        refusal = TraverseExitAction().run(follower, target=exit_obj).message
    except CommandError as error:  # how an exit refuses: a lock, a bar, too much weight
        refusal = str(error)
    finally:
        follower.ndb.led_to = None
    if follower.location == exit_obj.location:
        _leave_behind(follower, refusal or "")
    elif follower.location != landed:
        stop_following(follower)


def _kept_back(follower: ObjectDB, landed: ObjectDB) -> str | None:
    """What keeps ``follower`` from going along that the exit itself does not ask."""
    if in_a_fight(follower.character_sheet):
        return "You are in a fight."
    if is_concealed(follower):  # the leader could not ditch somebody they do not find
        return "You are hidden."
    # The exit asks only about its own room; a flow may have sent the leader elsewhere.
    if active_bar_for(landed, follower.character_sheet) is not None:
        return "You are barred from entering there."
    return None


def _leave_behind(follower: ObjectDB, reason: str) -> None:
    followed = stop_following(follower, tell=False)
    if followed is not None:
        follower.msg(f"You can't follow {followed.persona.name}. {reason}".rstrip())


def _person(kwargs: dict[str, Any]) -> tuple[ObjectDB | None, bool]:
    """The character meant, and whether the action is running (the menu sends only an id)."""
    bound = character_of(kwargs.get("person"))
    if bound is not None:
        return bound, True
    return resolve_persona_pk_to_character(kwargs.get("target_persona_id")), False


@dataclass
class MayFollowPrerequisite(Prerequisite):
    """The one check for ``run()`` and the persona menu (ADR-4030)."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        del target  # the action's own input names the person
        leader, running = _person((context or {}).get("kwargs", {}))
        if leader is None or worn_persona(leader) is None:
            return False, TARGET_MISSING_MESSAGE
        name = shown_name(leader)
        if following_is_closed(actor, leader, flag=running):
            return False, NOT_RECEPTIVE_REFUSAL.format(target=name)
        if is_following(actor, leader):
            return False, f"You are already following {name}."
        if is_concealed(actor):
            return False, HIDDEN_REFUSAL
        return True, ""


@dataclass
class FollowsActorPrerequisite(Prerequisite):
    """The person named is following the actor."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        del target
        follower, _running = _person((context or {}).get("kwargs", {}))
        if follower is None:
            return False, TARGET_MISSING_MESSAGE
        if not is_following(follower, actor):
            return False, f"{shown_name(follower)} isn't following you."
        return True, ""


@dataclass
class FollowAction(Action):
    """Go along through every exit someone in the room walks through."""

    key: str = "follow"
    name: str = "Follow"
    icon: str = "footprints"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "person": Target(PersonSeen(not_self=True), kwarg_for_web="target_persona_id")
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [*super().get_prerequisites(), MayFollowPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        leader, _running = _person(kwargs)
        persona = None if leader is None else worn_persona(leader)
        if leader is None or persona is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        stop_following(actor)
        start_following(actor, leader, persona)
        leader.msg(f"{shown_name(actor)} is now following you.")
        return ActionResult(success=True, message=f"You are now following {persona.name}.")


@dataclass
class UnfollowAction(Action):
    """Stop following."""

    key: str = "unfollow"
    name: str = "Stop following"
    icon: str = "footprints"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        followed = followed_by(actor)
        if followed is None:
            return ActionResult(success=False, message=NOT_FOLLOWING)
        leader = followed.leader
        told = (
            is_following(actor, leader)
            and actor.location == leader.location
            and can_perceive(leader, actor)
        )
        stop_following(actor, tell=False)
        if told:
            leader.msg(f"{shown_name(actor)} is no longer following you.")
        return ActionResult(
            success=True, message=f"You are no longer following {followed.persona.name}."
        )


@dataclass
class DitchAction(Action):
    """Shake off someone who is following you."""

    key: str = "ditch"
    name: str = "Ditch"
    icon: str = "footprints"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "person": Target(PersonSeen(not_self=True), kwarg_for_web="target_persona_id")
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [*super().get_prerequisites(), FollowsActorPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        follower, _running = _person(kwargs)
        if follower is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        stop_following(follower)
        return ActionResult(
            success=True, message=f"{shown_name(follower)} is no longer following you."
        )
