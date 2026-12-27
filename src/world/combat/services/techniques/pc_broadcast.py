"""Recording and broadcasting a PC action."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from world.combat.models import CombatOpponent, CombatParticipant, CombatRoundAction
from world.combat.types import ActionOutcome, CombatTechniqueResult, OpponentDamageResult

if TYPE_CHECKING:
    from world.magic.models import Technique
    from world.magic.services.cast_observation import CastAudience
    from world.scenes.models import Interaction


def _opponent_labels(outcome: ActionOutcome) -> dict[int, str] | None:
    """Opponent id to player-facing name for an outcome that hurt several opponents (#4842).

    An area cast names each opponent with its own damage. One query for the names
    (``CombatOpponent.name``, what ``target.name`` is), and none when the outcome touched
    fewer than two opponents.
    """
    opponent_ids = {
        dr.opponent_id
        for dr in outcome.damage_results
        if isinstance(dr, OpponentDamageResult) and dr.opponent_id is not None
    }
    if len(opponent_ids) < 2:  # noqa: PLR2004 - one opponent is the single-target line
        return None
    return dict(CombatOpponent.objects.filter(pk__in=opponent_ids).values_list("pk", "name"))


def _conceal_cast_before_push(interaction: Interaction, audience: CastAudience) -> None:
    """Keep concealed casts out of the room-wide push and scene-log reads."""
    if audience.concealed:
        from world.magic.services.cast_observation import (  # noqa: PLC0415
            conceal_action_interaction,
        )

        conceal_action_interaction(interaction, audience)


def _record_and_broadcast_pc_action(  # noqa: PLR0913
    *,
    participant: CombatParticipant,
    action: CombatRoundAction,
    technique: Technique,
    target: CombatOpponent | None,
    outcome: ActionOutcome,
    combat_result: CombatTechniqueResult | None,
    audience: CastAudience,
) -> None:
    """Record the ACTION-mode Interaction and broadcast the outcome narration.

    ``audience`` is who perceived the action. Resolving that rolls for each observer, so the
    caller resolves it once and hands the same one to everything this action posts (#5618).
    """
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        combat_roll_recorder,
        create_action_interaction,
        link_round_action,
        render_action_declaration_label,
        render_action_outcome_narration,
        render_unattributed_action_narration,
        target_persona_for_round_action,
    )
    from world.combat.services.techniques.kindled_deed import _technique_check  # noqa: PLC0415
    from world.mechanics.reactions import tell_recorded_rolls_to_non_web  # noqa: PLC0415
    from world.scenes.interaction_services import push_interaction  # noqa: PLC0415

    # #3787 Task 5 - who this action was about. focused_ally_target's persona
    # when the declared target was an ally; None for an NPC opponent target (no
    # Persona behind an NPC - correct, not a gap) or no target at all.
    target_persona = target_persona_for_round_action(action)
    target_personas = [target_persona] if target_persona is not None else None

    # Only the attack path returns a CombatTechniqueResult (which carries fury);
    # the non-attack path returns a CombatTechniqueResolution with no fury field.
    fury_committed = (
        combat_result.fury_committed if isinstance(combat_result, CombatTechniqueResult) else None
    )
    interaction = create_action_interaction(
        participant=participant,
        round_number=action.round_number,
        summary_label=render_action_declaration_label(action, ally_persona=target_persona),
        strain_power_bonus=(
            combat_result.strain_power_bonus
            if isinstance(combat_result, CombatTechniqueResult)
            else 0
        ),
        fury_committed=fury_committed,
        target_personas=target_personas,
    )
    if interaction is not None:
        link_round_action(action, interaction)
        # The cast's roll is recorded against the row it printed, so the row's check line
        # travels with it (live, on a refetch, and as telnet text below).
        cast_roll = _technique_check(combat_result) if combat_result is not None else None
        if cast_roll is not None:
            combat_roll_recorder(participant.character_sheet, cast_roll, is_cast=True)(interaction)
        _conceal_cast_before_push(interaction, audience)
        push_interaction(interaction)
        tell_recorded_rolls_to_non_web(
            interaction, location=participant.encounter.room, immediate=True
        )
        if combat_result is not None:
            from world.scenes.power_ledger_services import persist_cast_power  # noqa: PLC0415

            # The same rows a scene cast shows (#5347), with the round's own stages folded in.
            persist_cast_power(
                interaction=interaction,
                ledger=combat_result.power_ledger,
                parts=combat_result.technique_use_result.power_parts,
            )

    from world.magic.services.perk_casts import tell_perk_sights_of_cast  # noqa: PLC0415
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        paid_price_snippet,
        technique_display_name,
    )
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    target_label = target.name if target is not None else None
    caster_character = participant.character_sheet.character
    # The persona this PC is CURRENTLY presenting as, not str(participant)
    # -> "Sheet for {key}" (#4091 fix round 2). One call per action.
    caster_persona = active_persona_for_sheet(participant.character_sheet)
    # #4099: the price THIS resolved cast paid (use_technique's one decision, made at
    # resolution, not declaration), never the hold's price.
    price_snippet = paid_price_snippet(
        combat_result.technique_use_result.price_paid
        if isinstance(combat_result, CombatTechniqueResult)
        else None
    )
    interaction_result = next(
        (dr.damage_interaction for dr in outcome.damage_results if dr.damage_interaction),
        None,
    )
    opponent_labels = _opponent_labels(outcome)
    target_opponent_id = target.pk if target is not None else None
    landed_without_damage = _landed_without_damage(technique, combat_result)
    narration = render_action_outcome_narration(
        actor_label=caster_persona.name,
        technique_name=technique_display_name(caster_character, technique),
        target_label=target_label,
        outcome=outcome,
        power_ledger=combat_result.power_ledger if combat_result is not None else None,
        price_snippet=price_snippet,
        interaction_result=interaction_result,
        hit_text=technique.hit_narration,
        miss_text=technique.miss_narration,
        target_opponent_id=target_opponent_id,
        opponent_labels=opponent_labels,
        landed_without_damage=landed_without_damage,
    )
    # Rendered unconditionally rather than under `if audience.concealed`: it is a pure
    # string build over data already in hand, and branching here would put the
    # concealment decision in two places.
    unattributed_narration = render_unattributed_action_narration(
        target_label=target_label,
        outcome=outcome,
        target_opponent_id=target_opponent_id,
        opponent_labels=opponent_labels,
        landed_without_damage=landed_without_damage,
    )
    broadcast_action_outcome(
        encounter=participant.encounter,
        narration=narration,
        audience=audience,
        unattributed_narration=unattributed_narration,
        target_personas=target_personas,
    )
    # #5403: after the outcome line, so a sight holder reads the cast first.
    tell_perk_sights_of_cast(
        caster_persona=caster_persona,
        technique=technique,
        audience=audience,
        location=participant.encounter.room,
        scene=participant.encounter.scene,
    )
    _kindle_cast_spectacle(participant, combat_result, audience)


def _landed_without_damage(
    technique: Technique,
    combat_result: CombatTechniqueResult | None,
) -> bool:
    """Whether a technique that deals no damage succeeded, so its line is not told as a miss."""
    from world.combat.services.techniques.kindled_deed import _technique_check  # noqa: PLC0415

    if combat_result is None or technique.cached_damage_profiles:
        return False
    check = _technique_check(combat_result)
    return check is not None and check.success_level > 0


def _kindle_cast_spectacle(
    participant: CombatParticipant,
    combat_result: CombatTechniqueResult | None,
    audience: CastAudience,
) -> None:
    """A botch, a critical against the odds or magic got away: those who noticed the cast
    are kindled (#5618)."""
    from world.combat.services.techniques.kindled_deed import _technique_check  # noqa: PLC0415
    from world.magic.services.kindling_moments import (  # noqa: PLC0415
        kindle_cast_spectacle,
        sheets_who_noticed_in_fight,
    )

    if combat_result is None:
        return
    kindle_cast_spectacle(
        partial(sheets_who_noticed_in_fight, participant.encounter, audience),
        _technique_check(combat_result),
        was_mishap=(
            isinstance(combat_result, CombatTechniqueResult)
            and combat_result.technique_use_result.was_mishap
        ),
    )
