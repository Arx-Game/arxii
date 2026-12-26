"""The Being Service builder's read-only context (#4333 slice 2): computed from the
saved rows, never written.

* where each favored resonance comes from in play (grants to the being's
  worshippers in the last 30 days, by source), and the deed favor it earns;
* every modifier source authored against the being's two favor targets and the
  two "any being" targets, with a link to where it is edited;
* how long each pledge type's favor target takes from deeds alone at the
  weekly cap, for a stranger, a favor earning modifier holder and a Chosen;
* the being's worship numbers, the page's checks and the pledge types' credit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from fractions import Fraction
from itertools import pairwise
import math
from typing import TYPE_CHECKING

from django.db.models import Count, Q
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from web.admin.authoring.links import builder_url
from world.mechanics.constants import FAVOR_EARNING_CATEGORY_NAME, FAVOR_INVOCATION_CATEGORY_NAME
from world.projects.constants import ProjectStatus
from world.worship.constants import FAVOR_EARNING_BASE_PERCENT, BeingResonanceTier
from world.worship.favor_services import chosen_distinction_patron_value, chosen_standing_q
from world.worship.models import (
    Answer,
    BeingResonance,
    DevotionStanding,
    FavorInvocation,
    PendingAnswer,
    Pledge,
    PledgeDetails,
    WorshippedBeing,
)

if TYPE_CHECKING:
    from world.pacts.models import CharacterPact, PactOffer

#: How far back "where each resonance comes from in play" looks.
GRANT_WINDOW_DAYS = 30
#: The example favor earning modifier the pacing line shows, in percent.
EXAMPLE_EARNING_MODIFIER = 50


def _admin_url(name: str, pk: int) -> str:
    try:
        return reverse(name, args=[pk])
    except NoReverseMatch:
        return ""


@dataclass(frozen=True)
class ResonanceContext:
    deed_favor: str
    grants: str


def resonance_context(being: WorshippedBeing) -> dict[int, ResonanceContext]:
    """For each of the being's resonance rows (by pk): its deed favor and where
    grants of it to the being's worshippers came from in the last 30 days. A grant staff or a
    scene's GM undid (#5327) was taken back and is not counted."""
    from world.magic.models import ResonanceGrant  # noqa: PLC0415
    from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

    config = get_devotion_config()
    rows = list(BeingResonance.objects.filter(being=being).select_related("resonance"))
    worshipper_ids = DevotionStanding.objects.filter(being=being).values("character_sheet_id")
    since = timezone.now() - timedelta(days=GRANT_WINDOW_DAYS)
    counts = (
        ResonanceGrant.objects.filter(
            character_sheet_id__in=worshipper_ids,
            resonance_id__in=[row.resonance_id for row in rows],
            granted_at__gte=since,
            nullified_at__isnull=True,
        )
        .values("resonance_id", "source")
        .annotate(count=Count("id"))
        .order_by("resonance_id", "-count")
    )
    by_resonance: dict[int, list[tuple[str, int]]] = {}
    labels = dict(ResonanceGrant._meta.get_field("source").choices)  # noqa: SLF001
    for row in counts:
        by_resonance.setdefault(row["resonance_id"], []).append(
            (str(labels.get(row["source"], row["source"])).lower(), row["count"])
        )
    context: dict[int, ResonanceContext] = {}
    for row in rows:
        percent = (
            config.favored_deed_percent
            if row.tier == BeingResonanceTier.FAVORED
            else config.associated_deed_percent
        )
        sources = by_resonance.get(row.resonance_id, [])
        total = sum(count for _, count in sources)
        grants = (
            f"{total} grants: " + ", ".join(f"{label} {count}" for label, count in sources)
            if total
            else "none yet"
        )
        context[row.pk] = ResonanceContext(deed_favor=f"{percent}% of amount", grants=grants)
    return context


