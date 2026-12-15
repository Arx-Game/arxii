"""How power moves a capability, in levels (#2708, #5350).

A capability is a level on the check curve, so power *adds levels* to it: a character at
power 30 with a config of 10 power per level sits three levels up, which is as many steps up
the authored CHECK rows. Nothing here is a number of Python's own: the power each level costs is
the ``CapabilityPowerConfig`` row staff tune.

Deliberately NOT folded into ``_scale_by_power_and_sl``
(``world/magic/models/techniques.py``): that helper is strictly linear and serves
severity, duration, and damage, none of which are changing shape.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.constants import ModifierLane
from world.checks.levels import points_to_level, value_at_level
from world.checks.types import round_half_up

if TYPE_CHECKING:
    from world.magic.models import CapabilityPowerConfig

# Sentinel distinguishing "no config argument passed" (self-fetch) from an explicit
# ``config=None`` (caller already established no row exists — skip the fetch).
# Same pattern as world.skills.services._UNSET.
_UNSET = object()


def get_capability_power_config() -> CapabilityPowerConfig | None:
    """Return the CapabilityPowerConfig singleton, or None if no row exists yet."""
    from world.magic.models import CapabilityPowerConfig  # noqa: PLC0415

    return CapabilityPowerConfig.objects.filter(pk=1).first()


def _curve_is_off(power: int, sensitivity: Decimal, config: CapabilityPowerConfig | None) -> bool:
    """Whether power adds nothing: no config row, no sensitivity, no power, or a stale 0."""
    return config is None or sensitivity <= 0 or power <= 0 or config.power_per_level <= 0


def capability_levels_from_power(
    base_level: Decimal,
    *,
    power: int,
    sensitivity: Decimal,
    config: CapabilityPowerConfig | None = _UNSET,  # type: ignore[assignment]
) -> Decimal:
    """Return ``base_level`` plus the levels ``power`` adds.

        base_level + sensitivity * power / power_per_level

    Returns ``base_level`` unchanged when the curve is disabled (no config row), when
    ``sensitivity`` is 0 (the authored default: a grant opts in to scaling), when ``power`` is
    non-positive, or when the config row's ``power_per_level`` is non-positive (a
    `MinValueValidator(1)` blocks this on new writes, but a path that bypasses `full_clean()`
    could carry a stale 0, so it degrades to disabled rather than raising `DivisionByZero`).
    Never returns less than ``base_level``: power is an empowerment axis, and impairment is the
    conditions layer's job (a negative ``ConditionCapabilityEffect``), not this curve's.

    ``config``: pass an already-fetched ``CapabilityPowerConfig`` (or ``None`` when the caller
    already knows no row exists) to avoid a redundant query: a sweep over many grants must fetch
    the singleton once, not once per call (#2708 Task 5 review). Omit the argument to self-fetch.
    """
    if config is _UNSET:
        config = get_capability_power_config()
    if _curve_is_off(power, sensitivity, config):
        return base_level
    return base_level + (sensitivity * Decimal(power)) / Decimal(config.power_per_level)


def grant_points_from_power(
    base_points: int,
    *,
    power: int,
    sensitivity: Decimal,
    config: CapabilityPowerConfig | None = _UNSET,  # type: ignore[assignment]
) -> int:
    """A grant authored in check points, raised by the levels ``power`` adds.

    A technique's or thread effect's authored grant keeps its column and is read as check
    points. With the curve on, the points are read as a level, ``capability_levels_from_power``
    adds the power's levels to it, and the result is read back as points on the same CHECK rows.
    A grant of 0 or less stays as authored (power never opens a grant nobody wrote), and so does
    any grant the curve is disabled for. Raises ``ModifierConfigError`` when the walk needs a row
    the CHECK lane does not have.
    """
    if config is _UNSET:
        config = get_capability_power_config()
    if base_points <= 0 or _curve_is_off(power, sensitivity, config):
        return base_points
    level = capability_levels_from_power(
        points_to_level(base_points), power=power, sensitivity=sensitivity, config=config
    )
    return round_half_up(value_at_level(level, ModifierLane.CHECK))
