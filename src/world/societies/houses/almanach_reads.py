"""Almanach de Catenys (#3983) read payloads: the ladder and the house document.

Both reads are built from one in-memory pass over a realm's ``Title`` rows plus
its ``Area`` graph, never a per-row query — the (Postgres-only) area closure
matview isn't available on the SQLite test tier, so ancestry is walked over a
realm-wide ``Area.parent`` map built once. ``Domain.pk`` is always the same
value as its ``Area.pk`` (``Domain.area`` is a primary-key OneToOne), so a
title's ``seat_domain_id`` doubles as "the id of the barony-level Area at the
bottom of its chain" with no extra lookup.

**Ladder rows** (``ladder_for_realm``): one ``LadderRow`` per ``Title`` in the
realm, ordered by the Area's ancestry depth then name.

- ``state``/``claimable`` read straight off ``house_id``/``is_claimable``.
  ``is_defined`` is ``bool(name)``; an undefined name still renders
  ``state == "Unclaimed"`` (definedness and holding are independent axes).
- ``parent_title_id`` is the title whose own rung Area is the nearest
  ancestor Area that is itself a rung (i.e. is some other title's own-tier
  Area) — this is the graph ``sworn_to``/``vassals``/``unclaimed_by_tier``
  all walk.
- A row is a *chain top* when it is the highest-tier title sharing its
  ``seat_domain_id`` (``almanach._family_top``); a title with no seat shares
  it with nothing, so it is always its own chain top (#4237). A non-top row (an internal
  chain member — a duchy's own unnamed county/barony) always reports its
  chain top's name via both ``comes_with`` and ``sworn_to``: it isn't an
  independent rung, so it has nothing of its own to report.
- ``sworn_to`` for a chain-top row walks ``parent_title_id`` up to the
  nearest *held* ancestor (the containment liege) and reports that house's
  name — with a `` (crown)`` suffix only when the row itself is *held* and
  that liege holds the realm's highest present tier. An unclaimed chain top
  reports the same liege name with no suffix (nothing is sworn yet); with no
  held ancestor at all it falls back to the immediate parent rung's own name
  (or "Undefined" for an unnamed parent), and with no parent at all it is "".
- ``chain_top_id`` is the title_id of the chain top this row belongs to
  (itself, for a chain top). It is what a client keys chain membership on:
  ``comes_with`` carries the top's NAME, which is "" for an undefined top,
  so name-matching silently failed for exactly the rows the definer most
  needs to see grouped (#3983 review I5). ``comes_with`` stays display-only.
- ``claimant_name`` is the first ``TitleClaim`` on the title (a character's
  name, or the house a carried contested-title claim came from), "" when
  nobody claims it: the contested-title row the plate draws as
  "Brasa · Cinderus · Luxen · claimed · Piropa" (ADR-0313, extended by #4983).
- ``family_id`` is the holding house's family (null for no house or a house
  rooted in none). ``land_line``/``land_text`` are the description of the
  rung's own Area and of the Domain on that Area (a duchy and above have no
  Domain, so no long text), "" when empty or a "PLACEHOLDER" text (#6163).
- ``state`` is Titular or Potential for a rung whose ``station`` says so,
  else Held/Unclaimed; ``station`` rides along raw (#4983).
- ``is_seat_of`` fires only for a BARONY-tier, held, non-top row: it names
  the house holding the higher rung whose seat this barony is.
- ``demesne``: a held row counts BARONY-tier titles in its own Area subtree
  sharing its house; an unclaimed row is 1 exactly when its own chain's
  barony is itself still unclaimed (always true today — a chain's house is
  set uniformly across the whole family), else 0.
- ``vassals``: direct child rungs (``parent_title_id == this``) that don't
  share this row's own ``seat_domain_id`` (i.e. aren't on its own chain). An
  unclaimed row counts child rows; a held row counts the *distinct houses*
  among held children only (an unclaimed child isn't a vassal yet, and one
  house holding two direct child chains counts once).
- ``unclaimed_by_tier``: every unclaimed chain top counts at its own tier.
  Additionally, a BARONY-tier chain member whose immediate
  ``parent_title_id`` is itself a chain top counts at BARONY — this is what
  makes a county/march's own one-barony seat count as an available barony
  even though it isn't independently claimable, while a duchy/kingdom's own
  seat chain (buried two-plus hops down) does not, since that barony is
  already represented by the duchy/kingdom row's own ``demesne``.
- ``for_definer=True`` drops any row whose own house, or any held house
  above it up the ``parent_title_id`` chain, has no ``published_at`` — an
  unclaimed rung stays visible as long as nothing unpublished sits above it.

**The house document** (``document_for_house``) folds ``house``/``family``/
``household``/``realm``/``lands``/``estate`` into plain dicts (``household``
and ``estate`` are lists of dicts — naturally repeating, not aggregates) so
Task 5 can serialize the payload with plain DRF fields, no nested
dataclasses. ``realm``'s ``demesne``/``vassals`` lists and ``lands`` reuse
the same title/Area maps ``ladder_for_realm`` builds, so the two reads never
diverge. ``realm["demesne"]`` is every barony-tier title the house holds
directly, wherever it sits (a barony seated inside a vassal's own county is
still the house's own land); ``realm["vassals"]`` is every direct child rung
of ANY title the house holds — not only its own top chain — excluding
children that are themselves on one of the house's own chains.
``household`` is filtered to retainer Vacancy rows (no ``kin_node``/
``kin_pool`` link — those mark an appable kin slot, never a household
position) at the Household rank; each row's ``position`` is its display label
(``household_position_label``), not the unique name the Vacancy is keyed by.
``staff=True`` reads the family tree with
the omniscient viewer (mechanical truth); otherwise the caller's own
``viewer`` gates what's visible, exactly like every other kinship read.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist

from core.text import authored_text_or_blank
from world.areas.constants import AreaLevel
from world.areas.models import Area
from world.game_clock.services import format_ic_month_day
from world.locations.models import LocationOwnership
from world.roster.constants import NOBLE_KIND_NAME
from world.roster.models import FamilyMembership, Kinsperson
from world.roster.services.kinship import OMNISCIENT, family_tree_for
from world.societies.houses.almanach import (
    HOUSEHOLD_RANK_TITLE,
    UNDEFINED_AREA_NAME,
    _family_top,
    household_position_label,
)
from world.societies.houses.constants import (
    TIER_TO_AREA_LEVEL,
    TITLE_TIER_RANK,
    TitleStation,
    TitleTier,
)
from world.societies.houses.demography import populations_now
from world.societies.houses.models import (
    Domain,
    DomainHolding,
    HouseCharterOption,
    HouseCharterQuestion,
    HouseTemplate,
    NobiliaryParticle,
    Title,
    TitleClaim,
)
from world.societies.houses.services import realm_for_house, resolve_particle
from world.societies.models import Organization, Vacancy

if TYPE_CHECKING:
    from collections.abc import Sequence

    from world.character_creation.types import HeldPicks
    from world.realms.models import Realm


@dataclass
class LadderRow:
    """One rung of the realm ladder, ready to serialize (Task 5)."""

    title_id: int
    name: str
    is_defined: bool
    tier: str
    level: int
    parent_title_id: int | None
    house_id: int | None
    house_name: str
    state: str
    is_seat_of: str
    sworn_to: str
    sworn_to_house_id: int | None
    sworn_to_title_id: int | None
    demesne: int
    vassals: int
    population: int
    claimable: bool
    seat_domain_id: int | None
    comes_with: str
    chain_top_id: int
    claimant_name: str
    station: str
    family_id: int | None
    land_line: str
    land_text: str


@dataclass
class LadderPayload:
    """A realm's whole ladder: every rung plus per-tier unclaimed counts."""

    rows: list[LadderRow]
    unclaimed_by_tier: dict[str, int]


