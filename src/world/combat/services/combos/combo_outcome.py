"""Processing combo outcomes and riders."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from django.db.models import F, Sum

from world.combat import services as _svc
from world.combat.constants import OpponentStatus
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    ComboDefinition,
    ComboLearning,
)
from world.combat.types import ActionOutcome

if TYPE_CHECKING:
    from world.magic.services.cast_observation import CastAudience
    from world.scenes.models import Persona

# ---------------------------------------------------------------------------
# Combo post-resolution: fused narration + discovery + use-count
# ---------------------------------------------------------------------------


def _group_combo_outcomes(
    action_outcomes: list[ActionOutcome],
) -> dict[int, list[tuple[ActionOutcome, CombatParticipant]]]:
    """Group ``action_outcomes`` by ``combo_used``, resolving each participant.

    Extracted from ``_process_combo_outcomes`` (S3776) — same grouping pass,
    same behavior, just named on its own.
    """
    combo_groups: dict[int, list[tuple[ActionOutcome, CombatParticipant]]] = defaultdict(list)
    for outcome in action_outcomes:
        if outcome.combo_used is not None and outcome.participant_id is not None:
            participant = (
                CombatParticipant.objects.filter(pk=outcome.participant_id)
                .select_related("character_sheet__character")
                .first()
            )
            if participant is not None:
                combo_groups[outcome.combo_used.pk].append((outcome, participant))
    return combo_groups


def _broadcast_combo_finisher_narration(
    combo: ComboDefinition,
    group: list[tuple[ActionOutcome, CombatParticipant]],
    round_number: int,
    encounter: CombatEncounter,
) -> None:
    """Broadcast the joint finisher narration for one multi-contributor combo group.

    The line names every contributor, so with a hidden cast among them it reaches only those
    ``_combo_line_audience`` gives (#5618).
    """
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        render_combo_finisher_narration,
    )
    from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

    # Persona display name, not str(CombatParticipant) -> str(CharacterSheet)
    # ("Sheet for {key}") -- #4091 fix round 3.
    persona_names = persona_names_for_sheets(p.character_sheet_id for _, p in group)
    contributor_labels = [
        persona_names.get(p.character_sheet_id, p.character_sheet.character.key) for _, p in group
    ]
    total_damage = sum(dr.damage_dealt for outcome, _ in group for dr in outcome.damage_results)
    # Determine target label from the first outcome's action.
    target_label = None
    actions = [
        CombatRoundAction.objects.filter(
            participant=participant,
            round_number=round_number,
        ).first()
        for _outcome, participant in group
    ]
    for action in actions:
        if action and action.focused_opponent_target_id:
            target_label = action.focused_opponent_target.name
            break

    signature_clause = _signature_clause_for(combo)
    narration = render_combo_finisher_narration(
        combo_name=combo.name,
        contributor_labels=contributor_labels,
        target_label=target_label,
        total_damage=total_damage,
        signature_clause=signature_clause,
    )
    broadcast_action_outcome(
        encounter=encounter,
        narration=narration,
        audience=_combo_line_audience(group, actions),
    )


def _combo_line_audience(
    group: list[tuple[ActionOutcome, CombatParticipant]],
    actions: list[CombatRoundAction | None],
) -> CastAudience | None:
    """Who may read a line naming every contributor; ``None`` is the whole room.

    With a hidden cast among them: those who saw every hidden caster, and the contributors,
    who already know each other from the combo picker.
    """
    from world.magic.services.cast_observation import (  # noqa: PLC0415
        CastAudience,
        audience_of_resolved_action,
    )
    from world.scenes.services import personas_for_sheets  # noqa: PLC0415

    personas = personas_for_sheets([p.character_sheet_id for _, p in group])
    hidden: list[set[Persona]] = []
    for (_outcome, participant), action in zip(group, actions, strict=True):
        persona = personas.get(participant.character_sheet_id)
        if persona is None:
            continue
        audience = audience_of_resolved_action(action, persona)
        if audience is not None:
            hidden.append(set(audience.full))
    if not hidden:
        return None
    readers = set.intersection(*hidden) | set(personas.values())
    return CastAudience(concealed=True, full=list(readers), vague=[], effect_only=[])


def _advance_set_ups(action_outcomes: list[ActionOutcome]) -> None:
    """Each landed set-up moves its actor's build-up for the finisher forward (#5424).

    Run in the round's post-pass, after every action has resolved, so the build-up a
    contributor carried into the round is what decided whether the finisher could fire.
    """
    from world.combat.services.combos.combo_progress import advance_progress  # noqa: PLC0415

    for outcome in action_outcomes:
        if outcome.combo_set_up is None or outcome.participant_id is None:
            continue
        participant = CombatParticipant.objects.select_related("character_sheet__character").get(
            pk=outcome.participant_id
        )
        advance_progress(participant.character_sheet.character, outcome.combo_set_up)


def _process_combo_outcomes(
    action_outcomes: list[ActionOutcome],
    encounter: CombatEncounter,
    round_number: int,  # reserved for future round-scoped narration
) -> list[ActionOutcome]:
    """Post-resolution pass: group combo outcomes, fire narration + discovery.

    Called from ``resolve_round`` after ``_resolve_actions`` returns and
    before ``assess_break_bar``. For each distinct combo that fired:

    1. Broadcast a joint finisher narration naming all contributors (if ≥2).
    2. Fire the discovery ceremony for first-ever triggers.
    3. Increment each contributor's ``ComboLearning.use_count``.
    4. Check for signature flourish unlock.
    5. A finisher that fired uses up its contributors' build-up, and each landed set-up
       moves its actor's build-up forward (#5424).

    Single-contributor combos keep the existing per-PC narration (backward
    compatible — the per-PC ``_record_and_broadcast_pc_action`` already ran).
    """
    from world.combat.models import ComboLearning  # noqa: PLC0415
    from world.combat.services.combos.combo_progress import consume_progress  # noqa: PLC0415

    # Group outcomes by combo_used.
    combo_groups = _group_combo_outcomes(action_outcomes)

    for group in combo_groups.values():
        combo = group[0][0].combo_used
        # _group_combo_outcomes only ever groups outcomes with combo_used set.
        assert combo is not None  # noqa: S101  # type narrowing for ty
        participant_sheets = [p.character_sheet for _, p in group]

        # 1. Joint finisher narration (only for multi-contributor combos).
        _MULTI_CONTRIBUTOR_THRESHOLD = 2
        if len(group) >= _MULTI_CONTRIBUTOR_THRESHOLD:
            _broadcast_combo_finisher_narration(combo, group, round_number, encounter)

        # 2. Fire discovery ceremony for first-ever triggers.
        was_known = ComboLearning.objects.filter(
            combo=combo,
            character_sheet__in=participant_sheets,
        ).exists()
        if not was_known and combo.discoverable_via_combat:
            from world.combat.combo_discovery import fire_combo_discovery  # noqa: PLC0415

            fire_combo_discovery(
                combo=combo,
                participant_sheets=participant_sheets,
                scene=encounter.scene,
            )

        # 3. Increment use_count for each contributor.
        for sheet in participant_sheets:
            ComboLearning.objects.filter(
                combo=combo,
                character_sheet=sheet,
            ).update_with_reason(
                reason="issue #3817: intentional atomic write",
                use_count=F("use_count") + 1,
            )

        # 4. A finisher that fired uses up its contributors' build-up (#5424).
        if combo.required_progress_condition_id is not None:
            for _outcome, participant in group:
                consume_progress(participant.character_sheet.character, combo)

    _advance_set_ups(action_outcomes)

    return action_outcomes


def _signature_clause_for(
    combo: ComboDefinition,
) -> str | None:
    """Return the signature flourish clause if unlocked, else None.

    Checks for a ``ComboSignature`` row matching the combo. If one exists,
    sums ``use_count`` across covenant members who know the combo and checks
    against ``unlock_threshold``.
    """
    from world.combat.models import ComboSignature  # noqa: PLC0415

    signatures = ComboSignature.objects.filter(combo=combo).select_related("covenant")
    for sig in signatures:
        # Sum use_count across all covenant members who know this combo.
        total_uses = (
            ComboLearning.objects.filter(
                combo=combo,
                character_sheet__combat_participations__covenant_role__covenant=sig.covenant,
            ).aggregate(total=Sum("use_count"))["total"]
            or 0
        )

        if total_uses >= sig.unlock_threshold and sig.flourish_narrative:
            return sig.flourish_narrative

    return None


def _apply_combo_rider(
    participant: CombatParticipant,
    action: CombatRoundAction,
    target: CombatOpponent,
    outcome: ActionOutcome,
) -> None:
    """Append combo-upgraded bonus damage when the target is still in the fight.

    The combo rider is applied in addition to the pipeline result. It is
    skipped when the target is no longer ACTIVE: defeated (by the pipeline or
    earlier), fled, or removed by a GM.
    """
    target.refresh_from_db()
    if target.status != OpponentStatus.ACTIVE:
        return
    combo = action.combo_upgrade
    if combo.required_progress_condition_id is not None:
        from world.combat.services.combos.combo_detection import (  # noqa: PLC0415
            _available_combo_for_action,
        )

        if _available_combo_for_action(action, combo) is None:
            # A set-up that landed: it builds the finisher up in the round's post-pass and
            # does no combo damage (#5424).
            outcome.combo_set_up = combo
            return
    from world.conditions.services import scaled_outgoing_damage  # noqa: PLC0415

    dmg_result = _svc.apply_damage_to_opponent(
        target,
        # Untyped (so Physical): the attacker's damage-dealt rows apply (#4742).
        scaled_outgoing_damage(participant.character_sheet.character, combo.bonus_damage, None),
        probes=False,
        ignores_toughness=combo.bypass_soak,
        source_sheet=participant.character_sheet,
        flat=True,
    )
    outcome.combo_used = combo
    outcome.damage_results.append(dmg_result)
