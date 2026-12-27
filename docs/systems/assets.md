# Assets: owned NPCs (#1872)

An `NPCAsset` is a named NPC that a character, or an organization, holds as an informant,
contact, personal favor, guard, fan or minor ally (`AssetRoleContext`). Code:
`src/world/assets/`. Affection is not stored on the asset; it is the `NPCStanding` row for the
same two personas. Promotion is modeled as an ordinary NPC offer
([ADR-0091](../adr/0091-npcasset-promotion-as-offer.md)).

## Models

- `NPCAsset`: exactly one holder (`promoter_persona` or `promoter_org`), the NPC's
  `asset_persona` (co-owners share it), role context, `status`, `acquisition_source`,
  `weekly_income` and `uncollected_pool`.
- `DistinctionAssetGrant`: staff-authored `Distinction` to starting asset (role, role context,
  name, affection). `reconcile_distinction_asset_grants` applies it at character creation.
- `AssetTaskIntelDetails`, `CluePool`, `CluePoolEntry`: what an intel task can bring back.

## Getting an asset

`AssetAcquisitionSource` names the routes:

- **Promotion**: an offer of kind INFORMANT, CONTACT, PERSONAL_FAVOR, GUARD, FAN or MINOR_ALLY,
  with a check against a nameless functionary in the room. The NPC keeps the job; see
  [npc-lifecycle.md](npc-lifecycle.md), "dual-mode recruitment" and extraction.
- **Distinction grant**: the sidecar above.
- **Coercion** (`coerce_into_asset`, needs leverage) and **charm** (`charm_into_asset`, needs
  the target charmed by the holder).
- **Introduction** (`introduce_asset`, telnet `asset introduce <asset>=<ally>`): a co-present
  ally becomes a co-owner
  ([ADR-0133](../adr/0133-asset-co-ownership-is-independent-per-owner.md)).

A holder may give an asset to an organization they belong to (`transfer_asset_to_org`).

`ensure_asset_promotion_content` builds a sample role with promotion offers. Only tests call it.

## Status

`transition_asset_status` is the one writer. Compromised can recover; lost and dismissed are
final. Consequence effects and stake resolutions call it
([ADR-0092](../adr/0092-asset-lifecycle-via-consequence-pools.md)).
`transition_assets_for_dead_character` would mark a dead NPC's assets lost, but nothing in the
game calls it yet.

## Tasking an asset

Both are NPC offers, hidden when there is nothing to get. Org-held agents and dispatched tasks
are in [tasking.md](tasking.md).

- **Intel** (`ASSET_TASK_INTEL`): a check, then a weighted draw from the offer's `CluePool`,
  skipping clues the holder has. The pool is finite, so staff add clues to refill it
  ([ADR-0081](../adr/0081-income-requires-collection.md): no passive yield).
- **Income** (`ASSET_TASK_COLLECT`): `weekly_income` piles up in `uncollected_pool` with no cap.
  `collect_asset_income` rolls Tax Collection; a catastrophe loses the whole pool.

## API

`NPCAssetViewSet` (`/api/assets/`): the requester's own assets, with the actions `extract`,
`donate` and `introduce`. Staff see all. A non-staff GM also sees assets held by characters in
stories they lead, searched by `?name=` for the stakes editor. Never every player's assets.