@dataclass
class HouseDocument:
    """The Almanach's house document: plain dicts/lists per section.

    ``books``, ``forces``, ``openings`` and ``turf`` are the chapters #4239
    added (``almanach_pages.house_chapters``); ``turf`` is ``None`` for a
    house that holds none, so a noble document carries no turf key worth
    drawing."""

    house: dict
    family: dict
    household: list[dict]
    realm: dict
    lands: dict
    estate: list[dict]
    books: dict = field(default_factory=dict)
    forces: list[dict] = field(default_factory=list)
    openings: dict = field(default_factory=dict)
    turf: dict | None = None


@dataclass
class RealmCharter:
    """The realm-level defaults the definer ladder shows before any claim
    exists (Task 3, #3983 Plan B): mirrors ``_house_payload``'s
    ``default_succession_law`` shape for the law, and ``resolve_particle``'s
    band rule (blank-floor row) for the particle."""

    succession_law: dict | None
    particle: dict
    quiddity_prompt: str
    capital_name: str


def _subtree_area_ids(root: int, children_by_area: dict[int | None, list[int]]) -> set[int]:
    """Every Area id in ``root``'s subtree (inclusive), walked in memory."""
    found = {root}
    frontier = [root]
    while frontier:
        nxt: list[int] = []
        for area_id in frontier:
            for child_id in children_by_area.get(area_id, []):
                if child_id not in found:
                    found.add(child_id)
                    nxt.append(child_id)
        frontier = nxt
    return found


def _area_maps(
    realm_id: int,
) -> tuple[dict[int, int | None], dict[int, int], dict[int | None, list[int]], dict[int, int]]:
    """One Area query for the whole realm: parent/level lookups, a
    parent->children index, and each Area's ancestry depth (BFS from the
    roots — no parent, or a parent outside this realm's own Area set).

    ``.values_list`` rather than ``.only()``: Area is identity-mapped
    (SharedMemoryModel), and a narrowed ``.only()`` load leaves the resident
    instance permanently missing columns for the rest of the process
    (ADR-0261) — a scalar-only projection never touches the cache.
    """
    rows = Area.objects.filter(realm_id=realm_id).values_list("pk", "parent_id", "level")
    parent_by_area: dict[int, int | None] = {}
    level_by_area: dict[int, int] = {}
    children_by_area: dict[int | None, list[int]] = defaultdict(list)
    for pk, parent_id, level in rows:
        parent_by_area[pk] = parent_id
        level_by_area[pk] = level
        children_by_area[parent_id].append(pk)

    depth_by_area: dict[int, int] = {}
    frontier = [pk for pk, parent_id in parent_by_area.items() if parent_id not in parent_by_area]
    depth = 0
    while frontier:
        for area_id in frontier:
            depth_by_area[area_id] = depth
        frontier = [c for pk in frontier for c in children_by_area.get(pk, [])]
        depth += 1
    return parent_by_area, level_by_area, children_by_area, depth_by_area


