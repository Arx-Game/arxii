"""Currency services (#925): the one path money moves through.

``transfer`` is the single mutation point — every faucet, sink, payment,
tithe, and fee in the economy routes here (mission rewards replace their
money stub with a mint-shaped call; permits/teaching fees route their costs
as sinks or transfers). Atomic, row-locked, audited.
"""

from __future__ import annotations

from datetime import timedelta
import logging
import random
import time
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from world.currency.constants import (
    ACTIVE_WEEK_LOGIN_DAYS,
    ALLOWANCE_SURPLUS_PCT,
    BUSINESS_BASE_WEEKLY_PER_LEVEL,
    BUSINESS_FORTUNE_MAX,
    BUSINESS_FORTUNE_MIN,
    CHORE_MULTIPLIER_CRIT,
    CHORE_MULTIPLIER_FAIL,
    CHORE_MULTIPLIER_SUCCESS,
    CONTRACT_DEFAULT_AFTER_MISSES,
    DEBT_PRINCIPAL_GROSS_PCT,
    DENOMINATION_VALUES,
    GRAFT_FLOOR_PCT,
    MATERIAL_AUTO_SELL_THRESHOLD,
    MATERIALS_ALLOWANCE_PCT,
    MINT_FEE_PCT,
    NOTARY_FEE_COPPERS,
    ContractFormality,
    ContractStatus,
    IncomeStreamKind,
    format_coppers,
)
from world.currency.models import (
    Business,
    CharacterEmployment,
    CharacterPurse,
    Contract,
    ContractTerm,
    ContributionRecord,
    CurrencyInstrumentDetails,
    CurrencyTransfer,
    DebtInstrument,
    FavorTokenDetails,
    IncomeDeclaration,
    OrganizationTreasury,
    OrgEconomicsProfile,
    OrgIncomeStream,
    OrgObligation,
)
from world.currency.types import (
    AllowanceResult,
    CollectionResult,
    DistributionResult,
    ImprovementResult,
    MaterialAllowanceResult,
)

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from datetime import datetime

    from world.character_sheets.models import CharacterSheet
    from world.currency.models import (
        DistinctionPurseDrain,
        DistinctionStartingGrant,
        PurseDrainWeek,
    )
    from world.distinctions.models import CharacterDistinction, Distinction
    from world.items.models import ItemInstance, MaterialCategory
    from world.scenes.models import Persona
    from world.societies.models import Organization


