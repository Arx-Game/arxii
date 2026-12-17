"""Vitals lifecycle actions: waking from unconsciousness (#2287).

The retire and death-kudos actions from the same issue also live here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.errors import NOT_ABLE_MESSAGE, TARGET_INVALID_MESSAGE
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import FaceScope, KnownFace, PersonSeen, RealPerson
from actions.types import ActionResult, PersonInput, TargetType
from world.gm.constants import GMLevel

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class RetireCharacterAction(Action):
    """Lay a dead character to rest: the final, player-fired release (#2287).

    Self-retire requires the actor to be dead ("well, time to shuffle off").
    Staff may name a ``target`` to force-retire another dead character
    (offscreen deaths). Auto-retire after the grace window is the
    ``vitals.auto_retire`` scheduler task, not this action.
    """

    # Another dead character, named as a GM tool names one, wherever they are.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(RealPerson(GMLevel.JUNIOR), optional=True),
    }

    key: str = "retire"
    name: str = "Retire"
    icon: str = "candle"
    category: str = "vitals"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.vitals.services import retire_character  # noqa: PLC0415

        target = kwargs.get("target")
        if isinstance(target, PersonInput):
            return self._force_retire(actor, target)

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            sheet = None
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet.")
        try:
            retire_character(sheet)
        except ValueError:
            return ActionResult(success=False, message="Only the dead may shuffle off.")
        return ActionResult(
            success=True,
            message="You let go. This character is at rest; thank you for their story.",
        )

    @staticmethod
    def _force_retire(actor: ObjectDB, person: PersonInput) -> ActionResult:
        """Staff force path: retire another dead character (offscreen deaths)."""
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from core_management.permissions import is_staff_observer  # noqa: PLC0415
        from world.vitals.services import retire_character  # noqa: PLC0415

        if not is_staff_observer(actor):
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
        target = person.character
        try:
            sheet = target.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        try:
            retire_character(sheet, forced_by=actor.db_account)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))
        return ActionResult(success=True, message=f"{target.key} has been laid to rest.")


@dataclass
class GiveDeathKudosAction(Action):
    """Honor how a player handled their character's death (#2287).

    Wraps ``world.vitals.death_kudos.award_death_kudos`` — eligibility
    (death-scene participant / GM / staff), tier amounts, the lifetime-XP
    cap, and the retire-closed window all live in the service.
    """

    # Whoever died, named wherever they are, by the face the actor knows.
    inputs: ClassVar[dict[str, InputKind]] = {"target": Target(KnownFace(FaceScope.ANYWHERE))}

    key: str = "death_kudos"
    name: str = "Honor a Death"
    icon: str = "wreath"
    category: str = "vitals"
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.vitals.death_kudos import DeathKudosError, award_death_kudos  # noqa: PLC0415

        # ``bind_inputs`` found the person named, wherever they are.
        target = kwargs["target"].character
        account = actor.db_account
        if account is None:
            return ActionResult(success=False, message="Only players may give death kudos.")
        try:
            result = award_death_kudos(account, target)
        except DeathKudosError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=result.message)


@dataclass
class WakeAction(Action):
    """Attempt to wake from Sleeping or Unconscious (#2287, #2290).

    For Sleeping (voluntary sleep): removes the condition immediately unless
    the character is dream-engaged (an active scene round in the dream room).

    For Unconscious (KO): runs the existing roll-based wake arc from #2287.
    """

    key: str = "wake"
    name: str = "Wake"
    icon: str = "sunrise"
    category: str = "vitals"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.conditions.models import ConditionTemplate  # noqa: PLC0415
        from world.conditions.services import (  # noqa: PLC0415
            has_condition,
            remove_condition,
        )
        from world.vitals.constants import SLEEPING_CONDITION_NAME  # noqa: PLC0415
        from world.vitals.services import attempt_wake  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            sheet = None
        if sheet is None:
            return ActionResult(success=False, message="You are already awake.")

        # Check Sleeping first (voluntary sleep, #2290)
        sleeping_template = ConditionTemplate.objects.filter(
            name=SLEEPING_CONDITION_NAME,
        ).first()
        if sleeping_template is not None and has_condition(actor, sleeping_template):
            # Check dream engagement gate
            from world.dreams.engagement import is_dream_engaged  # noqa: PLC0415

            if is_dream_engaged(sheet):
                return ActionResult(
                    success=False,
                    message="You are lost in the dream; you cannot wake until the danger passes.",
                )
            # Check for escape lever — the dreamwalk presence row, if any, whose
            # host's current location is the escape destination (#3003).
            from world.dreams.services import end_dreamwalk  # noqa: PLC0415
            from world.magic.services.resonance_environment import (  # noqa: PLC0415
                refresh_resonance_alignment,
            )

            destination = end_dreamwalk(sheet)

            remove_condition(actor, sleeping_template)

            # Escape lever: move to the dreamwalk destination if one was stored
            if destination is not None:
                actor.location = destination
                actor.save(update_fields=["db_location"])
                # A direct write runs no ``at_post_move``, so reconcile the place's
                # resonance condition here (the old room's stays otherwise) (#3771).
                refresh_resonance_alignment(character_sheet=sheet)
                return ActionResult(
                    success=True,
                    message=(
                        "You wake, but not where you fell asleep."
                        " The dream has carried you elsewhere."
                    ),
                )
            return ActionResult(success=True, message="You wake from your dream.")

        # Fall through to Unconscious wake arc (#2287)
        result = attempt_wake(sheet)
        return ActionResult(success=result.woke, message=result.message)


@dataclass
class CarryBodyAction(Action):
    """Pick up and carry a downed character's body (#2852).

    The target must be co-located and unable to act (unconscious or dead).
    PC bodies are gated on the body-handling consent category (a
    body-autonomy call, allowlist default); NPC bodies are open. The carried
    body follows the carrier's movement until set down or until the carried
    character can act again.
    """

    # The body is a person the actor sees here.
    inputs: ClassVar[dict[str, InputKind]] = {"target": Target(PersonSeen(not_self=True))}

    key: str = "carry_body"
    name: str = "Carry"
    icon: str = "person-standing"
    category: str = "vitals"
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.vitals.carry_services import CarryError, pick_up_body  # noqa: PLC0415

        target = kwargs["target"].character
        try:
            pick_up_body(actor, target)
        except CarryError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=f"You are now carrying {target.get_display_name(actor)}."
        )


@dataclass
class SetDownBodyAction(Action):
    """Set down the body you are carrying (#2852)."""

    key: str = "set_down_body"
    name: str = "Set Down"
    icon: str = "person-standing"
    category: str = "vitals"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.vitals.carry_services import CarryError, set_down_body  # noqa: PLC0415

        try:
            set_down_body(actor)
        except CarryError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="You set the body down.")
