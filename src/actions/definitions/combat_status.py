"""The read-only ``combat`` listings: the status hub and the round's combos (#5350).

``combat`` with nothing after it shows what the fighter has and has declared; ``combat combos``
lists the combos taking shape this round. Both were the command's own output; they are actions
so the command only declares forms. Read-only over existing services, no mechanics here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.definitions.fight_shapes import declaring_participant
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.combat.types import ComboSlotFill, RoundCombo

NOT_DECLARING_MESSAGE = "You are not currently declaring in combat."
NO_COMBOS_MESSAGE = "No combos are taking shape this round."


def _render_resource_state(actor: ObjectDB, participant: Any, action: Any) -> list[str]:
    """Anima + soulfray (always, if present) + fury/Berserk (active round only).

    Read-only over existing services — no mechanics. ``participant`` is the
    caller's CombatParticipant or None; ``action`` is this round's
    CombatRoundAction (or None). Fury/Berserk are suppressed when
    ``participant`` is None (outside an encounter).
    """
    character = actor
    lines: list[str] = []
    lines.extend(_anima_lines(character))
    lines.extend(_soulfray_lines(character))
    if participant is not None:
        lines.extend(_pressure_lines(character))
        lines.extend(_fury_and_berserk_lines(character, action))
    return lines


def _pressure_lines(character: Any) -> list[str]:
    """Intensity and control on her engagement (whatever its type), and Fury's surrender.

    Telnet's copy of the web Pressure card (#4738).
    """
    from world.combat.services import engagement_of_any_type_for  # noqa: PLC0415

    engagement = engagement_of_any_type_for(character)
    if engagement is None:
        return []
    line = (
        f"Pressure: intensity {engagement.intensity_modifier:+d}, "
        f"control {engagement.control_modifier:+d}"
    )
    if engagement.fury_control_surrendered > 0:
        line += f"; Fury: surrendered {engagement.fury_control_surrendered} control"
    return [line]


def _anima_lines(character: Any) -> list[str]:
    """Current/maximum anima, or nothing when there's no anima row yet."""
    try:
        anima = character.anima
    except (AttributeError, ObjectDoesNotExist):
        return []  # No anima row yet — omit rather than mislead with 0/0.
    return [f"Anima: {anima.current}/{anima.maximum}"]


def _soulfray_lines(character: Any) -> list[str]:
    """Soulfray stage (with death-risk marker), or nothing when none."""
    from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415

    warning = get_soulfray_warning(character)
    if warning is None:
        return []
    risk = " (|rdeath risk|n)" if warning.has_death_risk else ""
    return [f"Soulfray: {warning.stage_name}{risk}"]


def _fury_and_berserk_lines(character: Any, action: Any) -> list[str]:
    """The Fury ladder, the declared tier, and Berserk for an in-encounter participant."""
    berserk = _berserk_instance(character)
    lines = _fury_tier_lines()
    if action is not None and action.fury_commitment_id:
        lines.append(_fury_line(action))
    if berserk is not None:
        lines.append(_berserk_line(berserk))
    return lines


def _fury_tier_lines() -> list[str]:
    """The tiers ``cast ... givein=<resonance>:<tier>`` accepts, as the web lists them."""
    from world.magic.models import FuryTier  # noqa: PLC0415
    from world.magic.services.fury import fury_tier_label  # noqa: PLC0415

    labels = [fury_tier_label(tier) for tier in FuryTier.objects.order_by("depth")]
    if not labels:
        return []
    return [
        "Fury tiers: " + "; ".join(labels),
        "Give in with givein=<resonance>:<tier>, typing the tier as it is named above.",
    ]


def _fury_line(action: Any) -> str:
    """The Fury tier declared this round and the resonance she gives in to."""
    from world.magic.services.fury import fury_tier_label  # noqa: PLC0415

    resonance_name = "unknown"
    if action.fury_resonance_id and action.fury_resonance is not None:
        resonance_name = action.fury_resonance.name
    return (
        f"Fury declared: {fury_tier_label(action.fury_commitment)}, giving in to {resonance_name}"
    )


def _berserk_line(berserk: Any) -> str:
    """One line describing the active Berserk condition and rounds left."""
    rounds = ""
    if berserk.rounds_remaining is not None:
        unit = "round" if berserk.rounds_remaining == 1 else "rounds"
        rounds = f" ({berserk.rounds_remaining} {unit} left)"
    return f"Berserk: active{rounds}"


def _berserk_instance(character: Any) -> Any:
    """The active Berserk ConditionInstance on *character*, or None."""
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.magic.services.fury import berserk_condition_id  # noqa: PLC0415

    berserk_id = berserk_condition_id()
    if berserk_id is None:
        return None
    return ConditionInstance.objects.filter(
        target=character,
        condition_id=berserk_id,
    ).first()


def _pending_windups(encounter: Any) -> list[Any]:
    """Pending wind-ups on *encounter*, soonest-landing first (#3572)."""
    from world.combat.models import PendingOpponentAttack  # noqa: PLC0415

    return list(
        PendingOpponentAttack.objects.filter(encounter=encounter)
        .select_related("opponent", "target__character_sheet__character")
        .order_by("resolves_round", "id")
    )


def _render_windup_lines(participant: Any, pending: list[Any]) -> list[str]:
    if not pending:
        return []
    from world.combat.constants import WINDUP_NO_TARGET_LABEL  # noqa: PLC0415

    round_number = participant.encounter.round_number
    lines = ["|wWind-ups|n:"]
    for row in pending:
        target = (
            str(row.target.character_sheet.character) if row.target_id else WINDUP_NO_TARGET_LABEL
        )
        left = max(row.resolves_round - round_number, 0)
        rounds = "round" if left == 1 else "rounds"
        landing = "lands this round" if left == 0 else f"lands in {left} {rounds}"
        notes = []
        if row.called_out:
            notes.append("called out")
        if row.downgrades:
            plural = "" if row.downgrades == 1 else "s"
            notes.append(f"{row.downgrades} stagger{plural}")
        suffix = f" ({', '.join(notes)})" if notes else ""
        lines.append(f"  {row.opponent.name} -> {target}, {landing}{suffix}")
    return lines