def _sheets_played_since(sheet_ids: list[int], cutoff: datetime) -> set[int]:
    """The sheets whose current tenure holder logged in on/after ``cutoff``, in one query.

    The tenure holder is the character's player whether or not anyone is logged in as
    it (#5288); a sheet with no current tenure (an NPC, a retired character) is absent.
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415

    return set(
        RosterTenure.objects.filter(
            roster_entry__character_sheet_id__in=sheet_ids,
            end_date__isnull=True,
            player_data__account__last_login__gte=cutoff,
        ).values_list("roster_entry__character_sheet_id", flat=True)
    )


def _active_allowance_sheets(
    organization: Organization, cutoff: datetime
) -> dict[int, CharacterSheet]:
    """Scan the org's active piloted members eligible for a non-discretionary allowance (#2540).

    Shared by ``distribute_allowance`` (coin) and ``distribute_material_allowance``
    (materials, #2540 slice 2) — same population, same activity cutoff. A member is
    counted once even across multiple member personas; pure NPCs have no tenure holder
    and are excluded for free. The member's account is the holder of the character's
    current roster tenure, so a character nobody is logged in as still counts (#5288).
    Keyed by ``CharacterSheet.pk``.
    """
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    member_sheets: dict[int, CharacterSheet] = {}
    memberships = OrganizationMembership.objects.filter(
        organization=organization, left_at__isnull=True, exiled_at__isnull=True
    ).select_related("persona__character_sheet")
    for membership in memberships:
        sheet = membership.persona.character_sheet
        if sheet is not None:
            member_sheets.setdefault(sheet.pk, sheet)
    played = _sheets_played_since(list(member_sheets), cutoff)
    return {pk: sheet for pk, sheet in member_sheets.items() if pk in played}


def get_or_create_purse(character_sheet: CharacterSheet) -> CharacterPurse:
    purse, _ = CharacterPurse.objects.get_or_create(character_sheet=character_sheet)
    return purse


def get_or_create_treasury(organization: Organization) -> OrganizationTreasury:
    treasury, _ = OrganizationTreasury.objects.get_or_create(organization=organization)
    return treasury


def can_spend_treasury(treasury: OrganizationTreasury, persona: Persona) -> bool:
    """Spend authority: an active membership at tier <= spend_rank_max."""
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    return OrganizationMembership.objects.filter(
        persona=persona,
        organization_id=treasury.organization_id,
        left_at__isnull=True,
        exiled_at__isnull=True,
        rank__tier__lte=treasury.spend_rank_max,
    ).exists()


def _require_positive(amount: int) -> None:
    if amount <= 0:
        msg = "Transfers move a positive number of coppers."
        raise ValidationError(msg)


def lock_holders[Holder: (CharacterPurse, OrganizationTreasury)](
    *holders: Holder,
) -> list[Holder]:
    """Lock every purse and treasury money moves between, and return them in the order given.

    The locks are always taken in the same order, whoever pays: two people who pay each other
    at the same moment would otherwise each hold one purse and wait for the other's. A caller
    that makes several payments in one transaction locks all their holders first.
    """
    in_order = sorted(holders, key=lambda holder: (type(holder).__name__, holder.pk))
    locked = {
        holder: type(holder).objects.select_for_update().get(pk=holder.pk)
        for holder in dict.fromkeys(in_order)
    }
    return [locked[holder] for holder in holders]


def _require_balance(locked: CharacterPurse | OrganizationTreasury, amount: int) -> None:
    if locked.balance < amount:
        msg = f"Insufficient funds: {format_coppers(locked.balance)} on hand."
        raise ValidationError(msg)


def require_funds[Holder: (CharacterPurse, OrganizationTreasury)](
    source: Holder, amount: int
) -> Holder:
    """Lock ``source`` and return it, or raise ValidationError when it holds too little.

    ``transfer`` makes the same check for each payment. A caller that pays in several parts
    asks this for the whole amount first, inside its own transaction and after
    ``lock_holders`` for everybody it pays, so that no part can be refused after another was
    paid: a rollback does not restore the purse in memory (ADR-0008).
    """
    _require_positive(amount)
    (locked,) = lock_holders(source)
    _require_balance(locked, amount)
    return locked


def transfer(  # noqa: PLR0913 - source/destination pairs are co-equal by design
    *,
    amount: int,
    reason: str,
    from_purse: CharacterPurse | None = None,
    from_treasury: OrganizationTreasury | None = None,
    to_purse: CharacterPurse | None = None,
    to_treasury: OrganizationTreasury | None = None,
) -> CurrencyTransfer:
    """Move ``amount`` coppers; null source = mint (faucet), null dest = sink.

    Atomic with row locks (``lock_holders``); raises ValidationError on a non-positive amount,
    a void transfer (no source AND no destination), double sources or
    destinations, or insufficient funds.
    """
    _require_positive(amount)
    if from_purse is not None and from_treasury is not None:
        msg = "A transfer has at most one source."
        raise ValidationError(msg)
    if to_purse is not None and to_treasury is not None:
        msg = "A transfer has at most one destination."
        raise ValidationError(msg)
    source = from_purse or from_treasury
    destination = to_purse or to_treasury
    if source is None and destination is None:
        msg = "A transfer needs a source or a destination."
        raise ValidationError(msg)

    with transaction.atomic():
        locked = lock_holders(*(row for row in (source, destination) if row is not None))
        if source is not None:
            source = locked[0]
            _require_balance(source, amount)
            source.balance -= amount
            source.save(update_fields=["balance"])
        if destination is not None:
            destination = locked[-1]
            destination.balance += amount
            destination.save(update_fields=["balance"])
        return CurrencyTransfer.objects.create(
            from_purse=from_purse,
            from_treasury=from_treasury,
            to_purse=to_purse,
            to_treasury=to_treasury,
            amount=amount,
            reason=reason,
        )


def withdraw_from_treasury(
    *, organization: Organization, persona: Persona, amount: int, reason: str = ""
) -> CurrencyTransfer:
    """A spend-authorized member draws ``amount`` coppers from the org treasury to their purse.

    The discretionary-spend primitive for house distribution (#2540): the treasury→member
    outflow that #930 never built (every other treasury outflow is treasury→treasury). Gated by
    ``can_spend_treasury`` — an active membership at rank tier <= ``spend_rank_max`` (the head /
    top rank by default). Because it is action-driven it is inherently piloted-only; it must
    never be automated, so a non-piloted NPC head has no path to drain the coffers.

    Raises ``ValidationError`` if the persona lacks spend authority (or ``transfer`` rejects the
    amount / insufficient funds).
    """
    treasury = get_or_create_treasury(organization)
    if not can_spend_treasury(treasury, persona):
        msg = "You do not have the standing to spend from this treasury."
        raise ValidationError(msg)
    return transfer(
        amount=amount,
        reason=reason or f"treasury withdrawal by {persona.name}",
        from_treasury=treasury,
        to_purse=get_or_create_purse(persona.character_sheet),
    )


def _instrument_template(denomination: str):
    """Lazy ItemTemplate per denomination (repo bans seed migrations)."""
    from world.currency.constants import Denomination  # noqa: PLC0415
    from world.items.models import ItemTemplate  # noqa: PLC0415

    label = Denomination(denomination).label
    template, _ = ItemTemplate.objects.get_or_create(
        name=f"{label} (coin)",
        defaults={
            "description": (
                f"A minted {label} worth {format_coppers(DENOMINATION_VALUES[denomination])}."
            ),
        },
    )
    return template


def mint_instrument(
    *,
    denomination: str,
    holder_sheet: CharacterSheet,
    from_purse: CharacterPurse | None = None,
    from_treasury: OrganizationTreasury | None = None,
) -> ItemInstance:
    """Convert ledger money into a physical coin (face value + mint fee).

    The fee is a sink (#923); the face value is *conserved* — it leaves the
    ledger and lives inside the instrument until redemption.
    """
    from world.items.services.materialize import create_item_for_character  # noqa: PLC0415

    face_value = DENOMINATION_VALUES[denomination]
    fee = int(face_value * MINT_FEE_PCT)
    with transaction.atomic():
        transfer(
            amount=face_value,
            reason=f"mint {denomination}",
            from_purse=from_purse,
            from_treasury=from_treasury,
        )
        if fee:
            transfer(
                amount=fee,
                reason=f"mint fee {denomination}",
                from_purse=from_purse,
                from_treasury=from_treasury,
            )
        instance = create_item_for_character(_instrument_template(denomination), holder_sheet)
        CurrencyInstrumentDetails.objects.create(
            item_instance=instance,
            denomination=denomination,
            face_value=face_value,
        )
    return instance


def _loose_cache_template():
    """Lazy ItemTemplate for loose-coin caches (same precedent as _instrument_template)."""
    from world.items.models import ItemTemplate  # noqa: PLC0415

    template, _ = ItemTemplate.objects.get_or_create(
        name="Loose coins",
        defaults={"description": "A handful of mixed coins."},
    )
    return template


def mint_loose_cache(
    *,
    amount: int,
    holder_sheet: CharacterSheet,
    from_purse: CharacterPurse | None = None,
    from_treasury: OrganizationTreasury | None = None,
) -> ItemInstance:
    """Convert ledger money into a loose-coin cache item (#1909).

    Unlike ``mint_instrument`` the face value is arbitrary and there is NO
    mint fee — this is everyday cash, not a grand instrument. Value is
    conserved: it leaves the ledger and lives in the item until redemption
    (``redeem_instrument`` handles deposit unchanged — it is face_value-driven).
    """
    from world.currency.constants import Denomination  # noqa: PLC0415
    from world.items.services.materialize import create_item_for_character  # noqa: PLC0415

    with transaction.atomic():
        transfer(
            amount=amount,
            reason="withdraw loose coins",
            from_purse=from_purse,
            from_treasury=from_treasury,
        )
        instance = create_item_for_character(_loose_cache_template(), holder_sheet)
        CurrencyInstrumentDetails.objects.create(
            item_instance=instance,
            denomination=Denomination.LOOSE,
            face_value=amount,
        )
    return instance


def redeem_instrument(
    *,
    instance: ItemInstance,
    to_purse: CharacterPurse | None = None,
    to_treasury: OrganizationTreasury | None = None,
) -> CurrencyTransfer:
    """Convert a physical coin back into ledger money (fee-free).

    Consumes the instrument (the coin is melted back into the books) by the destroy
    rule (#4474, ``usage.destroy_consumed_item_instance``): a coin that changed hands is
    soft-destroyed and keeps its history, a bare one is removed with its physical
    ObjectDB. Without this a redeemed coin would linger as a ghost object in the
    depositor's inventory (#1909). A destroyed coin cannot be redeemed again.
    """
    from world.items.services.usage import destroy_consumed_item_instance  # noqa: PLC0415

    if instance.destroyed_at is not None:
        msg = "That coin has already been redeemed."
        raise ValidationError(msg)
    details = CurrencyInstrumentDetails.objects.get(item_instance=instance)
    with transaction.atomic():
        row = transfer(
            amount=details.face_value,
            reason=f"redeem {details.denomination}",
            to_purse=to_purse,
            to_treasury=to_treasury,
        )
        destroy_consumed_item_instance(instance, note=f"Redeemed for {details.face_value}c.")
        # The coin's value is back in the books: a soft-destroyed coin must not keep
        # counting as money in circulation.
        CurrencyInstrumentDetails.objects.filter(pk=details.pk).delete()
    return row


def _favor_token_template():
    """Lazy ItemTemplate for Golden Hares (same precedent as ``_instrument_template``)."""
    from world.items.models import ItemTemplate  # noqa: PLC0415

    template, _ = ItemTemplate.objects.get_or_create(
        name="Golden Hare",
        defaults={
            "description": (
                "A gold coin stamped with a hare whose eyes are two "
                "flecks of emerald. It stands for one deed done "
                "that can be called in."
            ),
        },
    )
    return template


def mint_favor_token(
    org: Organization,
    recipient_character: CharacterSheet,
    *,
    provenance_note: str,
) -> FavorTokenDetails:
    """Mint a Golden Hare: one deed done for ``org``, now a physical coin (#2428).

    Mirrors ``mint_instrument``'s item-creation shape, but favor tokens are
    NOT coppers-denominated — no ledger transfer, no mint fee involved. A
    Hare is deed-backed, not money-backed; ordinary item give/trade already
    moves it once minted (no market machinery).
    """
    from world.items.services.materialize import create_item_for_character  # noqa: PLC0415

    with transaction.atomic():
        instance = create_item_for_character(_favor_token_template(), recipient_character)
        return FavorTokenDetails.objects.create(
            item_instance=instance,
            issuing_organization=org,
            provenance_note=provenance_note,
        )


def redeem_favor_token(token: FavorTokenDetails, *, redeemer_org: Organization) -> None:
    """Surrender a Golden Hare: the deed is called in, once (#2428).

    Only the issuing organization can redeem its own Hare — trading a Hare
    changes who carries it, never who it is owed to. Deed-provenance is
    story-significant (never hard-deleted, per CLAUDE.md): mirrors the
    items app's soft-delete norm (``consume_item_charges``'s preserve
    branch, ``forfeit_item_instance``) rather than ``redeem_instrument``'s
    hard-delete — stamps ``ItemInstance.destroyed_at`` and relocates the
    game_object out of play, but keeps both the ``ItemInstance`` and this
    ``FavorTokenDetails`` row as history; only ``redeemed_at`` flips.

    Raises ``ValidationError`` if already redeemed or if ``redeemer_org`` is
    not the Hare's issuer.
    """
    from world.items.models import ItemInstance  # noqa: PLC0415
    from world.items.services.usage import destroy_consumed_item_instance  # noqa: PLC0415

    with transaction.atomic():
        locked = FavorTokenDetails.objects.select_for_update().get(pk=token.pk)
        if locked.redeemed_at is not None:
            msg = "This Golden Hare has already been redeemed."
            raise ValidationError(msg)
        if locked.issuing_organization_id != redeemer_org.pk:
            msg = "Only the issuing organization can redeem this Golden Hare."
            raise ValidationError(msg)
        item = ItemInstance.objects.select_for_update().get(pk=locked.item_instance_id)
        # #4099: the canonical soft-delete. The coin leaves play, held by nobody, but its
        # row (and this detail row) survive as deed-provenance; the CONSUMED event keeps
        # the last holder.
        destroy_consumed_item_instance(
            item, preserve=True, note=f"Redeemed with {redeemer_org.name}."
        )
        locked.redeemed_at = item.destroyed_at
        locked.save(update_fields=["redeemed_at"])


def _unredeemed_favor_tokens_queryset(*, sheet: CharacterSheet, org: Organization):
    """The shared predicate: ``sheet``'s unredeemed Golden Hares issued by ``org``.

    Extracted (#3466 whole-branch-review Minor) so the filter exists exactly once —
    ``resolve_unredeemed_favor_tokens`` locks and slices it for the real (write-path)
    resolution; ``count_unredeemed_favor_tokens`` just counts it for a read-only
    preview. Neither locks nor orders on its own.
    """
    return FavorTokenDetails.objects.filter(
        issuing_organization=org,
        redeemed_at__isnull=True,
        item_instance__holder_character_sheet=sheet,
        item_instance__destroyed_at__isnull=True,
    )


def count_unredeemed_favor_tokens(*, sheet: CharacterSheet, org: Organization) -> int:
    """How many of ``org``'s unredeemed Golden Hares ``sheet`` holds (#3466).

    Read-only — never locks, never redeems. For an affordability *preview* (e.g.
    ``world.societies.serializers._compute_can_honor``); the real resolution that
    actually claims tokens for a write is ``resolve_unredeemed_favor_tokens`` below.
    """
    return _unredeemed_favor_tokens_queryset(sheet=sheet, org=org).count()


def resolve_unredeemed_favor_tokens(
    *, sheet: CharacterSheet, org: Organization, count: int
) -> list[FavorTokenDetails]:
    """The holder's ``count`` unredeemed tokens issued by ``org``, locked (#3466).

    Generalizes ``_resolve_unredeemed_hare``'s (``world/npc_services/effects.py``)
    single-token pattern to N, for rites that price a voice at more than one Hare.
    Mirrors its ``select_for_update()`` TOCTOU guard — the row lock serializes a
    concurrent caller behind this one's commit, so it either finds different tokens
    or raises. Must be called inside ``transaction.atomic()``; does not itself
    redeem anything (see ``redeem_favor_token``). Raises
    ``NoAvailableFavorTokenError`` when the holder has fewer than ``count`` such
    tokens — the caller does not consume the shortfall.
    """
    from world.npc_services.effects import NoAvailableFavorTokenError  # noqa: PLC0415

    tokens = list(
        _unredeemed_favor_tokens_queryset(sheet=sheet, org=org)
        .select_for_update()
        .order_by("pk")[:count]
    )
    if len(tokens) < count:
        raise NoAvailableFavorTokenError(org.name)
    return tokens


def get_or_create_economics(organization: Organization) -> OrgEconomicsProfile:
    economics, _ = OrgEconomicsProfile.objects.get_or_create(organization=organization)
    return economics


@transaction.atomic
def accrue_income_stream(stream: OrgIncomeStream) -> int:
    """One weekly cycle: the gross amasses in the uncollected pool (#930).

    No treasury transfer, no declaration — income never lands passively
    (ADR-0081). No cap either: an idle org's pool grows unusably while a
    hoarded pool concentrates collection risk. Returns the new pool value.
    Plain add, not F() — SharedMemoryModel instances must never hold a
    CombinedExpression.
    """
    if not stream.active:
        msg = "This income stream is inactive."
        raise ValidationError(msg)
    if stream.kind == IncomeStreamKind.LEVY:
        # A levy accrues nothing of its own (#4060 slice 3): the businesses under
        # it feed its pool as they accrue, through ``apply_levies`` below.
        return stream.uncollected_pool
    fields = ["uncollected_pool"]
    gross = stream.gross_amount
    if stream.kind == IncomeStreamKind.TERRITORY:
        # Held ground (#4060): the gross is the rung's land units times the base
        # rate times its multiplier, recomputed every cycle; the stored value is
        # only last cycle's figure for display.
        from world.societies.territory import territory_gross  # noqa: PLC0415

        gross = territory_gross(stream)
        stream.gross_amount = gross
        fields.append("gross_amount")
    # A domain holding's yield rides its domain's prosperity (#2238): a thriving
    # domain amasses more per cycle, a collapsed one (prosperity 0) nothing.
    # ``domain_holding`` is the reverse OneToOne — absent for non-domain streams.
    holding = stream.domain_holding_or_none
    if holding is not None:
        # ...and a development's level and standing (#4060 slice 2); a holding of
        # a sited kind that stands nowhere yet yields nothing until it is placed.
        gross = int(gross * holding.domain.income_multiplier * holding.yield_multiplier)
        # A standing edict adjusts the take (#2842) — Squeeze the Taxes
        # collects more this cycle; Bread and Circuses less.
        from world.societies.proclamations import active_edict  # noqa: PLC0415

        edict = active_edict(holding.domain_id)
        if edict is not None and edict.kind.income_gross_pct:
            gross = int(gross * (100 + edict.kind.income_gross_pct) / 100)
    # An open, surfaced org-target threat skims every stream the org runs
    # (#2837) — the org-leg symmetry of the domain crisis income malus.
    from world.societies.houses.crisis_services import (  # noqa: PLC0415
        org_crisis_income_factor,
    )

    gross = int(gross * org_crisis_income_factor(stream.organization))
    if holding is not None:
        # Every controller above the business takes its cut before it pools (#4060
        # slice 3): the Lord Mayor's tax and the gang's protection, both.
        from world.societies.levies import apply_levies  # noqa: PLC0415

        gross = apply_levies(stream, gross)
    stream.uncollected_pool = stream.uncollected_pool + gross
    stream.save(update_fields=fields)
    return stream.uncollected_pool


def process_income_stream(
    stream: OrgIncomeStream,
    amount: int,
    *,
    declared_amount: int | None = None,
) -> IncomeDeclaration:
    """Land ``amount`` collected coppers from one stream (#926, reshaped by #930).

    ``amount`` is this stream's share of a collection dispatch's landed
    aggregate — graft has already leaked off upstream (it hits the collected
    aggregate, not the weekly gross). The net mints into the org treasury via
    the audited transfer path; debt service and garnishments withhold at the
    source; an IncomeDeclaration records actual-vs-declared for obligation
    settlement. ``declared_amount`` defaults to the honest number —
    under-declaring is a deliberate caller action with discovery consequences.
    """
    if not stream.active:
        msg = "This income stream is inactive."
        raise ValidationError(msg)

    treasury = get_or_create_treasury(stream.organization)
    if amount > 0:
        transfer(
            amount=amount,
            reason=f"income: {stream.name}",
            to_treasury=treasury,
        )

    # Backstop only (#930): creditors normally collect at source from the
    # pools each week; this catches arrears the pools couldn't cover, biting
    # the landed amount before the money is "yours" (#927).
    _withhold_debt_service(stream, treasury, amount)

    declared = amount if declared_amount is None else declared_amount
    return IncomeDeclaration.objects.create(
        stream=stream,
        actual_amount=amount,
        declared_amount=declared,
    )


def _collection_band_pct(success_level: int) -> int | None:
    """Percent of the gathered pool that lands for this band; None = catastrophe."""
    from world.currency.constants import COLLECTION_BAND_PCTS  # noqa: PLC0415

    for floor, pct in COLLECTION_BAND_PCTS:
        if success_level >= floor:
            return pct
    return None


def _collection_target_difficulty(streams: list[OrgIncomeStream], level: int) -> int:
    """Difficulty of the collection run from local order/crime (#696 item 1).

    The run is as hard as its worst stop: for each stream with an authored
    ``area``, net pressure = area CRIME total - area ORDER total
    (``area_stat_total`` — the bare-area read that closed the old "cascade
    reads rooms" blocker); the max across streams moves Normal at ``level``,
    each point a tenth of a level, held between Trivial and Harrowing (#5405).
    PLACEHOLDER tuning: a tenth per point and worst-stop-wins are first
    guesses — revisit with real turf-war stat magnitudes.
    """
    from world.checks.services import load_difficulty_tables  # noqa: PLC0415
    from world.locations.services import area_order_difficulty  # noqa: PLC0415

    # area_order_difficulty clamps monotonically, so the worst stop's difficulty
    # is the max of the per-stop difficulties; a run with no located stop is a
    # quiet run at Normal (#696 gap 8 factored the derivation out).
    tables = load_difficulty_tables()
    difficulties = [
        area_order_difficulty(stream.area, level, tables)
        for stream in streams
        if stream.area_id is not None
    ]
    return max(difficulties) if difficulties else area_order_difficulty(None, level, tables)


@transaction.atomic
def collect_org_income(
    *, organization: Organization, character, success_level_override: int | None = None
) -> CollectionResult:
    """One active collection dispatch across every pooled stream of ``organization`` (#930).

    The collector gathers the org's whole uncollected aggregate (pools zero
    the moment the attempt happens — the money left with the collector), then
    a Tax Collection check decides how much arrives: the outcome band scales
    the aggregate, graft leaks its percentage off the *collected* amount, and
    the net rides the per-stream landing path (debt withholding, garnishment,
    declarations) proportionally to each stream's share. Catastrophe lands
    nothing — the pool is simply gone, and the collector-incident encounter is
    a combat-domain follow-up seam. Collector competence is a flat PLACEHOLDER
    input until improvable agent stats (#672) exist. The check's target
    difficulty reads local order/crime off the streams' authored ``area`` FK
    (see ``_collection_target_difficulty``, #696). ``success_level_override``
    lets a caller that already resolved the run's outcome elsewhere (a
    mission's terminal grade) skip the check entirely and band on that grade
    instead (#696 item 2).
    """
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.currency.constants import TAX_COLLECTION_CHECK_NAME  # noqa: PLC0415
    from world.scenes.level_services import level_for_character_scene  # noqa: PLC0415

    streams = list(
        OrgIncomeStream.objects.filter(
            organization=organization, active=True, uncollected_pool__gt=0
        )
    )
    # #1826 — a lying-low member's rackets run short-handed: CRIME_KICKUP
    # pools in that area are docked before the gather (the take never existed).
    from world.currency.constants import IncomeStreamKind  # noqa: PLC0415
    from world.justice.constants import LIE_LOW_CRIME_MALUS_PCT  # noqa: PLC0415
    from world.justice.lifecycle import crime_collection_malus_applies  # noqa: PLC0415

    for stream in streams:
        if stream.kind == IncomeStreamKind.CRIME_KICKUP and crime_collection_malus_applies(
            organization, stream.area
        ):
            stream.uncollected_pool -= stream.uncollected_pool * LIE_LOW_CRIME_MALUS_PCT // 100
    gathered = sum(stream.uncollected_pool for stream in streams)
    # Materials ride the same dispatch (Build 0b): a mine may have accrued materials but no
    # coin, so the empty-gate must consider the org's pending material pools too.
    from world.items.gems.collection import (  # noqa: PLC0415
        collect_org_materials,
        org_has_pending_materials,
    )

    has_pending_materials = org_has_pending_materials(organization)
    if gathered <= 0 and not has_pending_materials:
        msg = "There is nothing waiting to be collected."
        raise ValidationError(msg)
    shares = {stream.pk: stream.uncollected_pool for stream in streams}
    for stream in streams:
        stream.uncollected_pool = 0
        stream.save(update_fields=["uncollected_pool"])

    check_type = CheckType.objects.filter(name__iexact=TAX_COLLECTION_CHECK_NAME).first()
    success_level = 0  # unseeded world: every collection is an unremarkable partial
    if success_level_override is not None:
        # Mission-graded collection (#696 item 2): the run already happened as
        # authored mission content; its terminal outcome supplies the grade.
        success_level = success_level_override
    elif check_type is not None:
        result = perform_check_with_modifiers(
            character,
            check_type,
            target_difficulty=_collection_target_difficulty(
                streams, level_for_character_scene(character)
            ),
        )
        success_level = result.success_level

    collector_sheet = character.character_sheet
    economics = get_or_create_economics(organization)
    pct = _collection_band_pct(success_level)
    if pct is None:
        # Catastrophe: the collector never made it back — coin and materials alike are gone.
        materials = collect_org_materials(
            organization=organization,
            collector_sheet=collector_sheet,
            band_pct=None,
            graft_pct=economics.graft_pct,
        )
        return CollectionResult(
            gathered=gathered,
            landed=0,
            graft_leak=0,
            success_level=success_level,
            catastrophe=True,
            stones_lost=materials.stones_lost,
        )

    collected = gathered * pct // 100
    graft_leak = collected * economics.graft_pct // 100
    net = collected - graft_leak

    # Land per stream, proportional to each pool's share of the gather, so
    # declarations/obligations stay per-stream. Remainder rides the last row.
    landed_total = 0
    for index, stream in enumerate(streams):
        if index < len(streams) - 1:
            share = net * shares[stream.pk] // gathered
        else:
            share = net - landed_total
        landed_total += share
        process_income_stream(stream, share)

    # Materials ride the same band + graft into the house stock / the collector's hands.
    materials = collect_org_materials(
        organization=organization,
        collector_sheet=collector_sheet,
        band_pct=pct,
        graft_pct=economics.graft_pct,
    )
    return CollectionResult(
        gathered=gathered,
        landed=net,
        graft_leak=graft_leak,
        success_level=success_level,
        material_value_landed=materials.common_value_landed,
        landed_by_category=materials.landed_by_category,
        stones_delivered=materials.stones_delivered,
        stones_lost=materials.stones_lost,
    )


def _income_for(character_sheet, amount: int) -> int:
    """``amount`` after the character's income lever (#4394), floored at 0.

    The one reader of the ``income`` category: every payout a character personally collects
    (the house allowance, an asset collection) passes through here, so a distinction's
    ``-20 income`` means 80 of every 100. Treasury and organization flows are untouched: the
    lever is about what reaches a person's purse.
    """
    from world.mechanics.constants import (  # noqa: PLC0415
        INCOME_CATEGORY_NAME,
        INCOME_TARGET_NAME,
    )
    from world.mechanics.levers import lever_total, scale_by_percent  # noqa: PLC0415

    return scale_by_percent(
        amount, lever_total(character_sheet, INCOME_CATEGORY_NAME, INCOME_TARGET_NAME), floor=0
    )


@transaction.atomic
def distribute_allowance(*, organization: Organization, surplus: int) -> AllowanceResult:
    """Auto-split a share of ``surplus`` among the org's active piloted members (#2540).

    The **non-discretionary allowance** rail — the head cannot withhold it. Meant to fire off the
    collection event (the future domain dispatch calls ``collect_org_income`` then this with the
    net as ``surplus``), so the baseline reaches players without anyone having to coerce the head.
    A PLACEHOLDER share (``ALLOWANCE_SURPLUS_PCT``) of surplus splits equally among members whose
    account logged in within ``ACTIVE_WEEK_LOGIN_DAYS`` — pure NPCs have no tenure holder and are
    excluded for free, and a member is paid once even across multiple member personas. Paid from
    the treasury (where the collected surplus sits); the pool is capped at the treasury balance so
    it never overdraws. Whole-copper division; the remainder simply stays in the treasury.
    """
    if surplus <= 0:
        return AllowanceResult(total_distributed=0, per_member=0, member_count=0)
    treasury = get_or_create_treasury(organization)
    # Read the balance under the same row lock the transfers below take, so a concurrent
    # withdrawal can't shrink it between the pool cap and the payouts (which would abort
    # the whole distribution instead of distributing the smaller pool).
    treasury = OrganizationTreasury.objects.select_for_update().get(pk=treasury.pk)
    pool = min(surplus * ALLOWANCE_SURPLUS_PCT // 100, treasury.balance)
    if pool <= 0:
        return AllowanceResult(total_distributed=0, per_member=0, member_count=0)

    cutoff = timezone.now() - timedelta(days=ACTIVE_WEEK_LOGIN_DAYS)
    active_sheets = _active_allowance_sheets(organization, cutoff)
    if not active_sheets:
        return AllowanceResult(total_distributed=0, per_member=0, member_count=0)

    per_member = pool // len(active_sheets)
    if per_member <= 0:
        return AllowanceResult(total_distributed=0, per_member=0, member_count=len(active_sheets))
    # #4394: the income lever scales what each member collects (a Gambler collects less
    # of the same share); ``per_member`` stays the house's even split. The pool is the
    # ceiling, and it is the bonus that bends to it, never a plain share: every member is
    # paid up to their split first, then whatever the split left on the table (the
    # Gamblers' shortfall, the whole-copper remainder) tops up the members whose lever
    # asked for more, in membership order, until the pool is spent. An overdraw would
    # abort the whole levy with "Insufficient funds".
    scaled = {sheet.pk: _income_for(sheet, per_member) for sheet in active_sheets.values()}
    payouts = {pk: min(amount, per_member) for pk, amount in scaled.items()}
    leftover = pool - sum(payouts.values())
    for pk, amount in scaled.items():
        if leftover <= 0:
            break
        bonus = min(amount - payouts[pk], leftover)
        if bonus > 0:
            payouts[pk] += bonus
            leftover -= bonus
    distributed = 0
    for sheet in active_sheets.values():
        amount = payouts[sheet.pk]
        if amount <= 0:
            continue
        transfer(
            amount=amount,
            reason="house allowance",
            from_treasury=treasury,
            to_purse=get_or_create_purse(sheet),
        )
        distributed += amount
    return AllowanceResult(
        total_distributed=distributed, per_member=per_member, member_count=len(active_sheets)
    )


@transaction.atomic
def distribute_material_allowance(
    *, organization: Organization, landed_by_category: list[tuple[MaterialCategory, int]]
) -> MaterialAllowanceResult:
    """Auto-split a share of newly landed materials among active piloted members (#2540 slice 2).

    "The crafting draw" — the materials analogue of ``distribute_allowance``. Rides the
    same non-discretionary rail and the same active-piloted population
    (``_active_allowance_sheets``), but the pool is a PLACEHOLDER share
    (``MATERIALS_ALLOWANCE_PCT``) of what a collection just landed **per category**
    rather than treasury coin surplus. For each ``(material_category, landed)``: the
    member pool is ``landed * MATERIALS_ALLOWANCE_PCT // 100``, split evenly
    (``per_member = member_pool // len(active_sheets)``, whole-value division — the
    floor remainder stays in the house's ``OrgMaterialStock``). The stock is debited by
    exactly the total actually credited (``per_member * member_count``), read under
    ``select_for_update`` and capped at the stock's current value so a race with a
    concurrent spend can never drive it negative — capping recomputes ``per_member``
    down from the capped total so no member is credited more than the stock actually
    gives up. A category with nothing landed is skipped; a missing stock row (shouldn't
    happen — the collection that produced ``landed_by_category`` just credited it) is
    skipped rather than created negative.
    """
    from world.items.gems.buckets import credit_materials  # noqa: PLC0415
    from world.items.materials_models import OrgMaterialStock  # noqa: PLC0415

    if not landed_by_category:
        return MaterialAllowanceResult(total_by_category=[], member_count=0)

    cutoff = timezone.now() - timedelta(days=ACTIVE_WEEK_LOGIN_DAYS)
    active_sheets = _active_allowance_sheets(organization, cutoff)
    if not active_sheets:
        return MaterialAllowanceResult(total_by_category=[], member_count=0)
    member_count = len(active_sheets)

    total_by_category: list[tuple[MaterialCategory, int]] = []
    for material_category, landed in landed_by_category:
        if landed <= 0:
            continue
        member_pool = landed * MATERIALS_ALLOWANCE_PCT // 100
        per_member = member_pool // member_count
        if per_member <= 0:
            continue
        stock = (
            OrgMaterialStock.objects.select_for_update()
            .filter(organization=organization, material_category=material_category)
            .first()
        )
        if stock is None:
            continue
        capped_total = min(per_member * member_count, stock.value)
        per_member = capped_total // member_count
        if per_member <= 0:
            continue
        credited_total = per_member * member_count
        for sheet in active_sheets.values():
            credit_materials(sheet, material_category, per_member)
        stock.value -= credited_total
        stock.save(update_fields=["value"])
        total_by_category.append((material_category, credited_total))

    return MaterialAllowanceResult(total_by_category=total_by_category, member_count=member_count)


@transaction.atomic
def auto_sell_excess_materials(*, organization: Organization) -> int:
    """Liquidate any ``OrgMaterialStock`` row over ``MATERIAL_AUTO_SELL_THRESHOLD`` (#2540 slice 2).

    The org-level analogue of ``market.sell_materials`` — a house dumps material surplus it
    has no use for rather than let it accumulate unbounded, since nothing else in the game
    currently spends from an org's stock besides the materials allowance leg. Called at the
    END of ``collect_and_distribute`` (rides the piloted collection event, not the cron).
    For each category over threshold, ``excess = value - MATERIAL_AUTO_SELL_THRESHOLD``
    sells at the stock row's own house-set ``asking_price_pct`` (#696 gap 6 - this is
    the ONE liquidation path, and the asking price is its rate; the row defaults to the
    old fixed rate, so an unpriced stock liquidates exactly as before) into the
    treasury, writing one ``OrgMaterialLedgerEntry`` SALE row per category sold. Rows
    read/debited under ``select_for_update`` - the same locking discipline the materials
    allowance leg uses, since both debit the same stock table and must not race each
    other negative. A category whose excess is too small for its rate to round up to a
    single copper is left alone (never debit stock for zero coppers, mirroring the
    allowance leg's own zero-guard) - an asking price of 0 therefore means "never
    sell"; a stock at or under the threshold never sells anything. Each category
    liquidates independently - a tiny excess in one never blocks another's sale.
    Returns the total coppers minted to the treasury (0 when nothing sold).
    """
    from world.items.constants import OrgMaterialLedgerKind  # noqa: PLC0415
    from world.items.materials_models import (  # noqa: PLC0415
        OrgMaterialLedgerEntry,
        OrgMaterialStock,
    )

    treasury = get_or_create_treasury(organization)
    total_coins = 0
    stocks = OrgMaterialStock.objects.select_for_update().filter(
        organization=organization, value__gt=MATERIAL_AUTO_SELL_THRESHOLD
    )
    for stock in stocks:
        excess = stock.value - MATERIAL_AUTO_SELL_THRESHOLD
        coins = excess * stock.asking_price_pct // 100
        if coins <= 0:
            continue
        stock.value -= excess
        stock.save(update_fields=["value"])
        transfer(
            amount=coins,
            reason=f"auto-sold surplus: {stock.material_category.name}",
            to_treasury=treasury,
        )
        OrgMaterialLedgerEntry.objects.create(
            organization=organization,
            material_category=stock.material_category,
            kind=OrgMaterialLedgerKind.SALE,
            value=excess,
        )
        total_coins += coins
    return total_coins


@transaction.atomic
def service_debt_principal(*, organization: Organization, basis: int) -> int:
    """Pay a flat share of ``basis`` (the collection's gross) toward debt principal.

    The debt-first leg of the distribution dispatch (#2540, ruled 2026-07-20): a
    mandatory ``DEBT_PRINCIPAL_GROSS_PCT`` of gross goes to creditors BEFORE the member
    allowance draws anything — like an allowance the head cannot withhold, owed to the
    bank instead of the members. Complements the weekly at-source ARREARS withholding
    (#927 — interest); this pays PRINCIPAL, oldest debt first (PLACEHOLDER ordering),
    capped by each principal and the treasury balance. ``diverting`` debts are skipped
    (the cheat routes income past servicing — arrears balloon, discovery is story).
    A debt paid to zero deactivates. Returns the total coppers paid.
    """
    target = basis * DEBT_PRINCIPAL_GROSS_PCT // 100
    if target <= 0:
        return 0
    treasury = get_or_create_treasury(organization)
    paid_total = 0
    debts = DebtInstrument.objects.filter(
        debtor_organization=organization, active=True, diverting=False, principal__gt=0
    ).order_by("created_at")
    for debt in debts:
        if paid_total >= target:
            break
        treasury.refresh_from_db(fields=["balance"])
        payment = min(target - paid_total, debt.principal, treasury.balance)
        if payment <= 0:
            break
        transfer(
            amount=payment,
            reason=f"debt principal: {debt.creditor_organization.name}",
            from_treasury=treasury,
            to_treasury=get_or_create_treasury(debt.creditor_organization),
        )
        debt.principal -= payment
        if debt.principal == 0:
            debt.active = False
        debt.save(update_fields=["principal", "active"])
        paid_total += payment
    return paid_total


def collect_and_distribute(
    *, organization: Organization, character, success_level_override: int | None = None
) -> DistributionResult:
    """The full collection-distribution dispatch (#2540, ruled 2026-07-20).

    Sequence: ``collect_org_income`` (the active piloted collection — band, graft,
    catastrophe, gems all as before) → ``service_debt_principal`` (the mandatory
    debt-first share of GROSS) → ``distribute_allowance`` on the post-debt remainder
    of what actually landed → ``distribute_material_allowance`` (#2540 slice 2, "the
    crafting draw") on the materials the same collection landed per category →
    ``auto_sell_excess_materials`` (#2540 slice 2) liquidating whatever the house's
    ``OrgMaterialStock`` is still sitting on above threshold, per category, into the
    treasury — always LAST, so it only ever sells what the allowance leg didn't already
    draw down. Each phase is independently atomic (a later phase's failure never claws
    back an earlier one, mirroring ``run_weekly_economy``); the remainder after the coin
    allowance simply stays in the treasury, and the remainder after the materials
    allowance (and any auto-sale) stays in ``OrgMaterialStock``. ``success_level_override``
    passes straight through to ``collect_org_income`` for a caller (a route-graded task
    landing) that already resolved the run's outcome elsewhere and skips the check.
    """
    collection = collect_org_income(
        organization=organization,
        character=character,
        success_level_override=success_level_override,
    )
    # A catastrophe landed nothing — this collection funds no debt service (old treasury
    # funds are not clawed; the creditor's share rides actual collections only).
    basis = 0 if collection.catastrophe else collection.gathered
    debt_paid = service_debt_principal(organization=organization, basis=basis)
    surplus = max(0, collection.landed - debt_paid)
    allowance = distribute_allowance(organization=organization, surplus=surplus)
    material_allowance = distribute_material_allowance(
        organization=organization, landed_by_category=collection.landed_by_category
    )
    auto_sold = auto_sell_excess_materials(organization=organization)
    return DistributionResult(
        collection=collection,
        debt_principal_paid=debt_paid,
        allowance=allowance,
        material_allowance=material_allowance,
        auto_sold=auto_sold,
    )


@transaction.atomic
def collect_asset_income(*, asset, character_sheet) -> CollectionResult:
    """One active collection of a personal asset's accumulated income (#2294).

    Mirrors ``collect_org_income`` but for a single NPCAsset's pool: zeros
    the pool (the money left with the collector), rolls a Tax Collection
    check, applies the outcome band, and lands the net in the collector's
    CharacterPurse via ``transfer`` (null source = mint). No graft — graft
    is an org-level corruption concept that doesn't apply to a personal
    asset. Catastrophe loses the entire pool.

    Args:
        asset: The NPCAsset whose ``uncollected_pool`` is being collected.
        character_sheet: The CharacterSheet of the PC collecting.

    Returns:
        CollectionResult with gathered, landed, and catastrophe info.

    Raises:
        ValidationError: If the pool is empty (nothing to collect).
    """
    from world.checks.gm_words import gm_word_difficulty  # noqa: PLC0415
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.currency.constants import TAX_COLLECTION_CHECK_NAME  # noqa: PLC0415
    from world.scenes.action_constants import DifficultyChoice  # noqa: PLC0415
    from world.scenes.level_services import level_for_character_scene  # noqa: PLC0415

    gathered = asset.uncollected_pool
    if gathered <= 0:
        msg = "There is nothing waiting to be collected."
        raise ValidationError(msg)
    asset.uncollected_pool = 0
    asset.save(update_fields=["uncollected_pool"])

    check_type = CheckType.objects.filter(name__iexact=TAX_COLLECTION_CHECK_NAME).first()
    success_level = 0  # unseeded world: every collection is an unremarkable partial
    if check_type is not None:
        character = character_sheet.character
        result = perform_check_with_modifiers(
            character,
            check_type,
            target_difficulty=gm_word_difficulty(
                DifficultyChoice.NORMAL, level_for_character_scene(character)
            ),
        )
        success_level = result.success_level

    pct = _collection_band_pct(success_level)
    if pct is None:
        # Catastrophe: the money never made it to the collector.
        return CollectionResult(
            gathered=gathered, landed=0, graft_leak=0, success_level=success_level, catastrophe=True
        )

    # #4394: the income lever scales what the collector keeps of the landed net.
    net = _income_for(character_sheet, gathered * pct // 100)
    if net > 0:
        transfer(
            amount=net,
            reason="asset income collection",
            to_purse=get_or_create_purse(character_sheet),
        )
    return CollectionResult(
        gathered=gathered, landed=net, graft_leak=0, success_level=success_level
    )


@transaction.atomic
def improve_org_domain(*, organization: Organization, character) -> ImprovementResult:
    """One domain-investment attempt (#930): Scholarship/Economics against the ledgers.

    Success raises every active stream's gross by ``IMPROVEMENT_GROSS_PCT``
    percent AND cracks graft down a step; a partial success only manages the
    crackdown; failure changes nothing (backfire texture is a later pass).
    All magnitudes PLACEHOLDER.
    """
    from world.checks.gm_words import gm_word_difficulty  # noqa: PLC0415
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.currency.constants import (  # noqa: PLC0415
        DOMAIN_INVESTMENT_CHECK_NAME,
        IMPROVEMENT_GRAFT_STEP,
        IMPROVEMENT_GROSS_PCT,
    )
    from world.scenes.action_constants import DifficultyChoice  # noqa: PLC0415
    from world.scenes.level_services import level_for_character_scene  # noqa: PLC0415

    check_type = CheckType.objects.filter(name__iexact=DOMAIN_INVESTMENT_CHECK_NAME).first()
    success_level = -1  # unseeded world: investment simply fails, nothing moves
    if check_type is not None:
        result = perform_check_with_modifiers(
            character,
            check_type,
            target_difficulty=gm_word_difficulty(
                DifficultyChoice.NORMAL, level_for_character_scene(character)
            ),
        )
        success_level = result.success_level

    economics = get_or_create_economics(organization)
    gross_raised = False
    graft_cracked = False
    if success_level >= 0:
        new_graft = max(GRAFT_FLOOR_PCT, economics.graft_pct - IMPROVEMENT_GRAFT_STEP)
        graft_cracked = new_graft != economics.graft_pct
        economics.graft_pct = new_graft
        economics.save(update_fields=["graft_pct"])
    if success_level >= 1:
        for stream in OrgIncomeStream.objects.filter(organization=organization, active=True):
            bump = stream.gross_amount * IMPROVEMENT_GROSS_PCT // 100
            if bump > 0:
                stream.gross_amount = stream.gross_amount + bump
                stream.save(update_fields=["gross_amount"])
                gross_raised = True
    return ImprovementResult(
        success_level=success_level,
        gross_raised=gross_raised,
        graft_cracked=graft_cracked,
        new_graft_pct=economics.graft_pct,
    )


@transaction.atomic
def settle_obligations(organization: Organization) -> list[CurrencyTransfer]:
    """Settle all active obligations against unsettled declared income (#926).

    One mechanic for tithes, taxes, and dues: each obligation takes its
    percent of the org's unsettled DECLARED total, treasury→treasury.
    Declarations are marked settled afterward, so each is obligated once.
    """
    declarations = list(
        IncomeDeclaration.objects.filter(
            stream__organization=organization,
            settled=False,
        )
    )
    declared_total = sum(d.declared_amount for d in declarations)
    if declared_total == 0:
        return []

    transfers: list[CurrencyTransfer] = []
    from_treasury = get_or_create_treasury(organization)
    for obligation in OrgObligation.objects.filter(from_organization=organization, active=True):
        amount = declared_total * obligation.percent // 100
        if amount == 0:
            continue
        transfers.append(
            transfer(
                amount=amount,
                reason=f"obligation: {obligation.name}",
                from_treasury=from_treasury,
                to_treasury=get_or_create_treasury(obligation.to_organization),
            )
        )

    IncomeDeclaration.objects.filter(pk__in=[d.pk for d in declarations]).update_with_reason(
        reason="issue #3817: intentional atomic write", settled=True
    )
    return transfers


@transaction.atomic
def record_contribution(
    *,
    persona: Persona,
    organization: Organization,
    amount: int,
    reason: str = "",
) -> ContributionRecord:
    """A member pays into the org treasury, on the books (#926).

    Moves purse→treasury through the audited path and writes the
    ContributionRecord the management screen and tithes consume.
    """
    purse = get_or_create_purse(persona.character_sheet)
    ledger_row = transfer(
        amount=amount,
        reason=f"contribution: {organization.name}",
        from_purse=purse,
        to_treasury=get_or_create_treasury(organization),
    )
    return ContributionRecord.objects.create(
        persona=persona,
        organization=organization,
        amount=amount,
        reason=reason,
        transfer=ledger_row,
    )


@transaction.atomic
def treat_servants(
    organization: Organization,
    *,
    payment: int,
    graft_reduction: int,
) -> OrgEconomicsProfile:
    """Spend treasury money treating servants to buy graft down (#926).

    A sink that buys efficiency: the payment leaves the world (null
    destination), and graft drops by ``graft_reduction`` — floored above
    zero by doctrine. Pricing curves are content; callers decide what a
    point costs.
    """
    if graft_reduction <= 0:
        msg = "Graft reduction must be positive."
        raise ValidationError(msg)

    treasury = get_or_create_treasury(organization)
    transfer(
        amount=payment,
        reason="treating servants",
        from_treasury=treasury,
    )
    economics = get_or_create_economics(organization)
    economics.graft_pct = max(GRAFT_FLOOR_PCT, economics.graft_pct - graft_reduction)
    economics.save(update_fields=["graft_pct"])
    return economics


@transaction.atomic
def extend_loan(
    *,
    creditor: Organization,
    debtor: Organization,
    principal: int,
    interest_bps_monthly: int = 50,
    fiat: bool = False,
) -> DebtInstrument:
    """Create a loan: principal moves creditor→debtor, instrument records it (#927).

    ``fiat`` mints the principal instead of drawing the creditor's treasury —
    for NPC moneylenders whose books exist only as fiction (Blighton's vaults
    are not a player-visible balance).
    """
    transfer(
        amount=principal,
        reason=f"loan principal: {creditor.name}",
        from_treasury=None if fiat else get_or_create_treasury(creditor),
        to_treasury=get_or_create_treasury(debtor),
    )
    return DebtInstrument.objects.create(
        debtor_organization=debtor,
        creditor_organization=creditor,
        principal=principal,
        interest_bps_monthly=interest_bps_monthly,
    )


def accrue_monthly_interest(organization: Organization) -> int:
    """One month's interest lands in arrears (#927). Returns total accrued.

    No money moves here — arrears are withheld from incomes at the source
    by ``process_income_stream``. Run by the monthly cron (#932).
    """
    total = 0
    for debt in DebtInstrument.objects.filter(debtor_organization=organization, active=True):
        interest = debt.monthly_interest
        if interest <= 0:
            continue
        debt.arrears += interest
        debt.save(update_fields=["arrears"])
        total += interest
    return total


def _service_debts_from_pools(organization: Organization) -> int:
    """Weekly at-source debt service (#930): the creditor collects from the pools.

    Apostate's asymmetry rule: automatic LOSS is fine, automatic gain is not —
    so while income never lands passively (ADR-0081), contractual debt service
    deducts from the amassing pools every cycle without the debtor lifting a
    finger. Oldest debt first, capped at what the pools hold (over-leverage
    bottoms at empty pools, never seizure); ``diverting`` debts are skipped —
    that money pools whole, the arrears keep growing, and discovery stays the
    player-facing risk loop. Pool money is off-ledger, so the creditor-side
    transfer is mint-shaped (the same way landing mints at collection).
    Returns coppers serviced.
    """
    debts = list(
        DebtInstrument.objects.filter(
            debtor_organization=organization,
            active=True,
            diverting=False,
            arrears__gt=0,
        ).order_by("created_at")
    )
    if not debts:
        return 0
    streams = list(
        OrgIncomeStream.objects.filter(
            organization=organization, active=True, uncollected_pool__gt=0
        )
    )
    available = sum(stream.uncollected_pool for stream in streams)
    if available <= 0:
        return 0
    paid_total = 0
    for debt in debts:
        if available <= 0:
            break
        payment = min(debt.arrears, available)
        transfer(
            amount=payment,
            reason=f"debt service at source: {debt.creditor_organization.name}",
            to_treasury=get_or_create_treasury(debt.creditor_organization),
        )
        debt.arrears -= payment
        debt.save(update_fields=["arrears"])
        available -= payment
        paid_total += payment
    remaining = paid_total
    for stream in streams:
        take = min(stream.uncollected_pool, remaining)
        if take > 0:
            stream.uncollected_pool = stream.uncollected_pool - take
            stream.save(update_fields=["uncollected_pool"])
            remaining -= take
        if remaining <= 0:
            break
    return paid_total


def _service_contract_liens_from_pools(organization: Organization) -> int:
    """Weekly at-source lien service (#930 unification of #928's garnishment).

    A defaulted notarized contract's lien (agreed at signing) takes its percent
    of the liened stream's fresh gross straight out of the pool — the same
    before-the-debtor-touches-it path as debt service. There is no separate
    landing-time garnishment machinery. Capped at what the pool holds.
    Returns coppers diverted.
    """
    diverted = 0
    liens = Contract.objects.filter(
        garnish_stream__organization=organization,
        status=ContractStatus.DEFAULTED,
        garnish_percent__gt=0,
    ).select_related("garnish_stream")
    for lien in liens:
        stream = lien.garnish_stream
        if not stream.active or stream.uncollected_pool <= 0:
            continue
        amount = min(stream.uncollected_pool, stream.gross_amount * lien.garnish_percent // 100)
        if amount <= 0:
            continue
        defaulter_is_proposer = lien.proposer_organization_id == stream.organization_id
        to_purse, to_treasury = _party_accounts(lien, proposer=not defaulter_is_proposer)
        transfer(
            amount=amount,
            reason=f"lien service at source: {lien.title}",
            to_purse=to_purse,
            to_treasury=to_treasury,
        )
        stream.uncollected_pool = stream.uncollected_pool - amount
        stream.save(update_fields=["uncollected_pool"])
        diverted += amount
    return diverted


def _withhold_debt_service(
    stream: OrgIncomeStream, treasury: OrganizationTreasury, available: int
) -> int:
    """Pay down arrears at the income source (#927). Returns coppers withheld.

    Oldest debt first; capped at the income available — over-leverage
    bottoms out at zero spendable income, never seizure. Diverting debts
    are skipped: that money reaches the books whole, the arrears keep
    growing, and discovery is the player-facing risk loop.
    """
    withheld = 0
    debts = DebtInstrument.objects.filter(
        debtor_organization=stream.organization,
        active=True,
        diverting=False,
        arrears__gt=0,
    ).order_by("created_at")
    for debt in debts:
        if available <= 0:
            break
        payment = min(debt.arrears, available)
        transfer(
            amount=payment,
            reason=f"debt service: {debt.creditor_organization.name}",
            from_treasury=treasury,
            to_treasury=get_or_create_treasury(debt.creditor_organization),
        )
        debt.arrears -= payment
        debt.save(update_fields=["arrears"])
        available -= payment
        withheld += payment
    return withheld


@transaction.atomic
def repay_principal(debt: DebtInstrument, amount: int) -> CurrencyTransfer:
    """Pay down (or off) a debt's principal, treasury→treasury (#927)."""
    if amount <= 0 or amount > debt.principal:
        msg = "Repayment must be positive and at most the outstanding principal."
        raise ValidationError(msg)
    row = transfer(
        amount=amount,
        reason=f"loan repayment: {debt.creditor_organization.name}",
        from_treasury=get_or_create_treasury(debt.debtor_organization),
        to_treasury=get_or_create_treasury(debt.creditor_organization),
    )
    debt.principal -= amount
    update_fields = ["principal"]
    if debt.principal == 0:
        debt.active = False
        update_fields.append("active")
    debt.save(update_fields=update_fields)
    return row


def _party_accounts(
    contract: Contract, *, proposer: bool
) -> tuple[CharacterPurse | None, OrganizationTreasury | None]:
    """Resolve one contract side to its money container (purse XOR treasury)."""
    persona = contract.proposer_persona if proposer else contract.counterparty_persona
    organization = (
        contract.proposer_organization if proposer else contract.counterparty_organization
    )
    if persona is not None:
        return get_or_create_purse(persona.character_sheet), None
    if organization is None:  # pragma: no cover - DB constraint guards this
        msg = "Contract side has no party."
        raise ValidationError(msg)
    return None, get_or_create_treasury(organization)


@transaction.atomic
def sign_contract(contract: Contract) -> Contract:
    """The consent moment (#928): counterparty accepts the fixed terms.

    Terms, stakes, and the default-consequence menu must already be on the
    row — nothing about the deal may change after consent. Notarized
    contracts charge the notary fee (a sink) from the proposer's side and
    require a notary org. Handshakes activate with no machinery.
    """
    if contract.status != ContractStatus.PROPOSED:
        msg = "Only a proposed contract can be signed."
        raise ValidationError(msg)
    if contract.formality == ContractFormality.NOTARIZED:
        if contract.notary_organization is None:
            msg = "Notarized contracts need a notary organization."
            raise ValidationError(msg)
        purse, treasury = _party_accounts(contract, proposer=True)
        transfer(
            amount=NOTARY_FEE_COPPERS,
            reason=f"notary fee: {contract.title}",
            from_purse=purse,
            from_treasury=treasury,
        )
    contract.status = ContractStatus.ACTIVE
    contract.signed_at = timezone.now()
    contract.save(update_fields=["status", "signed_at"])
    return contract


def _pay_contract_term(contract: Contract, term: ContractTerm) -> CurrencyTransfer | None:
    """Pay one term payer→payee; None on insufficient funds (a miss)."""
    from_purse, from_treasury = _party_accounts(contract, proposer=term.payer_is_proposer)
    to_purse, to_treasury = _party_accounts(contract, proposer=not term.payer_is_proposer)
    try:
        return transfer(
            amount=term.amount,
            reason=f"contract: {contract.title}",
            from_purse=from_purse,
            from_treasury=from_treasury,
            to_purse=to_purse,
            to_treasury=to_treasury,
        )
    except ValidationError:
        return None


@transaction.atomic
def settle_contract_cycle(contract: Contract) -> list[CurrencyTransfer]:
    """Run one settlement cycle for an ACTIVE notarized contract (#928).

    Due terms (unfulfilled one-shots + all recurring) pay payer→payee. A
    funds-short cycle counts one miss; CONTRACT_DEFAULT_AFTER_MISSES
    consecutive misses flips the contract DEFAULTED — activating the agreed
    consequence menu (the garnishment lien is enforced by
    process_income_stream; collateral/reputation are story content). When
    no recurring terms remain and every one-shot is fulfilled, the
    contract COMPLETES. Handshake contracts are never settled — RP only.
    """
    if not contract.is_enforced:
        msg = "Handshake contracts are not enforced by the system."
        raise ValidationError(msg)
    if contract.status != ContractStatus.ACTIVE:
        msg = "Only active contracts settle."
        raise ValidationError(msg)

    transfers: list[CurrencyTransfer] = []
    missed = False
    terms = list(contract.payment_terms.all())
    for term in terms:
        if term.fulfilled and not term.recurring:
            continue
        row = _pay_contract_term(contract, term)
        if row is None:
            missed = True
            continue
        transfers.append(row)
        if not term.recurring:
            term.fulfilled = True
            term.save(update_fields=["fulfilled"])

    _update_contract_status(contract, terms=terms, missed=missed)
    return transfers


def _update_contract_status(contract: Contract, *, terms: list[ContractTerm], missed: bool) -> None:
    """Advance miss counters / default / completion after a settlement pass."""
    if missed:
        contract.consecutive_missed += 1
        update_fields = ["consecutive_missed"]
        if contract.consecutive_missed >= CONTRACT_DEFAULT_AFTER_MISSES:
            contract.status = ContractStatus.DEFAULTED
            update_fields.append("status")
        contract.save(update_fields=update_fields)
        return

    if contract.consecutive_missed:
        contract.consecutive_missed = 0
        contract.save(update_fields=["consecutive_missed"])

    has_recurring = any(t.recurring for t in terms)
    all_oneshots_done = all(t.fulfilled for t in terms if not t.recurring)
    if not has_recurring and all_oneshots_done:
        contract.status = ContractStatus.COMPLETED
        contract.save(update_fields=["status"])


@transaction.atomic
def run_weekly_employment(employment: CharacterEmployment, *, was_active: bool) -> int:
    """One week's automated wages for a held job (#929).

    The profession's AP allotment is locked first — spent from the pool
    exactly like adventuring AP would be, because it IS the AP you'd have
    adventured with. Wages mint on the AP actually reserved, and ONLY for
    a week the character was actively played (the activity signal comes
    from the weekly cron, #932). Returns coppers paid.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415

    if not employment.active or not was_active:
        return 0

    pool = ActionPointPool.get_or_create_for_character(employment.character_sheet.character)
    reserved = min(employment.profession.ap_reservation_weekly, pool.current)
    if reserved <= 0:
        return 0
    if not pool.spend(reserved):  # pragma: no cover - min() guards this
        return 0

    wages = reserved * employment.profession.wage_per_ap
    transfer(
        amount=wages,
        reason=f"wages: {employment.profession.name}",
        to_purse=get_or_create_purse(employment.character_sheet),
    )
    return wages


@transaction.atomic
def work_chore(employment: CharacterEmployment, *, ap_spent: int) -> int:
    """Active on-grid chore work (#929): spend AP now, roll, earn up to 2×.

    Rolls the profession's chore check through perform_check — character
    identity always matters. success_level maps to the wage multiplier
    (fail 1×, success 1.5×, strong success 2×). Returns coppers paid.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415

    if not employment.active:
        msg = "You do not hold that job."
        raise ValidationError(msg)
    if ap_spent <= 0:
        msg = "Chore work needs AP."
        raise ValidationError(msg)

    pool = ActionPointPool.get_or_create_for_character(employment.character_sheet.character)
    if not pool.spend(ap_spent):
        msg = "Not enough AP."
        raise ValidationError(msg)

    multiplier = CHORE_MULTIPLIER_FAIL
    if employment.profession.chore_check_type is not None:
        result = perform_check_with_modifiers(
            employment.character_sheet.character,
            employment.profession.chore_check_type,
        )
        if result.success_level >= 2:  # noqa: PLR2004 - chart success degrees
            multiplier = CHORE_MULTIPLIER_CRIT
        elif result.success_level >= 1:
            multiplier = CHORE_MULTIPLIER_SUCCESS

    wages = ap_spent * employment.profession.wage_per_ap * multiplier // 100
    if wages > 0:
        transfer(
            amount=wages,
            reason=f"chore wages: {employment.profession.name}",
            to_purse=get_or_create_purse(employment.character_sheet),
        )
    return wages


@transaction.atomic
def invest_in_business(business: Business, *, amount: int) -> Business:
    """Sink owner money into a venture (#929); investment raises the level."""
    if amount <= 0:
        msg = "Investment must be positive."
        raise ValidationError(msg)
    transfer(
        amount=amount,
        reason=f"investment: {business.name}",
        from_purse=get_or_create_purse(business.owner_persona.character_sheet),
    )
    business.invested += amount
    business.save(update_fields=["invested"])
    return business


@transaction.atomic
def run_business_week(business: Business, *, fortune: int) -> int:
    """One week's business result (#929). ``fortune`` is -100..100.

    The weekly cron supplies fortune (a roll, market events, story).
    Yield = level × base × (100 + fortune) / 100 − level × base, i.e.
    fortune IS the profit/loss percentage on the level's base turnover —
    a bad week (negative fortune) draws real money from the owner's purse.
    Returns signed coppers (negative = loss taken).
    """
    if not business.active:
        return 0
    fortune = max(-100, min(100, fortune))
    base = business.level * BUSINESS_BASE_WEEKLY_PER_LEVEL
    net = base * fortune // 100
    purse = get_or_create_purse(business.owner_persona.character_sheet)
    if net > 0:
        transfer(amount=net, reason=f"business profit: {business.name}", to_purse=purse)
    elif net < 0:
        loss = min(-net, purse.balance)  # can't lose money you don't have
        if loss > 0:
            transfer(amount=loss, reason=f"business loss: {business.name}", from_purse=purse)
        net = -loss
    return net


def run_weekly_economy() -> dict[str, int]:
    """The Sunday-rollover economy pass (#932, reshaped by #930). Per-phase counts.

    Order matters: interest accrues into arrears FIRST; then income streams
    pool their gross (never landing — ADR-0081); then at-source debt service
    deducts this week's arrears from the pools automatically (automatic loss
    is fine, automatic gain is not); then standing obligations (tithes, taxes,
    pact subsidies) settle against the declarations collection has recorded
    since the last pass (debts take their cut at source first, so a tithe is
    computed on what the org actually declared and landed; #4435); then
    notarized contracts settle; then employment wages pay for actively-played
    weeks; then businesses roll their fortune. Each phase isolates failures per row — one broken org
    never wedges the rollover.
    """
    # Dormancy first (#5069): a house nobody plays is stamped before anything accrues,
    # so its pools freeze this week, not next. Every phase logs the rows it touched and
    # its wall time, so the cost shows the week it starts to creep (the tick budget).
    phases = (
        ("dormant", _weekly_dormancy),
        ("interest", _weekly_interest_accrual),
        ("territory", _weekly_territory_streams),
        ("income", _weekly_income_streams),
        ("materials", _weekly_mine_accrual),
        ("assets", _weekly_asset_income),
        ("debt_service", _weekly_debt_service),
        ("obligations", _weekly_obligation_settlement),
        ("contracts", _weekly_contract_settlement),
        ("wages", _weekly_wages),
        ("businesses", _weekly_business_fortunes),
    )
    counts: dict[str, int] = {}
    for name, phase in phases:
        started = time.monotonic()
        counts[name] = phase()
        logger.info(
            "weekly economy: %s touched %d rows in %.2fs",
            name,
            counts[name],
            time.monotonic() - started,
        )
    return counts


def _weekly_dormancy() -> int:
    """Stamp every house with income and no played character dormant (#5069); the
    accrual phases below skip a dormant organization's side."""
    from world.societies.houses.dormancy import mark_dormant_houses  # noqa: PLC0415

    return mark_dormant_houses()


def _weekly_mine_accrual() -> int:
    """One weekly material-production cycle per configured holding (#2540 slice 2).

    Rides the same rollover as the coin pools: each holding's haul (across every
    BULK/GEM_MINE ``HoldingMaterialSource`` it carries) amasses UNCOLLECTED
    (``StreamMaterialPool`` / ``PendingRareFind``) and only an active collection
    dispatch delivers it (ADR-0081 — automatic loss is fine, automatic gain is not).
    Lazy import keeps currency free of an items dependency at load (FK direction).
    """
    from world.items.materials_production import accrue_holding_materials  # noqa: PLC0415
    from world.societies.houses.models import DomainHolding  # noqa: PLC0415

    # A holding whose payee is dormant (its own owner, or the land's owner when it has
    # none of its own) accrues nothing while nobody plays (#5069).
    count = 0
    holdings = (
        DomainHolding.objects.filter(material_sources__isnull=False)
        .exclude(owner_org__dormant_since__isnull=False)
        .exclude(owner_org__isnull=True, domain__owner_org__dormant_since__isnull=False)
        .distinct()
    )
    for holding in holdings:
        try:
            accrue_holding_materials(holding=holding)
            count += 1
        except Exception:
            logger.exception("weekly economy: material accrual failed for holding %s", holding.pk)
    return count


def _weekly_debt_service() -> int:
    """At-source creditor servicing for every owing org with pooled income (#930).

    One phase, one principle: debts AND defaulted-contract liens collect from
    the pools before the debtor can touch a copper.
    """
    count = 0
    debtor_ids = set(
        DebtInstrument.objects.filter(active=True, diverting=False, arrears__gt=0)
        .values_list("debtor_organization_id", flat=True)
        .distinct()
    )
    debtor_ids |= set(
        Contract.objects.filter(status=ContractStatus.DEFAULTED, garnish_percent__gt=0)
        .values_list("garnish_stream__organization_id", flat=True)
        .distinct()
    )
    from world.societies.models import Organization  # noqa: PLC0415

    for organization in Organization.objects.filter(pk__in=debtor_ids):
        try:
            serviced = _service_debts_from_pools(organization)
            serviced += _service_contract_liens_from_pools(organization)
            if serviced > 0:
                count += 1
        except Exception:
            logger.exception("weekly economy: debt service failed for org %s", organization.pk)
    return count


def _weekly_interest_accrual() -> int:
    """Weekly fraction of the monthly reference rate lands in arrears."""
    # A dormant debtor's arrears stand still with its income (#5069): the house is
    # frozen, not bleeding, until someone plays it again.
    count = 0
    for debt in DebtInstrument.objects.filter(
        active=True, debtor_organization__dormant_since__isnull=True
    ):
        try:
            weekly = debt.monthly_interest // 4
            if weekly > 0:
                debt.arrears += weekly
                debt.save(update_fields=["arrears"])
                count += 1
        except Exception:
            logger.exception("weekly economy: interest accrual failed for debt %s", debt.pk)
    return count


def _weekly_territory_streams() -> int:
    """Every held rung has its TERRITORY stream before income accrues (#4060)."""
    from world.societies.levies import ensure_levy_streams  # noqa: PLC0415
    from world.societies.territory import ensure_territory_streams  # noqa: PLC0415

    return ensure_territory_streams() + ensure_levy_streams()


def _weekly_income_streams() -> int:
    # #930 / ADR-0081: the weekly cycle only amasses pools — money reaches a
    # treasury exclusively through an active collection dispatch.
    # A dormant organization's streams are left as they are (#5069): coin freezes while
    # nobody plays, so an apper finds the pool as the last player left it.
    count = 0
    for stream in OrgIncomeStream.objects.filter(
        active=True, organization__dormant_since__isnull=True
    ).select_related("organization"):
        try:
            accrue_income_stream(stream)
            count += 1
        except Exception:
            logger.exception("weekly economy: income stream %s failed", stream.pk)
    return count


def _weekly_asset_income() -> int:
    """Accrue weekly income into each active asset's uncollected pool (#2294).

    Mirrors ``_weekly_income_streams`` for orgs: income amasses in the pool
    but never lands passively (ADR-0081). No cap — a hoarded pool
    concentrates collection risk.
    """
    from world.assets.constants import AssetStatus  # noqa: PLC0415
    from world.assets.models import NPCAsset  # noqa: PLC0415

    count = 0
    for asset in NPCAsset.objects.filter(status=AssetStatus.ACTIVE, weekly_income__gt=0):
        try:
            asset.uncollected_pool = asset.uncollected_pool + asset.weekly_income
            asset.save(update_fields=["uncollected_pool"])
            count += 1
        except Exception:
            logger.exception("weekly economy: asset income %s failed", asset.pk)
    return count


def _weekly_obligation_settlement() -> int:
    """Settle each paying org's standing obligations against its unsettled declarations (#4435).

    ``settle_obligations`` marks the declarations it consumed as settled, so a re-run
    (or a second rollover before any new collection) finds nothing and pays nothing.
    An org whose settlement fails (typically a treasury that cannot cover the transfers)
    rolls it back whole (the call is atomic), keeps its declarations unsettled, and is
    retried next week; one org's failure never stops the other orgs. Returns the number of
    orgs that paid.
    """
    from world.societies.models import Organization  # noqa: PLC0415

    unsettled_org_ids = IncomeDeclaration.objects.filter(settled=False).values(
        "stream__organization_id"
    )
    org_ids = OrgObligation.objects.filter(
        active=True, from_organization_id__in=unsettled_org_ids
    ).values("from_organization_id")
    count = 0
    # A dormant house settles nothing while nobody plays (#5069); its declarations wait.
    for organization in Organization.objects.filter(pk__in=org_ids, dormant_since__isnull=True):
        try:
            if settle_obligations(organization):
                count += 1
        except Exception:
            logger.exception("weekly economy: obligations for org %s not settled", organization.pk)
    return count


def _weekly_contract_settlement() -> int:
    count = 0
    for contract in Contract.objects.filter(
        status=ContractStatus.ACTIVE, formality=ContractFormality.NOTARIZED
    ):
        try:
            settle_contract_cycle(contract)
            count += 1
        except Exception:
            logger.exception("weekly economy: contract %s settlement failed", contract.pk)
    return count


def _weekly_wages() -> int:
    from django.utils import timezone as dj_timezone  # noqa: PLC0415

    count = 0
    cutoff = dj_timezone.now() - timedelta(days=ACTIVE_WEEK_LOGIN_DAYS)
    employments = list(
        CharacterEmployment.objects.filter(active=True).select_related(
            "character_sheet", "profession"
        )
    )
    played = _sheets_played_since([e.character_sheet_id for e in employments], cutoff)
    for employment in employments:
        try:
            run_weekly_employment(employment, was_active=employment.character_sheet_id in played)
            count += 1
        except Exception:
            logger.exception("weekly economy: wages failed for employment %s", employment.pk)
    return count


def _weekly_business_fortunes() -> int:
    import random  # noqa: PLC0415

    rng = random.SystemRandom()
    count = 0
    for business in Business.objects.filter(active=True).select_related("owner_persona"):
        try:
            fortune = rng.randint(BUSINESS_FORTUNE_MIN, BUSINESS_FORTUNE_MAX)
            run_business_week(business, fortune=fortune)
            count += 1
        except Exception:
            logger.exception("weekly economy: business %s failed", business.pk)
    return count


@transaction.atomic
def deliver_mission_money(
    *,
    recipient_sheet: CharacterSheet,
    amount: int,
    ref: str,
    reason_label: str = "mission reward",
) -> None:
    """Reward money lands in the purse (#932 — replaces the Phase 5b stub).

    A mint (faucet) through the audited ledger; missions are a named
    faucet in the #923 inventory. ``reason_label`` keeps the ledger honest
    for non-mission callers (#1770 PR3 stake rewards pass "stake reward")
    without forking a parallel delivery function.
    """
    if amount <= 0:
        return
    transfer(
        amount=amount,
        reason=f"{reason_label}: {ref}"[:200],
        to_purse=get_or_create_purse(recipient_sheet),
    )


FAME_COPPERS_PER_POINT = 10


@transaction.atomic
def fund_fame_display(persona: Persona, *, amount: int) -> int:
    """Spend money maintaining fame against decay (#932 fame churn).

    The classic churn sink: fashion, events, displays — money leaves the
    world, fame_points rise at FAME_COPPERS_PER_POINT (calibration
    starting point), and the existing decay crons grind it back down.
    Returns fame points gained, after the character's fame lever (#5381).
    """
    from world.societies.renown import fame_gain_for, set_persona_fame  # noqa: PLC0415

    if amount <= 0:
        msg = "Spend something to be seen."
        raise ValidationError(msg)
    points = amount // FAME_COPPERS_PER_POINT
    if points <= 0:
        msg = "Too little to make a splash."
        raise ValidationError(msg)
    transfer(
        amount=amount,
        reason="fame display",
        from_purse=get_or_create_purse(persona.character_sheet),
    )
    gained = fame_gain_for(persona, points)
    set_persona_fame(persona, persona.fame_points + gained)
    return gained


# --- Somehow Always Broke: weekly purse drain (#2613) ---

PURSE_DRAIN_REASON = "Somehow Always Broke weekly drain"


def starting_grant_for(distinction: Distinction) -> DistinctionStartingGrant | None:
    """The inheritance a distinction pays its holder at creation, or None (#4062, #5206).

    The read half of ``apply_starting_grant``: what would be paid, without paying it. A
    character-creation draft's waiting sheet shows the purse a new character starts with
    from it.
    """
    from world.currency.models import DistinctionStartingGrant  # noqa: PLC0415

    try:
        return distinction.starting_grant
    except DistinctionStartingGrant.DoesNotExist:
        return None


def apply_starting_grant(char_dist: CharacterDistinction) -> CurrencyTransfer | None:
    """Pay a distinction's authored inheritance into its holder's purse (#4062).

    Called once per picked distinction by character creation's finalize
    (``_create_distinction_modifiers_bulk``). Deliberately not a ``reconcile_*``:
    an inheritance is paid exactly once, so this must never run from a path that
    can repeat (a staff grant in play, a re-sync). Returns the audited transfer,
    or ``None`` when the distinction carries no ``DistinctionStartingGrant``.
    """
    grant = starting_grant_for(char_dist.distinction)
    if grant is None:
        return None
    purse = get_or_create_purse(char_dist.character)
    return transfer(
        amount=grant.coppers,
        reason=f"inheritance: {char_dist.distinction.name}",
        to_purse=purse,
    )


def snapshot_purse_drains() -> int:
    """SNAPSHOT band: record each drain-holder's opening balance (#2613).

    Runs *before* income lands, so the row captures the carried-over hoard
    the drain will target. Consumed later the same tick by ``run_purse_drains``
    in the DRAIN band. Idempotent per (holder, week): a re-run adds no rows.

    Returns the number of new snapshot rows written.
    """
    from world.currency.models import PurseDrainWeek  # noqa: PLC0415
    from world.distinctions.models import CharacterDistinction  # noqa: PLC0415
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415

    # CharacterDistinction.character_id is the ObjectDB pk, which equals the
    # CharacterSheet pk (CharacterSheet.character is a primary_key O2O). Once
    # #2608 re-points that FK to CharacterSheet this becomes a direct field.
    holder_sheet_ids = list(
        CharacterDistinction.objects.filter(distinction__purse_drain__isnull=False).values_list(
            "character_id", flat=True
        )
    )
    if not holder_sheet_ids:
        return 0

    week = get_current_game_week()
    now = timezone.now()
    already = set(
        PurseDrainWeek.objects.filter(
            game_week=week, character_sheet_id__in=holder_sheet_ids
        ).values_list("character_sheet_id", flat=True)
    )
    purses = CharacterPurse.objects.filter(character_sheet_id__in=holder_sheet_ids)
    new_rows = [
        PurseDrainWeek(
            character_sheet_id=purse.character_sheet_id,
            game_week=week,
            opening_balance=purse.balance,
            snapshot_at=now,
        )
        for purse in purses
        if purse.character_sheet_id not in already
    ]
    PurseDrainWeek.objects.bulk_create(new_rows)
    return len(new_rows)


def _holder_drain_configs() -> dict[int, DistinctionPurseDrain]:
    """Map each drain-holder's sheet id to its strongest drain config (#2613).

    A holder with two drain distinctions (not a live scenario yet) resolves to
    the higher ``drain_percent`` so ordering is never arbitrary.
    """
    from world.distinctions.models import CharacterDistinction  # noqa: PLC0415

    configs: dict[int, DistinctionPurseDrain] = {}
    cds = CharacterDistinction.objects.filter(
        distinction__purse_drain__isnull=False
    ).select_related("distinction__purse_drain")
    for cd in cds:
        drain = cd.distinction.purse_drain
        current = configs.get(cd.character_id)
        if current is None or drain.drain_percent > current.drain_percent:
            configs[cd.character_id] = drain
    return configs


#: The dice of the weekly random drain (#5381). The module's other weekly draw uses a
#: ``SystemRandom`` too; this one is module-level so a test can pin ``randint`` on it.
_DRAIN_RNG = random.SystemRandom()


def draw_drain_percent(cap: int) -> int:
    """A random whole percent from 1 to ``cap`` for one holder's week (#5381).

    ``cap`` is the config's ``drain_percent``; a cap below 1 still draws 1.
    """
    return _DRAIN_RNG.randint(1, max(1, cap))


def _week_drain_percent(row: PurseDrainWeek, config: DistinctionPurseDrain) -> int:
    """The percent this holder's week takes: the config's own, or a random draw (#5381).

    A random drain draws once for each holder and week and keeps the number on the week's
    row before anything is taken, so a week that is run again (after a failure part way
    through) takes the share it first drew and never draws a second time.
    """
    if not config.is_random:
        return config.drain_percent
    if row.percent_drawn is None:
        row.percent_drawn = draw_drain_percent(config.drain_percent)
        row.save(update_fields=["percent_drawn"])
    return row.percent_drawn


def run_purse_drains() -> int:
    """DRAIN band: empty each holder's purse down to this week's income (#2613).

    For opening balance ``S`` and outflows ``O`` since the snapshot (upkeep,
    dues, and ordinary spending alike — any outgoing cost), the drain removes
    ``clamp(S - O, 0, balance)`` scaled by ``drain_percent`` and never dips
    below ``floor_coppers``. Because the snapshot ran before income and this
    runs after obligations, the holder is left with exactly the week's fresh
    income (see ADR-0150 for the band ordering that makes that true).

    Two settings on the config change that (#5381, Somehow Always Broke). With
    ``takes_whole_purse`` the drainable amount is the whole balance, the week's
    income included. With ``is_random`` the percent is a whole number drawn once
    from 1 to ``drain_percent`` (``_week_drain_percent``). The floor holds either way.

    Every drain is an audited ``transfer`` sink, never a silent balance write.
    Per-row failure isolation: one broken holder never wedges the rest.

    Returns the number of holders actually drained (amount > 0).
    """
    from world.currency.models import PurseDrainWeek  # noqa: PLC0415
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    week = get_current_game_week()
    pending = list(
        PurseDrainWeek.objects.filter(game_week=week, drained_at__isnull=True).select_related(
            "character_sheet"
        )
    )
    if not pending:
        return 0

    configs = _holder_drain_configs()
    sheet_ids = [row.character_sheet_id for row in pending]
    purses = {
        purse.character_sheet_id: purse
        for purse in CharacterPurse.objects.filter(character_sheet_id__in=sheet_ids)
    }
    now = timezone.now()
    drained = 0

    for row in pending:
        try:
            config = configs.get(row.character_sheet_id)
            purse = purses.get(row.character_sheet_id)
            # Distinction removed between snapshot and drain, or no purse: close
            # the row without draining. Never drain against a stale snapshot.
            if config is None or purse is None or purse.balance == 0:
                row.drained_at = now
                row.save(update_fields=["drained_at"])
                continue

            outflows = (
                CurrencyTransfer.objects.filter(
                    from_purse=purse, created_at__gte=row.snapshot_at
                ).aggregate(total=models.Sum("amount"))["total"]
                or 0
            )
            if config.takes_whole_purse:
                drainable = purse.balance
            else:
                drainable = min(max(0, row.opening_balance - outflows), purse.balance)
            amount = drainable * _week_drain_percent(row, config) // 100
            floor_room = max(0, purse.balance - config.floor_coppers)
            amount = min(amount, floor_room)

            row.outflows = outflows
            if amount > 0:
                transfer(amount=amount, reason=PURSE_DRAIN_REASON, from_purse=purse)
                row.amount_drained = amount
                send_narrative_message(
                    recipients=[row.character_sheet],
                    body=(
                        f"{format_coppers(amount)} was frittered away, or lost in "
                        "mishaps. Such is life."
                    ),
                    category=NarrativeCategory.SYSTEM,
                )
                drained += 1
            row.drained_at = now
            row.save(update_fields=["outflows", "amount_drained", "drained_at"])
        except Exception:
            logger.exception("Purse drain failed for sheet %s", row.character_sheet_id)

    return drained
