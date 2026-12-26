"""Materials-side of the org income collection dispatch (Build 0b, domain-cron collection).

Mining accrues a mine's haul into *uncollected* pools on the holding's income stream
(``StreamMaterialPool`` for common value, ``PendingRareFind`` for the stones). Per
Apostate's design, materials are **lumped with tax collection**: the same active
``collect_org_income`` dispatch that gathers coin also gathers materials, and the *same*
outcome band + graft + catastrophe decide what survives. This module is the items-side
seam that dispatch calls (a lazy import from ``currency.services``, keeping the FK
direction — currency stays free of an items dependency at module load).

Landing: net common value → the house's shared ``OrgMaterialStock`` (the stock members
craft from); surviving Rare-Find stones → the collector's hands; a bad collection loses
some.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from world.items.gems.models import PendingRareFind
from world.items.materials_models import OrgMaterialStock, StreamMaterialPool
from world.items.services.holding import hand_item_over
from world.items.services.usage import destroy_consumed_item_instance

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.items.models import MaterialCategory
    from world.societies.models import Organization


@dataclass(frozen=True)
class MaterialCollectionResult:
    """What one collection dispatch did to an org's pending materials.

    ``common_value_landed`` is the net common value that reached the house stock (after
    the same band + graft the coin rode); ``landed_by_category`` is that same net broken
    down per ``MaterialCategory`` (only categories with a positive net appear — it sums
    exactly to ``common_value_landed``); ``stones_delivered`` / ``stones_lost`` count the
    Rare-Find instances that made it to the collector versus those a bad collection ate.
    """

    common_value_landed: int
    stones_delivered: int
    stones_lost: int
    landed_by_category: list[tuple[MaterialCategory, int]] = field(default_factory=list)


def credit_org_materials(
    *, organization: Organization, material_category: MaterialCategory, value: int
) -> OrgMaterialStock:
    """Add ``value`` coppers to the house's collected stock for ``material_category``.

    Mutate-then-save (SharedMemoryModel identity map — never ``F()`` + ``update``).
    """
    stock, _ = OrgMaterialStock.objects.get_or_create(
        organization=organization, material_category=material_category
    )
    stock.value += value
    stock.save(update_fields=["value"])
    return stock


def org_has_pending_materials(organization: Organization) -> bool:
    """Cheap existence gate: does the org have any uncollected materials on an active stream.

    Lets ``collect_org_income`` proceed for a mine that has accrued materials but no coin —
    its stream's ``uncollected_pool`` is zero yet the material pools are not.
    """
    return (
        StreamMaterialPool.objects.filter(
            income_stream__organization=organization,
            income_stream__active=True,
            uncollected_value__gt=0,
        ).exists()
        or PendingRareFind.objects.filter(
            income_stream__organization=organization,
            income_stream__active=True,
        ).exists()
    )


def collect_org_materials(
    *,
    organization: Organization,
    collector_sheet: CharacterSheet,
    band_pct: int | None,
    graft_pct: int,
) -> MaterialCollectionResult:
    """Gather + zero the org's pending materials, landing what band/graft/catastrophe allow.

    Called inside ``collect_org_income``'s atomic block. The pools zero the moment the
    attempt happens (the materials left with the collector), exactly like the coin.
    ``band_pct`` is ``None`` on catastrophe — everything is lost. Otherwise net common
    value is credited to ``OrgMaterialStock`` per category, and ``floor(count × band ×
    (1 − graft))`` of the stones survive into ``collector_sheet``'s hands (the rest are
    destroyed).
    """
    # Gather + zero the material pools, aggregating per category.
    pools = list(
        StreamMaterialPool.objects.filter(
            income_stream__organization=organization,
            income_stream__active=True,
            uncollected_value__gt=0,
        ).select_related("material_category")
    )
    per_category: dict[int, list] = {}
    for pool in pools:
        entry = per_category.setdefault(pool.material_category_id, [pool.material_category, 0])
        entry[1] += pool.uncollected_value
        pool.uncollected_value = 0
        pool.save(update_fields=["uncollected_value"])

    # Gather the pending stones and resolve their pending links (collected now).
    pendings = list(
        PendingRareFind.objects.filter(
            income_stream__organization=organization,
            income_stream__active=True,
        ).select_related("gem_instance")
    )
    stones = [pending.gem_instance for pending in pendings]
    PendingRareFind.objects.filter(pk__in=[pending.pk for pending in pendings]).delete()

    if band_pct is None:
        # Catastrophe: the collector never made it back — common value and stones alike lost.
        for stone in stones:
            destroy_consumed_item_instance(stone, note="Lost with the collection.")
        return MaterialCollectionResult(
            common_value_landed=0,
            stones_delivered=0,
            stones_lost=len(stones),
            landed_by_category=[],
        )

    common_landed = 0
    landed_by_category: list[tuple[MaterialCategory, int]] = []
    for material_category, gathered in per_category.values():
        collected = gathered * band_pct // 100
        net = collected - collected * graft_pct // 100
        if net > 0:
            credit_org_materials(
                organization=organization, material_category=material_category, value=net
            )
            common_landed += net
            landed_by_category.append((material_category, net))

    # Stones ride the same net rate as coin: band scales, graft eats its cut.
    surviving = len(stones) * band_pct * (100 - graft_pct) // 10000
    survivors, losers = stones[:surviving], stones[surviving:]
    if survivors:
        # #2540 ruling: collection is a mission with a return leg. Each delivered stone
        # is owed to the house vault — mint an in-transit custody row alongside the
        # physical delivery; resolve_vault_transit completes (or embezzles) it.
        from world.items.org_vault_models import VaultTransit  # noqa: PLC0415
        from world.items.services.org_vault import get_or_create_org_vault  # noqa: PLC0415

        vault = get_or_create_org_vault(organization)
        for stone in survivors:
            # The mine kept only the row; the stone gets its game object here (#5775).
            hand_item_over(stone, collector_sheet, event=None)
            VaultTransit.objects.create(
                vault=vault, item_instance=stone, carrier_character_sheet=collector_sheet
            )
    for stone in losers:
        destroy_consumed_item_instance(stone, note="Lost with the collection.")
    return MaterialCollectionResult(
        common_value_landed=common_landed,
        stones_delivered=len(survivors),
        stones_lost=len(losers),
        landed_by_category=landed_by_category,
    )
