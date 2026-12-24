"""Resolving declared challenges at round end."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.constants import ENTITY_TYPE_PC, CombatAllegiance, OpponentStatus
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    RoundChallengeDeclaration,
)
from world.combat.services.rounds.waiting_strikes import is_stopped
from world.conditions.reactive_narration import presented_names
from world.mechanics.types import ChallengeResolutionResult

if TYPE_CHECKING:
    from collections.abc import Callable

    from world.scenes.round_services import ChallengeResolutionRequest


def _resolve_declared_challenges(
    encounter: CombatEncounter,
    round_number: int,
    resolution_order: list[tuple[str, CombatParticipant | CombatOpponent]],
) -> list[ChallengeResolutionResult]:
    """Post-pass: resolve RoundChallengeDeclarations in participant initiative order.

    Called after all combat-action resolution for the round.  Fetches bridge rows,
    orders them to match the existing resolution_order for PC participants, resolves
    each character's declared challenge (re-validating eligibility via
    get_available_actions), and deletes all bridge rows for the round.

    Ineligible-skip: if get_available_actions returns no action matching the
    declared (challenge_instance_id, approach_id), the declaration is silently
    skipped — no CharacterChallengeRecord is created and no exception is raised.
    This mirrors dispatch-time security: declared state may be stale if a
    character lost their capability between declaration and resolution.

    The delete of bridge rows runs inside the caller's @transaction.atomic so it
    is consistent with the rest of round resolution.
    """
    from world.combat.interaction_services import broadcast_action_outcome  # noqa: PLC0415
    from world.combat.services.detonation import fight_available_actions  # noqa: PLC0415
    from world.scenes.round_services import (  # noqa: PLC0415
        ChallengeResolutionRequest,
        resolve_challenge_declarations,
    )
    from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

    declarations = list(
        RoundChallengeDeclaration.objects.filter(
            encounter=encounter,
            round_number=round_number,
        ).select_related(
            "participant",
            "participant__character_sheet",
            "challenge_instance",
            "challenge_instance__location",
            "challenge_approach",
        )
    )

    if not declarations:
        return []

    # Build participant_id → declaration map for O(n) ordering.
    decl_by_participant: dict[int, RoundChallengeDeclaration] = {
        d.participant_id: d for d in declarations
    }

    # Order by the same resolution_order combat uses for PC participants.
    # NPCs never declare challenges, so only ENTITY_TYPE_PC entries matter.
    ordered: list[RoundChallengeDeclaration] = []
    for entity_type, entity in resolution_order:
        if entity_type != ENTITY_TYPE_PC:
            continue
        if not isinstance(entity, CombatParticipant):
            continue
        decl = decl_by_participant.pop(entity.pk, None)
        if decl is not None:
            ordered.append(decl)

    # Any declarations for participants not in resolution_order (e.g. DYING without
    # final-round) come after, preserving their insertion order.
    ordered.extend(decl_by_participant.values())
    # One who was stopped this round takes no action on an object either (#5770).
    ordered = [decl for decl in ordered if not is_stopped(decl.participant)]

    # Batched, not one active_persona_for_sheet call per declaration (#4091 fix
    # round 2) -- this builds the whole request list in one comprehension.
    persona_names = persona_names_for_sheets(
        decl.participant.character_sheet_id for decl in ordered
    )
    requests = [
        ChallengeResolutionRequest(
            character=decl.participant.character_sheet.character,
            challenge_instance=decl.challenge_instance,
            approach=decl.challenge_approach,
            actor_label=persona_names.get(
                decl.participant.character_sheet_id,
                decl.participant.character_sheet.character.key,
            ),
        )
        for decl in ordered
    ]
    participant_by_character = {
        decl.participant.character_sheet.character.pk: decl.participant for decl in ordered
    }
    outcomes = resolve_challenge_declarations(
        requests,
        broadcast=lambda narration: broadcast_action_outcome(
            encounter=encounter, narration=narration
        ),
        after_each=_set_off_after_each(encounter, participant_by_character),
        available=lambda req: fight_available_actions(
            participant_by_character[req.character.pk], req.challenge_instance.location
        ),
        on_skip=lambda req: _tell_skipped_setter(participant_by_character[req.character.pk], req),
    )

    # Delete all bridge rows for this round inside the outer atomic block.
    RoundChallengeDeclaration.objects.filter(
        encounter=encounter,
        round_number=round_number,
    ).delete()

    return outcomes


def _tell_skipped_setter(participant: CombatParticipant, req: ChallengeResolutionRequest) -> None:
    """Tell a skipped setter privately why their declared set-off did nothing (#4154).

    The object already went up (an earlier setter, cast or redirect spent it this round),
    or the setter is no longer at its spot or one step away. Any other skip (a capability
    lost since declaring) says nothing, as before.
    """
    from world.combat.services.detonation import (  # noqa: PLC0415
        ALREADY_GONE_LINE,
        OUT_OF_REACH_LINE,
        object_in_reach,
        tell_setter,
    )
    from world.mechanics.property_reader import read_property  # noqa: PLC0415

    target = req.challenge_instance.target_object
    target_property = req.approach.application.target_property
    character = participant.character_sheet.character
    is_set_off = hasattr(target_property, "detonation")
    if is_set_off and read_property(target, target_property).value == 0:
        tell_setter(character, ALREADY_GONE_LINE, presented_names([target])[target.pk])
    elif not object_in_reach(participant, target):
        tell_setter(character, OUT_OF_REACH_LINE, presented_names([target])[target.pk])


def _set_off_after_each(
    encounter: CombatEncounter, participant_by_character: dict[int, CombatParticipant]
) -> Callable[[ChallengeResolutionRequest, ChallengeResolutionResult], None]:
    """The per-declaration step that sets off a volatile object the check just beat (#4154)."""

    def _after_each(req: ChallengeResolutionRequest, result: ChallengeResolutionResult) -> None:
        _set_off_volatile_object(encounter, participant_by_character[req.character.pk], req, result)

    return _after_each


def _set_off_volatile_object(
    encounter: CombatEncounter,
    participant: CombatParticipant,
    req: ChallengeResolutionRequest,
    result: ChallengeResolutionResult,
) -> None:
    """Set off the declared object when its check succeeded and the approach is the trigger.

    The trigger is a successful check on an approach whose Application targets the volatile
    property the object carries; the check's outcome tier grades the detonation pool. A
    failed check sets nothing off (the template's own failure consequence already applied).
    The blast's damage then faces the same devastating-action test a cast's damage does,
    credited to the setter. Runs between declarations, so the object a first setter spent
    is gone when the next declaration is revalidated and that one is skipped quietly.
    """
    from world.combat.services.detonation import detonate_volatile_object  # noqa: PLC0415
    from world.combat.services.techniques.spectacle import (  # noqa: PLC0415
        _maybe_apply_spectacle_for_blast,
    )
    from world.combat.types import ActionOutcome  # noqa: PLC0415
    from world.mechanics.services import volatile_object_property  # noqa: PLC0415

    check = result.check_result
    if check is None or check.success_level < 1:
        return
    target = req.challenge_instance.target_object
    obj_property = volatile_object_property(target)
    if obj_property is None or req.approach.application.target_property_id != (
        obj_property.property_id
    ):
        return

    health_before = dict(
        encounter.opponents.filter(
            status=OpponentStatus.ACTIVE, allegiance=CombatAllegiance.ENEMY
        ).values_list("pk", "health")
    )
    detonation = detonate_volatile_object(
        encounter,
        obj_property,
        outcome_tier=check.outcome,
        actor_label=req.actor_label,
        setter_sheet=participant.character_sheet,
    )
    blast = ActionOutcome(
        entity_type=ENTITY_TYPE_PC,
        entity_label=req.actor_label,
        damage_results=list(detonation.damage_results),
        participant_id=participant.pk,
    )
    _maybe_apply_spectacle_for_blast(
        participant, presented_names([target])[target.pk], blast, health_before
    )
