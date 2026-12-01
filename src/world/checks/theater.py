"""The wheel for a resolved check.

This module builds the ``roulette_result`` payload for a resolved check from the check's
chart and the outcomes authored for it, decides whether the wheel spins, and delivers it.
A failure to deliver never breaks resolution.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import transaction

from world.checks.constants import EffectType
from world.checks.display import difficulty_word
from world.checks.models import Consequence, ConsequenceEffect

logger = logging.getLogger(__name__)
MIN_CONSEQUENCE_FACES = 2
# A slid chart's faces are weighted in tenths of a d100 face (#4601).
_SLID_FACE_SCALE = 1000

# The wheel's level weights are thousandths of the whole wheel.
_WHEEL_SCALE = 1000
_D100_TO_WHEEL = _WHEEL_SCALE // 100

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from actions.types import WeightedConsequence
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.scenes.models import Interaction
    from world.traits.models import CheckOutcome


def should_emit_theater(consequences: list[Consequence]) -> bool:
    """A tier pool is wheel-worthy when real stakes (or authored drama) are on it."""
    return any(c.character_loss or c.theater for c in consequences)


def build_roulette_payload(
    *,
    title: str,
    consequences: list[Consequence],
    selected: Consequence,
    stage_label: str | None = None,
) -> dict:
    """Shape the tier candidates into the frontend RoulettePayload contract.

    Matches ``frontend/src/components/roulette/types.ts`` exactly:
    ``{template_name, consequences: [{label, tier_name, weight, is_selected}]}``.
    Identity comparison picks the selected face (tier candidates may include
    unsaved synthetic rows, so pk equality is not reliable).
    """
    payload = {
        "template_name": title,
        "consequences": [
            {
                "label": c.label,
                "tier_name": c.outcome_tier.name,
                "weight": c.weight,
                "is_selected": c is selected,
            }
            for c in consequences
        ],
    }
    if stage_label is not None:
        payload["stage_label"] = stage_label
    return payload


def consequence_pool_faces(
    *,
    consequences: list[WeightedConsequence],
    outcome: CheckOutcome | None,
    selected_consequence_id: int | None,
    min_faces: int = MIN_CONSEQUENCE_FACES,
) -> tuple[list[Consequence], Consequence | None]:
    """Build faces for the selected tier of an action-template pool.

    Pool weights are preserved exactly as authored (including a child pool's
    weight override). A second wheel is worthwhile only when that tier has at
    least two candidates. The selected identity comes from the backend's
    character-loss-protected resolution, so the wheel lands on what actually
    applied rather than re-rolling on the client.

    ``min_faces`` defaults to the scene second-stage rule; a Soulfray stage draw
    passes 1, since a lone ticked or lethal row still spins (#4089). Faces carry
    the row's authored ``theater`` so ``should_emit_theater`` can read them;
    callers emitting with ``force=True`` are unaffected.
    """
    if outcome is None:
        return [], None
    tier_consequences = [c for c in consequences if c.outcome_tier == outcome]
    if len(tier_consequences) < min_faces:
        return [], None

    faces: list[Consequence] = []
    selected: Consequence | None = None
    for weighted in tier_consequences:
        face = Consequence(
            outcome_tier=weighted.outcome_tier,
            label=weighted.label,
            weight=weighted.weight,
            character_loss=weighted.character_loss,
            theater=weighted.consequence.theater,
        )
        faces.append(face)
        if weighted.pk == selected_consequence_id:
            selected = face
    return faces, selected


def check_outcome_faces(
    check_result: CheckResult,
) -> tuple[list[Consequence], Consequence | None]:
    """Build success-level wheel faces straight off the check's ResultChart bands.

    One unsaved ``Consequence`` face per ``ResultChartOutcome`` row on
    ``check_result.chart`` (ordered by ``min_roll``): ``outcome_tier=row.outcome``,
    ``label=row.outcome.name``, ``weight=row.max_roll - row.min_roll + 1``,
    ``character_loss=False``. The selected face is the one whose outcome matches
    ``check_result.outcome`` (compared by pk).

    HARD RULE (#3807 Part B): faces are read ONLY from the chart's authored bands.
    Never read ``get_rollmod()``, ``effective_roll``, or any outcome-guarantee
    logic (``perform_check`` step 7, ADR-0152) here — the wheel shows the raw
    chart and lands on whatever the backend actually resolved, never a
    rollmod-shaped or guarantee-shaped view of it.

    **The slide (#4601).** When the roll used a slid chart (``check_result.standing``
    with a share above 0), the faces are the slid chart's bands instead, one per outcome,
    weighted by their share in tenths of a face. The slid chart IS the chart the roll was
    read from (it is built only from the two authored charts and the band positions, never
    from rollmod or guarantees), so the wheel still shows exactly what the dice faced.

    When ``check_result.outcome`` is not one of the chart's own bands (an outcome
    guarantee lifted the result off this chart), the guaranteed outcome is
    appended as its own weight-1 face and selected — the wheel still shows where
    the roll actually landed even though the chart never authored that band.

    Returns ``([], None)`` when there is no chart or no outcome to build faces from.
    """
    chart = check_result.chart
    outcome = check_result.outcome
    if chart is None or outcome is None:
        return [], None

    faces: list[Consequence] = []
    selected: Consequence | None = None
    standing = check_result.standing
    if standing is not None and standing.share > 0:
        for band in standing.slid.bands:
            weight = round(band.probability * _SLID_FACE_SCALE)
            if weight <= 0:
                continue
            face = Consequence(
                outcome_tier=band.outcome,
                label=band.outcome.name,
                weight=weight,
                character_loss=False,
            )
            faces.append(face)
            if band.outcome.pk == outcome.pk:
                selected = face
        return _with_selected(faces, selected, outcome)

    for row in chart.outcomes.order_by("min_roll"):
        face = Consequence(
            outcome_tier=row.outcome,
            label=row.outcome.name,
            weight=row.max_roll - row.min_roll + 1,
            character_loss=False,
        )
        faces.append(face)
        if row.outcome_id == outcome.pk:
            selected = face
    return _with_selected(faces, selected, outcome)


def _with_selected(
    faces: list[Consequence], selected: Consequence | None, outcome: CheckOutcome
) -> tuple[list[Consequence], Consequence]:
    """Append the resolved outcome as its own weight-1 face when no band holds it."""
    if selected is None:
        selected = Consequence(
            outcome_tier=outcome,
            label=outcome.name,
            weight=1,
            character_loss=False,
        )
        faces.append(selected)
    return faces, selected


def maybe_emit_resolution_theater(  # noqa: PLR0913 - payload controls are explicit
    *,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - theater targets whoever rolled, any puppet
    title: str,
    consequences: list[Consequence],
    selected: Consequence | None,
    force: bool = False,
    stage_label: str | None = None,
) -> bool:
    """Emit the roulette reveal to the roller's client when the pool warrants it.

    Returns True when a payload was actually delivered. Never raises —
    a dead session, missing msg(), or serialization hiccup silently skips
    the garnish.
    """
    if selected is None or not consequences:
        return False
    if not force and not should_emit_theater(consequences):
        return False
    payload = build_roulette_payload(
        title=title,
        consequences=consequences,
        selected=selected,
        stage_label=stage_label,
    )
    try:
        character.msg(roulette_result=((), payload))
    except Exception:  # noqa: BLE001 — theater must never break resolution
        logger.debug("roulette payload delivery failed", exc_info=True)
        return False
    return True


def should_spin(
    *,
    rows: Sequence[WeightedConsequence],
    landed_outcome: CheckOutcome | None,
    is_social_action: bool = False,
    roller_sheet: CharacterSheet | None = None,
) -> bool:
    """Whether the wheel spins for a roll that landed on ``landed_outcome``.

    It spins when any row can kill, when a row at the landed outcome is ticked
    ``theater``, or when a social action is rolled by someone who is not in a fight.
    """
    from world.combat.services.encounter.participant import fighting_seat  # noqa: PLC0415

    if any(row.character_loss for row in rows):
        return True
    if landed_outcome is not None and any(
        row.consequence.theater for row in rows if row.outcome_tier == landed_outcome
    ):
        return True
    return is_social_action and roller_sheet is not None and fighting_seat(roller_sheet) is None


def _chart_bands(check_result: CheckResult | None) -> list[tuple[CheckOutcome, int]]:
    """The roll's own bands as ``(outcome, weight)``, weights in thousandths of the wheel.

    A roll that slid reads its slid chart; any other roll reads its chart's outcome ranges.
    """
    if check_result is None or check_result.chart is None:
        return []
    standing = check_result.standing
    if standing is not None and standing.share > 0:
        bands = [
            (band.outcome, round(band.probability * _WHEEL_SCALE)) for band in standing.slid.bands
        ]
        return [(outcome, weight) for outcome, weight in bands if weight > 0]
    return [
        (row.outcome, (row.max_roll - row.min_roll + 1) * _D100_TO_WHEEL)
        for row in check_result.chart.outcomes.select_related("outcome").order_by("min_roll")
    ]


def _discovery_payload(consequence_id: int | None) -> dict | None:
    """The discovery a row's condition now has, as ``{name, found_by}``, or None."""
    if consequence_id is None:
        return None
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    effect = (
        ConsequenceEffect.objects.filter(
            consequence_id=consequence_id,
            effect_type=EffectType.APPLY_CONDITION,
            condition_template__discovery_achievement__discovery__isnull=False,
        )
        .select_related(
            "condition_template__discovery_achievement__discovery__discovered_by_tenure"
            "__roster_entry__character_sheet"
        )
        .order_by("pk")
        .first()
    )
    if effect is None:
        return None
    tenure = effect.condition_template.discovery_achievement.discovery.discovered_by_tenure
    persona = active_persona_for_sheet(tenure.roster_entry.character_sheet)
    return {"name": str(effect.condition_template.name), "found_by": str(persona.name)}


def _wheel_levels(
    check_result: CheckResult | None,
    rows_by_level: dict[int, list[WeightedConsequence]],
    landed_outcome: CheckOutcome,
    hidden_ids: frozenset[int],
) -> list[dict]:
    """One entry per success level of the wheel, best first, each with its lower wheel."""
    weights: dict[int, int] = {}
    names: dict[int, str] = {}
    for outcome, weight in _chart_bands(check_result):
        level = int(outcome.success_level)
        names.setdefault(level, str(outcome.name))
        weights[level] = weights.get(level, 0) + weight
    landed_level = int(landed_outcome.success_level)
    names.setdefault(landed_level, str(landed_outcome.name))
    if not weights:
        weights[landed_level] = _WHEEL_SCALE
    elif landed_level not in weights:
        weights[landed_level] = 1

    levels = []
    for level in sorted(weights, reverse=True):
        outcomes = [
            {
                "label": None if row.pk in hidden_ids else row.label,
                "hidden": row.pk in hidden_ids,
                "can_kill": bool(row.character_loss),
                "weight": row.weight,
            }
            for row in rows_by_level.get(level, [])
        ]
        levels.append(
            {
                "success_level": level,
                "name": names[level],
                "weight": weights[level],
                "can_kill": any(outcome["can_kill"] for outcome in outcomes),
                "outcomes": outcomes,
            }
        )
    return levels


def _check_head(check_result: CheckResult | None) -> tuple[str, str | None, int | None]:
    """The check's name, difficulty word and rank gap; empty when there is no roll."""
    if check_result is None:
        return "", None, None
    name = str(check_result.check_type.name) if check_result.check_type is not None else ""
    if check_result.chart is None:
        return name, None, None
    rank_gap = check_result.rank_difference
    return name, difficulty_word(rank_gap), rank_gap


def _landed_row(
    rows: Sequence[WeightedConsequence], selected: WeightedConsequence | Consequence | None
) -> tuple[WeightedConsequence | None, int | None]:
    """The row of ``rows`` that ``selected`` is, with its index, or ``(None, None)``."""
    if selected is None:
        return None, None
    for index, row in enumerate(rows):
        if (
            row is selected
            or row.consequence is selected
            or (selected.pk is not None and row.pk == selected.pk)
        ):
            return row, index
    return None, None


def build_wheel_payload(  # noqa: PLR0913 - the wheel's fields are explicit
    *,
    title: str,
    check_result: CheckResult | None,
    rows: Sequence[WeightedConsequence],
    selected: WeightedConsequence | Consequence | None,
    landed_outcome: CheckOutcome,
    hidden_ids: frozenset[int],
    roller_name: str,
    roller_sheet_id: int | None,
) -> dict:
    """The two-level ``roulette_result`` payload for a resolved check.

    The upper wheel is one level per success level of the roll's chart, weighted in
    thousandths from the chart's bands. Each level's lower wheel is the outcomes in
    ``rows`` at that level, as passed in; a row in ``hidden_ids`` has no label. The wheel
    lands on ``landed_outcome``. When no band holds that level it is appended as a level of
    weight 1. With no check result the payload holds one level of weight 1000.
    """
    rows_by_level: dict[int, list[WeightedConsequence]] = {}
    for row in rows:
        rows_by_level.setdefault(int(row.outcome_tier.success_level), []).append(row)
    landed_level = int(landed_outcome.success_level)
    landed_row, landed_index = _landed_row(rows_by_level.get(landed_level, []), selected)
    landed_hidden = landed_row is not None and landed_row.pk in hidden_ids
    check_name, word, rank_gap = _check_head(check_result)
    return {
        "title": title,
        "roller_name": roller_name,
        "roller_sheet_id": roller_sheet_id,
        "check_name": check_name,
        "difficulty_word": word,
        "rank_gap": rank_gap,
        "levels": _wheel_levels(check_result, rows_by_level, landed_outcome, hidden_ids),
        "landed_level": landed_level,
        "landed_outcome_index": landed_index,
        "revealed_label": landed_row.label if landed_hidden and landed_row else None,
        "discovery": _discovery_payload(landed_row.pk) if landed_hidden and landed_row else None,
    }


def _roller_name(
    roller: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever rolled, any puppet
    interaction: Interaction | None,
) -> str:
    """The name the wheel shows for the roller: the persona on the Interaction when it is
    the roller's, else the roller's own active persona, else empty."""
    if interaction is not None and interaction.persona.character_sheet.character == roller:
        return str(interaction.persona.name)
    sheet = roller.character_sheet
    if sheet is not None:
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        return str(active_persona_for_sheet(sheet).name)
    return ""


def deliver_wheel(  # noqa: PLR0913 - the wheel's sources are explicit keywords
    *,
    title: str,
    check_result: CheckResult | None,
    rows: Sequence[WeightedConsequence],
    selected: WeightedConsequence | Consequence | None,
    landed_outcome: CheckOutcome | None,
    hidden_ids: frozenset[int] = frozenset(),
    roller: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever rolled, any puppet
    interaction: Interaction | None = None,
    location: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - any room may host it
    is_social_action: bool = False,
) -> None:
    """Spin the wheel for a resolved check when ``should_spin`` says so, on commit.

    The payload reaches whoever ``interaction`` reaches (``outcome_recipients`` in
    ``location``), or the roller alone when there is no Interaction. The work runs as a
    robust commit callback, so a failure is logged and never reaches the caller.
    """

    def _send() -> None:
        from world.scenes.interaction_services import outcome_recipients  # noqa: PLC0415

        if landed_outcome is None:
            return
        sheet = roller.character_sheet
        if not should_spin(
            rows=rows,
            landed_outcome=landed_outcome,
            is_social_action=is_social_action,
            roller_sheet=sheet,
        ):
            return
        payload = build_wheel_payload(
            title=title,
            check_result=check_result,
            rows=rows,
            selected=selected,
            landed_outcome=landed_outcome,
            hidden_ids=hidden_ids,
            roller_name=_roller_name(roller, interaction),
            roller_sheet_id=sheet.pk if sheet is not None else None,
        )
        recipients = (
            outcome_recipients(interaction, location=location)
            if interaction is not None
            else [roller]
        )
        for recipient in recipients:
            recipient.msg(roulette_result=((), payload))

    transaction.on_commit(_send, robust=True)
