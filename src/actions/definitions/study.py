"""Study: looking closely at a person or a thing to find what is hidden on it (#5423).

One act with one roll per scene against each face or thing (``world.forms.services.study``).
``StudyAction`` studies a person; ``StudyItemAction`` studies a thing. Identify, Sense Mood and
the condition-detection action became purposes of study:

- a general study (no ``purpose``) lists the category of each hidden thing found;
- ``identity`` asks who is under a mask (with an optional ``guess``);
- ``mood`` reads a declared mood (needs the Empathy specialization);
- ``threat`` reads a combat opponent (``consider_opponent``, unchanged);
- a finding's handle (the web), its number or a worn piece's name (telnet) reads that thing.

Study is a no-consent private reading (ADR-0024, "consent gates behavior, not benefit"), so
it dispatches through the registry, never the consent pipeline. An invasive study (identity,
a hidden condition, an enchantment someone wears) is an action aimed at the target: its intent
event names her, so staff triggers and wards can react. A benign study names nobody.

``technique_id`` casts a sight technique first, then studies: the "Study with" choice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory, TargetKind
from actions.definitions.item_helpers import (
    emit_typed_item_intent,
    resolve_item_instance,
    resolve_typed_item,
)
from actions.definitions.perception import LOOK_NOT_VISIBLE_MESSAGE, look_target_visible
from actions.kwarg_parsing import truthy_kwarg
from actions.prerequisites import Prerequisite, resolve_actor_sheet
from actions.target_menu_types import MENU_TARGET_KEY
from actions.target_resolution import persona_answers_for, resolve_persona_pk_to_character
from actions.types import ActionResult, TargetFilters, TargetType
from world.forms.constants import StudyKind

if TYPE_CHECKING:
    from actions.types import ActionContext
    from world.items.models import ItemInstance

STUDY_WHOM_MESSAGE = "Study whom? Use: study <name> [for <thing>] [with <technique>]"
STUDY_WHAT_MESSAGE = "That isn't available to study."
_NOT_IN_A_FIGHT_MESSAGE = "There is no fight here to read a threat in."
#: A "Study with" cast declared for a fight's round: the study waits for the sight.
SIGHT_WITH_THE_ROUND_LINE = "The sight is cast with the round. Study once it takes hold."

#: The purposes of a study that are aimed at the target: her intent event names her.
_BENIGN_PURPOSES = frozenset({"", StudyKind.MOOD, StudyKind.THREAT})


def _study_target(kwargs: dict[str, Any]) -> ObjectDB | None:
    """The person studied: a resolved character (telnet), or a persona pk the web sends as
    ``target`` or ``target_persona_id``."""
    target = kwargs.get("target")
    if isinstance(target, ObjectDB):
        return target
    if target is not None:
        return resolve_persona_pk_to_character(target)
    return resolve_persona_pk_to_character(kwargs.get("target_persona_id"))


def _purpose(kwargs: dict[str, Any]) -> str:
    return str(kwargs.get("purpose") or "").strip()


def _unseen(actor: ObjectDB, target: ObjectDB, kwargs: dict[str, Any]) -> bool:
    """The look's own visibility rule: an unseen face reads like one that is not here."""
    by_persona = not isinstance(kwargs.get("target"), ObjectDB)
    if not look_target_visible(actor, target):
        return True
    persona_id = kwargs.get("target_persona_id") or kwargs.get("target")
    return by_persona and not persona_answers_for(actor, persona_id)


