"""The concentration check-type lookup."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.constants import CONCENTRATION_CHECK_TYPE_NAME

if TYPE_CHECKING:
    from world.checks.models import CheckType


def get_concentration_check_type() -> CheckType:
    """Return the seeded 'Concentration' CheckType rolled at sustained-action
    declaration (#2705).

    Uses get() — never get_or_create — because this is authored content; a
    chartless fabricated row would silently break the resolution pipeline.
    If the seed is missing, CheckType.DoesNotExist propagates loudly (a real
    misconfiguration), not masked.
    """
    from world.checks.models import CheckType  # noqa: PLC0415

    return CheckType.objects.get(name=CONCENTRATION_CHECK_TYPE_NAME)
