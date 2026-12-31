"""Showcase + cachet + weekly settlement (#2907).

The modeling economy's spine: every entrance shows off the outfit being worn
(#6160) and stakes cachet on it, and a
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
    CACHET_STARTING_BALANCE,
    CACHET_WEEKLY_RESTORED,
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
    """Show off one held/worn piece instead of the outfit (#2907).

    The item must belong to the sheet; ownership is asserted by the caller
    (the Action resolves the item among the actor's own inventory).
    """
    state, _ = ShowcaseState.objects.update_or_create(
        character_sheet=sheet, defaults={"item": item}
    )
    return state


def clear_showcase(sheet: CharacterSheet) -> None:
    """Forget the chosen piece: entrances show the outfit being worn again."""
    ShowcaseState.objects.filter(character_sheet=sheet).delete()


def showcased(sheet: CharacterSheet) -> tuple[ItemInstance | None, Outfit | None]:
    """What an entrance shows: the piece the character chose, or else the outfit they wear."""
    state = ShowcaseState.objects.filter(character_sheet=sheet).first()
    piece = state.item if state is not None else None
    if piece is not None and piece.holder_character_sheet_id == sheet.pk:
        return piece, None
    return None, sheet.character.equipped_items.outfit_in_effect()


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
    """Stake cachet on what an entrance shows, or None.

    Called from the entrance path AFTER the social check resolves. Never
    blocks or fails the entrance itself: with nothing to show, or an
    unaffordable stake, it simply records nothing. The stake deducts
    immediately; every payout waits for the weekly settlement.
    """
    statement_item, statement_outfit = showcased(sheet)
    if statement_item is None and statement_outfit is None:
        return None
    stake = SHOWCASE_STAKE_EVENT if at_event else SHOWCASE_STAKE_SCENE
    wallet = get_or_create_wallet(sheet)
    if wallet.balance < stake:
        return None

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
            mode=ShowcaseMode.PIECE if statement_item else ShowcaseMode.ENSEMBLE,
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
    """Weekly settlement processor: settle every showing, restore cachet, decay vogue.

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

    # Spent cachet comes back up to what a character starts with, so nobody is left unable
    # to showcase (#6160). After the payouts, so a wallet they already filled gets nothing.
    low = CachetWallet.objects.filter(balance__lt=CACHET_STARTING_BALANCE)
    wallets = list(low)
    low.update_with_reason(
        reason="one write for every wallet; the shared rows are given the new number below",
        balance=F("balance") + CACHET_WEEKLY_RESTORED,
    )
    for wallet in wallets:
        wallet.balance += CACHET_WEEKLY_RESTORED

    if settled:
        logger.info("Fashion settlement: %d showings settled.", settled)
    return settled
