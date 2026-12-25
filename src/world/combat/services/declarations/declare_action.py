"""The declare_action entry point."""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.errors import ActionDispatchError
from world.combat.constants import ActionCategory, EncounterType, OpponentStatus
from world.combat.models import (
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    EncounterRiskAcknowledgement,
)
from world.combat.services.declarations.declaration_validation import (
    CANNOT_ACT_SENTENCE,
    DeclarationRefusedError,
    _validate_focused_wound,
    _validate_no_pending_sustained,
    _validate_passive_slot,
    _validate_target_kind_alignment,
    _validate_technique_reach,
    _validate_volatile_target,
    fight_moment_sentence,
)
from world.combat.services.declarations.round_action import upsert_round_action
from world.combat.services.declarations.sustained_declaration import (
    _sync_sustained_technique_declaration,
)
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.areas.positioning.models import Position
    from world.magic.models import FuryTier, Resonance, Technique
    from world.vitals.models import Wound


def refuse_resonance_off_thread(
    participant: CombatParticipant, technique: Technique | None, resonance: Resonance | None
) -> None:
    """Refuse a declared cast resonance no thread her forms come from holds a row for (#5231).

    The one refusal: ``declare_action`` runs it, and so do the doors that charge a pull before
    declaring (the web dispatch, the telnet cast), so a refused choice is never charged.
    """
    from world.magic.specialization.services import resonance_on_gift_thread  # noqa: PLC0415

    if technique is None or resonance is None or technique.gift_id is None:
        return
    character = participant.character_sheet.character
    if resonance_on_gift_thread(character, technique, resonance) is None:
        from world.magic.exceptions import ResonanceNotOnGiftThread  # noqa: PLC0415

        raise DeclarationRefusedError(
            ResonanceNotOnGiftThread.user_message,
            code=ActionDispatchError.RESONANCE_NOT_ON_GIFT_THREAD,
        )


def _rally_dropped_by(
    focused_action: Technique | None,
    focused_category: str | None,
    social_passive: Technique | None,
) -> dict[str, None]:
    """The fields that drop an earlier Rally when this declaration uses the social action
    or starts a wind-up that holds the whole turn (#3771). Empty otherwise, so any other
    physical or mental declaration keeps the Rally."""
    winds_up = focused_action is not None and focused_action.windup_rounds > 0
    if focused_category != ActionCategory.SOCIAL and social_passive is None and not winds_up:
        return {}
    return {"rally_target": None, "rally_resonance": None}


