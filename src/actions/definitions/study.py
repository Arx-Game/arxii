"""Study: looking closely at a person or a thing to find what is hidden on it (#5423).

One act with one roll per scene against each face or thing (``world.forms.services.study``).
``StudyAction`` studies a person; ``StudyItemAction`` studies a thing. Identify, Sense Mood and
the condition-detection action became purposes of study:

- a general study (no ``purpose``) lists the category of each hidden thing found;
- ``identity`` asks who is under a mask (with an optional ``guess``);
- ``mood`` reads a declared mood (needs the Empathy specialization);
- ``threat`` reads how dangerous a person is next to the viewer: ``consider_opponent`` on a
  combat opponent, consider's own bands on the look's roll for anyone else;
- a finding's handle (the web), its number or a worn piece's name (telnet) reads that thing.

Study is a no-consent private reading (ADR-0024, "consent gates behavior, not benefit"), so
it dispatches through the registry, never the consent pipeline. An invasive study (identity,
a hidden condition, an enchantment someone wears) is an action aimed at the target: its intent
event names her, so staff triggers and wards can react. A benign study names nobody.

``technique_id`` casts a sight technique first, then studies: the "Cast {sight}" choice. Out of
a fight both happen now; in a fight the cast is declared for the round and the study is held
until the round resolves it, so both still take one round (owner ruling, PR #5508).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import READY_FOR_ROUND_LINE, ActionCategory, TargetKind
from actions.definitions.item_helpers import (
    emit_typed_item_intent,
    resolve_item_instance,
    resolve_typed_item,
)
from actions.definitions.item_shapes import LookedAtItem
from actions.definitions.perception import LOOK_NOT_VISIBLE_MESSAGE, look_target_visible
from actions.inputs.kinds import Flag, InputKind, Target, Text, Tool
from actions.inputs.shapes import KnownTechnique, PersonSeen, Shape
from actions.kwarg_parsing import id_kwarg, truthy_kwarg
from actions.prerequisites import CANNOT_SEE_MESSAGE, Prerequisite, resolve_actor_sheet
from actions.target_menu_types import MENU_TARGET_KEY
from actions.target_resolution import persona_answers_for, resolve_persona_pk_to_character
from actions.types import ActionResult, PersonInput, TargetFilters, TargetType
from world.forms.constants import StudyKind
from world.forms.studies_after_cast import StudyAfterCast
from world.items.models import ItemInstance

if TYPE_CHECKING:
    from actions.types import ActionContext


#: The purposes of a study that are aimed at the target: her intent event names her.
_BENIGN_PURPOSES = frozenset({"", StudyKind.MOOD, StudyKind.THREAT})


def _study_target(kwargs: dict[str, Any]) -> ObjectDB | None:
    """The person studied: a resolved character (telnet), or a persona pk the web sends as
    ``target`` or ``target_persona_id``."""
    target = kwargs.get("target")
    if isinstance(target, PersonInput):
        return target.character
    if isinstance(target, ObjectDB):
        return target
    if target is not None:
        return resolve_persona_pk_to_character(target)
    return resolve_persona_pk_to_character(kwargs.get("target_persona_id"))


def _purpose(kwargs: dict[str, Any]) -> str:
    """What the study asks for; an opponent named for its threat is that question."""
    if kwargs.get("opponent") is not None:
        return str(StudyKind.THREAT)
    return str(kwargs.get("purpose") or "").strip()


def _unseen(actor: ObjectDB, target: ObjectDB, kwargs: dict[str, Any]) -> bool:
    """The look's own visibility rule: an unseen face reads like one that is not here."""
    if isinstance(kwargs.get("target"), PersonInput):
        # ``bind_inputs`` found them among the people the actor sees.
        return False
    by_persona = not isinstance(kwargs.get("target"), ObjectDB)
    if not look_target_visible(actor, target):
        return True
    persona_id = kwargs.get("target_persona_id") or kwargs.get("target")
    return by_persona and not persona_answers_for(actor, persona_id)


