"""Shared condition-application service for technique casting.

Extracted from CombatTechniqueResolver._apply_conditions so that both combat
and standalone cast paths call identical code. Callers are responsible for
resolving targets before calling this function — the combat-vs-standalone
split is in target resolution, not in condition application.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import partial
import logging
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.utils import timezone

from world.checks.services import difficulty_points, perform_check_with_modifiers
from world.conditions.consent import NudgeOffer, hold_behaviour_changes
from world.conditions.services import (
    bulk_apply_conditions,
    get_condition_instance,
    remove_condition,
)
from world.conditions.types import (
    AppliedConditionResult,
    BulkConditionApplication,
    CastApplied,
    RemovedConditionResult,
)
from world.magic.constants import MagicActivity
from world.magic.models.techniques import TechniqueAppliedCondition
from world.magic.services.healing import HealRollInputs
from world.magic.services.magic_skills import activity_skill_terms
from world.magic.services.modifier_sizing import (
    CastLevelTable,
    VowStep,
    cast_strength,
    caster_vow_step,
    load_cast_level_table,
)

if TYPE_CHECKING:
    from decimal import Decimal

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import ExtraTraitTerm
    from world.covenants.types import FiredVowEffect
    from world.magic.models.techniques import Technique
    from world.magic.services.healing import CastRoll
    from world.scenes.models import Scene
    from world.vitals.models import Wound

logger = logging.getLogger(__name__)


def bonused_severity(severity: int, bonus: int) -> int:
    """``severity`` plus ``bonus``; a negative bonus never takes it below 1 (#4822)."""
    severity += bonus
    return max(1, severity) if bonus < 0 else severity


def bonused_duration(duration: int | None, bonus: int) -> int | None:
    """``duration`` plus ``bonus``; a row without a duration keeps none, and a negative bonus
    never takes a duration below 1 (#4822)."""
    if duration is None:
        return None
    duration += bonus
    return max(1, duration) if bonus < 0 else duration


def _build_bulk_applications_for_row(  # noqa: PLR0913
    *,
    row: Any,
    targets: Iterable[ObjectDB],
    is_team_lane_row: bool,
    effective_power: int,
    success_level: int,
    dest_id: int | None,
    pos_a_id: int | None,
    pos_b_id: int | None,
    severity_bonus: int,
    duration_bonus: int,
    level_table: CastLevelTable | None = None,
    vow_step: VowStep | None = None,
    target_bonus: Callable[[ObjectDB], tuple[int, int]] | None = None,
) -> list[BulkConditionApplication]:
    """Build BulkConditionApplication objects for one applied-condition row.

    Computes severity and duration per target, using the team-lane pricing path
    or the row's own formula depending on *is_team_lane_row*.

    Args:
        row: An applied-condition row (TechniqueAppliedCondition or compatible
            abstract-base instance) carrying ``condition``, ``compute_severity``,
            ``compute_duration_rounds``, and ``stack_count``.
        targets: Iterable of ``ObjectDB`` targets to apply the condition to.
        is_team_lane_row: Whether this row's condition rides the bounded
            team-damage-percent lane (uses ``priced_percent_severity`` instead of
            the row's authored severity formula).
        effective_power: The effective intensity from the cast.
        success_level: The check success level from the cast.
        dest_id: Cast-time destination position FK, or ``None``.
        pos_a_id: Cast-time position-A FK, or ``None``.
        pos_b_id: Cast-time position-B FK, or ``None``.
        severity_bonus: Flat amount added to a non-team-lane row's severity (#4581).
        duration_bonus: Flat rounds added to a row's duration when it has one (#4581).
            A negative bonus never takes severity or a duration below 1 (#4822).
            A team-lane row ignores both bonuses: its severity is priced against the
            landing target, and the lane is bounded.
        level_table: The cast power-to-level rows (#4594). Every application
            carries the cast's resolved level and the size its row picked, if any
            (``cast_strength``), so the condition's check modifiers read the value table.
        vow_step: The caster's vow size step (#4747, ``caster_vow_step``): its level
            and share in tenths, stamped only on a sized application. None for no
            step.
        target_bonus: The ``(severity, duration)`` the caster's modifiers add for the target a
            condition lands on (#4823), added to the flat bonuses above per target. A
            team-lane row ignores it as well. None for no per-target bonus.

    Returns:
        List of ``BulkConditionApplication`` objects, one per target.
    """
    from world.conditions.services import priced_percent_severity  # noqa: PLC0415

    modifier_level, modifier_size = cast_strength(
        row,
        effective_power=effective_power,
        success_level=success_level,
        table=level_table,
    )
    vow_level = vow_tenths = None
    if vow_step is not None and modifier_level is not None and modifier_size is not None:
        vow_level, vow_tenths = vow_step.level, vow_step.tenths
    applications: list[BulkConditionApplication] = []
    for target in targets:
        target_severity, target_duration = (
            target_bonus(target) if target_bonus is not None and not is_team_lane_row else (0, 0)
        )
        if is_team_lane_row:
            severity = priced_percent_severity(effective_power=effective_power, target=target)
        else:
            severity = bonused_severity(
                row.compute_severity(
                    effective_power=effective_power,
                    success_level=success_level,
                ),
                severity_bonus + target_severity,
            )
        duration = row.compute_duration_rounds(
            effective_power=effective_power,
            success_level=success_level,
        )
        if not is_team_lane_row:
            duration = bonused_duration(duration, duration_bonus + target_duration)
        applications.append(
            BulkConditionApplication(
                target=target,
                template=row.condition,
                severity=severity,
                duration_rounds=duration,
                stack_count=row.stack_count,
                cast_destination_id=dest_id,
                cast_position_a_id=pos_a_id,
                cast_position_b_id=pos_b_id,
                modifier_level=modifier_level,
                modifier_size=modifier_size,
                modifier_vow_level=vow_level,
                modifier_vow_tenths=vow_tenths,
                cast_success_level=success_level,
            )
        )
    return applications


def apply_technique_conditions(  # noqa: PLR0913 - cohesive condition-application params
    *,
    technique: Technique,
    success_level: int,
    effective_power: int,
    targets_by_kind: dict[str, list[ObjectDB]],  # noqa: OBJECTDB_PARAM
    source_character: ObjectDB,  # noqa: OBJECTDB_PARAM
    applied_condition_rows: Iterable | None = None,
    position_params: dict[str, int] | None = None,
    soulfray_consented: bool = False,
    severity_bonus: int = 0,
    duration_bonus: int = 0,
    target_bonus: Callable[[ObjectDB], tuple[int, int]] | None = None,
    offer: NudgeOffer | None = None,
    cast_applied: CastApplied | None = None,
) -> list[AppliedConditionResult]:
    """Apply authored applied-condition rows to pre-resolved targets.

    Iterates the applied-condition rows, skips rows whose ``minimum_success_level``
    exceeds *success_level*, and for each row applies the condition to every
    ``ObjectDB`` in ``targets_by_kind.get(row.target_kind, [])``.

    Severity and duration are computed via the row's formula methods using
    *effective_power* and *success_level* — EXCEPT for a row whose condition carries a
    team_damage_percent ``ConditionModifierEffect(scales_with_severity=True)``
    (#2643): that row's severity is instead computed per-target by
    ``world.conditions.services.priced_percent_severity``, priced against the
    landing target's level (works for either an ally-buff or an enemy-debuff — both
    ride the same bounded lane, see ``_apply_power_multiplier_stage``). The full
    batch is handed to ``bulk_apply_conditions`` in a single call and the results
    are mapped to ``AppliedConditionResult`` instances.

    Args:
        technique: The ``Technique`` being cast. Provenance — forwarded to
            ``bulk_apply_conditions`` as ``source_technique`` so the resulting
            condition instances point at the cast technique. (Also the default
            source of rows when ``applied_condition_rows`` is omitted.)
        success_level: The check success level (SL) from the cast roll.
        effective_power: The effective intensity (injected power + pull bumps).
        targets_by_kind: Mapping from ``ConditionTargetKind`` value (str) to a
            list of already-resolved ``ObjectDB`` targets.  Callers build this
            before calling here — target resolution differs between combat
            (``_resolve_condition_target``) and standalone casts.
        source_character: The caster's ``ObjectDB``.  Forwarded to
            ``bulk_apply_conditions`` as ``source_character``.
        applied_condition_rows: Optional override for the rows to apply. When
            ``None`` (the default for every original caller — combat + standalone
            casts), rows are read from ``technique.condition_applications``. When
            provided (the #1582 signature-bonus seam), the given rows are applied
            *as if* authored on the cast technique — they share the abstract
            ``AbstractAppliedCondition`` interface (``compute_severity`` /
            ``compute_duration_rounds`` / ``target_kind`` / ``stack_count``), and
            provenance still points at *technique*. SHARED with the technique's own
            conditions AND combat — keep the default branch byte-identical.
        soulfray_consented: The caster's consent, at cast time, to keep this batch's
            reactive cost and upkeep firing past zero anima at the price of Soulfray
            (#3573). Forwarded to ``bulk_apply_conditions`` and stamped onto every
            created ``ConditionInstance``.
        severity_bonus: Flat amount added to every non-team-lane row's computed
            severity (#4581, a vow's added effect riding the cast). Default 0.
        duration_bonus: Flat rounds added to every non-team-lane row's duration when
            it has one (#4581). Default 0. Team-lane rows ignore both bonuses.
        target_bonus: The ``(severity, duration)`` the caster's own modifiers add for each
            target a condition lands on (#4823), so an opponent scope reads who it lands on.
            Added to the flat bonuses per target. Default None. Team-lane rows ignore it.
        offer: Which part of the cast these rows come from (#5347): the technique itself
            (the default, ``None``), the caster's signature bonus, or a vow perk. Every
            behaviour-changing condition that newly lands on another player character is
            held for her answer (``world.conditions.consent.hold_behaviour_changes``) and the
            offer line names this part. The rest of the cast never waits for it.
        cast_applied: The cast's record of what it has applied (#5403). A cast shares one
            set between its technique, perk and vow rows, so a perk or vow row never
            replaces a sight the technique's own row just applied. None for a call that is
            the whole cast.

    Returns:
        List of ``AppliedConditionResult``, one per ``BulkConditionApplication``
        submitted, in the same order, each followed by one for every merge or transform
        result it landed (#5854).  Empty list when no rows pass the SL gate or all
        resolved target lists are empty.
    """
    if applied_condition_rows is None:
        rows = list(technique.condition_applications.select_related("condition").all())
    else:
        rows = list(applied_condition_rows)
    if not rows:
        return []

    # #2019/#2206: cast-time position FKs, stamped onto each BulkConditionApplication
    # so bulk_apply_conditions can set them on the created ConditionInstance BEFORE
    # emitting CONDITION_APPLIED — same-event reactive handlers (create_obstacle_on_
    # condition and siblings) read these off payload.instance synchronously, so
    # patching them on AFTER bulk_apply_conditions returns would be too late.
    dest_id = (position_params or {}).get("destination_position_id")
    pos_a_id = (position_params or {}).get("position_a_id")
    pos_b_id = (position_params or {}).get("position_b_id")

    from world.conditions.models import ConditionModifierEffect  # noqa: PLC0415
    from world.mechanics.constants import TEAM_DAMAGE_PERCENT_TARGET_NAME  # noqa: PLC0415

    level_table = load_cast_level_table()
    # #4747: the caster's vow size step, read once per cast and only when a row is sized.
    sized = any(isinstance(r, TechniqueAppliedCondition) and r.modifier_size for r in rows)
    vow_step = caster_vow_step(source_character, technique) if sized else None
    bulk_applications: list[BulkConditionApplication] = []
    for row in rows:
        if success_level < row.minimum_success_level:
            continue
        # #2643: the bounded team-damage-percent lane prices its severity from
        # effective_power + the buffed/debuffed target's level, instead of the row's
        # own authored severity formula — checked once per row (not per target).
        is_team_lane_row = ConditionModifierEffect.objects.filter(
            condition=row.condition,
            modifier_target__name=TEAM_DAMAGE_PERCENT_TARGET_NAME,
            scales_with_severity=True,
        ).exists()
        targets = targets_by_kind.get(row.target_kind, [])
        bulk_applications.extend(
            _build_bulk_applications_for_row(
                row=row,
                targets=targets,
                is_team_lane_row=is_team_lane_row,
                effective_power=effective_power,
                success_level=success_level,
                dest_id=dest_id,
                pos_a_id=pos_a_id,
                pos_b_id=pos_b_id,
                severity_bonus=severity_bonus,
                duration_bonus=duration_bonus,
                level_table=level_table,
                vow_step=vow_step,
                target_bonus=target_bonus,
            )
        )

    if not bulk_applications:
        return []

    started = timezone.now()
    bulk_results = bulk_apply_conditions(
        bulk_applications,
        source_character=source_character,
        source_technique=technique,
        soulfray_consented=soulfray_consented,
        cast_applied=cast_applied,
    )
    out: list[AppliedConditionResult] = []
    for app, result in zip(bulk_applications, bulk_results, strict=True):
        out.append(
            AppliedConditionResult(
                target=app.target,
                condition=app.template,
                severity_applied=app.severity,
                duration_rounds=app.duration_rounds,
                success=result.success,
                instance=result.instance,
            )
        )
        # A merge or transform result landed by this cast, held for consent like the rest.
        out.extend(
            AppliedConditionResult(
                target=app.target,
                condition=instance.condition,
                severity_applied=instance.severity,
                duration_rounds=instance.rounds_remaining,
                success=True,
                instance=instance,
            )
            for instance in result.applied_conditions
        )
    hold_behaviour_changes(
        out,
        since=started,
        offered_by=source_character,
        technique=technique,
        offer=offer or NudgeOffer(),
    )
    return out


def remove_technique_conditions(  # noqa: PLR0913 - cohesive condition-removal params
    *,
    technique: Technique,
    success_level: int,
    effective_power: int,
    targets_by_kind: dict[str, list[ObjectDB]],  # noqa: OBJECTDB_PARAM
    source_character: ObjectDB,  # noqa: OBJECTDB_PARAM
    removed_condition_rows: Iterable | None = None,
) -> list[RemovedConditionResult]:
    """Remove technique-authored conditions from pre-resolved targets (dispel/cleanse).

    The removal sibling of :func:`apply_technique_conditions`. Iterates all
    ``TechniqueRemovedCondition`` rows on *technique* and, for each row passing the
    cast success-level gate, attempts to strip the named condition from every
    ``ObjectDB`` in ``targets_by_kind.get(row.target_kind, [])``.

    Three independent gates per target, evaluated in order:
      1. Row cast-SL gate: ``success_level < row.minimum_success_level`` skips the row
         entirely (mirrors the apply path at ``condition_application.py``). A botched
         cast (SL 0) removes nothing; SL >= 1 passes the default.
      2. ``can_be_dispelled`` hard gate: a condition whose template has
         ``can_be_dispelled=False`` is a no-op (skipped, never an error).
      3. Opposed cure check: when ``row.condition.cure_check_type`` is set, rolls
         ``perform_check_with_modifiers(source_character, cure_check_type,
         cure_difficulty_level)``. Removal
         succeeds iff ``check_result.success_level > 0``; otherwise it is resisted (no-op
         for that target, cast continues). When ``cure_check_type`` is null, removal
         proceeds unconditionally (uncontested dispel).

    Delegates to :func:`world.conditions.services.remove_condition`, which handles
    stack decrement (``remove_all_stacks=False``), ``CONDITION_REMOVED`` emission,
    deferred-death resolution, and stories re-evaluation.

    Args:
        technique: The ``Technique`` whose ``removed_conditions`` rows are iterated.
        success_level: The cast technique's check success level (SL).
        effective_power: The effective intensity (injected power + pull bumps). Multiplied
            by ``row.cure_power_multiplier`` and added as ``extra_modifiers`` to the
            opposed cure check (Gate 3). Zero effect when the row's multiplier is 0
            (the default for every existing row) — exact back-compat.
        targets_by_kind: Mapping from ``ConditionTargetKind`` value (str) to resolved
            ``ObjectDB`` targets. Callers build this before calling.
        source_character: The caster's ``ObjectDB``, used as the opposed-cure-check
            roller.
        removed_condition_rows: Optional override for the rows to apply (#4581).
            ``None`` reads ``technique.removed_conditions`` as before; otherwise the
            given rows (anything exposing ``condition``, ``target_kind``,
            ``minimum_success_level``, ``remove_all_stacks`` and
            ``cure_power_multiplier``) are used instead. Provenance is unchanged: the
            caster rolls the cure check.

    Returns:
        List of ``RemovedConditionResult``, one per (row, target) attempted, in order.
        Empty when no rows pass the SL gate or all resolved target lists are empty.
    """
    if removed_condition_rows is None:
        rows = list(
            technique.removed_conditions.select_related(
                "condition", "condition__cure_check_type"
            ).all()
        )
    else:
        rows = list(removed_condition_rows)
    if not rows:
        return []

    # The dispel skill terms are the same for every row and target: read them once.
    dispel_terms = activity_skill_terms(MagicActivity.DISPELLING)
    out: list[RemovedConditionResult] = []
    for row in rows:
        # Gate 1: cast success-level gate (mirrors the apply path).
        if success_level < row.minimum_success_level:
            continue
        condition = row.condition
        targets = targets_by_kind.get(row.target_kind, [])
        out.extend(
            _attempt_removal(
                target=target,
                condition=condition,
                remove_all_stacks=row.remove_all_stacks,
                source_character=source_character,
                cure_power_multiplier=row.cure_power_multiplier,
                effective_power=effective_power,
                dispel_terms=dispel_terms,
            )
            for target in targets
        )
    return out


def _attempt_removal(  # noqa: PLR0913 - cohesive removal-attempt params
    *,
    target: ObjectDB,  # noqa: OBJECTDB_PARAM
    condition: Any,
    remove_all_stacks: bool,
    source_character: ObjectDB,  # noqa: OBJECTDB_PARAM
    cure_power_multiplier: Any,
    effective_power: int,
    dispel_terms: tuple[ExtraTraitTerm, ...],
) -> RemovedConditionResult:
    """Resolve gates 2-4 for one (target, condition) and perform the removal.

    ``dispel_terms`` are the ``DISPELLING`` skill terms the cure check adds, read once by
    the caller for the whole cast.
    """
    # Gate 2: can_be_dispelled hard gate.
    if not condition.can_be_dispelled:
        return RemovedConditionResult(
            target=target, condition=condition, success=False, skipped_reason="not_dispellable"
        )

    # Absent condition: nothing to remove.
    if get_condition_instance(target, condition) is None:
        return RemovedConditionResult(
            target=target, condition=condition, success=False, skipped_reason="not_present"
        )

    # Gate 3: opposed cure check (only when the condition defines one). Power scaling
    # (#3391) only ever helps here — cure_power_multiplier=0 (every row's default)
    # yields power_bonus=0, extra_modifiers=0, byte-identical to pre-#3391 behavior.
    cure_check_type = condition.cure_check_type
    if cure_check_type is not None:
        power_bonus = int(cure_power_multiplier * effective_power)
        check_result = perform_check_with_modifiers(
            source_character,
            cure_check_type,
            difficulty_points(condition.cure_difficulty_level),
            extra_modifiers=power_bonus,
            extra_traits=dispel_terms,
        )
        if check_result.success_level <= 0:
            return RemovedConditionResult(
                target=target, condition=condition, success=False, skipped_reason="resisted"
            )

    removed = remove_condition(target, condition, remove_all_stacks=remove_all_stacks)
    return RemovedConditionResult(
        target=target,
        condition=condition,
        success=removed,
        skipped_reason="" if removed else "not_present",
    )


@dataclass(frozen=True)
class _TreatmentContext:
    caster_sheet: Any
    scene: Scene
    candidate_threads: list
    effective_power: int
    #: The cast technique's name, which a patient reads (#3771).
    technique_name: str
    #: The cast roll a heal rides (#5424); None makes the treatment roll its own check.
    cast_roll: CastRoll | None = None
    #: The wound the caster named for each patient, keyed by the patient's object pk (#5436).
    chosen_wounds: Mapping[int, Wound] | None = None


@dataclass(frozen=True)
class _TreatmentAim:
    """What a treatment is aimed at on one patient (#5436).

    ``wound`` is the wound a mending treatment mends, and ``effect`` the condition (or
    pending alteration) it eases: None when the wound has no matching condition.
    """

    wound: Wound | None
    effect: Any


def _treatment_aim(
    treatment: Any, target: Any, target_sheet: Any, chosen: Wound | None
) -> _TreatmentAim | None:
    """What ``treatment`` is aimed at on ``target``, or None when it would skip them.

    A mending treatment (#5436) aims at the wound the caster named when it is the patient's and
    open, else the patient's most healable wound, and eases that wound's own condition when it
    matches the treatment. A patient with no open wound is treated as before: the treatment's
    matching condition, mending nothing. Any other treatment aims at its matching effect.
    """
    from world.conditions.services import (  # noqa: PLC0415
        treatment_effect_for_wound,
        treatment_mends_wounds,
    )
    from world.vitals.wounds import choose_mend_wound  # noqa: PLC0415

    if treatment_mends_wounds(treatment):
        wound = choose_mend_wound(target_sheet, chosen)
        if wound is not None:
            return _TreatmentAim(wound, treatment_effect_for_wound(treatment, wound))
    effect = _find_treatment_target_effect(treatment, target, target_sheet)
    return None if effect is None else _TreatmentAim(None, effect)


def _treat_technique_target(*, row: Any, target: ObjectDB, context: _TreatmentContext) -> Any:
    """Apply a row to one eligible target, or return None when it cannot be treated."""
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    target_sheet = CharacterSheet.objects.filter(character=target).first()
    if target_sheet is None:
        return None
    treatment = row.treatment_template
    chosen = (context.chosen_wounds or {}).get(target.pk)
    aim = _treatment_aim(treatment, target, target_sheet, chosen)
    if aim is None:
        return None
    bond_thread = _resolve_treatment_bond_thread(
        treatment, target, target_sheet, context.candidate_threads
    )
    if bond_thread is _BOND_NOT_FOUND:
        from world.conditions.exceptions import NoSupportingBondThread  # noqa: PLC0415

        tell_treatment_message(context.caster_sheet, NoSupportingBondThread.user_message)
        return None
    return _perform_treatment_for_target(
        treatment=treatment,
        target=target,
        caster_sheet=context.caster_sheet,
        target_sheet=target_sheet,
        scene=context.scene,
        target_effect=aim.effect,
        bond_thread=bond_thread,
        power_intensity=context.effective_power,
        mend_cap_fraction=row.mend_cap_fraction,
        treated_with=context.technique_name,
        cast_roll=context.cast_roll,
        mend_wound_target=aim.wound,
    )


def apply_technique_treatments(  # noqa: PLR0913 - cohesive condition-application params
    *,
    technique: Technique,
    success_level: int,
    effective_power: int,
    targets_by_kind: dict[str, list[ObjectDB]],  # noqa: OBJECTDB_PARAM
    source_character: ObjectDB,  # noqa: OBJECTDB_PARAM
    scene: Scene,
    treatment_rows: Iterable | None = None,
    cast_roll: CastRoll | None = None,
    chosen_wounds: Mapping[int, Wound] | None = None,
) -> list:
    """Perform technique-authored treatments on pre-resolved targets.

    Iterates all ``TechniqueTreatment`` rows on *technique*, skips rows whose
    ``minimum_success_level`` exceeds *success_level*, and for each row attempts
    ``perform_treatment`` on each target in
    ``targets_by_kind.get(row.target_kind, [])`` that carries the treatment's
    target condition. The row's ``mend_cap_fraction`` (#4600) goes with it: how
    far this technique (or vow row) may heal a wound, as a share of its damage.

    For each target:
      1. Finds the matching ``ConditionInstance`` / ``PendingAlteration`` via
         ``_condition_matches_treatment`` (handles PRIMARY, AFTERMATH, and
         PENDING_ALTERATION kinds — same helper the consent flow uses).
      2. If the treatment ``requires_bond``, resolves the caster's bond thread
         anchored to the target via ``_find_bond_thread``. If no bond thread
         is found, skips (no-op).
      3. Calls ``perform_treatment`` with ``skip_engagement_gate=True``.
      4. Catches ``TreatmentError`` subclasses — a treatment no-op does not
         abort the cast.

    Args:
        technique: The ``Technique`` whose ``treatments`` rows are iterated.
        success_level: The cast technique's check success level (SL).
        effective_power: The effective intensity (injected power + pull bumps). Forwarded
            to ``perform_treatment`` as ``power_intensity``, scaling the mend amount via
            ``treatment.mend_intensity_multiplier`` (0 by default — no effect).
        targets_by_kind: Mapping from ``ConditionTargetKind`` value (str) to
            resolved ``ObjectDB`` targets. Callers build this before calling.
        source_character: The caster's ``ObjectDB``, used as the treatment helper.
        scene: The active ``Scene``.
        treatment_rows: Optional override for the rows to perform (#4581). ``None``
            reads ``technique.treatments`` as before; otherwise the given rows
            (anything exposing ``treatment_template``, ``target_kind``,
            ``minimum_success_level`` and ``mend_cap_fraction``) are used. The
            caster stays the helper.
        cast_roll: The cast's own roll (#5424). A row that authors a mend rides it instead
            of rolling a treatment check: its grade and roll set the amount healed.
        chosen_wounds: The wound the caster named for each patient, keyed by the patient's
            object pk (#5436). A row that mends heals that wound when it is the patient's and
            open, else the patient's most healable one.

    Returns:
        List of ``TreatmentOutcome`` for successful treatments. Empty when no
        rows pass the SL gate or no targets carry matching conditions.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.magic.models import Thread  # noqa: PLC0415

    if treatment_rows is None:
        rows = list(technique.treatments.select_related("treatment_template").all())
    else:
        rows = list(treatment_rows)
    if not rows:
        return []

    caster_sheet = CharacterSheet.objects.get(character=source_character)

    # Pre-fetch the caster's threads for bond resolution (mirrors
    # get_treatment_candidates' candidate_threads pattern).
    candidate_threads = list(Thread.objects.filter(owner=caster_sheet, retired_at__isnull=True))

    treatment_context = _TreatmentContext(
        caster_sheet,
        scene,
        candidate_threads,
        effective_power,
        technique.name,
        cast_roll,
        chosen_wounds,
    )
    results: list = []
    for row in rows:
        if success_level < row.minimum_success_level:
            continue
        for target in targets_by_kind.get(row.target_kind, []):
            outcome = _treat_technique_target(row=row, target=target, context=treatment_context)
            if outcome is not None:
                results.append(outcome)

    return results


def heal_roll_inputs(
    *,
    technique: Technique,
    targets_by_kind: dict[str, list[ObjectDB]],  # noqa: OBJECTDB_PARAM
    source_character: ObjectDB,  # noqa: OBJECTDB_PARAM
    vow_effects: Iterable[FiredVowEffect] = (),
    chosen_wounds: Mapping[int, Wound] | None = None,
) -> HealRollInputs:
    """What the heal rows add to the cast roll, worked out before it is rolled.

    A heal makes only the cast roll (#5424), so the wound's difficulty, the caster's bond
    bonus with the patient and the Magical treatment skills, which a treatment used to roll
    with, are inputs to that one roll. The rows are the technique's own and the treatment rows
    of the vow effects riding the cast (``vow_effects``). One roll serves every patient: the
    hardest wound sets the difficulty, and the smallest bond bonus among the patients whose
    treatment authors one counts. A patient the treatment would skip (no wound to treat, no
    bond thread when one is required, no character sheet) adds nothing. A row that authors no
    mend adds nothing, and no such row at all returns the empty inputs, so the roll is the
    cast's own. A patient's wound is the one the caster named for them (``chosen_wounds``, keyed
    by the patient's object pk, #5436), else their most healable; its own condition, when it
    matches the treatment, sets the difficulty, and a wound with none rolls the treatment's own.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.conditions.services import treatment_mends  # noqa: PLC0415
    from world.magic.models import Thread  # noqa: PLC0415
    from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415

    rows = [
        *technique.treatments.select_related("treatment_template").all(),
        *(row for firing in vow_effects for row in firing.effect.cached_treatments),
    ]
    rows = [row for row in rows if treatment_mends(row.treatment_template)]
    if not rows:
        return HealRollInputs()
    caster_sheet = CharacterSheet.objects.get(character=source_character)
    candidate_threads = list(Thread.objects.filter(owner=caster_sheet, retired_at__isnull=True))
    # A vow row's SELF is always the caster, as ``apply_vow_effect_payloads`` maps it.
    targets = {**targets_by_kind, ConditionTargetKind.SELF: [source_character]}
    difficulties: list[int] = []
    bonuses: list[int] = []
    skills: list = []
    for row in rows:
        for target in targets.get(row.target_kind, []):
            terms = _patient_heal_terms(
                row.treatment_template,
                target,
                caster_sheet,
                candidate_threads,
                (chosen_wounds or {}).get(target.pk),
            )
            if terms is None:
                continue
            difficulties.append(terms.difficulty)
            if terms.bond_bonus is not None:
                bonuses.append(terms.bond_bonus)
            skills.extend(term for term in terms.skills if term not in skills)
    if not difficulties:
        return HealRollInputs()
    return HealRollInputs(
        difficulty_points=max(difficulties),
        extra_modifiers=min(bonuses, default=0),
        extra_traits=tuple(skills),
    )


@dataclass(frozen=True)
class _PatientHealTerms:
    """What one patient adds to a heal's cast roll (#5424)."""

    difficulty: int
    #: The caster's bond bonus with the patient; None when the treatment authors none.
    bond_bonus: int | None
    skills: tuple[ExtraTraitTerm, ...]


def _patient_heal_terms(
    treatment: Any, target: Any, caster_sheet: Any, candidate_threads: list, chosen: Wound | None
) -> _PatientHealTerms | None:
    """What ``target`` adds to the heal roll, or None when the treatment would skip them.

    A patient with no character sheet, no wound to treat, or no bond thread when the treatment
    requires one is skipped and adds nothing. ``chosen`` is the wound the caster named.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        _treatment_bond_bonus,
        _treatment_difficulty,
        _treatment_skill_terms,
    )

    target_sheet = CharacterSheet.objects.filter(character=target).first()
    if target_sheet is None:
        return None
    aim = _treatment_aim(treatment, target, target_sheet, chosen)
    if aim is None:
        return None
    bond = _resolve_treatment_bond_thread(treatment, target, target_sheet, candidate_threads)
    if bond is _BOND_NOT_FOUND:
        return None
    return _PatientHealTerms(
        difficulty=_treatment_difficulty(treatment, target, aim.effect),
        bond_bonus=(
            _treatment_bond_bonus(treatment, caster_sheet, target_sheet)
            if treatment.bonus_per_bond_depth > 0
            else None
        ),
        skills=tuple(_treatment_skill_terms(treatment, technique_driven=True)),
    )


def _find_treatment_target_effect(treatment: Any, target: Any, target_sheet: Any) -> Any:
    """Find the matching effect instance on the target for a treatment.

    Handles the PENDING_ALTERATION kind (queries ``PendingAlteration``) and
    the PRIMARY/AFTERMATH kinds (scans unresolved ``ConditionInstance`` rows
    via ``_condition_matches_treatment``).

    Args:
        treatment: The ``TechniqueTreatment`` template whose target_kind drives
            the lookup.
        target: The ``ObjectDB`` target object.
        target_sheet: The target's ``CharacterSheet``.

    Returns:
        The matching ``ConditionInstance`` or ``PendingAlteration``, or ``None``
        if no match is found.
    """
    from world.conditions.constants import TreatmentTargetKind  # noqa: PLC0415
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.conditions.services import _condition_matches_treatment  # noqa: PLC0415
    from world.magic.constants import PendingAlterationStatus  # noqa: PLC0415
    from world.magic.models import PendingAlteration  # noqa: PLC0415

    if treatment.target_kind == TreatmentTargetKind.PENDING_ALTERATION:
        return PendingAlteration.objects.filter(
            character=target_sheet,
            status=PendingAlterationStatus.OPEN,
        ).first()

    instances = ConditionInstance.objects.filter(
        target=target,
        resolved_at__isnull=True,
    ).select_related("condition")
    for inst in instances:
        if _condition_matches_treatment(treatment, inst):
            return inst
    return None


# Sentinel for "bond required but not found" — distinct from ``None`` (no bond
# required) so the caller can distinguish "skip this target" from "proceed
# without a bond".
_BOND_NOT_FOUND = object()


def _resolve_treatment_bond_thread(
    treatment: Any, target: Any, target_sheet: Any, candidate_threads: Any
) -> Any:
    """Resolve the caster's bond thread for a treatment target if required.

    Args:
        treatment: The ``TechniqueTreatment`` template (may set ``requires_bond``).
        target: The ``ObjectDB`` target (used for debug logging only).
        target_sheet: The target's ``CharacterSheet``.
        candidate_threads: Pre-fetched list of the caster's active ``Thread`` rows.

    Returns:
        The resolved bond ``Thread``, ``None`` if no bond is required, or
        ``_BOND_NOT_FOUND`` if a bond is required but none was found.
    """
    from world.conditions.services import _find_bond_thread  # noqa: PLC0415

    if not treatment.requires_bond:
        return None
    bond_thread = _find_bond_thread(candidate_threads, target_sheet)
    if bond_thread is None:
        logger.debug(
            "Technique treatment %s skipped for target %s: no bond thread found.",
            treatment.name,
            target,
        )
        return _BOND_NOT_FOUND
    return bond_thread


def tell_treatment_message(caster_sheet: CharacterSheet, user_message: str) -> None:
    """Tell the helper a line about a treatment they offered or their cast carried (#3771).

    A refusal sends ``TreatmentError.user_message``; a request that lapsed (#5363) sends its
    own line. Either goes out once the surrounding transaction commits.
    """
    transaction.on_commit(partial(caster_sheet.character.msg, user_message))


def _perform_treatment_for_target(  # noqa: PLR0913
    *,
    treatment: Any,
    target: Any,
    caster_sheet: Any,
    target_sheet: Any,
    scene: Scene | None,
    target_effect: Any,
    bond_thread: Any,
    power_intensity: int = 0,
    mend_cap_fraction: Decimal | None = None,
    treated_with: str = "",
    cast_roll: CastRoll | None = None,
    mend_wound_target: Wound | None = None,
) -> Any:
    """Perform a single treatment on a target, catching ``TreatmentError``.

    Args:
        treatment: The ``TechniqueTreatment`` template to perform.
        target: The ``ObjectDB`` target (used for error logging).
        caster_sheet: The caster's ``CharacterSheet`` (treatment helper).
        target_sheet: The target's ``CharacterSheet``.
        scene: The active ``Scene``.
        target_effect: The matched ``ConditionInstance`` or ``PendingAlteration``, or None
            for a wound with no matching condition (#5436).
        bond_thread: The resolved bond ``Thread``, or ``None`` if not required.
        power_intensity: The caster's effective intensity, forwarded to
            ``perform_treatment`` to scale the mend amount via
            ``treatment.mend_intensity_multiplier`` (default 0 — no effect).
        mend_cap_fraction: The payload row's share of a wound's damage this
            treatment may heal it to (#4600), forwarded to ``perform_treatment``.
            ``None`` means the never-to-full ceiling.
        treated_with: The technique name a patient reads when a place condition moves.
        cast_roll: The cast roll a heal rides (#5424), forwarded to ``perform_treatment``.
        mend_wound_target: The wound a mending treatment mends (#5436).

    Returns:
        The ``TreatmentOutcome`` on success, or ``None`` if the treatment
        raised a ``TreatmentError``: logged as a warning and told to the caster
        (#3771), no re-raise.
    """
    from world.conditions.exceptions import TreatmentError  # noqa: PLC0415
    from world.conditions.services import perform_treatment  # noqa: PLC0415
    from world.magic.services.place_conditions import tell_treatment_failed  # noqa: PLC0415

    try:
        outcome = perform_treatment(
            helper_sheet=caster_sheet,
            target_sheet=target_sheet,
            scene=scene,
            treatment=treatment,
            target_effect=target_effect,
            bond_thread=bond_thread,
            skip_engagement_gate=True,
            power_intensity=power_intensity,
            technique_driven=True,
            mend_cap_fraction=mend_cap_fraction,
            treated_with=treated_with,
            cast_roll=cast_roll,
            mend_wound_target=mend_wound_target,
        )
        # A success that moved a place condition told them inside perform_treatment; the
        # scene's own offer path tells a failure in its pose. A cast tells it here (#5363).
        if outcome.failed:
            tell_treatment_failed(caster_sheet, target_sheet, treated_with)
        return outcome
    except TreatmentError as exc:
        logger.warning(
            "Technique treatment %s failed for target %s: %s",
            treatment.name,
            target,
            exc,
        )
        tell_treatment_message(caster_sheet, exc.user_message)
        return None
