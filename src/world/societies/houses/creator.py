"""House creator (#1884 Phase D): CG-defined houses on set-aside titles.

CG-only by design (Apostate ruling): the applicant enters play as a
representative of a house that has always existed — the claim defines it
retroactively. Creating a brand-new house *in play* (ennoblement, new lands)
is a separate future gameplay loop, deliberately not this.

Flow: submit (automated thematic gates) → staff review in admin →
materialize at CG finalization (an approved-but-abandoned application never
leaves a ghost house).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.areas.constants import AreaLevel
from world.areas.models import Area
from world.channels.services import provision_org_channel
from world.roster.constants import MembershipBasis
from world.roster.models import Family, Kinsperson, UnionKind
from world.seeds.kinship import MARRIAGE_KIND_NAME
from world.societies.houses.almanach import (
    _require_chain_top,
    assign_holder,
    chain_land_domain,
    claim_grants,
    describe_demesne,
    liege_for_title,
    name_rung,
    open_household_position,
    plan_estate,
    record_kin,
    rung_area_for_title,
)
from world.societies.houses.constants import (
    IC_DAY_MAX,
    IC_DAY_MIN,
    IC_MONTH_MAX,
    IC_MONTH_MIN,
    TITLE_TIER_RANK,
    ClaimKinRelation,
    HouseClaimStatus,
    TitleStation,
    TitleTier,
)
from world.societies.houses.models import (
    Domain,
    HouseCharterQuestion,
    HouseClaim,
    HouseClaimFacet,
    HouseClaimKin,
    HouseClaimLand,
    HouseClaimObservance,
    HouseTemplate,
    LandShape,
    OrganizationFacet,
    OrganizationFeature,
    OrganizationObservance,
    Title,
)
from world.societies.houses.services import (
    HousesServiceError,
    add_holding,
    realm_for_house,
    swear_fealty,
)
from world.societies.houses.types import ClaimKinDraft, ClaimLandDraft, ClaimObservanceDraft
from world.societies.models import Organization

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.character_creation.models import CharacterDraft, OriginTemplate
    from world.character_creation.types import HeldPicks
    from world.character_sheets.models import CharacterSheet
    from world.realms.models import Realm
    from world.societies.models import CrewSlot, OrganizationType
    from world.worship.models import WorshippedBeing

#: Serializer-context key for ``patron_rows_by_tradition()`` (#5110): the gods each
#: patron question offers, resolved once per response.
PATRON_ROWS_BY_TRADITION = "patron_rows_by_tradition"

#: Read when another application holds a land: on filing here, and while an application
#: is written (``character_creation.holds``, #6162).
HOUSE_BEING_DEFINED_MESSAGE = "Another application is defining that house."

_PRINCIPLE_AXES = ("mercy", "method", "status", "change", "allegiance", "power")
# HouseClaim stores the status axis as ``status_principle`` (``status`` is the
# claim lifecycle); this maps axis name → claim field name.
_CLAIM_FIELD = {axis: axis for axis in _PRINCIPLE_AXES} | {"status": "status_principle"}


def claimable_titles(realm: Realm | None = None, *, held: HeldPicks | None = None) -> list[Title]:
    """Vacant set-aside titles open to CG house definition.

    ``held`` is what other live applications hold against the viewer (#6162): a land
    in its ``title_ids`` is left out. ``None`` (no viewer) leaves out nothing more.

    Also excludes a title whose containment liege is unpublished (#3983), so
    this legacy flat list agrees with the definer ladder's own gate in
    ``_validate_claim``. A landless title (no ``seat_domain``) has no
    containment liege to check. A title that is only an internal member of
    its own chain (a county/barony under an unclaimed duchy, #3983 Plan B —
    ``plant_rung`` marks every rung of an unclaimed chain individually
    claimable) is never independently listed: it would refuse
    ``_validate_seat_gates``'s chain-top check the moment it were submitted,
    so it is not a real target here either.
    """
    from world.societies.houses.almanach_reads import _realm_graph  # noqa: PLC0415

    qs = (
        Title.objects.filter(
            is_claimable=True,
            house__isnull=True,
            holder__isnull=True,
            station=TitleStation.SEATED,
        )
        .exclude(tier__in=(TitleTier.KINGDOM, TitleTier.EMPIRE))
        .select_related("realm", "seat_domain")
    )
    if realm is not None:
        qs = qs.filter(realm=realm)
    candidates = list(qs)
    # One in-memory graph per realm answers both questions for every candidate (chain
    # top, nothing unpublished above); a liege walk per title was a query loop (#4983).
    graphs = {realm_id: _realm_graph(realm_id) for realm_id in {t.realm_id for t in candidates}}
    titles = []
    for title in candidates:
        graph = graphs[title.realm_id]
        if graph is None:
            continue
        if not graph.is_top(title) or graph.definer_hidden(title.pk):
            continue
        if held is not None and title.pk in held.title_ids:
            continue
        titles.append(title)
    return titles


def permitted_tier_rank(template: OriginTemplate | None) -> int:
    """The highest ``TitleTier`` rank a definer raised on ``template`` may
    define; 99 when unbounded (#3983)."""
    if template is None or not template.max_claim_tier:
        return 99
    return TITLE_TIER_RANK[template.max_claim_tier]


def templates_for_title(title: Title) -> list[HouseTemplate]:
    """The realm's templates a claim on ``title`` may build from: the rows at
    the title's tier, else the realm's tier-less fallback rows (#3983). A family
    that is no house, a commoner one, holds no seat."""
    rows = list(HouseTemplate.objects.filter(realm=title.realm, kind__styles_as_house=True))
    tiered = [t for t in rows if t.tier == title.tier]
    return tiered or [t for t in rows if not t.tier]


def _validate_seat_gates(*, title: Title, draft: CharacterDraft) -> None:
    """Refuse a title that is only an internal member of its own chain, one
    whose containment liege is unpublished, or one outranking the definer's
    Upbringing (#3983). A landless title (no ``seat_domain``) has no chain or
    containment liege to check."""
    if title.seat_domain_id is not None:
        try:
            _require_chain_top(title)
        except HousesServiceError:
            msg = f"title {title.pk} is not a chain top"
            raise HousesServiceError(
                msg, user_message="That land comes with another seat."
            ) from None
        liege = liege_for_title(title)
        if liege is not None and liege.published_at is None:
            msg = f"liege {liege.pk} unpublished"
            raise HousesServiceError(msg, user_message="That seat is not open yet.")
    if TITLE_TIER_RANK[title.tier] > permitted_tier_rank(draft.selected_origin_template):
        msg = f"tier {title.tier} above the upbringing"
        raise HousesServiceError(msg, user_message="Your upbringing does not reach that seat.")


def validate_claim_fits_draft(
    *, draft: CharacterDraft, title: Title, template: HouseTemplate | None
) -> None:
    """Refuse a house the draft's own choices do not allow: a taken seat, a rank above the
    route, another realm, or a kind of family the route does not offer.

    Asked when the claim is filed and again by the Lineage stage, because the player may
    change the beginning and staff may seat the title in between (#5773). The draft
    serializer asks it with no ``template`` when the land is picked, before a template is
    chosen (#6162), so the kind of family is not asked then.
    """
    if not (title.is_claimable and title.house is None and title.holder is None):
        msg = f"title {title.pk} is not claimable"
        raise HousesServiceError(
            msg, user_message="That title cannot be claimed. Pick another one."
        )
    _validate_seat_gates(title=title, draft=draft)
    area_realm_id = draft.selected_area.realm_id if draft.selected_area is not None else None
    if area_realm_id is not None and title.realm_id != area_realm_id:
        msg = f"title {title.pk} outside the draft's realm {area_realm_id}"
        raise HousesServiceError(msg, user_message="That family is not from your starting area")
    route = draft.selected_origin_template
    if template is None or route is None:
        return
    kinds = list(route.claimable_kinds.all())
    if kinds and template.kind not in kinds:
        msg = f"kind {template.kind_id} not offered by route {route.pk}"
        raise HousesServiceError(msg, user_message="That family is not open to this upbringing")


def family_name_is_taken(name: str) -> bool:
    """A family or house org already wears this name (case-insensitive) (#3617)."""
    return (
        Family.objects.filter(name__iexact=name).exists()
        or Organization.objects.filter(name__iexact=f"House {name}").exists()
        or Organization.objects.filter(name__iexact=name).exists()
    )


def land_name_is_taken(name: str) -> bool:
    """A named rung or demesne already wears this name (#3983).

    ``Title.name`` and ``Domain.name`` each carry a partial unique
    (``name > ''``), and ``name_rung`` writes both at finalize — so a
    definer naming an undefined rung after a land that already exists used
    to pass every submit gate and blow up as an ``IntegrityError`` at the
    last step of character creation. Both constraints are repo-wide, not
    per-realm, so this check is too: a realm-scoped one would still let the
    cross-realm collision through to the same 500.
    """
    return (
        Title.objects.filter(name__iexact=name).exists()
        or Domain.objects.filter(name__iexact=name).exists()
    )


def _refuse_taken_land_name(name: str, *, already_named: set[str]) -> None:
    """Refuse a land name already taken on the Atlas, or used twice in this
    same claim (two rungs of one claim named alike collide with each other
    at finalize just as surely)."""
    key = name.strip().lower()
    if key in already_named:
        msg = f"land name {name!r} used twice in one claim"
        raise HousesServiceError(msg, user_message="Two lands cannot share a name.")
    if land_name_is_taken(name):
        msg = f"land name {name!r} collides with an existing title or domain"
        raise HousesServiceError(msg, user_message="A land by that name already exists.")
    already_named.add(key)


def _validate_claim(  # noqa: PLR0913 — keyword-only; one arg per gate input
    *,
    draft: CharacterDraft,
    title: Title,
    template: HouseTemplate,
    house_name: str,
    backstory: str,
    principles: dict[str, int],
    words: str,
    colors: str,
    sigil_description: str,
    facet_picks: dict[int, list[int]],
    patron_being_id: int | None,
    kin: list[ClaimKinDraft],
    lands: list[ClaimLandDraft],
    estate_name: str,
    founder_relation: str,
    observances: list[ClaimObservanceDraft],
) -> None:
    """The automated thematic gates. Staff review is the human gate after."""
    from world.character_creation.holds import held_by_others  # noqa: PLC0415

    if HouseClaim.objects.filter(draft=draft).exists():
        msg = f"draft {draft.pk} already has a house claim"
        raise HousesServiceError(msg, user_message="This application already defines a house.")
    validate_claim_fits_draft(draft=draft, title=title, template=template)
    if template.realm_id != title.realm_id:
        msg = f"template {template.pk} realm mismatch for title {title.pk}"
        raise HousesServiceError(msg, user_message="That template belongs to another realm.")
    # A land another live application holds, picked or filed, is theirs (#6162). A
    # denied, withdrawn or idle application's claim no longer blocks a second filing.
    held = held_by_others(draft)
    if title.pk in held.title_ids:
        msg = f"title {title.pk} is held by another live application"
        raise HousesServiceError(msg, user_message=HOUSE_BEING_DEFINED_MESSAGE)
    if not re.fullmatch(template.name_pattern, house_name):
        msg = f"house name {house_name!r} fails pattern {template.name_pattern!r}"
        raise HousesServiceError(
            msg,
            user_message="That name does not fit the realm's naming conventions.",
        )
    if family_name_is_taken(house_name):
        msg = f"house name {house_name!r} collides with an existing family/org"
        raise HousesServiceError(msg, user_message="A house by that name already exists.")
    if not backstory.strip():
        msg = "empty backstory"
        raise HousesServiceError(msg, user_message="The house needs its story.")
    _validate_stylings(words=words, colors=colors, sigil_description=sigil_description)
    validate_observances(observances)
    _validate_facet_picks(template=template, facet_picks=facet_picks)
    validate_patron_pick(template=template, patron_being_id=patron_being_id)
    for axis in _PRINCIPLE_AXES:
        value = principles.get(axis, 0)
        low = getattr(template, f"{axis}_min")
        high = getattr(template, f"{axis}_max")
        if not (low <= value <= high):
            msg = f"principle {axis}={value} outside [{low}, {high}]"
            raise HousesServiceError(
                msg,
                user_message=(
                    f"The {axis} principle must sit between {low} and {high} "
                    "for houses of this realm."
                ),
            )
    _validate_kin_and_lands(
        draft=draft,
        title=title,
        kin=kin,
        lands=lands,
        estate_name=estate_name,
        founder_relation=founder_relation,
        withheld=held.direct_title_ids,
    )


def _validate_stylings(*, words: str, colors: str, sigil_description: str) -> None:
    """Shared stylings are required prose (#2079)."""
    for label, value in (
        ("words", words),
        ("colors", colors),
        ("sigil", sigil_description),
    ):
        if not value.strip():
            msg = f"empty {label}"
            raise HousesServiceError(msg, user_message=f"The house needs its {label}.")


_DEFINER_NEEDS_HEAD = (ClaimKinRelation.CHILD, ClaimKinRelation.SIBLING, ClaimKinRelation.SPOUSE)


def validate_observances(observances: list[ClaimObservanceDraft]) -> None:
    """A day of remembrance needs a name and a date on the IC calendar (#4206).

    Shared by the claim gate and the Almanach edit action, so a staff edit and a
    definer's draft refuse the same rows. Two rows may share a date (a feast
    and a vigil on the same day); the same name on the same date is one row
    written twice.
    """
    seen: set[tuple[int, int, str]] = set()
    for row in observances:
        if not row.name.strip():
            msg = "unnamed observance"
            raise HousesServiceError(msg, user_message="Name the day of remembrance.")
        if not (IC_MONTH_MIN <= row.ic_month <= IC_MONTH_MAX):
            msg = f"observance month {row.ic_month} off the calendar"
            raise HousesServiceError(msg, user_message="That month is not on the calendar.")
        if not (IC_DAY_MIN <= row.ic_day <= IC_DAY_MAX):
            msg = f"observance day {row.ic_day} off the calendar"
            raise HousesServiceError(msg, user_message="That day is not on the calendar.")
        key = (row.ic_month, row.ic_day, row.name.strip().casefold())
        if key in seen:
            msg = f"observance {row.name!r} on {row.ic_month}/{row.ic_day} written twice"
            raise HousesServiceError(
                msg, user_message="That day of remembrance is already written."
            )
        seen.add(key)


def _validate_kin_and_lands(  # noqa: PLR0913 — one gate per rule, keyword-only
    *,
    draft: CharacterDraft,
    title: Title,
    kin: list[ClaimKinDraft],
    lands: list[ClaimLandDraft],
    estate_name: str,
    founder_relation: str,
    withheld: frozenset[int],
) -> None:
    """The definer-written kin/land gates (#3983 Plan B).

    ``withheld`` is the baronies other live applications picked themselves (#6162),
    which the claim's grant leaves out.
    """
    head_count = sum(1 for row in kin if row.relation == ClaimKinRelation.HEAD)
    if head_count > 1:
        msg = "more than one head-of-house row"
        raise HousesServiceError(msg, user_message="A house has only one head.")
    has_head = head_count == 1
    if founder_relation == ClaimKinRelation.HEAD and has_head:
        msg = "kin includes a head-of-house row when the definer is the head"
        raise HousesServiceError(msg, user_message="You are the head of house.")
    if founder_relation in _DEFINER_NEEDS_HEAD and not has_head:
        msg = f"founder_relation {founder_relation} needs a head-of-house row"
        raise HousesServiceError(msg, user_message="Write the head of house first.")
    if founder_relation == ClaimKinRelation.POSITION:
        msg = "definer placed as a household position"
        raise HousesServiceError(msg, user_message="A position is a post, not a person.")
    _validate_household_rows(kin)
    _validate_claim_granted_lands(title=title, lands=lands, withheld=withheld)
    _validate_estate_realm(draft=draft, estate_name=estate_name)


def _validate_household_rows(kin: list[ClaimKinDraft]) -> None:
    """Require titles for household rows and a parent before grandparents."""
    for row in kin:
        if row.relation in (ClaimKinRelation.WARD, ClaimKinRelation.POSITION) and not row.name:
            msg = f"household row of relation {row.relation} has no name"
            raise HousesServiceError(
                msg, user_message="Name the ward or the position before recording it."
            )
    has_parent = any(
        row.relation in (ClaimKinRelation.MOTHER, ClaimKinRelation.FATHER) for row in kin
    )
    if any(row.relation == ClaimKinRelation.GRANDPARENT for row in kin) and not has_parent:
        msg = "grandparent row without a mother or father row"
        raise HousesServiceError(msg, user_message="A grandparent needs a parent written in first.")


def _validate_claim_granted_lands(
    *, title: Title, lands: list[ClaimLandDraft], withheld: frozenset[int]
) -> None:
    """Check land writing against the title's grant and existing names."""
    if not lands:
        return
    if title.seat_domain_id is None:
        msg = f"lands given for landless title {title.pk}"
        raise HousesServiceError(msg, user_message="That title has no land to describe.")
    grants_by_pk = {t.pk: t for t in claim_grants(title, withheld=withheld)}
    named: set[str] = set()
    for land in lands:
        granted = grants_by_pk.get(land.title_id)
        if granted is None:
            msg = f"land row for title {land.title_id} is not part of this claim's grant"
            raise HousesServiceError(msg, user_message="That land is not part of this claim.")
        if not granted.name and not land.land_name:
            msg = f"undefined title {granted.pk} needs a land_name"
            raise HousesServiceError(msg, user_message="Name that land before describing it.")
        effective_name = land.land_name or granted.name
        if land.hall_name and land.hall_name.strip().lower() == effective_name.strip().lower():
            msg = f"hall name repeats land name for title {granted.pk}"
            raise HousesServiceError(msg, user_message="The hall needs a name of its own.")
        if land.land_name and not granted.name:
            _refuse_taken_land_name(land.land_name, already_named=named)


def _validate_estate_realm(*, draft: CharacterDraft, estate_name: str) -> None:
    """Require a capital in the draft's realm before accepting an estate."""
    if estate_name:
        realm = draft.selected_area.realm if draft.selected_area_id else None
        if realm is None or not Area.objects.filter(realm=realm, is_capital=True).exists():
            msg = f"draft {draft.pk} realm has no capital"
            raise HousesServiceError(msg, user_message="That realm has no capital yet.")


# Module-private, but world.character_creation.validators._get_aspect_pick_errors
# also calls it (#3648) - same cross-module pattern already used for
# family_name_is_taken.
def _validate_facet_picks(*, template: HouseTemplate, facet_picks: dict[int, list[int]]) -> None:
    """The catalog fence (#2079, ADR-0101): picks only, counted, from the template.

    The patron question is not answered here (#5110): its choices are gods, not
    options, and ``validate_patron_pick`` checks that one.
    """
    definitions = {d.pk: d for d in template.charter_questions.all() if not d.sets_patron}
    unknown = set(facet_picks) - set(definitions)
    if unknown:
        msg = f"aspect picks for definitions {sorted(unknown)} not on template {template.pk}"
        raise HousesServiceError(
            msg, user_message="One of those choices does not apply to this charter."
        )
    for definition in definitions.values():
        picks = facet_picks.get(definition.pk, [])
        if len(set(picks)) != len(picks):
            msg = f"duplicate picks for definition {definition.pk}"
            raise HousesServiceError(msg, user_message=f"{definition.name}: duplicate choice.")
        if not (definition.min_picks <= len(picks) <= definition.max_picks):
            msg = (
                f"definition {definition.pk} needs "
                f"[{definition.min_picks}, {definition.max_picks}] picks, got {len(picks)}"
            )
            raise HousesServiceError(
                msg,
                user_message=(
                    f"{definition.name}: choose between {definition.min_picks} "
                    f"and {definition.max_picks}."
                ),
            )
        valid_ids = {option.pk for option in definition.options.all() if option.is_active}
        bad = set(picks) - valid_ids
        if bad:
            msg = f"options {sorted(bad)} invalid for definition {definition.pk}"
            raise HousesServiceError(
                msg, user_message=f"{definition.name}: that is not one of the choices."
            )


def submit_house_claim(  # noqa: PLR0913 — keyword-only; one arg per gate input
    *,
    draft: CharacterDraft,
    title: Title,
    template: HouseTemplate,
    house_name: str,
    backstory: str,
    principles: dict[str, int] | None = None,
    words: str = "",
    colors: str = "",
    sigil_description: str = "",
    facet_picks: dict[int, list[int]] | None = None,
    patron_being_id: int | None = None,
    kin: list[ClaimKinDraft] = (),
    lands: list[ClaimLandDraft] = (),
    estate_name: str = "",
    estate_description: str = "",
    founder_relation: str = ClaimKinRelation.HEAD,
    founder_is_heir: bool = False,
    observances: list[ClaimObservanceDraft] = (),
) -> HouseClaim:
    """Run the automated gates and file the claim (+ its kin/land/observance
    rows) for staff review (#3983 Plan B, #4206)."""
    principles = principles or {}
    facet_picks = facet_picks or {}
    kin = list(kin)
    lands = list(lands)
    observances = list(observances)
    _validate_claim(
        draft=draft,
        title=title,
        template=template,
        house_name=house_name,
        backstory=backstory,
        principles=principles,
        words=words,
        colors=colors,
        sigil_description=sigil_description,
        facet_picks=facet_picks,
        patron_being_id=patron_being_id,
        kin=kin,
        lands=lands,
        estate_name=estate_name,
        founder_relation=founder_relation,
        observances=observances,
    )
    field_values = {_CLAIM_FIELD[axis]: principles.get(axis, 0) for axis in _PRINCIPLE_AXES}
    with transaction.atomic():
        claim = HouseClaim.objects.create(
            draft=draft,
            title=title,
            template=template,
            house_name=house_name,
            backstory=backstory,
            words=words,
            colors=colors,
            sigil_description=sigil_description,
            estate_name=estate_name,
            estate_description=estate_description,
            founder_relation=founder_relation,
            founder_is_heir=founder_is_heir,
            patron_being_id=patron_being_id,
            **field_values,
        )
        # The filed land is the draft's land pick, which is what holds it (#6162).
        draft.claimed_title = title
        draft.save(update_fields=["claimed_title"])
        for definition_id, option_ids in facet_picks.items():
            for option_id in option_ids:
                HouseClaimFacet.objects.create(
                    claim=claim, definition_id=definition_id, option_id=option_id
                )
        for index, row in enumerate(kin):
            # A row that names the family it was BORN into came into this
            # house some other way, so its membership here is MARRIED_IN,
            # not a second birth (#3983 review M1) — the client sends a
            # blank basis for every row, so this default is what lands.
            married_in = row.relation == ClaimKinRelation.SPOUSE or (
                row.born_into_id is not None
                and row.relation in (ClaimKinRelation.MOTHER, ClaimKinRelation.FATHER)
            )
            default_basis = MembershipBasis.MARRIED_IN if married_in else MembershipBasis.BORN
            row_basis = row.basis or default_basis
            HouseClaimKin.objects.create(
                claim=claim,
                name=row.name,
                relation=row.relation,
                gender_id=row.gender_id,
                age=row.age,
                is_deceased=row.is_deceased,
                born_into_id=row.born_into_id,
                basis=row_basis,
                is_household=row.is_household,
                sort_order=index,
            )
        for land in lands:
            land_row = HouseClaimLand.objects.create(
                claim=claim,
                title_id=land.title_id,
                land_name=land.land_name,
                description=land.description,
                hall_name=land.hall_name,
            )
            if land.land_shape_names:
                land_row.land_shapes.set(LandShape.objects.filter(name__in=land.land_shape_names))
        HouseClaimObservance.objects.bulk_create(
            HouseClaimObservance(
                claim=claim,
                ic_month=row.ic_month,
                ic_day=row.ic_day,
                name=row.name.strip(),
                lore=row.lore,
                sort_order=index,
            )
            for index, row in enumerate(observances)
        )
    return claim


def approve_house_claim(claim: HouseClaim, *, reviewer: AccountDB) -> HouseClaim:
    """Staff greenlight — materialization waits for CG finalization."""
    claim.status = HouseClaimStatus.APPROVED
    claim.reviewed_by = reviewer
    claim.reviewed_at = timezone.now()
    claim.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    return claim


def reject_house_claim(claim: HouseClaim, *, reviewer: AccountDB, note: str = "") -> HouseClaim:
    claim.status = HouseClaimStatus.REJECTED
    claim.reviewed_by = reviewer
    claim.reviewed_at = timezone.now()
    claim.review_note = note
    claim.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note"])
    # A refused house holds no land (#6162): nobody can define a house on it through this
    # claim, so other applications are offered it again.
    draft = claim.draft
    if draft.claimed_title_id is not None:
        draft.claimed_title = None
        draft.save(update_fields=["claimed_title"])
    return claim


def _claim_facet_picks(claim: HouseClaim) -> dict[int, list[int]]:
    picks: dict[int, list[int]] = {}
    for picked in claim.facets.all():
        picks.setdefault(picked.definition_id, []).append(picked.option_id)
    return picks


def patron_question(template: HouseTemplate) -> HouseCharterQuestion | None:
    """The template's one patron question (#4205), or ``None``."""
    return next((q for q in template.charter_questions.all() if q.sets_patron), None)


def patron_choices(question: HouseCharterQuestion) -> list[WorshippedBeing]:
    """The gods a patron question offers (#5110): the active ones of the question's
    kind of worship whose Codex page is public, by name.

    The three tests live here and nowhere else. A house's patron is public backing
    of a temple, so a god only an organization or a clue reaches (``visibility_of``
    reads the same ``codex_entry.is_public``) is never offered, and neither is a god
    of another worship. A question with no worship set offers none.
    """
    from world.worship.models import WorshippedBeing  # noqa: PLC0415

    if question.patron_tradition_id is None:
        return []
    return list(
        WorshippedBeing.objects.filter(
            tradition_id=question.patron_tradition_id,
            is_active=True,
            codex_entry__is_public=True,
        ).order_by("name")
    )


def _patron_row(being: WorshippedBeing) -> dict:
    """A god in the shape a charter option is read in; ``id`` is the god's."""
    return {
        "id": being.pk,
        "name": being.name,
        "description": being.domains,
        "codex_entry_id": None,
        "being_id": being.pk,
        "being_name": being.name,
        "target_entry_id": being.codex_entry_id,
    }


def patron_choice_rows(question: HouseCharterQuestion) -> list[dict]:
    """A patron question's gods in the shape a charter option is read in (#5110), so
    the staff page and character creation draw them with the picker they already
    have. ``id`` is the god's id: a patron pick is sent as ``patron_being_id``.

    One query per call. A response that serializes many templates reads
    ``patron_rows_by_tradition`` once instead and hands it down in serializer context.
    """
    return [_patron_row(being) for being in patron_choices(question)]


def patron_rows_by_tradition() -> dict[int, list[dict]]:
    """Every patron question's gods, keyed by the question's worship, in one query:
    what a list response passes down as ``PATRON_ROWS_BY_TRADITION`` so a patron
    question costs nothing per title or per template. Same three tests as
    ``patron_choices``; a worship no patron question names is not read."""
    from world.worship.models import WorshippedBeing  # noqa: PLC0415

    rows: dict[int, list[dict]] = {}
    beings = (
        WorshippedBeing.objects.filter(
            tradition__patron_questions__isnull=False,
            is_active=True,
            codex_entry__is_public=True,
        )
        .distinct()
        .order_by("name")
    )
    for being in beings:
        rows.setdefault(being.tradition_id, []).append(_patron_row(being))
    return rows


def patron_choices_for_house(house: Organization) -> list[WorshippedBeing]:
    """The gods staff may give an existing house as its patron (#5110): those the
    patron question of its realm's templates offers. Empty for a house with no realm,
    or a realm with no patron question."""
    realm = realm_for_house(house)
    if realm is None:
        return []
    question = (
        HouseCharterQuestion.objects.filter(templates__realm_id=realm.pk, sets_patron=True)
        .distinct()
        .first()
    )
    return patron_choices(question) if question is not None else []


def validate_patron_pick(
    *, template: HouseTemplate, patron_being_id: int | None
) -> WorshippedBeing | None:
    """The god picked on ``template``'s patron question, checked against what the
    question offers (#5110); ``None`` when the charter has no patron question, or
    an optional one was left unanswered."""
    question = patron_question(template)
    if question is None:
        if patron_being_id is not None:
            msg = f"patron {patron_being_id} picked, template {template.pk} has no patron question"
            raise HousesServiceError(msg, user_message="This charter does not name a patron.")
        return None
    if patron_being_id is None:
        if question.min_picks >= 1:
            msg = f"no patron picked for definition {question.pk}"
            raise HousesServiceError(msg, user_message=f"{question.name}: choose one.")
        return None
    being = next((b for b in patron_choices(question) if b.pk == patron_being_id), None)
    if being is None:
        msg = f"being {patron_being_id} is not a choice on definition {question.pk}"
        raise HousesServiceError(
            msg, user_message=f"{question.name}: that is not one of the choices."
        )
    return being


def build_family_org(  # noqa: PLR0913 - keyword-only; one arg per package input
    template: HouseTemplate,
    name: str,
    *,
    description: str = "",
    facet_picks: dict[int, list[int]] | None = None,
    patron: WorshippedBeing | None = None,
    served_house: Organization | None = None,
    created_by: AccountDB | None = None,
    origin_realm=None,
    influence: int = 0,
    home_domain: Domain | None = None,
    standing: int | None = None,
    crew_slot: CrewSlot | None = None,
    existing_family: Family | None = None,
) -> tuple[Family, Organization]:
    """Family + org + rank ladder + fealty + facets + features, from a Family Template.

    ``existing_family`` (#4239): a family whose people already exist and that
    now takes standing. The organization, ranks, fealty, facets, features
    and holdings attach to it; no second Family row is made, and ``name``
    is read from it.

    ``home_domain`` (#4060 slice 4): the land the new family's businesses stand
    on when the family has no seat of its own, the city's domain for a commoner
    household. The template's ``holdings`` are materialized there unsited, owned
    by the new org (so the domain's owner levies them), at ``standing`` (0-100;
    the Upbringing answer the player picked, else the default).

    Shared by the noble title claim (which then seats the title, domain and
    holdings) and the CG name path (which adds nothing more). ``facet_picks``
    is ``{definition_id: [option_id, ...]}``; ``patron`` is the god picked on the
    charter's patron question, already checked by ``validate_patron_pick`` (#5110);
    ``served_house`` (else the template's liege) receives the new org's fealty.
    """
    from world.roster.models import KinSlotPool  # noqa: PLC0415
    from world.societies.membership_services import ensure_default_rank_ladder  # noqa: PLC0415

    org_type = _template_org_type(template)
    if existing_family is not None:
        family = existing_family
        name = family.name
        _set_missing_family_origin(family, origin_realm)
    else:
        family = Family.objects.create(
            name=name,
            kind=template.kind,
            description=description,
            is_playable=True,
            influence=influence,
            created_by_cg=created_by is not None,
            created_by=created_by,
            origin_realm=origin_realm,
        )
    org_name = f"House {name}" if template.kind.styles_as_house else name
    org = Organization.objects.create(
        name=org_name,
        description=description,
        society=template.society,
        org_type=org_type,
        family=family,
        default_succession_law=template.default_succession_law,
    )
    provision_org_channel(org)
    ensure_default_rank_ladder(org)
    if crew_slot is not None:
        # A crew takes its corner (#4061): the slot's gang is the liege, chosen by
        # the slot, so the template's liege and the served house do not apply.
        from world.societies.crew_slots import claim_crew_slot  # noqa: PLC0415

        claim_crew_slot(crew_slot, org)
    else:
        liege = served_house or template.liege
        if liege is not None:
            swear_fealty(vassal=org, liege=liege)
    _stamp_facets(org, facet_picks or {}, patron)
    for feature in template.features.all():
        OrganizationFeature.objects.create(organization=org, feature=feature)
    if template.starting_kin_slots:
        KinSlotPool.objects.create(
            family=family,
            description=f"Kin of {org_name} (CG-defined)",
            count_remaining=template.starting_kin_slots,
        )
    if home_domain is not None:
        for kind in template.holdings.all():
            add_holding(
                domain=home_domain, kind=kind, owner_org=org, unsited=True, standing=standing
            )
    return family, org


def _stamp_facets(
    org: Organization, facet_picks: dict[int, list[int]], patron: WorshippedBeing | None
) -> None:
    """Write the picks as the house's facets, and its patron.

    The patron is fixed when the house is defined (#4205): the god picked on the charter's patron
    question (#5110). Nothing else writes the column but staff's edit.
    """
    for definition_id, option_ids in facet_picks.items():
        for option_id in option_ids:
            OrganizationFacet.objects.create(
                organization=org, definition_id=definition_id, option_id=option_id
            )
    if patron is not None:
        org.patron = patron
        org.save(update_fields=["patron"])


def _place_claim_row(*, org: Organization, row: HouseClaimKin, **kin_kwargs) -> Kinsperson:
    """Place one ``HouseClaimKin`` row via ``record_kin`` (#3983 Plan B).

    WARD rows are household retainers, never family members (#3983
    Decision 1, ``almanach.record_kin``'s own docstring) — never forward the
    row's own ``basis`` for them, even though ``HouseClaimKin.basis``
    defaults non-blank (``MembershipBasis.BORN``), or they'd pick up a
    family membership a household placement must not get. POSITION rows
    never reach here at all: an open post is a bare Vacancy
    (``open_household_position``), not a person.
    """
    row_basis = "" if row.relation == ClaimKinRelation.WARD else row.basis
    node, _vacancy = record_kin(
        house=org,
        name=row.name,
        relation=row.relation,
        gender=row.gender,
        age=row.age,
        is_deceased=row.is_deceased,
        born_into=row.born_into,
        basis=row_basis,
        is_household=row.is_household,
        **kin_kwargs,
    )
    return node


def _materialize_claim_kin(
    *, claim: HouseClaim, org: Organization, sheet: CharacterSheet, marriage_kind: UnionKind | None
) -> Kinsperson:
    """Place claim-authored relatives and definer around the house head."""
    from world.roster.services.kinship import ensure_node_for_sheet  # noqa: PLC0415

    rows = list(claim.kin.select_related("gender", "born_into"))
    by_relation: dict[str, list[HouseClaimKin]] = {}
    for row in rows:
        by_relation.setdefault(row.relation, []).append(row)
    definer = ensure_node_for_sheet(sheet, family=None)
    head_row = next(iter(by_relation.get(ClaimKinRelation.HEAD, ())), None)
    if claim.founder_relation == ClaimKinRelation.HEAD:
        head_node, _vacancy = record_kin(
            house=org, name="", relation=ClaimKinRelation.HEAD, node=definer
        )
    else:
        head_node = _place_claim_row(org=org, row=head_row)
    relatives = _place_claim_relatives(
        org=org, by_relation=by_relation, head_node=head_node, marriage_kind=marriage_kind
    )
    _place_claim_definer(
        claim=claim,
        org=org,
        definer=definer,
        head_node=head_node,
        head_parents=relatives["head_parents"],
        spouse_node=relatives["spouse_node"],
        mother_node=relatives["mother_node"],
        father_node=relatives["father_node"],
        marriage_kind=marriage_kind,
    )
    return head_node


def _place_claim_relatives(*, org, by_relation, head_node, marriage_kind):
    """Place the non-definer relatives attached to a claim's house head."""
    mother_node = father_node = None
    for row in by_relation.get(ClaimKinRelation.MOTHER, ()):
        mother_node = _place_claim_row(org=org, row=row, child=head_node)
    for row in by_relation.get(ClaimKinRelation.FATHER, ()):
        father_node = _place_claim_row(org=org, row=row, child=head_node)
    for row in by_relation.get(ClaimKinRelation.GRANDPARENT, ()):
        _place_claim_row(org=org, row=row, child=mother_node or father_node)
    spouse_node = None
    for row in by_relation.get(ClaimKinRelation.SPOUSE, ()):
        spouse_node = _place_claim_row(
            org=org, row=row, spouse=head_node, marriage_kind=marriage_kind
        )
    head_parents = [p for p in (mother_node, father_node) if p is not None]
    for row in by_relation.get(ClaimKinRelation.SIBLING, ()):
        _place_claim_row(org=org, row=row, parents=head_parents)
    for row in by_relation.get(ClaimKinRelation.CHILD, ()):
        _place_claim_row(
            org=org, row=row, parent=head_node, parents=[spouse_node] if spouse_node else ()
        )
    for row in by_relation.get(ClaimKinRelation.WARD, ()):
        _place_claim_row(org=org, row=row)
    for row in by_relation.get(ClaimKinRelation.POSITION, ()):
        open_household_position(house=org, position=row.name)
    return {
        "mother_node": mother_node,
        "father_node": father_node,
        "spouse_node": spouse_node,
        "head_parents": head_parents,
    }


def _place_claim_definer(  # noqa: PLR0913 — kin context fields
    *,
    claim,
    org,
    definer,
    head_node,
    head_parents,
    spouse_node,
    mother_node,
    father_node,
    marriage_kind,
):
    """Connect and record the definer using the relation chosen in the claim."""
    if claim.founder_relation == ClaimKinRelation.CHILD:
        record_kin(
            house=org,
            name="",
            relation=ClaimKinRelation.CHILD,
            node=definer,
            parent=head_node,
            parents=[spouse_node] if spouse_node else (),
            basis=MembershipBasis.BORN,
        )
    elif claim.founder_relation == ClaimKinRelation.SIBLING:
        record_kin(
            house=org,
            name="",
            relation=ClaimKinRelation.SIBLING,
            node=definer,
            parents=head_parents,
            basis=MembershipBasis.BORN,
        )
    elif claim.founder_relation == ClaimKinRelation.SPOUSE:
        record_kin(
            house=org,
            name="",
            relation=ClaimKinRelation.SPOUSE,
            node=definer,
            spouse=head_node,
            marriage_kind=marriage_kind,
        )
    elif claim.founder_relation in (ClaimKinRelation.MOTHER, ClaimKinRelation.FATHER):
        record_kin(
            house=org,
            name="",
            relation=claim.founder_relation,
            node=definer,
            child=head_node,
            basis=MembershipBasis.BORN,
        )
    elif claim.founder_relation == ClaimKinRelation.GRANDPARENT:
        record_kin(
            house=org,
            name="",
            relation=ClaimKinRelation.GRANDPARENT,
            node=definer,
            child=mother_node or father_node,
            basis=MembershipBasis.BORN,
        )
    elif claim.founder_relation == ClaimKinRelation.WARD:
        record_kin(
            house=org, name="", relation=ClaimKinRelation.WARD, node=definer, is_household=True
        )


def _materialize_claim_land_writing(claim: HouseClaim, grants: list[Title]) -> None:
    """Apply optional names and descriptions to each granted demesne."""
    # Avoid prefetching identity-mapped LandShape rows across claim-land rows.
    land_rows = {row.title_id: row for row in claim.lands.select_related("title")}
    for granted in grants:
        row = land_rows.get(granted.pk)
        if row is None:
            continue
        _write_claim_land(row, granted)


def _write_claim_land(row: HouseClaimLand, granted: Title) -> None:
    """Write one granted land's description and features."""
    if row.land_name and not granted.name:
        name_rung(granted, row.land_name)
    shape_names = [shape.name for shape in row.land_shapes.all()]
    domain = chain_land_domain(granted)
    own_area = rung_area_for_title(granted)
    if own_area.level > AreaLevel.COUNTY:
        # A granted duchy has no Domain of its own (#5069): its prose lives on its
        # Area, as the layout's and the title page's do; its hall and land shapes,
        # which need ground, go to the county of its chain, where the duke sits.
        if row.description:
            own_area.description = row.description
            own_area.save(update_fields=["description"])
        if domain is not None and (row.hall_name or shape_names):
            describe_demesne(
                domain=domain,
                description=domain.description,
                hall_name=row.hall_name,
                land_shape_names=shape_names,
            )
        return
    if domain is not None and (row.description or row.hall_name or shape_names):
        describe_demesne(
            domain=domain,
            description=row.description,
            hall_name=row.hall_name,
            land_shape_names=shape_names,
        )


def _apply_claim_domain_setup(
    claim: HouseClaim, template: HouseTemplate, seat_domain: Domain
) -> None:
    """Apply the definer's standing choice and template holdings to the seat."""
    if claim.draft_id is not None:
        from world.character_creation.questionnaire import picked_family_standing  # noqa: PLC0415

        standing = picked_family_standing(claim.draft)
        if standing is not None:
            seat_domain.prosperity = standing
            seat_domain.save(update_fields=["prosperity"])
    for kind in template.holdings.all():
        add_holding(domain=seat_domain, kind=kind, unsited=True)


def _seat_claim_lands(
    *, claim: HouseClaim, top: Title, org: Organization, template: HouseTemplate
) -> None:
    """Seat the claimed title grants and materialize their written lands."""
    if top.seat_domain_id is not None:
        from world.character_creation.holds import held_by_others  # noqa: PLC0415

        # A barony another live application picked itself stays with it (#6162).
        grants = claim_grants(top, withheld=held_by_others(claim.draft).direct_title_ids)
        own_chain_pks = {t.pk for t in _require_chain_top(top)}
        for granted in grants:
            # ``assign_holder`` wants chain tops only: the claimed chain is
            # seated once as a whole (via ``top``); each loose barony extra
            # is its own one-title chain top and gets its own call.
            if granted.pk == top.pk or granted.pk not in own_chain_pks:
                assign_holder(granted, org)
        _materialize_claim_land_writing(claim, grants)
        # Re-fetch rather than trust ``top.seat_domain``'s cached FK
        # reference: ``assign_holder`` above mutated the row through its own
        # ``_require_chain_top``-fetched instance, a DIFFERENT Python object
        # than ``top`` even at the same pk (idmapper corollary — see
        # ``reference_idmapper_rollback_staleness.md``), so ``top``'s own
        # cached ``seat_domain`` attribute never picked up the write.
        seat_domain = Domain.objects.get(pk=top.seat_domain_id)
        _apply_claim_domain_setup(claim, template, seat_domain)


def validate_claim_can_be_built(claim: HouseClaim) -> UnionKind | None:
    """Refuse a claim whose build would fail part way; return the marriage kind it uses.

    Reads only, so ``materialize_house_claim`` and character creation's finalize both ask
    before their first write (#5773): a head of house for a definer who is not one, the
    marriage vocabulary for a spouse, and a free name for every land the definer named.
    """
    if (
        claim.founder_relation != ClaimKinRelation.HEAD
        and not claim.kin.filter(relation=ClaimKinRelation.HEAD).exists()
    ):
        msg = f"claim {claim.pk} has no head-of-house row for a non-head definer"
        raise HousesServiceError(msg, user_message="The house needs a head of house.")
    marriage_kind = UnionKind.objects.filter(name=MARRIAGE_KIND_NAME).first()
    needs_marriage = (
        claim.founder_relation == ClaimKinRelation.SPOUSE
        or claim.kin.filter(relation=ClaimKinRelation.SPOUSE).exists()
    )
    if needs_marriage and marriage_kind is None:
        msg = f"claim {claim.pk} places a spouse with no marriage UnionKind"
        raise HousesServiceError(msg, user_message="Staff have not set up marriage yet.")
    named: set[str] = set()
    for land in claim.lands.select_related("title"):
        if land.land_name and not land.title.name:
            _refuse_taken_land_name(land.land_name, already_named=named)
    return marriage_kind


@transaction.atomic
def materialize_house_claim(claim: HouseClaim, *, sheet: CharacterSheet) -> Organization:
    """Build the full package at CG finalization (approved claims only).

    Family + org (+rank ladder) + fealty to the template's liege + the whole
    claimed seat chain (plus any loose baronies it swallows, #3983 Plan B)
    seated on the house + the definer-written kin tree placed relative to
    the head of house + the definer's own node placed by
    ``claim.founder_relation`` + the template's holdings on the seat domain
    + a kin slot pool for the new family + an optional estate + the house
    channel.

    ``claim.founder_is_heir`` stays a claim fact only: ``Title`` has no heir
    field of its own (``SuccessionLaw.chosen_heir`` is a different,
    law-level concept), so nothing here writes it anywhere (#3983 Plan B
    ruling).
    """
    if claim.status != HouseClaimStatus.APPROVED:
        msg = f"claim {claim.pk} is not approved"
        raise HousesServiceError(msg, user_message="That house is not approved.")
    # Validated here, before the first mutation below: a raise found only
    # mid-function would leave already-mutated, identity-mapped instances
    # (org/sheet/top) poisoned in the cache if the transaction rolls back
    # (IDMAPPER_MUTATE_ORDER; ADR-0008's addendum).
    marriage_kind = validate_claim_can_be_built(claim)
    template = claim.template
    top = claim.title
    # The liege the new house swears to is the holder of the nearest HELD
    # rung above the claimed one (#3983's Liege rule): a county claimed
    # under a duchy a player house holds swears to that duke, not to the
    # crown. ``template.liege`` is the fallback only when no ancestor rung
    # is held (or the title is landless). Computed here, before the first
    # write, because ``assign_holder`` below seats this house on the chain
    # and would then answer "itself".
    served_liege = liege_for_title(top) if top.seat_domain_id is not None else None
    family, org = build_family_org(
        template,
        claim.house_name,
        description=claim.backstory,
        facet_picks=_claim_facet_picks(claim),
        patron=claim.patron_being,
        served_house=served_liege,
    )
    org.words = claim.words
    org.colors = claim.colors
    org.sigil_description = claim.sigil_description
    org.mercy_override = claim.mercy
    org.method_override = claim.method
    org.status_override = claim.status_principle
    org.change_override = claim.change
    org.allegiance_override = claim.allegiance
    org.power_override = claim.power
    org.save()
    # The definer's days of remembrance (#4206) go onto the house the way the
    # words and sigil just did: one styling row per claim row, in the order
    # the definer wrote them.
    OrganizationObservance.objects.bulk_create(
        OrganizationObservance(
            organization=org,
            ic_month=row.ic_month,
            ic_day=row.ic_day,
            name=row.name,
            lore=row.lore,
            display_order=row.sort_order,
        )
        for row in claim.observances.all()
    )

    # ``family`` is a forwarding property onto the sheet's true Profile
    # (#1270); a plain save() persists the profile first.
    sheet.family = family
    sheet.save()

    _seat_claim_lands(claim=claim, top=top, org=org, template=template)
    # For a landed title, ``assign_holder`` above already wrote ``house``/
    # ``is_claimable`` to the DB through its own fetched instance; this
    # mirrors it directly onto ``top`` too — the exact object the caller
    # holds (``claim.title``) — for the same idmapper-staleness reason. For
    # a landless title (no seat chain to walk), this is the only write.
    top.house = org
    top.is_claimable = False
    top.save(update_fields=["house", "is_claimable"])

    head_node = _materialize_claim_kin(
        claim=claim, org=org, sheet=sheet, marriage_kind=marriage_kind
    )

    top.holder = head_node
    top.save(update_fields=["holder"])

    if claim.estate_name:
        # Draft-realm first (the definer's own selected origin), sheet-realm
        # only as a fallback when the draft never picked one.
        realm = claim.draft.selected_area.realm if claim.draft.selected_area_id else None
        realm = realm or sheet.origin_realm
        capital = Area.objects.filter(realm=realm, is_capital=True).first() if realm else None
        if capital is not None:
            plan_estate(
                house=org,
                city_area=capital,
                name=claim.estate_name,
                description=claim.estate_description,
                district=claim.estate_district,
            )

    provision_org_channel(org)
    return org


def _set_missing_family_origin(family: Family, origin_realm: Realm | None) -> None:
    """Set the package origin only when this authored family has none."""
    if family.origin_realm_id is None and origin_realm is not None:
        family.origin_realm = origin_realm
        family.save(update_fields=["origin_realm"])


def _template_org_type(template: HouseTemplate) -> OrganizationType:
    """Require the template org type or its existing liege-derived fallback."""
    org_type = template.org_type or (template.liege.org_type if template.liege_id else None)
    if org_type is None:
        msg = f"template {template.pk} has no org_type and no liege to derive one from"
        raise HousesServiceError(msg, user_message="That family template is not ready.")
    return org_type