def _own_rung_areas(
    titles: list[Title], parent_by_area: dict[int, int | None], level_by_area: dict[int, int]
) -> dict[int, int | None]:
    """Each title's own rung Area id: walk up from its (shared) seat Area
    until the level matches the title's own tier (mirrors
    ``almanach._rung_area``, in memory — a per-row DB walk here would be an
    N+1 across the realm)."""
    own_area_by_title: dict[int, int | None] = {}
    for t in titles:
        target_level = TIER_TO_AREA_LEVEL[t.tier]
        area_id = t.seat_domain_id
        while area_id is not None and level_by_area.get(area_id) != target_level:
            area_id = parent_by_area.get(area_id)
        own_area_by_title[t.pk] = area_id
    return own_area_by_title


def _parent_title_ids(
    titles: list[Title],
    own_area_by_title: dict[int, int | None],
    parent_by_area: dict[int, int | None],
) -> dict[int, int | None]:
    """Each title's ``parent_title_id``: the nearest ancestor Area that is
    itself some title's own rung Area."""
    title_by_area = {
        area_id: title_pk for title_pk, area_id in own_area_by_title.items() if area_id is not None
    }
    parent_title_by_title: dict[int, int | None] = {}
    for t in titles:
        area_id = own_area_by_title.get(t.pk)
        walker = parent_by_area.get(area_id) if area_id is not None else None
        found = None
        while walker is not None:
            if walker in title_by_area:
                found = title_by_area[walker]
                break
            walker = parent_by_area.get(walker)
        parent_title_by_title[t.pk] = found
    return parent_title_by_title


@dataclass
class _TitleTopology:
    """The title and seat relationships shared by counts and full ladder rows."""

    titles_by_pk: dict[int, Title]
    parent_title_by_title: dict[int, int | None]
    family_top_by_seat: dict[int, int]

    def is_top(self, t: Title) -> bool:
        """Whether ``t`` is the highest-tier title sharing its seat (its
        own chain's top), not an internal chain member.

        A title with no seat shares it with nothing, so it is its own top,
        which is what ``chain_top_id`` reports for it too. ``seat_domain`` is
        nullable and goes null when the seat's domain is deleted; reading such
        a title as a chain member looked up the top of seat ``None`` and took
        down the whole realm list (#4237)."""
        if t.seat_domain_id is None:
            return True
        return self.family_top_by_seat.get(t.seat_domain_id) == t.pk


@dataclass
class _RealmGraph(_TitleTopology):
    """The realm's topology and the extra data required for full ladder rows."""

    children_by_parent_title: dict[int, list[Title]]
    barony_by_seat: dict[int, Title]
    own_area_by_title: dict[int, int | None]
    depth_by_area: dict[int, int]
    children_by_area: dict[int | None, list[int]]
    top_tier_house_ids: set[int]
    first_claim_by_title: dict[int, TitleClaim]
    population_by_area: dict[int, int]
    area_text_by_area: dict[int, str]
    domain_text_by_area: dict[int, str]

    def population_under(self, area_id: int | None) -> int:
        """The people on ``area_id``'s own land plus every Domain beneath it (#5069): a
        county's or a barony's own figure, a duchy's or a kingdom's the sum."""
        if area_id is None:
            return 0
        own = self.population_by_area.get(area_id)
        if own is not None:
            return own
        return sum(
            self.population_by_area.get(pk, 0)
            for pk in _subtree_area_ids(area_id, self.children_by_area)
        )

    def liege_title(self, title_pk: int) -> Title | None:
        """Nearest ancestor rung (via ``parent_title_id``) with a house set."""
        current = self.parent_title_by_title.get(title_pk)
        while current is not None:
            candidate = self.titles_by_pk[current]
            if candidate.house_id is not None:
                return candidate
            current = self.parent_title_by_title.get(current)
        return None

    def definer_hidden(self, title_pk: int) -> bool:
        """This row, or any held rung above it, belongs to an unpublished house."""
        current: int | None = title_pk
        while current is not None:
            t = self.titles_by_pk[current]
            if t.house_id is not None and t.house.published_at is None:
                return True
            current = self.parent_title_by_title.get(current)
        return False


def _title_topology(
    titles: list[Title],
    own_area_by_title: dict[int, int | None],
    parent_by_area: dict[int, int | None],
) -> _TitleTopology:
    by_seat: dict[int, list[Title]] = defaultdict(list)
    for title in titles:
        if title.seat_domain_id is not None:
            by_seat[title.seat_domain_id].append(title)
    return _TitleTopology(
        titles_by_pk={title.pk: title for title in titles},
        parent_title_by_title=_parent_title_ids(titles, own_area_by_title, parent_by_area),
        family_top_by_seat={seat_id: _family_top(group).pk for seat_id, group in by_seat.items()},
    )


