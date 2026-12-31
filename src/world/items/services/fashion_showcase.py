"""Showcase + cachet + weekly settlement (#2907).

The modeling economy's spine: a persistent showcase toggle, cachet staked
automatically when a showcasing character makes an entrance, and a
weekly-cron settlement (NEVER immediate — the anti-farm keystone: the week is
evaluated, not the entrance; empty-room farming settles to break-even
forever). Apostate's ladder, verbatim: a good roll refunds the stake; real
player engagement pays +1; overwhelming engagement +1 more.

Prestige/legend discipline: settlement loads ACCLAIM (prestige-side, can
drop, compounding) onto statements — it never mints legend (legend is for
life-risking deeds only).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import F

from world.items.constants import (
    SETTLEMENT_ENGAGEMENT_BONUS,
    SETTLEMENT_MAX_PAYOUT_SCENE,
    SETTLEMENT_OVERWHELMING_THRESHOLD,
    SHOWCASE_STAKE_EVENT,
    SHOWCASE_STAKE_SCENE,
    VOGUE_PUSH_PER_PAYOUT,
    VOGUE_WEEKLY_DECAY,
    ShowcaseMode,
)
from world.items.models import (
    CachetWallet,
    FashionShowing,
    ShowcaseState,
    SilhouetteVogueMomentum,
    StyleVogueMomentum,
)
from world.items.services.outfit_acclaim import (
    add_to_counter,
    grant_outfit_acclaim,
    record_outfit_shown,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.items.models import ItemInstance, Outfit, Style
    from world.scenes.models import Scene

logger = logging.getLogger(__name__)


def get_or_create_wallet(sheet: CharacterSheet) -> CachetWallet:
    """The sheet's cachet wallet (created at the starting balance)."""
    wallet, _ = CachetWallet.objects.get_or_create(character_sheet=sheet)
    return wallet


def set_showcase_piece(sheet: CharacterSheet, item: object) -> ShowcaseState:
    """Toggle the showcase onto one held/worn piece (#2907).

    The item must belong to the sheet; ownership is asserted by the caller
    (the Action resolves the item among the actor's own inventory).
    """
    state, _ = ShowcaseState.objects.get_or_create(
        character_sheet=sheet, defaults={"mode": ShowcaseMode.PIECE}
    )
    state.mode = ShowcaseMode.PIECE
    state.item = item
    state.outfit = None
    state.is_active = True
    state.save()
    return state


def set_showcase_ensemble(sheet: CharacterSheet, outfit: object) -> ShowcaseState:
    """Toggle the showcase onto a saved outfit as the ensemble statement (#2907)."""
    state, _ = ShowcaseState.objects.get_or_create(
        character_sheet=sheet, defaults={"mode": ShowcaseMode.ENSEMBLE}
    )
    state.mode = ShowcaseMode.ENSEMBLE
    state.outfit = outfit
    state.item = None
    state.is_active = True
    state.save()
    return state


def clear_showcase(sheet: CharacterSheet) -> bool:
    """Turn the showcase toggle off; returns whether it was on."""
    state = ShowcaseState.objects.filter(character_sheet=sheet, is_active=True).first()
    if state is None:
        return False
    state.is_active = False
    state.save(update_fields=["is_active"])
    return True


def unworn_showcase(sheet: CharacterSheet) -> Outfit | None:
    """The outfit the character is showcasing without wearing it (#6160)."""
    state = ShowcaseState.objects.filter(
        character_sheet=sheet, is_active=True, mode=ShowcaseMode.ENSEMBLE
    ).first()
    if state is None or state.outfit == sheet.character.equipped_items.outfit_in_effect():
        return None
    return state.outfit


def _first_style(pieces: list[ItemInstance]) -> Style | None:
    """The style of the first of these pieces that has one."""
    for piece in pieces:
        first_style = piece.item_styles.select_related("style").first()
        if first_style is not None:
            return first_style.style
    return None


def record_showcase_showing(
    sheet: CharacterSheet,
    *,
    scene: Scene | None,
    roll_success: bool,
    at_event: bool = False,
) -> FashionShowing | None:
    """Stake cachet for an entrance made while showcasing, or None.

    Called from the entrance path AFTER the social check resolves. Never
    blocks or fails the entrance itself: no active showcase, or an
    unaffordable stake, simply records nothing, and neither does an outfit
    that is not being worn (#6160). The stake deducts
    immediately; every payout waits for the weekly settlement.
    """
    state = ShowcaseState.objects.filter(character_sheet=sheet, is_active=True).first()
    if state is None or unworn_showcase(sheet) is not None:
        return None
    if state.mode == ShowcaseMode.ENSEMBLE and state.outfit is None:
        return None  # The outfit was deleted since.
    stake = SHOWCASE_STAKE_EVENT if at_event else SHOWCASE_STAKE_SCENE
    wallet = get_or_create_wallet(sheet)
    if wallet.balance < stake:
        return None

    statement_item = state.item if state.mode == ShowcaseMode.PIECE else None
    statement_outfit = state.outfit if state.mode == ShowcaseMode.ENSEMBLE else None
    # The statement's vocabulary: a PIECE pushes its style AND silhouette; an
    # ENSEMBLE pushes the outfit's style (v1: the first styled piece's style —
    # outfit-level style aggregation is a flagged open item).
    statement_silhouette = None
    pieces: list[ItemInstance] = []
    if statement_item is not None:
        statement_silhouette = statement_item.effective_silhouette
        pieces = [statement_item]
    elif statement_outfit is not None:
        slots = statement_outfit.slots.select_related("item_instance")
        pieces = [slot.item_instance for slot in slots]

    with transaction.atomic():
        add_to_counter(wallet, "balance", -stake)
        if statement_outfit is not None:
            record_outfit_shown(statement_outfit)
        return FashionShowing.objects.create(
            character_sheet=sheet,
            scene=scene,
            mode=state.mode,
            statement_item=statement_item,
            statement_outfit=statement_outfit,
            statement_style=_first_style(pieces),
            statement_silhouette=statement_silhouette,
            stake=stake,
            roll_success=roll_success,
        )


