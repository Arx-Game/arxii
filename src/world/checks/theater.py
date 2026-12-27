"""The wheel for a resolved check.

This module builds the ``roulette_result`` payload for a resolved check from the check's
chart and the outcomes authored for it, decides whether the wheel spins, and delivers it.
A failure to deliver never breaks resolution.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING
import uuid

from django.db import transaction

from world.checks.display import chance_percents, whole_percents
from world.checks.models import Consequence, ConsequenceEffect
from world.checks.outcome_tiers import tier_read_by
from world.checks.text import outcome_words, result_head_parts

logger = logging.getLogger(__name__)

# The wheel's level weights are thousandths of the whole wheel.
_WHEEL_SCALE = 1000
_D100_TO_WHEEL = _WHEEL_SCALE // 100

# The response header that lists the wheels a request sent to its own account.
WHEELS_HEADER = "X-Wheels"

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from actions.types import WeightedConsequence
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.scenes.models import Interaction, Persona
    from world.traits.models import CheckOutcome


@dataclass(frozen=True)
class SentWheel:
    """A wheel sent to the account that made a request: its ``roll_id`` and the id of the feed
    row it decides (``interaction_id``, None when the roll has no row)."""

    roll_id: str
    interaction_id: int | None


@dataclass
class _WheelCollector:
    account_id: int
    sent: list[SentWheel]


_collector: ContextVar[_WheelCollector | None] = ContextVar("wheel_collector", default=None)


@contextmanager
def collecting_wheels(account_id: int) -> Iterator[list[SentWheel]]:
    """Collect the wheels sent to ``account_id``'s characters while the block runs.

    A request's wheel reaches the page on the websocket and its response on HTTP, and the two
    can arrive in either order. The request's middleware wraps the view in this block and
    lists what was collected in the response, so the page knows which wheels it is waiting
    for.
    """
    collector = _WheelCollector(account_id=account_id, sent=[])
    token = _collector.set(collector)
    try:
        yield collector.sent
    finally:
        _collector.reset(token)


def format_wheels_header(wheels: Sequence[SentWheel]) -> str:
    """The ``X-Wheels`` header value: ``roll_id:interaction_id`` pairs joined by commas, the
    row id empty when the roll has none."""
    return ",".join(
        f"{wheel.roll_id}:{'' if wheel.interaction_id is None else wheel.interaction_id}"
        for wheel in wheels
    )


def _note_sent(recipient: ObjectDB, payload: dict) -> None:  # noqa: OBJECTDB_PARAM - any recipient
    """Record ``payload`` when it went to the account the running request collects for."""
    collector = _collector.get()
    if collector is None or recipient.db_account_id != collector.account_id:
        return
    collector.sent.append(
        SentWheel(roll_id=payload["roll_id"], interaction_id=payload["interaction_id"])
    )


def should_spin(
    *,
    rows: Sequence[WeightedConsequence],
    landed_outcome: CheckOutcome | None,
    selected: WeightedConsequence | Consequence | None = None,
    is_social_action: bool = False,
    roller_sheet: CharacterSheet | None = None,
) -> bool:
    """Whether the wheel spins for a roll that landed on ``landed_outcome``.

    It spins when any row can kill, when a row at the landed outcome is ticked
    ``theater``, when the drawn row (``selected``) is ticked ``theater``, or when a social
    action is rolled by someone who is not in a fight. The drawn row can sit on another
    level: a botch the pool has no row for draws a failure row (#5664). A standoff
    (``is_in_standoff``: round zero with a live group) is not a fight.
    """
    from world.combat.services.encounter.participant import fighting_seat  # noqa: PLC0415
    from world.standoffs.services.state import is_in_standoff  # noqa: PLC0415

    if any(row.character_loss for row in rows):
        return True
    drawn, _index = _landed_row(rows, selected)
    if drawn is not None and drawn.consequence.theater:
        return True
    if landed_outcome is not None:
        # A tier above Critical Success with no row of its own draws among a lower tier's
        # rows (#5381), so those are the rows whose tick counts.
        read_tier = tier_read_by(landed_outcome, [row.outcome_tier for row in rows])
        if read_tier is not None and any(
            row.consequence.theater for row in rows if row.outcome_tier == read_tier
        ):
            return True
    if not is_social_action or roller_sheet is None:
        return False
    seat = fighting_seat(roller_sheet)
    return seat is None or is_in_standoff(seat.encounter)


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


def _row_levels(
    rows_by_level: dict[int, list[WeightedConsequence]],
) -> tuple[dict[int, int], dict[int, str]]:
    """``(weights, names)`` for a wheel with no roll: one level per success level that has
    rows, weighted by the sum of its rows' weights in thousandths of the wheel, each at
    least 1."""
    totals = {level: sum(row.weight for row in rows) for level, rows in rows_by_level.items()}
    whole = sum(totals.values()) or 1
    weights = {
        level: max(1, round(total * _WHEEL_SCALE / whole)) for level, total in totals.items()
    }
    names = {level: str(rows[0].outcome_tier.name) for level, rows in rows_by_level.items()}
    return weights, names


def _level_percents(check_result: CheckResult | None, weights: dict[int, int]) -> dict[int, int]:
    """The whole-percent chance of each level of the wheel, summing to 100.

    A roll with a chart reads the chances its card shows (``chance_percents`` of the roll's
    slid bands); a level that no band reaches has none. A wheel with no roll shares 100 by
    ``whole_percents`` over its level weights.
    """
    if check_result is not None and check_result.chart is not None:
        standing = check_result.standing
        if standing is not None:
            return chance_percents(standing.slid.bands)
    levels = sorted(weights, reverse=True)
    return dict(zip(levels, whole_percents([weights[level] for level in levels]), strict=True))


def _add_zero_slice_levels(
    check_result: CheckResult | None,
    rows_by_level: dict[int, list[WeightedConsequence]],
    percents: dict[int, int],
    weights: dict[int, int],
    names: dict[int, str],
) -> None:
    """Add to ``weights`` and ``names`` each level that stays on the wheel with no slice.

    A level holding a row that can kill, and a level the card gives a chance that rounds to
    no slice, both show at weight 0.
    """
    for level, rows in rows_by_level.items():
        if level not in weights and any(row.character_loss for row in rows):
            weights[level] = 0
            names.setdefault(level, str(rows[0].outcome_tier.name))
    if check_result is None or check_result.standing is None:
        return
    for band in check_result.standing.slid.bands:
        level = int(band.outcome.success_level)
        if percents.get(level, 0) > 0 and level not in weights:
            weights[level] = 0
            names.setdefault(level, str(band.outcome.name))


def _wheel_levels(
    check_result: CheckResult | None,
    rows_by_level: dict[int, list[WeightedConsequence]],
    landed_outcome: CheckOutcome,
    hidden_ids: frozenset[int],
    landed_rows: list[WeightedConsequence],
) -> list[dict]:
    """One entry per success level of the wheel, best first, each with its lower wheel.

    The landed level's lower wheel is ``landed_rows``, which can be another level's rows.

    A level that can kill stays on the wheel at no chance; so does a level the card gives
    a chance that rounds to no slice.
    """
    weights: dict[int, int] = {}
    names: dict[int, str] = {}
    if check_result is None:
        weights, names = _row_levels(rows_by_level)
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
    percents = _level_percents(check_result, weights)
    _add_zero_slice_levels(check_result, rows_by_level, percents, weights, names)

    levels = []
    for level in sorted(weights, reverse=True):
        lower = landed_rows if level == landed_level else rows_by_level.get(level, [])
        shares = whole_percents([row.weight for row in lower])
        outcomes = [
            {
                "label": None if row.pk in hidden_ids else outcome_words(row.label),
                "hidden": row.pk in hidden_ids,
                "can_kill": bool(row.character_loss),
                "weight": row.weight,
                "percent": share,
            }
            for row, share in zip(lower, shares, strict=True)
        ]
        levels.append(
            {
                "success_level": level,
                "name": names[level],
                "weight": weights[level],
                "percent": percents.get(level, 0),
                "can_kill": any(outcome["can_kill"] for outcome in outcomes),
                "outcomes": outcomes,
            }
        )
    return levels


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
    roller: Persona | None,
    interaction: Interaction | None = None,
) -> dict:
    """The two-level ``roulette_result`` payload for a resolved check.

    The upper wheel is one level per success level of the roll's chart, weighted in
    thousandths from the chart's bands. Each level's lower wheel is the outcomes in
    ``rows`` at that level, as passed in; a row in ``hidden_ids`` has no label. The wheel
    lands on ``landed_outcome``. When no band holds that level it is appended as a level of
    weight 1. When ``rows`` has none at that level, the draw borrowed another tier's (a botch
    with no outcome of its own, #5664, or a tier above Critical Success, #5381): the landed
    level then lists the drawn row's level. With no check result there is no chart: the levels
    are those that have rows, each weighted by its rows' weights. With neither, the landed level
    alone is weight 1000.

    ``roller`` is the face the roll was made under. The payload carries its id and name and
    never the roller's character sheet id, which would tie a mask to the same character's
    other faces. ``interaction`` is the feed row the roll is recorded against; the payload
    carries its id as ``interaction_id`` (None when the roll has no row), so a viewer can tell
    that row's check line from older lines of the same shape.
    """
    rows_by_level: dict[int, list[WeightedConsequence]] = {}
    for row in rows:
        rows_by_level.setdefault(int(row.outcome_tier.success_level), []).append(row)
    landed_level = int(landed_outcome.success_level)
    landed_rows = rows_by_level.get(landed_level, [])
    if not landed_rows:
        drawn, _index = _landed_row(rows, selected)
        if drawn is not None:
            landed_rows = rows_by_level[int(drawn.outcome_tier.success_level)]
    landed_row, landed_index = _landed_row(landed_rows, selected)
    landed_hidden = landed_row is not None and landed_row.pk in hidden_ids
    check_name, word, rank_gap = result_head_parts(check_result)
    return {
        "title": title,
        "roll_id": uuid.uuid4().hex,
        "interaction_id": None if interaction is None else interaction.pk,
        "roller_persona_id": None if roller is None else roller.pk,
        "roller_name": "" if roller is None else str(roller.name),
        "check_name": check_name,
        "difficulty_word": word,
        "rank_gap": rank_gap,
        "levels": _wheel_levels(
            check_result, rows_by_level, landed_outcome, hidden_ids, landed_rows
        ),
        "landed_level": landed_level,
        "landed_outcome_index": landed_index,
        "revealed_label": (
            outcome_words(landed_row.label) if landed_hidden and landed_row else None
        ),
        "discovery": _discovery_payload(landed_row.pk) if landed_hidden and landed_row else None,
    }


def _roller_persona(
    roller: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever rolled, any puppet
    interaction: Interaction | None,
) -> Persona | None:
    """The face the wheel shows for the roller, or None for a roller with no character sheet.

    ``roll_face``, which a stored roll keeps too, so the wheel and the check line agree.
    """
    from world.checks.services import roll_face  # noqa: PLC0415

    sheet = roller.character_sheet
    if sheet is None:
        return None
    return roll_face(sheet, interaction)


def _accounts_hiding(face: Persona | None) -> set[int]:
    """The accounts whose feed hides ``face``'s rows: those that blocked it (or were blocked by
    it) and those that IC-muted it. The same viewers' live wheel is not sent (the roller always
    gets their own, whatever they hold)."""
    from world.scenes.mute_services import account_ids_hiding_ic_rows  # noqa: PLC0415

    if face is None:
        return set()
    return account_ids_hiding_ic_rows(face)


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
    to_room: bool = False,
) -> None:
    """Spin the wheel for a resolved check when ``should_spin`` says so, on commit.

    The payload reaches whoever ``interaction`` reaches (``outcome_recipients`` in
    ``location``). With no Interaction it reaches the roller alone, or, when ``to_room`` is
    set and ``location`` is given, everyone in that room: the audience an ephemeral scene's
    push uses (``location.contents``), for a roll that has no feed row. The work runs as a
    robust commit callback, so a failure is logged and never reaches the caller. A viewer
    whose feed hides the roller's face (they blocked it, were blocked by it, or muted it) is
    not sent the wheel; the roller always is.
    """

    def _send() -> None:
        from world.scenes.interaction_services import outcome_recipients  # noqa: PLC0415

        if landed_outcome is None:
            return
        sheet = roller.character_sheet
        if not should_spin(
            rows=rows,
            landed_outcome=landed_outcome,
            selected=selected,
            is_social_action=is_social_action,
            roller_sheet=sheet,
        ):
            return
        face = _roller_persona(roller, interaction)
        payload = build_wheel_payload(
            title=title,
            check_result=check_result,
            rows=rows,
            selected=selected,
            landed_outcome=landed_outcome,
            hidden_ids=hidden_ids,
            roller=face,
            interaction=interaction,
        )
        if interaction is not None:
            recipients = outcome_recipients(interaction, location=location)
        elif to_room and location is not None:
            recipients = list(location.contents)
        else:
            recipients = [roller]
        hiding = _accounts_hiding(face)
        for recipient in recipients:
            if recipient.pk != roller.pk and recipient.db_account_id in hiding:
                continue
            recipient.msg(roulette_result=((), payload))
            _note_sent(recipient, payload)

    transaction.on_commit(_send, robust=True)
