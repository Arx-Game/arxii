"""What a vow's focus picks are and how a vow row finds the holder of one (#4759, #4458).

A focus pick (``VowFocusPick``) is a ``ThreadPerk`` made for a covenant role. A vow member
buys it with perk points on her vow thread, through the one perk service in
``world.magic.services.perks``; there is no separate choice, budget or pick level here. Its
price is worked out from its ``value`` and its limits, never stored (``price_for``).

A payload row (``VowAddedEffect``, ``VowSituationalPerk``, ``VowStatScaling``) whose
``focus_pick`` is set fires only for a holder who holds that perk while it is active;
``active_perk_ids_by_holder`` answers "which perks does each holder have active" for every
reader in a constant number of queries, and ``holder_has_pick`` is the gate each reader
applies per row. ``choosable_role_ids`` names the roles whose perks a membership may hold,
and ``limit_line``, ``limits_line`` and ``pick_effect_lines`` write a perk's limits and
effects in plain words.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING

from world.covenants.constants import (
    FOCUS_PICK_FREQUENCY_LIMIT_KINDS,
    FOCUS_PICK_LIMIT_FREQUENCY_FULL,
)
from world.magic.models.perks import ThreadPerkLimit
from world.magic.services.perks import (
    MIN_PERK_COST as MIN_PICK_PRICE,
    active_perk_ids_by_sheet,
    perk_cost as pick_price,
    price_for,
)

if TYPE_CHECKING:
    from world.covenants.models import CharacterCovenantRole

# The price names are re-exported: the vow builder, the admin and the tests read them here.
__all__ = [
    "MIN_PICK_PRICE",
    "active_perk_ids_by_holder",
    "choosable_role_ids",
    "chosen_pick_ids_by_holder",
    "holder_has_pick",
    "limit_line",
    "limits_line",
    "pick_effect_lines",
    "pick_price",
    "price_for",
    "vow_level",
]


def active_perk_ids_by_holder(holder_ids: Iterable[int]) -> dict[int, set[int]]:
    """The perks each holder holds and has active, keyed by CharacterSheet pk (#4458).

    A holder id is a ``CharacterSheet`` pk, which is also the owner of a thread, so a vow member
    and the thread that holds her perks share one key. A perk counts only while it is held
    (never refunded) and active: its thread is not retired, the thread has the resonance points
    the perk needs, and the perk it requires is active. The rule lives in
    ``world.magic.services.perks.active_perk_ids_by_sheet``, a constant number of queries for
    any number of holders and none when ``holder_ids`` is empty. A holder with no active perk
    is absent, so callers read ``.get(pk, set())``. Callers ask only when a row they fetched
    carries a perk, so a vow with no perk rows costs nothing.
    """
    return active_perk_ids_by_sheet(holder_ids)


#: The name every vow-row reader already calls; a vow pick is a perk held on a vow thread.
chosen_pick_ids_by_holder = active_perk_ids_by_holder


def holder_has_pick(focus_pick_id: int | None, holder_id: int, chosen: dict[int, set[int]]) -> bool:
    """True when a payload row with ``focus_pick_id`` applies to the holder (#4759 slice 2).

    A row with no pick is the base vow and applies to every holder. A row with a
    pick applies only while the holder holds that perk and it is active; ``chosen`` is the
    map ``active_perk_ids_by_holder`` returned.
    """
    return focus_pick_id is None or focus_pick_id in chosen.get(holder_id, ())


def vow_level(membership: CharacterCovenantRole) -> int:
    """The COVENANT_ROLE thread level behind a membership (#4759).

    Threads key on the anchor role, so a sub-role membership reads its parent's
    thread.
    """
    from world.covenants.services import _covenant_role_thread_level  # noqa: PLC0415

    role = membership.covenant_role
    anchor = role.parent_role if role.parent_role_id is not None else role
    return _covenant_role_thread_level(membership.character_sheet, anchor)


def choosable_role_ids(membership: CharacterCovenantRole) -> set[int]:
    """Roles whose catalogs this membership may choose from (#4759).

    The held role, its anchor (parent) role, and the sub-role the character has
    grown into on it, plus that sub-role's anchor. A sub-role holder chooses from
    the anchor vow's catalog and the sub-role's own.
    """
    from world.covenants.services import resolve_effective_role  # noqa: PLC0415

    held = membership.covenant_role
    role_ids = {held.pk}
    if held.parent_role_id is not None:
        role_ids.add(held.parent_role_id)
    effective = resolve_effective_role(character=membership.character_sheet.character, role=held)
    role_ids.add(effective.pk)
    if effective.parent_role_id is not None:
        role_ids.add(effective.parent_role_id)
    return role_ids


def limit_line(limit: ThreadPerkLimit) -> str:
    """One limit as a holder reads it: "Target limit: a boss, met 3 times in 10"."""
    head = f"{limit.get_kind_display()} limit"
    if limit.description:
        head += f": {limit.description}"
    if limit.kind in FOCUS_PICK_FREQUENCY_LIMIT_KINDS:
        tail = f"met {limit.frequency_tenths} times in {FOCUS_PICK_LIMIT_FREQUENCY_FULL}"
    else:
        tail = f"price less {limit.reduction}"
    return f"{head}, {tail}"


def limits_line(limits: Iterable[ThreadPerkLimit]) -> str:
    """Every limit of a pick in one line, or "no limits"."""
    return " · ".join(limit_line(limit) for limit in limits) or "no limits"


def pick_effect_lines(pick_ids: set[int]) -> dict[int, list[str]]:
    """The plain-words line of every payload row on these picks, keyed by pick pk.

    The added effects, situational perks and stat scalings that name a pick are what
    it adds. A fixed number of queries however many picks are asked about, and none
    when none are.
    """
    from world.covenants.added_effect_summary import (  # noqa: PLC0415
        summarize_situational_perk,
        summarize_stat_scaling,
        summarize_vow_added_effect,
    )
    from world.covenants.added_effects import payload_prefetches  # noqa: PLC0415
    from world.covenants.models import (  # noqa: PLC0415
        VowAddedEffect,
        VowSituationalPerk,
        VowSituationalPerkRung,
        VowSituationalPerkSituation,
        VowStatScaling,
    )

    lines: dict[int, list[str]] = defaultdict(list)
    if not pick_ids:
        return lines
    effects = (
        VowAddedEffect.objects.filter(focus_pick_id__in=pick_ids)
        .select_related("gift", "technique")
        .prefetch_related(*payload_prefetches())
    )
    for effect in effects:
        lines[effect.focus_pick_id].append(summarize_vow_added_effect(effect))
    situations: dict[int, list[str]] = defaultdict(list)
    for row in VowSituationalPerkSituation.objects.filter(perk__focus_pick_id__in=pick_ids):
        situations[row.perk_id].append(row.get_situation_display())
    rungs: dict[int, list[VowSituationalPerkRung]] = defaultdict(list)
    for rung in VowSituationalPerkRung.objects.filter(perk__focus_pick_id__in=pick_ids).order_by(
        "perk_id", "rung_number"
    ):
        rungs[rung.perk_id].append(rung)
    for perk in VowSituationalPerk.objects.filter(focus_pick_id__in=pick_ids):
        lines[perk.focus_pick_id].append(
            summarize_situational_perk(perk, situations[perk.pk], rungs[perk.pk])
        )
    scalings = VowStatScaling.objects.filter(focus_pick_id__in=pick_ids).select_related(
        "modifier_target__category"
    )
    for scaling in scalings:
        lines[scaling.focus_pick_id].append(summarize_stat_scaling(scaling))
    return lines