def _realm_graph(realm_id: int) -> _RealmGraph | None:
    """One Title query, one Area query, everything else walked in memory.
    ``None`` when the realm has no titles at all."""
    titles = list(
        Title.objects.filter(realm_id=realm_id).select_related(
            "house", "seat_domain", "pledged_liege__house"
        )
    )
    if not titles:
        return None
    first_claim_by_title: dict[int, TitleClaim] = {}
    for claim in (
        TitleClaim.objects.filter(title__realm_id=realm_id)
        .select_related("house", "claimant__character")
        .order_by("title_id", "since", "pk")
    ):
        first_claim_by_title.setdefault(claim.title_id, claim)

    parent_by_area, level_by_area, children_by_area, depth_by_area = _area_maps(realm_id)
    own_area_by_title = _own_rung_areas(titles, parent_by_area, level_by_area)
    topology = _title_topology(titles, own_area_by_title, parent_by_area)

    children_by_parent_title: dict[int, list[Title]] = defaultdict(list)
    for t in titles:
        parent_id = topology.parent_title_by_title.get(t.pk)
        if parent_id is not None:
            children_by_parent_title[parent_id].append(t)

    barony_by_seat: dict[int, Title] = {
        t.seat_domain_id: t for t in titles if t.tier == TitleTier.BARONY and t.seat_domain_id
    }
    top_tier_rank = max(TITLE_TIER_RANK[t.tier] for t in titles)
    top_tier_house_ids = {
        t.house_id for t in titles if TITLE_TIER_RANK[t.tier] == top_tier_rank and t.house_id
    }
    # The people on every piece of land, once, by formula (#5069): a county's and a
    # barony's own, summed on read for the rungs above them.
    domains = list(Domain.objects.filter(area__realm_id=realm_id))
    population_by_area = populations_now(domains)
    # The land's two texts a player reads (#6163): the rung's Area's description and
    # its Domain's (a duchy and above have none). One flat Area query; the Domains
    # are the rows already read for the population.
    area_text_by_area = dict(
        Area.objects.filter(realm_id=realm_id)
        .exclude(description="")
        .values_list("pk", "description")
    )
    domain_text_by_area = {domain.pk: domain.description for domain in domains}

    return _RealmGraph(
        population_by_area=population_by_area,
        area_text_by_area=area_text_by_area,
        domain_text_by_area=domain_text_by_area,
        titles_by_pk=topology.titles_by_pk,
        parent_title_by_title=topology.parent_title_by_title,
        children_by_parent_title=dict(children_by_parent_title),
        family_top_by_seat=topology.family_top_by_seat,
        barony_by_seat=barony_by_seat,
        own_area_by_title=own_area_by_title,
        depth_by_area=depth_by_area,
        children_by_area=children_by_area,
        top_tier_house_ids=top_tier_house_ids,
        first_claim_by_title=first_claim_by_title,
    )


@dataclass(frozen=True)
class _Oath:
    """What a rung's ``sworn_to`` cell says, and the house or title that name is
    (#5106), so the staff ladder can open it. At most one of the ids is set."""

    sworn_to: str = ""
    comes_with: str = ""
    house_id: int | None = None
    title_id: int | None = None


def _sworn_to_and_comes_with(
    t: Title, graph: _RealmGraph, *, top: bool, parent_id: int | None
) -> _Oath:
    """See the module docstring's ``sworn_to``/``comes_with`` rules."""
    if not top:
        top_title = graph.titles_by_pk[graph.family_top_by_seat[t.seat_domain_id]]
        return _Oath(top_title.name, top_title.name, title_id=top_title.pk)
    # #4983: a pledged crown, when held, is the oath, whatever the land says (the
    # same rule ``assign_holder`` writes); the pledge is a crown, so it reads as one.
    if t.pledged_liege_id is not None and t.pledged_liege.house_id is not None:
        house = t.pledged_liege.house
        return _Oath(f"{house.name} (crown)", house_id=house.pk)
    liege = graph.liege_title(t.pk)
    if t.house_id is not None:
        if liege is None:
            return _Oath()
        suffix = " (crown)" if liege.house_id in graph.top_tier_house_ids else ""
        return _Oath(f"{liege.house.name}{suffix}", house_id=liege.house_id)
    if liege is not None:
        return _Oath(liege.house.name, house_id=liege.house_id)
    if parent_id is not None:
        name = graph.titles_by_pk[parent_id].name or UNDEFINED_AREA_NAME
        return _Oath(name, title_id=parent_id)
    return _Oath()


def _demesne_for(t: Title, graph: _RealmGraph, own_area_id: int | None) -> int:
    """See the module docstring's ``demesne`` rule."""
    if t.house_id is not None:
        subtree = _subtree_area_ids(own_area_id, graph.children_by_area) if own_area_id else set()
        return sum(
            1
            for seat_id, barony in graph.barony_by_seat.items()
            if barony.house_id == t.house_id and seat_id in subtree
        )
    own_barony = graph.barony_by_seat.get(t.seat_domain_id)
    return 1 if own_barony is not None and own_barony.house_id is None else 0


def _vassals_for(t: Title, graph: _RealmGraph) -> int:
    """See the module docstring's ``vassals`` rule."""
    direct_children = graph.children_by_parent_title.get(t.pk, [])
    not_on_chain = [c for c in direct_children if c.seat_domain_id != t.seat_domain_id]
    if t.house_id is not None:
        return len({c.house_id for c in not_on_chain if c.house_id is not None})
    return len(not_on_chain)


def _unclaimed_tier_hit(t: Title, graph: _TitleTopology, *, top: bool) -> str | None:
    """The tier this (unclaimed) title counts toward in ``unclaimed_by_tier``,
    or ``None`` if it doesn't count at all. See the module docstring."""
    if t.house_id is not None:
        return None
    if top:
        return t.tier
    if t.tier == TitleTier.BARONY:
        parent_id = graph.parent_title_by_title.get(t.pk)
        if parent_id is not None and graph.is_top(graph.titles_by_pk[parent_id]):
            return TitleTier.BARONY
    return None


