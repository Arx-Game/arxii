"""The taunt social verb."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.constants import (
    ENTITY_TYPE_PC,
    CombatManeuver,
    OpponentStatus,
    ParticipantStatus,
    SurgeTriggerKind,
)
from world.combat.models import CombatOpponent, CombatParticipant, CombatRoundAction
from world.combat.services.declarations.declaration_validation import (
    CANNOT_ACT_SENTENCE,
    _validate_no_pending_sustained,
    fight_moment_sentence,
)
from world.combat.services.declarations.round_action import upsert_round_action
from world.combat.services.declarations.social_check import _social_verb_success_level
from world.combat.services.encounter.config import get_social_maneuver_config
from world.combat.services.encounter.participant import join_encounter, refuse_join
from world.combat.services.encounter.threat import accumulate_threat
from world.combat.services.techniques.kindled_deed import award_unrolled
from world.combat.surge_rolls import (
    apply_rolled_surge,
    persona_name_of,
    rolled_surge_possible,
    surge_roll_for_participant,
    surge_tuning_for,
)
from world.combat.types import ActionOutcome
from world.fatigue.constants import EffortLevel
from world.magic.constants import KindlingActKind
from world.scenes.constants import RoundStatus
from world.scenes.level_services import level_of

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatEncounter


def apply_taunted(
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - an NPC opponent's object or a character
    *,
    source_character: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the taunter, any object
    severity: int,
) -> bool:
    """Lay the designated Taunted condition on ``target`` at ``severity`` (#5328).

    The one place every successful Taunt lays it, in a scene or a fight, on a player
    character or an NPC. The condition is found through
    ``SocialManeuverConfig.taunt_success_condition``, never by name; an unset designation
    is listed on the Required content dashboard and lays nothing. Returns whether a
    condition was applied.
    """
    from world.conditions.services import apply_condition  # noqa: PLC0415

    taunted = get_social_maneuver_config().taunt_success_condition
    if taunted is None or severity < 1:
        return False
    result = apply_condition(
        target,
        taunted,
        severity=severity,
        source_character=source_character,
        source_description="Taunted.",
        modifier_level=level_of(source_character),
    )
    return result.success


def _taunt_targets(
    encounter: CombatEncounter,
    target: CombatOpponent | CombatParticipant,
    *,
    taunter: CombatParticipant | None,
) -> tuple[CombatOpponent | None, CombatParticipant | None]:
    """Check ``target`` can be taunted in ``encounter``: (opponent, ally), one of them set.

    ``taunter`` is None for a character who has not joined the fight yet.

    Raises:
        ValueError: The target cannot be taunted, in the rules' own words.
    """
    from world.vitals.services import is_dead  # noqa: PLC0415

    if isinstance(target, CombatParticipant):
        if taunter is not None and target.pk == taunter.pk:
            msg = "Cannot taunt yourself."
            raise ValueError(msg)
        if target.encounter_id != encounter.pk or target.status != ParticipantStatus.ACTIVE:
            msg = "Taunt target must be an active participant in this encounter."
            raise ValueError(msg)
        if is_dead(target.character_sheet):
            msg = "Cannot taunt: the target is dead."
            raise ValueError(msg)
        return None, target
    if target.encounter_id != encounter.pk or target.status != OpponentStatus.ACTIVE:
        msg = "Taunt target must be an active opponent in this encounter."
        raise ValueError(msg)
    return target, None


def declare_taunt(
    participant: CombatParticipant,
    target: CombatOpponent | CombatParticipant,
) -> CombatRoundAction:
    """Declare a taunting maneuver, auto-ready (#2015, #4737).

    Against an opponent, TAUNT rolls a wits/Persuasion(Intimidation) check at round-tick
    against the target's Composure; on success it accumulates threat on the existing
    ``ThreatRecord`` seam, biasing the NPC's target selection toward the taunter, and leaves
    the designated Taunted condition on the opponent (#5328).
    Against another player character it stores the target on ``focused_ally_target`` and
    the resolution turns the taunter's check rating into a potency the target rolls Composure
    against (a rolled surge, #4737); a failed roll also leaves her Taunted (#5328). This
    function only records the declaration, and refuses nothing a taunted player character
    later declares.
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter
    if encounter.status != RoundStatus.DECLARING:
        msg = fight_moment_sentence(encounter.status)
        raise ValueError(msg)

    if participant.status != ParticipantStatus.ACTIVE:
        msg = "Cannot taunt: participant is no longer active in this encounter."
        raise ValueError(msg)

    if not can_act(participant.character_sheet):
        msg = CANNOT_ACT_SENTENCE
        raise ValueError(msg)

    opponent_target, ally_target = _taunt_targets(encounter, target, taunter=participant)

    action, _ = upsert_round_action(
        participant,
        encounter.round_number,
        defaults={
            "focused_action": None,
            "focused_category": None,
            "effort_level": EffortLevel.LOW,
            "focused_opponent_target": opponent_target,
            "focused_ally_target": ally_target,
            "maneuver": CombatManeuver.TAUNT,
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


def join_and_declare_taunt(
    encounter: CombatEncounter,
    character_sheet: CharacterSheet,
    target: CombatOpponent | CombatParticipant,
) -> CombatRoundAction:
    """Join the fight ``target`` is in and declare a Taunt at them (#5328).

    Taunting someone who is in a fight puts the taunter in it, as a Rally does (#3771).
    Every refusal the join or the declaration can raise is checked before the join writes
    anything, so a refused taunter neither joins nor declares. A fighter coming back keeps
    their row, so a technique or ritual they still hold together refuses too.

    Raises:
        ValueError: The join or the Taunt is refused.
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    refuse_join(encounter, character_sheet)
    if encounter.status != RoundStatus.DECLARING:
        msg = fight_moment_sentence(encounter.status)
        raise ValueError(msg)
    if not can_act(character_sheet):
        msg = CANNOT_ACT_SENTENCE
        raise ValueError(msg)
    if isinstance(target, CombatParticipant) and target.character_sheet_id == character_sheet.pk:
        msg = "Cannot taunt yourself."
        raise ValueError(msg)
    _taunt_targets(encounter, target, taunter=None)
    returning = CombatParticipant.objects.filter(
        encounter=encounter, character_sheet=character_sheet
    ).first()
    if returning is not None:
        _validate_no_pending_sustained(returning, encounter)
    return declare_taunt(join_encounter(encounter, character_sheet), target)


def _resolve_taunt_on_participant(
    participant: CombatParticipant,
    target: CombatParticipant,
) -> None:
    """A player character taunts another: the taunter's check rating is the potency (#4737).

    The potency is the taunter's check RATING for the Taunt check type (no dice, nothing
    spent for the taunter: the player character who is taunted is the one who rolls). The
    target then rolls the tuned check (Composure) against that potency, and the roll's
    degree picks the surge band. A target who left the encounter or died since the
    declaration, an encounter with no escalation curve, an unset or inactive Taunt check
    designation or a missing tuning,
    and a target who could not surge this round (no combat engagement, or already surged by
    this taunter) are all quiet no-ops: no roll is made and no condition is spent.
    """
    from world.checks.services import compute_check_rating  # noqa: PLC0415
    from world.vitals.services import is_dead  # noqa: PLC0415

    encounter = participant.encounter
    curve = encounter.curve
    if (
        curve is None
        or target.status != ParticipantStatus.ACTIVE
        or is_dead(target.character_sheet)
    ):
        return
    tuning = surge_tuning_for(SurgeTriggerKind.TAUNT_RECEIVED)
    # The taunter's own check is designated on SocialManeuverConfig (#4739); the tuning's
    # check is the target's composure. An unset designation is listed on the dashboard.
    taunt_check = get_social_maneuver_config().taunt_check_type
    if tuning is None or taunt_check is None or not taunt_check.is_active:
        return
    if not rolled_surge_possible(
        encounter, target, SurgeTriggerKind.TAUNT_RECEIVED, participant.character_sheet
    ):
        return

    # A rating can be negative; the stored potency is unsigned.
    potency = max(0, compute_check_rating(participant.character_sheet.character, taunt_check))
    result = surge_roll_for_participant(target, tuning.check_type, potency)
    apply_rolled_surge(
        encounter=encounter,
        curve=curve,
        participant=target,
        trigger_kind=SurgeTriggerKind.TAUNT_RECEIVED,
        outcome=result.outcome,
        potency=potency,
        subject_sheet=participant.character_sheet,
        source_character=participant.character_sheet.character,
        tuning=tuning,
        cause=f"{persona_name_of(participant)} taunts {persona_name_of(target)}.",
        rank_gap=result.rank_difference if result.chart is not None else None,
        check_result=result,
    )
    # A Composure roll she fails leaves her Taunted at the depth of the failure (#5328).
    if result.success_level <= -1:
        apply_taunted(
            target.character_sheet.character,
            source_character=participant.character_sheet.character,
            severity=-result.success_level,
        )


def _resolve_taunt(
    participant: CombatParticipant,
    action: CombatRoundAction,
) -> ActionOutcome:
    """Resolve a declared taunt (#2015, #4737).

    Against an opponent: rolls the Taunt check (wits + Persuasion + Intimidation) against
    the target's Composure and, on success, accumulates threat on the existing
    ThreatRecord seam. Against a player character: a rolled surge, see
    ``_resolve_taunt_on_participant``.
    """
    from world.combat.constants import TAUNT_THREAT_PER_LEVEL  # noqa: PLC0415

    outcome = ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label=str(participant))

    target = action.focused_opponent_target
    if target is not None:
        success_level = _social_verb_success_level(
            participant, get_social_maneuver_config().taunt_check_type, action, target
        )

        if success_level >= 1:
            accumulate_threat(
                participant.encounter,
                target,
                participant,
                success_level * TAUNT_THREAT_PER_LEVEL,
            )
            # The NPC is left Taunted at the taunter's success level (#5328).
            if target.objectdb is not None:
                apply_taunted(
                    target.objectdb,
                    source_character=participant.character_sheet.character,
                    severity=success_level,
                )
    elif action.focused_ally_target is not None:
        _resolve_taunt_on_participant(participant, action.focused_ally_target)
        # #5124: the taunter rolls nothing against a player character (the target rolls).
        award_unrolled(participant, action, kind=KindlingActKind.SOCIAL, what="Taunted")

    return outcome
