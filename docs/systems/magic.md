# Magic System

Power flows from identity and connection. Characters have auras (affinity balance),
resonances (style tags), gifts (power categories), and threads (magical relationships).
Techniques are the primary magical abilities, powered by intensity and control stats.

**Source:** `src/world/magic/`
**API Base:** `/api/magic/`
**How it works (start here):**
- `docs/architecture/technique-use-pipeline.md` — **How Magic Works**: the end-to-end
  cast lifecycle (entry paths → cost → resolution → consequences → narration), with diagram.
- `docs/architecture/power-derivation.md` — the power ledger (assembly phases), with diagrams;
  its penetration contest was removed by #5424.

**Design Docs:**
- `docs/plans/2026-01-20-magic-system-design.md` (original system design)
- `docs/plans/2026-03-02-cantrip-technique-alignment.md` (cantrip/technique alignment)
- `docs/architecture/resonance-threads.md` (Resonance Pivot Spec A — Threads + Currency + Rituals + Mage Scars rename)

---

## Enums (types.py + constants.py)

```python
from world.magic.types import (
    AffinityShare,       # one affinity row + its percent
    AnimaRitualCategory, # SOLITARY, COLLABORATIVE, ENVIRONMENTAL, CEREMONIAL
)

from world.magic.constants import (
    TargetKind,              # Thread discriminator: TRAIT, TECHNIQUE, FACET,
                             # RELATIONSHIP_TRACK, RELATIONSHIP_CAPSTONE,
                             # COVENANT_ROLE, MANTLE, SANCTUM
    EffectKind,              # ThreadPullEffect payload: FLAT_BONUS,
                             # INTENSITY_BUMP, VITAL_BONUS, CAPABILITY_GRANT,
                             # NARRATIVE_ONLY, ASSUME_ALTERNATE_SELF (drives
                             # transformation via target_form + depth band)
    VitalBonusTarget,        # MAX_HEALTH, DAMAGE_TAKEN_REDUCTION, DEATH_SAVE,
                             # KNOCKOUT_RESIST, PERMANENT_WOUND_RESIST — plus
                             # SHIP_HULL / SHIP_HANDLING / SHIP_ARMAMENT, which
                             # name a VESSEL's stats, not a person's, and are
                             # read only by world/ships/sanctum_bonus.py off
                             # TargetKind.SANCTUM rows (#2736, ADR-0188).
                             # SHIP_VITAL_BONUS_TARGETS is the membership set;
                             # passive_vital_bonuses returns 0 for them.
    RitualExecutionKind,     # SERVICE, FLOW
    PendingAlterationStatus, # OPEN, RESOLVED, STAFF_CLEARED
    MagicActivity,           # 25 kinds of magical roll that add staff-mapped
                             # skills (#4450): ANIMA_RITUAL, TECHNIQUE_LEARNING,
                             # RITUAL_WORKING, SUSTAINING_MAGIC, DISPELLING,
                             # MAGICAL_TREATMENT, SOULFRAY_RESILIENCE,
                             # RESISTING_LOSS_OF_SELF, SOUL_TETHER_RESCUE,
                             # COURT_PETITION, FURY_CONTROL, MOON_CONTROL,
                             # ENDURING_HOSTILE_RESONANCE, FEEDING_RESTRAINT,
                             # SENSING_MAGIC, WORSHIP_RITE, INVOCATION, CEREMONY,
                             # COMPANION_BINDING, DREAM_PERIL, PUSHING_HARD,
                             # KEEPING_FOCUS, SINEATING, THREAD_WEAVING and
                             # GIFT_LEARNING (the two lessons, #4456)
    AlterationTier,
    ALTERATION_TIER_CAPS,
    THREADWEAVING_ITEM_TYPECLASSES,
)
```

Legacy enums `ResonanceScope`, `ResonanceStrength`, and `ThreadAxis` were
removed as part of Resonance Pivot Spec A — `CharacterResonance.scope/strength`
and the 5-axis Thread model no longer exist.

---

## Models

### Lookup Tables (SharedMemoryModel - cached, rarely change)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `EffectType` | Types of magical effects (Attack, Defense, Movement) | `name`, `description`, `base_power`, `base_anima_cost`, `has_power_scaling` |
| `TechniqueStyle` | How a **practitioner** works magic (Manifestation, Subtle, Prayer). A property of the caster's Path, not of the technique (#2700, ADR-0167) — the same catalog `Technique` is an Incantation cast by a Path of Tomes character and a Manifestation cast by a Path of Steel one. Reverse of `classes.Path.style` via `related_name="paths"`. `cast_concealment` (#2710, ADR-0170) is the style's difficulty floor for being noticed while casting — 0 (default) is overt and skips detection entirely; see "Cast observation" below. A Gift may set its own style (`Gift.style`), which wins over the caster's Path style for `cast_concealment` and the cast skill on that gift's techniques (capability gating still reads the caster's Path) (#2905, ADR-0199). `skill` is the Magic skill every cast worked in the style adds (#5002, ADR-5002; see "Magical skills"). | `name`, `description`, `skill`, `cast_concealment` |
| `StyleCapabilityRequirement` | A capability the **caster** needs to work magic in this style (#2700) — e.g. Incantation requires `speech >= 1`. Caster-scoped sibling of `TechniqueCapabilityRequirement`; both are evaluated by `technique_performable` against `get_effective_capability_value`, in a fight, in a standoff and by a scene cast (`request_technique_cast`, #5777). | `style` FK, `capability` FK (`conditions.CapabilityType`), `minimum_value`. Natural key `(style, capability)` |
| `IntensityTier` | Power effect thresholds | `name`, `threshold`, `control_modifier` (0 or more: a tier only adds control, #4740), `description` |
| `Restriction` | Limitations that grant power bonuses (DESIGN kind) or a price a caster attaches to their own hold of a technique (PRICE kind, #4099, ADR-4099) | `name`, `description`, `power_bonus`, `kind` (`RestrictionKind`: DESIGN/PRICE), `creation_point_cost` (PRICE only, nullable; blank = not offered in creation), `cast_narration` (PRICE only; joins the cast narration) |
| `Facet` | Flat imagery/symbolism vocabulary — every facet is a peer (Wolf, Silk, Scythe, Red). The Category > Subcategory > Specific hierarchy and its `parent` self-FK were removed by #3776 (ADR-0289): depth made a node's mechanical reach uneven, so a facet's reach is now the same whichever one you pick. Owner-agnostic — characters bind facets via `Motif`, a `WorshippedBeing` via `worship.BeingFacet`, an `ItemTemplate` via `inherent_facets`, all from this one shared pool. Typed by many hands, so it drifts; three guards share one spelling rule, `services.facets.facet_key` (#4197, ADR-4197): a picker shows the near-matches (`GET /api/magic/facets/near/`) before it offers to create, `POST /api/magic/facets/` (staff) answers a spelling that already resolves with `matched: true` instead of a near-duplicate, and the admin action **Merge into...** (`merge_facets`) repoints every binding to a survivor and retires the losers as aliases. | `name` (unique), `description` |
| `FacetAlias` | Another spelling that routes to a facet (#4197): the names a merge retired, and any spelling staff add by hand. Resolved by the pickers' search and the create endpoint; never shown to a player. Content (`CONTENT_MODELS`, natural key `name`); cascades with its facet. | `name` (unique), `facet` FK |
| `FacetEffectBonus` | A facet's always-on bonus to one maneuver effect (#4815, slice 4 of #4783): the facet names the effect, whatever its thread's resonance ("Wolf: +2 Charge: damage"). Counted by `passive_facet_bonuses` while the character wears an item carrying the facet and has a FACET thread on it: `amount_tenths / 10 x the FACET_EFFECT_BONUS lane's baseline at max(1, thread_rung(level)) x item quality x attachment quality` (seeded 10 a rung, so +1 a rung per 10 thread levels, #5093) per worn item facet. Authored in the Facet admin's inline; `merge_facets` moves the rows. Content (`CONTENT_MODELS`, natural key `(facet, target)`). | `facet` FK (CASCADE), `target` FK `ModifierTarget` ("maneuver_effect" category only), `amount_tenths` (non-zero); unique per `(facet, target)` |
| `Gift` | Thematic collections of techniques | `name`, `description`, `resonances` (M2M to `Resonance`; limits no Gift thread, only the default a grant naming no resonance reaches for (#5123), and not the cast-time value; the cast reads the character's GIFT-thread resonances, leading first, via `gift_resonances_for`, ADR-0052, ADR-5123-A), `creator` (FK to CharacterSheet), `kind` (`GiftKind`: `MAJOR` = the one CG-chosen gift, `MINOR` = shared/acquirable; ADR-0050), `parent` (self-FK, PROTECT, `related_name="children"`: the umbrella gift this one hangs beneath; see "Gift lineage" below, #2891, ADR-0192), `natural_weapon_template` (nullable FK to an Unarmed `ItemTemplate`, PROTECT: claws or a bite the gift gives its holder, made and equipped by `grant_gift_to_character`, marked `ItemInstance.natural_weapon_gift`, and removed only when the gift is lost; #4898, see docs/systems/items.md "Natural weapons") |
| `Affinity` | Celestial / Primal / Abyssal rows; `Affinity.objects.get_celestial_affinity()` / `get_primal_affinity()` / `get_abyssal_affinity()` are the canonical getters | `name`, `corruption_coefficient` (integer tenths of corruption per cast tick; the canonical seed and test values are Celestial 0, Primal 0, Abyssal 10, so only Abyssal casts corrupt, #4751), `unsettled_tolerance_percent` and `unsettled_step_percent` (nullable: this affinity's own range before Unsettled and step width for characters it leads, null uses `DriftConfig`, #4751), and, since #5181, four staff-authored numbers: `claim_verb` (the word a player reads on the private line of a mark, such as gloat, inspire or relish; it keeps its name because it is a content-export key, and a blank verb leaves the line without its first sentence, #5327), `earn_rate_percent` and `learn_rate_percent` (both default 100; see "Earn rate and learn rate" below; the earn rate is read from the resonance earned and the learn rate from the main affinity), `kindled_boost_percent` (default 100, #5231: scales the pull levels and the cast power a kindled resonance of this affinity gives, so Abyssal's can be larger) and `ritual_partner_fatigue` (default 0; positive takes that much fatigue from an Anima ritual's partner, negative eases it, zero does nothing). None is seeded, so staff set them (#5179). `mechanics.ModifierTarget.target_affinity` is the OneToOne that points here (reverse accessor `modifier_target`). Listed read-only at `GET /api/magic/affinities/` (`AffinityViewSet`) |
| `Resonance` | Identity resonance tags | `name`, `affinity` FK, `opposite` self-OneToOne, `color_hex` (`#RRGGBB`, default neutral grey `#8C8C8C`, never blank, picked with a colour picker in admin; the aura is drawn in it, #5231). `mechanics.ModifierTarget.target_resonance` is the OneToOne that points here (reverse accessor `modifier_target`). Listed read-only, unpaginated, at `GET /api/magic/resonances/` (`ResonanceViewSet`, `ResonanceSerializer` with `affinity_name`; `?affinity=<pk>` filters): the CG Gift stage's Resonance picker reads it (#4665) |

**Note:** `Affinity` and `Resonance` are proper first-class domain models in
this app (each with an optional OneToOne link back to `mechanics.ModifierTarget`
for modifier-system integration). The old `ThreadType` lookup was deleted as
part of the Resonance Pivot — relationship flavor is now carried by
`relationships.RelationshipType` (the label catalogue; renamed from
`RelationshipTrack` in #3957).

### Character State

| Model | Purpose | Key Fields | Relationship |
|-------|---------|------------|--------------|
| `CharacterAura` | A character's aura. The percentages live in `CharacterAuraShare` rows (one per aura and affinity, `percent` 0-100, summing to 100, from lifetime resonance; `settled_percent` 0-100 is who the character IS, summing to 100 once set, #5123; see `cached_shares`, `percent_for(affinity)`, `dominant_affinity`). A share row survives at `percent` 0 while its `settled_percent` is above 0 | `character`, `glimpse_story`, `glimpse_state` | OneToOne via `character.aura` |
| `CharacterResonance` | Per-character per-resonance identity + currency (Spec A §2.2) | `character_sheet` FK, `resonance` FK, `balance`, `lifetime_earned`, `claimed_at`, `flavor_text` (`lifetime_earned` is lowered by converting resonance and by undoing a gain, #5327; spending does not lower it) | FK via `character_sheet.resonances` (unique_together: (character_sheet, resonance)) |
| `CharacterGift` | Acquired gifts | `gift`, `acquired_at` | FK via `character.character_gifts` |
| `CharacterTechnique` | Known techniques; the character's hold carries their own personalization of it (#4099, ADR-4099) | `technique`, `acquired_at`, `source` (FK mechanics.ModifierSource, nullable — set for granted techniques), `custom_name` (display only, never a lookup key; blank = the catalog name), `custom_description` (blank = the catalog description), `price` (FK `Restriction`, PRICE kind only, nullable), `early_form` (FK `TechniqueVariant`, nullable; bought in creation before the gift thread reaches its level) | FK via `character.character_techniques` |
| `CharacterAnima` | Magical energy pool | `current`, `maximum`, `last_recovery` | OneToOne via `character.anima` |
| personal anima ritual (a `Ritual` of `execution_kind=SCENE_ACTION` + its `RitualCheckConfig`; the old `CharacterAnimaRitual` model is gone) | The character's recovery ritual: it is hers through her roster entry's `CharacterRitualKnowledge` row (`author_account` records the player who created it and keeps it out of the content export, #5280), `check_config` holds `check_type`, `target_difficulty`, `stat`, `skill`, `primal_resonance` and `outward_resonance` (the two picks, #5280) | `get_character_anima_ritual(character)` (`services/anima.py`) |

**Anima band vocabulary (#1446).** `ANIMA_BANDS` (`constants.py`) is a descending
`(min_ratio, label)` tuple (PLACEHOLDER labels pending Apostate rewrite — brimming /
vibrant / steady / dimmed / guttering / spent), mirroring `vitals.constants
.WOUND_DESCRIPTIONS`. `anima_band_for(current, maximum) -> str` resolves the qualitative
word (player-facing anima is narrative, never a raw number); `CharacterAnimaSerializer.band`
(a `SerializerMethodField`) surfaces it on `/character-anima/`, and the same helper backs
the web Status tab and the `sheet/status` telnet section.

**CharacterResonance reshape note.** Prior to Spec A, `CharacterResonance`
carried `scope`, `strength`, `is_active`, and FK'd `ObjectDB`. Those fields
were dropped (no readers beyond Mage Scars, which now uses
`character.resonances.most_recently_earned()`), `character` was re-FK'd to
`CharacterSheet`, and `balance` + `lifetime_earned` were added. Row existence
replaces the old `is_active` flag. `CharacterResonanceTotal` (denormalized
aggregate) was deleted — aura recompute (`recompute_aura`) reads
`CharacterResonance.lifetime_earned` grouped by affinity directly. Distinction
effects targeting a resonance-category `ModifierTarget` no longer write a
`CharacterModifier` row at all (#1834) — `create_distinction_modifiers` and
`update_distinction_rank` (`world/mechanics/services.py`) skip them and instead call
`reconcile_distinction_resonance_grants` (`world/magic/services/distinction_resonance.py`),
which reads the `DistinctionResonanceGrant` authoring sidecar and grants real
`CharacterResonance`/`ResonanceGrant` currency. The `resonance` `ModifierCategory` is
still live for non-distinction sources (facet/mantle/motif-coherence passive bonuses via
`equipment_walk_total`).

### Techniques (Player-Created Abilities)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Technique` | A specific magical ability within a Gift | `name`, `gift` (FK), `effect_type` (FK to EffectType), `restrictions` (M2M), `level`, `intensity`, `control`, `anima_cost`, `creator`, `target_type`, `reach`, `archetype_alignment` (#2529 — `RoleArchetype` choices, default CROWN, migration-seeded from `effect_type.category`: attack→sword, defense→shield, else→crown; which SWORD/SHIELD/CROWN blend axis of an engaged covenant role boosts this technique's cast). Natural key `(gift, name)`, backed by `unique_technique_gift_name` (#2474 — `name` alone is not globally unique; lore reuse or a player-crafted technique can share a name across gifts). Unique per `(gift, name)` |

Key fields: `intensity` (base power), `control` (base safety/precision), `level` (progression
gate, derives tier), `target_type` (per-technique cardinality — see below).
Key property: `tier` (derived from level: 1-5=T1, 6-10=T2, etc.)

**`Technique.target_type`** (`actions.constants.ActionTargetType`, default `SINGLE`) stores the
cardinality of who this technique can target:
- `SELF` — affects only the caster.
- `SINGLE` — one target.
- `AREA` — auto-expands to all eligible personas in the scene (derived from relationship).
- `FILTERED_GROUP` — a player-supplied subset intersected with the eligible set.

The targeting *relationship* (who is eligible: SELF/ALLY/ENEMY) is **derived** from the
technique's authored condition `target_kind`s and hostility — it is not stored here.
See `derive_target_relationship` in `world/magic/services/targeting.py`, and
"Technique effect summary" below for the display-side block that reads it.

**Intensity and Control:** These are base/static values on the technique. Runtime casting
values (after resonance bonuses, combat escalation, audere states) are tracked by a
separate casting handler. When intensity exceeds control at runtime, effects become
unpredictable and anima cost spikes. Both are levels (#5424): the anima cost of a cast is its
technique's own base cost times the `AnimaCostMultiplier` row at the gap of intensity level over
control level (`calculate_effective_anima_cost`, `anima_cost_multiplier`; one row per gap, 0 allowed,
a gap past either end reads that end's row, an empty table multiplies by 1). Very high control makes
a cast free. There is no player-chosen extra anima (the strain commitment was removed). If anima cost
exceeds the character's pool, the excess goes to Soulfray, as before.

- **Authored outcome lines (#3554, ADR-0270):** `hit_narration` / `miss_narration`
  (`TextField`, blank = default sentence). `{actor}` and `{target}` are required and are
  filled by literal replacement. The authored text becomes the HEAD of the Narrator OUTCOME
  line; the damage figure, tail clauses and suffix clauses stay machine-appended
  (`render_action_outcome_narration(hit_text=, miss_text=)`). Admin-only authoring: the
  player builder (`TechniqueDesignSerializer`) does not accept them. Validated by
  `Technique.clean()` via `world.magic.narration.validate_outcome_narration`.

### Gift lineage — one thread reaches its ancestors' techniques (#2891, ADR-0192) [BUILT & WIRED]

`Gift.parent` (self-FK, `on_delete=PROTECT`, `related_name="children"`) hangs a gift
beneath an umbrella gift. **The invariant: holding a gift reaches the techniques of that
gift and of every ancestor, and the character's GIFT thread on the held gift is the thread
for all of them.** A Vulpi character holds ONE `CharacterGift` and threads ONE GIFT thread,
and that thread reaches both the Vulpi-specific techniques and the shared Khati ones.

The shape exists because the alternative — two `SpeciesGiftGrant` rows, the shipped
Vampire/Dhampir pattern (#2692) — gives the character two threads, and thread level rises
through the Rite of Imbuing, which charges AP per rite (`_charge_imbue_ap`,
`services/resonance.py`) plus XP at locked boundaries (`cross_thread_xp_lock`,
`services/threads.py`). Every Khati, Elf, Infernal and Vampire would pay twice for what a
Human pays once.

**`SpeciesGiftGrant.inheritable` is a different axis and stays.** `inheritable` walks the
*species* chain (`Species.parent`); `Gift.parent` walks the *gift* chain. `Dhampir.parent =
Vampire`, so Vampire's grant still propagates to Dhampir. Both are needed.

**Model surface** (`models/gifts.py`) — mirrors `Species.lineage` / `Species.codex_entries`
(`world/species/models.py`, PR #2897) rather than inventing a second walk:

| Property | Returns |
|---|---|
| `Gift.lineage` | This gift then every ancestor, nearest first. Cycle-safe via a seen-set (a `parent` cycle is a data defect, not a modelled state). |
| `Gift.lineage_ids` | `frozenset` of `lineage` pks — membership tests without re-walking. |
| `Gift.inherited_techniques` | Own techniques first, then each ancestor's, nearest first, de-duplicated by pk. **The pool read.** |
| `Gift.cached_techniques` | Unchanged: this gift's OWN techniques. It is the `Prefetch(to_attr="cached_techniques")` target for the gift API — do not widen it. |

**Resolver** — `resolve_owned_gift(sheet, gift) -> Gift | None`
(`services/gift_acquisition.py`) returns the gift the character actually holds that reaches
`gift`: `gift` itself when directly held, otherwise the held descendant whose lineage
contains it. It is the single answer to both "does the learner own this?" and "which gift's
thread and cap govern this technique?" — the two questions have the same answer and must not
drift apart.

**Lineage-aware call sites:**

| Site | Behaviour |
|---|---|
| `learn_technique` (`services/technique_acquisition.py`) | Ownership resolves through `resolve_owned_gift`; cap and count run against the *held* gift. |
| `charge_and_learn` (`services/gift_acquisition.py`) | Same. Critically, a child-gift holder is NOT treated as not-having-the-gift, so the teaching/Academy path demands no `GiftUnlock` receipt and mints no second `CharacterGift` or thread. |
| `count_techniques_for_gift` | Counts `technique__gift_id__in=gift.lineage_ids` — one thread, one cap; inherited techniques are not a second budget. A technique known and still in training counts once, `learned_only=True` leaves training out (the step to level 2 reads it so, #5828), and `finishing=<technique>` leaves out the one about to be learned, so the last technique a gift allows can be finished (#5765). |
| `get_technique_cap_for_gift` / `_gift_thread_depth` | Unchanged; always called with the held gift, whose thread exists. |
| `gift_threads_for(character, gift)` (`specialization/services.py`) | GIFT threads *covering* `gift` — on `gift` itself or on a descendant. A direct hold sorts first. |
| `gift_resonances_for` | Reads `gift_threads_for`, so an inherited technique manifests at the character's thread resonances (the rows in order, leading first, #5123) instead of the ancestor's authored `Gift.resonances` list. |
| `_resolve_technique_variant` | Reads `gift_threads_for` via `_gift_thread_for_variant`, so an inherited technique specializes at the child thread's level. |
| `crossing/handlers._parents_for` | GIFT branch returns `thread.target_gift.inherited_techniques` — variant discovery on a child thread sees the inherited techniques. |
| `societies/handlers.acquired_techniques_for` | A granted gift carries its ancestors' techniques with it. |

**Deliberately NOT lineage-aware** (verified against code, #2891):

- `cg_catalog.get_gift_options` / `get_technique_options` — availability comes from authored
  `PathGiftGrant.starter_techniques` rows (restricted by `TraditionGiftGrant.special_techniques`)
  at *technique* granularity, never from `gift.techniques`, so a child gift whose pool is
  authored inherited techniques is already included.

**Every Gift starts with the same three techniques on a Path** (#5965). The group "Starter
techniques" on the default rows page makes an offense, a defense and a utility for each of the
five starting Paths on each of the sixteen Gifts, 240 in all, each named PLACEHOLDER and what it
is. The fifteen effects are `STARTER_EFFECTS` in `world.seeds.default_rows.starter_technique_rows`;
only the damage type changes with the Gift.

**A technique is offered only on its Paths; a Tradition's list restricts** (#4555,
ADR-4555-A). `PathGiftGrant.starter_techniques` is the list of techniques for that Path and
Gift. `TraditionGiftGrant.special_techniques` no longer adds to a pool: a technique no
Tradition grant lists is open to every Tradition, and one listed by one or more is open only
to those Traditions. The pool for Tradition T on Path P picking Gift G is the techniques on
P's list for G that no Tradition grant lists, or T's does (`get_technique_options` returns
the two halves as `pool` and `tradition`). `get_gift_options` offers every Major Gift G whose
pool holds a takeable technique; a grant row for (T, G) is not needed, since a row now marks a
Gift T favors rather than one it allows (#4659). The restriction half is
`cg_catalog.tradition_listings` / `offered_to_tradition`, shared with Academy training
(`_technique_available_to_learner`, through `get_technique_options`) and `grant_path_magic`,
which skips a technique the character's active Tradition may not take. The
`tradition-techniques-on-a-path` Required content row lists a technique a Tradition grant
lists that no Path's list holds, since it is offered nowhere.

The admin forms refuse a starter, special or ultimate technique whose gift is not the grant's
(`PathGiftGrantAdminForm`, `TraditionGiftGrantAdminForm`, `world/magic/admin.py`). They check
the submitted picks, so a grant's gift and its techniques can change in one save (#5958).
The Path page's rows show no techniques, so `PathGiftGrantInlineForm` refuses a new gift there
while the row still lists another gift's techniques.

**An empty path pool is missing content, not a design case** (ruled on #3682, ADR-0283).
Since #4555 a tradition special no longer carries a gift onto a path that offers nothing
for it; there will never be a gift a path offers nothing for, so the empty pool is an
authoring gap. The `path-gift-starter-pools`
required-content sentinel (`web/admin/tuning/required_content.py`, #3712) reports each
such `(path, gift)` pair and names the traditions it leaks through — 8 pairs across 17
combinations at the time it was added. A `TraditionGiftGrant` carrying no specials is
deliberately never reported: that is a legitimate authored state meaning "this tradition
favors this gift and adds no extras of its own" (#4659), and it creates no availability of
its own. The `cg-gift-pools-takeable` row lists each path and Major Gift no active tradition
can take there, and counts tradition and path pairings left with no Gift at all.

**"Non-empty" means a technique a player can take (#4545).** `cg_technique_queryset`
(`cg_catalog.py`) is the one CG readiness rule: never an ultimate, an `action_template`
set unless `include_unready`, no active requirement row when `exclude_gated`.
`cg_takeable_techniques()` is that rule as the technique picker applies it (ready,
ungated). `get_technique_options`, `get_species_technique_options` and `get_gift_options`
all filter through it, so a gift is offered only when its pool holds a technique the
picker will show (before #4545 `get_gift_options` checked only the template, and a pool of
gated techniques offered a gift with an empty picker behind it). The Required content
dashboard calls the same function: `path-gift-starter-pools` counts only takeable
starters, `cg-gift-pools-takeable` lists each (active tradition, active Prospect path,
gift) combination whose pool holds none (a path with no grant for the gift is an empty
pool, as `get_gift_options` reads it), and `cg-techniques-cast-effect` (Tuning) lists pooled techniques
`technique_is_underspecified` flags. On the 2026-10-21 production dump no technique had a
template, so every gift was hidden while the old starter-pool row read complete.
- `CharacterTechniqueHandler._state` (`handlers.py`) — reads explicit `CharacterTechnique`
  rows. Once an inherited technique is learned the row exists. Inheritance is an
  acquisition-eligibility concern, not an inventory one.
- `GiftSerializer.techniques` — still the gift's own techniques (paired with the annotated
  `technique_count`). Inert today because no authored gift has a parent yet; widening it is
  display work that belongs with the content PR that first makes a parented gift visible.

`cg_catalog.cg_gift_offerings()` (#5197) is the whole-catalog form of `get_gift_options`, by
the same rule and in a fixed number of queries: a `GiftOfferings` holding every
`(tradition id, path id)` that offers a new character a Major Gift (`pairs`) and every
`(path id, gift id)` offered to no active Tradition (`hidden`). Two readers share it so they
cannot disagree. Character creation marks a Path or a Tradition with nothing behind it "Not
Yet Implemented" (`PathSerializer` / `TraditionSerializer.not_yet_implemented`; the choice
stays listed and selectable, owner ruling 2026-11-18), and the Required content dashboard's
`cg-gift-pools-takeable` row lists the same gaps for staff. Nothing stores the mark: it is
read from the catalog each time, so it goes when a technique is put on the Path's list.

**Authoring:** `parent` is set in `GiftAdmin` (autocomplete) or by natural key in a lore
fixture (`"parent": ["Khati"]`). `magic.gift` is already in `CONTENT_MODELS` with
`NaturalKeyMixin(fields=["name"])`, so `parent` exports and loads with no new wiring — but a
self-FK natural key resolves at load time, so **the umbrella gift must appear before its
children in the fixture file.**

Content (#2764) authors the gifts, techniques and grant rows; this issue ships the mechanism
only.

### Technique Authoring Draft Workbench (#1496) [BUILT & WIRED]

The web frontend (`TechniqueViewSet.author`, player path) and the staff telnet command
(`CmdTechnique`) converge on `AuthorTechniqueAction.run()`
(`actions/definitions/technique_authoring.py`, key `"author_technique"`, category `"magic"`).
The action catches all budget/permission/gift/draft exceptions and returns a failure
`ActionResult`. (A staff account with no acting character has no `ObjectDB` actor to dispatch,
so that web case calls `author_staff_technique()` directly.)

**Abstract payload bases** (`models/techniques.py`) — shared by committed and draft rows:

| Model | Purpose |
|-------|---------|
| `AbstractCapabilityGrant` | Shared capability-grant columns; no owner FK |
| `AbstractDamageProfile` | Shared damage-profile columns (`damage_size` on the size ladder, since #5424 in place of the base damage, intensity multiplier and per-success-level columns; no owner FK) |
| `AbstractAppliedCondition` | Shared applied-condition columns; no owner FK |

**Draft workbench models** (`models/technique_draft.py`):

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `TechniqueDraft` | One-per-CharacterSheet in-progress design workbench | `character_sheet` FK (unique, `related_name="technique_draft"`), `name`, `description`, `gift` FK, `effect_type` FK, `intensity`, `control`, `anima_cost`, `level`, `target_type`, `reach`, `restrictions` M2M |
| `TechniqueDraftCapabilityGrant` | Draft payload — capability grant row (inherits `AbstractCapabilityGrant`) | `draft` FK |
| `TechniqueDraftDamageProfile` | Draft payload — damage profile row (inherits `AbstractDamageProfile`) | `draft` FK |
| `TechniqueDraftAppliedCondition` | Draft payload — applied condition row (inherits `AbstractAppliedCondition`) | `draft` FK |

**Draft services** (`services/technique_draft.py`):
- `get_or_start_draft(character) -> TechniqueDraft` — creates or returns the active draft.
- `discard_draft(character)` — deletes draft and all payload children.
- `set_draft_fields(draft, **fields)` — typed field updates (name, description, gift,
  effect_type, level, intensity, control, anima_cost, target_type, reach).
- `add_draft_restriction` / `remove_draft_restriction` — restriction M2M management.
- `add_draft_capability_grant` / `add_draft_damage_profile` / `add_draft_applied_condition`
  and `remove_*` counterparts — payload row management.
- `draft_to_design(draft) -> TechniqueDesignInput` — validates completeness; raises
  `TechniqueDraftIncomplete` on missing required fields, and its subclass
  `TechniqueDraftMoraleRemovesNothing` when the draft's morale row removes no morale (#4619).

**Shared validation gate** (`services/technique_builder.py`):
- `validate_design_for_character(design, policy, character)` — gift-ownership check; the single
  source of truth for the gate (telnet + web call it); raises `GiftNotOwned`.

**Exceptions** (in `exceptions.py`): `NoActiveTechniqueDraft`, `TechniqueDraftIncomplete`,
`TechniqueDraftMoraleRemovesNothing`, `UnknownTechniqueVocab`, `UnknownGift`, `GiftNotOwned`.

**Telnet workbench** — `CmdTechnique` (`commands/technique.py`, key `"technique"`,
`cmd:perm(Builder)` — staff/GM only). Subcommands: `draft`, `show`, `set`, `restrict`,
`grant`, `damage`, `condition`, `price`, `author` (dispatches `AuthorTechniqueAction` with
`StaffPolicy`), `discard`. Registered in `commands/default_cmdsets.py`.

**Exposure:** staff/GM-only. Player self-service is a deferred `needs-design` follow-up.

### CG Starter Gift/Technique Catalog (#2426, content pipeline #2474)

The CG magic stage picks a staff-authored catalog `Gift` + `Technique`s directly
(`get_gift_options`/`get_technique_options`, `world/magic/services/cg_catalog.py`),
and `finalize_magic_data` only *links* them
(`world/character_creation/services.py:_finalize_gift_and_techniques`) — no `Gift`
or `Technique` row is created at CG time.

**The catalog is content, not seed data (#2474).** `Resonance`, `Gift`, `Technique`,
`PathGiftGrant`, and `TraditionGiftGrant` all carry natural keys (`magic.gift`,
`magic.pathgiftgrant`, etc. in `CONTENT_MODELS`, `core_management/content_export.py`)
and ship as arx2-lore fixtures, loaded by `core_management.content_fixtures
.load_world_content()` — the same pipeline that loads every other authored-content
model, not a bespoke seed function. `Technique`'s natural key is `(gift, name)`
(`unique_technique_gift_name`), since `name` alone is not globally unique across
gifts. The formerly-in-repo `seed_starter_gift_catalog()` /
`StarterGiftCatalogResult` (#2426 Task 7) are retired; a fresh dev database now
requires `CONTENT_REPO_PATH` to seed at all (`ContentError` if unset/missing — see
"Content-vs-config boundary" below and ADR-0142). Tests that need a catalog without
a real content-repo checkout use `MagicContent.create_starter_gift_catalog()`
(`world/seeds/game_content/magic.py`, a synthetic factory-built stand-in) or the
enriched `stub_content_root()` fixture (`world/seeds/tests/content_stub.py`).

The pre-#2426 design used a staff-curated `Cantrip` starter-technique-template
model that CG finalization minted into a new `Technique`; that model and its API
plumbing were fully removed in #2426 Task 8.

### Guided Glimpse Story (#2427) [BUILT & WIRED]

The Glimpse is the narrative of a character's first magical awakening
(`CharacterAura.glimpse_story`, prose). #2427 replaced the old always-visible
freeform textarea with a guided, tag-driven flow: pick authored tags across
narrative axes, then write (or keep writing) the prose, with curated
distinction offers surfaced along the way. A tag can be limited to some Paths. #3675 retired the
tag's own `GlimpseTagDistinctionSuggestion` pairing table: a tag's distinctions are
now `world.character_creation.models.DistinctionOffer` rows (`chapter=glimpse`,
`glimpse_tag=<this tag>`), authored and read the same way every other CG chapter's
offers are (`world.character_creation.offers`, `docs/systems/character_creation.md`).

**A tag's offers are a self-healing cached property, fed cold via Prefetch, cleared
via related_cache_fields (ADR-0298).** `GlimpseTag.offers` is a `PrunedCachedProperty`
(`evennia_extensions/cached_property.py`, `models/glimpse.py`) returning a plain
`list[DistinctionOffer]` — active rows for the tag, ordered `sort_order, id`,
`select_related("distinction")`. Every reader (the CG API serializer's `get_offers`,
`GlimpseTagAdmin`'s change-form preview) reads `tag.offers` directly, no wrapper.
`CGGlimpseTagViewSet.get_queryset()` batches the whole page in one query via
`Prefetch("distinction_offers", ..., to_attr="offers")` — sanctioned onto a genuine
`cached_property` with explicit write-side invalidation wired (ADR-0298), unlike the former `GlimpseTagOffersHandler` wrapper this replaced (#3816 Task 9).
`DistinctionOffer.related_cache_fields = ["glimpse_tag", "origin_choice",
"schooling_line", "enemy_reason", "appearance_section"]` clears the property's cache
on every offer save/delete, for the offer's current and, when reassigned, previous
related objects as well.

**Models** (`models/glimpse.py`):

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `GlimpseTag` | Authored catalog choice, one per axis. Content model — `CONTENT_MODELS` (`magic.glimpsetag`), lore-repo authored, no factory-seeded catalog | `axis` (`GlimpseTagAxis`), `name`, `slug` (natural key), `description`, `example`, `sort_order`, `is_active`, `stands_alone` (#5193: the tag cannot be chosen with any other tag of its axis, for an answer that rules the rest out on an axis that takes several, such as Fugue in The Reflection; off by default, ticked by staff in admin), `paths` (M2M to `classes.Path`, empty = all paths; #2611) |
| `CharacterGlimpseTag` | A character's chosen tag. Instance data — never exported | `aura` FK (`CharacterAura`, `related_name="glimpse_tags"`), `tag` FK (PROTECT); unique per `(aura, tag)` |

**Enums + config** (`constants.py`):

- `GlimpseTagAxis` — the guided steps: `TRIGGER` (what caused the awakening),
  `CHOOSING` (how it claimed you; the Chosen only), `REFLECTION` (what you saw),
  `TONE` (how it felt), `CONSEQUENCE` (what it left), `WITNESS` (who saw) and
  `SENSORY` (rendered as prose prompts in the writing step; authored SENSORY tags
  remain possible). Every axis takes one answer. `GLIMPSE_AXIS_ORDER` is the order
  they are asked in.
- `GlimpseState` — `NOT_STARTED` / `TAGS_ONLY` (tags chosen, story unwritten) /
  `COMPLETE`. A cache of prose+tag truth, never written directly.
- `GLIMPSE_AXIS_CONFIG: dict[GlimpseTagAxis, GlimpseAxisRule]` — per-axis
  rule: `multi`, `prose_prompt`, `gives_card` and `lost_in_blackout`.

**`CharacterAura.glimpse_state`** (`models/aura.py`) — a `GlimpseState` CharField,
default `NOT_STARTED`. A service-maintained cache of the prose+tag rows (mirrors
the `CharacterDistinction.secret` FK-presence precedent): never written directly
outside `world.magic.services.glimpse`.

**`CharacterDistinction.from_glimpse`** (`world/distinctions/models.py`) —
nullable FK to `CharacterAura`, `SET_NULL`. The FK's presence IS the
provenance state (mirrors `CharacterDistinction.secret`): when set, the
distinction was born in the character's Glimpse. Deleting the aura simply
drops the provenance, never the distinction.

**Services** (`services/glimpse.py`) — the single write path; every mutation
recomputes `glimpse_state` so it never drifts from the prose+tag truth:

- `refresh_glimpse_state(aura: CharacterAura) -> GlimpseState` — recomputes and
  persists `glimpse_state` from prose + tag rows (COMPLETE if prose is
  non-blank, else TAGS_ONLY if any tag row exists, else NOT_STARTED).
- `set_glimpse_tags(aura, tags: Sequence[GlimpseTag], *, axis: GlimpseTagAxis) -> None`
  — replaces the character's chosen tags for one axis (transactional). Enforces
  the axis's select-arity (`GLIMPSE_AXIS_CONFIG`), that every tag belongs to
  `axis`, and that a tag which stands alone is the only one ("Fugue cannot be chosen
  with another The Reflection tag."); an empty `tags` clears the axis. Calls
  `refresh_glimpse_state`.
- `keep_stand_alone(tags) -> list[GlimpseTag]` (#5193): one axis's tags as they may be
  saved, a stand-alone tag kept alone (the first, in the order given). For a writer
  that must not fail on picks it did not check one by one: character creation's
  finalize runs each axis through it before `set_glimpse_tags`.
- **Reading a character's tags: `CharacterAura.cached_glimpse_tags`** (#5193), a
  `PrunedCachedProperty` list of the aura's `CharacterGlimpseTag` rows with the catalog
  tag joined. The character sheet's prefetch lands on it. `set_glimpse_tags` clears it
  (its queryset delete and bulk create run no row's `save()`), and a single row's save
  or delete clears it through `CharacterGlimpseTag.related_cache_fields`. Before #5193
  the sheet prefetched onto a plain attribute of the identity-mapped aura that nothing
  cleared, so the sheet kept answering with the tags it first loaded and the Glimpse
  editor never showed a pick it had saved. A new writer of these rows clears the list.
- `set_glimpse_prose(aura, text: str, *, edited_by=None) -> None` — writes
  `glimpse_story` through `character_sheets.services.update_profile_text`
  (`ProfileTextField.GLIMPSE`, #4224), so every rewrite keeps a `ProfileTextVersion` on the
  true profile, then calls `refresh_glimpse_state`.
- `link_distinction_to_glimpse(character_distinction: CharacterDistinction, aura: CharacterAura) -> None`
  — sets `from_glimpse`; raises `ValidationError` if the distinction and aura
  belong to different characters.
- `unlink_distinction_from_glimpse(character_distinction: CharacterDistinction) -> None`
  — clears `from_glimpse`.

**One bonus from each of four parts (#5292, ADR-5292)** [BUILT & WIRED]. Every axis
takes one answer (`GLIMPSE_AXIS_CONFIG`, every `multi=False`; the several-answers path
and `GlimpseTag.stands_alone` stay in the code, unused). `GlimpseAxisRule` gained
`gives_card` (TRIGGER, REFLECTION, TONE, CONSEQUENCE) and `lost_in_blackout`
(REFLECTION, TONE); `GLIMPSE_AXIS_ORDER` is the order the parts are asked in. An answer of
a card-giving axis may carry one card, a `DistinctionOffer` line of the Glimpse chapter
that always arrives bundled, so the card is free with the answer.

- `GlimpseMemory` (`constants.py`): `REMEMBERED`, `BLACKED_OUT`, `NO_MEMORY`, `LATER`.
  `CharacterAura.glimpse_memory` holds one of the first three (a Glimpse left for later
  is stored as remembered). `glimpse_axes_asked(memory)` gives the axes a character in
  that state has an answer to: all, all but the two a blackout takes, or none.
- `write_glimpse(aura, *, by_staff, answers=None, story=None, edited_by=None) ->
  list[CharacterDistinction]`: the one way a Glimpse is written in play, in one
  transaction with the aura's row locked. A player is refused any write with no memory,
  a write to an axis a blackout took, a new answer to an axis that has one (an answer
  is final for the player), and an answer restricted to another path
  (`tags_closed_to_path`); staff skip those. Every refusal is raised before anything is
  saved: the player's rule, each axis's `check_axis_tags`, and an exclusion between a
  held card and the card of an answer in this write (`check_distinction_exclusions`,
  as a `ValidationError`). Then it writes through `set_glimpse_tags` /
  `set_glimpse_prose`, applies the aura shift for an axis first answered
  (`apply_glimpse_affinity_nudge(aura, tags=...)`), and calls `give_glimpse_cards`. If
  it fails after it began to save, the aura and its shares are evicted from the
  identity map, so no refused value is shown or saved later.
- `give_glimpse_cards(aura) -> list[CharacterDistinction]`: makes sure the character
  holds the card of every answered axis, through `grant_distinction` (origin
  `GAMEPLAY`, rank 1), the card's secret where it is secret by default, its codex
  entries and the from-Glimpse mark. A held card is left alone, so every write gives
  whatever an answered axis is still owed. A card owed from an earlier answer that the
  character cannot hold beside one they have is skipped, so it never blocks a write.
- `set_glimpse_memory(aura, memory)`: staff's switch, from the staff sheet editor
  (`PUT /api/character-sheets/<pk>/staff-glimpse-memory/`). The marking card stays,
  and a change sends the character a narrative message (`GLIMPSE_MEMORY_NEWS`).
- `player_can_finish_glimpse(aura, *, path_id) -> bool`: the sheet's
  `can_finish_glimpse`. True while the story is blank or an axis the player may write
  has no answer and has one their path can pick; never with no memory.
- The aura actions `set-glimpse-tags` (body `{answers: [{axis, tag_ids}]}`, saved
  together or not at all) and `set-glimpse-prose` both go through `write_glimpse`.

**CG finalize wiring** (`world/character_creation/services.py`,
`finalize_magic_data`), after creating `CharacterAura`, two `draft_data` keys
are consumed through the glimpse services above (never written directly to the
aura/tag rows): `glimpse_tag_ids` (list of `GlimpseTag` ids, grouped by axis,
each axis reduced by `keep_stand_alone` so a draft holding a stand-alone tag beside
another never fails the finalize, and passed to `set_glimpse_tags` per axis),
`glimpse_story` (passed to
`set_glimpse_prose`, defaults to `""`). Distinction-to-Glimpse provenance is no
longer read from a separate `glimpse_linked_distinction_ids` list (#3675): every
picked distinction whose `offer_ids` name a `DistinctionOffer` with
`glimpse_tag` set gets `link_distinction_to_glimpse` called on it, via one query
over `DistinctionOffer.objects.filter(pk__in=<picked offer ids>,
glimpse_tag__isnull=False)`. **Frontend note:** `GlimpseSection.tsx` never writes
`draft_data.glimpse_linked_distinction_ids` -- that key and its manual-link fallback
are retired; a Glimpse-chapter distinction pick syncs immediately through
`useSyncDistinctions` (see `ChapterOffers`/`GlimpseAxes`,
`frontend/src/character-creation/CLAUDE.md`), so `offer_ids` always carries the
`DistinctionOffer` provenance this backend read depends on.

**API surfaces:**

- **CG catalog** — `GET /api/character-creation/glimpse-tags/`
  (`CGGlimpseTagViewSet`, `world.character_creation.views`, read-only,
  unpaginated, filterable by `?axis=` and `?path_id=<N>`). The `path_id` filter
  (#2611) excludes tags whose `paths` M2M is non-empty and does not contain the
  given path, used by the CG flow to hide path-restricted trigger tags (e.g.
  "Patron Chose You" is Path of the Chosen only). Omitting `path_id` returns all
  tags (post-CG editor mode). Global authored catalog, not draft-dependent, so
  the same endpoint also backs the post-CG "finish your glimpse later" surface.
  Each row embeds its `offers` (prefetched `DistinctionOffer` rows opened by
  this tag, #3675) via `CGGlimpseTagSerializer`.
- **Aura actions** — four `@action`s on `CharacterAuraViewSet`
  (`world/magic/views.py`): `POST .../set-glimpse-tags/` (body
  `{answers: [{axis, tag_ids[]}]}`, validates tags exist/are active before calling
  `write_glimpse`), `POST .../set-glimpse-prose/` (body `{text}`),
  `POST .../link-glimpse-distinction/` and `POST .../unlink-glimpse-distinction/`
  (body `{character_distinction_id}`, scoped to the aura's own character).
  All four return the updated `CharacterAuraSerializer` payload; validation
  errors surface as HTTP 400 detail, never raw `str(exc)`.

**Sheet payload** (`world/character_sheets/`) — `AuraData` (`types.py`) gained
`glimpse_story`, `glimpse_state`, `glimpse_tags: list[GlimpseTagEntry]`, and
`can_finish_glimpse` (privileged-only — the "finish later" affordance, True
when the requester may edit this aura and `glimpse_state != COMPLETE`).
`DistinctionEntry` gained `is_from_glimpse` (`from_glimpse_id is not None`) so
the sheet can badge/link distinctions born in the Glimpse.

**Frontend** - one shared, purely presentational guided flow, and a folio-grammar CG
mount that no longer shares its markup (#3675 fix round 1; see
`frontend/src/magic/CLAUDE.md` and `frontend/src/character-creation/CLAUDE.md` for the
full contract):

- `GlimpseFlow` (`frontend/src/magic/components/glimpse/GlimpseFlow.tsx` +
  `glimpseTypes.ts`) - accordion of axis steps (axes with zero catalog tags don't
  render a step), SENSORY as toggle chips inside the always-visible story textarea, and a
  manual link fallback for a character's *existing* `CharacterDistinction` rows
  (`GlimpseEditorDialog`'s own linking, unrelated to CG offer picks). No
  queries/mutations inside, purely props-in/callbacks-out. This is now the sheet's
  live-editor mount only; the CG mount stopped using it (#3675 fix round 1, a
  demo-fidelity defect: the single-open accordion hid two axes at a time).
- `GlimpseSection` (`frontend/src/character-creation/components/gift/GlimpseSection.tsx`)
  - the CG mount, a thin state binder: draft reads, `updateDraft` writes
  `draft_data.glimpse_tag_ids`, the "skip for now" deferral, and the copy query.
  Renders `GlimpseAxes` (`frontend/src/character-creation/components/gift/GlimpseAxes.tsx`),
  the folio-grammar per-axis layout (every axis visible at once, headed by its name
  with a muted italic lead-in line under it, its tags as the life page's cards in a grid
  of one size (#5191), one `ChapterOffers` sub-block per chosen tag), which owns the
  distinction picks itself; they sync
  immediately through `useSyncDistinctions`, never through a `draft_data` list.
  Prose stays on `GiftStage`'s `register('glimpse_story')`.
- `GlimpseEditorDialog` (`frontend/src/magic/components/glimpse/GlimpseEditorDialog.tsx`)
  — the "finish later" editor on the own-character sheet, opened from
  `SpellbookTab`'s aura card, gated on `isMyCharacter && aura.can_finish_glimpse`.
  Writes through the four aura actions above.

**Out of scope (verified against code, not deferred by accident):** no
mechanics hooks off tag picks, no LLM involvement anywhere in the flow, no new
privacy axis beyond the existing WITNESS tags, and no authored `GlimpseTag`/
glimpse-chapter `DistinctionOffer` rows ship with this repo (lore-repo content,
authored later) — the flow renders gracefully with an empty catalog (axes with
no tags simply don't render a step).

### Content-vs-config boundary in the dev seed (#2474, ADR-0142; generalized #2724, ADR-0171)

On an empty database (one with content skips step 3, #6203),
`seed_dev_database()` (`world/seeds/database.py`) sequences: (1) resolve
`CONTENT_REPO_PATH` via `core_management.content_repo.resolve_content_root()` —
raises `ContentError` immediately if unset/missing, before anything else runs; (2)
run every config prerequisite in `world.seeds.config_prerequisites
.CONFIG_PREREQUISITES` (`dict[str, Callable[[], None]]`, 12 entries as of #2724,
shaped like `world.seeds.clusters.CLUSTER_SEEDERS`) — rows the code names by string
literal, e.g. `world.magic.seeds_cast.ensure_technique_cast_content()`, since
lore-repo `Technique` fixtures FK the shared "Technique Cast" `ActionTemplate` and
the content load's own deferred-retry loop can't conjure a config row the
content/grid load itself never creates; (3) `load_world_content()`; (4) the
`CLUSTER_SEEDERS` loop. `technique_cast` runs FIRST inside the registry for exactly
that FK-by-natural-key reason; the other 11 entries (fatigue, fury, spread, vitals,
conditions, dreams, alterations, locations, combat_stats, projects, ships) cover
config rows other systems' service functions name by literal — see
`docs/adr/0171-code-required-content-rows-are-declared-config.md` for the full
rationale and the rejected alternatives (de-registering the model, a name-pattern
export filter, a `CONTENT_MODELS`-write linter). NPC trainer seeds
(`world/npc_services/seeds.py`) resolve their starter
technique picks as `(gift_name, technique_name)` pairs scoped by gift
(`Technique.objects.filter(gift__name=..., name=...)`, never a bare `name__in=`
lookup — see `Technique`'s natural key above) and raise `ContentError` when none of
the pairs resolve, so a missing/stale catalog fails loudly rather than silently
seeding an empty trainer. The admin seed view (`web/admin/seed_views.py`) catches
`ContentError` and surfaces it as a normal form error; the CLI (`arx manage seed`,
`core_management/management/commands/seed.py`) lets it traceback loudly by
design — no silent skip, no synthetic in-repo fallback catalog. See ADR-0142 for
the rationale and the rejected alternative.

### Standalone Casting: the shared template and the magic check (#1306, #5394) [BUILT & WIRED]

**What a magic check rolls (#5394, ADR-5394).** A character with a current Path rolls the shared
"Magic Check" check type. That check type holds no trait row and no aspect row. The roll adds the
technique skill (the technique's own, else its casting style's) and one term at full weight for
each stat on her Path (`Path.stats`). A character with no Path rolls the technique's action
template check and the technique skill. A Path staff have given no stat rolls without one. The
magic check counts no aspect for now (#5384 will settle how aspects and magic skills meet). The
character's own check type (`ensure_character_magic_check_type`) is rolled by her anima ritual
only, and no magic check reads it. This replaced the rule that every cast rolled the stat and
skill the player chose in creation (ADR-0096, superseded).

`create_technique` (`services/technique_builder.py`) defaults `action_template` to the
shared **Technique Cast** `ActionTemplate` seeded by `seeds_cast.ensure_technique_cast_content()`,
so every technique (including CG starter-catalog techniques) is castable standalone. Staff may override
per-technique via the FK. Key surfaces:

| Surface | Location | Purpose |
|---------|----------|---------|
| `ensure_technique_cast_content()` | `seeds_cast.py` | Idempotent seed: shared ActionTemplate + fallback CheckType + "Magic: Technique Cast" ConsequencePool |
| `get_standalone_cast_template()` | `seeds_cast.py` | Retrieves the shared ActionTemplate; called by `create_technique` default |
| `ensure_magic_check_type()` / `get_magic_check_type()` | `seeds_cast.py` | The shared "Magic Check" `CheckType` (`MAGIC_CHECK_TYPE_NAME`, Magic category, no trait row, no aspect row) that every character with a Path rolls (#5394). `get_magic_check_type()` reads it by natural key and creates it on first use. `world/seeds/config_prerequisites.py` (`magic_check`) ensures the row before a content load, so an authored row wins over the code default (ADR-0171) |
| `ensure_character_magic_check_type(character_sheet, *, stat, skill)` | `seeds_checks.py` | Synthesizes a per-character `CheckType` (pattern: `character_magic_check_type_name()`) for that character's stat + skill. Her anima ritual rolls it. No magic check does (#5394) |
| `resolve_cast_check(character, technique)` | `services/magic_skills.py` | The one resolver every magic check calls (#4450, #5394): returns a `CastCheck(check_type, extra_traits)` or None. It reads the caster's current Path once. With a Path, `check_type` is the shared "Magic Check" and `extra_traits` holds the technique skill term first, when one resolves, then one term for each of the Path's stats in name order. With no Path, `check_type` is the technique's action template check and `extra_traits` holds the technique skill term. None when the caster has no Path and the technique has no template. `resolve_cast_check_for_path(technique, path)` is the same rule with the Path already read |
| `get_character_anima_ritual(character)` | `services/anima.py` | Retrieves the character's personal SCENE_ACTION `Ritual` (their anima ritual): the one her roster entry knows, never her account's (#5280) |
| `character_scene_action_rituals(character_id)` | `services/anima.py` | The SCENE_ACTION rituals a character knows through `CharacterRitualKnowledge` (#5280); the one query every anima-ritual reader filters |
| `apply_anima_ritual_outcome(...)` | `services/anima.py` | Applies a rolled outcome of the anima ritual. The `AnimaRitualBudgetAward` row of the tier is a percent of maximum anima, rounded up (#5664; seeded 100, 50 and 25). It eases Soulfray first, at `SoulfrayConfig.ritual_severity_cost_per_point` (seeded 8) for each point of severity, and what is left restores anima. This is for a roll that `ritual_succeeded` (Partial Success and above); a Failure or Critical Failure recovers nothing. Reached by `resolve_ritual_request` (the partner ritual) through `apply_ritual_to_request`. The solo `perform_anima_ritual` is gone (#5280) |
| `provision_player_anima_ritual(...)` | `services/anima.py` | Creates a player's SCENE_ACTION `Ritual`, its `RitualCheckConfig` (pointed at her per-character check type) and her `CharacterRitualKnowledge` row. Creation and staff Grant magic do not call it (#5394). `define_anima_ritual` does, when the player creates her first ritual (#5210) |
| `change_anima_check(config, *, stat=None, skill=None)` | `services/anima.py` | The edit of an anima ritual's statistic and skill (#5222). It changes the ritual's own roll and no magic check (#5394). Sets them on the config, then, when the config's check type belongs to a character (`owner_sheet` set), rebuilds it through `ensure_character_magic_check_type` and removes its old STAT and SKILL trait rows, so it keeps exactly one of each (new rows at weight 1.00, a kept row and the Arcana aspect untouched). A config on a shared, authored check type has only its columns updated. Raises `AnimaCheckChangeError` (carries `field`, `user_message`) for a Magic-category skill (`magic_category_skills()`, the lookup creation uses) or a trait that is not a STAT. Reached by `PATCH /api/magic/rituals/<id>/` through `RitualPatchSerializer`, which turns the error into a 400 on `check_config.skill_id` or `stat_id`; the endpoint no longer accepts `check_type_id` |
| `ensure_technique_catalog_content()` | `seeds_cast.py` | Idempotent seed: curated catalog of consequence-pool flavors (children of the base pool) + matching ActionTemplates |
| `resolve_cast_action_template()` | `services/technique_builder.py` | Resolves a chosen catalog pool id (or `None`) to the ActionTemplate a Technique's `action_template` should point at |

Scene resolution (`world/scenes/cast_services.py:_resolve_cast`) passes the resolved check type
into `start_action_resolution` through its `check_type` override, and the terms through
`extra_traits`. The shared template, its fallback check and its pool are seeded by
`ensure_technique_cast_content()`.

*An older rule this section used to state.* Until #5394 the scene, combat, clash and battle
paths rolled the caster's per-character check ahead of the template's. `get_character_cast_check`
and the `cast_check_type(personal_check, technique)` signature are gone. `cast_check_type(path,
technique)` now holds the rule in one place for `resolve_cast_check` and the combat action
picker.

**The anima ritual is never performed alone (#5280, ADR-5280) [BUILT & WIRED].** The old solo
roll, `perform_anima_ritual` (#4451), is gone. `PerformRitualAction.execute()` still branches on
`execution_kind == SCENE_ACTION`, but it now refuses with "Name someone else to take part in your
ritual." (`_NEEDS_PARTNER`) at the web dispatch (`POST /api/magic/rituals/perform/`, the Rituals
page has no Perform button for the anima ritual any more), at `ritual <the ritual's own name>` and at
the bare `ritual anima`, which also reads the usage line
(`ritual anima <partner>`). A ritual that is not the actor's own is refused as no ritual of theirs.
The one way in is `start_partner_ritual(scene=, initiator_persona=, target_persona=)`
(`services/anima_ritual_action.py`), reached from the persona menu's "Anima ritual" item
(`PersonaMenu.anima_ritual_available`, `anima_ritual_open_in_scene`), `POST /api/action-requests/`
(`SceneActionRequestViewSet._ritual_kwargs`) and telnet `ritual anima <partner>`. The ritual is always
the initiator's own, found on the server: the client never names it. `check_partner_ritual` is the one
gate every door runs through and refuses: no ritual or one not set up, no partner or yourself, a
partner who is not in the scene and the same place (`shared_active_scene`, the rule Sineating uses;
`resolve_ritual_request` checks again and resolves a request whose partner has left with no effect), a
partner the same account plays ("You cannot perform your ritual with another character you play.",
`played_by_one_account`), a performer in combat, an NPC partner no GM runs ("Nobody is playing that
character."), the ritual already performed in this scene, or already asked of someone and waiting.
`partner_is_run_by_a_gm` holds when the player now playing the NPC (`current_player_of`: a lent NPC's
borrower, else its holder) has a `GMProfile`, or the scene has a GM participant. Once per scene holds
under concurrency: `apply_anima_ritual_outcome` locks the `CharacterAnima` row, re-reads the scene's
performances and raises `RitualAlreadyPerformedThisScene`, which `resolve_ritual_request` turns into a
request resolved with no effect and no payment.

*The ritual's check follows the edit (#5222).* The ritual rolls the character's own check type, never the config's `stat` and `skill` columns, so the edit goes through `change_anima_check` to make that check type name the new pair. The Anima Check is now only this: the stat and skill of the anima ritual's own roll. No magic check reads it (#5394). `validate_anima_check_picks` refuses a Magic-category skill because the ritual's roll adds the Magic skills staff mapped to `MagicActivity.ANIMA_RITUAL` as terms of its own.

*No ritual at creation (#5394).* Character creation and the staff Grant magic form ask for no stat, skill or ritual name, and neither makes a ritual. The magic writer's `_anima` step creates the `CharacterAnima` row and the fatigue pool and recomputes maximum anima, fills a new pool to its maximum (#5664), and does nothing else. A character creates her ritual after creation, free and once: from the NPC who teaches it when staff placed one she can learn from (#5603, "Learning the anima ritual from an NPC" below), otherwise from her own sheet's Magic tab (#5210). Until she does, every door into the ritual refuses her or shows nothing: `check_partner_ritual` refuses, the free setup answers 404 "You have no anima ritual to set up.", `ritual anima` answers that she does not know how to perform it, the persona menu hides the item, and the sheet's `anima_ritual` is null. She can still spend anima. Daily regen (`AnimaConfig.daily_regen_percent`; feeding, for a character with an appetite) is her only anima recovery, and her waiting resonance trickles are not harvested.

*Two picks.* `RitualCheckConfig` carries `primal_resonance` (a Primal resonance: how the ritual feels to
her) and `outward_resonance` (a Celestial or Abyssal one: the part of the award her partner decides by endorsing), each
optional, held to its affinity by `clean()`. `provision_player_anima_ritual(..., primal_resonance=,
outward_resonance=)` writes the two picks it is given. `MagicPicks.primal_resonance` and
`outward_resonance` still name the heaviest Primal and the heaviest Celestial or Abyssal creation
pick, and nothing writes them to a ritual: the player picks her own when she creates it or sets it up.
`anima_ritual_choices(sheet)` lists the resonances she holds for each slot (a `CharacterResonance` row
is "held") and the picks now carried; `set_up_anima_ritual_resonances` writes both for free, once
(`services/anima_ritual_picks.py`); after that the picks are locked and a pick stays on the ritual
until she changes it, even if the resonance leaves her held list, and it pays nothing while she does not
hold it. `gain.anima_ritual_resonance(sheet)`
returns the pick of the aura's main affinity, else the Primal pick, else the outward pick.

*The roll and the split.* On accept `resolve_ritual_request` rolls the snapshotted check and
`apply_ritual_to_request` runs `apply_anima_ritual_outcome` then `apply_ritual_bond`
(`services/ritual_bond.py`). `ritual_succeeded(outcome)` (`success_level >= 0`) is the one success
boundary: a Partial Success counts as a success and pays its own tier's `AnimaRitualBudgetAward` anima
and `AnimaRitualResonanceAward` resonance; a Failure or Critical Failure recovers no anima, eases no
Soulfray, adds no Chosen patron share and grows no Primal resonance. The tier's resonance award splits
by `ritual_earning_parts`: each pick's weight is the settled share of its affinity in her aura
(`CharacterAuraShare.settled_percent`). The part paid to the outward pick is the award times the
outward affinity's share divided by the sum of the Primal and outward shares, rounded down. The part
paid to the Primal pick is the rest, so the parts add up to the award. When both shares are 0 the award
splits in half (the outward part rounded down), and a lone pick takes the whole award. A pick whose
share is exactly 0 beside a non-zero one is paid 0, and a pick keeps paying while she holds the
resonance, however small its share. Each part also gets the kindled share of its own resonance (`earn_percent`), and a part pays
nothing when the performer does not hold that resonance (held means a `CharacterResonance` row, which
persists when her aura share falls), which happens when a pick has left her held list. The ritual is
the character's own, never her account's: `get_character_anima_ritual` returns the SCENE_ACTION ritual
her roster entry has a `CharacterRitualKnowledge` row for, so two characters one player plays each
perform their own (#5280). The Primal part is granted at once
through `grant_resonance(source=GainSource.ANIMA_RITUAL)`. The partner's fatigue follows
`Affinity.ritual_partner_fatigue` of the outward pick on any roll (positive `apply_fatigue` in the
social category, negative `recover_fatigue`), and the partner reads that sentence ("It will add to your
fatigue." / "It will ease your fatigue." / blank, `ritual_partner_effect`) before agreeing.

*The partner's answer.* A player partner endorses or withholds the outward part. After a success,
`apply_ritual_bond` stores the part on the performance (`AnimaRitualPerformance.endorsement=PENDING`,
`outward_amount_pending`, `outward_resonance`, and since #5308 `outward_bonus_outcome` and
`outward_bonus_percent`, the bonus check the ritual already rolled for that affinity) and the partner is asked; after a failed roll the held
amount is `AnimaConfig.failed_endorsement_percent` (default 50) of the outward part of the Success
tier's award, and 0 stores nothing and asks nothing. `answer_anima_ritual(partner_sheet, performance,
endorse=)` (`services/anima_ritual_endorsement.py`) locks the row and reads its state from the
database, so a double answer or a non-partner grants nothing; Endorse grants the held part once to the
performer if she still holds the outward resonance (grown once by the stored bonus result, with no second
roll, #5308) and tells her "<partner> felt it. Your <outward>
grows by N."; Withhold grants nothing ("<partner> did not feel it."). The partner reads back the
scene-entry endorsement wording: "You endorse <performer>'s ritual for <outward>." or "You do not
endorse <performer>'s ritual for <outward>." A pending answer lapses when its
scene finishes (`lapse_pending_endorsements`, called by `Scene.finish_scene` and by the battle path
that ends its backing scene), and an answer after that is refused as not waiting. Both
`EndorseAnimaRitualAction` (`actions/definitions/anima_ritual.py`, key `endorse_anima_ritual`) and the
web `POST /api/magic/anima-ritual-endorsements/<id>/answer/` (only the partner's player; the list is
the requester's own pending rows, `?scene=`) converge on it, as does telnet `ritual endorse
<performer>` / `ritual withhold <performer>`; the partner's card is `AnimaRitualEndorsementCard`. An
NPC partner needs a GM and gives the outward part on the roll alone, after a success only, with no
question asked. `AnimaRitualPerformance.performer_persona` records the persona the performer wore, so
the card never shows a masked name. The performer reads "<opening> You recover N anima. Your <primal>
grows by N." with the opening "Your ritual feeds on <partner>." / "lifts" / "is done" by the outward
affinity's fatigue setting, each later sentence left out when its number is 0, and the partner reads
"<Performer>'s ritual leaves you wearier." or "lighter" when their fatigue moved.

*Attunement.* After the free first setup, `attune_anima_ritual(sheet, primal, outward)`
(`services/anima_ritual_attunement.py`, through `AttuneAnimaRitualAction` key `attune_anima_ritual`,
`POST /api/magic/anima-ritual/attune/`, telnet `ritual attune primal=<name|none> outward=<name|none>`)
changes the picks for staff-set costs on `AnimaConfig`: `attunement_anima_cost`,
`attunement_resonance_cost` (charged to each newly picked resonance), `attunement_ap_cost` and an
optional check (`attunement_check_type`, `attunement_difficulty_level`). It checks only the picks it
changes (held, and of the right affinity), is refused in combat, before any picks are set (the free
setup is the only way to set empty picks) and when nothing changes, spends action points as its own
check, never refuses for lack of anima (a shortfall becomes Soulfray, as every other spend of anima
does), and a failed roll spends the costs and keeps the old picks. A refusal spends nothing, and a
failure after the first spend rolls back the database and puts the cached rows back.
`GET /api/magic/anima-ritual/resonances/` lists the choices and the costs (with empty picks before a
ritual exists), `POST /api/magic/anima-ritual/set-up/` is the free setup, and
`POST /api/magic/anima-ritual/define/` creates a first ritual (#5210): name, description, stat, skill
and optional picks, through `define_anima_ritual`, which refuses a second ritual with "This character
already has an anima ritual. Edit it from the Rituals page." (`AnimaRitualDefineError`), a Magic skill or a
non-statistic (`AnimaCheckChangeError`) and an unheld or wrong-affinity pick (`AnimaRitualPickError`),
and replies 201 `{id, name, message}`. All four live on `AnimaRitualSetupViewSet`, a ViewSet of its own so a
player can write nothing else, and each names whose ritual it is with `?character_sheet=<id>` (#5593): a
character the requester does not play is a 404, and staff may name any. The sheet's
Magic tab shows "Create anima ritual" to the owner of a character with no ritual, which opens
`AnimaRitualEditDialog` with `ritual={null}`, unless an NPC teaches her (`FirstAnimaRitual`). Journey:
`src/integration_tests/test_creating_the_anima_ritual_journeys.py`; property `OneFirstRitual`. Web: the Rituals page's `AnimaRitualEditDialog`,
`AnimaRitualAttuneDialog` and `AnimaRitualPillPicker`. Journeys:
`src/integration_tests/test_performing_the_anima_ritual_journeys.py`,
`test_anima_ritual_partner_journeys.py`, `test_attuning_the_anima_ritual_journeys.py`; properties in
`src/integration_tests/fuzz/test_anima_ritual_properties.py`. The first design of the partner ritual
(#5181) is amended by ADR-5280.

**Learning the anima ritual from an NPC (#5603, ADR-5603).** Staff can place an NPC who teaches a
character her first anima ritual. The player designs the ritual in the same form the sheet uses, the
ritual is made whatever happens next, and then a roll draws one outcome from the offer's pool: a
side effect on a bad result, a bonus on a critical one.

- **The rows.** An `NPCServiceOffer` of kind `ANIMA_RITUAL` on the NPC's role, with
  `AnimaRitualOfferDetails` (`offer` one-to-one, `consequence_pool` PROTECT). The offer's
  `check_difficulty_level` is how hard the roll is. The offer refuses an action point cost, a
  cooldown, a Pool draw mode, and a rapport requirement above the role's starting rapport
  (`anima_ritual_offer_problems`), because the sheet sends everyone with no ritual to it. An offer
  that breaks one of these later is closed: the NPC does not show it and the sheet keeps its
  button. The
  details refuse a pool with an outcome that can kill or a Mage Scar that is not cosmetic
  (`anima_ritual_pool_problems`). How mild any other outcome is stays staff's judgment.
- **Placing the NPC is the switch.** `teacher_for(sheet, account)`
  (`world/npc_services/anima_ritual_teaching.py`) names the NPC she must go to, one in her own room
  first and then the one placed longest ago, or None. An NPC counts only while its placement is
  active, its room is published and it would offer her the lesson if she spoke to it now. That last
  part is `npc_would_offer` (`world/npc_services/services.py`), the rule the conversation itself
  uses, so an NPC who dislikes her, whose role is cooling down after a mission, or whose offer rule
  leaves her out does not count. None means the sheet's button makes the ritual with no roll. It is also None for a character with a
  ritual, for a Story NPC (a GM makes its ritual on its sheet), and for a staff account that does
  not play the character.
- **One way to make it.** `create_first_ritual(sheet, account, *, name, description, stat, skill,
  primal, outward) -> FirstAnimaRitual` is what `define/` calls. With no teacher it makes the ritual
  and nothing is rolled. With a teacher in another room it raises the shared `NO_FUNCTIONARY`
  refusal and makes nothing. With the teacher in her room it makes the ritual through
  `define_anima_ritual` and then rolls.
- **The roll.** The new ritual's own check (its statistic and skill), plus the magic skill of her
  Path (`path_skill_terms`) and the Primal affinity's skill, Reflection by default. The outward pick
  adds nothing. Nothing reads the result back into the ritual. An outcome that raises is rolled back
  and logged; the roll's line stays, because the room has read it, and she keeps the ritual. The reply's `message` is the roll's line when no scene or
  fight already showed it.
- **Where the player sees it.** `GET .../resonances/` answers `teacher: {name, room}` or null, and
  the sheet's Magic tab shows "<name> teaches this in <room>." in place of the button. Taking the
  offer in `NPCInteractionDialog` ends the conversation and opens the form. On telnet the offer
  (`run_anima_ritual_offer`) says the ritual is written on the web.
- **The tutorial.** `define_anima_ritual` reports the durable act `ExternalAct.ANIMA_RITUAL_LEARNED`,
  so a mission step can wait for the ritual. It counts from the sheet too, and passes at once for a
  character who already has one.
- **Content.** The default rows page makes the role, offer, pool and three outcomes under
  `PLACEHOLDER` names and places no NPC. The Required content row `anima-ritual-teacher`
  (`anima_ritual_teaching_gaps`) says when no NPC can be reached and when an offer or outcome breaks
  the rules above, one added to the pool later included.

Journeys: `src/integration_tests/test_learning_the_anima_ritual_journeys.py`; property
`LearningTheRitualFromAnNpc`.

**Anima ritual name collisions are resolved silently, not surfaced (#2724).**
Since #5394 creation no longer calls `provision_player_anima_ritual`; `define_anima_ritual` is
the caller this guard protects. `Ritual.name` is `unique=True`, and when
creation gave every ritual the name `"<first name>'s Anima Ritual"`, two characters
sharing a first name raised `IntegrityError` and rolled back the entire CG
finalization. `_uniquify_ritual_name(base)` (`services/anima.py`) appends `" (2)"`,
`" (3)"`, etc. until the candidate is free (truncating the base so the suffixed
result still fits `max_length`); it does a plain `SELECT` and is NOT race-safe by
itself (a concurrent finalization can pass the check for the same candidate before
either commits). `provision_player_anima_ritual` closes that window with a bounded
retry: up to `_RITUAL_NAME_ATTEMPTS` (5) attempts, each in its own nested
`transaction.atomic()` savepoint so a losing `IntegrityError` rolls back only that
savepoint and leaves the caller's surrounding atomic block usable for
the next attempt. Exhausting every attempt is deliberately left to raise rather than
silently skip ritual creation for the player.

**Consequence-pool catalog (#1320) [BUILT & WIRED]** — beyond the single shared "Magic: Technique Cast"
pool above, a curated **catalog** of pool "flavors" exists as single-depth children of
that base pool (`ConsequencePool.objects.filter(parent=<base pool>)`, seeded by
`ensure_technique_catalog_content()`). A technique's author may pick one instead of the
default: the web technique builder or telnet `technique set consequence_pool=<id>`. (CG
finalization does NOT expose this pick — every catalog technique already carries its own
authored `action_template`; see `src/world/character_creation/CLAUDE.md`'s "Magic
finalization" section, #2426.) `resolve_cast_action_template()` turns the
choice (or `None`) into the `ActionTemplate` the Technique's `action_template` FK is set
to; every catalog `ActionTemplate` shares the base template's `check_type`/`pipeline`/
`target_type`, so only the consequence pool actually varies.

**Combat offense catalog (#1995) [BUILT & WIRED]** — the PHYSICAL sibling of the catalog
above. `world.combat.seeds_offense` mirrors the same base-pool + curated-catalog shape for
the combat "Melee Attack" `ActionTemplate` (seeded by
`world.combat.factories.wire_melee_attack_action_template`, which now wires
`consequence_pool` onto the base "Combat: Melee Offense" pool instead of leaving it `None`):
`ensure_melee_offense_pool()` seeds the 3 canonical tiers; `ensure_combat_offense_catalog_content()`
seeds the curated flavors ("Brutal", "Precise") as children ActionTemplates ("Melee Attack:
Brutal" / "Melee Attack: Precise"). `resolve_cast_action_template(consequence_pool_id,
action_category=...)` now branches by category: PHYSICAL validates the chosen pool against
`get_combat_offense_catalog()`; every other category still validates against
`get_technique_cast_catalog()` — a magic flavor chosen for a PHYSICAL technique (or vice
versa) raises `InvalidConsequencePoolChoice`. The catalog listing endpoint
(`GET /api/magic/consequence-pool-catalog/`) returns both catalogs' entries in one flat list
(the picker doesn't filter by `action_category` client-side, so the listing doesn't either).
**This catalog applies to standalone casts only** — combat ROUND resolution never reads
`ActionTemplate.consequence_pool` (see "Combat" doc's note on `wire_melee_attack_action_template`
and ADR-0130).

**Beat-authoring parity (#3562) [BUILT & WIRED]** - the stories app's beat form needs
every authored `ConsequencePool`, not just the two curated technique-cast/combat-offense
catalogs above. `GET /api/magic/consequence-pool-catalog/?scope=beat`
(`ConsequencePoolCatalogFilter.filter_scope`, `ConsequencePoolScope` TextChoices in
`world.magic.constants`) widens the listing to every `ConsequencePool` in the game,
ordered by name; `?scope=technique` (also the default with no `scope` param) is a no-op -
the viewset's narrow-catalog `get_queryset` already applies. `GET
/api/magic/consequence-pool-catalog/{id}/` (`retrieve`) is always unfiltered - any pool,
catalog member or not - and routes through `ConsequencePoolDetailSerializer` instead of the
list row: `entries` is built from `resolve_pool_consequences` (parent inheritance plus the
pool's own entries minus exclusions), each with `outcome_tier`, `effect_types`, and
`character_loss`, so `ConsequencePoolPicker` (`frontend/src/stories/components/
ConsequencePoolPicker.tsx`) can preview what actually fires before a GM selects a pool for
a beat's success/failure/expired consequences.

### Magical skills (#4450, ADR-4450) [BUILT & WIRED]

Every magical roll adds skills that staff choose in admin; no skill is named in code. A roll keeps
its own check type as the base and passes the skills as `extra_traits` terms (see
`docs/systems/checks.md`, "extra_traits"). Terms add points, earn check-based development when the
roll passes an effort level, and count as involved traits for thread pulls. Where staff have set
nothing, the roll runs without the added skill; there is no placeholder data.

**Magic skills only (#4547).** These skills are bespoke Magic skills (trait category MAGIC) that
staff make and point each roll at. They are never skills a character picks anywhere else, so a
cast never counts one skill twice. The four pickers (activity, casting style, technique, the
harvest roll's `ResonanceEnvironmentConfig.harvest_skill`) share
`limit_choices_to=MAGIC_PICKER_SKILL_CHOICES` (`world/magic/skill_choices.py`): the admin form and
its autocomplete offer only Magic skills that are no combat style's own skill (#4921: a style's
skill is trained in creation and added by the style), and `full_clean()` refuses any other with
`MAGIC_PICKER_SKILL_ERROR_MESSAGES` (`ForeignKey.validate` applies the filter, so no separate
`clean()` check). `CombatStyle.skill` keeps the plain `MAGIC_SKILL_CHOICES`, and
`CombatStyle.clean()` refuses a skill one of the pickers already adds. The filter follows the category, never a name, and
keeps an inactive Magic skill valid (it adds no term). `magic_category_skills()` reads the same
filter plus the active flag. A cross-table rule like this cannot be a database constraint, so
existing rows that point at another skill stay as they are until staff repoint them. No seeder
names, creates or weights a skill for magic: the magic check types (`seeds_checks.py`) and the
"Technique Cast" fallback (`seeds_cast.py`) weight their stat only, the shared "Magic Check"
(`seeds_cast.py`, #5394) weights nothing at all, and the sanctum ritual
configs take their skill from the `RITUAL_WORKING` mapping, writing none while it is unmapped.

| Surface | Location | Purpose |
|---------|----------|---------|
| `MagicActivity` | `constants.py` | 25 `TextChoices` kinds of magical roll (see Enums) |
| `MagicActivitySkill` | `models/magic_activity.py` | `activity`, `skill` (FK Skill, PROTECT, Magic skills only), `weight` (default 1.00); unique on (activity, skill). One row adds one skill to every roll of that activity; an activity may map several |
| `TechniqueStyle.skill` | `models/techniques.py` | Nullable FK Skill (SET_NULL, Magic skills only, `related_name="technique_styles"`): the skill every cast worked in this style adds (#5002, ADR-5002). It replaced `Path.technique_skill` and `Gift.technique_skill` |
| `Technique.skill` | `models/techniques.py` | Nullable FK Skill (SET_NULL, Magic skills only): overrides the casting style's skill for this one technique |
| `casting_style(caster, technique)` / `casting_style_for_path(technique, path)` | `services/casting_style.py` | The style a cast is worked in: the Gift's own `style`, else the caster's current Path style. Cast concealment and the cast skill both read it (#5002) |
| `ConditionCategory.adds_loss_of_self_skills` | `world/conditions/models.py` | Boolean (default False): resist and break-free rolls on conditions in the category add the `RESISTING_LOSS_OF_SELF` skills (staff tick it for corruption, atavism, possession) |
| `activity_skill_terms(activity)` | `services/magic_skills.py` | One `ExtraTraitTerm` per mapped row whose skill is active; empty when nothing is mapped |
| `technique_skill_term(character, technique)` | `services/magic_skills.py` | The technique skill as a term at weight 1.00, or None |
| `technique_skill_term_for_path(technique, path)` | `services/magic_skills.py` | The same rule with the Path already read, for callers resolving many techniques for one caster |
| `cast_check_type(path, technique)` | `services/magic_skills.py` | The check type a magic check rolls (#5394): the shared "Magic Check" for a caster with a current Path, else the technique's action template check, else None. Shared by `resolve_cast_check` and the combat action picker, which reads the Path once per caster |
| `path_stat_terms(path)` | `services/magic_skills.py` | One `ExtraTraitTerm` at `PATH_STAT_WEIGHT` (1.00) for each stat in `Path.cached_stats`, in name order (#5394). Empty for no Path and for a Path with no stat yet |
| `path_magic_skill(path)` | `services/magic_skills.py` | The magic skill of a Path: the active skill of its casting style, or None (#5394). The one home for that fact; the Path card, the creation training pool and the sheet's magic check line read it. It takes no technique, so a technique's own skill or a Gift's own style can still differ |
| `resolve_cast_check(character, technique)` / `resolve_cast_check_for_path(technique, path)` / `CastCheck` | `services/magic_skills.py`, `types/magic_skills.py` | Frozen `(check_type, extra_traits)` for a magic check. The terms are in a fixed order: the technique skill first, when one resolves, then the Path's stats by name. A reader finds the skill by its trait type (the SKILL-type term), never as `extra_traits[0]`: with no skill the first term is a stat (#5394) |
| `involved_trait_ids(check_type, extra_traits)` / `cast_involved_trait_ids(cast_check)` | `services/magic_skills.py` | Trait ids a roll or cast involves, for thread pulls. For a magic check that is the Path's stats, the technique skill and any trait on the check type |
| `magic_category_skills()` | `services/magic_skills.py` | The active skills whose trait category is MAGIC (#4457): the set a Tradition's schooling stance lifts at finalize, the points CG refuses, and the skills the anima ritual's own check may not pick (`validate_anima_check_picks`). Staff control the set by a skill's category, never by name |
| `loss_of_self_terms(template)` | `world/conditions/services.py` | The `RESISTING_LOSS_OF_SELF` terms for a condition template whose category is marked, else none |

**Technique skill resolution order.** The technique's own `skill`, if set (even an inactive one,
which then adds no term and borrows nothing, #4450); otherwise the `skill` of the style the cast is
worked in (#5002, ADR-5002): the technique's Gift's own `style` (ADR-0199) when it sets one, else
the caster's current Path style (`current_path_for_character`). This is the same rule cast
concealment reads (`_concealment_for`), so a cast's manner and its skill never disagree. A
technique learned on the Path of Embers and cast after a Crossing into the Path of Ash adds the Ash
style's skill (this replaced #4555's own-Path rule, ADR-4555-A). A Minor Gift with no style of its
own adds the caster's Path style's skill. A Path with no style, a style with no skill, or a caster
with no Path gives no term, and so does an inactive skill.

**Which rolls add what.**
- A magic check rolls `CastCheck.check_type` and adds `CastCheck.extra_traits` (the technique term
  and, for a caster with a Path, the Path's stats, #5394): scene cast, combat round and joust,
  clash, technique interception, battle technique. A mapped weapon's stat
  override replaces the one Path stat (see `docs/systems/checks.md`, "Stat override").
- A technique-enhanced social action and a standoff display cast keep their own check type (the
  template's, the approach's) and add the technique term only. A casting standoff approach
  carries one grade per display technique (`ApproachView.technique_grades`), each graded with that
  technique's term, so the grade shown is the grade rolled.
- A challenge met with a capability that comes from a technique (`CapabilitySourceType.TECHNIQUE`)
  keeps the approach's check type, or its action template's, and adds that technique's term; a
  trait, condition or equipment source adds none (`capability_skill_terms`,
  `world/mechanics/challenge_resolution.py`). The difficulty indicator shown when the approach is
  offered previews with the same terms.
- Activity rolls keep their check type and add `activity_skill_terms(<activity>)`: the anima
  ritual (`resolve_ritual_request`), technique learning (learner roll and teacher rating), sanctum
  rituals and the ritual pool shortfall (`RITUAL_WORKING`), sustaining magic, dispelling,
  magical treatment, Soulfray resilience, Soul Tether rescue, the Court emergency draw
  (`COURT_PETITION`), Fury control, moon control, hostile resonance ground, feeding restraint,
  noticing a cast or sensing a twisted ceremony or a loss of self (`SENSING_MAGIC`), worship rites,
  invocations and ceremonies; binding a summoned being as a companion (`promote_summon`,
  `COMPANION_BINDING`) and a dream's peril resist (`resolve_dream_peril_collapse`, `DREAM_PERIL`).
- A condition effect from a technique-enhanced action (`handle_apply_condition_on_check`,
  `handle_remove_condition_on_check` in `actions/effects/conditions.py`) adds that technique's
  term (`technique_skill_term`) when the effect's `ActionEnhancement` source is a technique
  (`config.enhancement.technique`); a distinction or condition source adds none.
- Resist rolls on application, on stage advance, on a peril condition's per-round resist and
  terminal-pool roll (Bleeding Out, Surrounded) and on Surrounded entry, and break-free rolls, add the `RESISTING_LOSS_OF_SELF` terms only for a
  condition in a marked category. A friend's
  Rally adds none; Reveal adds the `SENSING_MAGIC` terms for a marked category.
- Treatment is magical, and adds `MAGICAL_TREATMENT`, when a technique drives it or the template
  spends resonance or anima or requires a bond; zero-cost, bondless first aid is mundane. The
  one test is `conditions.services.is_magical_treatment`, which also decides whether the scene
  `treat` path heals at first aid's own mend fraction (#4600).

**Cast thread pulls.** `build_cast_applicable_threads` and `applicable_threads_for_cast` take the
`CastCheck`; the paid pull inside `use_technique` and combat's `commit_combat_pull` do too, so the
Path's stats, the technique skill and any trait on the check type are in
`PullActionContext.involved_traits`. A TRAIT thread on any of them joins the cast's applicable
threads, both as a passive tier-0 effect and as a declared pull. `PullActionContext.extra_traits`
(#5394) carries the terms of the magic check's own roll, so the pull's worth check borrows the Path's
stat: it calls `act_stat(check_type, extra_traits)` when it rolls, and building the context reads no stat. A social action passes its template check plus the technique term, because that
is what it rolls; its declared pull is charged by `_charge_social_pull` against the same traits.

**The picker and the charge share one anchor rule (#5363).** `compute_thread_applicability`
(the `POST /api/magic/applicable-pulls/` picker) asks `_anchor_in_action` over the context the
charge builds: `pull_action_context` while the caster is in a live fight, `cast_pull_context`
(`techniques.py`) otherwise. `cast_pull_context` is the one builder of a cast's action for the
charge, the cast's applicable threads and the picker: it carries the technique, the traits the
cast rolls and the caster's room, so a SANCTUM thread in her own sanctum is in the action on all
three. Every builder (the cast's, the fight's two, the social charge's and the picker's no-technique
context) sets the caster's room through `involved_rooms` (`world/magic/types/pull.py`), so a
SANCTUM thread in her own sanctum is in the action everywhere. With no technique in the request
the roll is unknown, so a TRAIT thread is not judged. A social action's picker sends
`exclude_gift`, and the picker then excludes `SOCIAL_PULL_EXCLUDED_KINDS` (a Gift thread), the
same set the social charge and the pull preview read.
`anchor_refusal_reason` names why a thread is out (technique, trait, an unfulfilled covenant
role, a sanctum she is not in, or not part of the action): the picker returns its value as the row's reason and its label
as `inapplicable_reason_label`, and the charge refuses the pull with the label
(`PullValidationError`; `CovenantRoleNotEngagedError`'s message is the same label), so a player
reads one cause in both places.

**Character creation (#5394).** Creation asks for no stat and no skill: the Anima Check step is
gone, and with it `compute_magic_errors`' fifth branch and the `AnimaCheckStep` component. The
Path card names the stats and the skill the magic check rolls (`PathSerializer.stats`, `skill`).
A new character starts with her Path's skill at 10 (`PATH_SKILL_START`), and the Tradition
training pool raises it from there; see "Tradition training and Academy skill courses" below and
`docs/systems/character_creation.md`. The sheet's magic section carries `magic_check` (the Path's
stats and skill, `magic_check_section(path)` in `world/character_sheets/serializers.py`), and the
Spellbook tab shows it as one "Magic check" line.

**Required content dashboard** (TUNING tier, `src/web/admin/tuning/required_content.py`): three
probes list what staff have not set: activities with no `MagicActivitySkill` row,
(`path-stat-counts`, #5394) each active Path whose number of stats is not its stage number, linked
to the Path's edit page with what to do ("has no stat: choose 1", "choose 1 more", "remove 1"), and
(`casting-style-skills`, #5002) each casting style used by an active Path or by a Gift that has no
`skill`, each row linked to the style's edit page. A row or field whose skill is inactive counts
as unset, since the roll skips it. An activity staff leave unmapped on purpose stays listed. Three
more rows came with #4457 (below). Another, `check-types-weight-no-magic-skill`
(#4547), lists each check type with a trait row on a Magic-category SKILL trait, as
`check type: skills`, and links to the CheckType changelist filtered to exactly those
(`?id__in=`): a check type that weights a Magic skill itself counts it twice when the magic skill
settings add it too, so staff move it into those settings. It matches on the trait, so a Magic
skill trait with no `Skill` row or an inactive one is listed too.

**Admin.** `MagicActivitySkill` changelist (activity filter, skill autocomplete, weight editable in
the list); `skill` on the Technique style form (with a Skill column in its list) and on the
Technique form; the Gift form carries only `style` (#5002), and the Path form carries `style`
and `stats` under "Casting" (#5394: `PathAdminForm` refuses more stats than the Path's stage
number and a trait that is not a stat, and allows fewer);
`adds_loss_of_self_skills` on the Condition category form.

**Not in this slice:** fixed-value magic that becomes a check, and resonance-flavoured thread
options. (Tradition skill grants came in #4457, next section.) See `docs/roadmap/magic.md`.

### Tradition training and Academy skill courses (#4457, ADR-4457-A) [BUILT & WIRED]

A Tradition's schooling stance gives a character magical training points to spend on Magic skills at
character creation; CG skill points never buy a Magic skill; a character who starts behind catches up
in play through an Academy course, or through weekly training with a mentor whose Tradition teaches the
skill (no magical skill is learned by self-study, #5326, ADR-5326; see "Which Traditions teach which
skills" below). Slice 1 above made rolls add skills; this slice gives a
schooled character those skills. Slice 2 of #4659 (ADR-4659-B) replaced the original fixed "floor"
(every Magic skill raised to one level) with a pool the player spends and a Tradition teaching fit
that grows the pool and eases Academy courses.

**Training points.** The stance's granted distinction carries a `DistinctionEffect` on the
`magic_training_points` `ModifierTarget` (category `character_creation`, seeded by
`wire_magic_training_points_target`). `CharacterDraft.magic_training_pool` sums those effects with the
fit bonuses below. In production the default-rows button makes that effect (Tradition Training, 20
points for each rank), the three schooling lines and the three state lines (group "Tradition
training", #5669). `SchoolingLine.magic_skill_floor` and its check constraint were removed by
`0299_remove_schoolingline_magic_skill_floor` with no carry: production held no schooling lines
(dump arxii-20261025T033001Z, 0 rows), so the data disposition is "empty in production" (ADR-0237). The set of skills is
still every skill in `magic_category_skills()`, narrowed since #5326 to the affinity skills the draft's own
Tradition teaches (see "Which Traditions teach which skills").

**Teaching fit.** Three authored inputs say how well a Tradition teaches a given student:

| Surface | Location | Purpose |
|---------|----------|---------|
| `TraditionGiftGrant` | `world/magic/models/grants.py` | A row now means a Gift the Tradition's teachers favor (ADR-4659-A); it no longer gates the Gift pick |
| `Tradition.favored_affinities` | `world/magic/models/gifts.py` | M2M to `Affinity`, blank; reverse name `favoring_traditions`. A student whose Gift resonance's affinity is one of these gets the affinity fit. Admin field on `TraditionAdmin` |
| `TraditionTeachingConfig` | `world/magic/models/teaching.py` | Singleton (pk=1, lazy-created): `gift_fit_training_bonus` (10), `affinity_fit_training_bonus` (10), `course_ease_gift_fit` (2), `course_ease_affinity_fit` (2), and since #5326 `other_tradition_course_difficulty` (0, points added to a course session's difficulty for a student whose own Tradition does not teach its governed skill). `clean()` requires the two training bonuses to be multiples of `SkillPointBudget.points_per_tier`. Kept apart from `GiftAcquisitionConfig`, which tunes technique acquisition |
| `teaching_fit(tradition, gift, affinity)` | `world/magic/services/teaching_fit.py` | The one resolver, returning a `TeachingFit` (`world/magic/types/teaching_fit.py`: `gift_fit`, `affinity_fit`, `favored_gift_name`, `favored_affinity_name`, `training_bonus(config)`, `course_ease(config)`). Gift fit is a `TraditionGiftGrant` for the pair; affinity fit is the given `Affinity` row being in `favored_affinities` (by pk, through foreign keys only, never names). No affinity or no Tradition never fits |
| `gift_affinity_for(sheet, gift)` / `student_traits(sheet)` | same file | The Academy's student: the Major Gift and the affinity of the resonance on the sheet's active GIFT thread for it (`specialization.services.gift_threads_for`), None without one. Character creation passes the picked Gift resonance's `affinity` directly. Fit by the character's aura is deferred to #4672 |
| `major_gift_for(sheet)` | same file | The sheet's Major Gift (first `CharacterGift` of kind MAJOR), None when it has none |
| `get_teaching_config()` | same file | Lazily creates and returns the `TraditionTeachingConfig` singleton |

Character creation and the Academy both go through `teaching_fit`, so the two places cannot
disagree. The default-rows button sets the affinities and Gifts each Tradition favors (group
"Tradition fit", #5669). The fit gives bonuses and ease and says who a Tradition suits. It never decides who may teach
a skill: that is the teacher rule in "Which Traditions teach which skills" below, which reads
`Tradition.taught_skills` and never `favored_affinities`.

| Surface | Location | Purpose |
|---------|----------|---------|
| `SCHOOLING_MAX_RANK_BY_STATE` / `schooling_max_rank(state)` | `world/character_creation/constants.py` | Which Tradition states open which stances: LIVING_MASTERS up to rank 2, TEACHERS_GONE up to rank 1, SELF_TAUGHT none. A game rule, not tuning; #4536 replaces it when the training level becomes its own fact. Read by the offers module and `TraditionSerializer.get_schooling` |
| `schooling_training_points(lines)` | `world/character_creation/offers.py` | The training points each stance gives keyed by rank: the granted distinction's `magic_training_points` effect at the stance's rank, 0 for rank 0 or a line that grants nothing. One query. Read by the Tradition serializer and the tradition slate page |
| `CharacterDraft.magic_training_pool` | `world/character_creation/models.py` | Property returning a `MagicTrainingPool` (`base`, `gift_bonus`, `affinity_bonus`, `total`, `required_spend`, `fit`, `sources`). Computed on every call, never memoised. See "The pool" below |
| `compute_magic_errors` / `_magic_skill_allocation_errors` | `world/character_creation/validators.py` | Gift-stage validation of `draft_data["magic_skills"]` |
| `_create_skill_values` | `world/character_creation/services.py` | At finalize, writes exactly the allocated `magic_skills` through `set_skill_values` (source `CHARACTER_CREATION`, caps off), one `CharacterTraitChange` each; a Magic skill with no allocation is not written |
| `_glimpse` | `world/character_creation/magic_writer.py` | Makes the `CharacterAura` row and its Glimpse tags and prose; the shares come from the picked resonances (`_seed_resonances`, "Starting aura" below) |
| `CharacterDraft._check_no_magic_points` | `world/character_creation/models.py` | Refuses points in a Magic skill or in a specialization whose parent is one, naming them (`MAGIC_SKILL_POINTS_REFUSAL`), from `validate_path_skills`. Magic skills are bought only from the training pool |
| `TraditionSerializer` | `world/character_creation/serializers.py` | Each Tradition row carries `favored_gift_names` and `favored_affinity_names` (one query each for the list, built in `TraditionViewSet.get_serializer_context`); each stance row carries `training_points` and `grants_distinction_name`. Gift options carry `favored` |
| `CharacterDraftSerializer.magic_training` | `world/character_creation/serializers.py` | Read-only breakdown on `GET /api/character-creation/drafts/<id>/`: `base_sources` (name, rank, points, `show_rank`: true only for a distinction whose `max_rank` is above 1), `gift_bonus`, `affinity_bonus`, `favored_gift_name`, `favored_affinity_name`, `total`, `required_spend`, `step` (the active `SkillPointBudget.points_per_tier`), `allocated`, and `skills` (id, name, value, base, max: `value` is the points spent and `base` the rating the skill starts at, #5394) |

**The pool.** `base` is the sum of the draft's `magic_training_points` distinction effects.
`total = base + gift bonus + affinity bonus`, where each bonus is the config value when that fit
holds and `base > 0` (a draft with no training gets nothing, even when it fits both), rounded down to
a multiple of `SkillPointBudget.points_per_tier`. A Magic skill value costs its own value in points
(10 per step, the ordinary skill price). `required_spend = min(total, the room the offered Magic
skills have)`, so a pool larger than the skills can hold never blocks submission (the room is
`max_skill_value` per skill, less 10 for the Path's skill, #5394; see below). Example with
Tradition Training rank 1 = 20, a Studious +10 distinction and both bonuses at 10: a draft that fits
both has 50 to spend, a Gift-only or affinity-only fit 40, no fit 30, no training distinction 0.

**Validation.** The Gift stage reads `draft_data["magic_skills"]` (skill id to value). It fails the
stage when the value is malformed, names a skill that is not an active Magic skill, holds a value
that is not a multiple of `points_per_tier` or exceeds `max_skill_value`, spends more than `total`,
or spends less than `required_spend`. Changing the Gift, Tradition, stance or resonance changes the
pool, so an allocation that no longer matches fails the stage and the draft cannot submit until it
is fixed. `_check_no_magic_points` stays.

**The Path's skill starts at 10 (#5394).** "The Path skill starts at 10, they can raise it higher
if they wish" (owner, 2026-12-01). `PATH_SKILL_START` (`world/character_creation/constants.py`) is
that 10. `draft_data["magic_skills"]` still holds only the pool points spent, and
`world/character_creation/magic_training.py` adds the start in one place:

| Function | What it answers |
|---|---|
| `path_skill(draft)` | The magic skill of the draft's Path (`path_magic_skill(draft.selected_path)`), or None |
| `skill_start(start, skill_id)` | 10 for the Path's skill (`start`, as `path_skill(draft)` gave it), 0 for every other Magic skill. The training payload's `base` reads it |
| `training_capacity(draft, maximum)` | The most pool points the offered skills can take: each takes `maximum` less its start |
| `skill_headroom(maximum, start, step=1)` (`constants.py`) | How many points a skill that starts at `start` can take up to `maximum`, rounded down to whole tiers when `step` is given. `training_capacity`, the validator and `reconcile_magic_training` call it |
| `magic_skill_ratings(draft)` | Skill pk to the rating a new character starts with: the points spent on top of the start. The Path's skill is in it even with nothing spent |

Finalize writes `magic_skill_ratings(draft)` (`_create_skill_values`), so a draft with an empty
pool finishes creation with the Path's skill at exactly 10, and the waiting sheet shows the same
numbers. `required_spend` is `min(total, training_capacity(draft, max_skill_value))`, so the Path's
skill takes 10 fewer points than the others. The validator refuses more points on the Path's skill
than `max_skill_value - 10`, with "<skill> starts at 10 and goes up to <max>: spend at most <room>
on it". Each row of `magic_training.skills` carries `base` (10 for the Path's skill, 0 for the
rest) beside `value` (points spent), and the rating shown is `base + value`. A change of Path runs
`reconcile_magic_training`, which trims points on the new Path's skill to what it can still take.
Staff Grant magic writes no skills, so the start of 10 applies to creation only.

**Starting aura (#5123, #5231).** The player picks one Primal resonance (the feeling that gives her
strength, required) and at most one Celestial or Abyssal resonance (what she does to others), then
spreads `DriftConfig.creation_points` (10) across them (`draft_data["gift_resonance_weights"]`; at least
1 point on each pick). `resonance_weights_error` refuses a list with no Primal pick ("Pick the feeling that
gives you strength."), more than one Primal pick ("Pick one feeling."), or a second pick that is not
Celestial or Abyssal, or a third pick ("Pick one resonance for what you do to others, or none."); a draft
saved under the old rule reads the Gift stage incomplete with that reason. `provision_magic` turns that into
who they are: the weights become the settled shares (`set_settled_shares`), the Glimpse nudge
(`apply_glimpse_affinity_nudge`) moves the settled shares only, and each pick is seeded by
`seed_creation_resonance(sheet, resonance, lifetime)` (`services/resonance.py`) from the nudged
shares: `lifetime_earned` only, no balance, one `GainSource.CHARACTER_CREATION` ledger row, no
thresholds or offers. `recompute_aura` then derives the starting aura from that lifetime, so a
new character reads exactly settled (zero unsettled steps) and later gains extend the aura. The
old 80/20 `starting_aura_shares` is gone. Details: `src/world/character_creation/CLAUDE.md`.

An orphaned Tradition's rank 1 carries Tradition Training's starting technique pick as a living
one does. A pick the state no longer opens (switching a rank 2 draft to a TEACHERS_GONE Tradition)
is dropped by the existing `reconcile_offer_picks`. A `DistinctionOffer` saved without its
schooling stance is never offered (the database does not require one). Joining a Tradition in play
grants nothing retroactively (#2441).

**Staff.** The tradition slate page has no training input on a stance: the points are the granted
distinction's `magic_training_points` effect, authored on the Distinction Builder. Under each rank 1
and 2 row it shows a read-only "grants <n> magical training points." (rank 0 reads "Rank 0 trains
none."). Favored Gifts are `TraditionGiftGrant` rows and favored affinities are the `favored_affinities`
field on the Tradition admin; the skills a Tradition's teachers teach are the `taught_skills` field on the
same page (#5326); the tuning numbers are on the `TraditionTeachingConfig` admin page.
The Required content dashboard has these rows (`required_content.py`; all TUNING):

| Key | Lists | Consumer |
|-----|-------|----------|
| `schooling-magic-skill-floors` | Schooling ranks 1 and above that give no training points: no granted distinction, no `magic_training_points` effect, or one worth 0 or less at the rank, read through `schooling_training_points()` (key kept so the dashboard row is stable) | `schooling_training_points()` |
| `magic-skill-courses` | Active Magic skills with no `SKILL_COURSE` offer on an active role that has a `faction_affiliation` (an inactive role's offers are never shown). Its consequence now reads that without a course characters raise those skills only through a mentor whose Tradition teaches them and who holds a rating, unless a distinction lets them teach themselves | `run_skill_course_offer()` |
| `affinity-skills-taught` | Heroism and Villainy (the skills of the Celestial and Abyssal affinities, when linked) that no Tradition creation can reach ticks on `taught_skills`: a tick counts only when the Tradition is active and on some Beginning's slate (`traditions_offered_in_creation()`) and the skill is active (#5326) | `tradition_teaches()` |
| `governed-skills-taught` | Governed skills (an affinity's skill, a fighting style's skill) that no active Tradition teaches: a style with no active Tradition in `taught_by`, an unticked Heroism or Villainy, an affinity skill whose affinity is not one of the three names; with no active Tradition at all every governed skill, Reflection included (#5326) | `TeachingContext.teaches()` |
| `courses-taught-by-their-tradition` | `SKILL_COURSE` offers on an active role whose Tradition does not teach the course's skill, each row `offer: role, skill`; it also finds a course whose Tradition's ticks staff later removed (#5326) | `_refuse_closed_course()` |
| `anima-ritual-teacher` | That no NPC who teaches the first anima ritual stands in a published room, and each offer or outcome that breaks the lesson's rules (it is free, open to everyone the sheet sends, and nothing it does lasts) (#5603) | `teacher_for()` |
| `path-suggestions-name-magic-skills` | `PathSkillSuggestion` rows naming a Magic skill (CG cannot take them) | `PathSkillSuggestionViewSet` |

**Frontend.** The Gift stage has its own training step after the Resonance step, shown once both
the Gift and the resonance are picked (its Gift bonus depends on the Gift, its affinity bonus on the
resonance): `MagicTrainingBlock` lists the pool lines (each source, with its rank when `show_rank`;
the Gift and affinity bonuses; the total), the remaining count, and a row per Magic skill stepping
by the payload's `step`; an overspend or an
underspend is flagged and the step stays open until `allocated` equals `required_spend`. Tradition
cards name the Gifts and affinities the Tradition favors (`favored_gift_names`,
`favored_affinity_names`) with what a match adds ("+10 training"), and a favored Gift's card carries
the same words as a tag once the draft has training. The numbers are `gift_match_points` and
`affinity_match_points` of `magic_training`, read from `TraditionTeachingConfig`; the words are the
`gift_training_bonus` copy row, with `{points}` in it. `SchoolingStances` shows each stance's training points. `SkillsSection` hides Magic skills
from the point groups and shows the allocation as a read-only Magic group; Path suggestions naming
a Magic skill and Magic ids loaded from an older draft are dropped.

#### Which Traditions teach which skills (#5326, ADR-5326) [BUILT & WIRED]

No Magic-category skill is learned by self-study. After creation a character trains one with a mentor
whose active Tradition teaches it and who holds a rating above 0 in it, or through an Academy course
whose trainer's Tradition teaches it. Learning by use and an XP breakthrough are unchanged. One rule
module answers every question, so creation, weekly training and courses cannot disagree.

**What a Tradition teaches.** Four kinds of skill are *governed* by a Tradition's list; every other Magic
skill (Occult and its kind) is taught by every Tradition.

| Governed skill | Who teaches it |
|----------------|----------------|
| Reflection (the Primal affinity's skill, found by `AFFINITY_PRIMAL`, never by name) | Every Tradition, with no tick |
| Heroism (Celestial) and Villainy (Abyssal) | A Tradition whose staff ticked the skill on `Tradition.taught_skills`: Heroism for a clearly Good Tradition, Villainy for a clearly Evil one, both for a neutral one |
| A fighting style's own skill | The Traditions in that style's `CombatStyle.taught_by` |

The Tradition's state (self-taught, teachers gone, living) is never read: the Unbound row teaches what its
ticks say, Reflection included. A character with no active Tradition (`active_tradition_row` finds no row
with `left_at` null) is an outsider on every governed skill and offered none of the affinity skills in
creation. A Tradition teaches nothing no list gives it: an unticked Tradition teaches neither Heroism nor
Villainy.

| Surface | Location | Purpose |
|---------|----------|---------|
| `Tradition.taught_skills` | `world/magic/models/gifts.py` | M2M to `Skill`, blank, reverse name `teaching_traditions`, `limit_choices_to` the Celestial and Abyssal affinities' skills (the admin chooser lists Heroism and Villainy and never Reflection; Django applies the limit in the admin form only, not in model validation). `TraditionAdmin` lists it in `filter_horizontal`. A deleted skill or Tradition takes its ticks with it |
| `tradition_teaches(tradition, skill)`, `is_tradition_governed(skill)` | `world/magic/services/tradition_teaching.py` | The one-question forms, for a caller that asks once (the admin's `clean`, the enrollment check). Each builds the catalog context and asks `TeachingContext.teaches`, so they cannot differ from the batch answer. A specialization is judged on its parent skill. A skill that is both an affinity's skill and a fighting style's follows the affinity's list (the admin refuses to author one) |
| `traditions_offered_in_creation()` | same file | The active Traditions some Beginning lists. The Tradition endpoint (`TraditionViewSet.get_queryset`) and the `affinity-skills-taught` row both read it |
| `taught_affinity_skill_filter(tradition_id)`, `taught_affinity_skill_names_by_tradition(ids)` | same file | The query form creation narrows its list with, and the names the Tradition list shows ("Reflection, Villainy"); two queries for the whole list |
| `TeachingContext`, `build_teaching_context(sheet_ids, *, lever_sheet_ids=None, player_sheet_ids=None)`, `build_outsider_context(sheet_ids)` | same file; `world/magic/types/tradition_teaching.py` | A frozen snapshot a caller builds once and passes down, never stores: the governed and universal skill ids, the skills each Tradition teaches, the active Tradition of every sheet, the account that plays each sheet asked about, and the sheets whose self-teaching lever is positive. A fixed number of queries covers a whole weekly run. `sheet_ids` must hold every student and mentor asked about (asking about another sheet raises `KeyError`); `lever_sheet_ids` limits which sheets get the lever read (one modifier walk each, ADR-0278) and `player_sheet_ids` which sheets get their player read (two queries in all, `roster.services.npc_lending.current_player_ids`); both default to every sheet, and asking `training_verdict` about a sheet whose lever or player was not read raises `KeyError`, never "no lever". `build_outsider_context` reads neither, for callers that never ask the verdict (menus, courses, probes) |
| `training_verdict(context, sheet, skill, mentor, *, mentor_agreed) -> TrainingVerdict` | same file | `TrainingVerdict.refusal` is the full line the player reads, or `None`. A skill outside the Magic category is never refused here. `mentor` is the persona the player named, and the refusal names that persona and never the character behind it. A mentor who has not agreed counts as no mentor (the lever lets her train, else "{Mentor} has not agreed to teach you yet."). It never reads whether the student is an outsider, and never a mentor's own lever |
| `training_asking_refusal(context, sheet, skill, mentor)` | same file | What naming a mentor refuses: no mentor on a Magic skill without the lever, and a mentor one account also plays. It reads nothing about the mentor, so the student learns nothing about her |
| `mentor_shortfall(context, mentor_sheet, skill)`, `mentor_acceptance_refusal(context, mentor_sheet, skill, *, npc_name=None)` | same file | The mentor's three facts (`MentorShortfall`: no Tradition, a Tradition that does not teach it, no rating), and the second-person line the mentor reads when she cannot agree |
| `is_outsider(context, sheet, skill)` | same file | True when the skill is governed and the student's active Tradition (none counts as not teaching) does not teach it. Courses read it |
| `active_tradition_row(sheet)` | `world/magic/services/tradition_membership.py` | The student's one active `CharacterTradition` row (made public by #5326; its other inline copies are unchanged) |
| `self_teaching_granted(sheet)` | `world/mechanics/levers.py` | The exception, below |

**Refusals.** Each names the next step, nothing is saved, and the same line reaches the player over telnet
(`train skill add`), the web action (`manage_training`) and the weekly run:

- "{Skill} needs a teacher. Choose a mentor whose Tradition teaches it." (no mentor on a Magic skill)
- "{Mentor} cannot teach you {Skill}. Choose a mentor whose Tradition teaches it and who has trained in it."
  (the weekly run's line for a mentor who agreed and no longer qualifies; one line for all three reasons, no
  Tradition, a Tradition that does not teach it, no rating, so a persona, a mask included, tells the student
  nothing about the character behind it; `{Mentor}` is the persona she typed or picked, never the name behind it.
  Asking a mentor never raises it, see "The mentor must agree" below)
- "{Mentor} has not agreed to teach you yet." (the weekly run's line for a Magic allocation whose mentor has
  not agreed, when the student lacks the lever)
- "You cannot name another of your own characters as your mentor. Choose a mentor another player plays."
  (a mentor one account also plays, read by `current_player_ids`; a character nobody plays, an NPC a GM runs,
  stays allowed). Naming her own persona counts as naming no mentor, so the teacher line applies unless she
  holds the lever.

**The exception.** A distinction staff author is the only way to teach herself a magical skill: an ordinary
`DistinctionEffect` on the `self_teaching` target of the `self_teaching` modifier category
(`SELF_TEACHING_CATEGORY_NAME`, `SELF_TEACHING_TARGET_NAME` in `world/mechanics/constants.py`, listed in
`LEVER_TARGETS` and described in `world/seeds/levers.py`). Staff give the effect the value 1;
`self_teaching_granted(sheet)` is "the total on the target is above 0", so a larger value, a higher rank or
a second source adds nothing, and an unauthored target grants it to no one. Staff put the effect on a
prodigy distinction and on the `unbound` distinction (the self-taught drawback), and on the teachers-gone
line's drawback if they want it. Creation applies the `unbound` drawback when a self-taught Tradition is
picked and `join_tradition` sheds it when she joins a living one, so the exception follows that state.

**Creation.** `training_skills(draft)` (`world/character_creation/magic_training.py`) leaves out every
affinity skill the draft's own Tradition does not teach, and all three with no Tradition picked.
`required_spend` follows the shorter list (`min(total, training_capacity(draft, max_skill_value))`), so a draft can always be
finished. `reconcile_magic_training(draft)` (renamed from `reconcile_combat_style`; run by `select-tradition`
and by the draft PATCH when the Tradition or Path changes, #5394) also drops allocated points on a skill the new
Tradition does not teach. `TraditionSerializer.taught_skill_names` carries the one-line "Teaches Reflection
and Heroism" names.

**The mentor must agree (ruled 2026-11-28).** Naming a mentor only asks her: `TrainingAllocation.mentor_accepted_at`
stays empty until she agrees, and a mentor who has not agreed counts as no mentor in the verdict, in
`calculate_training_development` and in the weekly run. She answers as an account (the player of her character
now, which for a lent NPC is the borrower and for a held NPC its holder; the creator of her roster entry when
nobody plays her; staff; never the student's player) through `accept_mentoring`, `decline_mentoring` and
`stop_mentoring` in `world/skills/mentoring.py`, reached by telnet `train skill requests|accept|decline|stop`, by
`AnswerMentoringAction` and by the training viewset's `mentoring/`, `accept-mentoring/`, `decline-mentoring/` and
`stop-mentoring/` routes. Accepting reads the mentor's own facts (`mentor_acceptance_refusal`) and tells her which
one fails. See [skills.md](skills.md), "The mentor must agree".

**Weekly training.** `create_training_allocation` and `update_training_allocation` (`skills/services.py`)
call `_training_refusal`, which builds a one-character context and asks `training_asking_refusal`; a refusal
raises `ValueError` with the line, which `ManageTrainingAction` turns into the player's message. An update
re-checks on every call, so changing the amount, or clearing the mentor on a Magic skill, is judged as the
allocation would stand afterward. `process_weekly_training` builds one context for every allocation it loaded
(`_weekly_teaching_context`, reading the lever only for characters with a Magic allocation that has no mentor or
a waiting one), asks `training_verdict` again for each, and skips a refused one (`_skip_refused_allocation`): no development, no action
points spent, the row left in place so she can fix it, and one `SYSTEM` narrative line: "Your weekly training in
{Skill} did not run, and no action points were spent. {refusal}". A weekly week with an agreed mentor pays what any
mentored week pays: `calculate_training_development` is unchanged and carries no penalty for another Tradition's
mentor.

**Academy courses.** `SkillCourseOfferDetails.clean()` refuses a governed skill on a role with no
`teaches_tradition` ("This role names no Tradition, so it cannot offer a course in {Skill}. Set Teaches
tradition on the role first.") or whose Tradition does not teach it ("{Tradition} does not teach {Skill}.
Choose a skill it teaches, or give this role a Tradition that teaches it."), both on the Skill field. A
trainer with no Tradition therefore offers no course in a governed skill; its other courses stay neutral.
`_refuse_closed_course` (`npc_services/effects.py`) makes the same check when a student enrolls, before
anything is charged, because a Tradition's ticks can change after a course was authored: "{Role}'s Tradition
no longer teaches {Skill}, so this course is closed. Look for a trainer whose Tradition teaches it.", or, for a
role with no Tradition, "{Role} teaches no Tradition, so this course is closed. Look for a trainer whose
Tradition teaches {Skill}." Later sessions make no Tradition check, so a course already paid for keeps running.
A student whose own Tradition does not teach the course's governed skill is an outsider: `_course_terms`
(replacing `_course_ease`) returns a `CourseTerms(ease, added_difficulty)`, the fit ease unchanged and the added
difficulty `other_tradition_course_difficulty`, read live at each session; the roll is at
`difficulty_points(level) + added_difficulty - ease`. A student keeps any fit ease her Gift earns. With the
extra difficulty at 0 (the default) nothing is added and no context is built. A student with no active
Tradition is an outsider on a governed skill only; for Occult and its kind nobody is. The trainer menu draws
the harder line only for a course the student can take: a course the enrollment check would refuse as closed
(the trainer's own Tradition does not teach the skill) draws none.

**Cases that are not special.** The self-taught and teachers-gone Traditions get no special case: both are real
Tradition rows, so a member of the self-taught Tradition who holds a rating can mentor in a skill that
Tradition teaches, Reflection included, because every Tradition teaches it. A self-taught draft is offered the
same list any Tradition's draft gets, with a pool of zero because a self-taught state opens no schooling
stance (`SCHOOLING_MAX_RANK_BY_STATE`). Joining, leaving or switching Tradition never changes a rating or any
point of development.

**Known and accepted.** The weekly skip notice repeats each week while the stale row stands, because the row is
left in place so she can fix it. With `other_tradition_course_difficulty` at 0 the harder line is hidden and
nothing is added. A creation draft saved before #5326 with points on a skill its Tradition does not teach fails
the Gift stage ("Magic skills only") until the player changes Tradition or style or saves the Gift stage's
allocation anew, because `reconcile_magic_training` runs when the Tradition, style or Path changes and never when the
Gift stage is validated (validation is a read; it never writes the draft).

#### Academy skill courses

`OfferKind.SKILL_COURSE` is an Academy teacher's course in one skill (staff choose the skill on each
offer; the dashboard row above keeps one per Magic skill). It reuses the trainer menu and the Academy
gates TRAIN uses, and is not a TRAIN offer: TRAIN teaches a technique through the training meter.

| Model / function | Location | Purpose |
|------------------|----------|---------|
| `SkillCourseOfferDetails` | `world/npc_services/models.py` | 1:1 with the offer: `skill`, `total_development`, `session_development` (check constraints `course_session_within_total`, `course_total_development_positive`, `course_session_development_positive`), `session_ap_cost`, `coin_cost` (coppers, 0 is a free course), `check_type`, `check_difficulty_level`. No field has a default. `clean()` requires `NPCServiceOffer.ap_cost == 0` |
| `SkillCourseEnrollment` | `world/npc_services/models.py` | A sheet's place in one course: `development_remaining`, `last_session_week` (FK `GameWeek`), `enrolled_at`, `completed_at`. At most one open enrollment per sheet and course (`one_open_enrollment_per_course`); a finished course may be taken again |
| `run_skill_course_offer(offer, persona)` | `world/npc_services/effects.py` | The handler. Registered in `OFFER_EFFECT_HANDLERS` |
| `_academy_for(offer, sheet, kind)` | `world/npc_services/effects.py` | Shared by TRAIN, the course and settle-obligation: the role's `faction_affiliation` (an authoring error message when none), and the owed-entrance-obligation refusal (skipped for settle-obligation, whose job is paying it) |
| `AcademyOfferApCostError` | `world/npc_services/effects.py` | Replaces `TrainOfferMisconfiguredError`. Raised when a TRAIN or SKILL_COURSE offer has a nonzero `ap_cost`, which the generic pre-dispatch charge would take on top of the handler's own AP |

*How acceptance works.* The first acceptance enrolls: it pays the coin (skipped when 0) to the
Academy's treasury and redeems one Golden Hare, once for the course, then runs the first session.
Each later acceptance of the same offer is a session costing `session_ap_cost` AP, rolled with
`perform_check_with_modifiers` against the course's `check_type` and `check_difficulty_level`. The
development is `floor(session_development x multiplier)`, where the multiplier is the
`TrainingOutcomeAward` row for the roll's outcome (the table technique training reads; no row or no
outcome teaches nothing), capped at `development_remaining`. It is applied through
`train_skill(..., stop_at_boundary=True)`: development that would run past an XP boundary stays in
the course, because the course was paid for up front, and the session after a breakthrough
continues it. A skill the character has no row for starts at 10 (`DP_BASE_LEVEL`). The enrollment is
stamped complete when `development_remaining` reaches 0. The AP is spent on any rolled outcome,
including a botch that teaches nothing.

*Teaching fit (slice 2 of #4659).* When the offer's role has `teaches_tradition`, `_course_terms`
(`effects.py`, which replaced `_course_ease`) resolves `student_fit(tradition, student_traits(sheet))` (the sheet's Major Gift and
the affinity of the resonance on its active GIFT thread for that Gift, then `teaching_fit`) and subtracts `course_ease(config)` from `check_difficulty_level` before the roll, with no floor (and adds an
outsider's extra difficulty, see "Which Traditions teach which skills"). The fit
changes the check only: the roll's outcome still decides the development gained. A role with no
Tradition is neutral for a skill no list governs. The menu price (`OfferPrice`) carries up to three lines for such a course:
`teaching_line` ("Taught in the manner of <Tradition>") and, when the learner fits,
`fit_line` ("Fits your <Gift> and its <Affinity> affinity. Sessions are easier for you.", or just the part
that fits; omitted when the fit's `course_ease` is 0, so staff zeroing both eases removes the claim) and,
under it, `outsider_line` ("Your Tradition does not teach this. Sessions are harder for you.", set only when the
course's skill is governed, her own Tradition does not teach it and `other_tradition_course_difficulty` is above 0;
a separate string because a student can be an outsider and still have a Gift that fits).
The menu (`serialize_npc_session_state`) reads the student's traits once and resolves one fit per
teaching Tradition (`_menu_teaching_fits`, a local dict passed down), not one per offer, and reads her own
Tradition once per menu for the outsider line (`_menu_teaching_context`). All three ride `OfferPriceSerializer`,
`NPCInteractionDialog` shows them and telnet `hire` prints them.

*Refusals charge nothing.* Every refusal is checked before anything is charged, in this order:
debt or no Academy (`_academy_for`), then (under the AP pool lock) already trained in this course
this game week, when enrolling the trainer's Tradition no longer teaching a governed skill (`_refuse_closed_course`),
the skill parked at an XP boundary (19, 29, 39, 49), short of AP, and when enrolling
short of coin (the same `enforce_can_afford_training` check TRAIN uses) or of a Hare. One session per
course per game week, across enrollments (a course finished this week and retaken waits for the next
week); the week is recorded on the enrollment (`last_session_week`) rather than as an offer
cooldown, because `resolve_offer` writes a cooldown even when the handler refuses. The Unbound
drawback's +50% surcharge on magic learning is not read: a character without formal training never
pays more to train.

*Trainer menu price line.* `InteractionOfferSerializer.price` (`OfferPriceSerializer`: `ap`,
`coppers`, `golden_hares`, `per_session_ap`, `development_remaining`, `development_total`,
`training_points`, `teaching_line`, `fit_line`, `outsider_line`, `display`) is built per offer by `_offer_price` into the frozen `OfferPrice`
dataclass (`world/npc_services/types.py`), and `format_offer_price` writes the one line the web menu
(`NPCInteractionDialog`) and telnet `hire` both print. It is null for every kind but SKILL_COURSE and
TRAIN. A course not yet taken reads "Enroll: 2s · 1 Golden Hare · 6 AP a session, the first one
now"; once enrolled, "Next session · 6 AP · 1200 of 1500 left", or "Next session next week · 6 AP ·
1200 of 1500 left" when her open enrollment's `last_session_week` is the current game week (read with
`GameWeek.get_current()`, never bootstrapped by a menu read; the flag is `OfferPrice
.next_session_next_week` and only changes `display`). TRAIN reads "2g 5s · 1 Golden Hare ·
5 points of training or more, paid in AP": TRAIN charges no AP on acceptance, and
`TrainOfferDetails.learn_ap_cost` is the training meter's base (the gift multipliers in
`charge_and_learn` can raise it), not AP charged at acceptance.

*Admin.* `SkillCourseOfferDetailsAdmin` draws the fields in the demo's order (Offer, Skill, Sold by,
Total development, Session development, Session AP cost, Coin cost (coppers), Check type, Check
difficulty) with two read-only derived rows: the skill's category beside Skill ("Derived,
read-only: category Magic.") and Sold by, the offer's role and its house ("Academy Trainer, for
Shroudwatch Academy.", or "(no house)"). Any skill may be picked. `NPCServiceOffer.ap_cost`'s help
says it must stay 0 on TRAIN and Skill Course offers. A read-only `SkillCourseEnrollmentAdmin` lists
who is taking which course.

*Verified by.* `src/integration_tests/test_tradition_training_journeys.py` (the Tradition list, the
stance sync, the draft detail, refused Magic points, finalize to the sheet, a schooled character's
cast rolling her Path's Magic skill at the floor beside a self-taught one's at 0) and
`src/integration_tests/test_academy_skill_course_journeys.py` (enrolling, refusals that charge
nothing, sessions per outcome, boundaries, the trainer menu over telnet and the web, the outsider line and
roll, the Tradition refusals), `src/integration_tests/test_earning_your_keep_journeys.py` (`train skill add` on a
Magic skill), `src/integration_tests/test_traditions_teach_journeys.py` (the weekly run, the prodigy, staff
ticking skills in the admin) and `src/integration_tests/fuzz/test_traditions_teach_properties.py` (one property
per rule); rows in `docs/testing/journeys.md`.

### Covenant-Role Blend Power Term (#2529, ADR-0149) [BUILT & WIRED]

`_derive_power` (cast power resolution) sums a list of independent power-term providers
registered in `world.magic.services.power_terms._PROVIDERS`, each `(PowerTermContext) ->
int`. `covenant_role_blend_power_term` is the always-on **Layer 1** baseline for
`covenants`' four-layer vow-power model (see `docs/systems/covenants.md`'s "Vow power,
four-layer model" and ADR-0149): for every `character.covenant_roles.currently_engaged_roles()`
row, it adds `level_width × role.blend_weight_for(technique.archetype_alignment)
× CovenantRoleBlendConfig.multiplier_tenths / 10`, floored at 0 when the technique or
character has no engaged role. `level_width` is one CHECK level's width at the rung
(`thread_rung`) of **that role's own vow thread** (#5093, ADR-0149 amendment):
`vow_thread_level(sheet, role)` reads the character's live COVENANT_ROLE thread on the role's
anchor from the cached `character.threads` handler (0 when she has none), and
`vow_thread_width(thread_level, table=None)` (both in `world.magic.services.threads`) turns that
level, or the first rung when it is lower, into the width: a vow's strengths count from the day it
is sworn (#5967). It is 0 on a database with no CHECK baseline rows.
Her other threads (TECHNIQUE, GIFT, SANCTUM, ...) add nothing to vow power; they still feed
thread survivability through its own flattening sum, which is unchanged. `CovenantRoleBlendConfig` (pk=1 singleton,
`get_covenant_role_blend_config()`, lazy-created) holds the tunable
`multiplier_tenths` (default 10 = ×1.0). Kept as its own provider (not folded into an
existing term) so the contribution stays attributable in cast breakdowns — Layer 4's
presentation contract (#2536 slice 1, ADR-0151, now built — see "Vow Situational Power
Term" below) shows "this much came from your vow" as a distinct announced line.

### Covenant-Role Technique Specialty Power Term (#2443, ADR-0149 amendment) [BUILT & WIRED]

`covenant_role_specialty_power_term` is another always-on `_PROVIDERS` entry — **Layer
2** of `covenants`' four-layer vow-power model (see `docs/systems/covenants.md`'s "Vow
power, four-layer model" and ADR-0149's 2026-07-20 amendment). It rewards a vow for
casting techniques that match what the role specializes in, keyed on the shared
`TechniqueFunction` vocabulary (`constants.py`, 15-value `TextChoices`, `STRIKE` and `MEND`
added by #4581, also consumed by Layer 4's situational perks, #2536, and by vow added
effects, #4581) rather than the coarser SWORD/SHIELD/CROWN axis
Layer 1 reads.

For each of `character.covenant_roles.currently_engaged_roles()`, the term collects
`covenants.CovenantRoleTechniqueSpecialty` rows from the anchor role **plus** the
resolved sub-role's own rows when it differs (both role ids go into one lookup), filtered
to functions the cast technique counts as (`technique_functions.functions_of`: its staff tags,
plus `PERCEPTION` when it applies a magical sight, #5403), and sums
`level_width × row.multiplier_tenths / 10` per matching row, with `level_width` the CHECK
width at the rung of the vow thread on that row's role anchor (#5093; a sub-role's row reads its
parent's thread). Returns 0 when the technique counts as no function, no role is engaged,
or no specialty row matches. **Sub-role rows ADD to the anchor's — they are never
normalized away** — the opposite of the anchor-only rule
the blend weights use; a promoted (specialized) member reads as
strictly more specialized than an unpromoted one.

### Vow Situational Power Term (#2536 slices 1 & 3, ADR-0151/ADR-0153) [BUILT & WIRED]

`vow_situational_power_term` is a conditional `_PROVIDERS` entry — **Layer 4** of
`covenants`' four-layer vow-power model ("the point of vows", see
`docs/systems/covenants.md`'s "Layer 4: Situational Perks" and ADR-0151). Unlike Layers
1-2 (always-on), this term is 0 unless a `POWER_BONUS` `VowSituationalPerk` actually fires
for the cast — see `world.covenants.perks.services.applicable_perks` for the full
beneficiary/situation resolution.

`PowerTermContext` gained two optional fields for this term (both defaulted so every
existing constructor is unaffected): `situation_ctx` (the live resolution context — a
`CombatRoundContext`, `world/combat/round_context.py`, when the cast resolves inside
combat; `None` for a standalone/non-combat cast) and `target_sheet` (the cast's primary
target's `CharacterSheet`, resolved by `world.combat.services._resolve_primary_target_sheet`
on the combat round path — `None` for a targetless cast, an NPC-only opponent with no
linked `CharacterSheet`, or a non-combat cast). `situation_ctx` is threaded from the combat
cast path (`resolve_combat_technique`) and from clash (`commit_to_clash`); `target_sheet`
is threaded from the combat round path only (clash contributions have no explicit target
concept yet, so target-keyed situations correctly read `False` there, same as any other
targetless cast).

Guards: no technique → 0 (perks are cast-scoped); no engaged covenant role on the caster →
0 (a cheap exit that never skips a case `applicable_perks` would otherwise have fired,
since `applicable_perks`'s own ally-candidate path also requires the subject to hold at
least one engaged role before a mate's group-beneficiary perk can reach them). When perks
fire, the term sums, per firing, `magnitude_tenths / 10 ×` one CHECK level's width at the rung of
the **holder's** vow thread (`sum_potency_scaled_magnitudes`; int-truncated after summing in
`Decimal`, the same arithmetic Layers 1-2 use). A covenant mate's perk helping the caster is
sized by the mate's thread, never the caster's, and a holder with no vow thread adds 0 (#5093) and calls `announce_fired_perks` (the presentation-contract seam, see
`docs/systems/covenants.md`) exactly once, since `_derive_power` calls this provider
exactly once per real cast resolution (`use_technique`'s single orchestration call).

**Attributability gap (documented, not fixed this slice):** the ledger's TERM-stage label
for this provider is one written name (`POWER_TERM_NAMES`,
`VOW_TERM_NAMES`), like every other multi-source provider in this file (`_derive_power`'s TERM loop labels once per
provider, not once per return value) — a cast boosted by two different firing perks shows
one summed "vow perks with <vow> engaged" line, not two named lines. The per-perk name reaches
the player through `announce_fired_perks`'s dual-dispatch line instead, which is where
ruling 1's "loud, visible moment" actually needs to land. See ADR-0151 for the reasoning.

`CHECK_BONUS`'s parallel seam lives in `world.checks.services._situational_perk_check_bonus`
(`docs/systems/covenants.md` covers the shared delivery contract) — `perform_check` gains
an optional keyword-only `situation_ctx` parameter, `None` by default (byte-identical to
every pre-#2536 call site; existing checks tests pass unmodified as the proof), scoped by
each fired perk's `check_type` (null = any check).

**Slice 3 additions (ADR-0153):** the fired set is filtered through `perk_scope_matches`
before scaling — `battle_action_kind` is `POWER_BONUS`'s only valid scope column
(`mission_category`/`mission_template` are `CHECK_BONUS`-only, `clean()`-enforced), read off
`ctx.situation_ctx.battle_action_kind` via an `isinstance(ctx.situation_ctx, SituationContext)`
type check — an ordinary combat `CombatRoundContext` (or `None`) is not a `SituationContext`, so
every battle_action_kind scope column simply no-ops outside a Battle warfare cast (the only
caller that threads a real `SituationContext` through as `PowerTermContext.situation_ctx`, via
`BattleTechniqueResolver`/`resolve_battle_technique`, `world/battles/resolution.py`). This
provider also runs one **dormant pass** (`dormant_perk_firings`/`announce_dormant_perks`, ruling
2's "loud OFF state") BEFORE the "subject has an engaged role" early-exit above — a subject
whose entire vow is disengaged has no engaged role at all, which is exactly the case the dormant
pass exists to catch; it reads the same cached `covenant_roles` handler list that guard does, so
running it first costs no extra query either way.

### The Damage Identity — Bounded Team-% Lane, Vow-Keyed Stacking, Smooth Execute (#2643, ADR-0158) [BUILT & WIRED]

The ratified composition (lore repo `design/covenant-vows-consolidated.md` §5): team
damage = Strike's bases (execute-scaled) × Uplift's team-wide % × Undermine's
enemy-side %. This slice builds the two percent lanes' bound + pricing + stacking and
the execute ramp; Strike's own base-damage/intensity-coefficient authoring is unchanged.

**The bounded team-damage-percent lane — the ONLY buff-multiplier lane, forever
(ADR-0158, the EQ2 lane guard).** A dedicated `mechanics.ModifierTarget` row named
`team_damage_percent` (same `"power"` category as the legacy `power_multiplier`
target, so `_get_power_targets()` picks it up for free; seeded idempotently via
`world.mechanics.factories.ensure_team_damage_percent_target()`, called from
`seed_magic_dev()`) is read as its own SEPARATE lane inside
`_apply_power_multiplier_stage` (`world/magic/services/techniques.py`). The lane's
summed delta runs through vow-keyed diminishing returns (below), clamps to
`±magic.constants.TEAM_BUFF_LANE_CAP_PERCENT` (default 50), and is folded into the
SAME single `builder.multiply` call as the legacy `power_multiplier` aggregate —
`total_delta = lane_delta_clamped + legacy_delta` — never a second multiplicative
stage. Pre-existing `power_multiplier` sources (Audere/Audere Majora, #636) are
intentionally left OUTSIDE the band for this issue's scope; folding them into the
bounded lane is flagged future within-lane tuning, not a #2643 requirement.

**Power buys the percentage, priced against the buffed/debuffed target's level.**
A lane condition is authored `ConditionModifierEffect(modifier_target=
team_damage_percent, value=1, scales_with_severity=True)`. At apply time (both cast
paths, via the shared `world.magic.services.condition_application
.apply_technique_conditions` seam) `world.conditions.services.priced_percent_severity`
computes `severity = clamp(round(effective_power * PCT_PER_POWER_TENTHS / 10 /
max(1, target_level)), 1, TEAM_BUFF_LANE_CAP_PERCENT)` and that becomes the
`ConditionInstance.severity` — overriding the row's own authored severity formula for
that one row. `target_level` resolves generically for whoever the condition lands on
(the lane works for an ally BUFF as easily as an enemy DEBUFF — Undermine can author
a `value=-1` row targeting ENEMY): a PC target reads `CharacterSheet.current_level`;
a `CombatOpponent` target reads its pseudo-level from `combat.constants
.OPPONENT_TIER_LEVEL` (SWARM 1 / MOOK 2 / ELITE 4 / BOSS 6 / HERO_KILLER 8 —
flagged judgment-call seeds, not measured content); an unresolvable target defaults
to level 1.

**Vow-keyed stacking (diminishing returns within a vow, full stacking across vows).**
`conditions.ConditionInstance.source_vow` (nullable FK → `covenants.CovenantRole`,
`SET_NULL`) is stamped once per apply-time batch from the applier's engaged-vow
anchor: the FIRST of `character.covenant_roles.currently_engaged_roles()`, resolved
to its ANCHOR (`parent_role` when the engaged role resolved to a sub-role, else the
role itself — never the resolved sub-role). Resolution helper:
`world.conditions.services._resolve_source_vow_anchor`; wired into both
`apply_condition` and `bulk_apply_conditions`. The lane's read
(`world.magic.services.techniques._team_lane_delta`, backed by
`conditions.services.get_condition_modifier_vow_contributions`) groups per-instance
contributions by `source_vow_id` (a `None` group — no engaged role at apply time — is
its own group like any named vow) and runs them through the pure function
`world.magic.services.techniques.vow_keyed_diminished_total`: within one vow,
contributions sort descending and weight 100% / 50% / 25% / 25%...(4th+ all ×0.25,
no further decay); distinct vow groups stack FULLY against each other — the
mechanical reward for multi-vow synergy over one-vow spam. `ConditionInstance
.source_vow` is surfaced to the UI as `source_vow_name` on `ConditionInstanceSerializer`
(`world/conditions/serializers.py`) — an armed team-damage-percent buff's vow
provenance is visible on an ally before casting.

**Enemy-side bound (Undermine's other expression).** The pre-existing
condition-driven `ConditionDamageInteraction.damage_modifier_percent` lane —
summed across every matching row in `process_damage_interactions` and applied as a
final percentage multiplier in `world.combat.services
._apply_condition_damage_interactions` — is clamped to
`±combat.constants.ENEMY_LANE_CAP_PERCENT` (default 50) before it multiplies net
damage. The clamp bounds only the live damage APPLICATION; an individual authored row
may itself exceed the band, and the unclamped sum still reports on the raw
`DamageInteractionResult`.

**Defense piercing (#4575).** `AbstractDamageProfile` shares three authored
controls across technique, draft, variant, thread perk, miracle and vow-added-effect damage rows:
`ignores_soak` (false), `resistance_shift` (nonnegative points, 0) and
`bypasses_wards` (false). The builder API and draft publication preserve them.
Since #5424 each is read as a level: `ignores_soak` gives the hit no toughness mitigation
(no unarmored damage bonus), `resistance_shift` takes that many points, at the target's level
width, off its toughness for the hit (`resistance_shift_levels`), and `bypasses_wards` makes the
hit skip the barrier pool (`wards_bypassed`) and the cast-wide ward contest, so damage and
associated conditions pass together. Other success checks still apply. Effect summaries show the authored
per-hit properties and whole-technique ward scope. See
[Combat Defense Composition](COMBAT_DEFENSES.md#authored-defense-piercing-4575).

**Weapon techniques are cast into a Strike (#5026, ADR-5026-A).** A technique with a
damage profile that sets `uses_equipped_weapon` (`Technique.enchants_strike`) is a weapon
technique: it is cast into a basic Strike from the Strike's "Enchant with" row and is refused
in the plain focused slot (`ActionDispatchError.CAST_INTO_STRIKE`). The cast is paid through
`use_technique` on every attack, hit or miss (deficit and Soulfray as any cast; never refused
for lack of anima). Its technique roll (cast check, technique skill, combat pull, unopposed)
sets the additions: a to-hit line from `Technique.strike_to_hit_size` (a `ModifierSize`,
valued on the TO_HIT lane at the cast level, as a sized buff is) and each typed damage part
(the profile's own `damage_size` read as a share of a level at the technique roll's grade, and
the technique-scoped damage modifiers). The weapon's damage stays the
weapon's, dealt as the weapon's own type; a typed weapon profile no longer turns it into the
profile's type, and an untyped one still joins it. Outside a Strike (a Charge, a waiting
strike, a vow or thread perk profile) a typed weapon profile deals the weapon's part as a hit
of its own (`CombatTechniqueResolver._apply_weapon_part`). See
`world/combat/services/declarations/enchanted_strike.py`.

**Smooth execute.** `AbstractDamageProfile.execute_missing_health_multiplier`
(Decimal, default 0 — a no-op on every technique unless authored otherwise) scales a
landing hit's damage by `1 + multiplier * missing_health_fraction`, computed off the
TARGET's PRE-hit health (never the post-hit value — no recursion, and a second hit in
the same exchange correctly compounds off whatever the first hit left behind). Applied
at both `world.combat.services.apply_damage_to_opponent` and
`apply_damage_to_participant` via the shared `_apply_execute_multiplier` helper — the
opponent seam is threaded from a live caller (`CombatTechniqueResolver
._apply_profiles_to_target`, where the resolving damage profile is already in hand,
reading the profile's `damage_size` as the other damage reads do); the
participant seam accepts the same kwarg and is unit-tested directly, since combat
technique damage in this codebase currently only ever resolves against
`CombatOpponent` targets, not PC `CombatParticipant`s — ready for PC-vs-PC technique
damage whenever that's wired.

### Sized technique buffs: a buff's level and size (#4594, ADR-4594-A) [BUILT & WIRED]

A technique's buff or debuff carries a **level** (from its cast) and a **size** (authored), and its
check modifiers read the check lane's value table (`docs/systems/checks.md`, "Modifier values, size
fractions, level baselines and the taper"). Only the check lane is wired; cast power, damage and the other lanes in #4551's
inventory join later.

- **Size** — `TechniqueAppliedCondition.modifier_size` (nullable `ModifierSize`; blank lets the
  condition's severity stand for the size, #6100) and `narrow_use` (bool). `clean()` refuses Paramount (only a
  vow's size step reaches it). The other applied-condition families (variants, drafts, thread
  perks, vow added conditions) cannot pick a size, so their severity stands for it.
- **Level** — `CastPowerLevel(min_power unique, level)` and
  `CastOutcomeLevelShift(success_level unique, level_shift)` (`models/modifier_level.py`, admin
  pages beside the power configs). `services/modifier_sizing.py`: `load_cast_level_table()` (two
  queries) returns a `CastLevelTable` whose `level_for(effective_power=, success_level=)` takes the
  highest power row at or below the cast, adds the outcome shift, and never goes below 1; a cast
  weaker than every row resolves no level. A success level with no shift row shifts nothing, except
  that one above Critical Success reads the nearest lower success level's row (#5381). `cast_strength(row, ...)` returns the (level,
  size) for one row: the cast's level, 1 for a cast weaker than every row, and the size a
  `TechniqueAppliedCondition` picked or None.
- **Stamping** — `apply_technique_conditions` loads the table once for a cast that lays conditions, and
  `_build_bulk_applications_for_row` puts `modifier_level` / `modifier_size` on each
  `BulkConditionApplication`; `bulk_apply_conditions` stamps them on the `ConditionInstance`.
  Passive techniques (`combat/services/damage/passive_techniques.py`) pass the
  level their technique's intensity gives. The target's level is never read.
- **Vow size step (#4747, ADR-4747-A)** - when a row is sized, `apply_technique_conditions` also
  calls `caster_vow_step(source_character, technique) -> VowStep | None` once per cast. Its
  vow is her first engaged role (the one `_resolve_source_vow_anchor` stamps as `source_vow`);
  it steps when that role, its resolved sub-role or its anchor has a
  `CovenantRoleTechniqueSpecialty` for one of the technique's function tags. `VowStep.level`
  is the rung (`thread_rung`, whole steps of 10 levels) of her COVENANT_ROLE thread on the
  anchor, never capped by the buff's own
  level, so a weak cast from a deep vow steps at the vow's depth. `VowStep.tenths` is the
  matching row's `multiplier_tenths` (the larger when two rows match), times
  `SecondaryVowConfig.potency_tenths / 10` (rounded half up) for a secondary vow. None when
  there is no match, thread, level or share. The pair rides `BulkConditionApplication` onto
  `ConditionInstance.modifier_vow_level` / `modifier_vow_tenths` through
  `_stamp_strength` (a re-application keeps the stronger pair, by level then tenths).
  Each modifier of the instance then adds the scaled size step as an untapered `vow_part`
  (`docs/systems/checks.md`). Points only: no outcome floors or ceilings. Note the specialty's
  multiplier also adds cast power (`covenant_role_specialty_power_term`), so a vowed buff
  usually lands at a higher `modifier_level` too.
- **Admin size check** — `applied_condition_size_warnings(technique)` returns plain warnings, shown
  by `TechniqueAdmin.save_related` as admin messages (never a refusal): a technique whose only
  payload is the buff should size it Large; one with other payload rows (damage, other
  conditions, capability grants, removals, treatments) at most Moderate; `narrow_use` allows one
  step more, up to Exceptional; and a sized condition with no `ConditionCheckModifier` warns that
  its size has nothing to act on yet.
- **Tuning** — the Checks panel of the tuning dashboard has a modifier pile: N equal buffs of a
  level and size on a character at the level baseline, plain and tapered, with ranks and
  whole-rank odds (`web/admin/tuning/checks_analytics.py` `compute_modifier_pile`). Required
  content lists the five tables as TUNING rows.

### Targeting Model (#1321) [BUILT & WIRED]

Standalone casts now validate targets, resolve AoE expansion, apply conditions, and route
consent based on behavioral impact rather than blanket benign/hostile.

Whether a technique is hostile is read from its payload rows only. `EffectType.base_power` is a
magnitude knob and is not consulted (ADR-0281). A technique can also require a property on
its target (`Technique.target_prerequisites`); see `src/world/magic/REFERENCE.md`,
"Property-gated targeting precondition".

**`ConditionCategory.alters_behavior`** (new boolean, default `False`) — marks behavior-altering
condition categories (compulsion, charm, fear) as distinct from capability/stat conditions.
Lives on `world/conditions/models.py:ConditionCategory`.

**Targeting services** (`world/magic/services/targeting.py`):

| Function | Purpose |
|----------|---------|
| `derive_target_relationship(technique) -> ConditionTargetKind` | ENEMY if hostile (damage, an ENEMY condition or removal, or a morale row, #4619; it only lands on opposing combatants); ALLY if any applied, removed or **treatment** row has `target_kind=ALLY`; ENEMY if a treatment row targets an enemy (stabilising a downed foe is aimed at an adversary without being hostile); else SELF. Treatments joined in #3682 - a technique whose only payload was an ALLY treatment derived SELF, and the SELF branch of `_check_relationship` then refused to let the authored heal name its ally. Reads the technique's `cached_*` payload lists rather than its own `.filter().exists()` queries (#2898). Exactly one relationship comes back, so a technique whose payload rows disagree gets a guess - see `technique_relationship_is_ambiguous` below. |
| `validate_cast_target(*, technique, initiator_persona, target_personas)` | Raises `InvalidCastTarget` on cardinality or relationship violations |
| `resolve_targets(*, technique, initiator_persona, supplied_personas) -> list[Persona]` | Expands target_type to concrete personas: SELF→caster; SINGLE→one; AREA→everybody else the caster can see in the room (the caster alone for a SELF relationship); FILTERED_GROUP→the picked people, herself included unless the technique is aimed at enemies. Who she can see is `actions.inputs.shapes.PersonSeen`, the rule behind the target picker and `GET /api/actions/characters/<id>/people-here/`, so who is offered and who is reached are the same (#5774): somebody who has not posed is reached, somebody who has left or is hidden from her is not, and a masked person is reached as the face they wear |
| `personas_out_of_view(initiator_persona, picked) -> list[Persona]` (#5774) | Those of `picked` the caster cannot see here now. `request_technique_cast` refuses a cast with `CANNOT_SEE_THEM_MESSAGE` when there is one, one target or several, before any anima is paid. It also refuses a hostile AREA cast, because only a fight resolves harm to a whole room |
| `protective_condition_and_flavor(technique) -> tuple[ConditionTemplate, str] \| None` (#2207) | Classifies a technique's reactive-trigger handler into `barrier`/`blink`/`redirect` by walking `condition_applications → condition.reactive_triggers → flow_definition.steps` (one batched Prefetch query); returns the matched `ConditionTemplate` too, since combat's guardian resolution needs its `reactive_anima_cost`. No new authored field — derives from the existing effect-palette data. |
| `protective_flavor(technique) -> str \| None` (#2207) | Thin wrapper over `protective_condition_and_flavor` returning only the flavor string; used by `declare_interpose`'s declaration-time gate (combat, `world/combat/services/`) |

**`PlayerAction.reactive_anima_cost` / `CastableTechniqueSerializer.reactive_anima_cost`** (#3573)
both carry the protective condition's flat fee (`ConditionTemplate.reactive_anima_cost`), resolved
from the same `protective_condition_and_flavor(technique)` call `protective_flavor` and the
guardian resolution already make (`actions/player_interface.py`'s `_combat_actions` for
`PlayerAction`; `world/scenes/action_serializers.py`'s `CastableTechniqueSerializer.
get_reactive_anima_cost`, one call per row, for the standalone-cast list) - `None` when the
technique carries no protective handler. `AvailableEnhancement` does NOT carry this field: the
technique-enhancement commit path (`create_action_request` -> `_resolve_enhanced_action` ->
`use_technique`) never calls `apply_technique_conditions`, so an enhancement can never mint the
condition a ward consent would attach to (tried and reverted in #3573's Task 6 fix round).

Three consent surfaces read `reactive_anima_cost` before offering "hold this ward into Soulfray"
(consent must ALWAYS be available, not gated behind an active Soulfray warning):
- **Guard control** (`YourTurn.tsx`, combat) - `guard-soulfray-toggle`, fee + current anima shown;
  `useGuardMutation`'s `confirmSoulfrayRisk` rides straight into `InterposeAction.execute`'s
  `confirm_soulfray_risk`, which Task 4's `declare_interpose`/guardian resolution reads directly.
- **Focused cast card** (`YourTurn.tsx`, combat) - `cast-ward-soulfray-toggle`, shown only when no
  active Soulfray warning already surfaces `SoulfrayAcceptGate` (whose acceptance covers both).
- **Standalone cast panel** (`ActionPanel.tsx`'s `castableTechniques` list, out of combat) -
  `cast-ward-soulfray-toggle`, sends `soulfray_consented: true` via `castTechnique` ->
  `TechniqueCastCreateSerializer.soulfray_consented` (`world/scenes/action_serializers.py`) ->
  `SceneActionRequestViewSet.cast` -> `request_technique_cast`'s `soulfray_consented` kwarg,
  threaded explicitly through `_route_immediate_cast`/`_route_filtered_group_cast`/
  `_route_other_pc_cast` into `_resolve_and_pose_cast`. This is the REAL integration point for a
  standalone ward cast (e.g. party wards): unlike the enhancement path, it does apply conditions.

**Web cast consent is explicit, not derived** (#3573 fix round): `request_technique_cast`'s
`confirm_soulfray_risk` defaults `True` on the web path (the telnet-only soulfray halt/accept
offer, `world.magic.offer_handlers.SoulfrayPendingHandler`, must never block a web cast), and
`_resolve_and_pose_cast` derives `soulfray_consented` from `confirm_soulfray_risk` when
`soulfray_consented` is left `None`. Before this fix, `SceneActionRequestViewSet.cast` never
passed `soulfray_consented` at all, so EVERY web-cast ward was silently stamped consented. The
view now reads `soulfray_consented` from the serializer (`default=False`) and always passes it
explicitly, bypassing the derivation on the web path only - every other caller (telnet's
`CastTechniqueAction`, `offer_handlers.py`'s accept-soulfray re-dispatch, `compulsion.py` (formerly `berserk_compulsion.py`),
`clash.py`, `battles/resolution.py`) still omits it and keeps the old derived behavior unchanged.

**Telnet** (`commands/combat.py`'s `CmdDeclareTechnique`) - a trailing `soulfray` keyword on
`cast`/`declare` (mirrors `combat interpose ... soulfray`, #3573 Task 1) sets
`confirm_soulfray_risk=True` via `_inject_cast_mode_kwargs`, pre-consenting and skipping the
separate "accept soulfray"/"decline soulfray" offer prompt that would otherwise gate a cast made
while the caster has an active Soulfray stage.

**Reactive protections and Soulfray (#3573).** Consent is captured before a reaction ever
fires, never at fire time, since a reaction fires inside someone else's resolution:
`declare_interpose`'s `confirm_soulfray_risk` for a declared technique-guardian interpose
(`CombatRoundAction.confirm_soulfray_risk`), or `ConditionInstance.soulfray_consented`
stamped at cast time (via `bulk_apply_conditions` -> `_ApplyConditionParams` ->
`_create_instance_from_context`, from both `apply_technique_conditions` and
`apply_perk_conditions`) for a standing ward. Three seams read that consent and
branch on it - unconsented is unchanged (fizzle or lapse); consented debits through
`deduct_anima(lethal=encounter.is_lethal)` (glut-first, deficit-capable) and accrues
through `world.magic.services.soulfray.accumulate_soulfray`, the SAME function
`use_technique`'s step 7 calls, so a guardian or ward-holder running dry accrues Soulfray
the way a caster does: `_try_technique_interpose` (declared interpose fire),
`_try_spend_reactive` (a Barrier/other reactive-condition fire, `effect_handlers.py`), and
`drain_reactive_upkeep` (per-round upkeep drain, via `_debit_ally_paid_upkeep`/
`_pay_upkeep`). `_try_technique_interpose` and `drain_reactive_upkeep` always run
inside a known `CombatEncounter`, so their lethal clamp is just `encounter.is_lethal`.
`_try_spend_reactive` can fire with no encounter in scope at all (a standing ward held
outside combat), so it derives lethal from the bearer's own live COMBAT engagement via
`active_combat_engagement_for` instead - `None` (no live COMBAT engagement) now falls
through to `lethal=False` (#4098 fix round 2, owner ruling: Soulfray can kill only in a
combat encounter). Before #4098 the no-engagement case fell through to `lethal=True`,
exactly backwards: it let a reactive fire with no combat at all draw a life-force
deficit. A consented deficit
fire narrates distinctly (`_broadcast_commitment_line`): "tears at their own soul to hold
the line over {ally}" for an interpose, "bleeds soul to keep the ward on {bearer}" for
upkeep. See ADR-0255 (amends ADR-0118).

**Cast routing** (in `world/scenes/cast_services.py:request_technique_cast`):
- Hostile → `seed_or_feed_encounter_from_cast` (combat); PENDING only when it would pull an
  unacknowledged target into a high-risk fight (#777).
- Benign → resolves immediately, including on other PCs. A behaviour-changing condition the
  cast carries does not hold the cast: it lands held on another player character until she
  answers (ADR-5347-C, "A held nudge" below), and an AREA or FILTERED_GROUP cast carrying one
  resolves like any other.
- **Allegiance renewal is a cast, never a fight (#4091, ADR-4091 Decision 9).** A pure
  allegiance technique (charm/turn/calm: no damage profile, no removed conditions, every
  applied condition sets allegiance) re-cast on a target the caster already holds routes
  through the ordinary immediate-cast path (`is_allegiance_renewal`,
  `world.magic.services.hostility`) even though the same technique aimed at a fresh target is
  hostile (its condition rows target `ENEMY`). Striking first on a fresh target still opens a
  fight as usual; renewal only applies when the caster's own active hold on that exact target
  is already there.
- **Any benign cast that affects an ACTIVE combatant** seats the caster in
  that combatant's encounter (#2226, ADR-0119) — via
  `seat_caster_for_benign_intervention`, called post-resolution on the immediate
  path. Risk acknowledgement is automatic.

### Cast at a volatile object (#4154, ADR-4154-A) [BUILT & WIRED]

In a fight a technique can be aimed at a volatile object (an object whose `Property` has a
`PropertyDetonation`, `docs/systems/mechanics.md` "Volatile objects") instead of an
opponent. The object is the cast's one target: naming an opponent or ally beside it is
refused (`VOLATILE_TARGET_CONFLICT`).

- **What can be a target** - `refuse_unsettable_volatile_target`
  (`world/combat/services/detonation.py`) refuses a declaration unless the object is in the
  fight's room, is volatile, has a spot, the technique itself grants a capability
  (`TechniqueCapabilityGrant`) with an `Application` on the object's property
  (`techniques_that_set_off`), and the technique's reach covers the object's spot.
  An object out of reach refuses with `TARGET_OUT_OF_REACH`; every other failure refuses
  with `VOLATILE_TARGET_INVALID`, whose line names them: "<technique> cannot be used to set
  off <object>." A capability the character gets from a trait or condition is not the
  technique's, and sets the object off by its own door. The focused pull checks the object
  the same way before the pull is committed.
- **Where it is stored** - `CombatRoundAction.volatile_object_target` (nullable FK to
  ObjectDB, `SET_NULL`, `# noqa: OBJECTDB_FIELD` because a GM can stage a property on any
  object). The reach is checked at declaration and again at resolution
  (`finds_no_one_in_reach` fizzles the cast when the spot has left reach). An object
  already gone (`volatile_target_of` returns None) does not fizzle the cast: it resolves
  and the setter is told "<object> has already gone up.". `CombatRoundAction.clean` allows
  at most one of an opponent, an ally or an object. Every
  declaration writer goes through `upsert_round_action`
  (`world/combat/services/declarations/round_action.py`), which clears the object, so a
  Charge or Strike declared after a cast at oil never sets the oil off. A rider that keeps
  the main action (a Rally) does not come through it.
- **Damage** - `CombatTechniqueResolver._set_off_volatile_object` runs the cast's check as
  usual. On success level 1 or more it calls `detonate_volatile_object` with
  `pool_damage=False`; each caught enemy takes the cast's own per-target damage (damage
  level, target property bonus, impact grade share, through
  `_apply_profiles_to_target`) times `PropertyDetonation.amplify_percent` / 100 before that
  enemy's soak and resistance (`apply_damage_to_opponent`). Every enemy takes the full
  amount; it is not divided. The charge bonus never applies. A technique that uses the
  equipped weapon is a strike, not a cast (`cast_into_strike`), so it cannot be aimed at an
  object and the weapon part is never part of a set-off. The pool's tier is picked by the
  cast's outcome and its DEAL_DAMAGE effects are skipped. A failed cast pays its cost,
  posts its ordinary failure line and sets nothing off.
- **Report** - The room line reads "<persona> sets off <object> with <technique>: <n>
  enemies caught." ("1 enemy caught." for one); a viewer the cast's concealment hides the
  caster from reads "<object> goes up: <n> enemies caught." The resolver returns the damage results, so spectacle counts the blast like any
  cast's damage.
- **Declaring** - The web action list carries `PlayerAction.volatile_object_options`
  (`VolatileCastTarget`: object id and name, spot id and name; built by
  `volatile_cast_targets`) for each technique that can be cast at an object in reach; the
  picker sends the chosen id as `volatile_object_target_id`
  (`actions/definitions/cast.py`). Telnet `cast <technique> at <name>` falls back to a
  volatile object in the room only for a technique aimed at enemies, and only when no
  opponent or ally answers to the name
  (`CmdDeclareTechnique._resolve_volatile_object_id`).

### Technique effect summary (#2898)

Every mechanical difference between one technique and another lives in four sibling
tables, and until #2898 none of them reached any player-facing surface. All four
technique payloads stopped at the `Technique` row — which is where the *least*
differentiation lives, since the authored catalog is near-uniform on `level`,
`intensity`, `control`, `anima_cost`, `reach` and `target_type`.

**The derivation** — `summarize_technique_effects(technique) -> TechniqueEffectPayload`
(`world/magic/services/technique_effects.py`; wire shapes in
`world/magic/types/technique_effects.py`). It reads `cached_capability_grants` /
`cached_condition_applications` / `cached_damage_profiles` / `cached_removed_conditions` /
`cached_treatments` (the fifth joined in #3682 - see below) and `cached_morale_effect` (#4619)
and **composes the two derivations that already existed** — `is_technique_hostile`
(`services/hostility.py`) and `derive_target_relationship` (`services/targeting.py`) —
rather than restating them. No model field is added: `Technique.target_type`'s own help
text records that relationship is derived, never stored.

The payload carries `relationship` / `hostile` / `target_type` / `reach` / `reach_hops` /
`arena` (`action_category`) / `anima_cost`, the five effect lists, `is_underspecified`,
and `summary` — the plain-words line, e.g. *"Cast on an ally, anywhere in the room, in the
physical arena. Costs 5 anima. Applies Guarded."* The sentence is authored server-side and
is byte-identical on the web and over telnet; clients render it, never re-derive it.

**Treatments and grants say what they are (#3682).** `TechniqueTreatment` was authorable
from #2668 and read by no display surface, no relationship derivation and no gap check, so
a technique whose only authored effect was a treatment described itself as having none —
it is the fifth list (`treatments`) and its own clause, *"Treats Bleeding."* A capability
grant is what one cast can do (#5503, ADR-5503): knowing the technique gives none of it.
The clause reads *"Grants: Flight."* (capability names capitalised; every technique is cast, so it does not say "when cast") and the frontend chip names the capability, capitalised.
From #3682 to #5503 a grant was standing possession, the clause read *"Knowing it grants
flight."* and the chip was labelled `Known:`.

**Ordering is authoring order.** The four payload models carry `Meta.ordering = ["pk"]`, so
a multi-condition clause reads in the order staff attached the rows — "Applies Burning,
Blinded and Slowed", every time. Without it the queryset is unordered and the same technique
renders a different sentence between two requests, which also makes any test asserting the
clause pass only by luck. Damage-type names are additionally sorted inside the damage clause.

**Caching.** `Technique.cached_effect_summary` holds the built payload on the row, so a
technique fetched by pk anywhere in the process answers every surface from the identity
map after one build. The same rule made three query-per-call derivations read the cached
lists instead: `is_technique_hostile` (3 queries, called up to 6× per cast path),
`derive_target_relationship` (2), and `Technique.is_lock_applying` (1). The `cached_*`
lists `select_related` their `condition` / `damage_type` / `capability` FKs so the display
walk costs nothing further. **Any path that writes payload rows must call
`invalidate_technique_payload_caches(technique)`** — `build_technique` and
`TechniqueAdmin.save_related` do.

**One serialized shape.** `TechniqueEffectSummarySerializer` (`world/magic/serializers.py`)
is embedded as `effect_summary` by all four surfaces, which keep only their own extras:

| Surface | Serializer | Also gained |
|---|---|---|
| Magic API | `TechniqueSerializer` | `action_category` |
| Character creation | `CGTechniqueOptionSerializer` | — (the block carries cost / reach / targeting / hostility, every one of CG's gaps) |
| In-scene cast list | `CastableTechniqueSerializer` | **`description`** — the list previously shipped numbers and no prose |
| Character sheet (web + telnet) | `TechniqueEntry` via `_build_magic_gifts` | — |

`CastableTechniqueSerializer.hostile` reads off the same summary, so the top-level flag
and the block cannot disagree.

**Telnet.** Bare `cast` is the cast list (it raised a usage error before);
`sheet/magic` prints the summary line under each technique. Both, and the web
`castable-techniques` endpoint, read `castable_techniques_for_sheet`
(`world/scenes/cast_services.py`) so the two faces of "what can I cast" can't diverge.

**Authoring gaps are reported, not guessed at.** A technique whose authored condition is a
*side effect* rather than its point derives the wrong relationship — a self-teleport that
applies Flanked to an enemy derives as enemy-targeted, silently, and looks correct (found
while authoring #2764). Authored data carries no signal separating the point of a technique
from a side effect, so an override would mean the stored field this system rules out, and a
heuristic would be a second silent guess. Instead:

- `technique_relationship_is_ambiguous(technique)` — the applied + removed + treatment
  rows carry more than one distinct `target_kind`, so the single derived relationship is a
  guess.
- `technique_is_underspecified(technique)` — no capability grant, no condition, no removal,
  no damage profile, no treatment, so relationship isn't derivable at all. Display renders this as "effects
  not yet catalogued" rather than a blank; 86 of 272 authored techniques were in this
  state. A capability grant clears the flag since #5503: a grant is what one cast does
  (ADR-5503).
- `technique_is_not_castable_standalone(technique)` (#3682) — the technique carries no
  `action_template`, so `request_technique_cast` refuses it with `TechniqueNotCastable` ("That cannot be done now.", #5647)
  and `castable_technique_links_for_sheet` filters it out of both the web and telnet cast
  lists, while `get_technique_options` still offers it as a valid CG pick and
  `compute_magic_errors` still accepts it. **A fact, not a verdict** — whether a technique
  is meant to be castable at all is an authoring decision, and no readiness policy is
  enforced off the back of it. All 306 authored techniques were in this state when it was
  added, which is exactly why it is *not* a `TechniqueAuthoringGap` member: folding it in
  would make gap membership mean "every technique" and bury the two gaps that are about
  unreadable authored data. `TechniqueAdmin` filters it in SQL
  (`action_template__isnull=True`) and shows it in the `Gap` column.

`technique_effect_authoring_gaps()` collects the first two; `TechniqueAdmin` surfaces all
three as the `Targets` / `Gap` columns and an "authoring gap" filter.
`derive_target_relationship`'s own answers are deliberately unchanged — it gates live cast
targeting.

**Shared condition application** (`world/magic/services/condition_application.py`):
`apply_technique_conditions(*, technique, success_level, effective_power, targets_by_kind, source_character, applied_condition_rows=None)`
— extracted from combat's `_apply_conditions`; used by **both** combat and standalone
cast paths. Callers build `targets_by_kind` before calling; the service iterates
`TechniqueAppliedCondition` rows and batches them via `bulk_apply_conditions`.
The optional `applied_condition_rows=` override was added in #1582 for the signature-bonus
seam (now the thread perk seam, #4458): when provided, those rows are applied instead of the technique's own condition rows;
when `None` (default), all existing callers are byte-identical.
`compute_severity` / `compute_duration_rounds` were relocated from `TechniqueAppliedCondition`
to `AbstractAppliedCondition` (pure upward move, no behavior change) so `ThreadPerkAppliedCondition`
rows can be passed through the same seam.
(`AppliedConditionResult` lives in `world/conditions/types.py` — the neutral condition
layer both combat and magic depend on; no deferred import needed.)

**AoE — combat** (`world/combat/models.py:CombatRoundActionTarget`):
New join table. For AREA and FILTERED_GROUP techniques, each targeted `CombatOpponent`
gets one row. AREA auto-expands to all active opponents; FILTERED_GROUP uses the
stored/supplied subset. Per-target damage + condition expansion happens in
`CombatTechniqueResolver`. SINGLE/SELF techniques leave this table empty and continue
to read `CombatRoundAction.focused_opponent_target`.

**Frontend** — the existing `TargetPicker.tsx` (multi-select capable) is driven by each
technique's `target_spec`, built by `_target_spec_for_technique_action` in
`actions/player_interface.py`. `TargetSpec`/`TargetType`/`TargetKind`
(all in `actions/types.py` and `actions/constants.py`) were **reused** — not reinvented.

**Scope notes:** standalone behavior-altering multi-target casts stay guarded by
`InvalidCastTarget` — per-target consent for multiple PCs is intentionally unsupported
(#1358 closed); hostile multi-target routes through combat's existing `CombatRoundActionTarget`
path. Magic checks use a single placeholder Arcana aspect; how `Aspect` should apply to
magic checks at all is an open design question (#1363).

### Language comprehension effects are not combat power (#4090)

The DE (damage-equivalent) pricing pipeline (`world/magic/services/technique_power_eval.py` and
its standalone siblings `condition_power_eval.py`/`capability_power_eval.py`, sharing the
row/technique-independent formula core in `de_valuation.py`, #3390, ADR-0239; see
[tuning.md](tuning.md) for the evaluator) prices a
`ConditionModifierEffect` as a bonus on the 1-100 combat roll. A language-comprehension bonus
(a `ModifierTarget` whose `target_trait.trait_type` is `LANGUAGE`) is not that, so it is excluded
rather than mispriced:

- `de_valuation.modifier_effect_shift(condition, *, severity, stack_count=1)` excludes any effect whose
  `modifier_target.target_trait.trait_type == TraitType.LANGUAGE`, alongside the pre-existing
  team-damage-percent-lane exclusion.
- `de_valuation.has_language_modifier_effects(condition, *, language_condition_ids=None)`
  reports whether a condition carries a language effect at all, including one authored on a
  STAGE, which `modifier_effect_shift`'s condition-level-only query would miss, so a staged
  understanding condition still reports "not combat power" rather than a silent zero.
  `condition_ids_with_language_effects(condition_ids)` is its batch sibling: one query up front
  for every condition id a loop will check, never one `has_language_modifier_effects` call per
  row (the #4090 review finding the batch form exists to fix).
- When a condition carries a language effect, `de_valuation.not_combat_power_valuation(condition)`
  reports the explicit `PayloadValuation(value=0.0,
  provenance=ValuationProvenance.NOT_COMBAT_POWER)` row instead of a silent gap, and the standalone
  condition evaluator (`condition_power_eval.py`) appends the `FLAG_NOT_COMBAT_POWER`
  (`"not_combat_power"`) flag. `technique_power_eval.py` appends the same flag to a technique's
  report whenever any of its valuations carries `ValuationProvenance.NOT_COMBAT_POWER`.

### Motif System

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Motif` | Character-level magical aesthetic; one per character, shared across all Gifts | `character` (O2O CharacterSheet), `description` |
| `MotifResonance` | Resonances in a motif | `motif`, `resonance` (FK to `Resonance`), `is_from_gift` |
| `MotifResonanceAssociation` | Links resonances to facets in a motif (cap 5 per resonance, `MotifResonanceLink.clean()`-enforced) | `motif_resonance`, `facet` |
| `MotifResonanceStyle` | Player binding of a `Style` to one of the character's motif resonances (cap 3 per resonance, `MotifResonanceLink.clean()`-enforced) | `motif_resonance`, `style` (FK to `items.Style`) |

`CharacterFacet` **[ABSENT]** — this table used to list it as "links characters to facets".
No such model or table exists; it was dropped in favour of Thread-on-Facet (see
`docs/architecture/items-fashion-mantles.md`), and a character's facets are reached through
`Motif → MotifResonance → MotifResonanceAssociation`. Verified against code 2026-09-11.

**Player-facing style binding (#2030) [BUILT & WIRED]:** binding a `Style` to a
claimed resonance is a normal player action, not admin-only. Service
(`services/motif_style.py`): `bind_motif_style(sheet, style, resonance)` (lazily
creates `Motif`/`MotifResonance` if absent; replace semantics on rebind; cap
enforcement delegates to `MotifResonanceLink.clean()`), `unbind_motif_style`,
`motif_style_bindings`. Exceptions (`exceptions.py`): `StyleResonanceUnclaimed`,
`StyleBindingCapExceeded`, `StyleNotBound`. Actions (`actions/definitions/
motif_style.py`, REGISTRY, `category="magic"`): `BindMotifStyleAction` /
`UnbindMotifStyleAction` / `ListMotifStylesAction`. Telnet: `CmdMotif`
(`commands/motif.py`, key `"motif"`, `motif bindstyle <style>=<resonance>` /
`motif unbindstyle <style>` / bare `motif`). Web: `MotifStyleViewSet`
(`views_motif_style.py`, `/api/magic/motif-styles/`), scoped to a specific owned
character by `?character_sheet=<id>` (`PlaysCatalogSheet`; required, 400 when missing,
404 when the requester may not play it). The Style catalog itself is a
separate read-only endpoint, `StyleViewSet` at `/api/items/styles/`
(`world/items/views.py`). This binding is what the coherence walker
(`passive_motif_style_bonuses` in `world/mechanics/services.py`, wired into
`equipment_walk_total`) and the peer style-presentation endorsement
(`create_style_presentation_endorsement` in `services/gain.py`) already read —
#2030 only added the authoring surface; the consumer-side wiring predates it. See
`src/world/magic/CLAUDE.md`'s "Motif System" section for the full coherence-walker
detail.

**Player-facing facet binding (#5021) [BUILT & WIRED]:** a player ties facets (Wolf,
Silk, Red) from the staff-authored vocabulary to the resonances they have claimed,
writing the `MotifResonanceAssociation` rows the perk facet gate
(`ThreadPerk.required_facet`, read by `perks_open_to` and `buy_thread_perk`), the ritual-offering facet route
(`services/drift.py` `qualifying_components_by_target`), the cast-narration fallback and
the sheet's Motif section already read. Owner rulings (2026-11-08): in play any time (creation
ties none since #5204); one facet may sit on several of a
character's resonances (no move semantics, unlike styles); removing the last tie of a
facet that a held thread perk needs is refused until the perk is refunded; free. Service (`services/motif_facet.py`): `bind_motif_facet(sheet, facet,
resonance)` (claimed resonance required, lazily creates `Motif`/`MotifResonance`,
idempotent, cap from `MotifResonanceLink.clean()`), `unbind_motif_facet(sheet, facet,
resonance)`, `motif_facet_bindings(sheet)`. Exceptions: `StyleResonanceUnclaimed` (reused),
`FacetBindingCapExceeded`, `FacetNotBound`, `FacetNeededByFlourish` (names the held perk; the class keeps its name, #4458).
Actions (`actions/definitions/motif_facet.py`, REGISTRY): `BindMotifFacetAction`
(`"bind_motif_facet"`) / `UnbindMotifFacetAction` (`"unbind_motif_facet"`);
`ListMotifStylesAction` now lists styles and facets (`data.facet_bindings`). Telnet:
`motif bindfacet <facet>=<resonance>` / `motif unbindfacet <facet>=<resonance>`, the facet
resolved by `find_facet` (aliases and plurals count). Web: `MotifStyleViewSet`
`POST bind-facet/` / `unbind-facet/` (`{facet_id, resonance_id}`, same `?character_sheet=`
scoping); the Spellbook's `MotifFacetPanel`. Admin: `MotifResonanceAssociationInline` on
`MotifResonanceAdmin` (`MotifFacetFormSet` refuses more than five rows in one save).
**Creation picks no facets (#5204).** The owner ruled on 2026-11-18 that the motif leaves
character creation, and on 2026-12-12 that its facets are defined after creation. The Gift
stage has no Motif box and no facets control, `creation_personalization_options` offers no
perk that has a `required_facet`, and `_finalize_technique_personalizations` seeds the Motif
with the gift resonance and ties nothing to it. A new character ties facets with the surfaces
above, and buys a perk that needs one in play.

### Thread perks (#4458, ADR-4458) [BUILT & WIRED]

Previously a thread gave a player a named choice in three separate ways: a vow focus pick
paid from a budget per vow level, one signature bonus on a technique thread, and a choice
offered at a crossing level. Now there is one catalog of staff-authored perks, `ThreadPerk`,
and one way to get one: a thread buys it with the perk points its level earns. The three older
systems are removed: `CharacterVowFocusPick`, `VowFocusPickConfig.budget_per_level` and the Rite
of Re-swearing; `SignatureMotifBonus` with its two payload tables and `Thread.signature_bonus`;
`CrossingOption`, `CrossingChoice` and `PendingCrossingOffer`. Their tables were empty in
production (ADR-0237 disposition in ADR-4458). `VowFocusPick` stays as a proxy model over the
perks whose `target_kind` is `COVENANT_ROLE`, so the Vow Builder and the vow readers keep their
name for it (the proxy rule from #5015). The crossing narrative beat stays (ADR-0094) and now
points the player to `threads perks <thread>`.

**Design boundary:** a thread perk is not a `TechniqueVariant`, does not inherit
`AbstractSpecializedVariant` and does not take part in `fire_variant_discoveries`. It is
additive and never changes a technique's identity.

**The catalog** (`models/perks.py`, `ThreadPerk`, the vow pick table renamed in place so
every primary key and the `focus_pick` foreign keys on `VowAddedEffect`, `VowSituationalPerk`
and `VowStatScaling` stayed valid; natural key is `name`; credited content; discoverable):

| Field | Meaning |
|-------|---------|
| `name` (unique), `description`, `description_guidance` | The staff name, what the perk usually looks like, and what a player's own description should keep to. |
| `target_kind` (nullable) | The kind of thread the perk fits. Empty fits every kind. |
| `target_trait`, `target_technique`, `target_gift`, `target_facet`, `target_covenant_role`, `target_mantle`, `target_organization` | Seven real nullable foreign keys (PROTECT), the same seven `Thread` has; no generic foreign key. A perk sets at most one (`thread_perk_at_most_one_target`) and the one it sets must match `target_kind` (`thread_perk_target_matches_kind`; a perk with a blank kind names no target, and the constraint refuses one that does). All empty fits every thread of the kind. `target_covenant_role` keeps `related_name="focus_picks"`. |
| `target_relationship_type`, `former_relationship_type` | A relationship thread is woven into one player's tie, which staff cannot name, so a perk names a `RelationshipType` instead. It fits a relationship thread whose tie carries an open label of that type; `former_relationship_type` narrows it to a tie that carried a label of another type before. Only valid with a relationship or relationship capstone kind (`thread_perk_relationship_type_needs_relationship_kind`). |
| `soul_tether_role` | `SoulTetherRole` or blank. Fits only the Soul Tether thread of a character in that role. Only valid with the relationship capstone kind. |
| `trait_type` | Stat or skill, when the perk fits every stat thread or every skill thread. Set only with the Trait kind (`thread_perk_trait_type_needs_trait_kind`, and the admin form says so). |
| `resonance`, `affinity` | The resonance, or every resonance of an affinity, the perk is made for. Both empty fits any resonance; both set is refused (`thread_perk_resonance_or_affinity`). |
| `min_thread_level` | The lowest thread level that can buy the perk. Any level. The thread's whole level is read, not a share. |
| `required_resonance_points` | Points of the perk's resonance or affinity the thread must have to buy the perk and to keep it active. |
| `required_facet` | The character's Motif must hold this facet to buy the perk. She cannot untie that facet while she holds the perk (`FacetNeededByFlourish`, which names the perk). |
| `value`, `ThreadPerkLimit` rows | The cost is `perk_cost(perk)`, never stored: `price_for(value, limits)`, the same formula vow picks used. A perk with no limits costs its value. |
| `requires` (self FK, PROTECT) | A perk the thread must already hold. An upgrade names the earlier perk here; staff set the upgrade's value to the extra it adds. A perk cannot require itself. |
| `condition_template` (one-to-one) | The condition put on the holder while the perk is active. One perk per template. |
| `flat_intensity_delta`, `sight_text`, `ThreadPerkDamageProfile`, `ThreadPerkAppliedCondition` | The cast payload a perk on a technique thread carries. `sight_text` (was `narrative_snippet`, #5403) is staff text a magical sight reads, on a look and privately on a cast; no cast line shows it. |
| `look_text`, `ThreadPerkHolding.custom_look_text` / `custom_sight_text`, `ThreadPerkShown` | How a perk looks (#5403): staff and player lines for the eye and for magical sight, and the personas a held perk is switched on for. See "How a perk looks on a persona" below. |
| `creation_point_cost`, `discovery_achievement`, `codex_entry` | Creation points to take it in character creation (blank means not offered there), the achievement fired for the first holder, and the codex entry a holder learns of. |
| Requirement rows | `AbstractUnlockRequirement` has a fifth target, `thread_perk`, so every requirement kind can gate a perk (see `docs/systems/progression.md`). A perk with an unmet requirement is hidden from the player. |

`ThreadPerkLimit` (natural key `(perk, kind)`, one per kind) and `ThreadPerkConfig` (singleton,
pk=1, `refund_ap_cost`, where 0 makes a refund free, lazily created by `thread_perk_config()`)
are the renamed
`VowFocusPickLimit` and `VowFocusPickConfig`. `VowSituationalPerk.covenant_role` is nullable:
a row with no role belongs to its `focus_pick` alone, fires for that perk's holder and scales
by the level of the thread that holds the perk.

**The catalog is content.** `ThreadPerk` (natural key `name`), `ThreadPerkLimit`,
`ThreadPerkDamageProfile` (natural key `(perk, damage_type)`) and `ThreadPerkAppliedCondition`
(natural key `(perk, condition, target_kind)`) are in `CONTENT_MODELS`. A perk for one Mantle
(`target_mantle` set) stays out of the export with its rows, because a Mantle is an item in one
database and has no natural key. A perk for one organization exports the organization's natural
key, and a database without that organization skips the row on load.

**Retiring a thread.** A service that retires threads calls `retire_threads(threads, when)` in
`services/perks.py`, then `sync_thread_perks` for each owner it returns. It saves each row, so
the cached `Thread` is retired too; a bulk `update` leaves the cached row live and the perks
active until a restart. A staff save of a Thread in admin syncs the owner, and a staff save of a
perk calls `resync_perk_holders`, which syncs every holder and removes the condition the perk
carried before the edit.

**Deleting a thread.** A thread's holdings are deleted with it, and `sync_thread_perks` reads
holdings, so code that deletes threads calls `drop_perk_conditions(threads)` first and syncs
the owners afterwards. The Thread admin and the beta reset wipe both do. A staff edit of a row
in the thread perk points lane calls `resync_all_perk_holders`, because the points a thread
has earned decide whether a perk that needs resonance points is active.

**Lists cached on a perk or a vow row.** `ThreadPerk.cached_limits`,
`VowSituationalPerk.cached_situations` and `VowSituationalPerk.cached_rungs` are
`PrunedCachedProperty` lists (ADR-0298). A prefetch fills them with `to_attr`, and the child
row's save or delete clears them. Read these lists, never `perk.limits.all()` or
`row.situations.all()` after a plain `prefetch_related`: that parks the first list read on the
shared row until a restart.

**A held perk** (`ThreadPerkHolding`): `thread`, `perk`, `custom_name` (80 characters),
`custom_description`, `custom_look_text`, `custom_sight_text` (#5403), `points_spent`,
`acquired_at`, `refunded_at`; unique per thread and perk. `points_spent` is what the thread paid on the day it bought the perk, so a later change
to the perk's value never overdraws it; a creation pick is paid in creation points and has
`points_spent=0`. There is no active flag. A refund sets `refunded_at` and zeroes
`points_spent` and keeps the row, so the game never deletes the name and description the player
wrote. A refunded row is not a held perk: it spends no points, applies nothing and does not
meet another perk's `requires`. `ThreadPerkHolding.objects.held()` (`ThreadPerkHoldingQuerySet`)
leaves refunded rows out, and every reader of held perks goes through it.

**Points.** `ModifierLane.THREAD_PERK_POINTS` holds one `ModifierLevelBaseline` row per
thread level, and `level_baseline(thread.level, lane)` reads it (#5093's pattern for every
amount that follows a level). This is the one lane read from level 0, so a row at level 0 is
allowed (`LANES_READ_FROM_LEVEL_ZERO`, `docs/systems/checks.md`). Staff give a new thread
points by entering a row at level 0 in this lane on the Modifier level baseline admin page, or
leave level 0 empty so a thread earns nothing until its first imbued level. A level with no row
at or below it earns 0 points (`_earned` treats the config gap as "nothing earned"). The three
numbers `perk_points(thread)` returns (`PerkPoints`): earned (the baseline), spent (the sum of
`points_spent` over held rows) and free (earned less spent, never below 0). A thread's points in
a resonance are its earned points times that resonance's share of its `ThreadResonance`
amounts, rounded down (`resonance_points`); a thread with nothing imbued counts wholly as its
leading resonance, and an affinity's points are the sum over its resonances.

**An active perk.** Activity is derived on every read and never stored (`_active_perk_ids`): the
thread is not retired, the thread has the resonance points the perk needs, and the perk it
requires is held and active (a loop in `requires` is inactive). A retune of a thread to a
resonance a perk was not made for no longer refuses; the perk goes inactive instead, and goes
active again when the points return. Every reader applies this one rule: `holder_has_pick`,
the cast functions and `sync_thread_perks`.

**Service functions** (`services/perks.py`, the only module that writes holdings):

| Function | Purpose |
|----------|---------|
| `price_for(value, limits) -> int`, `perk_cost(perk) -> int` | The cost formula and a saved perk's cost. `MIN_PERK_COST` is 1. |
| `thread_perk_config() -> ThreadPerkConfig` | The one reader of the config row. |
| `perk_points(thread) -> PerkPoints`, `resonance_points(thread, *, resonance=None, affinity=None) -> int` | The thread's earned, spent and free points, and its points in a resonance or affinity. |
| `perk_fits_thread(perk, thread) -> bool` | True when the perk's target columns, kind, trait type, relationship types and Soul Tether role fit the thread. |
| `perks_open_to(thread) -> list[OpenPerk]` | The perks the thread is offered. Left out: a perk above the thread's level, one that does not fit, one made for a resonance or affinity the thread has no points of, one with an unmet requirement row, and one already held on this thread or another of her live threads. Listed with the numbers: a perk short on resonance points (`resonance_points_needed`, `resonance_points_have`), short on perk points (`points_short`), an upgrade whose required perk is not held (`requires_held` false), a perk whose facet her Motif lacks or a perk on a vow that is not her primary vow (`blocked_reason`). `can_buy` is true only when nothing stands in the way. The query count does not grow with the catalog. It is the only source the API and telnet read, so a perk it leaves out never leaves the server. |
| `buy_thread_perk(thread, perk, custom_name=None, custom_description=None, *, custom_look_text=None, custom_sight_text=None) -> ThreadPerkHolding` | Locks the owner's sheet row and the thread (a refund locks the sheet row too, so two of her requests run one after the other) and refuses in this order: the perk does not fit (including a perk made for a resonance or affinity the thread has no points of), her Motif lacks the perk's facet, the thread is below the perk's level, too few resonance points, too few free perk points, the thread already holds the perk, the same perk is held on another thread, a required perk is not held, a vow thread that is not her primary vow, and an unmet requirement row (`check_requirements_for_thread_perk`). It then writes the holding through `_write_holding`; a refunded row for the same perk is reused; a text left out (None) keeps what was written and a blank clears it. A perk with a `discovery_achievement` or `codex_entry` fires the first-holder beat. Raises a `ThreadPerkError` subclass (`PerkDoesNotFit`, `PerkAlreadyHeld`, `PerkNeedsFacet`, `PerkLevelTooLow`, `PerkNeedsResonance`, `PerkPointsShort`, `PerkHeldOnAnotherThread`, `PerkNeedsPrimaryVow`, `PerkNeedsRequiredPerk`, `PerkRequirementsUnmet`, all in `exceptions.py`, each with a plain `user_message`). |
| `grant_creation_perk(thread, perk) -> ThreadPerkHolding` | Character creation's writer: the holding at `points_spent=0`, with no fit, point or requirement check because creation checks the pick and charges creation points itself. |
| `refund_thread_perk(holding) -> int` | Refuses while a scene runs in her room (`get_active_scene`) or she is in a fight (`in_a_fight`), and while a held perk on the thread requires this one. Spends `ThreadPerkConfig.refund_ap_cost` action points, sets `refunded_at`, zeroes `points_spent` and returns the points given back. Never deletes the row. Raises `PerkNotHeld`, `PerkRefundInScene`, `PerkRefundBlockedByUpgrade`, `PerkRefundNeedsActionPoints`. |
| `rename_thread_perk(holding, custom_name, custom_description, *, custom_look_text=None, custom_sight_text=None) -> ThreadPerkHolding` | Sets her text, at no cost. Blank shows staff's. The web route and `RenameThreadPerkAction` keep a field the request does not send. |
| `check_custom_text(name, description, look="", sight="")` | Raises `PerkTextTooLong` over the length limits, and `PerkLineRefused` for a look or sight text whose braces cannot be filled (#5403). |
| `set_perk_shown(holding, persona, shown)` | Switches a held perk on or off for one of the owner's personas (#5403). Raises `PerkNotHeld` or `PerkPersonaNotOwn`. |
| `shown_perk_text(persona, name, *, thread_id=None, pronouns=None) -> ShownPerkText`, `persona_pronouns(persona)`, `preview_perk_lines(thread, perk, look, sight) -> PerkPreview` | What the perks switched on for a persona add to a look and to a sight, the pronouns that fill them, and how typed texts read on the persona worn now (writes nothing). `pronouns` are those the persona goes by, from a caller that has read its face; without them `shown_perk_text` reads them only when a line will be filled. |
| `sync_thread_perks(sheet) -> None` | The only writer of perk conditions. For each holding whose perk has a `condition_template` it applies the condition when the perk is active, unsuppresses it when it is active again, suppresses it (`suppress_condition`) when inactive, and removes it when the holding was refunded. It is called by a buy or a refund, by `refresh_leading_resonance` (which every resonance write calls) and by every writer of a thread's `retired_at`. Nothing about where she stands or what she wears changes a perk. |
| `held_perks(thread)`, `active_perk_holdings(thread)`, `perk_is_active(holding)` | Held rows, the active ones, and one row's state. |
| `active_perk_levels_by_sheet(sheet_ids)`, `active_perk_ids_by_sheet(sheet_ids)` | The batch forms for readers that ask about many characters (vow rows, the situational engine), in constant queries. |
| `display_text(holding)`, `display_texts(holdings)` | The name and description shown for a holding: her own, else the text she wrote for the perk it requires (an upgrade), else staff's. |
| `perk_is_offered(thread, perk)`, `new_perks_open(thread, old_level)` | Whether the owner may know the perk exists, and whether a level change opened a perk (reads the open list). |
| `perk_lines_after_imbue(thread, old_level) -> tuple[bool, str]` | What an imbue result says about perks: whether perks opened, and the text to add, for example "10 perk points earned. New perks are open on this thread." The points are the earned total at the new level minus the earned total at `old_level`. `ImbueAction` and the imbuing rite in `PerformRitualAction` both add this one text. |
| `thread_perk_listing(thread) -> ThreadPerkListing`, `held_perks_for_sheet(sheet) -> list[ThreadHeldPerks]` | What the API and telnet screens read, in a constant number of queries for any catalog. |

`services/perk_effects.py` `perk_effect_lines(perk_ids) -> dict[int, list[str]]` writes the
plain-words effect line of every payload row a perk carries (its condition's checks,
resistances, capabilities and modifiers, and the vow rows that name it through
`pick_effect_lines`) in a fixed number of queries.

**Readers.** The vow readers still apply `world.covenants.focus_picks.holder_has_pick` per row,
fed by `active_perk_ids_by_holder`, so a vow row that names a perk applies only while the perk
is active. The cast readers in `services/perk_casts.py` read every active perk on the
technique's thread (see "Thread perks' cast payload" in `src/world/magic/CLAUDE.md`):
`perk_intensity_delta` adds the intensity changes, `perk_damage_profiles` joins the damage
profiles, `apply_perk_conditions` applies every applied condition through the shared
`apply_technique_conditions` seam (so the consent check still runs, and the offer line reads
"Their perk {name} also offers ..." via `NudgeSource.THREAD_PERK`), `perk_offering_condition`
reads back which perk offered a held condition. `tell_perk_sights_of_cast` (#5403) puts no
perk text on the cast line: after the cast commits it sends one private line
(`narrate_privately`) to each onlooker who can attribute the cast and whose sight reads perks
(`perk_sight` above 0 in `conditions.sight.sight_values_by_sheet`, #5423) and who is not kept from
room lines (`resolve_broadcast_exclusions`, so a dreamside sleeper is not told), holding the
persona's name and, for each perk on the technique's thread that is switched on for that persona, the
staff name and the filled sight text (`shown_perk_text(..., thread_id=)`). The caster is not
told and no sight is used up. A viewer who blocked or IC-muted that persona (or was blocked by
it) is not told (`mute_services.account_ids_hiding_ic_rows`, which the wheel reads too). Effect
rows authored on a sub-role with no `focus_pick`
already reach every member who holds that sub-role, which is how staff give a perk outright.

**Requirements.** `check_requirements_for_thread_perk(character, perk)`
(`world.progression.services.spends`) passes `_check_requirements` the `thread_perk` target.
`exclude_unmet_requirements(character, candidates, target_field)` (generalised from
`exclude_unmet_technique_requirements`) batches the check with one query per requirement kind,
and `perks_open_to` uses it.

**Actions** (`actions/definitions/thread_perks.py`, REGISTRY, `category="magic"`):
`BuyThreadPerkAction` (`"buy_thread_perk"`, kwargs `thread_id`, `perk_id`, optional
`custom_name`, `custom_description`, `custom_look_text`, `custom_sight_text`),
`RefundThreadPerkAction` (`"refund_thread_perk"`, kwarg `holding_id`), `RenameThreadPerkAction`
(`"rename_thread_perk"`, kwargs `holding_id` and the same four texts) and
`ShowThreadPerkAction` (`"show_thread_perk"`, kwargs `holding_id`, `persona_id`, `shown`,
#5403). Each checks in its prerequisites that the thread or
holding is the actor's own. A buy that names a perk the thread is not offered is refused as one
that does not fit, so a hidden perk's existence is never confirmed.

**API** (`ThreadPerkViewSet`, `views.py`, router basename `thread-perk`, `IsAuthenticated`,
not paginated; the character is named by `?character_sheet=<id>` (`PlaysCatalogSheet`, required); a refusal is a 400 carrying the error's own line as `detail`):

| Route | Does and returns |
|-------|------------------|
| `GET /api/magic/thread-perks/?thread=<id>` | One of her own live threads' perk screen (`ThreadPerkListSerializer`). `thread` is required; a missing one is a 400 and a thread that is not hers or is retired is a 404. Returns `points` (`earned`, `spent`, `free`), `refund_ap_cost` (action points one refund costs), `owned` and `available`. Each `owned` row has `holding_id`, `perk_id`, `staff_name`, `staff_description`, `description_guidance`, `custom_name`, `custom_description`, `display_name` and `display_description` (her own text, else the text she wrote for the perk it upgrades, else staff's), `resonance` and `affinity` (`{id, name}` or null), `effects` (the perk's effect lines in plain words), `points_spent`, `active`, `inactive_reason` (empty while active) and `requires_name`. Each `available` row has `perk_id`, `staff_name`, `staff_description`, `description_guidance`, `resonance`, `affinity`, `cost`, `can_buy`, `blocked_reason`, `effects`, `points_short`, `resonance_points_needed`, `resonance_points_have`, `requires_name`, `requires_held`, and `refunded_custom_name` and `refunded_custom_description` (what she wrote the last time this thread held the perk, so buying it again can bring the text back). Since #5403 both row shapes also carry the staff look and sight texts, the player's own (or, on an `available` row, refunded) look and sight texts and the texts inherited from the perk this one upgrades, and an `owned` row carries `shown_persona_ids`. Only what `perks_open_to` lists appears. |
| `GET /api/magic/thread-perks/held/?character_sheet=<id>` | Every held perk across one character's live threads, for the sheet (`HeldThreadPerksSerializer`): a list of `{thread_id, thread_name, target_kind, owned}` where `owned` has the same row shape as above. For an account that can act as the sheet's character, or staff (`IsAdminUser | PlaysCatalogSheet`: its player, the borrower of a loan, or staff; a missing or malformed id is a 400, a sheet she may not play is a 404). A thread that holds nothing is left out. Six queries however many threads. |
| `POST /api/magic/thread-perks/buy/` | Body `{thread, perk, custom_name?, custom_description?, custom_look_text?, custom_sight_text?}` (ids; the name is at most 80 characters, each other text at most 2000). Runs `BuyThreadPerkAction`. 201 with `{detail, holding_id, perk_id, thread_id, points_spent}`. |
| `POST /api/magic/thread-perks/<holding id>/refund/` | No body. Runs `RefundThreadPerkAction`. 200 with `{detail, holding_id, perk_id, thread_id, points_returned}`. |
| `POST /api/magic/thread-perks/<holding id>/rename/` | Body `{custom_name?, custom_description?, custom_look_text?, custom_sight_text?}`. Runs `RenameThreadPerkAction`. 200 with `{detail, holding_id, perk_id, thread_id}`. |
| `POST /api/magic/thread-perks/<holding id>/show/` | Body `{persona, shown}`. Runs `ShowThreadPerkAction`: switches the perk on or off for one of the owner's personas (#5403). |
| `POST /api/magic/thread-perks/preview/` | Body `{thread, perk, custom_look_text?, custom_sight_text?}`. How the texts read on the persona worn now (`persona_name`, `look_line`, `sight_line`). Writes nothing (#5403). |

A refused action is a 400 with the error's own line as `detail`. A request with no acting
character is a 400 "No active character." Imbuing and the imbuing rite report a level that
opened a perk: the `ImbueAction` message appends the text of `perk_lines_after_imbue` ("10 perk
points earned. New perks are open on this thread.") and the web imbue response carries
`new_perks_open`. An upgrade's `requires_name` is the name the owned row shows for the required
perk when she holds it, and the staff name when she does not.

**Telnet** (`commands/threads.py`, `CmdThreads`): `threads perks <thread>` prints the points,
the held perks and the open perks; `threads perk buy <thread> = <perk>[/<name>]`,
`threads perk refund <thread> = <perk>` and `threads perk rename <thread> = <perk>/<name>`
run the actions. A thread is named by its own name, its anchor's name or its number, and a
perk by its name or number; more than one match asks for the number. Telnet rename sets the
name only; the web edit dialog also sets the description. The sheet's magic section prints a
"Perk:" line with "Named:" and "Described as:" lines under each technique that holds one.

**Web.** `ThreadDetailPage` carries a `ThreadPerksPanel` with a buy dialog, a refund dialog
and an edit dialog (the buy dialog opened on a held perk). The character sheet shows a
read-only `HeldPerksList` in its Ties section, shown to whoever is playing the character. The
buy dialog has look and sight text fields with a preview, and `PerksThatShow` (also in the
persona switcher) switches perks on for a persona (#5403). Character creation's technique
picks write holdings through `grant_creation_perk` under the draft key `perk_id`
(`CharacterDraft.draft_data["technique_personalizations"]`); the sheet's technique payload keys
are `perks` and `next_perk`. See `frontend/src/magic/CLAUDE.md`.

**Admin.** `ThreadPerkAdmin` (all perks) and `VowFocusPickAdmin` (the perks made for a vow)
share one form, its fieldsets and its inlines from `world/magic/perk_admin_shared.py`
(`ThreadPerkAdminBase`), because admins never import other admins. The form shows all seven
target fields and refuses a second target, a target that does not match the thread kind, a
relationship type or Soul Tether role on the wrong kind, and a perk that requires itself
directly or through the perks it requires. Inlines: limits, damage profiles, applied
conditions, situational bonuses and the requirement rows. `ThreadPerkConfigAdmin` holds the
refund action point cost and points to the Thread perk points lane on the scaling page.

**Required content probes** (`web/admin/tuning/required_content.py`): `thread-perk-points`
(REQUIRED) fails while no row of the thread perk points lane gives a thread any points, because
then no player can buy a perk; `thread-perks-that-do-nothing` (TUNING) lists each perk that no
vow row, condition mechanic or cast payload reaches, so a player could buy it and gain nothing.

**Migrations** (each is schema-only or data-only; their numbers are renumbered after main's tip
when the branch merges): `thread_perk_rename_and_widen` and `thread_perk_constraints` rename and
widen the vow pick tables, `thread_perk_holdings_and_requirements` and
`thread_perk_requirement_constraints` add `ThreadPerkHolding`, the cast payload tables and the
`thread_perk` requirement target with its constraints,
`remove_signatures_and_crossing_choices` and `remove_vow_pick_choice_and_budget` drop the old
tables, and `baseline_rows_accept_level_zero` lets a baseline row sit at level 0 in the perk
points lane. Reversing the rename fails once a perk of a kind other than the vow exists.

**How a perk looks on a persona (#5403).** A perk shows on a persona only where its player
switched it on there (`ThreadPerkShown`, one row per holding and persona). Only held and active
perks count. For each of the eye line (`look_text`) and the sight line (`sight_text`) the
player's text comes first, else the text the player wrote for the perk this one upgrades, else
staff's; a text that cannot be filled is passed over. A shown upgrade replaces the lines of the
perk it upgrades. A sight entry carries the staff name only, never the player's name or
description. Lines are filled with the persona's name and pronouns
(`conditions/line_filler.py`). A perk's lines belong to the perk on the thread, so one holding
has one set of texts for every persona.

**Superseded:** the signature bonus section that stood here (#1582, #1728, ADR-0072), the
crossing option catalog (`CrossingOption`, ADR-0097) and the vow focus pick budget
and Rite of Re-swearing (#4759, #4929, #4940) are replaced by thread perks in #4458
(ADR-4458). The `FacetNeededByFlourish` exception, the entrance flourish and the Audere Majora
offer keep their names and are unchanged.

### What a viewer reads of magic: the eye and a magical sight (#5403, #5423) [BUILT & WIRED]

`services/sight_reading.py` holds what the eye reads of magic and the sight techniques a
character knows. What a sight reads on a look or a study is composed in
`world.forms.services.study` (`read_look`, `study_person`; see `appearance_and_identity.md`
"Studying"). A sight is a capability a condition grants (see `conditions.md` "Magical sight").
A character is always read as presented now: the persona worn, with any kit disguise on it.

| Function | Purpose |
|----------|---------|
| `scar_oddity_lines(sheet, *, reveal, face=None)` | The Mage Scar and corruption mark lines the naked eye reads, under Oddities. |
| `scar_eye_lines(sheet)` | Each scar's filled eye line, for the observed-conditions list. |
| `scars_the_eye_reads(instances, *, viewer_sheet, target, scars=None)` | A condition list less the scars the viewer's eye does not read, with each read scar's eye line. The one rule for the observed-conditions list and the combat payload. |
| `mage_scar_ids(condition_ids)` | Which of these conditions are Mage Scars, in one query for a whole payload. |
| `revealable_scar_keys(sheet, *, persona=None, marks=None)` | The scars a look could still turn up (`scar:<template pk>`), server side only. |
| `known_sight_techniques(sheet)` | The techniques she knows that put a sight up: the "Cast {sight}" choices on the Study menu. |
| `self_sight_rows()` | Every technique row that puts a sight on its caster, read once and cached. |
| `filled_line(text, name, read_pronouns)` | A sight text with the bearer's name and pronouns filled. |

**The eye.** A scar reads its condition's `observer_description`. It reads nothing when it marks
no body or its condition is not visible to others. A persona's or kit's stated way of hiding
hides it at any tier, as does the strongest concealment. Clothing over its spot hides it unless
the scar shows through (`is_visible_at_rest`, or tier at or above
`SCAR_SHOWS_THROUGH_CLOTHING_TIER`). A reveal finds what a persona hides, never what only
clothing covers.

**A sight (#5423).** Every sight reads on the scene's one look roll against the face, raised by
`sight_levels` of the viewer's value for it: aura sight reads the aura in words
(`drift.aura_in_words`), lowered by the target's `aura_veil`; scar sight reads scar detail; perk
sight reads the perks switched on for the persona shown, under any concealment; true sight
raises the roll for what a face or disguise hides. A reading above 0 succeeds. A sight at 0
reads nothing of its kind. No look uses a sight up: it lasts as long as its condition.

A cast resolves whatever it rolls, and a sight row's `minimum_success_level` can leave it with no
sight up. `EnhancedSceneActionResult.sight_applied` says whether a sight went up on the caster,
read off the apply step's own results, and `cast_technique` returns it as `data["sight_applied"]`.

### Technique personalization (#4099, ADR-4099) [BUILT & WIRED]

A character personalizes a technique on their own hold of it (`CharacterTechnique`),
never on the shared catalog `Technique`. Personalization is creation-only (owner ruling,
2026-10-01): a player sets it while building the character, and nothing in play lets them
rename or re-price a technique they already hold. Three pieces, each optional and each
costed separately in CG points:

- a free **name and description** (`custom_name`/`custom_description`, display only, never
  a lookup key);
- a **price** (`CharacterTechnique.price`, a `Restriction` of `kind=PRICE`, offered in
  creation when its `creation_point_cost` is set). A price costs something real: it may
  consume carried items on each cast that pays it (`PriceComponentRequirement` rows:
  `item_template`, `quantity`, optional `min_quality_tier`; the sibling of
  `RitualComponentRequirement`) and may inflict an authored condition on the caster
  (`Restriction.inflicted_condition`). Both are PRICE-only (`clean()` on both models, DB
  constraint `restriction_inflicted_condition_price_only`). A cast that **pays** the price
  gets its `power_bonus` as a power-ledger term and its `cast_narration` in the cast line,
  spends the components and takes the condition. A caster who lacks a component still
  casts, without the price: no bonus, no clause, no condition, nothing spent;
- an **early form** (`CharacterTechnique.early_form`, a `TechniqueVariant` bought before
  the gift thread reaches its level). Honored by the variant resolver only for its buyer,
  only when the cast's resolved resonance matches the form's own authored resonance (a hold
  carries no resonance of its own), and never for a role-granted hold.

**Services** (`src/world/magic/services/technique_personalization.py`, the hold-reading
seam used everywhere a technique's own name/price appears):

| Function | Purpose |
|----------|---------|
| `clean_custom_technique_name(value) -> str` | Hygiene for a player-typed name: collapses whitespace, then REJECTS (raises, does not strip) an em/en-dash, `\|` markup, or a control character, and enforces the length cap. Raises `InvalidPersonalText`. The web client strips those characters client-side before submit (`sanitizeCustomName`, `PersonalizationPanel.tsx`), so this server check is normally unreachable from the UI, but it is what actually rejects a request that skips the client (API/telnet). |
| `clean_custom_technique_description(value) -> str` | Same hygiene for the description (newlines allowed). |
| `hold_display_name(hold, *, fallback) -> str` | `hold.custom_name` if set, else `fallback`. |
| `technique_display_name(character, technique, *, fallback=None) -> str` | Reads the caster's own hold (via the cached handler) and returns its display name, else the catalog name. |
| `technique_price_for(character, technique) -> Restriction \| None` | The hold's price for this technique, or `None` (also `None` once staff re-kind the row away from PRICE). Read by `price_paid_for_cast`; says nothing about whether a cast pays. |
| `price_paid_for_cast(character, technique) -> PricePayment \| None` | **The one decision** whether this cast pays the price. A price with no components always pays; otherwise it pays only when `gather_consumable_pks` finds every component in `character.carried_items`, and the allocation rides the returned `PricePayment` (`types/personalization.py`). Called once, inside `use_technique`. |
| `settle_price_payment(*, character, technique, payment) -> None` | Spends a paid price after the cast resolves: `consume_materials` on the decision's allocation, then `apply_condition` for the inflicted condition. No-op for `None`. |
| `paid_price_snippet(price) -> str \| None` | The narration clause (`cast_narration`, else name) of the price a cast PAID (`TechniqueUseResult.price_paid`), never the hold's. |
| `price_components_by_price(price_ids) -> dict[int, list[PriceComponentRequirement]]` | One bulk read of each price's components (none for no ids), used by the CG options payload and the sheet. |
| `price_consumes_payload(components)` / `price_inflicts_name(price)` | Display shapes for a price's cost: `[{name, quantity}]` from authored template names, and the authored condition name or `None`. |
| `seed_motif_from_gift_resonance(sheet, resonance) -> MotifResonance` | Seeds a `Motif`/`MotifResonance` for a brand-new character at finalize, so a perk with a required facet (a price carries no resonance of its own) can be offered once the gift resonance resolves. |

**Creation services** (`src/world/magic/services/creation_personalization.py`, the
draft-time half):

| Function | Purpose |
|----------|---------|
| `parse_personalization_picks(raw, *, technique_ids) -> list[TechniquePersonalizationPick]` | Reads `draft_data["technique_personalizations"]` (keyed by technique id, a string); drops entries for a deselected technique. |
| `creation_personalization_options(techniques, *, resonance_id) -> list[PersonalizationOptionSet]` | What creation offers (perks/forms/prices with a `creation_point_cost`) for each chosen technique at the draft's gift resonance. Backs `GET /drafts/{id}/personalization-options/`. |
| `personalization_pick_errors(...) -> list[str]` | Validation: an unoffered option, a perk/form at the wrong resonance, a malformed pick. |
| `priced_personalization_lines(picks, *, techniques_by_id) -> list[PricedPersonalizationLine]` | One CG-points breakdown line per priced pick, read by `CharacterDraft.calculate_cg_points_breakdown`. |
| `apply_creation_personalizations(...)` | Finalize-time write: sets the hold's name/description/price/early_form and, for a perk pick, calls `weave_creation_technique_thread` then `grant_creation_perk` (the holding at `points_spent=0`). The pick key in the draft is `perk_id`. |

**Gradual perk unlock** (`src/world/magic/services/threads.py`,
`src/world/magic/services/technique_forms.py`):

- `weave_creation_technique_thread(character_sheet, technique, resonance, *, level) ->
  Thread` weaves a TECHNIQUE thread at a starting level during creation, paid for in CG
  points. Raises `CreationThreadLevelTooHigh` above `CREATION_PERSONALIZATION_MAX_LEVEL`
  (10), because a new character is level 1 and a thread never exceeds ten times its
  character's level (#4585, #5091); that also keeps creation below the first crossing (30).
- `next_perks_by_technique(sheet)` and `creation_next_perk(resonance_id, thread_level)`
  (`technique_forms.py`) return the nearest perk the thread has not yet reached
  (`TechniqueNextPerkPayload`: name, minimum level, thread level), for a "keep imbuing"
  display. `ThreadPerk.min_thread_level` is the only gate on when a perk opens, not a hard
  level floor.

**Price at cast** (`src/world/magic/services/techniques.py` `use_technique`, the seam
every cast path shares: scene cast, social enhanced action, combat round, clash, battle).
After the Soulfray gate, `use_technique` calls `price_paid_for_cast` exactly once. The
resulting `PricePayment` (or `None`) threads to: `_derive_power(price_payment=...)` →
`PowerTermContext.price_payment` → `price_power_term` (`services/power_terms.py`), which
adds the paid price's `power_bonus` in raw cast-power units, never through the builder's
refund multiplier, and never re-reads the hold; `settle_price_payment`, called right after
`resolve_fn` inside `transaction.atomic()` (opened only for a paid cast), so a cast
refused by the Soulfray gate or cancelled at `TECHNIQUE_PRE_CAST` consumes nothing and a
cast that fails while resolving rolls its consumption back; and
`TechniqueUseResult.price_paid`, which the scene cast pose
(`create_cast_outcome_pose`), the combat outcome narration
(`_record_and_broadcast_pc_action`) and the clash contribution's ACTION interaction
(`commit_to_clash`) read through `paid_price_snippet`. Combat calls `use_technique` when the
round resolves, so the component is checked at resolution, not at declaration. Neither
declaration label (`render_action_declaration_label`, `render_clash_contribution_label`)
carries a price clause, since nothing is decided yet when they render.

**Showing the cost.** The CG option payload (`CGPersonalizationOptionSerializer`) carries
`consumes` (`[{name, quantity}]`) and `inflicts` (condition name or null) on every option
(always empty/null for a perk or form), and `PersonalizationPanel.tsx` shows them on
the price rows and the collapsed price summary. The sheet's `TechniquePricePayload` carries
the same two fields, rendered by `SpellbookTab.tsx` and the telnet `sheet/magic` price
line (`Consumes:` / `Inflicts:`). Staff author both on the Restriction admin
(`PriceComponentRequirementInline`, `inflicted_condition` autocomplete). The TUNING
Required-content row `price-components-active` lists any price component whose item
template is inactive (no new ones can be made, so the price eventually stops being paid).

**Early form resolution** (`world/magic/specialization/services.py`,
`_resolve_technique_variant`): after the ordinary thread-derived variant match, checks the
caster's own hold for an `early_form` whose OWN authored resonance equals the cast's
resolved resonance (a hold carries no resonance of its own — only the `TechniqueVariant`
row does). Applies only when the hold is not role-granted (`role_source_id is None`); a
role-granted hold's `early_form` never leaks to the role-holder. A naturally-reached
higher-level form still beats an early pick once the thread catches up (compared by
`unlock_thread_level`); `TechniqueFormSerializer.is_early` marks a payload row bought this
way.

**Exceptions** (`exceptions.py`): `CreationThreadLevelTooHigh` (raised by
`weave_creation_technique_thread`). `InvalidPersonalText` (raised by the name/description
hygiene functions). The old `SignatureBelowCrossing` exception and its hard `thread.level <
3` guard are removed; `ThreadPerk.min_thread_level` is the only remaining gate (#4458).

**Endpoint:** `GET /api/character-creation/drafts/{id}/personalization-options/` (see
`docs/systems/character_creation.md`'s "Magic" API section).

**Visibility (leak table):**

| Surface | Who sees it | What it shows | Contained by |
|---|---|---|---|
| Sheet magic section (web and `sheet/magic` telnet) | owner; others per `magic_visibility` tier (#1271), and none while the character is masked (#5403) | custom name, custom description, price, active perks (staff name and description beside her own), next perk | the existing section gate; the description shows only where the technique itself is visible |
| Castable list (web), bare `cast` (telnet), combat technique picker | owner only | custom name plus the catalog name, as `Name (Catalog name)` | these endpoints serve only the caster |
| Cast narration (scene and combat) | room/encounter audience | custom name plus the price's narration clause, never the description — **except when a specialized form applies: the form's own name wins over the custom name, since it describes what actually happened in THIS cast** (ruled 2026-10-02, fixing #4110 CI; `_resolve_and_pose_cast` in `world/scenes/cast_services.py`) | the technique's name was already in this line; a concealed tier names neither |
| Combo planning panel | party | catalog name only | a shared coordination vocabulary other players read |

### Threads as Currency Consumers (Resonance Pivot Spec A §2.1)

The legacy 5-axis `Thread` / `ThreadType` / `ThreadJournal` / legacy `ThreadResonance`
family was deleted in favor of a discriminator + typed-FK design (the current
`ThreadResonance` is a different, newer model, below). A Thread is
owned by a CharacterSheet, holds one or more Resonances on its `ThreadResonance` rows (#5123,
ADR-5123-A; `Thread.resonance` is the leading one), and is anchored to
exactly one of: Trait / Technique / Facet / CharacterRelationship (one SIDE of a
tie since #3957) / RelationshipCapstone / CovenantRole / Gift / Mantle / SanctumDetails. The bare ROOM
`target_kind` was removed; SANCTUM is the leveled room anchor.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Thread` | Per-character attachment to one anchor, holding one or more Resonances on its `ThreadResonance` rows (one thread per anchor, #5123, ADR-5123-A) | `owner` FK CharacterSheet, `resonance` FK (the LEADING resonance: a denormalized copy of the first `ThreadResonance` row, written only by `refresh_leading_resonance`), `target_kind`, `target_trait` / `target_technique` / `target_facet` / `target_relationship` / `target_capstone` / `target_covenant_role` / `target_gift` / `target_mantle` / `target_sanctum_details` (exactly one populated per kind), `name`, `description`, `developed_points`, `level`, `created_at`, `updated_at`, `retired_at` (soft-retire), `slot_kind` (SANCTUM only: PERSONAL_OWN / COVENANT / HELPER) (the removed `signature_bonus` column is replaced by `ThreadPerkHolding` rows through `perk_holdings`, #4458) |
| `ThreadResonance` | One resonance's cumulative imbued amount inside a thread (#5123) | `thread` FK (CASCADE, `related_name="resonance_rows"`), `resonance` FK (PROTECT), `amount` (cumulative resonance of that kind ever imbued; never lowered by a level-up, so rows do NOT sum to `developed_points`), `created_at`. Unique `(thread, resonance)`; Meta ordering `(thread, -amount, id)`, so the first row leads and a tie goes to the row created first; index `threadres_lead_idx`. Written only by services (`services/thread_rows.py`); read-only inline in admin |
| `ThreadLevelUnlock` | Per-thread XP-locked-boundary receipt | `thread` FK, `unlocked_level`, `xp_spent`, `acquired_at` (unique per (thread, unlocked_level)) |

**Integrity layers on Thread.** (1) `clean()` asserts exactly one `target_*`
FK is populated and matches `target_kind`, validates ITEM typeclass paths against
`THREADWEAVING_ITEM_TYPECLASSES`, and requires `slot_kind` for SANCTUM threads.
(2) Per-kind `CheckConstraint`s mirror the same rule at the DB layer. (3) Per-kind
partial `UniqueConstraint`s allow one live thread per `(owner, target_kind, target_*)` anchor
(resonance is not part of the key since #5123: a second resonance is a `ThreadResonance` row on
the same thread, and weaving on a taken anchor raises `ThreadAnchorTakenError`, "imbue it
instead"). All typed FKs use
`on_delete=PROTECT` — anchors cannot be deleted while threads reference them.
**SANCTUM anchor cap:** `sanctum.feature_instance.level × 10`; thread is
pull-applicable while the character is in the Sanctum's room (in-sanctum boost).

### Thread Lookup / Authoring Catalogs (Spec A §2.1 and §4.3)

All SharedMemoryModel lookups.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ThreadPullCost` | Per-tier pull pricing knobs | `tier` (unique: 1/2/3), `resonance_cost`, `anima_per_thread`, `label`. Cost *shape* lives in `pull_cost_totals` (every thread pays `resonance_cost` and `anima_per_thread`, #5066); this table only holds the per-tier numbers |
| `ThreadXPLockedLevel` | XP-locked-boundary price list | `level` (unique; 20/30/40 on the internal scale), `xp_cost` |
| `SoulTetherConfig` | Singleton (pk=1) tuning surface for Soul Tether | Sineating (#5177): `sineating_check_type` (nullable; unset means Sineating refuses), `sineating_difficulty_level`, `corruption_per_unit`, `resonance_per_unit`, `per_scene_cap_hard_max`, `per_scene_cap_base` (the per-rung scene cap and the Hollow maximum are the `soul_tether_cap` and `hollow_max` lanes' baseline rows, #5093). Settling the Mire: `purify_reward_percent`, `absolve_affection`, `condemn_conflict`, `succumb_affection`, `succumb_conflict`, `succumb_bonus_percent`, `jackpot_percent`, `fall_payout_percent`, `fall_breaker_bonus_percent`. Resistance: `resistance_full_at`. Rescue thresholds: `rescue_strain_stage3/4/5`. Rescue resonance costs: `rescue_resonance_stage3/4/5`. Rescue budget bases and multipliers (integer-encoded). Lazy-created via `get_soul_tether_config()`. |
| `ThreadPullEffect` | Authored pull-effect template | `target_kind`, `resonance` FK, `tier` (0..3), `min_thread_level`, `effect_kind`, + mutually-exclusive payload columns: `flat_bonus_amount`, `intensity_bump_amount`, `vital_bonus_amount` (+ `vital_target`), `capability_grant` FK to `CapabilityType`, `narrative_snippet`, `target_form` FK to `forms.CharacterForm` (nullable; set only for `ASSUME_ALTERNATE_SELF`, which names the form whose profiles to assume on cast), `resistance_amount` (+ `resistance_damage_type` FK to `conditions.DamageType`; null = all types — `RESISTANCE` effect kind, #1580). `target_gift` (nullable FK to `magic.Gift`) — when set, this pull-effect applies only to GIFT threads anchored to that specific gift (species-gift-specific tier-0 passives); null rows serve as the generic fallback for that kind. `regard_polarity` (`RegardPolarity`: OFFENSIVE / PROTECTIVE / NEUTRAL, default NEUTRAL, #1831) — how Court-role (COVENANT_ROLE) pull modulation responds to the Court leader's signed regard for the live target; ignored for every other `target_kind`. Tier 0 = passive always-on; tiers 1–3 = paid pulls. Unique per (target_kind, resonance, tier, min_thread_level) — with two partial `UniqueConstraint`s for GIFT kind (one with `target_gift` set, one without). CheckConstraints enforce payload/effect_kind alignment — `ASSUME_ALTERNATE_SELF` requires `target_form` set and all numeric/capability/snippet payload empty; `RESISTANCE` requires `resistance_amount` set and all other payload null; all other kinds require `target_form__isnull=True`. `get_pull_effects_for_thread(thread, payer, **filters)` (`world/magic/services/pull_effects.py`) resolves the correct rows for the PAYING resonance (#5123): for GIFT kind, tries `target_gift`-specific rows first, falls back to `target_gift IS NULL` |
| `ImbuingProseTemplate` | Fallback narrative prose for Imbuing | `resonance` FK (nullable), `target_kind` (nullable), `prose`. Row with both NULL = universal fallback |
| `Ritual` | Authored ritual procedure | `name`, `description`, `hedge_accessible`, `glimpse_eligible`, `narrative_prose`, `execution_kind` (SERVICE/FLOW/CEREMONY/SCENE_ACTION: CEREMONY creates a `PendingRitualEffect` that a finisher action consumes, SCENE_ACTION rolls the `RitualCheckConfig`), `service_function_path` (SERVICE), `flow` FK (FLOW), `draft_validator_path` (optional: `draft_session` calls it before the session is returned, so the owning domain decides who may start the ritual without magic depending on that domain), optional `site_property` FK. CheckConstraint: SERVICE has a path and no flow, FLOW a flow and no path, the other two neither. Admin (`RitualAdminForm`): staff make a SERVICE ritual by choosing its service from the registry `world.magic.service_rituals.SERVICE_RITUAL_FUNCTIONS` (a select; `clean` refuses an unlisted path, a row already holding one may keep it unchanged); `execution_kind` and `flow` stay read-only, and a ritual made there is SERVICE. A new SERVICE function is added to the registry in the PR that adds it |
| `RitualComponentRequirement` | Items required to perform a Ritual | `ritual` FK; exactly one of three modes (`CheckConstraint` `ritualcomponentrequirement_exactly_one_mode`): `item_template` FK (template-mode), `min_touchstone_tier` FK to `ResonanceTier` (touchstone-mode), or `matches_target_resonance` (target-resonance mode, #4733: an item tied to the resonance being converted toward, an item with a motif facet tied to it, or an item at or over `min_item_meaning`, which only this mode may set and blank turns off); `quantity`, optional `min_quality_tier` FK, `authored_provenance` |
| `ResonanceTier` | Ordered potency tier for resonance-tied items/touchstones (independent of `items.QualityTier` — potency and crafting quality are orthogonal axes) | `name` (unique), `tier_level` (unique, ordering/threshold value), `description` |

**Touchstones + reagents (#707 — ADR-0087).** `ItemTemplate.tied_resonance` (FK to `Resonance`) +
`ItemTemplate.resonance_tier` (FK to `ResonanceTier`) mark a template as a *touchstone* —
a resonance-tied item a character personally attunes to. `ItemInstance.attuned_to_character_sheet`
+ `attuned_at` record that binding, set by `attune_touchstone()` (`services/touchstones.py`,
dispatched by the seeded "Rite of Attunement" `Ritual`, `seeds_touchstones.py`). A
`RitualComponentRequirement` row in touchstone-mode (`min_touchstone_tier` set, `item_template`
null) is satisfied by any `ItemInstance` attuned to the performer whose template's
`resonance_tier.tier_level` meets the requirement and whose `tied_resonance` matches either the
ritual's `resonance_context` (when given, e.g. Sanctification's founding Resonance) or any
Resonance the performer has claimed. The shared validate/consume helper
`resolve_and_consume_ritual_components(ritual, components, performer_sheet, resonance_context=None)`
(`services/ritual_components.py`) partitions a ritual's requirements into template-mode,
touchstone-mode and target-resonance mode, resolves them against a caller-supplied `components` list of carried
`ItemInstance` rows, and atomically consumes the matched set — all-or-nothing (raises
`RitualComponentError` and consumes nothing if any requirement is unsatisfied). Used by both
`PerformRitualAction` (the generic ritual seam — telnet `CmdRitual`/`_gather_components` auto-
gathers everything carried; web `RitualPerformRequestSerializer.components` is an explicit
item-id list) and, independently, `SanctumInstallAction` (Ritual of Sanctification does not
dispatch through `PerformRitualAction` — see the Sanctum section below). `seeds_touchstone_content.py`
seeds a small framework-proving catalog (three `ResonanceTier` rows, one example Praedari-paw
touchstone template, three generic reagent templates) and attaches requirements to both
Sanctification rituals; a full per-resonance/per-tier catalog is separate content-authoring work.
Attunement itself (binding, not consuming) is the seeded **Rite of Attunement** `Ritual`
(SERVICE, `seeds_touchstones.py`) dispatching `attune_touchstone()`
(`services/touchstones.py`) through the *generic* `PerformRitualAction` seam — unlike
Sanctification, this one genuinely goes through `CmdRitual`/`RitualPerformView`. It sets
`ItemInstance.attuned_to_character_sheet` + `attuned_at`, raising `RitualComponentError` if the
item isn't resonance-tied, isn't held by the performer, is already attuned, or the performer
hasn't claimed the item's `tied_resonance`. Narrative acquisition of touchstones/reagents
themselves (no shop system exists) is documented in `docs/systems/items.md`
(`grant_touchstone_item_to_character`). See ADR-0087 for the extension-vs-parallel-model
decision and the `client_hosted` dispatch discovery.

### Ritual anima pools & the blood economy (#3001, ADR-0205) [BUILT & WIRED]

Rituals are the home of generalized magic — there is deliberately **no Gifted-gate in the
ritual framework**; the price is the gate. Anima itself is a level-scaled economy: maximum
= `AnimaConfig.level_zero_maximum` (10) at level 0, else the `anima_pool` lane's level baseline
(`ModifierLevelBaseline` rows, #5093). Since #5664 the seeded pool climbs steeply and each new
tier starts from a higher floor: 100, 150, 300, 400 and 500 at levels 1 to 5, 1,000 at level 6,
5,000 at 11, 25,000 at 16 and 100,000 at 21 (`ANIMA_POOL_BY_LEVEL`, `world/seeds/modifier_values.py`)
(recomputed on both level-write spines — `apply_class_level_advance` and
`set_primary_class_level` — plus CG finalize, via `recompute_max_anima`). Daily regen is
`AnimaConfig.daily_regen_percent` (1) percent of the maximum, rounded up; the same tick first
recalculates every maximum, so a staff edit of a level's row reaches everyone within a day (a
character with no class level keeps the maximum on the row). Appetite holders never regen naturally (their
delta is the `AppetiteUpkeep` drain — blood daily −1 floor ceil(10%), shade daily −1 floor
0, essence 0). `deduct_anima` draws `glut` first (#2853's documented-but-inert rule, now
real). Raising a maximum never fills it and lowering one lowers `current` to it. While Audere
holds, a new level's maximum goes to `pre_audere_maximum`, which Audere restores when it ends. In
an old-age dying window (`CharacterVitals.aging_death_ic_deadline` set; `anima_is_lost`) the
maximum, `current` and `glut` are 0, and no recovery, feeding or Audere bonus gives any back.

Anima is also what stands between a character and a killing blow: see "Anima against lethal
damage" below.

### Anima against lethal damage (#5664, ADR-5664) [BUILT & WIRED]

Lethal damage is damage that would take health below 0. `world.vitals.harm.services.deal_harm` lowers
health to 0 first and hands the rest to `block_lethal_damage(sheet, lethal_damage)`
(`services/anima_block.py`), its only caller. The character rolls the magic check of their current
Path (`get_magic_check_type` with the Path's stat and skill terms) against the difficulty of the
death check. Nobody chooses to roll, and an unconscious character rolls too.

- **The result decides how much is blocked and what it costs.** `LethalDamageAnimaAward`
  (`models/soulfray.py`, one row per `CheckOutcome`, edited in admin) holds `percent_blocked` and
  `anima_per_ten_blocked`. The seeded rows:

  | Result | Blocks | Anima per 10 blocked |
  |---|---|---|
  | Critical Success | 100% | 2 |
  | Success | 100% | 5 |
  | Partial Success | 100% | 10 |
  | Failure | 50% | 10 |
  | Critical Failure | nothing | nothing |

- **Never more than they have.** A character who cannot pay for the whole amount spends all the
  anima they hold (`glut` counts and goes first) and blocks as much as that buys.
- **What gets through** takes health below 0 and leads to the death check. When nothing gets
  through there is no death check. Injury and knockout read the whole blow either way.
- **No roll** with no anima, for harm another player's character caused (it can never kill a
  player's character, so it takes no anima), for an enemy without a sheet, for harm that stops
  above 0 (`lethal=False`, chronic damage), or while no award row exists. The Required content
  dashboard lists the missing rows, and the default rows button adds them.
- **Nothing else happens on the roll.** It cannot cause Soulfray, a mishap or a death.
- The character alone reads the roll and "Your anima blocks 8 damage. Cost: 4 anima."

- **`Ritual.anima_requirement`** (0 = folk rite) is powered by a pool of
  `RitualAnimaContribution` rows (`models/ritual_pool.py` — audit rows that outlive their
  session via SET_NULL). Contribution routes (`services/ritual_pool.py`):
  `contribute_channel` (own anima, glut-first), `contribute_prick` (1 anima, trivial
  damage), `contribute_gash` ((1d6+1) × level, a real wound + fatigue),
  `contribute_sacrifice` (victim drained wholesale; reuses `feed_anima`'s kill guards).
- **Death harvest:** a killing drain — feeding gorge or ritual sacrifice — yields
  `AnimaConfig.death_harvest_multiplier` (20) × the victim's full maximum (feeder overflow
  lands in `glut`; ritual harvests pour into the pool). Fires the murder taint.
- **Blood taints:** extraction is affinity-neutral; the METHOD taints, via authored
  `CompromiseActType` rows chosen by their `feeding_taint_role` field (`FeedingTaintRole`:
  murder, seduction by deception, seduction by predation), never by name (`grant_blood_taint`
  in `services/feeding.py`, log-skip when unauthored). Staff must set `feeding_taint_role` on
  each authored act, or the taint never fires: the murder act (+5 Praedari) and both
  seduction acts (+1 Insidia, +1 Praedari) on every essence-kind feed.
- **Pool gate** (`resolve_pool_gate`): met → as authored; ≥2× → spectacular tier
  (stashed into `session_kwargs["anima_pool"]` for requirement-bearing session rituals;
  `ActionResult.data["spectacular"]` for solo performs); underfilled → the ritual's own
  `RitualCheckConfig` check at a deficit-bumped difficulty, failure = fizzle that
  **consumes** the session and pool (`RitualFizzledError`). Enforced at both dispatch
  lanes: `fire_session` and `PerformRitualAction` (which auto-channels the solo performer
  toward the requirement — never via kwargs, which would block sustained declaration).
- **Hedge access:** `ritual_visible_to(sheet, ritual)` = `hedge_accessible` OR
  `magical_profile(sheet)` — one predicate for browse (`RitualViewSet.get_queryset`) and
  perform (`PerformRitualAction`). Session drafting is deliberately ungated (Durance/
  covenant/induction rites gate in their own service functions).
- **Alone or together (#5765):** `PerformRitualAction` refuses a ritual whose
  `participation_rule` is not `SINGLE_ACTOR` (`RefusalReason.NEEDS_OTHERS`), for
  the web and telnet alike; the session draft refuses the mirror case. A session needs at
  least two participants, and a `BILATERAL` one exactly two, checked when it is drafted.
  On the web the initiator is the character the tab plays, the one the form was drawn for.
  `SESSION_REFUSALS` (`services/sessions.py`) lists what a draft or a fire refuses with: a new
  session service raises one of those types, or adds its own there.
- **What a ritual asks for (`services/ritual_form.py`, #5765):** `RitualSerializer` sends
  `input_schema` as `ritual_form(ritual, acting_sheet)` and session detail sends
  `participant_fields(ritual)`, not the authored blob, and `terms` (`session_terms`), what the
  initiator proposed and the role each joined person took, in words. The form gives every field a label and
  every select its `choices` (older rows say `options`), reads the covenant types that older
  rows spell in capitals, leaves out `hidden` fields and the search for the invited people,
  and adds the pick a service cannot do without: the covenant or organization a session is
  about (sent as a reference, `emits_reference`), for a Sinner who was invited to a Soul Tether
  the resonance of their half, and for one performer the affinity, tradition, item or Sinner.
  A new service with such a pick is added to that module.
  A one-person pick (`RitualChoice`) lists only what the service would take from this character:
  `affinities_open_to_fall`, `summonable_traditions`, `attunable_items` and
  `rescuable_sinners`. A Sinner is listed only at corruption stage 3 or higher and only under a
  face the Sineater knows (`knows_who_wears`), by the name the Sineater sees. The rescue itself
  still refuses for the scene, the cost, an earlier rescue in the scene, an engagement or a
  fallen Sineater. It reads none of the ritual row's anima or component requirements. The perform view takes only a row the form
  offers (the affinity goes to `perform_fall`, which refuses a shut path), and
  `PerformRitualAction` refuses a missing pick. The rescue is performed by
  `RescueSinnerAction`, and `bond_resonance` finds the resonance it draws down.
  `begun_on_covenant_page` marks the rites that have a button on the covenant's page.
- **Contribute view:** `RitualSessionViewSet.contribute` (`{kind, amount?, victim_sheet_id?,
  lethal?}`; initiator or ACCEPTED participant; NPC-only PLACEHOLDER consent rail on sacrifice
  victims). It has no route in `world/magic/urls.py` and no telnet command, so no player reaches
  it. It picks the payer from the acting character only (`acting_sheet_ids`, ADR-5593).
  Session detail carries `anima_requirement` + `anima_pool_total`.

### Sustained rituals — conducting a ritual under fire (#2705, ADR-0190)

`RitualCheckConfig.sustained_rounds` (PositiveSmallInt, default 0) marks a ritual as
conductable across combat rounds rather than firing the instant it's invoked — 0 (the
default) is today's fire-immediately behavior, unchanged for every existing ritual. This
is the PC-side sibling of `world.combat`'s telegraphed-wind-up mechanism (ADR-0161): the
combat-domain model (`world.combat.models.SustainedAction`) and its declaration/erosion/
maturation machinery are documented in [combat.md](combat.md#wind-ups-and-held-actions)
and `docs/architecture/combat-resolution-loop.md` — this entry covers only the ritual-side
seam.

- **The dispatch switch is extracted, not duplicated.** `dispatch_ritual(*, ritual,
  performer_sheet, **kwargs)` (`world/magic/services/ritual_dispatch.py`) is the
  SERVICE/FLOW/CEREMONY switch pulled verbatim out of `PerformRitualAction`
  (`actions/definitions/ritual.py`) so a ritual dispatched at maturation — several
  rounds after the components were consumed — shares the exact same switch the
  synchronous non-combat path uses, instead of a second copy drifting out of sync.
  `PerformRitualAction.execute()` now calls `dispatch_ritual(...)` where it used to
  branch inline; behavior-preserving (the pre-existing ritual action/service tests are
  the oracle — none of them changed).
- **The deferral gate.** `try_declare_sustained_ritual(*, sheet, ritual, kwargs)`
  (`world.combat.services`) is called from `PerformRitualAction.execute()` after
  `_validate_components` (components are consumed there — a broken sustained ritual is
  genuinely spent, never refunded) and before `dispatch_ritual`. Returns `None` — "not
  sustained, dispatch immediately as today" — unless the performer resolves to an
  ACTIVE `CombatParticipant` in a DECLARING encounter, `ritual.check_config_or_none
  .sustained_rounds > 0`, `kwargs` is empty, and the performer isn't already holding an
  earlier round's commitment. When it fires, it rolls the absorption budget (the same
  Concentration-check helper the TECHNIQUE side uses — see combat.md), creates a
  `SustainedAction(sustained_kind=RITUAL, declared_action=None)` — null because a
  ritual is invoked through `PerformRitualAction`, not the combat round-declaration
  seam a TECHNIQUE commitment clones from — and returns a success `ActionResult`
  ("You begin `<ritual>`, holding it together.") instead of the ritual's normal result.
- **The ADR-0007 kwargs guard.** A `SustainedAction` is a fixed-column DB row; a ritual
  invoked with non-empty `kwargs` (e.g. a `thread` target) cannot be deferred, because
  persisting an arbitrary per-cast kwargs dict to replay at maturation would need a
  JSON field, which ADR-0007 forbids. Such a ritual dispatches immediately, exactly as
  it would outside combat — rituals authored with `sustained_rounds > 0` are expected
  to be no-kwargs SERVICE/FLOW calls for this reason. Not raised, not blocked: this is
  a silent fall-through, the same as every other "not sustained" case.
  `try_declare_sustained_ritual`'s already-holding check also does not raise (unlike
  the TECHNIQUE-side `declare_action` guard) — a ritual invocation is not the
  round-declaration seam, so blocking outright would strand the components already
  consumed inside the same atomic transaction.
- **Maturation.** At `resolves_round`, `_mature_sustained_ritual` (`world.combat
  .services`) calls `dispatch_ritual(ritual=sustained.ritual,
  performer_sheet=sustained.participant.character_sheet)`, catching only the same
  ritual-surface exceptions `PerformRitualAction` itself catches
  (`RitualComponentError`/`ResonanceInsufficient`/`AnchorCapExceeded`/
  `InvalidImbueAmount`/`XPInsufficient`/`GhostTutorError`/`TechniqueGrantRefused`) — a content-authoring gap in
  one participant's ritual must not abort round resolution for every other combatant.
  A caught failure still deletes the `SustainedAction` with no refund (components were
  already spent at declaration).

### ThreadWeaving Acquisition (Spec A §2.1 / §4.2)

How a character gains the *right* to weave threads on a given anchor scope.
Same discriminator + typed-FK pattern as `Thread`. Gifts and Paths are not
thread anchors — they appear here only as unlock dimensions.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ThreadWeavingUnlock` | Authored unlock catalog | `target_kind`, one of (`unlock_trait` FK Trait / `unlock_gift` FK Gift / `unlock_item_typeclass_path` str / `unlock_type` FK RelationshipType), `xp_cost`, `paths` M2M (in-band Paths), `out_of_path_multiplier` Decimal default 2.0. Per-kind partial unique constraints guarantee one unlock per anchor. CheckConstraints mirror the typed-FK rule; `target_kind=RELATIONSHIP_CAPSTONE` is forbidden (inherited from the parent RELATIONSHIP_TRACK unlock). SANCTUM threads do not use this model — no unlock row needed. Has a derived `display_name` property |
| `CharacterThreadWeavingUnlock` | Per-character purchase record | `character` FK CharacterSheet, `unlock` FK, `acquired_at`, `xp_spent` (actual — in-Path=xp_cost, out-of-Path=xp_cost × multiplier), optional `teacher` FK RosterTenure. Unique per (character, unlock) |
| `ThreadWeavingTeachingOffer` | Teacher-side offer | `teacher` FK RosterTenure, `unlock` FK, `pitch`, `gold_cost`, `banked_ap`, `created_at`. Mirrors `CodexTeachingOffer` |

### Thread XP-Locked Boundaries

Thread levels hit authored `ThreadXPLockedLevel` boundaries (20/30/40 on the internal
scale) that must be purchased with XP before further development. The underlying spend is
`cross_thread_xp_lock(character_sheet, thread, target_level)`.

**Surfaces:**
- `POST /api/magic/threads/{id}/cross-xp-lock/` — legacy web-only action on the
  `ThreadViewSet`.
- `GET /api/progression/unlocks/` + `POST /api/progression/unlocks/purchase/` — shared
  Unlock Shop (web) that dispatches `PurchaseUnlockAction`
  (`registry_key="purchase_unlock"`).
- `progression unlock thread=<id> level=<n>` — telnet face of the shared Unlock Shop.

The shared seam is the TELNET+WEB path; the legacy thread endpoint remains usable from
web clients but does not run through `PurchaseUnlockAction`.

### Thread Pull — Declaration Modifier (#1455) [BUILT & WIRED]

A thread pull is usually a **modifier carried by a `cast` or `clash` declaration**. Since
#5066 it may also be declared **on its own** for the round (`PullForTheRoundAction`,
`registry_key="combat_pull"`, `actions/definitions/round_pull.py`; telnet `combat pull
<tier>=<thread>[:<resonance>][,<thread>...]`): it takes no action slot, and its threads must
relate to something she can do (`pull_alone_context`: every technique she knows and the traits
they roll). It may also be committed by the **automatic defensive pull**
(`CombatParticipant.auto_pull_defense`, `world/combat/services/auto_pull.py`), which the first
time she is attacked in a round with no pull of her own commits her saved resonance and tier,
pulling only threads that relate to her dodge and are not already working for her on the
defense roll (vow, stat and skill threads whose tier-0 passive already applies); with nothing
left it commits and charges nothing. Both telnet and web converge on the same commit paths.

**Cost is per thread (#5066).** Every pulled thread pays the tier's `resonance_cost` and its
`anima_per_thread`, the first thread included (`pull_cost_totals(tier, n_threads)` in
`world/magic/services/threads.py`, read by `spend_resonance_for_pull`,
`preview_resonance_pull` and the auto-pull). Before #5066 the resonance cost was paid once per
pull and anima was `anima_per_thread x (n - 1)`.

**Telnet surface:** `cast`/`clash` accept `pull=<thread>[:<resonance>][,…] [tier=<1-3>]`
parsed by the shared `_CombatCommandMixin` pull parser (a thread answers to its own name, its anchor's
name, so a Gift thread to its Gift's name, or its number; `thread imbue thread=` resolves the same way); `:<resonance>` names the held resonance
that pays for that thread (a bare thread is paid by its leading resonance; an unheld one is
refused in words, nothing charged); `resonance=` is refused with the `burn=<resonance>:<points>`
usage, since a burn names its own resonances (#5347). A pull on its own is `combat pull <tier>=<thread>[:<resonance>][,…]`. The pull rides the declaration;
one pull per combat round (cap → `PULL_ALREADY_COMMITTED`).

**Web surface:**
- Non-combat cast: `CastPullRequestSerializer` nested inside the cast request body.
- Combat cast/clash: `pull_tier` / `pull_thread_ids` in the dispatch kwargs (passed
  alongside the `ActionRef`), `pull_payers` (`{thread_id: resonance_id}`, #5123) naming the
  paying resonance per thread, and `pull_burn` for a burn: a list of `{resonance_id, points}`, one
  part per resonance she holds (#5347).
  `POST /api/magic/thread-pull-preview/` and the scene-action pull take the same map as
  `payers`.

**A pull may mix resonances, and each thread names its payer (#5066, #5123) [BUILT & WIRED].** No pull is
limited to one resonance: the threads are any of hers, and each thread pays its tier's
resonance cost from its **paying resonance**, the one the player picks for it each pull (default:
the thread's leading resonance), through `pull_resonance_costs(tier, threads, payers)` in
`services/threads.py`. Any resonance she holds may pay, including one the thread holds no
`ThreadResonance` row for (ordinary pull, no perks). `resolve_pull_payers`
(`services/pull_payers.py`) turns the wire's `{thread id: resonance id}` into held
`Resonance` rows, refusing a bad key or a resonance she does not hold, and the payer is stored on
the pull (`CombatPullThread.paying_resonance`, `ScenePullThread.paying_resonance`).
`spend_resonance_for_pull(character_sheet, tier, threads, ..., payers=)` locks
every resonance it spends in resonance order and debits all of them or none
(`_lock_pull_resonances`; a short resonance refuses with "Need N {Resonance} resonance, have
M."). Anima is still the per-thread total and is never refused for lack of anima on the
cast's own overspend path. Pull effects key on the payer, not the thread's own resonance
(`resolve_pull_effects(..., payers=)`; see "Pull perks by payer" below). A distinction's
resonance-scoped POWER bonus applies once per distinct paying resonance, and an unscoped POWER target once per pull
(`_fold_distinction_pull_bonus`, one folded entry for the pull as a whole). A burn
(#4736) is a list of parts, each naming any resonance she holds, a payer of the pull or not
(`CastPullDeclaration.burn_parts`, `burn=<resonance>:<points>[,...]` on telnet, `pull_burn` and
`pull.burn` on the web, #5347). `CombatPull` stores no resonance of its own: what each resonance paid is
derived from the pull's threads and their payers (`techniques._add_thread_spends`, for corruption per
resonance), and a burn's parts are `PullBurnPart` rows on `CombatPull.burn_parts` (and
`SceneActionPullDeclaration.burn_parts` for a pending scene pull). The same rule covers every pull: combat casts and
clashes, a pull on its own, the automatic defensive pull, scene casts and social actions.

**What a relationship thread costs with a card (#5381).** Two levers in the category
`thread_cost` apply only to a thread anchored on a relationship (`RELATIONSHIP_TRACK`) or
on a capstone of one (`RELATIONSHIP_CAPSTONE`): `is_relationship_thread` in
`services/pull_modulation_relationship.py`. Growth: `imbue_step_cost(level, multiplier,
percent)` in `services/threads.py` is the one place a level's cost is worked out (the
curve, the kind's multiplier, then the owner's `relationship_imbue_percent` with any part
of a point dropped), and `spend_resonance_for_imbuing` reads the percent once. Pull:
`relationship_pull_extras(threads)` gives the resonance the owner's
`relationship_pull_flat` adds to each such thread, from that thread's own payer;
`pull_resonance_costs` adds it, `pull_cost_totals(tier, n, threads=)` adds it to the total
a preview and a combat pull record, and the payer options show it per thread. A cost that
was at least 1 never drops below 1. `holds_relationship_thread_toward(owner, other)` in the
same module answers whether a character holds a live thread toward another (the card
Trusting reads it for social checks, see `checks.md`).

**Shared commit paths (`world/combat/pull_helpers.py`):**
- `build_cast_pull_declaration(...)` — builds the pull declaration from kwargs.
- `resolve_pull_from_kwargs(...)` — resolves thread ids + resonance + tier from kwargs.
- `commit_combat_pull(...)` — the authoritative commit entry point for all combat contexts
  (combat cast and clash, a pull declared on its own, the automatic defensive pull).
  `action_context=` overrides the action the threads are matched against
  (`pull_alone_context`, or the dodge's context for the auto-pull).
- Non-combat cast calls `request_technique_cast(cast_pull=…)`.

**Inert-effect rule:** effects that don't apply to the current context are applied as far
as they fit; the declaration is refused without charge only when none apply.

**What a pull refuses before any cost.** Each pulled thread must belong to the puller and
its anchor must be part of the action (`CovenantRoleNotEngagedError` for a vow that is not
engaged). A FACET thread also needs a worn item that carries the facet
(`NoMatchingWornFacetItemsError`). No pull has an endpoint of
its own: the preview route only reads, and a pull is committed by dispatching the action that
declares it (a cast, a clash, a social action or `combat_pull`).

**Pull perks by payer (#5123, ADR-5123-A) [BUILT & WIRED].** The perks a pull gives are the
paying resonance's. `get_pull_effects_for_thread(thread, payer, ...)` filters `ThreadPullEffect`
on the payer; `resolve_pull_effects` and `thread_power_term` pass it. The thread level the payer
reads is `payer_level_read(thread, payer)` (`services/thread_rows.py`): the leading resonance
reads the thread's level; another resonance with a nonzero row reads `max(0, level -
DriftConfig.second_resonance_level_step)` (default 10), falling back to the leader's level when
the lower level's `thread_level_multiplier` would beat the leader's (the curve is not monotonic
below level 10), so a second resonance never out-multiplies the leader; a resonance with no row,
or a row at zero (a creation pick not yet imbued), gets no perks but still pays. The read level
feeds the `min_thread_level` gate and the multiplier. Tier 0 resolves only for the leading
resonance, and the always-on passives outside pulls key on `Thread.resonance`. A pull is refused
as having no effect ("This pull would have no effect on that action.") only when none of its
payers has perks that apply and none of its threads is paid by a held resonance with no row, or a row at zero, on
that thread (ruling 13: paying with such a resonance is an ordinary pull; the check is `any`
across the pull's threads, not per payer), and applicability (`pull_applicability`) counts a thread when any resonance with a row would have
an effect, since it runs before the payer is picked.

**Drawing strength (#5124) [BUILT & WIRED].** A payer that is kindled reads the thread higher: `resolve_pull_effects(..., kindled=)`
takes a `PullKindling` (built once per pull by `pull_kindling(sheet, participant)`, one `kindled_resonances` pass): `tiers`
holds each kindled resonance's strength and `boost_levels` the levels it adds, which is the tier's `pull_levels` times its
affinity's `kindled_boost_percent // 100`. In a charged place the part the place adds counts at the character's share of the
affinity there (#3771, "Abyssal places" below). The multiplier reads the thread level plus the payer's boost, plus (#5347) what every other kindled resonance on the thread adds, `boost * amount // total` each, the shares summed (`_kindled_share_boost`; a resonance counts when the thread holds a row for it and it is kindled, whatever its affinity; nothing counts while `total` is 0; a payer that brings no perks never takes the preview's `stronger` mark), beside the beseech
boost (`_kindled_level`). Before #5347 only the largest boost of a second kindled resonance of the other kind counted (`_second_resonance_boost`, #5231). Kindled power costs no resonance and leaves no corruption; it is never a `ResonanceInvolvement` (only the cast resonance, the pull's payers and the burn parts are). The boost is read for that resolution only: it never touches the thread, the `min_thread_level` gate,
`source_thread_level` or the preview's `level_read`. Because INTENSITY_BUMP scales with the multiplier, intensity rises with it, and
A non-combat cast counts a pull's intensity once: `thread_power_term` covers passive threads only and skips pulled ones, and `_prepare_technique_cast` adds the charged pull's intensity to the power and itemises it in the ledger as "thread power", so the cast agrees with the preview. `pull_levels` is in thread levels as players read them (ten per multiplier step); a boost that would read lower than the unkindled level (the curve dips below level 10) is not applied. A payer that is not kindled, or a
tier with no row, reads as before. `CombatPullThread.kindled_strength` stores the tier's rank (0 = none) at commit. `PayerOption.kindled_strength` carries
the tier and `PayerOptionSerializer.kindled_strength` its name only (never the rank or levels); the Pay with list shows the strength word alone ("Blazing", styled as kindled, with an accessible name "Kindled Blazing")
beside the payer. No control changes.

**Preview:** `preview_resonance_pull` (`POST /api/magic/thread-pull-preview/`) is the read-only
preview endpoint and remains the way to preview cost + effects before committing. It takes
`payers` and returns, beside the pull totals, `per_thread`: for every pulled thread, every
resonance she holds as a `PayerOption` (`cost`, `balance`, `affordable`, the `effects` it would
resolve with, and the `level_read`), which the pull dialog's Pay with list and Inspect perks
read. A tier with no authored `ThreadPullCost` row is refused with "That pull tier is not available yet." on preview, cast and commit alike: `get_pull_cost` raises `PullTierNotAvailable` (an `InvalidImbueAmount`), and `build_cast_pull_declaration` checks it up front. Per-thread effects are shown as they are, never summed across threads (an unscoped
distinction POWER bonus is folded into every option; the spend applies it once per pull).

**Models (live in `world/combat`):**

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CombatPull` | Per-round commit envelope for a thread pull | `participant` FK, `encounter` FK, `round_number`, `tier` (1/2/3), `threads` M2M through `CombatPullThread`, `resonance_spent`, `anima_spent`, `burned_for` (`PullBurnAction`), the burn as `PullBurnPart` rows (`burn_parts`), `committed_at`. Unique per (participant, round_number); indexed on (encounter, round_number) |
| `CombatPullThread` | One thread in a committed pull and the resonance paying for it (#5123) | `pull` FK (CASCADE, `related_name="pull_threads"`), `thread` FK (CASCADE), `paying_resonance` FK to `Resonance` (PROTECT; a held resonance with no `ThreadResonance` row may pay). Unique `(pull, thread)`. The scene-action twin is `ScenePullThread` on `SceneActionPullDeclaration` (`scenes/action_models.py`) |
| `CombatPullResolvedEffect` | Frozen snapshot of one resolved effect at pull commit | `pull` FK, `kind`, `authored_value`, `level_multiplier`, `scaled_value`, `vital_target`, `source_thread` FK, `source_thread_level`, `source_tier`, `granted_capability` FK, `capability_grant_value` (frozen curved magnitude for CAPABILITY_GRANT, #2730/ADR-0173), `narrative_snippet`. CheckConstraints mirror ThreadPullEffect payload rules |
| `PullBurnPart` | One resonance a pull burns: the request at declaration, what it reached once the action resolves (#5347) | `combat_pull` FK or `scene_declaration` FK (exactly one, CASCADE, `related_name="burn_parts"`), `resonance` FK (PROTECT), `requested`, `reached`, `valued_points`, `strain_units`, `hasty_fall`, `forced` (set by a Compulsion's failed resist). Unique per (parent, resonance) |

A CombatPull is considered *active* while `round_number == encounter.round_number`
(canonical liveness check). `expire_pulls_for_round` (combat services) deletes
stale rows on round advance and invalidates the per-character
`CharacterCombatPullHandler` cache.

**What an active pull reaches (#5067, slice 1 of #5066) [BUILT & WIRED].** A pull lasts
the round (until her next turn), but its per-use bonuses reach only the uses its threads relate
to, each use matched on its own. Since #5066 the uses include each automatic dodge and each
movement use with a technique (`MovementCast` in `world/combat/services/movement_use.py` reads
`round_pull_bonus` for its roll and its power).
`round_pull_bonus(participant, kind=, technique_id=, cast_check=)`
(`world/combat/pull_helpers.py`) sums the active pull's `FLAT_BONUS` or `INTENSITY_BUMP`
effects whose `source_thread` passes `_anchor_in_action` against that use's
`pull_action_context` (the technique, the traits its cast check rolls, and the combat
style's skill while it counts), the same context `commit_combat_pull` validates the pulled
threads against. So a pull committed with a clash contribution on one technique adds
nothing to a cast of an unrelated technique that round, and the reverse; a GIFT,
relationship, facet or organization thread is always in a cast's action and reaches every
cast. This describes the paid side only: the organization thread's free boost is a
separate test, true only while she is on the organization's business (#2731, ADR-2731). The readers that go through it: `_sum_active_flat_bonuses` (technique resolution and
the enchanted Strike's technique roll), `CombatTechniqueResolver._sum_intensity_bump_pulls`
(the cast's `COMBAT_PULL` power-ledger stage), `compute_intensity_for_clash` (the clash
floor), and a clash contribution's own roll and power (`commit_to_clash`, which before
#5067 read no pull at all, so a pull declared with a clash only leaked into the round's
focused cast). A distinction's resonance bonus folded into a pull
(`_fold_distinction_pull_bonus`, filed under the first thread with no `authored_value`)
counts when any of that pull's threads relates to the use. `VITAL_BONUS`, `RESISTANCE` and `CAPABILITY_GRANT` are standing effects on the
character for the round, not bonuses on a use, and are read unfiltered by the
`CharacterCombatPullHandler` methods; its spend on corruption
reads the pull's threads and their payers (the focus roll reads none of it: only being
unsettled calls for it).

### Non-Combat Ephemeral Pull CAPABILITY_GRANT (#2840) [BUILT & WIRED]

Non-combat (ephemeral) thread pulls that resolve a `CAPABILITY_GRANT` effect
confer capabilities for the duration of the scene, using the standard condition
capability path — the same `ConditionCapabilityEffect` → `get_capability_status`
→ `get_effective_capability_value` path that any condition can use.

**Mechanism:** when `spend_resonance_for_pull` runs in non-combat context and
the resolved effects contain at least one `CAPABILITY_GRANT`, it calls
`_apply_non_combat_capability_grants` (`world/magic/services/resonance.py`)
which:
1. Gets the "Thread Surge" `ConditionTemplate` (SCENE duration, non-stackable,
   dispellable — seeded by `ensure_thread_surge_content()`).
2. Ensures the template has a `ConditionCapabilityEffect(value=1,
   scales_with_severity=True)` row for each capability being granted (idempotent
   `get_or_create`).
3. Applies the condition with `severity = MAX frozen curved value` across the
   pull's CAPABILITY_GRANT effects. The oracle computes
   `int(1 * effective_severity)` = the frozen value.

This is fully generalized: the Thread Surge is just a condition that grants
capabilities through the standard path. Any condition with
`ConditionCapabilityEffect` rows can do the same — no custom oracle path, no
sidecar model.

**Known limitation:** all capabilities from one pull share the same severity
(the MAX across effects). This is exact for the common case (one capability per
pull) and a minor inaccuracy when a single pull grants multiple capabilities
with different curved values.

**Cleanup:** zero new code. `expire_scene_scoped_conditions` (called from
`finish_scene_full`) already sweeps SCENE-duration conditions.

**Dispel:** the Thread Surge condition has `can_be_dispelled=True`; a dispel
technique can end the surge early via the existing `remove_condition` path.

### Burning Resonance as a Strain Option (#4736, slice 7 of #4672; several resonances and the safe amount, #5347, ADR-5347-A) [BUILT & WIRED]

A character who pulls a thread may also **burn** resonance to push the cast harder. Players read and type
"burn" for this (owner ruling 2026-12-06, replacing the 2026-11-30 choice of another word: the web heads the panel
"Burn resonance" and shows "Burned <Resonance> +N", the server lines say "You burn", telnet writes `burn=`), and
every code name (`burn`, `burn_parts`, `pull_burn`, `PullBurnPart`, `BurnPartRequest`) says the same word. A burn is a list of
parts, one per resonance she holds, a payer of the pull or not. The burn rides the pull: no pull, no burn
(`ResonanceBurnNeedsPull`, `ActionDispatchError.BURN_NEEDS_PULL`). Code: `world/magic/services/burn.py`
(`resolve_burn`), the safe amount and the surplus in `world/magic/services/surplus.py`, types in
`world/magic/types/burn.py` (`BurnPartRequest`, `BurnPartResult`, `BurnResult`, `SafeAmount`, `SurplusDraw`).
The decision record is `docs/adr/adr-5347-a-a-burn-may-name-several-resonances-and-the-abyss-past-safe-is-contained-by-a-roll.md`.

- **Ceiling, shared.** `burn_ceiling(runtime_intensity, config)` = floor(runtime intensity x
  `StrainConfig.burn_per_intensity`, default 0.50). Each part is capped by the balance left in its own
  resonance once the pull's cost is paid (`pull_costs`, resonance id to points), and the capped total is capped by
  the one ceiling, shared between the parts in proportion to what each asked (`_shared_amounts`: each share
  floored, the remainder one point at a time in part order to a part with room).
- **Strain check and reach.** If anything is left to burn, `resolve_burn` rolls once, not once per part:
  `StrainConfig.strain_check_type` (target difficulty `StrainConfig.strain_check_difficulty_level`, default 0) with
  the `MagicActivity.PUSHING_HARD` skill terms. The outcome tier selects a `StrainBurnReach` row
  (`world/combat/models.py`, an `OutcomeTierAward`): `reach_percent` of each part's share is what she **reaches**
  and the only amount debited. `clean()` enforces that a better tier never reaches less than a worse one. A tier
  with no row reaches 0%; the Required content page lists the missing tiers. A zero cap rolls nothing
  (`check_result` is None).
- **Strain units.** Reached points become strain units at the burned resonance's `Affinity.burn_value` (default
  1.00), summed over the parts. In `use_technique` they are the cast's burn power as they stand (`_burn_power`,
  no curve: `strain_to_intensity` and the player's extra-anima commitment were removed, #5424), and they reach
  damage and healing once, through the cast's power ledger (`burn_level_points`, #5671). Only the burn is
  rolled.
- **Hasty fall.** A caster whose acting aura (`acting_aura`) is dominantly Abyssal who burns resonance of any
  other affinity falls hastily on that part: the points are first converted at the Fall pair rate
  (`conversion_pair(source, abyssal).conversion_multiplier`) and valued at the Abyssal `burn_value`. A part with
  no Fall pair authored refuses the whole burn before anything is rolled (`BURN_NO_FALL_RATE`, "No Fall rate is
  set up for burning that resonance."). Corruption for the fallen points accrues on the burned resonance at the
  Abyssal coefficient times `CorruptionConfig.hasty_fall_multiplier` (integer tenths, default 20 = 2.0x), even
  when the burned resonance's own affinity (Celestial) has coefficient 0. It does not move to a mapped Abyssal
  resonance. Every other pairing burns raw.
- **Corruption.** `_build_resonance_involvements` gives the cast's whole intensity to the one resonance it is
  worked in (#5231; see "A cast is worked in one resonance") and counts the active combat pulls and the non-combat
  cast pull plus each burn part's points on that part's own resonance (`_add_burn_spends` and
  `_PullSpend.add_burn` in `world/magic/services/techniques.py`, `hasty_fall_points`). A pull on any resonance
  still involves that resonance, whichever resonance the cast is worked in. A coefficient of 0 (Celestial and,
  since #4751, Primal in the canonical values) means no corruption; only Abyssal casts add it, and it falls by
  daily decay, a Sineater's rescue and Sineating (a Sineater takes it on, #5177; the Rite of Atonement was
  removed, ADR-4751). The caster's share of the ordinary tick grows with her Abyssal share (see "The corruption
  part of a cast" below).
- **No engagement share.** The share of a burn's power that used to feed `CharacterEngagement.intensity_modifier`
  (`_share_strain_with_engagement`) was removed with the strain curve (#5424): a burn reaches damage only as
  points of the cast's level (`burn_level_points`). The `StrainConfig.engagement_share_percent` column stays until the columns are dropped.
- **One burn per declared action, resolved once at resolution (#5347).** Declaration only records what she asked
  (`commit_combat_pull` -> `_resolve_combat_burn` -> `burn.declared_burn`: `PullBurnPart` rows on
  `CombatPull.burn_parts` with `requested` and nothing reached; `burned_for` stays on `CombatPull` = `PullBurnAction`
  CAST or CLASH), refuses a burn that could never resolve, and pays the pull alone. As the action resolves,
  `techniques._fight_cast_burn` reads the request back (`declared_combat_burn`), adds every forced part from the
  cast's one resist roll, and resolves them under one ceiling and one strain roll, as a scene cast does; her parts
  are debited then (`debit_burn_parts`), the rows brought up to what was reached (`record_combat_burn`: `reached`,
  `valued_points`, `strain_units`, `hasty_fall`, `forced`) and the burn lines told. A declared cast that never
  resolves costs no burn. Only the action it was declared with
  (`use_technique(combat_burn_for=)`) gets its strain units and burn corruption, so a focused cast plus a clash
  contribution in one round is strained once; the engagement share follows it once. The pull's own cost still
  counts toward corruption for every cast in the round, as before. A non-combat cast resolves the burn inside
  `use_technique`, after the Soulfray gate. `PullBurnPart` rows on
  `SceneActionPullDeclaration.burn_parts` belong to a social action request's declared pull. A part is unique per pull and resonance, and a
  row has exactly one parent (a combat pull or a scene declaration). Both strain checks read situational perks:
  the combat burn passes a `SituationContext` with the live `CombatRoundContext`; the non-combat burn
  (`_resolve_cast_burn`) passes the cast's own `situation_ctx` when one was threaded, else a `SituationContext`
  for the caster with no target and `resolution=None` (no round to read, so combat-positioning situations never
  hold there).
- **One pull per round, one job per pull.** A `CombatPull` is unique per (participant, round). The web client
  sends the pull and its burn on exactly one dispatch: the clash contribution when a clash is chosen, the focused
  cast otherwise (`YourTurn` `buildFocusedJob` / `buildClashJob`). Sending it on both made the second commit refuse
  with "You have already pulled a thread this round." `burned_for` is recorded whenever a burn was asked for, even
  one that reached nothing, and is blank when none was.
- **Idempotent resubmit.** A submit is several dispatches; when a later one fails, the player submits again.
  `_commit_focused_pull` first checks this round's committed pull (`_focused_pull_already_committed`): the same
  tier and threads, with `burned_for` CAST when a burn is asked (blank when not) and every stored part naming the
  same resonance with the same points requested, is a no-op (no second charge, no second burn line); a part a
  Compulsion forced matches its resonance at any request at or below it. Any other pull is refused with
  `PULL_ALREADY_COMMITTED`. The client also leaves the pull off a retried submit once the job carrying it
  succeeded (`pullCommitted` in `YourTurn`'s round state). The clash path has no such check; the client guard
  covers it.
- **Refusals.** No strain check type designated: `ResonanceBurnUnavailable` / `BURN_UNAVAILABLE` (a pending cast
  refused at accept time degrades to the pull-fizzle path). Bad web value (not a list of `{resonance_id, points}`
  whole numbers, a negative number of points, a resonance named twice, points adding up above
  `MAX_RESONANCE_BURN` = 2**31-1): `BURN_INVALID` / `ResonanceBurnInvalid`, "What you burn must be a whole number of
  resonance, 0 or more." Balance below cost plus burn: `spend_resonance_for_pull(burn=)` refuses under the same
  lock and debits nothing. A web focused pull with a Soulfray warning and no `confirm_soulfray_risk` is refused
  (`PULL_NEEDS_SOULFRAY_CONSENT`) before anything is charged; telnet instead holds the declaration for
  `accept soulfray`.
- **Telling her.** `announce_burn` sends, on commit, one line per part: "You burn {reached} of {requested}
  {Resonance} resonance." (a hasty fall adds "; it falls at the pair rate to {valued}."). A part that reached
  nothing says why: "You burn none of the {requested} {Resonance} resonance you asked for: " then "you can burn
  none of it at this intensity", "you have no {Resonance} resonance left once the pull is paid", or "your strain
  check reached none of it".
- **Surfaces.** Telnet `cast` and `clash` take `burn=<resonance>:<points>[,<resonance>:<points>]`, valid only
  beside `pull=` (`_extract_burn_keyword` in `commands/pull_parsing.py`; the bare `burn=<n>` form and `resonance=`
  are refused with the burn usage text, a resonance named twice and a burn with no `pull=` are refused too).
  Web combat dispatch takes `pull_burn` (a list of `{resonance_id, points}`) beside `pull_tier` / `pull_thread_ids`
  (`_parse_pull_burn` in `world/combat/pull_helpers.py`). Web scene cast `POST /api/action-requests/cast/` takes
  `pull.burn` (the same list, `CastPullWithBurnRequestSerializer`); the social action endpoint takes none. The pull
  preview (`POST /api/magic/thread-pull-preview/`) takes an optional `technique_id` (only a technique she knows,
  `CharacterTechnique`; another is a 404), `burn_parts` (`[{resonance_id, points}]`; with none named, the pull's
  paying resonances are previewed at 0 points), `target_id` (the object the cast is aimed at, gated by
  `can_perceive`) and `wound_id` (the wound a heal mends). It returns `burn` = `{ceiling, capped, available,
  ceiling_tier_name, parts[]}`, one `parts` row per resonance `{resonance_id, resonance_name, ceiling,
  strain_units_per_point, hasty_fall, off_affinity, corruption_affinity_name, balance, requested, capped}`, plus
  `safe` (the safe amount below) and `power` (the cast's power line by line, `CastPowerPreview` from
  `world/magic/services/cast_preview.py`: `lines[]` of `{kind, label, value, detail, name}`, `total`,
  `primal_alone_total` with its affinity name and points, `surplus_waived`, `corruption_percent`); `burn`, `safe`
  and `power` are null without a technique. A part's `ceiling` is already capped by its balance once the pull is
  paid, and `available` is False when no strain check is designated or a part's hasty fall has no Fall pair. The
  preview takes every roll at its middle: the burn reaches what the balances and the one ceiling cap it to
  (`capped_burn`), nothing is rolled, written or announced to the room.
- **Web Strain area.** The burn is entered beside the pull, not in the pull dialog: in combat,
  `ActionDeclarationCard`'s burn input under the effort pills (`strainBurn` prop, fed by `YourTurn` from
  `usePullBurnPreview`; the anima strain slider is gone, #5424); on the scene cast, a Strain block of its own under the
  pull picker (`ActionPanel`, `useCastPullSelection`). `PullBurnInput` shows a row for each resonance with balance
  left after the pull is paid, each with its own amount and cells to the one shared ceiling; the corrupting row is
  marked with the safe amount and its surplus is hatched (`SafeAbyssNotice` draws only the warning
  past safe, with no heading and no safe number (the slider's "safe N" mark carries it), as one box that reads "Past the safe margin. This can cause mishaps and corruption." with no
  number, and one waiver line in a fight nobody can die in), and `CastPowerPreview` shows the server's
  power lines and the total (the API still carries `primal_alone_*`, but the web no longer draws the comparison line). A kindled line reads "Kindled
  {Resonance}" with its power beside it. The strain sentence reads "A strain roll decides how much of this burn
  takes hold." There is no separate corruption box. "Hasty fall. No rite, so it leaves extra
  {Affinity} corruption." stays on the row. The burn resets when the pull or the technique changes. A part a
  Compulsion set would take `StrainBurn.forcedResonanceIds` (chip "Set by the Abyss", locked); the preview does
  not carry it yet, so no caller passes it.
- **Authored numbers.** `StrainConfig.burn_per_intensity`, `safe_burn_per_spare_control`,
  `strain_check_type`, `strain_check_difficulty_level`; `StrainBurnReach` rows;
  `Affinity.burn_value`; `CorruptionConfig.hasty_fall_multiplier`; and for digging deep (#4738)
  `dig_deep_fatigue_category`, `dig_deep_fatigue_cost`, `free_dig_deeps_per_encouragement`. Migrations 0314
  (fields, `CombatPull` burn columns) and 0315 (`SceneActionPullDeclaration.burn`); #5347's single migration
  replaces those single-burn columns with `PullBurnPart`.
- **Web combat fix.** `CombatRoundContext._record_combat_declaration` used to drop the web declaration card's
  `pull_*` kwargs, so a pull declared from the web focused cast was never committed (only the telnet registry path
  and clash committed pulls). It now commits the focused slot's pull, with its burn, through
  `_commit_focused_pull`.

#### The safe amount, the surplus and the containment roll (#5347) [BUILT & WIRED]

A cast has a safe amount of the Abyss she may burn into it. The Abyss she burns past that is the **surplus**.
`safe_amount(sheet, threads, burn, control, intensity, waived)` in `world/magic/services/surplus.py` returns a
`SafeAmount` (`thread_share_percent`, `spare_control`, `safe`, `abyss_reached`, `surplus`, `waived`):

- **Safe** = floor(the Abyss's share of what is imbued in the pulled threads x the points the burn reached over
  every resonance) + max(control - intensity, 0) x `StrainConfig.safe_burn_per_spare_control` (default 1). A
  thread tied to a character the same account plays never counts toward the thread share
  (`played_by_one_account`), so one player cannot raise her safe amount through her other character. Her
  affinity skill is not an input: it already counts in the worth roll.
- **Surplus** = max(0, Abyssal points reached - safe). A game with no Abyssal affinity row has none. A cast in a
  non-lethal combat encounter is **waived** (`surplus_waived=not encounter.is_lethal` from the combat callers) and
  costs only the resonance; a scene cast with no encounter passes `surplus_waived=False` even though it runs
  `lethal=False` (that flag only guards death), so it pays the cost.
- **A wider mishap range.** `_resolve_control_mishap` adds the surplus to the gap between her intensity and her
  control (`max(0, intensity - control) + surplus`) before `select_mishap_pool`, so a surplus draws a mishap
  pool even when her intensity is under her control.
- **One containment roll.** `roll_containment(character, abyss_affinity, control, intensity, config)` in
  `world/magic/services/soulfray.py` rolls the Soulfray `resilience_check_type` plus her skill in the Abyss's
  affinity (`affinity_skill_terms`), with `control - intensity` as a modifier. `use_technique` rolls it once
  (`_surplus_draw`, a `SurplusDraw`) and the mishap draw and every Soulfray stage draw of the cast read that one
  roll in place of their own. With no Soulfray configuration naming a resilience check, each draw falls back to
  the cast's own roll. A stage draw with a surplus skips the stage's own penalty and outcome modifiers (they
  shape the roll it replaces).
- **Infection.** `EffectType.INFECT_FROM_SURPLUS` ("Infection from surplus") is a consequence effect with two
  columns on `ConsequenceEffect`, `infection_target` (`InfectionTarget`: `THREADS` "Threads she pulled", `AURA` "Her
  aura", `CORRUPTION` "Corruption") and `surplus_percent`; `clean()` requires both. Staff put the row in the mishap
  tier's pool and in the Soulfray stage pools, and `ConsequenceEffectInline` shows "Spreads into" and "Percent of
  the surplus". The handler (`_apply_surplus_infection` in `world/mechanics/effect_handlers.py`) moves
  `max(1, floor(surplus x surplus_percent / 100))` points through `spread_surplus`: into her **threads**, a
  trickle of each pulled thread's non-Abyssal leading resonance becomes its Abyssal counterpart
  (`change_thread_resonance`, split evenly, the remainder to the first thread; a Sanctum thread
  refuses through `thread_resonance_refusal`); into her **aura**, resonance of the most lifetime converts to its
  Abyssal counterpart at the authored Fall rate (`convert_resonance_amount` with
  `GainSource.SURPLUS_INFECTION`, which is in `AFFINITY_RATE_EXEMPT_SOURCES`); into her **corruption**, corruption
  accrues on the resonance whose burn reached the most Abyssal points
  (`accrue_corruption` with `CorruptionSource.SURPLUS_INFECTION`). Nothing moves, nothing raises and one line is
  logged when there is no surplus, no sheet, or no Fall rate. A draw with no surplus drops its infection rows
  from the pool before selection (`without_infection_rows`). A Mage Scar a surplus queues is marked with the
  resonance of the Abyssal part that reached the most (`ResolutionContext.burned_resonance`).
- **Telling her.** `_tell_containment` sends "You pushed the Abyss past the safe margin. You roll to contain
  it." then one sentence per infection that landed, on commit: "{n} {Resonance} in {Thread} turns to
  {Abyssal resonance}." for a thread, "The Abyss seeps into your aura." for the aura and "The Abyss adds to your
  corruption." for corruption. `TechniqueUseResult` carries `safe`,
  `containment_lines`, `containment_outcome` (the outcome tier the containment roll landed in), `power_parts` and
  `power_total`; the web cast result (`ActionResult`) shows the same sentences and the tier. The power is one row
  per part (`cast_power_parts`: "Technique 18", "Pull +4", "Kindled +7", one row per line the place added or
  took away, "Burned Cruelty +10", "Abyssal edge +3") and a total row, drawn by `CastPowerRows`
  (`ContainmentPanel.tsx`); telnet prints one line per part then "Power 35" (`power_part_texts`). A place row
  names what the place holds, with "here" (owner ruling 2026-11-30, `here_label`): the part of the cast
  resonance's kindling a charged room adds (`kindled_place_power`, split out of the Kindled row) and the place's
  resonance reaction read "Praedari here", and a perceived Primum source reads "Fire here" or "Water here"
  (`primum._place_label`; one she has not perceived still reads "Something here ..."). The other place rows
  come from the ledger's ENVIRONMENT stage (`place_power_lines`). The rows are saved on the cast's ACTION
  interaction as `InteractionPowerPart` rows (`persist_cast_power`, play state, purged with the ledger when the
  scene finishes) for scene casts, fight casts and clash contributions; a fight's own stages fold in
  (`outcome_power_parts`: the round's pulls join Pull, a ward is a "Ward" row). The scene cast panel and the
  log's detail view (`PoseUnitDetailPanel`, from `action-outcome-details`' `power_parts` and `power_total`,
  gated like the ledger) both draw them with `CastPowerRows`; the old "Power ledger" card is gone (owner ruling
  2026-11-30). The persisted ledger and the `power_ledger` payload stay for narration, `CastKindledLine` and
  staff.

#### The corruption part of a cast (#5347, ADR-5347-A) [BUILT & WIRED]

`cast_corruption_part(caster_sheet, config)` is the percent of a cast's ordinary corruption the caster takes. The
Abyssal share of her true aura sets it: from `full_corruption_from_share` she takes that share itself (60 percent
Abyssal takes 60 percent), and below it the larger of `light_corruption_percent` (the floor, default 10) and
`light_corruption_ratio_percent` (default 50) of her share. A caster with no aura, or a game with no Abyssal
affinity row, takes all of it (100). The admin fieldset is "Abyssal corruption and safe amount" on
`CorruptionConfigAdmin`.

#### A forced burn (#5347) [BUILT & WIRED]

A `Compulsion` whose want is `CompulsionWant.WORK_RESONANCE` ("Work a resonance into her magic") presses a
resonance into the next cast she makes with a pulled thread. A Compulsion never forces a cast with no pulled
thread (a place does, below). The resonance is `Compulsion.resonance` when set (a monster or Mage Scar; it forces
only from the condition's second stage), else the one her corruption presses now (`impulses.pressing_resonance`,
the strongest Compulsion-stage impulse whose situation holds; corruption's condition forces from the first cast).
`compelled_burn` (`world/magic/services/forced_burn.py`) rolls her resist (`Compulsion.check_type` against
`compulsion_difficulty`), unless a place tested the cast: then the place's roll is the cast's one resist roll and
the Compulsion reads that outcome. The condition's own struggle row for the outcome
(`ConditionStruggleBand.forced_burn_percent`, moved off `CompulsionResistBand` in #5347) names the share of
`burn_ceiling` that is forced. A corrupting place forces the same way, from its place condition's rows, with the
place's own resonance (see "The forced burn" under places); the two forced shares add on one cast. The share becomes one more burn part
marked `forced`: it rides the cast's one ceiling and one strain roll, corrupts like every other burn and counts
toward the surplus. The caster is told "You fail to resist. {Resonance} floods into your cast." NPCs never roll. Combat's round lock reads only
`ATTACK_OPPONENT` Compulsions (`active_compulsion`); `active_resonance_compulsion` reads only the new want, so a
heal is never charged because a resonance Compulsion is the stronger one. Breaking free of the
Compulsion (Break Free, which uses `attempt_break_free` and the condition's `break_free_*` fields in the "Break
Free" fieldset on `ConditionTemplateAdmin`, or a Rally that frees her) writes a Fortified `SceneConditionStage`
row, the one "shaken off for the rest of the scene" record a place condition's Fortified also uses, and corruption
does not lay that Compulsion again while the scene runs. Corruption's own Compulsion, which names no resonance,
presses the resonance of her strongest Compulsion-stage impulse (`impulses.pressing_resonance`).
The combat Compulsion card (`CompulsionBanner`) names the resonance and the check a cast needs, and offers Break
Free with its check and difficulty (`resonance_name` and `break_free_*` on the Compulsion summary). It does not
list the bands.

Journeys: `src/integration_tests/test_resonance_strain_journeys.py`,
`test_adding_the_abyss_journeys.py` and `test_the_abyss_wants_to_be_used_journeys.py`; properties:
`integration_tests/fuzz/test_burn_parts_properties.py`, `test_safe_amount_properties.py` and
`test_corruption_curve_properties.py`.

### Affinity edges, one affinity read, a crowded aura and held nudges (#5347) [BUILT & WIRED]

The record of why is `docs/adr/adr-5347-b-an-affinity-edge-is-an-additive-power-term-and-replaces-the-clash-tilt.md`
and `docs/adr/adr-5347-c-one-consent-rule-for-vow-perks-techniques-and-signatures.md`.

- **One affinity read.** `entity_affinity(entity, *, acting=True)` in `world/magic/services/entity_affinity.py`
  answers for a `CharacterSheet`, a `CombatOpponent` (its authored `affinity` first, else its sheet) and a bare
  `ObjectDB` (its sheet, else the latest opponent row it backs); a sheet reads her aura's `dominant_affinity`
  (the acting aura when `acting`, a worn alternate self included, else her true aura), and an entity with no
  shares reads None. The vow perk evaluators `attacker_affinity`, `target_affinity` and
  `wound_source_affinity`, the Soul Tether gates, the edge and the wound's source all read through it.
  `beaten_affinity(affinity)` is the affinity this one beats, in code and through the manager getters:
  Celestial beats Abyssal, Abyssal beats Primal, Primal beats Celestial.
- **The edge on a cast** (`world/magic/services/edges.py`, `affinity_edge_lines` in `power_terms.py`). The cast's
  channeled power is split by the affinity each part was worked in (`edge_parts_for_cast`: the cast resonance
  takes the technique's base, each burned resonance takes its share of the strain power bonus by its strain
  units). Each part whose affinity beats the target's gets one ledger line, "Edge against {a/an} {Affinity}
  target" (or "wound" for a heal; ", {Affinity} part" when the cast has more than one part), worth
  `power x AuraPowerConfig.affinity_edge_percent x the worth roll of that affinity x the percent kept after the
  target's skill` (floored). A target the affinity does not beat gives nothing, and a beneficial cast never takes
  a penalty. A hostile cast reads the target's affinity (`entity_affinity`, an NPC's authored affinity first) and
  the target's rating in its own affinity's skill, which shrinks the edge by
  `edge_mitigation_percent_per_skill_point` (default 0). A Mend technique reads the **wound's** source affinity,
  not the patient's (`mended_wound_affinity`), and a steel wound has none. A beneficial non-heal cast on an ally
  reads no edge. An NPC with no authored affinity and no sheet has no affinity, so no edge. One cast never rolls an
  affinity's worth twice: the cast resonance's own worth is reused and any other part's affinity rolls once with
  the cast's own stat (`roll_edge_worths`). The edge is an additive term (ADR-0158), itemised per part.
- **The edge on a defence** (`defence_edge_modifier`). On an NPC attack roll the defender's aura carries
  `ModifierContribution(AFFINITY, "Affinity edge")`: her edge over the attacker is
  `difficulty_points(1) x edge percent x her worth roll / 10000`; the attacker's edge over her is the same at full
  worth, shrunk by her skill in her own affinity and never below zero. It is added once in
  `npc_attack._with_wind_and_edge`, before `collect_check_modifiers`. No authored affinity and no sheet on the
  attacker, no aura on her, or no `AuraPowerConfig` row, gives nothing.
- **Authored numbers.** `AuraPowerConfig.affinity_edge_percent` (default 25) and
  `edge_mitigation_percent_per_skill_point` (default 0), in the "Edges" fieldset of `AuraPowerConfigAdmin`.
  `ClashConfig.affinity_tilt_coefficient` and `clash.affinity_tilt` are gone: the tilt never reached a roll.
- **The wound remembers its source.** `Wound.source_affinity` (nullable, `SET_NULL`) is stamped when a
  major wound is recorded (`_record_major_wound`, `_wound_source_affinity` in `vitals/harm/injuries.py`; #5436 renamed
  `WoundDetails` to `Wound`, and a minor wound carries none): the damage type's
  resonance's affinity when it has one, else the attacker's affinity through `entity_affinity`. Steel with no
  attacker affinity has none. The `WOUND_SOURCE_AFFINITY` situation reads it, so a healer's vow perk can answer a
  wound by what made it (`TARGET_AFFINITY` reads the target's affinity, optionally at a share threshold).
- **A condition can push a resonance or corruption.** `ConditionResonanceEffect` (`world/conditions/models.py`;
  natural key condition, stage, resonance, action) beside the other `ConditionOrStageEffect` rows: `action` is
  `ResonanceEffectAction.PUSH_AURA` ("Push into aura") or `ACCRUE_CORRUPTION`, `amount` is paid once, and
  `rounds_to_take_hold` is how many rounds the condition must stay on the bearer first. The row has no
  severity scaling. A condition that paid every round would let a bearer who does nothing gain resonance without
  limit, so it pays once and ends. `_apply_resonance_effects` (`world/conditions/services.py`) runs only at a
  combat or scene round end for active, unsuppressed instances, adds one to `ConditionInstance.rounds_held`, and
  when the count reaches the row's `rounds_to_take_hold` pays and removes the condition (`remove_condition`);
  nothing is paid between scenes or on a settled tick. A push goes through `grant_resonance(source=GainSource.CONDITION_EFFECT)` (so her earn rate and bonus
  roll apply, and the source is not in `AFFINITY_RATE_EXEMPT_SOURCES`), corruption through `accrue_corruption`
  (`CorruptionSource.CONDITION_EFFECT`). A bearer with no sheet is skipped, and Break Free before the payout ends
  the condition and so pays nothing. The bearer is told "{Condition} takes hold. {N} {Resonance} enters your
  aura." or "{Condition} takes hold. It adds to your corruption." once, at the payout. It sits on `ConditionTemplateAdmin` and `ConditionStageAdmin` as "Resonance effects".
- **A crowded aura slows Celestial gain.** `earn_scaling.scale_earned_gain(sheet, resonance, amount)` is the one
  place a gain is scaled: the affinity's `earn_rate_percent`, then `crowded_aura_percent(sheet, affinity)`, the
  larger of her aura's share in that affinity and `Affinity.other_affinity_gain_floor_percent` (default 100, so
  no slowdown; staff set 5 to 10 on Celestial). A gain of at least 1 is never scaled to nothing, and nothing is
  taken away, only slowed. `grant_resonance`, the marking preview (`marking._full_size`, so a shrunk-gain line
  agrees with the grant) and Redemption's ceremony multiplier (`fall_redemption._perform_fall`, scaled by the
  target affinity's crowding) all read it. The floor sits in the "Gain in a crowded aura" fieldset of
  `AffinityAdmin`.
- **The dark self pays its act.** `trigger_transformation` takes a `TransformationCause` (`COMMAND`, `TECHNIQUE`,
  `AUDERE`, `MOON`, `TRIGGER` in `world/forms/constants.py`). A voluntary cause
  (`VOLUNTARY_TRANSFORMATION_CAUSES`: command, technique, audere) pays the `AlternateSelf.assumption_act`
  (a `CompromiseActType`, nullable) through `grant_compromise_resonance` when she was not already wearing the
  self; the moon and a flow's reaction never pay. A technique's transformation is applied to the caster's own sheet
  (`_apply_assume_alternate_self_effects`), so it pays her.
- **The Sinner gate.** A Soul Tether's Sinner needs some Abyss in her: an Abyssal share above 0 in her true aura,
  or corruption on any of her resonances (`_has_some_abyss`, `soul_tether._validate_affinity_gates`). A
  Celestial-primary Sinner with a little Abyss passes. The Sineater gate stays: not Abyssal-primary
  (`entity_affinity(sheet, acting=False)`, so a worn alternate self never counts).
- **A held nudge** (`world/conditions/consent.py`). Any condition a cast lands whose category `alters_behavior`
  is a nudge, whether the technique's own applied conditions, a thread perk on the caster's technique thread or a vow perk's
  added effect carries it (ADR-5347-C, maintainer ruling 2026-11-30). The shared `apply_technique_conditions`
  seam applies every row at once, then `hold_behaviour_changes` holds each newly landed nudge on another player
  character (`needs_consent_hold`: not the caster, and `is_player_character`): `ConditionInstance.awaiting_consent=True`
  with `is_suppressed=True`, so the ~20 readers of a condition ignore it, and the bearer is told on commit what
  offers it (`offer_sentence`, the part named by `NudgeOffer` / `NudgeSource`): "{caster}'s {technique} mended
  you" (or "reached you" for a technique that is not a Mend), then "and offers {name}." for the technique's own
  condition, "Their perk {perk} also offers {name}." for a thread perk's (`NudgeSource.THREAD_PERK`, #4458;
  it was "Their signature {signature}"), or "Their vow perk {perk} also offers {name}." for a vow perk's, then "Type 'nudge accept {name}' ... Decline, and you keep the heal."
  (or "Decline, and the rest of the cast stays."). The heal and every other row land at once, and no cast
  waits for consent because of a nudge. A nudge on an NPC or on
  the caster herself applies at once with no hold, for the caster's own vow rows and an ally's alike, on both
  cast paths. `answer_condition_consent(instance, accept=)` lifts the hold (accept) or removes the row
  (decline, only a held row, never a condition she already carried); `ConsentNotPending` refuses any other.
  Surfaces: the `answer_condition_consent` action (bearer only), telnet `nudge` (lists held nudges) and
  `nudge accept|decline [<condition>]` (`CmdNudge`, `commands/conditions.py`), the REST list
  `?awaiting_consent=true` on the own-conditions endpoint (a held nudge is suppressed, so the plain list hides
  it) and the web `NudgeConsentPrompt` (`frontend/src/conditions/`), which reads `nudge_source` and
  `nudge_source_name` off `ConditionInstanceSerializer` (`offer_of` reads the part back from the condition's
  provenance) so the card names the same part the telnet line does. `VowAddedEffectAppliedCondition.clean` no
  longer refuses a behaviour-altering condition. The pre-cast whole-cast consent a technique's or a
  signature's (since #4458, a thread perk's) own behaviour-altering condition used to take (`technique_alters_behavior` /
  `cast_requires_consent`, the PENDING benign route) is removed (ADR-5347-C).
- **Loved ones and the covenant kindle resonance.** The two thread situations of #5347 are in "Kindled
  resonances". Choosing her dark self pays its act, above.

Journeys: `src/integration_tests/test_affinity_edges_journeys.py`, `test_crowded_aura_journeys.py`,
`test_corrupting_and_redemptive_heals_journeys.py`, `test_held_charm_journeys.py`, `test_mending_a_wound_journeys.py`,
`test_your_resonances_journeys.py`; properties: `integration_tests/fuzz/test_affinity_edge_properties.py`,
`test_crowded_aura_gain_properties.py` and `test_kindled_share_properties.py`.

### A cast is worked in one resonance (#5231, ADR-5231) [BUILT & WIRED]

Characters draw strength from a feeling (a Primal resonance) and from what they do to others (a Celestial
or an Abyssal one). In casting that becomes a choice: a cast is worked in exactly one resonance, and the
cast's power and its corruption both follow it. The record of why is `docs/adr/adr-5231-a-cast-is-worked-in-one-resonance.md`.

- **Which resonance.** `cast_resonance_for(character, technique, preferred, *, refuse_off_thread=True, sheet=, alt_resonance=)`
  (`world/magic/specialization/services.py`) returns the named resonance, else a worn alternate self's, else the
  leading resonance of the Gift's thread (`_effective_variant_resonance`'s order). A caster with no thread on the
  Gift (a role-granted technique on a Gift she does not hold, a sheetless NPC) works the resonance she named when a
  role thread holds it, else the Gift's own first resonance in the order Primal, then Celestial, then Abyssal
  (`_first_unthreaded_resonance`), so nobody is corrupted by a default she did not pick. A technique with no Gift,
  or a Gift with no resonances, is worked in none and adds no corruption. Choosing the base form does not change
  it: the form and the resonance are separate choices. A caller listing several techniques for one character
  passes her sheet and her worn alternate self's resonance in (`sheet=`, `alt_resonance=`), so the list reads
  each once.
- **One test for a named resonance.** `resonance_on_gift_thread(character, technique, resonance)` returns the
  resonance when a thread her forms of the technique come from has a row for it, else None. Those threads are the
  Gift's thread and the threads `technique_forms._candidate_threads` lists (`_threads_the_forms_come_from`), which
  for a technique a covenant role granted is the role's thread, so picking a form the screen offers is never
  refused. `cast_resonance_for` raises `ResonanceNotOnGiftThread` ("That resonance is not part of this Gift's
  thread.") when a named resonance fails it; `declare_action`, the telnet cast, the web dispatch and
  `request_technique_cast` all refuse the same way before anything is charged: the combat doors run the
  declaration's own `refuse_resonance_off_thread` before committing the pull, so a refused choice never changes a
  balance. A stored choice that fails it later (the thread lost the resonance since) falls back to
  the default and never refuses or aborts: round resolution (`resolve_combat_technique`) and the accepted
  risk-gated hostile cast (`_stored_cast_resonance_still_held`) both pass the result of this test on, not the
  stored value. A bad id reads
  "Resonance not found." on the web and on telnet.
- **Where the choice rides.** Scenes: the body key `preferred_resonance_id` into `use_technique(preferred_resonance=)`;
  a hostile cast awaiting the target's risk acknowledgement stores the validated named choice on
  `SceneActionRequest.cast_resonance` and use it when the request resolves; the field means one thing, the
  resonance the player named while the request is pending (null: she named none), and an immediate cast or an
  accepted hostile cast writes nothing to it. Fights: `declare_action(cast_resonance=)` stores
  `CombatRoundAction.cast_resonance`, the record of the resonance the declared cast is worked in; the web body key
  and telnet's `variant=<resonance>` both arrive as `preferred_resonance_id`; every other combat declaration
  writes the field back to None, while a passive-slot call keeps the focused cast's value unless the thread has
  lost it since, which drops it to None. A passive-slot call also keeps the focused cast's Fury step, its
  resonance and its accepted Soulfray risk (#5838); a new focused cast replaces all three, so one with no
  Fury step takes the earlier step away, and a passive sent before the cast takes nothing from it.
  An enchanted Strike names no resonance and shows no picker: it is always
  worked in the default resonance (a worn alternate self's, else the Gift thread's leading one), and its combat
  descriptor carries no `cast_resonance_options`. A scene cast confirmed after the Soulfray warning carries the resonance, the
  form, `cast_openly` and any pull.
- **Corruption follows it.** `_build_resonance_involvements(character=, runtime_intensity=, cast_resonance=, ...)`
  gives the whole intensity to the cast's resonance as its `stat_bonus_contribution` and gives no other resonance
  any; a pull's spend still attaches to the resonance that paid for it, so a pull paid in Abyssal corrupts
  whichever resonance the cast is worked in. `accrue_corruption_for_cast` then scales by how Abyssal the
  caster is (`cast_corruption_part`, #5347): `part` is the Abyssal share of the caster's own true aura
  (`CharacterAura.percent_for`; a caster with no aura counts as fully Abyssal, and neither her settled shares nor
  a worn alternate self are read) once it is at or above `CorruptionConfig.full_corruption_from_share` (50), and
  below that the larger of `CorruptionConfig.light_corruption_percent` (10) and `light_corruption_ratio_percent`
  (50) of her share, so the part grows as the aura darkens (before #5347 it was a flat 100 above the switch and
  the light part below it); a game with no Abyssal affinity row takes the full part and never raises out of a
  cast. For each resonance the cast involves,
  `tick = ceil((ordinary * part / 100 + hasty_fall) * leak_percent / 100)`: the light part reduces the ordinary
  tick, which includes a pull paid in an Abyssal resonance, and never the hasty-fall part; the single rounding
  up means any corruption a cast adds is at least 1. `_raw_tick` is exact (a `Fraction`), and the light part is
  read only when some ordinary tick is above zero. With `light_corruption_percent` at 100 the
  reduction is off but the one rounding still differs from the old two-step rounding in a few cases: an ordinary
  tick of 1.1 with a 90 percent alternate-self leak rounded up to 2 and then to 2, and now rounds once to 1.
- **Power follows it.** `PowerTermContext.cast_resonance` (set by `use_technique` through `_derive_power`).
  Every resonance-tied power term follows the one resonance the cast is worked in, never every resonance on the
  Gift's thread: `cast_working_resonances(character, technique, cast_resonance)`
  (`world/magic/specialization/services.py`) returns `[cast_resonance]` when the cast has one and falls back to
  `gift_resonances_for` only where there is none (a caller that is not a cast, a sheetless caster, a technique with
  no Gift). It feeds the touchstone term and the aura term's resonance standing and affinity alignment (the payers
  of pulled threads still join the alignment's working affinities), the resonance scope of a POWER target in
  `_partition_power_targets` and of a maneuver-effect target (`technique_effect_context(cast_resonance=)`), and
  the place's reaction (`evaluate_resonance_environment(cast_resonance=)`, which still reads a worn alternate
  self's affinity). A clash contribution reads the same default as a cast (`cast_resonance_for` with nothing
  named). So a cast worked in her Primal resonance collects none of the power tied to her Abyssal one and takes
  none of its corruption, and the same cast worked in the Abyssal resonance gets both.
  `kindled_cast_power_term` adds `kindled_cast_strength_here`: `KindledStrengthTier.cast_power` scaled by the affinity's
  `kindled_boost_percent` (`scale_by_kindled_boost`, `services/kindled_math.py`, the one scaling the pull levels
  also use) of the cast's resonance, whole, the strength read with `kindled_for` (her live fight and mission, no
  act, the read Fury and the "Resonances" panel use). In a charged place the part the place adds counts at her
  share of the affinity there (#3771). Since #5347 every other kindled resonance
  on a thread the cast pulls adds its own `kindled_cast_strength` by its share of that thread, floored per thread
  and summed, for free (`kindled_cast_parts` returns each resonance's part, the cast's own first, and
  `PowerTermContext.pulled_threads` carries the threads; the place's share applies to the cast resonance's part
  only). It adds nothing when the cast's resonance is not held or not kindled, and the cast resonance's part
  applies whether or not the cast pulls a thread: suppression by a pull was tried and removed, because it could
  not be made exact (it dropped the power for a pull that gave the cast nothing, such as a payer with no perks, a
  pull paid in an unkindled resonance, or an automatic defensive pull). Kindling's levers stack: giving in (Fury),
  Dig deep, a pull's kindled boost and the kindled cast power can all feed one cast, so with a `cast_power` of 6 at
  Abyssal's 150 percent the cast term is 9 on top of whatever intensity Fury bought. That is the rule, not a
  double count; staff tune `cast_power`.
- **The list of options.** `cast_resonance_options(character, technique, *, sheet=, kindling=, alt_resonance=, lines_cache=)`
  (`world/magic/services/cast_resonance_options.py`) returns one `CastResonanceOption` per resonance on the Gift's
  thread, leading first; a worn alternate self's resonance that is not on the thread is added as its own first entry
  marked `is_default`. A caster with no thread on the Gift has only her default entry, so no picker shows and
  nothing offered would be refused. Each carries `is_default`, the kindled strength and reasons (already through the persona
  display map), `stronger` and `adds_corruption` (its affinity's `corruption_coefficient` above 0). `stronger` is
  true for the single entry whose cast strength (`kindled_cast_strength_here`) is highest and above the default entry's
  (`stronger_marks` in `services/kindled_math.py`, one rule with a per-entry baseline that the pull dialog's payer
  options use too); a tie marks none. A caller listing several techniques reads the kindling once
  (`kindling_by_resonance`), and her sheet and worn alternate self's resonance once, and passes one `lines_cache`.
  Each entry also carries `place_hints`, the lines about a place that tests casts of its affinity where she stands
  (#3771, `place_hint_texts`), empty when none does. It is separate from `available_technique_forms`, which lists a resonance only where
  a variant form resolves and also feeds the sheet and two staff builders. The scene cast payload
  (`resonance_options` on each castable technique, `world/scenes/action_serializers.py`) and the combat availability
  descriptor (`cast_resonance_options`, `actions/player_interface.py`) both carry it; the pickers
  (`CastResonancePicker`) send `preferred_resonance_id` only for an option that is not the default.
- **Earning.** `grant_resonance` scales by `resonance.affinity.earn_rate_percent`: Abyssal resonance grows
  fast for anyone who earns it, whatever her main affinity, and, since #5347, a crowded aura slows what comes in
  (see "A crowded aura slows Celestial gain"). The deed decides what is earned, whichever resonance powered
  the cast.
- **Staff must author** each resonance's colour, `Affinity.kindled_boost_percent` (Abyssal's larger), each
  kindled strength's `cast_power`, and may tune `light_corruption_percent`, `light_corruption_ratio_percent`, `full_corruption_from_share` and
  `own_side_tolerance_percent`. Each starts at a neutral value (grey, 100, 0, 10, 50, 15).

### Kindled resonances (#5124) [BUILT & WIRED]

A resonance is **kindled** when something it cares about is present. Players read which of
their resonances are kindled, how strongly in a staff-named word (Faint, Strong and Blazing to
start) and what kindled each one; the numbers never leave the server. Kindling works wherever a
pull, a Dig deep, a Rally, a give-in or an earning can happen: combat, missions and ordinary
scenes. It is decided by rule, built first for missions with no GM; a GM can also kindle by hand, and
a clear moment in play kindles by itself (#5614, #5618), and so does a mood her player declares with a reason. The word
"stirred" appears nowhere. Why Fury's anchor person became a resonance and the bond is now
one situation among many: `docs/adr/adr-5124-furys-anchor-person-became-a-kindled-resonance.md`.

- **Authored rows** (`models/kindling.py`, all admin-authored on the Resonance and Affinity pages,
  and the singleton Kindling config page). `KindlingSituation` inherits `SituationRequirementMixin`
  (so it reads the same param columns a vow perk situation does) and names a `Situation` from the
  covenants library, set on a `resonance` or, once, on an `affinity` for every resonance of that
  affinity, or, for a thread situation (`THREAD_KINDLING_SITUATIONS`, #5347), on neither (the check
  constraint `kindling_situation_one_source` demands exactly one of the three; staff author the
  thread rows in the Kindling config page's "What kindles the resonances of her threads" table,
  `ThreadKindlingSituationInline`, since no Resonance or Affinity page can hold them); `strength` is a rank (blank reads it from the
  source: the bond tier (the tier the tie's relationship depth reaches, `tier_reached_at_depth`,
  #5354), the condition severity or the place's charge step (#3771); `clean` refuses blank on a situation with no
  such source), `is_active`, `display_order`, `reason_text`. `KindledStrengthTier` (natural key
  `rank`; `name`, `min_bond_tier`, `min_severity`, `pull_levels`, `give_in_max_depth`,
  `give_in_bonus_percent`, `give_in_ease_tenths`, `dig_deep_scale_percent`, `earn_percent`, `cast_power` (#5231), `size` (#5424: with a size the
  cast gains a share of a level and `cast_power` is not used; blank keeps `cast_power`); 0 on a reach
  column means "not reached that way"). Staff set every column but `rank` in the "What each strength
  gives" table on the Kindling config page. Code compares `rank` (1, 2, 3) and never a name.
  `KindlingConfig` (singleton: `harm_property`, the condition property that marks harm a holder
  laid, so a feeling that comes from their own harm does not count as shared; and, since #5327,
  `recorded_act_days` (default 90: how long an unmarked act stays pointable) and, since #5614,
  `mood_fatigue_cost` (default 1: the base fatigue one level of a declared mood costs), read through
  `get_kindling_config()`, which creates the row when none exists),
  `KindledDeedAward` (an `OutcomeTierAward`: `amount` earned per outcome; a tier above Critical
  Success with no row reads the nearest lower success tier's when a deed is earned and when it is
  marked, #5381),
  `AnimaRitualResonanceAward` (#5181, an `OutcomeTierAward`: `amount` an Anima ritual with a partner earns per
  outcome, split between its two picks by the aura's settled shares, #5280; a tier with no row earns nothing) and
  `RallyKindlingStrength` (an `OutcomeTierAward`: the strength a roll's result kindles at; a
  Rally reads it for the ally it encourages and a failed Rally has no row and kindles nothing; a moment that
  comes from a character's own roll reads it too (see "Clear moments" below), and a result with no row
  adds nothing to the moment row's strength; the default-rows button makes
  Partial rank 1, Success rank 2 and Critical Success rank 3). `Resonance.feeling` is a Property FK: the feeling
  that `OWN_FEELING`, `SHARED_FEELING` and `TARGET_IN_STATE_THEY_CAUSED` look for on a condition.
  `missions.MissionTheme` (`themes` M2M on `MissionTemplate` and `MissionOption`) is what
  `MISSION_THEME` reads; a theme is not a mission category.
- **Stored kindling** (`Kindling`): a Rally, a GM or a clear moment is stored
  (`source` RALLY, GM or MOMENT, `strength` rank, `encounter` XOR `scene`, `kindled_by`,
  `situation_row`). A Rally row ends with the encounter (`_live_kindlings` ignores a completed one), and a
  GM row with the scene. A moment row ends with its scene, or with its fight when no scene was running.
  Every other kindling is read live from the situations, so it can never go stale.
- **Clear moments (#5614, #5618, ADR-5614, ADR-5618) [BUILT & WIRED].** A moment is something that just
  happened, so it cannot be read back from the scene and the call site says that it happened. It costs no
  fatigue, adds no picker and writes no line to the room. A pose's Reach or Mark is not a moment.
  - **One writer** (`services/kindling_moments.py`). `kindle_situation(sheets, situation, outcome=,
    chance_percent=)` looks at each resonance in a character's aura. It picks the strongest active
    `KindlingSituation` row of that situation (`Resonance.cached_moment_rows`, a `PrunedCachedProperty`
    that a row's save or delete pops; a row with a `threshold_percent` counts only for a chance at or
    under it). `kindle_moments` writes one `MOMENT` kindling for each character, resonance and scope. The
    scope is the active scene of the character's location, else the open fight. With
    neither, or with no `KindledStrengthTier` written, nothing is written. With no moment rows authored,
    nothing kindles. `kindle_moments` takes everyone the moment reaches in one call. It reads the tiers and
    the open fights once for all of them, and the stored rows once for each scene or fight.
  - **Only raised.** The strength is at least the lowest written rank. A later moment never lowers it. An
    equal moment asked for by a different row takes over the reason.
  - **Taking back** (`take_back_moments`). Each write returns a `MomentChange`. Undoing one deletes a
    kindling the moment made, or restores the earlier strength and row, and only while the kindling still
    has what that change gave it. It cannot restore a moment that changed nothing: a weaker one, or the
    same row again, that lands between a change and its taking back goes with it.
  - **Strength.** A find, a spectacle and a completed goal take the row's `strength`, never the roll's, so
    a find's strength cannot tell its player whether the answer was right. A roll at long odds, a
    success on a goal or a like, another try and digging deep take the higher of the row's strength and
    the `RallyKindlingStrength` row for the result.
  - **The reason line** (`_live_reason`). A moment kindling reads the `reason_text` of the row it names in
    `Kindling.situation_row`. A blank one reads `Your <resonance> is kindled by <what>`, where <what> comes
    from `MOMENT_KINDLED_BY` (`covenants/perks/constants.py`). The line names the feeling and not the
    event. A kindling whose row is empty (staff deleted it, or it is older than the column) reads `Your
    <resonance> is kindled`. The `Situation` labels in the table below are read by staff only, in the
    admin. The panel reaches the character's own player and staff only; aura sight shows others which
    resonances are kindled and how strongly, never the reason (#5642). `gm_list_kindling` filters
    `source=GM` and shows no moment rows.
  - **The default-rows button** (group "Moment kindling", `_MOMENT_ROWS` in
    `world/seeds/default_rows/magic_rows.py`) writes one row for each of the 19 moments in the table beside a
    roll at long odds, on Medita (revelation), Vola (spectacle), Civitas (victory), Arderi (joy) and Firma
    (determination), with a blank reason. It finds a row by its situation alone, so a row that staff moved,
    retuned or switched off is left as it is. The group "Kindling" has the row for a roll at long odds
    (Audax, #5640). The Required content row `primal-moment-rows` lists each of the 19 with no
    active row.

| Situation (label staff read) | Called from | Reaches |
|---|---|---|
| "A roll at long odds" | `perform_check` (`checks/services.py`) | the roller |
| "An enemy's weakness was found" | `covenants/weakness.py` `_announce_reading` | the fight's room; for a hidden cast only those who saw the caster |
| "An Insight came in a fight" | `covenants/insight.py` `_announce_insight` | the same |
| "A foe was sized up by a vow" | `combat/consider.py` `consider_opponent`, only the vow's reading and only when first made | the one who looked |
| "A group was read in a standoff" | `standoffs/services/verbs.py` `standoff_read`, when something is revealed | every active participant |
| "A hidden condition was found" | `forms/services/study.py` `study_person`, the first read of a named condition in a scene | the one studying |
| "A masked face was given a name" | the same file, `_study_identity`, a true or a false name | the one studying |
| "A clue was found" | `clues/services.py` `search_room` and `_grant_triggered_clues` (walking in, picking up an item) | the finder |
| "A secret or a codex entry was learned" | `secrets/gossip.py` `seek_gossip`; `mechanics/effect_handlers.py` `_grant_codex`, when the entry becomes known | the learner |
| "A great display" | `combat/spectacle.py` `apply_spectacle`; `audere.py` `shake_witnesses` outside a fight | those who saw it: the fight, or the room outside one |
| "An extreme botch" | casts: `pc_broadcast.py`, `scenes/cast_services.py`; other rolls: `record_consequence_outcome` | casts: those who noticed; other rolls: those the roll's line reached |
| "A critical success against the odds" (`threshold_percent`, 10 by default) | the same places | the same |
| "Magic got away from its caster" | the two cast places | those who noticed the cast |
| "Someone was sent flying" | `combat/services/sent_flying/sent_flying.py` | the fight's room |
| "A vision came" (the line names no deity) | `worship/prayer_services.py` `send_vision` | the recipient |
| "A roll about a goal" | `quirks/check_context.py` | the roller |
| "A goal was completed" | `goals/services.py` `complete_goal` | the goal's owner |
| "Success at something liked" | `quirks/check_context.py`, on a success only | the roller |
| "Another try after a failure" | `quirks/check_context.py` | the roller |
| "Digging deep" | `combat/dig_deep.py`, after the roll, so it never helps that roll | the one digging deep |

  - **Two things at once.** A cast that is both a spectacle and a mishap is one pass
    (`kindle_cast_spectacle`): each resonance takes its strongest row and is written once.
  - **No stale row.** A moment is written inside the act's transaction. The stored rows are always read from
    the list their scene or fight keeps (`cached_kindlings`, #5642), which a write drops and a rollback drops
    too. An act that rolls back leaves nothing behind.
  - **Who a hidden cast reaches.** A find reaches only those who saw the caster (`CastAudience.full`,
    through `attributed_only`). A spectacle reaches the caster and those who noticed that something was
    worked (`full` and `vague`, `sheets_who_noticed`), never those who saw only the effect. A shared
    moment reaches NPC sheets in the room too.
  - **A later line that names a hidden caster.** A line written after the cast (the weakness a player picked, a
    team combo's finisher) rolls nothing again. `audience_of_resolved_action`
    (`services/cast_observation.py`) reads who saw the caster from the stored row of the cast's round action;
    `PendingSelection.round_action` keeps that action for a weakness pick. An ephemeral fight stores no row,
    so after a cast that could have been hidden only the caster reads the line (for a combo, the contributors).
    The line for a staggered wind-up is written while the cast resolves, so it takes the cast's own audience.
    The line for a boss's broken wall still goes to the whole room and names only the contributors with a
    contribution the room could see (`resolved_action_was_hidden`); with none it is "<boss>'s wall breaks!".
    A debuff or a suppressed lieutenant can land a round after its cast, so from someone who has cast hidden
    in the fight it never counts as seen.
  - **Other rolls** (`record_consequence_outcome`, unless `is_cast`) reach `roll_onlookers`: the receivers
    of a receiver-scoped line, else the room. A scene that stores no line kindles the room
    (`kindle_room_roll`). The record of a challenge attempt carries no line, so it kindles nobody by
    itself.
  - **A goal.** `open_check_context` kindles the goal before the tagged roll is made. A cast therefore has the
    power of it. A success raises it, a partial success leaves it, and a failure takes back what this
    try lit and nothing earned before.
  - **A like** kindles on a success only, never on a crash-out.
  - **Another try** kindles as the context opens when a failed roll about the same goal or quirk is
    remembered in the room (`failed_try_key` in `LineCooldowns`, in memory), and stays whatever the
    result. The failure itself kindles nothing. A success at that entry, the end of the scene, a day or a
    restart forgets the failure.
  - **A stopped roll** (`release_check_context`) takes back what opening the context lit.
  - **Roll at long odds.** `perform_check` calls its hook beside `_award_check_development`, inside `if not
    silent:`, on the rolled and the forced path. A roller with no sheet, and a roll with no result chart,
    are skipped. The chance is `standing.slid.at_least(SUCCESS_TIER_MIN_LEVEL) * 100`. The row for it is
    authored by staff, with a `threshold_percent`.
  - **What does not count.** Magic that gets away in a clash, a social action, a standoff or a battle
    kindles nothing: only the two cast places raise that moment. Spotting someone hidden with Search, and a
    secret stored without telling its player, kindle nothing. Fury and devotion have no moment of their own.
- **A declared mood kindles (#5614, ADR-5614) [BUILT & WIRED].** The game cannot read most Primal
  moments (only her player knows whether a drink was joy or grief), so her player says what her character
  feels and why. A mood is a `MoodOption`, the word staff wrote and `feel` already set. Before #5614 it
  was inward and silent and did nothing; now a word with a reason lays a hidden condition on her, and
  the `OWN_FEELING` situation reads that condition (below). A reach or a mark kindles nothing: a reach
  says what a pose shows the room and earns, and a kindling follows from what her character feels about
  the situation (owner ruling, 2026-12-20).
  - **What a player does.** On the web, the pose composer's Feeling row: a word, "Why" and "Add" (the levels to add, 1 by
    default). On telnet, `feel <mood>`, `feel <mood> because <reason>` and
    `feel <mood> depth <depth> because <reason>`; a word may have a space in it. `feel` alone lists what
    she feels and changes nothing, and `feel clear` drops her free feelings (owner rulings, 2026-12-21).
  - **Everything she says is a feeling, and her mood is all of them.** A word with a reason, whose option
    names a condition, is a feeling with depth: it kindles and costs fatigue. A word with no reason, or
    one whose option names no condition, is a free feeling: no depth, no cost, kindles nothing, and a
    feeling she already carries is left as it is. She can carry several at once, and a new one replaces
    nothing. Nothing stores a mood: `feelings_felt(sheet) -> list[FeelingFelt]` gives every feeling she
    carries (those with depth first, deepest first, then the free ones in the order she said them) and
    `mood_words(sheet)` gives their words. Her `feel` list, her conditions panel, her sheet's Mood row
    and a study of her all read those two. `CharacterSheet.current_mood` is gone (migration 0217; play
    state, nothing carried).
  - **A feeling needs a scene.** `declare_mood` and `pending_mood_from` call `_scene_here`, which
    refuses with `TARGET_UNAVAILABLE_MESSAGE` and `RefusalReason.NO_SCENE` ("That cannot be done now.
    No scene is running here.") where `get_active_scene(location)` finds none. That holds with or
    without a reason, on `feel` and on a pose, and nothing is charged. `feel` alone still answers.
  - **A free feeling is kept in the room's memory, never in a table.** `_remember_free_feeling` starts
    `free_feeling_key(sheet_pk, mood_pk)` in `Room.line_cooldowns` (`world/narrative/line_cooldowns.py`,
    kind `FREE_FEELING`); `_free_feelings` reads the room's waiting keys and resolves each word through
    the identity map, and `clear_free_feelings` forgets hers. `Scene._forget_scene_memory` forgets the
    kind when the scene finishes. A server restart drops them, as it drops every other scene memory.
  - **Her feelings are cached.** `character.feelings` (`CharacterFeelingHandler`, `magic/handlers.py`)
    keeps, for each condition a mood word names that she is aware of, the word and her latest reason:
    her own when she declared into it (`declarations_into`), else the first word naming the condition
    and no reason (a GM laid it). Depth is read from the condition row in her cached condition handler.
    The handler loads once (two queries) and is worked out again when `declare_mood` calls
    `invalidate()` or when her condition rows change (`ConditionHandler.version`, raised by its own
    `invalidate()`). A repeat `feel`, sheet read or study makes no query for her feelings.
  - **One function writes, three actions call the service** (`services/moods.py`, types in
    `types/moods.py`; actions in `actions/definitions/mood.py`). `declare_mood(sheet, mood, *,
    reason="", depth=1) -> MoodDeclared` is the one writer. `SetMoodAction` (key `set_mood`, inputs
    `mood` (required), `reason`, `depth`; telnet `feel <mood> ...` and the web's action dispatch) calls
    it. Its lines: "You feel <word>." for a word that added no level; and, once at least one level was
    added, "You feel <word>. Depth <carried>/<cap>. Cost: <cost> <kind> fatigue." (the cost worded as Dig
    Deep's line is) where `<carried>` is the
    depth she now carries, `<cap>` the condition's `max_stacks`, `<cost>` the fatigue actually charged
    and `<kind>` mental or social (`MoodDeclared.carried`, `.cap`, `.fatigue_charged`, `.fatigue_kind`).
    `ListFeelingsAction` (key `list_feelings`; `feel` alone) reads "No feeling declared.", or "You feel
    <words>." (joined with `iter_to_str`, Oxford comma) followed by one line for each feeling with depth,
    "<Word>: depth <n>/<cap>. <her reason>". `ClearMoodAction` (key `clear_mood`; `feel clear`) calls
    `clear_free_feelings` and reads "Feelings with no depth have been removed."; feelings with depth stay. The pose is the
    other door: `mood_id`, `mood_reason` and `mood_depth` ride on `PoseAction` (the websocket pose) and
    on `POST /api/interactions/submit-pose/` (`MoodFieldsMixin`, `PoseSubmitSerializer`).
    `pending_mood_from(sheet, params)` checks the three before anything posts and `record_pending_mood`
    calls `declare_mood` once the pose is down, on first acceptance only (a retried `client_request_id`
    is not checked or declared again).
  - **Two requests at once cannot both pass the cap.** `declare_mood` takes a row lock on her sheet (a
    `select_for_update` by key, so the shared in-memory sheet stays the one in use) before it reads the
    depth she carries.
  - **The cap is the condition's `max_stacks`, one stack per level.** The depth she carries is the
    active instance's `severity`; each level is one `apply_condition(..., severity=carried + 1,
    apply_build_rate=False)`, so stacks and severity stay in step. `added = min(depth, max_stacks -
    carried)`. A level that does not land (prevented, resisted, or not raising the severity) ends the
    run, and only the levels that landed are charged and recorded. `apply_condition` caps the stack
    count and not the severity, which is why `declare_mood` checks the cap itself. The cap is not a new
    field. Each effect row on the condition counts once for each level through its stacks (#5647), so a
    row that also ticks `scales_with_severity` counts the depth twice.
  - **The cost is one fatigue charge for each level that landed.** `apply_fatigue(sheet,
    mood.fatigue_category, KindlingConfig.mood_fatigue_cost, EffortLevel.MEDIUM)` (medium is the level
    whose multiplier is 1), so any reduction the fatigue pool already gives her applies, and the total is
    the levels times what `fatigue_cost_for` gives for one level. The word names the kind (mental or
    social, `MoodOption.fatigue_category`). The game never refuses a declaration because she is tired,
    and fatigue is not returned when the feeling comes down or ends.
  - **The refusal line is the engine's, reused.** A typed word that is unknown or inactive reads
    `NOT_FOUND_TEMPLATE` ("'<typed>' not found.") followed by the active words ("Choices: Angry,
    Content, and Seething."), since feeling words come from the staff list only and telnet has no
    other way to read that list (owner rulings 2026-12-21; `DECLARABLE_MOOD` sets
    `lists_choices`, see `docs/systems/command-syntax.md`). The command's forms run shortest
    first so the line quotes the word alone when a reason follows it. A depth below 1, a depth above 1 with no reason, a
    reason or depth with no word, a word already at its cap and a declaration where no level landed all
    read `TARGET_UNAVAILABLE_MESSAGE` ("That cannot be done now."), as `InputRefused`; nothing is written
    or charged. On a pose these are checked first, so a refused one posts nothing (the REST pose answers
    400 with `detail`). A declaration that fails after the pose posted (the condition did not land) leaves
    the pose standing: REST answers `mood_line` and `mood_recorded: false`, and `PoseAction` appends the
    line to its message with `data["mood_recorded"] = False`.
  - **One depth rule.** The refusal for a depth (below 1, or above 1 with no reason) is one function,
    `_check_depth`, which `pending_mood_from` (the pose) and `declare_mood` (`feel` and `set_mood`) both
    call, so every door refuses the same way.
  - **A feeling with depth comes down by calming** (owner rulings, 2026-12-21; the shape of talking
    someone down from a berserk rage). Another character's Calm (`RestoreSenseAction`) and her own
    (`CalmSelfAction`, key `calm_self`, telnet `calm` with no name, the Calm button on her conditions
    panel) both read the condition's `ConditionStruggleBand` row for the roll's outcome, so staff rows
    say how many levels each result takes off; see `conditions.md`, "Calm". Fatigue is not returned, the
    resonance's kindled strength follows the lower severity, and her `MoodDeclaration` rows stay.
  - **Every feeling ends with the scene.** `finish_scene_full` calls `end_feelings_with_scene(scene,
    took_part)` after the scene's own condition sweep. It reaches the characters who took part, every
    played character in the room and every sheet with a `MoodDeclaration` in the scene (`feel` is
    silent, so a character can carry a feeling without posing), and removes their scene-long
    conditions a mood word names. Nobody has to calm down for a feeling to end.
  - **`MoodOption`** (`character_sheets`) gained `condition` (nullable FK to `ConditionTemplate`,
    `PROTECT`, `related_name="mood_options"`) and `fatigue_category` (blank, or `ActionCategory` mental
    or social). `clean` refuses: a condition with no fatigue kind; a fatigue kind with no condition; a
    condition other characters can see (`is_visible_to_others`); and a condition with `max_stacks` above
    1 whose stack behavior does not raise severity (`INTENSITY` or `BOTH`); and a condition whose
    `default_duration_type` is not `SCENE` ("This condition does not end with the scene. Pick one that
    does."). The condition is authored as
    a hidden, scene-long condition that carries the resonance's `feeling` property. Several words can
    name one condition (delight, joy and bliss for one resonance).
  - **`MoodDeclaration` keeps what she wrote** (`models/kindling.py`: `character_sheet` CASCADE, `mood`
    PROTECT, `reason`, `depth_added`, `scene` SET_NULL, `created_at`; newest first; indexed on sheet and
    time). `declare_mood` writes one per declaration that landed. The reason is not kept on the condition
    instance: its `source_description` is 200 characters, and `expire_scene_scoped_conditions` deletes the
    row when the scene ends, but the game never deletes text a player wrote. Game code never deletes a
    `MoodDeclaration`; it is a read-only admin page.
  - **The panel line is her word and her latest reason** (`own_feeling_evidence`, `_feeling_reasons`
    in `services/kindling.py`). For a feeling condition she carries, when she declared into it
    (`declarations_into`: a `MoodDeclaration` of hers for a word naming that condition was written at or
    after the instance began), the line is
    `"<word>: <the latest reason>"` (an older declaration belongs to a feeling that ended with an earlier
    scene). Else, for a condition whose giver wrote a note (a GM's), `"<condition name>: <the note>"`
    (`source_description`). Else `"You carry <condition name>"`, as before. The declarations are read
    in one query for all her feeling conditions.
  - **Staff leave Strength and Reason text blank on a "Their own feeling" row.** `_row_contribution`
    gives a row's `strength` to every piece of evidence whatever the condition's severity, and a row's
    `reason_text` replaces the reasons the evidence carries. Blank on both, the strength follows the
    condition's severity through `KindledStrengthTier.min_severity` (depth 1 is the lowest tier, depth 3
    can reach the third) and the reason is her own. The code does not stop a row that sets them.
  - **The Feeling row's words** (`mood_choices_for(sheet) -> list[MoodChoice]`; `GET
    /api/magic/mood-choices/?character_sheet=<id>`, `MoodChoiceViewSet`, one page of up to 100, scoped
    like the kindled panel: her own sheets, or staff anyone's; another player's character is an empty
    page). Each active word, in the staff's order, as `{id, name, fatigue_category, level_cost,
    description, resonance_names, carried, cap}`: `level_cost` is what one level costs this character
    (`fatigue_cost_for` at medium effort), `resonance_names` the resonances in her aura the word would
    kindle (its condition carries the resonance's `feeling` property and an active `OWN_FEELING`
    kindling row names the resonance or its affinity), `carried` the depth she carries and `cap` the
    most the word can reach. A plain word has a blank kind and a cost and cap of 0. The reads are
    bounded by the number of fatigue kinds, never the number of words. The web re-reads the words every
    30 seconds and whenever the kindled panel is marked stale (a scene ends, a room change, a deed), and
    declaring a feeling also re-reads her vitals (fatigue bars) and her sheet (the Mood row), so the row
    does not stay locked at the cap after a GM changes the condition or she uses `feel` elsewhere.
  - **What stays private.** The word, the reason and the depth are read by the server when the pose
    posts. They are never stored on the `Interaction` and never in a broadcast payload, so another
    player sees the pose and nothing else. The condition is hidden from others (`clean` refuses
    otherwise). The kindled panel is unchanged in who reads it (her player, staff and the scene's GM).
    Another character reads her feelings in two ways (#5617): a study for mood, which needs Empathy, and
    a look with aura sight up. Both show `sensed_feeling_lines`: every word ("You sense that <name> feels
    seething and delighted."), then the depth of each feeling that has one ("Seething: depth 3/3."),
    never her reason and never what is kindled. In a look the lines are part of the aura reading, so a
    failed roll or her aura veil hides them with the rest of it. Her sheet's `identity.mood` (a list of words)
    is the owner's and staff's; every other viewer gets an empty list.
  - **Staff must author** the words (`MoodOption` rows with a hidden scene-long condition and a fatigue
    kind), the condition's `feeling` property on the resonance, a "Their own feeling" kindling row (blank
    Strength and Reason text), `KindledStrengthTier.min_severity` for each depth, and
    `KindlingConfig.mood_fatigue_cost`. For calming, each feeling's condition needs a `break_free_mode`
    other than NONE, a `break_free_check_type` (Composure), a `ConditionStruggleBand` row for each roll
    result and a `RemoveConditionOnCheckConfig` row on Calm's enhancement. All magic content is
    placeholder; nothing is seeded.
- **The six situations of #5124** (`world/covenants/perks/constants.py`; they also work as vow perk
  situations, see `docs/systems/covenants.md`): `THREAD_ANCHOR_PRESENT` (a person or organization one
  of her live relationship, capstone or organization threads is tied to is present; with
  `enemies_only`, an opponent in the fight; the bond's tier is the thread side's own `tier`, an
  organization has none so its row sets the strength), `OWN_FEELING`, `SHARED_FEELING` (opponents
  count; harm she laid does not), `TARGET_IN_STATE_THEY_CAUSED`, `SOMEONE_IN_TROUBLE` (a
  non-opponent in peril, badly hurt or held; opponents are excluded) and `MISSION_THEME`. #3771 adds
  `PLACE_CHARGED` ("A place charged with it": the summed charge of the room she stands in, in
  the affinity of the resonance being kindled, reaches a charge step with a `kindled_strength`, and
  that strength is what the row kindles at). A vow perk row carries no affinity, so `PLACE_CHARGED`
  never holds there, and the vow admin pickers leave it out (`KINDLING_ONLY_SITUATIONS`). #5347 adds
  two more, below. The clear moments (`MOMENT_SITUATIONS`: `ROLL_AT_LONG_ODDS` from #5614 and 19 more from
  #5618, listed under "Clear moments") are kindling only, in `KINDLING_ONLY_SITUATIONS`, and need a
  `strength`. Their one evaluator always returns False because `kindle_situation` reads them as they
  happen, and they are in none of the evidence-finder or kind tables. `threshold_percent` is a floor for
  the aura and health situations. It is required for a roll at long odds (the chance of success at or
  under which a roll counts) and for a critical success against the odds (the chance of a critical success
  at or under which one counts). With no
  `SituationContext.act` a situation answers "does this hold now"; with an act it answers "does
  this act feed it" (a thread anchor wants an attack, defense or technique aimed at the anchor;
  trouble wants an aiding act; a mission theme wants the option taken to carry it; a feeling or a
  charged place is fed by any act).
- **Kinds of source add (#3771, ADR-3771-C).** Each contribution has a kind: `KindlingKind`
  `YOURSELF` (own feeling), `PEOPLE` (thread anchor, shared feeling, state she caused, someone in
  trouble), `PLACE` (charged place) and `STORY` (every other situation), read from the situation
  (`_SITUATION_KINDS`; there is no column for staff to set). A stored kindling's kind is its
  `Kindling.source` (`RALLY`, `GM` or, since #5614, `MOMENT`). The strongest strength of each kind counts, the kinds add, and
  the sum reads as the highest written tier rank at or below it, so it never passes the strongest
  tier staff wrote. Every reader of `tier` follows: cast power, the worth roll, pull levels, Fury,
  Dig deep, the Rally surge, mark awards, the anima ritual share and the corruption impulses.
- **Reading it** (`services/kindling.py`, `types/kindling.py`).
  `kindled_resonances(sheet, *, resolution=None, mission=None, act=None, include_named_unheld=False)
  -> list[KindledResonance]` and `kindled_for(sheet, resonance, ...)` evaluate every held resonance (or the
  one named, whether or not she holds it); `include_named_unheld=True` (`award_kindled_deeds` and the
  mission beat's preview, through `kindled_resonances_for_acts`) also evaluates each Celestial or Abyssal
  resonance that any active row names and she does not hold (#5327; never a Primal one); every other
  resonance is evaluated only when she holds it. One `_Evaluation` reads who is present once and each distinct
  (situation, params) pair once, so cost follows the authored rows, not the resonances held. The
  tier adds the strongest of each kind of source (above); each `KindledResonance` carries `tier`,
  `reasons` (the strongest line of each kind, in player words with no numbers; when a row finds
  several of equal strength, the first by name), `situations`,
  `unplaced_tier` (`tier` without the place's kind, #3771) and, for an act, `fed_tier` and
  `fed_reasons` (the authored rows that name or cover the resonance, added across their kinds the same
  way: what a recorded act suggests and the strength it reaches; a Rally or GM raises the panel's
  strength, never these) and, since #5327, `chosen_tier`, `chosen_situation` and
  `chosen_reasons` (the part that rows on `CHOSEN_DEED_SITUATIONS` alone reach, which is the only part that
  pays at once). Callers with no round in
  hand use `kindling_context_for(sheet)` (her live fight and her newest active mission) or
  `kindled_resonances_now(sheet)`; a pull reads `pull_kindling` (`services/resonance.py`);
  `kindled_resonances_for_acts` evaluates many acts in one pass (the mission beat's promised feeds).
  Names in reasons go through the persona display map, so an undiscovered mask stays a mask.
- **Two situations that kindle through a thread** (#5347 [BUILT & WIRED], `services/kindling.py`).
  `THREAD_TIE_IN_DANGER` ("Someone she has a thread to is in danger here"): the other side of one of her
  relationship or capstone threads is present and in danger (`someone_in_trouble`'s own read: peril,
  badly hurt or held), and a person the same account plays as the holder never counts, so one player cannot
  kindle her own resonance by endangering her other character. The evidence carries that thread's resonances
  (`KindlingEvidence.resonance_ids`), so the row kindles exactly those, and the bond's tier sets the
  strength. `COVENANT_IN_BAD_SHAPE` ("Covenant members present are in bad shape together"): for each covenant
  she is an active member of, the members present have their health added against their maximum, and the
  covenant is in bad shape when the sum is below the row's `threshold_percent` (required) of the maximum;
  the evidence carries the resonances of her thread to the role she holds there. Both rows are authored with
  neither a resonance nor an affinity, and `kindled_resonances` takes them through `from_thread`: they kindle
  only a resonance she holds that the evidence names. Both are also vow perk situations. Both count as the
  people kind of kindling source (`_SITUATION_KINDS`), beside someone in trouble, so a loved one in danger and
  someone in trouble share one kind instead of adding as story.
- **Panel.** `GET /api/magic/kindled-resonances/?character_sheet=<id>` (owner or staff) lists each
  held resonance as `{id, name, affinity_name, kindled, strength_name, reasons}` plus, since
  #5308, `waiting_trickle` (what her days piled up there for the next anima ritual); telnet `resonance kindled`. Since #5614 a feeling line reads her own word and reason ("A declared mood kindles", above). See the "Resonances" row in the table below.
- **Two ways to use it.** Drawing strength: a kindled payer reads the thread higher (below under the
  pull section); the character gives up no control. Giving in: Fury for any kindled resonance (the
  Fury section above). Dig deep and Rally name a resonance (table below). Emotion and control are
  separate: she can be in the grip of rage and composed.
- **Earning** (#5327, ADR-5327). A situation never pays by itself, for any affinity, Primal included, and
  whether or not the resonance is in her aura. Only an authored choice pays at once (`award_kindled_deeds`,
  table below): a mission option whose theme names a resonance. Every other situation that held for an act
  only suggests the resonance beside a recorded act and sets the strength a later mark pays at. The amount
  follows the roll; nothing is earned for an outcome alone, so an accidental death (an outcome with no act
  aimed at it) earns nothing. Taking the action never asks how the character feels; the option shows which
  resonances its theme pays, and only the actor reads the grant line. A chosen deed pays its whole amount at
  once. Why intent is said by the
  player and checked by people:
  `docs/adr/adr-5327-resonance-is-earned-by-attested-acts-and-situations-only-suggest.md`.
- **The standoff ending is a social act** (#4323). `ending._kindled` feeds `award_kindled_deeds`
  one `SOCIAL` act, the terms that settled a standoff's last group, with an explicit
  `KindlingContext` (`award_kindled_deeds(context=)`: used as it stands, a `None` resolution
  included, so the standoff reads as a negotiation, not a combat round, and `DURING_NEGOTIATION`
  holds). The same ending also pays a `DramaticMomentType` chosen by the roll's result
  (`StandoffEndingAward`), where `create_dramatic_moment_tag(archetypes=)` lets the act's own
  archetypes replace the type's for the renown award. See `docs/systems/standoffs.md`.
- **Recorded acts and marks** (#5327; `models/recorded_act.py`, `services/marking.py`,
  `types/marking.py`). When a player character takes an act that has an award row and pays no chosen deed,
  `award_kindled_deeds` writes a `RecordedAct` (`character_sheet`, `label` the game builds from the action
  and its target as the ACTOR knows them, `act_phrase` the same label without the target's name (blank when
  the act names no person with a sheet), `outcome` PROTECT, `check_type` and `target_sheet` SET_NULL, `stat`
  (FK Trait, SET_NULL, stats only, migration 0499, #5394: set only when the act's roll added its stat as a
  call-time term, as a magic check adds its Path's stat, because the check type does not keep a term; blank
  for every other act), `fatigue_category`,
  `created_at`) with one `RecordedActSuggestion` (`act`, `resonance`, `strength` PROTECT, `reason`, cut to the column's 300 characters; unique per
  act and resonance) for each resonance a situation reached, then prunes her unmarked acts older than
  `KindlingConfig.recorded_act_days`. A failed roll (no award row), an act that already paid a chosen deed,
  an area scene action, an extra target of a multi-target action and a hostile cast accepted into combat
  write none. The act keeps references (the tier and the check type), not copied numbers, so an award retune
  reaches the acts that wait. Unmarked means `marked_grant` is null; once marked, the act carries the grant
  it paid (`marked_grant`, one-to-one, `RESTRICT`, so deleting a grant never frees an act to pay twice) and
  the writing that carried the mark (`marked_interaction`, no database constraint because `Interaction` is
  partitioned; or `marked_journal_entry`), and its suggestion rows are deleted. Database constraints: a
  writing carries one mark (`recorded_act_one_mark_per_interaction`,
  `recorded_act_one_mark_per_journal_entry`), and a mark names a pose or an entry, never both, and only on
  an act with a grant (`recorded_act_marked_one_way`); a partial index covers each sheet's unmarked acts.
  - **Marking.** A pose or a journal entry that carries `reach_resonance_id` and `reach_act_id` is a mark;
    a resonance with no act is a bare reach (below), and a journal entry must name an act.
    `pending_mark_from(sheet, params) -> PendingMark | None` checks it before anything posts (the act is
    hers, unmarked and inside `recorded_act_days`; any existing resonance is valid, in her aura or not,
    Primal included) and raises `MarkError` with the line she reads. `record_pending_mark(sheet, pending,
    *, interaction=None, journal_entry=None) -> MarkResult` runs once the writing is saved, in one
    transaction: lock the act, refuse a second mark of it or of the writing, take `mark_base_amount` (the
    act's `KindledDeedAward` for its result tier times the earn share of the strength a situation reached
    for that resonance, or of the lowest strength when none suggested it, rounded down, at least 1), apply
    `weekly_percent_paid`, add what a card gives for a roll about a like, a struggle or a goal
    (`_tagged_check_bonus`, #5381: the levers `tagged_resonance` / `quirk` and `goal`, Voracious and
    Rapacious, read through `world.quirks.rewards.tagged_resonance_bonus` when the roll's `TaggedCheck`
    points at this act; once for the act, only for a mark that pays, 0 with no card or no tag; see
    `quirks.md`, "Rewards from a tagged check"), charge the gain's fatigue, then `grant_resonance(source=GainSource.MARKED_ACT,
    act_stat=recorded_act_stat(act), deed_label=<the act's label>)` (the stat the act stored, else its
    check type's heaviest stat, #5394) and write the mark onto
    the act. A mark that would pay nothing (the weekly row pays 0 percent, the payer has no room, the tier
    has no award row) raises `MarkError` and consumes nothing, so the act stays pointable; the pose stays
    posted, and the poser reads why. In an ephemeral scene no pose is stored to carry the mark, so it pays
    nothing and the line says "This scene is ephemeral and stores nothing, so a mark here pays nothing. Mark
    the act later, in a pose in another scene or from a journal entry." (a line true on telnet too).
  - **Where a mark rides.** `PoseAction` (`reach_act_id` beside `reach_resonance_id`; `_pending_pose_mark` and
    `_record_pose_mark` in `actions/definitions/communication.py`), the REST pose
    (`POST /api/interactions/submit-pose/`, which answers `mark_line` and `mark_recorded`), and the journal
    (`CreateJournalEntryAction` and `POST /api/journals/entries/`, which answer `mark_line` and
    `mark_recorded`): the entry and its reflection are one transaction, so a reflection that fails late takes
    the entry back with it, but a mark that is refused late (the weekly row pays 0 percent, the payer has no
    room) does NOT: the entry stays posted, the act stays pointable, and the response carries the refusal in
    `mark_line` with `mark_recorded` false, as a pose does (the refusal is caught inside the transaction so
    the entry's other writes, the counters and cached rows, stay true). A
    pose carries a mark beside a reflection or a Sineating, as a bare reach does. The writer alone reads one
    private line: the affinity's `claim_verb` ("You gloat."), what grew ("Your Cruelty grows by 9."), why it
    was cut by fatigue or by the week, and the bonus check clause. The room sees only the pose.
  - **The weekly table** (`WeeklyMarkReturn`: `gained_at_least` unique, `percent_paid` 0 to 100, ordered by
    threshold; `weekly_percent_paid(sheet) -> WeeklyStanding`). It sums what this game week's `MARKED_ACT`
    grants paid, skipping any that was undone (`nullified_at`), and the row with the greatest
    `gained_at_least` at or below that sum sets the percent of the next mark; no rows, or none reached,
    means 100. A step above 0 percent pays at least 1. Authored choices, endorsements and a GM's tag are
    never counted or reduced. Staff edit the table on one page: the Weekly mark returns changelist shows every
    step as a row with an editable "Gained at least" and "Percent paid", saved together with one Save, under
    the heading "One row for each step in the game week" and the help line "A row applies once she has gained
    at least this much from marks this game week, before this mark. With no rows, nothing is reduced.
    Authored choices are never reduced." (`WeeklyMarkReturnAdmin`, template
    `admin/magic/weeklymarkreturn/change_list.html`).
  - **Gain fatigue** (`services/gain_fatigue.py`, `fatigue/services.py`). `Affinity.gain_fatigue` is the one
    staff-set cost of a gain in that affinity (0 charges nothing). `gain_fatigue_payer(gainer, resonance,
    target)` names who pays: Primal and Celestial the gainer (for Celestial, the character who acted),
    Abyssal the act's `target_sheet`, and nobody when it has none (a game-run opponent has no sheet).
    `charge_gain_fatigue(gainer, payer, resonance, category, amount) -> GainFatigueCharge` prices the cost
    through `fatigue_cost_for` (medium effort, so any fatigue reduction applies once) and reads the room from
    `fatigue_room` (capacity minus current fatigue minus 1, never below 0, so a gain never reaches the
    Exhausted zone and no collapse check runs). When the room is below the cost, the amount becomes
    `amount * room // cost` and the payer is charged the room; at no room, or when the shrunk amount is 0,
    nothing is charged and the amount is 0, which refuses the gain. A payer with capacity 0 pays nothing and
    the gain is not reduced. A payer other than the gainer is told in one private line after commit
    ("Daven marked Cruelty on what they did to you. You are wearier."), in the name that payer knows the
    gainer by. Every private line this feature sends (the payer's, a proposal, a tag, an undo, a shrunk or
    refused settlement gain) goes through `send_player_line` / `tell_player` as a `SYSTEM` narrative
    message, so a player who is offline reads it at login; a bare `character.msg` is never used for one. The pool is the act's `fatigue_category` (`act_fatigue_category`: the category the call site
    passed, else attacks, defenses and aid physical, and social acts and mission options social).
    A gain that points at no act charges through the same function: an endorsed pose paid by the weekly
    settlement (including an accepted proposal) and a GM's tag, both from the social pool. `pose_gain_payer`
    names the payer: the gainer for Primal and Celestial, and for Abyssal the pose's one named target
    (`pose_gain_target`), or nobody when the pose names none or several. A gain whose payer has nothing left
    pays 0 and the gainer is told why and what to do next (`gain_without_act_refusal_line`,
    `gain_without_act_shrunk_line`). An endorsement refused that way at the weekly settlement is left
    UNSETTLED, so the next weekly settlement tries it again once the payer has recovered ("It will be tried
    again at next week's settlement."): stamping it settled would end it, because the endorser cannot make
    the same endorsement twice. A tag the payer cannot pay is refused BEFORE the tag row is written (see "A
    tag" below), so it spends none of the scene's cap. Fatigue is charged for a gain a PERSON causes: a
    mark, an endorsement, a tag a GM or staff member writes or confirms. A tag the game itself pays (a
    standoff's ending, `create_dramatic_moment_tag(by_system=True)`) charges nobody. An authored choice (a
    mission option) charges nobody.
  - **Waiting picks** (`PoseEndorsement.awaiting_acceptance`). On a pose that named no resonance, a witness
    picks any resonance from one list; `create_pose_endorsement` saves the row waiting and no longer
    checks that the poser has the resonance. `settle_weekly_pot` and the weekly tick skip a waiting row.
    `accept_pose_proposal(endorsement, by)` (the poser, the scene's GM or staff) lets settlement pay it;
    `decline_pose_proposal` deletes it; `change_pose_endorsement(endorsement, resonance, by)` (the endorser,
    until settlement) swaps the resonance and puts the row back to waiting, even after an accept;
    `withdraw_pose_endorsement(endorsement, by)` is the withdraw (the endorser's own, until settlement).
    The poser is told "proposed" once, when the pick is created: a change messages her nothing more, so a
    witness cannot flood her. The answerer's account must not be the endorser's (a GM who proposed cannot
    accept her own pick), and a GM answers only when she can read the pose. Who plays a character follows
    the loan rule (`player_of_sheet`, `RosterEntry.objects.playable_by`): a lent NPC's borrower answers and
    the holder who lent it away does not. A pose that named its own resonance is endorsed with one
    click and never waits, and a pose whose mark already paid cannot be endorsed
    (`EndorsementValidationError`). Endorsing a character's entrance or outfit is unchanged. REST:
    `POST /api/magic/pose-endorsements/<pk>/change/` (body `{"resonance": <id>}`), `.../accept/` and
    `.../decline/`, readable only by the endorser, the endorsee, the scene's GM (who can read the pose) and
    staff; DELETE reads only the endorsements the requester's own characters made, so another player's pick
    answers 404 like a missing one.
  - **A tag** (`create_dramatic_moment_tag`). Only the scene's GM and staff (`is_scene_gm_or_staff`, never
    an owner: every player present at a scene's start is a co-owner) may name a resonance outside the
    character's aura; `_resolve_moment_resonance(may_choose=...)` returns their named one as it is. A scene
    owner who is not its GM keeps the rule a tag always had: a named resonance counts only when the
    character already has it, and otherwise is ignored and the default (the entrance technique's gift, the
    moment type's own, the anima ritual's) pays, so a tag never says whether she has it. Nobody tags a
    character she plays now (`player_of_sheet`, a lent NPC's borrower included): "You cannot tag a moment
    for your own character." This holds on every path (telnet `moment tag`, a GM confirming a suggestion,
    the endpoint) because the service enforces it. A tag whose payer is too worn is refused before anything
    is written ("Daven is too worn for this tag to pay. Tag another pose, or wait until Daven has
    recovered."). A tag that names a resonance tells the tagged player which one it paid, by the tagger's
    role ("The scene's GM tagged your pose: Defiant stand. It paid you Grief."; "Staff" for staff,
    "Someone" for an owner). Telnet `moment tag` also refuses a character who is not part of the scene
    (she posed in it or her player joined it; staff may tag any). The tag endpoint checks the requester's
    permission first, takes the scene from the pose (a different `scene` is refused), requires the character
    to be the pose's author or part of the scene, returns neither the real character nor the account to a
    non-staff reader, and lists only the tags of scenes the requester GMs or owns (staff: all).
  - **Undo** (`services/undo.py`). `undo_resonance_grant(grant, by)` lowers `balance` and `lifetime_earned`
    by the amount (each stopping at 0; resonance already spent stays spent), stamps the ledger row with
    `nullified_at` and `nullified_by` instead of deleting it, recomputes the aura, withdraws a reflection
    still waiting on the grant (one a rite already applied stays), and tells the player which role undid it
    and by how much the total fell ("The scene's GM undid your Mercy reward for Frightened the child. Your
    Mercy falls by 8."); it never names the account. Pledge favor, aura thresholds and achievements, a drift
    conversion offer, a Compulsion given in to, the payer's fatigue and the bonus roll stay as they were. The
    act an undone mark paid for stays marked, so it can never be marked again. `may_undo_grant` allows staff,
    and the scene's GM (`Scene.is_gm`, never `is_owner`: every player present at scene start is a co-owner)
    for the six scene-bound rewards, named once in `REWARD_SCENE_PATHS` (a mark, a pose endorsement, a tag,
    an entrance endorsement, an outfit endorsement and an entry flourish) in a scene they GM and, when a
    pose carries the reward, can read; `undoable_in_scenes` builds the endpoint's queryset from the same
    table, so the two cannot disagree. Any other source, and a mark a journal entry carries, is staff only.
    The service does not re-validate the stored grant's source shape, so a legacy row undoes. REST:
    `POST /api/magic/resonance-grants/<id>/undo/` (`ResonanceGrantUndoViewSet`, `CanUndoResonanceGrant`,
    no list) answers `{id, nullified_at}` and nothing else of the grant: 400 only for a reward already
    undone, and 404 for anything the requester may not undo, including a reward whose pose she cannot read, so
    a refusal never reveals that a reward exists. `ResonanceGrantFilterSet`
    gains `nullified`, `nullified_after` and `nullified_before`; the grant serializer serves `nullified_at`.
    Every reader of `ResonanceGrant` that counts what a character earned skips a grant with `nullified_at` set
    (the reflectable deeds, `validate_reflection`, the weekly table and the Compulsion read `earned_in_scene` do); a new reader does the same.
  - **Readers and telnet.** `pointable_acts_queryset` (`services/marking.py`) is the one definition of what a
    mark can still point at (unmarked, inside `recorded_act_days`, newest first, suggestions strongest first).
    `GET /api/magic/recorded-acts/?character_sheet=<id>` (`RecordedActViewSet`, `RecordedActSerializer`) lists
    it for the characters the requester plays now (the loan rule; staff: any); a row is `id`, `label`, `created_at` and suggestions of
    `resonance_id`, `resonance_name` and `reason`, with no strength or amount. The pose feed and the live frame
    carry `act_marks` and `pending_picks` from `services/pose_marks.py` (`act_marks_payload`,
    `pending_picks_payload`): the feed fills in each viewer's own `can_undo`, `mine` and `can_answer`, and the
    live frame, which has no viewer, carries both lists empty, then an ids-only `interaction_changed` frame
    makes each client refetch. A chip's label is built per reader (`pose_marks._act_text`): the actor reads her own
    `label`; every other reader gets `act_phrase` plus the face the act was aimed at
    (`RecordedAct.target_persona`, #5403) under the name THAT reader knows for it (a mask
    the reader has not seen through stays a mask, and staff see through every mask); the live frame carries
    the phrase alone and the refetch fills the name in; a target with no sheet (a game-run opponent, whose
    name is no secret) keeps its name for everyone. Telnet: `acts` prints each act as `<act id>. <label>
    (<age>)`, newest 20 only, with a line saying how many older acts are not shown;
    `pose/reach <resonance>:<act id>=<text>` takes that id, which never shifts when a new act lands;
    `endorse pose|accept|decline|withdraw <char> #N`. A GM or staff member answering another player's
    pick, undo, and marking from a journal entry are web only. `resonance history` ends an undone row with ", undone".
- **Required content rows for marks** (#5327; `web/admin/tuning/required_content.py`). Five rows report
  what staff must author for marks to work: `weekly-mark-returns` (at least one `WeeklyMarkReturn`; with none,
  repeat marks are never reduced), `affinity-gain-fatigue` (each affinity above 0; at 0 a gain costs nobody),
  `affinity-claim-verbs` (each affinity has the verb a mark's private line opens with),
  `kindled-deed-awards` (an award above 0 for each success tier; with none no act is ever recorded) and
  `kindled-strength-tier` (at least one tier, whose earn share sizes a mark).
- **Earn rate and learn rate** (#5181). `Affinity.earn_rate_percent` scales what a character earns:
  `grant_resonance` multiplies the amount by the rate of the earned resonance's own affinity
  (`resonance.affinity.earn_rate_percent`, #5231, whatever the earner's main affinity; `drift.earn_rate_percent(sheet)`
  is gone), to at least 1, after the
  distinction rate, unless the source is in `AFFINITY_RATE_EXEMPT_SOURCES` (`STAFF_GRANT`,
  `CHARACTER_CREATION`, `DRIFT_CORRECTION`, `FALL_CONVERSION`, `EMBRACED_DEED`, `CORRUPTION_CLEANSING`,
  `SANCTUM_DISSOLUTION_RECOVERY`, `SUCCUMBED`: resonance that is moved, converted or granted, not newly
  earned; and `DISTINCTION`, because `distinction_resonance` reconciles the seed against the sum of its
  ledger rows). Every other source is listed in `AFFINITY_RATE_SCALED_SOURCES`, and
  `test_deed_classification` fails when a `GainSource` is in neither set. Every caller that reports or
  stores a granted amount reads it back from the ledger row (`ledger_out`): Sineating's result and
  audit row, the mire-settling lines, the weekly pot's `granted_amount` (the pot itself is a budget of
  unscaled shares, the earned resonance's own affinity's earn rate is its bonus on top), scene entry, style presentation,
  entry flourish and a worship rite's `resonance_granted`. `Affinity.learn_rate_percent` scales technique
  training: `credit_technique_progress`, the one writer of `points_accumulated`, multiplies the points
  it is handed by `learn_rate_percent(sheet)` once, which still follows the character's main affinity (a positive award is never scaled below 1, and a character with no aura learns at 100); the weekly limit and the action point cost keep
  counting unscaled points.
- **Reflecting and settling.** A `KINDLED_DEED` or `MARKED_ACT` grant that nobody undid is a deed a
  character can reflect on once, Embrace or Disown, in a pose or journal entry; the rite of settling carries every waiting
  reflection out. See "Drift correction" below.
- **Rulings the rules carry.** Fury reads kindling with no act (it is declared before the act), so an
  act-scoped situation never enables a give-in. A rollless act (Cover) and an auto-succeeding mission
  approach earn at the lowest successful outcome tier (`lowest_success_outcome`). A Rally or GM
  kindling does not by itself make an act earn or be suggested. A Rally kindles at a strength set by its roll
  (`RallyKindlingStrength`), and since #3771 it writes its row even when the resonance is already kindled.
  A roll's moment (#5614) kindles by itself and earns nothing. A declared mood (#5614) kindles through its condition and earns nothing. A Reach or a Mark kindles nothing. Deployment notes: migrations 0411 to 0416 (0413 seeds the three
  strength tiers from the old FuryConfig numbers, or its field defaults when there was no row).

### Fury: surrendering control for intensity (#4738 part B, #4727 decision 5) [BUILT & WIRED]

Fury is a chosen trade, not a per-cast bonus. A character declares a `FuryTier` and the resonance
she gives in to (#5124 replaced the anchor person) with a technique cast; the tier is a preset amount of control
she surrenders for the rest of her engagement, and her control roll's outcome picks how much
intensity that buys. Code: `world/magic/services/fury.py`, models in `world/magic/models/fury.py`.

- **Models.** `FuryTier`: `name`, `depth`, `control_surrendered`, `base_check_difficulty_level`,
  `berserk_severity`. `FuryConfig` (singleton): `check_trait`, `default_berserk_duration_rounds`,
  `berserk_condition`. `FuryDegreeShare` (an `OutcomeTierAward`): `intensity_percent` per
  outcome tier; `clean()` enforces that a better outcome never buys a smaller percent.
  `StrainConfig.intensity_per_control_surrendered` (Decimal, default 0) is the rate.
  `CharacterEngagement.fury_control_surrendered` tallies what was surrendered, for display.
  Migration 0327 (`control_penalty` renamed to `control_surrendered`; `intensity_bonus` and
  `lucid_grade_floor` removed, empty in production).
- **Cap.** The resonance's strength caps the depth (#5124). The depth cap, the bonus and the
  ease come from a `KindledStrengthTier` row (`give_in_max_depth`, `give_in_bonus_percent`,
  `give_in_ease_tenths`); `clamp_tier` drops a deeper declaration to the deepest tier within the cap.
  `give_in_strength(character, resonance)` reads the named resonance's own kindled strength in
  her live fight and mission (`kindled_for` with `kindling_context_for`); `provocation_cap`,
  `provocation_bonus_percent` and `provocation_ease` read that row, and 0 when the resonance is
  not kindled or she does not hold it. `give_in_ease_tenths` is tenths of one level's width,
  read through `difficulty_step_points` at the Fury tier's `base_check_difficulty_level`. `give_in_refusal(character, resonance, tier)` is the one
  declaration check: an unkindled resonance is refused in words ("Your Wrath is not kindled
  right now, so you cannot give in to it."), never clamped, and a tier deeper than the strength
  reaches is refused too, so a Berserk tier is offered only where the strength reaches it.
  Giving in reads kindling with no act (it is declared before the act), so an act-scoped
  situation never kindles a give-in; the panel and the picker agree. If the resonance stops being
  kindled between declaring and the cast, the caster is told "Your Wrath is no longer kindled, so
  you hold steady." and nothing is rolled or traded.
  Migration 0413 seeded the three rows from the old
  `FuryConfig` numbers and 0414 dropped those fields and `fury_anchor`.
- **The trade.** `fury_intensity_for(tier, bonus_percent, outcome)` = floor(`control_surrendered` x
  `intensity_per_control_surrendered` x (100 + `give_in_bonus_percent`) / 100 x
  `intensity_percent` / 100), Decimal math floored once. An outcome with no `FuryDegreeShare`
  row buys nothing; the control is still surrendered.
- **Where it lands.** Each path builds a `FuryCast` (`fury_cast_for`) and hands it to
  `use_technique(fury=...)`, which drives it. Once the Soulfray gate has passed,
  `FuryCast.surrender()` rolls the control check (`FuryConfig.check_trait` plus the
  `FURY_CONTROL` magic-skill terms, difficulty of `base_check_difficulty_level` minus the ease) and writes
  her `CharacterEngagement` (any engagement type) under a row lock:
  `intensity_modifier += intensity_gained`, `control_modifier -= control_surrendered`,
  `fury_control_surrendered += control_surrendered`. `use_technique` then re-reads her runtime
  stats, so the cast Fury was declared with channels the trade, and every later cast in the
  engagement does too. A `TECHNIQUE_PRE_CAST` cancel calls `withdraw()`, which takes the trade
  back off (the roll stands). A cast that proceeds calls `settle()`: the caster alone is told
  "You surrender N control: intensity +M." on commit, and Berserk is applied for a Berserk tier.
  A cast stopped at the Soulfray gate surrenders nothing and tells her nothing. With no
  engagement, or when the resonance is no longer kindled, nothing is rolled and nothing
  changes. Fury may be declared again each round, and each declaration surrenders and buys again.
  `get_runtime_technique_stats` floors runtime control at 0, so repeated surrenders cannot push
  the anima cost up without limit (the stored `control_modifier` is not floored).
- **Berserk is chosen.** A tier with `berserk_severity` above 0 is a Berserk tier: choosing it
  applies Berserk (`FuryConfig.berserk_condition`) at that severity whatever the roll. No roll
  ever causes Berserk. Declaring Fury while already Berserk is allowed.
- **Callers.** Combat (`resolve_combat_technique`), scene cast (`cast_services._resolve_cast`)
  and technique-enhanced scene actions (`action_services`) each pass `fury=` to
  `use_technique` and read `FuryCast.realized_tier` back for the audit. None passes a Fury power
  term; `use_technique`'s `control_penalty` parameter is gone.
- **Validation.** `_cap_fury_by_provocation` (scene action and cast serializers) refuses Fury
  without a technique, without a resonance, above the cap, and with no engagement ("Fury needs
  something at stake: you are not engaged."). A combat cast declaration (web or telnet) refuses a
  tier deeper than the resonance's strength reaches, or an unkindled resonance, with
  `give_in_refusal`'s message (from `CastTechniqueAction._combat_fury_cap_refusal` in
  `round_declaration`; the web combat dispatch raises `FURY_OVER_CAP` / `FURY_NOT_KINDLED`);
  nothing is recorded or charged. Resolution still clamps, for a kindling that lapsed after
  declaring.
- **Required content.** `fury-degree-shares` lists every `CheckOutcome` at or below Critical
  Success (matched by FK) with no `FuryDegreeShare`; `fury-intensity-per-control` is absent
  while the rate is 0. A tier above Critical Success needs no row: with none of its own
  `fury_intensity_for` reads the nearest lower success tier's (#5381, `docs/systems/checks.md`,
  "Outcome tiers and the lift").
- **Surfaces.** The cast picker (`FuryTierOption`) carries `control_surrendered`, `is_berserk`
  and `full_intensity` (`full_trade_intensities`: the trade at the highest authored
  `FuryDegreeShare.intensity_percent`, 0 when none exists, with no strength scaling); each
  `FuryResonanceOption` (only a resonance kindled now whose strength reaches a tier) carries its
  `strength_name`, `provocation_cap` and `tier_full_intensities`, the same figure under that
  resonance's strength. The web `FuryDeclaration` ("Give in to <resonance>") picks a
  kindled resonance, then Hold steady or a tier it reaches by its FuryTier name, and previews
  "Give up 6 control · Gain up to 10 intensity, by your roll" from those server figures.
  Telnet is `givein=<resonance>:<tier>`. The participant payload carries
  `fury_control_surrendered` beside `intensity_modifier` / `control_modifier`; the
  `Pressure` rail section (`frontend/src/combat/sections/Pressure.tsx`) shows them, with a
  "Fury: surrendered N control" chip once N > 0, read from her engagement whatever its type.
  `FuryCast.settle` tells the caster alone, on commit, "You surrender N control: intensity +M." (`fury_trade_message`), so all three
  resolution paths say it. Telnet: bare `combat` lists the tiers (`fury_tier_label`), the
  declared tier and a `Pressure:` line.
- **Berserk penalises, it does not refuse (#4738 part B).** A Berserk character may declare
  flee and parley; both roll through `collect_check_modifiers`, so any
  `ConditionCheckModifier` staff author on the Berserk template (template or stage level)
  against `FleeConfig.check_type` or `SocialManeuverConfig.parley_check_type` lands on the
  roll. Leaving the encounter and changing form back roll the compulsion's resist check as
  well (#4802, ADR-4802); nothing is refused any more. Required content `berserk-disengage-penalty`
  lists a Berserk with no penalty against either check: a negative modifier authored on the
  check type or on its category, at template or stage level. Journeys:
  `src/integration_tests/test_berserk_disengage_journeys.py`.

Journeys: `src/integration_tests/test_surrendering_control_to_fury_journeys.py`.

### Target-Aware Pulls — Court Regard Modulation (#1831 — ADR-0086) [BUILT & WIRED]

Thread pulls are **target-aware**: the live target the pull's action is directed at
flows into `resolve_pull_effects(threads, tier, *, in_combat, target=...)`
(`world/magic/services/resonance.py`) as an `ObjectDB | None`. `None` for
ephemeral/untargeted pulls (existing behavior, byte-identical). The target is
threaded through `world.magic.types.pull.PullActionContext.target` — populated by
`commit_combat_pull` (`world/combat/pull_helpers.py`, combat cast/clash, reading
`CombatParticipant`'s focused target) and by `use_technique`'s `pull_target` kwarg
(`world/magic/services/techniques.py`, non-combat cast; defaults to the cast's
first resolved target when not supplied explicitly).

**Modulation seam** — `apply_target_modulation(thread, target, effect_row,
base_scaled)` (`world/magic/services/pull_modulation.py`) is the single dispatch
point on `thread.target_kind` for numeric-payload pull effects, called from inside
`resolve_pull_effects` for every row with a numeric payload. It is a no-op (returns
`base_scaled` unchanged) when there is no numeric payload, no target, or the
thread's `target_kind` has no registered rule — so every existing (untargeted or
unrelated-kind) pull stays byte-identical. Two rules are registered today: Court
(COVENANT_ROLE, below) and Relationship Bond (RELATIONSHIP_TRACK, below).

**Court rule (COVENANT_ROLE)** — `court_regard_modulation(thread, target,
effect_row, base_scaled)` (`world/magic/services/pull_modulation_court.py`) fires
for `TargetKind.COVENANT_ROLE` threads. It resolves the Court leader's primary
persona for the servant's engaged Court membership anchored on the thread's
`target_covenant_role`, reads the leader's signed `NpcRegard` for the target
persona (`world.npc_services.regard.get_regard`, #1717), and empowers the pull
only when `ThreadPullEffect.regard_polarity` matches the sign of that regard:
`OFFENSIVE` ⇒ empowered by negative regard (a disfavored target), `PROTECTIVE` ⇒
empowered by positive regard (a favored target), `NEUTRAL` ⇒ empowered by either
nonzero sign. When empowered: `base_scaled + round(base_scaled × (abs(regard) /
REGARD_MAX) × COURT_REGARD_PULL_K)` — `COURT_REGARD_PULL_K` (`world/magic/constants.py`,
currently `1.0`) is a flagged tuning placeholder for playtest. No-op (returns
`base_scaled` unchanged) when no Court leader is resolvable, the target has no
`CharacterSheet`, regard is 0, or the polarity doesn't match.

**Picker signal** — `compute_thread_applicability` (`world/magic/services/pull_applicability.py`,
the `POST /api/magic/applicable-pulls/` combat-UI picker; this module's own
`PullActionContext` is a distinct, caller-supplied dataclass from
`world.magic.types.pull.PullActionContext` above — same name, different shape and
purpose) reports `InapplicabilityReason.COURT_LEADER_NO_STAKE` for a COVENANT_ROLE
thread when a `target_persona_id` is supplied in context and no candidate
`ThreadPullEffect` on the thread would ever be empowered against that persona
(leader indifferent, or every candidate effect's `regard_polarity` mismatches the
regard's sign) — so the player isn't offered a pull that won't actually do
anything extra. No-op (thread stays applicable) when no Court leader is
resolvable at all — the base pull is simply unmodulated in that case.

### Relationship Bond Pull Modulation (#1849 — ADR-0092) [BUILT & WIRED]

The `RELATIONSHIP_TRACK` sibling rule, `relationship_bond_modulation(thread,
target, effect_row, base_scaled)` (`world/magic/services/pull_modulation_relationship.py`).
Fires when the live target IS the thread's threaded person
(`thread.target_relationship.target` — the side row the thread anchors to since
#3957), or holds an active side toward them whose `conflict` exceeds its
`affection` (hostile — "threatening"). Each side is independent: no reciprocity
is required. The
shared `_relationship_pull_would_trigger(x_sheet, y_sheet)` helper decides this
for both the resolution path and the picker, mirroring
`_regard_polarity_matches`'s role for Court modulation.

Unlike Court modulation, there is **no polarity gate** — `ThreadPullEffect.regard_polarity`
is not consulted at all. This is a deliberate divergence (ADR-0092): Court modulates
an NPC master's preference (narrative consistency demands sign-matching), while
this rule rewards any PC-to-PC relationship investment unconditionally (rival or
lover alike).

Magnitude: `bonus = round(cap × S / (S + half_saturation))` where `S = coefficient
× CharacterRelationship(source=owner, target=threaded_person).pair_depth()`
(#3957 — the tie's depth pooled across both sides)
— a saturating curve (reusing `_soft_cap` from `world/magic/services/threads.py`,
the same formula shape `ThreadSurvivabilityTuning` uses) rather than Court's fixed
ratio, since `CharacterRelationship` values grow unbounded (unlike `NpcRegard`'s
`0..REGARD_MAX`). Tuning lives in the `RelationshipBondPullTuning` singleton
(pk=1, staff-tunable in admin).

The picker surfaces `InapplicabilityReason.RELATIONSHIP_NO_STAKE` via
`_relationship_pull_would_have_effect`, gated by the same `can_perceive` privacy
check `_court_pull_would_have_effect` uses (a hostile third party's relationship
to the threaded person must not leak to the owner via an observable tell when the
owner can't perceive that third party).

**Fraught + devotion differential terms (#2034, ADR-0110) [BUILT & WIRED]** — Two
additive, valence-aware terms sit on top of the sign-blind base bonus above:

- **Fraught** — `fraught_bonus = round(fraught_cap × S / (S + fraught_half_saturation))`
  where `S = fraught_coefficient × min(bond.affection, bond.conflict)` (#3957 — the
  two unsigned gauges on the side row, both moved only by play). Rewards a bond that
  play has moved in BOTH directions at once (a love/hate dynamic); a bond lopsided
  entirely in one direction earns nothing here, no matter how large.
- **Devotion** — `devotion_bonus = round(devotion_cap × S / (S + devotion_half_saturation))`
  where `S = devotion_coefficient × max(0, pair_depth() - devotion_threshold)`.
  Rewards a bond so overwhelmingly deep it clears a threshold well past the base curve's
  own half-saturation point; depth alone gates it, deliberately — no ritual/ceremony
  requirement (Tehom, 2026-07-06).

Both terms reuse `_soft_cap` and are computed unconditionally alongside the base bonus in
`relationship_bond_modulation` (`base_scaled + bonus + fraught_bonus + devotion_bonus`);
their tuning columns (`fraught_coefficient`/`fraught_cap`/`fraught_half_saturation`,
`devotion_threshold`/`devotion_coefficient`/`devotion_cap`/`devotion_half_saturation`) live
on the same `RelationshipBondPullTuning` singleton as the base curve's `coefficient`/`cap`/
`half_saturation`. Defaults are conservative: both new caps are 10 (half the base `cap` of
20); `devotion_threshold` is 60 (2× the base `half_saturation` of 30 — the point where the
generic curve is already ≥⅔ saturated). Because both terms live inside the one modulation
function, they surface in `preview_resonance_pull` automatically alongside the base bonus —
no separate wiring — since preview and commit share the one `apply_target_modulation` seam
(#2035). See ADR-0110 for the rejected alternatives (hybrid-combo-type-driven
bonuses, sign-flip transition detection) and the cross-link to #1991 (the expression half —
a ceremony beat at RELATIONSHIP_TRACK/RELATIONSHIP_CAPSTONE thread crossings; this feature
is the power half only).

### Mage Scars (renamed from Magical Scars — §7.2)

Cosmetic rename only. Class names, table names, and migration code paths
unchanged. Verbose_names, CLI strings, API-visible labels, and documentation
now say "Mage Scars."

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `MagicalAlterationTemplate` | OneToOne on ConditionTemplate; magic-specific alteration metadata. `NaturalKeyMixin`, `CONTENT_MODELS` (`magic.magicalalterationtemplate`, #3034) — NK `["condition_template"]` (already DB-unique). Only staff/system rows (`authored_by` NULL) export; a player's "author from scratch" row is filtered via `EXPORT_FILTERS` | `tier`, `origin_affinity`, `origin_resonance`, `is_library`, `visibility_required` |
| `PendingAlteration` | Queued unresolved Mage Scar | `character` FK, `status` (OPEN/RESOLVED/STAFF_CLEARED), `scene` FK, triggering-state snapshot fields, `is_cosmetic` (#4501) |
| `MagicalAlterationEvent` | Immutable provenance audit log | `pending`, `event_type`, `data`, `created_at` |

**Where a scar sits and what a sight reads of it (#5403).** `MagicalAlterationTemplate` has
`marks_body` (default true) and `body_region` (blank on a body scar means not placed, so no
clothing covers it; a scar that marks no body has no spot). A condition's `sight_text` is what
a sight reads. A character's own spot and sight text are a `CharacterScarLook` row (`character`,
`scar`, `body_region`, `sight_text`; unique per pair), so what a player writes on a scar from the
library stays that character's. Removing the scar keeps the row, and it applies again if the
scar returns. Blank goes back to the scar's own (`worn_scar_spot`, `worn_scar_sight_text`).
`services/alterations.py`: `editable_scars(sheet_ids)`, `set_scar_look(scar, *,
body_region=None, sight_text=None)` (None keeps a value; raises `ScarLookRefused`),
`scar_look_problems`, `scar_looks_for`; `resolve_pending_alteration(..., body_region="",
sight_text="")`. The action is `set_scar_look` (`scar_id` is the `ConditionInstance` id). Telnet
`scar resolve ... [spot=<body_spot>]` takes the spot. Admin: the alteration template
page, the condition page's sight text, and an edit-only page for `CharacterScarLook`.

**A scar's entry line (#5422).** A Mage Scar carries two text fields,
`MagicalAlterationTemplate.entry_line` (what the room reads when the bearer arrives) and
`own_entry_line` (what she reads). The two lines are prose (`core_management/prose_fields.py`), so
`MagicalAlterationTemplate` is now `CreditedContent` and records who wrote a library scar's lines.
Delivery and the wait, which each room keeps in memory
(`SCAR_ENTRY_LINE_WAIT_MINUTES = 60`, a placeholder, in `world/magic/constants.py`), are in
`docs/systems/narrative.md`. `resolve_pending_alteration(..., entry_line="", own_entry_line="")`
writes them on a scratch scar. `MagicalAlterationTemplate.clean()` and the serializer share
`scar_entry_line_field_problems`. `validate_alteration_resolution` runs
`scar_entry_line_problems(entry_line, own_entry_line)` on the scratch path (the room line is
required for the bearer's line, at most `SCAR_ENTRY_LINE_MAX_LENGTH = 500` characters, only
`{name}` and `{deeds}` in braces) and refuses either line on a library pick. The serializer, the
`resolve_alteration` action and telnet `scar resolve ... entry=<line> ownentry=<line>` carry
them; a telnet value runs to the next `key=`, so it may hold spaces. The form's two boxes are
"Entry line" and "Entry line for the bearer". After resolving, staff change or clear the text as
plain fields on the scar's admin page.

**Cosmetic Mage Scars (#4501, spec #4343).** `PendingAlteration.is_cosmetic` marks a scar with
no drawbacks and no wait on advancement. Any outcome can queue one through `MAGICAL_SCARS` with
`ConsequenceEffect.scar_is_cosmetic` (#5603): a trial gives one as a reward, at Success or
Critical Success only, which the Trial builder enforces, and a badly learned anima ritual can
leave one. The handler passes it to
`create_pending_alteration(..., is_cosmetic=)`. Rules, all in `world/magic/services/alterations.py`:
`has_pending_alterations` (so `enforce_advancement_gate`, the XP dashboard and every spend site)
ignores cosmetic rows; `validate_alteration_resolution(..., is_cosmetic=)` requires every
magnitude and the weakness damage type to be 0 on the scratch path and accepts only a
drawback-free library entry (three magnitudes 0 and no `ConditionOrStageEffect` row on its
condition) on the library path; the same-scene merge in `create_pending_alteration` pairs only
scars of the same `is_cosmetic`, so a cosmetic one never raises a cost's tier. The serializer returns
zeroed drawback caps for a cosmetic row, which hides the form's magnitude pickers; the site
banner and the XP page's gate alert skip it. It is never a trial's cost. Not tier 1 "Cosmetic
Touch", which still gates advancement.

**Trial training (#4501).** `AcquisitionOrigin.TRIAL` / `AccessChangeSource.TRIAL` ("enduring a
trial") mark techniques and meters a trial produced. The `TECHNIQUE_TRAINING` consequence effect
(`world/mechanics/effect_handlers.py`, `_technique_training`) never skips a gate: "grant outright"
(Critical Success only) is `learn_technique(sheet, technique, source=TRIAL, ap_cost=0,
origin=TRIAL)`, which still runs `enforce_technique_prerequisites` (only `GM_GRANT` skips it);
points create a meter with `learn_technique(..., ap_cost=training_meter_size)` when the character
has none, then `credit_technique_progress(meter, points)`. A refusal (`GiftNotOwned`,
`TechniqueRequirementsNotMet`, `TechniqueCapExceeded`) mints nothing, credits nothing and tells
the player why; the codex entry, the cost and any cosmetic scar still apply. Below Success the
unmet requirements are not named (they could name the entry the trial did not grant).

### Specialization Engine (ADR-0055 — #1578)

A character's specialized techniques and capabilities are resolved by combining an
entity they hold — a **Gift**, **Path**, or **Covenant Role** — with their **resonance**
(and, where a thread is woven, that thread's level) through **one shared specialization
primitive**, not per-entity bespoke logic. The combination of (Gift × Path) sets the base
technique set; the character's resonance specializes how those techniques manifest —
exactly as (Covenant Role × anchored-thread resonance × thread level) already resolves a
specialized sub-role. The specialized form is **derived on read** (ADR-0014): a change of
resonance instantly re-specializes every affected technique with no regeneration step.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `AbstractSpecializedVariant` | Shared abstract base (SharedMemoryModel) — the "one specialization engine" | `parent` discriminator contract, `matching_variant` selection predicate (highest `unlock_thread_level ≤ thread level` at the thread's resonance), `newly_crossed_variants` discovery query, `discovery_narrative(is_first)` ceremony contract |
| `TechniqueVariant` | Concrete subclass — a resonance-specialized form of a parent `Technique`. `NaturalKeyMixin`, `CONTENT_MODELS` (`magic.techniquevariant`, #3034) — NK `(parent_technique, resonance, unlock_thread_level)`, the same triple the `UniqueConstraint` already enforces | `parent_technique` (self-FK, `related_name="variants"`), `resonance` FK, `unlock_thread_level` (≥30 = variant, a stored thread level), `name_override`, `intensity_delta`, `control_delta`, `discovery_achievement` FK, `codex_entry` FK. Unique per `(parent_technique, resonance, unlock_thread_level)` |
| `CovenantRole` | Refactored to inherit `AbstractSpecializedVariant` (schema no-op) | existing sub-role fields; `parent_role` (`related_name="sub_roles"`) is the variant parent |

**Resolver — `resolve_specialized_variant(*, entity, character)`** (`world/magic/specialization/services.py`):
the single specialization resolver. For a `Technique` it finds the character's active GIFT
thread on the technique's gift, reads resonance + level, and returns a `_ResolvedTechnique`
value object wrapping the parent + matching variant (exposing `name`/`intensity`/`control`
with variant deltas applied), or the raw parent `Technique` when no variant matches. For a
`CovenantRole` it reads the cached `character.threads` handler (preserving the proven
`resolve_effective_role` cache coherence). `resolve_effective_role` is now a one-line shim
over this resolver — no parallel specialization systems (ADR-0016).

### Per-caster technique forms (#2901)

The specialization engine above answers *which* variant applies to a cast. It does
not answer the question the two per-character display surfaces need: **which forms
of this technique can this caster work at all.** A variant does not replace a
technique — it makes an alternate version available, and `cast <tech> base` /
`cast <tech> variant=<resonance>` both stay reachable — so a display that collapsed
to one resolved form would misreport what the character can do. Until #2901 nothing
anywhere enumerated a caster's forms: `Technique.cached_variants` had no display
caller, and a player could pass `base` or `variant=` without any surface having told
them those forms existed.

`available_technique_forms(character, technique, *, character_technique=None,
sheet=None) -> list[TechniqueFormPayload]` (`world/magic/services/technique_forms.py`)
returns, in order:

1. **The base form** — always present, `variant_id=None`.
2. **Each unlocked specialized form** — at most one per GIFT-thread resonance,
   because `matching_variant` picks the *highest* qualifying `unlock_thread_level`
   per resonance and shadows the rest. A multi-resonance caster (#1619) gets one
   entry per thread; a role-granted technique (#2022) resolves through its
   COVENANT_ROLE thread instead.
3. **The next locked form per resonance** — the lowest `unlock_thread_level`
   strictly above the thread's current level, carried with `is_locked=True` so the
   deepening reads as a goal. One step ahead, not the whole ladder.

`technique_perks_by_technique(sheet)` (`technique_forms.py`, #4458; it replaced
`technique_signature_payload`) returns the active thread perks on each technique's thread
*beside* the list (`TechniquePerkPayload`: staff name and description, her own beside them,
the cast line and the intensity change), and `next_perks_by_technique` the next one the
thread will reach. A perk is an additive modifier on whichever form is chosen, never a
sibling form (ADR-0072).

**Three invariants hold this together.**

*One resolver, never a second selection rule.* Each entry is produced by calling
`resolve_specialized_variant` once per candidate resonance. Re-deriving
`matching_variant`'s predicate in a display service would drift from the cast the
first time either side changed (ADR-0055/ADR-0016).

*The `is_default` marker comes from the resolver too.* A bare `cast <tech>` resolves
with `preferred_resonance=None`, a path that folds in the active alt-self resonance
override (`_active_alt_self_resonance`). A display assuming "default = the thread's
own resonance" would mislabel a shifted character.

*No per-caster cache exists or is needed.* A resolved form is fully determined by
`(parent_technique, variant)` — no caster input reaches it — so each form's effect
summary caches on `TechniqueVariant.cached_effect_summary` exactly as the base one
caches on the `Technique` row. Invalidate with `invalidate_variant_payload_caches`
(shorter than the technique's list: a variant has no `removed_conditions` relation).
The only per-caster work is deciding which forms are reachable, and that reads two
already-cached lists (`character.threads`, `technique.cached_variants`).

**The `cached_*` alias fix.** Every payload *reader* —
`summarize_technique_effects`, `is_technique_hostile`, `derive_target_relationship` —
reads the `cached_<payload>` names, but `_ResolvedTechnique` originally exposed only
the bare `damage_profiles` / `capability_grants` / `condition_applications`. Its
`__getattr__` forwarded the `cached_` reads straight to the parent `Technique`, so a
variant that swapped its damage rows summarised as the **base** form under the
variant's name and nothing failed. `_ResolvedTechnique` now declares all four
`cached_*` names; `cached_removed_conditions` is declared explicitly to make the
asymmetry visible — there is no `TechniqueVariantRemovedCondition` model, so a
variant can never override which conditions a technique strips.

**Surfaces.** The sheet describes, the scene does:

| Surface | Carries |
|---|---|
| `sheet/magic` (telnet) + web Magic tab (`SpellbookTab`) | The full catalogue: every unlocked form with its own effect summary and intensity/control, the next locked form, and the perk lines. Silent when only the base form is reachable. |
| bare `cast` (telnet) + web castable list (`ActionPanel`) | A compact `Forms: base \| Cinder (Ashfall Lash) (default)` affordance plus the structured `forms` payload driving the web picker. Locked forms omitted. |

**The web could not choose a form at all before this.** `CastRequestSerializer`
carried `use_base_form` (#1581) but no `preferred_resonance_id`, so telnet's
`variant=<resonance>` (#1619) had no web counterpart; the Action kwarg
(`actions/definitions/cast.py`) already existed, only the wire field was missing.
#2901 adds it and forwards it from `SceneActionRequestViewSet.cast`.
Since #5231 the same field also names the resonance the cast is worked in, and it is checked against the Gift's thread (see "A cast is worked in one resonance"); the form picker and the resonance picker (`CastResonancePicker`) are separate choices that write it.

**Query cost.** Both read paths prefetch `technique__variants`
(`select_related("resonance")`) and make one read of the cached threads handler.
Both are fixed regardless of how many techniques or variants are involved: the
character sheet went 37 → 39 queries, the telnet cast listing 5 → 7.

**Cast-time variant wiring [BUILT & WIRED, #1581]:** `resolve_specialized_variant` is called
at two cast seams so unlocked variants shape every cast automatically: (1)
`get_runtime_technique_stats` (`world/magic/services/techniques.py`) — combat runtime stats;
variant `intensity`/`control` deltas reach the power ledger. (2) `_resolve_and_pose_cast`
(`world/scenes/cast_services.py`) — the non-combat standalone-cast path; variant form drives
cost, narration, and outcome. Both seams are gated on `unlock_thread_level`: below the
threshold the parent technique is returned unchanged. `MagicContent.create_all()`
(`world/seeds/game_content/magic.py`) builds starter `TechniqueVariant` rows so a suite
has variants to exercise, but it is a test-fixture builder only — it left the production
`seed_magic_dev()` path in #2973, so a fresh dev environment has none until the lore repo
authors them. `TechniqueVariant` joined `CONTENT_MODELS` in #3034 (NK `(parent_technique,
resonance, unlock_thread_level)`), so that authoring path now exists — it did not before.
The
gift-thread confers the standard always-in-action thread bonus (passive `ThreadPullEffect`
tier-0 rows; `_ALWAYS_IN_ACTION_KINDS` — already wired in #1580); cast-time variant
resolution is the new addition in #1581.

**`apply_variant` flag on `get_runtime_technique_stats` (#1581 Task 7):** the function
signature is `get_runtime_technique_stats(technique, character, *, apply_variant: bool = True)`.
Pass `apply_variant=False` to obtain the raw base-form `RuntimeTechniqueStats` (no variant
delta applied), used internally by `use_technique` for the strict-bonus cost clamp (see below).
All external callers use the default (`apply_variant=True`).

**Strict-bonus cost clamp in `use_technique` (#1581 Task 7):** a gift-technique variant is
always a benefit at cast time, never a penalty. After computing `variant_cost` (with
`apply_variant=True`), `use_technique` computes `base_form_cost` (with `apply_variant=False`)
and applies `cost = min(variant_cost, base_form_cost)`. This enforces "never punish
achievement": a character pays no more anima for the variant than they would for the plain
base form, regardless of the variant's `intensity_delta`.

**Base-form opt-out (#1581 Task 8):** the variant is the **default** at cast time, but a
player may cast the base form explicitly when the resonance-tied character of the variant is
situationally unwanted. Surfaces:

- `request_technique_cast(..., use_base_form: bool = False)` — the primary seam in
  `world/scenes/cast_services.py`; passes `apply_variant=False` to both
  `_resolve_and_pose_cast` and `use_technique` when `True`.
- Telnet: `cast <technique> base` — the `base` standalone trailing keyword in
  `CmdDeclareTechnique` (`src/commands/combat.py`); sets `use_base_form=True` in
  the dispatch kwargs forwarded to `CastTechniqueAction`.
- Web cast payload: `use_base_form` boolean field on the cast request body.
- Combat opt-out and a React toggle UI are deferred follow-ups.

**Crossing ceremony — `execute_crossing_ceremonies(*, thread, starting_level, new_level)`**
(`world/magic/crossing/ceremony.py`, ADR-0094): dispatches on `thread.target_kind` via a
handler registry so **every** `TargetKind` gets a ceremony at PathStage crossing levels (thread
levels 30, 60, 110, 160, 210), not just GIFT and COVENANT_ROLE. GIFT/COVENANT_ROLE handlers wrap the existing
variant-discovery logic (`AbstractSpecializedVariant.newly_crossed_variants` → achievement +
codex + narrative). The other seven kinds (TECHNIQUE, TRAIT, FACET,
RELATIONSHIP_TRACK/CAPSTONE, MANTLE, SANCTUM) have stub handlers that log a debug no-op,
replaced with real logic in #1988–#1993. A shared `execute_ceremony_beat` helper lets non-variant
kinds fire the same achievement + codex + narrative beat without an `AbstractSpecializedVariant`.
Called from `spend_resonance_for_imbuing` on every thread advance; also standalone-callable for
ceremony-direct testing. (`world/covenants/discovery.py` re-exports it as
`fire_variant_discoveries` for backwards compatibility.)

Previously a crossing also opened a choice offer (`CrossingOption`, `CrossingChoice`,
`PendingCrossingOffer`, `threads crossing ...`). Now the beat stays and the offer is gone:
its announcement ends with "Use 'threads perks <thread>' to see the perks it can hold."
(`crossing/handlers.py`), and the options became thread perks (ADR-4458; see "Thread perks").

**GIFT thread substrate (#1578):**
- `TargetKind.GIFT` + `Thread.target_gift` FK (PROTECT) — a thread anchored to a Gift.
  One active GIFT thread per `(owner, gift)`, holding every resonance put into the gift on its
  `ThreadResonance` rows (#5123; the multi-resonance chooser is built: imbuing names the resonance,
  a pull names its payer).
- **Grant-time resonance resolution (#2971, ADR-0203)** — `grant_gift_to_character(sheet,
  gift, *, resonances=())` (`world/magic/specialization/services.py`) is the shared
  gift-acquisition primitive every grant call site uses: CG's `_finalize_gift_and_techniques`
  (reading `gift_resonance_weights` from `draft.draft_data` — frontend step built #1620,
  the `GiftStage` funnel writes the key, #2426 Task 10; as of #5123 a weighted list, heaviest
  first, that `compute_magic_errors` checks sums to `creation_points` with each pick existing,
  distinct and at least 1, and as of #5231 exactly one Primal pick and at most one Celestial or
  Abyssal pick), the path-crossing
  grant (`grant_path_magic`), species-gift provisioning (`provision_species_gifts`), and
  `charge_and_learn`'s implicit gift acquisition. It mints the `CharacterGift` link and
  **always** provisions the gift's latent level-0 GIFT thread — resonance is resolved by
  `_resolve_grant_resonance` *before* the `CharacterGift` row is minted, so a raise leaves no
  partial state (a `CharacterGift` with no thread — the exact corrupted state #2971 eliminates —
  can never be created). The caller's explicit picks (every one kept, whatever the gift lists)
  become the thread's `ThreadResonance` rows at amount 0, leading with the first;
  when none is named, the single resonance is resolved in this order: an existing active GIFT
  thread already covering the
  gift (lineage-aware, via `gift_threads_for` — makes a re-grant a true no-op; its leading
  resonance) → the `Gift.resonances` list's claimed-or-first member (its default role) → the character's own earliest GIFT thread's resonance → their
  highest-`lifetime_earned` claimed resonance → the anima-ritual resonance. Raises
  `GiftResonanceUnresolvable` when none of those resolves — an empty `Gift.resonances` no longer means "skip provisioning the
  thread"; a fresh CG character with nothing else resolved is exactly the case CG guards
  against by also always supplying `gift_resonance_weights`.
  `provision_latent_gift_thread(sheet, gift, *, resonances)` is the idempotent level-0 GIFT
  thread writer `grant_gift_to_character` calls once resonances are resolved: one thread per
  gift, a row at 0 per resonance in the order given, then `refresh_leading_resonance`; an
  existing thread is returned unchanged. No grant call site invokes it directly anymore.
- **Weaving a GIFT thread** — `weave_thread(target_kind=GIFT)` provisions the character's one
  thread on the gift at the named resonance (any resonance: `Gift.resonances` limits nothing and
  `UnsupportedGiftResonanceError` is gone, #5123). A gift that already has a thread, like any anchor that already
  has one, raises `ThreadAnchorTakenError` ("imbue it instead"); a second resonance comes from
  imbuing with it. `provision_additional_gift_thread` (#1619) is gone.
- **`gift_resonances_for(character, gift)`** — the derive-on-read seam replacing direct
  `technique.gift.resonances.all()` reads. Returns the active GIFT thread's resonances in
  row order, leading first (#5123); falls back to the authored `Gift.resonances` list when no thread exists.
  Since #5231 a cast's resonance-tied power does not read it directly: it reads
  `cast_working_resonances`, which is the cast's one resonance and uses this list only where no cast
  resonance exists.
- **`Gift.resonances`** limits nothing (owner ruling 2026-11-14, #5123): a Gift is the substance
  and resonance is how the character feels using it, so any resonance she holds can be woven,
  imbued or retuned into any Gift's thread. It is the default a grant naming no resonance
  reaches for, never the cast-time value (ADR-0052). The field stays (authored content); its
  `help_text` says so.

**GIFT anchor cap (#1580, #4585):** `compute_anchor_cap` handles `TargetKind.GIFT` by
returning `compute_level_cap(thread.owner)` (character level × 10,
`world/magic/services/threads.py`): a gift has no cap value of its own. GIFT threads are always in-action (intrinsic species
gift — added to `_ALWAYS_IN_ACTION_KINDS`). The frontend CG resonance step is built (#1620, rebuilt as `StrengthStep` in #5231).

Proven end-to-end by `world/magic/tests/integration/test_gift_specialization_e2e.py` (#1578):
CG provisioning → base resolve at level 0 → `gift_resonances_for` reads the thread's
resonance → advance past `unlock_thread_level=30` → variant resolve (name/intensity/control
deltas) → discovery beat fires (achievement + codex).

**Creation makes no anima ritual (#5394).** From #2971 and #5280 until #5394, the magic writer's
`_anima` step (`world.character_creation.magic_writer`) passed the heaviest Primal pick and the heaviest
Celestial or Abyssal pick to `provision_player_anima_ritual`, which wrote them onto a new
`RitualCheckConfig`. It no longer does: `_anima` makes the anima and fatigue pools and recomputes
maximum anima, and the character defines her ritual after creation (#5210). So
`world.magic.services.gain.anima_ritual_resonance(sheet)`, the last of `_resolve_grant_resonance`'s
fallback rungs above, returns `None` for a freshly finalized character, and the earlier rungs (the
explicit pick, an existing Gift thread, the Gift's default list, her own Gift thread, her
highest-lifetime resonance) carry every grant made at creation.

### Path-crossing grant — (Gift × Path) → base technique set (grants.py, services/path_magic.py — #1579)

The complement to the resonance engine above: #1578 specializes *how* a known technique
manifests; #1579 grants *which* techniques you get when you advance into a new Path. This is
ADR-0055's "(Gift × Path) sets the base technique set" leg, realized as an **acquisition** on
advancement (not a derive-on-read), honoring ADR-0053 (advancement *gates*; the grant is a
consequence of Path membership per ADR-0050, not an XP purchase).

| Surface | Role | Notes |
|---|---|---|
| `PathGiftGrant` (`models/grants.py`) | Authored `(path, gift)` → curated `starter_techniques` M2M | Mirrors the `PathRitualGrant` through-model shape. Same authored Gift, different set per path (warrior vs spy from one Pyromancy). A path may grant the character's *existing* gift (new techniques of it) AND a new gift. `clean()` rejects a technique not of the grant's gift; unique per `(path, gift)`. **Authorable since #3712**: a standalone `PathGiftGrantAdmin` (`filter_horizontal` on `starter_techniques`, which is where a pool is composed) plus a `PathAdmin` inline as the way in from the path. Until then only the tradition half of the CG menu had a page, so the 76 authored path pools were fixture-loaded and uneditable. |
| `grant_path_magic(sheet, path) -> PathMagicGrantResult` (`services/path_magic.py`) | Idempotent grant | Mints `CharacterGift` + latent GIFT thread (via the shared `grant_gift_to_character` primitive) + `CharacterTechnique` rows; announces via `announce_access_change` (`AccessChangeSource.PATH_ADVANCEMENT`). Already-owned gifts/techniques are skipped (kept), so the character retains everything and only *gains*. |
| Path-change seam `cross_into_path(sheet, path)` (`world/progression/services/advancement.py`) | Wiring | Writes `CharacterPathHistory` + fires `grant_path_magic`. Used by **both** `cross_threshold` (Audere Majora, levels 5/10/15/20 → PUISSANT+) **and** the **Ritual of the Durance** when it advances into the POTENTIAL stage (level 3 — the "semi-crossing", no Audere Majora). So *which* levels grant is authored data; the level-3 rite reuses the identical grant machinery with no crossing ceremony. |

Proven end-to-end by `world/magic/tests/integration/test_path_crossing_grant_e2e.py`: the real
Audere Majora `resolve_audere_majora_offer → cross_threshold` into the warrior path grants only
the warrior technique set from a shared gift (spy set absent), keeps the character's prior
gift+techniques while deepening that existing gift and adding the new one, and the granted
technique resolves through the specialization path; plus the level-3 Durance semi-crossing
journey. **Out of scope → #1581:** the within-tier gift-thread *strength* growth (imbue-driven
more/stronger techniques) + per-target-kind cost tuning. (The GIFT anchor cap itself —
`path_stage × 10` — shipped in #1580.)

**Species gift extension (#1580) [BUILT & WIRED]:** `SpeciesGiftGrant` (`world/species/models.py`;
natural key `(species, gift)`) is the through-model that links a species to one or more MINOR
`Gift`s with an optional `drawback_condition` FK to `conditions.ConditionTemplate`.
`provision_species_gifts(sheet, *, resonances=())` (`world/species/services.py`) is called
from `finalize_magic_data` after the Major-gift block; it mints the MINOR `CharacterGift`
(via the shared `grant_gift_to_character` primitive) and applies any drawback idempotently.
Character creation passes its picks (one Primal and at most one Celestial or Abyssal, heaviest first), so the species gift's thread
starts with the same rows; with none, `_resolve_grant_resonance` (#2971, ADR-0203) anchors the
Minor Gift's thread to the character's Major-gift thread's leading resonance, since that thread
already exists by the time species gifts provision — never "no thread provisioned" the way an empty `Gift.resonances` set used to mean.
The gift's GIFT thread carries a tier-0 `ThreadPullEffect` with `effect_kind=RESISTANCE` that nets
against the drawback vulnerability at the combat-damage seam. `gift_thread_resistance(character,
damage_type) -> int` (services/threads.py) returns the aggregate resistance (passive +
active paid-pull snapshots). See ADR-0050, ADR-0071. E2E:
`world/magic/tests/integration/test_species_gift_e2e.py`.

### Player-facing gift/technique/thread-weaving acquisition surface (#1587, #2116) [BUILT & WIRED]

`spend_xp_on_gift_unlock` + `accept_technique_offer` (`services/gift_acquisition.py`) were
complete and tested but had zero non-test callers until #2116 wired a player-facing surface —
one telnet namespace + matching web endpoints, both thin `Action`s over the existing services
(mirrors the `sanctum.py` shape).

| Surface | Role | Notes |
|---|---|---|
| `PurchaseGiftUnlockAction` (`actions/definitions/gift_acquisition.py`, key `purchase_gift_unlock`) | XP gate — buy a `CharacterGiftUnlock` receipt | Wraps `spend_xp_on_gift_unlock`. Does not acquire the gift; kwargs `gift_unlock_id`, optional `teacher_tenure_id`. With a teacher it rolls the lesson check for bonus development points (#4456); the message and `data["bonus_development_points"]` carry the result. |
| `AcceptTechniqueOfferAction` (key `accept_technique_offer`) | Acquisition step — accept a `TechniqueTeachingOffer` | Wraps `accept_technique_offer`. Implicitly acquires the gift on the first technique learned from it (requires the `CharacterGiftUnlock` receipt above). Kwarg `offer_id`. |
| `AcceptThreadWeavingOfferAction` (key `accept_thread_weaving_offer`) | Telnet parity for thread-weaving teaching offers | Wraps `accept_thread_weaving_unlock` (`services/threads.py`). The web `ThreadWeavingTeachingOfferViewSet.accept` (`AcceptTeachingOfferSerializer.create()`) now dispatches through this same Action — one seam, not three shapes. Kwarg `offer_id`. Rolls the lesson check for bonus development points (#4456); the message and `data["bonus_development_points"]` carry the result. |
| `CmdLearn` (`commands/gift_learning.py`, key `learn`) | Telnet namespace | Bare `learn`/`learn status` — hub listing open `GiftUnlock` rows (XP cost + purchased/missing) and open teaching offers (pitch/cost/teacher) for both techniques and thread-weaving. `learn gift <id>` / `learn technique <id>` / `learn thread <id>` dispatch the three Actions above via `dispatch_player_action`. |
| Web endpoints | `POST /api/magic/gift-unlocks/purchase/`, `POST /api/magic/technique-offers/accept/` | New; both `APIView`s taking the acting `CharacterSheet` from the view's `acting_persona` (`acting_sheet` in `services/auth.py`) then dispatching the matching Action. `POST /api/magic/teaching-offers/{id}/accept/` (thread-weaving) is pre-existing, now re-pointed through `AcceptThreadWeavingOfferAction`. |

Both `GiftUnlock`/`TechniqueTeachingOffer` rows are broadcast/open (no `learner` FK) — anyone can
purchase/accept; teaching offers are not consumed on acceptance (multiple learners may accept the
same offer). Proven end-to-end by
`world/magic/tests/integration/test_gift_acquisition_action_e2e.py` (purchase → accept →
`CharacterTechnique` minted; thread-weaving parity).

**`GiftUnlock` is authored content, not seed data (#2967).** `magic.giftunlock` is registered in
`CONTENT_MODELS` with natural key `["gift"]` (one row per gift, now a DB constraint), so the lore
repo authors which Minor Gifts are acquirable and at what price. This was the missing link: without
a row here nobody can *learn* a Minor Gift at all, since `charge_and_learn` raises
`GiftUnlockMissing` for a learner's first technique from a gift they don't own, and an authored
Minor Gift with no `GiftUnlock` is reachable only by a Species/Tradition/Path grant handing it over
outright. Leaving `paths` blank is the open-to-everyone shape — every path treats the unlock as
in-band at full `xp_cost`; populate it only to make the gift cheaper for some paths. Corollary of
the `CONTENT_MODELS` registration: **no seeder may create a `GiftUnlock` row.**

**Second front door — Academy TRAIN offers (#2440):** `accept_technique_offer`'s charge+acquire
core is extracted into `charge_and_learn(learner, technique, *, base_ap_cost, source,
gold_cost=0, gold_treasury=None, teacher_tenure=None, teacher_banked_ap=0)`
(`services/gift_acquisition.py`) — one seam, two front doors. `accept_technique_offer` delegates
to it (`teacher_tenure=offer.teacher`, no gold); `world.npc_services.effects.run_train_offer`
(the `OfferKind.TRAIN` effect handler) is the second caller — AP + coin (learner purse → the
Academy's `OrganizationTreasury`) + exactly one unredeemed Golden Hare
(`currency.FavorTokenDetails`, #2428) redeemed to the Academy as venue, no player `teacher_tenure`.
See `world/npc_services/` (and
`world/npc_services/AGENT_GLOSSARY.md`) for the full TRAIN-offer flow (obligation gate,
tradition-signature members-only availability, `NPCRole.teaches_tradition`).

**A short purse is refused by cause, before anything is charged (#4523):** when `gold_cost > 0`,
`charge_and_learn` first calls `enforce_can_afford_training(sheet, gold_cost)`, which locks the
learner's `CharacterPurse` row and raises `TrainingFundsInsufficient` (a `MagicError`;
`user_message` "This training costs 2g 5s and you have 9s.", built with `format_coppers`) when the
balance is short. `run_train_offer` returns that message through its existing `except MagicError`
branch with AP, coin, the Hare and `TechniqueProgress` untouched, so its `except ValidationError`
branch ("Someone else called in that Hare before you finished.") now means only a lost Hare race.
The purse lock is held until `transfer` takes the same row, so a concurrent debit cannot slip
between the check and the charge. `accept_technique_offer` passes no coin (`gold_cost=0`), so the
check returns at once for it. Journey: `integration_tests/test_academy_training_journeys.py`.

**Unbound magic-learning AP surcharge (#2442):** `charge_and_learn` applies one more scale
after the has-gift/major-gift multiplier: `ap_cost = ceil(ap_cost × (100 + surcharge%) / 100)`,
where `surcharge%` is the learner's live `magic_learning_ap_cost` modifier total
(`_magic_learning_ap_cost_surcharge_percent`, resolved via `world.mechanics.services
.get_modifier_total` — the post-CG `CharacterModifier` path, not the CG-draft
`CharacterDraft._get_distinction_bonus` helper used during character creation). TIME, not
power — resonance earning/spending is untouched; a self-taught mage develops just as strong,
only slower. The "Unbound" drawback `Distinction` (slug `unbound`, seeded by
`world.seeds.character_creation.ensure_unbound_drawback_distinction`) is the sole authored
source today: a +50 `DistinctionEffect` on the `magic_learning_ap_cost` `ModifierTarget`
(category `magic`, seeded by `wire_magic_learning_ap_cost_target`). Applies identically to
both `charge_and_learn` front doors (accept + TRAIN) — one read, no duplication. Every seeded
Unbound `BeginningTradition` row reads `state=TraditionState.SELF_TAUGHT`
(`seed_beginning_traditions`, #3675; was a `required_distinction=<Unbound drawback>` FK
pre-#3675); the SELF_TAUGHT `TraditionStateLine` carries the drawback (`carries` FK,
`world.character_creation.offers.self_taught_drawback()`), and `select_tradition`
(`world.character_creation.views`) applies it to the draft via the generic
`reconcile_offer_picks` call every tradition pick already runs, not a name-matched special
case (Orphaned Tradition/Metallic Order carry theirs the same way, via TEACHERS_GONE). Shed
automatically via `world.magic.services.tradition_membership.join_tradition` (checks
`_tradition_is_orphaned`, now a `BeginningTradition.state == TEACHERS_GONE` read) and
re-applied by `leave_tradition` (`self_taught_drawback()`, #2441 Task 8/9, #3675); the
underlying `CharacterModifier` row cascade-deletes with the `CharacterDistinction` row
(`ModifierSource.character_distinction` is `on_delete=CASCADE`), so the surcharge disappears
the moment the drawback is shed, no separate cleanup needed.

### Technique Prerequisites, the learning gate (#4097) [BUILT & WIRED]

A `Technique` can carry authored requirements of its own, gating whether a character
is allowed to *learn* it at all. This is distinct from the Path/thread-crossing/
path-entry gates documented in `docs/systems/progression.md`. `AbstractUnlockRequirement`
(that doc's "Requirements" section) grew a fourth polymorphic target, `technique`, so
any existing requirement type (`TraitRequirement`, `RelationshipRequirement`, and so
on) can be authored against a `Technique` as well as a `ClassLevelUnlock`,
`ThreadCrossingThreshold`, or `Path`. Two new requirement types exist specifically for
gating technique acquisition:

- `GiftHeldRequirement`: the character must hold a gift. Named means that gift
  (lineage-aware via `resolve_owned_gift`); blank means any held gift.
- `TechniqueKnownRequirement`: the character must already know a named technique.
  This is also the row `world.magic.services.technique_prerequisites
  .prerequisite_technique_ids` walks to build the transitive prerequisite closure
  consumed by thread carry (see "Thread Carry Through Technique Prerequisites" below).

`LegendRequirement` and `ItemRequirement` deliberately reject the `technique` (and
`path`) target; they only ever gate `class_level_unlock`, `thread_crossing_threshold` or
`thread_perk` (#4458).

**Gate wiring:** `check_requirements_for_technique(character, technique)`
(`world.progression.services.spends`) mirrors the Path/thread-crossing/unlock
checkers, failing open (`(True, [])`) when the technique carries no active
requirement. `enforce_technique_prerequisites(sheet, technique)`
(`world.magic.services.gift_acquisition`) wraps it, raising
`TechniqueRequirementsNotMet` (`world.magic.exceptions`) on failure. Every
technique-acquisition route calls it: `charge_and_learn`
(`world.magic.services.gift_acquisition`) — the shared charge+acquire core behind
both teaching front doors, `accept_technique_offer` (player-to-player teaching) and
the Academy TRAIN offer handler (`world.npc_services.effects.run_train_offer`) —
calls it immediately after the duplicate-knowledge check and before gift-ownership/
cap logic; and `learn_technique` (`world.magic.services.technique_acquisition`) — the
third route, the shared commit seam behind item-scroll `TechniqueGrant` delivery
(`actions/definitions/items.py`), ritual `TechniqueGrant` delivery
(`learn_technique_from_ritual`), and `GMAwardAction`'s story-grant action
(`actions/definitions/gm_adjudication.py`) — calls the same helper right after its
own duplicate-knowledge check, in both its immediate-mint (`ap_cost == 0`) and
meter-creation (`ap_cost > 0`) branches. `learn_technique` skips the check in two
cases: `origin=AcquisitionOrigin.GM_GRANT` (a GM award is deliberate fiat) and
`completing_progress=True` (the meter-fill call `contribute_to_technique_progress`
makes — the check already ran when that meter was created, whichever route created
it). The item-scroll route additionally runs `enforce_grant_teaches` (below)
as a pre-flight check *before* `use_item()` consumes the item's charge, since
`use_item()` is its own committed transaction a post-use refusal can't roll back —
a gated scroll is refused without being spent.

**Refusals come before the spend (#5765).** `enforce_can_learn(learner, technique, *, starting,
check_prerequisites)` (`technique_acquisition.py`) holds every refusal `learn_technique` makes.
`contribute_to_technique_progress` calls it before it spends action points when the session would
fill the meter, because a rollback does not put a cached pool back (ADR-0008).
A book or a rite that carries a `TechniqueGrant` asks through `enforce_grant_teaches(learner,
grant)`: the book before its use is spent, the rite before its components and anima are. Whatever
stands in the way (a gift not held, a full gift, a technique known or in training, a missing
prerequisite) comes back as one `TechniqueGrantRefused` with the words the player reads.
`learn_technique_from_ritual` asks again when it teaches, since a rite held across combat rounds
is dispatched later than it was checked. The web Use button and the `use` command both run
`UseItemAction`, so both ask. Opening a
second meter for a technique in training is refused by `enforce_can_learn` itself.

**CG pick list exclusion:** a character-creation draft has no `CharacterSheet` yet,
so `check_requirements_for_technique` cannot be evaluated against it. Instead,
`world.magic.services.cg_catalog.get_technique_options(..., exclude_gated=True)`
excludes every technique carrying at least one active requirement row outright, one
query per concrete requirement type (via `concrete_requirement_types()`), never one
per technique. Only call sites that model "what a brand-new character can pick" pass
`exclude_gated=True`: `world.character_creation.validators` and `.views`, and the
starting-kit analytics report (`web/admin/tuning/technique_analytics.py`). Every
in-play caller, today just Academy TRAIN's own eligibility check, keeps the default
`exclude_gated=False`, because an in-play learner may already satisfy the
prerequisite and `charge_and_learn`'s own per-character check is the correct gate
for them, not a blanket catalog exclusion.

**Discovery, not a hardcoded list:** `concrete_requirement_types()`
(`world.progression.services.spends`) replaces the former hand-maintained list of
requirement types that every `_check_requirements` caller consulted, where a type
omitted from that list silently never evaluated. It now returns every concrete
`AbstractUnlockRequirement` subclass Django has registered (`apps.get_models()`),
so a new requirement type is live the moment its model is defined.

### Thread Carry Through Technique Prerequisites (#4097) [BUILT & WIRED]

A thread woven into a technique also empowers every technique that technique is a
prerequisite for, at the thread's full level, transitively, including a hidden
ultimate several `TechniqueKnownRequirement` hops downstream. Early investment in a
foundational technique is never wasted once a character learns what it unlocks.

- `prerequisite_technique_ids(technique_ids)`
  (`world.magic.services.technique_prerequisites`): a breadth-first walk over active
  `TechniqueKnownRequirement` rows (`technique=X, required_technique=Y` means "X
  requires Y"), one batched query per depth level, cycle-safe. Returns only the
  *discovered* prerequisites, excluding the input ids themselves (even one
  rediscovered through a cycle).
- `PullActionContext.involved_technique_closure` (`world.magic.types.pull`): a
  `cached_property` unioning `involved_techniques` with
  `prerequisite_technique_ids(involved_techniques)`. Memoizing is safe here because
  `PullActionContext` is a per-call frozen dataclass value object, not a
  `SharedMemoryModel`, so the cache lives exactly as long as one pull resolution.
- `_anchor_in_action` (`world.magic.services.resonance`): the TECHNIQUE branch
  tests thread membership against `involved_technique_closure` instead of the bare
  `involved_techniques` tuple. This is the one caller that needed widening: both
  casts and paid combat/non-combat pulls resolve through it, so the carry applies
  identically to both.

**Deliberately unchanged:** the ambient capability sweep
(`_anchor_ambiently_active`, "Capability magnitude curve" below) still tests the
bare involved technique, not the closure. Ambient/passive contribution demands
demonstrable real state, and a prerequisite's thread is not itself in active use
just because something it unlocked is being cast.

See `docs/adr/adr-4097-threads-carry-through-technique-prerequisites.md` for the
decision record and rejected alternatives (moving/copying thread investment, a
stored carried total).

### Acquisition provenance — `CharacterTechnique.origin` / `CharacterGift.origin` (#3055) [BUILT & WIRED]

Both link models carry an `origin` field (`AcquisitionOrigin` TextChoices,
`world/magic/constants.py`) recording how the row was acquired — the
`distinctions.DistinctionOrigin` pattern generalized to the two magic-acquisition
models that lacked any discriminator. One shared enum (not one per model), since
neither model is expected to use every value:

| Value | Set by | Notes |
|---|---|---|
| `CHARACTER_CREATION` | CG finalize (`_finalize_gift_and_techniques`) | Default value; covers pre-#3055 rows. |
| `PATH_GRANT` | `grant_path_magic` | Path-crossing grant. |
| `SPECIES_GRANT` | `provision_species_gifts` | Gift-only — no site grants a `CharacterTechnique` for a species today. |
| `TRAINED` | `learn_technique`'s mint seam (ritual `TechniqueGrant` or a completed `TechniqueProgress` meter); `charge_and_learn`'s implicit first-gift acquisition | The "acquired via training/teaching investment" family for both models. |
| `ROLE_GRANT` | `_grant_role_gifts_and_techniques` (`world/covenants/services.py`) | Auto-revoked on disengage (technique side, via `role_source`). |
| `ORGANIZATION_GRANT` | Weaving an `ORGANIZATION` thread (`services/threads.py`) | Technique-only. |
| `ALTERNATE_SELF_GRANT` | An alt-self's ability-suite grant (`world/forms/services`) | Technique-only; tied to a `ModifierSource`, revoked on revert. |
| `AUTHORED` | `author_technique` (technique-authoring budget builder) | Technique-only. |
| `GM_GRANT` | `GMAwardAction`'s `award_type="technique"` branch (#3055 slice 1c) | Technique-only — passed as `learn_technique(..., origin=AcquisitionOrigin.GM_GRANT)`, `ap_cost=0` for an immediate mint. |
| `TRIAL` | The `TECHNIQUE_TRAINING` effect's "grant outright" (#4501) | Technique-only. Unlike `GM_GRANT` it does NOT skip `enforce_technique_prerequisites`. |

`grant_gift_to_character` (the shared gift-acquisition primitive) takes an `origin=`
kwarg (default `CHARACTER_CREATION`), stamped only on a freshly-minted `CharacterGift`
— an already-owned gift keeps its original provenance on re-grant. See the sibling
acquisition-provenance record for in-place trait/skill value mutation,
`traits.CharacterTraitChange`, in [skills.md](skills.md).

### Check-Based Training Session Trigger (#2739) [BUILT & WIRED]

`resolve_training_check()` (`services/technique_training.py`, #2727) wraps
`contribute_to_technique_progress` with a learning check — the learner rolls
intellect, plus the skills staff map to `TECHNIQUE_LEARNING` and the technique's own casting
skill, against a difficulty derived from the technique's tier,
the learner's level, and any teacher's skill bonus (self-study takes a flat
penalty) — but shipped with no production caller: nothing dispatched it from telnet
or the web. #2739 is that trigger, one seam for both surfaces:

**Academy instruction (#2741) and the technique's own skill (#2740).** Two rulings of
2026-11-20 shape the roll. First, a learner who pays an Academy NPC to train a technique gets a
staff-set bonus on every session's roll and no self-study penalty. The NPC is never at a session,
so the bonus is authored on `TrainOfferDetails.instruction_bonus` (tenths of a rank at the learner's own level, #6099; 0 adds nothing),
copied onto `TechniqueProgress.instruction_bonus` when `charge_and_learn` opens the meter, and read
from that row at every session, so it survives a restart and a later edit of the offer does not move
an open meter. `is_academy_instructed(progress)` (`technique_training.py`) is true when the meter's
`source` is `ACADEMY_TRAINING`; the bonus enters the roll as one `ModifierContribution`
(`CHARACTER`, labelled "Academy instruction") through `perform_check_with_modifiers`'
`extra_contributions`, so it counts once and the breakdown names it. It tapers with other
`CHARACTER` modifiers where staff run a taper. A meter a player teacher opened keeps the teacher
rules above, and any other meter is self-study. The Great Archive librarian's TRAIN offers are
Academy TRAIN offers too, so they get the same rule. Second, `magic_skills.technique_learning_terms`
adds the skill the technique is cast with (`technique_skill_term`: its own skill, else its casting
style's) to the roll and to the teacher's rating, unless that skill is already one of the
`TECHNIQUE_LEARNING` skills staff mapped or one of the check type's own traits. The stat stays
intellect. No skill is named in code.

**Content dependency, loud failure (#3043).** The check rolled is the "Technique
Training" `CheckType`, resolved by exact name. That row (which weights intellect only;
the seed stopped inventing an "Arcane Theory" skill for it in #4547) is authored content, not seeded — as of 2026-08-07 it does not
exist in any shipped content bundle (tracked in ArxII-lore#72). `resolve_training_check`
used to fall back to `CheckType.objects.first()` on `DoesNotExist` — an arbitrary,
unrelated check silently rolled in training's place on any deploy missing the row.
It now raises `TechniqueTrainingNotConfigured` (`world/magic/exceptions.py`)
instead, whose `user_message` ("Technique training is not configured on this
server yet.") is what `TrainTechniqueAction`'s existing `except (…, MagicError)`
clause surfaces — a clean failure `ActionResult` on telnet, HTTP 400 `{"detail": …}`
on the web endpoint below. No player-facing string carries an em-dash.

- **Action** — `TrainTechniqueAction` (`actions/definitions/technique_training.py`,
  key `train_technique`, REGISTRY, `category="magic"`, `target_type=SELF`). Kwargs:
  `technique_id` (the `Technique` pk — resolved against the learner's own open
  `TechniqueProgress` meter; no meter is a clean failure naming the two front doors
  that create one — accepting a teaching offer, or an Academy TRAIN offer, both
  covered above), `ap_to_invest` (defaults to 1 — no base-session-cost constant
  exists yet on `GiftAcquisitionConfig` or the seam itself; a supplied value ≤ 0 is
  rejected). Resolves a co-present teacher: `progress.teacher_tenure` counts only
  when that tenure's live character shares the learner's room *at session time* —
  never a location hard-block (Decision 3a); a player teacher out of the room silently
  drops to self-study rates for that session. An Academy TRAIN meter is the exception
  (#2741): its NPC trainer is never present, so the meter itself says the learner paid
  for instruction, and `data["self_study"]` is false for it. `resolve_training_check`'s own `WeeklyTrainingCapExceeded`
  / `MagicError` raises map to failure `ActionResult`s; a bare `ValueError` from
  `learn_technique` (reached on meter completion) — raised when the learner already
  holds the `CharacterTechnique`, e.g. a stale meter left open after the technique
  arrived by another route (a staff grant, a `TechniqueGrant` item) — maps to a
  failure the same way rather than escaping as a traceback. On success, `data`
  carries `{technique_id, outcome_name, points_before, points_after,
  total_required, technique_acquired, self_study}`.
- **Telnet** — `CmdTrain` (`commands/training.py`, key `train technique`). `train technique <technique>
  [=<ap>]` resolves the technique by name and dispatches the action; bare `train technique`
  lists the caller's open `TechniqueProgress` meters (name, progress/total,
  teacher-or-dash) with no dispatch — a read path, not an action.
- **Web** — `TechniqueProgressViewSet` (`world/magic/views_technique_progress.py`,
  routed at `/api/magic/technique-progress/`). `list` returns the scoped
  character's own meters via `TechniqueProgressSerializer` (technique id/name,
  `points_accumulated`/`total_required`, teacher name-or-null via
  `RosterTenure.display_name`, `source_label` from
  `TechniqueProgress.get_source_display()`, and a batched-query
  `weekly_remaining` — one `GameWeek` lookup + one config lookup + one query over
  the listed meters' technique ids, never per-row). `POST
  <technique_id>/train/` (`TrainTechniqueRequestSerializer`, body
  `{ap_to_invest?}`) dispatches the action, mapping a failure `ActionResult` to
  HTTP 400 with its message. `<technique_id>` is the `Technique` pk (matching the
  action's own kwarg), not the `TechniqueProgress` row's pk, so a technique with
  no meter surfaces the action's own "you aren't training that" failure as a clean
  400 rather than a router-level 404. Character scoping mirrors
  `MotifStyleViewSet` (#2030): `?character_sheet=<id>` names the
  character (`PlaysCatalogSheet`).
- **Frontend** — `TechniqueProgressPanel` (`frontend/src/magic/components/`),
  mounted in `SpellbookTab` below `MotifStylePanel`, own-view only. One card per
  meter: a progress bar/fraction, a "Taught by `<name>`"/"Self-study" badge, weekly
  remaining (when the server supplies it), an optional AP-to-invest number input,
  and a Train button. The session outcome (or the server's 400 message) renders
  inline per row; the mutation invalidates the meter query so the refetched
  figures reflect the session immediately. See `frontend/src/magic/CLAUDE.md` for
  the query/mutation wire contract.

This closes the same "built but unreachable" gap the acquisition surface above
closed for `spend_xp_on_gift_unlock`/`accept_technique_offer` — `resolve_training_check`
now has exactly one production caller, shared by both client surfaces.

The entrance itself (which pose is the entry pose, the threshold before it, the acclaim
window opened on it) is described in `docs/systems/scenes.md`'s "The entrance" (#3867).

### Entry-Flourish Declaration (entry_flourish.py, models/endorsement.py — #1140)

Poll-able offer created on a successful Entrance social action; the entrant picks one
resonance to broadcast (any resonance since #5308, held or not: a flourish in a new resonance earns it,
and the offer opens even for a character who holds none). Resolves through `create_entry_flourish` (actor self-grant
via the `ResonanceGrant` ledger), scoped to the active scene and idempotent per scene.
The #904 reaction-window framework was evaluated and rejected here — it is peer-only
(`react_to_window` hard-blocks self-reaction); entry flourish (actor self-grant) and
scene-entry endorsement (peer grant) are the two complementary halves of the entrance
moment.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `PendingEntryFlourishOffer` | Poll-able offer awaiting resonance pick; one per character | `character_sheet` FK, `scene` FK (nullable), `created_at`. UniqueConstraint on `character_sheet`. Re-exported from `world/magic/models/__init__.py` |
| `EntryFlourishRecord` | Immutable receipt written by `create_entry_flourish` | `character_sheet` FK, `resonance` FK, `scene` FK (nullable), `granted_amount`, `created_at`. Partial UniqueConstraint `(character_sheet, scene) WHERE scene IS NOT NULL` |

**Services:**
- `maybe_create_entry_flourish_offer(character, scene) -> PendingEntryFlourishOffer | None`
  — called on Entrance action success; skips if already flourished this scene.
- `resolve_entry_flourish_offer(offer_id, *, resonance_id) -> EntryFlourishResult` —
  atomic grant + offer deletion. The resonance need not be held: the grant earns it (#5308).
- `create_entry_flourish(sheet, resonance, *, scene, amount=None) -> EntryFlourishRecord`
  — creates the record and fires `grant_resonance(source=ENTRY_FLOURISH)`; skips
  gracefully on a duplicate `(sheet, scene)`.

**API:**
- `GET /api/magic/entry-flourish/pending/` + `GET .../pending/<id>/` — account-scoped
  read-only inbox.
- `POST /api/magic/entry-flourish/respond/` — body `{offer_id, resonance_id}`.

**Frontend:** `EntryFlourishOfferGate` / `EntryFlourishOfferDialog`
(`frontend/src/magic/components/`), mounted in `SceneDetailPage`; hooks
`usePendingEntryFlourishOffers` / `useRespondToEntryFlourish` in `magic/queries.ts`.

**Config:** `ResonanceGainConfig.entry_flourish_grant` (default 10) — per-flourish amount.

**Exceptions:** `EntryFlourishOfferError`, `EntryFlourishOfferNotFoundError`,
(all in `exceptions.py`; carry `user_message`). `EntryFlourishOfferStaleError` was removed in #5308: no
resonance is stale for a flourish now.

### Ritual Liturgy (models/liturgy.py — #1352)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `RitualLiturgy` | Player-facing authored words for a Ritual | `ritual` (OneToOne → `Ritual`), `opening_call` TextField |

`RitualLiturgy` holds the officiant's ceremonial language for a Ritual row. Each Ritual
has at most one `RitualLiturgy`. Content here is public and non-spoiler; spoiler-private
ceremony text (e.g. Audere Majora vision/manifestation wording) lives on
`AudereMajoraThreshold` and is kept denormalized from this model.

The Ritual of the Durance is seeded with a `RitualLiturgy` whose `opening_call`
carries the induction invocation. See "Ritual of the Durance" section below.

---

### Ritual of the Durance (#1352)

The **Ritual of the Durance** is the in-person, out-of-combat ceremony that marks
each **within-tier** class-level advance (1→2 … 4→5, 6→7 … 9→10, etc.). Narratively,
"the Durance" is a character's entire life arc; this ceremony is *one rite within it*.
Backend surfaces stay Class/Level-named; the narrative vocabulary is surface-only.

**Advancement gate.** The character must meet the authored `ClassLevelUnlock` requirements
for the next level. `LegendRequirement` + `ClassLevelUnlock` accumulate the character's
legend total and gate advancement — legend qualifies; **legend is never spent**, and there
is **no XP spend** for a within-tier advance.

**Tier-crossing refusal.** Steps that would cross a tier boundary (5→6, 10→11, 15→16,
20→21) are blocked by `TierBoundaryRequiresCrossing`. Those crossings are **Audere Majora**
territory only. The two advancement paths share `apply_class_level_advance` and
`AbstractClassLevelAdvancement` (see `docs/systems/progression.md`).

**Session mechanics.** The rite dispatches through the existing multi-participant
`RitualSession` machinery (`participation_rule=INDUCTION`). Flow:
`draft_session` → inductees `accept_session` → `fire_session` calls
`advance_class_level_via_session`. Several inductees may advance in one scene; each
receives its own `ClassLevelAdvancement` receipt, and the session records the **scene**
and the **declaration interaction** (the testament pose).

**Officiant.** Must be a higher-level character (`officiant_sheet.current_level > target_level`)
on the **same Path lineage** as the inductee (same Path, or the officiant evolved from the
inductee's current Path). PC or academy NPC. Validated by `assert_can_officiate`.

**Testament.** The inductee's `participant_kwargs["testament"]` string is their player-composed
oration. The service appends a citation of their qualifying `LegendEntry` deeds (up to 3,
by `base_value`) and posts the combined text as a POSE in the active scene via `_post_testament`,
or in the room itself when no scene runs there (#6264). On the web the invitation to either Durance
rite has an optional Testament box (`ritual_form._ASKED_OF_THE_INVITED`).
The pose is sent live to whoever may read the stored one, after the session commits, both here
and at the registration rite (#5827). The registration rite (`register_durance_via_session`) refuses a character who
is registered already ("Corvin is already registered for the Durance."), and it sends the room
no line of its own: no antiphon text has been written and there is no place to write one.
**No `LegendEntry` is minted** for within-tier advances. No resonance plumbing is added
(a Ritual of the Durance is just a Scene → normal social-scene benefits apply). No boons are stacked on
the inductee.

**Factory.** `RitualOfTheDuranceFactory` (`src/world/magic/factories.py`) seeds the
`Ritual` row (SERVICE / INDUCTION, `min_participants=2`, no upper-bound). The `@post_generation`
hook creates the companion `RitualLiturgy` via `RitualLiturgyFactory`.

**Telnet follow-up (#1700).** `RitualSession` dispatch is REST-only today
(`POST /api/magic/ritual-sessions/draft/`, `accept/`, `fire/`). Telnet drivability — a
`CmdRitual` adapter for the Ritual of the Durance (mirroring the covenant adapters) — is
tracked in **#1700** (under the telnet-E2E umbrella #1328).

**Who is invited (#5403).** The draft takes `invitee_persona_ids` (the web picker's) and
`invitee_ids` (sheet numbers, which name the primary face). An invitation is contact and reaches
a person wherever they are (`known_faces.contact_face`), under the face named. Each face named is
its own row, two faces of one character included (`draft_session(invitee_faces=...)`, unique on
(session, face)); telnet records the face the typed name names (`name_search.face_called`). The
character joins once (unique on (session, character) among accepted rows):
`invitation_to_answer` picks the row for the face worn, else the first waiting, and the other row
stays unanswered like any invitee who never replies.
`RitualSessionParticipant` keeps the face it is about (`persona`, and `face_name` if that face is
removed): the one invited, and for the initiator the one worn at drafting. Every list, the telnet
one included, shows that name whatever is worn since (ADR-5403-E). `initiator_id` and a
participant's `character_sheet_id` are null for a viewer who may not link that face to the
character.
On the web a tab answers only the invitation of the character it plays (`acting_persona`, #5593).

**Origin scene (#2159).** `RitualSession.scene` (nullable FK → `scenes.Scene`, `SET_NULL`)
captures the initiator's active scene at draft time via the canonical `get_active_scene`
resolver — never client-supplied. `RitualSessionFilterSet` exposes a `?scene=` `NumberFilter`
(field `scene_id`) on the sessions list endpoint so a scene can surface its own
PENDING/READY sessions (the web `RitualProposedChip` on `/scenes/:id`, see
`frontend/src/rituals/CLAUDE.md`). Like the other `RitualSessionFilterSet` filters
(`as_invitee`/`as_initiator`/`ritual`/`participation_rule`), `?scene=` doesn't appear in the
generated OpenAPI schema — drf-spectacular can't introspect this viewset's request-dependent
filterset (pre-existing gap).

**In the room.** `RoomRituals` (`frontend/src/rituals/components/`, mounted in the `/game`
`RoomPanel`) has a button for each pending ritual the active character leads or was asked to, with
or without a scene (`?character=`, the reader's own characters only). It opens over the room: the
invited get the answer box, everyone else the session with its Perform button. Where a Durance
trainer teaches it also has "Convene the Durance".

---

### Soulfray (world/magic/services/soulfray.py, #4089, #4122)

**Soulfray is the condition template `SoulfrayConfig.condition` names (#4122).** The
game never matches the template by name, so staff can rename it in admin and nothing
changes. `soulfray_condition_id()` / `get_soulfray_template()` read the field through the
config singleton; accrual (`_handle_soulfray_accumulation`), the non-lethal cap, the safety
checkpoint warning (`get_soulfray_warning`), Audere and Audere Majora eligibility, the
anima ritual's severity paydown, the boss break-bar floor, the Soulfray Stage Builder and
the Required-content probes all go through those helpers or `soulfray_stages()`. With the
field unset every read finds no Soulfray (a stage list is empty, no instance matches) and
the first accrual raises `ConditionTemplate.DoesNotExist`; the Required-content row
`soulfray-condition` flags it. The bootstrap seed (`seed_magic_config`) and the test
factories (`SoulfrayTemplateFactory`, `SoulfrayContentFactory`) create the template under
`world.magic.constants.SOULFRAY_SEED_TEMPLATE_NAME` and set the field; game logic never
reads that constant.

**The ladder summary is the one read every Soulfray surface shares.**
`soulfray_ladder_summary() -> list[SoulfrayStageSummary]` walks every `ConditionStage`
of the Soulfray template in ladder order and resolves each one's EFFECTIVE
consequences - its own pool entries merged with its shared parent's, the same
single-depth merge `actions.services.merge_pool_entries`/`get_effective_consequences`
use for an ordinary consequence pool draw - in two queries total regardless of ladder
size. `SoulfrayStageSummary.can_kill` is true when any of those effective consequences
carries `character_loss` (a stage that only wounds each round kills as any damage does, ADR-6136,
so it warns of death through `wounds_each_round` and sets no non-lethal cap); `consequence_count` and `shared_consequence_ids` (ids the
stage's own pool also draws from its parent) round out what the Soulfray Stage Builder's
ladder, rail and Required-content probes all read from one call. `soulfray_stages()`
(exact `condition__name` match, ladder-ordered) and `is_soulfray_stage(stage)` are the
shared lookups every Soulfray consumer in this module uses, including the `ConditionStage`
admin's "Open in Soulfray Stage Builder" object-tool link (`web/admin/authoring/links.py`)
and the `AudereMajoraThreshold.minimum_warp_stage` picker below.

**The non-lethal cap and the checkpoint's death warning now read inherited lethal rows
(#4089 Task 2).** `nonlethal_ceiling_for(summaries)` is a pure function over an
already-built ladder summary: `(lowest severity_threshold among stages that can kill) -
1`, floored at 0, or `None` when no threshold-bearing stage can kill. It is read both by
`nonlethal_severity_ceiling()` (wraps it over a fresh `soulfray_ladder_summary()` call;
`calculate_soulfray_severity(..., lethal=False)` bounds its result below this ceiling)
and by the Soulfray Stage Builder's Danger rail, so the game and the authoring page agree
on the same number. Before #4089, `nonlethal_severity_ceiling()`'s cap and
`get_soulfray_warning()`'s `has_death_risk` flag (the safety checkpoint's death warning)
each read a stage's own pool entries only; a `character_loss` row a stage's pool inherited
from a shared parent pool was drawn by a lethal cast but never capped for a non-lethal
one, and the checkpoint never warned of it. Both now read `get_effective_consequences`
(`get_soulfray_warning`) or `soulfray_ladder_summary()` (`nonlethal_severity_ceiling`),
which merge in the inherited rows the same way the draw itself does.

**The anima-0 stage (#4740, #4727 decision 7).** `SoulfrayConfig.anima_zero_stage`
(nullable FK to a Soulfray `ConditionStage`, PROTECT; `clean()` requires a stage of
`condition` with a `severity_threshold`, and the admin picker offers Soulfray stages only)
is the stage the dangerous part of the ladder starts at. While she has anima left after a
cast's deduction, `_handle_soulfray_accumulation` keeps the cumulative severity at or below
`anima_zero_ceiling(current) = anima_zero_stage.severity_threshold - 1`, on both the
first-creation and the advance branch, through the same bound the non-lethal cap uses
(`_bounded_advance`); when both caps apply, the lower wins. At anima 0, or with the field
unset, there is no anima cap. `accumulate_soulfray` passes the refreshed `anima.current`;
a direct caller that passes none gets no anima cap. Since #5397 a cast adds severity only
when it takes her below 0 anima, and a cast that does always leaves her at 0, so the cap
cannot bind on a cast's own severity. It still bounds severity that arrives by another
route while she has anima left.

**Soulfray starts below 0 anima (#5397).** `calculate_soulfray_severity(deficit, config, *,
lethal)` returns `ceil(SoulfrayConfig.deficit_scale * deficit)`, and 0 for no deficit: the
size of her pool and what she has left play no part. Until #5397 severity also ramped with
depletion once her anima fell below `soulfray_threshold_ratio` (0.30 in production) of her
pool, which gave a new character at 10 of 100 anima Soulfray on a cast that cost nothing.
Both `soulfray_threshold_ratio` and `severity_scale` were removed (migration 0512; the two
production numbers were discarded on purpose, the maintainer's ruling of 2026-12-02). A
non-lethal cast clamps her pool at 0 and draws no life force, but the anima she lacked
still counts: `deduct_anima` returns that shortfall for `lethal=False` too (`use_technique`
passes it the cast's cost before the clamp, `AnimaCostResult.requested_cost`), and
`calculate_soulfray_severity(lethal=False)` bounds the severity below the first death-risk
stage.

**The warning names the stage a shortfall would reach (#5397) [BUILT & WIRED].**
`get_soulfray_warning(character, requested_cost=, anima=, lethal=)` projects the severity
the cast would add (the shortfall `requested_cost - current - glut`, through the same
severity and non-lethal bounds as the charge, on top of the severity she carries) and
returns the stage that total reaches, with `SoulfrayWarning.anima_shortfall` and
`shortfall_line`. `CastPreview.soulfray_warning` carries it on the scene cast card and the
combat descriptor; the combat gate, the scene pre-flight, telnet and the gift conjuring read
the same function (`soulfray_warning_for_cast` prices a technique first). The web scene card
adds an accept checkbox the Cast button waits on; the combat card reuses `SoulfrayAcceptGate`.
Not yet covered: the blink movement list, round context, waiting strikes, the dodge check-in
and prayer still read only the stage she is in.

**A surplus of the Abyss changes the draw (#5347, ADR-5347-A) [BUILT & WIRED].** When a cast burns Abyss past
its safe amount, `use_technique` rolls one containment roll (`roll_containment`: the Soulfray resilience check,
plus her skill in the Abyss's affinity, with `control - intensity` as a modifier) and builds a `SurplusDraw`
that `accumulate_soulfray` passes down to `_fire_stage_consequence_pool`. With a surplus the stage draw uses that
roll instead of the one it builds from the stage's penalty and the technique's outcome modifiers
(`_stage_resilience_check`), and its infection rows (`INFECT_FROM_SURPLUS`, authored on the stage's pool) can land
and spread the surplus; without a surplus those rows are dropped from the pool before selection
(`without_infection_rows`), so a draw with nothing to spread never offers them. The mishap draw reads the same
roll. `surplus_context` hands the infection handler the surplus, the resonance whose burn reached the most Abyss
and the threads the cast pulled through `ResolutionContext`. Full flow: "The safe amount, the surplus and the
containment roll" under "Burning Resonance as a Strain Option".

**Authoring path.** A Soulfray stage's own fields, its on-entry conditions, its
resilience-check penalty, its consequence pool (own rows and an optional one-level-deep
shared parent) and each own row's effects are authored on the **Soulfray Stage Builder**
(`web/admin/soulfray_builder/`), the single page that replaces hand-editing the stage's
admin change form plus its pool's and consequences' separate pages. A row the stage
inherits from its shared parent is drop/reweight only there (spec story 7, ruling RF-1):
its wording, Can kill, Spin the wheel and effects belong to the parent pool, so the page
shows them read-only and the save writes only the stage's child entry for it. Two Required-content
rows ("Soulfray stage consequence pools", "Some Soulfray stage can kill") flag a stage
with nothing to draw or a ladder with no lethal stage, linking straight into the builder.
Full detail: `src/web/admin/CLAUDE.md`'s "Soulfray Stage Builder" section.

**A Soulfray stage draw goes to the one wheel (#4089 Task 7, rewritten by #5373).** Stage-consequence
resolution produces a `SoulfrayReveal` (`title`, `check_result`, `rows`, `selected`, `hidden_ids`):
`rows` is the stage pool's rows, `selected` is the row the draw selected, and `check_result` is the
resilience roll carrying its resolved success level. `_soulfray_reveal` builds it whenever the draw
selected a saved row. `deliver_soulfray_reveal` hands it to `deliver_wheel` (`world/checks/theater.py`),
which builds the two-level wheel from the roll's chart and the stage pool's rows. The one rule
`should_spin` decides whether it spins (a row can kill, a row at the landed outcome is ticked
`theater`, or a social action by someone not in a fight); see "One check display" in
[checks.md](checks.md). `accumulate_soulfray(..., defer_reveal=False)` delivers it on commit to the
caster alone, since the cast has no Interaction. The scene-action path
(`world.scenes.action_services`) calls `use_technique(..., defer_soulfray_reveal=True)` and delivers
the held reveal itself through `_schedule_check_outcome_theater`'s `soulfray_reveal` argument, after
the action's own wheel, to everyone who can see the action's Interaction. Telnet receives no wheel:
it has no `roulette_result` output. See `world/checks/CLAUDE.md` and ADR-4089-B.

---

### Audere & Audere Majora (models/audere.py, audere_majora.py)

**Found by designation (#4739) [BUILT & WIRED].** The Audere and Audere Majora conditions are
`AudereThreshold.audere_condition` / `audere_majora_condition`, read through
`audere_condition_id()` / `audere_majora_condition_id()`; eligibility, `offer_audere`,
`end_audere`, `cross_threshold`, `end_audere_majora`, the mid-crossing check, the check-level
bonus, `_character_is_in_audere`, `active_ceremony` and encounter cleanup all compare ids,
never names. Unset: no offer, nothing applied (the dashboard lists it). The combat participant
payload carries `audere_state` (`audere` | `audere_majora` | null) for the web Audere strip.
Berserk likewise is `FuryConfig.berserk_condition` (`get_berserk_template()`,
`berserk_condition_id()`), read by fury, moon-sensitivity, the rampage compulsion's
`is_berserk` and the combat status line (the fury declaration serializer no longer reads it,
#4738).

**The fight must have peaked too (ADR-6136).** `_evaluate_audere_gates` and
`_evaluate_majora_gates` both ask `fight_has_peaked(character, threshold)`: the fight's own
intensity against `AudereThreshold.minimum_fight_intensity`. See
`docs/architecture/runtime-modifiers-audere.md`. `gm_apply_condition` refuses both designated
conditions.

**High control opens Audere earlier (#4740, #4727 decision 6).**
`AudereThreshold.control_per_stage_earlier` (PositiveSmallIntegerField, default 0 = off):
each full step of runtime control steps the Soulfray stage the plain Audere offer needs back
one stage along the actual Soulfray ladder (stage orders need not be contiguous: on a
10/20/30 ladder one step from 30 is 20), never below the first Soulfray stage.
`required_stage_order(threshold, runtime_control)` (`world/magic/audere.py`) computes it;
negative control lowers nothing, and the ladder is read (one query) only when control
lowers the requirement. `stages_lowered_by_control(threshold, runtime_control)` counts the
stages taken off; `PendingAudereOfferSerializer.stages_lowered_by_control` exposes it from
the offer's `fired_control`, the web offer dialog renders "Your control lets you break
through one Soulfray stage earlier than usual." (or "N Soulfray stages") when it is above
0, and the telnet `accept` listing appends the same line (`control_lowered_line`). `_evaluate_audere_gates`,
`check_audere_eligibility(character, runtime_intensity, runtime_control=0)` and
`maybe_create_audere_offer(character, runtime_intensity, *, runtime_control=0, sheet=None)`
take the control; the cast hook in `use_technique` passes `stats.control` (the control as
cast, after any control surrendered to Fury). `PendingAudereOffer.fired_control` stores it so
`resolve_audere_offer`'s stale re-check asks for the same stage the cast did. Audere Majora's
own `minimum_warp_stage` gate is unchanged (by default it also requires an active Audere).

**Intensity tiers never lower control (#4740, #4727 decisions 5 and 13).**
`IntensityTier.control_modifier` has `MinValueValidator(0)` (the admin refuses a negative
value), the bootstrap seed sets Moderate and Major to 0, and the Required content row
`intensity-tiers-never-lower-control` lists any tier still below 0 (rows authored before the
rule are not migrated; staff fix them).

**Audere check level bonus (#4147).** `AudereThreshold.check_level_bonus` and
`AudereMajoraThreshold.check_level_bonus` (PositiveSmallIntegerField, default 0) are the
extra effective levels every check the character makes counts while in Audere or Audere
Majora (each level is 5 points, ADR-0166). `audere_check_level_bonus(character)`
(`world/magic/audere.py`) reads it: Audere Majora's own bonus replaces Audere's while the
Majora condition holds, using the threshold with the highest `boundary_level` at or below
the character's path level; with Majora held but no threshold at or below that level, it
falls back to Audere's bonus; zero when neither condition is held. `perform_check`
(`world/checks/services.py`) adds it to the resolved path level only when no
`level_override` is given; an override is used as given. Spectacle's level comparison adds
the same bonus to the caster's level.

**An ultimate never fails (#4147).** `floor_ultimate_check(result, technique)`
(`world/magic/services/ultimates.py`) raises a failed outcome to the lowest
`CheckOutcome` with `success_level >= 1`; points are left as rolled, and a result already
at success or better, or a technique that is not an ultimate, passes through unchanged. It
is applied in the combat technique path and the standoff display cast, so effects gated on
success (manifestation among them) always fire. An ultimate also
skips the control mishap in `_complete_technique_cast`, which covers every cast path. The
scene-cast path (`world/scenes/cast_services.py`) does not floor the roll, because
`start_action_resolution` has no roll hook and Audere arises only in combat in practice.

**Audere entry and a Crossing shake witnesses (#4147).** `shake_witnesses(character, kind,
display_name=...)` (`world/magic/audere.py`) finds the character's encounter through its
COMBAT engagement and, on `transaction.on_commit(robust=True)`, applies and delivers a
spectacle (`world/combat/spectacle.py`). It is a no-op with no sheet or no combat
engagement. `offer_audere` calls it with `AUDERE_ENTRY` after an accepted offer;
`cross_threshold` calls it with `CROSSING` after the crossing's own broadcast. Deferring to
commit means a rolled-back acceptance posts nothing, and `robust=True` means a failure in
the rider is logged without undoing what already committed.

**Surge broadcast on accept (#3451).** `AudereThreshold.surge_manifestation_text`
(TextField, blank default) is broadcast as a system EMIT to the active scene when a
character accepts a plain Audere surge — `_broadcast_surge` in `world/magic/audere.py`,
fired from `offer_audere`'s accepted path after the bonus transaction commits. `{name}`
substitutes the name of the persona worn (#5403). Blank text keeps the accept
room-silent, so the line is staff-authored content, never code-authored prose. The
scene-EMIT mechanics live in the shared `broadcast_scene_emit`
(`world/scenes/interaction_services.py`), which the Audere Majora
`_broadcast_manifestation` also delegates to — one dispatch shape for both beats.

**Audere alternate self (#4731, slice 2 of #4672).** An alternate self is a bond source in
the Audere ultimate reveal (#4098's deferred past-life source; see "Ultimates" below). Staff
attach ultimates to it with `AlternateSelf.ultimate_techniques` (M2M, ultimates only), and
every alternate self of hers that carries one shows up as a reveal group, worn or not;
a character may offer several. There is no flag: the player picks. When she chooses one of
that group's cards, `choose_ultimate` readies the ultimate as for any card and registers
`assume_alternate_self_for_audere(sheet, alt)` (`world/forms/services/__init__.py`) with
`transaction.on_commit(..., robust=True)`, so the self comes out only once the choice is
durable and nothing it does can undo the choice, the readied ultimate or Audere. The callback
assumes the self through `trigger_transformation(cause="audere")` in its own atomic block,
marks `ActiveAlternateSelf.assumed_at_audere=True`, and tells her "You assume <name>." (the
name is `AlternateSelf.shown_name`: display name, else persona name, else "an alternate
self"). The self she already wears is left as it is and unmarked, since she put it on
herself. A different worn self is reverted first in its own savepoint; when that revert is
refused because she is not in control, she is told "You cannot leave <worn> while not in
control of yourself, so <chosen> does not come out." and keeps the worn self, the ultimate
still readied. A self that cannot be assumed (a form or persona she does not own:
`AlternateSelfActiveError` / `FormOwnershipError` / `ActivePersonaError`) logs a warning and
rolls back the half-built assumption.

`AlternateSelf.revert_kind` says how it ends. `AUTOMATIC`: `revert_audere_alternate_self(sheet)`
reverts a worn self marked `assumed_at_audere` when Audere ends (`end_audere`), and
`revert_audere_alternate_selves(sheet_ids)` does the same for every participant at
`cleanup_completed_encounter` in one query, so the self also drops at the fight's end when
the Audere condition already ran out on a round duration, and after a self taken on at an
Audere Majora Crossing. A self she put on herself (`assumed_at_audere` False; every
assumption and revert resets it) is never reverted by Audere. The revert runs in its own
savepoint and never raises into encounter cleanup: a revert blocked by `in_control` is
logged at info and the self stays until she reverts it once in control; the forms refusals
are logged as warnings. `TALKED_DOWN`: the self also takes `emergence_condition` (a
behavior-altering `ConditionTemplate`, required by a DB check constraint and `clean()`),
stays after Audere ends, and `form revert` is refused until the condition is cleared by
`breakfree`, a rally or a calm-down. If the condition does not land (immunity, stacking), a
warning is logged, because nothing then stops her reverting at will. `clean()` and the DB
check reject an emergence condition on an `AUTOMATIC` self (it would block its own revert).

**Acting aura (#4731).** `acting_aura(sheet)` (`world/magic/services/acting_aura.py`)
returns an `ActingAura` (`percent_for(affinity)`, `dominant_affinity`, `is_alternate_self`):
100% of the active alternate self's resonance affinity when it has one, else the sheet's
`CharacterAura`. Readers that follow it (what she acts with):

- the technique cast aura-alignment term (`_aura_alignment`, `services/power_terms.py`). A worn
  self keeps this reading; otherwise (#5123, ruling 26) the cast works in the gift's affinities plus
  those of the resonances paying its pulled threads (so pulling never lowers it) on the TRUE
  aura, and the bonus is the largest over them: the full `affinity_alignment_bonus` for an affinity
  with a settled share above zero, else its current percent, so a mixed character never gets less
  than a pure one;
- the place-of-power alignment boon on arrival (`refresh_resonance_alignment` via
  `evaluate_resonance_environment` with no technique);
- the place reaction during a cast (`use_technique` evaluates
  `evaluate_resonance_environment` with the technique; `resonance_environment_for_cast`
  and the power ledger consume that result);
- defilement, which reads the same `evaluate_resonance_environment` result;
- the covenant `ATTACKER_AFFINITY` situation (`_attacker_aura`,
  `world/covenants/perks/evaluators.py`).

Working affinities follow the alternate self too. `working_affinities(sheet, resonances)`
(same module) returns the worn self's resonance affinity in place of the gift's
resonances, as variant resolution does (`_effective_variant_resonance`), so her own
techniques work in the affinity she acts with: a Celestial-gift technique cast in an
Abyssal self gets the full alignment term. The alignment term and the cast-time resonance
of place (`_working_affinity_cast_time`, `_working_affinities_for_raw`) read it. The resonances
handed to `working_affinities` are the cast's (`cast_working_resonances`, #5231: the one resonance
the cast is worked in), and the resonance-standing term reads the same one. Readers that keep the TRUE aura (who she is): the Fall threshold
(`perform_fall`), the Soul Tether affinity gate, the sheet's aura display and serializer,
and the `magical_profile` gate in `refresh_resonance_alignment`. An alternate self with no
resonance changes nothing.

**Unsettled and Resonance Conflict (#4732, #5123; the drift of slice 3 of #4672 is replaced).**
A character is *unsettled* when an affinity other than their main one has grown past who they
are; being unsettled makes casting call for a focus check, and a failed check puts the authored
Resonance Conflict condition on them for the template's duration (authored as the scene). All
of it lives in `world/magic/services/drift.py` and the `DriftConfig` singleton
(`models/drift.py`, `get_drift_config()`); no number is in code.

- `DriftConfig` fields for the reading: `unsettled_tolerance_percent` (5: the general range
  before Unsettled, the points an affinity may stand over its settled share), `unsettled_step_percent`
  (5: points past that per severity step; `mire_allowance_percent` was removed in #5177),
  `own_side_tolerance_percent` (15, #5231: the own-side range, below), plus `focus_base_difficulty_level`,
  `focus_difficulty_per_step_tenths`, and two designations by FK, `focus_check_type` and
  `conflict_condition`, both set by the default-rows button where blank (#5660). Either designation unset means the check does not run; the Required
  content dashboard probes list both, require the conflict condition's category to be
  `self_shakeable` and its `break_free_mode` not to be NONE (the field's default; breakfree,
  rally and the tick skip a NONE condition), and require the condition to carry at least one
  `ConditionCheckModifier` (else a failed roll costs nothing).
- `CharacterAuraShare.settled_percent` is who the character is, per affinity; the main affinity
  is the largest settled share (a tie goes to Primal, then the lowest affinity id, in `_main_affinity` and in `CharacterAura.dominant_affinity` alike, #5231). The Mire is not part of this reading
  (#5177): `CharacterResonance.mire_lifetime` and its conversion bookkeeping were removed, because
  the Mire is the corruption a Sineater carries (see "Soul Tether, Sineating and the Mire"), not a
  share of the aura. A Sineater who succumbs grows the Sinner's resonance in their own aura
  (`GainSource.SUCCUMBED`), which can make them unsettled like any resonance.
- `drift_for(sheet) -> DriftReading` (`steps_past`, `main_affinity`, `leading_excess_resonance`,
  `excess_percent`, `shares`, `settled_shares`, `excess_points`) reads the TRUE aura
  (not `acting_aura`: a worn alternate self does not change who they are). An affinity's share
  is its lifetime resonance as a percent of all the character's lifetime resonance. For each
  affinity read (below), excess is `max(0, share - settled - range)`;
  `steps_past` is the total excess over the step, rounded up. `_unsettled_numbers(main, cfg)` returns the
  main affinity's own `Affinity.unsettled_tolerance_percent` and
  `unsettled_step_percent` when set, else the `DriftConfig` ones (#4751), so Celestial can be very
  strict while Primal and Abyssal keep the general value; the step is always the main affinity's.
  Which affinities are read, and at which range, is decided by side (#5231, `_range_for`):

  | Main affinity | Affinities read | Range used |
  |---|---|---|
  | Celestial | Primal and Abyssal | Celestial's range |
  | Abyssal | Celestial only; Primal is skipped | Abyssal's range |
  | Primal, leaning to one side | The opposite side | The range of the affinity she leans to |
  | Primal, leaning to one side | Her own side | `DriftConfig.own_side_tolerance_percent` |
  | Primal, with no lean | Celestial and Abyssal | Primal's range |

  The lean (`_lean_of`) is whichever of Celestial and Abyssal has the larger settled share; equal
  shares, both at zero included, mean no lean. Any other main affinity (a test affinity) reads every other
  affinity at its own range. A character with no aura, or none of it settled, reads zero.
- `check_resonance_focus(character, technique) -> FocusOutcome | None`
  runs once per cast, inside `_complete_technique_cast` in `use_technique`
  (`services/techniques.py`), after anima is deducted and before `resolve_fn` runs. That one
  seam means every cast path rolls it: scene, combat, clash, battles, standoffs and
  technique-enhanced social actions. A pull is part of its cast with no separate roll and adds
  no steps: only being unsettled calls for the check (ruling 25).
  Whether the penalty lands on the same roll depends on where each path gathers modifiers:
  scene casts, combat casts, clash contributions and standoffs gather them inside
  `resolve_fn`, so the conflict counts on the roll that triggered it. Scene casts gather them
  after anima, the pull charge and the `TECHNIQUE_PRE_CAST` triggers, so a condition a
  PRE_CAST trigger applies also counts on that roll. Since #3771 technique-enhanced social actions
  also collect their modifiers when the cast resolves, so the conflict counts on that roll too.
  Battles roll focus, and since #3771 the battle roll (`world/battles/resolution.py`
  `BattleTechniqueResolver`) reads the caster's condition check modifiers. The joust rolls no focus. The condition's own authored `ConditionCheckModifier` reaches the
  roll under its own label through `condition_contributions`. Difficulty is
  `focus_base_difficulty_level + steps * focus_difficulty_per_step_tenths`; the roll is `focus_check_type` with
  `MagicActivity.KEEPING_FOCUS` skill terms. Before the roll she is told "Your X has grown strong
  enough to make you unsettled", X being the resonance contributing most to the excess; a
  failure also tells her the condition took hold. A success level of 1 or more changes nothing.
  Below that, severity is `steps + (1 - success_level)` (a worse roll never costs less);
  already holding the condition, its severity advances by one instead.
  The sentences she is told are built once, on `FocusOutcome.lines` (`types/drift.py`): telnet prints them as the check happens, and the web cast result carries them as `technique_result.focus_lines`, which the cast card shows (#5123).
- Shaking it off: `ConditionCategory.self_shakeable` (default False) is separate from
  `alters_behavior`, which drives `in_control`, consent and form revert and is never set for
  Resonance Conflict. `breakable_condition_filter()` (`world/conditions/services.py`) is
  `alters_behavior OR self_shakeable`; `breakfree`, `rally` and the break-free tick use it,
  `reveal` stays on `alters_behavior`. She types `breakfree`, an ally's `rally` helps.
- Stirring it up is authored content, not code: a social action whose consequence pool has an
  `APPLY_CONDITION` effect for the conflict condition on its target raises a holder's hold to
  the stir's authored severity through the ordinary `apply_condition` path; the higher
  severity wins (stacking templates also take the maximum, `_handle_stacking`), so a stir
  never lowers a hold and never adds to it.

**`RenownAwardConfig`** (`world/societies/renown_config.py` — relocated from
`world/magic/models/renown_config.py` in #1621 so any app can inherit it without a
magic import cycle) — abstract base (SharedMemoryModel) shared by
`DramaticMomentType`, `AudereMajoraThreshold`, and societies' propaganda models.
Carries `magnitude`, `risk`, `reach` (nullable override), and `archetypes` M2M to
`societies.PhilosophicalArchetype`. Provides `as_renown_award_kwargs() -> dict`.
When `risk == NONE`, `fire_renown_award` creates no `LegendEntry` — the invariant
that gates deed creation.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `AudereMajoraThreshold` | One row per boundary level (5/10/15/20). Inherits `RenownAwardConfig`. | `boundary_level`, `target_stage`, `minimum_intensity_tier` FK, `minimum_warp_stage` FK, `requires_active_audere`, `deed_title` (public — non-spoiler), `vision_text`/`manifestation_text` (spoiler-private — DB-only) |
| `PendingAudereMajoraOffer` | Poll-able Crossing offer, one per character | `character_sheet` FK, `threshold` FK |
| `AudereMajoraCrossing` | Irreversible receipt of a completed crossing (inherits `AbstractClassLevelAdvancement`) | `character_sheet` FK, `threshold` FK, `chosen_path` FK, `scene` FK, `declaration_interaction` FK, `level_before`, `level_after`, `legend_entry` OneToOneField → `societies.LegendEntry` (related_name `audere_majora_crossing`; null when no deed was minted) |

**The warp-stage picker only offers Soulfray stages (#4089).** The Crossing gate
compares the caster's current Soulfray stage order against `minimum_warp_stage`
(`audere_majora.py:359`), so a non-Soulfray `ConditionStage` there is always a
content error. `AudereMajoraThresholdAdmin.formfield_for_foreignkey` narrows the
field's queryset to `soulfray_stages()`, `AudereMajoraThresholdForm.clean_minimum_warp_stage`
refuses a non-Soulfray pick server-side, and `ConditionStageAdmin.get_search_results`
narrows the field's own autocomplete the same way via the generic
`web.admin.autocomplete.source_field_queryset` helper - a small seam any admin's
`get_search_results` can call to honour a remote admin's own
`formfield_for_foreignkey` narrowing without that remote app importing this one.

**Deed minting.** `cross_threshold` calls `_mint_crossing_deed(crossing)` after writing
the receipt. This resolves the face worn at the crossing (#5403), calls `fire_renown_award`
(full renown event), records every persona present in the scene as `WITNESSED` via
`grant_deed_knowledge` + `scene_witness_personas`, and stores the resulting
`LegendEntry` on `crossing.legend_entry`. Deed title uses `threshold.deed_title` when
authored, falling back to a generic public-fact composition; ceremony text is never used.
No deed is created when `threshold.risk == NONE` or when the sheet has no primary
persona (`legend_entry` stays null).

**Eligibility gate 8 (#1859):** `_evaluate_majora_gates` additionally checks the
`ClassLevelUnlock` authored for `(character's class, boundary_level + 1)`, via
`check_requirements_for_unlock` — the same hardcoded requirement-type list Ritual
of the Durance uses (`TraitRequirement`, `ItemRequirement`, etc.). No authored
unlock for that level means no gate (fail-open). Because the check is live and
non-cached, satisfying the last requirement mid-scene (e.g. acquiring a touchstone)
makes the very next eligibility poll pass — no separate re-sync step.

**Social safety bonus is staff-tunable (#4098 owner ruling).** `_get_social_safety_bonus()`
(`world/magic/services/techniques.py`) reads `SoulfrayConfig.social_safety_bonus`
(`PositiveIntegerField`, default 10) — the control bonus `get_runtime_technique_stats`
adds for a caster with no active `CharacterEngagement` row (i.e. not currently in
combat). It adds to the control level, so through `calculate_effective_anima_cost`
(`effective_cost = ceil(base_cost x AnimaCostMultiplier(intensity level - control level))`, #5424)
raising this knob lowers the anima cost of social/out-of-combat casting; high enough, the multiplier is
0 and the cast is free. Falls back to the
field's own default (10) when no `SoulfrayConfig` row exists yet, matching
`apply_anima_ritual_outcome`'s handling of the same singleton in `anima.py`; the
"soulfray-config" TUNING row on the required-content dashboard already reports that
gap, so `_get_social_safety_bonus()` adds no separate guard of its own.

### Ultimates (#4098) [BUILT & WIRED]

Audere and Audere Majora are where a character's magic reaches powers no other path
reaches. See `docs/adr/adr-4098-ultimates-are-flagged-techniques-revealed-at-audere.md`
for the full design and rejected alternatives.

**An ultimate is a flagged `Technique`, never a separate catalog.**
`Technique.is_ultimate` (bool, indexed) marks it; `Technique.clean()` refuses to flip
the flag on a technique already sitting in a starter/tradition/item/alt-self pool or
known by a character. Keeping an *already*-ultimate technique out of those ordinary
pools in the first place is a separate, admin-side guard: every pool M2M
(`PathGiftGrant.starter_techniques`, `TraditionGiftGrant.starter_techniques`,
`TechniqueGrant.technique`, `AlternateSelfGrant.techniques`) carries
`limit_choices_to={"is_ultimate": False}`, which narrows the admin picker's options but
is not itself a `clean()`-time validation a programmatic `.add()` would hit. A
character's discovery of one is a `KnownUltimate` row
(`world/magic/models/ultimates.py`) - FKs `character` (CASCADE), `technique`
(PROTECT), nullable `crossing` (SET_NULL - which Crossing discovered it, null for a
plain Audere), `discovered_at`, `readied` (bool). Two constraints: one row per
`(character, technique)`, and at most one `readied=True` row per character - the
single pick of the character's current Audere. Deliberately not a
`CharacterTechnique`: that row means "castable now" and every ordinary cast surface
reads it, so keeping ultimates off it excludes them from everyday casting by
construction rather than by a filter someone could forget.

**Where an ultimate attaches:**

| Source | Field | Scope |
|--------|-------|-------|
| Owned (Path x major Gift) | `PathGiftGrant.ultimate_techniques` (M2M, mirrors `starter_techniques`) | major gifts only |
| Bond: patron | `WorshippedBeing.ultimate_techniques` (M2M) | devotees of that being |
| Bond: companion | `CompanionArchetype.ultimate_techniques` (M2M) | that archetype's bonded companions |
| Bond: alternate self (#4731) | `AlternateSelf.ultimate_techniques` (M2M, `limit_choices_to={"is_ultimate": True}`) | the character who has that alternate self |
| Gift (#4118) | `Gift.ultimate_techniques` (M2M, `limit_choices_to={"is_ultimate": True}`) | MINOR gifts only; any character holding the gift, Path-agnostic |

A minor gift's ultimates [BUILT & WIRED] are the fourth source (`UltimateSource.GIFT`,
`_gift_pools` in `world/magic/services/ultimates.py`): any `CharacterGift` row on a MINOR
gift contributes that gift's `ultimate_techniques` as one reveal group (card kind and
category rules unchanged; the telnet listing tags it `gift: <name>`). `_pools` drops a
technique already in an earlier pool, so one reachable through both a patron pool and a
gift pool shows only in the earlier (patron) group. The membership rules live in the admin
form (`GiftAdminForm` in `world/magic/admin.py`): only a MINOR gift may carry ultimates, and
every one must belong to that gift (`technique.gift`). An M2M cannot be validated in a
model `clean()` before the row has relations, so `Gift.clean()` covers the other direction
only: it rejects flipping a gift that already has ultimates to MAJOR. A major gift's
ultimates stay on its Path Gift Grants. No required-content probe flags a minor gift with
no ultimate: that is allowed.

Court pacts give enhancements only (decision 8), never ultimates of their own. Past-life
bond ultimates [BUILT & WIRED] (#4731) live on the past life's alternate self:
`UltimateSource.ALTERNATE_SELF`, `_alternate_self_pools`, one group per alternate self with
ultimates (between the companion and gift pools), labelled `bond: <name>` on telnet and by
`alternate_self_name` on the web. Choosing one of its cards also puts her in that self; see
"Audere alternate self" above. The pools are the same at an Audere Majora Crossing as at a
plain Audere, as for patron and companion bonds.

**Every ordinary acquisition surface excludes `is_ultimate=True`.** CG catalog pick
lists, covenant role auto-grants, the Sphinx's shopping list, the ORGANIZATION thread
weave (`Gift.inherited_techniques`), alternate-self ability suites, item
`TechniqueGrant`s, GM award, and ritual SERVICE dispatch all filter or refuse it; the
shared guard is `enforce_not_ultimate(technique)`
(`world/magic/services/gift_acquisition.py`), raising `UltimateNotLearnable`
(`exceptions.py`), called from both `learn_technique` and `charge_and_learn` ahead of
GM-fiat too.

**The reveal is computed state, not an offer table.** `ultimate_reveal_for(sheet)
-> UltimateReveal | None` (`world/magic/services/ultimates.py`) derives the
reveal fresh on every read: owned pools (current Path x major Gift, for a plain Audere;
the new Path x major Gift, for Audere Majora), owned-known pools (any technique the
character already knows via `KnownUltimate` whose grant is for a Gift still held as
MAJOR, regardless of which Path is current - so an owned known ultimate survives a
Crossing), bond pools (active patron devotion, active companion bond only - a
released bond's ultimates simply fall out of the pool, no extra check needed - and each of
her alternate selves with ultimates, #4731), and gift
pools (held MINOR gifts, #4118).
Candidates are filtered through #4097's `exclude_unmet_technique_requirements`
(promoted from the Sphinx's own prerequisite filter, now shared). Each pool is grouped
by category (`Technique.archetype_alignment` - Sword, Shield, Crown; display labels
come from `AudereThreshold.label_for_category`, never the raw enum word) into one of
three card kinds:

| Card kind | Shown | Never shown |
|-----------|-------|-------------|
| KNOWN | name, description | - |
| CATEGORY (undiscovered) | the category's authored label only | name, description, the technique's pk |
| UPGRADE | name, `upgrade_of_name` (the earlier ultimate it supersedes, #4097 prerequisite) | - |

An undiscovered candidate's identity never reaches the wire - the leak-analysis row in
the spec is enforced structurally by the card shape, not by a serializer omission that
could regress.

**Choosing readies; it does not cast.** `choose_ultimate(sheet, choice_key)`
(`@transaction.atomic`, `select_for_update`) re-resolves the reveal under the lock to
close a double-submit race (mapping a stale read to `UltimateRevealClosed`), then
`get_or_create`s the `KnownUltimate` row and sets `readied=True`. There is no explicit
clear-then-set: `ultimate_reveal_for`'s own `_has_readied` gate already returns `None`
(raising `UltimateRevealClosed`) whenever a readied row already exists, so this call
site is never reached with one in place, and the `one_readied_ultimate_per_character`
DB constraint is the backstop against a race that slips past that gate, not the
mechanism that clears a prior pick. This is the character's one pick
for the current Audere; it does not cast anything. `readied_ultimate` /
`clear_readied_ultimate` / `castable_technique_named` round out the read/clear/resolve
surface; `has_reveal_cards` answers "would accepting Audere show this character
anything" for the offer's framing line.

**Lifecycle wiring.** `offer_audere`'s accepted path, `end_audere`, `cross_threshold`,
and `end_audere_majora` (`world/magic/audere.py`, `audere_majora.py`) each clear any
readied pick - on accept (a stale pick from an abnormal end must not hide the next
reveal), on Audere/Majora ending, and on crossing (reopens the reveal for the new
Path's ultimates).

**Castable only in combat encounters.** `PlayerAction.is_ultimate` (actions/types.py)
and the corresponding serializer field mark a readied ultimate as a selectable combat
action; `_combat_actions` (`actions/player_interface.py`) appends it to the character's
`CharacterTechnique`-derived list only while building combat actions. Telnet's
`CmdDeclareTechnique._resolve_technique`/`_resolve_technique_id`
(`commands/combat.py`) resolve a readied ultimate by name only while the caller has an
active DECLARING round (`_combat_participant_or_none() is not None`) - never through
`CmdClashCommit`'s shared `_find_technique_id` mixin method, so an ultimate cannot be
played into a clash contribution or cast outside a combat round through the ordinary
cast command. An ultimate always resolves through the ordinary `use_technique` cast
pipeline once declared - no separate resolution path. A standoff's casting approaches also
offer the readied ultimate (see [standoffs.md](standoffs.md)).

**Audere Majora round block narrowed to the undecided offer (#4098).**
`any_character_mid_audere_majora_crossing` (`world/magic/audere_majora.py`) used to
treat the whole Audere Majora condition lifetime (lasting until the encounter
completes) as blocking round resolution; it now checks only
`PendingAudereMajoraOffer` existence. The original guard protected the narratively
climactic, undecided moment of the offer from being overtaken by combat resolving
around the character before they chose to cross; left unscoped it also froze every
later round for the rest of the encounter, so a crosser could never act on the new
Path's ultimate. `is_mid_audere_majora_crossing` (single-character, disconnect-pause
use) is unchanged and still covers both windows.

**Required-content sentinels (`web/admin/tuning/required_content.py`):** a Path x
major Gift grant with zero rows in `ultimate_techniques` is flagged - an unfinished
Path (spec decision 15); the runtime fallback is minimal (Audere still gives its
surge, with no reveal). A second probe flags any `AudereThreshold` copy field
(`reveal_framing_text`, `deferred_death_text`, the three category labels) still
carrying its seeded PLACEHOLDER text.

**REST (`world/magic/views.py`, `serializers.py`):** `GET
/api/magic/audere/ultimates/` and `POST
/api/magic/audere/ultimates/choose/`, both for the acting character (`acting_sheet`; no
acting character is a 403).
`PendingAudereOfferSerializer.reveal_framing_text` surfaces the authored framing line,
blank unless `has_reveal_cards` is true. The character sheet's magic section gains a
plain `ultimates: KnownUltimateEntry[]` list (name, description, authored category
label - same visibility as the rest of the sheet's magic payload).

**Frontend:** `UltimateRevealDialog` / `UltimateRevealGate`
(`frontend/src/magic/components/`) - the gate mounts whenever a ceremony (Audere or
Audere Majora) is active, shows the reveal, and renders a persistent "Ultimate ready"
strip once a pick is readied; `AudereOfferDialog` gained the framing line;
`ActionDeclarationCard` marks a readied ultimate in the action list;
`SpellbookTab` lists known ultimates on the magic sheet.

**Telnet (`world/magic/offer_handlers.py`):** `UltimateRevealHandler` (keyword
`"ultimate"`) plus `format_ultimate_reveal`; the existing surge/crossing accept
handlers append the reveal listing after their success message. `accept ultimate <n>`
maps the ordinal onto the same stable card order the web reveal uses. Every reveal
listing snapshots its shown `choice_key`s onto `caller.ndb.ultimate_reveal_choice_keys`
- `accept ultimate <n>` is refused and the list reprinted, never resolved blind, if the
pool has changed since that snapshot (e.g. a stale listing after the character leveled
mid-read). Undiscovered cards show the authored label only, never the raw
Sword/Shield/Crown word.

**Soulfray death is a roll (#5424).** A selected `character_loss` row no longer kills
outright: it rolls the one death check (`world.vitals.services.roll_death_check`) at the
row's `Consequence.death_check_difficulty_level` (blank: the vitals base), and a failure
draws from `SoulfrayConfig.death_failure_pool`, whose death row is the certain death below
and whose coma row applies Unconscious. With no pool, a roll below zero is the loss. The
warning carries `SoulfrayWarning.loss_risk` (`LossRisk`, and the line `loss_risk_line`),
read from the stage pool's own rows with no odds computed (`loss_risk_of`): rows that can
lose the character holding half or more of the pool's weight read "WARNING: HIGH risk of
character loss", any less "Warning: risk of character loss". Only a lethal context shows it.

**Deferred certain death.** Soulfray's `character_loss` consequence under Audere no
longer kills synchronously - see the "Soulfray" note below,
[vitals.md](vitals.md#certain-death-and-deferred-death), `docs/architecture/runtime-modifiers-audere.md`'s "Certain Death
Deferral" section, and ADR-4098.

### Manifesting a bound entity (#4118)

A technique can bring a bound entity into a fight: a worshipped being's avatar or the
character's own companion. See `docs/adr/adr-4118-a-manifested-entity-is-per-character-data-chosen-from-an-authored-list.md`.
Ordinary techniques and ultimates use the same mechanism: a low-tier option on an ordinary
technique is a limited form, a high-tier option on an ultimate is the full arrival.

| Piece | Status | What it is |
|-------|--------|------------|
| `TechniqueManifestOption` (`models/manifestation.py`) | [BUILT & WIRED] | Authored per-technique row: `technique`, then exactly one of `being` (`WorshippedBeing`) or `archetype` (`CompanionArchetype`) (check constraint `manifest_option_exactly_one_entity`; unique constraints `unique_manifest_option_being` and `unique_manifest_option_archetype`), plus `tier` (`OpponentTier`, default MOOK; a being's arrival size, ignored for an archetype) and `threat_pool` (nullable `ThreatPool`, #4076: what a being does each round on the caster's side; without one it arrives and never acts; ignored for an archetype). A technique with at least one option is a manifesting technique. Authored in the Technique admin through `TechniqueManifestOptionInline`. |
| `CharacterManifestation` (`models/manifestation.py`) | [BUILT & WIRED] | Per-character choice: `character` (`CharacterSheet`), `technique`, `option`, nullable `companion` (for an archetype option, the character's own `Companion`). Unique per (character, technique). Keyed by (character, technique) rather than hung on `CharacterTechnique` because an ultimate has no `CharacterTechnique` row. Set by the player with the technique picker (#4341, below), or by staff in the admin (`CharacterManifestationAdmin`). |
| The technique picker (`services/manifestation.py`, #4341) | [BUILT & WIRED] | `manifest_choices_for(sheet)` lists each manifesting technique she knows with every option and her current pick; an option whose bond does not hold is listed unavailable, with the reason. `set_character_manifestation(sheet, technique, option, companion=None)` writes the row (one per character and technique) or raises `ManifestChoiceError`; for an archetype option with no companion named, her first unreleased companion of that archetype goes. Action `manifest_set`; telnet `manifest` (list) and `manifest <technique>=<option>`; `GET /api/magic/manifest-choices/?character_sheet=<id>` (owner or staff); the Spellbook's `ManifestPickerPanel`. A being option holds for any active patronage, so a being pact's patron can be chosen. |
| The "Resonances" panel (`views_kindling.py`, `serializers_kindling.py`, #5124) | [BUILT & WIRED] | `GET /api/magic/kindled-resonances/?character_sheet=<id>` (owner or staff) runs `kindled_resonances(sheet)` once and lists each held resonance as `{id, name, affinity_name, kindled, strength_name, reasons}`: the strength is the tier's own word, the reasons are player words, no numbers. Read by the frontend `KindledResonancesPanel` (scene tools in the scene sidebar; combat rail beside Dig deep) and by telnet `resonance kindled` (`commands/kindled_resonances.py`, the same list as lines). |
| Dig deep, Rally and the GM name a resonance (`combat/dig_deep.py`, `combat/services/declarations/rally.py`, `services/kindling.py`, `actions/definitions/gm_props.py`, #5124) | [BUILT & WIRED] | `dig_deep(participant, resonance=None)` refuses a resonance she does not hold; a kindled one adds its tier's `dig_deep_scale_percent` to the surge's `intensity_scale` and is named in the surge cause, an unkindled one or none works as before. `declare_rally(participant, ally, resonance=None)` stores `CombatRoundAction.rally_resonance` (the ALLY must hold it; the rallier's picker reads `GET /api/combat/<id>/rally-resonances/?ally=<participant id>`, which runs `rally_resonance_choices` for the one picked ally and returns each `{id, name, kindled}`, never a strength; an active fighter may ask about another active fighter, and a PvP duel returns none; the polled encounter payload carries no kindling evaluation). `_resolve_tuned_rally` reads the ally's kindled tier before writing anything: a kindled resonance adds the same percent to the Rally surge's scale; since #3771 the Rally takes only the rallier's social action (`CombatRoundAction.rally_target`, see "Abyssal places" below); `record_rally_kindling` then writes one `Kindling(source=RALLY, encounter=, kindled_by=rallier)` at the `RallyKindlingStrength` for the roll outcome (no row for that outcome writes nothing; a repeat Rally on the same ally, resonance and fight raises the one row's strength and never lowers it; since #3771 a resonance already kindled by a situation or a GM gets the row too, because a Rally is its own kind of source and the kinds add). The row cascades with its encounter and stops counting when `completed_at` is set. A GM kindles by hand with the `stage_kindle` action (`KindleResonanceAction`, the GM of the room's active scene or staff; web Stage tab "Kindle" mode lists via `gm_list_kindling`, which reads only a character in the GM's room; telnet `stage kindle <character>=<resonance>[:<strength name or rank>]`), which writes `kindle_by_gm`'s one `Kindling(source=GM, scene=)` per character, resonance and scene. With no target, or the room (#5618; web: the Kindle form with nobody picked, button "Kindle for everyone here"; telnet `stage kindle here=<resonance>[:<strength>]`), it kindles every played character in the GM's room who has the resonance in their aura, hidden ones included and the GM's own left out; that only raises (`raise_only`), and the reply names nobody and gives no count. `gm_list_kindling` then lists the resonances anyone here has. Web: `combat_dig_deep` / `combat_rally` take `resonance_id` (also on the REST `dig-deep` and `rally` posts); telnet `combat digdeep [<resonance>]`, `combat rally <ally>[=<resonance>]`. |
| An authored choice pays at once and every other act is recorded for a mark (`services/kindling.py` `award_kindled_deeds`, `combat/services/techniques/kindled_deed.py`, #5124, #5327) | [BUILT & WIRED] | `award_kindled_deeds(sheet, *, act, outcome, resolution=None, mission=None)` (every act builder fills `KindlingAct.label` with the act in player words: the mission option's title, the technique's name "on <target>", "Struck <opponent>", the challenge a reaction answered; the grant stores it as `ResonanceGrant.deed_label` and `reflection.deed_what` reads it, falling back to `situation_reason(row)`, the row's `reason_text` or its theme's player text, never the situation's type name) runs `kindled_resonances(include_named_unheld=True)` with the act in context (the sheet's own live fight and mission when neither is given) and, for each resonance a chosen-deed row (`CHOSEN_DEED_SITUATIONS`, today `MISSION_THEME`) reached (`KindledResonance.chosen_tier`), takes `KindledDeedAward(outcome).amount x earn_percent // 100` of that row's strength and pays all of it at once as one `GainSource.KINDLED_DEED` grant through `grant_resonance(kindling_situation=<the chosen row>, ledger_out=)`, whether or not the resonance is in her aura and whatever its affinity, except a Primal one she lacks, which no row ever pays (#5327). One bonus check rolls per affinity paid. Every other situation, Primal included, pays nothing: when no chosen deed paid, the act is written down as a `RecordedAct` with a `RecordedActSuggestion` for each resonance a situation reached (`KindledResonance.fed_tier`), and her stale unmarked acts are pruned (`_record_act`). A missing award row, tier or a 0 share pays and records nothing; only player characters earn or record. The actor alone is told "You earned N <resonance>." (N is what the ledger recorded after the earn rate) after commit (a private `SYSTEM` narrative message). An act with no roll of its own (Cover, a taunt of a player character, using an item, an auto-succeeding mission approach) passes `lowest_success_outcome()`: the `CheckOutcome` with the lowest positive `success_level` (lowest pk on a tie). Wired after a PC's roll in: the scene action-request seam (`_resolve_standard_action` in `world/scenes/action_services.py` calls `_award_kindled_deeds_for_action` after `_resolve_action_against_persona` rolls the primary target, so a multi-target action earns once; `resolve_scene_action` in `actions/services.py` has no production caller), a treatment request (`_resolve_treatment_request`), and a standalone scene technique cast (`_resolve_and_pose_cast` in `world/scenes/cast_services.py`, the cast that resolves in the scene); the scene acts share `kindling.award_scene_act` (TECHNIQUE with a technique, else SOCIAL, and a beneficial technique on someone else aids); combat through `award_rolled` / `award_unrolled` (cast, Strike, Cover, Rally, Taunt, Demoralize, Parley, Joust, flee, use item (only when the item use succeeded), the PC's defense roll, technique Interpose, a lock-clash contribution that frees someone) and the shared reaction spine `mechanics/reactions.dispatch_capability_reaction` (Succor, mundane Interpose, scene Cover, catching a faller, all AID acts on the one answered for, with `aids` false when it is not a character); and a mission option that rolls a check (`missions/services/resolution.resolve_option`, grant and routing in one transaction, group and joint picks earn per roller). A pure outcome (a death, a condition tick) and a no-roll branch option earn nothing. `KINDLED_DEED` is in `DEED_GAIN_SOURCES`, so a main-affinity kindled deed in a live scene opens the chance to atone. A mission option shows what it would pay: `BeatOption.feeds` (`KindledFeed{resonance_name, strength_name, reason}`, the viewer's own check options only, the chosen-deed rows only, for every resonance the option's theme names whether or not it is in her aura, never an amount, read once per beat by `kindled_resonances_for_acts(include_named_unheld=True)`) is rendered by the web `OptionLabel` and the telnet `mission beat` list (PLACEHOLDER: a later task of #5327 words the line as "Pays you <resonance> at once"; today it still reads "Your <resonance> is kindled: <reason>"). |
| Marking an act (`services/marking.py`, `services/gain_fatigue.py`, `services/undo.py`, `models/recorded_act.py`, #5327, ADR-5327) | [BUILT & WIRED] | `pending_mark_from`, `record_pending_mark`, `mark_base_amount`, `weekly_percent_paid`, `charge_gain_fatigue`, `gain_fatigue_payer`, `undo_resonance_grant`, `may_undo_grant`; `RecordedAct`, `RecordedActSuggestion`, `WeeklyMarkReturn`; `GainSource.MARKED_ACT`; `MarkError`, `ResonanceUndoError`. The "Recorded acts and marks" bullet under "Kindled resonances" carries the rules. Wired on `PoseAction`, the REST pose and the journal (`CreateJournalEntryAction`). Journeys: `src/integration_tests/test_attested_resonance_journeys.py` (PLACEHOLDER: written by a later task of #5327). |
| The Anima ritual with a partner (`services/anima_ritual_action.py`, `services/ritual_bond.py`, `commands/ritual.py`, #5181) | [BUILT & WIRED] | `start_partner_ritual`, `check_partner_ritual`, `partner_is_run_by_a_gm`, `resolve_ritual_request`, `ritual_succeeded`, `ritual_earning_parts`, `apply_ritual_bond`, `ritual_partner_effect_sentence`, `anima_ritual_open_in_scene`; `GainSource.ANIMA_RITUAL`; `AnimaRitualResonanceAward`; `Affinity.ritual_partner_fatigue`. Never performed alone, two picks, the partner's answer and attunement (#5280): see "The anima ritual is never performed alone". Telnet `ritual anima <partner>`; web persona menu "Anima ritual". |
| The anima ritual's picks, the partner's answer and attunement (`services/anima_ritual_picks.py`, `services/anima_ritual_endorsement.py`, `services/anima_ritual_attunement.py`, `actions/definitions/anima_ritual.py`, #5280, ADR-5280) | [BUILT & WIRED] | `anima_ritual_choices`, `set_up_anima_ritual_resonances`, `answer_anima_ritual`, `lapse_pending_endorsements`, `attune_anima_ritual`; `AnimaRitualEndorsement`, `AnimaConfig.failed_endorsement_percent` and the attunement costs; `AnimaRitualSetupViewSet` (`/api/magic/anima-ritual/`), `AnimaRitualEndorsementViewSet` (`/api/magic/anima-ritual-endorsements/`); telnet `ritual endorse`, `ritual withhold`, `ritual attune`. |
| Reflections: the "Reflecting on" row (`services/reflection.py`, `views_reflection.py`, `serializers_reflection.py`, `types/reflection.py`, `commands/reflection.py`, #5124) | [BUILT & WIRED] | A pose or a journal entry (White or Black) can name one thing it reflects on and Embrace or Disown. `reflectable_for(sheet)` returns a `Reflectable` (the unreflected `KINDLED_DEED`, `MARKED_ACT` and `SUCCUMBED` grants that nobody undid, with their lines, newest first, and `unsettling_resonance(sheet)`, which is `drift_for(sheet).leading_excess_resonance` while `steps_past > 0`, plus whether a reflection on it already waits); its `options` are the "Reflecting on" row, the deeds (newest first) then the unsettling resonance. `validate_reflection` refuses a deed that is not a kindled, marked or succumbed-to-the-Mire deed of this sheet, or that was undone (`ReflectionError`), a deed already reflected on (`DeedAlreadyReflectedError`) and a resonance that is not the unsettling one (`ResonanceNotUnsettlingError`); `record_reflection(sheet, *, writing, grant=None, resonance=None, choice)` re-checks, deletes any older WAITING reflection on the same resonance (a newer one replaces it) and writes the `Reflection`; `writing` is None only for a pose in an ephemeral scene, which keeps no row. A reflection is checked BEFORE the writing is posted (`pending_reflection_from(sheet, params)` reads `reflect_choice` plus one of `reflect_grant_id` or `reflect_resonance_id`) and recorded after it, so a refused one costs the writer nothing. A retry of a pose that already landed (its `client_request_id` is on the `PoseSubmission` ledger, `pose_already_submitted`) skips the check and is answered as the replay it is, in both `submit_pose` and `PoseAction`. A reflection that fails AFTER the pose posted (a race) leaves the pose standing and tells the writer "Your pose was posted, but your reflection was not recorded: <reason>" (`reflection_recorded: false` on the submit-pose response); a journal entry and its reflection are one transaction, so a late failure rolls the entry back and refuses it plainly. `PoseAction` also takes `target_names`, resolved like the REST pose. `PoseAction` and `CreateJournalEntryAction` take the three kwargs; so do the REST `POST /api/interactions/submit-pose/` (`PoseSubmitSerializer`, answers `reflection_line`) and `POST /api/journals/entries/` (`JournalEntryCreateSerializer`) through `ReflectionFieldsMixin`. The room is sent only the pose text; the writer alone is told "Your reflection on <deed or your resonance> is recorded. It waits with your other reflections for the rite of settling." `GET /api/magic/reflectables/?character_sheet=<id>` (owner only, no staff widening, paginated) lists `{kind, id, label, replaces_waiting}`; the web `ReflectingOnRow` (pose composer `CommandInput`, journal `JournalEntryFields`) reads it and warns before a reflection replaces a waiting one. Telnet: `reflect` lists the unsettling resonance (by name) and each deed (by its `#number`); `pose/reflect <deed number or resonance>:<embrace|disown>=<text>`; `journal/reflect <deed number or resonance>=<embrace|disown> title=<text> body=<text> [public] [tags=] [about=]`. The rite that carries waiting reflections out is task 10 of the same PR. |
| `CharacterManifestation.bond_is_active()` | [BUILT & WIRED] | A being option holds while `active_patronage_for(character)` includes that being. An archetype option holds while the companion is the character's own, matches the archetype, and has no `released_at`. |
| `CharacterManifestation.clean()` | [BUILT & WIRED] | The option must belong to the technique; a being option takes no companion; an archetype option needs one; the bond must be active. |
| `manifest_bound_entity(participant, technique)` (`services/effect_handlers.py`) | [BUILT & WIRED] | Called from `CombatTechniqueResolver` (`world/combat/services/`) after conditions apply, on a successful, unbounced cast only (check `success_level >= 1`; a failed roll or a ward bounce manifests nothing). Returns the new ally `CombatOpponent` or None. |

`manifest_bound_entity` returns None (manifests nothing) when the caster is no longer
ACTIVE in the fight or has no location, has no `CharacterManifestation` for the technique
(the row's option must belong to that technique), the bond has lapsed, a being has no avatar
sheet, a companion has no body (`objectdb`) or is Savaged (`companion_is_savaged`, shared
with `CompanionFitToFightPrerequisite`), the body is still not in the caster's room after
the move below, a being's avatar still fights undefeated in a different encounter that is
not completed, or that entity already has a row in this encounter (one row per objectdb per
encounter, so a defeated avatar is not re-added). The body arrives: a being's avatar or a
companion's body is first moved into the caster's room with `move_to` (`add_opponent`
refuses a position in another room) and the location is read back, since a move can be
vetoed. A being then goes through `add_opponent` with the option's `tier` and
`threat_pool`, `existing_objectdb` and the caster's position, and the row is marked `allegiance=ALLY`,
`summoned_by=caster`. An archetype goes through `materialize_companion_as_combat_opponent`
(`world/companions/services.py`, unchanged). A being option whose tier has no
`OpponentTierTemplate` row makes `add_opponent` raise from `compute_opponent_stat_block`.
That is deliberate, not guarded: the raise rolls back the whole `resolve_round` for every
participant until staff add the row, and the avatar's move into the caster's room may then
show in memory while the database has it elsewhere. The `manifest-tier-templates`
dashboard probe flags it.

**Required-content probes (`web/admin/tuning/required_content.py`, all REQUIRED tier):**
`manifest-being-avatars` (a being option whose being has no `avatar_sheet`: nobody arrives),
`manifest-archetype-abilities` (an archetype option whose archetype has no
`CompanionAbility` rows: it arrives and never acts), `manifest-being-threat-pools` (a being
option with no `threat_pool`: it arrives and never acts), `manifest-tier-templates` (a being
option's tier with no `OpponentTierTemplate`: the cast raises and the whole round rolls back).

**Coexists with the flow-payload `summon_ally`.** The threat-pool summon
(`summon_ally` / `summon_ally_on_condition`, see the effect-handler table below) is
untouched: it is reactive-flow driven and picks a `ThreatPool` entry, where manifestation is
a per-character choice among authored options.

**Not built:**
- [ABSENT] A character-creation picker for the manifested entity: a player chooses after
  creation with the technique picker (#4341), and staff can still set it in the admin.
- [ABSENT] Manifestation outside combat: the hook is in the combat resolver only.
- [ABSENT] A persistent bonded Companion created by a cast: a being arrives as a fight
  opponent row over its existing avatar character, and an archetype option materializes a
  Companion the character already owns.

### Dramatic Moment Tagging (#545 / #1139)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `DramaticMomentType` | Staff-authored lookup inheriting `RenownAwardConfig`. Describes a taggable scene moment category. | `label`, `description`, `resonance` FK, `resonance_amount` (default 15), `per_scene_cap` (default 1), plus inherited `magnitude`/`risk`/`reach`/`archetypes` |
| `DramaticMomentTag` | Per-event record of a staff tag on a character in a scene | `moment_type` FK, `character_sheet` FK, `scene` FK (nullable/SET_NULL), `tagged_by` FK AccountDB (PROTECT), `interaction` FK (nullable/SET_NULL, `db_constraint=False` — partitioned table), `interaction_timestamp` (denormalized), `tagged_at` |

**Admin:** `DramaticMomentTypeAdmin` — full CRUD (staff author the catalog); `DramaticMomentTagAdmin` — read-only for provenance audit.

**Context fields on scenes serializers:** `SceneDetailSerializer.viewer_can_gm` (bool — True when the requesting user is the scene's GM, owner, or staff; controls GM control visibility); `InteractionSerializer.dramatic_moment_tags` (list — tags anchored to the pose; drives the interaction badge); `SceneParticipationSerializer.dramatic_moment_count` (int — per-participant tally in the scene).

### GM Prompt Queue: narration of mechanical events (#4101; `world/gm`)

Big mechanical moments (an Audere surge, an Audere Majora Crossing, a miracle, a death, a
resolved stake) used to fire with generic authored text and the GM running the scene got no
signal. `DramaticMomentSuggestion` (the #2183 confirm-only inbox below) is renamed
`GMPrompt`, moved to `world/gm/models.py`, and gains a `kind` (`GMPromptKind`, in
`world/gm/constants.py`): the original `dramatic_moment` confirm kind, plus six
**narration** kinds a GM narrates then closes: `audere_surge`, `audere_ultimate`,
`crossing`, `miracle`, `death`, `stake_outcome`. Full behavioral detail (release-on-close,
the frozen subject persona, the telnet/web surfaces): `docs/systems/scenes.md`'s "GM
narration of mechanical events" section; decision record: ADR-4101.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `GMPrompt` (`world/gm/models.py`) | One entry in a GM's queue; the `dramatic_moment` kind is the original #2183 suggestion (unchanged shape), the other six are narrated then closed | `kind` (`GMPromptKind`), `event_group` (UUID, shared by every GM's own copy of one event), `addressed_to` FK AccountDB (nullable, null only for `dramatic_moment`, which keeps the scene-GM/owner/staff gate instead), `moment_type`/`character_sheet`/`scene`/`interaction`/`interaction_timestamp`/`technique`/`success_level`/`status`/`resolved_by`/`confirmed_tag` (unchanged from `DramaticMomentSuggestion`; `status` is now `GMPromptStatus`: PENDING/CONFIRMED/DISMISSED/NARRATED), `subject_persona` FK Persona (nullable, SET_NULL; the subject's FACE frozen at routing time, #4101 fix round 3 ruling R9-3), `room_text`/`private_text` (the resolved authored or prepared defaults), `prepared_for_character` (bool), `stake_outcome` FK (nullable) |
| `GMPromptFilter` (`world/gm/models.py`) | A GM's per-account, per-`GMPromptGroup` opt-out switch; no row = prompted | `account` FK, `group` (`GMPromptGroup`: dramatic_moment/audere/miracle/death/stake_outcome), `enabled` |
| `GMPromptNarration` (`world/gm/models.py`) | Side row linking one narration `Interaction` back to the `GMPrompt` it narrates (ADR-0010 FK direction; ADR-0293's `InteractionReceiver` precedent for the composite-timestamp shape) | `prompt` FK (CASCADE), `interaction` FK (CASCADE, `db_constraint=False`, the partitioned `arxii_interaction` table), `interaction_timestamp` (denormalized from `interaction.timestamp`, required). Unique on `interaction` only, never `prompt`: a GM may narrate one prompt any number of times |

**Routing (`world.gm.prompt_services.route_narratable_event`):** six event sources resolve
their own text, build a `NarratableEvent` (kind, scene, character sheet, room/private text,
whether the text came from the subject's own prepared text, optional technique/stake
outcome), and call `route_narratable_event`. It asks `recipients_excluding_subject` which
GMs opted in (per-group `GMPromptFilter`, minus the event's own subject's currently-playing
account); with any recipient it creates one PENDING `GMPrompt` per GM, sharing one
`event_group`, and returns them; with none it returns `[]` and the **caller** delivers the
text unprompted, unchanged from before #4101.

| Kind | Event source | Text resolved by |
|------|--------------|-------------------|
| `audere_surge` | `world.magic.audere._announce_surge` | `resolve_surge_text` (character's `CharacterSurgeText`, then `AudereThreshold.surge_manifestation_text`) |
| `crossing` | `world.magic.audere_majora._route_crossing` | `resolve_crossing_text` (character's `CharacterCrossingText`, then the patron `AudereMajoraFaithVariant`, then `AudereMajoraThreshold`); the vision still logs (`narrate_privately`) even scene-less |
| `audere_ultimate` | `world.magic.services.ultimates._route_ultimate_chosen` | no authored default line exists for an ultimate pick; this kind is GM-signal-only, `_deliver()` is a no-op |
| `miracle` | `world.worship.services._route_miracle` | `Miracle.narrative_text` |
| `death` | `world.vitals.services._route_death` | deaths carry no authored room line today; `_deliver()` is a no-op, kept for shape consistency should one ever be authored |
| `stake_outcome` | `world.stories.services.stake_resolution._route_stake_outcome` | `StakeResolution.narrative_summary`, scene-less, routed to the story's Lead GM only (see `docs/systems/stakes.md`) |

**Prepared text (`models/prepared_text.py`, `services/prepared_text.py`):** `CharacterCrossingText`
/ `CharacterSurgeText`: one character's own authored line for their next Crossing or surge,
written by staff or that character's table GM (play-adjacent: lives and dies with the
character sheet, carries no natural key, never exported through the content pipeline, not
catalog content). `resolve_crossing_text`/`resolve_surge_text` layer field by field: the
character's own prepared text, then (Crossing only) the patron variant, then the tier
default. A Crossing's prepared text is consumed on use (`consume_prepared_crossing_text`,
the `crossing` OneToOne back-reference); a surge's is reusable. `prepared_for_character` on
the resulting `GMPrompt` flags when the vision specifically (not just the room line or deed
title) came from the character's own prepared text: the composer's "Prepared for this
character" badge.

**Web:** `GET /api/gm/prompts/?scene=<id>` (`GMPromptViewSet`, `world/gm/views.py`) lists
every open prompt (PENDING or NARRATED) the viewer may act on, dramatic moments plus
narration kinds addressed to them; `POST .../{id}/confirm/` / `.../dismiss/` / `.../narrate/`
dispatch by kind. `GET`/`POST /api/gm/prompt-filters/` (`GMPromptFilterViewSet`) is the
five-row per-group opt-out surface. **Telnet:** `gm prompts` / `gm prompt
send|dismiss|done <id>` (`commands/gm_ops.py`) plus `emit/prompt <id> <text>` /
`pemit/prompt <id> <name>[,<name>...]=<text>` (`commands/evennia_overrides/communication.py`),
see `src/commands/CLAUDE.md`. **Frontend:** `GMPromptQueue`/`GMPromptRow`/
`NarrationComposer` (`frontend/src/scenes/components/`) cover both the `dramatic_moment` kind
and the six narration kinds in one queue UI.

**Deferred (spec scope, not a gap in this build):** a new mechanical event wanting GM
narration needs a new `GMPromptKind` value plus a `PROMPT_GROUP_FOR_KIND` entry and an
event-source call site; the queue, filter, and composer surfaces are already generic over
`kind` and need no further change.

#### Dramatic Moment Suggestion — the technique-entrance recognition bridge (#2183)

A **Technique Entrance** (see below) that clears an authored success-level threshold does not
auto-tag; it creates a PENDING `GMPrompt` of kind `dramatic_moment` (see "GM Prompt Queue"
above; was `DramaticMomentSuggestion`) a GM later confirms (minting a real
`DramaticMomentTag`, with the usual resonance grant + renown award) or dismisses. See
ADR-0113 for why recognition stays a human-adjudicated nudge rather than a mechanical
auto-grant. This kind's shape is unchanged by the #4101 generalization: no `addressed_to`,
no narration, no `route_narratable_event` call; it keeps its own `maybe_suggest_dramatic_moments`
seam below.

**Knobs on `DramaticMomentType`:**
- `suggest_on_technique_entrance` (bool, default False) — opts this moment type into the
  technique-entrance bridge at all.
- `suggestion_min_success_level` (`PositiveSmallIntegerField`) — the cast success level that
  must be cleared (`>=`) for a suggestion to fire.

**Services (`services/gain.py`):**
- `maybe_suggest_dramatic_moments(*, character_sheet, scene, success_level, interaction=None) -> list[GMPrompt]`
  — scans `DramaticMomentType` rows flagged `suggest_on_technique_entrance` whose
  `suggestion_min_success_level <= success_level`; for each, skips if the character hasn't
  claimed the type's resonance, or if `per_scene_cap` real tags are already spent for this
  `(moment_type, scene)`; otherwise `get_or_create`s a PENDING suggestion (idempotent — a
  second qualifying cast in the same scene does not duplicate it). No-ops (`[]`) when
  `scene` is `None` — a suggestion is scene-scoped, same as the tag cap it mirrors.
- `resolve_dramatic_moment_suggestion(suggestion, *, resolver, confirm) -> GMPrompt`
  — confirm mints a real `DramaticMomentTag` via `create_dramatic_moment_tag` (full
  resonance-grant + renown-award side effects); dismiss just closes the suggestion out.
  Raises `DramaticMomentSuggestionAlreadyResolved` on a non-PENDING suggestion; `confirm`'s
  `EndorsementValidationError`/`DramaticMomentCapExceeded` propagate uncaught.

**Actions (`actions/definitions/dramatic_moments.py`):** `ConfirmDramaticMomentSuggestionAction`
(key `"confirm_dramatic_moment_suggestion"`) / `DismissDramaticMomentSuggestionAction`
(key `"dismiss_dramatic_moment_suggestion"`) — both **account-authorized** (mirrors
`actions/definitions/events.py`'s host-lifecycle actions: `actor=None`, `account=<resolver>`,
since a web GM confirming/dismissing may have no puppeted character). The GM gate
(`_account_can_gm_scene`) mirrors `IsSceneGMOrOwnerOrStaff` / `SceneDetailSerializer
.get_viewer_can_gm`: staff, or `scene.is_gm(account)`, or `scene.is_owner(account)`. The same
module's `DismissGMPromptAction` (key `"dismiss_gm_prompt"`) closes a narration-kind prompt
instead, addressed-GM-or-staff gated.

**Web:** the dedicated `DramaticMomentSuggestionViewSet` is retired: confirm/dismiss/narrate
now ride the one GM prompt queue, `GMPromptViewSet` (see "GM Prompt Queue" above).

**Telnet:** `CmdMoment` (`commands/dramatic_moments.py`, key `"moment"`) — `moment
suggestions` (PENDING suggestions for the active scene here), `moment confirm <id>`,
`moment dismiss <id>`. Account-authorized like the web surface (`account=self.caller.account`).

**Frontend:** the per-pose `DramaticMomentSuggestionChip` embed is retired with the
viewset; the `GMPromptQueue` UI covers this kind alongside the six narration kinds.

**Seed content:** `ensure_dramatic_entrance_content()` (`world/magic/factories.py`) seeds the
"Grand Entrance" `DramaticMomentType` with `suggest_on_technique_entrance=True` and
`suggestion_min_success_level=3` — framework-proving content so the bridge has something real
to surface, not only under test factories.

It carries **no resonance of its own** (#2967). It used to mint a "Fervor" Resonance by name
and pin the type to it, and because `create_dramatic_moment_tag` refused any character who
had not *claimed* that resonance, the game's only authored moment type was un-awardable to
every character alive. The resonance is resolved at tag time now — from the entrance
technique's gift thread, then the GM's explicit pick, then the character's anima-ritual
resonance (`_resolve_moment_resonance`, `services/gain.py`) — so the type's own `resonance`
is a last-resort override and stays null.

### Technique Entrance (#2183)

A **Technique Entrance** is a "make an entrance" whose check IS a technique cast — the
technique's own success level substitutes for the entrance's social check entirely (one
roll, not two; see ADR-0113). Reached via telnet `entry <technique>[=<target>]`
(`commands/social/entrance_flourish.py`'s `CmdEnter`, dispatching `EntranceAction().run()`
directly) or the web `EntranceTechniqueAttachment` popover
(`frontend/src/scenes/components/`) attached to the entry pose in `CommandInput`, which
POSTs to `/api/action-requests/` — `SceneActionRequestViewSet._create_technique_entrance`
(`world/scenes/action_views.py`) dispatches the same `EntranceAction().run()` seam rather
than the generic technique-as-`ActionEnhancement` consent path the rest of that endpoint
uses (#2183 Task 8 fold-in — that generic path has no `ActionEnhancement` row for
`"entrance"` and would always 400).

**Dispatch: `EntranceAction._execute_technique_entrance`** (`actions/definitions/social.py`)
mirrors `CastTechniqueAction.execute` (scene/persona/technique/target resolution, soulfray
`PendingCast` gating) but routes the outcome through a **deferral matrix** instead of a flat
success/failure, since the entrance's real success level isn't always known at declaration
time:

| Branch | What happens |
|--------|--------------|
| Resolved inline (self/room/no-target, or any benign cast at another PC) | Full hooks fire immediately once the success level clears 0: entry-flourish offer, disposition delta (non-hostile only), the `Dramatic Moment Suggestion` check. A **benign-intervention combat join** (`seat_caster_for_benign_intervention`, #2226/ADR-0119) fires for *any* benign cast (not just entrances) that affects an ACTIVE combatant — see the cast-routing note above. |
| Hostile cast at another PC | Seeds/feeds a combat encounter (`seed_or_feed_encounter_from_cast(..., from_entrance=True)`) — flourish only; the success level isn't known until the declared cast resolves at round resolution (see combat.md's `_maybe_suggest_entrance_dramatic_moment`). |
| PENDING (hostile, #777 risk-gated; a benign cast never waits, ADR-5347-C) | No hooks at declaration; `SceneActionRequest.originated_as_entrance` marks the request so `resolve_accepted_cast` fires the deferred hooks at accept-time resolution instead. |
| Soulfray gate not confirmed | Registers a `PendingCast` (mirrors `cast.py`) carrying an `"entrance": True` marker in its kwargs; `SoulfrayPendingHandler`'s `accept soulfray` re-dispatch reads the marker and re-enters through the `"entrance"` REGISTRY action (not `"cast_technique"`) so the flourish/suggestion/intervention hooks stay reachable — see `world/magic/offer_handlers.py`. |
| Already an ACTIVE participant in a feedable encounter | Clean failure — "You're already in the fight." |
| No active scene at the actor's location | The cast seam's own failure message. |

**Shared hook helper:** `run_entrance_success_hooks(actor, scene, *, success_level,
target_persona_id, technique, interaction=None) -> str | None` (`actions/definitions/social.py`)
— fires the entry-flourish offer (gated on the "Entrance" `ActionTemplate.grants_entry_flourish`,
independent of the technique's own template) and, when `success_level is not None`, the
Dramatic Moment Suggestion check (`maybe_suggest_dramatic_moments`). Shared by
`EntranceAction`'s inline/hostile branches, the accept-time deferred-hook path
(`world/scenes/cast_services.py`), and combat's round-resolution hook — one signature, three
call sites, no drift.

### Portal travel (#2222, #6274, ADR-0121, ADR-6274)

A character who **knows** a portal-travel `Technique` and stands in a room carrying a
matching active anchor can travel instantly to any other room whose matching anchor is
reachable. `TravelAction` (`actions/definitions/movement.py`, key `travel_to`) is the way
through; without a portal of theirs that leads there it refuses. It never walks (ADR-6062).

**City gates (#6274).** A kind with `gifted_anima_cost` set needs no technique: any Gifted
character (`magical_profile` is not None) travels by it for that much anima. A kind with
`hub_room` set leads only to and from that room. The gates between the starting cities and
Arx are one such kind, with Arx as the hub. Canon: the cities have no gates to each other, and
the gates are the only mass magical travel in the world. Only staff install or remove such an
anchor, with the world builder; no tenant can install one and no owner can dissolve one.

**Models** (`world/magic/models/portals.py`):

| Model | Purpose |
|-------|---------|
| `PortalAnchorKind` | Staff-authored catalog of anchor media (e.g. "Mirror"). `name` (unique), `description`, `arrival_verb`/`departure_verb` (default "steps out of"/"steps into") — narrate travel through anchors of this kind. `gifted_anima_cost` (nullable): any Gifted character travels by it for this much anima. `hub_room` (nullable FK → `RoomProfile`, PROTECT): every trip starts or ends there. |
| `PortalAnchor` | A concrete anchor installed in one room. FK `room_profile` (`evennia_extensions.RoomProfile`, CASCADE), FK `kind` (`PortalAnchorKind`, PROTECT), `name` (descriptive, e.g. "a tall silvered mirror"), `is_network_open` (bool, default True), FK `installed_by` (`scenes.Persona`, SET_NULL), `installed_at`, `dissolved_at` (null = active; soft-delete, mirrors `RoomFeatureInstance.dissolved_at`), nullable-unique `fixture_key` (#2451 — set when installed from the staff world-builder canvas; NULL for player-installed/test anchors; the grid-bundle export/import key, same pattern as `RoomProfile.fixture_key`). `.objects.active()` excludes dissolved rows. Partial `UniqueConstraint(room_profile, kind)` WHERE `dissolved_at IS NULL` — one active anchor per kind per room; dissolving frees the room for a fresh install of the same kind. |
| `Technique.travel_anchor_kind` | Nullable FK → `PortalAnchorKind` (PROTECT). Set = this technique is a portal-travel technique through this anchor medium; a character "knows" a travel kind by knowing any `CharacterTechnique` whose `Technique.travel_anchor_kind` matches. |

**Eligibility chain** (never consults `RoomProfile.is_public` — network reachability is
governed entirely by the anchor's own openness/standing gate, #2222 Decision 5b):

1. The traveler knows a `Technique` with `travel_anchor_kind` set (any one technique per
   kind is enough), or is Gifted and the kind has a `gifted_anima_cost` (`_travel_costs`).
2. The traveler's **current** room carries an active `PortalAnchor` of that same kind.
3. The **destination** room carries an active `PortalAnchor` of the same kind.
4. That destination anchor is **open-or-standing**: `is_network_open=True`, OR the
   traveler holds owner/tenant standing at the destination room
   (`world.locations.services.is_owner`/`is_tenant`). Standing does not open a city gate:
   with `is_network_open=False` it only leads out. Staff set this with "Leads out only" when
   they place it, so a city can have more than one gate to Arx while Arx leads to one of them.
5. If the kind has a `hub_room`, that room is one end of the trip.

**Services** (`world/magic/services/portal_travel.py`):

```python
def travel_anchor_kinds_for(character: ObjectDB) -> list[PortalAnchorKind]: ...
    # kinds the character can travel by: a known technique, or as a Gifted

def portal_destinations(character: ObjectDB) -> list[PortalDestination]: ...
    # every trip the character could make right now from the room they stand in;
    # empty away from an anchor; ordered by destination room name

def portal_route(character: ObjectDB, destination_room: ObjectDB) -> PortalRoute | None: ...
    # the eligible (anima cost, origin anchor, destination anchor) triple for one specific
    # destination, or None

def perform_portal_travel(character: ObjectDB, route: PortalRoute) -> None: ...
    # commits: anima charge (charge_anima_with_soulfray), departure broadcast, move_object(quiet=True),
    # arrival broadcast, room-state push

def install_portal_anchor(persona: Persona, room: ObjectDB, kind: PortalAnchorKind, name: str) -> PortalAnchor: ...
    # owner/tenant standing -> no existing active anchor of this kind here -> flat copper
    # debit (settings.PORTAL_ANCHOR_INSTALL_COST) from the persona's purse -> create

def install_portal_anchor_as_staff(room: ObjectDB, kind: PortalAnchorKind, name: str, *, fixture_key: str | None = None) -> PortalAnchor: ...
    # staff-authoring counterpart (#2451): no owner/tenant standing check, no currency
    # cost — still enforces PortalAnchorKindAlreadyInstalled. Called from the staff
    # world-builder canvas via staff_place_portal_anchor.

def dissolve_portal_anchor(persona: Persona, anchor: PortalAnchor) -> None: ...
    # owner-gated soft-delete (dissolved_at=now); no refund
```

`PortalRoute`/`PortalDestination` are frozen dataclasses in
`world/magic/types/portal_travel.py`. `perform_portal_travel` charges through
`world.magic.services.soulfray.charge_anima_with_soulfray`, so lack of anima never refuses the
trip and a shortfall becomes Soulfray (#5023); movement reuses `flows.service_functions.movement.move_object` plus the
`SceneDataManager` state-handle/`send_room_state` idiom `HomeAction` uses. Both departure and
arrival broadcasts are plain third-person text (not `$You()`/actor-stance), so every viewer —
including the traveler — sees the identical line.

`install_portal_anchor`'s **install cost** is a flat, staff-tunable setting:
`PORTAL_ANCHOR_INSTALL_COST = env.int("PORTAL_ANCHOR_INSTALL_COST", default=5000)`
(`src/server/conf/settings.py`) — copper, debited from the installer's purse via
`world.currency.services.transfer` (the same purse-debit primitive
`world.projects.services.donate_to_project` uses). The balance is checked before debiting
(never take the installer's money for an install that would be rejected anyway); a
`transfer()` `ValidationError` (the row-locked backstop against a concurrent debit racing the
pre-check) is caught and re-raised as `PortalAnchorFundsInsufficient`.

Exceptions (`world/magic/exceptions.py`): `PortalAnchorStandingRequired`,
`PortalAnchorKindAlreadyInstalled`, `PortalAnchorFundsInsufficient`,
`PortalAnchorDissolveNotAllowed` — each carries `user_message` for safe action-result/HTTP
surfacing.

**Actions & telnet** (`actions/definitions/portals.py`, both REGISTRY, `target_type=SELF`,
`category="magic"`):

- `InstallPortalAnchorAction` (key `portal_anchor_install`) — installs an anchor of a given
  `kind` (kwarg, resolved from an int pk, a `PortalAnchorKind` instance, or a name string) in
  the actor's current room.
- `DissolvePortalAnchorAction` (key `portal_anchor_dissolve`) — dissolves an `anchor` kwarg
  (pre-resolved instance, int pk, or omitted to auto-resolve the room's sole active anchor;
  an explicit id that fails to resolve fails loud rather than silently falling through to
  auto-resolution, which could dissolve the wrong anchor). A room with multiple active
  anchors and no explicit `anchor` fails with a disambiguation message.

`anchors_in_room(location)` (module helper) returns the active anchors in a room that players
can install, so never a city gate (#6274). It is shared by
`DissolvePortalAnchorAction` and the telnet command (mirrors `sanctum_in_room`).

Telnet: `CmdPortalAnchor` (`commands/portals.py`, key `portal`) — `portal/install
<kind>=<name>` and `portal/dissolve [<kind>]`, switch-routed (mirrors `CmdRoom`'s manual
switch dispatch). Resolves kind/anchor from text before calling `.run()` directly — no
business logic in the command.

`TravelAction`'s portal branch (`_try_portal_travel`, a `@staticmethod` on `TravelAction`)
calls `portal_route` then `perform_portal_travel`; the web's `PortalsBlock`
and telnet's `portal to <room or portal>` dispatch it.

**Staff authoring from the world-builder canvas (#2451, epic #2436 slice 4):**
`StaffPlacePortalAnchorAction`/`StaffRemovePortalAnchorAction` (keys
`staff_place_portal_anchor`/`staff_remove_portal_anchor`,
`src/actions/definitions/world_builder.py`, `category="world_builder"`,
`StaffOnlyPrerequisite`-gated) call `install_portal_anchor_as_staff`/set
`dissolved_at` directly, so staff can place and dissolve anchors from the canvas
without owner/tenant standing or the currency cost. `PortalAnchor.fixture_key`
makes anchors exportable in the grid bundle's `portal_anchors` sidecar section
(keyed by `fixture_key`, referencing the room by its `fixture_key` and the kind by
`PortalAnchorKind.name`). **Ratified behavior:** reimporting an unchanged bundle
always converges an anchor back to active (`dissolved_at=None`) — bundles are
authoritative, matching the room/exit reimport precedent. If a GM dissolves an
anchor in play, staff must re-export before reloading grid content, or the reload
silently reactivates it; this is intentional, not a bug.

**API** (`world/locations/views.py` + `urls.py` + `serializers.py`, NOT under
`/api/magic/` — it lives alongside the sibling `ComfortViewSet` in `world.locations`, the app
that owns location-scoped, character-personal read APIs):

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/locations/portal-destinations/` | GET | `PortalDestinationsViewSet` (list-only, paginated, `IsAuthenticated`) — every anchor the acting character (`X-Character-ID`) could portal-travel to right now. Rides `portal_destinations()` unmodified — no extra filtering at the API layer. Fields: `anchor_id`, `room_id`, `room_name`, `kind_name`, `anchor_name`. |

Discovery only — travel itself still dispatches the existing `travel_to` action.

**Frontend:** `PortalsBlock` (`frontend/src/game/components/room-panel/PortalsBlock.tsx`) —
mounted in `RoomPanel`; queries `usePortalDestinationsQuery` (`src/locations/queries.ts`,
disabled without an active character), renders nothing when the destination list is empty,
otherwise a compact kind/anchor/room list with a "Travel" button that dispatches the
`travel_to` registry action (`{ target: roomId }`).

**Seed content** (`world/seeds/game_content/magic.py`,
`ensure_portal_travel_content()`, called from `seed_magic_dev()`): starter Mirror
`PortalAnchor` rows on the content-authored "Mirror" `PortalAnchorKind`, placed in the
canonical fallback room plus, defensively, any room already present matching
`_MIRROR_ANCHOR_ROOM_SPECS` ("The Hallowed Threshold (Low)", "The Resonant Sanctum
(Aligned)") — a no-op skip when absent, not a lookup failure. Those two rooms are no
longer seeded by `seed_magic_dev()` itself (#2973 stripped
`_seed_resonance_environment_rooms()`, the cascade-room stand-in); they only exist when
the lore repo's #2451 grid bundle authors rooms under the same `db_key`s, in which case
the anchors attach to them. Idempotent throughout (`get_or_create`); skips entirely when
the anchor kind isn't authored.

It seeds **no gift, technique or resonance** (#2967). It used to invent a "Reflection"
Resonance, a MINOR `Gift` "Mirrorwalking" carrying it, a "Mirrorwalk" `Technique` and an XP
`GiftUnlock` — ruled a placeholder on 2026-08-04 and obliterated. Mirrorwalking was also the
only `Gift` in the catalog with a non-empty resonance set, so it was the only one the weave
gate could refuse outright.

**Portal travel consequently has no content today.** The machinery is complete; the gate is
knowing a technique whose `travel_anchor_kind` is set, and no such technique is authored in
the lore repo. That is the honest state — the seeded placeholder made a contentless feature
look shipped.

### Other

| Model | Purpose |
|-------|---------|
| `AnimaRitualPerformance` | Historical record of ritual performances; `target_character` names the partner of a ritual with a partner (#5181); `outward_bonus_outcome` and `outward_bonus_percent` hold the bonus check result for the pending outward amount (#5308) |
| `AnimaRitualResonanceAward` | Resonance an Anima ritual with a partner earns per roll outcome (`OutcomeTierAward`, #5181) |
| `Reincarnation` | Tracks character reincarnation events |

### Technique Treatment (#2668) [BUILT & WIRED]

A technique can perform a **bounded mend** — routing through `perform_treatment`'s
double-bounded machinery (per-healer-once-per-wound + never-to-full fraction,
ADR-0156) rather than creating a new healing path. This makes the Lifeward healer
fantasy castable magic, not just the mundane `treat_condition` scene action.

**Model:** `TechniqueTreatment` (`models/techniques.py`) — payload row FK linking a
`Technique` to a `conditions.TreatmentTemplate`. Fields: `target_kind` (default
ALLY), `minimum_success_level` (default 1), `mend_cap_fraction` (#4600, below).
UniqueConstraint on `(technique, treatment_template)`. Mirrors the
`TechniqueAppliedCondition` / `TechniqueRemovedCondition` pattern.

**Healing depends on the technique (#4600, ADR-0156 addendum) [BUILT & WIRED]:**
`TechniqueTreatment.mend_cap_fraction` (`DecimalField(3,2)`, default `0.75`) is how far this
technique may heal a wound, as a share of the damage the wound did. A `CheckConstraint`
(`technique_treatment_mend_cap_fraction_in_range`) keeps it above 0 and below 1, and the
field's validators (the shared `MEND_CAP_FRACTION_VALIDATORS`, `models/techniques.py`) hold it
between `0.01` and `NEVER_TO_FULL_FRACTION`, so the admin names the field and the limit. Staff
set it in the Technique admin's treatment inline; the
builder takes it on `TreatmentSpec` / the builder API's treatment rows (refused above the
ceiling there too); the draft workbench carries it on `TechniqueDraftTreatment` and
`add_draft_treatment(mend_cap_fraction=)`. `VowAddedEffectTreatment` carries the same field
and rule. `apply_technique_treatments` reads each row's fraction and threads it through
`_perform_treatment_for_target` and `perform_treatment(mend_cap_fraction=)` into
`mend_wound(cap_fraction=)`. Because each mend reads the wound's running total, healing on one
wound never passes the highest fraction any healer used on it. The fraction lives on the
technique row, not on `TreatmentTemplate`, because the template is a shared, named recipe
that mundane first aid uses too. The scene `treat` path passes `FIRST_AID_MEND_FRACTION` (0.50)
only for a mundane treatment (`conditions.services.is_magical_treatment` False); a magical
template offered through `treat` keeps the 0.75 ceiling.

**A cast heal rides the cast roll (#5424) [BUILT & WIRED]:** a treatment row that authors a
`mend_on_*` column and is cast through a technique makes no treatment check of its own. The cast
roll is the impact roll. `heal_roll_inputs` (`services/condition_application.py`) folds the
patients' hardest wound difficulty, their smallest bond bonus and the Magical treatment skills
into that roll as modifiers before it is made (in combat the wound difficulty is the roll's
`unopposed_difficulty` when no opponent is targeted). `heal_amount` (`services/healing.py`) then
reads the heal's level (the caster's own level on the check, plus every `LevelTarget.HEALING`
term, among them each line of the cast's power ledger (ADR-5671), plus `impact_share` of the
roll's grade) and takes the amount from `healing_range(level)`
at `roll_fraction` of the way up, with no new random roll. `perform_treatment(cast_roll=)`
passes that amount to `mend_wound`, so the technique's `mend_cap_fraction` and the wound's
running total still bound it. `mend_intensity_multiplier` is not read in cast mode. The scene
`treat` command and an enchanted strike's treatments keep their own roll and authored amounts.
Vow-added treatment rows ride the same cast roll (`apply_vow_effect_payloads(cast_roll=)`), and
their wounds, bonds and skills are folded into `heal_roll_inputs(vow_effects=)` before the roll.
Several patients share one cast roll: the hardest wound sets the difficulty, and the smallest bond
bonus among treatments that author one applies. A patient the treatment would skip (no wound, no
required bond thread, no character sheet) adds nothing. A mixed cast keeps the heal's bond bonus and
skills on its first roll only. An enchanted Strike's treatments keep their own roll.

**Service:** `apply_technique_treatments` (`services/condition_application.py`) —
sibling to `apply_technique_conditions` / `remove_technique_conditions`. For each
row passing the SL gate, finds the matching `ConditionInstance` (or
`PendingAlteration`) on each resolved target via `_condition_matches_treatment`,
resolves bond threads when `requires_bond`, and calls `perform_treatment` with
`skip_engagement_gate=True`. Treatment exceptions are caught — a treatment no-op
does not abort the cast. A treatment whose roll fails is told too (#5363): `tell_treatment_failed`
(`world/magic/services/place_conditions.py`, beside `tell_treatment_eased`) sends the caster and
the patient a line the same way, keyed on `TreatmentOutcome.failed`.
Every refusal is told to the caster with the exception's
`user_message` once the cast commits (#3771): a party who is not in the scene, a second
attempt, a resonance cost the caster cannot pay, or a required bond the caster lacks. Anima is
never one of those refusals (#5023, see "A treatment's anima cost" below). A target that
carries nothing the treatment applies to is skipped without a message. The web cast
endpoint and the action-request create accept a running scene only when the acting
character stands in its room, or, for a scene with no room, when the player already takes part
in it or the character is enlisted in its battle; any other scene id gets the same
404 "Active scene not found." as one that is not running
(`interaction_services.running_scenes_open_to`, #3771, #5034). A standalone
cast made in the scene's room joins its caster to the scene before the treatments run
(`cast_services._take_part_by_casting`, #3771), so a caster who has only cast passes
the gate, as does a patient who has posed, cast or fought.

**A treatment's anima cost (#5023).** A healer short of anima still treats.
`perform_treatment` charges `anima_cost` once for each attempt, after the roll, through
`world.magic.services.soulfray.charge_anima_with_soulfray` (`deduct_anima`, then
`accumulate_soulfray`). It is lethal only inside a lethal fight; elsewhere `deduct_anima` takes
what the healer has and the empty pool alone drives the Soulfray gain. A combat cast performs its
treatments inside `resolve_fn`, where `use_technique` holds `cast_shortfall_scope`: the charge only
deducts, and the shortfall joins the cast's one Soulfray accrual. A standalone cast does the
same (#5363): `cast_services._resolve_cast` runs what the cast does to its targets
(`_apply_cast_effects`: conditions, treatments, vow payloads, removals) through its `after_roll`
hook, inside `use_technique`'s resolution, so the cast and its treatments draw the Soulfray stage
once and the caster reads one reveal. Only the scene `treat` path, which has no cast, accrues the
charge on its own. The scene `treat` path asks for no Soulfray confirmation.

**Cast pipeline ordering:** `apply_technique_treatments` fires AFTER
`apply_technique_conditions` + `apply_perk_conditions` and BEFORE
`remove_technique_conditions`. This ordering is critical: the treatment must fire
while the wound condition is still present. A technique author who wants "cleanse
a wound" (remove suffering + mend HP) adds both a `TechniqueRemovedCondition` and
a `TechniqueTreatment` to the same technique — the treatment mends HP first, then
the removal strips the condition.

**Engagement gate bypass:** `perform_treatment` gains `skip_engagement_gate=False`
(default). The technique-cast path passes `True` — magical treatment works in
combat. The mundane `treat_condition` scene action is unchanged (engagement-gated).
All other bounds (per-healer-once, never-to-full fraction, costs, check roll,
`TreatmentAttempt` record) are preserved. See ADR-0157.

**Budget builder:** `TreatmentSpec` (`types/technique_builder.py`) priced at flat
`payload_base_cost` (same as removed conditions). `build_technique` creates
`TechniqueTreatment` rows (with each spec's `mend_cap_fraction`). Draft workbench:
`TechniqueDraftTreatment` + `add_draft_treatment` / `remove_draft_treatment` /
`draft_to_design` conversion. The web builder form (`TechniqueBuilderForm.tsx`) has no
treatment editor yet; treatments are authored in the Technique admin.

**Power leg (#3391) [BUILT & WIRED]:** `TreatmentTemplate.mend_intensity_multiplier`
(`DecimalField`, default 0) scales the mend amount by the caster's effective intensity, so a
stronger cast heals more. `apply_technique_treatments` gained a required `effective_power: int`
kwarg, forwarded to `perform_treatment` as `power_intensity` (default 0 for the mundane
`treat_condition` caller, which has no power concept). Inside `perform_treatment`, once
`_map_outcome_to_mend` returns a nonzero base (a failed/unmended-tier outcome still mends 0
regardless of power), `mend_amount += int(treatment.mend_intensity_multiplier *
power_intensity)` — strictly before `mend_wound()`, whose never-to-full fraction cap and
`max_health` clamp (ADR-0156) remain the final, untouched word on what actually lands. At the
field's default 0 (every pre-#3391 row), the added term is exactly 0 — byte-identical to
before. Dispel's sibling power leg is `TechniqueRemovedCondition.cure_power_multiplier` — see
"Dispel / Cleanse" in `world/magic/CLAUDE.md`.

### Technique morale effect (#4619, ADR-4619-A) [BUILT & WIRED]

A technique can shake the morale of the enemies it lands on, by its own authored amount.

**Model:** `TechniqueMoraleEffect` (`models/techniques.py`) is a one-to-one payload row on
`Technique` (`related_name="morale_effect"`, read through `Technique.cached_morale_effect`).
Its columns live on `AbstractMoraleEffect`, shared with the draft copy
`TechniqueDraftMoraleEffect`: `minimum_success_level`, `base_morale`,
`morale_intensity_multiplier` and `morale_per_extra_sl`. `clean()` refuses a row whose three
amounts are all zero. There is no prose on the row.

**Formula:** `AbstractMoraleEffect.compute_morale(effective_power, success_level)` scales the
way a damage profile does (`_scale_by_power_and_sl`): the base, plus the power multiplier
times the cast's effective power (rounded down), plus the per-extra-level step for each
success level above the minimum. A cast below `minimum_success_level` shakes nobody.

**Who is shaken:** enemies only. `CombatTechniqueResolver._apply_morale` runs after damage
and conditions, reads the cast's existing check result (no new roll), and skips an opponent
that is not active, is not an `ENEMY` by `CombatOpponent.allegiance`, or is charmed
(effective allegiance `ALLY_OF_CASTER`). A mindless tier takes the `SpectacleConfig`
`mindless_percent` share (`combat.morale.mindless_share`; an amount of 0 stays 0, a positive
amount never rounds to 0). A ward bounce returns before this step, so a bounced cast shakes
nobody. The resolution carries the result as `CombatTechniqueResolution.morale_shifts`
(one `SpectacleShift` per opponent whose morale state changed).

**Enemy-only targeting:** a morale row makes a technique hostile (`is_technique_hostile`),
counts as specified (`technique_is_underspecified`), and derives an ENEMY relationship
(`derive_target_relationship`, `technique_relationship_is_ambiguous`), so a morale-only
technique is aimed at an opponent. The effect sentence adds "Shakes morale."

**Authoring:** the Technique admin has a `TechniqueMoraleEffectInline` (one row at most).
The builder takes `MoraleEffectSpec` on `TechniqueDesignInput.morale_effect`, priced per point like
damage: `payload_base_cost + (base_morale + morale_intensity_multiplier * intensity) *
damage_unit_cost` on the "Morale effect" line (no new budget column);
`build_technique` writes the row before the payload caches are cleared. The draft workbench
carries `TechniqueDraftMoraleEffect` through `set_draft_morale_effect` /
`clear_draft_morale_effect` and `draft_to_design`.

**Power valuation:** `_morale_valuation` (`services/technique_power_eval.py`) values the row
as an ESTIMATE: the expected morale over the matchup bands, capped at one break (the distance
from the default 70 to the break threshold 25, 45 points), as that share of one opponent's
round of reference incoming damage. It is a control-kind payload valuation. Both this
formula and the builder price (per point, like damage) are tuning values.

**Cache:** writers of the row call `invalidate_technique_payload_caches`; the prefetch is in
`technique_payload_prefetches` and `_PAYLOAD_CACHE_ATTRS`.

**Known gaps:** no narrated line for a technique's morale shift (players see only the
opponent's state chip); no vow added effect can carry morale.

Proven by `src/integration_tests/test_shaking_morale_journeys.py`.

### Vow added effects: the payload seams (#4581, ADR-4581-A) [BUILT & WIRED]

A covenant vow can add staff-authored payload to a technique cast (`VowAddedEffect` and its
children, see `docs/systems/covenants.md`'s "Vow added effects"). The magic side of that is
three additions to the shared payload seams plus one vocabulary change; there is no parallel
apply path.

- **`TechniqueFunction` gained `STRIKE` and `MEND`** (now 15 values). They are the function
  tags a vow row can key on for a plain attack or a plain mend. The members are choices on
  `VowAddedEffect.function`, `CovenantRoleTechniqueSpecialty.function`,
  `TechniqueFunctionTag.function` and `CompanionAbilityFunctionTag.function`, so migration
  `0281_vow_added_effects` carries choices-only `AlterField`s for the last three (with the
  `Situation.TARGET_IS_BOSS` ones on the perk situation and rung) and the OpenAPI enum
  (`frontend/src/generated/api.d.ts`, `src/schema.json`) changed.
- **`apply_technique_conditions`** gained `severity_bonus: int = 0` and
  `duration_bonus: int = 0`. The severity bonus is added to every non-team-lane row's computed
  severity; the duration bonus is added to a row's duration when it has one. A team-lane row
  ignores both (its severity is priced against the landing target and the lane is bounded).
  It already took `applied_condition_rows=` (#1582), which a vow row's children use.
  Since #4822 the caster's condition severity and duration modifiers (technique-scoped
  `ModifierTarget`s) apply to the technique's own rows in combat, scene casts and passive
  techniques. Since #4823 they arrive through a new `target_bonus: Callable[[ObjectDB],
  tuple[int, int]] | None = None` argument, which the call sites pass as
  `TechniqueConditionBonus.for_cast(sheet, technique).for_target` (`world/mechanics/effect_targets.py`),
  so an opponent scope reads who each condition lands on; it is added to the flat bonuses per
  target, and a team-lane row ignores it. `bonused_severity` / `bonused_duration` floor a negative
  bonus at 1 and leave a row with no duration without one. See `mechanics.md` "Technique effect
  scopes" and "Opponent scopes".
- **`remove_technique_conditions`** gained `removed_condition_rows: Iterable | None = None`;
  `None` reads `technique.removed_conditions` as before. Rows are anything exposing
  `condition`, `target_kind`, `minimum_success_level`, `remove_all_stacks` and
  `cure_power_multiplier`. The caster still rolls the cure check.
- **`apply_technique_treatments`** gained `treatment_rows: Iterable | None = None` (rows
  exposing `treatment_template`, `target_kind`, `minimum_success_level`; the caster stays the
  helper). It also now **skips a target with no `CharacterSheet`** (an NPC opponent) instead of
  raising `DoesNotExist` mid-round. It still raises for a sheetless caster.
- **`render_payload_clauses(*, applies, removes, damage, treatments) -> list[str]`**
  (`services/technique_effects.py`) renders the payload clauses in the order a technique
  sentence reads them, "Deals ...", "Applies ...", "Strips ...", "Treats ...". Both
  `render_technique_effect_sentence` and a vow row's plain-words summary call it, so the two
  cannot drift. `condition_payload`, `damage_payload` and `treatment_payload` lost their leading
  underscore (they are shared now); every technique sentence is byte-identical.
- **`validate_inert_removal_knobs(row)`** (`models/techniques.py`) is the removal-row knob check
  lifted out of `TechniqueRemovedCondition.clean` so `VowAddedEffectRemovedCondition` shares it.

Callers: `CombatTechniqueResolver._apply_conditions` and `_resolve_and_pose_cast` hand a vow
row's children through `world.covenants.added_effects.apply_vow_effect_payloads`, which calls
these three seams per fired row with that row's bonuses and children: every row's conditions
and treatments first, then every row's removals. Both callers call it after the technique's
own treatments and before the technique's own removals, so the cast order is: technique
conditions, thread perk conditions, technique treatments, vow conditions and treatments, vow
removals, technique removals. Every treatment still runs before any removal, so a removal
never strips the wound a treatment in the same cast was going to mend.

### Effect Palette (#1584) [BUILT & PROVEN]

Nine castable effects seeded idempotently by `ensure_effect_palette_content()`
(`src/world/magic/effect_palette_content.py`). Each effect is a full technique +
condition + flow + trigger bundle wired via `get_or_create` throughout. The entry
point calls all nine sub-builders:

| Effect | Condition name | Handler / mechanism | Note |
|--------|---------------|---------------------|------|
| Summon Spirit | Summoning | `summon_ally_on_condition` adapter → `summon_ally` | CONDITION_APPLIED; creates an ALLY `CombatOpponent` (ADR-0059) |
| Aegis Field | Aegis Field | `absorb_pool` (priority 10) | DAMAGE_PRE_APPLY; mutation-only; overflow lands |
| Mirror Ward | Mirror Ward | `reflect_damage` (priority 20) | DAMAGE_PRE_APPLY; mutation-only; bounces via `bypass_pre_apply` |
| Phase Step | Phase Step | `blink_dodge` (priority 30) | DAMAGE_PRE_APPLY; mutation-only; outside an NPC attack, avoids the hit and lands her on her dodge plan (else she stays); against an NPC attack it is a dodge source instead (#4676) |
| Phase Jump | Phase Jump | `move_position_on_condition` adapter | CONDITION_APPLIED; **runtime destination wired for combat, #2206** |
| Barricade | Barricade | `create_obstacle_on_condition` adapter | CONDITION_APPLIED; **runtime destination wired for combat, #2206** |
| Ghostform | Ghostform | intangibility category only (`grants_intangibility=True`) | `ConditionCategory`; holds no ground via `is_intangible`, protected by a severity-scaled Physical resistance row, stays targetable (#4742) |
| Earthmeld | Earthmeld | intangibility category only (1-round duration) | `ConditionCategory`; as Ghostform |
| Force Grip | Force Grip | `move_position_on_condition` adapter (ENEMY target) | CONDITION_APPLIED; **runtime destination wired for combat, #2206** |

**Runtime destination selection (#2206 — supersedes the old placeholder-destination
follow-up note):** Phase Jump, Barricade, and Force Grip still embed
`destination_position_id=0` at seed time (`ensure_effect_palette_content()`), but that
value is now only ever a fallback — for **combat**, the player picks a real position at
declaration time. `CombatRoundAction` carries three nullable FKs to `areas.Position`:
`cast_destination` (Phase Jump / Force Grip — single point) and `cast_position_a`/
`cast_position_b` (Barricade — an endpoint pair). `resolve_cast_position_params`
(`world/combat/services/`) validates the declared position(s) against the encounter's
own battlefield room and the technique's `reach`/`reach_hops` at declaration; a foreign-room
position or a half-supplied pair is rejected outright. `position_target_shape(technique)`
(`services/targeting.py`) classifies which shape (`pair`/`single`/`none`) a technique's
effects consume, by walking its applied conditions' reactive-trigger flow steps for a
`create_obstacle_on_condition`-family (pair) or `move_position_on_condition`-family
(single) handler; this is exposed on available combat actions
(`actions/player_interface.py` → `RoundActionSerializer.position_target_shape`) so the
frontend picker knows whether to collect one point or two. See
[combat.md](combat.md#choosing-a-destination) for the rules. The wiring includes the shared-conditions root-cause fix
(`_stamp_cast_positions` stamps the FKs onto the `ConditionInstance` before
`CONDITION_APPLIED` fires, replacing the old post-hoc `_apply_position_params_to_instances`
helper and also fixing the non-combat live path). **Non-combat web casting still has no
position picker** — telnet's `position=`/`first= second=` grammar (#2019,
`commands/combat.py`) is the only non-combat-web-adjacent entry point today, and that
grammar is what #2206 made actually reach validation/persistence in combat.

**Handlers and adapters** (`src/world/magic/services/effect_handlers.py`):

| Function | Kind | Purpose |
|----------|------|---------|
| `move_position(*, payload)` | direct handler | Move bearer's `ObjectDB` to a target `Position` |
| `create_obstacle(*, payload)` | direct handler | Create a blocking `Obstacle` at a target `Position` |
| `absorb_pool(*, payload)` | reactive handler (prio 10) | Drain `absorb_remaining` buffer; sets `payload.amount=0` when fully absorbed; overflow lands |
| `reflect_damage(*, payload)` | reactive handler (prio 20) | Pay `reactive_anima_cost`; resolve attacker from `payload.source.ref`; bounce via `bypass_pre_apply`; set `payload.amount=0`. A bounced hit on a character has the consequences of any blow and names who reflected it (#5664) |
| `blink_dodge(*, payload)` | reactive handler (prio 30) | Steps aside while `DODGE_ROLL_ACTIVE`; else pay `reactive_anima_cost`, land on the dodge plan if any, set `payload.amount=0` |
| `strike_back(*, payload, instance)` | direct read at the damage seam (#4584) | Not a flow handler: `_answer_with_strike_backs` in `Blow` (`combat/services/damage/blow.py`) calls it for each instance `retaliating_instances` finds on a PC bearer, right after `DAMAGE_APPLIED`. Pay `reactive_anima_cost`; deal `retaliation_damage` to the `CombatOpponent` that struck (typed, counted as the payer's threat); lay `retaliation_condition` with the ward's source as its source. Never strikes a PC |
| `summon_ally(*, payload)` | direct handler | Create a `CombatOpponent` with `allegiance=ALLY`, `summoned_by=caster` |
| `move_position_on_condition(*, payload, destination_position_id)` | CONDITION_APPLIED adapter | Thin wrapper → `move_position` |
| `create_obstacle_on_condition(*, payload, ...)` | CONDITION_APPLIED adapter | Thin wrapper → `create_obstacle` |
| `summon_ally_on_condition(*, payload, threat_pool_name, ...)` | CONDITION_APPLIED adapter | Bridges `ConditionAppliedPayload` (`.target` as bearer/caster) → `summon_ally` |
| `init_absorb_buffer(*, payload, buffer)` | CONDITION_APPLIED handler | Seeds `ConditionInstance.absorb_remaining` when a barrier lands. The trigger stands on the bearer and fires for every condition she takes, so the handler fills only a condition whose own `reactive_triggers` run it |

**Once-only wards and markers end after a successful fire (#4584).** An `UNTIL_USED`
condition is spent through `spend_condition_use` (`world/conditions/services.py`): `reflect_damage`,
`blink_dodge` and `strike_back` spend their ward after a successful fire (a fizzle is not a
use), `absorb_pool` ends an `UNTIL_USED` barrier after its first soak through the full
teardown (a lasting barrier keeps today's drain-to-zero behavior), and each `*_on_condition`
adapter (`move_position_on_condition`, `force_move_target_on_condition`,
`create_obstacle_on_condition`, `create_zone_hazard_on_condition`,
`raise_rampart_on_condition`, `summon_ally_on_condition`) spends its marker through
`_spend_marker` on normal exit of its effect, not on error. A condition staff give a lasting
duration is never spent by use.

**Strike-back has no seeded bundle (#4584).** There is no `ensure_strike_back_content`, no
strike-back flow, step or trigger row: the read is hard-coded at the damage seam and staff
author only the condition. The knobs are the `ConditionTemplate` fields `retaliation_damage`,
`retaliation_damage_type` and `retaliation_condition` (plus `reactive_anima_cost` and the
duration). Pairing `retaliation_condition` with a `forces_attack_on_source` condition makes
striking the ward mean facing its caster. Known gap: only a fizzle is narrated; a successful
strike-back moves the NPC's health with no line saying why.

**Reactive interceptor cost pattern** (ADR-0060):

- `ConditionTemplate.reactive_anima_cost` — anima spent per fire; can't pay → fizzle,
  attack lands.
- `ConditionTemplate.upkeep_anima_per_round` — drained each round by
  `drain_reactive_upkeep` on `COMBAT_ROUND_STARTING`.
- All three reactive handlers are **mutation-only** (no `CANCEL_EVENT` child step).
  A `CANCEL_EVENT` child fires unconditionally — even on the fizzle path — so an
  unaffordable defense would still cancel the attack. That bug was caught and fixed
  by the reactive E2E tests (#1584 Task 16).
- **Payer rule (#2208, ADR-0118):** both cost paths debit
  `ConditionInstance.source_character`, falling back to the bearer (`target`) when
  unset. `_try_spend_reactive` (fire cost) and `drain_reactive_upkeep` (round upkeep,
  per-participant) both resolve the payer this way — an ally ward strains its caster,
  never the ally wearing it; an upkeep payer who can't afford the round cost causes
  the ward to lapse (row deleted, `Trigger` rows cascade). Self-cast wards are
  unchanged: `source_character` already equals the bearer.

**Ally + party ward variants (#2208):** each of the three reactive-defense
`ensure_*_content()` builders above (Aegis Field / Mirror Ward / Phase Step) also
seeds an ALLY-single and an ALLY-`FILTERED_GROUP` (party) Technique variant, reusing
the exact same `ConditionTemplate`/triggers/flow as the self variant — no new
ConditionTemplates, triggers, or flows.

| Technique | Variant of | `target_kind` / `target_type` | Castable | `anima_cost` |
|-----------|------------|-------------------------------|----------|---------------|
| Aegis Ward | Aegis Field | ALLY / SINGLE | in or out of combat (existing ally-target seam) | 2 |
| Aegis Communion | Aegis Field | ALLY / FILTERED_GROUP | out-of-combat party preparation | 4 |
| Mirror Vigil | Mirror Ward | ALLY / SINGLE | in or out of combat | 2 |
| Mirror Communion | Mirror Ward | ALLY / FILTERED_GROUP | out-of-combat party preparation | 4 |
| Phase Guard | Phase Step | ALLY / SINGLE | in or out of combat | 2 |
| Phase Communion | Phase Step | ALLY / FILTERED_GROUP | out-of-combat party preparation | 4 |

Party (`Communion`) variants pay 2x the single variant's `anima_cost`. The
`FILTERED_GROUP` party route is deliberately **out-of-combat only** — casting a
party ward mid-encounter (in-combat party AoE) was not built; the reserved slot on
the technique-target join table remains unused for that case. `FILTERED_GROUP`
targeting is the benign, consent-free route per ADR-0045 (non-hostile group casts
don't need per-target consent the way hostile multi-target casts do).

### Resonance Gain Surfaces (Resonance Pivot Spec C)

`GainSource` (`world/magic/constants.py`) discriminates which typed source FK is
populated on a given `ResonanceGrant` row (the universal audit ledger: one row
for every grant, with its source). Current values:

- `POSE_ENDORSEMENT` / `SCENE_ENTRY` — peer endorsement of a pose/scene-entry (#1138).
- `ROOM_RESIDENCE` — room residence trickle. Live end-to-end via a declare→tag→tick loop
  (#2036): `SetPrimaryHomeAction` declares `CharacterSheet.current_residence`,
  `tag_room_resonance`/`untag_room_resonance` tag the room's aura, `residence_trickle_tick()`
  writes a `TrickleAccrual` row daily for the tagged∩claimed intersection (since #5308 it grants
  nothing itself, so this `GainSource` is legacy: only ledger rows from before that change carry it); approval
  gives a new character an apartment room as their home where their Beginning has a site (#5819,
  `docs/systems/apartments.md`), so the gate is reachable with zero manual player step. A
  Sanctum's Ritual of Homecoming writes the same `LocationValueModifier` row shape onto its own
  room, so a resident Sanctum owner trickles from Homecoming growth as an intentional emergent
  synergy — see `world/magic/CLAUDE.md` "Residence declaration + room aura tagging" for detail.
- `OUTFIT_TRICKLE`: outfit presentation trickle (see `docs/architecture/items-fashion-mantles.md`). Since #5308 the daily tick writes `TrickleAccrual` rows instead, so this `GainSource` is legacy and only older ledger rows carry it. `outfit_item_facet` is PROTECT and a removed facet is soft-removed (`ItemFacet.removed_at`), so the history survives a sacrificed item or a stripped facet (#4461).
- `TRICKLE_HARVEST`: what an anima ritual with a partner turned the waiting `TrickleAccrual` rows into (#5308): one grant per resonance, grown by the ritual's bonus check for that resonance's affinity. Discriminator-only (no typed source FK), accelerated and earn-rate scaled like the trickles it replaces, caller-rolled, not a deed, and earns no pledge favor.
- `MARKED_ACT`: a gain her player marked on a pose or journal entry by pointing it at a recorded act (#5327).
  Discriminator-only (no typed source FK; the `RecordedAct` row holds the link back to the grant through
  `marked_grant`), in the rolled, rate-scaled, deed and Compulsion-indulging sets and never accelerated.
- `STAFF_GRANT` — manual staff grant.
- `SANCTUM_WEAVING` / `SANCTUM_OWNER_BONUS` / `SANCTUM_DISSOLUTION_RECOVERY` —
  Sanctum income and dissolution recovery (Plan 4).
- `PROJECT_CONTRIBUTION` — flat resonance per contribution to a project whose
  `ProjectKind` has opted in (#2038). `ProjectKindResonanceAward`
  (`world/projects/models.py`) is a staff-authored per-kind opt-in table
  (`kind` unique, `resonance_award_amount`; a missing row or amount 0 means the
  kind doesn't pay out — fail-closed, no `add_contribution` behavior change).
  Seeded today: only `ORGANIZATION_CAPABILITY` → 5 (`ensure_project_kind_resonance_awards`,
  `world/projects/seeds.py`, `project_resonance` cluster). The payout hook,
  `_maybe_grant_project_contribution_resonance` (`world/projects/services.py`), runs
  at the end of every `add_contribution` call regardless of `ContributionKind`;
  it reads resonance off `Project.resonance` (the typed source FK is
  `ResonanceGrant.source_project`, `PROTECT` since #4464: the shape constraint requires it,
  and a project is retired by `status`, never deleted) and is exception-guarded so a payout failure
  never rolls back the contribution itself. Uncapped by design — every
  contribution to an opted-in project's kind pays out again.
- `ENTRY_FLOURISH` — see "Entry-Flourish Declaration" above.
- `DRAMATIC_MOMENT` — see "Dramatic Moment Tagging" above.
- `STYLE_PRESENTATION` — style presentation endorsement (#1152).
- `MISSION_REWARD` — mission deed rewards; see "Aura Drift (#1737)" below.
- `MISSION_REPORT` — mission-report style payout (#1753); discriminator-only
  (no typed source FK, like `STAFF_GRANT`).
- `STAKE_REWARD` — stakes-contract WIN reward line (#1770 PR3); discriminator-only,
  provenance on the stories side (`StakeOutcome` + `StakeRewardLine`); see
  `docs/systems/stakes.md`.
- `DISTINCTION` — a distinction's authored `DistinctionResonanceGrant` flat seed
  (#1834); typed source FK `source_character_distinction`. See "Distinction → Resonance
  (#1834)" in `docs/systems/distinctions.md` for the model + reconcile/accelerator services.
- `DRIFT_CORRECTION` - the target side of a drift correction conversion (#4733); no typed source
  FK (`res_grant_drift_correction_shape`), never accelerated, not a deed. See "Drift correction".

**Telnet visibility (#2032).** Balances were earnable/spendable via telnet (pulls, imbuing,
sanctum weaving) but had no telnet surface showing `CharacterResonance.balance` at all. Two
read-only faces now expose it, both reading the same handler/service the web uses (no parallel
query pipeline):
- `sheet/magic` (`commands/account/sheet_sections.py`) — a `Resonance:` block listing every
  claimed resonance's balance + lifetime earned, built by
  `_build_magic_resonances` (`world/character_sheets/serializers.py`), which reads
  `character.resonances` (`CharacterResonanceHandler`, the cached identity-mapped accessor —
  not a fresh query). Folded into `MagicSection.resonances` so telnet and the web Magic tab
  share one data path.
- `resonance` (`commands/resonance.py`, key `resonance`) — bare `resonance` reuses
  `_build_magic_resonances` for the same balance listing; `resonance history [<name>]` shows
  the caller's last 10 `ResonanceGrant` rows (newest first, source label via
  `get_source_display()`), optionally narrowed to one claimed resonance, via
  `resonance_grant_history_for_sheet` (`world/magic/services/gain.py`) — mirrors
  `ResonanceGrantViewSet`'s `-granted_at` ordering.

`ACCELERATED_GAIN_SOURCES` / `NON_ACCELERATED_GAIN_SOURCES` (`world/magic/constants.py`,
ADR-0041) partition every `GainSource` member (a total-classification test enforces this):
perception/presence-driven sources a character actively performs to be seen (`POSE_ENDORSEMENT`,
`SCENE_ENTRY`, `ENTRY_FLOURISH`, `DRAMATIC_MOMENT`, `STYLE_PRESENTATION`, `OUTFIT_TRICKLE`,
`ROOM_RESIDENCE`, and since #5308 `TRICKLE_HARVEST`) are scaled up by `distinction_earn_rate_for` (a character's summed
`DistinctionResonanceGrant.earn_rate_bonus_per_rank`) in `grant_resonance` before the amount is
written; authored/system sources (`STAFF_GRANT`, `MISSION_REWARD`, `MISSION_REPORT`,
`STAKE_REWARD`, `PROJECT_CONTRIBUTION`, the three `SANCTUM_*` sources, `ANIMA_RITUAL`
(#5181) and `MARKED_ACT` (#5327; neither is witnessed) and `DISTINCTION`
itself — accelerating a distinction's own seed grant would be circular) are never accelerated.

The same `ACCELERATED_GAIN_SOURCES` gate also drives the reverse distinction link (#2037):
after an accelerated-source grant lands, `grant_resonance` calls
`check_distinction_rank_thresholds(character_sheet, resonance)`
(`world/magic/services/distinction_resonance.py`), which ranks up **held** distinctions whose
authored `DistinctionResonanceRankThreshold` (`world/magic/models/grants.py`) at exactly
`current_rank + 1` is crossed by the new `lifetime_earned` — looping to a fully caught-up
final state per grant, exclusion conflicts logged and skipped, and the whole check
failure-isolated (`logger.exception`) so the resonance grant itself always stands.
`DISTINCTION`-source seeds never trigger it (feedback-loop guard). Details:
`docs/systems/distinctions.md` "Reverse direction".

### Lessons roll for bonus development points (#4456, ADR-4456) [BUILT & WIRED]

A weaving lesson (`accept_thread_weaving_unlock`, `services/threads.py`) and a taught Gift unlock
(`spend_xp_on_gift_unlock`, `services/gift_acquisition.py`) keep their fixed XP price (doubled outside
the character's Path, ADR-0053) and charge it at the unlock. After the unlock row is written, each calls
`award_lesson_bonus(learner, activity, *, teacher, label) -> LessonBonus` (`services/lesson_bonus.py`)
inside the same transaction and returns a `LessonPurchase(receipt, bonus)`. The roll never touches the
XP price.

| Surface | Purpose |
|---|---|
| `MagicActivity.THREAD_WEAVING`, `GIFT_LEARNING` | The two lessons. Staff map magical skills to each in `MagicActivitySkill`; those skills are the roll's terms and the recipients of the points. |
| `LessonOutcomeAward` (`models/training_outcome.py`) | Staff table, an `OutcomeTierAward`: `bonus_development_points` per roll result. A result with no row awards 0. Not `TrainingOutcomeAward`: its multiplier scales the action points a learner invests, and a lesson invests none. Starts empty. |
| `GiftAcquisitionConfig.lesson_difficulty_level` | The roll's difficulty level (0 = none). The teacher lowers it by their rating over `training_teacher_skill_divisor`, as in technique training. |

`award_lesson_bonus` rolls nothing and awards nothing when no skill is mapped to the activity, when
there is no teacher tenure (a Gift unlock bought alone is not a lesson), or when the "Technique
Training" check type is not authored; it never refuses the purchase. Otherwise it rolls
`perform_check` with that check type and the mapped skills as terms (no effort level, so the roll
develops nothing), reads the tier's `LessonOutcomeAward` through `nearest_tier_row`, and splits the
points across the mapped skills by weight: each skill's share rounded down, the heaviest skill taking
the leftover so the total is exact. Each share goes through `award_development_points` (source
`TRAINING`, reason `SYSTEM_AWARD`, the lesson named in the description), so rate modifiers and the
skill-cap notes apply. A teacher with no character gives no rating help. `lesson_bonus_clause(bonus)`
builds the sentence a player reads, and "" when nothing was awarded. A mapped skill the check type
also weights counts once in the roll, at the larger of the two weights (`_roll_terms`), for the
teacher's help as for the learner's roll; the points still go by the mapped weights.

`AcceptThreadWeavingOfferAction` and `PurchaseGiftUnlockAction` append that sentence to their message and
carry `bonus_development_points` in `data`. The web answers (`POST /api/magic/teaching-offers/{id}/accept/`
and `POST /api/magic/gift-unlocks/purchase/`) carry `message` and `bonus_development_points`;
`AcceptTeachingOfferSerializer.create` returns an `AcceptedTeachingOffer` (the unlock row, the action's
message and its bonus) so the view holds no per-request memo (ADR-0260), and `AcceptOfferDialog` shows the
message as a toast. Telnet `learn gift <id>` names no teacher, so only the API route rolls a Gift lesson.
Required content lists `lesson-outcome-awards` (tiers with no row); the mapping of the two activities is
listed by the existing unmapped-activity row.

### Affinity skills and the bonus resonance check (#5308, ADR-5308) [BUILT & WIRED]

Three Magic skills belong to the three affinities: Villainy to Abyssal, Heroism to Celestial and
Reflection to Primal. (The Primal skill Reflection is not the Reflection pose or the Reflection creation
step.) Every earned resonance gain rolls one bonus check with the skill of the affinity being earned, and
every pull and kindled cast rolls one with the skill of the affinity being spent. Anyone can earn any
affinity; a trained character earns more and gets more from spending it. Nothing is seeded: until staff set
`ResonanceGainConfig.bonus_check_type`, every gain pays its plain amount and every pull is worth 100 percent.
The Required content page lists four tuning gaps (`resonance-bonus-check`, `resonance-check-awards`,
`affinity-skills`, `resonance-gain-source-stats`) while the check type, an award per outcome tier, an active
skill per affinity or a stat per source with no roll of its own is unset.

| Model or field | Purpose |
|---|---|
| `Affinity.skill` | One-to-one to a Magic `Skill` (`related_name="affinity"`, `limit_choices_to=MAGIC_SKILL_CHOICES`). Added to the bonus check of every gain or spend in that affinity. `Affinity.clean` refuses a skill a casting style, technique, magical activity, ritual, combat style or the harvest roll already adds; `MAGIC_PICKER_SKILL_CHOICES` and `RitualCheckConfig.clean` refuse an affinity's skill from the other side, so no roll counts one skill twice. Named in no code (ADR-4450): reached only through this field. |
| `Affinity.spend_worth_floor_percent` | The least a pull or kindled cast of that affinity is worth, whatever the check rolls (0 sets no floor). |
| `ResonanceGainConfig.bonus_check_type`, `bonus_difficulty_level` | The check and its difficulty level. `clean()` requires a check type weighing exactly one stat, so the act's stat can stand in for it. Blank turns the whole mechanism off. |
| `ResonanceCheckAward` (`models/resonance_check.py`) | Staff table, an `OutcomeTierAward`: `gain_bonus_percent` (default 0) grows a gain and `spend_worth_percent` (default 100) sets a pull's worth, per roll result. A result with no row adds 0 and is worth 100; a result above Critical Success with no row reads the nearest lower success tier's (#5381). |
| `ResonanceGainSourceStat` | One row per `GainSource` (unique): the stat the bonus check rolls for a source whose act made no roll of its own. A source with no row rolls the check type's own stat. The row's name in the admin is the source's label, such as "Marked act", not its key. |
| `ResonanceGrant.bonus_outcome`, `bonus_percent` | What the check was and what it added to this gain; the recorded `amount` already includes it. The ledger serializer serves `bonus_percent` and `bonus_outcome` (the tier's name), `resonance history` prints "+15 (Kindled deed, +50% from Villainy)" when `bonus_percent` is above 0, and the admin list shows `bonus_percent`. |
| `TrickleAccrual` (`models/trickle.py`) | One day's waiting trickle (see "Trickles wait for the anima ritual" below). |
| `PoseResonanceReach` (`models/endorsement.py`) | The resonance a pose reaches for; one per pose (see "Reaching" below). A pose that points at an act writes none: it is a mark. |
| `RecordedAct`, `RecordedActSuggestion` (`models/recorded_act.py`) | One act a player character took, and the resonances situations suggested for it, waiting for her player to mark it (see "Recorded acts and marks" above). |
| `WeeklyMarkReturn` (`models/gain_config.py`) | Staff table: what percent of the next mark pays once she has gained at least `gained_at_least` from marks this game week. No rows reduces nothing. |
| `Affinity.gain_fatigue` | What one gain in this affinity's resonance costs whoever pays for it, in fatigue; 0 charges nothing. Its own column: `ritual_partner_fatigue` is signed and about the ritual. |
| `PoseEndorsement.awaiting_acceptance` | True while a witness's proposed resonance waits for the poser, the scene's GM or staff to accept it; settlement skips the row. |
| `ResonanceGrant.nullified_at`, `nullified_by` | Set when staff or the scene's GM undid the gain (`undo_resonance_grant`); the ledger row stays. A constraint allows `nullified_by` only with `nullified_at`. |
| `AnimaRitualPerformance.outward_bonus_outcome`, `outward_bonus_percent` | The bonus check result held with the pending outward amount. |

**The roll** (`services/resonance_checks.py`). `act_stat(check_type, extra_traits=())` returns the
heaviest STAT trait an act's own roll weighed (ties to the lowest trait row). It reads the rows on the
check type and the call-time terms the roll added. A magic check carries its Path's stats as terms and
none on its check type (#5394), so a caller that holds a `CastCheck` passes its `extra_traits`.
`roll_gain_bonus(sheet, affinity, *, source,
stat=None) -> GainBonus` rolls `bonus_check_type` through `perform_check` with `stat_override` (the passed
stat, else the source's `ResonanceGainSourceStat`, else none) and `extra_traits=(ExtraTraitTerm(affinity.skill,
1),)` and no effort level, so it develops nothing, then reads `ResonanceCheckAward.gain_bonus_percent` for the
outcome. `roll_spend_worth(sheet, affinity, *, stat=None) -> int` rolls the same check and returns the
award's `spend_worth_percent` (100 with no row) held up to the affinity's floor; with no check type it
returns 100 with no floor. `roll_imbue_bonus(sheet, affinity) -> GainBonus` (#4456) rolls the same
check for a Rite of Imbuing: no act stat and no source, so the check type's own stat, with the paying
resonance's affinity skill added, and reads the same `gain_bonus_percent`. `GainBonus(outcome, percent)` and `NO_GAIN_BONUS` live in
`types/resonance_checks.py`. `worth_clause(worth_by_affinity)` builds the plain sentence "Your Villainy
check made it worth 130 percent." for every affinity whose worth was not 100, and "" when none changed.
Modifiers on the skill (an accent, a distinction) count even at zero training.

**Imbuing (#4456).** `spend_resonance_for_imbuing` rolls `roll_imbue_bonus(sheet, resonance.affinity)` once
per rite, after the action point charge and inside its transaction, and only when the amount is above 0.
The bonus is `amount * percent // 100` (rounded down) added to `thread.developed_points` beside the
amount. It only ever adds, since a result with no award row adds 0. The thread's row for the paying
resonance records only the amount poured, never the bonus, and the bonus raises the level like any other
development point (perk points follow levels). `ThreadImbueResult.developed_points_added` is the total
the thread gained; `bonus_developed_points` and `bonus_percent` carry the share (the percent is 0 when
the share rounds to no point), and `bonus_line` is `gain_bonus_clause(...)` for it. `ImbueAction` puts
`bonus_line` after the opening sentence (and after the crossing-requirement message), and a service-kind
rite of imbuing adds it to "You perform ...", so a gain and an imbue read alike, and the web panel prints
that message. With `bonus_check_type` unset nothing rolls and every
imbue gives one thread point per resonance point. The action point cost stays flat.

**Three source sets** (`constants.py`; a total-classification test in `test_deed_classification.py`
guards that every `GainSource` is in exactly one):
- `GAIN_BONUS_EXEMPT_SOURCES` never roll: `STAFF_GRANT`, `SANCTUM_DISSOLUTION_RECOVERY`, `DISTINCTION`,
  `FALL_CONVERSION`, `DRIFT_CORRECTION`, `CORRUPTION_CLEANSING`, `CHARACTER_CREATION`, `EMBRACED_DEED`,
  `SUCCUMBED` and the two legacy trickle sources. `grant_resonance` raises `ValueError` if one is given a
  `gain_bonus`.
- `GAIN_BONUS_CALLER_ROLLED_SOURCES` (`KINDLED_DEED`, `ANIMA_RITUAL`, `TRICKLE_HARVEST`) pay several
  resonances from one act, so the caller rolls once per affinity and passes each result as `gain_bonus=`.
  With the check configured and no result passed, `grant_resonance` raises `ValueError`; with it off, the
  gain pays plain.
- `GAIN_BONUS_ROLLED_SOURCES` (every other earned source, including `COMPROMISE`, `WORSHIP_RITE`,
  `SINEATING`, the three Mire payouts and, since #5327, `MARKED_ACT`: one mark pays one resonance, so
  `grant_resonance` rolls it once with the act's own stat) are rolled inside `grant_resonance` for the resonance's affinity.
  A caller may still pass a result it rolled for an affinity, which is how a caller paying several
  resonances rolls once.

**In `grant_resonance`** the order is the distinction accelerator, the affinity earn rate, then the bonus:
`amount += amount * percent // 100`, so a gain never shrinks and a gain of 1 stays 1 under a small percent.
It takes `act_stat: Trait | None` (the stat of the act's own roll) and `gain_bonus: GainBonus | None`.
Callers that rolled pass their stat: kindled deeds (`award_kindled_deeds(act_check_type=)`, threaded from
reactions, scene actions, scene casts and missions through `award_scene_act(check_type=)`), worship rites
(`apply_rite_award(check_type=)`), Sineating (its own check type; the Sinner's parts roll once per affinity
they span) and the anima ritual (`RitualCheckConfig.stat`). A source with no roll behind it (a weekly pose
endorsement, a scene entry, a mission reward line, a project contribution, a combo discovery, a dramatic
moment, a style presentation) uses its `ResonanceGainSourceStat` stat. A kindled deed grows its grant by that percent, once per affinity, and the actor reads "You earned N Cruelty.
Your Villainy check added P percent." (the second sentence only when the percent is above 0 and the
affinity has a skill). A mark rolls once with the stat of the act it points at
(`recorded_act_stat(act)`: the stat the act stored, else `act_stat(act.check_type)`; else the stat staff set
for `MARKED_ACT`) and its line carries the same clause.

*The act stat of a magic check (#5394).* The terms of a roll are not kept by its check type, so each caller
that awards a magic check passes them on. `KindlingAct.extra_traits` carries them into
`award_kindled_deeds`, which reads `act_stat(check_type, act.extra_traits)`. `award_scene_act(...,
extra_traits=)` takes them from the scene cast and the scene action, `award_rolled` and
`award_for_technique_cast(..., cast_check)` from a combat cast, and `_award_clash_contribution(...,
cast_check)` from a clash. When the act is written down for a later mark, `_record_act` stores the stat
on `RecordedAct.stat` (`_term_stat`), and only when a term was a stat. A pull's worth check calls
`act_stat` over `PullActionContext.check_type` and `PullActionContext.extra_traits`, which
`cast_pull_context` and `pull_action_context` set from the `CastCheck`.

**Only an authored choice pays at once, and a resonance in her aura gives no exception (#5327).**
`kindled_resonances(..., include_named_unheld=True)` (set by `award_kindled_deeds` and the mission beat's
preview) appends each Celestial or Abyssal resonance that any active row names directly and the character
does not hold, evaluated by the rows that name it alone (a row for a whole affinity covers held resonances
only); a Primal resonance is never appended. Each entry carries `fed_*` from every row and `chosen_*` from the
chosen-deed rows (`CHOSEN_DEED_SITUATIONS`, `services/kindling.py`, which today is `MISSION_THEME`: she takes a
mission option that carries the theme, and choosing the option is her intent). Only `chosen_*` pays. This is
what ADR-5308 said of a resonance she did not hold, now true of every resonance: the owner ruled on
2026-11-27 that "there needs to be a measure of *intent* to gaining that resonance", and on the same day, of
Primal, "Getting it based on 'is surrounded' doesn't really make sense to me." The game cannot read intent
from a state, so intent is a choice the player declares: an authored choice, or a mark. The grant creates her
`CharacterResonance` row and runs the aura recompute and the pledge and threshold hooks as for a held one.
The "Resonances" panel, telnet `resonance kindled` and casts still read held resonances only.
`create_entry_flourish` no longer refuses an unheld resonance, `maybe_create_entry_flourish_offer`
opens an offer for a character who holds none, and `EntryFlourishOfferStaleError` is gone; the flourish rolls with
the stat staff set for `ENTRY_FLOURISH`. The web dialog lists every resonance, held ones first.

**Reaching** (`services/reach.py`, `models/endorsement.py`). A poser may name the resonance a pose reaches
for, held or not. `pending_reach_from(params)` reads `reach_resonance_id` and checks it before the pose posts
(`ReachError` for an unknown id), and `record_pending_reach(interaction, pending)` writes the
`PoseResonanceReach` after it posts, on first acceptance only, and tells the room the pose changed.
`resolve_reach_name(name)` resolves a telnet name without regard to case. Web: `reach_resonance_id` on the
pose body (`ReachFieldsMixin` on `PoseSubmitSerializer`); the interaction payload carries
`reached_resonance: {id, name} | null` and `endorsable_resonances` lists only that resonance for a reached
pose. Telnet: `pose/reach <resonance>=<text>` (`actions/definitions/pose_inputs.py`). A pose that also names an act
(`reach_act_id`) is a mark, not a reach: `pending_reach_from` asks for none and no `PoseResonanceReach` is written. `create_pose_endorsement(endorser, interaction, resonance=None)` pays the reached
resonance when the pose has one (`Interaction.cached_resonance_reach`), confirmed at once, since the author
named it; for a pose that reached for nothing it needs a resonance, any resonance at all (#5327), and saves the
row waiting for the poser to accept (see "Waiting picks" under "Kindled resonances"), and otherwise answers
"Which resonance? This pose did not reach for one." The endorse
action, `endorse pose <char> [#N] [confirm]` and `PoseEndorsementSerializer` take no resonance for a reached
pose. The weekly settlement grants the reached resonance as `POSE_ENDORSEMENT`, which rolls its bonus check
at settlement.

**Trickles wait for the anima ritual.** `residence_trickle_tick()` and `outfit_daily_trickle_for_character()`
write `TrickleAccrual` rows (`character_sheet`, `resonance`, `amount`, `source` from `TrickleSource`,
exactly one of `room_profile` and `outfit_item_facet`, `accrued_at`, `harvested_at`) with the same amounts and
matching rules as before and change no balance. `waiting_trickles(sheet) -> dict[int, int]` sums the rows with
no `harvested_at`; it is the only reading of them, and feeds `waiting_trickle` on each row of
`GET /api/magic/kindled-resonances/` and a "N waiting for your anima ritual" line in telnet `resonance kindled`. A
facet merge hands a dropped duplicate's accruals to the keeper. `harvest_trickles(sheet, bonus_for, *, ritual)`
(`services/ritual_bond.py`) runs from `apply_ritual_bond` on every ritual, success or failure: it locks the
sheet's waiting rows, sums them per resonance, writes one `TRICKLE_HARVEST` grant per resonance grown by the
bonus result for that resonance's affinity, stamps `harvested_at` on every row it covered and returns
`HarvestedTrickle(resonance, amount, bonus_percent)` entries, which `performer_ritual_line` names ("13 Ruin
waiting from your days arrived. Your Villainy check added 30 percent."). `gain_bonus_clause(affinity, percent)`
(`services/resonance_checks.py`) is the one phrasing of "Your Villainy check added 30 percent." (the affinity's
name when it has no active skill, empty at 0 percent) and is appended to every
told line that names a rolled gain: the kindled deed line, the ritual's Primal and outward sentences
(`RitualBond.primal_bonus_percent`, `outward_bonus_percent`) and harvest sentence, the partner-endorsement settle
line, the Sineating lines for both parties (`EarnedPart`, `SineatingResult.sineater_bonus_percent`), the Mire
purify, succumb-bonus and fall notices, a worship rite's action message (`RiteOutcome.resonance_bonus_percent`) and
a standoff ending's earned line. A rolled source whose acknowledgement names no amount (an entry flourish, a pose
endorsement's weekly settlement, a dramatic-moment tag the GM reads, project, mission and stake rewards, combo
discovery, sanctum absorption and the Compromise grant) shows its check only in the ledger (`resonance history`).
The ritual rolls one check per affinity across its Primal part, its outward part and the harvest, with its own stat, so two resonances of one
affinity share one result. The outward part that waits for the partner's answer is stored as the base amount
beside its result, and `_settle` grants it grown by that result with no second roll. `item_meaning` reads
accruals whether or not harvested, plus legacy `OUTFIT_TRICKLE` grants.

**Spending.** `spend_resonance_for_pull(..., worth_by_affinity=None)` rolls `roll_spend_worth` once for each
distinct paying affinity (stat from `PullActionContext.check_type`, new in #5308, the check the action rolls)
unless the caller already rolled that affinity, and scales every resolved effect's `scaled_value` and, for a
capability grant, its `capability_grant_value` by its payer's worth before the pull is persisted. The
distinction's folded flat bonus belongs to the pull as a whole and is not scaled; a burn is not scaled.
`ResonancePullResult.worth_by_affinity` returns the worths. `use_technique` rolls the cast resonance's
affinity once (`_cast_resonance_worth`), only when a pulled thread is paid by that affinity or the resonance is
kindled now, and puts the result on `PowerTermContext.resonance_worth_percent`, which
`kindled_cast_power_term` multiplies, and into the pull's `worth_by_affinity`, so a non-combat cast never rolls
an affinity twice. A social action's pull rolls its worth when it is paid, and since #3771 hands it to the cast
(`SocialPullRolls`, `use_technique(prior_worth_by_affinity=)`), which rolls none of those affinities again.
Previews (`preview_resonance_pull`, `cast_resonance_options`) show worth 100 and never roll.
`commit_combat_pull` now returns the `ResonancePullResult`; a pull declared on its own
(`actions/definitions/round_pull.py`) and the automatic defensive pull (`combat/services/auto_pull.py`) append
`worth_clause(result.worth_by_affinity)` to their "pulled" line. `TechniqueUseResult.worth_by_affinity` carries
the cast's own worth (one affinity, empty when nothing rolled), and the telnet standalone cast
(`actions/definitions/cast.py`) appends `worth_clause(...)` of it to the actor's "Your technique resolves." line,
and the web standalone cast carries the same sentence as `technique_result.worth_line` (blank when every worth is
100), which the cast card shows to the caster only, so the one roll that scaled the cast's pull and its
kindled power is told to the caster alone. Three paths roll the
worth and tell no one, because the only line the actor reads there is a scene-wide or round-wide pose or the
declaration's acknowledgement carries no outcome: a social action's pull (`_charge_social_pull` in
`scenes/action_services.py`, whose outcome line is the scene's), a combat cast's pull committed at declaration
(`CastTechniqueAction._commit_combat_pull`, `CombatRoundContext` and the clash path in `actions/player_interface.py`),
and the combat resolution of a cast's kindled term (round narration). A combat pull commits at declaration and the
cast resolves in a later step, so a combat cast with a pull rolls the pull's worth at declaration and its
kindled cast term at resolution: two rolls for one affinity, a deliberate deviation from the spec (ADR-5308).

**The settling rite.** `perform_settling_rite` settles `_conversion_target` before it rolls and adds the skill
of the affinity the conversion turns toward as an extra trait term; a rite with nowhere to turn adds none.
Its own grants stay exempt and take no second roll.

**Journeys and properties:** `integration_tests/test_affinity_skill_journeys.py` and
`integration_tests/fuzz/test_affinity_skill_properties.py`.

### Aura Drift (#1737)

`CharacterAura`'s stored `CharacterAuraShare` percentages are a write-through cache,
recomputed by `recompute_aura(character_sheet)` (`world/magic/services/aura.py`) on
**every** `grant_resonance()` call system-wide. The formula sums
`CharacterResonance.lifetime_earned` grouped by `Resonance.affinity` and normalizes to
percentages — deed history, not spendable balance, so spending resonance on pulls never
moves aura. No-op if the character has no `CharacterAura` row (not magically active) or
if total lifetime-earned resonance is 0 (leaves the existing stored values as-is).

`AuraAffinityThreshold` (`world/magic/models/aura.py`) is a small authored catalog
(affinity + threshold_percent + optional `discovery_achievement` FK). After each
recompute, `fire_aura_threshold_crossings` checks whether the drift crossed any
authored threshold and grants the linked achievement — mirroring the
`fire_variant_discoveries` discovery pattern (direct before/after check, not a Flows
event). Compound gates reuse the achievement's own `AchievementStatRequirement` rows.

Missions is the first deed source to grant morally-typed resonance:
`MissionOptionRouteReward.resonance` (author-set, required when `sink=RESONANCE`) flows
through `MissionDeedRewardLine.resonance` to the reward cron's `_grant_resonance`, which
calls `grant_resonance(..., source=GainSource.MISSION_REWARD)`. This closes the
RESONANCE half of `docs/plans/2026-05-18-missions-design.md` §13.3 (LEGEND_POINTS
remains a separate, still-open stub).

Note: `get_aura_percentages()`/`CharacterAffinityTotal` — unwired legacy code from
before `CharacterAura`'s stored-percentage mechanism existed — were removed in
#1739. `recompute_aura` never used them.

### Drift correction (#4733, slice 4 of #4672) [BUILT & WIRED]

**Vocabulary.** "Drift" here is resonance a character holds in a non-main affinity that has
grown past who they are (#5123): `drift_holdings` (`world/magic/services/drift.py`) reads
lifetime, not balance, so a streak whose points were already spent still counts, and
`DriftReading.excess_points` is the lifetime points of excess per affinity that atoning may convert. `AuraDrift` / `recompute_aura` (the section above) is the older, different sense:
the shift in the aura's stored percentages. Drift correction converts held drift into the
character's own resonances through deeds; it is separate from Fall and Redemption, which change
affinity. Drift correction reuses their pair rates (`AffinityInteraction.conversion_multiplier`).

**Deed classification.** `DEED_GAIN_SOURCES` / `NON_DEED_GAIN_SOURCES` (`constants.py`)
partition every `GainSource`; `test_deed_classification.py` fails when a member is in neither or
both. Deeds are the poses and scene entries others endorsed, entry flourishes, dramatic
moments, style presentations, mission rewards and reports, stake rewards, project
contributions, combo discoveries, worship rites, kindled deeds, `MARKED_ACT` (a gain her player marked on a pose or
journal entry, #5327), `ANIMA_RITUAL` (what an Anima ritual with a partner
earned, the Primal part at once and the outward part on the partner's endorsement; both #5181, #5280) and `SUCCUMBED` (a Sineater
chose to succumb to the Mire, and the player may reflect on it and atone). Passive trickles
(room residence, outfit, and since #5308 their `TRICKLE_HARVEST` by an anima ritual), staff grants, sanctum sources, distinction seeds, compromise, both
conversions (`FALL_CONVERSION`, `DRIFT_CORRECTION`) and the payouts of settling the Mire
(`MIRE_PURIFIED`, `SUCCUMB_BONUS`, `SINEATER_FALL`) are not deeds. Casting never counts. A new
`GainSource` member must be placed in one set.

Giving in to a Compulsion is narrower than a deed (#5177). The Compulsion lifts for the scene,
a little corruption is added and the give-in line is sent only for a grant whose source is in
`COMPULSION_INDULGING_SOURCES` (`constants.py`): today `KINDLED_DEED` (an authored choice she took) and
`MARKED_ACT` (#5327: her player marked a gain in that resonance), a resonance the character earned by their own
act. Acting alone no longer lifts it, because an act pays nothing by itself. A grant that lands from another
player, a GM or a cron (a settled pose endorsement, a scene entry, a mission reward) and `SUCCUMBED` do not
lift it.

**When an offer opens.** `grant_resonance` calls `open_or_extend_conversion_offer(grant)` after
the aura recompute. It does nothing unless all of these hold: the source is a deed; the
character has an aura with shares; the granted resonance's affinity is the aura's own; the
character holds convertible drift (drift with an authored conversion pair into the granted
resonance's affinity); and the character stands in a live scene. The scene is the one cached on
the grantee's current room at grant time (`get_active_scene`, which skips a Battle's backing
scene), not the scene the deed came from. A deed settled away
from a scene, such as the weekly pose-endorsement settlement, therefore opens no offer. This is
an accepted consequence, not an error. A finished scene cached on a room counts as no scene.

One `DriftConversionOffer` exists per character (unique constraint, #5124); it holds one
`DriftConversionCap` per target resonance. Each qualifying grant adds `amount x cap_percent
// 100` to that cap and is linked in `cap.grants`, which stops a grant counting twice. Only the
grant that creates the cap row is floored at 1, so a first small deed opens a usable cap while
later small deeds can add 0; a cap never exceeds `cap_percent / 100` of its linked deed points
plus that one point. A `cap_percent` of 0 opens no offer at all. `cap` is a snapshot: a later
change to `cap_percent` does not rewrite it. The offer row is locked with `select_for_update`
while a cap changes, and the cap is re-read from the table under that lock; if the rite
closed the offer before the lock, the grant retries once and opens a fresh offer.

**Notices.** A new offer or a new cap row sends a telnet-only line on commit
(`send_text_to_non_web`, after `transaction.on_commit`); web players read the open chance on the
sheet's aura card. A cap bump says nothing. A character holds one offer (#5124), open until the rite
spends it: it does not lapse when the scene ends, and a later deed in any scene extends it, so caps
merge per resonance (`DriftConversionOffer.scene` is where it first opened).

**The rite of settling (#5124).** `DriftCorrectionConfig` (singleton, pk 1, created lazily)
designates the rite (`rite` FK to `Ritual`) and the roll (`check_type` FK to `CheckType`,
`check_difficulty_level`), plus `cap_percent` and `disown_deed_percent` (75 to start; the share of a
disowned deed a full roll converts). The check type is deliberately not a `RitualCheckConfig`
sidecar, which needs a stat and a skill and looks up by ritual name. `DriftCorrectionOutcomeShare`
(an `OutcomeTierAward`) maps each `CheckOutcome` to `converted_share`, the fraction of each
reflection the rite carries out; `clean` keeps a better tier from carrying out less than a worse one.
The rite is ready when every tier at or below Critical Success has a share
(`outcome_tiers_without_a_share`); a tier above it with no share reads the nearest lower success
tier's (#5381, `docs/systems/checks.md`, "Outcome tiers and the lift").

A character writes **reflections** (`record_reflection`: a pose or a journal entry that names a kindled
deed, or the resonance unsettling them, and Embrace or Disown). Nothing settles without one:
`perform_settling_rite(sheet, components=)` (`drift_correction.py`) takes every reflection no rite has
taken, in one transaction. It refuses, before anything is rolled, consumed or written, with no waiting
reflection (`NoWaitingReflectionError`), with the rite unready (`rite_is_ready(config)`: an unset rite
or check type, or any `CheckOutcome` with no share row: `DriftCorrectionNotConfiguredError`) and with
an offering that satisfies the rite for no resonance it moves (`rite_resonances`: each reflection's
resonance, a burden's holdings and the Sineater's own thread's resonance, then the character's main-affinity resonances when anything is disowned or a burden is settled). It picks the
offering with `resolve_ritual_components` (no writes) against each of those resonances in order, rolls
the check with `focus_bonus` toward the resonance the offering is tied to, writes a `SettlingRite`
(outcome, share, the live scene if any), spends the offering with `consume_materials` whatever the
roll, applies the share, then sets `rite` on every reflection, even at a share of 0:

| Reflection | Effect at share s |
|---|---|
| Embrace a deed | `grant_resonance(deed resonance, embraced_amount, source=EMBRACED_DEED, settling_rite=, reflection=)`; `embraced_amount` is `amount x s`, and for a deed of a non-main affinity also x the direction rate `conversion_pair(main, deed affinity).conversion_multiplier` (rate 1 with no authored pair), read by the preview too (#4751) |
| Disown a deed | convert `amount x disown_deed_percent x s` toward the main affinity; needs no open chance; a pair with no usable conversion converts nothing and the line names the pair (#4751) |
| Embrace the unsettling resonance | `accept_aura_change(sheet, fraction=s)` |
| Disown the unsettling resonance | convert up to the open cap x s, as atoning always did, and at least 1 when s is above 0; the cap falls by what converted |

| Absolve, Condemn or Succumb to the Mire a Sineater carries for one Sinner (#5177) | see "Soul Tether, Sineating and the Mire" |

Order: disowned deeds, the disowned unsettling resonance, burdens, embraced deeds, then accepting so it
settles on everything the rite did, and last the fall (`apply_fall`) if the Sineater's aura turned predominantly Abyssal. Conversions go to the main-affinity resonance the offering is tied
to, else (`fallback_conversion_target`, shared with the preview) the main-affinity resonance with the largest open cap when the rite disowns the unsettling resonance, else the largest main-affinity resonance held, through `convert_resonance_amount`: lifetime moves by
the points and the aura follows; balance moves only as far as it exists, and only that part
is granted as `GainSource.DRIFT_CORRECTION` at `max(1, floor(moved x pair multiplier))`. Disowning the
unsettling resonance is bounded by what stands past who she is; disowning a deed by the deed
resonance's lifetime. After the roll nothing raises: an effect that cannot happen (no resonance to
turn toward, nothing held, already settled) is a line saying so. Every step that can raise runs before
the first item write, so a refusal never leaves a cached item or balance ahead of the rolled-back
table. A tier whose share is 0.00 spends the offering, takes every reflection and moves nothing.
`accept_aura_change` (`services/drift.py`) is the rite's internal step, no longer an action or an
endpoint: refused unless unsettled, at a full fraction it sets every `settled_percent` to the aura's
share through `settle_shares` (so `steps_past` is 0), at a part fraction each settled share moves that
part of the way, and it writes no corruption. Its line, "You become more abyssal.", names
`AcceptAuraResult.grown_affinity`, the affinity of the resonance that made them unsettled (read before
accepting). The rite's result lines (`SettlingRiteResult.lines`) go to the performer alone. The aura payload
(`CharacterAuraSerializer`) carries `unsettled`, `unsettled_line` (the same sentence as above,
blank when settled), `unsettled_affinity_name` (the affinity accepting names, blank when settled) and a `settled_percent` on each share (`mire_share_words` was removed in #5177). A thread's payload lists
every `ThreadResonance` row as `resonances` (`resonance_id`, `resonance_name`, `amount`,
`leads`), leading first, beside the leading `resonance`; any held resonance may be imbued, so
there is no allowed set. The thread list reads every
thread's rows in one query (`thread_rows_by_thread`, passed as serializer context), and `display_name` (the thread's own name, else its anchor's, so a Gift thread reads as its Gift; the viewset selects `THREAD_LABEL_RELATED`, so the list costs no query per thread for it). The pull preview's `per_thread` keeps
each payer's effects apart, and a resolved effect names what it grants: `capability_name` and
`capability_value` for a capability perk, `resistance_damage_type_name` for a resistance (null
otherwise). A Rite of Imbuing POST's `kwargs.resonance_id` must be a
resonance the character holds (`RitualPerformRequestSerializer`), and a character creation
draft's `draft_data["gift_resonance_weights"]` is checked with the stage's own
`resonance_weights_error`, allowing a spread still short of the creation points. (The old
`_move_partial` and the Rite of Atonement it served were removed in #4751.)

**Component modes.** `RitualComponentRequirement` has a third mode, `matches_target_resonance`
(exclusive with `item_template` and `min_touchstone_tier`), with optional `min_item_meaning`
(minimum 1; blank turns the third route off). `qualifying_components` admits an item under the
first matching `ComponentMode`: `MATERIAL` (template tied to the target resonance), `FACET`
(a live item facet in the performer's motif for the target), `KEEPSAKE` (item meaning to the
performer at or over the bar). Results are ordered material, facet, keepsake, so spending in
order burns a plain material first. Items already allocated to a template or touchstone row are
not offered again.

**Closing spent offers (#5123).** `close_spent_conversion_offers(sheet)` (`services/drift.py`) is the one writer that ends an offer early: it deletes each cap whose target has no convertible drift, then the offer once no cap is left. The rite and `accept_aura_change` both call it after they write, so an atone or accept that leaves her settled closes every offer she holds; an offer with drift still left stays open.

**Focus.** `focus_bonus(sheet, target)` = `equipment_walk_total` on the target resonance's
modifier target + `touchstone_cast_bonus`. It adds to the check, not to the output.

**Exceptions** (`exceptions.py`): `DriftCorrectionError` (base) with
`DriftCorrectionNotConfiguredError` and `NoWaitingReflectionError`; `NotUnsettledError` from
`accept_aura_change`; `ConversionMappingError` for an unauthored pair; `RitualComponentError` for the
offering.

**Surfaces.** Action `perform_settling_rite` (`actions/definitions/drift_correction.py`); its result
leads with the outcome tier ("Partial Success.") and then one line per reflection ("You disown your
Ruin: 5 Ruin became 2 Dawnlight."). Telnet `aura` shows the aura in words, the waiting reflections,
the carried offerings that count, the deeds not yet reflected on and the open chance to atone;
`aura settle <offering>` names the one carried item to spend. REST: `GET
/api/magic/settling-rite/?character_sheet=<id>` reads the waiting reflections, the offerings and
readiness (`settling_rite_reading`, `services/settling_preview.py`), `POST /api/magic/settling-rite/?character_sheet=<id>
{component_ids}` performs it, and `GET /api/magic/drift-correction/pending/` (+
`{id}/`) lists the open chance; all are scoped to the caller's own characters. The click-to-settle,
atone and decline paths (their actions, endpoints and verbs, the scene-page gate and the scene-end
lapse of the chance) are removed. React: the sheet's aura card (`AuraReflections`) lists the waiting reflections, the
deeds not yet reflected on and the open chance, with "Settle the aura" only while a reflection waits;
`SettleAuraDialog` is the rite; the feed's reflection toast offers the same button; `SheetAura` shows the
aura as a picture and in words, with the settled line (#5642, "The picture of an aura" below). See
`frontend/src/magic/CLAUDE.md`.

**Authoring and tuning.** Staff author `DriftCorrectionConfig` (including `disown_deed_percent`), one
`DriftCorrectionOutcomeShare` per outcome tier, the rite's `RitualComponentRequirement` rows and
the Fall and Redemption pair multipliers in admin; the default-rows button makes a first set with
the rite named PLACEHOLDER (#5660), all but the pair multipliers; offers and caps are read-only there. Until
the rite and check type are set and every tier has a share, the rite refuses ("not set up yet")
though offers still open; the `drift-correction-config` Required content probe reports it.
Staff also set each affinity's range before Unsettled and step width on its Affinity page (blank uses the
general `DriftConfig` value), and the `affinity-conversion-pairs` Required content row lists every ordered
pair of distinct affinities with no conversion rate or type, since an unset pair converts nothing on a
disown and leaves an embrace at the deed's plain amount (#4751).
While the rite, the check type or a tier's share is missing (`rite_is_ready()` false;
the tiers come from `outcome_tiers_without_a_share()`, which the probe reads too), telnet
`aura` and `aura settle` say the same sentence (`RITE_NOT_READY_MESSAGE`, the
exception's `user_message`) instead of listing an offering, the rite refuses with it, and the rite
reading carries `rite_ready: false` and `not_ready_message`, which the dialog shows in place of the
offering pills, with "Perform the rite" disabled.
`max_yield_per_earned_point(config)` is the anti-farm estimator: `cap_percent / 100 x largest
pair multiplier x largest share`, kept below 1 so correcting never out-earns the deed. It is
the per-point rate; the one floored point a new cap row opens with sits on top of it, once per
offer and target resonance.

**Tests.** `test_deed_classification.py`, `test_drift_models.py`, `test_drift_offer.py`,
`test_drift_correction_rite.py`, `test_conversion_amount.py`,
`test_ritual_components_target_mode.py`, `test_drift_correction_views.py`, `test_atone_accept.py`;
journey `integration_tests/test_drift_correction_journeys.py` (telnet, web, the chance staying open
past the scene, refusals).

### Soul Tether, Sineating and the Mire (#5177, ADR-5177) [BUILT & WIRED]

Corruption a character carries comes down only through a Sineater, apart from slow daily decay. The
full design is `docs/architecture/soul-tether.md`; the corruption side is `docs/architecture/corruption.md`
§13; the app guide is `src/world/magic/CLAUDE.md`.

- **Forming takes both people (#5479).** The only way is the `accept_soul_tether` ritual session: invite,
  the partner accepts, then the first fires (`accept_soul_tether_via_session`). Telnet `tether burden|bear`
  drafts that session; there is no direct REST route. The two tether rites have code names on their rows,
  so players read `Ritual.player_name` ("Rite of the Soul Tether", "Rite of Soul Tether Rescue"),
  while services look them up by `name`. A typed ritual name may be either one (`RitualRow` in
  `actions/definitions/ritual_inputs.py`). On the web each player picks the resonance of
  their own half (#5765): the one who begins with `resonance_id`, an invited Sinner with
  `sinner_resonance_id` as they accept (telnet `ritual join <id> role=sinner resonance=<name>`).
  Telnet's `resonance=` names the Sinner's half and `channel=` the Sineater's, whoever begins. A
  resonance that is not in the Sinner's aura is refused when the session fires. A session whose inviter or invitee row is under a face
  other than the primary one never forms a bond, worn or not.
- **The Sineater's half of the bond.** Forming a tether weaves a `RELATIONSHIP_CAPSTONE` thread for the
  Sineater too, on a fresh ritual capstone of their OWN side each formation (`weave_tether_bond_thread`; `ensure_sineater_thread`
  for a tether from before, `default_sineater_resonance` when none is named; a sheet with no aura gets one,
  `ensure_aura`). Its resonance is what the Sineater earns; its presence turns on their resistance.
- **Presence is by character** (`shared_active_scene`: both in one room with a live scene), so a GM-puppeted
  NPC can be a Sineater; but no tether forms, and no plea or ritual runs, between two characters one account
  plays (`played_by_one_account`, loan-aware), and a plea needs the asker to hold the tether's SINNER side. A Sineater whose aura is predominantly Abyssal has fallen and is refused for Sineating
  and the rescue (`sineater_has_fallen`, `SineaterFallenError`).
- **Sineating** is a ritual with a roll, asked for by the Sinner's pose (`entreat_sineating`, a
  `SineatingPendingOffer`) and performed by the Sineater's pose (`perform_sineating`, or `decline_sineating`),
  by the pose fields `sineating_role` / `sineating_partner_id` / `sineating_units`, telnet `pose/entreat` and
  `pose/sineat`, and the web composer's Sineating row (`GET /api/magic/sineating-options/`;
  `POST /api/magic/soul-tether/sineating/decline/`). The Sineater rolls `SoulTetherConfig.sineating_check_type`;
  the chosen units move `corruption_per_unit` each from the Sinner onto the Sineater whatever the roll, refill
  the Hollow, and add to `lifetime_helped`; the roll's `SineatingOutcomeAward.earned_share` scales the
  `resonance_per_unit` each party earns (`GainSource.SINEATING`). Since #5231 the corruption moves in the
  resonance on the Sinner's tether thread in which she has the most corruption of her own to shed
  (`_plea_resonance`, using `mire.own_corruptions`: what she carries less what she holds for others; a tie goes
  to the row with more imbued, then the lower resonance id; a thread with no rows reads as its leading
  resonance), the plea and the audit row record that resonance, and the Sinner's thread-holding check reads it.
  The Sineater earns the whole amount in the resonance of their own thread; the Sinner earns it split across
  her thread's rows by the amounts imbued (`_earning_parts`: each row gets `earned * amount // total`, the leading
  row also takes the remainder, a part of 0 grants nothing, a thread with nothing imbued gives it all to the
  leading resonance; each part is its own grant, and `SineatingResult.sinner_earned_parts` holds what each
  recorded). The Hollow guards a Sinner's corruption in any Abyssal resonance with a row on the thread
  (`_get_sinner_tether_thread` and `_get_sinner_tether_threads_for_resonance` match on a row in `resonance_rows`, not on the leading resonance). A Sinner
  with nothing of her own to shed is not refused: it performs and both parties are told she carried none. No anima and
  no fatigue. Once per pair per scene, read from the `Sineating` audit rows. Until a check type is set and
  every outcome tier at or below Critical Success has an award, it refuses ("Sineating has not been set up yet.") and the Required content
  page lists it (`sineating-config`). A tier above Critical Success with no award reads the nearest lower success tier's (#5381).
- **The Mire** is the corruption a Sineater carries for their Sinners, and only that. `MireHolding` (per
  Sineater-side relationship and resonance: `amount`) partitions the Sineater's `corruption_current`; the
  holdings never exceed it. The jackpot and fall counters are per tether, on the Sineater's
  `CharacterRelationship` side (`mire_purified_since_payout`, `mire_succumbed_since_fall`). A Sinner sheds
  only their own corruption (what they carry less what they hold as a Sineater for someone else). Its stage is the Sineater's own
  corruption stage in the resonance, and it stops at `CorruptionConfig.sineater_max_stage` (the Compulsion
  stage): the ritual takes on only what fits and refuses when nothing does. `services/mire.py`:
  `take_on_corruption`, `release_mire`, `corruption_ceiling`, `corruption_that_can_move`,
  `add_to_largest_holding`, `mire_carried_by`, `mire_for_sinner`. `reduce_corruption` keeps holdings within
  the corruption after decay, rescue or staff reductions. Resistance (`resistance_full_at`) applies to a
  Sineater with any live thread on a tether, sized by `lifetime_helped` in the accruing resonance.
- **Settling the Mire** is a third reflection target: `Reflection.tether`, `ReflectionTargetKind.BURDEN`,
  choices `ABSOLVE`, `CONDEMN`, `SUCCUMB` (telnet `mire:<Sinner>`). Absolve and Condemn clear
  `floor(held x s)`, reward the Sineater `purify_reward_percent` in their own thread's resonance
  (`MIRE_PURIFIED`) and move the tie; Succumb turns it into the Sinner's resonance in the Sineater's aura
  (`SUCCUMBED`, a deed they can later reflect on and atone for) and pays the Sinner
  `succumb_bonus_percent` plus the jackpot (`SUCCUMB_BONUS`); the fall pays every Sinner
  (`SINEATER_FALL`). `services/mire_settling.py`. The Sinner's payout notices and a Sineating's result lines
  are stored narrative messages (`send_stored_notice`), so an offline Sinner reads them at login; the two
  payouts earn no pledge favor (`PASSIVE_DEED_SOURCES`).
- **Impulses.** Corruption a character carries is shown from the first stage as "Intrusive Thoughts:
  <resonance>" and from the second as "Compulsion: <resonance>" (display only; no template renamed). With
  something the resonance cares about present, the first sends `Resonance.impulse_text` once per scene
  (`ImpulseShown`) and the second lays `CorruptionConfig.compulsion_condition` (scene-scoped, a check
  penalty scaled by severity) until the character earns the resonance there by a deed of their own (`COMPULSION_INDULGING_SOURCES`: a
  chosen kindled deed, or since #5327 a mark of a gain in that resonance; never a grant from another player, a
  GM or a cron, nor succumbing, and not merely acting on it), which adds
  `compulsion_indulge_corruption` (`CorruptionSource.INDULGED`). `services/impulses.py`; shown on
  `GET /api/magic/kindled-resonances/` (`impulses`) and telnet `resonance kindled`.
- **Not changed:** the rescue, except presence by character, the fallen-Sineater refusal, its scene being
  found from where the two stand, and the Sineater's thread level reaching its budget.
- **Removed:** `CharacterResonance.mire_lifetime`, `DriftConfig.mire_allowance_percent`,
  `grant_resonance(from_mire=)`, the Mire-first conversion ordering, `DriftReading`'s Mire fields (and
  `own_shares` / `own_excess_points` renamed `shares` / `excess_points`), `mire_share_words`, the aura halo's
  Mire band, Sineating's anima and fatigue costs, the `sineating/request/` and `sineating/respond/` routes,
  telnet `tether entreat`, `sineater consume` and `sineater mire` (now `sineater brace`).

### Thread retune: moving part of a thread's investment to another resonance (#5123, ruling 31) [BUILT & WIRED]

A thread holds several resonances on its `ThreadResonance` rows (a cumulative amount each), and a
thread at its cap cannot change its mix by imbuing. A player moves part of one row to another by
performing the retune rite: the SERVICE `Ritual` whose `service_function_path` is
`THREAD_RESONANCE_SERVICE_PATH` (`world.magic.services.thread_resonance.change_thread_resonance`).
Staff author the row and its `RitualComponentRequirement` rows, and the default-rows button makes
both under a PLACEHOLDER name when no rite runs that path (#5660); code finds it with
`thread_resonance_ritual()` (first by pk), the way the Rite of Honors is found by
`HONORS_SERVICE_PATH`. No roll.

- **The move**: `change_thread_resonance(sheet, thread=, target_resonance=, from_resonance=None,
  amount=None)` takes `amount` off `from_resonance`'s row (default: the thread's leading
  resonance; default amount: all of that row) and adds it to the target's row, creating the row
  when the thread holds none. The thread's `level` and `developed_points` never change, and the
  character's balances and lifetime are untouched (no `recompute_aura`). `refresh_leading_resonance`
  runs afterwards, so a move that makes the target the largest row changes `Thread.resonance`
  (and the tier-0 passives that key on it); `character.threads.invalidate()` runs too. A row
  moved down to zero is deleted (the target row exists by then, so it is never the only row).
  There is no second thread and no merge: one thread per anchor.
- **Zero rows give no perks** (ruling 13): `payer_level_read` returns `None` for a non-leading
  resonance whose row amount is 0 (`CharacterThreadHandler.amount_of`), so a creation pick, written
  at zero, pays a pull but brings no perks until something is imbued into it; the leading resonance
  is always eligible.
- **Targets** (`thread_resonance_options(thread, from_resonance=None, amount=None)` ->
  `ThreadResonanceOption`): computed for the chosen "from" row. Every other resonance of the
  source resonance's affinity (rate 1, `conversion_type` None), plus, for each other affinity, the
  `ResonanceConversion` counterpart of the source resonance when `conversion_pair` succeeds (the
  pair's multiplier and Fall / Redemption type). No mapping or no pair: not offered. Sorted own
  affinity first, then affinity and resonance name, for display. `projected_points` is what the
  target's row gains.
- **Points**: within the affinity the target gains what the source lost; across affinities
  `scaled_thread_points` = `max(1, int(amount x multiplier))` (a Redemption shrinks the amount
  but never loses it entirely, like `convert_resonance_amount`).
- **Refusals** (`ThreadResonanceChangeError`, `check_thread_resonance_change`, which returns a
  `ThreadRetuneMove`): no thread named, a thread that is not the performer's or is retired, a
  source resonance the thread holds no row for ("This thread holds no Ruin. It holds: Bene 40."),
  an empty row, an amount past the row, no target named (the message lists the options as
  "Name (id, same affinity|Fall|Redemption)"), and a target not among the options. Under the lock
  `change_thread_resonance` re-reads the thread's row amounts from the database (the identity map
  would answer from memory), so a row drained by another process is refused as an amount past
  the row.
- **Message**: the result's `message` ("Mercy of the Healer moved 5 Bene into Praedari, which
  became 6. It now holds 35 Bene and 6 Praedari."; a thread with no name is "Your <anchor>
  thread"; "which became N" appears only when the rate changed the amount) is appended to "You
  perform <rite>." by `PerformRitualAction` (`_service_result_line`), and `RitualPerformView`
  returns that line as `message` for every SERVICE ritual with a result.
- **Nothing spent on refusal**: `PerformRitualAction._precheck` runs
  `check_thread_resonance_change` for this rite before components and anima are spent;
  `change_thread_resonance` locks the thread row and checks again. `_validate_components` passes
  `kwargs["target_resonance"]` as `resonance_context`, but only for a ritual that has a
  `matches_target_resonance` requirement (`has_target_resonance_requirement`), so the offering
  is paid toward the chosen resonance (material, facet or keepsake) and a stray `resonance=`
  changes no other ritual's components. The keepsake bar is `target_resonance_meaning_bar`
  (`services/ritual_components.py`, shared with drift correction's `offered_components`).
- **Resolvers**: `resolve_target_resonance(id)` (`UnknownResonance`) and
  `resolve_owned_thread(sheet, id)` (`UnknownOwnedThread`) and `resolve_retune_amount(raw)` (a
  whole number of at least 1, else `ThreadResonanceChangeError`), in `services/thread_resonance.py`,
  are shared by telnet's `ritual` command and `RitualPerformView`: a non-integer, unknown or
  foreign id is a plain refusal (telnet) or a 400 (web), never a 500. `target_resonance` is
  resolved for every ritual; `thread_id`, `from_resonance` (the same resolver) and `amount` for the
  retune rite.
- **Anchor rules**: `thread_resonance_refusal(thread)` holds a SANCTUM thread (its sanctum's
  resonance; the Ritual of Purging changes it), and `thread_resonance_options` returns none for
  it and narrows a GIFT thread to `gift.cached_resonances` when that set is non-empty (the
  `weave_thread` rule). A thread perk made for a resonance holds nothing in place: a retune
  goes through and the perk goes inactive while the thread lacks points of its resonance
  (#4458; before it, a signed technique thread was held). `check_thread_resonance_change` applies both, so telnet
  and web refuse alike. Service refusals carry no telnet syntax; the `ritual` command adds
  `thread=<id>` / `resonance=<id>` hints before dispatch (`_refuse_incomplete_retune`).
- **A refusal after the spend gives the spend back, in memory too** (#4735): the perform's
  components and anima are spent before dispatch, so a service that refuses afterwards (any
  caught ritual exception) rolls the whole perform back. The rollback restores
  the tables; `PerformRitualAction`'s `_spend_restored_on_raise`, entered outside the
  `transaction.atomic()`, restores the identity map to match for every ritual: the items
  (`consumption_restored_on_raise` in `world/items/services/materials.py`: quantity,
  `destroyed_at`, holder and container in place, a consumed container's spilled contents
  too; a hard-deleted item re-cached; its deleted
  game object left out of the cache; the holder's `contents_cache` rebuilt and its carried
  and equipped handlers invalidated) and, when the rite channels, the `CharacterAnima` row.
  The full Fall converts thread rows one by one, so a refusal part way would leave the rows
  already moved, and the balances already zeroed, moved in memory: `perform_fall` takes
  `conversion_restored_on_raise` (`services/conversion.py`) around its transaction, which
  keeps the character's `CharacterResonance` rows, live threads and their `ThreadResonance` rows
  and writes them back in place on a raise, then invalidates the character's thread and resonance handlers. Both use `core.identity_map.CacheGuard` (ADR-4626's restore-in-place).
- **Surfaces**: telnet `ritual <rite> thread=<id> [from=<id>] [amount=<n>] resonance=<id>`
  (aliases `from_resonance=`, `target_resonance=`; leave `resonance=` out to list the options); the Spellbook's `ThreadResonanceDialog` on the thread
  detail page (vitest `ThreadResonanceDialog.test.tsx`); web `POST /api/magic/rituals/perform/` with
  `kwargs: {thread_id, target_resonance, from_resonance?, amount?}` (`RitualPerformView` resolves
  them; the result is `ThreadResonanceChangeResult`: `thread_id`, `from_resonance_id`,
  `to_resonance_id`, `amount_moved`, `points_gained`, `from_amount_after`, `to_amount_after`,
  `conversion_type`); `GET /api/magic/threads/{id}/resonance-options/?from_resonance=&amount=`
  (owner only; both optional) returns
  `{ritual_id | null, offering_required, offering_count, unavailable_reason, options:
  [{resonance_id, resonance_name, affinity_name, conversion_type (FALL / REDEMPTION / null),
  projected_points, qualifying: [{item_id, name, mode}]}]}`
  (`offering_count` sums the rite's `matches_target_resonance` quantities via
  `target_resonance_offering_count`; `qualifying` is filled only when it is non-zero;
  `unavailable_reason` from `thread_resonance_unavailable_reason`); the view works out every option's
  qualifying items in one batch (`qualifying_components_by_target` in `services/drift.py`), so
  its query count does not grow with the number of options. Required content rows
  `thread-resonance-ritual` ("No ritual changes a thread's resonance") and
  `thread-resonance-ritual-single` (TUNING: a second ritual on the path, which the Spellbook
  never offers) and `thread-resonance-ritual-web-payable` (TUNING: the rite has an
  item-template or touchstone component the Spellbook cannot pay). Journey:
  `integration_tests/test_thread_resonance_journeys.py`.

### Fall and Redemption on a thread's resonance rows (#5123) [BUILT & WIRED]

`convert_resonance(..., partial=False)` (`services/conversion.py`) converts the character's
resonances; `_reanchor_threads` then converts each live thread's `ThreadResonance` rows in the
converted affinity to their `ResonanceConversion` targets (a row whose resonance has no authored
target stays). Each row's amount scales by the pair multiplier (`int(amount x multiplier)`). A
thread that already holds a row for the target takes the scaled amount onto it and the source row
is deleted (a merge of rows on one thread; `_find_existing_target_thread`, `_reanchor_thread`,
`same_anchor_threads` and the unique-index race are gone with the old merge of two threads).
A row with points that scales to 0 is deleted (a Redemption lossy enough to empty it, ADR-0054)
unless it is the thread's only row; a row already at 0 (a creation pick) moves on at 0.
`developed_points` scale by the same rate over the share of the thread's row amounts that
converted: `int(points x (unconverted + converted x multiplier) / total)`, so a thread wholly in
the source affinity scales entirely and a half-converted one scales by half; `level` is
unchanged. `refresh_leading_resonance` runs per thread, and `character.threads.invalidate()`
once. A Fall or Redemption also moves who she
is: `perform_fall` ends by calling `settle_shares` (`services/drift.py`, the settle step
`accept_aura_change` shares), so her `settled_percent` follows her new own shares and she comes
out of the rite settled, `steps_past == 0` (owner ruling 2026-11-14). Journeys and tests:
`integration_tests/test_thread_resonance_journeys.py` (`TheFallConvertsAThreadsRows`),
`world/magic/tests/test_retune_rows.py`.

### Resonance-Environment Interaction (universal path — 2026-05-16)

**Design:** `docs/architecture/resonance-environment-universal-path.md`. Since #3771 a pairing with a
place condition runs no cast backfire, and a caster of an affinity a charged place kindles gets no
aligned power line or arrival boon; see "Abyssal places and room charge" below.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `AffinityInteraction` | 9 directed (caster, place) affinity pairing rows; tuning table | `source_affinity` FK, `environment_affinity` FK, `valence` (ALIGNED/OPPOSED), `kind` (AMPLIFY/REJECT/REPEL/CORRUPT), `severity`, `consequence_pool` FK (nullable — OPPOSED backfire pool), `place_condition`, `fortified_condition` and `harm_condition` (nullable `ConditionTemplate` FKs, #3771) |
| `ResonanceEnvironmentConfig` | Singleton with scalar tuning coefficients | `backfire_base_difficulty_level`, `backfire_difficulty_per_magnitude_tenths`, `resist_check_type` and `resist_fatigue_cost` (#3771), the Primum and harvest tuning numbers (#5125, see "Substances and Primum") |
| `ResonanceAlignmentBoonTier` | Authored: which buff `ConditionTemplate` an ALIGNED pairing grants at or above a magnitude band | `affinity_interaction` FK (must be ALIGNED diagonal row), `min_magnitude`, `condition_template` FK. `UniqueConstraint(affinity_interaction, min_magnitude)`. `clean()` validates ALIGNED valence. Tier selection is Python `max()` over `interaction.cached_alignment_boon_tiers` — no `Meta.ordering` |
| `ResonanceChargeStep` | Tuning: a named step of how charged a room is (#3771) | `rank`, `name`, `starts_at` (each unique), `resist_difficulty_level`, `kindled_strength` FK, `added_share`, `failure_harm`, `botch_harm`; a blank or zero effect is off. Staff edit it as an inline on the config page; never in the content export |
| `SceneConditionStage` | The stage a scene remembers for one character against one condition (#3771): a place condition's stage, or a Fortified row for a Compulsion she broke free of (#5347) | `scene`, `character_sheet`, `condition`, `stage` (`PlaceStage`), unique per first three |

`AffinityInteraction.consequence_pool` (added migration `magic/0064`) is a nullable FK to
`actions.ConsequencePool`. `None` = inert (CORRUPT-deferred or no authored content yet).
The pool's `Consequence` rows carry `ConsequenceEffect(effect_type=APPLY_CONDITION)` entries
mapping `CheckOutcome` tiers to the existing Tempered Against Light / Singed / Burning /
Hallowed Burn / Cast Disrupted `ConditionTemplate`s.

Cached accessors (never query directly):
- `AffinityInteraction.objects.interaction_for(source, environment)` — loads all 9 rows into
  an in-memory map once; primitive carries the resolved row out as `effect.interaction`.
- `AffinityInteraction.cached_alignment_boon_tiers` — `cached_property` returning
  `list(self.alignment_boon_tiers.all())`.
- `ResonanceAlignmentBoonTier.objects.boon_condition_templates()` — cached set of distinct
  boon `ConditionTemplate`s; used by the movement service's clear step.
- `ConsequencePool.cached_consequences` — `cached_property` returning the resolved
  `Consequence` list, in the order the rows were added (parent first); the OPPOSED service reads
  this, never `pool.entries.filter(...)`.

### Abyssal places and room charge (#3771, ADR-3771-A, ADR-3771-B) [BUILT & WIRED]

A room's charge is the magnitude of its resonance rows (the locations cascade), read through
`room_resonance_values` (`services/resonance_environment.py`: it reads the modifier rows the
room and its areas keep in memory, `locations.services.cascade_modifiers`, and resolves each
resonance with `effective_value`, so a repeat read makes no query, #5557). A charge step (`ResonanceChargeStep`) names how much charge counts
as how strong. The staff-authored pairings and rows decide which places and which characters are
affected: no code names an affinity, a resonance, a skill or a condition. The seeded design is an
Abyssal place that strengthens Abyssal resonance and tests Primal and Celestial casts.

**Reading a room.** `perceived_resonance_ids`, `charge_rows_for`, `charge_line` and
`reveal_charge` (`services/resonance_charge.py`): a character reads a resonance she holds (a
`CharacterResonance` row or a resonance on a live Gift thread) or has sighted here.
`PrimumSighting` holds either a substance or a resonance (one, by a check constraint), written by the
`REVEAL_PRIMUM` Magesight effect (`primum_perception.reveal` returns `Revealed`) and cleared by
`clear_sightings`. The `room_state` frame carries a viewer-relative `charge` block
(`serializers_charge.py`), `look` ends with one line listing every sensed resonance
(`You sense Resonance here: <resonance> (<step>), <resonance> (<step>)`), and the room panel
lists it under the "Sensed" heading beside Primum (`PrimumPanel`). A reader gets the step's word
and never a number. `place_charge_step(room, affinity)` sums the room's charges over the affinity's
resonances and returns the highest step the sum reaches; `place_resonance` is the one of them the
room holds most of.

**Which places test which casts.** An `AffinityInteraction` row with a `place_condition` and a
`fortified_condition` is a place pairing. It tests a character when the room's step in the pairing's
environment affinity has a `resist_difficulty_level`, `ResonanceEnvironmentConfig.resist_check_type`
is set, and the aura she acts with holds any of the source affinity (`place_tests`). The admin form
refuses a place condition that can be dispelled, rolls break free on every tick, decays each day,
lacks stages at severity 1 and 2, has a round timer or changes a power value, and a Fortified
condition without authored interaction rows that remove and prevent the place condition. Two pairings
cannot share a place condition or a Fortified condition (unique constraints, and the form says which
pairing holds it). A technique may not apply a Fortified condition
(`TechniqueAppliedCondition.clean`).

**The stage.** `services/place_conditions.py` is the only writer of a character's stage. The place
condition at severity 1 is the first stage and at severity 2 the second; the Fortified condition is
the third state (`PlaceStage`). `reconcile_place_conditions(sheet, scene=)` removes what no current
test wants and lays the rest, marked in `ConditionInstance.place_room` and `place_scene` (never in
`source_description`, which players read) and held until she leaves; she is sent the condition's
`player_description` when she gains it. `reconcile_where_they_stand(sheet)` is the same for a caller
that has not read the scene: it reads it only when some pairing can test her there, and never leaves
"no scene" cached on the room. It runs from `refresh_resonance_alignment` (every move, the first
session of a login, a dream wake and the two dream moves), from `Scene.finish_scene`
(`end_scene_place_stages`: everyone still in the room starts over and the scene's rows are deleted),
and before every resist, Break Free and Rally. A running scene keeps the stage in `SceneConditionStage`
(the one "shaken off for the rest of the scene" record, which also holds a Compulsion she broke free of, #5347),
with the Break Free and Rally times (`last_resist_attempt_at`, `last_rally_attempt_at`), so leaving
and returning changes neither the stage nor a wait, and a new scene starts at the first stage. With no
scene running, and in a large battle, the live condition alone holds the stage until she leaves, and
nobody can become Fortified.

**The condition's penalty.** Staff write each stage's casting penalty as `ConditionCheckModifier`
rows. A place condition's modifiers count only inside `conditions.services.place_cast_scope` for the
bearer's own cast of the pairing's source affinity, so they reach no ordinary check, no resist and no
Rally. `use_technique` opens the scope around `resolve_fn`; a Critical Success on this cast's resist
exempts that condition. An enchanted Strike's technique roll and a movement cast the player chose
take the place penalty and no other condition modifier (`place_condition_penalty`,
`_place_penalty_lines`); a reflexive movement cast and the Strike's hit roll take none. Both sum
condition modifiers as every check does, through the check lane's taper (`tapered_condition_total`).

**The resist.** `resist(character, test)` rolls `resist_check_type` against the step's difficulty,
adding `affinity_skill_terms` of the caster affinity, the mental fatigue penalty and the ordinary
modifier sources, and charges `resist_fatigue_cost` mental fatigue (0 charges nothing). The same roll
(`_roll_resist`) serves a cast, a pull and Break Free. What its outcome does to the stage is the place
condition's own struggle row (`ConditionStruggleBand.break_free_result`, #5347), the rows Break Free
reads too; with none the place's own rule applies (`struggle_outcomes.default_place_break_free`, #3771
rule 8), which the table shows. The general Break Free rows are never read for a place condition,
since they ease on an ordinary success.

| Result | First stage | Second stage |
|---|---|---|
| Critical Success | No penalty on this cast; Fortified (needs a scene) | No penalty on this cast; first stage |
| Success or Partial Success | Holds | Holds; nothing forced, no harm |
| Failure | Holds | A pairing of kind CORRUPT forces its row's share; any other harms |
| Critical Failure | Second stage | As Failure, with its own row's share or the larger harm severity |

**When it rolls.** `use_technique` resists after the Soulfray gate and before the worth roll and the
power, one roll for each affinity of the cast's resonance and its pull payers
(`resist_place_for_affinities`). A cast pull that cannot be charged is refused first
(`ensure_pull_can_be_charged`). The place's roll comes before the burn, since what it forces joins the
burn. `deliberate=False` marks a reflexive cast, which is not tested
(automatic dodges and softened blows; the automatic defensive pull passes it to
`commit_combat_pull`). A declared combat pull rolls once its declaration has committed
(`combat.pull_helpers.resist_declared_pull`) and the cast rolls again when it resolves. Each side of
a joust is a cast that is tested (`apply_place_second_stage` settles it: a forced part is burned on its
own strain roll and corrupts, with no containment roll). A social
action's pull rolls when it is paid and hands its rolls to the cast (`SocialPullRolls`,
`use_technique(prior_place_resists=)`). A cast that a `TECHNIQUE_PRE_CAST` trigger cancels keeps the
stage change and the fatigue and adds and harms nothing.

**What the character reads.** A roll sends nothing. Its caller sends the lines once it knows what
followed: `settle_cast_place_resists` for a cast, `finish_place_resists` for a pull with no cast, and
`tell_place_resists` for a cast that was stopped. The lines of one roll, in order, are the result
(`Resist: Success`), what happened to the stage (`<condition> is unchanged.` when nothing moved), the
harm and any knockout, and
`Mental fatigue +N.`. A Critical Success on a cast of the tested affinity also reads
`This cast has no penalty.`; a pull paid in another affinity than its cast, and a pull with no cast,
read no such line (`PlaceRollScope`). They travel on
`TechniqueUseResult.place_resists` (telnet prints them; the web cast result carries `place_lines`,
each with its card style),
and each line is sent with the `conditions_changed` frame tag once the transaction commits. A caller
that shows the cast in a line of its own (a scene cast, a technique-enhanced social action, a standoff
display) passes `use_technique(defer_place_lines=True)` and calls `tell_place_resists` after that
line, so the resist lines arrive together after it. Each line carries a tone (`PlaceLine`): good news
(a Success or Critical Success, an eased stage), harm (a Critical Failure, a worse
stage, damage, falling unconscious), or none for a plain warning. The tone colours the
game feed only. The cast card draws each line in its `PlaceCardStyle`: falling unconscious bold,
mental fatigue grey, harm bold red, and every other line plain. What a place forced into the cast is
told with the burn, not as a place line (below).

**The forced burn (#5347, ADR-5347-G).** One way a place puts its Abyss into a cast: the forced burn.
When a resist against a CORRUPT pairing's second stage (the cast resonance's affinity, or a pull riding
the cast) lands on an outcome whose place-condition row names a `forced_burn_percent`,
`place_conditions.place_forced_burn` forces that share of `burn_ceiling(runtime_intensity)` into the
cast as one burn part of the room's strongest resonance of the place affinity (`place_resonance`). The
place supplies it (`BurnPartRequest.from_place`): she need hold none of it, no balance caps it and
nothing is debited. It applies to any deliberate cast, with or without a pull, and in a fight it joins
the declared burn at resolution (`_place_burn_in_a_fight`, its strain roll made then, under what the
declared burn left of the ceiling). It joins the burn's one ceiling and strain roll, all of it is past
the safe amount (`safe_amount` leaves it out of the safe share and adds its Abyssal points to the
surplus whole), the containment roll settles it, and it corrupts like every other burn. She is told
"You fail to resist. {Resonance} floods into your cast." (the Compulsion's line, naming the resonance; the
owner's ruling of 2026-11-30 supersedes #3771's never-name rule), the burn line, and its power row reads
"Burned {Resonance}" like every other part.
**One resist roll per cast:** when a place tested the cast, its roll is the one roll, and a resonance
Compulsion reads its band from that outcome (`compelled_burn(place_roll=)`) instead of rolling; the
two forced shares add (`forcing`, owner ruling 2026-11-30), one forced line per resonance. A fight
declaration skips the Compulsion's roll when a place tests the cast's affinity; at resolution the
place's roll forces both parts, which share what the declared burn left of the ceiling
(`resolve_burn(ceiling_room=)`) and one strain roll made then, and the Compulsion's part is debited
from her balance when the cast goes ahead (`debit_burn_parts`). With no row for the outcome, nothing is forced. The power
preview (`CastPowerPreview.place_lines`, `place_forces_abyss`) shows the place's warnings and, where a
failed resist would force the Abyss, the same past-the-safe-margin warning as a surplus. Before
#5347 the place added a power term ("The Abyss", `abyss_for_cast`); that is gone.

**Harm.** A failed second-stage resist of a pairing that does not corrupt harms after the cast
resolves (at once for a pull with no cast). `harm_from_place` applies the pairing's
`AffinityInteraction.harm_condition` with the charge step's `failure_harm` or `botch_harm` as its
severity and returns the health actually lost. A blank or zero step value, or a pairing with no harm
condition, harms nothing. Every warning of a later effect, on the cast card, the pickers and the
roll that moves a character to the second stage, reads `PlaceTest.harms_on_failure` or
`PlaceTest.adds_on_failure` (a pairing that corrupts), so none is given for an
effect that is not authored. No code names an affinity, a condition or a damage type for this. Staff
author the whole effect:

1. a `DamageType`;
2. a `FlowDefinition` with one call-service step, function `deal_condition_harm`, parameters
   `{"payload": "@payload", "damage_type": "<damage type name>"}`;
3. a `TriggerDefinition` on `CONDITION_APPLIED` that runs the flow, with the filter
   `{"and": [{"path": "target", "op": "==", "value": "self"},
   {"path": "instance.condition.name", "op": "==", "value": "<condition name>"}]}`;
4. an Until Used `ConditionTemplate` with no resist check, no progression and no damage-over-time
   rows, carrying that trigger;
5. the pairing's Harm condition.

`conditions.services.deal_condition_harm` reads the applied severity, spends the condition before
the damage lands (so a knockout or wound condition cannot fire it again and the next harm applies
cleanly), and calls `apply_resolved_damage(..., lethal=False)`. An unknown damage type name deals
nothing and is logged. Health stops at 1, the death step is skipped, and the wound and knockout
steps run. The character reads `The Abyssal resonance here has attempted to devour you: N damage.`
(N is the health lost; the line is left out when none was lost) and `You fall unconscious.` when the
harm knocks them out. The pairing admin form refuses a harm condition that is not Until Used, has a
resist check or damage-over-time rows, or carries no Condition Applied trigger. The form does not
check the trigger's filter or flow. A condition template caches its triggers for the life of the
process, so reload the server after changing the triggers of a condition that has already been
applied.

**Getting clear.** One event moves at most one level (`move_one_level`: second stage to first, first
to Fortified, which needs a scene; `worsen`).

- **Break Free** (`conditions.services.attempt_break_free`) rolls the resist for a place condition: a
  Critical Success moves one level, a Critical Failure in the first stage worsens, anything else
  holds. The `break_free` action answers `Break Free: <result>. <stage line>`, with
  `data={result, result_name, lines}`, and reports a Critical Failure as a failure.
- **Rally outside a fight** (`actions/definitions/conditions.py` `RallyAction`, `rally`) takes
  `condition_id` and, from the web, a persona id. Against a place condition the helper rolls
  `resist_check_type` at the place's difficulty, with no affinity skill and no fatigue; success moves
  one level and tells both (`rally_eased_lines`). A failed Rally never worsens anyone.
- **Rally when a fight is on** for the helper or the target is the combat Rally, whatever the target
  carries (`_rally_in_a_fight`). A helper already fighting declares it (`declare_rally`; a target with
  no seat in that fight is refused). A helper outside the fight joins it and declares in one step
  (`join_and_declare_rally`), which checks every refusal first, so a refused helper does not join.
- **Rally in a fight** (`declare_rally`) takes only the social action: it stores
  `CombatRoundAction.rally_target`, clears the social passive, keeps a physical or mental focused
  action, refuses a social one or a held sustained commitment, and replaces a whole-round maneuver. A
  later social declaration or whole-round maneuver drops it (`rally_survives`).
  `CombatManeuver.RALLY` is no longer written. It resolves after the rallier's main action, rolls at
  least the place's difficulty, and on success also moves the ally's worse place condition one level.
  Its result lines to the rallier follow the heading `Your Rally on <name>: <result>`.
  `ParticipantSerializer.rally_eases` names that condition when others can see it.
- **Treatments.** Any positive reduction against a place condition moves one level
  (`_apply_treatment_reduction`), at no less than the place's difficulty. `perform_treatment` then
  tells the helper and the patient what eased, from the Treat panel and from a healing technique
  alike (`tell_treatment_eased`; `treated_with` names the technique).
- **Limits.** Break Free and Rally are counted apart (`last_resist_attempt_at`,
  `last_rally_attempt_at`): once a turn inside a fight or scene round, else once a minute. In a scene
  round each helper has one Rally a round. See `conditions.md` "Break Free and Rally".

**Kindling and the aura share.** A `PLACE_CHARGED` kindling row makes the step's `kindled_strength`
one kind of source ("Kindled resonances" above). The part the place adds counts at
`place_share_percent`: the acting aura's share of the affinity plus the step's `added_share`, which
may pass 100. That scaling applies to cast power (`kindled_cast_strength_here`) and pull levels
(`pull_kindling`); the other readers use the combined tier as it stands. `cast_corruption_part` reads
the same added share, so an Abyssal cast in the place can corrupt in full a caster whose own aura is
below the threshold. Where a place kindling row covers an affinity, a caster of that same affinity
gets no aligned power line and no aligned arrival boon (`kindling_replaces_alignment`). A pairing with
a place condition never runs the cast backfire (`resonance_environment_for_cast`).

**Warnings.** `cast_surroundings_lines` adds `hint` lines for the default resonance and each
`CastResonanceOption` and pull `PayerOption` carries its own (`place_hint_texts`): dangerous, second
stage, or Fortified, naming the affinity and never a resonance or a difficulty. Each carries its stage
(`SurroundingsLine.stage`, `place_hint_stage`: `first`, `second`, `fortified` or null), which the web
colours it by.

Required content: `resonance-charge-steps`, `place-resist-check`, `place-pairings`,
`place-kindling-row` and `place-harm-condition` (a pairing that tests casts and harms names no harm
condition). Staff author the step words and effects (migration
0494 writes four rank, name and starting-charge rows into an empty table with every effect off), the
resist check, the two place conditions and their Fortified conditions, the harm condition with its
damage type, flow and trigger, the pairing choices and the kindling row. Tests: `integration_tests/test_charged_rooms_journeys.py`,
`integration_tests/fuzz/test_kindling_kinds_properties.py` and
`integration_tests/fuzz/test_place_harm_properties.py`.

### Substances and Primum (#5018, #5125, ADR-5018, ADR-5125) [BUILT & WIRED]

A major Gift works one substance from a single staff-authored list. `Substance`
(`models/substance.py`, natural key `name`) holds the name, an optional room condition it
grows along (`stat_key` and `direction`, set together or both blank: shadow is LIGHTING
falling, water and heat are RISING) and an optional `property` (FK `Property`). `Gift.substance`
(FK, null) is the gift's pick; a database check makes it null on a minor gift, and a child gift
with none reads its nearest ancestor's through `Gift.lineage` (`primum.gift_substance`). A minor
gift never has one. `SubstanceRelation` is one row per pair (`substance_a.pk < substance_b.pk`,
`kind` related or opposed), read from both sides by `substance_relations.relation_kinds_for` and
never chained. Code compares only these rows and their relations, never a gift or substance by
name. The admin speaks plain play terms: the Gift form has a `substance` autocomplete (major
gifts only). `SubstanceAdmin` draws one row per relationship (other substance, kind, delete,
add another) from both sides of each pair: a plain formset on its form
(`SubstanceAdminForm.relations`), saved whole through `set_substance_relations`. Its "Item
created by harvesting" pick moves `ItemTemplate.primum_substance` (the data stays on the item
template, which keeps its own field too). The Power Builder shows the
property as carried instead of offering a tick. Exported with the catalog (`CONTENT_MODELS`
`magic.substance`, `magic.substancerelation`, `magic.creatureprimum`); `PlacePrimum` is play
state on a room and the tuning rows are config, so neither is exported.

**Primum.** Primum is the typed essence of a substance, held by:

- `PlacePrimum` (a lair, on `RoomProfile`): `capacity`, `stored_amount`, `stamped_at`,
  `refill_per_day`, `is_finite`. The current amount is derived at read time
  (`min(capacity, stored + rate x days)`); a finite lair at 0 is dead. Edited as an inline on
  the room profile admin; editing the stock or refill restarts the refill clock.
- `CreaturePrimum` (a kind of creature, on `CreatureTemplate`): the `amount` a slain one
  carries. `CombatOpponent.primum_harvested_at` stamps a slain creature once harvested.
- `PrimumConjuring`: what a caster (or a scene's GM) conjured. Transient.
- `PrimumSighting`: what a character has sensed in a room (a substance's Primum or a resonance's charge). Transient.
- `ItemSubstance` (`world/items/primum_models.py`): the substance an item carries and the step
  it carries it at (see `docs/systems/items.md` "Crafting with Primum").

Tuning is staff-owned. `PrimumStep` rows (`rank`, `name`, `starts_at`, `points`, optional
`item_quality`; modelled on `KindledStrengthTier`; the starter names are Trace, Some, Rich,
Massive) say how much Primum reads as which step. `SubstancePowerStep` rows
(`points_reached`, `power`) are the curve that turns summed points into power.
`HarvestOutcome` rows (one per rolled `CheckOutcome`) say what a harvest takes and yields.
All three are inlines on the resonance-environment config admin. Migration 0461
inserted four starter steps and six curve points so no gift casts at zero before staff tune
them; it holds its own local copies of the numbers and does not import
`STARTER_PRIMUM_STEPS` or `STARTER_POWER_CURVE` from `constants.py`. `seed_primum_tuning` in
`world/magic/factories.py` is a separate get-or-create path that writes those constants, used
by tests and `integration_tests/live_seeds.py`. Missing tuning never
crashes a cast or a harvest: with no steps or curve a cast adds no power line, and an unset
harvest check, skill or Primum item template answers in one plain sentence.

**What a cast reads** (`services/primum.py`, all reads). `place_amount(room, substance)` is the
place's authored stock plus conjurings, floored at the first step (Trace) when the room's ordinary
condition leans the substance's way (`ordinary_leans`; a reading on the other side counts for
nothing). `step_for(amount)` names the step. `cast_points(character, gift, room)` returns one
`SourcePoints` per source: the place's substances that count (own in full, related at
`substance_related_share_pct`, opposed negative, others none) and each equipped item (worn or
held in hand; an item in a bag does not count). Creatures in the room never feed a cast: a
living or slain creature's Primum matters only for sensing and harvesting (see Perceiving
Primum). `room_substance_amounts` reads the room's conditions for every substance at once
(`locations.services.felt_readings`), and `plan_substance_conjuring(lines_cache=)` lets a caller
pricing a whole technique list read one gift's lines once. `points_to_power(total, curve, cap=)`
interpolates the curve, mirrors it for a negative total and caps at `substance_power_cap`. Only
a caster with a GIFT thread covering the gift is affected (`gift_thread_for`). The bonus still
grows with that thread: `substance_power` is `power_for_points(total) x
thread_level_multiplier(max(thread_rung(level), 1))`. `apportion_power` splits the one total
across the sources, so `_add_environment_stage` (`techniques.py`) writes one ENVIRONMENT ledger
line per source, beside the unchanged resonance-environment line.

**The card.** `surroundings_lines(plan)` gives the cast card, under its cost: an optional
"Conjures fire" line, a "<Name> around you" heading, one line per source with its points, and
one total power line, then hint lines (`SurroundingsKind.HINT`): "The more fire around you,
the less each extra source adds." when two or more sources add to the total, and "You can draw
strength for your ice from the water here. You cannot move the water." when a perceived related
substance is among the sources and nothing opposed or unperceived is (her own substance's lines
do not count against it, since a cast conjures her substance up to Trace). A source of another
substance that the caster has not perceived is never
named, on the card or on the ledger: an opposed one reads "Something here works against your
ice" and a related one "Something here strengthens your ice" (`SourcePoints.hidden`). A caster
always perceives her own gift's substance.

**Conjuring** (`services/substance.py`). `plan_substance_conjuring(character=, gift=, room=,
control_surplus=, to_trace_only=, with_lines=, lines_cache=)` is the pure plan the card, the charge and the
power lines read. A conjuring raises the place by one `PrimumStep` for one shared anima cost
(`substance_conjure_anima`, shifted by the place's affinity up to `substance_place_cap_pct`),
with no resonance charge and no resonance refusal. A cast in a place with none of her substance
conjures it automatically but only to Trace (`to_trace_only`); further steps come only from the
conjure action. Her spare control covers that much of the anima, and nothing refuses or greys
out a conjuring for lack of anima: `deduct_anima` and the soulfray path take the overspend.
`apply_substance_plan` (from `_complete_technique_cast`, after the deduct) writes a
`PrimumConjuring` and sends one generated room line, "<name> begins to manifest fire in the area."
(her presented name first). `clear_caster_substance` and `clear_sightings` run from
`Character.at_post_move` and `_leave_the_grid`, so a conjuring or sighting vanishes when she
leaves, goes offline, or (for the GM mark) the scene ends.

- **No technique** (`ConjureSubstanceAction`, key `conjure_substance`,
  `actions/definitions/gift_substance.py`): priced by her own control alone, offered by
  `conjure_offers` (the scene panel's `GET /api/action-requests/conjure-offers/`, a combat
  participant's `conjure`, telnet `conjure`). In a fight it is an immediate act once a round
  (`CharacterEngagement.last_conjured_round`), never the round's declared action. Soulfray:
  the first press with a cost returns `needs_soulfray_confirm`; `conjure/confirm` goes ahead.
- **GM mark** (`MarkSubstancePresentAction`, key `stage_substance`; telnet `stage
  present|absent <substance>`; the Stage tab's "Present here"; list `gm_list_substances`):
  gated by `IsSceneGMPrerequisite` (the scene's GM or staff, never an owner); writes a scene `PrimumConjuring` that raises the place to at
  least Trace (`mark_substance_present`); `Scene.finish_scene` calls
  `clear_scene_substance_marks`.
- **Surroundings restriction** (`Restriction.surroundings_stat/min/max`, DESIGN only, with
  check constraints; `services/surroundings.py`): unmet, the roll takes one SCENE line
  "Surroundings: <name> (here: <reading>)" worth `unmet_surroundings_penalty_pct` of
  `level_baseline(level)`. Ignored on a technique whose own gift's substance is that reading.

**Perceiving Primum** (`services/primum_perception.py`). A check reveals what a place or creature
holds: `EffectType.REVEAL_PRIMUM` with a `primum_reveal` scope on `ConsequenceEffect`
(`mechanics/effect_handlers.py` `_reveal_primum`, usually a perception technique of a minor
gift). A plain success names the strongest substance (`PrimumRevealScope.STRONGEST`), a good
success names every one (`ALL`), and she keeps sensing it until she leaves. The effect tells
the acting character alone what she senses, or that she senses nothing, once the resolution
commits (#3771). `reveal` writes the
`PrimumSighting` rows; `perceived_substance_ids(character, room)` is her sightings plus the
substance of each gift she holds; `sensed_primum` and `sense_line` build what the web "You
sense" block lists ("<Name> Primum: <Step>" per substance, the `primum` block of the
`room_state` frame) and the sentence `look` ends with ("You sense fire Primum: Massive."),
strongest first and then by name. A row she senses only through a sighting carries
`from_sighting`. The block never names a substance she has not perceived. What a check can name (`candidate_substances`)
is the place's amounts and the creatures' amounts, the larger of the two per substance:
several creatures of one substance in a room add up (a pack of fire elementals reads richer),
and a place against a creature takes the larger. This is the only place a creature's Primum
counts besides harvesting it; it never feeds a cast.

**Harvesting Primum** (`services/harvest.py`). `harvest_offers(character)` lists what she can
extract where she stands: only Primum she perceives, only real sources (a lair that still holds
some, a slain creature not yet harvested whose kind carries it), never an ordinary room
condition or a conjuring. `harvest(character, substance=, opponent=)` rolls
`harvest_check_type` with the `harvest_skill` (a Magic-category skill any character may use on
any substance; left out of the roll's terms when the check type already weights it, so it
counts once) plus a thread bonus of `harvest_thread_bonus x thread_level_multiplier(...)` for
her deepest GIFT thread on a gift of that substance (no separate curve table). Every attempt
costs time, good roll or bad: before the roll `_pay_for_attempt` spends `harvest_ap_cost`
action points from her `ActionPointPool` (without them she is refused in plain words and
nothing is rolled or charged) and adds `harvest_fatigue_cost` physical fatigue through
`apply_fatigue`. Each offer carries `ap_cost`, shown as "Costs N AP" on the web Harvest panel
and the slain-foe row and as one line under bare telnet `extract`. Each offer also carries
`thread_bonus` and `thread_gift_name`, and the check line reads "Check: <check> · +N from your
thread on <Gift>" (`check_line`) when she has a matching thread, on the web and under each
offer of bare `extract`. A lair harvest answers with a second line, `remaining_line`: "<Room>
now holds a <Step> amount of <name> Primum." then "It refills slowly." (not finite, a refill
above zero) or "It will not refill.", or "Nothing is left." once empty; a slain foe's is
"Nothing more can be drawn from the <foe>." Telnet `extract` prints it after the answer. A rolled outcome with no
`HarvestOutcome` row, or with a row that takes nothing, leaves a lair or a creature untouched
alike. The rolled outcome picks a `HarvestOutcome`; `_take_from_place` and `_take_from_creature` cap it by what the
source holds under `select_for_update`, and `mint_primum_items` gives her the items. A slain
creature yields once in total (the opponent-level stamp, even when it carries two substances);
two people pressing Extract at once yield one harvest. `HarvestPrimumAction` (key
`harvest_primum`, `actions/definitions/primum.py`) is the one seam: the web Harvest buttons
(room panel, slain-foe row) and the telnet `CmdExtract` (`extract fire` in a lair, `extract fire
from elemental` on a slain foe; bare `extract` lists offers) both dispatch it. The field-food
`harvest` command is a different command and is unchanged. A creature harvest also sends the fight's `combat_encounter_state` ping on commit, so every open fight panel refetches the REST encounter (whose opponents carry each viewer's `harvest_offers`) and the harvested foe stops offering; a foe slain in a round is covered by the round's own ping. The `primum` block of `room_state`
and the combat opponent's `harvest_offers` carry the offers; the Harvest button appears only
where the character perceives Primum.

**Technique property.** `effect_property_ids_by_technique` (`services/technique_marks.py`)
unions a technique's ticked marks with its gift lineage's `Substance.property`, so every
technique of a major gift always carries it and staff cannot untick it. It is derived on read
and stored nowhere. `Technique.has_property` and the clash seam read through it.

**Spending Primum to raise a Gift thread or to conjure a substance in a cast is [ABSENT]**
(owner ruling 2026-11-16: not alpha). In alpha harvested Primum is a crafting material and a
material for making facets.

Tuning on `ResonanceEnvironmentConfig`: `substance_related_share_pct`, `substance_power_cap`,
`substance_conjure_anima`, `substance_place_cap_pct`, `harvest_check_type`, `harvest_skill`,
`harvest_thread_bonus`, `unmet_surroundings_penalty_pct`. The four #5018 columns (the present
share, the anima and resonance per measure, and the power at full strength) are gone
(migration 0462).

Journeys: `test_gift_substance_journeys`, `test_primum_perception_journeys`,
`test_primum_harvest_journeys`, `test_primum_payload_journeys` and `test_primum_craft_journeys`,
plus the curve fuzz `integration_tests/fuzz/test_primum_curve_fuzz.py`; see
`docs/testing/journeys.md`.

---

### Content pipeline — magic catalog export/import (#2486)

The full magic catalog is lore-repo-authorable content, not admin-only data: `Affinity`,
`Resonance`, `Facet`, `Gift`, `Tradition`, `IntensityTier`, `Technique` + its payload rows
(`TechniqueCapabilityGrant`/`TechniqueCapabilityRequirement`/`TechniqueDamageProfile`/
`TechniqueOutcomeModifier`/`TechniqueAppliedCondition`/`TechniqueRemovedCondition`/
`TechniqueFunctionTag`), `TechniqueStyle`, `StyleCapabilityRequirement`, `Restriction`,
`EffectType`, `PortalAnchorKind`,
`PathGiftGrant`, `TraditionGiftGrant`, plus `species.SpeciesGiftGrant` — all listed in
`CONTENT_MODELS`
(`core_management/content_export.py`) and exported/imported by the shared
`content_export.py`/`content_fixtures.py` pipeline (see
[content-authoring.md](content-authoring.md) for the driver). Every model's natural key is its
`NaturalKeyConfig.fields`: `Technique` is keyed `(gift, name)` (the `unique_technique_gift_name`
`UniqueConstraint` backs it — authoring a second technique with the same name under the
same gift raises `DuplicateTechniqueName`, a clean 400, not an `IntegrityError`); the grant
tables (`PathGiftGrant`, `TraditionGiftGrant`, `SpeciesGiftGrant`) key on their FK pairs
(`(path, gift)`, `(tradition, gift)`, `(species, gift)`); the other payload rows key on their
owning technique plus their own unique-constraint fields, except `TechniqueOutcomeModifier`,
a global outcome-tier table with no technique FK — it's a `OneToOneField` to
`traits.CheckOutcome` and keys on `outcome` alone; `PortalAnchorKind` keys on `name`
(`achievements.Achievement` keys on `slug` and is now in `CONTENT_MODELS`
alongside `AchievementStatRequirement`/`AchievementReward`/`RewardDefinition`/
`ConditionStatRule` — #2832). `load_entries` (`core_management/content_fixtures.py`)
upserts by natural key. There is no in-repo seed catalog to fall back on: the lore repo is the
single source (`seed_starter_gift_catalog()` was retired by #2474 — see "CG Starter
Gift/Technique Catalog" and "Content-vs-config boundary in the dev seed" above for the
seed-vs-content sequencing, which seeds the "Technique Cast" `ActionTemplate` config
prerequisite before `load_world_content()` runs, and ADR-0142 for the rationale).
The deferred-retry loop resolves load-order gaps *within* the content/grid load; it
cannot conjure a config row the load itself never creates — which is why the config
prerequisites run first in that sequence.

**`magic.ritual` is content-exportable, but a player's personal anima ritual is not
(#2724, ADR-0171).** `Ritual` also carries `NaturalKeyMixin` and lives in
`CONTENT_MODELS` — staff/lore-authored rituals (Sanctification, Homecoming, Covenant
Formation, etc.) export and import through the same pipeline as the rest of the
catalog above. But `provision_player_anima_ritual` creates one `Ritual` row per
player (their personal SCENE_ACTION anima ritual, `author_account` set to the
provisioning account), and that row must never ship in the content corpus as if
authored. `core_management.content_export.EXPORT_FILTERS` filters `magic.ritual` on
`author_account__isnull=True` at export time — a row-level predicate applied on top
of the model-level `CONTENT_MODELS` allowlist, not a separate model registration.
See `docs/systems/checks.md`'s "Seeded Compositions" section for the parallel case
on `checks.checktype`/`checks.checktypetrait` (`owner_sheet`), and ADR-0171 for why
both use a real owner column rather than a name-pattern exclusion.

---

### Cast observation — who noticed that cast (#2710, ADR-0170)

**[BUILT & WIRED].** How obvious a cast is to bystanders is a property of the caster's
Path-derived `TechniqueStyle`, resolved per observer at the moment the cast poses — not
a room-wide visible/hidden flag on the Technique or the Interaction. See ADR-0170 for
the full decision record; this section is the reference for the mechanism.

**Entry point:** `resolve_cast_audience(*, caster, technique, cast_openly=False) ->
CastAudience` (`world/magic/services/cast_observation.py`). `CastAudience` is a frozen
dataclass: `concealed` (bool), `full` (list of `Persona`), `vague` (list of `Persona`).
When `concealed` is False, `full`/`vague` are empty and the caller poses to the whole
room exactly as before #2710.

**Resolution:**
**Concealment hides attribution, not the event** (ADR-0187, #2734). Failing the
detection roll does not delete the cast from your feed — you still see what happened,
you just cannot say who did it. The tiers are a ladder of attribution:

0. Two free short-circuits run first, before any query: `cast_openly=True` (the caster's
   own one-way waiver) and a `SAME`-reach technique. Contact gives the actor away — you
   have to be standing on someone to stab or touch them — so a melee working is
   attributed no matter how subtly its caster works magic. This, not "is it magical", is
   what makes a sword swing unconcealable.
1. `_concealment_for(caster, technique)` reads the style `casting_style` resolves (#5002),
   the same style that supplies the cast's skill. It checks `technique.gift.style` first — a Minor Gift
   may impose its own casting style, overriding whatever the caster's Path would otherwise
   supply (#2905, ADR-0199), since a species-granted gift is magic the character never
   chose. Only when the gift sets no style does it fall back to `cast_concealment` off the
   caster's current Path's `TechniqueStyle`
   (`world.progression.selectors.current_path_for_character`). Returns 0 (overt — no check,
   byte-identical to pre-#2710 behavior) when neither the gift nor the Path sets a style, or
   the caster has no Path.
2. When `cast_concealment > 0`, the caster is unconditionally added to `full` — a caster
   always knows what they just cast.
3. `world.checks.models.CheckType.objects.filter(name=DETECT_CAST_CHECK_NAME,
   is_active=True)` resolves the detection check. **Missing this row fails CLOSED on
   attribution** (ADR-0033): nobody can name the caster, logged as a warning — but a
   perceptible working is still narrated to the room, since erasing every combat event
   from every participant's feed is a different failure, not a safe default.
4. Difficulty = `cast_concealment + compute_obstacle_rating(caster, check_type)`: the caster is
   a player character hiding something, so she counts as her full check total, not her level
   (ADR-5093, which replaced the level-only `level_opposition` of ADR-0166 for a player
   character who is the obstacle).
5. Every character co-located with the caster (excluding the caster) rolls
   `perform_check(observer, check_type, target_difficulty=difficulty)`:
   `success_level >= CAST_DETECTION_ATTRIBUTION_LEVEL` (2) → `full` (sees who cast what);
   `== 1` → `vague` (sees the effect and knows it was *a working*, not by whom);
   `<= 0` → `effect_only` (sees the effect, with no sense that magic was involved).
6. **`Technique.has_perceptible_effect`** (BooleanField, default `True`) is the one thing
   that still vanishes outright. A working that leaves nothing to perceive — a silent
   binding, a curse laid at a distance — leaves `effect_only` empty, and the pre-#2734
   hide-entirely behaviour holds for it alone. The default is `True` because almost any
   applied condition produces something a bystander would see.

No observer receives more than one pose, and no tier is told strictly less than a tier
that rolled worse — the `vague` line folds the effect in rather than replacing it.
`render_unattributed_action_narration` / `render_unattributed_cast_narration` build the
unattributed line, and deliberately carry **none** of the attributed line's suffix
clauses: the price clause is the cost the caster chose for the technique (#4099), a personal
attribution tell, the power clause names "the working"/"the ward"
(telling an `effect_only` observer that magic was involved), and the synergy clause
narrates condition interplay that reads as authored magic.

**The `PERCEIVED_ONLY` privacy tier** (`world.scenes.constants.InteractionVisibility`)
is how the resolved audience is persisted. It sits between `DEFAULT` and `VERY_PRIVATE`:
writer + `InteractionReceiver` rows can read it, **plus staff and the scene's GM** — a
scene must stay runnable for the person adjudicating it. The GM exception is a scene-log
read guarantee (`InteractionQuerySet.visible_to`'s `gm_visible` branch), shared by the REST list,
search, context and detail; a non-staff GM is denied on the reaction-witness gate
(`can_view_interaction`), which is staff-only. `VERY_PRIVATE` is
stricter and admits no exception, staff included; the two tiers are deliberately not
interchangeable (ADR-0170). `world.scenes.cast_services.create_cast_outcome_pose` writes up to three
Narrator OUTCOME poses when concealed — one per non-empty tier, each with that tier's
personas as receivers. Only the `full` pose carries `target_personas`: that FK drives
"this pose is about you" surfacing, and naming the target alongside an unattributed line
re-opens the attribution the lower tiers exist to withhold. It returns the attributed
pose, the one the caller wires to `SceneActionRequest.result_interaction`.
`_resolve_and_pose_cast` additionally sets the caster's own ACTION-mode Interaction to
`PERCEIVED_ONLY` with receivers = `audience.full` — concealing only the OUTCOME pose
would still show every bystander "Ilyra — Whisper of Binding" in the scene log via the
ACTION row's `technique_name`.

**`cast_openly`** (`SceneActionRequest.cast_openly`, `BooleanField`, default False) is
the caster's one-way waiver — it can only remove concealment for this cast, never add
it. Persisted rather than passed as a plain kwarg, so a request that waits for its target
(today only a risk-gated hostile cast, #777) still reads the caster's choice when it
resolves. A benign cast never waits (ADR-5347-C), so it poses at once with the flag in hand.

**Three enforcement points close three distinct leaks.** The scene log (above) is the
most visible one and the least of it — a concealed cast that only hid the pose while
still exposing the request row or the reaction gate would leak the caster's identity
through those other doors instead:

1. **`InteractionQuerySet.visible_to`** (`world/scenes/managers.py`) — read visibility
   for the scene log. **[BUILT & WIRED], needed NO change for #2710**: its room-heard
   predicate already requires `visibility=DEFAULT` and `receivers__isnull=True`, so a
   `PERCEIVED_ONLY` row is automatically excluded from "what the whole room heard"; its
   staff and GM branches already exclude only `VERY_PRIVATE`, so both already admit
   `PERCEIVED_ONLY`. The pre-existing writer/receiver `party` branch covers the caster
   and every observer in `audience.full`/`audience.vague` for free.
2. **`SceneActionRequestViewSet.get_queryset`** (`world/scenes/action_views.py`) — the
   REST object permission surface. The *target* of a cast rolls detection like any other
   observer and can fail to perceive it, but `SceneActionRequestSerializer` still
   serializes `technique_name` and `initiator_persona` on the request row itself — so a
   request whose result is `PERCEIVED_ONLY` is excluded for any non-initiator viewer who
   has no matching `InteractionReceiver` row on `result_interaction`, via a correlated
   `Exists()`/`OuterRef` subquery (not a joined `receivers__persona_id__in=` condition —
   see the code comment for why the join shape silently mis-hides multi-receiver rows).
3. **`can_view_interaction`** (`world/scenes/interaction_services.py`,
   `reaction_services.py:132`) — the witness gate for `react_to_window`. **[BUILT &
   WIRED]** — an earlier draft of this spec incorrectly claimed this predicate was
   unwired and proposed deleting it; it is not, and doing so would have let a bystander
   react to a concealed cast they never perceived, which is itself an IC act (a reaction
   implies "I saw that"). It was kept and taught the `PERCEIVED_ONLY` tier: writer or
   receiver, plus staff (unlike `VERY_PRIVATE`, which is writer/receiver-only).

These surfaces stay legitimately distinct rather than collapsing into one
predicate: `visible_to` and `readable_by` filter a **queryset** (the scene log feed, and the
REST detail through `get_queryset`), and `can_view_interaction` gates an **IC action** (can this persona react as a witness).
A viewer's account being permitted to read a row and a viewer's *character* having
witnessed the underlying event are different questions.

**Combat casts ARE covered as of #2734** (they were a stated scope boundary of #2710).
The seam is `world.combat.services._record_and_broadcast_pc_action` — the single site
that poses a resolved focused action — **not** `broadcast_action_outcome`, which has
~15 callers (flee outcomes, encounter-end lines, clash resolution, covenant
insight/weakness) and must stay unconditional for all of them. It instead takes an
optional `audience` kwarg plus an `unattributed_narration` string; `None`/`""` (every
non-cast caller) keeps the room-wide broadcast byte-identical. Concealed, it fans the
outcome out as one `PERCEIVED_ONLY` pose per non-empty tier, delivering live via
`_send_to_objects` rather than `_broadcast_to_location` so the WebSocket matches the
persisted receiver rows. The ACTION row (whose content is the technique name) is
concealed through the shared `conceal_action_interaction`, which moved from
`scenes/cast_services.py` to `world.magic.services.cast_observation` so both paths use
one implementation.

The audience is resolved by rolling, so it is resolved once per cast and kept in a
`CastNotice` (`services/cast_observation.py`), which rolls when a line first asks. A combat
action keeps its own (`CombatRoundAction.cast_notice`), because a guard by technique can
answer a blow before the guardian's turn. A clash contribution and a scene cast each make one.
The spectacle lines that follow a concealed cast reach `audience.full` alone (#5618).

**Every later line that names a hidden caster reads the same answer (#5659).**

- **Sent while the cast resolves.** `noticing_cast(notice)` wraps the work, and
  `audience_for_line_about(sheet_ids, text)` answers who may read a line sent from inside it:
  `None` for the whole room, else those who noticed. `announce_fired_perks` asks it, so a vow's
  line about the caster, as subject or holder or named in the text, reaches only them.
- **A guard by technique.** Its lines take `action.cast_notice.audience`. Those who missed the
  guardian read that the blow turned aside, or that it slammed into its new target. A guard that
  fails, or that she pays for with her soul, takes `attributed_only(...)`: they read nothing.
- **A ward that goes off later.** `audience_of_standing_effect(instance)` finds the row of the
  cast that laid the condition and reads who noticed from it, with no second roll and no new
  column. A reader who has left the bearer's room is not told. It limits the reactive moment
  lines, "gutters out", "bleeds soul" and "flickers and fails". A bearer who missed the cast is
  told in private what happened to them, and the caster is not named.
- **The clash panel.** `ClashStateSerializer.contributors` names whoever the scene log names:
  what a viewer may not read there is merged into one row called "Someone" with no
  `participant_id`.
- **No stored row (an ephemeral fight, or a condition a passive technique laid).** Only the caster
  reads a later line. In the clash panel the scene's GM and staff see the name too.

A new line that can name the caster of a technique must ask one of these before it goes to a
room. Each observer's noticing roll is
`silent=True`, so an observer who misses the cast sees nothing of having rolled: no
kindling, perk announcement, Legend contribution or spent once-only condition.

**Combat is why the model is an attribution ladder rather than an existence dial.** It is
the one place where hiding the pose erases something the player has no other way to
learn: vitals are viewer-scoped (`world/combat/serializers.py`'s `_can_view_vitals`) and
no damage path emits a separate "you take N damage" message, so the OUTCOME pose is the
only channel. Under the pre-#2734 model a concealed working could wound, knock out or
drop a PC whose feed showed an empty round and a health bar that silently moved.

There is **no `cast_openly` equivalent in combat**: `cast_openly` is a
`SceneActionRequest` field and `CombatRoundAction` has none, so a combat cast always
resolves at the caster's style concealment. A deliberate in-combat reveal is its own UX
surface, not built.

A fourth read surface was closed alongside the three above:
`ActionOutcomeDetailsView` (`world/combat/views_outcome_details.py`) gated on
`can_view_encounter_effects` — *encounter*-level, which answers "may you see effects in
this fight" but not "did you perceive THIS act" — so a concealed cast's effect rows were
readable by anyone in the encounter who passed its interaction id. It now filters
through `Interaction.objects.visible_to` first.

**Content dependency — this feature ships INERT until authored, and every piece of that
content lives in the lore repo, never as arxii seed data:**
- `DETECT_CAST_CHECK_NAME` (`world/magic/constants.py`, value `"Perception"`) — the
  detection `CheckType` row itself. Absent → fails closed (nobody ever detects).
- A `CheckTypeCapabilityModifier` row bridging a magic-detection capability into that
  `CheckType`, so a character with such a capability rolls better at detection. Without
  it, detection is a flat stat/skill roll with no capability leg (ADR-0170 — this bonus
  is deliberately never an auto-detect threshold).
- Non-zero `TechniqueStyle.cast_concealment` values per style. Every style defaults to 0
  (overt) until authored otherwise, so no existing style behavior changes until content
  chooses to make one subtle. The default-rows button sets Susurration to 2 (#5669).

---

## Key Methods and Properties

### The picture of an aura (#5642, ADR-5642) [BUILT & WIRED]

`aura_picture(sheet, *, live)` (`world/magic/services/aura_picture.py`) works out what an aura looks
like, and nothing else does. It returns an `AuraPicture` (`types/aura_picture.py`) or None for a
character with no resonance to draw:

- `colors`, the largest first: each resonance's `name`, `affinity_name`, `color_hex` and `percent`. An
  affinity's share is split among its resonances by `lifetime_earned`, evenly when none has earned
  anything. A resonance that covers nothing is left out unless it is kindled.
- With `live=True`: each colour's kindled `strength` (the tier's rank) and `strength_name`, `strengths`
  (the highest rank there is), and `soulfray_stage` out of `soulfray_stages` with `soulfray_name`. With
  `live=False` these are 0 and blank.

**Who gets which.** Live: a look whose roll read the aura (`_aura_reading`,
`world/forms/services/study.py`), and the character's own player through
`GET /api/magic/character-auras/`, whose `picture` is null for anyone else, staff included, and for the
player of an NPC while that NPC is lent to somebody (`playable_by`). A look by a character a staff account
plays reads everything with no roll (`_everything_read`), so it shows the live picture when aura sight is
up. Calm: the
sheet payload (`magic.aura.picture`), the same for every reader, and the waiting sheet of a character in
creation (`picture_from` with the draft's shares and seeds). A mask hides none of it; an aura veil and a
failed roll hide all of it. The reason a player wrote for a feeling is in none of them.

**Words.** Telnet `look` prints one line for each colour ("Fury (Primal) - Blazing") and "Soulfray:
Sundering 4/5." (`picture_lines`). `resonance kindled` uses the same line (`resonance_line`).

**Reads.** Looking again costs no query: a second `aura_picture` reads nothing from the database, live
or calm, in a scene or in a fight. The finished picture is not stored anywhere. Every fact behind it is
kept in memory by the thing it belongs to, and the write that changes the fact drops that one list, so
the next look is worked out from the new rows. The facts behind a kindled strength and where each is kept:

| What kindles | Kept on | Dropped by |
|---|---|---|
| A Rally, a GM or a roll at long odds | `Scene.cached_kindlings`, `CombatEncounter.cached_kindlings` | any save or delete of a `Kindling` |
| A feeling, her own or somebody else's | the character's `conditions` handler; her word and reason in `feelings` | any save or delete of a `ConditionInstance`; `declare_mood` |
| A tie to someone here | `CharacterSheet.cached_relationship_sides`, `character.threads` | any save or delete of a side; `threads.invalidate()` |
| Somebody here is badly hurt | `CharacterSheet.cached_vitals` | any save or delete of a `CharacterVitals` |
| An organization's or a covenant's members | `Organization.cached_active_memberships`, `Covenant.cached_membership_rows`, `CharacterSheet.cached_covenant_role_rows` | any save or delete of a membership |
| One player behind both | `RosterEntry.cached_active_loans` and the tenures | any save or delete of an `NPCLoan` |
| A mission's theme | `MissionTemplate.cached_themes`, `MissionOption.cached_themes` | `forget_themes(owner)`, which every writer of `themes` calls |
| What she aims at this round | `CombatParticipant.cached_declared_actions` | any save or delete of a `CombatRoundAction` |

A write that is rolled back takes its effect on these lists with it (`PoppedCachedProperty`,
ADR-0298). One kind of row is outside this: a `KindlingSituation` staff give a covenant vow perk's own
situation (surrounded, say) asks that perk's evaluator (`world/covenants/perks/evaluators.py`), and in
a fight many of those still make one to five queries on every look. Outside a fight none do, and no row
the game ships uses one.

**Drawing.** `frontend/src/magic/auraSwirl.ts` draws it and `AuraPicture.tsx` names the colour under the
pointer; see `frontend/src/magic/CLAUDE.md`. Creation's strength step draws a wide bloom and a lit rim around
it (`auraLight`, `AuraSwirl`'s `lit`); a look and the sheet keep that space for a kindled glow.

### CharacterAura

```python
# Get a character's aura (OneToOne relationship)
aura = character.aura  # May raise DoesNotExist if not created

# Get dominant affinity
aura.dominant_affinity  # Returns the dominant Affinity row

# One affinity's share, by row
aura.percent_for(Affinity.objects.get_primal_affinity())  # Decimal

# Write all shares at once (must sum to 100)
from world.magic.services.aura import set_aura_shares
set_aura_shares(aura, [AffinityShare(affinity=celestial, percent=Decimal("50.00")), ...])
```

### Thread (new Spec A model)

```python
# The populated FK, picked by target_kind
thread.target   # Returns the Trait / Technique / ObjectDB / CharacterRelationship / RelationshipCapstone

# The resonances it holds (#5123): rows by amount, the first is the leading resonance
thread.resonance_rows.all()                    # ThreadResonance rows, leading first
thread.resonance                               # the leading one; never assign it directly
character.threads.resonances_of(thread)        # the handler's cached read, leading first
from world.magic.services.thread_rows import refresh_leading_resonance
# every writer of rows calls refresh_leading_resonance(thread), then character.threads.invalidate()

# Resolved level cap (per Spec A §2.4)
from world.magic.services import (
    compute_anchor_cap,
    compute_level_cap,
    compute_effective_cap,
)
cap = compute_effective_cap(thread)   # min(level_cap, anchor_cap)
```

**Thread caps and one scale (#4585, #5091).** A thread shows its stored level, like stats
and skills (ADR-5091; #4585's divide-by-10 "shown level" is gone): a thread at 30 reads 30.
`compute_level_cap(sheet)` = `get_character_path_level(character) ×
PATH_LEVEL_CAP_MULTIPLIER` (10, `world/magic/constants.py`; the sanctum Homecoming cap
reads the same constant), so a level-3 character's threads stop at 30. A sheet
with no class level still gets 10. `compute_effective_cap` = min(level cap, anchor cap)
and is the only place the level cap applies; each anchor cap holds only what its anchor
imposes (ORGANIZATION: the org's granted cap; GIFT: the level cap; FACET:
`lifetime // ANCHOR_CAP_FACET_DIVISOR`). No cap reads Path stage; `_current_path_stage`
remains for the progression dashboard's display. An imbue that stops at the level cap
reports `blocked_by="LEVEL_CAP"`; the thread serializer's field is `level_cap`.

Every authored thread threshold is a stored thread level compared directly against
`thread.level` (restated x10 by migration `0399_one_scale_values`): crossings (30, 60, 110,
160, 210, `is_thread_crossing_level`: the Path crossings times ten),
`ThreadCrossingThreshold.level`, `TechniqueVariant`/`CovenantRole.unlock_thread_level`,
`ThreadPerk.min_thread_level`, `ThreadPullEffect.min_thread_level`,
`CovenantRoleGiftGrant.unlock_thread_level`, `VowAddedEffect.unlock_thread_level` and
`CREATION_PERSONALIZATION_MAX_LEVEL` (10). The imbue loop and the crossing handlers check
each level passed with `is_thread_crossing_level`. Formulas tuned "per 10 thread levels"
keep their numbers by counting `thread_rung(level)` (`level // THREAD_RUNG_SIZE`,
`services/threads.py`), an internal step never shown: Soul Tether's per-scene cap and
Hollow max, the outfit trickle's level factor, facet effect bonuses, vow added-effect
scaling, the vow size step, derived amounts with a thread-level input and substance power.
The predicate DSL's `min_thread_level` reads the stored level, like its `min_trait`.

### Per-Character Handlers

```python
# character is a Character typeclass instance
threads = character.threads.all()                    # list[Thread] (cached, retired_at filtered)
threads_for_res = character.threads.by_resonance(resonance)
passive_hp = character.threads.passive_vital_bonuses("MAX_HEALTH")

balance = character.resonances.balance(resonance)    # int
lifetime = character.resonances.lifetime(resonance)  # int
cr = character.resonances.get_or_create(resonance)   # CharacterResonance (lazy create)
most_recent = character.resonances.most_recently_earned()   # used by Mage Scars

active_pulls = character.combat_pulls.active()       # list[CombatPull]
pulls_in_enc = character.combat_pulls.active_for_encounter(encounter)
pulled_hp = character.combat_pulls.active_pull_vital_bonuses("MAX_HEALTH")

# After any mutation that changes these collections, call:
character.threads.invalidate()
character.resonances.invalidate()
character.combat_pulls.invalidate()

# Capability magnitude curve (#2708, ADR-0169) — see docs/systems/conditions.md's
# "Capability magnitude curve" section for the full formula/oracle detail.
context_free_power = character.threads.context_free_power  # int, memoized
contextual_power = character.threads.contextual_thread_power(action_ctx)  # int
```

### Capability Magnitude Curve — Technique & Thread Grants (#2708, ADR-0169) [BUILT & WIRED]

Both `TechniqueCapabilityGrant.calculate_value()` (`world/magic/models/techniques.py`)
and thread-passive tier-0 `CAPABILITY_GRANT` rows (`CharacterThreadHandler
._passive_capability_grants_cache`, `world/magic/handlers.py`) curve their authored
`base_value`/`capability_grant_value` geometrically by the caster's real power, via the
shared `world.magic.services.capability_curve.apply_capability_curve` helper:

```
value = round(base * 2 ** (sensitivity * power / power_per_doubling))
```

Gated on the `CapabilityPowerConfig` singleton (pk=1, `power_per_doubling` — power
required to double the value, default 10) existing at all (registered in the admin,
singleton-guarded, in #3712; before that the required-content dashboard reported the
row missing and there was no page on which to create it) — no row means every consumer
returns its pre-#2708 number unchanged, so the migration that ships the model is inert
on landing. `intensity_multiplier` (technique grants) / `thread_level_multiplier(level)`
(thread grants) is the curve's exponent sensitivity, not an additive term — a grant
authored at sensitivity `0` (every pre-#2708 row) is inert under the curve regardless of
config-row existence. Never returns less than `base` — the curve is a pure empowerment
axis; a negative `ConditionCapabilityEffect` is still how impairment works.

**Power inputs, by grant type:**

- **Technique grants** — counted only when cast (#5503, ADR-5503): the cast's power
  ledger is fed to `calculate_value(effective_power=ledger.total)`. Before the cast the
  availability oracle's `world.mechanics.services._get_technique_sources` previews and
  ranks a grant at `technique.intensity + context_free_power + contextual_thread_power`.
  `context_free_power` (`CharacterThreadHandler`, memoized `@cached_property`) is
  `_derive_power(channeled_intensity=0, technique=None, applicable_threads=[]).total` —
  the character-level term plus globally-scoped condition/character modifiers, nothing
  technique- or thread-contextual. `contextual_thread_power(ctx)` sums the batched,
  level-scaled tier-0 `INTENSITY_BUMP` of every owned thread that
  `_anchor_ambiently_active` (below) confirms is genuinely engaged by `ctx` right now.
  **Deliberately excludes combat's `effective_power`** — a character's capability standing
  must not flicker based on whether combat happens to be running.
- **Thread-passive `CAPABILITY_GRANT` rows** — sensitivity is
  `thread_level_multiplier(thread.level)` (the same #1718 level-bucketing helper pull
  resolution uses); power is the same `context_free_power` + `contextual_thread_power`
  figure. Multiple threads granting the same capability fold by **MAX**, mirroring
  ADR-0034 individuation on the technique-grant side — never sum.

**Ambient activation** — `world.magic.services.resonance._anchor_ambiently_active` —
is the demonstrable-activation gate for the contextual thread-power term: the passive
sibling of `_anchor_in_action` (the paid-pull predicate), and deliberately a **separate
function**, not a shared one with an `ambient=` flag. A pull is paid for, so
`_anchor_in_action` lets a player *assert* involvement for anchor kinds with no anchor in
the action graph (GIFT, RELATIONSHIP_*); a free passive contribution costs nothing, so
every arm of `_anchor_ambiently_active` tests real state instead — a GIFT arm checks the
involved technique's actual gift, a SANCTUM arm checks the character's actual current
room, a FACET arm checks actually-worn items. Ten arms total (COVENANT_ROLE, TECHNIQUE,
GIFT, TRAIT, SANCTUM, RELATIONSHIP_TRACK, RELATIONSHIP_CAPSTONE, FACET, MANTLE, ORGANIZATION);
the `ORGANIZATION` arm (#2731) is true while the character is on the organization's business,
`world.societies.on_business.is_on_organization_business` (a place it holds, a person it has
an opinion of, a mission it commissioned, or a story that names it as a subject; ADR-2731). The paid pull
`_anchor_in_action` is unchanged and still treats an organization thread as always involved.
The canonical case this predicate exists to catch: a
pyromancer's fire-gift thread must not raise their ability to climb a wall.

`get_effective_capability_value(sheet, capability, *, action_ctx=None)` (the agency
oracle, `world/conditions/services.py`) threads an optional real `PullActionContext`
through to the technique-grant power derivation above. Full detail (severity-scaling fix
on `ConditionCapabilityEffect`, the ambient-default fallback and its `TRAIT`-thread
limitation, the ORGANIZATION arm, the two-grant-path disambiguation) lives in
`docs/systems/conditions.md`'s "Capability magnitude curve" section and
`docs/adr/0169-capability-magnitude-curves-geometrically-with-contextual-power.md`.

**Not the same mechanism as a paid pull's `CAPABILITY_GRANT`.** `resolve_pull_effects`
(tiers 0-3, feeding `CombatPull`/`CombatPullResolvedEffect` — see "Thread Pull —
Declaration Modifier" below) still treats `CAPABILITY_GRANT` as binary, gated only by
`min_thread_level`; it does not read `capability_grant_value` and is unaffected by this
curve. The two paths answer different questions from the same authored row: "is the
capability granted for this committed pull" (pull-commit) vs. "what is this capability's
standing value right now" (the oracle read above).

### Technique

```python
technique.tier        # Derived from level: 1-5=T1, 6-10=T2, etc.
technique.intensity   # Base power stat
technique.control     # Base safety/precision stat
technique.anima_cost  # Base anima cost to activate
technique.target_type # ActionTargetType: SELF / SINGLE / AREA / FILTERED_GROUP (default SINGLE)
```

### Resonance-Environment Services

All three live in `world/magic/services/resonance_environment.py`.

```python
from world.magic.services.resonance_environment import (
    magical_profile,
    resonance_environment_for_cast,
    refresh_resonance_alignment,
    clear_resonance_alignment,
)

# Magic-capability gate — derived, never asserted or stored.
# Returns CharacterAura if the sheet's character has one (every finalized PC);
# returns None if Quiescent (NPC, not-yet-finalized character).
aura = magical_profile(character_sheet)   # CharacterAura | None

# OPPOSED backfire — called from the technique-use orchestrator ("Step 10",
# world/magic/services/techniques.py) immediately after accrue_corruption_for_cast.
# Gated by magical_profile. Resolves consequence pool → select_consequence_from_result
# → apply_resolution. Emits no event, runs no flow.
resonance_environment_for_cast(
    caster_sheet=sheet,     # CharacterSheet (extension model, not ObjectDB)
    room_profile=profile,   # RoomProfile (evennia_extensions)
    technique=technique,    # Technique | None
)

# ALIGNED presence buff — called from Character.at_post_move.
# Idempotently clears any prior alignment buff, evaluates presence-time resonance,
# and applies the highest matching ResonanceAlignmentBoonTier buff ConditionTemplate.
refresh_resonance_alignment(character_sheet=sheet)

# Explicit clear — called from at_pre_move(destination=None) and at_post_unpuppet.
clear_resonance_alignment(character_sheet=sheet)
```

**Integration points:**
- **Cast pipeline:** `resonance_environment_for_cast` is "Step 10" in
  `world/magic/services/techniques.py`, sibling of `accrue_corruption_for_cast`.
- **Movement pipeline:** `refresh_resonance_alignment` / `clear_resonance_alignment` are
  wired in `typeclasses/characters.py` via `Character.at_post_move`, `at_pre_move`, and
  `at_post_unpuppet`.

---

## Common Queries

### Check if character has a gift

```python
from world.magic.models import CharacterGift

# By gift name
has_pyromancy = CharacterGift.objects.filter(
    character=character,
    gift__name="Pyromancy"
).exists()

# Get all character's gifts
character_gifts = CharacterGift.objects.filter(character=character).select_related("gift")
```

### Get character's aura or create default

```python
from world.magic.models import CharacterAura

aura, created = CharacterAura.objects.get_or_create(character=character)
if created:
    # A creation pick seeds lifetime resonance (no balance); the aura derives from it.
    seed_creation_resonance(sheet, resonance, lifetime=100)
```

### Get character's techniques from a specific gift

```python
from world.magic.models import CharacterTechnique

techniques = CharacterTechnique.objects.filter(
    character=character,
    technique__gift__name="Shadow Majesty"
).select_related("technique", "technique__gift")
```

### Get all threads for a character

```python
# Preferred: use the cached handler (single query, select_related on all targets).
threads = character.threads.all()

# Direct ORM (bypasses the handler cache):
from world.magic.models import Thread

threads = Thread.objects.filter(
    owner=character_sheet,
    retired_at__isnull=True,
).select_related(
    "resonance__affinity",
    "target_trait",
    "target_technique",
    "target_facet",
    "target_relationship",
    "target_capstone",
    "target_covenant_role",
    "target_sanctum_details__feature_instance",
)
```

### Grant and spend resonance currency

```python
from world.magic.services import (
    grant_resonance,
    spend_resonance_for_imbuing,
    spend_resonance_for_pull,
    preview_resonance_pull,
    weave_thread,
    accept_thread_weaving_unlock,
    compute_thread_weaving_xp_cost,
)

# Earn (Spec C will author the gain surfaces that call this):
cr = grant_resonance(
    character_sheet=sheet,
    resonance=resonance,
    amount=3,
    source="social_scene_endorsement",
    source_ref=scene.pk,
)
assert cr.balance >= 3 and cr.lifetime_earned >= 3

# Imbue a Thread with one resonance the character holds (greedy advancement through
# developed_points -> level; the thread's row for that resonance grows by the amount):
result = spend_resonance_for_imbuing(
    character_sheet=sheet,
    thread=thread,
    resonance=resonance,
    amount=20,
)
# result is a ThreadImbueResult dataclass with the starting/ending level,
# dp remaining, and blocked_by reason if the bucket stopped early.

# Pay XP at an XP-locked boundary (level 20/30/40 on the internal scale):
from world.magic.services import cross_thread_xp_lock
cross_thread_xp_lock(character_sheet=sheet, thread=thread, level=20)

# Pull (combat or ephemeral):
pull_result = spend_resonance_for_pull(...)

# Weave a new thread (requires the unlock):
new_thread = weave_thread(
    character_sheet=sheet,
    resonance=resonance,
    target_kind="TRAIT",
    target=trait_instance,
    name="Grandfather's patience",
)

# Acquire a ThreadWeavingUnlock (in-band or out-of-band pricing); the teacher is the offer's.
cost = compute_thread_weaving_xp_cost(unlock, sheet)
lesson = accept_thread_weaving_unlock(sheet, offer)   # LessonPurchase: .receipt, .bonus (#4456)
```

### Preview a pull without mutating state

```python
from world.magic.services import preview_resonance_pull

preview = preview_resonance_pull(
    character_sheet=sheet,
    tier=2,
    threads=[thread_a, thread_b],
    combat_encounter=encounter_or_none,
    payers={thread_b.pk: domination},   # thread id -> paying resonance; omitted = leading
)
# preview.resonance_cost / preview.anima_cost / preview.affordable
# preview.resolved_effects — list of scaled per-effect snapshots
# preview.per_thread: per pulled thread, every held resonance as a PayerOption
#   (resonance, cost, balance, affordable, effects, level_read)
```

### UI helper queries

```python
from world.magic.services import (
    imbue_ready_threads,
    near_xp_lock_threads,
    has_woven_a_thread,
    threads_blocked_by_cap,
)

ready = imbue_ready_threads(sheet)      # threads some held resonance with a balance can imbue
near = near_xp_lock_threads(sheet)      # threads approaching an XP-locked boundary
capped = threads_blocked_by_cap(sheet)  # threads blocked by path or anchor cap
woven = has_woven_a_thread(sheet)  # leaves out the threads that character creation made
```

### Get intensity tier for a value

```python
from world.magic.models import IntensityTier

# Get the highest tier at or below the intensity value
tier = IntensityTier.objects.filter(
    threshold__lte=intensity_value
).order_by("-threshold").first()
```

---

## API Endpoints

All endpoints require authentication. Base URL: `/api/magic/`

### Lookup Tables (Read-Only)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/styles/` | GET | List technique styles (the catalog a `Path` points at) |
| `/effect-types/` | GET | List effect types |
| `/restrictions/` | GET | List DESIGN-kind restrictions only (the builder catalog); PRICE-kind rows never appear here (#4099 final fix) |
| `/facets/` | GET | List facets (flat vocabulary, #3776) |
| `/gifts/` | GET (POST/PATCH/DELETE staff only, #4898) | List all gifts |
| `/gifts/{id}/` | GET | Gift detail with nested techniques |

**Note:** The `/thread-types/` endpoint was removed as part of Spec A —
the legacy ThreadType lookup no longer exists.

### Character Data (Filtered to owned characters)

Reads are scoped to the characters the account plays (staff see all). The router's own
create, update and delete on these rows are staff-only (`IsStaffForBaseWrites`,
`world/magic/permissions.py`, #4898): the game writes them through services, and no web
client flow writes them directly.

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/character-auras/` | GET (POST/PATCH/DELETE staff only) | Character aura data: each share's `percent` and `settled_percent`, the unsettled reading (`unsettled`, `unsettled_line`, `unsettled_affinity_name`; #5123), and for the character's own player the live `picture` (#5642, null for anyone else) |
| `/character-auras/{id}/set-glimpse-tags/`, `set-glimpse-prose/`, `link-glimpse-distinction/`, `unlink-glimpse-distinction/` | POST | The player's own Glimpse edits (the web client's aura writers) |
| `/character-resonances/` | GET (POST/PATCH/DELETE staff only) | Character resonances (balance + lifetime_earned per Spec A §2.2; players change them through service functions, not REST mutations) |
| `/character-gifts/` | GET (POST/PATCH/DELETE staff only) | Character's acquired gifts. Players gain gifts through `grant_gift_to_character`; a staff DELETE also takes the gift's natural weapon (#4898) |
| `/character-anima/` | GET (POST/PATCH/DELETE staff only) | Character anima pool (`band`, the qualitative `anima_band_for` word, #1446) |
| `/techniques/` | GET (POST/PATCH/DELETE staff only) | Character techniques |
| `/techniques/author/` | POST | Author a technique via `AuthorTechniqueAction`; 201/400/403 |
| `/techniques/price/` | POST | Dry-run budget breakdown (read-only) |

### Technique Progress / Training Session (#2739)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/technique-progress/` | GET | The acting character's own `TechniqueProgress` meters (`?character_sheet=<id>`, mirrors `MotifStyleViewSet`'s scoping) — bare array, not paginated |
| `/technique-progress/{technique_id}/train/` | POST | Runs one training session via `TrainTechniqueAction`; body `{ap_to_invest?}`. `{technique_id}` is the `Technique` pk, not the meter's own pk — a technique with no meter fails 400 with the action's own message, never a 404 |

Telnet parity: `train technique <technique> [=<ap>]` / bare `train technique` for the meter list (`CmdTrain`).

### Mage Scars (renamed from Magical Scars — §7.2 display-only)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/pending-alterations/` | GET | List open Mage Scars for the requesting account |
| `/pending-alterations/{id}/` | GET | Retrieve one Mage Scar |
| `/pending-alterations/{id}/resolve/` | POST | Resolve via library pick or author-from-scratch; takes optional `body_region` and `sight_text` (#5403) |
| `/mage-scars/` | GET | The Mage Scars of the account's characters with spot and sight text (`?target=` narrows to one, #5403) |
| `/mage-scars/{id}/look/` | POST | Change a scar's `body_region` and `sight_text`; a field left out is kept (#5403) |
| `/pending-alterations/{id}/library/` | GET | Tier-matched library template list |

### Moving a thread to another facet (#6164)

A facet thread moves to another facet for gold, and its level and resonances go with it. The
cost is `THREAD_MOVE_GOLD_PER_TEN_LEVELS` for each full ten levels, and never less than one
such step (`thread_move_cost`, in coppers), paid from the purse and consumed. `move_thread_to_facet`
(`services/threads.py`) refuses a retired thread, a thread on anything but a facet, a facet that
another of the character's threads holds, a thread with a perk made for its facet (refund the
perk first), and a short purse. `MoveThreadAction` (`move_thread`) is behind telnet
`threads move <thread> to <facet>` and `POST /api/magic/threads/<id>/move/ {facet}`;
`ThreadSerializer.move_cost` carries the price, null for a thread on anything else.

### Threads, Pull Preview, Rituals, ThreadWeaving (Spec A §4.5)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/threads/` | GET | List threads owned by requesting account (staff see all); excludes retired. Each row's `display_name` is the thread's own name, else its anchor's (`thread_display_name`, `crossing/handlers.py`; a Gift thread is minted unnamed, so it reads as its Gift; #5123) |
| `/threads/` | POST | Weave a new thread. The weaver is the acting character (no character in the body); serializer delegates to `weave_thread`. For `target_kind=RELATIONSHIP_TRACK`, `target_id` is the `RelationshipType` **catalog** id (not a relationship row pk) and `target_persona_id` (required, that kind only) names the partner — see the RELATIONSHIP_TRACK contract note below (#2159, #3957) |
| `/threads/{id}/` | GET | Thread detail with anchor + the leading `resonance` and `resonances[]` (every `ThreadResonance` row: `resonance_id`, `resonance_name`, `amount`, `leads`; #5123), and `next_level_cost`: the developed points an imbue takes to reach the next level, from `next_level_cost(thread)` in `services/threads.py`. The list leaves it out (#6123) |
| `/threads/{id}/resonance-options/` | GET | The retune rite's targets for a thread (`?from_resonance=&amount=`; see "Thread retune") |
| `/threads/{id}/` | DELETE | Soft-retire (stamps `retired_at`; row remains for historical references) |
| `/thread-pull-preview/?character_sheet=<id>` | POST | Read-only preview; body `{tier, thread_ids[] (any resonances), payers? ({thread_id: resonance_id}), burn_parts? ([{resonance_id, points}]), action_context?, technique_id?, target_id?, wound_id?}`; returns resonance/anima cost + `affordable` + `resolved_effects[]` + `per_thread[]` (every held resonance as a payer option with its cost, balance, effects and `level_read`) |
| `/rituals/perform/?character_sheet=<id>` | POST | Dispatch a Ritual via `PerformRitualAction.run()` (`actions/definitions/ritual.py`, key `perform_ritual`; shared with telnet `CmdRitual`, #1331). Body `{ritual_id, kwargs, components[]}`; Imbuing takes `{thread_id, resonance_id}` in kwargs (the view resolves the thread; `resonance_id` must be a resonance the character holds, #5123) |
| `/teaching-offers/` | GET | Read-only list of `ThreadWeavingTeachingOffer` records |

**The two thread rites (#5827).** `WeaveThreadAction` and `ImbueAction` each finish a
CEREMONY ritual found by name ("Rite of Weaving", "Rite of Imbuing"). The default-rows
button's "Thread rites" group creates both, `client_hosted`, with `PLACEHOLDER` text; a ritual
of either name that staff already have is left as it is. On telnet the rite is its own step
(`ritual Rite of Weaving`, then `thread weave`). The web sends one request: `POST /threads/`
and the imbue form of `/rituals/perform/` both go through `perform_rite_and_finish`
(`actions/definitions/ritual.py`), which runs the rite with its own checks and costs (the weave
takes components from what the character carries, as telnet does; imbuing takes the request's
`components`) and then the finisher. A refused finisher undoes the rite, so nothing is pending
or spent. A rite performed earlier and still waiting is finished without being performed again.
A second live thread on one anchor is refused with "You already have a thread on that. Imbue it
instead."

**The answer to a ritual for one person** carries `message`, the line telnet prints, and the
Rituals page shows it.

**An invitation that ran out** (`RitualSession.expires_at`): `accept_session` and
`fire_session` raise `SessionExpiredError` ("This ritual invitation has run out."), and both
lists (`GET /rituals/sessions/`, `ritual sessions`) leave it out. No job deletes the row.

**API conventions.**
- A mutation acts as the tab's character (`X-Character-ID`, read as `acting_persona`), or,
  where a page can be about another of the player's characters, names it with
  `?character_sheet=<id>` — no implicit first-sheet selection.
- Service functions raise typed exceptions with `user_message` properties
  (`AnchorCapExceeded`, `InvalidImbueAmount`, `ResonanceInsufficient`,
  `WeavingUnlockMissing`, `RelationshipBondNotOwned`, `XPInsufficient`,
  `RitualComponentError`). Views surface those messages as HTTP 400 detail
  (never raw `str(exc)`).
- **RELATIONSHIP_TRACK catalog-id contract (#2159, retargeted #3957).** `target_id` for a
  RELATIONSHIP_TRACK weave is the `RelationshipType` catalog id, never a relationship row
  pk. The request must also carry `target_persona_id` (write-only, RELATIONSHIP_TRACK only)
  naming the partner. `ThreadSerializer._resolve_relationship_track_target` resolves the
  caller's OWN side (`CharacterRelationship(source=character_sheet, target=partner_sheet,
  is_active=True)`) and refuses unless that side holds an OPEN label of that type — mirroring
  telnet's `CmdWeaveThread._resolve_track_anchor` — with a friendly, alt-safe message rather
  than a raw not-found error. The weave additionally requires the side's claimed `tier` to
  reach `RelationshipGrowthConfig.thread_min_tier` (`RelationshipTierTooLow`); soul-tether
  formation still weaves its RELATIONSHIP_CAPSTONE thread on a tier-0 tie. RELATIONSHIP_CAPSTONE
  keeps resolving by its own pk (`target_persona_id` not used).
- `weave_thread` asserts relationship-bond ownership for RELATIONSHIP_TRACK /
  RELATIONSHIP_CAPSTONE anchors (`_validate_relationship_ownership` resolves the
  side row through `relationship_side_from_row` — for RELATIONSHIP_TRACK the target IS
  that side since #3957 — and compares `side.source_id != character_sheet.pk`,
  raising `RelationshipBondNotOwned`, #2033) **after** the `ThreadWeavingUnlock`
  gate — the unlock gate alone is not sufficient because track-progress/capstone
  rows can belong to any character's relationship, but ordering the ownership
  check second means an unlocked-but-unauthorized direct-service caller sees
  `WeavingUnlockMissing` first, never confirming a foreign row's existence.
  This assertion is defense-in-depth for direct service callers only:
  `ThreadSerializer._resolve_target` (web) and the telnet `_resolve_track_anchor`
  /`_resolve_capstone_anchor` resolvers (`commands/weave.py`) both scope their
  target lookup to `relationship__source=<requesting character_sheet>`, so
  neither route can hand `weave_thread` a foreign row in the first place — a
  foreign id 400s with the same "does not exist" message a bogus id would
  produce, closing the existence/ownership oracle the unscoped lookup used to
  expose (#2033 adversarial review fix).
- `ThreadViewSet` uses `IsThreadOwner` permission plus ownership filtering
  in `get_queryset()`; staff see all.

**Endpoints removed by Spec A.** `/thread-types/`, `/thread-journals/`,
`/thread-resonances/` — the underlying models were deleted. Journaling now
flows through relationships-app writeups for relationship-anchored threads,
and `JournalEntry.related_threads` M2M for all thread kinds.

### Dramatic Moment Tagging (#1139)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/dramatic-moment-types/` | GET | Read-only catalog of authored `DramaticMomentType` rows; unpaginated; authenticated |
| `/dramatic-moment-tags/` | POST | Tag a character's dramatic moment (gated by `IsSceneGMOrOwnerOrStaff`); body: `character_sheet`, `moment_type`, optional `scene`, optional `interaction`; service errors → 400 with `user_message` |
| `/dramatic-moment-tags/` | GET | List tags; filterable by `character_sheet` and `scene`; paginated |

No `DELETE` — tags are immutable provenance records.

### Dramatic Moment Suggestion (#2183)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/dramatic-moment-suggestions/?scene=<id>` | GET | PENDING suggestions for a scene; `IsSceneGMOrOwnerOrStaff`-gated (400 without `?scene=`, 403 if ungated) |
| `/dramatic-moment-suggestions/{id}/confirm/` | POST | Confirm — mints a `DramaticMomentTag` via `ConfirmDramaticMomentSuggestionAction` |
| `/dramatic-moment-suggestions/{id}/dismiss/` | POST | Dismiss — closes the suggestion with no reward via `DismissDramaticMomentSuggestionAction` |

Telnet parity: `moment suggestions` / `moment confirm <id>` / `moment dismiss <id>` (`CmdMoment`).
The list names each subject as the web queue does (`prompt_subject_names`): a mask by the mask
to a co-owner, and by the mask and who wears it to the scene's GM and staff.

### Guided Glimpse Story (#2427)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/character-creation/glimpse-tags/` | GET | Active glimpse tag catalog (`CGGlimpseTagViewSet`, read-only, unpaginated, filterable by `?axis=` and `?path_id=`); each row embeds its `offers`. Serves both the CG guided flow and the post-CG "finish later" surface |
| `/character-auras/{id}/set-glimpse-tags/` | POST | Body `{answers: [{axis, tag_ids[]}]}`; replaces the chosen tags of each named axis, all together or not at all |
| `/character-auras/{id}/set-glimpse-prose/` | POST | Body `{text}`; writes `glimpse_story` |
| `/character-auras/{id}/link-glimpse-distinction/` | POST | Body `{character_distinction_id}`; marks a distinction as born in the Glimpse |
| `/character-auras/{id}/unlink-glimpse-distinction/` | POST | Body `{character_distinction_id}`; clears the Glimpse provenance |

All four `CharacterAuraViewSet` actions return the updated `CharacterAuraSerializer`
payload; validation errors (unknown/inactive tag, cross-character link, wrong-axis
tag, arity violation) surface as HTTP 400 detail.

---

## Frontend Integration

### Types
`frontend/src/character-creation/types.ts`
- `Affinity`, `Resonance`, `Gift`, `GiftListItem`, `AnimaRitualType`

### API Hooks
`frontend/src/character-creation/queries.ts`
```typescript
// Fetch all affinities
const { data: affinities } = useAffinities();

// Fetch all resonances
const { data: resonances } = useResonances();

// Fetch all gifts (list view)
const { data: gifts } = useGifts();

// Fetch anima ritual types
const { data: ritualTypes } = useAnimaRitualTypes();
```

### Components
- `MagicStage.tsx` - Character creation magic selection UI

### How magic looks (#5403)
- `ThreadPerkBuyDialog` has look and sight text fields with a preview of the filled lines.
- `PerksThatShow` (`frontend/src/magic/components/`) lists held perks with a switch per persona.
- `MageScarLookCard` and `BodySpotSelect` (`frontend/src/magic/components/alterations/`) set a
  scar's spot and sight text, on the Mage Scars page and in the resolve form. `SpellbookTab`
  links to that page.

### Guided Glimpse Story (#2427)
- `GlimpseFlow` (`frontend/src/magic/components/glimpse/GlimpseFlow.tsx`) — shared,
  purely presentational guided flow; two mounts:
  - `GlimpseSection` (`frontend/src/character-creation/components/gift/GlimpseSection.tsx`)
    — CG mount inside `GiftStage`
  - `GlimpseEditorDialog` (`frontend/src/magic/components/glimpse/GlimpseEditorDialog.tsx`)
    — "finish later" dialog on the own-character sheet, mounted from `SpellbookTab`

---

## Integration Points

### With Traits System (Future)
Magic intensity calculations will factor in trait values:
```python
# Example pattern (not yet implemented)
from world.traits.services import get_trait_value
willpower = get_trait_value(character, "willpower")
modified_intensity = base_intensity + (willpower * modifier)
```

### With Flows (Future)
Magic effects will execute via the flow engine:
```python
# Example pattern (not yet implemented)
from flows.engine import execute_flow
execute_flow("cast_power", context={
    "caster": character,
    "power": power,
    "target": target,
    "intensity": effective_intensity,
})
```

---

## Notes

- **Aura validation** - CharacterAura enforces percentages sum to 100 via `clean()`
- **Thread uniqueness (Spec A, #5123)** - One live thread per (owner, target_kind, target_*) anchor, enforced via per-kind partial `UniqueConstraint`s; resonance is not part of the key (a thread holds several on its `ThreadResonance` rows). Soft-retired threads (retired_at set) don't block new ones at the uniqueness level but are filtered out of handler caches and API listings.
- **Thread PROTECT FKs** - All typed `target_*` FKs use `on_delete=PROTECT`. Anchors cannot be deleted while threads reference them. This is why `CharacterThreadHandler.passive_vital_bonuses` doesn't need an anchor-in-scope runtime filter.
- **SANCTUM room anchor** - `target_sanctum_details` (FK to `SanctumDetails`) is the leveled room anchor. Cap = `sanctum.feature_instance.level × 10`. Thread is pull-applicable (in-sanctum boost) while the character is in the Sanctum's room. Bare ROOM `target_kind` was removed.
- **Sanctum ops are TELNET+WEB** (#1497) — 7 REGISTRY Actions (`sanctum_install` / `sanctum_homecoming` / `sanctum_purging` / `sanctum_weave` / `sanctum_dissolve` / `sanctum_absorb` / `sanctum_sever`) in `actions/definitions/sanctum.py`. `CmdSanctum` (`commands/sanctum.py`) is the namespaced telnet face; the web `SanctumViewSet` dispatches the same Actions. Dissolution is a soft-delete: `RoomFeatureInstance.dissolved_at` marks dissolved sanctums; `.active()` excludes them; SANCTUM threads are soft-retired on dissolution. One-personal-per-founder enforced in service layer (excluding dissolved rows).
- **Sanctification requires real components (#707 — ADR-0087)** — both Sanctification `Ritual` rows
  (Personal + Covenant) carry seeded `RitualComponentRequirement` rows (a touchstone tied to the
  founding Resonance + three generic reagents; see "Touchstones + reagents" above).
  `sanctum_install` validates/consumes them via `resolve_and_consume_ritual_components` before
  calling `perform_sanctification`. Telnet `sanctum install` runs `SanctumInstallHereAction`, which
  offers everything the caller is carrying; the web `install` endpoint takes
  an explicit `components` list of the caller's own `ItemInstance` pks
  (`SanctifyActionSerializer.components`).
- **Currency has no cap** - `CharacterResonance.balance` grows freely; the strategic tension is over allocation, not over a ceiling.
- **Pull-cost tuning surface** - `ThreadPullCost` rows hold per-tier numbers; the cost *formula shape* lives in `pull_cost_totals` (per thread, #5066). Both the model docstring and service docstring cross-reference this split.
- **SoulTetherConfig tuning** - `SoulTetherConfig` singleton (pk=1) holds all Soul Tether tuning knobs (the Sineating check and sizes, settling the Mire, resistance, rescue budgets/thresholds; there are no Sineating costs). Read via `get_soul_tether_config()`. Staff-tunable via admin.
- **SOUL_TETHER_DISSOLVED** - Emitted by `dissolve_soul_tether` in `flows/constants.py` after bond dissolution.
- **CharacterSheet.get_tether_strain_stage()** - Returns the Sineater's current Tether Strain stage (one shared condition per Sineater). Used by the Sineating plea's offer payload.
- **SharedMemoryModel** - All lookup tables + identity rows use Evennia's identity-map cache
- **Affinity/Resonance are domain models** - First-class models in this app with optional OneToOne links to `ModifierTarget` for modifier integration
- **Techniques are player-created** - Unlike lookup tables, techniques are unique per character
- **CG picks from a staff-authored catalog** - the magic stage links a catalog `Gift` +
  `Technique`s (#2426); it never mints new `Gift`/`Technique` rows at CG time
- **Intensity/Control** - Base stats on techniques. Runtime values modified by resonance, combat, audere, and thread pull effects
- **No healing** - Shielding yes, restoration no. Healing is counter to the escalation-based combat design
- **Technique.target_type** — cardinality field (SELF/SINGLE/AREA/FILTERED_GROUP). The *relationship*
  (who is eligible: SELF/ALLY/ENEMY) is derived at runtime by `derive_target_relationship`, not stored.
- **ConditionCategory.alters_behavior** — behavior-altering categories (compulsion, charm, fear) require
  the target's consent; capability/stat categories resolve immediately including on other PCs.
- **apply_technique_conditions** lives in `world/magic/services/condition_application.py` — shared by
  both combat and standalone cast paths. `AppliedConditionResult` (its return type) lives in
  `world/conditions/types.py`, the neutral condition layer both combat and magic import directly.
- **CombatRoundActionTarget** — new combat join table for AoE/multi-target technique actions (AREA and
  FILTERED_GROUP). SINGLE/SELF actions continue to use `CombatRoundAction.focused_opponent_target`.
- **TechniqueDraft** — in-progress design workbench (one per CharacterSheet). Draft child rows
  (`TechniqueDraftCapabilityGrant`, `TechniqueDraftDamageProfile`, `TechniqueDraftAppliedCondition`)
  share abstract payload bases with the committed `Technique*` rows — no JSON, all queryable columns.
- **AuthorTechniqueAction** (key `"author_technique"`) — the single author seam; telnet
  `CmdTechnique` and the web `POST .../author/` both converge on it. Staff-only via telnet today;
  player self-service is a deferred `needs-design` follow-up.


## Appetites: the anima feeding economy (#2853, ADR-0182)

- **Models** (`models/appetites.py`): `AppetiteUpkeep` (Distinction-keyed periodic drain:
  period DAILY/WEEKLY, amount, floor_percent), `AppetiteUpkeepReceipt` (per-holder-per-period
  idempotency), `FeedingRecord` (the audit row: feeder, victim, mode, lost_control,
  anima_taken, glut_gained, victim_fatigue, was_lethal). `CharacterAnima.glut` — decaying
  overfill (`effective_current` spends glut first; `clean()`'s current ≤ maximum stays).
- **Services**: `services/appetites.py` — `appetite_holder_sheet_ids` (the anima-regen
  skip-set: appetite holders never regen naturally), `appetite_upkeep_tick`, `decay_glut_tick`,
  `hunger_severity`, `reconcile_ravenous`; crons `magic.appetite_daily` / `magic.appetite_weekly`
  (DRAIN phase). `services/feeding.py` — `feed_anima(feeder, victim, amount_mode=SIP|DRINK|GORGE)`
  (sineating inverted; SIP non-fatal by construction; a Ravenous feeder's restraint roll is
  graded by `FeedingRestraintAward.overrun_percent` (#5353): 0 holds her to her choice, 100 is
  a gorge, a share between takes that share of the way from her choice to everything and
  counts as losing control; NPC gorged past empty dies via `vitals.mark_fed_to_death` + a concealed murder-tagged
  deed with scene evidence), consent resolvers for the `feed`/`drain` action keys (registered in
  `world.magic.apps.ready()`; NPC targets auto-resolve, PC targets and a story NPC a staff account holds (#5439) need consent — `drain` category
  under the antagonism root).
- **Actions/commands**: `FeedAction`/`DrainAction` (`actions/definitions/appetites.py`) — the
  NPC-direct path with explicit mode; telnet `feed`/`drain` (`commands/consent.py`) branch on
  target: PC → consent request, NPC → direct with `= sip|drink|gorge`.
- **Glut → sun**: appetite holders subtract `glut × factor` from felt sun exposure through the
  magic-mitigation lane (never clears a bane's shade-only floor). See ADR-0179/0180/0182.
- Regen note: daily regen now floors at 1 point when enabled — integer percent of the standard
  10-point pool used to floor to 0 (regen was silently inert).