@dataclass(frozen=True)
class FightOpponent(Shape):
    """An opponent in the fight in the actor's room that the actor is a participant in.

    Typed as the opponent's name (``study <opponent> for threat``), sent on the web as
    ``opponent_id``. The value is the ``CombatOpponent`` row.
    """

    web_suffix: ClassVar[str] = "id"

    def _fighting(self, actor: ObjectDB) -> list[Any]:
        from world.combat.models import CombatEncounter, CombatOpponent  # noqa: PLC0415

        room = actor.location
        sheet = resolve_actor_sheet(actor)
        if room is None or sheet is None:
            return []
        encounter = (
            CombatEncounter.objects.filter(room=room, participants__character_sheet=sheet)
            .exclude(status="completed")
            .order_by("-created_at")
            .first()
        )
        if encounter is None:
            return []
        return list(CombatOpponent.objects.filter(encounter=encounter))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return any(row == value for row in self._fighting(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        wanted = text.strip().lower()
        return [row for row in self._fighting(actor) if row.name.lower() == wanted]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._fighting(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object) -> object | None:
        from world.combat.models import CombatOpponent  # noqa: PLC0415

        opponent_id = id_kwarg(raw_id)
        return (
            None if opponent_id is None else CombatOpponent.objects.filter(pk=opponent_id).first()
        )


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
            OWN_FACE_LINE,
            can_read_mood,
        )

        kwargs = (context or {}).get("kwargs", {})
        purpose = _purpose(kwargs)
        if purpose == StudyKind.THREAT and _fight_opponent(actor, kwargs) is not None:
            return True, ""
        found = _study_target(kwargs)
        if found is None:
            # The face clicked has left: the look's own refusal.
            return False, LOOK_NOT_VISIBLE_MESSAGE
        if found == actor:
            # Her own face is her own; there is nothing of herself to study.
            return (
                False,
                OWN_FACE_LINE if purpose == StudyKind.IDENTITY else LOOK_NOT_VISIBLE_MESSAGE,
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


@dataclass(frozen=True)
class _Deferred:
    """A "Cast {sight}" declared for a fight's round: the study is held until it resolves."""

    technique_id: int


def _cast_first(actor: ObjectDB, kwargs: dict[str, Any]) -> ActionResult | _Deferred | None:
    """Cast the sight technique a "Cast {sight}" names; None when there is none to cast.

    The cast goes the way every cast goes (the scene-adaptive dispatch). In a fight it is
    declared for the round, and the caller holds the study until the round resolves the cast.
    A refused cast, or one waiting on the player to accept its Soulfray, is the answer.
    """
    sight = kwargs.get("sight")
    technique_id = sight.pk if sight is not None else id_kwarg(kwargs.get("technique_id"))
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
        return _Deferred(technique_id=technique_id)
    detail = dispatched.detail
    if isinstance(detail, ActionResult):
        return detail
    return ActionResult(success=False, message=CANNOT_SEE_MESSAGE)


def _hold_for_round(actor: ObjectDB, viewer_pk: int, study: StudyAfterCast) -> ActionResult:
    """Hold a study for the sight its round will resolve, and confirm the readied action."""
    actor.location.studies_after_cast.hold(viewer_pk, study)
    return ActionResult(success=True, message=READY_FOR_ROUND_LINE)


def _with_cast(cast: ActionResult | None, result: ActionResult) -> ActionResult:
    """The study's answer after the cast's own line."""
    if cast is None or not cast.message:
        return result
    data = dict(result.data or {})
    data["sight_applied"] = bool((cast.data or {}).get("sight_applied"))
    return ActionResult(
        success=result.success, message=f"{cast.message}\n{result.message}", data=data
    )


def _fight_opponent(actor: ObjectDB, kwargs: dict[str, Any]) -> tuple[Any, Any] | None:
    """(participant, opponent) when ``opponent_id`` names an opponent the actor fights."""
    from world.combat.models import CombatOpponent, CombatParticipant  # noqa: PLC0415

    bound = kwargs.get("opponent")
    opponent_id = bound.pk if bound is not None else kwargs.get("opponent_id")
    if opponent_id is None:
        return None
    sheet = resolve_actor_sheet(actor)
    opponent = CombatOpponent.objects.filter(pk=opponent_id).first()
    if sheet is None or opponent is None:
        return None
    participant = CombatParticipant.objects.filter(
        encounter_id=opponent.encounter_id, character_sheet=sheet
    ).first()
    return (participant, opponent) if participant is not None else None


def _threat(actor: ObjectDB, kwargs: dict[str, Any]) -> ActionResult | None:
    """A combat opponent's threat, read by ``consider_opponent`` (#2716), unchanged; None
    when ``opponent_id`` names no opponent the actor fights, so a person is studied."""
    from world.combat.consider import consider_opponent  # noqa: PLC0415

    pair = _fight_opponent(actor, kwargs)
    if pair is None:
        return None
    participant, opponent = pair
    return ActionResult(success=True, message=consider_opponent(participant, opponent).prose)


@dataclass
class StudyAction(Action):
    """Study a person for what is hidden on her, or ask a named question (#5423)."""

    # The web persona menu sends the face as an integer ``target``.
    persona_target_kwargs: ClassVar[frozenset[str]] = Action.persona_target_kwargs | {"target"}
    # A person by name or face, or an opponent of the fight for its threat. ``purpose`` is a
    # named question, or the number, handle or worn piece of a finding. A sight is cast first.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen(), optional=True),
        "opponent": Target(FightOpponent(), optional=True, kwarg_for_web="opponent_id"),
        "sight": Tool(KnownTechnique(sight_only=True), optional=True, kwarg_for_web="technique_id"),
        "purpose": Text(optional=True),
        "discreet": Flag(),
        "tell": Flag(),
    }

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
            in_fight = _threat(actor, kwargs)
            if in_fight is not None:
                return in_fight
        found = _study_target(kwargs)
        viewer = resolve_actor_sheet(actor)
        sheet = resolve_actor_sheet(found) if found is not None else None
        if viewer is None or sheet is None:
            return ActionResult(success=False, message=LOOK_NOT_VISIBLE_MESSAGE)
        guess = str(kwargs.get("guess") or "").strip() or None
        discreet = truthy_kwarg(kwargs.get("discreet"))
        tell = truthy_kwarg(kwargs.get("tell"))
        cast = _cast_first(actor, kwargs)
        if isinstance(cast, _Deferred):
            study = StudyAfterCast(
                technique_id=cast.technique_id,
                purpose=purpose,
                target_pk=found.pk,
                guess=guess,
                discreet=discreet,
                tell=tell,
            )
            return _hold_for_round(actor, viewer.pk, study)
        if cast is not None and not cast.success:
            return cast
        outcome = study_person(
            viewer, sheet, purpose=purpose, guess=guess, discreet=discreet, tell=tell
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


def _study_item_target(actor: ObjectDB, kwargs: dict[str, Any]) -> ItemInstance | None:
    """The thing studied: a typed menu target (the web), or a resolved object or item
    (telnet)."""
    item = kwargs.get("item")
    if isinstance(item, ItemInstance):
        return item
    if MENU_TARGET_KEY in kwargs:
        resolved = resolve_typed_item(actor, kwargs)
        return resolved.item if resolved is not None else None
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
            return False, CANNOT_SEE_MESSAGE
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

    # A worn piece by its wearer, or any item in reach; the web names it by the item menu's
    # typed wire.
    inputs: ClassVar[dict[str, InputKind]] = {
        "owner": Target(PersonSeen(), optional=True),
        "item": Target(LookedAtItem("owner", loose=True), kwarg_for_web=MENU_TARGET_KEY),
        "purpose": Text(optional=True),
        "discreet": Flag(),
    }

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
            return ActionResult(success=False, message=CANNOT_SEE_MESSAGE)
        purpose = _purpose(kwargs)
        discreet = truthy_kwarg(kwargs.get("discreet"))
        cast = _cast_first(actor, kwargs)
        if isinstance(cast, _Deferred):
            study = StudyAfterCast(
                technique_id=cast.technique_id, purpose=purpose, item_pk=item.pk, discreet=discreet
            )
            return _hold_for_round(actor, viewer.pk, study)
        if cast is not None and not cast.success:
            return cast
        outcome = study_item(viewer, item, purpose=purpose, discreet=discreet)
        return _with_cast(cast, ActionResult(success=outcome.success, message=outcome.message))