def unclaimed_counts_by_realm(realm_ids: list[int]) -> dict[int, dict[str, int]]:
    """Count unclaimed rungs across a page of realms with two bulk queries."""
    titles_by_realm: dict[int, list[Title]] = defaultdict(list)
    for title in Title.objects.filter(realm_id__in=realm_ids):
        titles_by_realm[title.realm_id].append(title)

    parents_by_realm: dict[int, dict[int, int | None]] = defaultdict(dict)
    levels_by_realm: dict[int, dict[int, int]] = defaultdict(dict)
    areas = Area.objects.filter(realm_id__in=titles_by_realm).values_list(
        "realm_id", "pk", "parent_id", "level"
    )
    for realm_id, pk, parent_id, level in areas:
        parents_by_realm[realm_id][pk] = parent_id
        levels_by_realm[realm_id][pk] = level

    result: dict[int, dict[str, int]] = {}
    for realm_id, titles in titles_by_realm.items():
        parents = parents_by_realm[realm_id]
        own_areas = _own_rung_areas(titles, parents, levels_by_realm[realm_id])
        topology = _title_topology(titles, own_areas, parents)
        counts: dict[str, int] = defaultdict(int)
        for title in titles:
            hit = _unclaimed_tier_hit(title, topology, top=topology.is_top(title))
            if hit is not None:
                counts[hit] += 1
        result[realm_id] = dict(counts)
    return result


def _row_for(t: Title, graph: _RealmGraph) -> LadderRow:
    """One ``LadderRow`` for ``t``, per the module docstring's field rules."""
    top = graph.is_top(t)
    parent_id = graph.parent_title_by_title.get(t.pk)
    own_area_id = graph.own_area_by_title.get(t.pk)
    oath = _sworn_to_and_comes_with(t, graph, top=top, parent_id=parent_id)
    is_seat_of = ""
    if t.tier == TitleTier.BARONY and t.house_id is not None and not top:
        is_seat_of = t.house.name
    return LadderRow(
        title_id=t.pk,
        name=t.name,
        is_defined=bool(t.name),
        tier=t.tier,
        level=graph.depth_by_area.get(own_area_id, 0) if own_area_id is not None else 0,
        parent_title_id=parent_id,
        house_id=t.house_id,
        house_name=t.house.name if t.house_id is not None else "",
        state=_state_word(t),
        is_seat_of=is_seat_of,
        sworn_to=oath.sworn_to,
        sworn_to_house_id=oath.house_id,
        sworn_to_title_id=oath.title_id,
        demesne=_demesne_for(t, graph, own_area_id),
        vassals=_vassals_for(t, graph),
        population=graph.population_under(own_area_id),
        claimable=t.is_claimable,
        seat_domain_id=t.seat_domain_id,
        comes_with=oath.comes_with,
        chain_top_id=graph.family_top_by_seat.get(t.seat_domain_id, t.pk),
        claimant_name=claimant_label(graph.first_claim_by_title.get(t.pk)),
        station=t.station,
        family_id=t.house.family_id if t.house_id is not None else None,
        land_line=_land_text(graph.area_text_by_area, own_area_id),
        land_text=_land_text(graph.domain_text_by_area, own_area_id),
    )


def _land_text(texts: dict[int, str], area_id: int | None) -> str:
    """The text written on a rung's own Area or Domain, as a player may read it."""
    if area_id is None:
        return ""
    return authored_text_or_blank(texts.get(area_id, ""))


def _state_word(t: Title) -> str:
    """Held or Unclaimed for a seated rung; a titular or potential rung says so (#4983)."""
    if t.station != TitleStation.SEATED:
        return str(TitleStation(t.station).label)
    return "Held" if t.house_id is not None else "Unclaimed"


def claimant_label(claim: TitleClaim | None) -> str:
    """How a claim's claimant is named: the character, or the house a carried
    contested-title claim came from (ADR-0313); "" for no claim, the one-name
    "claimed by" cell the ladder plate draws."""
    if claim is None:
        return ""
    if claim.claimant_id is not None:
        character = claim.claimant.character
        return character.key if character is not None else f"sheet {claim.claimant_id}"
    return claim.house.name if claim.house_id is not None else ""


def _build_rows(
    realm_id: int, *, for_definer: bool = False, held_title_ids: frozenset[int] = frozenset()
) -> tuple[list[LadderRow], dict]:
    """The shared graph pass behind both ``ladder_for_realm`` and
    ``document_for_house``: one Title query, one Area query, everything else
    walked in memory. See the module docstring for the field rules.

    A land in ``held_title_ids`` is left out, row and count: another live application
    is defining a house on it (#6162)."""
    graph = _realm_graph(realm_id)
    if graph is None:
        return [], {}

    rows: list[LadderRow] = []
    unclaimed_by_tier: dict[str, int] = defaultdict(int)
    for t in graph.titles_by_pk.values():
        if t.pk in held_title_ids or (for_definer and graph.definer_hidden(t.pk)):
            continue
        rows.append(_row_for(t, graph))
        hit = _unclaimed_tier_hit(t, graph, top=graph.is_top(t))
        if hit is not None:
            unclaimed_by_tier[hit] += 1

    rows.sort(key=lambda r: (r.level, r.name))
    return rows, dict(unclaimed_by_tier)


def ladder_for_realm(
    realm: Realm, *, for_definer: bool = False, held: HeldPicks | None = None
) -> LadderPayload:
    """The realm's whole feudal ladder (#3983): every rung, plus per-tier
    unclaimed counts. ``for_definer=True`` hides any rung whose own house,
    or any held house above it, isn't published yet.

    ``held`` is what other live applications hold against the viewer (#6162). It is
    read on the definer cut only: there a held land is left out of the rows and the
    unclaimed counts. The staff cut always lists every land."""
    held_title_ids = held.title_ids if held is not None and for_definer else frozenset()
    rows, unclaimed_by_tier = _build_rows(
        realm.pk, for_definer=for_definer, held_title_ids=held_title_ids
    )
    return LadderPayload(rows=rows, unclaimed_by_tier=unclaimed_by_tier)


