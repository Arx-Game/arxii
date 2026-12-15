"""Standoff actions on the shared dispatch seam (#4145).

Read, press, name terms, fight and share an angle are registry ``Action`` verbs. Telnet
(``CmdStandoff``) and the web reach them through ``dispatch_player_action``; each
``execute()`` resolves the actor's participant in a standoff, scopes the group to that
encounter and calls the ``world.standoffs.services.verbs`` service. No game logic lives here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.combat_maneuvers import _sheet
from actions.definitions.maneuver_inputs import soulfray_wire
from actions.definitions.standoff_inputs import (
    ANGLE_OF_GROUP,
    APPROACH,
    CASTABLE_TECHNIQUE,
    DRIVE,
    FOCUS_OF_GROUP,
    GROUP_HERE,
    TERMS,
    focus_wire,
)
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from actions.inputs.kinds import Choice, Flag, IdUnder, InputKind, Number, Record, Tool
from actions.types import ActionContext, ActionResult, TargetType
from world.combat.constants import CauseKind
from world.standoffs.constants import (
    FIGHT_BEGINS_MESSAGE,
    SUCCESS_LEVEL_WORDS,
    DriveStrength,
    ProfileChange,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.combat.models import CombatParticipant
    from world.standoffs.models import (
        CharacterStandoffProfile,
        StandoffApproach,
        StandoffGroup,
        StandoffTerms,
    )
    from world.standoffs.types import StandoffActionResult

NO_DISPLAY_MESSAGE = "There is no display of power available here."
NO_PROFILE_MESSAGE = "Only a character has a standoff profile."
_NO_SUCH_GROUP_MSG = "No such group in this standoff."


def _standoff_participant(actor: ObjectDB) -> CombatParticipant | None:
    """The actor's ACTIVE participant in an encounter that is in its standoff, newest first."""
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.standoffs.services.state import is_in_standoff  # noqa: PLC0415

    sheet = _sheet(actor)
    if sheet is None:
        return None
    candidates = (
        CombatParticipant.objects.filter(character_sheet=sheet, status=ParticipantStatus.ACTIVE)
        .select_related("encounter")
        .order_by("-encounter__created_at")
    )
    return next((p for p in candidates if is_in_standoff(p.encounter)), None)


def _resolve_group(participant: CombatParticipant, group_id: int | None) -> StandoffGroup | None:
    """Resolve a group pk, scoped to the participant's encounter."""
    if group_id is None:
        return None
    from world.standoffs.models import StandoffGroup  # noqa: PLC0415

    return StandoffGroup.objects.filter(pk=group_id, encounter=participant.encounter).first()


def _to_result(outcome: StandoffActionResult) -> ActionResult:
    """The actor's message; a verb that set the creatures on them says so."""
    message = outcome.message
    if outcome.fight_started and message != FIGHT_BEGINS_MESSAGE:
        message = f"{message} They attack!"
    data: dict[str, Any] = {}
    warning = outcome.soulfray_warning
    if warning is not None:
        # The web picker shows this and re-sends the press with confirm_soulfray_risk.
        data["soulfray_warning"] = {
            "stage_name": warning.stage_name,
            "stage_description": warning.stage_description,
            "has_death_risk": warning.has_death_risk,
            "loss_risk": warning.loss_risk,
            "loss_risk_line": warning.loss_risk_line,
        }
    return ActionResult(success=outcome.success, message=message, data=data)


