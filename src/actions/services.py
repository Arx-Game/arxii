"""Service functions for action resolution."""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.constants import Pipeline, PlayerDecision, ResolutionPhase
from actions.types import (
    PendingActionResolution,
    SceneActionResult,
    StepResult,
    WeightedConsequence,
    _entry_to_weighted,
)
from world.checks.consequence_resolution import (
    apply_resolution,
    select_consequence_from_result,
)
from world.checks.services import mirrored_outcome, perform_check
from world.checks.types import PendingResolution, ResolutionContext
from world.conditions.services import (
    contributing_condition_ids,
    spend_conditions_by_id,
    spend_contributing_conditions,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from actions.models import ConsequencePool
    from actions.models.action_templates import ActionTemplate, ActionTemplateGate
    from actions.models.consequence_pools import ConsequencePoolEntry
    from world.checks.models import CheckType
    from world.checks.types import CheckResult, ExtraTraitTerm, ModifierBreakdown
    from world.mechanics.types import AppliedEffect


def merge_pool_entries(
    own_entries: list[ConsequencePoolEntry],
    parent_entries: list[ConsequencePoolEntry] | None,
) -> list[WeightedConsequence]:
    """Single-depth pool inheritance over already-fetched entries; runs no query.

    ``parent_entries`` is ``None`` for a pool with no parent. The parent's
    non-excluded rows come first; the child then drops a row (``is_excluded``),
    reweights one (``weight_override`` on a row the parent already has) or adds
    its own. Shared by ``get_effective_consequences`` (one pool) and
    ``world.magic.services.soulfray.soulfray_ladder_summary`` (a whole ladder in
    one entries query), so the draw and the authoring surfaces read one rule.
    """
    if parent_entries is None:
        return _entries_to_weighted(own_entries)

    merged: dict[int, WeightedConsequence] = {}
    for entry in parent_entries:
        if not entry.is_excluded:
            merged[entry.consequence_id] = _entry_to_weighted(entry)

    for entry in own_entries:
        cid = entry.consequence_id
        if entry.is_excluded:
            merged.pop(cid, None)
        elif cid in merged:
            if entry.weight_override is not None:
                merged[cid] = _entry_to_weighted(entry)
        else:
            merged[cid] = _entry_to_weighted(entry)

    return list(merged.values())


def get_effective_consequences(pool: ConsequencePool) -> list[WeightedConsequence]:
    """Resolve pool inheritance into a flat list of weighted consequences.

    For pools without a parent, returns the pool's own entries. For child
    pools, starts with the parent's entries, then applies the child's
    modifications (additions, exclusions, weight overrides); see
    ``merge_pool_entries``.
    """
    # Ordered, so a wheel lists a level's outcomes in the same order on every draw.
    entries = list(pool.entries.select_related("consequence__outcome_tier").order_by("pk"))
    if pool.parent_id is None:
        return merge_pool_entries(entries, None)
    parent_entries = list(
        pool.parent.entries.select_related("consequence__outcome_tier").order_by("pk")
    )
    return merge_pool_entries(entries, parent_entries)


def _entries_to_weighted(
    entries: list[ConsequencePoolEntry],
) -> list[WeightedConsequence]:
    """Convert pool entries to WeightedConsequence list, skipping excluded."""
    return [_entry_to_weighted(e) for e in entries if not e.is_excluded]


# ---------------------------------------------------------------------------
# Resolution Pipeline
# ---------------------------------------------------------------------------


def start_action_resolution(  # noqa: PLR0913
    character: ObjectDB,
    template: ActionTemplate,
    target_difficulty: int,
    context: ResolutionContext,
    extra_modifiers: int = 0,
    *,
    check_type: CheckType | None = None,
    effort_level: str | None = None,
    extra_traits: Sequence[ExtraTraitTerm] = (),
    breakdown: ModifierBreakdown | None = None,
    outcome_lift: int = 0,
) -> PendingActionResolution:
    """Start an action resolution pipeline and run it to completion or pause.

    For SINGLE pipelines: runs the main check, selects and applies consequences,
    returns COMPLETE.

    For GATED pipelines: processes gates in order, then main step. May pause
    with awaiting_confirmation=True if a gate pool holds a consequence that
    could kill the character (``killing_consequence_ids``).

    ``extra_modifiers`` is a roller-side point bonus applied to the main check
    (e.g. a chosen specialization). Gates are unaffected.

    ``effort_level`` (#3066): the caller's EffortLevel string value, threaded
    straight into the main check's own ``perform_check`` call rather than
    pre-folded into ``extra_modifiers`` — callers must NOT also fold
    ``EFFORT_CHECK_MODIFIER`` into ``extra_modifiers`` themselves, or the roll
    bonus double-counts. ``None`` (the default) is byte-identical to before
    #3066. Also drives ``perform_check``'s own check-based development-point
    accrual (#3039). Gates are unaffected, matching ``extra_modifiers``.

    ``extra_traits`` (#4450): skill terms the main check adds at call time, passed to
    ``perform_check`` and stored on the pending record so a GATED resume rolls the same
    terms. Gates are unaffected. ``()`` (the default) leaves every roll unchanged.

    ``breakdown``: the modifier breakdown the caller gathered for the main check. It is
    passed to ``perform_check`` (which carries it onto the result and does not read it) and
    stored on the pending record so a GATED resume carries the same one. ``None`` (the
    default) records no breakdown.

    ``outcome_lift`` (#5381): how many tiers the main check's result is lifted after it
    lands (1 when the roller spent a reverie), passed to ``perform_check`` and stored on
    the pending record so a GATED resume lifts the same roll. Gates are unaffected. ``0``
    (the default) lifts nothing.
    """
    pending = PendingActionResolution(
        template_id=template.pk,
        character_id=character.pk,
        target_difficulty=target_difficulty,
        resolution_context_data={
            "character_id": character.pk,
            "challenge_instance_id": (
                context.challenge_instance.pk if context.challenge_instance else None
            ),
        },
        current_phase=ResolutionPhase.GATE_PENDING,
        extra_modifiers=extra_modifiers,
        effort_level=effort_level,
        extra_traits=tuple(extra_traits),
        breakdown=breakdown,
        outcome_lift=outcome_lift,
    )

    if template.pipeline == Pipeline.GATED:
        gates = list(template.gates.order_by("step_order"))
        for gate in gates:
            # Check for dangerous consequences before running
            if gate.consequence_pool_id and _pool_can_kill(
                character, gate.consequence_pool, has_target=context.target is not None
            ):
                pending.awaiting_confirmation = True
                return pending

            gate_result = _run_gate(character, gate, target_difficulty, context)
            pending.gate_results.append(gate_result)

            gate_failed = (
                gate_result.check_result.success_level <= 0
                if gate_result.check_result.outcome
                else True
            )

            if gate_failed and gate.failure_aborts:
                pending.current_phase = ResolutionPhase.GATE_RESOLVED
                return pending

    pending.current_phase = ResolutionPhase.MAIN_PENDING
    # Override applies to the immediate main step (SINGLE pipeline); GATED continuation
    # via advance_resolution keeps template.check_type — no cast uses GATED.
    main_result = _run_main_step(
        character,
        template,
        target_difficulty,
        context,
        extra_modifiers,
        check_type=check_type,
        effort_level=effort_level,
        extra_traits=extra_traits,
        breakdown=breakdown,
        outcome_lift=outcome_lift,
    )
    pending.main_result = main_result
    pending.current_phase = ResolutionPhase.MAIN_RESOLVED

    # Context pools skipped for MVP — will integrate in Task 10
    pending.current_phase = ResolutionPhase.COMPLETE
    return pending


def start_resisted_action_resolution(  # noqa: PLR0913 - mirrors start_action_resolution
    *,
    initiator: ObjectDB,
    resister: ObjectDB,
    template: ActionTemplate,
    target_difficulty: int,
    context: ResolutionContext,
    effort_level: str | None,
    extra_modifiers: int = 0,
    breakdown: ModifierBreakdown | None = None,
) -> PendingActionResolution:
    """Resolve an action whose target rolls instead of its actor (#4418).

    When an NPC acts on a PC, the PC rolls the template's ``resist_check_type`` against
    ``target_difficulty`` (the NPC's rating, computed by the caller) and the NPC never
    rolls. The PC's outcome is mirrored (``mirrored_outcome``) to the NPC's side, and that
    mirrored result drives the template's own consequence pool, exactly as the NPC's own
    roll would have. The resister's own unmirrored roll rides on
    ``main_result.rolled_check_result`` for the wheel. ``effort_level`` and
    ``extra_modifiers`` are the resister's. Main step only: gates are not run. ``breakdown``
    is the resister's gathered modifier breakdown, carried onto both rolls' results.
    """
    pending = PendingActionResolution(
        template_id=template.pk,
        character_id=initiator.pk,
        target_difficulty=target_difficulty,
        resolution_context_data={
            "character_id": initiator.pk,
            "challenge_instance_id": (
                context.challenge_instance.pk if context.challenge_instance else None
            ),
        },
        current_phase=ResolutionPhase.MAIN_PENDING,
        extra_modifiers=extra_modifiers,
        effort_level=effort_level,
    )
    resist_result = perform_check(
        resister,
        template.resist_check_type,
        target_difficulty,
        extra_modifiers=extra_modifiers,
        effort_level=effort_level,
        breakdown=breakdown,
    )
    mirrored = resist_result.with_outcome(
        mirrored_outcome(resist_result.outcome) if resist_result.outcome else None
    )
    allowed = context.allow_main_consequences is None or context.allow_main_consequences(
        resist_result
    )
    pool = template.consequence_pool if allowed else None
    consequences = get_effective_consequences(pool) if pool is not None else []
    if consequences:
        pending_resolution = select_consequence_from_result(initiator, mirrored, consequences)
        applied = apply_resolution(pending_resolution, context)
    else:
        pending_resolution = PendingResolution(
            check_result=mirrored,
            selected_consequence=None,  # type: ignore[arg-type]
        )
        applied = []
    pending.main_result = _build_step_result(
        "main", pending_resolution, applied, template.consequence_pool_id if allowed else None
    )
    # The wheel spins the resister's own roll on their own chart, never the mirror.
    pending.main_result.rolled_check_result = resist_result
    pending.main_result.roller_sheet_id = resister.pk
    pending.current_phase = ResolutionPhase.COMPLETE
    return pending


def _resume_remaining_gates(
    pending: PendingActionResolution,
    context: ResolutionContext,
    template: ActionTemplate,
) -> bool:
    """Run the gates that had not been reached yet; True if one aborted the pipeline.

    Picks up at the gate after the last recorded result, so a resumed pipeline
    never re-rolls a gate the player already saw. A gate with no outcome counts
    as failed.
    """
    gates = list(template.gates.order_by("step_order"))
    for gate in gates[len(pending.gate_results) :]:
        gate_result = _run_gate(context.character, gate, pending.target_difficulty, context)
        pending.gate_results.append(gate_result)
        gate_failed = (
            gate_result.check_result.success_level <= 0
            if gate_result.check_result.outcome
            else True
        )
        if gate_failed and gate.failure_aborts:
            pending.current_phase = ResolutionPhase.GATE_RESOLVED
            return True
    return False


def _resume_confirmed(
    pending: PendingActionResolution, context: ResolutionContext
) -> PendingActionResolution:
    """Continue a pipeline the player just confirmed, from wherever it paused."""
    from actions.models import ActionTemplate  # noqa: PLC0415

    pending.awaiting_confirmation = False
    template = ActionTemplate.objects.get(pk=pending.template_id)

    if pending.current_phase == ResolutionPhase.GATE_PENDING and _resume_remaining_gates(
        pending, context, template
    ):
        return pending

    # Gates passed, or there were none left: run the main step.
    if pending.main_result is None:
        pending.current_phase = ResolutionPhase.MAIN_PENDING
        pending.main_result = _run_main_step(
            context.character,
            template,
            pending.target_difficulty,
            context,
            pending.extra_modifiers,
            effort_level=pending.effort_level,
            extra_traits=pending.extra_traits,
            breakdown=pending.breakdown,
            outcome_lift=pending.outcome_lift,
        )
        pending.current_phase = ResolutionPhase.MAIN_RESOLVED
        # The main check just rolled with the condition terms the caller folded into
        # ``extra_modifiers``: spend them now, once (#4584).
        spend_conditions_by_id(pending.contributing_condition_ids)
        pending.contributing_condition_ids = ()

    pending.current_phase = ResolutionPhase.COMPLETE
    return pending


def spend_or_defer_condition_uses(
    pending: PendingActionResolution, breakdown: ModifierBreakdown
) -> None:
    """Spend the once-only terms of ``breakdown`` if ``pending`` rolled its main check (#4584).

    Call after ``start_action_resolution`` with the breakdown whose total was passed as
    ``extra_modifiers``. A resolution that rolled spends at once. One that paused or was
    aborted before its main check keeps the ids on ``contributing_condition_ids``, so the
    resume spends them when (and only when) it rolls; an aborted one never does.
    """
    if pending.main_result is not None:
        spend_contributing_conditions(breakdown)
        return
    pending.contributing_condition_ids = contributing_condition_ids(breakdown)


def advance_resolution(
    pending: PendingActionResolution,
    context: ResolutionContext,
    player_decision: str | None = None,
) -> PendingActionResolution:
    """Resume a paused pipeline after player decision.

    Called when the pipeline was paused (awaiting_confirmation or
    awaiting_intervention). Resumes from where it left off.

    Supported decisions:
      - "confirm": clear awaiting flag, continue the pipeline
      - "abort": set phase to COMPLETE, return without further resolution
      - "reroll": re-run consequence selection on the current step
    """
    if player_decision == PlayerDecision.ABORT:
        pending.awaiting_confirmation = False
        pending.awaiting_intervention = False
        pending.current_phase = ResolutionPhase.COMPLETE
        return pending

    if player_decision == PlayerDecision.CONFIRM and pending.awaiting_confirmation:
        return _resume_confirmed(pending, context)

    if player_decision == PlayerDecision.REROLL:
        pending.awaiting_intervention = False
        # Re-run consequence selection is a future feature placeholder
        # For now, just continue
        pending.current_phase = ResolutionPhase.COMPLETE
        return pending

    return pending


# ---------------------------------------------------------------------------
# Pipeline helper functions
# ---------------------------------------------------------------------------


def _run_gate(
    character: ObjectDB,
    gate: ActionTemplateGate,
    difficulty: int,
    context: ResolutionContext,
) -> StepResult:
    """Run a single gate check step."""
    check_result = perform_check(character, gate.check_type, difficulty)

    if gate.consequence_pool_id:
        consequences = get_effective_consequences(gate.consequence_pool)
        if consequences:
            pending_resolution = select_consequence_from_result(
                character, check_result, consequences
            )
            applied = apply_resolution(pending_resolution, context)
            return _build_step_result(
                f"gate:{gate.gate_role}", pending_resolution, applied, gate.consequence_pool_id
            )

    return _build_step_result(
        f"gate:{gate.gate_role}",
        PendingResolution(check_result=check_result, selected_consequence=None),  # type: ignore[arg-type]
        [],
        None,
    )


def _run_main_step(  # noqa: PLR0913
    character: ObjectDB,
    template: ActionTemplate,
    difficulty: int,
    context: ResolutionContext,
    extra_modifiers: int = 0,
    *,
    check_type: CheckType | None = None,
    effort_level: str | None = None,
    extra_traits: Sequence[ExtraTraitTerm] = (),
    breakdown: ModifierBreakdown | None = None,
    outcome_lift: int = 0,
) -> StepResult:
    """Run the main resolution step."""
    check_result = perform_check(
        character,
        check_type or template.check_type,
        difficulty,
        extra_modifiers=extra_modifiers,
        effort_level=effort_level,
        extra_traits=extra_traits,
        breakdown=breakdown,
        outcome_lift=outcome_lift,
    )

    allowed = context.allow_main_consequences is None or context.allow_main_consequences(
        check_result
    )
    if not allowed or template.consequence_pool is None:
        return _build_step_result(
            "main",
            PendingResolution(check_result=check_result, selected_consequence=None),  # type: ignore[arg-type]
            [],
            None,
        )

    consequences = get_effective_consequences(template.consequence_pool)

    if consequences:
        pending_resolution = select_consequence_from_result(character, check_result, consequences)
        applied = apply_resolution(pending_resolution, context)
        return _build_step_result("main", pending_resolution, applied, template.consequence_pool_id)

    return _build_step_result(
        "main",
        PendingResolution(check_result=check_result, selected_consequence=None),  # type: ignore[arg-type]
        [],
        template.consequence_pool_id,
    )


def _run_context_pools(
    character: ObjectDB,
    check_result: CheckResult,
    context: ResolutionContext,
) -> list[StepResult]:
    """Run context consequence pools based on location Properties.

    Queries ContextConsequencePool for rider pools (check_type=null) matching
    Properties on the character's location, then selects consequences using
    the main step's check result.
    """
    from world.mechanics.models import ContextConsequencePool  # noqa: PLC0415

    location = context.location
    if location is None:
        return []

    context_pools = ContextConsequencePool.objects.filter(
        property__object_properties__object=location,
        check_type__isnull=True,
    ).select_related("consequence_pool")

    results: list[StepResult] = []
    for ctx_pool in context_pools:
        consequences = get_effective_consequences(ctx_pool.consequence_pool)
        if not consequences:
            continue
        pending_resolution = select_consequence_from_result(character, check_result, consequences)
        applied = apply_resolution(pending_resolution, context)
        results.append(
            _build_step_result(
                f"context:{ctx_pool.property.name}",
                pending_resolution,
                applied,
                ctx_pool.consequence_pool_id,
            )
        )

    return results


def gate_consequences(template: ActionTemplate) -> list[WeightedConsequence]:
    """The consequences of a GATED template's gate pools; none for any other pipeline.

    These are rolled before the main check, so a check card reads them for what can kill.
    """
    if template.pipeline != Pipeline.GATED:
        return []
    return [
        row
        for gate in template.gates.order_by("step_order")
        if gate.consequence_pool_id
        for row in get_effective_consequences(gate.consequence_pool)
    ]


def _pool_can_kill(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the roller, as the pipeline takes it
    pool: ConsequencePool,
    *,
    has_target: bool,
) -> bool:
    """Whether any effective consequence in the pool could kill ``character``, as the card says."""
    from world.checks.display import killing_consequence_ids  # noqa: PLC0415

    rows = get_effective_consequences(pool)
    return bool(killing_consequence_ids(character, rows, has_target=has_target))


def _build_step_result(
    step_label: str,
    pending_resolution: PendingResolution,
    applied_effects: list[AppliedEffect],
    consequence_pool_id: int | None,
) -> StepResult:
    """Build a StepResult from intermediate resolution data."""
    consequence = pending_resolution.selected_consequence
    consequence_id = consequence.pk if consequence else None
    effect_ids = [
        ae.created_instance.pk
        for ae in applied_effects
        if ae.applied and ae.created_instance and hasattr(ae.created_instance, "pk")
    ]

    return StepResult(
        step_label=step_label,
        check_result=pending_resolution.check_result,
        consequence_id=consequence_id,
        consequence_pool_id=consequence_pool_id,
        applied_effect_ids=effect_ids if effect_ids else None,
        hidden_consequence_ids=pending_resolution.hidden_ids,
    )


# ---------------------------------------------------------------------------
# Scene Action Resolution
# ---------------------------------------------------------------------------


def resolve_scene_action(
    *,
    character: ObjectDB,
    action_template: ActionTemplate | None,
    action_key: str,
    difficulty: int,
) -> SceneActionResult:
    """Resolve a scene-based action check using an ActionTemplate.

    Uses the template's check_type FK to call perform_check(). Returns
    a SceneActionResult with the check outcome.

    Args:
        character: The character performing the action.
        action_template: The ActionTemplate defining this action's check type.
        action_key: Display key for the action (used in result messages).
        difficulty: The numeric difficulty value.

    Returns:
        SceneActionResult with check outcome.
    """
    if action_template is None:
        return SceneActionResult(
            success=False,
            action_key=action_key,
            difficulty=difficulty,
            message=f"No action template for '{action_key}'.",
        )

    check_result = perform_check(
        character, action_template.check_type, target_difficulty=difficulty
    )

    return SceneActionResult(
        success=check_result.success_level > 0,
        action_key=action_key,
        difficulty=difficulty,
        message=f"{action_template.name}: {check_result.outcome_name}",
        check_outcome=check_result.outcome_name,
    )
