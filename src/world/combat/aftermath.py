"""Encounter aftermath digest (#3551): what the fight changed for each participant,
assembled from the rows the completion seam writes and delivered as a private
Narrator line plus a telnet message.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, cast

from world.combat.constants import AFTERMATH_ATTRIBUTION_WINDOW, EncounterOutcome, ParticipantStatus
from world.combat.types import AftermathDigest, WonOverRow, WonOverSnapshot

if TYPE_CHECKING:
    from collections.abc import Callable

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatEncounter, CombatParticipant
    from world.stories.constants import BeatOutcome
    from world.stories.models import BeatCompletion


def aftermath_window(encounter: CombatEncounter) -> tuple[datetime, datetime]:
    """[completed_at, completed_at + AFTERMATH_ATTRIBUTION_WINDOW).

    Raises ValueError when completed_at is None.
    """
    if encounter.completed_at is None:
        msg = f"Encounter {encounter.pk} has no completed_at; cannot compute aftermath window."
        raise ValueError(msg)
    start = encounter.completed_at
    return start, start + AFTERMATH_ATTRIBUTION_WINDOW


def has_acute_peril(character_sheet: CharacterSheet) -> bool:
    """True when the character still holds Bleeding Out or Plummeting (the conditions
    _hand_off_acute_peril_to_scene_round hands to a scene round).
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.conditions.services import acute_peril_hand_off_condition_ids  # noqa: PLC0415

    peril_ids = acute_peril_hand_off_condition_ids()
    if not peril_ids:
        return False
    return ConditionInstance.objects.filter(
        target=character_sheet.character,
        condition_id__in=peril_ids,
    ).exists()