def _announce(participant: CombatParticipant, line: str, outcome: StandoffActionResult) -> None:
    """Tell the room what the verb was, once it actually happened (not when it was refused).

    The line names the actor, the verb, the group and a plain outcome word, and nothing the
    verb learned or any hidden profile detail: reveals travel only in the reader's own
    message and the party payload.
    """
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        combat_roll_recorder,
    )

    if not outcome.success and outcome.success_level is None:
        return
    # The verb's roll is recorded against the room's line, and telnet is told it ahead of
    # the line.
    roll = outcome.check_result
    broadcast_action_outcome(
        encounter=participant.encounter,
        narration=line,
        on_created=(
            None
            if roll is None
            else combat_roll_recorder(
                participant.character_sheet,
                roll,
                breakdown=outcome.check_breakdown,
                tell_in=participant.encounter.room,
            )
        ),
    )
    if outcome.morale_line:
        broadcast_action_outcome(
            encounter=participant.encounter,
            narration=outcome.morale_line,
        )
    if outcome.credit_line:
        broadcast_action_outcome(
            encounter=participant.encounter,
            narration=outcome.credit_line,
        )
    for cause_line in outcome.cause_lines:
        broadcast_action_outcome(
            encounter=participant.encounter,
            narration=cause_line,
        )


def _reaction_or_plain(
    participant: CombatParticipant,
    group: StandoffGroup,
    parent: StandoffApproach | StandoffTerms,
    outcome: StandoffActionResult,
    plain: str,
) -> str:
    """The authored reaction line for this roll, or the plain line when none applies."""
    from world.standoffs.services.reactions import reaction_text  # noqa: PLC0415

    if outcome.success_level is None:
        return plain
    authored = reaction_text(
        parent,
        creature_template_id=group.creature_template_id,
        group_name=group.name,
        actor_name=_actor_label(participant),
        success_level=outcome.success_level,
    )
    return authored or plain


def _actor_label(participant: CombatParticipant) -> str:
    """The name the actor is presenting under, never the character's true key."""
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    return active_persona_for_sheet(participant.character_sheet).name


def _outcome_word(outcome: StandoffActionResult) -> str:
    """The same five-tier word the actor's own message opens with, in lower case."""
    if outcome.success_level is None:
        return "success" if outcome.success else "failure"
    return SUCCESS_LEVEL_WORDS[max(-2, min(2, outcome.success_level))].lower()


def _read_result(
    outcome: StandoffActionResult, group: StandoffGroup, participant: CombatParticipant
) -> ActionResult:
    """A read's message carries what the reader learned, as they may know it."""
    from world.standoffs.services.describe import describe_reveals  # noqa: PLC0415

    lines = describe_reveals(group, outcome.revealed, participant.character_sheet)
    if outcome.fight_started:
        lines.append("They attack!")
    return ActionResult(success=outcome.success, message="\n".join([outcome.message, *lines]))


