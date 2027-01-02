# Items & Equipment System

Items, equipment and inventory: the data model foundation for everything characters can own,
wear, wield, and interact with. Ledger money and physical coin are in
[currency.md](currency.md), and so is the org item vault ([Org vault](currency.md#org-vault)).
The market is in [market.md](market.md) and player trade in [trade.md](trade.md).

**Source:** `src/world/items/`
**API Base:** `/api/items/`

---

## Constants (constants.py)

```python
from world.items.constants import (
    BodyRegion,          # HEAD, FACE, NECK, SHOULDERS, TORSO, BACK, WAIST,
                         # LEFT_ARM, RIGHT_ARM, LEFT_HAND, RIGHT_HAND,
                         # LEFT_LEG, RIGHT_LEG, FEET, LEFT_FINGER, RIGHT_FINGER,
                         # LEFT_EAR, RIGHT_EAR
    EquipmentLayer,      # SKIN, UNDER, BASE, OVER, OUTER, ACCESSORY
    OwnershipEventType,  # CREATED, GIVEN, STOLEN, TRANSFERRED, ACTIVATED, CONSUMED
    PROVENANCE_EVENT_TYPES,  # frozenset {GIVEN, STOLEN, TRANSFERRED} — transfer provenance
)
```

---

## Models

### Lookup Tables (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `QualityTier` | Color-coded quality levels with stat scaling | `name`, `color_hex`, `numeric_min`, `numeric_max`, `stat_multiplier`, `sort_order`, `modifier_level` (#4628: the level a worn item of this tier counts at when its check modifier is sized; blank keeps flat values; editable in the tier list) |
| `InteractionType` | Extensible item actions (eat, wield, study, etc.) | `name` (internal), `label` (player-facing), `description` |
| `WeaponClass` (#2879) | Weighted strength/agility blend for a weapon archetype — replaces the #2858 small/medium/heavy override so an off-stat weapon still contributes a proportional slice of offense instead of being all-or-nothing | `name` (unique), `strength_tenths` (0-10; strength's share of the blend, agility gets the remainder), `gear_archetype` (advisory only — `ItemTemplate.gear_archetype` stays authoritative for physics gates), `default_damage` |

### Item Archetypes

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Keepsake` (#4530) | An item a player declared stands for a tie, a deed, a being, an organization, a person or a place, in their own words | `item_instance`, `character_sheet`, `subject_kind` + the one matching `subject_*` field, `text`, `shown_on_examine`, `created_at`; unique per (item, character); see "Keepsakes, trophies and the items a being asks for" |
| `DistinctionItemGrant` (#4398) | A keepsake a distinction mints into its holder's inventory at finalize, as every new item a character gets (`create_item_for_character`); one the species forces arrives worn or held (#6272); sidecar on the items side (ADR-0010), sibling of `currency.DistinctionStartingGrant`; see `docs/systems/distinctions.md` | `distinction` (FK), `item_template` (FK, PROTECT); unique `(distinction, item_template)`; natural key the same; a kit is several rows; a retired template (`is_active=False`) is neither minted nor advertised |
| `ItemTemplate` | Archetype definition for an item type | `name`, `description`, `weight`, `size`, `value`, `is_active`, `is_revealing` (#2846 — a garment whose covered regions still expose skin: contributes no sun coverage in `world.species.sun_exposure` and does not conceal body markings, #2985 — both read the shared `covered_regions` predicate), container fields, stacking fields, consumable fields, crafting fields, `interactions` (M2M to InteractionType), `minimum_quality_tier` (FK; the lowest quality a newly made item can have, #5839: `ITEM_CREATE` raises the tier to it whatever the roll, skill cap or thread ceiling gave, and a facet or style put on an existing item is unaffected), `tied_resonance` (FK to `magic.Resonance`, nullable — marks a template as a *touchstone*) + `resonance_tier` (FK to `magic.ResonanceTier`, nullable — potency floor; `CheckConstraint` requires both set together or both null, #707), `weapon_class` (FK to `WeaponClass`, `PROTECT`, nullable — #2879; null falls back to the coarser `gear_archetype` stat map; see `world.combat.stat_mapping.weapon_stat_override`), `requires_attunement` (BooleanField, default `False` — #3430; gates `ItemCheckModifier`/on-use eligibility on `ItemInstance.attuned_to_character_sheet`, see "Enchantment authoring" below), `can_be_thrown` (#5026; a one-handed melee weapon its wielder may also throw, picking per Strike; CheckConstraint `items_thrown_requires_one_handed_melee`), `also_protects_against` (#5026; M2M to `DamageType`: the types besides Physical this armor's soak stands against; empty is ordinary armor, which stops Physical only, see `docs/systems/COMBAT_DEFENSES.md`) |
| `WeaponTemplate`, `ArmorTemplate`, `ShieldTemplate`, `WornTemplate` (#5041), `MaterialTemplate` (#6200) | Proxy models on `ItemTemplate` (no table): one item template family each, for its own admin authoring page | `family_kinds` (the family's gear archetypes, from `world/items/constants.py`); `objects` is an `ItemTemplateFamilyManager` filtering `gear_archetype__in` them. Every FK still points at `ItemTemplate` |
| `TemplateSlot` | Body region + layer an item occupies | `template` (FK), `body_region`, `equipment_layer` |
| `TemplateInteraction` | Flavor text for a specific interaction on a template | `template` (FK), `interaction_type` (FK), `flavor_text` |

### Per-Item State

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ItemInstance` | A specific item in the game world | `template` (FK, PROTECT), `game_object` (OneToOne to ObjectDB), `custom_name`, `custom_description`, `quality_tier` (FK), `quantity`, `charges`, `is_open`, `holder_character_sheet` (FK to CharacterSheet), `dedicated_to_persona` / `dedicated_by_persona` (FK Persona, SET_NULL) + `dedicated_at` (who it was made for, written once and permanent, #4512), `held_since` + `holding_event` (FK `OwnershipEvent`, SET_NULL; when and how the current holder got it, written only by `set_item_holder`, #4500), `crafter_character_sheet` (FK to CharacterSheet), `lore_value`, `destroyed_at`, `attuned_to_character_sheet` (FK to CharacterSheet, `SET_NULL`, nullable — the character this touchstone instance is personally bound to) + `attuned_at` (DateTimeField, nullable; set by `attune_touchstone()`, #707) |
| `MakeoverConsentRequest` | A stylist's offer to restyle another character, waiting on their answer (#4187) | `stylist_persona` / `target_persona` (FK Persona), `item_instance` (FK, CASCADE), `option` (FK FormTraitOption, nullable), `blend`, `descriptor`, `status` (`ActionRequestStatus`), `requested_at`, `responded_at`; partial unique: one pending per pair (`makeover_models.py`) |
| `EquippedItem` | Tracks equipped item at a body slot | `character` (FK to ObjectDB), `item_instance` (FK), `body_region`, `equipment_layer`. Unique on (character, body_region, equipment_layer) |

### Economy & History

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `OwnershipEvent` | Ownership transition ledger (append-only during play; purged alongside non-lore-critical items on cleanup) | `item_instance` (FK, SET_NULL), `event_type`, `from_character_sheet` (FK), `to_character_sheet` (FK), `notes`, `created_at` |
| `CurrencyBalance` | Per-character gold balance | `character` (OneToOne to ObjectDB), `gold` |

---

## API Endpoints

| Endpoint | ViewSet | Notes |
|----------|---------|-------|
| `/api/items/quality-tiers/` | `QualityTierViewSet` | List quality tiers |
| `/api/items/interaction-types/` | `InteractionTypeViewSet` | List interaction types |
| `/api/items/templates/` | `ItemTemplateViewSet` | List/detail with nested slots and interaction bindings |
| `GET /api/items/inventory/` | `ItemInstanceViewSet` | Read-only inventory list; filtered to `.in_play()` |
| `POST /api/items/inventory/<pk>/use/` | `ItemInstanceViewSet` | Use item on its holder; owner-or-staff gated; runs `UseItemAction`, so a refusal (HTTP 400) is the `use` command's |
| `GET /api/items/equipped-items/` | `EquippedItemViewSet` | Read-only. Equip and unequip go through the action layer (web `execute_action` with `equip` / `unequip`, telnet `wear` / `remove` / `get` / `drop`) |
| `/api/items/item-facets/`, `/api/items/item-styles/` | `ItemFacetViewSet`, `ItemStyleCraftViewSet` | List, attach (201 on attach, 200 on a failed roll), `quote/`; facets also remove |
| `/api/items/crafting/create/` | `ItemCreateCraftViewSet` | `recipes/` (open patterns and ones learned), `quote/`, and `POST` to make the item; the web `CreateItemDialog` |
| `/api/items/gem-cuts/` | `GemCutViewSet` | Cut a held gem, with `quote/` |
| `/api/items/reclamation-claims/` | `ReclamationClaimViewSet` | See "Theft reclamation" |
| `/api/items/makeover-requests/` | `MakeoverConsentRequestViewSet` | See "Makeover consent ask" |
| `/api/items/lab-stations/` | `LabStationViewSet` | See "Crafting-Station Gate/Wear" |

---

## Key Design Decisions

### Single Typeclass
All items use the same Evennia `Object` typeclass. Item behavior is driven entirely by
`ItemTemplate` properties and `InteractionType` bindings, not by typeclass inheritance.
This avoids typeclass proliferation and keeps game logic in Django models.

### Templates + Instances
`ItemTemplate` defines the archetype (iron longsword, silk shirt). `ItemInstance` holds
per-item state (custom name, quality, charges, owner). Instances reference their template
with `on_delete=PROTECT` to prevent accidental archetype deletion.

### Region + Layer Equipment Grid
Equipment slots use a two-dimensional grid: `BodyRegion` (where on the body) x
`EquipmentLayer` (depth from skin to outermost). This allows layered clothing (underwear,
shirt, jacket, cloak all on the torso) and multi-region items (full plate creates
EquippedItem rows for torso, both arms, etc.). The unique constraint
`(character, body_region, equipment_layer)` enforces one item per slot.

### Natural weapons (#4898, slice 4 of #4844) [BUILT & WIRED]
A gift may name a natural weapon (`Gift.natural_weapon_template`, a nullable PROTECT FK to an
Unarmed `ItemTemplate`, edited on the gift's admin page). Gaining the gift makes one instance of the
template, held by the character, placed on them (no room needed) and equipped at every
`TemplateSlot` the template declares (`equip_at_every_free_slot`, shared with the items a
species' weakness brings, #6272): `provision_natural_weapon(sheet, gift)`
(`world/items/services/natural_weapons.py`), called from `grant_gift_to_character` (CG
finalize, species gifts, path grants, training, NPC copy) and from the covenant role grant,
which mints `CharacterGift` itself. The made item carries the marker
`ItemInstance.natural_weapon_gift` (PROTECT FK to the gift, readonly in admin). It is
idempotent: the character's in-play item marked with that gift is kept and only its missing
slots are filled. A bought, crafted or traded copy of the template carries no marker, is never
adopted, and is ordinary gear. Staff author the
template at the skin layer of its region (claws: both hands; a bite: head), so a sword or
gloves at the base layer equip beside it. In production the default-rows button makes claws for
the Khati, Leoi, Cinderi and Lycan Gifts and fangs (at the face) for the Vampire's, one template
per Gift, under PLACEHOLDER names (group "Claws and fangs", #5669).

`is_natural_weapon(item)` reads the marker (no query). That one predicate gates every
removal path, with the refusal `NaturalWeaponNotRemovable` ("That is part of the body and
cannot be removed."):

| Path | How it is gated |
|---|---|
| unequip, drop, give, steal, get, put in (telnet and web) | `ItemState.can_unequip/can_drop/can_give/can_take` and each `validate_*` in `flows/service_functions/inventory.py` |
| equip of another item into its slot | `NaturalWeaponInTheWay` ("Something that is part of the body is already there."), in `validate_equip` |
| undress, apply outfit | undress leaves it on; an outfit piece that would displace it refuses through `equip` |
| trade stake and execution | `stake_item` front gate; `can_give` at execution |
| fence sale | `sell_to_fence` front gate (`MarketServiceError`) |
| org vault deposit | `deposit_item_to_vault` front gate; `release_item_for_custody` |
| boon held-item ask and fulfilment | `_validate_held_item_ask`, `_fulfill_held_item` (`ValidationError`) |
| estate bequest, delivery, residuary sweep | the bequest serializer refuses it; delivery and the sweep leave it with the body |
| confiscation sentence | `apply_confiscation` leaves it on the body |
| stake forfeit | `_write_item_forfeit` logs and skips it |
| worked into a new piece | `validate_worked_from` |
| shrine sacrifice, ceremony offering, rite gift | `_validate_sacrifice_items` (`SacrificeRefused`), `record_offering` (`CeremonyError`), `read_rite_gifts` (`RiteGiftIsPartOfTheBody`) |
| recycle | `recycle_item` refuses it before any salvage is made |
| project item contribution | `add_contribution` refuses it; construction completion skips one |
| material spend | `gather_consumable_pks` never picks one; `consume_materials` skips one |
| any other use-up (evidence disposal, coin, gems) | `destroy_consumed_item_instance` refuses it first |
| any other holder change or unequip | backstops in `set_item_holder` and `unequip_item` |

Losing the gift is the one way it comes off: `deprovision_natural_weapon(sheet, gift)` clears
the marker and hands the item to `destroy_consumed_item_instance`. It runs where
`CharacterGift` rows are deleted: an NPC copy of Powers (`roster/services/npc_copy.py`), the
beta reset wipe of play-time gifts, the `CharacterGift` admin and the character-gifts API
delete. Deleting the body runs `deprovision_all_natural_weapons(sheet)`: the `Character`
typeclass's `at_object_delete` and the `CharacterSheet` admin's delete actions. Staff admin edits are not gated (staff power). A natural weapon covers no skin:
`covered_regions` skips it, so claws do not shade the hands from the sun or hide a marking.
Its quality, facets and fittings use the ordinary item paths; a faceted piece counts once
however many slots it fills (`CharacterEquipmentHandler.item_facets_for`), and so does a
weapon's covenant role bonus for weapon damage (`covenant_role_bonus`; armor stays per slot,
as its soak is summed per worn row). It is struck like
any equipped Unarmed weapon (see [the basic Strike](combat.md#the-basic-strike)), listed before bare
hands; the room hears it named with no article ("Hobb strikes Bandit with Khati Claws.").
The owner and staff read it on the character sheet's Physical section in its own Natural
weapons block (the sheet payload's `natural_weapons`, see docs/systems/character_sheets.md),
which takes it out of their Wearing list; everyone else sees it only by looking at the
character in the room (#5403). The Required
content row `natural-weapon-templates` lists a natural weapon template
that is not Unarmed, has no slots, has a slot off the skin layer, tracks durability, or is
named by more than one gift (a holder of both would get a second pair that cannot be worn;
there is no runtime guard).

### Outfits + Telnet/Action layer (#1866)
`Outfit`/`OutfitSlot` are a named saved arrangement of items in body slots
(`items/models.py`) — a wardrobe-stored look a character can define once and
reapply, distinct from the live `EquippedItem` grid above. `SaveOutfitAction`/
`RenameOutfitAction`/`DeleteOutfitAction`/`AddOutfitSlotAction`/
`RemoveOutfitSlotAction` (`actions/definitions/outfits.py`) are the seam both
`OutfitViewSet`/`OutfitSlotViewSet` and telnet `CmdOutfit`
(`outfit save/rename/delete/addslot/removeslot`, `src/commands/outfit.py`)
dispatch through. `CmdOutfit` also covers the pre-existing `ApplyOutfitAction`/
`UndressAction`/`PresentOutfitAction` (`outfit wear/undress/present`), not just
the 5 new CRUD Actions.

#### What makes an outfit the same outfit, and its acclaim (#6160, ADR-6160)
`services/outfit_acclaim.py` holds every rule here.

- **The same outfit.** `OutfitShownPiece` rows are the pieces the outfit had when it was last
  shown (an entrance or a presentation; `record_outfit_shown`). It is the same outfit
  while at least half of them are kept (`is_same_outfit`). An outfit never shown is measured
  against its saved pieces. A destroyed piece counts as lost.
- **An edit past half** (`add_outfit_slot`, `remove_outfit_slot`) makes a new outfit with no
  acclaim, named "X (2)" (`split_off_new_outfit`), and the old one goes back to the pieces it
  was shown with. An outfit never shown may be edited freely. The API's `shown_pieces` and
  `shown_count` let the web ask first.
- **Wearing it.** `Outfit.is_worn` marks the one outfit a character last changed into
  (`set_worn_outfit`). It is in effect while at least half its pieces are on and in sight
  (`outfit_in_effect`). `apply_outfit` puts on what the character carries when that is at least
  half, and names the rest. A servant fetches on the same rule.
- **What acclaim gives while it is in effect.** Each accent on the outfit's own pieces rises by
  1 at 5 acclaim, 2 at 15, 3 at 45, 4 at 100 and 5 at 200 (`OUTFIT_ACCENT_BONUS_STEPS`), once
  for each accent however many pieces carry it. Each acclaim is also worth
  `OUTFIT_ACCLAIM_PRESTIGE` item prestige to the face worn.
- **Where acclaim comes from.** A settled showing, and an event: `judge_presentation` gives 1
  at the first judge and 1 more at the third, for the outfit's first presentation at that event.
  An entrance and a presentation always show the outfit being worn; neither takes a choice.
- **On the web.** The wardrobe page has a tab for what the character wears, one for what they
  carry and one for their outfits. An outfit's card shows its acclaim, the strongest of each
  accent on its pieces, the in-game date it was last shown (`Outfit.last_shown_ic_at`), the
  symbols (facets) on its pieces and its owner's threads to those symbols. A thread woven into a
  mantle on one of the pieces is not listed.
- Acclaim is never taken away. Losing the wardrobe (`Outfit.wardrobe` is `SET_NULL`) or the
  pieces never deletes an outfit; only its owner does.

#### The yearly Fashion Review (#6166)
`services/fashion_review.py` holds every rule here, `review_models.py` the tables, and the
`FASHION_REVIEW_*` constants the numbers. The page is `/fashion-review`
(`GET /api/items/fashion-review/`); on telnet it is `fashion`.

- **Where.** At the Whisper House. Staff choose its room, and the organization that keeps the
  donations, in the one `FashionReviewSettings` row. With no row nobody can take part.
- **When.** From the first day of the eleventh in-game month a player nominates an outfit of
  their own (`nominate_outfit`), and from the first of the twelfth votes are written
  (`cast_vote`). Both close on New Year's Day. A paused clock pauses the Review.
- **What qualifies.** An outfit that gained acclaim since the last count
  (`Outfit.acclaim_gained_at`). What a Review itself gives does not count toward the next one.
- **A nominated outfit cannot be deleted** until its Review is counted, since others paid to vote.
- **What it costs.** `FASHION_REVIEW_FEE_GOLD` for each nomination and each vote, which leaves
  the game. A donation goes to the house and adds 1 to the roll for each 500 gold, up to 100.
- **The vote.** One for each character, never for an outfit of the same player, a borrower's character included. It rolls the
  "Fashion Review" check. A success gives 1 acclaim, a critical 2, a spectacular 4 and an inhuman
  one 10. The voter's standing (`societies.ranking_services.standing_steps`, 0 to 3) lowers the
  level rolled against and lifts a success by that many tiers. It never lifts a failure.
- **The count.** The hourly task `fashion.review_tally` counts a finished year once. All tied
  for first gain 2 more, and the next nine places 1 more, ties included. `acclaimed_outfits` is
  the list players read: each outfit, its gain and the face that nominated it. Who voted for
  what is never shown.

### Ownership Ledger
`OwnershipEvent` is append-only during normal play — ownership transitions are
recorded, not overwritten. However, the soft-delete cleanup path (see "Destruction &
soft-delete lifecycle" below) hard-deletes the entire footprint of non-lore-critical
items, **including their ledger rows**. Ledger rows are therefore permanent only for
lore-critical items (those with `lore_value`, facets, or transfer provenance — i.e.
items that have changed hands). Bare throwaway consumables' CREATED/ACTIVATED/CONSUMED
rows are removed alongside the item on purge. This supports investigation mechanics,
theft tracking, and provenance queries for items that matter.

---

## Taking, theft and containers (#1909)

A plain `pick_up` or `take_out` refuses an item that is someone else's to lose. The one test is
`take_requires_steal(taker_sheet, item_instance)` in `flows/service_functions/inventory.py`:

- A room item held by another character needs `steal`. A dead owner's trusted friend may still
  take it.
- In a container, the container's `access_policy` (`ContainerAccessPolicy`: open, friends or
  owner only) decides whether the taker may take at all. An item owned by neither the taker nor
  the container's owner needs `steal` even when the policy passes, because it is not the owner's
  to lend. The container owner's own items can be borrowed under a passing policy.
- A vault room refuses a taker without vault access, and an actively placed decoration is fixed
  in place. Neither plain take nor `steal` moves a placed decoration; remove the fixture, or
  recover it through a theft claim.
- An actor with no character sheet (GM and staff tooling) skips the ownership and container
  checks, because theft consequences are tied to a sheet. A vault room and a placed decoration
  still refuse it.

Only the owner of a container may change its policy (`set_container_policy`,
`SetContainerPolicyAction`, telnet `secure <container>=<open|friends|owner_only>`).

`steal(character, item)` is the deliberate way past the refusal (`StealAction`, telnet
`steal <item> [from <container>]`). It moves the item, writes a `STOLEN` `OwnershipEvent` and
never destroys anything. It also records a concealed, crime-tagged theft deed (worth no Legend,
#3463) with the Stealth roll that sheds witnesses, so an unseen theft spreads only when found.

Who may be stolen from is `steal_permitted`, the same predicate the action's prerequisite
reads. It is decided on the target's side only:

- There must be a refusal for `steal` to get past.
- Holdings of a character nobody plays, or of an org, are always allowed.
- A player's holdings need their opt-in in the `theft` consent category (default deny).
- An unheld item in a vault room is judged by the vault founder's consent.

The `steal` path alone can also reach the carried belongings of a co-located character who
cannot act (ADR-0184). Worn gear stays on the body, and plain `get` never reaches it.

The inventory payload carries `access_policy`, `is_currency_instrument` and `can_steal`
(`steal_permitted` for the viewer), which drive the web affordances.

## Theft reclamation (#2368)

The ownership ledger already records who took what, so a `ReclamationClaim` lets the wronged
follow it hop by hop (`world/items/services/reclamation.py`).

- Only the provenance victim may file (`file_theft_claim`), one open claim per item
  for each claimant.
- `advance_trace` rolls the tracing check and reveals one hop on a success. A botch chills the
  trail for `TRACE_CHILL_HOURS`. With no tracing check seeded it succeeds, so the mystery never
  hard-blocks.
- Once the trace reaches the holder there are two routes. `file_reclamation_accusation` reports
  them, which only puts receiving-stolen-goods heat on the holder, under local law.
  `record_steal_back` takes the item back quietly, which only the original claimant may do. It
  writes a `RECOVERED` event, which clears the stolen flag for later holders.
- A destroyed (fenced) item cannot be returned yet. The report reads `last_holder` for it.
- The holder is never told a claim exists.

`/api/items/reclamation-claims/` (list, `claimable/`, `file/`, `advance/`, `report/`,
`take-back/`) shows only the caller's own claims, and the web page is `/reclamation`.

Three pieces are built but nothing calls them: `assign_claim` (a claim sold on moves the trail
and the lawful route, never the right to take the item back),
`open_trace_for_estate_claim` (an heir's grievance opens the same trace) and
`execute_lawful_seizure` (the authorities returning the item, meant for a justice sentence).
`has_reclamation_standing` is not consulted by the theft crime-tagging either.

## Capability grants: a carried item gives a capability (#4445) [BUILT & WIRED]

`ItemCapabilityGrant` (`world/items/models.py`) is how gear that gives a capability
directly (a torch, a crowbar) gives it (ADR-4445). A capability that comes from a condition
stays on the condition (see "Worn conditions" below): the two are different things. A row
names a kind of item (`item_template`: every torch) or one item (`item_instance`), never both
(a `CheckConstraint`), plus `capability` (PROTECT) and `value` (on the capability ladder, at
least 1). One row per owner and capability. Staff author rows in the "Capabilities it gives"
inline on every item template page (all-kinds and the four gear family pages) and on the item
instance page. The default-rows button makes five tools at value 6 under PLACEHOLDER names
(group "Tools", #5669): a torch gives generation, a crowbar force, lockpicks precision, and a
rope and a grappling hook traversal.

- **Carried is enough.** `get_capability_sources_for_character` reads
  `_get_item_sources` (`world/mechanics/services.py`): every item in
  `character.carried_items.everything()` (her inventory plus the contents of the containers
  she carries, bags in bags included; cached with the inventory and cleared by the same
  `invalidate()` every inventory writer calls). Held, worn or packed makes no difference.
- **The source.** One `CapabilitySourceType.ITEM` source per kind of item (or one item) and
  capability. `source_name` is the item's display name and `source_id` its pk, so the roll
  record reads "<capability>: <item>" ("Fire: Torch"). Its marks (`effect_property_ids`) are
  the template's `ItemTemplateProperty` rows, never the item's runtime object properties.
- **Value.** A grant on a kind of item is multiplied by the item's quality tier
  `stat_multiplier` (rounded as weapon damage is); an item with no tier and a grant on one item
  count at the authored value. Two items of one kind give one source at
  the better value; a torch and a lantern are two sources.
- **Both oracles.** The agency oracle (`get_effective_capability_value`) adds the best item
  value per capability (`item_capability_values`), never the sum. A condition that lowers a
  capability (a debuff) lowers each item source of it too, as it lowers a condition's.
- **Cost.** A tool's roll bonus is free; a crowbar used to climb in a fight costs
  physical fatigue, as any non-technique source does. Only a gear condition with an anima
  cost pays anima (ADR-5074).
- **Caches.** `ItemTemplate.cached_capability_grants`, `ItemTemplate.cached_default_properties`
  and `ItemInstance.cached_capability_grants` are `PrunedCachedProperty` lists popped by the
  rows' own writes (`PopsParentRowsMixin`). A repeat read makes no query.

## Worn conditions: magical gear puts a condition on its wearer (#5074) [BUILT & WIRED]

`ItemWornCondition` (`world/items/models.py`, next to `ItemStyle`) is a plain row: this
item gives its wearer this `ConditionTemplate` (`item_instance`, `condition` PROTECT,
nullable `mantle_level`, unique per item and condition). The condition carries the item's
check bonuses, resistances, capabilities and the properties that reach applications. A
capability a condition gives is the condition's, wherever the condition comes from: any
condition may raise or lower one, a gear condition included, and the admin refuses neither
(owner ruling 2026-12-11, ADR-4445). A capability an item gives directly is an
`ItemCapabilityGrant` (above) instead. Staff author the rows in an inline on the item's
admin page. Armor, crafted bonuses, facets and mantle passives keep their own paths and stay free while worn.

- **Reconcile.** `reconcile_worn_conditions(sheet, apply_rows=())`
  (`world/items/services/worn_conditions.py`) is called by `equip_item` (naming the rows of
  the item just put on), `unequip_item` (naming none), `spend_resonance_for_imbuing` when a
  MANTLE thread's level rises (naming the rows whose mantle level the raise crossed), and the
  item admin when a row is saved or deleted while the item is worn. It removes a gear
  condition no worn item gives any more, repoints one whose item came off while another worn
  item gives it, and applies only the rows the caller names, and only when she does not
  already hold the condition from any source. It runs inside the caller's transaction with
  no broad catch (unlike the sun reconcile).
- **Source.** `ConditionInstance.source_item` (SET_NULL) records which item gave the
  condition; the reconcile touches only instances with it set. The wearer's condition list
  reads the item's name from it (`ConditionInstanceSerializer`, shown only where the
  serializer context carries `show_gear_source`: the bearer's own list, and combat's owner,
  GM and staff view); an onlooker never sees it.
- **Mantle levels.** A row's `mantle_level` is a mantle level (1 to `Mantle.max_level`), met
  when the wearer's MANTLE thread has reached it: `thread_rung(thread.level)` (a thread's
  stored level runs ten to one with a mantle's levels). Another wearer, with no thread, gets
  nothing from a gated row.
- **Dispelled or lapsed.** A dispelled condition leaves no instance, and nothing re-applies
  it except a named row, so it stays off until she takes the item off and puts it back on.
  Staff untick `can_be_dispelled` where it should never come off.
- **One source per condition.** The admin refuses an item row for a condition any
  applied-condition row names (every concrete `AbstractAppliedCondition` subclass: technique,
  variant, miracle, draft), and any such row for a condition an item gives
  (`AbstractAppliedCondition.clean()`).
- **Other writers.** Retiring a MANTLE thread (`ThreadViewSet.destroy`) reconciles the owner.
  A second slot of an item already worn is not "putting it on", so it never brings back a
  dispelled condition. `EquippedItemAdmin` saves and deletes through the same reconcile and
  `unequip_item`.
- **Delete paths.** `release_worn_conditions(item)` runs before a hard delete
  (`hard_delete_item_instance`), in `Object.at_object_delete` for an item's game object, and
  in the item admin's delete and bulk delete, which cascade equipped rows without
  unequipping. A condition another worn item also gives is repointed to it. The soft-delete
  purge skips an item carrying a worn condition row, and `differs_from_template` counts one
  (it is authored design).
- **Per-use cost.** See conditions.md "Gear conditions": movement and dodge powers charge
  the condition's `reactive_anima_cost` and overspend into Soulfray; a zero cost pays
  fatigue as any non-technique source.

## Context menus for items and targets (#4032)

The web game wraps inventory-item cards/details, room objects, exits, places, and safe visible worn-item rows in the shared `frontend/src/game/target-menu/TargetMenu.tsx` context menu. Right-click and the context-menu keyboard gesture request server-composed actions; ordinary left-click behavior remains unchanged. The read endpoint is `GET /api/actions/characters/<actor_id>/<items|objects|exits|places>/<target_id>/menu/` (`src/actions/target_menu_views.py`). It resolves a typed target inside the viewer's current scope and uses shared action availability checks; it does not execute actions. Dispatch rechecks current rules.

The client cache is partitioned by account, actor, target kind/ID, and owner/container assertions. Reads stay fresh for 30 seconds, and an open menu keeps its opening snapshot; accepted room snapshots and settled dispatch results mark only that actor's entries stale without immediate refetch. Closing and reopening performs the deliberate refresh. Throttled responses are not retried automatically; a `Retry-After` delay is shown where supplied.

Only structured visible worn rows may carry a wearer assertion. Use the visible-worn response's `owner_persona_id` when present; otherwise a menu may use the server-provided room-state `persona_id`. Do not infer wearer identity from a displayed name or enumerate private carried inventory. The worn-item scope rule lives in `resolve_worn_menu_items(actor, owner_persona_id, item_ids)` (`src/actions/target_resolution.py`); a single menu request and a look's whole worn list both go through it, and a list costs the same few queries as one item (#5403). Which worn items a viewer sees at all is `visible_worn_items_for` (`world/items/services/appearance.py`): it drops a destroyed item or one whose game object has left the wearer, and for anyone but the wearer and staff it applies layer hiding and leaves out an item whose game object carries a concealing condition the viewer has not detected. The telnet "Wearing:" line, the web look's worn rows and the visible-worn endpoint read that one list (#5403). Acting is a separate question: this menu also refuses a concealed item to its own wearer until she detects it (#4184). Authored actions show their projected known consequence risk before the player confirms dispatch; unknown risk is stated as unknown, never as safe.

Give/Put in/Use choices come from the server's typed, viewer-scoped candidate responses and are revalidated before dispatch. Existing specialized item controls remain on their existing routes. LocMemCache throttling is process-local best effort; deployments requiring a worker-wide limit need a shared Django cache backend.

## Destruction & soft-delete lifecycle

Items move through three states:

| State | Meaning | How to query |
|-------|---------|--------------|
| **In play** | Active, in the game world | `ItemInstance.objects.in_play()` (`destroyed_at IS NULL`) |
| **Soft-deleted (recoverable)** | Removed from play but row retained | `destroyed_at IS NOT NULL` |
| **Purged** | Row hard-deleted; gone permanently | — (no row) |

### Predicates on ItemInstance

**`differs_from_template`** (property) — `True` if the instance carries any
per-instance data worth preserving: a `custom_name`, `custom_description`, `lore_value`,
non-default `quality_tier`, a `silhouette` or any `ItemStyle` (the design, #4500), any facet
attached now or ever (`has_facet_history`: a removed
facet counts), or any `OwnershipEvent` beyond
`CREATED`. Used by `destroy_consumed_item_instance` (see below) to decide soft-delete
vs. hard-delete when consumption empties an item.

**`is_lore_critical`** (property) — a tighter subset; `True` only if the item must
*never* be auto-purged. Conditions: `lore_value` is nonzero, OR the item has or ever had facets,
OR it has transfer provenance (a `GIVEN`, `STOLEN`, or `TRANSFERRED` ownership event
in `PROVENANCE_EVENT_TYPES`). Cosmetic-only data (custom name, quality tier) is not
lore-critical: those items can be purged once the grace period expires.

### Shared deletion helper

`hard_delete_item_instance(item_instance)` in
`world/items/services/usage.py` removes the instance's complete footprint in one
call: it deletes all `OwnershipEvent` rows for the item first (so no ledger row is
left with a null FK), then deletes the `game_object` (whose CASCADE removes the
`ItemInstance` row) or the `ItemInstance` row directly if there is no game object.
This helper is used by both the destruction-at-0-charges path and the time-based
cleanup, so there is no second code path that could leave dangling rows.

### Destroying a consumed item (#4099)

`destroy_consumed_item_instance(item_instance, *, preserve=None, note)` in
`world/items/services/usage.py` is the one rule for an item that consumption uses up.
If the item `differs_from_template` it is soft-deleted: `destroyed_at` is stamped, its
game object leaves play (`location = None`, kept rather than deleted) and a CONSUMED
`OwnershipEvent` records `note`. Otherwise `hard_delete_item_instance` removes it,
game object included. Either way the holder's `carried_items` cache is invalidated.
Both consumers call it:
- `consume_item_charges`, at 0 charges;
- `consume_materials` (`world/items/services/materials.py`), when a stack's quantity
  reaches 0. This is the shared consumer for crafting costs, ritual components and
  technique price components. A caller that can still be refused after consuming (the
  ritual perform) enters `consumption_restored_on_raise(items)` outside its
  `transaction.atomic()`: on a raise it puts the items, their game objects and the holder's
  contents back in memory to match the rolled-back rows (#4735).

Three other ways an item leaves play also go through it:
- **Building completion** (`complete_building_construction`): each contributed item is
  soft-deleted with `preserve=True`, because its `Contribution` PROTECTs it (the old
  queryset delete raised `ProtectedError`). `BuildingMaterial` keeps the snapshot.
- **A shattered gem** (`pry_adornment`, `cut_gem`).
- **The fence** (`sell_to_fence`). For an item with a history this writes a
  TRANSFERRED event to no receiver (`event_type=`), so the trail survives for the
  deferred reclamation of fenced goods.

**Never delete an item's game object either (#4474).** The cascade means that
`item.game_object.delete()` deletes the item row and its history. An item that is used up
goes through `destroy_consumed_item_instance`. Custody that keeps the item and needs no
physical object calls `dematerialize_item_instance(item_instance)`, which detaches the
object and saves the row before deleting the object. The org vault and the boon fallback
(an object that cannot follow the item) use it; `withdraw_item_from_vault` materializes
a fresh object in the recipient's inventory. Evidence disposal (`dispose_evidence`),
coin redemption (`redeem_instrument`, which then refuses a destroyed coin) and lost
gem stones in a collection use the destroy helper. The `item-deletes` pre-commit hook
(`tools/lint_item_deletes.py`) rejects a `.game_object.delete()` or an `ItemInstance`
queryset delete outside `usage.py`, and `item-destroy-reviewer` covers the rest.

**Never call `ItemInstance.delete()` to use up an item.** `game_object` cascades from
the game object to the row, not back, so a bare row delete leaves the item's
`ObjectDB` on the character as a ghost. `consume_materials` did exactly this until
#4099, and the `item-destroy-reviewer` agent (`tools/agents/`) exists to catch the
shape. **A soft-deleted item is held by nobody** (#4099 re-review ruling, recorded in ADR-4099).
The soft-delete (`_take_out_of_play`, shared with `forfeit_item_instance`) stamps
`destroyed_at` and clears `holder_character_sheet` and `contained_in`. The last holder is
the exit event's `from_character_sheet`, which `provenance.last_holder(item)` reads; it is
never answered by re-pointing the holder. So every "fetch by pk, then compare the holder"
check refuses a destroyed item by construction: trade, wares, decor, boons, org vault,
bequests, ritual components and crafting permissions. The same goes for every
container-chain walk (possession, reach). A destroyed container's contents are never
destroyed with it: they spill (as `take_out` does) up one level. A pouch inside a bag
leaves its contents in the bag; otherwise they go to where the container was, carried by
their holder or in the room. A container that was nowhere sends them to its former
holder's character, else to their own home. A spill into a vault room respects its
capacity (`VaultFull`, as `drop` does). `recycle_item` and `redeem_favor_token` also go
through the helper, and the `destroyed-at-writes` pre-commit hook
(`tools/lint_destroyed_at_writes.py`) rejects any other write to `destroyed_at`. Reclamation's `_return_item` refuses
a destroyed item, since reclaiming fenced goods is deferred, and
`file_reclamation_accusation` reads `last_holder`.

As defense in depth, `gather_consumable_pks` also skips any instance that is empty or
has `destroyed_at` set, and every holder-keyed reader uses `ItemInstance.objects.in_play()`:
crafting costs and quotes, the fence action, estate inheritance, the has-item predicate,
boon pointers, showcase and event lookups. `sell_to_fence` also refuses a destroyed row.
Without this, a fenced item with a history could be fenced again for a second payout.
The helper also unequips the item (`unequip_item`) before it leaves play.

### Item meaning (#4500, #4512, ADR-4462) [BUILT & WIRED]

`item_meaning(item, holder_sheet, *, config, being=None)` in `world/items/services/meaning.py` answers
"what does this item mean to the character holding it" for every use (a sacrifice at
a shrine, a ceremony offering, and since #4520 a worn piece at an invocation with the GM's
invocation detail; see `docs/systems/worship.md`). It returns
an `ItemMeaning` (signals and their sum, `world/items/types.py`) from records only; **it
never reads a price, a fee or a material cost**, so a bought item with no history is worth
0. The signals (`MeaningSignalKind`), numbers on `DevotionConfig`:

| Signal | Points | Source |
|---|---|---|
| Carried | 1 at `sacrifice_min_carried_days`, +1 per `sacrifice_carried_days_per_point` after, at most `sacrifice_carried_max_points`; counts only with another signal | `held_since` |
| Gift | 1 + the holder's claimed tier toward the face that gave it (#5403) | `holding_event` of type GIVEN |
| Heirloom | 1 per INHERITED event, at most 3 | ownership history |
| Own work | 1 | holder is `crafter_character_sheet` |
| Made by a tie | `pair_tier` (holder, maker), at most `maker_tie_max_points`; the best maker, never the sum, never the holder | crafter, or the seller of a SERVICE `MarketSale` on the item |
| Designed by you (#4512) | 1 | holder is `designer_character_sheet`, which is stamped only when that character wrote the name or description |
| Made for (#4512) | 1 + the holder's claimed tier toward the dedicator, at most `made_for_max_points`; nothing when the holder bought it from the dedicator | the dedication; the holder must be the dedicatee |
| Made from (#4512) | the source's recorded points, at most `made_from_max_points` | `ItemLineage`; counts for the crafter and the dedicatee |
| Resonance fed (#4520) | the resonance the item's attached facets fed the holder (`OUTFIT_TRICKLE` `TrickleAccrual` rows to the holder's sheet on or after `held_since`, harvested or still waiting, plus the `OUTFIT_TRICKLE` ledger grants written before #5308) in resonances the given being lists: 1 per `resonance_fed_per_point`, doubled for a favored resonance, at most `resonance_fed_max_points`; counts only alongside another signal besides carried, and only when `item_meaning` is given a `being` | `TrickleAccrual.outfit_item_facet`, `ResonanceGrant.outfit_item_facet`; `BeingResonance` |
| Shown (#4512) | per settled, successful `FashionShowing` of the item (statement item, or in the statement outfit) in the last `shown_window_weeks` game weeks: 1 per `shown_engagements_per_point` engagements, at most `shown_max_points` in all | `FashionShowing`; no carry gate (earned in a scene) |
| Trophy (#4530) | 1 + the legend of the best active deed over `trophy_legend_per_point`, at most `trophy_max_points`; the deed must be credited to one of the holder's personas | `ItemInstance.legend_deeds`; no carry gate (earned by risk) |
| Keepsake (#4530) | 1 + the subject's scale, at most `keepsake_max_points`: a tie by its claimed tier, a deed by its legend over `keepsake_deed_legend_per_point`, a being, organization, person or place a flat 1; a keepsake of a deed the item is also a trophy of adds a flat 1 on top of the trophy. Counts only for the keeper, and only `keepsake_wait_days` after it was declared. **The player's words are never read.** | `Keepsake` |
| Keepsake match (#4530) | on top of the cap: +2 when the subject is the being the reading is for; the tie's claimed tier when the subject is the tie with the item's giver or maker | `Keepsake`, `holding_event`, crafter and service sales |
| Requested (#4530) | the request's points (at most `requested_item_max_points`), added by the sacrifice or rite that fills a `RequestedItem`, not by `item_meaning` itself (it depends on the open pledge or the rite); no carry gate | `RequestedItem`, `OfferingSignal.requested_item` |

Every signal except shown is gated by the carry clock: nothing personal counts before the
item has been held `sacrifice_min_carried_days`. One person's tie counts once, in the first
of made by a tie, gift and made for that applies, and each further act by the same person
adds a flat 1 (owner ruling, 2026-10-18). `set_item_holder(item,
sheet, *, event=None)` (`world/items/services/holding.py`) is the single writer of a new
holder: it restarts `held_since` and records the event behind the move (the take, give,
steal, trade, boon, estate, org vault, reclamation, market-purchase and gem-pry paths).
`pair_tier(sheet_a, sheet_b)` is in `world/relationships/helpers.py`. Staff see the
computed signals for an item's current holder on the item admin's rail
(`world/items/services/meaning_display.py`); a crafter reads one held item's points on
`GET /api/items/inventory/{id}/meaning/` before working it in.

A given-up item is soft-destroyed by `give_up_item` with `preserve=True` and keeps its
design; see the cleanup section below for what the purge spares.

### Keepsakes, trophies and the items a being asks for (#4530, slice 4 of #4462) [BUILT & WIRED]

- **Keepsake** (`Keepsake`, `world/items/models.py`): an item a player declared stands for a tie
  (one of their own `CharacterRelationship` sides), one of their own deeds (`LegendEntry`
  credited to their persona), a being, an organization, a person (a persona that is not
  theirs) or a place (free text), with exactly the field for that kind set (a CHECK, and
  `Keepsake.clean()` for the admin). `text` is the player's own words (at most 600
  characters), shown to the GM and, when `shown_on_examine`, on examine as "Kept as a
  keepsake by <name>: <words>"; **nothing scores them**. One keepsake per item per character,
  at most `keepsakes_per_character` on items still in play; it counts `keepsake_wait_days`
  after `created_at`, so keeping an item the moment before giving it up earns nothing.
  Releasing frees the slot and a later declaration restarts the wait. The subject FKs
  cascade (SET_NULL would break the CHECK). The optional treasured checkbox sets the
  Boundaries `TreasuredSubject` for the item.
- **Services** (`world/items/services/keepsakes.py`): `declare_keepsake`, `release_keepsake`,
  `keepsake_state` (the item panel's form data), `subject_choices` (the character's own ties
  and deeds, the beings they hold a standing with or have declared, the organizations they
  belong to), `find_subject_by_name` (telnet). Refusals are `KeepsakeRefused` with a message.
- **Surfaces:** actions `keepsake_declare` / `keepsake_release`
  (`actions/definitions/keepsakes.py`); telnet `keepsake [/show] [/treasured] <item> = <kind>
  <subject> ; <words>`, `keepsake/release <item>` and `keepsake` (the list, with when each
  counts); `GET /api/items/inventory/{id}/keepsake/` for the item panel's `KeepsakeSection`
  and `KeepsakeDialog`; the **Keepsake** admin with a computed rail (`keepsake_rail`).
- **Trophy** (`world/items/services/trophies.py`, `link_trophy`): an item linked to a deed in
  `ItemInstance.legend_deeds` that is credited to its holder. A mission that grants an item
  and mints a deed in the same run links it when the run ended at Success or better
  (`link_mission_trophies`; the route's renown deeds link at item delivery and the cron's
  Legend-points deed links when it is minted, `MissionDeedRewardLine.granted_item` remembering
  the item); a won stake does the same after the completion's settlement mints its deeds
  (`stake_resolution` collects the items its WIN lines minted; `beats._create_completion_and_fire_pool`
  links them). Partial Success or worse links nothing. The reward is
  in the holder's inventory from the grant on (#5757). This is **not** the crafting fame path:
  `award_crafting_fame` returns early on purpose (an ordinary masterwork risks nothing, and
  Legend is for risk, #3463), so crafting still mints no deed to link. Examine reads
  "Trophy of <deed title>." for each active linked deed.
- **Requested items and the Relic** are described in `docs/systems/worship.md`.
- **Name clash.** `DistinctionItemGrant` calls the item a distinction mints at finalize a
  "keepsake" (#4398); that is a starting item. A `Keepsake` here is an item the player says
  stands for something.

### The commission loop (#4512, slice 2 of #4462) [BUILT & WIRED]

- **Design text and designer credit.** `ItemInstance.designer_character_sheet` is stamped
  only when that character writes a name or description: at making (`ItemCreateHandler`;
  blank text leaves the designer empty), on the finishing pass (`finish_ware`), or on a
  commission. A fee never makes anyone a designer.
- **Commission** (`run_service_craft`, `market_service_craft`, `market/commission`): the
  buyer may pass `name`, `description` and `dedicate_to`. A field may be written only where
  the item has none or the buyer is already its designer (`DesignAlreadyWritten` otherwise,
  before the fee is paid). The words and the dedication are the buyer's own act and are
  written whatever the roll, like the fee.
- **Dedication** (`world/items/services/dedication.py`): `ItemInstance.dedicated_to_persona`,
  `dedicated_by_persona`, `dedicated_at`, written once by the maker at making or the
  commissioner on a commission. Permanent (`ItemAlreadyDedicated`), never to oneself
  (`CannotDedicateToSelf`). Dedicating does not move the piece; giving it is the ordinary
  `give`.
- **Lineage** (`world/items/services/lineage.py`): `craft create ... from=<item>` /
  `CreateItemAction(worked_from=)` uses up one held item (soft-destroyed with its design
  kept) and records an `ItemLineage` row with the points it meant to the crafter. A making
  never fails to make, so the item is always used up. Recipe materials record nothing.
- **Examine** (`crafted_provenance_line`): "Made by X for Y. Designed by Z. Facet work by W."
  then "Worked from <name>." (marked "which is gone" when the source is) and, for a piece no
  longer in play, "Gone: <note>." Facet workers are the sellers of SERVICE `MarketSale` rows.
  Since #5423 the credits ("Made by ... Designed by ...") show only to a viewer they name
  (maker, designer, the person it was made for, as any face of theirs) and to staff
  (`is_credited`); anyone else reads them by studying the piece (`study_item`,
  `purpose="credits"`). The facet line, lineage and "Gone" note show to everyone.
  The credits survive the piece: a purge spares a dedication and a lineage, and
  `differs_from_template` counts both.
- **Surfaces:** web commission form `CommissionDialog` on the market page (`/market`), the
  Made for and Worked from fields on `CreateItemDialog`, the item admin's Dedication
  fieldset, Lineage inline and meaning rail; telnet `market/commission <offer>=<item>,<target>
  [;<name>;<description>;<made for>]` and `craft create <template> [name=<name>]
  [description=<text>] [for=<persona>] [from=<item>]` (an item's name or its number).

### Time-based cleanup of soft-deleted items

**Service:** `purge_expired_soft_deleted_items(*, grace=None)` in
`world/items/services/cleanup.py`

Runs daily as the `items.soft_delete_cleanup` cron task (registered in
`world/items/tasks.py`). On each run it:

1. Computes a cutoff: `now() - grace` (default: `settings.ITEM_SOFT_DELETE_GRACE_DAYS`
   days, configurable via the `ITEM_SOFT_DELETE_GRACE_DAYS` env var, default **30**).
2. Queries all `ItemInstance` rows with `destroyed_at < cutoff` **and**
   `lore_value=0` **and** zero `ItemFacet` rows (removed ones included) **and** zero transfer-provenance events
   (GIVEN/STOLEN/TRANSFERRED) **and** no design (#4500, #4512: no `custom_name` or
   `custom_description`, no designer, no silhouette, no `ItemStyle`, no dedication, no lineage; a design is never
   permanently deleted, owner ruling 2026-10-18), excluding PROTECT-referenced rows
   (Mantle / ProjectContribution).
3. Calls `hard_delete_item_instance` for each out-of-world row in its own savepoint,
   returning the count purged.

**In-world safety guard:** a soft-deleted item must never be in the game world. Any
otherwise-eligible row whose `game_object` still has a location (e.g. a half-undelete
that moved the object back into play but left `destroyed_at` set) is **not** purged —
it is logged at WARNING for staff to resolve (clear `destroyed_at` to truly undelete,
or pull it back out of the world). This prevents the cron from deleting a game object
out from under a live room.

Lore-critical items (`is_lore_critical=True`) are never eligible and remain as
soft-deleted rows indefinitely, available for staff recovery.

**Configuration:**

```python
# src/server/conf/settings.py (default)
ITEM_SOFT_DELETE_GRACE_DAYS = env.int("ITEM_SOFT_DELETE_GRACE_DAYS", default=30)
```

Override via `.env`:

```
ITEM_SOFT_DELETE_GRACE_DAYS=14
```

### Usable vs Consumable Items
An item is **usable** iff its template has an `on_use_pool` FK set or a `DisguiseKitEffect` row (#5403).
`ItemTemplate.is_usable` is the canonical property for this predicate; `ItemUsablePrerequisite`
and `ItemInstanceReadSerializer.get_is_usable` delegate to it. The kit rows are
`ItemTemplate.cached_disguise_kit_effects`, prefetched wherever item rows are listed and dropped by
`DisguiseKitEffect.save`/`delete`.

**Consumable** items are the *subset* of usable items where `template.is_consumable` is True:
- Each use spends one charge (atomic `select_for_update`).
- At 0 charges, instances with personalised data (custom name/description, non-default quality tier,
  facets, `lore_value`, or provenance) are **soft-deleted** (`destroyed_at` marker); bare
  template-identical throwaways are **hard-deleted** (the `CONSUMED` `OwnershipEvent` row survives
  via `SET_NULL` on the FK).
- `NoChargesRemaining` is raised before effects fire when `charges <= 0`.

**Reusable** usable items (not consumable) apply effects on every use without spending a charge
or ever being destroyed. An `ACTIVATED` `OwnershipEvent` is logged on each use.

The `use_item` service (`world/items/services/usage.py`) dispatches both branches. Effects are
authored as `checks.Consequence` → `ConsequenceEffect` grouped into an `actions.ConsequencePool`
on `ItemTemplate.on_use_pool`; `on_use_check_type` and `on_use_difficulty_level` gate the optional
skill check. Both consumable and reusable items return a `UseItemResult` dataclass.

### on_use_target_kind — Validated Targeted Use
`ItemTemplate.on_use_target_kind` (nullable `TargetKind` CharField) controls whether the item
requires an external target and, if so, what kind:

| Value | Meaning |
|-------|---------|
| `null` | Self-use only — a supplied target is rejected. |
| `CHARACTER` | Requires a character target in the same room. |
| `ITEM` | Requires an item target that is reachable. |
| `ROOM` | Requires a room target in the same location. |

`PERSONA` and any unhandled `TargetKind` values fail closed.

**Visibility:** reachability goes through `_is_visible_to` in `actions/prerequisites.py`, which
calls `can_perceive`: same location, and every active concealing condition on the target
detected by the actor (ADR-0083 keeps players told that someone unseen is there).

### UseItemAction (Action Layer)
`UseItemAction` (`key="use_item"`, `src/actions/definitions/items.py`) is the action-layer entry
point for using items. It converges with equip/unequip on `action.run()`, so both telnet and the
web dispatcher go through the same prerequisites and service call.

- **kwargs:** `item` (held `ItemInstance` object), `target` (optional effect-target, or `None` for
  self-use).
- **Prerequisites (enforced by `run()`):** `HoldsItemPrerequisite`, `ItemUsablePrerequisite`,
  `OnUseTargetPrerequisite` — all checked after enhancements, before `execute()`.
- **execute():** calls `use_item(item_instance=..., user=actor, target=<validated or None>)`.

Telnet: `CmdUse` (`src/commands/evennia_overrides/items.py`), grammar:
`use <item>` / `use <item> on <target>`.

### is_usable Serializer Field
`ItemInstanceReadSerializer` exposes `is_usable` (a `SerializerMethodField`) equal to
`template.is_usable` (true when the template has an `on_use_pool` **or** a disguise kit effect;
appearance effects alone are not read by it).
Clients gate the **Use** button on this field; they do not need to inspect the template directly.

---

## Cosmetic Appearance Effects (#1126)

An `ItemTemplate` can declare **cosmetic appearance edits** via the
`ItemTemplateAppearanceEffect` sidecar model — a per-template detail row linking a
`FormTrait` to a target `FormTraitOption`. When a character uses the item via `use_item`,
the service calls `change_appearance` for each declared effect, editing the character's
real form in-place (hair dye changes hair color; the natural baseline is preserved; an
`AppearanceChangeLog` row records the edit).

**The item IS the gate.** The player never asks "is this trait editable?" — they ask
"do I have a thing that can change it?" The item's declared scope is the limit.

### ItemTemplateAppearanceEffect

| Field | Purpose |
|-------|---------|
| `item_template` | FK to `ItemTemplate` (CASCADE; `related_name="appearance_effects"`) |
| `trait` | FK to `forms.FormTrait` (PROTECT) — the appearance trait to change |
| `target_option` | FK to `forms.FormTraitOption` (PROTECT) — the value to set it to |

- One effect per `(template, trait)` — a "Hair Dye: Black" has one row; a "Makeup Kit" has
  multiple rows, each for a different trait.
- `clean()` validates the target option belongs to the trait **and** the trait has
  `is_cosmetic=True` — preventing misconfigured items from editing fixed traits (height,
  species markers) via the cosmetic path.
- `FormTrait.is_cosmetic` is retained as a server-side validation guard, not the
  player-facing gate.

### use_item Integration

After existing consequence/charge dispatch, `use_item` calls
`_apply_appearance_effects(template, user)` which:
1. Queries `template.appearance_effects` (with `trait` + `target_option` prefetched).
2. Resolves the user's active persona via `active_persona_for_sheet`.
3. Calls `change_appearance` for each effect, passing the template name as `note`.
4. Returns a list of `(FormTrait, FormTraitOption)` pairs that were changed.

**Key behaviors:**
- Appearance effects apply **after** consequences and charge consumption. If the item is
  consumed/destroyed, the appearance change still applies.
- Appearance effects are **always applied** regardless of check outcome.
- A cosmetic item with no `on_use_pool` skips consequence dispatch but still applies
  appearance effects (`ItemUsablePrerequisite` reads `appearance_effects` beside `is_usable`).
- `NonCosmeticTraitError` is caught silently (defense-in-depth; `clean()` should prevent it).
- `UseItemResult.appearance_changes` carries the changed pairs; `UseItemAction` surfaces
  the count in its result data.

### Makeover consent ask (#4187)

Restyling **another player's character** reads the target's makeover consent before any
charge (`makeover_outcome(user, target)` in `services/usage.py`, over
`world.consent.services.consent_outcome`): `REFUSE` is `MakeoverNotPermitted` as before;
`ALLOW` restyles at once; `ASK` (the seeded default of the `makeover` category) raises
`MakeoverRequiresConsent` unless `use_item(..., consent=<accepted MakeoverConsentRequest>)`
carries the target's grant. NPC targets and self-use never reach the check. A missing
`makeover` category refuses (the row is the setting; see `docs/systems/consent.md`).

`UseItemAction` catches `MakeoverRequiresConsent`, records the ask with
`offer_makeover(...)` (`services/makeover_requests.py`) and answers "You offer to restyle
Tehom's hair (crimson) with a silver styling kit." Nothing is spent. The target answers:

- web: `GET /api/items/makeover-requests/` (their pending asks, after the lazy lapse check)
  and `POST .../{id}/respond/` `{decision: grant|decline, remember: always|never|null}`
  (`makeover_views.py`), surfaced by the site-wide `MakeoverAskNotifier` toast
  (`frontend/src/inventory/components/`);
- telnet: `accept makeover` / `decline makeover` through the offer registry
  (`offer_handlers.MakeoverOfferHandler`, registered in `apps.ready`).

`respond_to_makeover_request(request, *, accept, remember)` grants by marking the row accepted
and re-running the stylist's `UseItemAction` with it as `makeover_consent` (reach, charges,
style knowledge and the technique preflight are all re-checked; the usual messages fire);
declines by spending nothing and telling the stylist "declined"; `remember` writes the target's
whitelist (`MakeoverRemember.ALWAYS`) or blacklist (`NEVER`) for the makeover category in the
same motion. The row names the face the stylist asked under (#5403, ADR-5403-E), a mask included:
the whitelist admits that face alone, and the blacklist also refuses the player behind it.
The respond
serializer rejects `always` with a decline and `never` with a grant. There is no timer: `expire_if_lapsed` marks a pending ask expired when the
stylist is no longer in the target's room, run whenever asks are listed or answered, and a
grant whose use fails (kit gone or spent, reach lost) expires the row and raises
`MakeoverRequestLapsed`. One pending ask per stylist/target pair
(`one_pending_makeover_ask_per_pair`); a second offer is `MakeoverAlreadyAsked`.

### Admin Authoring

`ItemTemplateAppearanceEffectInline` (TabularInline) on the all-kinds `ItemTemplateAdmin`,
alongside `TemplateInteractionInline` (neither is on the family pages; see "Authoring pages"). Fields: `trait` (autocomplete), `target_option` (autocomplete).

### Seed Data

`seed_cosmetic_items()` in `world/seeds/game_content/items.py` seeds starter hair dye
templates (consumable, 1 charge each) with appearance effects. Called from
`seed_items_dev()`; idempotent. Requires `FormTrait` rows from the forms dev seed.

---

## Disguise Kit Effects (#2249)

An `ItemTemplate` can declare **disguise overlay effects** via the
`DisguiseKitEffect` sidecar model — a per-template detail row that, on use,
applies a pierceable fake overlay over the character's real form via
`apply_disguise`. Unlike `ItemTemplateAppearanceEffect` (which edits the real
form in-place via `change_appearance`), a disguise kit paints a fake overlay
that preserves the real form beneath — the pierce contest (perception vs.
disguise / dispel) is the senior dev's domain.

A kit's `QualityTier.stat_multiplier` (resolved at craft time via
`resolve_capped_tier`) feeds an additive bonus into `identification_difficulty`'s
baseline — a better-crafted kit is harder to see through. Narratively-applied
disguises (no kit instance) are unaffected (baseline unchanged).

### DisguiseKitEffect

| Field | Purpose |
|-------|---------|
| `item_template` | FK to `ItemTemplate` (CASCADE; `related_name="disguise_kit_effects"`) |
| `disguise_kind` | `DisguiseKind` choice (MUNDANE/MAGICAL) — how the overlay is pierced |
| `concealment_level` | `ConcealmentLevel` choice (NONE/DESCRIPTOR/FULL) — what an unpierced viewer sees |

### use_item Integration

After existing consequence/charge dispatch and appearance effects, `use_item`
calls `_apply_disguise_kit_effects(template, user, kit_instance)` which:
1. Queries `template.disguise_kit_effects`.
2. Finds or creates a DISGUISE `CharacterForm` for the user.
3. Calls `apply_disguise` for each effect. The form carries the `kit_instance`
   (`CharacterForm.kit_instance`, #5403), so the kit's `QualityTier` feeds the kit-quality
   bonus whenever that form is the active overlay.

`UseItemResult.wears_kit_disguise` (also on the use endpoint's response and the `use_item`
action's `data`) says the use put a disguise on; the web opens the kit editor from it (#5403).
`use_item` also sends the room its list then, after the use commits, so the others read the
disguise without a reload.

### Kit-Quality Bonus in Identification

`identification_difficulty` (`world/forms/services/identification.py`) reads
`CharacterFormState.active_fake_overlay.kit_instance.quality_tier.stat_multiplier` and adds
an additive bonus to the baseline: `int(stat_multiplier * 10) - 10`. A
stat_multiplier of 1.0 (Common) adds 0; 1.5 (Fine) adds 5; 2.0 (Masterwork)
adds 10. PLACEHOLDER scale — revisit during playtest tuning.

### Admin Authoring

`DisguiseKitEffectInline` (TabularInline) on the all-kinds `ItemTemplateAdmin`, alongside
`ItemTemplateAppearanceEffectInline`.

---

## Carried load (#2862)

`world/items/services/encumbrance.py` is where `ItemTemplate.weight` is read.

- Loose inventory counts, and so does a carried body. Worn items weigh nothing.
- At or under capacity (a base plus strength) moving costs nothing.
- Over capacity, each room moved costs physical fatigue, and the player is told.
- Past twice capacity and physically exhausted, movement is refused with the reason. Dropping
  something always works.
- `inventory` shows a line with the load and capacity while over capacity, and nothing otherwise.

## Consumables and cooking (#2852, ADR-0184)

A food or drink is pure content: a consumable template with an on-use pool. Three consequence
effect types carry it. `RESTORE_FATIGUE` calls `fatigue.services.recover_fatigue`.
`RESTORE_ANIMA` restores up to the maximum and is consumption, never regeneration.
`INTOXICATE` calls `imbibe` (see [conditions.md](conditions.md)).
`seed_consumable_catalog` (`world/seeds/game_content/items.py`) seeds sample rows. The Cooking
check and the quality and accent ladders are seeded, and the recipes themselves are content (see
"Production data path").

## Event catering and grandeur (#2869, #2357)

Both add to an event host's standing when the event completes (`world/events/services.py`).
Neither mints Legend (#3463). Each calls `apply_grand_display` for the primary host's house once
its score passes a minimum.

**Catering** tags containers, not dishes (ADR-0186). `designate_catering_container` (telnet
`event cater <container>`) flags a vessel for a scheduled or active event. From then on a
consumable put into it through the ordinary put-in path is tagged (`tag_catered_provision`).
Nothing is consumed. The tag is permanent and counted once per event and item, so moving food in
and out cannot raise the score. Both vessels and provisions show their catering history on
examine.

**Grandeur** is coin spent on the event (`contribute_grandeur`, `ContributeGrandeurAction`,
telnet `event grandeur`, `GrandeurPanel` on the event page), tagged venue, entertainment, favors
or decor. Food belongs to catering. The money leaves the economy. The score grows with the
square root of the total and is capped. A cancelled event refunds nothing. Spending from an org
treasury is checked in the action, not in the service.

## Authoring pages (#5041)

Item templates are authored on six admin pages. Five are family pages, one per proxy
model, and each shows only its own fields and offers only its own gear archetypes
(no preselected default):

| Page | Gear archetypes | Fields beyond name, description, active, physical, credit | Inlines |
|---|---|---|---|
| Weapon templates (`WeaponTemplate`) | one- and two-handed melee, ranged, thrown, lance, unarmed | weapon class (also edited in the list), base weapon damage, weapon damage type, can also be thrown | slots, check modifiers, default properties |
| Armor templates (`ArmorTemplate`) | light, medium, heavy armor, robe | base armor soak, also protects against, toughness size (also edited in the list) | slots, garment mitigations, check modifiers, default properties |
| Shield templates (`ShieldTemplate`) | always Shield (no picker; `ShieldTemplate.save` sets it on create) | soak, also protects against, weapon class, bash damage, damage type | same as armor |
| Clothing and jewelry templates (`WornTemplate`) | clothing, jewelry | supports open close | same as armor |
| Crafting materials (`MaterialTemplate`, #6200) | Other, with a material category, and not a gem | category (required), grade, can adorn, stacking | none |
| Item templates (`ItemTemplateAdmin`, all kinds) | every kind | every field it has always shown, and the material category and grade (a gem's grade is set here) | all seven |

The adornment limit is on the first four pages, in the form and in the list. The crafting
materials list edits every column but the name. The list of all kinds edits nothing: it shows
name, gear archetype, value and active.

Each of the first four also carries a collapsed "Resonance tie" group (tied resonance,
resonance tier, requires attunement), since any held or worn piece can be a touchstone.
Containers, consumables, gems and anything else of kind Other stay on the all-kinds
page, which is also where a template moves between families. A template with no material
category moves to the crafting materials page when staff give it one there. The category also
makes the item fit every recipe that asks for it. Every inline on every page
opens with no rows (`extra = 0`). Family pages use `ItemTemplate`'s permissions, so no new
grants are needed. The shared pieces live in `world/items/template_admin_parts.py`
(`ItemTemplateAdminBase`, `ItemTemplateFamilyAdminBase`, the inline classes), so no admin
module imports another. `core.app_domains.credited_content_models()` leaves every proxy model (the `Skill` proxy of `Trait` too)
out (the authoring workbench lists each template once); the credit column and the
workbench link reach the family pages through `_meta.concrete_model`.

## Integration with Capability/Challenge System

Items interact with the capability/action pipeline in two distinct ways:

### Self-Targeted Items (InteractionType)
Eating food, drinking potions, reading scrolls. The target is the user, the intent is
obvious. These are complete actions handled by `InteractionType` + flavor text + service
functions. They don't need the capability pipeline.

### Capability-Granting Items (Capability Pipeline)
Torches, crowbars, grappling hooks, fire wands. These don't have a standalone "use"
action — "use fire wand" is meaningless without context. Instead, these items are capability
sources through `ItemCapabilityGrant` (above). A torch grants Fire. When a character carrying
one is near a flammable challenge or a pool of oil, the approach appears as an available
action because the torch is a capability source matching an Application.

**"Use" InteractionType should NOT exist for capability-granting items.** Those items
express their usefulness through the capabilities they grant, not through a generic
"use" action.

### Properties on Items
Items can have Properties via `ObjectProperty` (attached to the item's `game_object`
ObjectDB FK). A metallic sword is `metallic`, a holy relic is `blessed`. This makes
items both capability sources AND potential targets for challenges (a rust spell targets
`metallic` items).

**Template-authored defaults (#2503).** `ItemTemplateProperty` declares the Properties
(and magnitudes) every instance of a template starts with (e.g. a torch template
declares `flammable=1`). `world.items.services.materialize.apply_template_properties`
copies a template's `default_properties` onto an instance's `game_object` as
`ObjectProperty` rows via `update_or_create` (idempotent — re-materializing never
duplicates). It runs from the shared internal chokepoint where an `ItemInstance` gains a
physical `ObjectDB` (`materialize._create_item_object_db`), reached through either of two
public entry points: `materialize_item_game_object` (holder-inventory placement) or
`materialize_item_game_object_in_room` (direct room placement, no holder). A row-only
`ItemInstance` (a building permit, a stone still in a mine) has no `game_object`, so it
carries no template-default `ObjectProperty` rows either; per-instance overrides still layer on top via `ObjectProperty.objects.update_or_create`
directly.

**One function creates an item for a character, and one hands an item over (#5757).**
`materialize.create_item_for_character(template, sheet, **fields)` makes the row and its
game object together and sets `charges` from the template's `max_charges`; stall stock,
crafting, salvage, grants and rewards, Primum, coins and evidence come from it. A natural
weapon makes its row and its object itself. Three more callers of `ItemInstance.objects.create` stay outside: a building permit (read and
used from its own list), a stone in a mine (nobody holds it) and a GM's stage prop (it
belongs to the room). `holding.hand_item_over(item, to_sheet, *, event)` moves an item to
another character: the object moves, the item leaves its container and the body that wore it,
both inventories are read afresh and `set_item_holder` records the holder. A gift, a trade,
a ware sale, a theft, a granted boon, an inheritance, a reclaimed item, a pried gem, a stone
from a house's collection and an item out of an org vault or a letter use it (#5775). An item
the receiver already carries stays where it is, and only the record changes. An estate leaves
an item that will not move with the deceased and settles the rest.
`holding.leave_contents(bag, place, *, stays)` then takes out what does not go along with a bag
that was sold, traded, inherited or reclaimed, and `holding.can_hand_over(item, giver, receiver)` says
whether the giver still holds an item and may give it. `usage.unequip_everywhere(item)` is the
one way to take an item off whoever wears it.

**Taking a stolen item back (#5775).** `reclamation._return_item` moves the item to the
claimant and ends the room decoration it was, if any. What its holder keeps in a reclaimed bag
stays with that holder. An item in an org vault or in a letter is refused and the claim stays
open. A claim is settled, and takes nothing, once the ledger shows that the item came back to
the claimant after the theft, or that the claimant passed it on. The second covers an item taken
out of a house vault, which writes no row. The owner may have sold it since.

**An item's name lives in two places (#4338).** `_create_item_object_db` sets the game
object's key from `ItemInstance.display_name` once, and `look` and the room listing read the
key while the inventory and the web read `display_name`. Every later rename goes through
`materialize.set_item_name` (writes `custom_name`, then syncs the key) or, for a writer
that saves `custom_name` itself, `materialize.sync_item_object_key`. Callers: staff `@name`,
the market's `finish_ware` and `ItemInstanceAdmin.save_model` (a staff edit of the name or
the template).

**GM stage-prop improv (#2503).** `world.items.services.staging.stage_prop(item_template,
room)` is the GM's "are there torches in here?" verb — it creates a fresh, holder-less
`ItemInstance` of a curated template and materializes it straight into `room` via
`materialize_item_game_object_in_room`, so the conjured prop carries the same
template-default `ObjectProperty` rows a crafted or looted item of that template would
(picked up automatically by the bare-object `get_available_actions` scan, no bespoke
wiring). The companion `world.mechanics.services.stage_property(target, property, value=1)`
lets a GM tag an *existing* object with a curated `Property` directly (mirrors
`actions.effects.effect_handlers._add_property`'s upsert convention). Both are exposed as
REGISTRY actions (`StagePropAction`/`StagePropertyAction`,
`actions/definitions/gm_props.py`, keys `stage_prop`/`stage_property`), gated to the
GM of the room's active scene or staff (`IsSceneGMPrerequisite`, as the trap verbs are; never
a scene owner, since every player present at a scene's start is a co-owner, #5034), resolving the template/property by exact
pk-or-name (curated gate — no freeform creation); shared by telnet `CmdStage` (`stage
prop <template>` / `stage property <property> [=<target>]`,
`commands/gm_props.py`) and — since #3431, which closed the gap a 2026-08-28 audit
found (these actions carry no `ActionTemplate`, so despite being reachable over the
generic REST dispatch endpoint since #3070, nothing in the browser actually called
them) — `GMAdjudicationPanel`'s Stage tab (`frontend/src/scenes/components/`).

---

## Integration with Magic / Threads (Spec A)

- **Facets on an item** - `ItemTemplate.facet_capacity` limits the facets a crafter may
  attach. `ItemTemplate.inherent_facets` are facets every instance of the archetype carries.
  `ItemInstance.save` stamps them on creation (`stamp_inherent_facets`, marked
  `ItemFacet.is_inherent`, at the lowest quality tier), and they do not count against the
  capacity. Facet and style attachments each have their own quality tier.
- **Equipped items** - `character.equipped_items` (`CharacterEquipmentHandler`) is the cached
  read of worn items and their facets; writers call its `invalidate()`.
- **Items as thread anchors** — The `Thread` model in `world.magic` supports an `ITEM`
  anchor kind (`thread.item` FK → `ItemInstance`). Thread-bearing items accrue
  resonance and level independently of their wielder.
- **Ritual components** — `RitualComponentRequirement` takes exactly one of three modes:
  an FK to `ItemTemplate` with an optional `QualityTier` (template-mode), a
  `magic.ResonanceTier` floor (touchstone-mode, see below), or `matches_target_resonance`
  (target-resonance mode, #4733: an item tied to the resonance being converted toward, an
  item with a motif facet tied to it, or an item meaning at least `min_item_meaning` to the
  performer), declaring what the ritual consumes on cast.

See `docs/systems/magic.md` for the full thread and ritual model lineup.

### Touchstones + reagents (#707 — ADR-0087)

`ItemTemplate.tied_resonance` + `ItemTemplate.resonance_tier` mark a template as a
**touchstone**: a resonance-tied item archetype (e.g. a Tier-1 Praedari paw) a character
personally attunes to. Resonance potency (`ResonanceTier`, in `world.magic`) is an axis
independent of `items.QualityTier` — a Tier-1 touchstone can be Masterwork-crafted; a
Tier-3 one can be Common-quality.

Attunement is two-stage: `attune_touchstone()` (`world.magic.services.touchstones`, the
seeded "Rite of Attunement" `Ritual`) binds an `ItemInstance` to a character
(`attuned_to_character_sheet` + `attuned_at`) without consuming it — the item keeps
existing as a physical, carryable object. The *target* ritual (e.g. Ritual of
Sanctification) is what actually consumes it later, via the same
`resolve_and_consume_ritual_components()` requirement-consumption plumbing used for
ordinary reagents. See `docs/systems/magic.md` ("Touchstones + reagents") for the full
attunement/consumption flow and ADR-0087 for the `RitualComponentRequirement`
touchstone-mode design.

**Generic reagents** (candle, salt, incense) are ordinary `ItemTemplate`s with no
`tied_resonance` — consumed exactly like any other template-mode ritual/crafting
component; no attunement step.

### Enchantment authoring: check modifiers, template Properties, `requires_attunement` (#3430)

`ItemCheckModifier` (template-level flat check-type bonus, e.g. "+5 Stealth while
equipped") and `ItemTemplateProperty` (template-authored default `Property` grants,
materialized onto every instance) are authored inline on `ItemTemplateAdmin` and every
family page (`ItemCheckModifierInline` / `ItemTemplatePropertyInline`,
`src/world/items/template_admin_parts.py`) —
staff no longer need a shell to give a template its mechanics.

`ItemTemplate.requires_attunement` (`BooleanField`, default `False`) gates whether a
flagged template's mechanics are live for a given holder:

- **Writers unchanged.** Only the touchstone ritual (`attune_touchstone()`, resonance-tied
  items — see above) and staff admin edits on `ItemInstance.attuned_to_character_sheet`
  set attunement; this PR adds no new writer, deliberately (a GM-facing "attune" lever for
  generic artifacts is a later pass).
- **Check pipeline.** `collect_check_modifiers`'s EQUIPMENT block
  (`world.checks.services`) only emits a flagged template's `ItemCheckModifier`
  contribution when the SAME joined `ItemInstance` is both equipped by and attuned to the
  checking character — an unattuned holder gets nothing from that template.
- **On-use.** `use_item` (`world.items.services.usage`) refuses dispatch on a flagged
  template with `ItemNotAttuned` ("The item does not answer to you.") when the acting
  character (resolved from the `user` ObjectDB via `character_sheet`) doesn't match the
  locked instance's `attuned_to_character_sheet`.
- **Level and size (#4628, ADR-4628-A).** `ItemCheckModifier.modifier_size` (Minor to
  Exceptional; Paramount refused by `clean()`, vow-only) puts the row on the check lane's
  value table: it counts at the `QualityTier.modifier_level` of the best worn instance of
  its template that lets it count (equipped, and attuned when flagged; a carried spare
  never raises it), and the flat `modifier_value` supplies only the sign. A blank size, an
  instance with no tier, or a tier with no level keeps the flat value. Every worn item
  contribution tapers with the EQUIPMENT pile (`ModifierTaper` rows, #4594). Crafted
  recipe and accent modifiers stay flat (they target a generic `ModifierTarget` read by
  every lane) but are one contribution per worn piece, so they taper as a pile.
- **Stacking.** With multiple equipped instances of the same flagged template, the
  modifier applies once iff at least one is attuned to the holder — attunement never
  multiplies a bonus (two rings, one attuned, is the same as one ring attuned).
- Ordinary items (`requires_attunement=False`, the default) are untouched by any of this.
- `requires_attunement` is staff/admin-only — it is not exposed on any player-facing
  serializer.

### Narrative acquisition (#707)

A story-earned item (a touchstone, a reagent) is acquired through the story, not bought. Three
channels create it directly: a GM grant, a mission reward and a won stake's ITEM line. The
market ([market.md](market.md)) sells authored stock.

- **GM grant** — `grant_touchstone_item_to_character(*, character_sheet, template,
  granted_by=None)` (`world.items.services.narrative_grants`) creates one `ItemInstance`
  of a given `ItemTemplate`, held by the recipient's `CharacterSheet`. `granted_by` is
  audit-only (not surfaced to the recipient, mirroring `award_kudos`'s
  don't-leak-the-staff-hand precedent). Reached through `GrantItemAction`
  (`actions/definitions/items.py`, registry key `grant_item`, gated on
  `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`, staff bypass preserved, #2117)
  via telnet `CmdGrantItem` (`grant_item <character>=<item template name>`,
  `src/commands/grant_item.py`) and, since #3431, `GMAdjudicationPanel`'s Grant Item
  tab — a participant picker (sending the picked persona's display name as
  `target_name`, since this action resolves its target by name, not pk) + a
  searchable `ItemTemplateViewSet`-backed template select. The action tells the recipient
  "You have a new item: <name>." through `send_narrative_message`, never who gave it, so a
  character nobody is playing is told at the next login. The line carries the frame tag
  `inventory_changed`, and the web client reads the inventory again on it.
- **Mission reward** — `DeedRewardSink.ITEM` (`world.missions.constants`) on a
  `MissionDeedRewardLine` dispatches `IMMEDIATE` (not queued/cron): `_route_line`
  (`world.missions.services.rewards`) calls `grant_touchstone_item_to_character` directly
  when `kind=IMMEDIATE, sink=ITEM`, granting `line.item_template` to the recipient's sheet.
  `MissionDeedRewardLine.item_template` is required iff `sink=ITEM` (model `clean()`).

---

## Gems and bulk materials

Gem types are ordinary `ItemTemplate` rows with a `GemDetails` sidecar (`quality_level` 1 to 15),
so they can be required and consumed like any material. A gem item carries `GemInstanceDetails`:
a size, purity and cut `GemGrade`. Worth is template value times the three grade multipliers
(`compute_gem_worth`), which `appraise` reads.

- **Cutting** (`cut_gem`, `CutGemAction`, telnet `craft cut item=<id>`) rolls the `GEM_CUT`
  recipe's check and spends its action points first. A success moves the cut up the grade ladder
  by the success level. A botch shatters the stone.
- **Adorning** (`adorn_item`) puts a gem into a piece, up to `adornment_capacity`, and adds its
  worth (`appraise`) to the piece's `lore_value`. Staff tick `can_adorn` on the template of any
  other material that may adorn, such as lace, bone or a feather (#6189). There is no rule on
  which material suits which piece. `ItemInstance.can_adorn` answers for one item, and is false
  for a stack, so recycling and harvesting hand out such a material one by one. `pry_adornment` takes an adornment out: it leaves the
  piece whatever the roll, and a botch destroys it. `adorned_materials` is the read for magic.
  A player sets a gem they hold into a piece they hold (`set_held_gem`, `SetGemAction`, #6158):
  `POST /api/items/inventory/<id>/set-gem/` with `gem`, or telnet
  `craft set <gem> into <item>`. There is no roll. The item row's `can_adorn`
  and `gem_room` tell the page when to offer it. `adornment_capacity` is 0 on a template until
  staff raise it, in the list of its family's page or on the template's page. No player can pry an adornment
  out yet, and recycling a piece loses what adorns it.

Bulk material from holdings is never made into items. It is a value per `MaterialCategory`: a character's
`MaterialBucket` or an org's `OrgMaterialStock`.

- `credit_materials` and `spend_materials` (`gems/buckets.py`) are the bucket's writers, both
  under a row lock. A requirement with `required_value` is paid from the bucket, and a named
  stone is never taken automatically.
- A character sells bucket value with `sell_materials` (`SellMaterialsAction`) at
  `MATERIAL_SALE_RATE_PCT`, with no stall or NPC (ADR-0234). A sale that would pay nothing is
  refused before the bucket is touched.
- An org's stock is shared out and sold by the collection dispatch, and a steward can grant it:
  see [currency.md](currency.md).

### Holding production and collection (#2540)

The weekly economy calls `accrue_holding_materials` (`materials_production.py`) for every
`DomainHolding` with a `HoldingMaterialSource`. A dormant payee accrues nothing.

- A bulk source yields quality times `BULK_YIELD_PER_QUALITY`.
- A gem mine calls `roll_gem_haul` (`gems/mining.py`): a common value, plus rarely one to four
  uncut stones. A gem type of a higher level is
  always rarer than one of a lower level, and so is a better size or purity (`rung_weights`).
  Mine quality raises the chance of a find and makes the better results less rare. Size and purity of a found stone
  are floored above the lowest grade; its type is not.

Everything waits uncollected on the holding's income stream (`StreamMaterialPool`, and
`PendingRareFind` for stones), and a holding with no stream accrues nothing. Only the active
collection of coin gathers it (`collect_org_materials`), under the same outcome band, graft and
catastrophe. Net common value goes to the org's stock. Surviving stones go into the collector's
hands, each with a `VaultTransit` row that owes it to the [org vault](currency.md#org-vault).

## Crafting Framework (Spec D PR2 / #1031)

Generic check-driven crafting engine living in `src/world/items/crafting/`. The old
`FacetCraftingConfig` singleton was replaced by this data-driven system. New kinds
(alchemy, wand-crafting, etc.) plug in by authoring a recipe row + registering a thin
handler — no schema change required.

### Constants (`crafting/constants.py`)

| Name | Type | Values |
|------|------|--------|
| `CraftingRecipeKind` | TextChoices | `FACET_ATTACH`, `STYLE_ATTACH`, `ITEM_CREATE`, `GEM_CUT` (corrected 2026-08-01) |
| `CostConsumption` | TextChoices | `NONE`, `PARTIAL`, `FULL` |
| `PARTIAL_FRACTION` | float | `0.5` (fraction of AP/Anima consumed on PARTIAL outcomes) |
| `BASE_MAX_QUALITY_RUNG` / `BASE_MAX_ACCENT_LEVEL` | int | `9` / `4` — thread-capped ceilings (#2878): +1 rung per Thread on the recipe's skill; divine+ is Gifted-only |
| `ACCENT_CHECK_PENALTY` / `ACCENT_SCORE_PER_LEVEL` | int | `10` / `15` — each Accent subtracts 10 tenths, one rank at the crafter's own level (#6099), from every roll, stacking (#2886: accents are master-tier statements; skill-toward-100 levels matter); accent-check score ÷ divisor = realized rung (PLACEHOLDER) |
| `ACCENT_CRAFT_COST_BASE` / `REFINEMENT_PACE_MULTIPLIER` | int | `2` / `4` — AP/anima ×2 per accent at the forge; refinement thresholds steepened to weeks-per-rung (PLACEHOLDER) |
| `QUALITY_LUCK_OFFSET` / `QUALITY_LUCK_DIVISOR` / `THREAD_CRAFT_CHECK_BONUS` | int | `45` / `5` / `2` — the craft's own d100 spreads the score ≈ −9…+11; each woven thread adds 2 tenths of a rank at the thread's own level (10 stored thread levels make one, never below 1) to craft and accent rolls (#2886) |
| `REFINEMENT_VALUE_PER_PROGRESS` / `REFINEMENT_TIME_LIMIT_DAYS` | int | `100` / `365` — refinement threshold = item value × target rung ÷ 100 progress (PLACEHOLDER) |
| `CRAFTING_FAME_ACCENT_WEIGHT` | float | `0.2` — per-accent-rung multiplier on first-making fame (PLACEHOLDER) |

### Models (`crafting/models.py` — registered under the `items` app)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CraftingRecipe` | Top-level recipe; unique per `kind` and `output_item_template` | `name`, `kind`, `check_type` (FK; null = disabled), `base_difficulty`, `success_level_step`, `min_success_level`, `skill_trait` (FK to Trait, nullable), `action_point_cost`, `anima_cost`, `default_cost_consumption` |
| `CraftingMaterialRequirement` | Ingredient rows for a recipe | `recipe` (FK), `item_template` (FK) or `material_category` (FK), `quantity`, `min_quality_tier` (FK, nullable), `required_value` (bulk mode), `is_optional` (#5125) |
| `CraftingSkillCap` | Maps a skill-rank band to a quality ceiling | `recipe` (FK), `min_skill_value`, `max_quality_tier` (FK); unique on (recipe, min_skill_value) |
| `CraftingRecipeConsequence` | Weighted consequence pool entry per recipe | `recipe` (FK), `consequence` (FK), `weight_override` (nullable), `cost_consumption`; unique on (recipe, consequence) |

`CraftingSkillCap.for_skill(recipe, skill_value)` returns the `max_quality_tier` for
the highest band at or below the crafter's skill rank (or `None` when no rows exist /
skill is below every band).

### Production data path (#3006)

All four recipe-family models — `CraftingRecipe` (key: `name`), `CraftingSkillCap`
(key: `recipe` + `min_skill_value`), `CraftingMaterialRequirement` (key: `recipe` +
whichever of `item_template`/`material_category` the row's XOR branch populates —
its own `UniqueConstraint` pair, added by this change), and `CraftingRecipeConsequence`
(key: `recipe` + `consequence`) — carry `NaturalKeyMixin`/`NaturalKeyConfig` and are
registered in `core_management.content_export.CONTENT_MODELS` (Task 1). The lore repo
can now author or override any recipe, its skill caps, material requirements, and
consequence rows via the normal `load_world_content()` fixture pipeline, the same as
any other content model; an authored row wins over a seeded default through the
upsert. `MaterialCategory` also gained a natural key (`name`) so
`CraftingMaterialRequirement`'s category branch resolves portably instead of falling
back to a raw pk.

`CraftingRecipe`'s `UniqueConstraint(kind, output_item_template)` sets
`nulls_distinct=False` (Postgres-only — the constraint drops entirely on SQLite,
which doesn't support the option) so the null-`output_item_template` attach/cut
kinds are actually capped at one row per kind.

The three kind-keyed recipes that hard-error without a row (`FACET_ATTACH`,
`STYLE_ATTACH`, `GEM_CUT` — `_resolve_recipe_for_run`/`_resolve_recipe_for_quote`
raise `CraftingNotConfigured` on `DoesNotExist`) get a seeded default from
`CONFIG_PREREQUISITES["crafting"]` (`world.seeds.config_prerequisites._crafting_rows`,
Task 2) — it runs **before** the content load (ADR-0171), so a fresh deploy is never
`CraftingNotConfigured` even with zero lore fixtures. All three resolve against one
shared "Enchanting" `CheckType` (matching the name the test-only
`wire_enchanting_crafting` factory chain uses); the facet reagent default
(`ensure_facet_attach_reagent_requirement`, previously orphaned since #707) is wired
into the same prerequisite so `FACET_ATTACH` ships with a real material cost. The
seeded rows carry no `CheckTypeTrait` composition — that's content, authored
lore-side — so checks resolve but roll flat until the trait weights land.

The four example `ITEM_CREATE` recipes that used to be hardcoded in
`world.seeds.provisioning_checks` (Hearty Stew, Honeyed Wine, Dream Dust, Haze) —
plus their ingredient `ItemTemplate`s and skill-cap ladders — moved to the lore
repo (Task 4): `ITEM_CREATE` raises nothing when no recipe exists (an empty recipe
list, not a config exception), so per the seeder-vs-fixture dividing line
(#2882/#3006) it belongs in content, not a seeded default.
`provisioning_checks.seed_provisioning_content()` now only ensures the Cooking
check spine (skill + CheckType + Brewing specialization) and the QualityTier/
AccentLevel ladders those recipes roll against.

### FACET_ATTACH reagent content (#707)

`world.items.seeds_facet_reagents.ensure_facet_attach_reagent_requirement(recipe)`
get-or-creates a generic reagent `ItemTemplate` ("Enchanter's Binding Thread") and a
`CraftingMaterialRequirement` row (quantity 1) on the given FACET_ATTACH `CraftingRecipe`.
This is content-only — `run_crafting_recipe()` already stages and consumes
`CraftingMaterialRequirement` rows generically for every `CraftingRecipeKind`
(`stage_and_assert_affordable` / `consume_cost` in `crafting/cost.py`), so no
service-layer change was needed to make facet attachment (both plain-item facets and
fashion-item facet attachment share the one FACET_ATTACH recipe) cost a real material.
Per ADR-0087's rejected-alternative note, FACET_ATTACH reagents stay exact-template
matching (no touchstone-mode) — attaching a facet to someone else's garment isn't a
personal-resonance act. Proven end-to-end by
`world/items/tests/test_facet_attach_material_e2e.py`; the seed helper is now wired
into a production path — `CONFIG_PREREQUISITES["crafting"]` calls it against the
seeded FACET_ATTACH default row (#3006 Task 2, see "Production data path" above) —
rather than the test-only call site this note originally described.

### Crafting with Primum (#5125) [BUILT & WIRED]

A recipe row with `is_optional` is an ingredient the crafter brings by choice. The craft,
the facet and the style endpoints and actions take `optional_requirements` (a list of
requirement pks); `run_crafting_recipe(optional_requirement_ids=...)` forwards it to
`stage_and_assert_affordable`, which stages and consumes an optional row only when its pk is
named, and ignores an unnamed one (it never holds affordability back). When a staged item is a
Primum item (its template's `primum_substance` is set), `primum_items.stamp_primum_substances`
writes an `ItemSubstance` on the made item, or on the item a facet or style is worked into: the
step is the highest `PrimumStep` whose `item_quality` is the quality of a Primum item used,
and a missing or unmapped quality counts as the lowest step. A craft whose consumption policy is
`NONE` stamps nothing. `ItemInstanceReadSerializer.carries` lists the substance names, public to
everyone. A worn or held item adds to a cast only for a caster whose gift works that substance
(`item_substance_rows`). `build_crafting_quote` quotes template, category and bulk-value rows
(`requirement_id`, `material_category_id`, `item_template_id`, `name`, `quantity_required`,
`have`, `is_optional`, `min_quality_name`: the requirement's `min_quality_tier` name, "" for
any), and names the recipe's check (`check_name`). `max_quality_tier` is what the craft itself
clamps to (`quality.best_reachable_tier`): the lower of the skill cap and the thread ceiling.
A required Primum row with a
`min_quality_tier` counts only Primum of that quality or better (`meets_quality_tier`; an item
with no quality never counts). `CraftingQuotePanel` draws each material as a row ("Fire Primum ·
1, Common or better", then "have N") and a "Check: <name>" line.

### Handler Registry (`crafting/registry.py`, `crafting/handlers.py`)

`CraftingHandler` is an ABC with two abstract methods:

- `pre_validate(item_instance, target)` — raise a typed exception before a roll is
  wasted (capacity exceeded, duplicate, etc.)
- `apply(crafter_account, item_instance, target, quality_tier) -> row` — create and
  return the attachment row

Both concrete handlers are registered at module-import time:

| Kind | Handler | pre_validate delegates to | apply delegates to |
|------|---------|--------------------------|-------------------|
| `FACET_ATTACH` | `FacetAttachHandler` | `assert_facet_attachable` | `attach_facet_to_item` |
| `STYLE_ATTACH` | `StyleAttachHandler` | `assert_style_attachable` | `attach_style_to_item` |

`get_handler(kind)` returns the registered handler; `register(kind, handler)` adds one.

### Orchestrator (`crafting/services.py`)

`run_crafting_recipe(*, kind, crafter_account, crafter_character, item_instance, target)`
is the single transactional entry point. Pipeline (all inside one `@transaction.atomic`
block):

1. **Resolve recipe** — by kind (and output template for a making); raise
   `CraftingNotConfigured` if missing or `check_type` is null. A gated pattern the crafter has
   not learned raises `RecipeNotKnown` (see "Recipe knowledge").
2. **Pre-validate** — `handler.pre_validate(item_instance, target)` before any roll;
   a capacity/duplicate error never wastes a crafting attempt.
3. **Stage affordability** — `stage_and_assert_affordable(recipe, crafter_character,
   crafter_character_sheet)` → `StagedCost`; raises `CraftingCostUnaffordable` on
   first shortfall (AP, Anima, or materials checked in order).
4. **Roll** — `perform_check(crafter_character, recipe.check_type, recipe.base_difficulty)`.
5. **Select consequence** — `select_consequence_from_result` over the recipe's
   `consequence_rows` pool using `WeightedConsequence` (weight override when set,
   otherwise consequence default).
6. **Consume cost** — `consume_cost(crafter_character, staged, consumption)` per the
   selected consequence's `cost_consumption` (or `recipe.default_cost_consumption` when
   the tier has no authored consequence row).
7. **Apply consequence effects** — `apply_resolution(pending, ResolutionContext(character))`.
8. **Resolve quality + attach** — when `check_result.success_level >= recipe.min_success_level`,
   call `resolve_capped_tier(recipe, crafter_character, check_result)` → `QualityTier`,
   then `handler.apply(crafter_account, item_instance, target, tier)`.

Returns a `CraftRunResult(attached, outcome, row, quality_tier, consumed, consequence_label)`.

### Cost Layer (`crafting/cost.py`)

`stage_and_assert_affordable(*, recipe, crafter_character, crafter_character_sheet) -> StagedCost`
checks AP (`ActionPointPool`), Anima (`CharacterAnima`), and materials (via
`gather_consumable_pks`) in sequence; raises `CraftingCostUnaffordable` on first
shortfall.

`consume_cost(*, crafter_character, staged, consumption) -> dict` applies
`CostConsumption` semantics:

- `NONE` — nothing deducted.
- `PARTIAL` — `ceil(cost × PARTIAL_FRACTION)` of AP and Anima; **all** materials
  consumed in full.
- `FULL` — all AP, Anima, and materials consumed.

Returns `{"action_points": n, "anima": n, "materials": k}`.

### Recipe knowledge and room requirements (#2242, #2862)

A recipe is open unless `requires_knowledge` is set. A gated one is listed and crafted only
by a character with a `CharacterRecipeKnowledge` row (`world/items/crafting/knowledge.py`):
`grant_recipe_knowledge` gives one, and `teach_recipe` requires the teacher to know it.
Neither has a player-facing caller yet. `CraftingRecipe.required_feature_kind` separately
requires an active room feature of that kind in the crafter's room (illicit refinement
needs the Workshop of Iniquity).

`appraise(instance)` (`services/pricing.py`) is a suggested price shown as
`suggested_value`, never enforced: template value times the quality tier's multiplier (for a
gem, its grades), plus `lore_value`.

### Quality Resolution (`crafting/quality.py`)

`resolve_capped_tier(*, recipe, crafter_character, check_result, material_grade_bonus=0) -> QualityTier`:

1. `compute_quality_score(check_result, step=recipe.success_level_step,
   min_success_level=recipe.min_success_level)` →
   `check_result.total_points + max(0, success_level - min_success_level) * step`,
   **plus `material_grade_bonus`** (#2878, ADR-0192): the quantity-weighted mean
   `material_grade` of the STAGED allocations — the material's head start toward
   one fixed quality landscape (divine silk is a master's good day; divine plain
   cloth a near-impossible legend).
2. Look up crafter's `skill_trait` rank; find the highest `CraftingSkillCap` band ≤ rank.
3. If a cap exists, clamp score to `cap_tier.numeric_max`.
4. **Thread ceiling** (#2878): clamp to the top of the highest quality rung ≤
   `BASE_MAX_QUALITY_RUNG + active TRAIT threads on the recipe's skill`
   (`thread_count_for_skill`). No-op when the ladder has no rows above the
   allowed rung (short test ladders).
5. `QualityTier.for_score(score)` → final tier.

### Accents, refinement, prestige & fame (#2878)

- **Ladders**: the live `QualityTier` seed is the 12-rung Poor→Legendary ladder
  (rung = `sort_order`; 10 divine / 11 transcendent / 12 legendary are
  thread-gated); `AccentLevel` is the separate benefit-only 7-rung adverb
  ladder (slightly→legendarily). Both seeded by the `provisioning` cluster.
- **Accents** (`ItemAccent`: instance × styleable `ModifierTarget` ×
  `AccentLevel`): crafter-chosen at craft time via
  `run_crafting_recipe(accent_targets=…)` — each takes
  `ACCENT_CHECK_PENALTY` tenths of a rank off every roll (and doubles AP/anima per
  accent) and rolls its OWN check after the piece resolves
  (`_resolve_accents`); realized rung is thread-capped. Read by
  `crafted_modifier_value` (adds the rung on top of recipe modifiers; the
  equipment-walk prefetch covers `cached_item_accents`) and by
  `_worn_accent_bonus` (flatters `present_outfit` fashion presentations: a tenth of a rank per rung, at the level of the garment's quality).
  Axes are data: `ModifierTarget.is_styleable` (+ `styleable_adjective` for
  the display grammar). `Style.axis_lean` tags silhouettes for vogue rotation.
- **Examine layer**: `crafted_provenance_line`
  (`items/services/crafted_display.py`) renders "Of divine quality, quite
  menacing and slightly alluring. Crafted by X, designed by Y." — shared by
  the telnet appearance section and the `crafted_provenance` serializer
  field. Credits read ItemInstance's #2066 dual-provenance fields.
- **Refinement** (`crafting/refinement.py`): `ITEM_REFINEMENT` projects on the
  projects accumulator (instant-completion; `ItemRefinementDetails`).
  Deterministic — no per-cycle rolls; threshold = value × target rung ÷ 100;
  the crossing contribution needs a contributor whose thread-capped ceiling
  reaches the goal (`RefinementAwaitsMaster` — the master gate). Wrap applies
  +1 Accent/quality (instance + `CraftedItemRecipe` snapshot together).
- **Prestige**: `recompute_persona_prestige_from_items` prices worn instances
  ((value × quality multiplier + `fine_materials_value`) ÷ `PRESTIGE_VALUE_DIVISOR` +
  accent rungs × `ACCENT_PRESTIGE_WEIGHT` + `legend_value`) on the same equip-event
  recompute. `fine_materials_value` (#6158) is what the piece's materials and adornments are
  worth, raised by the wearer's `gear_percent` / `fine_materials` card lever. Gaining, raising or
  losing such a card re-credits what is worn (`refresh_fine_materials_lever`).
- **What a piece is made of** (#6158): `ItemMaterial` (instance × material template, with a
  quantity) is written when a piece is made (`_record_materials`), from the held materials the
  craft drew on. A Primum is left out, because the piece already carries its substance, and
  bulk bucket value is not a named material. A result that uses nothing up records nothing. Staff add rows by hand on the item's admin page.
  Examine and `crafted_provenance` say "Silk and Velvet Gown." and "Adorned with a Ruby."
  The rows give no stats (ADR-6158).
- **Choosing materials** (#6158): the quote lists the held stacks that count for each
  requirement (`choices`, plainest first). `run_crafting_recipe(material_ids=...)`, `materials`
  on `POST /api/items/crafting/create/` and telnet `craft create ... using=<material>` say which
  to use. Picked stacks are used finest first and never topped up from others. With none
  picked, the plainest that qualify are used. A pick the recipe cannot use is refused (`MaterialNotUsable`).
- **No fame for safe work** (`crafting/reward.py`, #3463): `award_crafting_fame` mints
  nothing, because an ordinary masterwork risks nothing. `_working_was_perilous` always
  returns False. It is the named place for a future crafting-under-stakes surface, and
  `crafting_deed_value` is kept to size such a deed.
- **Generic materials** (`world/seeds/crafting_materials.py`, cluster
  `crafting_materials`): 5 categories + 21 graded ladder templates; named
  canon materials await the curation worksheet (#2878 Phase F).

### Fashion vocabulary: Silhouette + cultural Styles (#2907)

- **`Silhouette`** — the wearable form (the fashion noun): umbrella hierarchy
  (`parent`: boot → thigh-high boot), `WearFamily` grouping, `is_active`.
  `ItemTemplate.silhouette` is the authored default; the crafter may pick a
  same-family silhouette at making (`craft_create_item(silhouette_id=…)` →
  `_resolve_silhouette_choice` validation → `ItemInstance.silhouette`);
  `ItemInstance.effective_silhouette` resolves instance-over-template. The
  crafted examine line renders the form via `silhouette_prose_noun` — "cut"
  for garments, "setting" for jewelry, "silhouette" otherwise.
  `InvalidSilhouetteChoice` covers bad picks. Read shape:
  `SilhouetteReadSerializer` nested on the inventory item payload.
  **`exposes_beneath` (#2985):** whether the cut exposes whatever lies
  beneath it — ONE axis, no skin special-case (the slit gown shows the
  stockings, or the skin and its markings when nothing is underneath; plain
  cuts conceal beneath by default — Apostate's rulings, 2026-08-05).
  Revealing-ness is SHAPE (the silhouette litmus test), so the crafter's cut
  pick decides it per instance. `covered_regions` is the layer walk reduced
  to its bottom: skin covered iff any worn layer there conceals beneath —
  `effective_silhouette.exposes_beneath` OR `ItemTemplate.is_revealing`
  (material sheerness) exposes; either alone. Consumers: marking visibility
  + felt sun exposure. The full top-down walk (which GARMENT layers show,
  the `opened` wear state, show/conceal verbs) is the next slice.
- **Styles are chosen at making too (#2985):** `craft_create_item(styles=[…])`
  → capacity-validated before any roll (`_validate_style_choices`), priced
  into the shared ambition penalty/cost multiplier alongside accents, then
  each rolls its own take-check after the piece resolves
  (`_resolve_styles_at_create` — a weak roll makes the piece without the
  register). STYLE_ATTACH remains the *restyle* path for existing pieces —
  a dress is Lycene from the first stitch, or re-cut later.
- **Audacity** (#2029) - `Style.audacity` (`StyleAudacity`: understated, expressive, bold,
  outrageous; expressive by default) scales how much a style pays. The `AudacityTuning`
  singleton holds the per-tier multipliers. The passive motif-coherence bonus
  (`world/mechanics/services.py`) multiplies each matched worn item by it, and a peer style
  endorsement is scaled by the most daring matching style worn.
- **`Style` re-ruled cultural/historical** — `origin` (PLACEHOLDER text),
  `era` (`StyleEra`: current/ancient — ancient registers live outside all
  starting knowledge and return through investigation), `founder` (persona FK
  for icon-founded styles). Intent adjectives are Accent-redundant and are
  rejected at authoring.
- **Seeds** — cluster `fashion` (`world/seeds/fashion.py`): 47 PLACEHOLDER
  silhouettes with umbrellas + 9 cultural registers (6 current, 3 ancient).

### Modeling economy: cachet + showcase + weekly settlement (#2907)

- **`CachetWallet`** (sheet O2O) — cachet is REQUIRED to gain prestige from
  showcasing. An entrance shows the outfit being worn (ENSEMBLE: acclaim to the
  outfit, pushes its Style), and there is nothing to choose (#6160).
  **`ShowcaseState`** (sheet O2O) holds one item to show instead (PIECE: heavy
  acclaim, pushes its Style AND Silhouette), until it is cleared. Set via
  `ShowcaseAction` (key `showcase`, registry) / telnet `CmdShowcase`
  (`showcase <item>` / `showcase/off`; bare = status + balance). `showcased(sheet)`
  answers what an entrance would show.
- **Entrance auto-spend** — `EntranceAction` calls `record_showcase_showing`
  after the social check: stake deducts immediately (scene 1 / event 10),
  creating a **`FashionShowing`** ledger row; never blocks the entrance.
- **Weekly settlement** (`settle_fashion_showings`, registered in
  `weekly_rollover_task`) — NEVER immediate (anti-farm): a good roll refunds
  the stake, peer engagement pays +1, overwhelming +1 more, capped. A wallet below the starting 3 also
  gets 1 back each week (#6160). Acclaim
  (`ItemInstance.acclaim` / `Outfit.acclaim` — prestige-side, never legend)
  and vogue momentum (`SilhouetteVogueMomentum` / `StyleVogueMomentum`,
  global v1, decayed BEFORE settlement) move only on the engagement legs.
  Engagement signal: `create_style_presentation_endorsement` bumps the
  endorsee's unsettled showing (`record_showing_engagement`), which flushes
  and refreshes the cached `FashionShowing` after its `F()` update so the
  weekly settlement (same identity-map object) pays on the true count (#4476).

### Coverage & concealment: the layer walk + show/conceal (#2985, ADR-0199; refines ADR-0194)

- **The walk** (`services/visibility.py`, `compute_worn_visibility`) — pure
  function over prefetched `EquippedItem` rows. Per region, top-down: the
  outermost layer always shows; each deeper layer shows iff every layer above
  it is *see-through* (`is_see_through` — THE single predicate): exposing cut
  (`Silhouette.exposes_beneath`, the crafter's pick at making), sheer material
  (`ItemTemplate.is_revealing`), or worn open (`EquippedItem.opened_at`).
  **Plain cuts conceal beneath by default** (Apostate's ruling); ACCESSORY
  pieces never conceal (adornments, not blankets). No per-slot covers flag,
  no state on the hidden thing.
- **The three-way split (ADR-0194, unchanged):** `crafted_modifier_total`
  counts recipe modifiers ONCE per distinct piece and accents × visible slot
  count; the prestige walk counts each piece once, visible pieces contribute
  polish/worth/accents while concealed pieces contribute ONLY `legend_value`
  (legend is magical — pierces concealment). Wearer-facing systems
  (comfort/armor/mitigation) are untouched and read everything worn.
- **Show** (`RevealAction`, key `reveal`; telnet `show`/`reveal`) —
  declarative by target: `show <body part>` opens every blocking layer at the
  region down to skin (coat parts, doublet opens, the runes show);
  `show <piece>` opens only the layers above that piece (the hot doublet
  shows, the skin stays covered); `show <marking>` is the region path with
  the marking's name in the echo. State lives on the covering garments
  (`opened_at`), never on the hidden thing.
- **Conceal** (`CoverUpAction`, key `cover`; telnet `conceal`/`cover`) — the
  inverse: closes the worn-open layers back up, honest when fabric cannot
  help ("nothing you wear covers that"). Dressing at a region also re-closes
  it (`equip_item`'s `_close_opened_layers` hook).
- **Skin coverage** (#2985): `covered_regions(character)`
  (`services/appearance.py`) is the walk reduced to its bottom — skin covered
  iff ANY worn layer at the region is not see-through. The slit gown over
  stockings shows stockings; over nothing, skin and its markings. Consumers:
  felt sun exposure (`world.species.sun_exposure._clothing_protection`) and
  body-marking visibility (`world.forms.services.markings`). The
  visible-markings observer endpoint (`GET /api/items/visible-markings/`,
  `VisibleMarkingViewSet`) is a sibling of visible-worn — same
  `character`/`observer` params and out-of-scope-returns-`[]` contract.

### Accent lifecycle & recycling (#2886)

- **Vocabulary** (Apostate-ratified 2026-08-02, seeded by `seed_accent_axes`):
  allure, menace, majesty (the courtly family on one axis), dramatic, stealthy,
  unassuming, nimble. CheckType wiring is fill-if-found; unmatched families
  stay authored-but-dormant (flagged skill-list holes).
- **`AccentExclusion`** (data rows): symmetric oppositions — Dramatic ⊥
  Unassuming — enforced across craft requests, the host item's existing
  accents, and refinement accent goals.
- **Refinement doubling**: threshold × `ACCENT_REFINEMENT_COST_BASE ** accent
  count` — heavily accented pieces approach commission cost to rework.
- **`remove_item_accent`** (`services/recycle.py`): owner-only, no refund,
  prestige recomputes if worn. `RemoveAccentAction` +
  `POST /api/items/inventory/<id>/remove-accent/`; the frontend confirms.
- **`recycle_item`**: owner-only salvage (`SALVAGE_FRACTION` of recipe
  material quantities, one item per unit when the material can adorn) + destruction via the #1025 footprint rules.
  **Story-protected**: a piece with legend, or with anything adorning it that has legend, needs an APPROVED
  `RecycleRequest` (GM sign-off; admin-surfaced until a GM panel lands).
  `RecycleItemAction` + `POST .../recycle/` +
  `POST .../request-recycle-approval/`; the item detail panel carries the
  confirm dialogs (`ItemLifecycleControls`).

### Shared Material Helper (`services/materials.py`)

Used by both crafting (`stage_and_assert_affordable`) and the ritual path
(`PerformRitualAction`):

- `gather_consumable_pks(*, available, requirements)` — validates inventory and returns
  `(instance, amount)` allocations, taking only what is needed from a stack; raises
  `InsufficientMaterials` on first shortfall. A requirement matches by `material_category`
  (any member template) when set, else by template. A `MaterialCategory` is only the
  eligibility axis.
- `consume_materials(allocations)` — lowers each stack; an emptied one goes through
  `destroy_consumed_item_instance`.
- `meets_quality_tier(inst, requirement) -> bool` — True when the instance satisfies
  the requirement's `min_quality_tier` (or when no minimum is set).

### Wrappers (`services/crafting.py`)

`craft_attach_facet(crafter_account, crafter_character, item_instance, facet) -> FacetCraftResult`
and
`craft_attach_style(crafter_account, crafter_character, item_instance, style) -> StyleCraftResult`
are thin domain wrappers over `run_crafting_recipe` that map `CraftRunResult` onto the
domain-specific result dataclasses.

`compute_quality_score(check_result, *, step, min_success_level) -> int` is co-located
here (imported by `crafting/quality.py`).

### Facet removal is soft (#4461)

`remove_facet_from_item` stamps `ItemFacet.removed_at` and keeps the row; it never deletes
it. `ResonanceGrant.outfit_item_facet` (`res_grant_outfit_trickle_shape` requires it on every
`OUTFIT_TRICKLE` grant) and `TrickleAccrual.outfit_item_facet` (#5308: the daily worn-piece tick
now writes accruals, and `trickle_accrual_source_shape` requires it on every `OUTFIT_TRICKLE` row)
are `on_delete=PROTECT`, so a facet that fed a wearer resonance cannot be deleted and the trickle
history stays linked. A removed facet stops granting, stops counting
against `facet_capacity` and disappears from the item; the uniqueness of
`(item_instance, facet)` holds among attached rows only, so the same facet can be attached
again. Every reader of "what is on this item" goes through `ItemFacet.attached()` or
`ItemInstance.cached_item_facets` (prefetched over `attached()`); the trickle, the equipped
handler (`iter_item_facets`, `item_facets_for`), facet capacity, the item-facet API, the
`craft removefacet` command and the favored-facet check on sacrifice all do. Facet merge
(`magic.services.facets.merge_facets`) moves removed rows as they are and hands a dropped
duplicate's grants and trickle accruals to the surviving row before deleting it.

### Telnet + Action layer (#1866, gem cut added #3006 Task 3)

`AttachFacetAction`/`DetachFacetAction`/`AttachStyleAction`
(`actions/definitions/crafting.py`) wrap `craft_attach_facet`/
`remove_facet_from_item`/`craft_attach_style`; `ItemFacetViewSet`/
`ItemStyleCraftViewSet` dispatch through them (closing the ADR-0001
web-bypasses-actions gap), and telnet `CmdCraft` (`craft
facet/removefacet/style/quote/cut`) reaches the same seam.

`CutGemAction` (key `cut_gem`, same file) wraps `world.items.gems.services.cut_gem`
directly — it does **not** go through `run_crafting_recipe`/the handler registry;
gem cutting is a single skill-check-and-resolve with no attach/create handler, no
consequence pool, and no material staging. It resolves the `GEM_CUT`
`CraftingRecipe` via the same `_resolve_recipe_for_run` seam `run_crafting_recipe`
uses. `GemCutViewSet` (`GET/POST /api/items/gem-cuts/`, `GET .../quote/`) mirrors
`ItemFacetViewSet`/`ItemStyleCraftViewSet`'s create+quote shape; the quote uses the
bespoke `build_gem_cut_quote` (`world.items.gems.services`), not
`build_crafting_quote` — the generic quote's material/skill-cap/consequence-pool
shape doesn't apply, and the quote's job here is mainly to surface the shatter-risk
sentence before the player commits. `OwnsItemInstancePrerequisite` gates the target
(a held `ItemInstance`); `NotAGem`/`CraftingNotConfigured`/`CraftingCostUnaffordable`
map to failure results. Market service-craft (cutting a catalog-row gem never yet
minted as a held instance) is out of scope.

### Quote Endpoint (`crafting/services.py` + `views.py`)

`build_crafting_quote(*, kind, crafter_character, crafter_character_sheet, target) -> CraftingQuote`
is a read-only cost snapshot — no mutation, no roll. Returns:

- `costs` (`CraftingQuoteCost`): AP, Anima, and per-material requirements with current
  holdings.
- `affordable` (bool): True iff all vectors are satisfied.
- `max_quality_tier`: Skill-capped ceiling tier (None if no cap rows exist).
- `minimum_quality_tier`: for `ITEM_CREATE`, the template's minimum when the skill cap is
  below it, else None (#5839).
- `failure_risk`: List of `CraftingQuoteRisk(outcome_name, cost_consumption, label)` from
  the consequence pool.

Exposed as read-only `GET` actions on the facet and style ViewSets:

| Endpoint | Query params | Response |
|----------|-------------|----------|
| `GET /api/items/item-facets/quote/` | `item_instance`, `facet` | `CraftingQuoteSerializer` |
| `GET /api/items/item-styles/quote/` | `item_instance`, `style` | `CraftingQuoteSerializer` |

### Exceptions (`items/exceptions.py`)

| Exception | Raised by |
|-----------|-----------|
| `CraftingNotConfigured` | No recipe for kind, or `check_type` is null |
| `CraftingCostUnaffordable` | AP / Anima / materials insufficient |
| `CrafterSpent` | A `CraftingCostUnaffordable` for the crafter's own AP or anima. `run_service_craft` turns it into a line of its own for the buyer (#5775) |
| `CraftingStationRequired` | `recipe.requires_station` is True and no active LAB station is installed in the crafter's room |
| `CraftingStationBroken` | `recipe.requires_station` is True and the installed station is at 0 durability |

### Crafting-Station Gate/Wear (#1234)

`CraftingRecipe.requires_station` (BooleanField, default `True`) marks a recipe as
physically bound to a LAB room feature. `run_crafting_recipe` (step 3, before
affordability-staging) resolves the active LAB `RoomFeatureInstance` in the crafter's
room; missing raises `CraftingStationRequired`, 0-durability raises
`CraftingStationBroken`. After the roll (step 6), the resolved station's durability is
decremented by 1, unconditionally — wear happens regardless of outcome.

`LabStationDetails` (`world.items.crafting.models`) holds the per-Lab durability state
(OneToOne to `RoomFeatureInstance`, mirrors `SanctumDetails`'s shape). The LAB
`RoomFeatureServiceStrategy` handler (`world.items.crafting.station.handle_lab_progression`)
installs/upgrades the feature instance and (re)sets durability to the new level's max on
both install and upgrade — an upgrade project is a refurbishment, not just a bigger cap on
old wear. `repair_station_durability` (same module) restores durability for coppers via
`currency.services.transfer` (sink — no destination purse, #923); cost is
`LAB_REPAIR_COPPER_PER_POINT_PER_LEVEL × level × points_restored`.

`build_crafting_quote` surfaces a read-only `StationStatus` snapshot on
`CraftingQuote.station_status` when `recipe.requires_station` is True, narrowing
`affordable` to False when the station is missing or broken.

**Actions** (`actions/definitions/room_features.py`): `StartRoomFeatureProjectAction`
(key `start_room_feature_project`) — generic install/upgrade project starter for any
PROJECT-mechanism `RoomFeatureKind` (LAB, Command Center, future kinds);
`RepairLabStationAction` (key `repair_lab_station`) — spends coppers to restore a Lab
station's durability. Both REGISTRY, `target_type=SELF`.

**API endpoints** (`LabStationViewSet`, `world.items.views_station`):

| Endpoint | Notes |
|----------|-------|
| `GET /api/items/lab-stations/` | List/detail `LabStationDetails` rows; paginated (`ItemTemplatePagination`, page_size=50) and filterable by `room_profile` (`LabStationFilter`, `world.items.filters`) |
| `POST /api/items/lab-stations/install/` | Dispatches `StartRoomFeatureProjectAction` |
| `POST /api/items/lab-stations/upgrade/` | Dispatches `StartRoomFeatureProjectAction` |
| `POST /api/items/lab-stations/<feature_instance_id>/repair/` | Dispatches `RepairLabStationAction` |

Telnet: `CmdLabStation` (`lab`, `src/commands/crafting_station.py`) — `lab`
(status hub), `lab install [level=<n>]`, `lab upgrade level=<n>`,
`lab repair points=<n>`.

---

## What's Not Yet Built

- **Unified action aggregation** — frontend layer merging challenge actions, item interactions, and basic actions
