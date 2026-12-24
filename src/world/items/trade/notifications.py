"""Tell both sides of a trade that it changed (#5758).

A slim ``trade_state`` frame, the shape ``combat_encounter_state`` and ``missive_arrived``
have: each client reads the trade again over REST when it arrives, so nobody needs a reload.

A side is named only by the face it trades as (``TradeSession.name_of``), and the frame carries
no character, sheet or persona id.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING

from django.db import transaction

from web.webclient.message_types import TradeStatePayload

if TYPE_CHECKING:
    from world.items.trade.models import TradeSession


def notify_trade_changed_on_commit(session: TradeSession, *, proposed: bool = False) -> None:
    """Send both sides the frame once the change is saved (at once outside a transaction).

    ``proposed`` marks a new proposal: the invited side is then told whose it is. ``msg``
    reaches only the sessions playing a character, so a side nobody plays hears nothing and
    finds the trade when its player comes back. A failed send never undoes the trade.
    """
    status = str(session.status)
    offered_by = session.name_of(session.initiator_sheet_id) if proposed else ""

    # A hook for each side, so a send that fails for one still reaches the other.
    for sheet, name in ((session.initiator_sheet, ""), (session.counterparty_sheet, offered_by)):
        payload = asdict(TradeStatePayload(session_id=session.pk, status=status, offered_by=name))
        transaction.on_commit(
            lambda sheet=sheet, payload=payload: sheet.character.msg(trade_state=((), payload)),
            robust=True,
        )