@dataclass(frozen=True)
class ModifierRow:
    target: str
    source: str
    url: str
    value: str
    reach: str


def favor_modifier_rows(being: WorshippedBeing) -> list[ModifierRow]:
    """Every source authored against ``being``'s favor targets, the any-being ones and the
    patron ones (#4341; those reach only the being's Chosen, listed under their own
    "Your patron" target names, never as any-being)."""
    from world.conditions.models import ConditionInstance, ConditionModifierEffect  # noqa: PLC0415
    from world.conditions.services import in_force_q  # noqa: PLC0415
    from world.covenants.models import CovenantRoleBonus  # noqa: PLC0415
    from world.distinctions.models import CharacterDistinction, DistinctionEffect  # noqa: PLC0415
    from world.items.crafting.models import CraftingRecipeModifier  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    targets = list(
        ModifierTarget.objects.filter(
            category__name__in=[FAVOR_INVOCATION_CATEGORY_NAME, FAVOR_EARNING_CATEGORY_NAME]
        )
        .filter(Q(target_being=being) | Q(target_being__isnull=True))
        .select_related("category")
        .order_by("targets_patron", "target_being", "category__name")
    )
    rows: list[ModifierRow] = []
    for target in targets:
        unit = "points" if target.category.name == FAVOR_INVOCATION_CATEGORY_NAME else "percent"
        before = len(rows)
        for effect in DistinctionEffect.objects.filter(target=target).select_related("distinction"):
            holders = CharacterDistinction.objects.filter(distinction=effect.distinction).count()
            rows.append(
                ModifierRow(
                    target=target.name,
                    source=f"Distinction effect: {effect.distinction.name}",
                    url=builder_url(effect.distinction),
                    value=f"{effect.value_per_rank} {unit} per rank",
                    reach=f"{holders} holder{'s' if holders != 1 else ''}",
                )
            )
        for effect in ConditionModifierEffect.objects.filter(modifier_target=target).select_related(
            "condition", "stage__condition"
        ):
            condition = effect.condition or effect.stage.condition
            active = ConditionInstance.objects.filter(in_force_q(), condition=condition).count()
            rows.append(
                ModifierRow(
                    target=target.name,
                    source=f"Condition effect: {condition.name}",
                    url=_admin_url("admin:arxii_conditiontemplate_change", condition.pk),
                    value=f"{effect.value} {unit}",
                    reach=f"{active} active now",
                )
            )
        rows.extend(
            ModifierRow(
                target=target.name,
                source=f"Crafting recipe: {modifier.recipe.name}",
                url=_admin_url("admin:arxii_craftingrecipe_change", modifier.recipe_id),
                value=f"{modifier.base_value} {unit} + quality",
                reach="",
            )
            for modifier in CraftingRecipeModifier.objects.filter(target=target).select_related(
                "recipe"
            )
        )
        rows.extend(
            ModifierRow(
                target=target.name,
                source=f"Covenant role bonus: {bonus.covenant_role.name}",
                url=_admin_url("admin:arxii_covenantrolebonus_change", bonus.pk),
                value=f"{bonus.bonus_per_level} {unit} per level",
                reach="",
            )
            for bonus in CovenantRoleBonus.objects.filter(modifier_target=target).select_related(
                "covenant_role"
            )
        )
        if len(rows) == before:
            rows.append(ModifierRow(target=target.name, source="none", url="", value="", reach=""))
    return rows


def weeks_from_deeds(target: int, rate_percent: int, weekly_cap: int) -> int | None:
    """Game weeks to earn ``target`` favor from deeds alone at the weekly cap."""
    per_week = weekly_cap * rate_percent // 100
    if per_week <= 0:
        return None
    return math.ceil(target / per_week)