@dataclass
class StudyTargetPrerequisite(Prerequisite):
    """The person must be someone the actor sees here, with a sheet; a named question must
    be one she can ask (a mask to see through, the Empathy to read a mood)."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        del target
        from world.forms.services.identification import is_masked_from  # noqa: PLC0415
        from world.forms.services.study import (  # noqa: PLC0415
            NO_EMPATHY_LINE,
            NO_MASK_LINE,
            can_read_mood,
        )

        kwargs = (context or {}).get("kwargs", {})
        purpose = _purpose(kwargs)
        if purpose == StudyKind.THREAT:
            return True, ""
        found = _study_target(kwargs)
        if found is None:
            return False, STUDY_WHOM_MESSAGE
        if found == actor:
            # Her own face is her own; there is nothing of herself to study.
            return (
                False,
                NO_MASK_LINE if purpose == StudyKind.IDENTITY else LOOK_NOT_VISIBLE_MESSAGE,
            )
        if _unseen(actor, found, kwargs):
            return False, LOOK_NOT_VISIBLE_MESSAGE
        viewer = resolve_actor_sheet(actor)
        sheet = resolve_actor_sheet(found)
        if viewer is None or sheet is None:
            return False, LOOK_NOT_VISIBLE_MESSAGE
        if purpose == StudyKind.IDENTITY and not is_masked_from(viewer, sheet):
            return False, NO_MASK_LINE
        if purpose == StudyKind.MOOD and not can_read_mood(viewer):
            return False, NO_EMPATHY_LINE
        return True, ""


def _cast_first(actor: ObjectDB, kwargs: dict[str, Any]) -> ActionResult | None:
    """Cast the sight technique a "Study with" names; None when there is none to cast.

    The cast goes the way every cast goes (the scene-adaptive dispatch), so in a fight it is
    declared for the round and the study waits for it. A refused cast, or one waiting on the
    player to accept its Soulfray, is the answer: the study waits for the cast.
    """
    from actions.kwarg_parsing import id_kwarg  # noqa: PLC0415

    technique_id = id_kwarg(kwargs.get("technique_id"))
    if technique_id is None:
        return None
    from actions.constants import ActionBackend  # noqa: PLC0415
    from actions.player_interface import dispatch_player_action  # noqa: PLC0415
    from actions.types import ActionRef  # noqa: PLC0415

    dispatched = dispatch_player_action(
        actor,
        ActionRef(backend=ActionBackend.SCENE_ADAPTIVE, registry_key="cast_technique"),
        {
            "technique_id": technique_id,
            "confirm_soulfray_risk": truthy_kwarg(kwargs.get("confirm_soulfray_risk")),
        },
    )
    if dispatched.deferred:
        return ActionResult(success=False, message=SIGHT_WITH_THE_ROUND_LINE)
    detail = dispatched.detail
    if isinstance(detail, ActionResult):
        return detail
    return ActionResult(success=False, message=SIGHT_WITH_THE_ROUND_LINE)


def _with_cast(cast: ActionResult | None, result: ActionResult) -> ActionResult:
    """The study's answer after the cast's own line."""
    if cast is None or not cast.message:
        return result
    data = dict(result.data or {})
    data["sight_applied"] = bool((cast.data or {}).get("sight_applied"))
    return ActionResult(
        success=result.success, message=f"{cast.message}\n{result.message}", data=data
    )


def _threat(actor: ObjectDB, kwargs: dict[str, Any]) -> ActionResult:
    """A combat opponent's threat, read by ``consider_opponent`` (#2716), unchanged."""
    from world.combat.consider import consider_opponent  # noqa: PLC0415
    from world.combat.models import CombatOpponent, CombatParticipant  # noqa: PLC0415

    sheet = resolve_actor_sheet(actor)
    opponent = CombatOpponent.objects.filter(pk=kwargs.get("opponent_id")).first()
    if sheet is None or opponent is None:
        return ActionResult(success=False, message=_NOT_IN_A_FIGHT_MESSAGE)
    participant = CombatParticipant.objects.filter(
        encounter_id=opponent.encounter_id, character_sheet=sheet
    ).first()
    if participant is None:
        return ActionResult(success=False, message=_NOT_IN_A_FIGHT_MESSAGE)
    return ActionResult(success=True, message=consider_opponent(participant, opponent).prose)


