"""Resolving a PC's combat action."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from actions.errors import ActionDispatchError
from world.combat import services as _svc
from world.combat.constants import (
    ENTITY_TYPE_PC,
    ActionCategory,
    CombatAllegiance,
    CombatManeuver,
    EncounterType,
    OpponentStatus,
)
from world.combat.models import CombatParticipant, CombatRoundAction
from world.combat.services.boss.break_bar_contributions import cast_was_critical
from world.combat.services.combos.combo_outcome import _apply_combo_rider
from world.combat.services.declarations.charge import _resolve_charge_movement
from world.combat.services.declarations.rally import _resolve_rally, rally_survives
from world.combat.services.npc.windup import _apply_windup_interception_rider
from world.combat.services.rounds.maneuvers import _STANDALONE_MANEUVER_RESOLVERS
from world.combat.services.techniques.allegiance_break import _attempt_allegiance_breaks_for_action
from world.combat.services.techniques.entrance_moment import _maybe_suggest_entrance_dramatic_moment
from world.combat.services.techniques.insight import _maybe_produce_insight_for_cast
from world.combat.services.techniques.intensity import cast_missed, record_miss_intensity
from world.combat.services.techniques.kindled_deed import (
    _technique_check,
    award_for_technique_cast,
    award_unrolled,
)
from world.combat.services.techniques.npc_regard import _maybe_record_npc_regard_on_defeat
from world.combat.services.techniques.pc_broadcast import _record_and_broadcast_pc_action
from world.combat.services.techniques.spectacle import _maybe_apply_spectacle_for_action
from world.combat.services.techniques.technique_targets import (
    finds_no_one_in_reach,
    target_prerequisite_refusal,
)
from world.combat.services.techniques.weakness_selection import (
    _maybe_create_weakness_selection_for_cast,
)
from world.combat.types import ActionOutcome, CombatTechniqueResult
from world.fatigue.services import apply_fatigue
from world.magic.constants import KindlingActKind

if TYPE_CHECKING:
    from collections.abc import Callable

    from world.checks.types import CheckResult
    from world.combat.models import CombatOpponent
    from world.combat.types import CombatTechniqueResolution
    from world.magic.models import Technique
    from world.magic.services.cast_observation import CastAudience
    from world.magic.types.magic_skills import CastCheck
    from world.quirks.types import OpenedCheckContext

    PerformCheckFn = Callable[..., CheckResult]


def _combat_cast_check(participant: CombatParticipant, technique: Technique) -> CastCheck | None:
    """What a combat cast of ``technique`` rolls for ``participant``, or None.

    None when the technique has no action_template (not configured for combat use) or no
    check resolves. Resolved once per cast: the pipeline rolls it and the deed award reads
    the same terms (#5394).
    """
    if technique.action_template is None:
        return None
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

    return resolve_cast_check(participant.character_sheet.character, technique)


def _run_combat_technique_pipeline(  # noqa: PLR0913 - the cast, its fatigue pool and its check
    participant: CombatParticipant,
    action: CombatRoundAction,
    technique: Technique,
    fatigue_category: str,
    offense_check_fn: PerformCheckFn | None,
    cast_check: CastCheck | None = None,
    *,
    check_context: OpenedCheckContext | None = None,
) -> CombatTechniqueResult:
    """Run the magic combat-technique pipeline for a single focused action.

    Rolls the cast check (check type plus the technique skill term and the Path's stats) via
    ``resolve_combat_technique``. ``cast_check`` is the check its caller already resolved
    (``_combat_cast_check``); without one it is resolved here. ``check_context`` is the
    player's opened check context for this action (#5381), passed on to the offense roll.
    Raises ``ActionDispatchError(TECHNIQUE_NOT_COMBAT_READY)`` if the technique has no
    action_template (not configured for combat use).
    """
    if cast_check is None:
        cast_check = _combat_cast_check(participant, technique)
    if cast_check is None:
        raise ActionDispatchError(ActionDispatchError.TECHNIQUE_NOT_COMBAT_READY)
    return _svc.resolve_combat_technique(
        participant=participant,
        action=action,
        fatigue_category=fatigue_category,
        cast_check=cast_check,
        offense_check_fn=offense_check_fn,
        check_context=check_context,
    )


def _open_action_check_context(
    participant: CombatParticipant,
    action: CombatRoundAction,
    cast_check: CastCheck | None,
) -> OpenedCheckContext | None:
    """Open the check context the declared action carries, as its roll happens (#5381).

    None when the action carries none, which is every action declared without one. The
    goal's bonus is drawn and the reverie taken here, never when the action was declared;
    with no reverie held by now the roll goes ahead without the lift. The stored context is
    deleted as it opens, so one declared action is one tagged check, on its first roll.

    An action the compulsion declared carries none: the player chose a context for the
    action they declared, not for the one they were forced into (the compulsion deletes the
    player's row, and its context with it, before declaring its own).
    """
    if cast_check is None or action.declared_by_compulsion:
        return None
    from world.quirks.check_context import open_stored_check_context  # noqa: PLC0415

    return open_stored_check_context(
        participant.character_sheet,
        check_type=cast_check.check_type,
        combat_round_action=action,
    )


def _release_action_check_context(opened: OpenedCheckContext | None) -> None:
    """Hand back what an opened check context took, for a cast that never rolled (#5381).

    A reverie is taken when the roll happens, so a cast stopped before its roll takes none.
    The action is over, so the context is not stored again.
    """
    if opened is None:
        return
    from world.quirks.check_context import release_check_context  # noqa: PLC0415

    release_check_context(opened)


def _settle_action_check_context(
    opened: OpenedCheckContext | None,
    action: CombatRoundAction,
    combat_result: CombatTechniqueResult | CombatTechniqueResolution | None,
) -> None:
    """Record the roll an opened check context rode, once the action's log row exists (#5381).

    The tagged check points at the row the action printed and the roll stored against it.
    In a scene whose role-play is not stored the row is not stored either, and no record is
    written. A cast that went off without rolling hands the reverie back.
    """
    if opened is None:
        return
    check = _technique_check(combat_result) if combat_result is not None else None
    if check is None:
        _release_action_check_context(opened)
        return
    from world.quirks.check_context import settle_check_context  # noqa: PLC0415

    settle_check_context(
        opened, check, interaction=action.interaction, ephemeral=action.interaction is None
    )


def _broadcast_fizzle_no_one_in_reach(
    participant: CombatParticipant, action: CombatRoundAction
) -> None:
    """Narrate a strike whose target left reach before the PC's slot (costs nothing).

    A concealed caster stays concealed: the line goes through the cast's own audience,
    and a strike that touched no one leaves nothing for the lower tiers to perceive.
    """
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        target_persona_for_round_action,
    )
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    target_persona = target_persona_for_round_action(action)
    broadcast_action_outcome(
        encounter=participant.encounter,
        narration=f"{active_persona_for_sheet(participant.character_sheet).name}'s strike "
        "finds no one in reach.",
        audience=action.cast_notice.audience,
        unattributed_narration="",
        target_personas=[target_persona] if target_persona is not None else None,
    )


def _broadcast_cast_stopped(
    participant: CombatParticipant,
    action: CombatRoundAction,
    technique: Technique,
    combat_result: CombatTechniqueResult,
) -> None:
    """Narrate a cast stopped before it went off, never as a miss (#4801).

    The Soulfray gate (a stage taken after the declaration, risk not accepted) or a
    pre-cast trigger stopped it: nothing was spent or rolled. The room hears that it
    faltered; the caster is told why.
    """
    if action.declared_by_compulsion:
        reason = "Your compulsion's strike faltered at the edge of Soulfray."
    elif combat_result.technique_use_result.soulfray_warning is not None:
        reason = (
            "Your Soulfray worsened before your turn and stopped the cast. "
            "Accept the Soulfray risk when you declare to cast through it."
        )
    else:
        reason = "Something here stopped your cast before it left your hands."
    _broadcast_cast_faltered(participant, action, technique, reason)


def _broadcast_cast_faltered(
    participant: CombatParticipant,
    action: CombatRoundAction,
    technique: Technique,
    reason: str,
) -> None:
    """Tell the room that a cast faltered before it went off, and its caster the ``reason``.

    For a cast that spent and rolled nothing: one stopped at its gates (#4801), or one whose
    target does not meet the technique's target prerequisites when its turn comes.
    """
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        target_persona_for_round_action,
    )
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        technique_display_name,
    )
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    character = participant.character_sheet.character
    actor = active_persona_for_sheet(participant.character_sheet).name
    target_persona = target_persona_for_round_action(action)
    broadcast_action_outcome(
        encounter=participant.encounter,
        narration=(
            f"{actor}’s {technique_display_name(character, technique)} falters "
            "before it can be cast."
        ),
        audience=action.cast_notice.audience,
        unattributed_narration="",
        target_personas=[target_persona] if target_persona is not None else None,
    )
    transaction.on_commit(lambda: character.msg(reason))


def _maybe_record_miss(
    participant: CombatParticipant,
    target: CombatOpponent | None,
    combat_result: CombatTechniqueResult | CombatTechniqueResolution,
) -> None:
    """An attack on an opponent that missed builds the attacker's intensity (#4858).

    ``target`` is the action's opponent: no opponent, no attack, no miss.
    """
    if target is None or not cast_missed(combat_result):
        return
    record_miss_intensity(participant)


def _resolve_pc_action(
    participant: CombatParticipant,
    action: CombatRoundAction,
    offense_check_fn: PerformCheckFn | None = None,
) -> ActionOutcome:
    """A PC's turn: the main action, then the Rally that takes their social action (#3771).

    The Rally resolves whatever became of the main action (a fizzle or a stopped cast), unless
    that action left the rallier unable to act. The outcome returned is the main action's.
    """
    from world.forms.services.study import study_after_cast  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    outcome = _resolve_pc_main_action(participant, action, offense_check_fn)
    # A study made with the sight this cast puts up reads now, in the same round (#5423).
    study_after_cast(participant, action)
    if rally_survives(action) and can_act(participant.character_sheet):
        _resolve_rally(participant, action)
    return outcome


def _resolve_pc_main_action(
    participant: CombatParticipant,
    action: CombatRoundAction,
    offense_check_fn: PerformCheckFn | None = None,
) -> ActionOutcome:
    """Resolve a single PC's focused action during round resolution.

    For non-combo actions, derives the offense_check_type from the declared
    technique's action_template. The check result's success_level scales damage:
    - success_level >= 2: full base_power
    - success_level == 1: half base_power
    - success_level <= 0: zero (miss)

    Raises ActionDispatchError(TECHNIQUE_NOT_COMBAT_READY) if the technique has
    no action_template (i.e. it has not been configured for combat use).

    Fatigue is applied after the action resolves (both combo and non-combo).
    """
    standalone_resolver = _STANDALONE_MANEUVER_RESOLVERS.get(action.maneuver)
    if standalone_resolver is not None:
        return standalone_resolver(participant, action)

    # CHARGE (#1843): closes distance to the declared opponent, THEN falls
    # through to the normal weapon-attack pipeline below (no early return) —
    # CHARGE augments a normal attack via CombatTechniqueResolver's injection of the
    # Charge to-hit and damage maneuver effects, it doesn't replace it.
    if action.maneuver == CombatManeuver.CHARGE:
        _resolve_charge_movement(participant, action)

    # YIELD ends a duel immediately: the yielding PC loses. Passives-only outcome;
    # _resolve_duel_completion is a no-op afterwards because the encounter is now
    # COMPLETED (yield_duel routes through complete_encounter).
    # Guard: only valid in a DUEL encounter — a YIELD in any other encounter type
    # is a no-op (treated like a passives-only round, same as COVER).
    if (
        action.maneuver == CombatManeuver.YIELD
        and participant.encounter.encounter_type == EncounterType.DUEL
    ):
        from world.combat.duels import yield_duel  # noqa: PLC0415

        yield_duel(participant)
        return ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label=str(participant))

    if action.maneuver == CombatManeuver.COVER and action.focused_ally_target is not None:
        # Covering an ally rolls nothing of its own; the Cover bonus lands on their flee.
        award_unrolled(participant, action, kind=KindlingActKind.AID, what="Covered", aids=True)

    return resolve_pc_technique(participant, action, offense_check_fn)


def _record_cast_aftermath(  # noqa: PLR0913 - one cast's result and what it feeds
    participant: CombatParticipant,
    action: CombatRoundAction,
    technique: Technique,
    target: CombatOpponent | None,
    combat_result: CombatTechniqueResult,
    cast_check: CastCheck | None,
    outcome: ActionOutcome,
    audience: CastAudience,
) -> None:
    """Put a cast that went off into ``outcome`` and feed what it earned or revealed.

    The damage it dealt and the opponent it critically hit go into ``outcome``. A miss, the
    deed's award, an entrance's dramatic moment, an insight and a weakness selection follow
    in that order. ``audience`` is who perceived the cast, for the two that announce.
    """
    outcome.damage_results.extend(combat_result.damage_results)
    if target is not None and cast_was_critical(combat_result):
        outcome.crit_opponent_id = target.pk
    _maybe_record_miss(participant, target, combat_result)
    award_for_technique_cast(participant, action, combat_result, cast_check)
    if action.from_entrance:
        _maybe_suggest_entrance_dramatic_moment(participant, combat_result)
    _maybe_produce_insight_for_cast(participant, combat_result, technique, audience=audience)
    _maybe_create_weakness_selection_for_cast(
        participant, combat_result, technique, target, action=action, audience=audience
    )


def resolve_pc_technique(
    participant: CombatParticipant,
    action: CombatRoundAction,
    offense_check_fn: PerformCheckFn | None = None,
) -> ActionOutcome:
    """Resolve a PC's declared technique at its declared target (the attack half).

    ``_resolve_pc_main_action`` reaches it after the maneuver dispatch; a waiting strike
    (#4608) calls it directly when it fires, so defenses, ramparts, fatigue, anima and
    the log line behave exactly as for any attack. Reach is re-checked live first: a
    target out of reach fizzles for free. So does a target that does not meet the
    technique's target prerequisites (#1793): the cast falters and the round goes on.
    """
    outcome = ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label=str(participant))
    outcome.participant_id = participant.pk

    technique = action.focused_action
    if technique is None:
        # Passives-only round (e.g. flee) — no focused action to resolve.
        return outcome

    outcome.effect_type_id = technique.effect_type_id

    # #4607: positions moved since the declaration (NPCs step in their own slots), so
    # reach is re-checked live, after any CHARGE movement and before the pipeline,
    # fatigue or anima. The player chose the target, so the action does not retarget.
    if finds_no_one_in_reach(participant, action, technique):
        _broadcast_fizzle_no_one_in_reach(participant, action)
        return outcome

    # Nothing asks the technique's target prerequisites at declaration, and a property can
    # come or go before this slot. A target that fails them fizzles this one cast for free,
    # as a target out of reach does; the round goes on for everybody else.
    refusal = target_prerequisite_refusal(participant, action, technique)
    if refusal is not None:
        _broadcast_cast_faltered(participant, action, technique, refusal)
        return outcome

    from world.magic.services.cast_observation import noticing_cast  # noqa: PLC0415

    with noticing_cast(action.cast_notice):
        return _work_technique(participant, action, technique, outcome, offense_check_fn)


def _work_technique(
    participant: CombatParticipant,
    action: CombatRoundAction,
    technique: Technique,
    outcome: ActionOutcome,
    offense_check_fn: PerformCheckFn | None,
) -> ActionOutcome:
    """Work a technique that found its target, and fill ``outcome`` with what it did."""
    target = action.focused_opponent_target
    fatigue_category = action.focused_category or ActionCategory.PHYSICAL

    # combat_result is only set on magic-pipeline paths; the combo rider
    # path produces no CombatTechniqueResult.
    combat_result: CombatTechniqueResult | None = None
    # #5381: the player's check context for this action, opened just before its roll.
    opened_context: OpenedCheckContext | None = None
    cast_check: CastCheck | None = None

    # Combo-upgraded actions still run the magic pipeline (the contributor's
    # own technique resolves normally), AND get the combo rider appended.
    # Non-combo actions run the pipeline as before. The only case where the
    # pipeline is skipped: combo-upgraded with no target (defeated opponent).
    # A combo upgrade must not suppress an ally-targeted technique.  Support
    # effects (heals, wards, and buffs) resolve through their normal geometry;
    # only an opponent target can receive the combo's damage rider.
    run_pipeline = (
        not action.combo_upgrade or target is not None or action.focused_ally_target is not None
    )
    # #4147: health before the blow, so a devastating action can be judged afterwards.
    health_before = dict(
        participant.encounter.opponents.filter(
            status=OpponentStatus.ACTIVE, allegiance=CombatAllegiance.ENEMY
        ).values_list("pk", "health")
    )
    if run_pipeline:
        # Resolved here so the deed award below reads the terms the cast rolled (#5394).
        cast_check = _combat_cast_check(participant, technique)
        opened_context = _open_action_check_context(participant, action, cast_check)
        combat_result = _svc._run_combat_technique_pipeline(  # noqa: SLF001 (test patch seam)
            participant,
            action,
            technique,
            fatigue_category,
            offense_check_fn,
            cast_check,
            check_context=opened_context,
        )
        # The non-attack path returns a CombatTechniqueResolution, which carries no use result.
        if (
            isinstance(combat_result, CombatTechniqueResult)
            and not combat_result.technique_use_result.confirmed
        ):
            # Stopped before it went off: like a fizzle, it costs nothing (#4801), and the
            # reverie the check context took for the roll goes back (#5381).
            _release_action_check_context(opened_context)
            _broadcast_cast_stopped(participant, action, technique, combat_result)
            return outcome

    # Who perceived this action; everything the action posts takes it from here (#5618).
    audience = action.cast_notice.audience
    if combat_result is not None:
        _record_cast_aftermath(
            participant,
            action,
            technique,
            target,
            combat_result,
            cast_check,
            outcome,
            audience,
        )

    # Combo rider: appended in addition to the pipeline result when the
    # action is combo-upgraded and the target is still in the fight.
    # The rider is the bonus of an attack that landed: a miss earns none (#5424).
    if action.combo_upgrade and target is not None and not cast_missed(combat_result):
        _apply_combo_rider(participant, action, target, outcome)

    # #4091 Decision 16: one break-attempt roll per opponent this action
    # harmed, against the combined pipeline + combo-rider damage. Must run
    # after both of the above and before the wind-up rider below (which is
    # not part of this blow's own pressure).
    _attempt_allegiance_breaks_for_action(participant, outcome)

    # Wind-up interception rider (#2637 design 4): a landing hit on a
    # winding-up opponent downgrades its telegraphed attack. No new button —
    # rides the existing damage-landed moment.
    if target is not None:
        _apply_windup_interception_rider(target, outcome, participant, audience=audience)

    # Apply fatigue after action resolves
    apply_fatigue(
        participant.character_sheet,
        fatigue_category,
        technique.anima_cost,
        action.effort_level,
    )

    _record_and_broadcast_pc_action(
        participant=participant,
        action=action,
        technique=technique,
        target=target,
        outcome=outcome,
        combat_result=combat_result,
        audience=audience,
    )
    # #5381: after the log row exists, so the tagged check points at it and at its roll.
    _settle_action_check_context(opened_context, action, combat_result)

    # Earned displays shake the enemy witnesses (#4147); the credit line follows the
    # action's own outcome line.
    _maybe_apply_spectacle_for_action(
        participant, technique, combat_result, outcome, health_before, audience=audience
    )

    # Nemesis/toxic-NPC-bond regard hook (#2039): a PC defeating a notable
    # (persona-backed) NPC opponent records a PC_FOILED_NPC_PLAN regard event.
    # A mook/persona-less opponent's defeat is deliberately a no-op — no
    # NpcRegard row is ever created for it.
    _maybe_record_npc_regard_on_defeat(participant, action, target, outcome)

    return outcome
