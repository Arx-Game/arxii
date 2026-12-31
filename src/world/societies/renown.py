"""Renown system services (#676 Phases A + B).

Phase A: fame tier derivation, persona-fame decay, organization-prestige
decay primitives + cron sweep entry points.

Phase B: renown event firing — bundle authored content (Magnitude / Risk /
PhilosophicalArchetypes / Reach) into a single ``fire_renown_award`` call
that writes prestige_from_deeds, fame_points, legend, and per-society
reputation deltas through the existing infrastructure (LegendEntry +
SocietyReputation + the new Persona fields from Phase A).

Subsequent phases extend this module with: org-inflow + persona-outflow
plumbing (Phase C), source-prestige-recompute helpers for dwellings/items
(Phases D/F).

The cron-driven decay sweep lives in ``world.societies.tasks`` and calls
the per-row decay functions defined here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import logging
from typing import TYPE_CHECKING

from django.db import transaction

from world.mechanics.constants import (
    FAME_GAIN_CATEGORY_NAME,
    FAME_GAIN_TARGET_NAME,
    REPUTATION_GAIN_CATEGORY_NAME,
    REPUTATION_GAIN_ORGANIZATION_TARGET_NAME,
    REPUTATION_GAIN_SOCIETY_TARGET_NAME,
    REPUTATION_GAIN_TARGET_NAME,
    REPUTATION_LOSS_CATEGORY_NAME,
    REPUTATION_LOSS_TARGET_NAME,
)
from world.scenes.models import Persona
from world.societies.constants import (
    FAME_DECAY_FLAT,
    FAME_DECAY_PCT,
    FAME_TIER_MULTIPLIERS,
    FAME_TIER_ORDER,
    FAME_TIER_THRESHOLDS,
    MAGNITUDE_FAME_AWARDS,
    MAGNITUDE_PRESTIGE_AWARDS,
    MAGNITUDE_TO_DEFAULT_REACH,
    ORG_FAME_DECAY_FLAT,
    ORG_FAME_DECAY_PCT,
    ORG_INFLOW_FRACTION,
    ORG_PRESTIGE_DECAY_FLAT,
    ORG_PRESTIGE_DECAY_PCT,
    PRINCIPLE_FIELD_NAMES,
    RANK_OUTFLOW_MULTIPLIERS,
    FameTier,
    RenownReach,
)
from world.societies.models import REPUTATION_MAX, REPUTATION_MIN, Organization

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from world.distinctions.models import CharacterDistinction


# ---------------------------------------------------------------------------
# Fame tier derivation
# ---------------------------------------------------------------------------


def derive_fame_tier(fame_points: int) -> str:
    """Return the highest fame-tier name whose threshold is ≤ ``fame_points``.

    Walks ``FAME_TIER_ORDER`` from highest threshold down; first match wins.
    Returns the bare string value (``FameTier.NORMAL.value`` etc.) so callers
    can assign directly to ``persona.fame_tier`` without wrapping.
    """
    for tier_name in reversed(FAME_TIER_ORDER):
        if fame_points >= FAME_TIER_THRESHOLDS[tier_name]:
            return tier_name
    return FameTier.NORMAL.value


def fame_multiplier_for(fame_tier: str) -> float:
    """Look up the prestige-display multiplier for a fame tier."""
    return FAME_TIER_MULTIPLIERS[fame_tier]


def set_persona_fame(persona: Persona, new_fame_points: int) -> bool:
    """Write a new ``fame_points`` value and recompute ``fame_tier``.

    Returns True iff ``fame_tier`` changed (callers can hook tier-change
    notifications). ``new_fame_points`` is floored at 0 — fame is a
    non-negative buffer; negative buzz is captured via Reputation, not Fame.
    """
    floored = max(0, new_fame_points)
    new_tier = derive_fame_tier(floored)
    tier_changed = new_tier != persona.fame_tier
    persona.fame_points = floored
    persona.fame_tier = new_tier
    persona.save(update_fields=["fame_points", "fame_tier"])
    return tier_changed


# ---------------------------------------------------------------------------
# Fame decay (per-row primitive)
#
# Formula: new = max(0, old - FLAT - PCT * old)
#
# Per IC day cadence (cron interval in tasks.py is 8 real hours, matching
# the canonical 3:1 IC:OOC time ratio). The percentage term dominates at
# high fame; the flat term drains the residue at low fame.
# ---------------------------------------------------------------------------


def fame_gain_for(persona: Persona, amount: int) -> int:
    """Fame ``persona`` gains from ``amount`` after the character's fame lever (#5381).

    The one reader of ``fame_gain`` / ``general`` (Center of Attention is +50: "accumulates
    fame half again faster"), called at each of the four places fame is added. Only a gain
    is scaled, any part of a point dropped and never below 0; an amount of 0 or less comes
    back untouched with no query, so decay and a humble report's loss are never scaled.
    """
    if amount <= 0:
        return amount
    from world.mechanics.levers import lever_total, scale_by_percent  # noqa: PLC0415

    percent = lever_total(persona.character_sheet, FAME_GAIN_CATEGORY_NAME, FAME_GAIN_TARGET_NAME)
    return scale_by_percent(amount, percent, floor=0)


def apply_persona_fame_decay(persona: Persona) -> bool:
    """Apply one tick of fame decay to ``persona``. Returns True iff tier changed.

    No-op for personas at ``fame_points == 0``.
    """
    if persona.fame_points <= 0:
        return False
    decayed = persona.fame_points - FAME_DECAY_FLAT - int(persona.fame_points * FAME_DECAY_PCT)
    return set_persona_fame(persona, decayed)


# ---------------------------------------------------------------------------
# Org accumulated-value decay
#
# accumulated_prestige and accumulated_fame decay each tick. accumulated_legend
# on covenants is permanent — NEVER touched by this function.
# ---------------------------------------------------------------------------


def apply_org_accumulated_decay(org: Organization) -> tuple[int, int]:
    """Apply one tick of decay to org accumulated_prestige + accumulated_fame.

    Returns a tuple of (new_accumulated_prestige, new_accumulated_fame).
    Floors at 0. Does NOT touch ``base_prestige`` (permanent) or
    ``accumulated_legend`` (permanent, covenant-only).
    """
    update_fields: list[str] = []
    new_prestige = org.accumulated_prestige
    if new_prestige > 0:
        new_prestige = max(
            0,
            new_prestige - ORG_PRESTIGE_DECAY_FLAT - int(new_prestige * ORG_PRESTIGE_DECAY_PCT),
        )
        if new_prestige != org.accumulated_prestige:
            org.accumulated_prestige = new_prestige
            update_fields.append("accumulated_prestige")
    new_fame = org.accumulated_fame
    if new_fame > 0:
        new_fame = max(
            0,
            new_fame - ORG_FAME_DECAY_FLAT - int(new_fame * ORG_FAME_DECAY_PCT),
        )
        if new_fame != org.accumulated_fame:
            org.accumulated_fame = new_fame
            update_fields.append("accumulated_fame")
    if update_fields:
        org.save(update_fields=update_fields)
    return new_prestige, new_fame


# ---------------------------------------------------------------------------
# Cron sweep entrypoints (called by world.societies.tasks)
# ---------------------------------------------------------------------------


@transaction.atomic
def decay_all_persona_fame() -> int:
    """Apply fame decay to every persona with positive fame. Returns count touched.

    Single transaction so a mid-sweep failure doesn't half-apply. Iterates
    only personas with ``fame_points > 0`` — avoids the no-op walk for the
    vast majority of personas at default state.
    """
    touched = 0
    for persona in Persona.objects.filter(fame_points__gt=0).iterator():
        apply_persona_fame_decay(persona)
        touched += 1
    logger.info("renown.fame_decay: applied to %d personas", touched)
    return touched


@transaction.atomic
def decay_all_org_accumulated() -> int:
    """Apply accumulated-prestige + accumulated-fame decay to every org with positive accumulation.

    Single transaction. Iterates only orgs with either accumulated value > 0.
    Does NOT touch covenants' accumulated_legend. After decaying each org,
    recomputes ``prestige_from_orgs`` for every member persona whose outflow
    reads this org — the org's accumulated dropping changes everyone's
    rank-weighted readout.
    """
    from django.db.models import Q  # noqa: PLC0415

    touched = 0
    touched_org_ids: list[int] = []
    for org in Organization.objects.filter(
        Q(accumulated_prestige__gt=0) | Q(accumulated_fame__gt=0)
    ).iterator():
        apply_org_accumulated_decay(org)
        touched += 1
        touched_org_ids.append(org.pk)
    if touched_org_ids:
        recompute_members_prestige_from_orgs_for_orgs(touched_org_ids)
    logger.info("renown.org_accumulated_decay: applied to %d organizations", touched)
    return touched


# ---------------------------------------------------------------------------
# Phase B — renown event firing
#
# ``fire_renown_award`` bundles authored content (Magnitude / Risk /
# PhilosophicalArchetypes / Reach) into a single call that writes through
# every renown axis at once. Idempotency is NOT promised — each call
# applies its deltas once. Callers (mission terminal emission, ad-hoc
# staff actions) own deduplication.
#
# The function is split into small private helpers for testability; the
# public ``fire_renown_award`` orchestrates them.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RenownAwardResult:
    """Structured outcome of ``fire_renown_award`` — useful for tests + UI feedback.

    All deltas reflect what was actually applied (zeros where a scale was
    blank or had no effect).
    """

    persona_id: int
    fame_awarded: int = 0
    prestige_awarded: int = 0
    legend_awarded: int = 0
    fame_tier_changed: bool = False
    legend_entry_id: int | None = None
    aware_society_ids: tuple[int, ...] = field(default_factory=tuple)
    reputation_deltas: dict[int, int] = field(default_factory=dict)
    # Phase C: org accumulated inflow + covenant-legend body-flow.
    org_inflow_org_ids: tuple[int, ...] = field(default_factory=tuple)
    covenant_legend_inflow_org_ids: tuple[int, ...] = field(default_factory=tuple)
    # #4473: what each organization the award named moved by, keyed by organization pk.
    named_organization_deltas: dict[int, int] = field(default_factory=dict)


def _bump_prestige_from_deeds(persona: Persona, delta: int) -> None:
    """Add ``delta`` to ``prestige_from_deeds`` + recompute the total denorm."""
    persona.prestige_from_deeds += delta
    persona.total_prestige = (
        persona.prestige_from_dwellings
        + persona.prestige_from_items
        + persona.prestige_from_orgs
        + persona.prestige_from_deeds
        + persona.prestige_from_fashion
    )
    persona.save(update_fields=["prestige_from_deeds", "total_prestige"])


def award_deed_prestige(persona: Persona, amount: int) -> None:
    """Award a flat ``amount`` of deed-prestige to a persona — the public bump seam (#1522).

    For non-magnitude prestige grants (e.g. an achievement reward) that bump the number without the
    full deed/legend/spread machinery of ``fire_renown_award``.
    """
    if amount:
        _bump_prestige_from_deeds(persona, amount)


def apply_starting_prestige(char_dist: CharacterDistinction) -> int:
    """Start a new character with a card's flat prestige (#4852, slice 6 of #4813).

    Called once per picked distinction by character creation's finalize
    (``_create_distinction_modifiers_bulk``), beside the inheritance. Deliberately not a
    ``reconcile_*``: a starting prestige is paid exactly once, so this never runs from a
    path that can repeat. Goes through ``award_deed_prestige``, the public bump seam, so no
    Legend row and no deed come of it (decision 6 of #4813); a negative amount is valid
    (decision 3). Returns the amount applied, 0 when the distinction carries no
    ``DistinctionPrestigeGrant``.
    """
    grant = char_dist.distinction.prestige_grant_or_none
    if grant is None:
        return 0
    award_deed_prestige(char_dist.character.primary_persona, grant.amount)
    return grant.amount


def _resolve_home_realm(origin_area):
    """Walk an Area's parent chain to find the first non-null ``realm`` FK.

    Returns the Realm instance or None if origin_area is None or no realm
    is set anywhere up the chain.
    """
    area = origin_area
    while area is not None:
        if area.realm is not None:
            return area.realm
        area = area.parent
    return None


def _resolve_aware_realms(home_realm: object | None, reach: str) -> list:
    """Resolve the list of Realms that become aware of an event.

    Binary aware-or-not per the spec — no attenuation. LOCAL and REGIONAL
    are home realm only; CONTINENTAL walks the area hierarchy to find
    Realms with territory on the same continent; WORLD is every Realm.
    """
    from world.areas.constants import AreaLevel  # noqa: PLC0415
    from world.areas.models import Area  # noqa: PLC0415
    from world.realms.models import Realm  # noqa: PLC0415

    if reach == RenownReach.WORLD.value:
        return list(Realm.objects.all())
    if home_realm is None:
        # No origin → no propagation possible for the non-WORLD cases.
        return []
    if reach in (RenownReach.LOCAL.value, RenownReach.REGIONAL.value):
        return [home_realm]
    if reach == RenownReach.CONTINENTAL.value:
        # CONTINENTAL = every Realm with territory under the home Realm's
        # CONTINENT-level Areas. Uses the AreaClosure materialized view
        # (transitive ancestor-descendant pairs) for a single-query
        # descendant scan rather than per-node BFS.
        from world.areas.models import AreaClosure  # noqa: PLC0415

        continent_ids = list(
            Area.objects.filter(realm=home_realm, level=AreaLevel.CONTINENT).values_list(
                "pk", flat=True
            )
        )
        if not continent_ids:
            logger.warning(
                "renown.continental_reach: home Realm %s has no CONTINENT-level "
                "Areas — falling back to LOCAL awareness. Author at least one "
                "Continent area on this Realm.",
                home_realm.pk if home_realm else None,
            )
            return [home_realm]
        realm_ids = set(
            AreaClosure.objects.filter(ancestor_id__in=continent_ids)
            .exclude(descendant__realm__isnull=True)
            .values_list("descendant__realm_id", flat=True)
            .distinct()
        )
        return list(Realm.objects.filter(pk__in=realm_ids))
    msg = f"unknown reach: {reach!r}"
    raise ValueError(msg)


def _archetype_dot_product(archetypes: Sequence, society: object) -> int:
    """Compute the principle dot product between an archetype vector + society.

    Walks the six PRINCIPLE_FIELD_NAMES; for each axis, multiplies the
    summed archetype delta by the society's principle value and accumulates.
    Returns the signed integer reputation delta.
    """
    delta = 0
    for principle in PRINCIPLE_FIELD_NAMES:
        archetype_axis_sum = sum(
            # Suppression justified: dynamic principle-axis field name; no default, loud.
            getattr(arch, f"{principle}_delta")  # noqa: GETATTR_LITERAL
            for arch in archetypes
        )
        # Suppression justified: dynamic principle-axis field name; no default, loud.
        society_value = getattr(society, principle)  # noqa: GETATTR_LITERAL
        delta += archetype_axis_sum * society_value
    return delta


def fire_renown_award(  # noqa: PLR0913
    *,
    persona: Persona,
    magnitude: str | None = None,
    risk: str | None = None,
    archetypes: Sequence = (),
    origin_area: object | None = None,
    reach: str | None = None,
    society_overrides: dict | None = None,
    title: str = "Renown deed",
    settled_risk: str | None = None,
    station: int = 0,
    structurally_perilous: bool = False,
    scope: str | None = None,
    named_reactions: Sequence = (),
    mission_deed: object | None = None,
) -> RenownAwardResult:
    """Thin wrapper around :func:`_apply_renown_award` that fires the
    #743 narrative notification post-commit.

    The renown writes are atomic (inner ``_apply_renown_award``); the
    notification is best-effort and runs outside the transaction so a
    notify failure can't roll back the deed. Notification exceptions are
    logged + swallowed — the chat line is a UX nicety, the deed is the
    source of truth.
    """
    result = _apply_renown_award(
        persona=persona,
        magnitude=magnitude,
        risk=risk,
        archetypes=archetypes,
        origin_area=origin_area,
        reach=reach,
        society_overrides=society_overrides,
        title=title,
        settled_risk=settled_risk,
        station=station,
        structurally_perilous=structurally_perilous,
        scope=scope,
        named_reactions=named_reactions,
        mission_deed=mission_deed,
    )
    try:
        from world.societies.notifications import notify_renown_event  # noqa: PLC0415

        notify_renown_event(
            persona,
            result,
            magnitude=magnitude,
            risk=risk,
            title=title,
        )
    except Exception:
        logger.exception("renown.notify failed for persona %s", persona.pk)
    return result


@dataclass(frozen=True)
class _AwardInputs:
    """Normalized inputs for one ``_apply_renown_award`` call.

    Bundles the persona + the raw deltas resolved from
    magnitude/risk/reach lookups so the per-axis helpers don't each
    re-derive them.
    """

    persona: Persona
    fame_awarded: int
    prestige_awarded: int
    archetype_list: list
    aware_realm_ids: tuple[int, ...]
    overrides: dict
    title: str
    station: int = 0
    named_reactions: tuple = ()
    mission_deed: object | None = None
    #: What the Legend part needs (#4599): the authored declaration (a ceiling), the settled
    #: personal risk, what a crossing is, and the mission's scope.
    declared_risk: str | None = None
    settled_risk: str | None = None
    structurally_perilous: bool = False
    scope: str | None = None


def _magnitude_awards(magnitude: str | None) -> tuple[int, int]:
    """Authored ``(fame, prestige)`` for a magnitude tier, else the constants.

    ``RenownMagnitudeAward`` is the staff-editable table (#3463); the
    ``MAGNITUDE_*_AWARDS`` dicts are the default for a tier nobody has authored
    a row for yet, so an empty table behaves exactly as it did before rather
    than paying nothing.

    Returns both axes from one row read — they are always wanted together, and
    splitting them cost a duplicate query for the same row.
    """
    if not magnitude:
        return 0, 0
    from world.societies.models import RenownMagnitudeAward  # noqa: PLC0415

    row = RenownMagnitudeAward.objects.filter(magnitude=magnitude).first()
    if row is not None:
        return int(row.fame_award), int(row.prestige_award)
    return (
        MAGNITUDE_FAME_AWARDS.get(magnitude, 0),
        MAGNITUDE_PRESTIGE_AWARDS.get(magnitude, 0),
    )


def _resolve_award_inputs(  # noqa: PLR0913
    *,
    persona: Persona,
    magnitude: str | None,
    risk: str | None,
    archetypes: Sequence,
    origin_area: object | None,
    reach: str | None,
    society_overrides: dict | None,
    title: str,
    settled_risk: str | None = None,
    station: int = 0,
    structurally_perilous: bool = False,
    scope: str | None = None,
    named_reactions: Sequence = (),
    mission_deed: object | None = None,
) -> _AwardInputs:
    """Compute the normalized inputs once so the apply-phase helpers stay focused."""
    fame_awarded, prestige_awarded = _magnitude_awards(magnitude)
    effective_reach = (
        reach
        or (MAGNITUDE_TO_DEFAULT_REACH.get(magnitude) if magnitude else None)
        or RenownReach.LOCAL.value
    )
    aware_realms = _resolve_aware_realms(_resolve_home_realm(origin_area), effective_reach)
    return _AwardInputs(
        persona=persona,
        fame_awarded=fame_awarded,
        prestige_awarded=prestige_awarded,
        declared_risk=risk,
        settled_risk=settled_risk,
        structurally_perilous=structurally_perilous,
        scope=scope,
        station=station,
        archetype_list=list(archetypes),
        aware_realm_ids=tuple(r.pk for r in aware_realms),
        overrides=society_overrides or {},
        title=title,
        named_reactions=tuple(named_reactions),
        mission_deed=mission_deed,
    )


def _apply_magnitude_writes(inputs: _AwardInputs) -> bool:
    """Apply fame + prestige_from_deeds writes. Returns whether the fame tier changed.

    The persona's own fame takes the character's fame lever (#5381, ``fame_gain_for``).
    ``inputs.fame_awarded`` stays the deed's own amount: it is what the award reports and
    what the persona's organizations take their share of.
    """
    fame_tier_changed = False
    if inputs.fame_awarded > 0:
        fame_tier_changed = set_persona_fame(
            inputs.persona,
            inputs.persona.fame_points + fame_gain_for(inputs.persona, inputs.fame_awarded),
        )
    if inputs.prestige_awarded != 0:
        _bump_prestige_from_deeds(inputs.persona, inputs.prestige_awarded)
    return fame_tier_changed


def _apply_archetype_reputation(inputs: _AwardInputs) -> tuple[list[int], dict[int, int]]:
    """Apply per-society reputation deltas. Returns ``(aware_society_ids, reputation_deltas)``.

    No-op for personas that can't hold reputation (TEMPORARY) or for
    award bundles without archetypes.
    """
    if not inputs.archetype_list or not inputs.persona.is_established_or_primary:
        return [], {}
    from world.societies.models import Society  # noqa: PLC0415

    aware_societies = list(Society.objects.filter(realm__in=inputs.aware_realm_ids))
    aware_society_ids = [s.pk for s in aware_societies]
    reputation_deltas: dict[int, int] = {}
    levers = ReputationLevers(inputs.persona, REPUTATION_GAIN_SOCIETY_TARGET_NAME)
    for society in aware_societies:
        rep_delta = (
            inputs.overrides[society]
            if society in inputs.overrides
            else _archetype_dot_product(inputs.archetype_list, society)
        )
        # #4394, #5381: scaled here, gain or loss, so the deed records what each society
        # actually moved by.
        rep_delta = levers.scale(rep_delta)
        if rep_delta == 0:
            continue
        bump_society_reputation(inputs.persona, society, rep_delta, scale_gain=False)
        reputation_deltas[society.pk] = rep_delta
    return aware_society_ids, reputation_deltas


def _apply_named_organization_reputation(inputs: _AwardInputs) -> dict[int, int]:
    """Apply the organizations this award names (#4473): ``{organization pk: change}``.

    A mission award has no scene, so it never goes through the reach check: a named
    organization reacts at once unless the author marked the harmed row "only if exposed",
    which records it as a victim on a secret about the award holder. The deed record is
    stored either way. No-op for an award that names no organization.
    """
    if not inputs.named_reactions:
        return {}
    from world.societies.named_organizations import (  # noqa: PLC0415
        react_to_named_organizations,
        record_deed_organizations,
    )

    record_deed_organizations(inputs.named_reactions, mission_deed=inputs.mission_deed)
    return react_to_named_organizations(
        persona=inputs.persona,
        reactions=inputs.named_reactions,
        archetypes=inputs.archetype_list,
        title=inputs.title,
        mission_deed=inputs.mission_deed,
    )


def _settle_legend_entry(
    inputs: _AwardInputs, aware_society_ids: list[int]
) -> tuple[int | None, int]:
    """Settle the award's Legend through the one seam. Returns ``(entry pk or None, value)``.

    The seam prices it (#4599): the persona's own settled danger, the mission's scope held in
    full, and the stage: a crossing for an Audere Majora, a mission end otherwise. The authored
    ``risk`` on the config is a ceiling on danger. No settled context means no priced proof of
    peril, so it pays nothing; fame, prestige and reputation are untouched by this, as a royal
    wedding is still fame-worthy and still mints no legend (``RenownRisk``'s docstring).

    The persona's level and the threat's level reach the seam as the station the caller
    already worked out: ``station = min(level, threat level)``, so a participant at that level
    against that target stamps the same station.
    """
    from world.societies.constants import (  # noqa: PLC0415
        CROSSING_MIN_RISK,
        ImpactTier,
        LegendStage,
        StakeSeverity,
        higher_risk,
    )
    from world.societies.legend_settlement import (  # noqa: PLC0415
        ClaimUnit,
        HeldStake,
        LegendClaim,
        SettlementParticipant,
        settle_legend_for,
    )
    from world.societies.models import LegendSourceType  # noqa: PLC0415
    from world.stories.services.legend_settlement import authored_risk_awards  # noqa: PLC0415

    if inputs.station <= 0:
        return None, 0
    if inputs.structurally_perilous:
        # The declaration is trusted (peril is intrinsic) and floored, so an authored None
        # cannot silently produce a crossing worth nothing.
        risk = higher_risk(inputs.declared_risk or "none", CROSSING_MIN_RISK)
        stage, ceiling, stakes = LegendStage.CROSSING.value, None, None
    else:
        if not inputs.settled_risk or not inputs.declared_risk:
            return None, 0
        risk = inputs.settled_risk
        stage, ceiling = LegendStage.MISSION_END.value, inputs.declared_risk
        stakes = [
            HeldStake(scope=inputs.scope or ImpactTier.LOCAL.value, severity=StakeSeverity.REMOVAL)
        ]
    source_type, _ = LegendSourceType.objects.get_or_create(
        name="Renown", defaults={"description": "Deeds earned through renown awards."}
    )
    report = settle_legend_for(
        LegendClaim(
            stage=stage,
            participants=[
                SettlementParticipant(
                    persona=inputs.persona, level=inputs.station, personal_risk=risk
                )
            ],
            units=[ClaimUnit(effective_risk=risk, target_level=inputs.station, stakes=stakes)],
            risk_awards=authored_risk_awards(),
            risk_ceiling=ceiling,
            source_type=source_type,
            title=inputs.title,
            # Whoever settled the danger left it empty for a deed of a non-lethal story.
            is_non_lethal=None if inputs.structurally_perilous else False,
            archetypes=inputs.archetype_list or None,
        )
    )
    if not report.entries:
        return None, 0
    entry = report.entries[0]
    if aware_society_ids:
        entry.societies_aware.set(aware_society_ids)
    return entry.pk, entry.base_value


def _apply_org_flows(
    inputs: _AwardInputs, legend_value: int
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Route a deed's deltas into the persona's orgs.

    Returns ``(org_inflow_org_ids, covenant_legend_inflow_org_ids)``.
    PRIMARY/ESTABLISHED personas take the standard flat-fraction inflow
    path; TEMPORARY personas with a positive legend award route via the
    body-covenant path instead.
    """
    if inputs.persona.is_established_or_primary:
        return (
            apply_org_inflow_for_persona_deed(
                inputs.persona,
                prestige_delta=inputs.prestige_awarded,
                fame_delta=inputs.fame_awarded,
                legend_delta=legend_value,
            ),
            (),
        )
    if legend_value > 0:
        return (), apply_body_covenant_legend_inflow(inputs.persona, legend_delta=legend_value)
    return (), ()


@transaction.atomic
def _apply_renown_award(  # noqa: PLR0913
    *,
    persona: Persona,
    magnitude: str | None = None,
    risk: str | None = None,
    archetypes: Sequence = (),
    origin_area: object | None = None,
    reach: str | None = None,
    society_overrides: dict | None = None,
    title: str = "Renown deed",
    settled_risk: str | None = None,
    station: int = 0,
    structurally_perilous: bool = False,
    scope: str | None = None,
    named_reactions: Sequence = (),
    mission_deed: object | None = None,
) -> RenownAwardResult:
    """Apply a Renown award bundle to ``persona``. Writes across every axis.

    Composition (#676's three independent scales, preserved): ``magnitude`` →
    fame + prestige_from_deeds; ``risk`` → legend; ``archetypes`` →
    per-society reputation via dot product against principles; ``reach``
    defaults from magnitude; ``society_overrides`` overrides computed
    per-society deltas. TEMPORARY personas skip reputation writes.

    **``risk`` is a declared wager, not a payout (#3463, ADR-0249).** It is
    the author's ceiling on how legendary this event *type* can be. What
    actually pays is ``settled_risk`` — the level-priced effective risk from a
    real stakes contract — capped by the declaration. A caller with no staked
    context behind it (a dramatic moment, a propaganda campaign) passes
    neither, and its legend component prices to zero while fame, prestige and
    reputation fire exactly as before. That is the safe-grind hole closed:
    previously an author setting ``risk=EXTREME`` on any config paid 1500 to
    anyone, at any level, with nothing at stake.

    Orchestration only — each phase lives in its own ``_apply_*`` /
    ``_create_*`` helper. Whole call runs in a single transaction.
    """
    inputs = _resolve_award_inputs(
        persona=persona,
        magnitude=magnitude,
        risk=risk,
        archetypes=archetypes,
        origin_area=origin_area,
        reach=reach,
        society_overrides=society_overrides,
        title=title,
        settled_risk=settled_risk,
        station=station,
        structurally_perilous=structurally_perilous,
        scope=scope,
        named_reactions=named_reactions,
        mission_deed=mission_deed,
    )
    fame_tier_changed = _apply_magnitude_writes(inputs)
    aware_society_ids, reputation_deltas = _apply_archetype_reputation(inputs)
    named_organization_deltas = _apply_named_organization_reputation(inputs)
    legend_entry_id, legend_value = _settle_legend_entry(inputs, aware_society_ids)
    org_inflow_org_ids, covenant_legend_inflow_org_ids = _apply_org_flows(inputs, legend_value)
    return RenownAwardResult(
        persona_id=persona.pk,
        fame_awarded=inputs.fame_awarded,
        prestige_awarded=inputs.prestige_awarded,
        legend_awarded=legend_value,
        fame_tier_changed=fame_tier_changed,
        legend_entry_id=legend_entry_id,
        aware_society_ids=tuple(aware_society_ids),
        reputation_deltas=reputation_deltas,
        org_inflow_org_ids=org_inflow_org_ids,
        covenant_legend_inflow_org_ids=covenant_legend_inflow_org_ids,
        named_organization_deltas=named_organization_deltas,
    )


def reputation_gain_percent(persona: Persona, leg_target_name: str) -> int:
    """The character's reputation-gain lever for one leg, in percentage points (#4394).

    The one reader of the ``reputation_gain`` category. The general target and the leg's
    own target add: a Renowned row may say ``+25 reputation_gain`` and a Kin by Choice row
    ``-10 reputation_gain_organization``. Read once per award and applied per society with
    ``scale_reputation_gain``, so a deed seen by many societies costs one lever read.
    """
    from world.mechanics.levers import lever_total  # noqa: PLC0415

    sheet = persona.character_sheet
    percent = lever_total(sheet, REPUTATION_GAIN_CATEGORY_NAME, REPUTATION_GAIN_TARGET_NAME)
    return percent + lever_total(sheet, REPUTATION_GAIN_CATEGORY_NAME, leg_target_name)


def scale_reputation_gain(delta: int, percent: int) -> int:
    """A reputation ``delta`` after the lever: a gain is scaled, a loss never is (#4394).

    A sting is not a gain. Legend is not touched (ADR-0249).
    """
    if delta <= 0:
        return delta
    from world.mechanics.levers import scale_by_percent  # noqa: PLC0415

    return scale_by_percent(delta, percent, floor=0)


def reputation_loss_percent(persona: Persona) -> int:
    """The character's reputation-loss lever, in percentage points (#5381).

    The one reader of ``reputation_loss`` / ``general``. Shameless is +100: "Every loss of
    renown the character takes is twice as big". One target covers societies and
    organizations alike.
    """
    from world.mechanics.levers import lever_total  # noqa: PLC0415

    return lever_total(
        persona.character_sheet, REPUTATION_LOSS_CATEGORY_NAME, REPUTATION_LOSS_TARGET_NAME
    )


def scale_reputation_loss(delta: int, percent: int) -> int:
    """A reputation ``delta`` after the loss lever: a loss is scaled, a gain never is (#5381).

    The size of the loss grows or shrinks by ``percent`` with any part of a point dropped:
    -3 at +100 is -6 and -3 at +50 is -4. At -100 or lower nothing is lost; a loss never
    becomes a gain. A lever of 0 returns ``delta`` untouched.
    """
    if delta >= 0:
        return delta
    from world.mechanics.levers import scale_by_percent  # noqa: PLC0415

    return -scale_by_percent(-delta, percent, floor=0)


class ReputationLevers:
    """One persona's reputation levers for a run of changes on one leg (#4394, #5381).

    An award loop makes one of these and passes every change through ``scale`` before it
    writes, so the deed records what each society actually moved by, and then writes with
    ``scale_gain=False`` so the change is not scaled a second time. The gain percent is
    read when this is made, as the loops always read it; the loss percent is read only
    when the first loss arrives, so an award with no loss costs what it cost.
    """

    def __init__(self, persona: Persona, leg_target_name: str) -> None:
        self._persona = persona
        self._gain_percent = reputation_gain_percent(persona, leg_target_name)
        self._loss_percent: int | None = None

    def scale(self, delta: int) -> int:
        """``delta`` after the lever for its sign: the gain lever or the loss lever."""
        if delta > 0:
            return scale_reputation_gain(delta, self._gain_percent)
        if delta < 0:
            if self._loss_percent is None:
                self._loss_percent = reputation_loss_percent(self._persona)
            return scale_reputation_loss(delta, self._loss_percent)
        return 0


def _reputation_change_for(persona: Persona, delta: int, leg_target_name: str) -> int:
    """One raw reputation change after the lever for its sign, read for this one write.

    The two chokepoints every regard write goes through (``bump_society_reputation`` and
    ``bump_organization_reputation``: a stakes resolution, a reported crime, a standing
    declaration) call it for a change nobody has scaled yet: a gain takes the gain lever
    (#4394) and a loss the loss lever (#5381). A caller whose change is already scaled
    (the award loops, through ``ReputationLevers``), is derived from a scaled change (a
    ripple) or is never scaled at all (a staff edit, a creation seed) passes
    ``scale_gain=False`` and never reaches this.
    """
    if delta < 0:
        return scale_reputation_loss(delta, reputation_loss_percent(persona))
    if delta == 0:
        return 0
    return scale_reputation_gain(delta, reputation_gain_percent(persona, leg_target_name))


def bump_society_reputation(
    persona: Persona, society, delta: int, *, scale_gain: bool = True
) -> int | None:
    """Apply a clamped reputation delta to (persona, society) (#1760, #1765).

    The relational/targeted channel for Society, symmetric with
    bump_organization_reputation for Organization — a direct hit independent
    of the society's principles (unlike apply_archetype_society_reputation,
    which dot-products an archetype vector against principles). No-op for
    non-established personas (a TEMPORARY mask holds heat but never
    reputation) or a zero delta; otherwise returns the new clamped value.
    With ``scale_gain`` (the default) ``delta`` is a raw change from play: a gain takes
    the character's gain lever (#4394) and a loss their loss lever (#5381), once. Pass
    ``scale_gain=False`` for a change already scaled or never to be scaled.
    Callers: stakes' FACTION-subject resolution writer (#1760) and the
    criminal-consequence layer, where a reported crime stings the enforcing
    society's regard (#1765). Re-evaluates the character's open beats after a
    non-zero write, so a FACTION_STANDING_AT_LEAST beat can flip in the same
    request (#3570).
    """
    if delta == 0 or not persona.is_established_or_primary:
        return None
    if scale_gain:
        delta = _reputation_change_for(persona, delta, REPUTATION_GAIN_SOCIETY_TARGET_NAME)
    if delta == 0:
        return None
    from world.societies.models import SocietyReputation  # noqa: PLC0415

    reputation, _ = SocietyReputation.objects.get_or_create(
        persona=persona, society=society, defaults={"value": 0}
    )
    reputation.value = max(REPUTATION_MIN, min(REPUTATION_MAX, reputation.value + delta))
    reputation.save(update_fields=["value"])

    from world.stories.services.reactivity import on_character_state_changed  # noqa: PLC0415

    on_character_state_changed(persona.character_sheet)

    return reputation.value


def compute_archetype_society_delta(archetypes: Sequence, society: object) -> int:
    """The pure diffuse-channel delta for one society — no write (#1825).

    Public compute seam for compensating reversals (refute/nullification), so they can
    re-derive exactly what ``apply_archetype_society_reputation`` applied and bump the
    negation, without reaching into the private dot product.
    """
    return _archetype_dot_product(list(archetypes), society)


def apply_archetype_society_reputation(persona: Persona, societies, archetypes) -> dict[int, int]:
    """Apply archetype reputation deltas to a set of societies (#1429).

    Public seam reused by the secret reveal→reputation bridge: for each society the delta is the
    archetype vector dot-producted against that society's principles (so the *same* fact reads
    positive to one society and negative to another). Zero deltas are skipped. Only
    established/primary personas accrue reputation. Returns ``{society_pk: delta}``.
    """
    archetype_list = list(archetypes)
    if not archetype_list or not persona.is_established_or_primary:
        return {}
    applied: dict[int, int] = {}
    levers = ReputationLevers(persona, REPUTATION_GAIN_SOCIETY_TARGET_NAME)
    for society in societies:
        delta = levers.scale(_archetype_dot_product(archetype_list, society))
        if delta == 0:
            continue
        bump_society_reputation(persona, society, delta, scale_gain=False)
        applied[society.pk] = delta
    return applied


def bump_organization_reputation(  # noqa: PLR0913 - keyword-only; each is a distinct citation
    persona: Persona,
    organization,
    delta: int,
    *,
    cause: str,
    scale_gain: bool = True,
    legend_entry=None,
    mission_deed=None,
    secret=None,
    stake_resolution=None,
    standing_declaration=None,
    source_event=None,
) -> int | None:
    """Apply a clamped reputation delta to (persona, organization) (#1429, #4448).

    The one writer of ``OrganizationReputation`` from play and from staff edits: a direct hit
    to a specific organization (e.g. the victim of a crime), **independent of that org's
    philosophy**. No-op for non-established personas or a zero delta; otherwise returns the new
    clamped value. With ``scale_gain`` (the default) ``delta`` is a raw change from play: a
    gain takes the character's gain lever (#4394) and a loss their loss lever (#5381), once.
    ``scale_gain=False`` is for a change already scaled (an award loop), derived from one (a
    ripple) or never scaled (a staff edit, a character-creation seed).

    Every change is recorded: in the same transaction an ``OrganizationReputationEvent`` stores
    the ``cause``, the amount actually applied (after the lever and the clamp), the tier before
    and after, and the citation the cause requires (``clean()`` enforces which). No event is
    written when the clamp leaves the value where it was. A tier change on a player-run
    persona sends the player a RENOWN message. Re-evaluates the character's open beats after
    a non-zero write, so a FACTION_STANDING_AT_LEAST beat can flip in the same request (#3570).
    """
    if delta == 0 or not persona.is_established_or_primary:
        return None
    if scale_gain:
        delta = _reputation_change_for(persona, delta, REPUTATION_GAIN_ORGANIZATION_TARGET_NAME)
    if delta == 0:
        return None
    from world.societies.models import (  # noqa: PLC0415
        OrganizationReputation,
        OrganizationReputationEvent,
    )

    with transaction.atomic():
        reputation, _ = OrganizationReputation.objects.get_or_create(
            persona=persona, organization=organization, defaults={"value": 0}
        )
        old_value = reputation.value
        tier_before = reputation.get_tier()
        reputation.value = max(REPUTATION_MIN, min(REPUTATION_MAX, old_value + delta))
        reputation.save(update_fields=["value"])
        event = None
        if reputation.value != old_value:
            event = OrganizationReputationEvent(
                reputation=reputation,
                cause=cause,
                amount=reputation.value - old_value,
                value_before=old_value,
                value_after=reputation.value,
                tier_before=tier_before.value,
                tier_after=reputation.get_tier().value,
                legend_entry=legend_entry,
                mission_deed=mission_deed,
                secret=secret,
                stake_resolution=stake_resolution,
                standing_declaration=standing_declaration,
                source_event=source_event,
            )
            event.full_clean()
            event.save()
            # One transaction with the change it follows: a ripple that fails leaves neither.
            _ripple_to_related_organizations(persona, event)

    if event is not None and event.tier_before != event.tier_after:
        from world.societies.notifications import notify_reputation_tier_change  # noqa: PLC0415

        notify_reputation_tier_change(event)

    from world.stories.services.reactivity import on_character_state_changed  # noqa: PLC0415

    on_character_state_changed(persona.character_sheet)

    return reputation.value


def _ripple_to_related_organizations(persona: Persona, event) -> None:
    """Move every organization that follows this one by its authored share (#4473, #4339).

    Staff author ``OrganizationRelation`` rows ahead of play: ``organization`` reacts to a
    change in ``toward``'s reputation of a character by ``share_percent`` of the change that
    was actually applied, the same way for an ally and the opposite way for a rival. Each
    goes through this same writer as RELATED_ORGANIZATION citing the source change, so it is
    recorded and explained like any other. One step only: a related-organization change is
    never rippled again, and neither is a character-creation seed or a staff adjustment
    (``NON_RIPPLING_CAUSES``). The gain lever already scaled the source change, so the
    ripple is not scaled a second time.
    """
    from world.societies.constants import (  # noqa: PLC0415
        NON_RIPPLING_CAUSES,
        OrganizationRelationKind,
        OrganizationReputationCause,
    )
    from world.societies.models import OrganizationRelation  # noqa: PLC0415

    if event.cause in NON_RIPPLING_CAUSES:
        return
    relations = OrganizationRelation.objects.filter(
        toward=event.reputation.organization
    ).select_related("organization")
    for relation in relations:
        magnitude = (abs(event.amount) * relation.share_percent + 50) // 100
        if magnitude == 0:
            continue
        positive = (event.amount > 0) == (relation.kind == OrganizationRelationKind.ALLY)
        bump_organization_reputation(
            persona,
            relation.organization,
            magnitude if positive else -magnitude,
            cause=OrganizationReputationCause.RELATED_ORGANIZATION,
            scale_gain=False,
            source_event=event,
        )


# ---------------------------------------------------------------------------
# Phase C — Org inflow + persona outflow
#
# Loop-safe flow:
#
#   persona deed ──(flat 10% inflow)──▶ each membership's org accumulated
#                                              │
#                                              ▼
#                                       prestige_from_orgs(persona)
#                                       = sum over memberships of
#                                         (base + accum_prestige + accum_fame)
#                                         × rank_multiplier(rank)
#
# Outflow is a pure readout — it never feeds back into the org. The only
# write to an org's accumulated values is the inflow from a member's deed
# or the cron decay (in the opposite direction).
#
# Whenever an org's accumulated values change (deed inflow or cron decay),
# every member's prestige_from_orgs must be recomputed because the rank-
# weighted sum reads the latest org values.
# ---------------------------------------------------------------------------


def apply_org_inflow_for_persona_deed(
    persona: Persona,
    *,
    prestige_delta: int,
    fame_delta: int,
    legend_delta: int,
) -> tuple[int, ...]:
    """Apply flat-10% inflow from a persona's deed into each membership's org.

    Returns the tuple of org IDs touched. After inflow, recomputes the
    rank-weighted outflow for every member persona of every touched org
    (the org's accumulated values changed, so everyone's readout changed).

    Covenant-typed orgs additionally receive legend inflow (permanent, never
    decays). Non-covenant orgs ignore legend_delta.

    No-op for personas where ``is_established_or_primary`` is False.
    """
    if not persona.is_established_or_primary:
        return ()
    if prestige_delta <= 0 and fame_delta <= 0 and legend_delta <= 0:
        return ()

    memberships = list(persona.organization_memberships.active().select_related("organization"))
    if not memberships:
        return ()

    org_ids = [m.organization_id for m in memberships]
    covenant_org_ids = _covenant_org_ids(org_ids)

    inflow_prestige = int(prestige_delta * ORG_INFLOW_FRACTION)
    inflow_fame = int(fame_delta * ORG_INFLOW_FRACTION)
    inflow_legend = int(legend_delta * ORG_INFLOW_FRACTION)

    for membership in memberships:
        org = membership.organization
        update_fields: list[str] = []
        if inflow_prestige > 0:
            org.accumulated_prestige += inflow_prestige
            update_fields.append("accumulated_prestige")
        if inflow_fame > 0:
            org.accumulated_fame += inflow_fame
            update_fields.append("accumulated_fame")
        if inflow_legend > 0 and org.pk in covenant_org_ids:
            org.accumulated_legend += inflow_legend
            update_fields.append("accumulated_legend")
        if update_fields:
            org.save(update_fields=update_fields)

    recompute_members_prestige_from_orgs_for_orgs(org_ids)
    return tuple(org_ids)


def apply_body_covenant_legend_inflow(
    persona: Persona,
    *,
    legend_delta: int,
) -> tuple[int, ...]:
    """Apply rank-weighted body-flow covenant-legend inflow for a TEMPORARY persona.

    Legend follows the body, not the persona's social standing. So a
    TEMPORARY persona's deed routes its legend into the body's PRIMARY
    persona's covenant memberships, weighted by the primary's rank in each
    covenant (per the spec — distinct from the flat inflow path).

    Returns the tuple of covenant org IDs touched. No-op when the body has
    no PRIMARY persona or that primary has no covenant memberships.
    """
    if legend_delta <= 0:
        return ()
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona as PersonaModel  # noqa: PLC0415

    # Spec: "Walk to the body's PRIMARY/ESTABLISHED persona's covenant
    # memberships." Prefer PRIMARY when present; fall back to any
    # ESTABLISHED on the same body so legend still flows for bodies
    # that only have an established alter-ego (no formal PRIMARY).
    body_persona = (
        PersonaModel.objects.filter(
            character_sheet=persona.character_sheet,
            persona_type__in=[PersonaType.PRIMARY, PersonaType.ESTABLISHED],
        )
        .order_by("persona_type")  # PRIMARY sorts before ESTABLISHED alphabetically.
        .first()
    )
    if body_persona is None:
        return ()

    memberships = list(
        body_persona.organization_memberships.active().select_related("organization", "rank")
    )
    if not memberships:
        return ()

    covenant_org_ids = _covenant_org_ids([m.organization_id for m in memberships])
    if not covenant_org_ids:
        return ()

    touched: list[int] = []
    for membership in memberships:
        if membership.organization_id not in covenant_org_ids:
            continue
        if membership.rank is None:
            continue
        rank_mult = RANK_OUTFLOW_MULTIPLIERS.get(membership.rank.tier, 0.0)
        inflow = int(legend_delta * ORG_INFLOW_FRACTION * rank_mult)
        if inflow <= 0:
            continue
        org = membership.organization
        org.accumulated_legend += inflow
        org.save(update_fields=["accumulated_legend"])
        touched.append(org.pk)
    return tuple(touched)


def recompute_persona_prestige_from_orgs(persona: Persona) -> int:
    """Rank-weighted readout of every active membership's org standing into the persona.

    Writes the recomputed ``prestige_from_orgs`` (and the dependent
    ``total_prestige`` denorm) onto the persona. Returns the new
    ``prestige_from_orgs`` value.

    Loop-safe: this is a pure readout of org state. It never feeds back
    into the org.
    """
    if not persona.is_established_or_primary:
        # TEMPORARY personas have no memberships and cannot earn outflow.
        # Their fields default to 0 and stay there.
        return persona.prestige_from_orgs

    total = 0
    memberships = persona.organization_memberships.active().select_related("organization", "rank")
    for membership in memberships:
        org = membership.organization
        org_standing = org.base_prestige + org.accumulated_prestige + org.accumulated_fame
        if membership.rank is None:
            continue
        rank_mult = RANK_OUTFLOW_MULTIPLIERS.get(membership.rank.tier, 0.0)
        total += int(org_standing * rank_mult)

    if total == persona.prestige_from_orgs:
        return total
    persona.prestige_from_orgs = total
    persona.total_prestige = (
        persona.prestige_from_dwellings
        + persona.prestige_from_items
        + persona.prestige_from_orgs
        + persona.prestige_from_deeds
        + persona.prestige_from_fashion
    )
    persona.save(update_fields=["prestige_from_orgs", "total_prestige"])
    return total


def recompute_members_prestige_from_orgs_for_orgs(org_ids: Sequence[int]) -> int:
    """Recompute ``prestige_from_orgs`` for every persona with a membership in any of these orgs.

    Returns the count of personas recomputed. Called after a sweep of
    org inflow or org decay — any change to an org's accumulated values
    invalidates every member's rank-weighted readout. Reads past memberships on purpose
    (#5692): a former member's readout still holds this org's share until it is redone.
    """
    if not org_ids:
        return 0
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    persona_ids = set(
        OrganizationMembership.objects.filter(organization_id__in=org_ids).values_list(
            "persona_id", flat=True
        )
    )
    if not persona_ids:
        return 0
    count = 0
    for persona in Persona.objects.filter(pk__in=persona_ids):
        recompute_persona_prestige_from_orgs(persona)
        count += 1
    return count


def extend_deed_awareness(
    deed,
    *,
    scene=None,
) -> tuple[list[int], dict[int, int]]:
    """#737 — Extend a deed's awareness to the spread-scene's Realm.

    Every Society in the scene's Realm enters ``deed.societies_aware``.
    Per-society reputation deltas (archetype dot product against
    ``deed.archetypes``) fire one-shot on newly-aware societies only.

    Returns ``(newly_aware_society_ids, applied_reputation_deltas)``.
    No-ops when the scene's Realm can't be resolved or no new societies
    become aware.
    """
    home_realm = _resolve_spread_realm(scene)
    if home_realm is None:
        return [], {}
    from world.societies.models import Society  # noqa: PLC0415

    realm_society_ids = set(Society.objects.filter(realm=home_realm).values_list("pk", flat=True))
    if not realm_society_ids:
        return [], {}
    already_aware_ids = set(deed.societies_aware.values_list("pk", flat=True))
    newly_aware_ids = realm_society_ids - already_aware_ids
    if not newly_aware_ids:
        return [], {}

    new_societies = list(Society.objects.filter(pk__in=newly_aware_ids))
    deed.societies_aware.add(*new_societies)

    archetype_list = list(deed.archetypes.all())
    if not archetype_list or not deed.persona.is_established_or_primary:
        return list(newly_aware_ids), {}

    applied: dict[int, int] = {}
    levers = ReputationLevers(deed.persona, REPUTATION_GAIN_SOCIETY_TARGET_NAME)
    for society in new_societies:
        delta = levers.scale(_archetype_dot_product(archetype_list, society))
        if delta == 0:
            continue
        bump_society_reputation(deed.persona, society, delta, scale_gain=False)
        applied[society.pk] = delta
    return list(newly_aware_ids), applied


def _resolve_spread_realm(scene) -> object | None:
    """Walk ``scene.location → RoomProfile.area → parent chain → Realm``.

    Returns None when the chain breaks at any step (no scene, no
    location, non-room location, no realm in the area's parent chain).
    """
    if scene is None or scene.location is None:
        return None
    return _resolve_home_realm(scene.location.area)


def apply_spread_fame_bump(
    deed,
    *,
    npc_audience: int = 0,
    success_level: int = 1,
) -> bool:
    """#676 Phase H — Bump the deed-subject's fame on a successful spread.

    Spec formula (§Legend Spread): ``fame_bump = 1 × npc_audience ×
    success_level``. The bump credits the deed subject (not the
    spreader). Default args yield 0 — the admin spread API hasn't been
    extended to carry NPC/check data yet, so this no-ops on every
    current caller. Returns True iff the fame tier changed.
    """
    bump = npc_audience * success_level
    if bump <= 0 or deed.persona_id is None:
        return False
    subject = deed.persona
    return set_persona_fame(subject, subject.fame_points + fame_gain_for(subject, bump))


def apply_spread_prestige_bump(
    deed,
    *,
    npc_audience: int = 0,
    success_level: int = 1,
) -> bool:
    """#2168 — Grow the deed-subject's PERMANENT prestige on a successful spread.

    Prestige's slow, permanent counterpart to :func:`apply_spread_fame_bump`:
    fame and prestige spread in similar ways (Apostate's renown model), but
    prestige is the smaller, non-decaying form. Same ``npc_audience *
    success_level`` shape as fame; callers pass a *smaller* per-multiplier
    audience so prestige grows slower than fame. Credits the deed subject via
    ``award_deed_prestige`` (permanent ``prestige_from_deeds``; unlike fame it
    never decays). Returns True iff any prestige was awarded.
    """
    bump = npc_audience * success_level
    if bump <= 0 or deed.persona_id is None:
        return False
    award_deed_prestige(deed.persona, bump)
    return True


def _covenant_org_ids(org_ids: Sequence[int]) -> set[int]:
    """Return the subset of ``org_ids`` whose Organizations back a Covenant.

    Single query via the Covenant.organization OneToOneField reverse path.
    """
    if not org_ids:
        return set()
    from world.covenants.models import Covenant  # noqa: PLC0415

    return set(
        Covenant.objects.filter(organization_id__in=org_ids).values_list(
            "organization_id", flat=True
        )
    )
