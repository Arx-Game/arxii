# Trade (#2990)

Player<->player negotiated exchange: each side stages items and/or coin,
either side may restage until both explicitly confirm, and the swap executes
atomically. Barter (goods-for-goods, mixed with coin) falls out of the same
primitive for free — nothing distinguishes it as a separate mode. Lives in
`world/items/trade/` (submodule per ADR-0017, beside `world/items/market/`
— a different shape: two-sided negotiation vs. posted-price buy-now).
Auction is deferred to its own follow-up issue (no bid/lot/time-boxed-escrow
substrate exists; not two-party-confirm shaped).

## Models (`world/items/trade/models.py`)

- **`TradeSession`** — `CharacterSheet`-keyed (#684: the body owns items, not
  the account or a persona) `initiator_sheet`/`counterparty_sheet` pair, each beside the
  face that side trades as (`initiator_persona`/`counterparty_persona` and the kept face
  names, #5403); every screen and the item's history name those faces. The REST payload carries
  no sheet number: `viewer_is_initiator` and each stake's `offered_by_me` say whose side is whose;
  `status` (`PROPOSED` -> `ACTIVE` -> `COMPLETED`/`CANCELLED`);
  `initiator_confirmed`/`counterparty_confirmed`; plain
  `initiator_coppers`/`counterparty_coppers` columns (one scalar per side).
  No DB-level "one open session per pair" constraint — `propose_trade`
  checks either direction inside its own transaction instead.
- **`TradeItemStake`** — one row per staged item; `session`, `offered_by_sheet`,
  `item_instance`. No DB constraint blocks double-staking across sessions
  (can't express "no other open session" in a `UniqueConstraint`) —
  `stake_item` and `execute_trade` both re-verify possession under
  `select_for_update`.

## Services (`world/items/trade/services.py`)

`propose_trade` (adjacency + self-trade + existing-open-session guards) ->
`accept_trade` (`PROPOSED` -> `ACTIVE`) -> `stake_item`/`unstake_item`/
`set_coin_offer` (any offer-table change resets both confirms; `stake_item`
runs the same `require_hot_goods_consent` gate `give()` uses, promoted out of
`flows.service_functions.inventory` to a plain `CharacterSheet` signature so
both callers can share it) -> `confirm` (sets the caller's flag; calls
`execute_trade` once both are `True`) -> `execute_trade` (the atomic core) or
`cancel_trade` (either party, any time before `COMPLETED`; nothing to roll
back — stakes are declarations, not escrow).

An item that is used up, or that has less left in it, leaves the table (#5758):
`consume_item_charges`, `destroy_consumed_item_instance` and `consume_materials` call
`take_off_the_table`, which goes through `unstake_item`. Both confirms are taken back and both
sides get the frame.

`execute_trade` mirrors `resolve_crossing_offer`'s
(`world.magic.services.crossing`) two-phase `select_for_update` shape: one
`transaction.atomic()` block locks every staked item and then the session row,
re-verifying `ACTIVE` + both confirms + each item's current holder before
moving anything; both purses are checked then too, because a rollback does not take a
moved item back from the identity map (#5758). A mismatch (item moved/destroyed/vaulted since staking, or
the purse now short) aborts the *whole* trade — session stays `ACTIVE`, both
confirms reset to `False` (in a fresh statement after the transaction rolls
back, so the reset survives even though everything else in the aborted
attempt doesn't), and `TradeItemUnavailable` (or the underlying
`RecipientNotAdjacent`, or `TradeCoinShort`) propagates. `TradeCoinShort` names the side
that can't pay by the face it trades as and gives no sum, because either side may read it.
On success, each item moves through
`items.services.holding.hand_item_over`, as a gift does, with an
`OwnershipEvent(TRANSFERRED, notes="trade #<id>")` per item. What is in a staked bag was not on
the table and stays with the bag's owner (`holding.leave_contents`), as in a ware sale. What in it
already belongs to the receiver goes along in the bag. Coin moves
both directions through `currency.services.transfer` — the single money
mutation point.

## Surfaces

- Actions (REGISTRY): `propose_trade`, `accept_trade`, `stage_trade_item`,
  `unstage_trade_item`, `set_trade_coin`, `confirm_trade`, `cancel_trade`
  (`actions/definitions/trade.py`) — thin over the services above, each
  owning its own prerequisite checks (adjacency, session/stake membership).
  `propose_trade` asks `TradePartnerPrerequisite`, which asks the service's own
  `require_can_propose`; the menu on a name asks the same prerequisite (ADR-4030),
  so Trade is offered exactly when a proposal would be taken, and shows the refusal
  otherwise (#5758). Two cases have no row at all (`trade_is_closed`): a block between the two
  players, refused with the shared "`<name>` is not receptive." as for Challenge (ADR-0204,
  ADR-5412-A), and an NPC nobody is playing, refused with "They can't trade."
  The room lines of a trade name both by the faces they trade as: the other side by that face's name once they left or changed it, and an actor who no
  longer wears it says nothing.
- REST (read-only): `/api/items/trade-sessions/` — IC-scoped to sessions
  where the viewer's active character is either party; every mutation
  dispatches through the actions above. `?status=` may be given several times
  (`?status=proposed&status=active` is the open trades). `partner_persona_id` is the
  face the other side trades as, the number the room list has for them. The stakes are
  read from `TradeSession.cached_item_stakes`, which any stake write drops.
- The `trade_state` frame (#5758, `world/items/trade/notifications.py`): after each
  change commits, both sides' characters are sent `{session_id, status, offered_by}` and
  the page reads the trade again. The services send it, once per change, a refused swap
  that took the confirmations back included. `offered_by` is the proposing face's name, on
  a new proposal and for the invited side only; the frame carries no other name and no id
  of a character, sheet or persona.
- Web: `TradePanel` (`frontend/src/trade/components/TradePanel.tsx`) — a
  two-column staging card (your offer / their offer), an item picker sourced
  from the viewer's `carried_items` (`useInventory`), coin input, and
  confirm/cancel controls. It reads `viewer_is_initiator` and `offered_by_me` (#5403).
  `TradeWindow` (#5758) shows one per open trade in the game page's centre column, above
  the feed, so the line a player types on stays clear, on a phone too. A trade starts from
  Trade in the menu on a name. The invited player gets a toast on any page, whose View opens
  the game page as the character it is for, and answers in the window with Accept or Decline.
  `handleTradeStatePayload` reads the trades again on each frame, and the inventory, the
  worn things and the purse once one is done; a reconnect reads the trades again too. The
  window goes when the trade is done or cancelled.
- Telnet: no bespoke grammar shipped yet beyond the actions themselves being
  reachable via the generic dispatch seam — a `trade`/`stage`/`confirm`/
  `cancel` command shim is a small follow-up, not required for the web-first
  experience the actions already serve.

## Deferred

- **Auction** — its closing seller<->winner handshake may reuse
  `TradeSession`, but the bidding machinery (lots, time-boxed escrow, N
  bidders) is its own design pass.
- **NPC-initiated trade** — out of scope; NPC vendor interaction is the
  market's job.
- **Remote/cross-room trade** — co-location required, matching `give()`'s
  `RecipientNotAdjacent` precedent.
- **Auto-cancel on room-leave** — the Adopted default re-checks adjacency at
  confirm/execute time instead of wiring a movement-triggered hook; either
  side can `cancel_trade` explicitly if the other wanders off. The same goes for a
  player who leaves the game: the trade stays open and is there when they return. The
  window says `<name> is not here.` while the room list has nobody under the face the
  other side trades as, so a mask taken off reads as gone and the line joins nobody to it (#5758). The
  swap itself asks only that both characters are in one room.