def declare_action(  # noqa: PLR0913 - action declaration requires all slot fields
    participant: CombatParticipant,
    *,
    focused_action: Technique | None = None,
    focused_category: str | None = None,
    effort_level: str,
    focused_opponent_target: CombatOpponent | None = None,
    focused_ally_target: CombatParticipant | None = None,
    physical_passive: Technique | None = None,
    social_passive: Technique | None = None,
    mental_passive: Technique | None = None,
    confirm_soulfray_risk: bool = False,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_destination: Position | None = None,
    cast_position_a: Position | None = None,
    cast_position_b: Position | None = None,
    cast_resonance: Resonance | None = None,
    volatile_object_target: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - any object may be volatile
    focused_wound: Wound | None = None,
) -> CombatRoundAction:
    """Declare a PC's action for the current round.

    Validations:
    - Participant must be able to act (not dead and not incapacitated) — see can_act.
      A dying-but-conscious character keeps awareness and passes naturally.
    - Encounter must be in DECLARING status.
    - Round number must match encounter's current round.
    - The passive slot matching the focused_category must be None.
    - focused_opponent_target and focused_ally_target are mutually exclusive.
    - focused_wound (#5436) needs a focused_ally_target and must be that ally's, open, and not a
      minor wound still filling in this round (``_validate_focused_wound``).
    - focused_action's condition_applications target_kinds must match the supplied target.
    - A pure-damage technique (base_power, no condition rows) requires focused_opponent_target,
      unless the cast is aimed at a volatile object (#4154), which is then its only target:
      it excludes an opponent and an ally, and the technique must be able to set it off
      from where the caster stands (``refuse_unsettable_volatile_target``).

    ``cast_destination``/``cast_position_a``/``cast_position_b`` are pre-validated
    (see ``resolve_cast_position_params``, #2206) — this function only persists them.

    Raises ValueError with clear messages for validation failures.
    """

    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter

    # The focused technique's authored category is authoritative (#614): it drives
    # which passive slot must stay empty. Override any client-supplied value.
    if focused_action is not None:
        focused_category = focused_action.action_category

    # Agency check — not dead and not incapacitated. A dying-but-conscious
    # character keeps awareness and passes naturally (no dying_final_round concept).
    if not can_act(participant.character_sheet):
        msg = CANNOT_ACT_SENTENCE
        raise DeclarationRefusedError(msg, code=ActionDispatchError.CANNOT_ACT)

    # Encounter status check
    if encounter.status != RoundStatus.DECLARING:
        msg = fight_moment_sentence(encounter.status)
        raise ValueError(msg)

    # Lethal-duel risk-acknowledgement gate (#568 Task 12b). A PC placed into a
    # lethal DUEL by create_lethal_duel is deliberately not auto-acknowledged, and
    # the #777 outsider gate does not cover an already-active participant — so block
    # declaration until an EncounterRiskAcknowledgement exists. Scoped to DUEL only:
    # lethal party-combat PCs self-join via join_encounter (which records an ack),
    # and GM-placed party-combat PCs (add_participant, no ack) must not be blocked.
    if encounter.encounter_type == EncounterType.DUEL and encounter.is_lethal:
        has_ack = EncounterRiskAcknowledgement.objects.filter(
            encounter=encounter,
            character_sheet=participant.character_sheet,
        ).exists()
        if not has_ack:
            msg = "You must acknowledge the lethal risk of this duel before acting."
            raise DeclarationRefusedError(msg, code=ActionDispatchError.LETHAL_RISK_UNACKNOWLEDGED)

    # Sustaining occupies your action (#2705, D2) — see _validate_no_pending_sustained.
    _validate_no_pending_sustained(participant, encounter)

    # Passive slot validation: the slot's own category, and the focused slot left empty.
    _validate_passive_slot(
        focused_category,
        held=CombatRoundAction.objects.filter(
            participant=participant, round_number=encounter.round_number
        ).first(),
        physical_passive=physical_passive,
        social_passive=social_passive,
        mental_passive=mental_passive,
    )

    if focused_opponent_target and focused_opponent_target.status != OpponentStatus.ACTIVE:
        msg = "Cannot target a defeated opponent."
        raise DeclarationRefusedError(msg, code=ActionDispatchError.TARGET_DEFEATED)

    # XOR target validation
    if focused_opponent_target and focused_ally_target:
        msg = "Action cannot target both an opponent and an ally."
        raise DeclarationRefusedError(msg, code=ActionDispatchError.TARGET_CONFLICT)

    _validate_focused_wound(focused_ally_target, focused_wound)

    _validate_volatile_target(
        participant,
        focused_action,
        volatile_object_target,
        has_other_target=bool(focused_opponent_target or focused_ally_target),
    )

    # Target-kind alignment with technique authoring. A cast at a volatile object names no
    # opponent or ally to align with: the object is its one target.
    if focused_action is not None and volatile_object_target is None:
        _validate_target_kind_alignment(
            participant,
            focused_action,
            focused_ally_target,
            focused_opponent_target,
        )

    # Positional reach gate: enforce technique.reach against the declared target.
    # Only fires when there is a technique and a resolved target. Lenient when
    # either combatant is unpositioned (technique_can_reach returns True).
    if focused_action is not None:
        _validate_technique_reach(
            participant,
            focused_action,
            focused_opponent_target=focused_opponent_target,
            focused_ally_target=focused_ally_target,
        )

    # A resonance the cast is to be worked in must be one the Gift's thread holds (#5231).
    # Refused here, before anything is recorded or charged.
    refuse_resonance_off_thread(participant, focused_action, cast_resonance)

    action, _created = upsert_round_action(
        participant,
        encounter.round_number,
        defaults={
            "focused_action": focused_action,
            "focused_category": focused_category,
            "effort_level": effort_level,
            "focused_opponent_target": focused_opponent_target,
            "focused_ally_target": focused_ally_target,
            "focused_wound": focused_wound,
            "physical_passive": physical_passive,
            "social_passive": social_passive,
            "mental_passive": mental_passive,
            "maneuver": None,  # Reset maneuver on re-declaration
            "combo_upgrade": None,  # Reset combo on re-declaration
            "is_ready": False,  # Reset ready on re-declaration
            "confirm_soulfray_risk": confirm_soulfray_risk,
            "fury_commitment": fury_commitment,
            "fury_resonance": fury_resonance,
            "cast_destination": cast_destination,
            "cast_position_a": cast_position_a,
            "cast_position_b": cast_position_b,
            "cast_resonance": cast_resonance,
            "volatile_object_target": volatile_object_target,
            **_rally_dropped_by(focused_action, focused_category, social_passive),
        },
    )

    _sync_sustained_technique_declaration(participant, action, focused_action)

    return action
