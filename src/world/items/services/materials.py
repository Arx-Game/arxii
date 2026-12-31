"""Shared material-consumption helpers for crafting and ritual paths.

The ritual path (PerformRitualAction) and the crafting cost path (Task 4)
both need to tally/validate/consume ItemInstance stacks against a list of
requirements. This module extracts that logic into three pure-ish functions
that work over caller-supplied iterables — so neither path has to know about
the other's data source.

Caller contract
---------------
* ``available``: any iterable of ItemInstance-like objects. Each item must
  expose ``.pk``, ``.template_id``, ``.quality_tier_id``,
  ``.quality_tier`` (with ``.sort_order``), and ``.quantity``.
* ``requirements``: any iterable of requirement-like objects. Each must
  expose ``.item_template_id``, ``.min_quality_tier_id``,
  ``.min_quality_tier`` (with ``.sort_order`` when not None),
  and ``.quantity``. A requirement may optionally expose
  ``.material_category_id``; when set (not None) it matches any instance
  whose ``template.material_category_id`` equals it, instead of matching by
  template. Callers must ``select_related("template")`` on ``available`` so
  the category walk stays query-free.

Duck-typing means both RitualComponentRequirement + components_provided
and the future CraftingMaterialRequirement + holder-inventory slices work
without change.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from evennia.objects.models import ObjectDB

from world.items.exceptions import InsufficientMaterials, MaterialNotUsable
from world.items.models import ItemInstance
from world.items.trade.services import take_off_the_table

if TYPE_CHECKING:
    pass  # no TYPE_CHECKING-only imports needed right now


def meets_quality_tier(inst: ItemInstance, requirement: object) -> bool:
    """Return True if ``inst`` satisfies ``requirement.min_quality_tier``.

    Args:
        inst: The ItemInstance being evaluated.
        requirement: A duck-typed requirement with ``min_quality_tier_id`` and
            ``min_quality_tier`` (with ``sort_order``) attributes.

    Returns:
        True when:
        - ``requirement.min_quality_tier_id`` is None (no minimum), OR
        - ``inst.quality_tier_id`` is not None and
          ``inst.quality_tier.sort_order >= requirement.min_quality_tier.sort_order``.
    """
    if requirement.min_quality_tier_id is None:
        return True
    if inst.quality_tier_id is None:
        return False
    return inst.quality_tier.sort_order >= requirement.min_quality_tier.sort_order


def _requirement_category_id(req: object) -> int | None:
    """Return ``req.material_category_id`` when the attribute exists and is set.

    Requirements without the attribute — e.g. RitualComponentRequirement — are
    template-mode, so they resolve to None and match by template. Resolved once
    per requirement (not per candidate) to keep the ritual path free of a
    per-instance AttributeError.
    """
    try:
        return req.material_category_id
    except AttributeError:
        return None


def _matches_requirement(inst: ItemInstance, req: object, category_id: int | None) -> bool:
    """True if ``inst`` satisfies ``req``.

    When ``category_id`` is set, any instance whose template belongs to that
    material category matches; otherwise the match is by template id.
    """
    if category_id is not None:
        return inst.template.material_category_id == category_id
    return inst.template_id == req.item_template_id


def gather_consumable_pks(
    *,
    available: Iterable[ItemInstance],
    requirements: Iterable[object],
    chosen_pks: Collection[int] = (),
) -> list[tuple[ItemInstance, int]]:
    """Validate that ``available`` satisfies ``requirements`` and return allocations.

    For each requirement, scans ``available`` for instances matching the required
    item template and quality tier, sums their quantities, and greedily records
    the minimum set of (instance, amount) pairs needed to cover the requirement
    exactly — a requirement of 1 against a stack of 5 returns ``[(inst, 1)]``,
    not the whole stack.

    An instance already allocated to a prior requirement is excluded from
    consideration for later ones (prevents double-spending).

    Args:
        available: Iterable of ItemInstance-like objects to draw from.
        requirements: Iterable of requirement-like objects, each carrying
            ``item_template_id``, ``min_quality_tier_id``,
            ``min_quality_tier``, and ``quantity``.
        chosen_pks: The instances the crafter picked (#6158). A requirement that any of
            them can meet draws only on those, so a short choice is refused rather than
            topped up from what the crafter meant to keep. ``available`` runs plainest
            first; picked instances are used finest first, since picking means "use this".
            A pick no requirement can use is refused, never passed over.

    Returns:
        List of ``(ItemInstance, amount)`` tuples to pass to ``consume_materials``.

    Raises:
        InsufficientMaterials: On the first unsatisfied requirement.
            ``exc.requirement`` is the offending requirement object;
            ``exc.provided_qty`` is the total qualifying quantity found.
        MaterialNotUsable: A picked instance meets no requirement.
    """
    # Materialise available once so we can iterate it multiple times.
    available_list = list(available)
    consumed: list[tuple[ItemInstance, int]] = []
    allocated_pks: set[int] = set()
    unused_picks = set(chosen_pks)

    for req in requirements:
        # Candidates: in play and not empty (a soft-deleted instance keeps its row and
        # its holder; a used-up one sits at quantity 0, #4099), right
        # template (or material category), meets quality tier, not already allocated.
        # Category resolved once per requirement.
        category_id = _requirement_category_id(req)
        candidates = [
            inst
            for inst in available_list
            if inst.quantity > 0
            and inst.destroyed_at is None
            and inst.natural_weapon_gift_id is None  # part of the body (#4898)
            and _matches_requirement(inst, req, category_id)
            and meets_quality_tier(inst, req)
            and inst.pk not in allocated_pks
        ]

        chosen = [inst for inst in candidates if inst.pk in chosen_pks]
        if chosen:
            candidates = chosen[::-1]
            unused_picks.difference_update(inst.pk for inst in chosen)

        total_qty = sum(inst.quantity for inst in candidates)
        if total_qty < req.quantity:
            raise InsufficientMaterials(requirement=req, provided_qty=total_qty)

        # Greedy: take instances in order until we've covered the requirement.
        remaining = req.quantity
        for inst in candidates:
            if remaining <= 0:
                break
            take = min(inst.quantity, remaining)
            consumed.append((inst, take))
            allocated_pks.add(inst.pk)
            remaining -= take

    if unused_picks:
        raise MaterialNotUsable
    return consumed


def consume_materials(allocations: list[tuple[ItemInstance, int]]) -> None:
    """Decrement quantity on each allocated ItemInstance, deleting depleted rows.

    Follows the codebase's canonical SharedMemoryModel mutation pattern (ADR-0008):
    mutate the Python attribute, then ``.save(update_fields=)``; a depleted instance goes
    through ``destroy_consumed_item_instance`` (soft- or hard-delete, never a bare
    ``.delete()``). A stack that is only lowered leaves an open trade too (#5758).
    Never uses ``F("quantity") - n`` with ``.update()`` — that would leave
    in-memory cached instances stale.

    Args:
        allocations: List of ``(ItemInstance, amount)`` tuples from
            ``gather_consumable_pks``. A no-op for an empty list.
    """
    if not allocations:
        return
    from django.db import transaction  # noqa: PLC0415

    from world.items.services.usage import destroy_consumed_item_instance  # noqa: PLC0415

    lowered: list[ItemInstance] = []
    with transaction.atomic():
        for inst, amount in allocations:
            if inst.natural_weapon_gift_id is not None:
                # A natural weapon (#4898) is never spent; skip rather than raise.
                continue
            inst.quantity -= amount
            if inst.quantity <= 0:
                # #4099: a used-up stack goes through the canonical destroy rule, never a
                # bare delete() (which left its game object on the holder as a ghost).
                inst.quantity = 0
                destroy_consumed_item_instance(inst, note="Consumed as a material.")
            else:
                inst.save(update_fields=["quantity"])
                lowered.append(inst)
        # A stack that paid twice can be lowered first and used up after.
        take_off_the_table(*(inst for inst in lowered if inst.quantity))


@contextmanager
def consumption_restored_on_raise(items: Iterable[ItemInstance]) -> Iterator[None]:
    """Put ``items`` back in memory as stored when the block they are consumed in raises.

    For a caller that consumes items inside a ``transaction.atomic()`` and can still be
    refused after the consumption (a ritual whose service raises once its components are
    spent): enter this OUTSIDE the atomic block, so it runs after the rollback. The
    rollback restores the rows; this restores the identity-mapped objects behind them,
    which ``consume_materials`` changed in place and the database no longer agrees with
    (#4735). On a raise:

    * each item gets back its quantity, ``destroyed_at``, holder and container on the
      same Python object (``core.identity_map.CacheGuard``), and goes back into the
      identity map if a hard delete took it out;
    * a game object a soft-delete moved out of play gets its location back in place; one
      a hard delete removed is left out of the identity map (its attribute, tag and alias
      handlers were cleared in memory) and the item drops its cached link to it, so the
      next read loads it fresh;
    * a consumed container's contents, which ``_spill_contents`` moved out of it, get
      their container and location back the same way (read in one query, before);
    * each holder's contents cache (a character, or a container's game object) is
      rebuilt from the database, and its carried and equipped item handlers are
      invalidated.

    The exception is re-raised. Nothing happens when the block completes.

    Out of scope: the cached ``SET_NULL`` referrers that a hard-deleted component's
    delete nulled in memory (``core.deletion.IdentityMapCollector``, ADR-0327) keep the
    null. Rows the rolled-back block created (an ``OwnershipEvent``, a
    ``RitualAnimaContribution``) stay in the identity map under a pk the table no longer has.
    """
    from core.identity_map import CacheGuard  # noqa: PLC0415

    components = [item for item in items if item.pk is not None]
    contents = (
        list(
            ItemInstance.objects.filter(contained_in__in=components).select_related(
                "game_object__db_location"
            )
        )
        if components
        else []
    )
    kept = [*components, *contents]
    item_pks = [item.pk for item in kept]
    objects = [item.game_object for item in kept if item.game_object_id is not None]
    object_pks = [obj.pk for obj in objects]
    holders = {obj.location.pk: obj.location for obj in objects if obj.location is not None}
    guard = CacheGuard()
    guard.keep(*kept, *objects)
    try:
        yield
    except BaseException:
        guard.restore()
        _rejoin_identity_map(kept, item_pks, objects, object_pks)
        for holder in holders.values():
            holder.contents_cache.init()
            if hasattr(holder, "carried_items"):
                holder.carried_items.invalidate()
            if hasattr(holder, "equipped_items"):
                holder.equipped_items.invalidate()
        raise


def _rejoin_identity_map(
    items: list[ItemInstance],
    item_pks: list[int],
    objects: list[ObjectDB],
    object_pks: list[int],
) -> None:
    """After ``CacheGuard.restore``: re-cache restored items, drop deleted game objects.

    A hard delete flushed both the item and its game object from the identity map (the
    ``pre_delete`` flush) and Django nulled their pks; the guard put the pks back. The item
    is a plain row and whole again, so it is cached again unless a fresh copy was loaded
    since. The game object is not: Evennia's delete cleared its handlers in memory. It
    stays out, and the item forgets it.
    """
    game_object_field = ItemInstance._meta.get_field("game_object")  # noqa: SLF001
    deleted_objects = {
        id(obj)
        for obj, pk in zip(objects, object_pks, strict=True)
        if ObjectDB.get_cached_instance(pk) is not obj
    }
    for item, pk in zip(items, item_pks, strict=True):
        if ItemInstance.get_cached_instance(pk) is None:
            ItemInstance.cache_instance(item)
        if game_object_field.is_cached(item) and id(item.game_object) in deleted_objects:
            game_object_field.delete_cached_value(item)