def _row_summary(row: LadderRow) -> dict:
    return {
        "title_id": row.title_id,
        "name": row.name,
        "held_by": row.house_name,
        "demesne": row.demesne,
        "vassals": row.vassals,
        "population": row.population,
    }


def _house_titles(house: Organization) -> list[Title]:
    return list(house.titles.select_related("house", "seat_domain").all())


def demesne_count(titles: Sequence[Title]) -> int:
    """How many baronies a house holds personally, given its own titles.

    The same rule ``_realm_payload``'s ``demesne`` list follows — a barony
    is the unit of land a house holds, wherever it lies (spec Decision 3) —
    expressed over a title list so a caller that already has the house's
    titles in hand (``OrganizationSerializer.house``, reading its
    prefetched ``titles``) gets the document's number with no second read.
    """
    return sum(1 for t in titles if t.tier == TitleTier.BARONY)


def _particle_payload(house: Organization) -> dict:
    """The house's particle pair, born and taken-in, as ``charter_for_realm``
    shapes it; both "" where the realm has none."""
    return {
        "born": resolve_particle(house.family),
        "taken_in": resolve_particle(house.family, taken_in=True),
    }


def facet_payload(facet) -> dict:
    """One picked facet as every house surface shows it (#2079, #4205, #4532): the question,
    the answer, its blurb, the being it is (if a god or totem) and the one Codex entry
    the answer opens. Shared by the org payload, the document and the family read, so
    a pick reads the same everywhere."""
    option = facet.option
    return {
        "definition": facet.definition.name,
        "definition_id": facet.definition_id,
        "option": option.name,
        "option_id": option.pk,
        "description": option.description,
        "being_name": option.being.name if option.being_id is not None else "",
        "target_entry_id": option.target_entry_id,
    }


def charter_questions_for_house(house: Organization) -> list[dict]:
    """The charter questions a staff house may answer from its page (#5064): every
    question attached to a Family Template of the house's realm, with its active
    options. A definer answers these at creation; a staff-made house answers them
    here. A house whose society has no realm, or a realm with no templates, gets
    an empty list."""
    realm = realm_for_house(house)
    if realm is None:
        return []
    questions = list(HouseCharterQuestion.objects.filter(templates__realm_id=realm.pk).distinct())
    options_by_question: dict[int, list[HouseCharterOption]] = defaultdict(list)
    for option in HouseCharterOption.objects.filter(
        definition__in=questions, is_active=True
    ).select_related("being", "codex_entry"):
        options_by_question[option.definition_id].append(option)
    return [
        {
            "id": question.pk,
            "name": question.name,
            "prompt": question.prompt,
            "min_picks": question.min_picks,
            "max_picks": question.max_picks,
            "sets_patron": question.sets_patron,
            "options": _question_choices(question, options_by_question[question.pk]),
        }
        for question in questions
    ]


def _question_choices(question: HouseCharterQuestion, options: list[HouseCharterOption]) -> list:
    """What a charter question offers: its authored options, or, for the patron
    question, the gods of its worship (#5110; ``id`` is then the god's)."""
    from world.societies.houses.creator import patron_choice_rows  # noqa: PLC0415

    rows = (
        patron_choice_rows(question)
        if question.sets_patron
        else [
            {
                "id": option.pk,
                "name": option.name,
                "description": option.description,
                "target_entry_id": option.target_entry_id,
            }
            for option in options
        ]
    )
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "target_entry_id": row["target_entry_id"],
        }
        for row in rows
    ]


def patron_payload(house: Organization, *, public_only: bool = False) -> dict | None:
    """The house's patron (#4205), the god under its own name (#5110), or ``None``:
    ``{"being_id", "being_name", "codex_entry_id"}`` read from
    ``Organization.patron``.

    ``public_only`` is for a reader who is not staff: a god whose Codex page is not
    public is not named to them. A god is public when it is picked, but its page can
    stop being public afterwards, and the house keeps its patron either way.
    """
    being = house.patron
    if being is None:
        return None
    if public_only and not (being.codex_entry is not None and being.codex_entry.is_public):
        return None
    return {
        "being_id": being.pk,
        "being_name": being.name,
        "codex_entry_id": being.codex_entry_id,
    }


def _house_payload(house: Organization) -> dict:
    law = house.default_succession_law
    law_payload = (
        {"name": law.name, "codex_entry_id": law.codex_entry_id} if law is not None else None
    )
    return {
        "id": house.pk,
        "name": house.name,
        "description": house.description,
        "words": house.words,
        "colors": house.colors,
        "primary_color": house.primary_color,
        "secondary_color": house.secondary_color,
        "sigil_description": house.sigil_description,
        "house_state": house.house_state,
        "published_at": house.published_at,
        "particle": _particle_payload(house),
        "default_succession_law": law_payload,
        "patron": patron_payload(house),
        "facets": [
            facet_payload(facet)
            for facet in house.facets.select_related("definition", "option", "option__being").all()
        ],
        "charter_questions": charter_questions_for_house(house),
        "features": [
            {
                "name": stamped.feature.name,
                "slug": stamped.feature.slug,
                "description": stamped.feature.description,
            }
            for stamped in house.features.select_related("feature").all()
        ],
        "offices": [
            {
                "slug": office.slug,
                "title": office.title,
                "holder_name": office.holder.name if office.holder_id else "",
            }
            for office in house.offices.select_related("holder").all()
        ],
        "observances": observance_rows(house),
    }


def observance_rows(house: Organization) -> list[dict]:
    """The house's days of remembrance (#4206) in calendar order, each with the
    game's one IC date spelling. Shared by the document and the org payload so
    both surfaces spell a day the same way."""
    return [
        {
            "ic_month": row.ic_month,
            "ic_day": row.ic_day,
            "name": row.name,
            "lore": row.lore,
            "when": format_ic_month_day(row.ic_month, row.ic_day),
        }
        for row in house.observances.all()
    ]