@dataclass
class StudyAction(Action):
    """Study a person for what is hidden on her, or ask a named question (#5423)."""

    # The web persona menu sends the face as an integer ``target``.
    persona_target_kwargs: ClassVar[frozenset[str]] = Action.persona_target_kwargs | {"target"}

    key: str = "study"
    name: str = "Study"
    icon: str = "eye"
    category: str = "perception"
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind | None = TargetKind.PERSONA
    target_filters: TargetFilters | None = field(
        default_factory=lambda: TargetFilters(in_same_scene=True, exclude_self=True)
    )
    action_category: ActionCategory | None = ActionCategory.MENTAL
    costs_turn: bool = True

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StudyTargetPrerequisite()]

    def _emit_intent(self, context: ActionContext, actor: ObjectDB | None) -> ActionResult | None:
        """An invasive study is aimed at the target; a benign one names nobody (#5423)."""
        if _purpose(context.kwargs) in _BENIGN_PURPOSES:
            saved = context.kwargs.get("target")
            context.kwargs["target"] = None
            try:
                return super()._emit_intent(context, actor)
            finally:
                context.kwargs["target"] = saved
        found = _study_target(context.kwargs)
        if found is not None:
            saved = context.kwargs.get("target")
            context.kwargs["target"] = found
            try:
                return super()._emit_intent(context, actor)
            finally:
                context.kwargs["target"] = saved
        return super()._emit_intent(context, actor)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.forms.services.study import study_person  # noqa: PLC0415

        purpose = _purpose(kwargs)
        if purpose == StudyKind.THREAT:
            return _threat(actor, kwargs)
        found = _study_target(kwargs)
        viewer = resolve_actor_sheet(actor)
        sheet = resolve_actor_sheet(found) if found is not None else None
        if viewer is None or sheet is None:
            return ActionResult(success=False, message=STUDY_WHOM_MESSAGE)
        cast = _cast_first(actor, kwargs)
        if cast is not None and not cast.success:
            return cast
        if purpose == StudyKind.IDENTITY:
            _log_identity_study(actor)
        guess = str(kwargs.get("guess") or "").strip() or None
        outcome = study_person(
            viewer,
            sheet,
            purpose=purpose,
            guess=guess,
            discreet=truthy_kwarg(kwargs.get("discreet")),
            tell=truthy_kwarg(kwargs.get("tell")),
        )
        data = {
            "findings": [
                {"kind": line.kind, "handle": line.handle, "text": line.text}
                for line in outcome.findings
            ]
        }
        return _with_cast(
            cast, ActionResult(success=outcome.success, message=outcome.message, data=data)
        )


def _log_identity_study(actor: ObjectDB) -> None:
    """An identity study is a scene action with normal Interaction visibility (#1107): the
    room's record says someone studied someone, never whom or what came of it."""
    from world.scenes.interaction_services import (  # noqa: PLC0415
        create_action_interaction_core,
        get_active_scene,
    )
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = resolve_actor_sheet(actor)
    scene = get_active_scene(actor.location)
    if sheet is None or scene is None:
        return
    try:
        persona = active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return
    create_action_interaction_core(
        persona=persona,
        scene=scene,
        summary_label="studies someone closely, trying to place who they really are.",
    )


def _study_item_target(actor: ObjectDB, kwargs: dict[str, Any]) -> ItemInstance | None:
    """The thing studied: a typed menu target (the web), or a resolved object or item
    (telnet)."""
    if MENU_TARGET_KEY in kwargs:
        resolved = resolve_typed_item(actor, kwargs)
        return resolved.item if resolved is not None else None
    item = kwargs.get("item")
    if item is not None:
        return resolve_item_instance(item)
    return resolve_item_instance(kwargs.get("target"))


@dataclass
class _StudyItemPrerequisite(Prerequisite):
    """The thing must be one the actor can see now."""

    def is_met(self, actor, target=None, context=None):
        del target
        kwargs = (context or {}).get("kwargs", {})
        if _study_item_target(actor, kwargs) is None:
            return False, STUDY_WHAT_MESSAGE
        return True, ""


@dataclass
class StudyItemAction(Action):
    """Study a thing for its credits and its enchantments (#5423)."""

    key: str = "study_item"
    name: str = "Study"
    icon: str = "eye"
    category: str = "perception"
    target_type: TargetType = TargetType.SINGLE
    action_category: ActionCategory | None = ActionCategory.MENTAL
    costs_turn: bool = True

    objectdb_target_kwargs: ClassVar[frozenset[str]] = frozenset({"target"})

    def get_prerequisites(self) -> list[Prerequisite]:
        return [*super().get_prerequisites(), _StudyItemPrerequisite()]

    def _emit_intent(self, context: ActionContext, actor: ObjectDB | None) -> ActionResult | None:
        return emit_typed_item_intent(context, actor, super()._emit_intent)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.forms.services.study import study_item  # noqa: PLC0415

        item = _study_item_target(actor, kwargs)
        viewer = resolve_actor_sheet(actor)
        if item is None or viewer is None:
            return ActionResult(success=False, message=STUDY_WHAT_MESSAGE)
        cast = _cast_first(actor, kwargs)
        if cast is not None and not cast.success:
            return cast
        outcome = study_item(
            viewer, item, purpose=_purpose(kwargs), discreet=truthy_kwarg(kwargs.get("discreet"))
        )
        return _with_cast(cast, ActionResult(success=outcome.success, message=outcome.message))
