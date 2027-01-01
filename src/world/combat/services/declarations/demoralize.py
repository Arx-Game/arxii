"""The demoralize social verb."""

from __future__ import annotations

from world.combat.constants import ENTITY_TYPE_PC, CombatManeuver, OpponentStatus, ParticipantStatus
from world.combat.models import CombatOpponent, CombatParticipant, CombatRoundAction
from world.combat.services.declarations.declaration_validation import (
    CANNOT_ACT_SENTENCE,
    fight_moment_sentence,
)
from world.combat.services.declarations.round_action import upsert_round_action
from world.combat.services.declarations.social_check import _social_verb_success_level
from world.combat.services.encounter.config import get_social_maneuver_config
from world.combat.types import ActionOutcome
from world.fatigue.constants import EffortLevel
from world.scenes.constants import RoundStatus


def declare_demoralize(
    participant: CombatParticipant,
    opponent: CombatOpponent,
) -> CombatRoundAction:
    """Declare a demoralizing maneuver — break an opponent's nerve, auto-ready (#2015).

    DEMORALIZE rolls a presence/Persuasion(Intimidation) check at round-tick against
    the target's Composure; on success it depletes the target's morale. Mindless
    opponents resist (not immune). This function only records the declaration.
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter
    if encounter.status != RoundStatus.DECLARING:
        msg = fight_moment_sentence(encounter.status)
        raise ValueError(msg)

    if participant.status != ParticipantStatus.ACTIVE:
        msg = "Cannot demoralize: participant is no longer active in this encounter."
        raise ValueError(msg)

    if not can_act(participant.character_sheet):
        msg = CANNOT_ACT_SENTENCE
        raise ValueError(msg)

    if opponent.encounter_id != encounter.pk or opponent.status != OpponentStatus.ACTIVE:
        msg = "Demoralize target must be an active opponent in this encounter."
        raise ValueError(msg)

    action, _ = upsert_round_action(
        participant,
        encounter.round_number,
        defaults={
            "focused_action": None,
            "focused_category": None,
            "effort_level": EffortLevel.MEDIUM,
            "focused_opponent_target": opponent,
            "focused_ally_target": None,
            "maneuver": CombatManeuver.DEMORALIZE,
            "rally_target": None,  # a whole-round maneuver drops the Rally (#3771)
            "rally_resonance": None,
            "physical_passive": None,
            "social_passive": None,
            "mental_passive": None,
            "combo_upgrade": None,
            "cast_resonance": None,  # a re-declaration drops the last cast's resonance (#5231)
            "is_ready": True,
        },
    )
    return action


def _resolve_demoralize(
    participant: CombatParticipant,
    action: CombatRoundAction,
) -> ActionOutcome:
    """Resolve a declared demoralize — break an opponent's nerve (#2015).

    Rolls the Demoralize check (presence + Persuasion + Intimidation) against the
    target's Composure (+ mindless resistance). On success, depletes morale.
    """
    from world.combat.constants import DEMORALIZE_MORALE_PER_LEVEL  # noqa: PLC0415
    from world.combat.morale import apply_morale_damage, tier_has_morale  # noqa: PLC0415

    outcome = ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label=str(participant))

    target = action.focused_opponent_target
    if target is None:
        return outcome

    success_level = _social_verb_success_level(
        participant, get_social_maneuver_config().demoralize_check_type, action, target
    )

    if success_level < 1:
        # Failed: mindless targets narrate "the construct is unmoved."
        if not tier_has_morale(target):
            outcome.summary = "The construct is unmoved."
        return outcome

    apply_morale_damage(target, success_level * DEMORALIZE_MORALE_PER_LEVEL)
    return outcome
