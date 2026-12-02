"""What the vow page reads about one vow, never writing (#4880, slice 2 of #4843).

Every function here is a read: the picks grouped by level, who holds each pick, which
techniques the vow's added effects ride, a one-line summary of every payload row, and, for
an edit not yet saved, which holders it touches. A holder is a thread that holds the pick
(``ThreadPerkHolding``, #4458); there is no budget per level any more.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
import re
from urllib.parse import urlencode

from django.urls import reverse

from world.covenants.added_effect_summary import (
    summarize_situational_perk,
    summarize_stat_scaling,
    summarize_vow_added_effect,
)
from world.covenants.added_effects import (
    effect_rides_technique,
    payload_prefetches,
    techniques_by_function,
)
from world.covenants.constants import (
    FOCUS_PICK_FREQUENCY_LIMIT_KINDS,
    FOCUS_PICK_LIMIT_FREQUENCY_FULL,
    VOW_FOCUS_PICK_LEVELS,
)
from world.covenants.focus_picks import pick_price
from world.covenants.models import (
    CovenantRole,
    CovenantRoleTechniqueSpecialty,
    VowAddedEffect,
    VowFocusPick,
    VowSituationalPerk,
    VowSituationalPerkRung,
    VowSituationalPerkSituation,
    VowStatScaling,
)
from world.magic.models.perks import ThreadPerkHolding, ThreadPerkLimit

#: How many technique names the rail lists under a group before "N more".
RIDES_SAMPLE = 3


@dataclass(frozen=True)
class PickRow:
    """One focus pick as the page's table shows it on a GET."""

    pick: VowFocusPick
    price: int
    held_by: int
    limits: str


@dataclass(frozen=True)
class LevelGroup:
    """The picks offered at one pick level, ordered by name."""

    level: int
    picks: list[PickRow] = field(default_factory=list)


@dataclass(frozen=True)
class TechniqueLink:
    """A catalog technique's name and its admin change page."""

    name: str
    url: str


@dataclass(frozen=True)
class RidesRow:
    """A specialty, or a group of the vow's added effects, and the techniques it rides."""

    label: str
    count: int
    techniques: list[TechniqueLink]

    @property
    def more(self) -> int:
        return max(0, self.count - len(self.techniques))


@dataclass(frozen=True)
class RidesSummary:
    """The rail's rows, and how many techniques each specialty function rides."""

    rows: list[RidesRow]
    specialty_counts: dict[str, int]


@dataclass(frozen=True)
class PayloadLine:
    """One payload row in plain words, with its stock admin pages."""

    kind: str
    summary: str
    change_url: str

    @property
    def popup_url(self) -> str:
        return f"{self.change_url}?_popup=1"


@dataclass(frozen=True)
class HolderImpact:
    """One live holder of a pick an unsaved edit changes: what was paid and what else is held."""

    holder_name: str
    picks_url: str
    #: Every perk the holder's thread holds, as (pk, stored name, points spent on it).
    chosen: tuple[tuple[int, str, int], ...] = ()


@dataclass(frozen=True)
class HolderLine:
    """One holder under one changed pick: the other picks they hold, and what they paid."""

    impact: HolderImpact
    others: list[str]
    points_spent: int

    @property
    def text(self) -> str:
        """What follows the holder's name, e.g. "also holds Static Halo. 2 points stay spent."."""
        paid = f"{self.points_spent} points paid stay spent."
        if self.others:
            return f"also holds {_and_list(self.others)}. {paid}"
        return paid


#: Spelled-out counts for the warning's opening sentence.
_COUNT_WORDS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")


@dataclass(frozen=True)
class PickChange:
    """One held pick an unsaved edit reprices or deletes, with each holder it moves."""

    name: str
    old_price: int
    new_price: int | None
    holders: list[HolderLine]

    @property
    def headline(self) -> str:
        count = len(self.holders)
        if self.new_price is None:
            noun = "holder" if count == 1 else "holders"
            return f"Deleting {self.name} reaches {count} {noun}."
        word = _COUNT_WORDS[count] if count < len(_COUNT_WORDS) else str(count)
        holds = "character holds it" if count == 1 else "characters hold it"
        return (
            f"{self.name}'s cost goes from {self.old_price} to {self.new_price} perk points. "
            f"{word} {holds}."
        )


