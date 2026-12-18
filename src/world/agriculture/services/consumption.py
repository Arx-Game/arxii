"""Weekly domain consumption tick for the agriculture system."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import transaction

from world.agriculture.models import FoodStockpile
from world.agriculture.services.production import get_food_config

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from world.agriculture.models import FoodConfig
    from world.societies.houses.models import Domain

logger = logging.getLogger(__name__)

#: Why the tick writes its rows in bulk (``bulk_update_with_reason`` asks for one).
BULK_WRITE_REASON = (
    "The weekly food tick runs on the server's main thread: one write for every "
    "domain, not one each (#5575). The rows written are the cached rows themselves."
)


def domain_consumption_tick() -> dict[str, int]:
    """Weekly cron: each domain's population consumes food from its stockpile.

    For each ``Domain``:
    - If no ``FoodStockpile`` row exists: treats as perpetual shortage —
      applies unrest/prosperity penalties.
    - If stockpile exists: computes ``needed = population × consumption_per_capita``.
      Sufficient → subtract needed, no penalty. Insufficient → subtract what's
      available (→ 0), apply penalties.

    The tick costs the same queries however many domains there are (#5575): the
    stockpiles and the domains with an open crisis are each read once, every domain's
    numbers are worked out in memory, and the changed rows are written together. Only
    a crisis that opens costs queries of its own. A domain whose step raises is logged
    and skipped.

    Returns:
        Telemetry dict with ``domains_processed``, ``shortages`` and ``crises_opened``.
    """
    from world.societies.houses.models import Domain, DomainCrisis  # noqa: PLC0415
    from world.societies.houses.services import maybe_open_unrest_crisis  # noqa: PLC0415

    config = get_food_config()

    domains = list(Domain.objects.all())
    stockpiles = {stockpile.pk: stockpile for stockpile in FoodStockpile.objects.all()}
    week = _Week()
    processed = [
        domain
        for domain, _ in _each(
            domains,
            "consumption",
            lambda domain: _consume_domain(domain, stockpiles.get(domain.pk), config, week),
        )
    ]
    week.write()

    # After the food-driven civ update, simmering unrest may boil over (#2238).
    in_crisis = set(
        DomainCrisis.objects.filter(domain__isnull=False, resolved_at__isnull=True).values_list(
            "domain_id", flat=True
        )
    )
    rolls = _each(
        processed,
        "unrest crisis roll",
        lambda domain: maybe_open_unrest_crisis(domain, has_open_crisis=domain.pk in in_crisis),
    )
    crises_opened = sum(1 for _, crisis in rolls if crisis is not None)

    return {
        "domains_processed": len(processed),
        "shortages": week.shortages,
        "crises_opened": crises_opened,
    }


def _each[T](
    domains: Iterable[Domain], what: str, step: Callable[[Domain], T]
) -> Iterator[tuple[Domain, T]]:
    """Run ``step`` for each domain. One that raises is logged and skipped, so a single
    domain never stops the tick for the others."""
    for domain in domains:
        try:
            result = step(domain)
        except Exception:
            logger.exception(
                "Weekly food tick: %s failed for domain %s; continuing.", what, domain.pk
            )
            continue
        yield domain, result


class _Week:
    """One tick's results, held until they are written together."""

    def __init__(self) -> None:
        self.shortages = 0
        self._stockpiles: dict[FoodStockpile, int] = {}
        self._domains: dict[Domain, tuple[int, int]] = {}

    def store(self, stockpile: FoodStockpile, stored: int) -> None:
        """Set a stockpile's food, remembering what the database holds."""
        if stored == stockpile.stored:
            return
        self._stockpiles[stockpile] = stockpile.stored
        stockpile.stored = stored

    def set_mood(self, domain: Domain, *, unrest: int, prosperity: int) -> None:
        """Set a domain's unrest and prosperity, remembering what the database holds."""
        if unrest == domain.unrest and prosperity == domain.prosperity:
            return
        self._domains[domain] = (domain.unrest, domain.prosperity)
        domain.unrest = unrest
        domain.prosperity = prosperity

    def write(self) -> None:
        """Write every changed row, both tables or neither.

        The rows are the cached ones, so a write that fails puts each back to what the
        database holds before the error goes on to the rollover, which logs it.
        """
        from world.societies.houses.models import Domain  # noqa: PLC0415

        written = False
        try:
            with transaction.atomic():
                if self._stockpiles:
                    FoodStockpile.objects.bulk_update_with_reason(
                        list(self._stockpiles), ["stored"], reason=BULK_WRITE_REASON
                    )
                if self._domains:
                    Domain.objects.bulk_update_with_reason(
                        list(self._domains), ["unrest", "prosperity"], reason=BULK_WRITE_REASON
                    )
            written = True
        finally:
            if not written:
                for stockpile, stored in self._stockpiles.items():
                    stockpile.stored = stored
                for domain, (unrest, prosperity) in self._domains.items():
                    domain.unrest = unrest
                    domain.prosperity = prosperity


def _consume_domain(
    domain: Domain, stockpile: FoodStockpile | None, config: FoodConfig, week: _Week
) -> None:
    """Work out one domain's week of food. Nothing is written here: ``week`` holds it."""
    needed = domain.population * config.consumption_per_capita

    if stockpile is not None and stockpile.stored >= needed:
        unrest, prosperity = _recovery(domain, config)
        week.store(stockpile, stockpile.stored - needed)
        week.set_mood(domain, unrest=unrest, prosperity=prosperity)
        return

    # No stockpile is a perpetual shortage. A short one is emptied.
    unrest, prosperity = _shortage(domain, config)
    if stockpile is not None:
        week.store(stockpile, 0)
    week.set_mood(domain, unrest=unrest, prosperity=prosperity)
    week.shortages += 1


def _shortage(domain: Domain, config: FoodConfig) -> tuple[int, int]:
    """Unrest and prosperity after a week of food shortage."""
    return (
        min(100, domain.unrest + config.shortage_unrest_penalty),
        max(0, domain.prosperity - config.shortage_prosperity_penalty),
    )


def _recovery(domain: Domain, config: FoodConfig) -> tuple[int, int]:
    """Unrest and prosperity after a well-fed week (#2238).

    Unrest always eases toward 0; prosperity only climbs back *up to* the
    equilibrium, so a single missed harvest isn't permanently punitive — but
    improvements that pushed prosperity above the equilibrium are left untouched.
    """
    unrest = max(0, domain.unrest - config.recovery_unrest_relief)
    prosperity = domain.prosperity
    if prosperity < config.prosperity_equilibrium:
        prosperity = min(
            config.prosperity_equilibrium, prosperity + config.recovery_prosperity_gain
        )
    return unrest, prosperity