def build_aftermath_digest(
    encounter: CombatEncounter,
    participant: CombatParticipant,
    *,
    won_over: WonOverSnapshot | None = None,
) -> AftermathDigest:
    """Assemble what this encounter changed for this participant.

    Everything below is read from rows complete_encounter already wrote earlier
    in its own transaction (aftermath ConsequenceOutcome, LegendEntry, BeatCompletion);
    this function never writes anything itself. Consequence, legend and beat rows
    are bounded by aftermath_window's [completed_at, completed_at +
    AFTERMATH_ATTRIBUTION_WINDOW). Conditions are bounded by
    [encounter.created_at, completed_at + AFTERMATH_ATTRIBUTION_WINDOW) so the
    window's upper edge also excludes a later fight's condition in the same scene,
    not just a later fight's consequence/legend/beat rows.

    ``won_over`` is the snapshot ``complete_encounter`` took before cleanup deleted
    the ephemeral bodies (#4091); without it the rows are read live.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.checks.outcome_models import ConsequenceOutcome  # noqa: PLC0415
    from world.combat.models import EncounterAftermathRule  # noqa: PLC0415
    from world.combat.objective_branches import objective_snapshot  # noqa: PLC0415
    from world.combat.won_over import won_over_rows  # noqa: PLC0415
    from world.conditions.services import get_active_conditions  # noqa: PLC0415
    from world.scenes.constants import InteractionMode  # noqa: PLC0415
    from world.societies.models import LegendEntry, LegendEntryRecognition  # noqa: PLC0415
    from world.stories.constants import BeatVisibility  # noqa: PLC0415
    from world.stories.models import BeatCompletion  # noqa: PLC0415

    sheet = participant.character_sheet
    character = sheet.character
    start, end = aftermath_window(encounter)

    anchored = Q(
        combat_interaction__scene_id=encounter.scene_id,
        combat_interaction__mode=InteractionMode.OUTCOME,
    )
    if encounter.scene.is_ephemeral:
        # No line is stored to anchor the aftermath roll, so it is found by the pool the
        # authored rule for this outcome drew from.
        rule_pools = EncounterAftermathRule.objects.filter(
            outcome=encounter.outcome, risk_level=encounter.risk_level
        ).values("consequence_pool_id")
        anchored = Q(
            combat_interaction__isnull=True,
            combat_interaction_timestamp__isnull=False,
            pool_id__in=rule_pools,
        )
    consequence = (
        ConsequenceOutcome.objects.filter(
            anchored,
            character=sheet,
            created_at__gte=start,
            created_at__lt=end,
        )
        .select_related("selected_consequence__outcome_tier", "pool", "check_type")
        .order_by("-created_at")
        .first()
    )

    conditions = list(
        get_active_conditions(character)
        .filter(applied_at__gte=encounter.created_at, applied_at__lt=end)
        .order_by("-condition__display_priority", "pk")
    )

    legend_entries = list(
        LegendEntry.objects.filter(
            persona__character_sheet=sheet,
            created_at__gte=start,
            created_at__lt=end,
        ).order_by("created_at")
    )
    recognition_rows = LegendEntryRecognition.objects.filter(
        entry__in=legend_entries,
        evidence__actor_sheet=sheet,
    ).order_by("created_at", "pk")
    legend_recognitions: dict[int, list[dict[str, str]]] = {}
    for row in recognition_rows:
        legend_recognitions.setdefault(row.entry_id, []).append(
            {"key": row.key, "label": row.label, "description": row.description}
        )

    beat_completion = None
    if encounter.scenario_deed_id is None:
        candidates = [
            beat
            for beat in (encounter.story_beat, encounter.scene.running_beat)
            if beat is not None
        ]
        if candidates:
            beat_completion = (
                BeatCompletion.objects.filter(
                    beat__in=candidates,
                    recorded_at__gte=start,
                    recorded_at__lt=end,
                )
                # CHARACTER-scope stories write character_sheet; GROUP/GLOBAL leave
                # it null, so this still matches those (#3551 minor 5) - only a
                # completion recorded for a *different* sheet is excluded.
                .filter(Q(character_sheet=sheet) | Q(character_sheet__isnull=True))
                .select_related("beat", "outcome_tier")
                .order_by("recorded_at")
                .first()
            )

    beat_visible_to_player = (
        beat_completion is not None and beat_completion.beat.visibility != BeatVisibility.SECRET
    )

    from world.companions.models import Companion  # noqa: PLC0415

    companions_lost = list(
        Companion.objects.filter(
            owner=sheet,
            released_at__gte=start,
            released_at__lt=end,
        )
        .order_by("pk")
        .values_list("name", flat=True)
    )

    return AftermathDigest(
        outcome=encounter.outcome,
        consequence=consequence,
        conditions=conditions,
        legend_entries=legend_entries,
        legend_recognitions=legend_recognitions,
        objective=objective_snapshot(encounter),
        beat_completion=beat_completion,
        beat_visible_to_player=beat_visible_to_player,
        peril_round_active=has_acute_peril(sheet),
        companions_lost=companions_lost,
        won_over=won_over_rows(encounter, sheet, snapshot=won_over),
    )


def _objective_branch_lines(digest: AftermathDigest) -> list[str]:
    """Render authored objective branch summaries without exposing source rows."""
    if digest.objective is None:
        return []
    branches = digest.objective.get("branches", [])
    if not isinstance(branches, list):
        return []
    lines: list[str] = []
    for value in branches:
        if not isinstance(value, dict):
            continue
        branch = cast(dict[str, object], value)
        label = branch.get("label")
        if isinstance(label, str) and label:
            lines.append(f"Objective branch: {label}.")
    return lines


def _won_over_digest_line(rows: list[WonOverRow], join_labels: Callable[[list[str]], str]) -> str:
    """Render all won-over rows as one digest line."""
    entries = []
    for row in rows:
        detail = row.verb if not row.source_label else f"{row.verb}, by {row.source_label}"
        if row.holds_until_settled:
            detail = f"{detail}; holds until settled"
        entries.append(f"{row.name} ({detail})")
    return f"Won over: {join_labels(entries)}."


def _story_digest_line(completion: BeatCompletion, beat_outcome: type[BeatOutcome]) -> str:
    """Render the visible story beat completion line."""
    beat = completion.beat
    text = beat.player_resolution_text or "the beat is resolved"
    tier = completion.outcome_tier.name if completion.outcome_tier_id else "ungraded"
    outcome_label = beat_outcome(completion.outcome).label
    return f"Story: {text} ({tier}, {outcome_label})."


def render_aftermath_digest(digest: AftermathDigest, *, include_secret_beat: bool) -> str:
    """Render a digest to player-facing text, omitting sections with nothing to say."""
    from world.combat.interaction_services import join_labels  # noqa: PLC0415
    from world.stories.constants import BeatOutcome  # noqa: PLC0415

    lines: list[str] = [f"Aftermath: {EncounterOutcome(digest.outcome).label}."]

    if digest.consequence is not None and digest.consequence.selected_consequence is not None:
        selected = digest.consequence.selected_consequence
        lines.append(f"Consequence: {selected.label} ({selected.outcome_tier.name}).")

    # The text goes to the fighter, so it leaves out what they do not know they carry.
    known = [c for c in digest.conditions if c.is_aware]
    if known:
        condition_labels = [c.condition.name for c in known]
        lines.append(f"You carry out of the fight: {join_labels(condition_labels)}.")

    if digest.won_over:
        lines.append(_won_over_digest_line(digest.won_over, join_labels))

    if digest.companions_lost:
        lines.append(f"You lost {join_labels(digest.companions_lost)}.")

    lines.extend(_objective_branch_lines(digest))

    for entry in digest.legend_entries:
        lines.append(f"Deed remembered: {entry.title} (+{entry.base_value} legend).")
        lines.extend(
            f"Recognition: {recognition['label']}."
            for recognition in digest.legend_recognitions.get(entry.pk, [])
        )

    if digest.beat_completion is not None and (
        include_secret_beat or digest.beat_visible_to_player
    ):
        lines.append(_story_digest_line(digest.beat_completion, BeatOutcome))

    if digest.peril_round_active:
        lines.append("Your peril is not over: a scene round now tracks it.")

    return "\n".join(lines)


def deliver_aftermath_digests(
    encounter: CombatEncounter, *, won_over: WonOverSnapshot | None = None
) -> None:
    """One private Narrator OUTCOME interaction per ACTIVE or FLED participant, pushed
    to that character only, plus the same text to its telnet sessions
    (``send_text_to_non_web``; a web session reads the row). REMOVED rows
    get nothing. ``won_over`` is the pre-cleanup snapshot (see ``build_aftermath_digest``).
    """
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.combat.narrator import get_or_create_narrator_persona  # noqa: PLC0415
    from world.scenes.constants import InteractionMode, InteractionVisibility  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        _build_interaction_payload,
        _send_to_objects,
        create_interaction,
        send_text_to_non_web,
    )
    from world.scenes.models import Persona  # noqa: PLC0415

    participants = CombatParticipant.objects.filter(
        encounter=encounter,
        status__in=[ParticipantStatus.ACTIVE, ParticipantStatus.FLED],
    ).select_related("character_sheet__character")

    for participant in participants:
        sheet = participant.character_sheet
        character = sheet.character
        if character is None:
            continue

        digest = build_aftermath_digest(encounter, participant, won_over=won_over)
        text = render_aftermath_digest(digest, include_secret_beat=False)

        try:
            persona = sheet.primary_persona
        except Persona.DoesNotExist:
            persona = None

        if persona is not None:
            narrator = get_or_create_narrator_persona()
            interaction = create_interaction(
                persona=narrator,
                content=text,
                mode=InteractionMode.OUTCOME,
                scene=encounter.scene,
                receivers=[persona],
                visibility=InteractionVisibility.PERCEIVED_ONLY,
            )
            payload = _build_interaction_payload(
                interaction_id=interaction.pk,
                persona=narrator,
                content=text,
                mode=interaction.mode,
                timestamp=interaction.timestamp.isoformat(),
                scene_id=interaction.scene_id,
                receiver_persona_ids=[persona.pk],
                interaction=interaction,
            )
            _send_to_objects([character], payload)
            # The web reads the pushed row; only telnet needs the digest as text.
            send_text_to_non_web(character, text)
        else:
            # No row to push without a persona, so every session gets the text.
            character.msg(text)  # noqa: MSG_BESIDE_PUSH