def _and_list(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


#: How long the header chip's description clause may run before it is cut.
CLAUSE_LENGTH = 40


def description_clause(text: str) -> str:
    """The description's first clause, lower-cased, for the header chip: "ranged damage"."""
    first = re.split(r"[.;:,!?\n]", text.strip(), maxsplit=1)[0].strip()
    if len(first) > CLAUSE_LENGTH:
        first = first[:CLAUSE_LENGTH].rsplit(" ", 1)[0] + "..."
    if len(first) > 1 and first[1:2].islower():
        first = first[0].lower() + first[1:]
    return first


def role_picks(role: CovenantRole) -> list[VowFocusPick]:
    """The vow's picks by level then name.

    Each pick's limits come from its own ``cached_limits``, which the identity map keeps
    between requests and a limit's save or delete clears.
    """
    return list(
        VowFocusPick.objects.filter(target_covenant_role=role).order_by("min_thread_level", "name")
    )


def holders_by_pick(role: CovenantRole) -> dict[int, int]:
    """How many live threads hold each of the vow's picks, in one query.

    A holding counts while it is held (never refunded) and its thread is not retired.
    """
    pick_ids = (
        ThreadPerkHolding.objects.held()
        .filter(perk__target_covenant_role=role, thread__retired_at__isnull=True)
        .values_list("perk_id", flat=True)
    )
    return dict(Counter(pick_ids))


def undeletable_pick_names(pick_ids: set[int]) -> list[str]:
    """Names of picks a thread holds or once held: a holding row keeps its perk (PROTECT)."""
    if not pick_ids:
        return []
    return list(
        VowFocusPick.objects.filter(pk__in=pick_ids, holdings__isnull=False)
        .distinct()
        .order_by("name")
        .values_list("name", flat=True)
    )


def limits_text(limits: list[ThreadPerkLimit]) -> str:
    """The pick's limits in one short line: "Target ×0.5, Cost -1", or "none"."""
    parts: list[str] = []
    for limit in limits:
        label = limit.get_kind_display()
        if limit.kind in FOCUS_PICK_FREQUENCY_LIMIT_KINDS:
            parts.append(f"{label} ×{limit.frequency_tenths / FOCUS_PICK_LIMIT_FREQUENCY_FULL}")
        else:
            parts.append(f"{label} -{limit.reduction}")
    return ", ".join(parts) or "none"


def picks_by_level(role: CovenantRole) -> list[LevelGroup]:
    """Every pick level (10, 20, 30), each with its picks (an empty level too)."""
    held = holders_by_pick(role)
    groups = {level: LevelGroup(level=level) for level in VOW_FOCUS_PICK_LEVELS}
    for pick in role_picks(role):
        group = groups.setdefault(pick.min_thread_level, LevelGroup(level=pick.min_thread_level))
        group.picks.append(
            PickRow(
                pick=pick,
                price=pick_price(pick),
                held_by=held.get(pick.pk, 0),
                limits=limits_text(pick.cached_limits),
            )
        )
    return [groups[level] for level in sorted(groups)]


def _rides_label(effect: VowAddedEffect) -> str:
    function = effect.get_function_display()
    if effect.technique_id is not None:
        return f"{function}, only {effect.technique.name}"
    if effect.gift_id is not None:
        return f"{function}, {effect.gift.name}"
    return f"{function}, any gift"


def _rides_row(label: str, techniques: list) -> RidesRow:
    return RidesRow(
        label=label,
        count=len(techniques),
        techniques=[
            TechniqueLink(name=t.name, url=_change_url("technique", t.pk))
            for t in techniques[:RIDES_SAMPLE]
        ],
    )


def rides_summary(role: CovenantRole) -> RidesSummary:
    """What the vow rides: each specialty, then the added effects by function and narrowing.

    A specialty rides every catalog technique carrying its function; an added effect group
    narrows that list through the cast path's own ``effect_rides_technique``. One query for
    the specialties, one for the effects, one for every technique they name.
    """
    specialties = list(CovenantRoleTechniqueSpecialty.objects.filter(covenant_role=role))
    effects = VowAddedEffect.objects.filter(covenant_role=role).select_related("gift", "technique")
    groups: dict[tuple[str, int | None, int | None], VowAddedEffect] = {}
    for effect in effects:
        groups.setdefault((effect.function, effect.gift_id, effect.technique_id), effect)
    by_function = techniques_by_function(
        {s.function for s in specialties} | {e.function for e in groups.values()}
    )
    rows = [
        _rides_row(f"{s.get_function_display()} specialty", by_function[s.function])
        for s in sorted(specialties, key=lambda s: s.get_function_display())
    ]
    effect_rows = [
        _rides_row(
            _rides_label(effect),
            [
                technique
                for technique in by_function[effect.function]
                if effect_rides_technique(effect, technique, {effect.function})
            ],
        )
        for effect in groups.values()
    ]
    rows.extend(sorted(effect_rows, key=lambda row: row.label))
    counts = {s.function: len(by_function[s.function]) for s in specialties}
    return RidesSummary(rows=rows, specialty_counts=counts)


def _change_url(model_name: str, pk: int) -> str:
    return reverse(f"admin:arxii_{model_name}_change", args=[pk])


def add_url(model_name: str, role: CovenantRole, pick: VowFocusPick | None = None) -> str:
    """The stock admin add form for a payload row, prefilled with the vow and the pick."""
    params: dict[str, int] = {"covenant_role": role.pk}
    if pick is not None:
        params["focus_pick"] = pick.pk
    query = urlencode({**params, "_popup": 1})
    return f"{reverse(f'admin:arxii_{model_name}_add')}?{query}"


def payload_summaries(role: CovenantRole) -> dict[int | None, list[PayloadLine]]:
    """Every payload row of the vow keyed by its focus pick's pk (``None`` is the base vow)."""
    lines: dict[int | None, list[PayloadLine]] = {}
    effects = (
        VowAddedEffect.objects.filter(covenant_role=role)
        .select_related("gift", "technique")
        .prefetch_related(*payload_prefetches())
    )
    for effect in effects:
        lines.setdefault(effect.focus_pick_id, []).append(
            PayloadLine(
                kind="Added effect",
                summary=summarize_vow_added_effect(effect),
                change_url=_change_url("vowaddedeffect", effect.pk),
            )
        )
    situations: dict[int, list[str]] = {}
    for row in VowSituationalPerkSituation.objects.filter(perk__covenant_role=role):
        situations.setdefault(row.perk_id, []).append(row.get_situation_display())
    rungs: dict[int, list[VowSituationalPerkRung]] = {}
    for rung in VowSituationalPerkRung.objects.filter(perk__covenant_role=role).order_by(
        "perk_id", "rung_number"
    ):
        rungs.setdefault(rung.perk_id, []).append(rung)
    for perk in VowSituationalPerk.objects.filter(covenant_role=role):
        lines.setdefault(perk.focus_pick_id, []).append(
            PayloadLine(
                kind="Situational perk",
                summary=summarize_situational_perk(
                    perk, situations.get(perk.pk, []), rungs.get(perk.pk, [])
                ),
                change_url=_change_url("vowsituationalperk", perk.pk),
            )
        )
    scalings = VowStatScaling.objects.filter(covenant_role=role).select_related(
        "modifier_target__category"
    )
    for scaling in scalings:
        lines.setdefault(scaling.focus_pick_id, []).append(
            PayloadLine(
                kind="Stat scaling",
                summary=summarize_stat_scaling(scaling),
                change_url=_change_url("vowstatscaling", scaling.pk),
            )
        )
    return lines


@dataclass(frozen=True)
class StoredPick:
    """A pick's name, level and price as the database holds them, read before any form binds."""

    name: str
    level: int
    price: int


def stored_picks(role: CovenantRole) -> dict[int, StoredPick]:
    """Each of the vow's picks as stored, keyed by pk.

    Validating a pick or limit form writes the posted values onto the identity-mapped
    row, so a POST reads this before binding and hands it to ``holder_impact``.
    """
    return {
        pick.pk: StoredPick(name=pick.name, level=pick.min_thread_level, price=pick_price(pick))
        for pick in role_picks(role)
    }


def _holdings_of_holders_of(pick_ids: set[int]) -> list[ThreadPerkHolding]:
    """Every held perk of this vow on each live thread that holds any of ``pick_ids``."""
    thread_ids = (
        ThreadPerkHolding.objects.held()
        .filter(perk_id__in=pick_ids, thread__retired_at__isnull=True)
        .values("thread_id")
    )
    return list(
        ThreadPerkHolding.objects.held()
        .filter(thread_id__in=thread_ids)
        .select_related("thread__owner__character", "perk")
        .order_by("thread__owner__character__db_key", "perk__min_thread_level", "perk__name")
    )


def holder_impact(
    role: CovenantRole,
    new_prices: Mapping[int, int | None],
    stored: Mapping[int, StoredPick] | None = None,
) -> list[HolderImpact]:
    """Each live holder of a pick an edit reprices or deletes, with what they paid.

    ``new_prices`` maps a pick of ``role`` to the price the edit leaves it at, or
    ``None`` for a pick the edit deletes. A pick whose price does not change moves
    nothing. What a holder paid is stored on the holding (``points_spent``), so a price
    change never alters it. ``stored`` is ``stored_picks(role)`` read before any form
    bound; without it the picks are read now.
    """
    stored = dict(stored) if stored is not None else stored_picks(role)
    changed = {
        pick_id
        for pick_id, price in new_prices.items()
        if pick_id in stored and price != stored[pick_id].price
    }
    if not changed:
        return []
    by_thread: dict[int, list[ThreadPerkHolding]] = {}
    for holding in _holdings_of_holders_of(changed):
        by_thread.setdefault(holding.thread_id, []).append(holding)
    impacts: list[HolderImpact] = []
    for holdings in by_thread.values():
        sheet = holdings[0].thread.owner
        impacts.append(
            HolderImpact(
                holder_name=sheet.character.db_key,
                picks_url=reverse("admin_kit_view", args=[sheet.pk]),
                chosen=tuple(
                    (
                        h.perk_id,
                        stored[h.perk_id].name if h.perk_id in stored else h.perk.name,
                        h.points_spent,
                    )
                    for h in holdings
                ),
            )
        )
    return impacts


def pick_changes(
    role: CovenantRole,
    new_prices: Mapping[int, int | None],
    stored: Mapping[int, StoredPick] | None = None,
) -> list[PickChange]:
    """Each held pick an edit reprices or deletes, with every holder it reaches (#4880).

    Built on ``holder_impact``: a pick with no live holder is left out. Ordered by level,
    then name, as the page lists picks.
    """
    stored = dict(stored) if stored is not None else stored_picks(role)
    impacts = holder_impact(role, new_prices, stored)
    changes: list[PickChange] = []
    ordered = sorted(stored.items(), key=lambda item: (item[1].level, item[1].name))
    for pick_id, pick in ordered:
        if pick_id not in new_prices or new_prices[pick_id] == pick.price:
            continue
        holders = [
            HolderLine(
                impact=impact,
                others=[name for chosen_id, name, _ in impact.chosen if chosen_id != pick_id],
                points_spent=next(
                    paid for chosen_id, _, paid in impact.chosen if chosen_id == pick_id
                ),
            )
            for impact in impacts
            if any(chosen_id == pick_id for chosen_id, _, _ in impact.chosen)
        ]
        if holders:
            changes.append(
                PickChange(
                    name=pick.name,
                    old_price=pick.price,
                    new_price=new_prices[pick_id],
                    holders=holders,
                )
            )
    return changes
