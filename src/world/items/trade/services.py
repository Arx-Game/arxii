"""Trade services (#2990): the negotiated player<->player exchange state machine.

``execute_trade`` uses a two-phase ``select_for_update`` shape: re-lock the session row and
every staked item before committing to the swap, so an item that moved (given away, destroyed,
vaulted) or a purse that emptied between staging and execute is caught atomically — the whole
trade aborts rather than partially completing. Items move through
``world.items.services.holding.hand_item_over``, as a gift does; coin movement routes
through ``world.currency.services.transfer`` (the single mutation point for all money).

Barter falls out for free: both sides can stake items *and* coin in the same session —
nothing here distinguishes "barter" as a separate mode.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from world.items.constants import OwnershipEventType
from world.items.exceptions import NotInPossession, NotReachable, RecipientNotAdjacent
from world.items.models import ItemInstance, OwnershipEvent
from world.items.trade.exceptions import (
    NotATradeParty,
    SelfTradeNotAllowed,
    TradeAlreadyResolved,
    TradeCoinOverBalance,
    TradeCoinShort,
    TradeItemAlreadyStaked,
    TradeItemUnavailable,
    TradeNotActive,
    TradeNotProposed,
    TradeNotReceptive,
    TradeSessionOpenAlready,
)
from world.items.trade.models import TradeItemStake, TradeSession
from world.items.trade.notifications import notify_trade_changed_on_commit
from world.scenes.block_services import closed_request_targets
from world.scenes.interaction_services import get_active_scene
from world.scenes.name_search import worn_persona_of_sheet

if TYPE_CHECKING:
    from flows.object_states.base_state import BaseState
    from world.character_sheets.models import CharacterSheet

# Exceptions that mean "the swap did not go through" — execute_trade resets both
# confirms (outside the rolled-back transaction) so the pair can renegotiate and
# re-confirm instead of being stuck on a stale "both confirmed" ACTIVE session.
# TradeNotActive is deliberately excluded: it fires when the session already moved
# to a terminal/inconsistent state (e.g. a racing confirm already executed it, or
# a concurrent unstake already reset the flags) — nothing to reset there.
_ABORT_RESETS_CONFIRMS: tuple[type[Exception], ...] = (
    TradeItemUnavailable,
    RecipientNotAdjacent,
    TradeCoinShort,
)


def other_party_sheet(session: TradeSession, party_sheet: CharacterSheet) -> CharacterSheet:
    """Return the other side of ``session``, raising if ``party_sheet`` isn't a party."""
    if party_sheet.pk == session.initiator_sheet_id:
        return session.counterparty_sheet
    if party_sheet.pk == session.counterparty_sheet_id:
        return session.initiator_sheet
    raise NotATradeParty


def _stake_parties(
    session: TradeSession, stake: TradeItemStake
) -> tuple[CharacterSheet, CharacterSheet]:
    """Return ``(staking_sheet, other_sheet)`` for a stake's session pair."""
    if stake.offered_by_sheet_id == session.initiator_sheet_id:
        return session.initiator_sheet, session.counterparty_sheet
    return session.counterparty_sheet, session.initiator_sheet


def _reset_confirms(session: TradeSession) -> None:
    session.initiator_confirmed = False
    session.counterparty_confirmed = False
    session.save(update_fields=["initiator_confirmed", "counterparty_confirmed"])


def require_can_propose(
    initiator_sheet: CharacterSheet, counterparty_sheet: CharacterSheet, *, flag: bool = True
) -> None:
    """Raise when ``propose_trade`` would refuse these two.

    The one rule for the service, the action's prerequisite and the menu on a name (#5758).
    ``flag`` tells staff of an offer to a player who blocked the sender, refused or not. The
    menu turns it off: to open it is not to offer.

    Raises:
        SelfTradeNotAllowed: The two are the same character.
        RecipientNotAdjacent: They are not in the same place.
        TradeNotReceptive: A block or mute closes it (#5846).
        TradeSessionOpenAlready: The faces they wear already have an open trade.
    """
    if initiator_sheet.pk == counterparty_sheet.pk:
        raise SelfTradeNotAllowed
    if initiator_sheet.character.location != counterparty_sheet.character.location:
        raise RecipientNotAdjacent
    if closed_request_targets(
        sender_sheet=initiator_sheet,
        target_sheets=[counterparty_sheet],
        flag=flag,
        scene=get_active_scene(initiator_sheet.character.location),
    ):
        raise TradeNotReceptive
    mine = worn_persona_of_sheet(initiator_sheet)
    theirs = worn_persona_of_sheet(counterparty_sheet)
    # Between these two faces (#5403): refusing across faces would say they are one person.
    if (
        TradeSession.objects.filter(
            status__in=[TradeSession.Status.PROPOSED, TradeSession.Status.ACTIVE],
        )
        .filter(
            models.Q(initiator_persona=mine, counterparty_persona=theirs)
            | models.Q(initiator_persona=theirs, counterparty_persona=mine),
        )
        .exists()
    ):
        raise TradeSessionOpenAlready