def _family_payload(
    house: Organization, viewer: object, *, staff: bool, titles: Sequence[Title] = ()
) -> dict:
    """The house's family tree, with the two stored facts the page labels it by.

    ``head_id`` is whoever holds the house's top title today, or None when it
    holds none or the title is vacant. Each node's ``basis`` is how that person
    is of this family (their active membership's basis; "" for a relative who
    is on the tree without being of the name). The tree seats a couple by
    ``basis`` and names the head by ``head_id``; before #5114 it did both from
    the order the people were entered in.
    """
    if house.family_id is None:
        return {"family_id": None, "head_id": None, "nodes": [], "parentage": [], "unions": []}
    payload = family_tree_for(house.family, OMNISCIENT if staff else viewer)
    # The staff cut's nodes already carry ``believed_deceased`` (the node
    # dict is viewer-aware since #3983's leak fix); this one query keeps the
    # key present on the non-staff cut too, where the node dict deliberately
    # omits it, so the document's shape never depends on who is reading.
    node_ids = [node["id"] for node in payload.nodes]
    believed = dict(
        Kinsperson.objects.filter(pk__in=node_ids).values_list("pk", "believed_deceased")
    )
    # Oldest first, so a person with two active rows in the family (a wrong
    # row not yet removed) reads by the newer one.
    basis = dict(
        FamilyMembership.objects.filter(
            family_id=house.family_id, ended_at__isnull=True, kinsperson_id__in=node_ids
        )
        .order_by("started_at", "pk")
        .values_list("kinsperson_id", "basis")
    )
    nodes = [
        {
            **node,
            "believed_deceased": believed.get(node["id"], False),
            "basis": basis.get(node["id"], ""),
        }
        for node in payload.nodes
    ]
    head_id = _family_top(list(titles)).holder_id if titles else None
    return {
        "family_id": house.family_id,
        "head_id": head_id if head_id in believed else None,
        "nodes": nodes,
        "parentage": payload.parentage,
        "unions": payload.unions,
    }


def _household_payload(house: Organization) -> list[dict]:
    # A household member is a RETAINER Vacancy (Vacancy's own docstring: no
    # kin_node/kin_pool link) at the Household rank — the kin-link test is
    # the defining one (a kin Vacancy is an appable claim slot, never a
    # household position), and the rank filter narrows to the Household rung
    # specifically rather than every retainer vacancy on the org.
    vacancies = Vacancy.objects.filter(
        organization=house,
        rank__name=HOUSEHOLD_RANK_TITLE,
        kin_node__isnull=True,
        kin_pool__isnull=True,
    ).select_related("holder_kinsperson")
    out = []
    for v in vacancies:
        holder = v.holder_kinsperson
        out.append(
            {
                "vacancy_id": v.pk,
                # The row's display label, not the key it is stored under: a
                # ward's Vacancy is named after the ward to stay unique, and
                # echoing that back read "Marisol · Ward: Marisol" (#3983).
                "position": household_position_label(v.name),
                "holder_id": holder.pk if holder is not None else None,
                "holder_name": holder.display_name if holder is not None else "",
                "is_open": v.is_open,
                "count_remaining": v.count_remaining,
                "is_deceased": holder.is_deceased if holder is not None else False,
                "believed_deceased": holder.believed_deceased if holder is not None else False,
            }
        )
    return out


def _realm_facts(house: Organization) -> dict:
    """The house's realm itself: which one, what it tithes by default, and
    the theme its houses are styled by (#3983). ``realm_theme`` is what
    gates a Luxen house's Gentry standing — spec Decision 12 — so the
    document has to carry it; a house whose society has no realm reports a
    null id and empty defaults."""
    realm = realm_for_house(house)
    return {
        "realm_id": realm.pk if realm is not None else None,
        "default_tithe_pct": realm.default_tithe_pct if realm is not None else 0,
        "realm_theme": realm.theme if realm is not None else "",
    }


def _realm_payload(house: Organization, titles: list[Title], all_rows: list[LadderRow]) -> dict:
    facts = _realm_facts(house)
    if not titles:
        return {
            "sworn_to": "",
            "obligation_pct": None,
            "holds": "",
            "holds_title_id": None,
            "holds_tier": "",
            "demesne": [],
            "vassals": [],
            **facts,
        }
    top = _family_top(titles)
    try:
        fealty = house.fealty
    except ObjectDoesNotExist:
        fealty = None
    sworn_to = fealty.liege.name if fealty is not None else ""
    obligation_pct = None
    if fealty is not None and fealty.obligation_id is not None:
        obligation_pct = fealty.obligation.percent
    # Demesne is every barony the house holds personally, wherever it lies —
    # a barony seated deep in a vassal's own county is still the house's own
    # land (spec Decision 3), not only the ones on its own top chain.
    held_rows = [r for r in all_rows if r.house_id == house.pk]
    held_title_ids = {r.title_id for r in held_rows}
    own_chain_seat_ids = {r.seat_domain_id for r in held_rows}
    demesne = [_row_summary(r) for r in held_rows if r.tier == TitleTier.BARONY]
    # Vassals are the houses/unclaimed rungs sworn beneath ANY rung the house
    # holds, not only its own top chain — a direct child of a barony it holds
    # inside someone else's territory is still its vassal. Excludes children
    # that are themselves on one of the house's own chains (an internal
    # chain member's "child" is just the next rung down the same chain).
    vassals = [
        _row_summary(r)
        for r in all_rows
        if r.parent_title_id in held_title_ids and r.seat_domain_id not in own_chain_seat_ids
    ]
    return {
        "sworn_to": sworn_to,
        "obligation_pct": obligation_pct,
        "holds": top.name,
        # #4239: the house's own top rung, so the house page can batch vacant
        # seats beneath it without a trip to the ladder.
        "holds_title_id": top.pk,
        "holds_tier": top.tier,
        "demesne": demesne,
        "vassals": vassals,
        **facts,
    }


