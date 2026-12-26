# Currency and Org Economy

Money for characters and organizations: purses, treasuries, the income that organizations have
to go and collect, debts and contracts, physical coin, favor tokens, and the org item vault.

**Code:** `src/world/currency/`. The vault and bulk material stock live in `src/world/items/`.
Related: [items.md](items.md), [market.md](market.md), [societies.md](societies.md),
[houses.md](houses.md), and `docs/roadmap/crafting-economy.md`.

## Ledger money

`transfer` is the audited way to move money, and new code uses it. A transfer with no source is a
mint and one with no destination is a sink. It refuses a non-positive amount, a transfer with
neither side, two sources or two destinations, and insufficient funds, and it row-locks both
sides. Edict upkeep, crisis pay-offs and payouts, bribes, fines and confiscation still write
balances directly and leave no transfer row. A caller with several payments in one transaction
calls `lock_holders` first. It locks every purse and treasury in one order, so two people who pay
each other at the same moment both pay.

Every transfer leaves a `CurrencyTransfer` row. Each side records the holder's kind and name
when first saved, so deleting a character or organization keeps its money history: the holder
foreign keys go null and the snapshot stays (#4467).

`CharacterPurse` belongs to a character sheet and `OrganizationTreasury` to an organization.
`GET /api/currency/purse/{character_id}/` returns the balance to the player holding the
character or to staff, and 404 to anyone else.

## Income is collected, never paid out by itself (ADR-0081)

Each `OrgIncomeStream` adds its gross to `uncollected_pool` once a week
(`accrue_income_stream`). The pool has no cap and nothing lands on its own.

- A `TERRITORY` stream's gross is recomputed from the held land every cycle
  (see [societies.md](societies.md)).
- A `LEVY` stream accrues nothing itself; the businesses under it feed it.
- A domain holding's yield follows its domain's prosperity, the holding's level and any
  standing edict. An open org-level crisis cuts every stream the org runs.

`collect_org_income` is the dispatch that brings money in. It takes every pooled stream at
once, and the pools empty the moment the attempt starts.

1. A member lying low shrinks crime kickups in that area before the gather.
2. A Tax Collection check chooses a band (`COLLECTION_BAND_PCTS`). A catastrophe loses
   everything. A mission that already decided the outcome passes `success_level_override`
   and no check is rolled.
3. Graft (`OrgEconomicsProfile.graft_pct`) comes off the collected amount.
4. The net lands stream by stream in proportion, through `process_income_stream`, which applies
   debt withholding and records the declaration.
5. Pending materials and gems ride the same band and graft (see [items.md](items.md),
   "Holding production and collection"). An org with materials and no coin can still collect.

The check's difficulty comes from the streams' `area`: net crime minus order moves it from
Normal at the level of the collector's scene, a tenth of a level per point, between Trivial and
Harrowing, and the worst stop decides (#5405). `collect_asset_income` collects one personal
asset's pool into the collector's purse, at Normal, with no graft.

`improve_org_domain` is the investment attempt. A partial result lowers graft a step, a full
success also raises every stream's gross, and a failure changes nothing.

The two checks are seeded by `world/seeds/governance_checks.py`: Tax Collection (presence,
Leadership, Stewardship) and Domain Investment (intellect, Scholarship, Economics).

### What the collection pays out

`collect_and_distribute` is the dispatch the live callers use (the summoned collector and the
task landing). Each step is atomic on its own, so a later failure does not undo an earlier one.

1. `collect_org_income`.
2. `service_debt_principal`: a fixed share of the gross (`DEBT_PRINCIPAL_GROSS_PCT`) pays debt
   principal, oldest debt first, before anyone else draws. A debt marked diverting is skipped,
   and a catastrophe pays nothing.
3. `distribute_allowance`: `ALLOWANCE_SURPLUS_PCT` of what is left splits among active members.
   The head cannot withhold it.
4. `distribute_material_allowance`: `MATERIALS_ALLOWANCE_PCT` of each category landed splits
   into the members' material buckets, never more than the org stock holds.
5. `auto_sell_excess_materials`, always last: stock above `MATERIAL_AUTO_SELL_THRESHOLD` sells
   into the treasury at the row's `asking_price_pct`. An asking price of 0 means never sell, and
   a row nobody priced sells at `DEFAULT_ASKING_PRICE_PCT`, the personal material sale rate.

An active member is one whose player logged in within `ACTIVE_WEEK_LOGIN_DAYS`. A character
with no current player does not count.

`withdraw_from_treasury` is the discretionary spend: a member with spend authority
(`can_spend_treasury`) draws to their own purse. It only ever runs from a player's action and
must never be automated, so an unplayed head cannot empty the coffers.

### Stewarding material stock

`grant_material_stock` gives one member some of the org's stock, and `set_asking_price` sets
what the automatic sale charges (`world/items/services/org_materials.py`). Both need
`can_steward_org` (a leader or the domain steward). Each grant and sale writes an
`OrgMaterialLedgerEntry`, readable by any member at
`GET /api/currency/org-books/{org}/material-ledger/`.

## The weekly pass

`run_weekly_economy` runs on the Sunday rollover, in this order: dormancy stamps, loan
interest, territory streams, income pooling, material production, asset income, debt service
withheld from the pools, obligations, contracts, wages, businesses. The order matters. A house nobody plays is marked dormant first: its pools, material production and loan
interest stand still. Debts take their cut before
tithes are worked out (#4435). Each row's failure is isolated.

Obligations (tithes, taxes, dues) are a percent of declared income not yet settled. A played org
that collects nothing declares nothing, so it owes no more tithes, though loan interest still
accrues. An org that cannot afford an obligation settles nothing that week and tries again the
next.

Two cron bands around the income pass run the purse drain of the "Somehow Always Broke"
distinction (ADR-0150): `snapshot_purse_drains` records each balance before income, and
`run_purse_drains` empties the purse down to what that week brought in, above a floor. The
row sets the percent taken, and can draw it at random or take the whole purse (#5381). The
config is `DistinctionPurseDrain`, kept in this app so `distinctions` does not depend on
currency (ADR-0010). `DistinctionStartingGrant` pays coppers into the purse once at character
creation.

## Physical coin (#1909)

Money can leave the books as a real item that can be dropped, given, stowed or stolen.

- `mint_loose_cache` makes any amount with no fee. `mint_instrument` makes a fixed
  denomination and takes a fee (`MINT_FEE_PCT`) as a sink.
- `redeem_instrument` turns any coin back into money, fee-free, and destroys it by the items
  destroy rule, so a coin with a history keeps it.
- Actions `withdraw_coins`, `deposit_coins` and `give_coins`; telnet `withdraw coins`,
  `deposit` and `give <amount>`. `parse_coppers` reads text such as `1g 2s 3c`.

## Golden Hares (#2428)

A favor token is an org's marker for one deed done for it. It is not money. It is an ordinary
item that can be traded, but only the issuing org can redeem it (`redeem_favor_token`), so
trading changes who carries it and never who it is owed to. Redeeming soft-destroys the item
and keeps both rows as provenance. A GM hands one out with the `gm_award_progression` action
(`award_type="favor_token"`); no mission reward mints one.

## Org books (web)

`OrgBooksViewSet` (`/api/currency/org-books/{org}/`, page `frontend/src/org_books/`) shows the
treasury, graft, streams and pools, debts, obligations, contributions and ledger. Every member
may read it, including the `vault-events/` and `material-ledger/` sub-routes.

## Org vault

An organization can hold items (`world/items/services/org_vault.py`, the only writer of
`VaultHolding`). Custody is the row: a vaulted item has no holder and no game object, and
withdrawing builds a new object in the recipient's inventory.

- Any active member may deposit an item they hold. Withdrawing needs a rank at or above
  `OrganizationVault.withdraw_rank_max` (`can_access_vault`, mirrored in one batched query by
  the boon listing, so keep the two in step). A withdrawer may send the item to someone else.
- Every deposit and withdrawal writes an append-only `OrgVaultEvent`. That audit trail is how
  embezzlement is discovered, so any member may read it.
- This is not the room-feature vault, which locks loose items in a room.

**Where it is done.** `VaultDepositAction`, `VaultWithdrawAction`, `TreasuryWithdrawAction`
(coin) and `DeliverCollectionAction` work only in a room with an active `BANK` room feature.

**The return leg.** A collection that delivers gems puts them in the collector's hands with one
`VaultTransit` row each. `resolve_vault_transit` ("Deliver the Take") deposits them, except the
ones the carrier chooses to keep. Keeping one books no vault event: the gap between the tally
and the deposits is the clue. It takes both the carrier's choice and `can_embezzle_from`: the
carrier must be a played character, and the highest-ranked other played members, even if they
rank below the carrier, must all admit them in the `embezzlement` consent category. Only when no
other member is played can nobody object. The whole delivery fails if a carried item has been passed on.