def propose_trade(
    initiator_sheet: CharacterSheet, counterparty_sheet: CharacterSheet
) -> TradeSession:
    """Open a ``PROPOSED`` trade session between two co-located characters.

    Neither side may stage anything until ``accept_trade`` moves the session
    to ``ACTIVE`` — nobody gets items shoved at them by a target who never
    agreed to negotiate.
    """
    # Outside the transaction, so that a refusal keeps the note it writes for staff.
    require_can_propose(initiator_sheet, counterparty_sheet)
    with transaction.atomic():
        session = TradeSession.objects.create(
            initiator_sheet=initiator_sheet,
            initiator_persona=worn_persona_of_sheet(initiator_sheet),
            counterparty_sheet=counterparty_sheet,
            counterparty_persona=worn_persona_of_sheet(counterparty_sheet),
        )
        notify_trade_changed_on_commit(session, proposed=True)
    return session


def accept_trade(session: TradeSession, counterparty_sheet: CharacterSheet) -> TradeSession:
    """The invited party accepts: ``PROPOSED`` -> ``ACTIVE``."""
    if counterparty_sheet.pk != session.counterparty_sheet_id:
        raise NotATradeParty
    if session.status != TradeSession.Status.PROPOSED:
        raise TradeNotProposed
    session.status = TradeSession.Status.ACTIVE
    session.save(update_fields=["status"])
    notify_trade_changed_on_commit(session)
    return session


def stake_item(
    session: TradeSession, party_sheet: CharacterSheet, item_instance: ItemInstance
) -> TradeItemStake:
    """Put ``item_instance`` on the table for ``party_sheet``. Resets both confirms.

    Re-verifies possession under ``select_for_update`` (belt-and-suspenders with
    ``execute_trade``'s own re-check), refuses a double-stake (this session or any
    other open one — no DB constraint can express that join), and runs the same
    hot-goods consent gate ``give()`` uses so a hot item can't launder through a
    trade any easier than through a plain give.
    """
    if session.status != TradeSession.Status.ACTIVE:
        raise TradeNotActive
    other_sheet = other_party_sheet(session, party_sheet)

    with transaction.atomic():
        locked_item = ItemInstance.objects.select_for_update().filter(pk=item_instance.pk).first()
        if locked_item is None or locked_item.holder_character_sheet_id != party_sheet.pk:
            raise NotInPossession
        from world.items.services.natural_weapons import require_removable  # noqa: PLC0415

        # A natural weapon never goes on the table (#4898); can_give below refuses it too,
        # but with the possession message, so say the real reason first.
        require_removable(locked_item)

        from flows.object_states.item_state import ItemState  # noqa: PLC0415
        from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415

        sdm = SceneDataManager()
        giver_state = sdm.initialize_state_for_object(party_sheet.character)
        recipient_state = sdm.initialize_state_for_object(other_sheet.character)
        item_state = ItemState(locked_item, context=sdm)
        # Same gate give() runs first (inventory.py's give()) — the behavior-package
        # extension point for refusing a cursed/soulbound/locked item. No live
        # package implements it yet, but a trade must not launder around it the
        # moment one does (#2990 review).
        if not item_state.can_give(giver=giver_state, recipient=recipient_state):
            raise NotInPossession

        already_staked = TradeItemStake.objects.filter(
            item_instance=locked_item,
            session__status__in=[TradeSession.Status.PROPOSED, TradeSession.Status.ACTIVE],
        ).exists()
        if already_staked:
            raise TradeItemAlreadyStaked

        from flows.service_functions.inventory import (  # noqa: PLC0415
            require_hot_goods_consent,
        )

        require_hot_goods_consent(other_sheet, locked_item)

        stake = TradeItemStake.objects.create(
            session=session,
            offered_by_sheet=party_sheet,
            item_instance=locked_item,
        )
        _reset_confirms(session)
        notify_trade_changed_on_commit(session)
    return stake