@dataclass
class StandoffReadAction(Action):
    """Read a group of opponents for what drives them (wraps ``standoff_read``)."""

    key: str = "standoff_read"
    name: str = "Read"
    icon: str = "eye"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "group": Record(GROUP_HERE, kwarg_for_web="group_id", wire=IdUnder("group_id")),
        "focus": Record(FOCUS_OF_GROUP, optional=True, wire=focus_wire),
    }

    def execute(  # noqa: PLR0913 - the focus kwargs are the read verb's whole payload
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        group_id: int | None = None,
        focus_kind: str | None = None,
        focus_faction_rule_id: int | None = None,
        focus_property_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.standoffs.services.verbs import standoff_read  # noqa: PLC0415

        participant = _standoff_participant(actor)
        if participant is None:
            return cannot_now(RefusalReason.NO_STANDOFF)
        group = _resolve_group(participant, group_id)
        if group is None:
            return ActionResult(success=False, message=_NO_SUCH_GROUP_MSG)
        outcome = standoff_read(
            participant,
            group,
            focus_kind=focus_kind,
            focus_faction_rule_id=focus_faction_rule_id,
            focus_property_id=focus_property_id,
        )
        _announce(
            participant,
            f"{_actor_label(participant)} reads {group.referent}: {_outcome_word(outcome)}.",
            outcome,
        )
        return _read_result(outcome, group, participant)


@dataclass
class StandoffPressAction(Action):
    """Press a group with a social approach (wraps ``standoff_press``)."""

    key: str = "standoff_press"
    name: str = "Press"
    icon: str = "hand"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "group": Record(GROUP_HERE, kwarg_for_web="group_id", wire=IdUnder("group_id")),
        "approach": Record(
            APPROACH, optional=True, kwarg_for_web="approach_id", wire=IdUnder("approach_id")
        ),
        "technique": Tool(
            CASTABLE_TECHNIQUE,
            optional=True,
            kwarg_for_web="technique_id",
            wire=IdUnder("technique_id"),
        ),
        "soulfray": Flag(wire=soulfray_wire),
    }

    def execute(  # noqa: PLR0913 - the press kwargs are the verb's whole payload
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        group_id: int | None = None,
        approach_id: int | None = None,
        technique_id: int | None = None,
        confirm_soulfray_risk: bool = False,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.models import Technique  # noqa: PLC0415
        from world.magic.services.place_conditions import tell_place_resists  # noqa: PLC0415
        from world.standoffs.models import StandoffApproach  # noqa: PLC0415
        from world.standoffs.services.verbs import standoff_press  # noqa: PLC0415

        participant = _standoff_participant(actor)
        if participant is None:
            return cannot_now(RefusalReason.NO_STANDOFF)
        group = _resolve_group(participant, group_id)
        if group is None:
            return ActionResult(success=False, message=_NO_SUCH_GROUP_MSG)
        if approach_id is None and technique_id is not None:
            # A display of power: the approach that casts a technique.
            approach = StandoffApproach.objects.filter(casts_technique=True).order_by("pk").first()
            if approach is None:
                return ActionResult(success=False, message=NO_DISPLAY_MESSAGE)
        else:
            approach = StandoffApproach.objects.filter(pk=approach_id).first()
        if approach is None:
            return ActionResult(success=False, message="No such approach.")
        technique = (
            None if technique_id is None else Technique.objects.filter(pk=technique_id).first()
        )
        if technique_id is not None and technique is None:
            return ActionResult(success=False, message="No such technique.")
        outcome = standoff_press(
            participant, group, approach, technique, confirm_soulfray_risk=confirm_soulfray_risk
        )
        plain = (
            f"{_actor_label(participant)} presses {group.referent} "
            f"with {approach.name}: {_outcome_word(outcome)}."
        )
        _announce(
            participant, _reaction_or_plain(participant, group, approach, outcome, plain), outcome
        )
        # #3771: what a place did to a display's cast reads after the room line.
        tell_place_resists(actor, outcome.place_resists)
        return _to_result(outcome)


@dataclass
class StandoffTermsAction(Action):
    """Name terms to a group (wraps ``standoff_terms``)."""

    key: str = "standoff_terms"
    name: str = "Name terms"
    icon: str = "handshake"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "group": Record(GROUP_HERE, kwarg_for_web="group_id", wire=IdUnder("group_id")),
        "terms": Record(TERMS, kwarg_for_web="terms_id", wire=IdUnder("terms_id")),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        group_id: int | None = None,
        terms_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.standoffs.models import StandoffTerms  # noqa: PLC0415
        from world.standoffs.services.verbs import standoff_terms  # noqa: PLC0415

        participant = _standoff_participant(actor)
        if participant is None:
            return cannot_now(RefusalReason.NO_STANDOFF)
        group = _resolve_group(participant, group_id)
        if group is None:
            return ActionResult(success=False, message=_NO_SUCH_GROUP_MSG)
        terms = StandoffTerms.objects.filter(pk=terms_id).first()
        if terms is None:
            return ActionResult(success=False, message="No such terms.")
        announced: list[bool] = []

        def announce(outcome: StandoffActionResult) -> None:
            plain = (
                f"{_actor_label(participant)} names {terms.name} to "
                f"{group.referent}: {_outcome_word(outcome)}."
            )
            _announce(
                participant,
                _reaction_or_plain(participant, group, terms, outcome, plain),
                outcome,
            )
            announced.append(True)

        # Terms that settle the last group announce themselves before the standoff's ending
        # writes its rows; every other result is announced here.
        outcome = standoff_terms(participant, group, terms, announce=announce)
        if not announced:
            announce(outcome)
        return _to_result(outcome)


@dataclass
class StandoffFightAction(Action):
    """Break the standoff and begin the fight (wraps ``standoff_fight``)."""

    key: str = "standoff_fight"
    name: str = "Fight"
    icon: str = "swords"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.standoffs.services.verbs import standoff_fight  # noqa: PLC0415

        participant = _standoff_participant(actor)
        if participant is None:
            return cannot_now(RefusalReason.NO_STANDOFF)
        outcome = standoff_fight(participant, participant.encounter)
        _announce(participant, f"{_actor_label(participant)} breaks the standoff.", outcome)
        return _to_result(outcome)


@dataclass
class StandoffShareAngleAction(Action):
    """Share what your character feels about a group (wraps ``standoff_share_angle``)."""

    key: str = "standoff_share_angle"
    name: str = "Share an angle"
    icon: str = "sparkles"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "group": Record(GROUP_HERE, kwarg_for_web="group_id", wire=IdUnder("group_id")),
        "angle": Record(
            ANGLE_OF_GROUP, kwarg_for_web="faction_rule_id", wire=IdUnder("faction_rule_id")
        ),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        group_id: int | None = None,
        faction_rule_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.standoffs.models import FactionRule  # noqa: PLC0415
        from world.standoffs.services.verbs import standoff_share_angle  # noqa: PLC0415

        participant = _standoff_participant(actor)
        if participant is None:
            return cannot_now(RefusalReason.NO_STANDOFF)
        group = _resolve_group(participant, group_id)
        if group is None:
            return ActionResult(success=False, message=_NO_SUCH_GROUP_MSG)
        # Any rule the group carries may be shared, inherited ones included (#4361); the
        # verb checks that it applies to the actor.
        rule = FactionRule.objects.filter(pk=faction_rule_id).first()
        if rule is None:
            return ActionResult(success=False, message="That does not apply to you.")
        outcome = standoff_share_angle(participant, group, rule)
        _announce(
            participant,
            f"{_actor_label(participant)} shares what they feel about {group.referent}.",
            outcome,
        )
        return _to_result(outcome)


@dataclass
class StandoffProfileAction(Action):
    """Change your own character's standoff profile (wraps ``apply_profile_change``, #4441).

    Opt in or out of being read and pressed, set the cause, set or drop a drive. Refused
    while the character stands in a standoff.
    """

    key: str = "standoff_profile"
    name: str = "Standoff profile"
    icon: str = "user-check"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def execute(  # noqa: PLR0913 - the one change, spelled out per kind
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        change: str = "",
        cause: str | None = None,
        property_id: int | None = None,
        strength: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.standoffs.services.character_profile import (  # noqa: PLC0415
            StandoffProfileError,
            apply_profile_change,
        )

        sheet = _sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=NO_PROFILE_MESSAGE)
        try:
            profile = apply_profile_change(
                sheet, change, cause=cause, property_id=property_id, strength=strength
            )
        except StandoffProfileError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=_profile_message(change, profile))


