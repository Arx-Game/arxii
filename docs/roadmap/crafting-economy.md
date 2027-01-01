# Crafting, Fashion & Economy

## #2540 — all three slices complete pending content passes (2026-08-27)

Distribution wiring (slice 1), the generalized material economy (slice 2), and Boon
completion (slice 3, `scenes/CLAUDE.md` — item pointers, `MATERIAL` boon kind + honest
unavailability, ask flavors, the standing-gap audacity shift; ADR-0235) are all built and
tested. What remains is content/tuning, not code:

- **Minister seam (#2239)** — the domain-cron `minister_bonus` passthrough on
  `roll_gem_haul` stays schema-only; wiring an appointed Minister's Stewardship into the
  improvement/production check is a separate future increment (see "Remaining domain-cron
  sub-slices" below).
- **Patronage-petition specialization hole** — the plain `Boon` template still rolls bare
  `Persuasion` with no specialization (`seeds/social_actions.py`'s `("Boon", "Persuasion",
  ...)` row); the #2540 spec ruled every boon ask should carry the closest thematic
  specialization, and if none fits the "asking a patron/superior for something" flavor,
  that's a flagged skill-list hole, not a force-fit (see
  `feedback_persuasion_checks_carry_specialization`). Slice 3's three named flavors (Con /
  Charm / Menace) each roll a composed CheckType that already carries a specialization
  (e.g. Con = Persuasion + Manipulation spec); the plain `Boon` template is the one
  remaining unaddressed case, and — per the originating spec review — this gap is still
  **unflagged** in the skills-list audit. Filing that flag (not building a new
  specialization) is the next actionable step.
- **PLACEHOLDER magnitudes awaiting Apostate's tuning pass**: `BOON_AFFECTION_COST` (15),
  `RANK_GAP_TIER_BANDS` (`((5, 1), (10, 2))`), `BOON_SUM_TIERS`' pcts/shifts, `BOON_HELD_ITEM_TIER_SHIFT`/
  `BOON_DEED_TIER_SHIFT`, and the material economy's `MATERIALS_ALLOWANCE_PCT`/
  `MATERIAL_SALE_RATE_PCT`/`MATERIAL_AUTO_SELL_THRESHOLD` — all functionally complete,
  none tuned against real play data.

## Built (2026-09-05, #696 gap 6 - steward material grants + the house-set asking price)

The discretionary layer over slice 2's automatic machinery: a steward chooses who gets house
material and what rate the house liquidates at.

- **`grant_material_stock(*, organization, material_category, value, to_sheet, granted_by)`**
  (`world.items.services.org_materials`, `@transaction.atomic`) - the steward picks one member
  and an amount, unlike `distribute_material_allowance`'s automatic even split. Gated on
  `houses.services.can_steward_org` (org leader OR the `domain-steward` office holder - the
  org-level half of `can_administer_domain`, factored out so org-scoped acts don't need a
  Domain in hand); the recipient must hold an active membership. Debits `OrgMaterialStock`
  under `select_for_update` (raises `InsufficientMaterialStock` when short - nothing moves),
  credits the recipient's existing `MaterialBucket` via `credit_materials` (so the
  crafting-spend path is unchanged), and writes one GRANT `OrgMaterialLedgerEntry`. Surfaced
  via `GrantMaterialAction` (key `grant_materials`, `actions.definitions.domains`).
- **The asking price replaces the fixed auto-sell rate** - `OrgMaterialStock.asking_price_pct`
  (default `DEFAULT_ASKING_PRICE_PCT` = the old fixed 40%, so an unpriced stock liquidates
  exactly as before). `auto_sell_excess_materials` now prices each category's excess at its
  row's pct and writes one SALE `OrgMaterialLedgerEntry` per category sold; a pct of 0 means
  "never sell" (the zero-copper guard skips the row). Ruled during planning: the asking price
  RIDES the shipped auto-sell - ONE liquidation path; the separately designed weekly merchant
  sale (demand curve on the cron) was DROPPED. Set via
  `set_asking_price(*, organization, material_category, pct, by)` (same stewardship gate,
  bounded 0..PLACEHOLDER `MAX_ASKING_PRICE_PCT`), surfaced via `SetAskingPriceAction`
  (key `set_asking_price`).
- **`OrgMaterialLedgerEntry`** (`world.items.materials_models`) - the append-only audit rail
  (`OrgVaultEvent` analogue for bulk material): organization, material_category, kind
  (GRANT/SALE), value (material value moved, not sale proceeds), nullable
  `counterparty_sheet` (the grant recipient; null for sales). Member-only read at
  `GET /api/currency/org-books/{org}/material-ledger/`, same any-active-member posture as
  `vault-events` (an audit trail gated behind the authority it audits couldn't catch that
  authority's abuse).

## Built (2026-08-26, #2540 slice 2 — personal + org material selling, Task 5)

Closes the loop on the crafting draw: material value can now leave the economy as coppers on
both ends, personal and org.

- **`sell_materials(*, seller_sheet, material_category, amount)`** (`world.items.market.services`,
  `@transaction.atomic`) — sells `amount` of a member's `MaterialBucket` value at a PLACEHOLDER
  `MATERIAL_SALE_RATE_PCT` (40%), coppers minted straight to the seller's purse. Frictionless by
  design (Apostate, ADR-0234): no stall, no NPC, no location gate, unlike the fence (#2862) —
  bulk material is abstract value, not a haggled-over physical good. The coin computation runs
  BEFORE the bucket debit, so a sale too small to round up to one copper is refused outright
  rather than burning bucket value for nothing. Surfaced via `SellMaterialsAction`
  (`actions.definitions.market`, key `sell_materials`).
- **`auto_sell_excess_materials(*, organization)`** (`world.currency.services`,
  `@transaction.atomic`) — the org-level sibling: liquidates any `OrgMaterialStock` row over the
  PLACEHOLDER `MATERIAL_AUTO_SELL_THRESHOLD` at the same `MATERIAL_SALE_RATE_PCT`, into the
  treasury. Called ONLY at the end of `collect_and_distribute`, after the materials allowance
  leg — never the weekly cron directly, since an unpiloted scheduled sale would be exactly the
  "automatic gain" ADR-0081 forbids. Rows locked under `select_for_update`, the same discipline
  the allowance leg uses since both debit the same stock table.
- **Fix round: both sell paths made atomic** (`sell_materials` AND `sell_to_fence`, commit
  `32b1a8d37`) — a mid-sale exception (e.g. the coin `transfer` call raising) previously left a
  spent-but-unpaid seller: the bucket/item was already gone but no coin had landed. Both now
  wrap the full debit-then-pay sequence in `@transaction.atomic`.
- **See also ADR-0234** for the "frictionless personal sale, collection-scoped org auto-sell"
  ruling and the systemic idmapper-rollback-staleness observation this fix round surfaced (a
  rolled-back `SharedMemoryModel` mutation can read stale in-memory values until
  `flush_instance_cache()` — ADR-0008 trade-off, not a defect of this slice).

## Built (2026-08-26, #2540 slice 2 — materials allowance, "the crafting draw", Task 4)

The member-share leg of the crafting draw off `OrgMaterialStock` flagged as unbuilt in
the distribution-wiring slice below now ships:

- **`distribute_material_allowance(*, organization, landed_by_category)`**
  (`world.currency.services`) — the materials analogue of `distribute_allowance`: for
  each `(MaterialCategory, landed)` a collection just landed, a PLACEHOLDER
  `MATERIALS_ALLOWANCE_PCT` (`currency.constants`) share splits evenly across the org's
  active piloted members (`_active_allowance_sheets`, extracted from `distribute_allowance`
  so both legs share one member scan) into each member's `MaterialBucket`
  (`items.gems.buckets.credit_materials`). `OrgMaterialStock` is debited (`select_for_update`)
  by exactly the total actually credited — `per_member * member_count`, whole-value
  division, floor remainder stays in stock — capped at the stock's current value so a
  concurrent spend can never drive it negative. Returns
  `MaterialAllowanceResult(total_by_category, member_count)`.
- **Wired into `collect_and_distribute`** right after the coin allowance leg, off
  `collection.landed_by_category`; `DistributionResult` gains
  `material_allowance: MaterialAllowanceResult`. Both live call sites
  (`npc_services.effects.run_collection`, `tasking._land_route_collection`) append one
  report line ("Raw materials went out to N members") only when
  materials actually went out.
- The minister seam (#2239) remains the only unbuilt domain-cron sub-slice.

## Built (2026-08-26, #2540 slice 2 — generalized material production, Task 2)

Rewires the weekly cron off the gem-mine-only interim shape from Task 1 onto every
material source a holding carries:

- **`accrue_holding_materials`** (`world.items.materials_production`, new module —
  the general orchestration doesn't belong in the gem-specific `gems.mining`, which
  keeps just the pure `roll_gem_haul` engine) replaces the deleted `accrue_mine_cycle`.
  Iterates `holding.material_sources`: a `GEM_MINE` source still rolls
  `roll_gem_haul(mine_quality=source.quality, minister_bonus=...)` (rare finds +
  common value, `minister_bonus` passthrough kept for the schema-only #2239 seam); a
  `BULK` source produces flat `quality * BULK_YIELD_PER_QUALITY` (new constant,
  PLACEHOLDER 100, `world.items.constants`) with no rare finds. Both credit the
  stream's per-category `StreamMaterialPool`; a holding may carry any mix of sources
  and both kinds accrue in one call. Returns `MaterialHaul`
  (`common_value_by_category: list[tuple[MaterialCategory, int]]`, `rare_finds:
  list[ItemInstance]`) — the multi-source generalization of `GemHaul`. A holding with
  no income stream accrues nothing (mirrors the old guard).
- **`_weekly_mine_accrual`** (`world.currency.services`) now calls
  `accrue_holding_materials(holding=holding)` instead of the deleted
  `accrue_mine_cycle`; the `run_weekly_economy` registry key renamed
  `"gem_mines"` → `"materials"`.

## Built (2026-08-26, #2540 slice 2 — material economy schema, Task 1)

Rename-and-widen schema pass generalizing the Build 0b gem-only stock models to any
bulk material, ahead of non-gem material content:

- **Gem stocks generalized + moved.** `CommonGemBucket`/`StreamCommonGemPool`/
  `OrgGemStock` → `MaterialBucket`/`StreamMaterialPool`/`OrgMaterialStock`, moved out
  of `world.items.gems.models` into a new `world.items.materials_models`; each
  model's `tier` FK → `material_category`. Genuinely gem-specific models (`GemGrade`,
  `GemDetails`, `GemInstanceDetails`, `PendingRareFind`, `Adornment`) stay in
  `gems.models`. Service functions renamed to match: `common_gem_value`/
  `credit_common_gems`/`spend_common_gems` → `material_value`/`credit_materials`/
  `spend_materials` (`world.items.gems.buckets`); `credit_org_gems` →
  `credit_org_materials` (`world.items.gems.collection`, now kw-only
  `material_category=`).
- **`DomainHolding.mine_quality`/`common_gem_tier` dropped**, replaced by
  `HoldingMaterialSource` (`world.societies.houses.models`): a holding can now carry
  more than one production source, each with its own `quality` + `material_category`
  + `source_kind` (`MaterialSourceKind.BULK`/`GEM_MINE`, `world.items.constants`).
  `accrue_mine_cycle` reads the holding's `GEM_MINE` source row (interim edit — Task 2
  rewires the function wholesale); `_weekly_mine_accrual` now queries
  `material_sources__isnull=False`.
- **Deviation from spec:** the brief asked to rename `InsufficientCommonGems` →
  `InsufficientMaterials`, but that name was already taken by a distinct,
  actively-used exception (`gather_consumable_pks`'s instance-shortfall error). Kept
  the two exceptions separate; the bucket/stock-shortfall one is
  `InsufficientMaterialStock`.

## Built (2026-08-26, #2540 — distribution wiring slice)

House distribution goes live end-to-end (spec ratified 2026-07-20 on #2540); this
activates machinery the earlier #930/#2540 slices built but left half-wired:

- **`collect_and_distribute` dispatched everywhere collection lands** — both live
  call sites (the active piloted collection, `npc_services.effects.run_collection`,
  and the route-graded mission landing, `tasking._land_route_collection`) now run
  debt-first principal service (`service_debt_principal`) and the active-piloted
  allowance split (`distribute_allowance`) on every collection, not just a bare
  `collect_org_income`. `success_level_override` threads through for the
  already-graded mission path.
- **`TreasuryWithdrawAction`** (key `treasury_withdraw`) — the discretionary
  treasury→purse draw #930 never built, now player-reachable and bank-gated (the
  Layer 4 access-surface ruling extends to coin, not just vault items).
- **BANK `RoomFeatureKind` seeded** (`ensure_bank_kind`,
  `world/room_features/seeds.py`) — the WHERE gate the vault and treasury actions
  share (a bank room on grid, or an owner-installed bank-access decor feature).
- **`DeliverCollectionAction`** (key `deliver_collection`, "Deliver the Take") —
  the collection mission's return leg over `resolve_vault_transit`; embezzlement
  goes live via `keep_item_ids` (subset-validated against the carrier's own open
  `VaultTransit` rows, resolved atomically, double-gated by `can_embezzle_from`'s
  piloted-consent check).
- **Vault audit reader** (`GET /api/currency/org-books/{id}/vault-events/`,
  `OrgVaultEventSerializer`) — member-gated, capped at 50, newest first. Kept
  deliberately invisible in the UI beyond the raw feed: the tally-vs-deposits gap
  is the in-world discovery hook for a skim, per `OrgVaultEvent`'s own docstring.

See [currency.md](../systems/currency.md) (Org vault and ledger money) and
[tasking.md](../systems/tasking.md) (Domain collection) for the wired detail.
At the time of this slice the **crafting-draw** off `OrgMaterialStock` and the
**minister seam** (#2239) remained unbuilt — this slice was distribution, not the
crafting-draw follow-on. The crafting draw's member-share leg shipped in Task 4 above
(`distribute_material_allowance`); the minister seam (#2239) is still open.

## Built (2026-08-22, #3292 - tavern games)

Coin-stakes dice gambling at a scene Place (spec on #3292): `wager open
<name>=<ante>` at a social hub, ante escrowed into a session pot via the
currency service (never a parallel ledger), highest-roll resolve (tied
leaders re-roll the whole table), refund-on-leave, and a per-character
weekly loss cap (`TavernGamblingConfig`, PLACEHOLDER magnitude) as the
escape valve. Public POSE/OUTCOME narration to the room. One seeded dice
game rides the clone-bootstrap seed path. Web Place-bar widget + telnet
`wager` namespace + `/api/tavern-games/`. See
[tavern-games.md](../systems/tavern-games.md). Deferred: cheating as a Skulduggery
move, card games with hidden state, NPC house games/rake, side bets, and a
real idle-session timeout sweep.

## Built (2026-08-02, #2886 — accents round 2)

- The ratified accent vocabulary (7 axes) + `AccentExclusion` oppositions;
  each accent doubles refinement cost; owner-only accent removal and item
  **recycling** (fraction-salvage, GM sign-off gate for legend-bearing
  pieces) with confirm dialogs on the item panel. Items finally have a sink.

## Built (2026-08-03, #2907 — fashion vocabulary, Phase A/B)

The Silhouette/Style layers of the fashion arc (spec on #2907; design capture
in the private design repo):

- **`Silhouette`** — the wearable form as a first-class catalog (umbrella
  hierarchy, wear families, cut/setting/silhouette prose skins); authored
  template default + family-validated crafter pick at making; crafted examine
  renders the form. Seed cluster `fashion` (PLACEHOLDER starter set).
- **`Style` re-ruled cultural/historical** — origin/era/founder; intent
  adjectives rejected as Accent-redundant. Ancient registers await the
  investigation-rediscovery loop.
- Remaining phases (issue #2907): cachet + showcase toggle + weekly-cron
  settlement, silhouette/style vogue momentum, item/outfit acclaim, and the
  deferred own-spec items (Beginnings knowledge packages, icon style-founding,
  earn-back loops, NPC-renown input).

## Built (2026-08-01, #2878 — crafting expressiveness)

The Accents/quality/prestige arc (spec on #2878; ADR-0192):

- **12-rung QualityTier ladder** (Poor→Legendary; PLACEHOLDER names pending
  Apostate's rename pass) + the separate 7-rung benefit-only **AccentLevel**
  adverb ladder. **Thread caps**: reachable rung = base (9 quality / 4 accent)
  + one per Thread woven into the crafting skill — divine+ is Gifted-only.
- **Material grade** (`ItemTemplate.material_grade`) feeds the quality score
  (`skill-capped roll + grade`) — materials are potential, never performance
  (ADR-0192, rejecting Arx 1's material→stat ladder and per-tier difficulty).
- **Accents** (`ItemAccent`): crafter-chosen per-instance style axes (allure,
  menace, …) — each raises craft difficulty and rolls its own thread-capped
  check; read by `crafted_modifier_value`, the equipment walk, and fashion
  presentations. Examine renders the mechanical line + #2066 dual-provenance
  credits (`crafted_provenance_line`, web + telnet shared).
- **Refinement projects** (`ITEM_REFINEMENT`, instant-completion): the
  deterministic guaranteed long road — no per-cycle rolls; threshold = value ×
  target rung; the crossing contribution needs a sufficiently thread-capped
  contributor (the master gate).
- **Prestige & fame**: worn-instance pricing folded into
  `recompute_persona_prestige_from_items`; first-making fame to both maker and
  designer personas, scaled by quality + accents (generalizes #2243).
- **Generic material ladders** seeded (`crafting_materials` cluster, 21 graded
  templates). Named canon materials (alaricite, steelsilk, …) await Apostate's
  row-by-row curation worksheet; gems stay in the gem economy; drug herbs are
  the #2862 natives.

## Built (2026-07-07, #2066 — the market)

- Two-tier commerce shipped: capital **market squares** (NPC material/
  reagent/necessity stock as pure sinks; PC stalls of **unfinished wares** —
  real crafted instances the buyer names and describes via a one-shot
  finishing pass) and **crafter shops** (standing craft-as-service offers:
  the buyer runs the attempt with the CRAFTER's skill at their shop, fee up
  front — Arx 1's real loop made consensual). Dual provenance: "Crafted by
  X, Designed by Y".
- Surfaces: web `/market` center + shop directory, telnet `market`
  namespace, 6 REGISTRY actions, org-hosted stall cuts feeding treasuries
  (#1884 stream), PLACEHOLDER seeds (cluster `market`).
- Design tenets recorded: distributed RP hubs over one crowded square; the
  description belongs to the player (no generated prose, ever).
- **Item-minting shipped** (corrected 2026-08-07, #3006 final review; this
  bullet was stale). `craft_create_item` (`world/items/services/crafting.py`)
  delegates to `run_crafting_recipe` and backs a real action, wired through
  telnet, web, and REST (#2211/#2881). The remaining gap is production data,
  not plumbing: `ITEM_CREATE` recipes are lore-authored content
  (ArxII-lore#64), with the kind-keyed Enchanting defaults for
  FACET_ATTACH/STYLE_ATTACH/GEM_CUT seeded pre-content (#3006 Task 2, above).
  Ware stock still comes from existing channels until the lore repo ships
  ITEM_CREATE recipe fixtures.
- **Standing-based service gating shipped (#2995).** A persona-bearing NPC
  seller (`MarketStall.shopkeeper_persona` / `CraftingServiceOffer.
  crafter_persona`) now reads `NpcRegard` (#1717) at purchase time — a
  functionary service the NPC extends, not a static shop window: standing
  shifts the price (PLACEHOLDER bands), gates reserved stock
  (`min_regard`), and past a hostile floor (PLACEHOLDER `-500`) refuses
  service outright. Scoped to persona-bearing NPCs only (class-1
  `Functionary` placements — e.g. the permit clerk — have no `Persona` to
  hold an opinion, ADR-0070); `WareListing`'s PC-stall path is unaffected
  (ADR-0085). See [market.md](../systems/market.md#standing-based-service-gating-2995).


**Status:** in-progress
**Depends on:** Items & Equipment, Magic (resonance/facets), Societies, Areas

## Overview
A rich economic layer that encompasses crafting, fashion, player housing, businesses, and domain management. Crafting was extremely popular in Arx 1 and will be central to Arx II. The fashion-to-resonance feedback loop is unique: assembling a wardrobe that complements your magical motif literally makes you more powerful.

## Key Design Points
- **Crafting as hobby, not class:** Crafting is separate from Path identity. Paths represent a character's adventurer calling; crafts are hobbies or side professions. Avoids overlap with combat roles
- **Material acquisition:** Through world interaction (harvesting gameplay loops), economy (buying), mission rewards, and other sources
- **Recipes:** Discovered, learned, or purchased. Gated by crafting skill levels
- **Fashion-resonance loop:** Items have facets that map to character resonances. A character with a spider facet mapped to their predatory nature gets Praedari resonance bonuses. Assembling a wardrobe that's admired by others creates a feedback loop — social perception feeds magical power
- **Player housing:** Players buy/build rooms, decorate them (decorations give room statistics), run stores and businesses from them
- **Holdings:** Large-scale constructions with defensive stats, research labs, room-specific bonuses
- **Businesses and stores:** Player-run economic entities
- **Ships:** Ownable, upgradeable vessels (e.g., a pirate ship that gets equipped, crewed, and taken on missions)
- **Noble domains:** Territories with material generation, exports/imports, economic management
- **Game economy:** Materials, trade, imports/exports — largely player-driven through crafting and domain interaction
- **Economic progression:** Owning and developing assets is another progression axis alongside XP and Path steps

## What Exists

### Generic crafting framework + enchantment/attach economy (Spec D PR2 — #1031) — DONE

The enchant-and-attach flow for facets and styles is fully playable end-to-end.

**What was built:**

- **`CraftingRecipe` framework** (`world.items.crafting`). The old `FacetCraftingConfig`
  singleton was replaced by data-driven per-kind `CraftingRecipe` rows carrying check config,
  AP/anima costs, a default consumption policy, and three related sub-models:
  `CraftingMaterialRequirement` (ingredient requirements), `CraftingSkillCap` (skill-rank →
  quality ceiling ladder), and `CraftingRecipeConsequence` (weighted consequence pool with
  per-row `CostConsumption` override).

- **Material categories (Build 0a) — DONE.** A `MaterialCategory` equivalence class groups
  `ItemTemplate`s (e.g. "Precious Gemstones"), and `CraftingMaterialRequirement` may target a
  category (any member template satisfies it) instead of a single template — xor-enforced in
  the DB, matched through the shared `gather_consumable_pks` seam. This is the *eligibility*
  axis. **Value-denominated requirements** ("a bounty = N value of a tier") and per-stone
  size/value individuation are **Build 0b**, gated on the gemstone-value ladder brainstorm.
  Crafting execution and the quote both honor category requirements end-to-end (#5125: a quote
  row carries `requirement_id`, `material_category_id`, `item_template_id`, `name`,
  `is_optional`; the old `CategoryRequirementsNotQuotable` guard is gone).

- **Gem value model (Build 0b, slice 1) — DONE.** Gem *types* are `ItemTemplate` rows + a
  `GemDetails` sidecar (`quality_level` 1–15; tier = `MaterialCategory`; motif reuses
  `tied_resonance`); a cut gem *instance* is an `ItemInstance` + `GemInstanceDetails` carrying
  size/purity/cut `GemGrade`s (multiplier floor 1.0). Worth = `type_base × size × purity × cut`,
  folded into the wired `appraise()`. Design capture + verify-against-code review in the lore repo.

- **Gem adornment (Build 0b, slice 2) — DONE.** `Adornment` links a host `ItemInstance` to an
  embedded gem instance (with provenance); `adorn_item()` gates on
  `ItemTemplate.adornment_capacity`, embeds the gem, and adds its worth to the host's `lore_value`
  (so `appraise()` reflects it). `adorned_materials()` is the queryable "materials on this piece"
  seam the magic app reads. Safe craft-time path only.

- **What a piece is made of (#6158, part 1) — DONE.** A finished piece records its materials
  (`ItemMaterial`), the crafter chooses which held stacks to use, and a player can set a gem they
  hold into a piece they hold. Examine shows both, and both count toward the prestige of wearing
  the piece (ADR-6158).
- **Outfits gather acclaim (#6160, part 2) — DONE.** An outfit keeps its acclaim while half of
  what it was last shown with is kept, and an edit past that is saved as a new outfit. Worn, its
  acclaim raises its accents and is worth prestige. Judges at an event give it acclaim
  (ADR-6160).
- **The yearly Fashion Review (#6166) — DONE.** Players nominate outfits that gained acclaim and
  leave written votes at the Whisper House, and on New Year's Day the most acclaimed are listed.
  A voter of high standing gives far more than one of none. Staff still have to choose the room
  and the organization on production.

- **Adornments beyond gems (#6189) — DONE.** Staff tick `ItemTemplate.can_adorn` on a material, such
  as lace or bone, and a player can then adorn a piece with it as with a gem.

- **Gem cutting (Build 0b, slice 3) — DONE.** `cut_gem()` reuses a `GEM_CUT` `CraftingRecipe` +
  `perform_check` (skill feeds the roll) and resolves `success_level` to an improved cut `GemGrade`;
  a botch **shatters** the stone. The risky value-add axis, kept in the crafting family.
  **Player-reachable (#3006 Task 3) — DONE.** `CutGemAction` (key `cut_gem`, REGISTRY,
  `OwnsItemInstancePrerequisite` — the gem must be a held `ItemInstance`) is the shared
  `action.run()` seam; `GET/POST /api/items/gem-cuts/` + `GET .../quote/`
  (`GemCutViewSet`, mirrors `ItemFacetViewSet`/`ItemStyleCraftViewSet`) is the web face,
  and `craft cut item=<id>` (`CmdCraft`) the telnet one. The quote reports `ap_cost` /
  `base_difficulty` / `min_success_level` plus an explicit shatter-risk sentence — a
  botch deletes the gem — before the player commits. Market service-craft (cutting a
  catalog-row gem never yet minted as a held instance) stays out of scope; see
  `CutGemAction`'s docstring.

- **Risky adornment prying (Build 0b, slice 6) — DONE.** `pry_adornment()` completes the adornment
  lifecycle: a risky `perform_check` removes a set gem — freed to the pryer on success, **shattered**
  on a botch (the cut's shatter spine); the host's worth drops either way. High risk, high reward.

- **Gem mining engine (Build 0b, slice 4) — DONE.** `roll_gem_haul()` — the pure, deterministic
  haul generator: one mine cycle yields a common-gem **aggregate value** plus, rarely, a few
  **Rare-Find** gem instances (born uncut). Mine quality + minister bonus raise the Rare-Find
  chance and make better levels, sizes and purities less rare, though never likelier than the
  rung below (#6172); size/purity floored above common on a find. The multiplicative
  axes give the fat "remarkable find" tail for free.

- **Common-gem value buckets + bulk requirements (Build 0b, slice 5) — DONE.** `CommonGemBucket`
  (renamed `MaterialBucket` and generalized to `world.items.materials_models`, #2540 slice 2)
  holds a crafter's material value per category (never instanced); `CraftingMaterialRequirement`
  gains `required_value` — a "N value of {category}" bulk requirement drawing fungibly from the
  buckets ("gem-covered table, don't care which"), while named Rare-Find stones are never
  auto-consumed. The crafting cost path splits value reqs from 0a instance reqs. Remaining 0b
  work: risky prying/re-set and hard cut skill-cap + consequence-pool narration. (The domain-cron
  wiring shipped — see #2610.)

- **Mine accrual (Build 0b, slice 7) — DONE; superseded by Task 2 above.**
  `accrue_mine_cycle()` (deleted, #2540 Task 2 — see `accrue_holding_materials` above) ran one
  weekly cycle for a mine holding: the holding's `HoldingMaterialSource` row (#2540 slice 2;
  replaces the earlier `mine_quality` + `common_gem_tier` fields dropped from `DomainHolding`)
  carried `quality` + `material_category`, and the cycle accrued the haul into **uncollected**
  pools on the holding's
  income stream (`StreamMaterialPool` for common value, `PendingRareFind` for the stones) — the
  gem analogue of `OrgIncomeStream.uncollected_pool`. **Design (Apostate):** gems are *lumped
  with tax collection* — they ride the same active `collect_org_income` dispatch (same band +
  graft + catastrophe loss) into the house's stock.

- **Mine collection (Build 0b, domain-cron collection) — DONE.** `collect_org_income()` now
  gathers the org's pending gems alongside coin: the same Tax Collection check, outcome band,
  graft, and catastrophe apply to both. Net common value lands in the house's shared
  `OrgMaterialStock` (`credit_org_materials`, renamed from `OrgGemStock`/`credit_org_gems`,
  #2540 slice 2); surviving Rare-Find stones ride the same net rate into the collector's hands,
  and a bad collection loses some (catastrophe loses all). The empty-gate considers gems too, so
  a mine that accrued gems but no coin still collects (`org_has_pending_gems`).
  `CollectionResult` grew `gem_value_landed` / `stones_delivered` / `stones_lost`. The gem side
  lives in `world.items.gems.collection` (a lazy import from the currency dispatch, keeping
  currency free of an items dependency at load).
  **Remaining domain-cron sub-slices:** the minister seam (#2239) — the **crafting draw**'s
  member-share leg (house members auto-drawing from the collected `OrgMaterialStock`) shipped
  in Task 4, see the top of this doc. (The `game_clock` scheduling shipped — see #2610.) Plus:
  the **cut recipe** (slice 3 PR) + refinements.

- **Handler registry** (`CraftingHandler` ABC + `FacetAttachHandler` / `StyleAttachHandler`).
  New kinds (alchemy, wand-crafting, etc.) plug in by authoring a `CraftingRecipe` row +
  registering a thin handler — no schema change required.

- **Transactional orchestrator** `run_crafting_recipe` (`world.items.crafting.services`).
  Eight-step atomic pipeline: recipe resolve → pre-validate (no wasted rolls) →
  affordability gate → check roll → graded consequence selection → cost consumption per
  consequence policy → consequence effect application → skill-capped quality tier + attach.

- **Graded cost consumption** (`CostConsumption`: NONE / PARTIAL / FULL). Each consequence
  row in the recipe pool declares how ingredients are consumed if that consequence fires.
  PARTIAL spends `ceil(cost × 0.5)` of AP/Anima but all materials in full.

- **Skill-gated quality cap** (`CraftingSkillCap` + `resolve_capped_tier`). The crafter's
  skill rank gates the maximum quality tier regardless of how well the check rolls.

- **Multi-vector cost** (`stage_and_assert_affordable` + `consume_cost`). AP, Anima, and
  material items are all valid cost vectors; affordability is checked atomically before the
  roll so a failing check never silently deducts resources.

- **Shared material helper** (`world.items.services.materials`). `gather_consumable_pks` /
  `consume_pks` are reused by both the crafting cost path and the ritual path
  (`PerformRitualAction`) — no parallel implementation.

- **Domain wrappers** `craft_attach_facet` / `craft_attach_style`
  (`world.items.services.crafting`). Thin consumers of `run_crafting_recipe` that map
  `CraftRunResult` onto the domain-specific `FacetCraftResult` / `StyleCraftResult`.

- **Read-only crafting quote** (`build_crafting_quote`). Returns a `CraftingQuote`
  (costs, affordability, skill-capped max tier, failure risk) with no mutation;
  exposed as `GET /api/items/item-facets/quote/` and `GET /api/items/item-styles/quote/`.

- **Kind-keyed production seed rows** (corrected 2026-08-06, #3006 Task 2 —
  supersedes the 2026-08-01 "no production seed path" note below).
  `CONFIG_PREREQUISITES["crafting"]` (`world.seeds.config_prerequisites`) now
  `get_or_create`s a name-stable, natural-keyed `CraftingRecipe` floor row for
  each of FACET_ATTACH, STYLE_ATTACH, and GEM_CUT (a shared "Enchanting"
  `CheckType`, `base_difficulty=0`, `min_success_level=1`), runs before the
  content load, and re-attaches `check_type` on an `if created:`-trap
  fixture-supplied row. A fresh deploy therefore no longer raises
  `CraftingNotConfigured` for any of the three — `wire_enchanting_crafting()`
  (`world/items/factories.py`) remains a separate, richer FactoryBoy chain
  (trait weight, skill-cap ladder, consequence pool) used only by tests; the
  content repo may still upsert over the seeded rows by name. ITEM_CREATE
  raises nothing when no recipe exists (an empty recipe list, not a config
  exception), so per the seeder-vs-fixture dividing line it is pure content,
  not a seeded default: the four example recipes the #2852 provisioning
  cluster used to hardcode (Hearty Stew, Honeyed Wine, Dream Dust, Haze) moved
  to the lore repo in #3006 Task 4, together with their ingredient
  `ItemTemplate`s and skill-cap ladders. `world.seeds.provisioning_checks`
  now only ensures the Cooking check spine + QualityTier/AccentLevel ladders
  those recipes roll against — a fresh deploy mints nothing via ITEM_CREATE
  until the lore repo ships recipe fixtures.

**Deferred to follow-up issues:**
- ~~Item-creation pipeline (crafted items with stats, facets, fashion properties)~~ — **DONE (#2195).** `CraftingRecipeKind.ITEM_CREATE` + `ItemCreateHandler` mints a new `ItemInstance` from a recipe's `output_item_template`, with player-authored name/description, quality-scaled stats via `CraftingRecipeModifier`, `OwnershipEvent.CREATED` provenance, and physical `ObjectDB` materialization. `run_crafting_recipe` accepts `item_instance=None` for ITEM_CREATE; `build_crafting_quote` resolves by `(kind, output_template)`. `CreateItemAction` (telnet `craft create` + `POST /api/items/crafting/create/`) is the shared seam.
- Telnet crafting action — **DONE (#1866, gem cut added #3006 Task 3).** `CmdCraft`
  (`src/commands/crafting.py`) drives facet attach/detach + style attach + gem cut
  through `AttachFacetAction`/`DetachFacetAction`/`AttachStyleAction`/`CutGemAction`
  (distinct from the #1234 `lab` command, which manages the station,
  not the craft itself).

### Crafting-station durability and repair economy (#1234) — DONE

A LAB room feature gates and wears down under `run_crafting_recipe` attempts, with a
coppers-only repair economy. Fully playable end-to-end (telnet + web).

**What was built:**

- **`LabStationDetails` model** (`world.items.crafting.models`) — per-Lab durability state,
  OneToOne to `RoomFeatureInstance` (mirrors `SanctumDetails`'s shape); `durability` /
  `max_durability` + `is_broken` property.
- **LAB `RoomFeatureServiceStrategy`** (`world.items.crafting.station`) —
  `handle_lab_progression` installs/upgrades the feature instance and (re)sets the
  station's durability to the new level's max on both install and upgrade.
- **Repair economy** — `repair_station_durability` (`world.items.crafting.station`), a
  coppers-only sink through `currency.services.transfer` (no destination purse, #923);
  cost scales `LAB_REPAIR_COPPER_PER_POINT_PER_LEVEL × level × points_restored`.
- **Propaganda campaigns (#1621, SHIPPED)** — the money→prestige sink: PROPAGANDA
  `ProjectKind` funded via `project/donate`, instant-completing at threshold and firing
  the sponsor's renown award (details/handler in `world.societies.propaganda`; 3
  PLACEHOLDER campaign scales seeded by the `propaganda` cluster; launched via
  `project/launch <tier>=<name>` / `LaunchPropagandaCampaignAction`). Under-funded
  deadline resolutions keep the coin and award nothing.
- **Station gate/wear pipeline** — `CraftingRecipe.requires_station` (default True) gates
  `run_crafting_recipe`: raises `CraftingStationRequired` / `CraftingStationBroken` before
  affordability-staging, then wears the station by 1 durability after the roll,
  unconditionally.
- **`CraftingQuote.station_status`** — read-only station snapshot (`StationStatus`
  dataclass) surfaced by `build_crafting_quote` when `recipe.requires_station`; narrows
  `affordable` to False when the station is missing or broken.
- **Two new Actions** (`actions/definitions/room_features.py`): `StartRoomFeatureProjectAction`
  (`start_room_feature_project`) — generic install/upgrade project starter for any
  PROJECT-mechanism `RoomFeatureKind`; `RepairLabStationAction` (`repair_lab_station`) —
  spends coppers to restore durability.
- **API** — `LabStationViewSet` at `/api/items/lab-stations/`
  (`GET`, `POST .../install/`, `POST .../upgrade/`, `POST <id>/repair/`).
- **Telnet** — `CmdLabStation` (`lab`, `src/commands/crafting_station.py`):
  `lab`, `lab install [level=<n>]`, `lab upgrade level=<n>`,
  `lab repair points=<n>`.
- **Frontend** — `LabStationStatusCard` wired into `AttachFacetDialog`.

### Physical currency interplay: coin caches, container access policy, consent-gated theft (#1909) — DONE

Ledger money can leave the books and become a real, holdable item — closing the gap between
"money" (an integer on `CharacterPurse`) and "an item in the world" (droppable, giveable,
stowable, and — deliberately, with consequences — stealable). Fully playable end-to-end
(telnet + web).

**What was built:**

- **`Denomination.LOOSE` + `mint_loose_cache`** (`world.currency`) — everyday pocket cash: an
  arbitrary `face_value`, no mint fee (unlike the six fixed grand-coin denominations, which
  carry `MINT_FEE_PCT` as a deliberate sink). `parse_coppers` (`world.currency.constants`)
  parses free-text `"1g 2s 3c"` amounts so telnet's `CmdGive` can auto-detect money and
  branch into `give_coins` instead of a plain item give.
- **Minted money is born physical** — both `mint_instrument` and `mint_loose_cache` call
  `world.items.services.materialize.materialize_item_game_object`, so a freshly minted coin
  is a real `ItemInstance` + `game_object` in the minter's inventory from the moment it
  exists, not a row waiting to be materialized later. `redeem_instrument` (deposit) is the
  fee-free reverse for *any* instrument (loose or grand) — it consumes the physical object
  (`game_object.delete()` CASCADEs the `ItemInstance` row; `OwnershipEvent` provenance rows
  survive via `SET_NULL`, #1025) so a redeemed coin never lingers as a ghost item.
- **Container Access Policy** (`ItemInstance.access_policy`: Open / Friends / Owner Only,
  `world.items`) — governs who may take items *out* of a container with a plain take;
  non-containers ignore it; only the immediate container's policy applies (no chaining up
  nested containers). Owner-only via `flows.service_functions.inventory
  .set_container_policy`.
- **Ownership/policy gate on plain take** (`take_requires_steal`, `flows.service_functions
  .inventory`) — a room item owned by someone else, or a container-item barred by the
  container's policy, raises `OwnedByAnother` / `ContainerAccessDenied` on `pick_up` /
  `take_out`. Sheet-less actors (GM/staff/companion tooling) keep the legacy free-take
  behavior — theft consequence machinery is sheet-anchored and cannot apply to them.
- **Consent-gated Steal** (`flows.service_functions.inventory.steal`) — the deliberate
  bypass: ownership genuinely transfers (`OwnershipEvent(STOLEN)`, never destroyed, #1025)
  and the act births a crime-tagged, concealed Legend deed (`create_solo_deed`,
  `concealed=True` rolls Stealth to shed witnesses, #1824). Availability
  (`steal_permitted`) is target-side only: an NPC's holdings (no active `RosterTenure`) are
  always antagonism-allowed; a player's holdings gate on `world.consent.services
  .consent_blocks_targeting` against a new `theft_category()` (default-deny — victims must
  opt in). This is the Golden Rule in code: no consequence-free trolling, but a sanctioned
  playground exists for players who opt in to the crime-economy fiction.
- **`SocialConsentCategory.default_mode`** (`world.consent`) — the targeting mode used when
  a tenure has set no per-category rule; `EVERYONE` (default) preserves every pre-existing
  category's legacy allow-all behavior, while `theft_category()` opts into `ALLOWLIST`
  (default-deny). The single-tenure decision moved to the public
  `world.consent.services.consent_blocks_targeting` so non-social-action callers (the theft
  gate) don't reach into the dispatch layer.
- **Actions + telnet** — `withdraw_coins` / `deposit_coins` / `give_coins` / `steal` /
  `set_container_policy` (`actions/definitions/currency.py`), `CanStealPrerequisite`.
  Telnet: `withdraw coins <amount>` (via the existing `CmdWithdraw`), `CmdDeposit`
  (`deposit <item>`), `CmdSteal` (`steal <item>` / `steal <item> from <container>`),
  `CmdSecure` (`secure <container>=<open|friends|owner_only>`); `CmdGive` auto-detects money
  via `parse_coppers`.
- **Web** — `ItemInstanceReadSerializer` gained `game_object_id`, `access_policy`,
  `is_currency_instrument`, and `can_steal`; Drop/Give/Put-in/Deposit/Secure/Steal/Withdraw
  are wired through the existing inventory-action dispatch.
- **Journey test** (`world.items.tests.test_theft_journey`) — service-seam end-to-end:
  withdraw → stow in an owner-only chest → steal (permitted only because the victim opted
  in) → deposit, alongside a non-consenting third party's item staying out of reach; ledger
  conservation (purse balances + outstanding instrument face values) holds at every step.
- **Decision record:** [ADR-0091](../adr/0091-theft-is-consent-gated-target-side.md) (target-side
  theft-consent gate + always-antagonism-allowed NPC holdings).

**Deferred (out of scope, per the #1909 spec):** none filed as follow-ups — the spec's
out-of-scope list stands as written on the issue.

## What's Needed for MVP
- Material/resource models — types, sources, quantities, storage. `partial` — the
  **eligibility layer** shipped (Build 0a: `MaterialCategory` + category-targeted crafting
  requirements). Still needed: value-denominated requirements + per-stone size/value
  individuation (Build 0b, gated on the gemstone-value ladder), mine/domain production, and
  the bulk-commodity market/scarcity layer.
- ~~Item creation pipeline — crafted items with stats, facets, and fashion properties~~ — **DONE (#2195)**
- Fashion system — how worn item facets map to resonances, admiration mechanics (outfit
  trickle is live; admiration mechanics remain future)
- Player housing — room purchase/construction, decoration system, room stats from decor
- Store/business system — player-run shops, inventory management, pricing
- Holdings — large constructions with defensive stats, research labs, special bonuses
- Ship system — vessel models, upgrades, crew, integration with missions. `partial` — #1714
  (battle-time-only vehicle) + #1832 (persistent `ShipDetails`: commission/upgrade/repair,
  ship-as-sanctum, combat-bridge materialize) shipped; crew-as-NPCs, sea travel, cargo-as-goods,
  and mission integration remain. See [ships.md](../systems/ships.md).
- Domain management — noble territory models, material generation, imports/exports
- Trade system: player-to-player trade shipped (#2990), with its window on the game page
  (#5758; [trade.md](../systems/trade.md)). NPC trade mechanics remain.
- Economy balancing — currency flow, material scarcity, price stabilization
- Economy UI — shop management, domain overview, housing decoration

## Notes
