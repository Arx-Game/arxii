"""Condition-related player actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from actions.base import Action
from actions.constants import CALM_ACTION_KEY, ActionCategory, TargetKind
from actions.definitions.fight_shapes import ActiveAlly
from actions.definitions.magic_shapes import AnyResonance
from actions.definitions.state_refusals import cannot_now
from actions.errors import (
    TARGET_UNAVAILABLE_MESSAGE,
    RefusalReason,
    not_found,
    spent_this_turn_refusal,
)
from actions.inputs.kinds import Flag, IdUnder, InputKind, Number, Record, Target
from actions.inputs.shapes import NamedRow, PersonSeen, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import (
    ActionContext,
    ActionResult,
    PersonInput,
    TargetType,
)
from world.conditions.constants import BreakFreeMode, BreakFreeOutcome
from world.conditions.models import ConditionInstance

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from actions.round_context import RoundContext
    from world.combat.round_context import CombatRoundContext
    from world.conditions.types import BreakFreeResult

_NO_SCENE_MSG = "You are not in an active scene."
_NO_IDENTITY_MSG = "You have no character identity."
_TARGET_NO_IDENTITY_MSG = "{} has no character identity."
_INVALID_CANDIDATE_MSG = "Invalid candidate number."
_NO_CANDIDATES_MSG = "There are no treatable conditions on that character in this scene."
_NO_WOUNDS_MSG = "None."


def _candidate_subject(candidate: dict[str, Any]) -> str:
    """What a treatment offer is aimed at, in words: the wound it mends, else the effect."""
    from world.vitals.wounds import wound_summary  # noqa: PLC0415

    wound = candidate["wound"]
    return wound_summary(wound) if wound is not None else str(candidate["target_effect"])


@dataclass
class OfferTreatmentAction(Action):
    """List what can be treated on another character, or offer a numbered treatment.

    ``treat <character>`` lists the candidates; ``treat <character>=<number>`` offers the
    numbered one as a scene request the target answers. The web files the same request through
    the scene action-request endpoint, so it never reaches this action.
    """

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen(not_self=True)),
        "candidate": Number(minimum=1, optional=True),
    }

    key: str = "offer_treatment"
    name: str = "Offer Treatment"
    icon: str = "heart-pulse"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.constants import (  # noqa: PLC0415
            TARGET_EFFECT_CONDITION,
            TARGET_EFFECT_WOUND,
        )
        from world.conditions.services import get_treatment_candidates  # noqa: PLC0415
        from world.scenes.action_services import create_action_request  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.scenes.request_prompts import awaiting_note  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        scene = get_active_scene(actor.location)
        if scene is None:
            return ActionResult(success=False, message=_NO_SCENE_MSG)
        helper_sheet = actor.sheet_data
        if helper_sheet is None:
            return ActionResult(success=False, message=_NO_IDENTITY_MSG)

        person: PersonInput = kwargs["target"]
        target_persona = person.persona
        target_sheet = person.character.sheet_data
        if target_sheet is None:
            return ActionResult(
                success=False, message=_TARGET_NO_IDENTITY_MSG.format(target_persona.name)
            )

        candidates = get_treatment_candidates(helper_sheet, target_sheet, scene)
        if not candidates:
            return ActionResult(success=False, message=_NO_CANDIDATES_MSG)
        number = kwargs.get("candidate")
        if number is None:
            lines = [f"Treatable conditions on {target_persona.name}:"]
            for i, candidate in enumerate(candidates, start=1):
                treatment = candidate["treatment"]
                bond_note = " (requires bond thread)" if treatment.requires_bond else ""
                lines.append(f"{i}. {treatment.name} on {_candidate_subject(candidate)}{bond_note}")
            return ActionResult(success=True, message="\n".join(lines))
        if number > len(candidates):
            return ActionResult(success=False, message=_INVALID_CANDIDATE_MSG)

        candidate = candidates[int(number) - 1]
        treatment = candidate["treatment"]
        target_effect = candidate["target_effect"]
        is_condition_target = candidate["target_effect_type"] in (
            TARGET_EFFECT_CONDITION,
            TARGET_EFFECT_WOUND,
        )
        try:
            request = create_action_request(
                scene=scene,
                initiator_persona=active_persona_for_sheet(helper_sheet),
                target_persona=target_persona,
                action_key=TreatConditionAction.key,
                treatment=treatment,
                target_condition_instance=(target_effect if is_condition_target else None),
                target_pending_alteration=(target_effect if not is_condition_target else None),
                target_wound=candidate["wound"],
                thread_used=candidate.get("bond_thread"),
            )
        except ValidationError as exc:
            # A block or mute, said as a closed social action is (#5846).
            return ActionResult(success=False, message=" ".join(exc.messages))
        offered = (
            f"You offer to treat {target_persona.name} for {_candidate_subject(candidate)} "
            f"with {treatment.name}. {awaiting_note(request)}"
        )
        return ActionResult(
            success=True,
            message=offered.rstrip(),
            data={"request_id": request.pk},
        )


@dataclass
class ShowWoundsAction(Action):
    """List the wounds a heal can mend on a character (#5436).

    Each line is numbered, with the wound's round, its size and how much of it a heal can
    still mend. A number is what ``cast <technique> at <name> wound=<n>`` takes to mend that
    wound. Open to the person herself, to anyone in the same fight, and to anyone in the same
    scene.
    """

    inputs: ClassVar[dict[str, InputKind]] = {"target": Target(PersonSeen())}

    key: str = "show_wounds"
    name: str = "Wounds"
    icon: str = "list"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.vitals.wounds import (  # noqa: PLC0415
            listed_wounds_of,
            shares_scene_or_fight,
            wound_summary,
        )

        target = kwargs["target"].character
        sheet = target.sheet_data
        if sheet is None:
            return ActionResult(success=False, message=_TARGET_NO_IDENTITY_MSG.format(target))
        if not shares_scene_or_fight(actor, sheet.pk):
            # Called by the face she named, as the not-found refusal quotes what was typed.
            return ActionResult(
                success=False, message=not_found(kwargs["target"].persona.name).user_message
            )
        wounds = listed_wounds_of(sheet)
        lines = [f"Wounds on {target.get_display_name(actor)}:"]
        if not wounds:
            lines.append(_NO_WOUNDS_MSG)
        for number, wound in enumerate(wounds, start=1):
            lines.append(f"{number}. {wound_summary(wound)}")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass(frozen=True)
class HeldNudge(Shape):
    """A nudge held for the actor's answer, by the condition's name.

    The value is the ``ConditionInstance``. The web sends its number under ``<name>_id``.
    """

    @staticmethod
    def _held(actor: ObjectDB) -> list[ConditionInstance]:
        from world.conditions.consent import held_nudges  # noqa: PLC0415

        return held_nudges(actor)

    def _shown(self, actor: ObjectDB) -> list[ConditionInstance]:
        """The held ones that are listed. One that is not is still answered by its name or
        number (#5846), and never picked or offered for the actor."""
        from world.conditions.consent import shown_nudges  # noqa: PLC0415

        return shown_nudges(actor, self._held(actor))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        return isinstance(value, ConditionInstance) and any(
            each.pk == value.pk for each in self._held(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.conditions.serializers import condition_display_name  # noqa: PLC0415

        return best_named(text, self._held(actor), lambda each: [condition_display_name(each)])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._shown(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        held_id = id_kwarg(raw_id)
        return next((each for each in self._held(actor) if each.pk == held_id), None)


@dataclass(frozen=True)
class OnlyNudge(HeldNudge):
    """The one nudge held: left out of the line, an answer is read from this, and with none or
    several held nothing is offered."""

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        shown = self._shown(actor)
        return shown if len(shown) == 1 else []

    def empty_reason(self, actor: ObjectDB, bound: dict[str, Any]) -> RefusalReason | None:
        return None if self._shown(actor) else RefusalReason.NO_PENDING_OFFER


@dataclass
class ListNudgesAction(Action):
    """The nudges waiting for the actor's answer."""

    key: str = "list_nudges"
    name: str = "Nudges"
    icon: str = "list"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.consent import held_nudges, shown_nudges  # noqa: PLC0415
        from world.conditions.serializers import condition_display_name  # noqa: PLC0415

        held = shown_nudges(actor, held_nudges(actor))
        if not held:
            return cannot_now(RefusalReason.NO_PENDING_OFFER)
        lines = [f"- {condition_display_name(instance)}" for instance in held]
        return ActionResult(
            success=True, message="\n".join(["Nudges waiting for your answer:", *lines])
        )


@dataclass
class TreatConditionAction(Action):
    """Offer to treat another character's condition or pending alteration."""

    key: str = "treat_condition"
    name: str = "Treat Condition"
    icon: str = "heart-pulse"
    category: str = "condition"
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind | None = TargetKind.PERSONA
    action_category: ActionCategory | None = ActionCategory.SOCIAL
    costs_turn: bool = True

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Direct execution path is not used by the consent flow.

        The telnet/web surfaces create a SceneActionRequest via
        create_action_request. If something calls run() directly, fail clearly.
        """
        return ActionResult(
            success=False,
            message="Use the scene treatment request flow to treat another character.",
        )


treat_condition = TreatConditionAction()


def _breakable_on(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    """The conditions on ``actor`` she may fight off."""
    from world.conditions.services import breakable_condition_filter  # noqa: PLC0415

    return (
        ConditionInstance.objects.select_related("condition", "condition__category")
        .filter(breakable_condition_filter(), target=actor, resolved_at__isnull=True)
        .exclude(condition__break_free_mode="none")
    )


@dataclass
class BreakFreeAction(Action):
    """Attempt to break free from a behavior-altering condition (#2706)."""

    # The condition to fight, by name; left out, the most severe one on her.
    inputs: ClassVar[dict[str, InputKind]] = {
        "condition": Record(
            NamedRow(ConditionInstance, _breakable_on, name_field="condition.name"), optional=True
        )
    }

    key: str = "break_free"
    name: str = "Break Free"
    icon: str = "shield-off"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    nothing_message: ClassVar[str] = "You have nothing you can fight off."

    def _holds(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        """The conditions on her this action may roll against."""
        return _breakable_on(actor)

    def _told(self, result: BreakFreeResult) -> str:
        """The line she reads for the roll."""
        return result.message

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.services import attempt_break_free  # noqa: PLC0415
        from world.magic.constants import ResistResult  # noqa: PLC0415

        instances = self._holds(actor)
        chosen = kwargs.get("condition")
        if chosen is not None:
            instances = instances.filter(pk=chosen.pk)
        # The page's row sends the name of the condition clicked, and every one of that name
        # on her is in the fight, the worst of them first.
        clicked = str(kwargs.get("condition_name") or "").strip()
        if chosen is None and clicked:
            instances = instances.filter(condition__name__iexact=clicked)

        if not instances.exists():
            return ActionResult(success=False, message=self.nothing_message)

        instance = max(
            instances,
            key=lambda i: (i.severity, i.condition.break_free_difficulty_tenths),
        )

        result = attempt_break_free(instance, in_combat_tick=False, action_name=self.name)
        if not result.place_result:
            return ActionResult(
                success=result.broke_free or result.attempted,
                message=self._told(result),
            )
        # A Critical Failure against a place reads as a failure (#3771).
        return ActionResult(
            success=result.place_result != ResistResult.CRITICAL_FAILURE,
            message=result.message,
            data={
                "result": str(result.place_result),
                "result_name": str(ResistResult(result.place_result).label),
                "lines": list(result.lines),
            },
        )


break_free = BreakFreeAction()


def calmable_on(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    """The conditions on ``actor`` she may calm herself of (#5614).

    A condition Calm lifts (it has a removal row on the Calm action) that also carries a roll
    of her own: a Break free mode other than none and a break-free or resist check. Staff set
    all three, so a condition with no such roll is calmed only by someone else.
    """
    from actions.models.effect_configs import RemoveConditionOnCheckConfig  # noqa: PLC0415

    lifted = RemoveConditionOnCheckConfig.objects.filter(
        enhancement__base_action_key=CALM_ACTION_KEY
    ).values("condition_id")
    return (
        ConditionInstance.objects.select_related("condition", "condition__category")
        .filter(target=actor, resolved_at__isnull=True, is_aware=True, condition_id__in=lifted)
        .exclude(condition__break_free_mode=BreakFreeMode.NONE)
        .filter(
            Q(condition__break_free_check_type__isnull=False)
            | Q(condition__resist_check_type__isnull=False)
        )
    )


# What she reads when she calms herself, by what the roll did to the condition.
_CALM_LINES: dict[str, str] = {
    BreakFreeOutcome.SHATTERED: "You are calm again.",
    BreakFreeOutcome.WEAKENED: "You calm down a little.",
    BreakFreeOutcome.HELD: "You do not calm down.",
    BreakFreeOutcome.STRENGTHENED: "Your feeling got deeper.",
}


@dataclass
class CalmSelfAction(BreakFreeAction):
    """Calm herself: ``calm`` with no name (#5614).

    The roll is Break Free's (``attempt_break_free``): the condition's own check, its
    difficulty, its outcome rows and its one try a turn. Only the door, the name and the lines
    differ, and the conditions it reaches are the ones Calm lifts (``calmable_on``).
    """

    inputs: ClassVar[dict[str, InputKind]] = {
        "condition": Record(
            NamedRow(ConditionInstance, calmable_on, name_field="condition.name"), optional=True
        )
    }

    key: str = "calm_self"
    name: str = "Calm"
    icon: str = "heart-pulse"

    nothing_message: ClassVar[str] = TARGET_UNAVAILABLE_MESSAGE

    def _holds(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        return calmable_on(actor)

    def _told(self, result: BreakFreeResult) -> str:
        if not result.attempted:
            return result.message
        if result.broke_free:
            return _CALM_LINES[BreakFreeOutcome.SHATTERED]
        return _CALM_LINES[result.outcome]


calm_self = CalmSelfAction()


@dataclass
class TakeBreathAction(Action):
    """Take a breath, ending every held-breath condition on yourself (#4741).

    Always succeeds and never rolls: holding her breath is the bearer's choice, so
    ending it is too. Ends her smoke form, surfaces her from underwater, and so on.
    """

    key: str = "take_breath"
    name: str = "Take a Breath"
    icon: str = "wind"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.services import take_breath as end_held_breath  # noqa: PLC0415

        ended = end_held_breath(actor)
        if not ended:
            return ActionResult(success=False, message="You aren't holding your breath.")
        names = ", ".join(template.name for template in ended)
        verb = "ends" if len(ended) == 1 else "end"
        return ActionResult(success=True, message=f"You take a breath; {names} {verb}.")


take_breath = TakeBreathAction()


@dataclass
class AnswerConditionConsentAction(Action):
    """Accept or decline a nudge a cast offered you (#5347).

    A nudge is a behaviour-changing condition a cast landed held on you: the technique's own,
    the caster's thread perks, or a vow perk's.

    Only the bearer answers: an instance on anyone else's character is refused.
    """

    # The nudge by its condition's name, or the one held; the web sends its number as
    # ``condition_instance_id`` and the answer as ``accept``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "condition_instance": Target(HeldNudge(), default=OnlyNudge(), label="nudge"),
        "accept": Flag(),
    }

    key: str = "answer_condition_consent"
    name: str = "Answer a Nudge"
    icon: str = "hand-heart"
    category: str = "condition"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.consent import (  # noqa: PLC0415
            ConsentNotPending,
            answer_condition_consent,
        )
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        instance = (
            ConditionInstance.objects.select_related("condition", "condition__category")
            .filter(pk=kwargs["condition_instance"].pk, target=actor, awaiting_consent=True)
            .first()
        )
        if instance is None:
            return ActionResult(success=False, message=ConsentNotPending.user_message)
        answer = answer_condition_consent(instance, accept=bool(kwargs.get("accept")))
        return ActionResult(success=True, message=answer.line, data={"accepted": answer.accepted})


answer_condition_consent = AnswerConditionConsentAction()


@dataclass
class AcceptNudgeAction(AnswerConditionConsentAction):
    """Accept a nudge: ``nudge accept``."""

    inputs: ClassVar[dict[str, InputKind]] = {
        "condition_instance": Target(HeldNudge(), default=OnlyNudge(), label="nudge")
    }

    key: str = "accept_nudge"
    name: str = "Accept a Nudge"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return super().execute(actor, context, **{**kwargs, "accept": True})


@dataclass
class DeclineNudgeAction(AnswerConditionConsentAction):
    """Decline a nudge: ``nudge decline``."""

    inputs: ClassVar[dict[str, InputKind]] = {
        "condition_instance": Target(HeldNudge(), default=OnlyNudge(), label="nudge")
    }

    key: str = "decline_nudge"
    name: str = "Decline a Nudge"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return super().execute(actor, context, **{**kwargs, "accept": False})


def _rally_target(actor: ObjectDB, kwargs: dict[str, Any]) -> tuple[ObjectDB | None, str]:
    """Who is being rallied and the name to call them, or None and why not.

    Telnet passes the character as ``target``. The web passes a persona id (``target`` or
    ``target_persona_id``), which is resolved here and must be someone the actor perceives;
    they are named by that persona, so a rally never unmasks anyone.
    """
    from actions.target_resolution import resolve_persona_pk_to_character  # noqa: PLC0415
    from world.conditions.services import can_perceive  # noqa: PLC0415
    from world.scenes.known_faces import known_persona  # noqa: PLC0415

    person = kwargs.get("person")
    if isinstance(person, PersonInput):
        # Typed by name: called what she sees them called, as a search had.
        return person.character, person.character.get_display_name(actor)
    target = kwargs.get("target")
    persona_id = kwargs.get("target_persona_id")
    if isinstance(target, int):
        persona_id, target = target, None
    if target is None:
        if persona_id is None:
            return None, "You must specify a target."
        target = resolve_persona_pk_to_character(persona_id)
        if target is None or not can_perceive(actor, target):
            return None, not_found(str(persona_id)).user_message
        name = known_persona(persona_id).name
    else:
        name = target.get_display_name(actor)
    if target == actor:
        return None, "You cannot rally yourself."
    return target, name


def _rally_condition_id(value: object) -> int | None:
    """The condition template id a rally names, or None when it names none."""
    if value is None or value == "":
        return None
    try:
        return int(str(value))
    except ValueError:
        return 0  # No template has this id, so the rally finds nothing to aim at.


def rally_fight_contexts(
    actor: ObjectDB, target: ObjectDB
) -> tuple[CombatRoundContext | None, CombatRoundContext | None]:
    """The helper's and the target's places in a fight (#3771).

    When either is set, a Rally of ``target`` by ``actor`` is the combat Rally. The action and
    the persona menu both read this.
    """
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    sheet = actor.character_sheet
    ally_sheet = target.character_sheet
    helping = None if sheet is None else resolve_combat_round_context(sheet)
    helped = None if ally_sheet is None else resolve_combat_round_context(ally_sheet)
    return helping, helped


def _rally_in_a_fight(actor: ObjectDB, target: ObjectDB) -> ActionResult | None:
    """The combat Rally, when a fight is on for the helper or the target (#3771), else None.

    Helping someone in a fight is a fight ability. A helper already fighting declares the
    combat Rally. A helper outside the fight joins it and declares in one step; when either
    is refused she gets that refusal and nothing else changes.
    """
    from actions.definitions.combat_maneuvers import (  # noqa: PLC0415
        JOINED_FIGHT_MESSAGE,
        RALLY_DECLARED_MESSAGE,
    )
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.combat.services import declare_rally, join_and_declare_rally  # noqa: PLC0415

    sheet = actor.character_sheet
    ally_sheet = target.character_sheet
    helping, helped = rally_fight_contexts(actor, target)
    if helping is None and helped is None:
        return None
    if sheet is None:
        return ActionResult(success=False, message="You have no character to join with.")

    try:
        if helping is not None:
            ally = CombatParticipant.objects.filter(
                encounter=helping.participant.encounter, character_sheet=ally_sheet
            ).first()
            declare_rally(helping.participant, ally)
            return ActionResult(success=True, message=RALLY_DECLARED_MESSAGE)
        encounter = helped.participant.encounter
        if encounter.room_id is not None and encounter.room != actor.location:
            return ActionResult(success=False, message="There is no encounter to join here.")
        join_and_declare_rally(encounter, sheet, helped.participant)
    except ValueError as err:
        return ActionResult(success=False, message=str(err))
    return ActionResult(success=True, message=f"{JOINED_FIGHT_MESSAGE} {RALLY_DECLARED_MESSAGE}")


def _rally_spent_message(holds: Sequence[ConditionInstance], context: RoundContext | None) -> str:
    """The shared refusal for a Rally whose holds have each had their try: the cooldown left
    on the soonest, or the turn's limit when no clock holds it."""
    from world.conditions.services import (  # noqa: PLC0415
        attempt_refusal,
        rally_attempt_wait,
    )

    waits = [rally_attempt_wait(hold, context) for hold in holds]
    return attempt_refusal(RallyAction.name, waits).user_message


def _spend_rally_try(actor: ObjectDB, holds: Sequence[ConditionInstance]) -> str:
    """Take the helper's one Rally try, returning the refusal when there is none (#3771).

    A scene round gives each helper one Rally a round, kept as an ``is_rally`` declaration
    that costs no action. Otherwise each condition's own Rally limit applies, counted apart
    from the bearer's Break Free: once a minute. One Rally reaches every hold (#5347), so it
    is refused only when every hold has had its try, and it stamps them all. A fight never
    reaches here; the combat Rally takes the helper's social action instead.
    """
    from actions.round_context import get_active_round_context  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        rally_attempt_spent,
        stamp_rally_attempt,
    )
    from world.scenes.round_context import SceneRoundContext  # noqa: PLC0415

    sheet = actor.character_sheet
    context: RoundContext | None = None if sheet is None else get_active_round_context(sheet)
    if isinstance(context, SceneRoundContext):
        return _record_scene_rally(context, actor)
    if all(rally_attempt_spent(hold, context) for hold in holds):
        return _rally_spent_message(holds, context)
    for hold in holds:
        stamp_rally_attempt(hold)
    return ""


def _record_scene_rally(context: Any, actor: ObjectDB) -> str:
    """Write this scene round's Rally record for ``actor``, or refuse a second one."""
    from world.scenes.constants import SceneRoundParticipantStatus  # noqa: PLC0415
    from world.scenes.models import (  # noqa: PLC0415
        SceneActionDeclaration,
        SceneRoundParticipant,
    )

    scene_round = context.scene_round
    participant = SceneRoundParticipant.objects.get(
        scene_round=scene_round,
        character_sheet=actor.character_sheet,
        status=SceneRoundParticipantStatus.ACTIVE,
    )
    this_round = {
        "scene_round": scene_round,
        "round_number": scene_round.round_number,
        "participant": participant,
        "is_rally": True,
    }
    if SceneActionDeclaration.objects.filter(**this_round).exists():
        return spent_this_turn_refusal(RallyAction.name).user_message
    # Immediate, so it neither completes a strict round nor stands in for a declaration.
    SceneActionDeclaration.objects.create(**this_round, is_immediate=True)
    return ""


@dataclass
class RallyAction(Action):
    """Rally a friend: one action in a scene or a fight (#2706, #2015, #3771, #5353, #5354).

    In a fight it is declared for the round and takes only the helper's social action
    (#3771), rolled at resolution with the fight's extras
    (``world.combat.services.declarations.rally``); a Rally on a compelled ally also steadies
    her. When a fight is on for the target and not the helper, the helper joins it and
    declares in one step (#3771). Outside a fight it rolls at once. Both read one roll
    (``world.conditions.rally.rally_check``) and one set of outcome rows
    (``RallyOutcomeAward``); a landed Rally moves a place condition one level toward
    Fortified (#3771) and acts on any other hold by its row. A scene round allows one Rally a
    round per helper, and outside turns a hold can be rallied once a minute.

    Kwargs: ``target`` (the character from telnet, or a persona id from the web),
    ``target_persona_id``, ``condition_id`` (the condition to aim at), or
    ``ally_participant_id`` (the fight's web client), and ``resonance_id``, one of her
    resonances to kindle (a fight only).
    """

    # What ``combat rally <ally>[=<resonance>]`` types; the web sends the ids these read as
    # ``ally_participant_id`` and ``resonance_id``. Both are optional: a rally out of a fight
    # names its target as ``target``.
    inputs: ClassVar[dict[str, InputKind]] = {
        # The web persona menu sends the face as ``target_persona_id``, or as an integer
        # ``target`` (#5403).
        "person": Target(
            PersonSeen(not_self=True),
            optional=True,
            kwarg_for_web="target_persona_id",
            id_keys=("target",),
        ),
        "ally": Target(
            ActiveAlly(),
            optional=True,
            kwarg_for_web="ally_participant_id",
            wire=IdUnder("ally_participant_id"),
        ),
        "resonance": Record(
            AnyResonance(),
            optional=True,
            kwarg_for_web="resonance_id",
            wire=IdUnder("resonance_id"),
        ),
    }

    key: str = "rally"
    name: str = "Rally"
    icon: str = "megaphone"
    category: str = "condition"
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind | None = TargetKind.PERSONA
    action_category: ActionCategory | None = ActionCategory.SOCIAL

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.definitions.combat_maneuvers import (  # noqa: PLC0415
            _active_combat_participant,
            not_in_round_message,
        )
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        fighting = _active_combat_participant(
            actor, {RoundStatus.DECLARING, RoundStatus.RESOLVING, RoundStatus.BETWEEN_ROUNDS}
        )
        if fighting is not None and fighting.encounter.status != RoundStatus.DECLARING:
            return ActionResult(success=False, message=not_in_round_message(actor))
        if fighting is not None and kwargs.get("ally_participant_id") is not None:
            return _declare_rally_in_fight(fighting, kwargs)

        target, name = _rally_target(actor, kwargs)
        if target is None:
            return ActionResult(success=False, message=name)
        if fighting is not None:
            return _declare_rally_in_fight(fighting, {**kwargs, "target": target})
        # A helper outside the fight who rallies a fighter joins it (#3771).
        fight_result = _rally_in_a_fight(actor, target)
        if fight_result is not None:
            return fight_result
        return _rally_with_no_fight(actor, target, name, kwargs)


def _rally_with_no_fight(
    actor: ObjectDB, target: ObjectDB, name: str, kwargs: dict[str, Any]
) -> ActionResult:
    """A Rally with no fight on: the condition it names, else the worst hold on her."""
    from world.conditions.services import rally_target_instance  # noqa: PLC0415
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        reconcile_where_they_stand,
    )

    sheet = target.character_sheet
    if sheet is not None:
        reconcile_where_they_stand(sheet)

    condition_id = _rally_condition_id(kwargs.get("condition_id"))
    instance = None
    if condition_id is not None:
        instance = rally_target_instance(target, condition_id=condition_id)
        if instance is None:
            return ActionResult(success=False, message="They don't seem to be fighting that.")
    return _rally_out_of_fight(actor, target, name, instance)


def _declare_rally_in_fight(participant: Any, kwargs: dict[str, Any]) -> ActionResult:
    """A Rally in a fight is declared now, on the helper's social action, rolled at resolution."""
    from actions.definitions.combat_maneuvers import (  # noqa: PLC0415
        _NO_SUCH_ALLY_MSG,
        _NO_SUCH_RESONANCE_MSG,
        RALLY_DECLARED_MESSAGE,
        _resolve_ally,
        _resolve_resonance,
    )
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.combat.services import declare_rally  # noqa: PLC0415

    ally_id = kwargs.get("ally_participant_id")
    target = kwargs.get("target")
    if ally_id is None and target is not None:
        ally_id = (
            CombatParticipant.objects.filter(
                encounter=participant.encounter, character_sheet_id=target.pk
            )
            .values_list("pk", flat=True)
            .first()
        )
    if ally_id is None and target is None:
        return ActionResult(success=False, message="Rally requires an ally to inspire.")
    ally = _resolve_ally(participant, ally_id)
    if ally is None:
        return ActionResult(success=False, message=_NO_SUCH_ALLY_MSG)
    resonance_id = kwargs.get("resonance_id")
    resonance = _resolve_resonance(resonance_id)
    if resonance_id is not None and resonance is None:
        return ActionResult(success=False, message=_NO_SUCH_RESONANCE_MSG)
    try:
        declare_rally(participant, ally, resonance)
    except ValueError as err:
        return ActionResult(success=False, message=str(err))
    return ActionResult(success=True, message=RALLY_DECLARED_MESSAGE)


@transaction.atomic
def _rally_out_of_fight(
    actor: ObjectDB, target: ObjectDB, name: str, aimed: ConditionInstance | None = None
) -> ActionResult:
    """A Rally outside a fight rolls now and eases every hold on her (#5347).

    It rolls against the hold it names, else the worst. The one limit is the turn-aware try
    (``_spend_rally_try``): one a scene round, else once a minute per condition on
    ``ConditionInstance.last_rally_attempt_at``.
    """
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.conditions.rally import (  # noqa: PLC0415
        apply_rally_to_holds,
        rally_check,
        rally_outcome_name,
    )
    from world.conditions.services import struggle_situation  # noqa: PLC0415
    from world.conditions.struggle_outcomes import rally_outcome_for  # noqa: PLC0415

    check = rally_check(target, aimed=aimed)
    if check is None or check.hold is None:
        return ActionResult(success=False, message="They don't seem to be fighting anything.")
    from actions.round_context import get_active_round_context  # noqa: PLC0415
    from world.conditions.services import available_rally_holds  # noqa: PLC0415

    # The helper's own round decides the limit, as in ``_spend_rally_try``.
    helper_sheet = actor.character_sheet
    helper_round = None if helper_sheet is None else get_active_round_context(helper_sheet)
    available = available_rally_holds(check.holds, helper_round)
    if not available or (aimed and aimed not in available):
        spent_holds = (aimed,) if aimed else check.holds
        return ActionResult(success=False, message=_rally_spent_message(spent_holds, helper_round))
    refusal = _spend_rally_try(actor, available)
    if refusal:
        return ActionResult(success=False, message=refusal)
    # Her conditions, gear and vow perks reach the rally like any struggle roll (#5353).
    result = perform_check_with_modifiers(
        actor,
        check.check_type,
        target_difficulty=check.difficulty,
        situation_ctx=struggle_situation(actor, target=target),
    )
    row = rally_outcome_for(result.outcome, result.success_level)
    message = apply_rally_to_holds(
        actor,
        available,
        row,
        name=name,
        outcome_name=rally_outcome_name(result.outcome, result.success_level),
    )
    return ActionResult(success=row.lands, message=message)


rally = RallyAction()