def pledge_pacing(pledge: Pledge) -> str:
    """ "At the weekly deed cap, from deeds alone: stranger N weeks · ..." for one pledge."""
    from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

    cap = get_devotion_config().weekly_deed_favor_cap
    chosen = chosen_distinction_patron_value(FAVOR_EARNING_CATEGORY_NAME)
    columns = (
        ("stranger", FAVOR_EARNING_BASE_PERCENT),
        (
            f"+{EXAMPLE_EARNING_MODIFIER}% favor earning modifier",
            FAVOR_EARNING_BASE_PERCENT + EXAMPLE_EARNING_MODIFIER,
        ),
        ("Chosen", FAVOR_EARNING_BASE_PERCENT + chosen),
    )
    parts = []
    for label, rate in columns:
        weeks = weeks_from_deeds(pledge.favor_target, rate, cap)
        if weeks is None:
            parts.append(f"{label} never")
            continue
        unit = "week" if weeks == 1 else "weeks"
        parts.append(f"{label} {weeks} {unit}")
    return "At the weekly deed cap, from deeds alone: " + " · ".join(parts)


@dataclass(frozen=True)
class PledgeAnswers:
    """How many outcome tiers have an answer for one pledge type, and where to write more."""

    tiers_written: int
    tiers_total: int
    url: str


def pledge_answers(pledge: Pledge) -> PledgeAnswers:
    from urllib.parse import urlencode  # noqa: PLC0415

    from world.traits.models import CheckOutcome  # noqa: PLC0415

    written = (
        Answer.objects.filter(pledge=pledge, is_active=True)
        .values("outcome_tier")
        .distinct()
        .count()
    )
    query = urlencode({"pledge": pledge.pk})
    return PledgeAnswers(
        tiers_written=written,
        tiers_total=CheckOutcome.objects.count(),
        url=f"{reverse('admin_answer_builder', args=[pledge.being_id])}?{query}",
    )


@dataclass(frozen=True)
class FacetSupplierRow:
    """One favored facet's supply and what a worn piece carrying it does (#4520)."""

    facet: str
    artists: list[tuple[str, str]]
    templates: int
    preview: str


@dataclass(frozen=True)
class FacetSuppliers:
    rows: list[FacetSupplierRow]
    ease_cap: int
    note: str


