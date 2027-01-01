# Items glossary

**Facet**:
A single piece of imagery or symbolism (Wolf, Silk, Scythe, Red) that players assign to resonances to define personal magical meaning. A flat vocabulary — every facet is a peer, with no Category > Subcategory > Specific tree, so a facet's mechanical reach never depends on how specific it is (#3776, ADR-0289). An item carries facets (via ItemFacet rows) so that a wearer's matching Threads on those facets boost their magic — the symbolic axis.
_Avoid_: tag, theme, symbol

**Inherent facet**:
A facet an `ItemTemplate` always carries (`ItemTemplate.inherent_facets`) — the "IS the thing" case, a Scythe archetype carrying the Scythe facet. Auto-stamped onto every new instance as an `ItemFacet` with `is_inherent=True` (`stamp_inherent_facets`, off `ItemInstance.save()`), never counts against that instance's `facet_capacity`, and cannot be detached (`InherentFacetNotRemovable`) — stamping runs once, at creation. Contrast a crafter-attached facet (`attach_facet_to_item`), the freeform "decorated BY the thing" case, which is removable. (#3776.)
_Avoid_: default facet, template facet

**Style**:
A cultural/historical fashion register an item can carry (Arxian Court, Old-Regime — re-ruled #2907; intent adjectives like "Seductive" are Accent-redundant and rejected at authoring). A Style says where a piece's fashion LANGUAGE comes from — a regional culture, an era, an aesthetic school — never what the piece is trying to do (that's an Accent). Carries `origin`, `era` (current/ancient — ancient registers are investigation-rediscoverable), and a `founder` persona FK for icon-founded styles. Distinct from a Facet (fixed symbolic imagery); characters still bind Styles to resonances for coherence bonuses.
_Avoid_: intent adjectives as style names, vibe words that shadow an accent axis

**Silhouette**:
The wearable FORM — the fashion noun (#2907): boot, thigh-high boot, stiletto heel. Umbrella hierarchy via `parent`; grouped by `WearFamily`; authored default on `ItemTemplate.silhouette` with a family-validated crafter pick at making stored on `ItemInstance.silhouette` (`effective_silhouette` resolves the fallback). Litmus test vs Style: if it changes the SHAPE it's a (sub-)silhouette; if it changes how the piece reads while the shape stays, it's a Style. Revealing-ness is shape, so it lives here: `exposes_beneath` (#2985, Apostate's 2026-08-05 ruling) marks cuts that expose whatever lies beneath them — the slit gown shows the stockings, or the skin and its markings when nothing is underneath; skin is just what you find when you run out of layers, and plain cuts conceal beneath by default. Read by the shared `covered_regions` predicate (marking visibility + felt sun exposure), OR-composed with `ItemTemplate.is_revealing` (material sheerness). Prose never says "silhouette" for garments/jewelry — `silhouette_prose_noun` gives "cut"/"setting" ("Cut" as a model name is reserved for future gem cuts).
_Avoid_: Cut (reserved for gemstones), Form (collides with the forms app), shape
_Avoid_: aesthetic, look, vibe

**Worn Open**:
The performed exposure state (#2985, ADR-0199): the show verb sets `EquippedItem.opened_at`
on the covering garments so whatever lies beneath shows — the next layer, or skin at the
bottom of the stack. Cleared by conceal or by dressing at the region; dies with the row on
unequip. The state always lives on the coverer, never on the hidden thing.
_Avoid_: revealed (the old hidden-thing state), unbuttoned

**Show / Conceal**:
The declarative exposure verbs (keys `reveal`/`cover`; telnet aliases show/reveal and
conceal/cover): the player names the GOAL — a body part, worn piece, or marking — and the
layer walk computes which covering garments to part or close. Honest when fabric cannot
help ("nothing you wear covers that").
_Avoid_: toggle visibility, flash

**Audacity**:
A Style's ordinal daring tier (Understated/Expressive/Bold/Outrageous, `StyleAudacity`) that scales how much that Style is mechanically rewarded — both the passive motif-coherence bonus and peer style-presentation endorsements read the worn/matched Style's audacity through the staff-tunable `AudacityTuning` singleton (default multipliers 0.75/1.00/1.35/1.75). Daring styles are rewarded mechanically, not just narratively.
_Avoid_: boldness, daring level, flashiness

**QualityTier**:
A discrete, color-coded quality level (Common=white, Fine=green, Masterwork=purple) spanning an internal numeric range and carrying a stat multiplier, reused across systems to give consistent visual language for quality and difficulty. Its `modifier_level` (#4628) is the **item level row**: the modifier level a worn item of this quality counts at when its check modifier has a size (see "Modifier level" in the checks glossary).
_Avoid_: grade, rarity, quality level

**GearArchetype**:
A coarse equipment categorization (Light/Medium/Heavy Armor, Robe, one- or two-handed Melee, Ranged, Thrown, Shield, Jewelry, Clothing) used to gate covenant-role compatibility and physics gates (wind penalty, lance maneuvers, hands). The combat stat-override fallback for a weapon `ItemTemplate` with no `WeaponClass` set (#2879) — when `WeaponClass` is set, it takes precedence for the strength/agility blend instead.
_Avoid_: gear type, equipment class, item category

**WeaponClass** (#2879):
A named strength/agility blend classification for a weapon `ItemTemplate` (e.g. "Longsword", "Recurve Bow"), replacing the earlier small/medium/heavy override. Carries `strength_tenths` (0-10; agility's share is 10 minus it) — strength 10 is a pure-strength weapon like a maul, 0 is pure agility like a crossbow. `ItemTemplate.weapon_class` FKs to it (nullable, `PROTECT`); null falls back to the coarser `GearArchetype` stat map. The check-resolution seam substitutes the blended value for the check's STAT trait. Evocative names double as player-facing vocabulary. See `world/items/models.py` (`WeaponClass`) and `world/combat/stat_mapping.py` (the fallback lookup).
_Avoid_: weapon type, weapon tier, weapon category

**CraftingRecipe**:
The top-level record that drives one crafting workflow, unique per recipe kind, bundling the check configuration, resource costs, success thresholds, and default consumption policy for crafting attempts.
_Avoid_: blueprint, formula, pattern

**CraftingSkillCap**:
A row mapping a minimum skill value to the highest QualityTier a crafter at that skill band can produce for a recipe; the crafter's craftable ceiling is the cap of the highest band whose threshold they meet.
_Avoid_: skill gate, quality limit

**lore-critical**:
The property of an ItemInstance that must never be auto-purged by soft-delete cleanup because it carries material lore value, attached facets, or transfer provenance (it changed hands). A strict subset of "differs from template" — cosmetic-only data like a custom name or quality tier is not lore-critical.
_Avoid_: significant, important, protected

**Template default Properties** (#2503):
The `mechanics.Property` rows an `ItemTemplate` declares via `ItemTemplateProperty`
(e.g. a Torch template → `flammable`) — applied to every materialized instance's
physical `ObjectDB` at the single materialization chokepoint
(`apply_template_properties`, `world/items/services/materialize.py`), whether it
lands in a character's inventory or a GM-staged room prop. Feeds the mechanics app's
bare-object affordance scan (`_bare_object_actions`) — see
`world/mechanics/AGENT_GLOSSARY.md`'s "Bare-object affordance".
_Avoid_: default tags, template flags, inherent properties

**Container Access Policy**:
A container-only setting (`ItemInstance.access_policy`: Open / Friends / Owner Only) controlling who may take items *out* of that container with a plain take. Non-containers ignore it. It governs only the immediate container an item sits in — no chaining up nested containers — and it never blocks Steal, which is the deliberate bypass.
_Avoid_: container lock, container permissions

**Steal**:
The deliberate ownership-gate bypass (`flows.service_functions.inventory.steal`) that takes an item a plain Take refuses: the item is owned by someone else, or barred by a container's Access Policy. Unlike Take, Steal always leaves consequences: an `OwnershipEvent(STOLEN)` (ownership genuinely transfers, the item is never destroyed) and a crime-tagged, concealed Legend deed. Whether Steal is even offered is target-side only: an NPC's holdings are always antagonism-allowed, a player's holdings gate on that player's theft consent (default Friends and my whitelist: opt-in required of a stranger).
_Avoid_: take (as a synonym), pickpocket, loot (as a verb for a live owner's item)

**Deliver the Take**:
The org-vault collection mission's return leg (`DeliverCollectionAction`, key `deliver_collection`, `resolve_vault_transit`) — completes every one of the carrier's open `VaultTransit` rows for the named org in one atomic act. Unlisted items resolve DEPOSITED into the `OrganizationVault`; items named in `keep_item_ids` resolve KEPT (embezzled) behind the double gate — `can_embezzle_from`'s piloted-leader consent category plus the carrier's own explicit opt-in list. Since #2540 it is bank-gated (the same **BANK** `RoomFeatureServiceStrategy` access surface as vault deposit/withdraw and treasury withdrawal).
_Avoid_: deposit (that's the plain `VaultDepositAction`, item-by-item and not mission-scoped), turn in

**Material Bucket** (`MaterialBucket`, #2540 slice 2):
A crafter's own stock of bulk material value, one row per (`CharacterSheet`, `MaterialCategory`) — never instanced, "slap 20 semiprecious on the table, don't care which." Credited by mining/production (via a collection dispatch) and the Materials Allowance leg (`world.currency.AGENT_GLOSSARY.md`); spent by bulk crafting requirements and personal material sale. Generalizes what started as Build 0b's gem-only common-gem bucket — genuinely gem-specific value (Rare-Find stones) is never bucketed, only fungible bulk value is.
_Avoid_: gem bucket (gem-only, superseded), material stock (that's the org-level `Org Material Stock`), inventory (buckets hold no instances)

**Org Material Stock** (`OrgMaterialStock`, #2540 slice 2):
An organization's *collected* bulk material value, one row per (`Organization`, `MaterialCategory`) - the house-level pool members craft from and the Materials Allowance leg draws down. Filled only by an active collection dispatch landing a holding's uncollected `StreamMaterialPool`s (never a passive deposit, mirroring `Uncollected pool` in `currency`'s glossary); drained by the Materials Allowance, by discretionary Material Grants, and, above a PLACEHOLDER threshold, by the org-level material auto-sell (`auto_sell_excess_materials`) at the tail of `collect_and_distribute` - never the weekly cron directly.
_Avoid_: org gem stock (gem-only, superseded), house stockpile, treasury (that's coin-only)

**Asking Price** (`OrgMaterialStock.asking_price_pct`, #696 gap 6):
The house-set per-category liquidation rate (percent of material value) the auto-sell pays for that category's excess - the ONE liquidation path's rate, riding the shipped `auto_sell_excess_materials` rather than a separate weekly merchant sale (dropped by ruling). Defaults to `DEFAULT_ASKING_PRICE_PCT` (the old fixed `MATERIAL_SALE_RATE_PCT`, 40% PLACEHOLDER); 0 means "never sell". Set by a steward via `set_asking_price` (gated on `can_steward_org`), bounded 0..`MAX_ASKING_PRICE_PCT`.
_Avoid_: sale rate (that's the personal `MATERIAL_SALE_RATE_PCT`), sell price, demand curve (not built)

**Material Grant** (`grant_material_stock` → `OrgMaterialLedgerEntry` GRANT row, #696 gap 6):
A steward's discretionary hand-off of Org Material Stock value to ONE chosen member's Material Bucket - steward picks recipient and amount, unlike the Materials Allowance's automatic even split. Gated on `can_steward_org` (org leader OR `domain-steward` office holder); the recipient must hold an active membership. Every grant writes one GRANT `OrgMaterialLedgerEntry` (the `OrgVaultEvent` analogue for bulk material; auto-sales write SALE rows), member-readable via the org-books `material-ledger` endpoint.
_Avoid_: allowance (that's the automatic even split), donation, gem grant (superseded gem-only framing)

- **Market square** — a capital's transactional trade hub (#2066): NPC stock
  stalls (materials/reagents/necessities — pure sinks) + PC stalls of
  unfinished wares. One per realm capital. _Avoid:_ shop (that's a crafter's
  own station-bearing room), bazaar.
- **Unfinished ware** — a real crafted `ItemInstance` listed generic
  (`WareListing`): stats and quality are the crafter's, the name and prose
  are the buyer's via a one-shot **finishing pass**. _Avoid:_ design/template
  listing (stock is finite, actual instances).
- **Craft-as-service** — a standing `CraftingServiceOffer`: the buyer runs
  the attempt at the crafter's shop using the CRAFTER's skill, paying their
  fee (works with the crafter offline). Arx 1's real loop, made honest.
  _Avoid:_ commission (reserved for the personal full-prose channel).
- **Dual provenance** — `crafter_*` + `designer_*` pairs on `ItemInstance`;
  renders "Crafted by X, Designed by Y", collapsing when equal. The prose
  author is never erased again. _Avoid:_ maker (ambiguous).
- **Standing-based service gating** (#2995) — a persona-bearing NPC seller
  (`MarketStall.shopkeeper_persona`, `CraftingServiceOffer.crafter_persona`)
  reads `NpcRegard` (#1717) of the buyer at purchase time: this is a
  functionary **service** the NPC extends, not a fixed shop window — their
  opinion shifts the price (`REGARD_PRICE_BANDS`), gates reserved stock
  (`min_regard`), and past `REGARD_REFUSAL_FLOOR` refuses service outright.
  Scoped to persona-bearing NPCs only — a class-1 `Functionary` (see
  `npc_services/AGENT_GLOSSARY.md`) has no `Persona` to hold the opinion, and
  a PC seller's stall/offer is never gated (`NpcRegard` never holds a PC's
  opinion, ADR-0085). _Avoid:_ shop discount/markup (frames it as a fixed
  price rule rather than the NPC's own standing-driven judgment).
- **Item template family** — one of the groups of gear archetypes that has its own
  admin authoring page (#5041): weapon, armor, shield, clothing and jewelry, and crafting
  material (#6200). Each is
  a proxy model on `ItemTemplate` (`WeaponTemplate`, `ArmorTemplate`, `ShieldTemplate`,
  `WornTemplate`, `MaterialTemplate`) whose `family_kinds` lists its gear archetypes. Of kind
  Other, only a crafting material (it has a material category and is not a gem) belongs to a
  family. The rest is authored on the all-kinds page. _Avoid:_ item type, item category
  (a gear archetype is the per-template kind; a family groups them for authoring).
- **Revealing (garment)** — `ItemTemplate.is_revealing`: the garment occupies
  its slots but leaves the covered skin exposed — no sun coverage
  (`world.species.sun_exposure`), and the future tattoo/skin-visibility
  consumer reads the same flag. A non-revealing garment fully covers the body
  regions it is equipped over. _Avoid:_ skimpy (flavor, not the field), a
  separate coverage-percentage model.

- **Accent** — a style axis the crafter worked into a specific piece at the
  forge (#2878): an `ItemAccent` row (instance × styleable `ModifierTarget` ×
  `AccentLevel`). Chosen per-instance, never recipe/template data; each Accent
  rolls its own check at craft time and its realized rung is thread-capped.
  Feeds `crafted_modifier_value` and flatters fashion presentations.
  _Avoid_: Styling (collides with `Style`), Finish, Touch, Aura, enchantment
  (that's facets, or a worn condition when the item must do more than add a bonus).
- **Accent ladder** — the benefit-only 7-rung `AccentLevel` ladder (slightly →
  legendarily); the adverbs ARE the display grammar ("a quite menacing
  accent"). Separate from `QualityTier` by design — Accents have no "poor"
  end. _Avoid_: reusing QualityTier rows for accent levels.
- **Made of** — `ItemMaterial`: one material a finished piece is made of, and how much
  (#6158). Written at making; shown on examine; its worth counts toward prestige.
  _Avoid_: ingredients, components, lineage (one item worked into another).
- **Acclaim** — `Outfit.acclaim`: renown an outfit gathers from being shown and judged, never
  taken away (#6160). While the outfit is worn it raises its accents and is worth prestige.
  _Avoid_: outfit XP, outfit level. (Cachet is the currency staked on an entrance.)
- **Fashion Review** — `FashionReview`: the yearly vote on outfits, held at the Whisper House
  (#6166). A **nomination** (`FashionNomination`) puts an outfit up for it, and a **vote**
  (`FashionVote`) may give that outfit acclaim. _Avoid_: contest, season award. (A
  **presentation** is a look shown at one event, and judges endorse it there.)
- **Shown pieces** — `OutfitShownPiece`: what an outfit was made up of when last shown. It is
  the same outfit while at least half of them are kept (ADR-6160).
  _Avoid_: outfit snapshot, outfit version.
- **Material grade** — `ItemTemplate.material_grade`: the quality-score head
  start a material contributes when consumed in crafting (#2878, ADR-0192).
  A material gives no stats of its own, but its worth counts toward prestige (ADR-6158).
  _Avoid_: material tier multiplier, material stat scaling.
- **Quality rung** — a `QualityTier.sort_order` position on the 12-rung ladder
  (1–9 mundane-reachable; 10 divine / 11 transcendent / 12 legendary are
  thread-gated: base cap + one rung per Thread woven into the crafting
  skill). _Avoid_: level (ambiguous with character level).
- **Refinement project** — the guaranteed long road (#2878): an
  `ITEM_REFINEMENT` project (instant-completion, `ItemRefinementDetails`)
  whose funded threshold deterministically applies +1 to an Accent or the
  base quality rung. NO per-cycle rolls; threshold scales with item value ×
  target rung; the threshold-crossing contribution needs a contributor whose
  thread-capped ceiling reaches the goal (the master gate). _Avoid_:
  refine-attempt rolls (Arx 1's shape, explicitly rejected).

- **Accent exclusion** — a symmetric `AccentExclusion` pair that cannot coexist
  on one item (#2886): Dramatic ⊥ Unassuming. Data rows, never an enum.
  _Avoid_: hardcoded pair checks.
- **Recycle (item)** — owner-only destruction for `SALVAGE_FRACTION` of the
  recipe's materials (#2886). **Story-protected** items (active legend deeds)
  need an APPROVED `RecycleRequest` (GM sign-off) first. _Avoid_: junk,
  disenchant, salvage-as-a-skill (it's a lifecycle act, not a craft).

- **Trade session** — a `TradeSession` (#2990): the two-sided negotiated
  exchange between two co-located characters, `PROPOSED` -> `ACTIVE` ->
  `COMPLETED`/`CANCELLED`. Distinct from a `WareListing` (single-party
  posted-price buy-now) — a trade session has two confirming sides.
  _Avoid_: deal, offer (that's the informal name for the stage/coin
  contents, not the session row).
- **Stake (trade)** — a `TradeItemStake`: one item a party has put on the
  table in a trade session. Staking or unstaking, or changing either side's
  coin offer, resets both sides' confirms — the standard trade-window
  anti-bait-and-switch rule. Stakes are declarations, not escrow: nothing
  moves until `execute_trade` runs. _Avoid_: escrow, lock (the item stays in
  the staking party's possession and inventory until the swap executes).
- **Barter** — goods-for-goods trade; not a separate mode or model, just a
  `TradeSession` where both sides staked items (optionally mixed with coin).
  _Avoid_: minting a `TradeKind`/`is_barter` flag — it falls out of the
  primitive for free.

- **Makeover ask** — a `MakeoverConsentRequest` (#4187): a stylist's offer to use a
  cosmetic item on another player's character, waiting on that player's grant or
  decline. Written only when the target's makeover consent resolves to `ASK`; nothing
  is spent until the grant, which re-runs the stylist's ordinary Use with the accepted
  row as proof. Lapses lazily when the stylist leaves the target's room. _Avoid_:
  makeover request (in prose), styling invite, consent ticket.
- **Asks before acting** — `SocialConsentCategory.asks_before_acting`: a consent
  category whose deed waits for the target's answer (today only `makeover`). Its
  Privacy row offers Ask first / Always allow / Never, and its whitelist skips the ask
  while its blacklist refuses whatever the mode. _Avoid_: prompt category, interactive
  consent.
- **Remember (always / never)** — `MakeoverRemember`: the one-motion shortcut on a
  makeover answer that whitelists or blacklists the stylist for the makeover category
  as the answer is given. _Avoid_: trust / block (those name other systems).

**Meaning signal / meaning points**:
One fact that makes an item matter to the character holding it, worth points (#4500, ADR-4462): carried, gift, heirloom, own work, made by a tie, designed by you, made for, made from, shown (slice 6b adds resonance fed, trophy, keepsake, requested). An item's points are the sum, read by `item_meaning` from records the game keeps; the reader never looks at a price, fee or material cost, so a bought item with no history means nothing. What a sacrifice or offering earns scales with these points.
_Avoid_: value, worth, price (those are what an item costs, not what it means)

**Dedication**:
The record, written once at making or on a commission, of the one other character a piece was made for (`ItemInstance.dedicated_to_persona`, with who dedicated it and when). Permanent, never to oneself. Giving the piece to the dedicatee is the ordinary `give`.
_Avoid_: gift (a gift is a hand-over, recorded as a holding event)

**Lineage**:
The record that a piece was worked from one item its maker chose (`ItemLineage`): the item is used up and the new piece keeps its name and the points it meant to the crafter. Recipe materials are not lineage.
_Avoid_: ingredients, materials, recipe

**Designer**:
The character who wrote an item's name or description, stamped only when they write text (at making, on a finishing pass or on a commission). A fee never makes a designer.
_Avoid_: payer, buyer

**Carry gate**:
The days a character must have held an item (`DevotionConfig.sacrifice_min_carried_days`) before its personal meaning signals count; `ItemInstance.held_since` is the clock and `set_item_holder` restarts it. Carried itself counts only alongside another signal.
_Avoid_: ownership age

**Pair tier**:
The highest `RelationshipTier` whose depth threshold two characters' added depth meets (`pair_tier` in `world/relationships/helpers.py`), 0 with no tie. Read for "made by a tie".
_Avoid_: mutual tier (that is `get_relationship_tier`, the Mentor/Student read)
- **Keepsake** — an item a player declared stands for something in their character's life
  (`Keepsake`, #4530): a tie, one of their own deeds, a being, an organization, a person or a
  place, with the player's own words. It counts by its subject after a wait and **never by the
  words**. _Avoid_: calling `DistinctionItemGrant`'s starting item a keepsake in new code or
  copy (that one is a **starting item** a distinction mints at finalize, #4398).
- **Trophy** — an item linked to one of its holder's deeds (`ItemInstance.legend_deeds`,
  #4530), written when a Success mission run or a won stake grants it in the same resolution
  that mints the deed. It counts by the deed's legend and reads "Trophy of <deed>" on examine.
  Crafting writes none (an ordinary masterwork risks nothing).

**Natural weapon** (#4898):
Claws, a bite or horns a gift gives its holder: an instance of the Unarmed item template the gift names (`Gift.natural_weapon_template`), made and equipped at the skin layer once when the gift is gained. It is part of the body, so nothing removes it (unequip, drop, give, steal, trade, sale, vault, offering, use-up), it covers no skin, and it is struck on the Unarmed strike skill like any Unarmed weapon, listed before bare hands. It carries its gift as `ItemInstance.natural_weapon_gift` (`is_natural_weapon`); a plain copy of the same template is ordinary gear. Losing the gift takes it away.
_Avoid_: bound item, innate weapon, body weapon, soulbound

**Also protects against** (#5026):
The damage types a piece of armor's soak stands against besides Physical (`ItemTemplate.also_protects_against`). Every piece stops Physical; most list nothing. A hit of a type the piece does not list passes it.
_Avoid_: armor resistance (resistance lives on conditions), elemental armor, ward

**Small melee weapon** (#5961):
A one-handed weapon as small as a dagger (`GearArchetype.MELEE_SMALL`), a gear kind apart from the larger one-handed ones, so a fighting style can list one without the other. It strikes on Melee Combat like any melee weapon.
_Avoid_: light weapon, finesse weapon

**Can be thrown** (#5026):
A small or one-handed melee weapon template's mark that its wielder may throw it as well as strike with it, picking each Strike (`ItemTemplate.can_be_thrown`). See the combat glossary's Thrown Strike.
_Avoid_: throwable item, returning weapon

**Primum item** (#5125, ADR-5125):
An ordinary item whose template names a substance (`ItemTemplate.primum_substance`, one template per substance): the harvested Primum of that substance, typed and tradable. Its quality tier reads back as a Primum step. It is a crafting and facet material in alpha. See the magic glossary's Primum and Primum step.
_Avoid_: Primum currency, Primum points, essence item

**Carried substance** (#5125):
The substance an item carries and the Primum step it carries it at (`ItemSubstance`), stamped when a craft or a facet attach consumes a Primum item. Everyone sees "Carries fire" on the item. It helps a cast only while the item is equipped (worn or held in hand) and only a caster whose gift works that substance or a related one. See the magic glossary's Substance.
_Avoid_: enchantment, infusion, imbued

**Worn condition** (#5074, ADR-5074):
A condition an item puts on whoever wears it (`ItemWornCondition`: the item, the `ConditionTemplate`, and for a mantle optionally the attunement level it needs). The wearer holds it while the item is equipped in any slot and loses it when the item comes off. It is how an enchantment does anything beyond a facet's bonus: it carries check bonuses, resistances, debuffs and properties like any condition, and gates the item's magical capability grant (#4445). It may lower a capability but never raise one; the capability lives on the item's capability grant. Her condition list names the item as its source to her alone.
_Avoid_: enchantment (a facet is imagery and a flat bonus), item buff, gear power

**Capability grant (item)** (#4445, ADR-4445):
A capability an item gives whoever carries it (`ItemCapabilityGrant`): a kind of item (every torch) or one item, the capability, and its value. Carried is enough, in her hands, worn or in a bag she carries. It is the item's capability source (`CapabilitySourceType.ITEM`), named for the item on her roll ("Fire: Torch") and marked with the template's properties. It is for gear that gives a capability directly; a capability a worn condition gives stays on the condition (**Worn condition**, above), a different thing.
_Avoid_: equipment source (an item in a pouch is not equipment), item capability effect, tool power
