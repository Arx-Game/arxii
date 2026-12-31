"""Gem mining — the weekly haul-generation engine (Build 0b slice 4).

Given a mine's quality and the overseeing minister's bonus, produce a **haul**: a
bulk of common gems expressed as an aggregate *value* (never instanced) plus, rarely,
a few individuated "Rare Find" stones (real ``ItemInstance``s, born uncut).

``roll_gem_haul`` is the pure distribution engine — deterministic when handed an injected
``roll``, so it is fully testable. It is one of two source-kind branches inside the general
per-holding weekly cycle, ``world.items.materials_production.accrue_holding_materials``
(#2540 slice 2; replaces the gem-mine-only ``accrue_mine_cycle`` that used to live here) —
that function accrues the haul into the stream's uncollected pools (the gem analogue of
``OrgIncomeStream.uncollected_pool``). What remains for the Build-1 wiring: the active
*collection* dispatch (``collect_org_income`` delivering the pools with graft/loss) and the
(schema-only, #2239) minister-check seam.

All magnitudes are PLACEHOLDER (see constants); the *shape* is the deliverable:
multiplicative axes + independent skewed rolls give the fat "remarkable find" tail for
free, and mine quality both raises the Rare-Find chance and makes better stones less rare.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import accumulate
import random
from typing import TYPE_CHECKING

from world.items.gems.constants import (
    COMMON_VALUE_PER_QUALITY,
    GEM_GRADE_ODDS,
    GEM_LEVEL_ODDS,
    RARE_FIND_BASE_CHANCE,
    RARE_FIND_MAX_COUNT,
    GemAxis,
)
from world.items.gems.models import GemGrade, GemInstanceDetails
from world.items.models import ItemInstance, ItemTemplate

if TYPE_CHECKING:
    from collections.abc import Sequence

# A roll returns a d100 (1-100). Injectable so the engine is deterministic in tests.
Rng = Callable[[], int]


def _d100() -> int:
    return random.randint(1, 100)  # noqa: S311


@dataclass(frozen=True)
class GemHaul:
    """One mine cycle's output: bulk common value + any individuated Rare Finds."""

    common_value: int
    rare_finds: list[ItemInstance]


def rung_weights(ranks: Iterable[int], boost: int, odds: tuple[float, float]) -> list[float]:
    """How likely each rank is, next to the others (#6172).

    Every rank is the same share as likely as the rank below it. ``odds`` is that share in a
    mine with no ``boost`` and the share a boost nears and never reaches, so the best rank is
    never the likeliest, however good the mine.
    """
    plain, best = odds
    share = plain + (best - plain) * boost / (boost + 100)
    return [share**rank for rank in ranks]


def _pick_rung[Rung](
    rungs: dict[int, Rung], *, boost: int, odds: tuple[float, float], roll: Rng
) -> Rung:
    """Pick one of ``rungs``, held by rank, on two d100s read as one roll of 10,000."""
    totals = list(accumulate(rung_weights(rungs, boost, odds)))
    point = ((roll() - 1) * 100 + roll() - 1) / 10_000 * totals[-1]
    return list(rungs.values())[bisect_right(totals, point)]


def _types_by_level(types: Iterable[ItemTemplate]) -> dict[int, list[ItemTemplate]]:
    """The gem types at each quality level, so that adding a gem does not change how often
    its level is found."""
    by_level: dict[int, list[ItemTemplate]] = {}
    for gem_type in types:
        by_level.setdefault(gem_type.gem_details.quality_level, []).append(gem_type)
    return by_level


def _all_gem_types() -> list[ItemTemplate]:
    """Every gem *type* (an ItemTemplate with a GemDetails sidecar), rarest last."""
    return list(
        ItemTemplate.objects.filter(gem_details__isnull=False)
        .select_related("gem_details")
        .order_by("gem_details__quality_level", "name")
    )


def _mint_raw_gem(
    gem_type: ItemTemplate, size: GemGrade, purity: GemGrade, uncut: GemGrade
) -> ItemInstance:
    """Create a loose, uncut Rare-Find gem instance (holder unset — the caller places it)."""
    instance = ItemInstance.objects.create(template=gem_type)
    GemInstanceDetails.objects.create(
        item_instance=instance, size_grade=size, purity_grade=purity, cut_grade=uncut
    )
    return instance


def roll_gem_haul(
    *,
    mine_quality: int,
    minister_bonus: int = 0,
    type_pool: Sequence[ItemTemplate] | None = None,
    roll: Rng = _d100,
) -> GemHaul:
    """Roll one mine cycle's haul.

    ``mine_quality`` and ``minister_bonus`` both (a) raise the Rare-Find chance and
    (b) make the better levels, sizes and purities less rare (``rung_weights``).
    ``type_pool`` limits which gem types this mine can yield (default: all gem types).
    ``roll`` is the injectable d100 source. Common bulk is returned as a value only;
    Rare Finds are minted as loose uncut ``ItemInstance``s with ``size``/``purity``
    floored above the common band (``type`` is not floored — a huge flawless *common*
    stone is a legitimate find).
    """
    quality = max(0, mine_quality)
    boost = quality + max(0, minister_bonus)
    common_value = quality * COMMON_VALUE_PER_QUALITY

    chance = RARE_FIND_BASE_CHANCE + boost
    if roll() > chance:
        return GemHaul(common_value=common_value, rare_finds=[])

    size_grades = list(GemGrade.objects.filter(axis=GemAxis.SIZE).order_by("sort_order"))
    purity_grades = list(GemGrade.objects.filter(axis=GemAxis.PURITY).order_by("sort_order"))
    cut_grades = list(GemGrade.objects.filter(axis=GemAxis.CUT).order_by("sort_order"))
    types = list(type_pool) if type_pool is not None else _all_gem_types()
    if not (size_grades and purity_grades and cut_grades and types):
        # Not enough seeded content to mint a stone — yield the common bulk only.
        return GemHaul(common_value=common_value, rare_finds=[])
    uncut = cut_grades[0]
    levels = _types_by_level(types)
    # The lowest size and purity belong to the common bulk, unless the axis has no other.
    sizes = dict(enumerate(size_grades[1:] or size_grades))
    purities = dict(enumerate(purity_grades[1:] or purity_grades))

    count = 1 + (roll() - 1) % RARE_FIND_MAX_COUNT  # 1..RARE_FIND_MAX_COUNT
    finds: list[ItemInstance] = []
    for _ in range(count):
        of_level = _pick_rung(levels, boost=boost, odds=GEM_LEVEL_ODDS, roll=roll)
        gem_type = of_level[(roll() - 1) * len(of_level) // 100]
        size = _pick_rung(sizes, boost=boost, odds=GEM_GRADE_ODDS, roll=roll)
        purity = _pick_rung(purities, boost=boost, odds=GEM_GRADE_ODDS, roll=roll)
        finds.append(_mint_raw_gem(gem_type, size, purity, uncut))
    return GemHaul(common_value=common_value, rare_finds=finds)