def facet_suppliers(being: WorshippedBeing) -> FacetSuppliers:
    """The Being Service builder's side panel for favored facets (#4520): which artists
    take facet commissions, how many item templates carry each facet, and what a worn
    piece of an example size would ease and add. Read-only, computed from saved rows.

    A facet commission offer covers any facet (``CraftingServiceOffer.recipe_kind``), so
    the artist list is every active facet offer.
    """
    from world.items.crafting.constants import CraftingRecipeKind  # noqa: PLC0415
    from world.items.market.models import CraftingServiceOffer  # noqa: PLC0415
    from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

    config = get_devotion_config()
    offers = CraftingServiceOffer.objects.filter(
        recipe_kind=CraftingRecipeKind.FACET_ATTACH, is_active=True
    ).select_related("crafter_persona")
    artists = sorted({offer.crafter_persona for offer in offers}, key=lambda p: p.name)
    artist_links = [
        (persona.name, _admin_url("admin:arxii_persona_change", persona.pk)) for persona in artists
    ]
    example = max(config.worn_item_max_points // 2, 1)
    rows: list[FacetSupplierRow] = []
    favored = (
        being.being_facets.select_related("facet")
        .annotate(templates=Count("facet__inherent_on_templates", distinct=True))
        .order_by("facet__name")
    )
    for row in favored:
        templates = row.templates
        top = config.worn_item_max_points
        preview = (
            f"A worn {row.facet.name} piece with {example} points eases "
            f"{example * row.invocation_ease_points} and adds "
            f"{example * row.earning_bonus_percent}%; with {top} points (the cap) eases "
            f"{top * row.invocation_ease_points} and adds {top * row.earning_bonus_percent}%."
        )
        rows.append(
            FacetSupplierRow(
                facet=row.facet.name,
                artists=artist_links,
                templates=templates,
                preview=preview,
            )
        )
    note = (
        f"Cap for all meaning ease on one invocation: {config.invocation_meaning_ease_max}. "
        f"At most {config.worn_items_counted} worn pieces count."
    )
    return FacetSuppliers(rows=rows, ease_cap=config.invocation_meaning_ease_max, note=note)


@dataclass(frozen=True)
class RequestSupplyRow:
    """Where one requested item can be found, for the builder's side panel (#4530)."""

    asked_for: str
    supply: str
    unsupplied: bool


def _request_supply(request, stalls_by_template: dict[int, set[str]]) -> str:
    """Describe where the requested template or facet can be obtained."""
    if request.item_template_id is None:
        count = request.cheap_templates
        if not count:
            return ""
        suffix = "s" if count != 1 else ""
        return f"{count} cheap template{suffix} carry it"
    template = request.item_template
    stalls = sorted(stalls_by_template.get(template.pk, ()))
    parts = [f"sold at {', '.join(stalls)}"] if stalls else []
    if template.is_craftable:
        parts.append("can be crafted")
    return "; ".join(parts)


def request_suppliers(being: WorshippedBeing) -> list[RequestSupplyRow]:
    """For each request on the being's pledges and rites, where a player can find it: the
    stalls that stock the template, whether it can be crafted, or how many cheap templates
    carry the facet. "Nothing supplies it yet" is a warning for staff, never a block.
    Read-only; the stalls and the facet counts are each read in one query."""
    from world.items.market.models import StockListing  # noqa: PLC0415
    from world.worship.models import RequestedItem  # noqa: PLC0415

    ceiling = _requested_value_ceiling()
    requests = list(
        RequestedItem.objects.filter(Q(pledge__being=being) | Q(rite__being=being))
        .select_related("item_template", "facet")
        .annotate(
            cheap_templates=Count(
                "facet__inherent_on_templates",
                filter=Q(facet__inherent_on_templates__value__lte=ceiling),
                distinct=True,
            )
        )
        .order_by("pk")
    )
    stalls_by_template: dict[int, set[str]] = {}
    for listing in StockListing.objects.filter(
        template__in=[r.item_template_id for r in requests if r.item_template_id is not None],
        is_active=True,
    ).select_related("stall"):
        stalls_by_template.setdefault(listing.template_id, set()).add(listing.stall.name)
    rows: list[RequestSupplyRow] = []
    for request in requests:
        supply = _request_supply(request, stalls_by_template)
        rows.append(
            RequestSupplyRow(
                asked_for=request.asked_for,
                supply=supply or "nothing supplies it yet",
                unsupplied=not supply,
            )
        )
    return rows


def _requested_value_ceiling() -> int:
    from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

    return get_devotion_config().requested_item_max_value


@dataclass(frozen=True)
class BeingStats:
    domains: str
    worshippers_with_favor: int
    chosen: int
    open_pledges: int
    closed_pledges: int
    invocations_this_week: int
    worship_pool: int
    held_answers: int


def being_stats(being: WorshippedBeing) -> BeingStats:
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415

    pledges = PledgeDetails.objects.filter(pledge__being=being)
    return BeingStats(
        domains=being.domains,
        worshippers_with_favor=DevotionStanding.objects.filter(being=being, favor__gt=0).count(),
        chosen=DevotionStanding.objects.filter(chosen_standing_q(), being=being).count(),
        open_pledges=pledges.filter(project__status=ProjectStatus.ACTIVE).count(),
        closed_pledges=pledges.filter(
            project__status__in=[ProjectStatus.COMPLETED, ProjectStatus.FAILED]
        ).count(),
        invocations_this_week=FavorInvocation.objects.filter(
            being=being, game_week=get_current_game_week()
        ).count(),
        worship_pool=being.resonance_pool,
        held_answers=PendingAnswer.objects.filter(answer__being=being).count(),
    )


def checks(being: WorshippedBeing) -> list[tuple[str, str]]:
    """("ok" | "warn", text) lines about the saved rows. Warnings never block a save."""
    lines: list[tuple[str, str]] = []
    pledges = list(Pledge.objects.filter(being=being).select_related("closing_rite__kind"))
    active = [pledge for pledge in pledges if pledge.is_active]
    if not active:
        lines.append(("warn", f"{being.name} offers no active pledge type yet."))
    bad_rites = [pledge.name for pledge in pledges if not pledge.closing_rite.is_active]
    if bad_rites:
        lines.append(("warn", f"The closing rite is inactive for: {', '.join(bad_rites)}."))
    elif pledges:
        lines.append(("ok", "Every pledge type has an active closing rite."))
    tiers = set(BeingResonance.objects.filter(being=being).values_list("tier", flat=True))
    if BeingResonanceTier.FAVORED in tiers:
        lines.append(("ok", "At least one favored resonance."))
    else:
        lines.append(("warn", "No favored resonance: no deed earns favor at the full rate."))
    if not tiers:
        lines.append(("warn", "No resonance at all: no deed earns favor during a pledge."))
    if not being.being_facets.exists():
        lines.append(
            ("warn", "No favored facet: no sacrifice counts double and no worn piece counts.")
        )
    if being.intervention_pool_id is None and being.miracles.filter(is_active=True).exists():
        lines.append(
            (
                "warn",
                f"{being.name} has miracles but no intervention answers: a roll below Success "
                "gives nothing.",
            )
        )
    general = Answer.objects.filter(being=being, pledge__isnull=True, is_active=True).exists()
    unanswered = [
        pledge.name
        for pledge in active
        if not general and not Answer.objects.filter(pledge=pledge, is_active=True).exists()
    ]
    if unanswered:
        lines.append(
            (
                "warn",
                f"No answers for: {', '.join(unanswered)}. Closing it pays the closing award only.",
            )
        )
    elif active:
        lines.append(("ok", "A close of every pledge type can draw an answer."))
    return lines


@dataclass(frozen=True)
class CreditSummary:
    written: str
    reviewed: str


def credit_summary(being: WorshippedBeing) -> CreditSummary:
    """Who wrote and reviewed the being's pledge types and pact offers (#4341): the names,
    or not yet."""
    from world.pacts.models import PactOffer  # noqa: PLC0415

    pledges = [
        *Pledge.objects.filter(being=being).select_related("written_by", "reviewed_by"),
        *PactOffer.objects.filter(being=being).select_related("written_by", "reviewed_by"),
    ]

    def _one(attr: str, missing: str) -> str:
        names = {getattr(p, attr).name for p in pledges if getattr(p, attr) is not None}
        if not pledges or not names or len(names) < 1:
            return missing
        if any(getattr(p, attr) is None for p in pledges):
            return f"{', '.join(sorted(names))} (some not yet)"
        return ", ".join(sorted(names))

    return CreditSummary(
        written=_one("written_by", "Not yet written"),
        reviewed=_one("reviewed_by", "Not yet reviewed"),
    )


# ---------------------------------------------------------------------------
# Pacts (#4341): the context beside each offer, and the summary beside a pledge's choice
# ---------------------------------------------------------------------------

#: The commitment's share of a period's deed cap the builder warns outside of.
PACT_SHARE_LOW = Fraction(1, 4)
PACT_SHARE_HIGH = Fraction(2, 3)


def _favor_amount(value: Fraction) -> str:
    """ "4 favor", or "about 11 favor" when the line falls between whole numbers."""
    if value.denominator == 1:
        return f"{value.numerator} favor"
    return f"about {round(value)} favor"


@dataclass(frozen=True)
class PactDemand:
    """How demanding one favor commitment is against a period's deed cap."""

    heading: str
    ceiling: str
    kind: str
    verdict: str


def pact_demand(amount: int, period_weeks: int, weekly_cap: int) -> PactDemand:
    """One favor commitment's share of what deeds alone can earn in a period, with the
    builder's warning lines at a quarter and two thirds (spec section 4)."""
    weeks = "week" if period_weeks == 1 else "weeks"
    ceiling = weekly_cap * period_weeks
    heading = f"How demanding is {amount} per {period_weeks} {weeks}"
    if ceiling <= 0:
        return PactDemand(heading, "Deeds earn no favor: the weekly deed cap is 0.", "warn", "")
    share = Fraction(amount, ceiling)
    percent = round(share * 100)
    low, high = ceiling * PACT_SHARE_LOW, ceiling * PACT_SHARE_HIGH
    lines = (
        f"the warning lines at {round(PACT_SHARE_LOW * 100)}% ({_favor_amount(low)}) and "
        f"{round(PACT_SHARE_HIGH * 100)}% ({_favor_amount(high)})"
    )
    if share < PACT_SHARE_LOW:
        kind, verdict = "warn", f"{percent}% is below {lines}: it asks almost nothing."
    elif share > PACT_SHARE_HIGH:
        kind, verdict = "warn", f"{percent}% is above {lines}: few holders will keep it."
    else:
        kind, verdict = "ok", f"{percent}% is between {lines}."
    return PactDemand(
        heading=heading,
        ceiling=(
            f"Deeds alone: at most {ceiling} per period (cap {weekly_cap} a week). "
            f"The commitment uses {percent}% of it."
        ),
        kind=kind,
        verdict=verdict,
    )


@dataclass(frozen=True)
class PactStageRow:
    name: str
    threshold: int
    resist: str


@dataclass(frozen=True)
class PactOfferContext:
    """What sits beside one saved offer: its demand, stages, holders and pledges."""

    demands: list[PactDemand]
    stages: list[PactStageRow]
    checks: list[tuple[str, str]]
    holders_by_stage: list[tuple[str, int]]
    short_last_period: int
    offered_on: list[str]
    condition_url: str


def _spacing_check(thresholds: list[int], severity_per_miss: int) -> tuple[str, str] | None:
    spacings = sorted({b - a for a, b in pairwise(thresholds)})
    if not spacings:
        return None
    shown = ", ".join(str(spacing) for spacing in spacings)
    if spacings == [severity_per_miss]:
        return (
            "ok",
            f"Stage spacing ({shown}) matches severity per missed period ({severity_per_miss}).",
        )
    return (
        "warn",
        f"Stage spacing ({shown}) differs from severity per missed period "
        f"({severity_per_miss}): one missed period can skip a stage or take several to reach "
        "the next.",
    )


def _short_last_period(pacts: list[CharacterPact]) -> int:
    """Holders whose latest graded commitment period was short (resolved at Failure)."""
    from world.pacts.models import PactPeriodDetails  # noqa: PLC0415

    latest: dict[int, PactPeriodDetails] = {}
    for details in (
        PactPeriodDetails.objects.filter(
            pact__in=pacts, commitment__isnull=False, severity_change__isnull=False
        )
        .select_related("project__outcome_tier")
        .order_by("-created_at", "-pk")
    ):
        latest.setdefault(details.pact_id, details)
    return sum(
        1
        for details in latest.values()
        if details.project.outcome_tier is not None
        and details.project.outcome_tier.success_level < 0
    )


def pact_offer_context(offer: PactOffer) -> PactOfferContext:
    """The read-only panel beside one saved offer (#4341). Warnings never block a save."""
    from world.conditions.types import AdvancementResistFailureKind  # noqa: PLC0415
    from world.pacts.constants import CharacterPactCommitmentKind  # noqa: PLC0415
    from world.pacts.models import CharacterPact  # noqa: PLC0415
    from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

    cap = get_devotion_config().weekly_deed_favor_cap
    demands = [
        pact_demand(row.amount, offer.period_weeks, cap)
        for row in offer.commitments.all()
        if row.kind == CharacterPactCommitmentKind.FAVOR_EARNED
    ]
    staged = list(
        offer.condition.stages.filter(severity_threshold__isnull=False)
        .select_related("resist_check_type")
        .order_by("stage_order")
    )
    stages = [
        PactStageRow(
            name=stage.name,
            threshold=stage.severity_threshold,
            resist=(
                f"{stage.resist_check_type.name} at level {stage.resist_difficulty_level}"
                if index and stage.resist_check_type_id is not None
                else "none"
            ),
        )
        for index, stage in enumerate(staged)
    ]
    lines: list[tuple[str, str]] = []
    spacing = _spacing_check([stage.threshold for stage in stages], offer.severity_per_miss)
    if spacing is not None:
        lines.append(spacing)
    overflow = [
        stage.name
        for stage in staged
        if stage.advancement_resist_failure_kind == AdvancementResistFailureKind.HOLD_OVERFLOW
    ]
    if overflow:
        lines.append(
            (
                "warn",
                f"{', '.join(overflow)} holds overflow: the condition would roll a second "
                "time. Set it to advance at its threshold.",
            )
        )
    pacts = list(
        CharacterPact.objects.filter(offer=offer, dissolved_at__isnull=True).select_related(
            "condition_instance__current_stage"
        )
    )
    by_stage: dict[str, int] = {}
    for pact in pacts:
        instance = pact.condition_instance
        name = (
            instance.current_stage.name
            if instance is not None and instance.current_stage is not None
            else "no stage"
        )
        by_stage[name] = by_stage.get(name, 0) + 1
    order = {stage.name: index for index, stage in enumerate(stages)}
    return PactOfferContext(
        demands=demands,
        stages=stages,
        checks=lines,
        holders_by_stage=sorted(by_stage.items(), key=lambda item: order.get(item[0], len(order))),
        short_last_period=_short_last_period(pacts) if pacts else 0,
        offered_on=[
            f"Pledge: {name}, at its close"
            for name in offer.pledges.order_by("name").values_list("name", flat=True)
        ],
        condition_url=_admin_url("admin:arxii_conditiontemplate_change", offer.condition_id),
    )


def favored_resonance_chips(being: WorshippedBeing) -> list[str]:
    """ "<resonance> FAVORED" / "<resonance> ASSOCIATED", favored first."""
    return [
        f"{row.resonance.name} {row.get_tier_display().upper()}"
        for row in BeingResonance.objects.filter(being=being)
        .select_related("resonance")
        .order_by("-tier", "resonance__name")
    ]


@dataclass(frozen=True)
class PactOfferBrief:
    """The chosen offer beside a pledge's picker: being, commitments, stages."""

    being: str
    commitments: str
    stages: str


def pact_offer_brief(offer: PactOffer) -> PactOfferBrief:
    """ "8 favor per 2 game weeks; 1 custom" and "Sworn · Strained · ..." for one offer."""
    from world.pacts.constants import CharacterPactCommitmentKind  # noqa: PLC0415

    weeks = "game week" if offer.period_weeks == 1 else "game weeks"
    rows = list(offer.commitments.all())
    parts = [
        f"{row.amount} favor per {offer.period_weeks} {weeks}"
        for row in rows
        if row.kind == CharacterPactCommitmentKind.FAVOR_EARNED
    ]
    custom = sum(1 for row in rows if row.kind == CharacterPactCommitmentKind.CUSTOM)
    if custom:
        parts.append(f"{custom} custom")
    stages = offer.condition.stages.filter(severity_threshold__isnull=False).order_by("stage_order")
    return PactOfferBrief(
        being=offer.being.name,
        commitments="; ".join(parts) or "none yet",
        stages=" · ".join(stage.name for stage in stages),
    )