def record_showing_engagement(showing: FashionShowing) -> None:
    """Bump peer engagement on an unsettled showing (endorsements etc.)."""
    if showing.settled:
        return
    FashionShowing.objects.filter(pk=showing.pk).update_with_reason(
        reason="issue #3817: intentional atomic write",
        engagement_count=F("engagement_count") + 1,
    )
    # The F() update bypasses the identity map: the caller's instance (and the one
    # weekly settlement iterates, the same object) would keep the old count and
    # settle as if nobody had engaged.
    showing.flush_from_cache(force=True)
    # Full refresh: a fields=[...] refresh right after the flush leaves every other
    # field deferred on the re-cached instance (same trap as relationships.move_gauges).
    showing.refresh_from_db()


def _settle_one(showing: FashionShowing) -> int:
    """Apply the payout ladder to one showing; returns the payout."""
    payout = 0
    if showing.roll_success:
        payout += showing.stake  # the refund leg — break-even for a good roll
    if showing.engagement_count > 0:
        payout += SETTLEMENT_ENGAGEMENT_BONUS
    if showing.engagement_count >= SETTLEMENT_OVERWHELMING_THRESHOLD:
        payout += SETTLEMENT_ENGAGEMENT_BONUS
    # Cap relative to the stake so event-tier stakes keep their scale: the
    # scene cap is 3 (stake 1 + 2 engagement legs).
    payout = min(payout, showing.stake + SETTLEMENT_MAX_PAYOUT_SCENE - 1)

    showing.payout = payout
    showing.settled = True
    showing.save(update_fields=["payout", "settled"])

    if payout > 0:
        add_to_counter(get_or_create_wallet(showing.character_sheet), "balance", payout)

    # Acclaim (prestige-side, never legend) + vogue push scale with the
    # engagement legs only — a lonely good roll refunds but moves nothing.
    engaged_payout = max(0, payout - (showing.stake if showing.roll_success else 0))
    if engaged_payout > 0:
        if showing.statement_item is not None:
            type(showing.statement_item).objects.filter(
                pk=showing.statement_item.pk
            ).update_with_reason(
                reason="issue #3817: intentional atomic write",
                acclaim=F("acclaim") + engaged_payout,
            )
        if showing.statement_outfit is not None:
            grant_outfit_acclaim(showing.statement_outfit, engaged_payout)
        push = engaged_payout * VOGUE_PUSH_PER_PAYOUT
        if showing.statement_silhouette is not None:
            row, _ = SilhouetteVogueMomentum.objects.get_or_create(
                silhouette=showing.statement_silhouette
            )
            SilhouetteVogueMomentum.objects.filter(pk=row.pk).update_with_reason(
                reason="issue #3817: intentional atomic write",
                points=F("points") + push,
            )
        if showing.statement_style is not None:
            row, _ = StyleVogueMomentum.objects.get_or_create(style=showing.statement_style)
            StyleVogueMomentum.objects.filter(pk=row.pk).update_with_reason(
                reason="issue #3817: intentional atomic write",
                points=F("points") + push,
            )
    return payout


def settle_fashion_showings() -> int:
    """Weekly settlement processor: settle every unsettled showing, decay vogue.

    Registered in ``weekly_rollover_task``. Returns the number settled.
    """
    # Decay FIRST (seasonal-slow; guess flagged on #2907): last week's heat
    # fades, THEN this week's showings land — same-run decay must never wipe
    # freshly-settled momentum.
    for row in SilhouetteVogueMomentum.objects.filter(points__gt=0):
        row.points = int(row.points * VOGUE_WEEKLY_DECAY)
        row.save(update_fields=["points"])
    for row in StyleVogueMomentum.objects.filter(points__gt=0):
        row.points = int(row.points * VOGUE_WEEKLY_DECAY)
        row.save(update_fields=["points"])

    settled = 0
    for showing in FashionShowing.objects.filter(settled=False).select_related(
        "character_sheet", "statement_item", "statement_outfit"
    ):
        _settle_one(showing)
        settled += 1

    if settled:
        logger.info("Fashion settlement: %d showings settled.", settled)
    return settled