def _profile_message(change: str, profile: CharacterStandoffProfile) -> str:
    """The plain confirmation of a profile change."""
    from world.standoffs.constants import ProfileChange  # noqa: PLC0415

    if change == ProfileChange.OPT_IN:
        return "Other player characters may now read and press you in a standoff."
    if change == ProfileChange.OPT_OUT:
        return "Nobody can read or press you in a standoff."
    if change == ProfileChange.CAUSE:
        return f"Your cause is now {profile.get_cause_display()}."
    return "Your drives are updated."


def _read_strength(text: str) -> int | None:
    """A drive's strength as typed: its word (minor, major, defining) or its number."""
    wanted = text.strip().lower()
    for level in DriveStrength:
        if wanted in {level.label.lower(), str(level.value)}:
            return int(level.value)
    return None


@dataclass
class _ProfileVerb(StandoffProfileAction):
    """One kind of profile change as its own verb: ``change`` is fixed, the rest is typed."""

    change: ClassVar[str]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        kwargs.pop("change", None)
        return super().execute(actor, context, change=self.change, **kwargs)


@dataclass
class StandoffOptInAction(_ProfileVerb):
    """Let other player characters read and press you in a standoff."""

    key: str = "standoff_opt_in"
    name: str = "Standoff opt in"
    change: ClassVar[str] = ProfileChange.OPT_IN