def _render_mark_lines(participant: Any) -> list[str]:
    """One line per mark laid this round in the participant's encounter (#4603)."""
    from world.combat.models import CombatMark  # noqa: PLC0415

    marks = (
        CombatMark.objects.filter(
            encounter=participant.encounter,
            round_number=participant.encounter.round_number,
        )
        .select_related("participant__character_sheet__character", "opponent")
        .order_by("pk")
    )
    return [
        f"{mark.participant.character_sheet.character} marked {mark.opponent.name}."
        for mark in marks
    ]


def _render_declared_line(action: Any) -> str:
    """This round's declared action and whether it is ready, or that there is none."""
    if action is None:
        return "You have not declared an action this round."
    from world.combat.services.declarations.rally import (  # noqa: PLC0415
        rally_survives,
    )

    ready = "ready" if action.is_ready else "not ready"
    maneuver = action.maneuver or "action"
    if rally_survives(action):
        alone = action.maneuver is None and action.focused_action_id is None
        maneuver = "rally" if alone else f"{maneuver} + rally"
    return f"Declared: {maneuver} ({ready})."


def _render_round_combo(round_combo: RoundCombo, own_participant_pk: int) -> list[str]:
    """Render one combo: header with fill count and rider, then a line per slot."""
    lines = [_round_combo_header(round_combo)]
    lines.extend(
        f"    {_round_combo_slot_line(fill, own_participant_pk)}" for fill in round_combo.slot_fills
    )
    open_slots = round_combo.open_slots
    if open_slots:
        needs = ", ".join(slot.requirement_label for slot in open_slots)
        count = "one more" if len(open_slots) == 1 else f"{len(open_slots)} more"
        lines.append(f"    Needs {count}: {needs}")
    return lines


def _round_combo_header(round_combo: RoundCombo) -> str:
    """``  Pincer (known): 1 of 2 slots filled, +7 damage, bypasses soak``."""
    combo = round_combo.combo
    known = "known" if round_combo.known_by_participant else "not known"
    if round_combo.complete:
        progress = "ready to chain"
    else:
        progress = f"{round_combo.filled_count} of {round_combo.slot_count} slots filled"
    rider: list[str] = []
    if combo.bonus_damage:
        rider.append(f"+{combo.bonus_damage} damage")
    if combo.bypass_soak:
        rider.append("bypasses soak")
    suffix = f", {', '.join(rider)}" if rider else ""
    return f"  {combo.name} ({known}): {progress}{suffix}"


def _round_combo_slot_line(fill: ComboSlotFill, own_participant_pk: int) -> str:
    """``1. Attack - you (Firebolt)`` or ``2. Defense - open``."""
    if fill.match is None:
        filler = "open"
    else:
        who = "you" if fill.participant_id == own_participant_pk else fill.character_name
        filler = f"{who} ({fill.technique_name})"
    return f"{fill.slot.slot_number}. {fill.slot.requirement_label} - {filler}"


def combat_status_lines(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[str]:
    """Resource and risk state, the declared action and what is pending in the fight."""
    from world.combat.services.encounter.participant import fighting_seat  # noqa: PLC0415
    from world.combat.services.encounter.pause import pause_status_line  # noqa: PLC0415

    lines: list[str] = []
    sheet = actor.character_sheet
    seat = fighting_seat(sheet) if sheet is not None else None
    if seat is not None and seat.encounter.is_paused:
        lines.append(pause_status_line(seat.encounter))
    participant = declaring_participant(actor)
    if participant is None:
        lines.extend(_render_resource_state(actor, participant, None))
        lines.append(NOT_DECLARING_MESSAGE)
        return lines
    from world.combat.models import CombatRoundAction  # noqa: PLC0415

    action = (
        CombatRoundAction.objects.select_related("fury_commitment", "fury_resonance")
        .filter(participant=participant, round_number=participant.encounter.round_number)
        .first()
    )
    lines.extend(_render_resource_state(actor, participant, action))
    lines.append(_render_declared_line(action))
    lines.extend(_render_windup_lines(participant, _pending_windups(participant.encounter)))
    lines.extend(_render_mark_lines(participant))
    return lines


def combo_lines(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[str]:
    """Every combo taking shape this round, slot by slot (#3553).

    Mirrors the web ``available_combos`` payload: each slot's requirement and who fills it,
    the rider, and what a partial fill still needs.
    """
    participant = declaring_participant(actor)
    if participant is None:
        return [NOT_DECLARING_MESSAGE]
    from world.combat.services import scan_round_combos  # noqa: PLC0415

    round_combos = scan_round_combos(participant.encounter, participant.encounter.round_number)
    if not round_combos:
        return [NO_COMBOS_MESSAGE]
    lines = ["|wCombos this round|n:"]
    for round_combo in round_combos:
        lines.extend(_render_round_combo(round_combo, participant.pk))
    return lines


@dataclass
class CombatStatusAction(Action):
    """Show what the fighter has and has declared this round."""

    key: str = "combat_status"
    name: str = "Combat status"
    icon: str = "swords"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return ActionResult(success=True, message="\n".join(combat_status_lines(actor)))


@dataclass
class CombatCombosAction(Action):
    """List the combos taking shape this round."""

    key: str = "combat_combos"
    name: str = "Combos this round"
    icon: str = "layers"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return ActionResult(success=True, message="\n".join(combo_lines(actor)))