def take_off_the_table(*items: ItemInstance) -> None:
    """Pull items that are used up, or have less left in them, out of the trade they are in.

    The other side confirmed what they were. The callers are the two places that spend an item
    (``items.services.usage`` and ``items.services.materials``), inside their transaction.
    """
    for stake in TradeItemStake.objects.filter(
        item_instance__in=items, session__status=TradeSession.Status.ACTIVE
    ).select_related("session"):
        unstake_item(stake)


def unstake_item(stake: TradeItemStake) -> TradeSession:
    """Pull a staked item back off the table. Resets both confirms.

    Authorization (only the staking party may unstake their own item) is the
    calling action's prerequisite check, same as the action-centric split
    elsewhere — this function trusts the ``stake`` it's handed.
    """
    session = stake.session
    if session.status != TradeSession.Status.ACTIVE:
        raise TradeNotActive
    with transaction.atomic():
        stake.delete()
        _reset_confirms(session)
        notify_trade_changed_on_commit(session)
    return session


def set_coin_offer(session: TradeSession, party_sheet: CharacterSheet, amount: int) -> TradeSession:
    """Set the coin ``party_sheet`` is offering. Resets both confirms.

    Soft-checks ``amount`` against the party's purse balance at stage time —
    ``transfer()``'s own balance check inside ``execute_trade`` is the hard,
    final guard (the purse can still be spent between staging and execute).
    """
    if session.status != TradeSession.Status.ACTIVE:
        raise TradeNotActive
    is_initiator = party_sheet.pk == session.initiator_sheet_id
    if not is_initiator and party_sheet.pk != session.counterparty_sheet_id:
        raise NotATradeParty
    if amount < 0:
        msg = "A coin offer cannot be negative."
        raise ValidationError(msg)

    from world.currency.services import get_or_create_purse  # noqa: PLC0415

    purse = get_or_create_purse(party_sheet)
    if amount > purse.balance:
        raise TradeCoinOverBalance

    session.initiator_confirmed = False
    session.counterparty_confirmed = False
    if is_initiator:
        session.initiator_coppers = amount
        update_fields = ["initiator_coppers", "initiator_confirmed", "counterparty_confirmed"]
    else:
        session.counterparty_coppers = amount
        update_fields = ["counterparty_coppers", "initiator_confirmed", "counterparty_confirmed"]
    session.save(update_fields=update_fields)
    notify_trade_changed_on_commit(session)
    return session


def cancel_trade(session: TradeSession, party_sheet: CharacterSheet) -> TradeSession:
    """Either party cancels at any point before COMPLETED.

    Nothing to roll back — stakes are declarations, not escrow; nothing has
    moved until ``execute_trade`` runs.
    """
    other_party_sheet(session, party_sheet)  # raises NotATradeParty if not a party
    if session.status not in (TradeSession.Status.PROPOSED, TradeSession.Status.ACTIVE):
        raise TradeAlreadyResolved
    session.status = TradeSession.Status.CANCELLED
    session.resolved_at = timezone.now()
    session.save(update_fields=["status", "resolved_at"])
    notify_trade_changed_on_commit(session)
    return session


def confirm(session: TradeSession, party_sheet: CharacterSheet) -> TradeSession:
    """Set ``party_sheet``'s confirm flag; execute the swap once both sides have."""
    if session.status != TradeSession.Status.ACTIVE:
        raise TradeNotActive
    is_initiator = party_sheet.pk == session.initiator_sheet_id
    if not is_initiator and party_sheet.pk != session.counterparty_sheet_id:
        raise NotATradeParty

    if is_initiator:
        session.initiator_confirmed = True
        session.save(update_fields=["initiator_confirmed"])
    else:
        session.counterparty_confirmed = True
        session.save(update_fields=["counterparty_confirmed"])

    session.refresh_from_db()
    try:
        if session.initiator_confirmed and session.counterparty_confirmed:
            _execute_unless_a_racing_confirm_did(session)
    finally:
        # Once, with where it ended: waiting, done, or refused with both confirms taken back.
        notify_trade_changed_on_commit(session)
    return session