def _lands_payload(house: Organization, titles: list[Title]) -> dict:
    if not titles:
        return {"count": 0, "population": 0, "produces": [], "seat": "", "baronies": []}
    top = _family_top(titles)
    domains = list(
        Domain.objects.filter(owner_org=house, area__level=AreaLevel.BARONY).select_related(
            "area", "area__parent", "hall"
        )
    )
    produces = sorted(
        set(
            DomainHolding.objects.filter(domain__owner_org=house).values_list(
                "kind__name", flat=True
            )
        )
    )
    # One query on the join table: only the names are wanted, and nothing is kept on the
    # shared Domain.
    land_shapes_by_domain: dict[int, list[str]] = defaultdict(list)
    shape_rows = Domain.land_shapes.through.objects.filter(
        domain_id__in=[d.pk for d in domains]
    ).values_list("domain_id", "landshape__name")
    for domain_id, shape_name in shape_rows:
        land_shapes_by_domain[domain_id].append(shape_name)
    baronies = [
        {
            "id": domain.pk,
            "name": domain.area.name,
            "in": domain.area.parent.name if domain.area.parent_id else "",
            "hall": domain.hall.name if domain.hall_id else "",
            "is_seat": domain.pk == top.seat_domain_id,
            "description": domain.description,
            "land_shapes": land_shapes_by_domain.get(domain.pk, []),
            "population": domain.population,
        }
        for domain in domains
    ]
    return {
        "count": len(domains),
        "population": sum(b["population"] for b in baronies),
        "produces": produces,
        "seat": next((b["name"] for b in baronies if b["is_seat"]), ""),
        "baronies": baronies,
    }


def _estate_payload(house: Organization) -> list[dict]:
    ownerships = LocationOwnership.objects.filter(
        holder_organization=house, ended_at__isnull=True, area__level=AreaLevel.BUILDING
    ).select_related("area", "area__parent", "area__parent__parent", "area__parent__parent__parent")
    estates = []
    for ownership in ownerships:
        area = ownership.area
        walker = area.parent
        under_city = False
        while walker is not None:
            if walker.level == AreaLevel.BARONY:
                under_city = True
                break
            walker = walker.parent
        if not under_city:
            continue
        district = None
        if area.parent is not None and area.parent.level != AreaLevel.BARONY:
            district = area.parent
        estates.append(
            {
                "id": area.pk,
                "name": area.name,
                "district": district.name if district is not None else "",
                "description": area.description,
            }
        )
    return estates


def document_for_house(house: Organization, *, viewer: object, staff: bool) -> HouseDocument:
    """The Almanach's house document (#3983): the house's own charter block
    folded together with its family tree, household, realm standing, lands,
    and estate — one read for the whole house page."""
    from world.societies.houses.almanach_pages import house_chapters  # noqa: PLC0415

    titles = _house_titles(house)
    all_rows: list[LadderRow] = []
    if titles:
        all_rows, _unclaimed = _build_rows(titles[0].realm_id)
    return HouseDocument(
        house=_house_payload(house),
        family=_family_payload(house, viewer, staff=staff, titles=titles),
        household=_household_payload(house),
        realm=_realm_payload(house, titles, all_rows),
        lands=_lands_payload(house, titles),
        estate=_estate_payload(house),
        **house_chapters(house),
    )


def _realm_default_template(realm_id: int) -> HouseTemplate | None:
    """The realm's tier-less fallback template (``templates_for_title``'s own
    fallback rung), else its first by name; ``None`` for an unauthored realm."""
    templates = list(HouseTemplate.objects.filter(realm_id=realm_id, kind__styles_as_house=True))
    tierless = next((t for t in templates if not t.tier), None)
    return tierless or (templates[0] if templates else None)


def charter_for_realm(realm: Realm) -> RealmCharter:
    """The realm's charter defaults for the definer ladder (#3983 Plan B,
    Task 3), read before any claim exists so nothing here touches
    ``HouseClaim``: the default template's succession law, the blank-floor
    Noble particle (``resolve_particle``'s own band rule), the default
    template's first charter question's prompt, and the realm's capital name."""
    template = _realm_default_template(realm.pk)
    law = template.default_succession_law if template is not None else None
    law_payload = (
        {"name": law.name, "codex_entry_id": law.codex_entry_id} if law is not None else None
    )
    particle_row = NobiliaryParticle.objects.filter(
        realm=realm, kind__name=NOBLE_KIND_NAME, tier_floor=""
    ).first()
    particle = {
        "born": particle_row.particle if particle_row is not None else "",
        "taken_in": (
            (particle_row.taken_in_particle or particle_row.particle)
            if particle_row is not None
            else ""
        ),
    }
    definition = template.charter_questions.all().first() if template is not None else None
    capital = Area.objects.filter(realm=realm, is_capital=True).first()
    return RealmCharter(
        succession_law=law_payload,
        particle=particle,
        quiddity_prompt=definition.prompt if definition is not None else "",
        capital_name=capital.name if capital is not None else "",
    )
