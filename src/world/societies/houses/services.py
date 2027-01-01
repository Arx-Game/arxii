"""Houses services (#1884): naming, recognition, succession, pacts, domains.

Houses ARE Organizations; kinship truth lives in ``world.roster`` (#2062) and
these services read it through the same visibility layer (``OMNISCIENT`` for
mechanical derivations — succession and recognition run on the *true public
record*, not any one viewer's knowledge).

Anti-dependency tenet: everything here is the automated floor. Heads of house
create opportunities on top of it; nothing gates on a head being online.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.covenants.power_tier import power_tier_for_level
from world.roster.constants import MembershipBasis
from world.roster.models import Family, FamilyMembership, Kinsperson, ParentageEdge, Union
from world.roster.services.kinship import (
    OMNISCIENT,
    add_membership,
    children_of,
    fact_visible,
    parents_of,
    unions_of,
    viewer_sees_deceased,
)
from world.societies.houses.constants import (
    DEFAULT_TIER_STYLES,
    DERIVED_NAME_ALIAS_CATEGORY,
    NEE_MARKER,
    TITLE_TIER_RANK,
    UNREST_CRISIS_PCT_PER_POINT,
    UNREST_CRISIS_THRESHOLD,
    NameDegree,
    PactCommitmentKind,
    PactDissolutionReason,
    RecognitionRuleKind,
    SuccessionDerivation,
    SuccessionGenderTiebreak,
    SuccessionOrdering,
    TitleSuffixMode,
)
from world.societies.houses.models import (
    Domain,
    DomainCrisis,
    DomainGarrisonPost,
    DomainHolding,
    FealtyEdge,
    HoldingKind,
    HouseRecognitionRule,
    MarriagePact,
    NobiliaryParticle,
    PactCommitment,
    SuccessionLaw,
    Title,
)
from world.societies.models import Organization

if TYPE_CHECKING:
    from world.areas.models import Area
    from world.character_creation.models import Beginnings
    from world.character_sheets.models import CharacterSheet
    from world.currency.models import OrgObligation
    from world.military.models import MilitaryUnit
    from world.realms.models import Realm

_FEMALE_GENDER_KEY = "female"
_MALE_GENDER_KEY = "male"


class HousesServiceError(Exception):
    """Raised on invalid house operations; carries a player-safe message."""

    def __init__(self, message: str, *, user_message: str = "") -> None:
        super().__init__(message)
        self.user_message = user_message or "That cannot be done."


# ---------------------------------------------------------------------------
# Naming — First + nobiliary particle + House (#1884)
# ---------------------------------------------------------------------------


def house_for_family(family: Family | None) -> Organization | None:
    """The Organization rooted in ``family``, if one exists."""
    if family is None:
        return None
    return family.organizations.first()


def head_of_family(family: Family | None) -> Kinsperson | None:
    """Whoever holds the top title of the house rooted in ``family``, or None.

    The head of a house is a stored fact, the holder of its highest title
    (#5114), never the first person entered. None for a family with no house,
    a house with no title, and a vacant top title.
    """
    house = house_for_family(family)
    if house is None:
        return None
    titles = list(house.titles.select_related("holder"))
    if not titles:
        return None
    return max(titles, key=lambda title: TITLE_TIER_RANK.get(title.tier, 0)).holder


def realm_for_house(house: Organization | None) -> Realm | None:
    """The realm a house sits in, via its society."""
    if house is None or house.society is None:
        return None
    return house.society.realm


_BORN_EQUIVALENT_BASES = frozenset({MembershipBasis.BORN, MembershipBasis.FOUNDING})


def house_tier_rank(house: Organization | None) -> int:
    """Mechanical rank of the house's highest held title; 0 when untitled."""
    if house is None:
        return 0
    ranks = [TITLE_TIER_RANK.get(t.tier, 0) for t in house.titles.all()]
    return max(ranks, default=0)


def resolve_particle(family: Family | None, *, taken_in: bool = False) -> str:
    """The particle a member of ``family`` wears (#3261), or "".

    Band resolution: among the realm × family-type rows, the applicable row
    with the highest ``tier_floor`` at or below the house's highest held
    title wins; the blank-floor row is the default band. ``taken_in`` picks
    the taken-in form (married/adopted/legitimized/granted), falling back to
    the born form when the row leaves it blank. A realm with no rows (Arx)
    yields "" — bare names are its signature.
    """
    if family is None:
        return ""
    house = house_for_family(family)
    realm = realm_for_house(house)
    if realm is None:
        return ""
    row = _band_row(
        list(NobiliaryParticle.objects.filter(realm=realm, kind=family.kind)),
        house_tier_rank(house),
    )
    if row is None:
        return ""
    if taken_in and row.taken_in_particle:
        return row.taken_in_particle
    return row.particle


def _band_row(rows: list[NobiliaryParticle], rank: int) -> NobiliaryParticle | None:
    """The applicable band among ``rows``: highest ``tier_floor`` <= ``rank``.

    Shared by ``resolve_particle`` and ``particles_for_families`` so the
    band rule has one home; ``rows`` are one realm x kind's particles.
    """
    applicable = [row for row in rows if TITLE_TIER_RANK.get(row.tier_floor, 0) <= rank]
    return max(applicable, key=lambda r: TITLE_TIER_RANK.get(r.tier_floor, 0), default=None)


@dataclass(frozen=True)
class FamilyParticles:
    """The born and taken-in particles a family's members wear (#3261)."""

    born: str
    taken_in: str


@dataclass(frozen=True)
class _HouseRef:
    """A family's house org and the realm it sits in (realm None = none)."""

    org_id: int
    realm_id: int | None


def _house_refs_by_family(family_ids: list[int]) -> dict[int, _HouseRef]:
    """One query: each family's house org plus that house's realm.

    Lowest pk per family mirrors ``house_for_family``'s
    (unordered-by-default) ``family.organizations.first()`` - a family has at
    most one org in practice - so a house whose society is null yields a ref
    with no realm rather than falling through to a second org.
    """
    refs: dict[int, _HouseRef] = {}
    for org_id, family_id, realm_id in (
        Organization.objects.filter(family_id__in=family_ids)
        .order_by("family_id", "pk")
        .values_list("pk", "family_id", "society__realm_id")
    ):
        refs.setdefault(family_id, _HouseRef(org_id=org_id, realm_id=realm_id))
    return refs


def _rank_by_org(org_ids: list[int]) -> dict[int, int]:
    """One query: each house's highest held title rank (``house_tier_rank``)."""
    ranks: dict[int, int] = {}
    for org_id, tier in Title.objects.filter(house_id__in=org_ids).values_list("house_id", "tier"):
        ranks[org_id] = max(ranks.get(org_id, 0), TITLE_TIER_RANK.get(tier, 0))
    return ranks


def particles_for_families(families: Sequence[Family]) -> dict[int, FamilyParticles]:
    """``resolve_particle`` for a whole page of families at once (#3654).

    Three flat queries regardless of how many families are passed - the
    house orgs (carrying their realm), the titles those houses hold, and the
    realms' ``NobiliaryParticle`` rows - grouped in Python, where the
    per-family path costs about six. Band resolution is the same
    ``_band_row`` ``resolve_particle`` uses.

    A family with no house, a house outside any realm, or no applicable band
    is absent from the mapping; a caller reads absence as "" (the bare name
    ``resolve_particle`` returns). Deliberately not ``prefetch_related`` or
    ``Prefetch(to_attr=...)`` - neither is reliable on these
    SharedMemoryModel instances (see the ``sharedmemory-model`` skill).
    """
    if not families:
        return {}
    refs = _house_refs_by_family([family.pk for family in families])
    if not refs:
        return {}
    ranks = _rank_by_org([ref.org_id for ref in refs.values()])

    rows_by_band: dict[tuple[int, int], list[NobiliaryParticle]] = {}
    for row in NobiliaryParticle.objects.filter(
        realm_id__in={ref.realm_id for ref in refs.values() if ref.realm_id is not None},
        kind_id__in={family.kind_id for family in families},
    ):
        rows_by_band.setdefault((row.realm_id, row.kind_id), []).append(row)

    resolved: dict[int, FamilyParticles] = {}
    for family in families:
        ref = refs.get(family.pk)
        if ref is None or ref.realm_id is None:
            continue
        rows = rows_by_band.get((ref.realm_id, family.kind_id), [])
        row = _band_row(rows, ranks.get(ref.org_id, 0))
        if row is not None:
            resolved[family.pk] = FamilyParticles(
                born=row.particle,
                taken_in=row.taken_in_particle or row.particle,
            )
    return resolved


def _join_name_pieces(pieces: list[str]) -> str:
    """Join with spaces; a piece ending in ``'`` attaches to the next unspaced."""
    out = ""
    for piece in pieces:
        if not piece:
            continue
        if out and not out.endswith("'"):
            out += " "
        out += piece
    return out


def _gender_key(person: Kinsperson) -> str:
    """The person's gender key ('male'/'female'/…): sheet-bound reads the sheet."""
    gender = person.sheet.gender if person.sheet is not None else person.gender
    return gender.key if gender is not None else ""


@dataclass(frozen=True)
class _NameFacts:
    """What composing one person's name reads beyond the node itself (#4209).

    Fetched once per person (``_name_facts_for``) or once per tree
    (``_name_facts_for_many``), so the grammar below is written exactly once
    and the batched path cannot drift from the per-person one.
    """

    memberships: tuple[FamilyMembership, ...]
    particles: FamilyParticles
    titles: tuple[Title, ...]
    beginnings: Beginnings | None


_NO_PARTICLES = FamilyParticles(born="", taken_in="")


def _name_facts_for(person: Kinsperson) -> _NameFacts:
    """One person's facts: the bounded handful of queries a single name costs."""
    from world.character_creation.sheet_writers import creation_beginnings  # noqa: PLC0415

    family = person.family
    return _NameFacts(
        memberships=tuple(
            person.family_memberships.filter(ended_at__isnull=True).select_related("family")
        ),
        particles=(
            FamilyParticles(
                born=resolve_particle(family),
                taken_in=resolve_particle(family, taken_in=True),
            )
            if family is not None
            else _NO_PARTICLES
        ),
        titles=tuple(person.titles_held.all()),
        beginnings=creation_beginnings(person.sheet) if person.sheet is not None else None,
    )


def _name_facts_for_many(people: Sequence[Kinsperson]) -> dict[int, _NameFacts]:
    """Every person's facts in a fixed number of queries, however many people.

    Active memberships, the particle pair per family (``particles_for_families``),
    the creation Beginnings and the held titles: flat queries for a whole tree, where
    the per-person path costs about eight per node.
    """
    from world.character_creation.sheet_writers import (  # noqa: PLC0415
        creation_beginnings_by_sheet,
    )

    ids = [person.pk for person in people]
    memberships_by_person: dict[int, list[FamilyMembership]] = {}
    for membership in FamilyMembership.objects.filter(
        kinsperson_id__in=ids, ended_at__isnull=True
    ).select_related("family"):
        memberships_by_person.setdefault(membership.kinsperson_id, []).append(membership)
    family_ids = [
        family_id for family_id in {person.family_id for person in people} if family_id is not None
    ]
    particles = particles_for_families(list(Family.objects.filter(pk__in=family_ids)))
    beginnings_by_sheet = creation_beginnings_by_sheet(
        [person.sheet_id for person in people if person.sheet_id is not None]
    )
    titles_by_holder: dict[int, list[Title]] = {}
    for title in Title.objects.filter(holder_id__in=ids):
        titles_by_holder.setdefault(title.holder_id, []).append(title)
    return {
        person.pk: _NameFacts(
            memberships=tuple(memberships_by_person.get(person.pk, [])),
            particles=particles.get(person.family_id, _NO_PARTICLES),
            titles=tuple(titles_by_holder.get(person.pk, [])),
            beginnings=beginnings_by_sheet.get(person.sheet_id),
        )
        for person in people
    }


def name_prefix(
    gender_key: str,
    *,
    titles: Sequence[Title] = (),
    beginnings: Beginnings | None = None,
    noble: bool = False,
) -> str:
    """The word before a name ("Queen", "Sinner", "Lady"), or "".

    The one order, for every surface: the highest title held (its row's holder_style_*,
    blank falling back to the tier's PLACEHOLDER default), then the title the creation
    Beginning gives, then Lord or Lady for the nobility. ``noble`` is a family that wears a
    nobiliary particle, so a commoner family, and Arx, which has no nobility (ADR-0218),
    get no courtesy.
    """
    title = max(titles, key=lambda t: TITLE_TIER_RANK.get(t.tier, 0), default=None)
    if title is not None:
        styled = {
            _MALE_GENDER_KEY: title.holder_style_male,
            _FEMALE_GENDER_KEY: title.holder_style_female,
        }.get(gender_key, title.holder_style_neutral)
        defaults = DEFAULT_TIER_STYLES.get(title.tier, ("", "", ""))
        return styled or {
            _MALE_GENDER_KEY: defaults[0],
            _FEMALE_GENDER_KEY: defaults[1],
        }.get(gender_key, defaults[2])
    given = beginnings.title_for(gender_key) if beginnings is not None else ""
    if given or not noble:
        return given
    # PLACEHOLDER courtesy pair; other/unset genders omit the style until
    # a neutral courtesy is authored (flagged for content pass).
    return {_MALE_GENDER_KEY: "Lord", _FEMALE_GENDER_KEY: "Lady"}.get(gender_key, "")


def name_prefix_for_sheet(sheet: CharacterSheet) -> str:
    """``name_prefix`` for a character, with or without a node in a family tree."""
    from world.character_creation.sheet_writers import creation_beginnings  # noqa: PLC0415

    return name_prefix(
        sheet.gender.key if sheet.gender is not None else "",
        titles=list(Title.objects.filter(holder__sheet=sheet)),
        beginnings=creation_beginnings(sheet),
        noble=bool(resolve_particle(sheet.family)),
    )


def _title_suffix_text(facts: _NameFacts, mode: str) -> str:
    """ ", Title, Title…" for the held titles the mode admits, tier order."""
    if mode == TitleSuffixMode.NONE:
        return ""
    titles = sorted(facts.titles, key=lambda t: TITLE_TIER_RANK.get(t.tier, 0), reverse=True)
    if mode == TitleSuffixMode.PRIMARY:
        titles = titles[:1]
    if not titles:
        return ""
    return ", " + ", ".join(t.name for t in titles)


def _compose_name(person: Kinsperson, *, degree: str, title_suffix: str, facts: _NameFacts) -> str:
    """``full_display_name`` over facts already fetched: the one grammar."""
    name = _name_body(person, degree, facts)
    if degree in (NameDegree.STYLED, NameDegree.FULL_FORMAL):
        style = name_prefix(
            _gender_key(person),
            titles=facts.titles,
            beginnings=facts.beginnings,
            noble=bool(facts.particles.born),
        )
        if style:
            name = f"{style} {name}"
    return name + _title_suffix_text(facts, title_suffix)


def full_display_name(
    person: Kinsperson,
    *,
    degree: str = NameDegree.FULL_FORMAL,
    title_suffix: str = TitleSuffixMode.NONE,
) -> str:
    """The canon composed name (#3261): ``[style] First [ne Birth] [particle Family]``.

    Degrees: familiar = bare first; common = first + particled current house;
    styled = common with the personal style; full formal adds the née segment
    — ``ne <BirthFamilyName>``, bare, REPLACING the birth particle — before
    the current-house segment ("Queen Sharlotte ne Regente dau Vaelmont").
    Taken-in members (basis outside born/founding) wear the taken-in form.
    ``title_suffix`` appends held titles (", Monarch of Luxen") in tier order.
    People without a family keep their bare node name at every degree.
    For a whole tree at once, ``tree_names_for`` composes the same grammar
    over batched facts.
    """
    return _compose_name(
        person, degree=degree, title_suffix=title_suffix, facts=_name_facts_for(person)
    )


def _first_name(person: Kinsperson) -> str:
    base = person.display_name
    return base.split()[0] if base else ""


def _taken_in_birth_family(person: Kinsperson, facts: _NameFacts) -> tuple[bool, Family | None]:
    """Whether the current membership was taken in, and the born family when it differs.

    ``person.family`` must be set. The born family is what the née segment
    names; it is ``None`` for a born member and for a taken-in member whose
    only born membership is this same family.
    """
    family = person.family
    current = next((m for m in facts.memberships if m.family_id == family.pk), None)
    taken_in = current is not None and current.basis not in _BORN_EQUIVALENT_BASES
    if not taken_in:
        return False, None
    birth = next((m for m in facts.memberships if m.basis == MembershipBasis.BORN), None)
    if birth is None or birth.family_id == family.pk:
        return True, None
    return True, birth.family


def _name_body(person: Kinsperson, degree: str, facts: _NameFacts) -> str:
    """The composed name without style prefix or title suffix."""
    base = person.display_name
    first = _first_name(person)
    if not first:
        return base
    family = person.family
    if degree == NameDegree.FAMILIAR:
        return first
    if family is None:
        return base
    taken_in, birth = _taken_in_birth_family(person, facts)
    pieces = [first]
    if degree == NameDegree.FULL_FORMAL and birth is not None:
        pieces.extend([NEE_MARKER, birth.name])
    pieces.extend([facts.particles.taken_in if taken_in else facts.particles.born, family.name])
    return _join_name_pieces(pieces)


@dataclass(frozen=True)
class TreeNames:
    """A person's two names on a kin surface (#4209).

    ``full`` is the full-formal name the roll and the selected entry print;
    ``short`` is the tree form the graphic prints.
    """

    full: str
    short: str


def tree_names_for(people: Sequence[Kinsperson], *, within: Family | None) -> dict[int, TreeNames]:
    """``full_display_name`` and the tree form for a whole tree, batched (#4209).

    The tree form is relative to ``within``, the family whose page or tree this
    is: a person of that family prints the first name alone, plus
    ``ne <BirthFamily>`` when they were taken in and born to another family,
    because the page head already says which family this is; anyone else
    prints the common degree (first + particle + their own family), so a
    relative who is not of the name keeps their name, and a familyless person
    keeps the bare node name. Not a ``NameDegree``: the familiar degree is bare
    first with no née segment, and the rule here depends on the page, not on
    the person.
    """
    facts_by_id = _name_facts_for_many(people)
    names: dict[int, TreeNames] = {}
    for person in people:
        facts = facts_by_id[person.pk]
        names[person.pk] = TreeNames(
            full=_compose_name(
                person,
                degree=NameDegree.FULL_FORMAL,
                title_suffix=TitleSuffixMode.NONE,
                facts=facts,
            ),
            short=_tree_form(person, within, facts),
        )
    return names


def _tree_form(person: Kinsperson, within: Family | None, facts: _NameFacts) -> str:
    first = _first_name(person)
    family = person.family
    if not first or family is None or within is None or family.pk != within.pk:
        return _name_body(person, NameDegree.COMMON, facts)
    _taken_in, birth = _taken_in_birth_family(person, facts)
    if birth is not None:
        return _join_name_pieces([first, NEE_MARKER, birth.name])
    return first


def name_alias_forms(person: Kinsperson) -> set[str]:
    """Every degree form a player may type to address this person (#3261).

    Unstyled bodies only — "sharlotte", "sharlotte vael", "sharlotte dau
    vael", "sharlotte ne regente dau vael" — styles and titles are display
    dressing, not addresses. Includes the bare node name so pre-particle
    forms keep matching.
    """
    facts = _name_facts_for(person)
    forms = {
        person.display_name,
        _name_body(person, NameDegree.FAMILIAR, facts),
        _name_body(person, NameDegree.COMMON, facts),
        _name_body(person, NameDegree.FULL_FORMAL, facts),
    }
    return {form for form in forms if form}


def sync_name_aliases(person: Kinsperson) -> None:
    """Sync the derived-name aliases onto the bound character object (#3261).

    Called explicitly (no signals, ADR-0009) from membership writes and CG
    finalize. No-ops for sheetless kin — NPC nodes without a game object
    have nothing to address. Only the derived-name alias category is
    touched; player-set aliases survive.
    """
    sheet = person.sheet
    if sheet is None:
        return
    character = sheet.character
    character.aliases.clear(category=DERIVED_NAME_ALIAS_CATEGORY)
    for form in name_alias_forms(person):
        character.aliases.add(form, category=DERIVED_NAME_ALIAS_CATEGORY)


# ---------------------------------------------------------------------------
# Recognition — a realm's law applied to a birth (#1884)
# ---------------------------------------------------------------------------


def _edge_in_wedlock(edge) -> bool:
    union = edge.born_within_union
    return union is not None and union.kind.confers_wedlock


def _parent_gender_key(parent: Kinsperson) -> str:
    if parent.gender is None:
        return ""
    return parent.gender.key


def recognize_birth(child: Kinsperson) -> FamilyMembership | None:
    """Apply the parents' realms' recognition rules to a newborn node.

    Walks the child's public-record true parent edges; the first rule that
    fires enrolls the child (``BORN`` basis, primary). Umbral matrilineality:
    a noblewoman's in-wedlock children auto-recognize; out of wedlock it is
    the mother's option (``acknowledge_into_family`` is that option's seam,
    so this returns ``None`` rather than deciding for her). Inferna: a female
    titleholder's children by consorts are recognized regardless of wedlock.
    """
    if child.family is not None:
        return None
    for edge in parents_of(child, OMNISCIENT):
        if not (edge.is_public_record and edge.is_true):
            continue
        parent = edge.parent
        family = parent.family
        house = house_for_family(family)
        realm = realm_for_house(house)
        if family is None or realm is None:
            continue
        rules = {r.kind for r in HouseRecognitionRule.objects.filter(realm=realm)}
        gender = _parent_gender_key(parent)
        in_wedlock = _edge_in_wedlock(edge)
        matrilineal_hit = (
            RecognitionRuleKind.MATRILINEAL_AUTO_WEDLOCK in rules
            and gender == _FEMALE_GENDER_KEY
            and in_wedlock
        )
        patrilineal_hit = (
            RecognitionRuleKind.PATRILINEAL_AUTO_WEDLOCK in rules
            and gender == _MALE_GENDER_KEY
            and in_wedlock
        )
        consort_hit = (
            RecognitionRuleKind.CONSORT_CHILDREN_ENNOBLED in rules
            and gender == _FEMALE_GENDER_KEY
            and Title.objects.filter(holder=parent).exists()
        )
        if matrilineal_hit or patrilineal_hit or consort_hit:
            return add_membership(
                kinsperson=child,
                family=family,
                basis=MembershipBasis.BORN,
                is_primary=True,
            )
    return None


def acknowledge_into_family(child: Kinsperson, family: Family) -> FamilyMembership:
    """The mother's-option / legitimization seam: explicit recognition.

    Used where the realm rule leaves recognition to a person (Umbral
    out-of-wedlock) or a house legitimizes later.
    """
    if child.family_id == family.pk:
        msg = f"kinsperson {child.pk} already belongs to family {family.pk}"
        raise HousesServiceError(msg, user_message="They already belong to that family.")
    return add_membership(
        kinsperson=child,
        family=family,
        basis=MembershipBasis.LEGITIMIZED,
        is_primary=True,
    )


# ---------------------------------------------------------------------------
# Succession — candidate derivation per law (#1884)
# ---------------------------------------------------------------------------

GiftedPowerRater = Callable[[Kinsperson], int]

_gifted_power_rater: GiftedPowerRater | None = None


def register_gifted_power_rater(rater: GiftedPowerRater) -> None:
    """Plug in the real 'most powerful Gifted' measure when magic exposes one.

    PLACEHOLDER default: with no rater registered, MOST_POWERFUL_GIFTED
    ordering falls back to eldest-first — never a hardcoded power formula.
    """
    global _gifted_power_rater  # noqa: PLW0603 — module-level registry, mirrors projects handlers
    _gifted_power_rater = rater


def resolve_succession_law(title: Title) -> SuccessionLaw | None:
    """Per-title override first (Imperial Tanistry), else the house default."""
    if title.succession_law is not None:
        return title.succession_law
    if title.house is not None:
        return title.house.default_succession_law
    return None


def _living_family_members(family: Family) -> list[FamilyMembership]:
    memberships = FamilyMembership.objects.filter(
        family=family, ended_at__isnull=True
    ).select_related("kinsperson")
    return [m for m in memberships if not m.kinsperson.is_deceased]


def _years_lived(person: Kinsperson) -> int:
    """Years since birth; a played character's are on their sheet, not their node."""
    if person.sheet is None:
        return person.age or 0
    years = person.sheet.chronological_age
    return years if years is not None else person.sheet.apparent_age


def _heir_sort_key(law: SuccessionLaw) -> Callable[[Kinsperson], tuple[int, ...]]:
    """First in line sorts lowest (#6197).

    Strongest first: power tier, then the law's gender preference, then level, then
    age; with no preference, tier and level agree, so this is level then age. Eldest
    first: age, then the preference.
    """

    def preferred(person: Kinsperson) -> int:
        wanted = law.gender_tiebreak
        if wanted in (SuccessionGenderTiebreak.NONE, SuccessionGenderTiebreak.FEMALE_ONLY):
            return 0
        return 0 if _gender_key(person) == wanted else 1

    def key(person: Kinsperson) -> tuple[int, int, int, int]:
        age = _years_lived(person)
        if law.ordering_rule == SuccessionOrdering.ELDEST or _gifted_power_rater is None:
            return (-age, preferred(person), 0, 0)
        level = _gifted_power_rater(person)
        return (-power_tier_for_level(level), preferred(person), -level, -age)

    return key


def _may_inherit(person: Kinsperson, law: SuccessionLaw, viewer: object) -> bool:
    """Alive as the viewer knows it, and a woman where the law admits only women."""
    if viewer_sees_deceased(person, viewer):
        return False
    return (
        law.gender_tiebreak != SuccessionGenderTiebreak.FEMALE_ONLY
        or _gender_key(person) == _FEMALE_GENDER_KEY
    )


def _on_record(fact: ParentageEdge | Union, viewer: object) -> bool:
    """A tie the law counts: on the public record and, for staff, also true. Anyone else
    gets what the world believes, so the heir never gives away a false parent."""
    return fact.is_public_record and (viewer is not OMNISCIENT or fact.is_true)


def _inherits_as_child(
    edge: ParentageEdge, law: SuccessionLaw, family: Family | None, viewer: object
) -> bool:
    """On record, of the title's own family, and born in wedlock where the law asks."""
    return (
        _on_record(edge, viewer)
        and (family is None or edge.child.family_id == family.pk)
        and (
            not law.require_wedlock
            or (_edge_in_wedlock(edge) and fact_visible(edge.born_within_union, viewer))
        )
        and _may_inherit(edge.child, law, viewer)
    )


def _living_spouses(holder: Kinsperson, viewer: object) -> list[Kinsperson]:
    """Who the holder is married to, or was when they died (an ended union is out)."""
    return [
        partner
        for union in unions_of(holder, viewer)
        if union.ended_at is None and union.kind.confers_wedlock and _on_record(union, viewer)
        for partner in union.members.all()
        if partner.pk != holder.pk
    ]


def derive_succession_candidates(title: Title, viewer: object = OMNISCIENT) -> list[Kinsperson]:
    """Who can take ``title`` under its government, the heir first (#1884, #6197).

    By blood: the ruler's children in order, else the spouse. Where only women
    inherit, the family's other women come before the spouse. With no ruler to
    follow, the family's members in the same order. By vote: the living family, in
    no order, because the vote is play. Only by story: nobody. Staff get the true
    answer; a visitor (``viewer=None``) gets the one the public record gives. A
    suggestion only; nothing seats the heir.
    """
    law = resolve_succession_law(title)
    if law is None or law.derivation == SuccessionDerivation.STORY:
        return []
    family = title.house.family if title.house is not None else None
    members = _living_family_members(family) if family is not None else []
    if law.derivation == SuccessionDerivation.VOTE:
        return [m.kinsperson for m in members]

    holder = title.holder
    edges = children_of(holder, viewer) if holder is not None else []
    # a child the law has passed over does not come back as a relative
    passed_over = {edge.child for edge in edges if edge.is_public_record}
    order = _heir_sort_key(law)
    relatives = sorted(
        (
            m.kinsperson
            for m in members
            if m.basis != MembershipBasis.MARRIED_IN
            and m.kinsperson != holder
            and m.kinsperson not in passed_over
            and _may_inherit(m.kinsperson, law, viewer)
        ),
        key=order,
    )
    if holder is None:
        return relatives
    children = {e.child: None for e in edges if _inherits_as_child(e, law, family, viewer)}
    if children:
        return sorted(children, key=order)
    spouses = [p for p in _living_spouses(holder, viewer) if _may_inherit(p, law, viewer)]
    if law.gender_tiebreak == SuccessionGenderTiebreak.FEMALE_ONLY:
        return [*relatives, *(p for p in spouses if p not in relatives)]
    return spouses


@transaction.atomic
def pass_title(title: Title, *, to_holder: Kinsperson) -> Title:
    """Seat ``to_holder`` on ``title`` (succession applied, or staff fiat)."""
    if to_holder.is_deceased:
        msg = f"kinsperson {to_holder.pk} is deceased"
        raise HousesServiceError(msg, user_message="The dead hold no titles.")
    title.holder = to_holder
    title.save(update_fields=["holder"])
    return title


# ---------------------------------------------------------------------------
# Fealty (#1884)
# ---------------------------------------------------------------------------


def _mint_obligation(
    *, payer: Organization, payee: Organization, name: str, percent: int
) -> OrgObligation:
    from world.currency.models import OrgObligation  # noqa: PLC0415

    return OrgObligation.objects.create(
        from_organization=payer,
        to_organization=payee,
        name=name,
        percent=percent,
    )


def _realm_default_tithe(liege: Organization) -> int:
    realm = realm_for_house(liege)
    return realm.default_tithe_pct if realm is not None else 0


def _mint_tithe(*, payer: Organization, payee: Organization, percent: int) -> OrgObligation:
    return _mint_obligation(
        payer=payer,
        payee=payee,
        name=f"Fealty tithe: {payer.name} to {payee.name}",
        percent=percent,
    )


def release_fealty(edge: FealtyEdge) -> None:
    """End one oath: the tithe minted at swearing goes with it (#3983), then the edge.

    The one seam for removing a ``FealtyEdge``: ``swear_fealty`` uses it for the edge
    it replaces, and the admin's fealty page (#4064) for a staff deletion, so a tithe
    is never left charging a vassal whose oath is gone.
    """
    if edge.obligation_id is not None:
        edge.obligation.delete()
    edge.delete()


def swear_fealty(
    *, vassal: Organization, liege: Organization, tithe_pct: int | None = None
) -> FealtyEdge:
    """Bind ``vassal`` under ``liege``, refusing cycles (the tree stays a tree).

    Mints an ``OrgObligation`` tithe when ``tithe_pct`` (or the liege's realm
    default) is above zero (#3983).
    """
    if vassal.pk == liege.pk:
        msg = "an org cannot swear fealty to itself"
        raise HousesServiceError(msg, user_message="A house cannot swear fealty to itself.")
    seen: set[int] = {vassal.pk}
    probe: Organization | None = liege
    while probe is not None:
        if probe.pk in seen:
            msg = f"fealty cycle: {vassal.pk} -> {liege.pk}"
            raise HousesServiceError(msg, user_message="That oath would make a circle of lieges.")
        seen.add(probe.pk)
        edge = FealtyEdge.objects.filter(vassal=probe).select_related("liege").first()
        probe = edge.liege if edge is not None else None
    existing = FealtyEdge.objects.filter(vassal=vassal).first()
    if existing is not None:
        release_fealty(existing)
    edge = FealtyEdge.objects.create(vassal=vassal, liege=liege)
    pct = tithe_pct if tithe_pct is not None else _realm_default_tithe(liege)
    if pct > 0:
        edge.obligation = _mint_tithe(payer=vassal, payee=liege, percent=pct)
        edge.save(update_fields=["obligation"])
    return edge


def vassals_of(
    liege: Organization, *, recursive: bool = False, include_covert: bool = True
) -> list[Organization]:
    """Direct vassals, or the whole subtree with ``recursive=True`` (BFS).

    ``include_covert=False`` never enters a covert vassal: neither it nor anything sworn
    beneath it is returned (the player-channel cascade, #3299, where a sub-vassal's
    presence would hint at the covert link).
    """
    frontier = [liege]
    found: list[Organization] = []
    seen: set[int] = {liege.pk}
    while frontier:
        current = frontier.pop(0)
        edges = FealtyEdge.objects.filter(liege=current).select_related("vassal")
        if not include_covert:
            edges = edges.filter(vassal__is_covert=False)
        for edge in edges:
            if edge.vassal_id in seen:
                continue
            seen.add(edge.vassal_id)
            found.append(edge.vassal)
            if recursive:
                frontier.append(edge.vassal)
    return found


def liege_chain_of(vassal: Organization) -> list[Organization]:
    """The chain of lieges from ``vassal`` upward to the crown."""
    chain: list[Organization] = []
    seen: set[int] = {vassal.pk}
    probe = FealtyEdge.objects.filter(vassal=vassal).select_related("liege").first()
    while probe is not None and probe.liege_id not in seen:
        chain.append(probe.liege)
        seen.add(probe.liege_id)
        probe = FealtyEdge.objects.filter(vassal=probe.liege).select_related("liege").first()
    return chain


# ---------------------------------------------------------------------------
# Marriage pacts — union-bound, coded commitments (#1884)
# ---------------------------------------------------------------------------


@dataclass
class CommitmentSpec:
    """One coded commitment to record (and, where coded, execute) at signing."""

    kind: str
    owed_by_senior: bool = True
    committed_person: Kinsperson | None = None
    amount: int = 0
    percent: int = 0
    notes: str = ""


def _pact_parties(
    pact_or_spec_owed_by_senior: bool,
    senior: Organization,
    junior: Organization,
) -> tuple[Organization, Organization]:
    payer = senior if pact_or_spec_owed_by_senior else junior
    payee = junior if pact_or_spec_owed_by_senior else senior
    return payer, payee


def _execute_dowry(spec: CommitmentSpec, payer: Organization, payee: Organization) -> None:
    from world.currency.services import get_or_create_treasury, transfer  # noqa: PLC0415

    transfer(
        amount=spec.amount,
        reason=f"Dowry: {payer.name} to {payee.name}",
        from_treasury=get_or_create_treasury(payer),
        to_treasury=get_or_create_treasury(payee),
    )


def _execute_subsidy(
    spec: CommitmentSpec, payer: Organization, payee: Organization
) -> OrgObligation:
    return _mint_obligation(
        payer=payer,
        payee=payee,
        name=f"Marriage subsidy: {payer.name} to {payee.name}",
        percent=spec.percent,
    )


def _execute_residency(spec: CommitmentSpec, senior: Organization) -> None:
    person = spec.committed_person
    if person is None:
        msg = "RESIDENCY commitment needs a committed_person"
        raise HousesServiceError(msg, user_message="Residency names who moves.")
    if senior.family is None:
        msg = f"senior house {senior.pk} has no family to marry into"
        raise HousesServiceError(msg, user_message="That house has no family line.")
    add_membership(
        kinsperson=person,
        family=senior.family,
        basis=MembershipBasis.MARRIED_IN,
        is_primary=True,
    )


@transaction.atomic
def sign_marriage_pact(
    *,
    union: Union,
    senior_house: Organization,
    junior_house: Organization,
    commitments: list[CommitmentSpec] | None = None,
) -> MarriagePact:
    """Record the pact and fire its coded commitments.

    DOWRY moves treasury coin now; SUBSIDY materializes a recurring
    ``OrgObligation`` (settled by the existing weekly obligations pass);
    RESIDENCY marries the junior spouse into the senior family (name change
    via the surname denorm). CRISIS_RESPONSE and CUSTOM are recorded and
    fire socially. Nothing watches for a breach: ``breach_commitment`` stamps
    one and stops its machinery, but only a test calls it today.
    """
    if senior_house.pk == junior_house.pk:
        msg = "a pact needs two houses"
        raise HousesServiceError(msg, user_message="A house cannot ally with itself.")
    if MarriagePact.objects.filter(union=union).exists():
        msg = f"union {union.pk} already has a pact"
        raise HousesServiceError(msg, user_message="That union is already under pact.")
    pact = MarriagePact.objects.create(
        union=union,
        senior_house=senior_house,
        junior_house=junior_house,
    )
    for spec in commitments or []:
        payer, payee = _pact_parties(spec.owed_by_senior, senior_house, junior_house)
        obligation = None
        if spec.kind == PactCommitmentKind.DOWRY:
            _execute_dowry(spec, payer, payee)
        elif spec.kind == PactCommitmentKind.SUBSIDY:
            obligation = _execute_subsidy(spec, payer, payee)
        elif spec.kind == PactCommitmentKind.RESIDENCY:
            _execute_residency(spec, senior_house)
        PactCommitment.objects.create(
            pact=pact,
            kind=spec.kind,
            owed_by_senior=spec.owed_by_senior,
            committed_person=spec.committed_person,
            amount=spec.amount,
            percent=spec.percent,
            obligation=obligation,
            notes=spec.notes,
        )
    # #3091 — both houses reprice immediately: the alliance is news.
    from world.societies.houses.stature_services import apply_pact_shift  # noqa: PLC0415

    apply_pact_shift(pact, signed=True)
    return pact


@transaction.atomic
def dissolve_pact(pact: MarriagePact, *, reason: str) -> MarriagePact:
    """End the pact (CK2 rule: it dies with the union) and stop its machinery."""
    if pact.dissolved_at is not None:
        return pact
    pact.dissolved_at = timezone.now()
    pact.dissolution_reason = reason
    pact.save(update_fields=["dissolved_at", "dissolution_reason"])
    for commitment in pact.commitments.select_related("obligation"):
        if commitment.obligation is not None and commitment.obligation.active:
            commitment.obligation.active = False
            commitment.obligation.save(update_fields=["active"])
    # #3091 — the hole in the wall opens the moment the pact dies.
    from world.societies.houses.stature_services import apply_pact_shift  # noqa: PLC0415

    apply_pact_shift(pact, signed=False)
    return pact


def handle_death_for_pacts(person: Kinsperson) -> list[MarriagePact]:
    """A spouse died: every active pact bound to their unions dies instantly.

    Call seam: the death/lifecycle flow (roster cannot import societies, so
    the action layer that marks a character dead calls this explicitly).
    """
    pacts = MarriagePact.objects.filter(
        union__members=person, dissolved_at__isnull=True
    ).select_related("union")
    return [dissolve_pact(pact, reason=PactDissolutionReason.DEATH) for pact in pacts]


def breach_commitment(commitment: PactCommitment) -> PactCommitment:
    """Mark a commitment broken: machinery stops; the scandal seam fires.

    The wired scandal channel is Secrets → tidings: when the breaching side
    has a sheeted principal, staff mint the scandal secret through the normal
    ``author_secret`` flow (breach is social dynamite, not an auto-formula).
    This service records the mechanical fact and stops any obligation.
    """
    if commitment.breached_at is not None:
        return commitment
    commitment.breached_at = timezone.now()
    commitment.save(update_fields=["breached_at"])
    if commitment.obligation is not None and commitment.obligation.active:
        commitment.obligation.active = False
        commitment.obligation.save(update_fields=["active"])
    # #3091 — a broken word costs standing permanently: the breaching house
    # takes a flat prestige penalty, which then bites again through the
    # negative prestige-rank bands. Personal-channel penalties fire with the
    # marriage-formation flow (phase 3).
    from world.societies.houses.constants import SCANDAL_PRESTIGE_PENALTY  # noqa: PLC0415

    breacher = (
        commitment.pact.senior_house if commitment.owed_by_senior else commitment.pact.junior_house
    )
    breacher.accumulated_prestige -= SCANDAL_PRESTIGE_PENALTY
    breacher.save(update_fields=["accumulated_prestige"])
    return commitment


# ---------------------------------------------------------------------------
# Domains — abstract areas feeding the org books (#1884, #930 ruling)
# ---------------------------------------------------------------------------


def create_domain(*, area: Area, name: str, owner_org: Organization) -> Domain:
    """Decorate an area (the demo seed uses ``AreaLevel.BARONY``; no DOMAIN level exists)
    as a landholding of ``owner_org``.
    """
    if Domain.objects.filter(area=area).exists():
        msg = f"area {area.pk} is already a domain"
        raise HousesServiceError(msg, user_message="That land is already held.")
    return Domain.objects.create(area=area, name=name, owner_org=owner_org)


def is_org_leader(persona, organization: Organization) -> bool:
    """Whether ``persona`` holds a leadership rank (``can_manage_ranks``) in the org.

    The active-membership gate mirrors ``OrganizationMembership``'s own truth —
    ``left_at`` and ``exiled_at`` both null — so a departed or exiled member never
    counts as a leader (#2239).
    """
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    return OrganizationMembership.objects.filter(
        organization=organization,
        persona=persona,
        left_at__isnull=True,
        exiled_at__isnull=True,
        rank__can_manage_ranks=True,
    ).exists()


def can_steward_org(persona, organization) -> bool:
    """Whether ``persona`` holds domain-stewardship standing over ``organization``.

    The org-level half of ``can_administer_domain`` (#696 gap 6 factored it out for
    org-scoped stewardship acts like material grants, which have no single Domain to
    hand that predicate): an org leader (a ``can_manage_ranks`` rank), or the holder
    of the ``domain-steward`` office. The office is the delegation payoff - a head
    can hand day-to-day running to a Minister without granting rank authority over
    the whole house.
    """
    from world.societies.houses.constants import DOMAIN_STEWARD_OFFICE  # noqa: PLC0415
    from world.societies.office_services import holds_office  # noqa: PLC0415

    return is_org_leader(persona, organization) or holds_office(
        persona, organization, DOMAIN_STEWARD_OFFICE
    )


def can_administer_domain(persona, domain: Domain) -> bool:
    """Whether ``persona`` may run ``domain`` in play (#2239).

    Delegates to ``can_steward_org`` over the domain's owning org - same two paths
    (org leader OR ``domain-steward`` office holder), anchored on a Domain.
    """
    return can_steward_org(persona, domain.owner_org)


def garrison_term(domain: Domain) -> int:  # noqa: ARG001 - the seam's future param
    """Seam: a domain's garrison contribution to its effective defenses.

    Returns 0 until TehomCD's military side computes a real bonus from the
    domain's ``DomainGarrisonPost`` units (strength, quality, capabilities) -
    no combat math lands here (#696 gap 5). Wiring the real formula is a
    military-side call, not this app's; the parameter stays so callers never
    need to change once it does.
    """
    return 0


def effective_defenses(domain: Domain) -> int:
    """A domain's stored ``defenses`` stat plus its (stubbed) garrison term."""
    return domain.defenses + garrison_term(domain)


def assign_garrison(*, domain: Domain, unit: MilitaryUnit) -> DomainGarrisonPost:
    """Post ``unit`` to garrison ``domain`` (#696 gap 5).

    The unit must belong to the same org that owns the domain, and a unit
    already posted somewhere must be relieved first (one post per unit).
    """
    if unit.owner_org_id != domain.owner_org_id:
        msg = f"unit {unit.pk} is not owned by domain {domain.pk}'s house"
        raise HousesServiceError(msg, user_message="That unit doesn't belong to this house.")
    if DomainGarrisonPost.objects.filter(unit=unit).exists():
        msg = f"unit {unit.pk} is already garrisoned"
        raise HousesServiceError(msg, user_message="That unit is already garrisoning a domain.")
    return DomainGarrisonPost.objects.create(domain=domain, unit=unit)


def relieve_garrison(*, unit: MilitaryUnit) -> bool:
    """Pull ``unit`` off garrison duty. Returns whether a post existed."""
    deleted, _ = DomainGarrisonPost.objects.filter(unit=unit).delete()
    return deleted > 0


def add_holding(  # noqa: PLR0913 - the site is three optional anchors, one per site kind
    *,
    domain: Domain,
    kind: HoldingKind,
    name: str = "",
    room_profile=None,
    building=None,
    field=None,
    unsited: bool = False,
    owner_org: Organization | None = None,
    standing: int | None = None,
) -> DomainHolding:
    """Attach a working holding (a development, #4060) and materialize its income stream.

    ``owner_org`` (#4060 slice 4) is the organization whose books the holding
    feeds when it is not the domain's owner: a family's business on the city's
    land. ``standing`` seeds how the business is doing (0-100, 50 neutral).

    The stream is the existing ``OrgIncomeStream`` spine — collection,
    graft, and settlement all reuse the audited currency pipeline untouched.
    A holding of a sited kind (LAND, BUILDING, a farm) is validated against its
    site before anything is written and placed on it; ``unsited=True`` creates
    it standing nowhere, for a template materialized at a house claim or a
    seed, and it yields nothing until ``site_holding`` places it. A second
    holding of the same kind on one domain gets a numbered name, since a
    stream's name is unique per organization.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.currency.models import OrgIncomeStream  # noqa: PLC0415

    if domain.owner_org_id is None:
        msg = f"domain {domain.pk} has no holder"
        raise HousesServiceError(
            msg, user_message="An unclaimed demesne cannot hold a holding yet."
        )
    placing = not unsited or room_profile is not None or building is not None or field is not None
    site = (
        _validate_site(domain, kind, room_profile=room_profile, building=building, field=field)
        if placing
        else {}
    )
    owner = owner_org or domain.owner_org
    base_name = name or f"{domain.name}: {kind.name}"
    stream_name = base_name
    suffix = 2
    while OrgIncomeStream.objects.filter(organization=owner, name=stream_name).exists():
        stream_name = f"{base_name} ({suffix})"[:100]
        suffix += 1
    extra = {} if standing is None else {"standing": standing}
    with transaction.atomic():
        stream = OrgIncomeStream.objects.create(
            organization=owner,
            name=stream_name,
            kind=kind.stream_kind,
            gross_amount=kind.base_gross,
            area=domain.area,
        )
        return DomainHolding.objects.create(
            domain=domain,
            kind=kind,
            name=stream_name,
            income_stream=stream,
            owner_org=owner_org,
            **site,
            **extra,
        )


def _under_domain(domain: Domain, area_id: int | None) -> bool:
    from world.areas.services import area_subtree_pks  # noqa: PLC0415

    return area_id is not None and area_id in set(area_subtree_pks(domain.area))


def _validate_site(  # noqa: PLR0913 - one check per site kind, keyword-only
    domain: Domain,
    kind: HoldingKind,
    *,
    room_profile=None,
    building=None,
    field=None,
    exclude_holding: DomainHolding | None = None,
) -> dict:
    """The site fields a holding of ``kind`` on ``domain`` may stand on (#4060 slice 2).

    A farm (``kind.requires_field``) sits on a FIELD room feature under the
    domain and takes that field's room; a LAND kind sits on an outdoor room
    under the domain and occupies ``units_required`` of the domain's land
    units (refused when none are left); a BUILDING kind sits on a Building or
    ship under the domain and takes no units; an ABSTRACT kind has nothing to
    place. Raises ``HousesServiceError`` with a player-facing message.
    """
    from world.societies.houses.constants import HoldingSiteKind  # noqa: PLC0415

    site: dict = {}
    if kind.requires_field:
        if field is None:
            msg = f"holding kind {kind.pk} needs a field"
            raise HousesServiceError(msg, user_message="A farm needs a field to stand on.")
        field_room = field.feature_instance.room_profile
        if not _under_domain(domain, field_room.area_id):
            msg = f"field {field.pk} is not under domain {domain.pk}"
            raise HousesServiceError(msg, user_message="That field is not on this land.")
        room_profile = field_room
        site["field"] = field
    if kind.site_kind == HoldingSiteKind.LAND:
        site["room_profile"] = _validate_land_site(
            domain, kind, room_profile, exclude_holding=exclude_holding
        )
    elif kind.site_kind == HoldingSiteKind.BUILDING:
        site["building"] = _validate_building_site(domain, kind, building)
    return site


def _validate_land_site(domain: Domain, kind: HoldingKind, room_profile, *, exclude_holding):
    from world.societies.territory import free_units  # noqa: PLC0415

    if room_profile is None:
        msg = f"holding kind {kind.pk} needs an outdoor room"
        raise HousesServiceError(msg, user_message="This holding needs ground to stand on.")
    if not room_profile.is_outdoor or not _under_domain(domain, room_profile.area_id):
        msg = f"room {room_profile.pk} is not outdoor ground under domain {domain.pk}"
        raise HousesServiceError(msg, user_message="That is not open ground on this land.")
    if free_units(domain, exclude_holding=exclude_holding) < kind.units_required:
        msg = f"domain {domain.pk} has no land left for {kind.pk}"
        raise HousesServiceError(msg, user_message="There is no land left for it.")
    return room_profile


def _validate_building_site(domain: Domain, kind: HoldingKind, building):
    if building is None:
        msg = f"holding kind {kind.pk} needs a building"
        raise HousesServiceError(msg, user_message="This holding needs a building.")
    if not _under_domain(domain, building.area_id):
        msg = f"building {building.pk} is not under domain {domain.pk}"
        raise HousesServiceError(msg, user_message="That building is not on this land.")
    return building


def site_holding(holding: DomainHolding, *, room_profile=None, building=None, field=None) -> None:
    """Place an existing holding on the ground its kind calls for (#4060 slice 2).

    The in-play half of ``add_holding``: a template's holdings are created
    unsited at a house claim and the definer places each one here.
    """
    site = _validate_site(
        holding.domain,
        holding.kind,
        room_profile=room_profile,
        building=building,
        field=field,
        exclude_holding=holding,
    )
    for attr, value in site.items():
        setattr(holding, attr, value)
    holding.save(update_fields=["room_profile", "building", "field"])


def resolve_holding_site(
    *, room_id: int | None = None, building_id: int | None = None, field_id: int | None = None
) -> dict:
    """Turn an action's optional site ids into ``add_holding``/``site_holding`` kwargs.

    A ``room_id`` is the room's pk (``RoomProfile`` shares ObjectDB's pk). An id
    that names nothing raises, never a silent fallback to unsited.
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.agriculture.models import FieldDetails  # noqa: PLC0415
    from world.buildings.models import Building  # noqa: PLC0415

    site: dict = {}
    if room_id is not None:
        site["room_profile"] = RoomProfile.objects.filter(pk=room_id).first()
        if site["room_profile"] is None:
            msg = f"no room {room_id}"
            raise HousesServiceError(msg, user_message="No such room.")
    if building_id is not None:
        site["building"] = Building.objects.filter(pk=building_id).first()
        if site["building"] is None:
            msg = f"no building {building_id}"
            raise HousesServiceError(msg, user_message="No such building.")
    if field_id is not None:
        site["field"] = FieldDetails.objects.filter(pk=field_id).first()
        if site["field"] is None:
            msg = f"no field {field_id}"
            raise HousesServiceError(msg, user_message="No such field.")
    return site


# ---------------------------------------------------------------------------
# Domain improvement projects — the projects framework does the lifting
# ---------------------------------------------------------------------------

_COPPERS_PER_PROGRESS_POINT = 100
IMPROVEMENT_PROJECT_DAYS = 60  # PLACEHOLDER pacing


def start_domain_improvement(  # noqa: PLR0913 — keyword-only; each arg is a distinct term
    *,
    domain: Domain,
    persona,
    cost: int,
    gross_increase: int = 0,
    prosperity_increase: int = 0,
    holding: DomainHolding | None = None,
) -> object:
    """Commission an improvement: fund it, check it forward, reap the upgrade.

    Reuses the projects framework end-to-end (donations at 100c/point, AP
    check contributions to speed it — the #1930 preparation precedent). On
    resolution the kind handler applies ``gross_increase`` to the holding's
    stream and ``prosperity_increase`` to the domain; a badly failed outcome
    opens a ``DomainCrisis`` instead (story fuel, never a silent no-op).
    """
    from datetime import timedelta  # noqa: PLC0415

    from world.projects.constants import (  # noqa: PLC0415
        ProjectKind,
    )
    from world.projects.services import open_project  # noqa: PLC0415
    from world.societies.houses.models import DomainImprovementDetails  # noqa: PLC0415

    if holding is not None and holding.domain_id != domain.pk:
        msg = f"holding {holding.pk} is not part of domain {domain.pk}"
        raise HousesServiceError(msg, user_message="That holding is not on this domain.")
    if gross_increase and holding is None:
        msg = "a gross increase needs a target holding"
        raise HousesServiceError(msg, user_message="Choose which holding to improve.")
    project = open_project(
        kind=ProjectKind.DOMAIN_IMPROVEMENT,
        owner_persona=persona,
        lasts=timedelta(days=IMPROVEMENT_PROJECT_DAYS),
        threshold_target=max(1, cost // _COPPERS_PER_PROGRESS_POINT),
        description=f"Improvement of {domain.name}",
    )
    DomainImprovementDetails.objects.create(
        project=project,
        domain=domain,
        holding=holding,
        gross_increase=gross_increase,
        prosperity_increase=prosperity_increase,
    )
    return project


def complete_domain_improvement(project, outcome_tier=None) -> None:
    """Kind handler for DOMAIN_IMPROVEMENT (registered at societies app-ready).

    Success applies the improvement; a failed resolution (negative outcome
    tier) opens a TROUBLE-severity crisis on the domain instead.
    """
    from world.societies.houses.constants import (  # noqa: PLC0415
        CrisisOrigin,
    )
    from world.societies.houses.models import (  # noqa: PLC0415
        DomainImprovementDetails,
    )

    details = (
        DomainImprovementDetails.objects.filter(project=project)
        .select_related("domain", "holding__income_stream")
        .first()
    )
    if details is None or details.applied_at is not None:
        return
    outcome = outcome_tier if outcome_tier is not None else project.outcome_tier
    failed = outcome is not None and outcome.success_level < 0
    if failed:
        from world.societies.houses.constants import CrisisOrigin  # noqa: PLC0415
        from world.societies.houses.crisis_services import open_crisis  # noqa: PLC0415

        open_crisis(
            details.domain,
            origin=CrisisOrigin.IMPROVEMENT,
            description=(
                "The improvement work failed badly. Materials were ruined "
                "and workers are angry. Favors are now owed."
            ),
        )
    else:
        domain = details.domain
        if details.prosperity_increase:
            domain.prosperity += details.prosperity_increase
            domain.save(update_fields=["prosperity"])
        if details.gross_increase and details.holding is not None:
            stream = details.holding.income_stream
            stream.gross_amount += details.gross_increase
            stream.save(update_fields=["gross_amount"])
    details.applied_at = timezone.now()
    details.save(update_fields=["applied_at"])


def unrest_crisis_chance(unrest: int) -> float:
    """Weekly probability (0..1) that unrest boils over into a DomainCrisis (#2238).

    Zero at or below ``UNREST_CRISIS_THRESHOLD``; each point above adds
    ``UNREST_CRISIS_PCT_PER_POINT`` percent, capped at certainty. PLACEHOLDER.
    """
    if unrest <= UNREST_CRISIS_THRESHOLD:
        return 0.0
    return min(1.0, (unrest - UNREST_CRISIS_THRESHOLD) * UNREST_CRISIS_PCT_PER_POINT / 100)


def maybe_open_unrest_crisis(
    domain: Domain, *, roll: float | None = None, has_open_crisis: bool | None = None
) -> DomainCrisis | None:
    """Roll for an unrest-driven crisis on the weekly tick (#2238).

    Skips while an unresolved crisis is already open on the domain (one at a
    time). ``roll`` (0..1) is overridable for tests; defaults to random. Returns
    the opened ``DomainCrisis`` or None. Surfacing the crisis (feed / mission
    conversion) is the GM's move — this only opens it.

    ``has_open_crisis`` is for a caller that has already read which domains have an
    unresolved crisis, as the weekly food tick does for every domain in one query
    (#5575). Left out, this reads it for the one domain.
    """
    import random  # noqa: PLC0415

    if has_open_crisis is None:
        has_open_crisis = domain.crises.filter(resolved_at__isnull=True).exists()
    if has_open_crisis:
        return None
    chance = unrest_crisis_chance(domain.unrest)
    if chance <= 0:
        return None
    if roll is None:
        roll = random.random()  # noqa: S311 — a game crisis roll, not cryptography
    if roll >= chance:
        return None
    from world.societies.houses.constants import CrisisOrigin  # noqa: PLC0415
    from world.societies.houses.crisis_services import open_crisis  # noqa: PLC0415

    return open_crisis(
        domain,
        origin=CrisisOrigin.UNREST,
        description="Unrest has become a crisis.",
    )


# ---------------------------------------------------------------------------
# Family standing (#4060 slice 4): how a family is doing, read from its books
# ---------------------------------------------------------------------------


def standings_for_families(families) -> dict[int, int | None]:
    """One number per family, batched: the mean prosperity of the domains its
    organization owns, else the mean standing of the businesses it owns, else None.

    Two grouped queries for the whole list (the CG family picker), never one per row.
    """
    from django.db.models import Avg  # noqa: PLC0415

    ids = [family.pk for family in families]
    result: dict[int, int | None] = dict.fromkeys(ids)
    holdings = (
        DomainHolding.objects.filter(owner_org__family_id__in=ids)
        .values("owner_org__family_id")
        .annotate(mean=Avg("standing"))
    )
    for row in holdings:
        result[row["owner_org__family_id"]] = round(row["mean"])
    domains = (
        Domain.objects.filter(owner_org__family_id__in=ids)
        .values("owner_org__family_id")
        .annotate(mean=Avg("prosperity"))
    )
    for row in domains:
        result[row["owner_org__family_id"]] = round(row["mean"])
    return result


def family_standing(family) -> int | None:
    """``standings_for_families`` for one family (the detail view)."""
    return standings_for_families([family]).get(family.pk)