def _execute_unless_a_racing_confirm_did(session: TradeSession) -> None:
    try:
        execute_trade(session)
    except TradeNotActive:
        # A racing confirm() on the other side may have executed the trade
        # already (both saw "both confirmed" before either write landed).
        # If it went through, this is a no-op success, not a real failure.
        session.refresh_from_db()
        if session.status != TradeSession.Status.COMPLETED:
            raise


def _relocate_staked_item(
    item: ItemInstance, *, to_sheet: CharacterSheet, session: TradeSession
) -> None:
    """Hand one staked item to the other party and record the trade on it.

    What is in a staked bag was not on the table, so it stays with the bag's owner, as in a
    sale. What already belongs to the receiver goes along.
    """
    from world.items.services.holding import hand_item_over, leave_contents  # noqa: PLC0415

    previous_holder_sheet = item.holder_character_sheet
    # The faces the two traded as (#5403), so the item's history names who each side saw.
    giver_persona = (
        session.face_of(previous_holder_sheet.pk) if previous_holder_sheet is not None else None
    )
    event = OwnershipEvent.objects.create(
        item_instance=item,
        event_type=OwnershipEventType.TRANSFERRED,
        from_character_sheet=previous_holder_sheet,
        to_character_sheet=to_sheet,
        from_persona_display=giver_persona,
        to_persona_display=session.face_of(to_sheet.pk),
        notes=f"trade #{session.pk}",
    )
    try:
        hand_item_over(item, to_sheet, event=event)
        if previous_holder_sheet is not None:
            leave_contents(
                item,
                previous_holder_sheet.character,
                stays=lambda inner: inner.holder_character_sheet_id != to_sheet.pk,
            )
    except NotReachable as exc:
        raise TradeItemUnavailable from exc


def _lock_and_verify_stakes(
    locked_session: TradeSession, stakes: list[TradeItemStake]
) -> dict[int, ItemInstance]:
    """Lock every staked item and re-verify it can still move.

    Two checks per stake, either of which aborts the whole trade (raises
    ``TradeItemUnavailable``, caught by ``execute_trade``'s outer handler):
    the item must still be held by the party who staked it, and ``can_give``
    (the same behavior-package gate ``give()`` honors — cursed/soulbound/
    locked) must still pass. Runs to completion before any relocation starts.
    """
    from flows.object_states.item_state import ItemState  # noqa: PLC0415
    from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415

    locked_items = {
        item.pk: item
        for item in ItemInstance.objects.select_for_update().filter(
            pk__in=[stake.item_instance_id for stake in stakes],
        )
    }

    sdm = SceneDataManager()
    character_states: dict[int, BaseState] = {}

    def _character_state(sheet: CharacterSheet) -> BaseState:
        cached = character_states.get(sheet.pk)
        if cached is None:
            cached = sdm.initialize_state_for_object(sheet.character)
            character_states[sheet.pk] = cached
        return cached

    for stake in stakes:
        item = locked_items.get(stake.item_instance_id)
        if item is None or item.holder_character_sheet_id != stake.offered_by_sheet_id:
            raise TradeItemUnavailable(stake.pk)
        staking_sheet, other_sheet = _stake_parties(locked_session, stake)
        item_state = ItemState(item, context=sdm)
        # Re-check the same can_give gate stake_item ran at stage time — a
        # package could have gone cursed/soulbound/locked between staking and
        # execute just as easily as the item could have moved (#2990 review).
        if not item_state.can_give(
            giver=_character_state(staking_sheet),
            recipient=_character_state(other_sheet),
        ):
            raise TradeItemUnavailable(stake.pk)

    return locked_items


def _relocate_all_stakes(
    locked_session: TradeSession,
    stakes: list[TradeItemStake],
    locked_items: dict[int, ItemInstance],
) -> None:
    for stake in stakes:
        item = locked_items[stake.item_instance_id]
        _, to_sheet = _stake_parties(locked_session, stake)
        _relocate_staked_item(item, to_sheet=to_sheet, session=locked_session)


