"""Opening a consent request for a social action, as the telnet verbs type it (#1337, #5350).

``intimidate <character>`` and its siblings do not roll at once: they open a pending
``SceneActionRequest`` that the target accepts or denies, through the same
``create_action_request`` service the scene's request endpoint calls. Each verb is a thin
action over ``_SocialRequestAction``, which declares the inputs they share: the target, what
the act is for (``aim=``), a call on a being's favor (``invoke=``, ``line=``) and a thread pull
(``pull=``, ``burn=``, ``tier=``). ``beseech=`` is not an input here: it is a combat-only draw,
and on main a social verb read it and threw it away, so a typed one now gets the usage lines.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist, ValidationError

from actions.base import Action
from actions.definitions.invoke_inputs import invocation_choice, invoke_inputs
from actions.definitions.pull_inputs import pull_declaration, pull_inputs
from actions.errors import TARGET_INVALID_MESSAGE, ActionDispatchError
from actions.inputs.kinds import Choice, InputKind, Target, Text
from actions.inputs.shapes import PersonSeen, Present
from actions.types import ActionResult, PersonInput, TargetType, character_of

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.scenes.action_models import SceneActionRequest


class FeedAmount(StrEnum):
    """How deep a feeding goes on a non-player target, typed ``mode=<amount>``."""

    SIP = "sip"
    DRINK = "drink"
    GORGE = "gorge"


_DEFAULT_AMOUNT = FeedAmount.DRINK
# The one pull input a social verb never takes: the emergency draw is a combat mechanic.
_COMBAT_ONLY_PULL_INPUT = "beseech"
_NOT_IN_A_SCENE = "You are not in an active scene."
_NO_IDENTITY = "You have no character identity."


@dataclass
class _SocialRequestAction(Action):
    """Open a pending request for the social action ``request_key``.

    ``word`` is what the player typed for it, so an opening line with no template to phrase it
    still reads "You try to calm Hobb." Subclasses set the key, the name and these two.
    """

    icon: str = "hand"
    category: str = "social"
    target_type: TargetType = TargetType.SINGLE
    request_key: str = ""
    word: str = ""

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen()),
        "aim": Text(optional=True),
        **invoke_inputs(),
        **{name: kind for name, kind in pull_inputs().items() if name != _COMBAT_ONLY_PULL_INPUT},
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.action_services import create_action_request  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        scene = get_active_scene(actor.location)
        if scene is None:
            return ActionResult(success=False, message=_NOT_IN_A_SCENE)
        initiator = self._initiator_persona(actor)
        if initiator is None:
            return ActionResult(success=False, message=_NO_IDENTITY)
        target = kwargs["target"]
        if not isinstance(target, PersonInput):
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        try:
            pull = pull_declaration(kwargs)
            request = create_action_request(
                scene=scene,
                initiator_persona=initiator,
                target_persona=target.persona,
                action_key=self.request_key,
                pull=pull,
                invoke=invocation_choice(kwargs),
                aim=(kwargs.get("aim") or "").strip(),
            )
        except ActionDispatchError as error:
            return ActionResult(success=False, message=error.user_message)
        except ValidationError as error:
            return ActionResult(success=False, message="; ".join(error.messages))
        return ActionResult(
            success=True, message=self._message(request), data={"request_id": request.pk}
        )

    def _message(self, request: SceneActionRequest) -> str:
        """What the actor reads: that the request waits, or what an NPC's answer changed.

        An NPC nobody plays has answered already, and the result line goes out by itself, so
        what is left to say is the change in their regard, as the web says it (#5777).
        """
        from world.scenes.request_prompts import awaiting_note  # noqa: PLC0415

        result = request._auto_resolve_result  # noqa: SLF001
        regard = result.disposition_message if result is not None else None
        after = awaiting_note(request) or regard
        return f"{self._opening_line(request)} {after}" if after else self._opening_line(request)

    @staticmethod
    def _initiator_persona(actor: ObjectDB) -> Any:
        """The face the actor presents now, or None for a character with no sheet."""
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return None
        try:
            return active_persona_for_sheet(sheet)
        except ObjectDoesNotExist:
            return None

    def _opening_line(self, request: SceneActionRequest) -> str:
        """What the actor is told she is trying, in the action's own phrase (#5381).

        "You try to calm Hobb down." A request with no action template has no phrase and reads
        by the typed word.
        """
        from world.scenes.pending_actions import own_attempt_line  # noqa: PLC0415

        if request.action_template_id is None:
            return f"You try to {self.word} {request.target_persona.name}."
        return own_attempt_line(request)


@dataclass
class IntimidateRequestAction(_SocialRequestAction):
    key: str = "intimidate_request"
    name: str = "Intimidate"
    request_key: str = "intimidate"
    word: str = "intimidate"


@dataclass
class PersuadeRequestAction(_SocialRequestAction):
    key: str = "persuade_request"
    name: str = "Persuade"
    request_key: str = "persuade"
    word: str = "persuade"


@dataclass
class DeceiveRequestAction(_SocialRequestAction):
    key: str = "deceive_request"
    name: str = "Deceive"
    request_key: str = "deceive"
    word: str = "deceive"


@dataclass
class FlirtRequestAction(_SocialRequestAction):
    key: str = "flirt_request"
    name: str = "Flirt"
    request_key: str = "flirt"
    word: str = "flirt"


@dataclass
class SeduceRequestAction(_SocialRequestAction):
    key: str = "seduce_request"
    name: str = "Seduce"
    request_key: str = "seduce"
    word: str = "seduce"


@dataclass
class PerformRequestAction(_SocialRequestAction):
    key: str = "perform_request"
    name: str = "Perform"
    request_key: str = "perform"
    word: str = "perform"


@dataclass
class EntranceRequestAction(_SocialRequestAction):
    key: str = "entrance_request"
    name: str = "Enthrall"
    request_key: str = "entrance"
    word: str = "enthrall"


@dataclass
class RestoreSenseRequestAction(_SocialRequestAction):
    key: str = "restore_sense_request"
    name: str = "Calm"
    request_key: str = "restore_sense"
    word: str = "calm"


@dataclass
class SettleRequestAction(_SocialRequestAction):
    """Settle a charm, turn or calm on an NPC (``sway settle``)."""

    key: str = "settle_request"
    name: str = "Settle"
    request_key: str = "settle"
    word: str = "sway settle"


@dataclass
class TauntRequestAction(_SocialRequestAction):
    """Taunt a person: a request they answer, or the fight's Taunt when a fight is in it.

    While the taunter or the target is in a fight, ``taunt <name>`` is the fight's Taunt, the
    round's declared action, and it joins a taunter who stands outside it, as ``rally`` does
    (#3771). Anyone else is asked. A foe is no person in the room, so ``taunt <foe>`` reaches
    ``TauntAction`` by its own form.
    """

    key: str = "taunt_request"
    name: str = "Taunt"
    request_key: str = "taunt"
    word: str = "taunt"

    # An NPC in the fight has no face, so the target is anything present, and only a person
    # can be asked.
    inputs: ClassVar[dict[str, InputKind]] = {
        **_SocialRequestAction.inputs,
        "target": Target(Present()),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from actions.definitions.social import (  # noqa: PLC0415
            TauntAction,
            taunt_is_a_fight_move,
        )

        target = character_of(kwargs["target"])
        if taunt_is_a_fight_move(actor, target):
            return TauntAction().run(actor=actor, target=target)
        return super().execute(actor, context, **kwargs)


@dataclass
class _FeedingRequestAction(_SocialRequestAction):
    """A feeding verb (#2853): a request for a player character, the action itself for an NPC.

    An NPC target skips consent (wide open at the consent layer, priced at the justice layer)
    and the registry action runs at once with the chosen amount. The test is
    ``answers_for_itself``: a player character waits for consent even while offline, and so
    does a story NPC a staff account plays (#5439). A story NPC a GM or Guide plays is fed on
    at once (ADR-4418).
    """

    inputs: ClassVar[dict[str, InputKind]] = {
        **_SocialRequestAction.inputs,
        "mode": Choice(FeedAmount, optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from actions.registry import get_action  # noqa: PLC0415
        from world.roster.services.activity import answers_for_itself  # noqa: PLC0415

        character = kwargs["target"].character
        sheet = character.character_sheet
        # A sheetless target is a PC only while puppeted (the pre-#4091 test).
        is_pc = character.db_account is not None if sheet is None else answers_for_itself(sheet)
        mode = kwargs.get("mode") or _DEFAULT_AMOUNT
        if not is_pc:
            result = get_action(self.request_key).run(
                actor, target_character=character, amount_mode=FeedAmount(mode).name
            )
            return ActionResult(
                success=result.success,
                message=result.message or ("Done." if result.success else "Nothing happens."),
                data=result.data,
            )
        result = super().execute(actor, context, **kwargs)
        if result.success and mode != _DEFAULT_AMOUNT:
            result.message += (
                "\n|x(Feeding depth on a player character resolves through the scene.)|n"
            )
        return result


@dataclass
class FeedRequestAction(_FeedingRequestAction):
    key: str = "feed_request"
    name: str = "Feed"
    request_key: str = "feed"
    word: str = "feed"


@dataclass
class DrainRequestAction(_FeedingRequestAction):
    key: str = "drain_request"
    name: str = "Drain"
    request_key: str = "drain"
    word: str = "drain"
