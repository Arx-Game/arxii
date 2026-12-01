"""The outcome rows the struggle rolls read, and their default values (#5353, #5354).

The struggle rolls are Break Free, Rally, the resist as a condition is laid on her and
feeding restraint (``world.magic.services.feeding``). Each turns its roll's outcome into an
effect through a row staff author per outcome tier (the ``OutcomeTierAward`` pattern):
``BreakFreeOutcomeAward``, ``RallyOutcomeAward``, ``ApplicationResistAward`` and
``FeedingRestraintAward``. A condition may own its own rows, one per outcome
(``ConditionStruggleBand``, #5347): Break Free reads them first, and a cast's resist reads
their forced share. A place condition with none follows its own rule
(``default_place_break_free``), never the general rows.

The defaults below are the tables these rolls used to hard-code, keyed by the outcome's
success level, so a fresh database plays exactly as before until staff edit a row.
``ensure_struggle_outcome_rows`` writes them for every outcome (registered in
``world.seeds.config_prerequisites``); a read that finds no row for its outcome writes that
outcome's default first, the self-healing path the config prerequisites keep.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from world.conditions.constants import BreakFreeOutcome

if TYPE_CHECKING:
    from django.db.models import Model

    from world.conditions.models import (
        ApplicationResistAward,
        BreakFreeOutcomeAward,
        ConditionStruggleBand,
        RallyOutcomeAward,
    )
    from world.traits.models import CheckOutcome

# The old fixed thresholds, now only the defaults' boundaries.
_CRITICAL = 2
_SUCCESS = 1
_CRITICAL_FAILURE = -2
# A great rally restored allied summons' morale (combat RALLY_GREAT_SUCCESS_LEVEL).
_GREAT_RALLY = 3
# A rally's old bonus to her next Break Free, per success level.
_RALLY_BONUS_PER_LEVEL = 5


def default_break_free(success_level: int) -> dict[str, Any]:
    """The old Break Free table: a critical frees her, a success eases 1, a critical
    failure worsens 1, anything else holds."""
    if success_level >= _CRITICAL:
        return {"result": BreakFreeOutcome.SHATTERED, "severity_amount": 0}
    if success_level == _SUCCESS:
        return {"result": BreakFreeOutcome.WEAKENED, "severity_amount": 1}
    if success_level > _CRITICAL_FAILURE:
        return {"result": BreakFreeOutcome.HELD, "severity_amount": 0}
    return {"result": BreakFreeOutcome.STRENGTHENED, "severity_amount": 1}


def default_place_break_free(success_level: int) -> tuple[str, int]:
    """A place condition's Break Free with no row of its own (#3771 rule 8, #5347).

    It moves one level toward relief only on a Critical Success (or through a Rally); an
    ordinary success holds; a Critical Failure worsens it to the second stage. The general
    rows are never read for a place condition, since they ease on an ordinary success.
    """
    from world.checks.constants import (  # noqa: PLC0415
        BOTCH_SUCCESS_LEVEL_MAX,
        CRITICAL_SUCCESS_TIER_MIN_LEVEL,
    )

    if success_level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL:
        return BreakFreeOutcome.WEAKENED, 1
    if success_level <= BOTCH_SUCCESS_LEVEL_MAX:
        return BreakFreeOutcome.STRENGTHENED, 1
    return BreakFreeOutcome.HELD, 0


def place_break_free_effect(
    condition_id: int, outcome: CheckOutcome | None, success_level: int
) -> tuple[str, int]:
    """What a struggle outcome does to a place condition: its own row, else its own rule.

    The place's resist on a cast and Break Free against it both read this, so one set of
    rows moves the stage. A place condition moves one level whatever the amount says.
    """
    band = condition_band_for(condition_id, outcome)
    if band is not None and band.break_free_result:
        return band.break_free_result, band.break_free_severity
    return default_place_break_free(success_level)


def condition_band_for(
    condition_id: int, outcome: CheckOutcome | None
) -> ConditionStruggleBand | None:
    """The struggle band ``condition_id`` owns for ``outcome``, or None when staff wrote none."""
    from world.conditions.models import ConditionStruggleBand  # noqa: PLC0415

    if outcome is None:
        return None
    return ConditionStruggleBand.objects.filter(condition_id=condition_id, outcome=outcome).first()


def default_rally(success_level: int) -> dict[str, Any]:
    """The old scene Rally and combat Rally tables, merged.

    A success lands, inspires and gives free dig deeps, with 5 per success level to her next
    Break Free; a critical breaks free at once with that bonus; a great success restores
    allied summons' morale. Nothing eases severity by default.
    """
    landed = success_level >= _SUCCESS
    return {
        "lands": landed,
        "break_free_bonus": success_level * _RALLY_BONUS_PER_LEVEL if landed else 0,
        "breaks_free_now": success_level >= _CRITICAL,
        "severity_ease": 0,
        "inspires": landed,
        "grants_free_dig_deeps": landed,
        "restores_summon_morale": success_level >= _GREAT_RALLY,
    }


def default_application_resist(success_level: int) -> dict[str, Any]:
    """The old resist as a condition is laid: a success or better blocks it, else it lands."""
    return {"lands_percent": 0 if success_level >= _SUCCESS else 100}


def default_feeding_restraint(success_level: int) -> dict[str, Any]:
    """The old restraint: a success or better holds her to her choice, else she gorges."""
    return {"overrun_percent": 0 if success_level >= _SUCCESS else 100}


def _row_for(model: type[Model], outcome: CheckOutcome | None, defaults: Any, level: int) -> Any:
    """The row ``model`` holds for ``outcome``, writing its default first when there is none.

    A roll with no outcome (no check chart) reads an unsaved default for ``level``.
    """
    if outcome is None:
        return model(**defaults(level))
    row = model.objects.filter(outcome_tier=outcome).first()  # type: ignore[attr-defined]
    if row is None:
        row, _ = model.objects.get_or_create(  # type: ignore[attr-defined]
            outcome_tier=outcome, defaults=defaults(outcome.success_level)
        )
    return row


def break_free_outcome_for(outcome: CheckOutcome | None, level: int) -> BreakFreeOutcomeAward:
    """The Break Free row for a roll's outcome."""
    from world.conditions.models import BreakFreeOutcomeAward  # noqa: PLC0415

    return _row_for(BreakFreeOutcomeAward, outcome, default_break_free, level)