def _require_staged_coin(locked_session: TradeSession) -> None:
    """Lock both purses and refuse a swap one of them can't pay for, before anything moves.

    ``transfer`` makes the same check, but only after the items have moved, and a rollback
    does not take a move back from the identity map: the server went on holding the items for
    the other side, and the pair could never finish the trade (#5758). The initiator's coin
    moves first, so the counterparty may pay out of it, as in ``_transfer_staged_coin``.
    The refusal says who can't pay and no sum: the other side reads it too.
    """
    from world.currency.services import get_or_create_purse, lock_holders  # noqa: PLC0415

    parties = (locked_session.initiator_sheet, locked_session.counterparty_sheet)
    offers = (locked_session.initiator_coppers, locked_session.counterparty_coppers)
    if not any(offers):
        return
    purses = lock_holders(*(get_or_create_purse(sheet) for sheet in parties))
    received = 0
    for sheet, offered, purse in zip(parties, offers, purses, strict=True):
        if offered and purse.balance + received < offered:
            raise TradeCoinShort(locked_session.name_of(sheet.pk))
        received = offered


def _transfer_staged_coin(locked_session: TradeSession) -> None:
    from world.currency.services import get_or_create_purse, transfer  # noqa: PLC0415

    if locked_session.initiator_coppers > 0:
        transfer(
            amount=locked_session.initiator_coppers,
            reason=f"trade #{locked_session.pk}",
            from_purse=get_or_create_purse(locked_session.initiator_sheet),
            to_purse=get_or_create_purse(locked_session.counterparty_sheet),
        )
    if locked_session.counterparty_coppers > 0:
        transfer(
            amount=locked_session.counterparty_coppers,
            reason=f"trade #{locked_session.pk}",
            from_purse=get_or_create_purse(locked_session.counterparty_sheet),
            to_purse=get_or_create_purse(locked_session.initiator_sheet),
        )


def execute_trade(session: TradeSession) -> TradeSession:
    """Atomically swap every staked item and staged coin (#2990).

    Two-phase ``select_for_update`` shape:
    lock the staked items and the session row, re-verify ``ACTIVE`` + both confirms, then read
    every staked item again and re-verify it's still held by the party who staked it
    (``_lock_and_verify_stakes``, which also re-checks ``can_give``). Any
    mismatch aborts the *whole* trade — no partial swap. Everything from the
    session lock through the final status write is one ``transaction.atomic()``
    block, so there is no window where an item or coin left one side without
    landing on the other.
    """
    try:
        with transaction.atomic():
            # The items first, the session second: whoever eats or crafts with a staked item
            # holds its row before take_off_the_table asks for the session's.
            staked = TradeItemStake.objects.filter(session=session).values("item_instance_id")
            list(ItemInstance.objects.select_for_update().filter(pk__in=staked).order_by("pk"))
            locked_session = TradeSession.objects.select_for_update().filter(pk=session.pk).first()
            if (
                locked_session is None
                or locked_session.status != TradeSession.Status.ACTIVE
                or not locked_session.initiator_confirmed
                or not locked_session.counterparty_confirmed
            ):
                raise TradeNotActive

            if (
                locked_session.initiator_sheet.character.location
                != locked_session.counterparty_sheet.character.location
            ):
                raise RecipientNotAdjacent

            stakes = list(
                TradeItemStake.objects.filter(session=locked_session).select_related(
                    "offered_by_sheet",
                ),
            )
            locked_items = _lock_and_verify_stakes(locked_session, stakes)
            _require_staged_coin(locked_session)
            _relocate_all_stakes(locked_session, stakes, locked_items)
            _transfer_staged_coin(locked_session)

            locked_session.status = TradeSession.Status.COMPLETED
            locked_session.resolved_at = timezone.now()
            locked_session.save(update_fields=["status", "resolved_at"])
            return locked_session
    except _ABORT_RESETS_CONFIRMS:
        # A bare queryset .update() would bypass SharedMemoryModel's identity
        # map — the cached instance callers (confirm()'s test, the action
        # layer) hold would keep stale in-memory confirm flags even though
        # the row changed. Save through the instance instead so the cache
        # and the row agree (#2990).
        session.initiator_confirmed = False
        session.counterparty_confirmed = False
        session.save(update_fields=["initiator_confirmed", "counterparty_confirmed"])
        raise