@dataclass
class StandoffOptOutAction(_ProfileVerb):
    """Stop other player characters from reading and pressing you in a standoff."""

    key: str = "standoff_opt_out"
    name: str = "Standoff opt out"
    change: ClassVar[str] = ProfileChange.OPT_OUT


@dataclass
class StandoffCauseAction(_ProfileVerb):
    """Set the reason you would start a fight."""

    key: str = "standoff_cause"
    name: str = "Standoff cause"
    change: ClassVar[str] = ProfileChange.CAUSE
    inputs: ClassVar[dict[str, InputKind]] = {"cause": Choice(CauseKind)}


@dataclass
class StandoffDriveAction(_ProfileVerb):
    """Set something you want, and how hard it pulls (minor, major or defining)."""

    key: str = "standoff_drive"
    name: str = "Standoff drive"
    change: ClassVar[str] = ProfileChange.DRIVE
    inputs: ClassVar[dict[str, InputKind]] = {
        "drive": Record(DRIVE, kwarg_for_web="property_id", wire=IdUnder("property_id")),
        "strength": Number(minimum=1, maximum=3, optional=True, reader=_read_strength),
    }


@dataclass
class StandoffDropDriveAction(_ProfileVerb):
    """Drop one of your drives."""

    key: str = "standoff_drop_drive"
    name: str = "Standoff drop drive"
    change: ClassVar[str] = ProfileChange.DROP_DRIVE
    inputs: ClassVar[dict[str, InputKind]] = {
        "drive": Record(DRIVE, kwarg_for_web="property_id", wire=IdUnder("property_id")),
    }


@dataclass
class StandoffProfileShowAction(Action):
    """Show your own standoff profile: your consent, cause and drives (#4441). A listing."""

    key: str = "standoff_profile_show"
    name: str = "Standoff profile"
    icon: str = "user-check"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.standoffs.services.character_profile import build_profile_view  # noqa: PLC0415

        sheet = _sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=NO_PROFILE_MESSAGE)
        view = build_profile_view(sheet)
        consent = "can" if view.opted_in else "cannot"
        lines = [
            f"Other player characters {consent} read and press you in a standoff.",
            f"Cause: {view.cause_label}.",
        ]
        if view.drives:
            lines.append("Drives:")
            lines.extend(f"  {d.name} ({d.strength_label})" for d in view.drives)
        else:
            lines.append("You have no drives.")
        if view.locked:
            lines.append(view.locked_reason)
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class StandoffSummaryAction(Action):
    """Show the standoff as the actor may see it: as a participant, a GM or an onlooker.

    A listing. A participant gets their own view; anyone else in a room whose encounter is in
    its standoff gets the GM view when they GM that scene (or are staff), else the public
    summary (#4354).
    """

    key: str = "standoff_summary"
    name: str = "Standoff"
    icon: str = "eye"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.definitions.standoff_views import render_summary  # noqa: PLC0415

        text = render_summary(actor)
        if text is None:
            return cannot_now(RefusalReason.NO_STANDOFF)
        return ActionResult(success=True, message=text)