def rally_outcome_for(outcome: CheckOutcome | None, level: int) -> RallyOutcomeAward:
    """The Rally row for a roll's outcome."""
    from world.conditions.models import RallyOutcomeAward  # noqa: PLC0415

    return _row_for(RallyOutcomeAward, outcome, default_rally, level)


def application_resist_for(outcome: CheckOutcome | None, level: int) -> ApplicationResistAward:
    """The row for a resist made as a condition is laid on her."""
    from world.conditions.models import ApplicationResistAward  # noqa: PLC0415

    return _row_for(ApplicationResistAward, outcome, default_application_resist, level)


def feeding_restraint_for(outcome: CheckOutcome | None, level: int) -> Any:
    """The row for a ravenous feeder's restraint roll."""
    from world.magic.models import FeedingRestraintAward  # noqa: PLC0415

    return _row_for(FeedingRestraintAward, outcome, default_feeding_restraint, level)


def ensure_struggle_outcome_rows() -> None:
    """Write every struggle roll's default row for every outcome; staff edits survive.

    get_or_create per (model, outcome), so a row staff edited is left alone and a deleted
    one comes back at its default.
    """
    from world.conditions.models import (  # noqa: PLC0415
        ApplicationResistAward,
        BreakFreeOutcomeAward,
        RallyOutcomeAward,
    )
    from world.magic.models import FeedingRestraintAward  # noqa: PLC0415
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.models import CheckOutcome  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415

    # The canonical outcomes may not be loaded yet on a fresh database.
    for name in CANONICAL_OUTCOME_LEVELS:
        ensure_canonical_check_outcome(name)
    tables = (
        (BreakFreeOutcomeAward, default_break_free),
        (RallyOutcomeAward, default_rally),
        (ApplicationResistAward, default_application_resist),
        (FeedingRestraintAward, default_feeding_restraint),
    )
    for outcome in CheckOutcome.objects.all():
        for model, defaults in tables:
            model.objects.get_or_create(
                outcome_tier=outcome, defaults=defaults(outcome.success_level)
            )
