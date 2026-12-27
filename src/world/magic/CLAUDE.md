# Magic App

Reference detail for this folder (models, flows, history) is in `REFERENCE.md` beside this file; the system doc is `docs/systems/magic.md`.

The magic system for Arx II. Power flows from identity and connection.

## Models

### Character State
- `CharacterAura.glimpse_memory` (#5292) - how much of the Glimpse the character remembers (`GlimpseMemory`: remembered, blacked out, no memory). A Glimpse is written in play only through `services.glimpse.write_glimpse`, which refuses a player's write where a story is to settle the Glimpse or an axis has its answer, and gives the card an answer carries; `set_glimpse_tags` and `set_glimpse_prose` are the plain writes under it. See ADR-5292.

### Gifts & Techniques

- **Gift lineage (#2891, ADR-0192)** — `Gift.parent` (self-FK, PROTECT, `related_name="children"`)
  hangs a gift beneath an umbrella gift. **Holding a gift reaches the techniques of that gift and
  of every ancestor, and the GIFT thread on the held gift is the thread for all of them** — one
  `CharacterGift`, one thread, one technique cap, so a subspecies character doesn't pay the Rite
  of Imbuing twice. Model surface: `Gift.lineage` / `lineage_ids` / `inherited_techniques`
  (mirrors `Species.lineage`, cycle-safe seen-set). `Gift.cached_techniques` still means the
  gift's OWN techniques — it is the `Prefetch(to_attr=)` target for the gift API; don't widen it.

- **Content pipeline (#2486):** the catalog (`Gift`/`Technique` + grant tables
  `PathGiftGrant`/`TraditionGiftGrant`/`species.SpeciesGiftGrant` + `GiftUnlock` + `Technique`'s
  payload rows) is lore-repo exportable via `CONTENT_MODELS` with natural keys —
  `GiftUnlock` is keyed `["gift"]` (#2967; one row per gift, DB-enforced). Registering it is what
  makes an authored Minor Gift *learnable*: `charge_and_learn` raises `GiftUnlockMissing` for a
  learner's first technique from a gift they don't own, so a Minor Gift with no `GiftUnlock` is
  reachable only by a Species/Tradition/Path grant. Blank `paths` = in-band for everyone (the
  open-to-all shape). **No seeder may create one.**

- `Restriction` - Limitations that grant power bonuses (Touch Range, etc.), `kind` DESIGN.
  A `kind=PRICE` row is a different thing wearing the same table: a cost a caster attaches
  to their own hold (`CharacterTechnique.price`), offered in creation via
  `creation_point_cost`, whose `power_bonus` is added to every cast as a power-ledger term
  and whose `cast_narration` joins the cast narration (#4099, ADR-4099). A price may
  consume carried items (`PriceComponentRequirement`, the sibling of
  `RitualComponentRequirement`) and inflict `inflicted_condition` on every cast that pays
  it; `price_paid_for_cast` (called once in `use_technique`) is the only decision, and a
  caster lacking a component casts without the price (no bonus, clause, condition or
  consumption). `TechniqueSerializer
  .restriction_ids` and the builder's `Restriction.objects.filter(...)` call sites scope to
  `kind=DESIGN`; `CharacterTechnique.clean()` enforces a price can only be `kind=PRICE`.

- `TechniqueMoraleEffect` / `TechniqueDraftMoraleEffect` - one-to-one morale payload row (#4619). Enemy-only: it makes the technique hostile and enemy-aimed, and combat skips allies and charmed enemies. Writers call `invalidate_technique_payload_caches`.

### Technique authoring (budget builder)

`validate_design_for_character(design, policy, character)` in `services/technique_builder.py` is
the shared player-facing gift-ownership gate — the single source of truth for the gate. Call it
after `draft_to_design` when finalising from telnet or web. Raises
`GiftNotOwned` if the character doesn't own the design's gift.

**Action seam** — `AuthorTechniqueAction` (`actions/definitions/technique_authoring.py`,
key `"author_technique"`, category `"magic"`) is the single commit seam that both the web view
and the telnet workbench converge on. It calls `draft_to_design` → `validate_design_for_character`
→ the appropriate context wrapper, catching budget/permission/gift/draft exceptions and returning
a failure `ActionResult` whose `message` the web view maps to HTTP 400/403.

### Anima Recovery

**A character has no anima ritual until she defines one after creation (#5394, ADR-5394).**
Character creation and staff Grant magic make no ritual. The magic writer's `_anima` step
(`world.character_creation.magic_writer`) makes the `CharacterAnima` row and the fatigue pool
and recomputes maximum anima, and nothing else. A player creates her first ritual from her
sheet's Magic tab (#5210) or from the NPC who teaches it (#5603), free and once, through `define_anima_ritual` (`services/anima.py`),
the one writer of a first ritual from a player's picks: it locks the sheet, refuses a second
ritual, checks the stat, skill and resonance picks and calls `provision_player_anima_ritual`,
which creates the `Ritual` row (SCENE_ACTION), its `RitualCheckConfig` sidecar (stat, skill,
primal_resonance, outward_resonance, check_type) and the `CharacterRitualKnowledge` row. The
web form goes through `create_first_ritual` (`world/npc_services/anima_ritual_teaching.py`), which
decides whether an NPC teaches her and rolls when one does.
Rules for code in this area:

- Never assume a character has an anima ritual. `get_character_anima_ritual` returns None for
  a new character, and every door refuses or shows nothing until she creates one
  (`check_partner_ritual` refuses, the free setup answers 404, the persona menu hides the item,
  the sheet's `anima_ritual` is null and her own sheet offers "Create anima ritual").
- The ritual's stat and skill (the **Anima Check**) are the ritual's own roll. No magic check
  reads them. Do not route a technique's roll through `RitualCheckConfig`.
- Her anima pool exists without a ritual, so `deduct_anima` works. Daily regen
  (`AnimaConfig.daily_regen_percent`; feeding, for a character with an appetite) is her only
  anima recovery until she has a ritual, and her waiting resonance trickles (`TrickleAccrual`)
  are not harvested.

- **The ritual is the character's.** `get_character_anima_ritual` and `anima_ritual_open_in_scene`
  read `character_scene_action_rituals(character_id)`: the SCENE_ACTION ritual her roster entry has a
  `CharacterRitualKnowledge` row for (`provision_player_anima_ritual` writes it beside the ritual), never one her player's
  account authored, so two characters one player plays each have their own, and a character nobody
  is logged in as still has hers (#5280). The telnet name lookup, the sheet's magic section and the
  edit permission (`IsRitualAuthorOrStaff`: a player acting as the character who knows it, `known_ritual_ids_for_persona`; the Rituals list
  shows the selected character's anima ritual only) read the same row. `author_account` only records who created it (the content export skips such rows).

**Anima/severity budget per outcome tier (#1207):** `anima._budget_percent_for_outcome` reads
`AnimaRitualBudgetAward` (`world/magic/models/soulfray.py`) — a per-`CheckOutcome`-tier
authored row whose `budget` is a percent of the character's maximum anima — instead of the old `SoulfrayConfig.ritual_budget_critical_success/_success/
_partial/_failure` fields. Every success tier (Partial Success and above) must have a row; a
missing one raises rather than silently granting 0 percent. A failed roll recovers nothing (#5280), so
the Failure and Critical Failure rows are never read.

### Standalone Casting and the magic check (#1306, #5394)

**Say "magic check", not "cast", in new text (owner ruling 2026-12-02: "'Casts' is really a bad
term now and dated").** The roll a character makes when she uses a technique is the magic
check. Code names written before the ruling keep their spelling (`resolve_cast_check`,
`CastCheck`, `cast_check_type`); new names use `magic_check`. Do not mass-rename.

  **Term order and how to read it.** `extra_traits` is the technique skill term first, when
  one resolves, then the Path's stats by name. Find the skill by its trait type (the
  SKILL-type term), never as `extra_traits[0]`: with no skill the first term is
  a stat. Read the stat of the roll with `act_stat(check_type, extra_traits)`, never off the
  check type alone, which holds no stat.
  **A caller that awards or prices something from a magic check passes the terms on.** A
  check type does not keep a term, so the bonus resonance check (#5308) borrows the Path's
  stat only when the terms travel with the act: `KindlingAct.extra_traits` (through
  `award_scene_act(..., extra_traits=)`, `award_rolled`, `award_for_technique_cast(...,
  cast_check)` and `_award_clash_contribution(..., cast_check)`),
  `PullActionContext.extra_traits` (set by `cast_pull_context` and `pull_action_context`;
  building the context reads no stat, the worth check calls `act_stat` when it rolls), and
  `RecordedAct.stat`, which
  `_record_act` stores for the mark that comes later (`marking.recorded_act_stat`).

- **The per-character check type is the anima ritual's only** —
  `ensure_character_magic_check_type(character_sheet, *, stat, skill)` (`seeds_checks.py`)
  synthesizes a `CheckType` named after the character (pattern
  `character_magic_check_type_name(character_sheet)`) that weights the stat and skill of her
  anima ritual, and `provision_player_anima_ritual` points the ritual's
  `RitualCheckConfig.check_type` at it. Until #5394 every technique rolled it too (ADR-0096,
  superseded); `get_character_cast_check` is deleted. Use
  `get_character_anima_ritual(character)` to retrieve the anima ritual row.
- **Editing the anima check (#5222)** — `change_anima_check(config, *, stat=None, skill=None)`
  (`services/anima.py`) is the only way to change a ritual's statistic or skill. The
  ritual rolls the per-character check type, not the config's `stat`/`skill` columns, so the
  service sets the columns and then rebuilds that check type through
  `ensure_character_magic_check_type` and deletes its old STAT and SKILL `CheckTypeTrait` rows
  (exactly one of each remains, the Arcana aspect and any other check type untouched). A config
  whose check type has no `owner_sheet` (a staff-made ritual) gets its columns updated and
  nothing else. It raises `AnimaCheckChangeError(user_message, field=)` for a Magic skill
  (`magic_category_skills()`, as creation) or a non-STAT trait; `RitualPatchSerializer` turns it
  into a 400 under `check_config`. `RitualCheckConfigPatchSerializer` takes no `check_type_id`:
  staff change check types in admin. Never write `config.stat`/`config.skill` directly for a
  character's ritual.

- **Consequence-pool catalog (#1320)** — a technique's author (web builder or telnet
  `technique set consequence_pool=<id>`; CG finalization does NOT expose this pick,
  #2426) may pick a "flavor" from a curated catalog instead of the shared graded
  pool. The catalog
  is `ConsequencePool.objects.filter(parent=<base pool>)` — single-depth children
  of the base pool seeded by `seeds_cast.ensure_technique_catalog_content()`. Each
  catalog entry has its own `ActionTemplate` (same `check_type`/`pipeline`/
  `target_type` as the shared template — only `consequence_pool` differs) so
  the flavor pick cannot affect the rolled check: **every** cast path (standalone,
  combat, clash, battle technique resolution in `world/battles/resolution.py`)
  resolves the check via `resolve_cast_check` (the shared "Magic Check" for a caster
  with a Path, template fallback for one with none — ADR-5394). The combat
  availability descriptor (`actions/player_interface.py`) reads the caster's Path once
  and calls `cast_check_type(path, technique)`, the same rule
  `resolve_cast_check` uses, so the action-picker UI shows the same check
  the resolver rolls — and none of them read
  `technique.action_template.check_type` directly anymore. Resolution:
  `technique_builder.resolve_cast_action_template()`.

### Substances and Primum (#5018, #5125, ADR-5018, ADR-5125)

Full reference: `docs/systems/magic.md` "Substances and Primum". `Substance` is one shared list
(`models/substance.py`); a major gift points at one (`Gift.substance`, null on a minor gift,
`primum.gift_substance` walks the lineage), and places (`PlacePrimum`), creature kinds
(`CreaturePrimum`), conjurings (`PrimumConjuring`), sightings (`PrimumSighting`, which also
holds a sighted resonance, #3771) and items (`ItemSubstance`, in `world/items/`) all name it. Rules for code in this area:

- **Compare rows, never names.** A rule reads a substance row and its `SubstanceRelation` rows
  (`relation_kinds_for`), never a gift or a substance by name, and relations never chain.
- **Reads are `primum.py`, writes are not.** `cast_points` returns one `SourcePoints` per source,
  `points_to_power` runs the staff curve, `plan_substance_conjuring` is the one pure plan the card,
  the charge and the ledger read. Missing tuning (no steps, no curve, no harvest check) adds no
  line or answers in one plain sentence; it never raises out of a cast.
- **Creatures never feed a cast.** `cast_points` reads the place and her equipped items only; a
  creature's Primum (`creature_substance_amounts`) counts for sensing and harvesting alone.
- **Never name Primum the caster has not perceived.** A source of another substance that is not
  in `perceived_substance_ids` reads "Something here works against your <own>" or "Something
  here strengthens your <own>" on the card and the ledger (`SourcePoints.hidden`).
- **Anima is never a refusal.** A conjuring past her anima goes through `deduct_anima` and the
  soulfray path; no resonance is read or written.
- **A technique's substance property is derived on read** through
  `effect_property_ids_by_technique`; never store it or offer a tick.

### Magical skills (#4450, ADR-4450)

Every magical roll adds skills staff chose in admin; no skill is named in code. Full reference:
`docs/systems/magic.md` "Magical skills".

- **Adding a magical roll:** add a `MagicActivity` member and pass
  `extra_traits=activity_skill_terms(MagicActivity.X)` at the roll. Import it inside the
  function when the caller is `world.conditions` or `world.species` (they sit below magic). A
  member with no `MagicActivitySkill` row adds nothing, and the Required content dashboard lists
  it until staff map one.
- **A new path that rolls a technique** calls `resolve_cast_check(character, technique)` and
  passes both the `check_type` and `extra_traits` to the roll, and the `CastCheck` to its thread
  pull context. If it awards a kindled deed, it passes `extra_traits` to the award too, so the
  bonus resonance check borrows the Path's stat (#5394).
- **Lessons (#4456):** a weaving lesson's and a Gift unlock's skills are mapped like any
  activity (`THREAD_WEAVING`, `GIFT_LEARNING`). A lesson's roll sets bonus development points
  after the unlock and never changes an XP price. A mapped skill the check type also weights counts
  once, at the larger weight (`_roll_terms` in `services/lesson_bonus.py`).
- **Path stats (#5394):** `Path.stats` are set by staff in the Path admin, one per stage
  number, never by a migration or a seeder. The Required content row `path-stat-counts` lists
  an active Path whose count differs from its stage number.

### Dispel / Cleanse (#1585)

**Targeting/hostility** (`services/hostility.py` + `services/targeting.py`): stripping an ENEMY's
buff is hostile; cleansing an ALLY's debuff resolves ALLY; a self-cleanse resolves SELF. Dispel
is **not** consent-gated — removing a behavior-altering condition (dispelling a charm) is
beneficial, so a removal is never held; only an applied behavior-altering condition waits for its
bearer (`world/conditions/consent.py`, ADR-5347-C).

### Starter Gift Catalog (CG Technique Picks, #2426; content pipeline #2474)

**The catalog is content, not seed data (#2474).** `Resonance`, `Gift`, `Technique`
(natural key `(gift, name)`, `unique_technique_gift_name`), `PathGiftGrant`, and
`TraditionGiftGrant` all carry natural keys and ride the ordinary content pipeline —
`CONTENT_MODELS` (`core_management/content_export.py`) → arx2-lore fixtures →
`core_management.content_fixtures.load_world_content()`, called from
`world.seeds.database.seed_dev_database()` before any `CLUSTER_SEEDERS` entry runs.

### Thread perks' cast payload (#4458, was the signature bonus #1582, ADR-0072)

A TECHNIQUE-kind Thread can hold thread perks (`ThreadPerkHolding` rows of a staff-authored
`ThreadPerk`, `models/perks.py`). A perk is not a `TechniqueVariant`, does NOT inherit
`AbstractSpecializedVariant`, and does NOT participate in `execute_crossing_ceremonies`.
Invariant: this boundary must be preserved. The signature bonus, its two payload tables, the
the thread's signature column, the crossing options and the pending crossing offers were
removed in #4458; their data was empty in production. A perk's `min_thread_level` is the only
gate on which perks open at which thread depth.

- **Resolved (ADR-0248, #3449):** no capability-grant cast seam will be built. Cast-time
  capability boosts are authored as applied conditions (`ConditionCapabilityEffect`,
  outcome-scaled).

### Thread System (Resonance Pivot Spec A)

  **Relationship pull content (#2021):**
  `ensure_relationship_pull_content()` seeds survivability-skewed rows for
  `RELATIONSHIP_TRACK` — one 4-tier chain per **authored** resonance. `ThreadPullEffect`
  is seeder-owned tuning data, not `CONTENT_MODELS` content, so covering the whole
  catalog is free. Until #2967 it covered four names the seeder invented itself
  (Light/Sanctity/Radiance/Dissolution) and which no player could hold, so a
  relationship thread woven at a real resonance had no pull effects at all; those
  invented rows are also how the lore corpus ended up with resonances masquerading as
  authored content (#2890). **No seeder may create a `Resonance`** — the canonical set
  is 24 resonances in 12 opposed pairs, authored in the content repo, and seeders
  resolve what they need by affinity via `world/magic/seeds_resonance.py`. Tier 0: VITAL_BONUS(DAMAGE_TAKEN_REDUCTION). Tier 1:
  VITAL_BONUS(DEATH_SAVE). Tier 2: RESISTANCE (all damage types). Tier 3:
  VITAL_BONUS(KNOCKOUT_RESIST).

- **Thread caps (#4585).** `compute_level_cap(sheet)` = character level ×
  `PATH_LEVEL_CAP_MULTIPLIER` (10; never 0, since `get_character_path_level` returns at
  least 1). `compute_effective_cap` = min(level cap, anchor cap) is the ONLY place the
  level cap applies; anchor caps hold only what the anchor imposes (ORGANIZATION = the
  org grant cap, GIFT = the level cap, FACET = `lifetime // ANCHOR_CAP_FACET_DIVISOR`).
  No cap reads Path stage. Blocked reason `LEVEL_CAP`; serializer field `level_cap`.
- **One scale (#5091, ADR-5091; was the #4585 shown level).** A thread shows its stored
  level, like stats and skills (a thread at 30 reads 30). Every authored thread threshold
  (crossings, `unlock_thread_level` on variants/sub-roles/`CovenantRoleGiftGrant`/
  `VowAddedEffect`, `min_crossing_level`, `ThreadPullEffect.min_thread_level`,
  `CREATION_PERSONALIZATION_MAX_LEVEL` = 10) is a stored level compared directly against
  `thread.level`. Formulas tuned "per 10 thread levels" (soul tether caps, the Hollow's
  size, facet effect bonuses, vow added-effect and maneuver-effect scaling, derived amounts,
  the outfit trickle, the vow size step, substance power) count `thread_rung(level)`
  (`level // THREAD_RUNG_SIZE`, `services/threads.py`), an internal step never shown.

  A SERVICE ritual's path is picked in the Ritual admin from the registry
  `service_rituals.SERVICE_RITUAL_FUNCTIONS` (`RitualAdminForm`; unlisted paths refused).
  Add a new SERVICE function there in the PR that adds it.

- `ThreadResonance` (#5123, ADR-5123-A) - One resonance's `amount` inside a Thread: the
  CUMULATIVE total of that resonance ever imbued, never lowered by a level-up spending
  `developed_points` (so it does NOT sum to `developed_points`). Unique `(thread, resonance)`;
  Meta ordering `(thread, -amount, id)`, so the first row is the leading resonance and a tie
  goes to the row created first. Written only by services in `services/thread_rows.py`
  (`add_to_resonance_row` for imbuing, `write_resonance_rows` for weaving and creation at 0,
  `refresh_leading_resonance` after every write); the retune rite and the Fall and Redemption
  move or scale amounts, and a row that empties is deleted unless it is the only one. Every
  writer calls `character.threads.invalidate()` (the handler caches rows: `resonances_of`,
  `amount_of`). Read-only inline in admin. A row at 0 means the resonance is known but never
  imbued: it pays a pull and gives no perks.

**Pull perks by payer (#5123, ADR-5123-A).** `get_pull_effects_for_thread(thread, payer, ...)`
(`services/pull_effects.py`) filters `ThreadPullEffect` on the PAYER, not on `thread.resonance`;
`resolve_pull_effects(..., payers=)` and `thread_power_term` pass it. The thread level the payer's
perks read is `thread_rows.payer_level_read(thread, payer)`: the leading resonance reads
`thread.level`; another resonance with a nonzero row reads `max(0, level -
DriftConfig.second_resonance_level_step)`, falling back to the leader's level when the lower
level's `thread_level_multiplier` would beat the leader's (the curve is not monotonic below
10); another resonance with no row, or a row at 0, gets `None` and no perks (the leading resonance
always reads the thread's level, even at 0), but still pays an ordinary
pull (the cost and the pull's plain benefit).

### Specialization Engine (ADR-0055 — #1578)

**Invariant: every entry is produced by calling `resolve_specialized_variant`** once per
candidate resonance — never by re-implementing `matching_variant`'s predicate. The
`is_default` marker must come from the `preferred_resonance=None` call, since that is the
path carrying the alt-self resonance override.
**Trap this closed:** `_ResolvedTechnique` exposed `damage_profiles` etc. while every
payload reader reads `cached_damage_profiles`, so `__getattr__` forwarded those to the
parent and a variant summarised as the base form under the variant's name. All four
`cached_*` names are now declared on it; `cached_removed_conditions` is parent-only
because no `TechniqueVariantRemovedCondition` model exists.

**Resolver — `resolve_specialized_variant(*, entity, character)`**
(`world/magic/specialization/services.py`): the single specialization resolver.
`Technique` → `_ResolvedTechnique` value object (wraps parent + matching variant,
exposing `name`/`intensity`/`control` with deltas; raw parent `Technique` when no variant
matches). `CovenantRole` → the matching sub-role variant. Both paths read the active
thread through the cached `character.threads` handler (the same cached queryset the
passive bonuses read), never a fresh `Thread.objects.filter()`; a character with no
`CharacterSheet` degrades gracefully (returns the parent entity / the Gift's `resonances` list). The
GIFT-thread write-paths (`provision_latent_gift_thread`, `_weave_gift_thread`) call
`character.threads.invalidate()` after mutation, mirroring the covenant-role
invalidation contract.

- `TargetKind.GIFT` + `Thread.target_gift` FK (PROTECT) — a thread anchored to a Gift. One
  active GIFT thread per `(owner, gift)`, holding every resonance the character put into the
  Gift on its `ThreadResonance` rows (#5123); a second resonance is a row on that thread, never
  a second thread (`provision_additional_gift_thread` is gone).

- `Gift.resonances` limits nothing (owner ruling 2026-11-14, #5123): a Gift is the substance
  and resonance is how the character feels using it, so any resonance she holds can feed any
  Gift's thread. The list is only the default `_resolve_grant_resonance` reaches for when a
  grant names no resonance (and what a sheetless character's gift manifests as). It is not the
  cast-time value (ADR-0052). Weaving, imbuing (`imbue_ready_threads`, the retune rite's
  options, `ImbuePanel`) and creation read no list; the thread payload has no
  `allowed_resonance_ids`.

- **Which Traditions teach which skills (#5326, ADR-5326).** No Magic-category skill is learned by
  self-study. `Tradition.taught_skills` (M2M `Skill`, `limit_choices_to` the Celestial and Abyssal affinities'
  skills) says which of Heroism and Villainy a Tradition's teachers teach; Reflection (the Primal affinity's
  skill, found by `AFFINITY_PRIMAL`) is taught by every Tradition with no tick; a fighting style's skill by every
  Tradition when the style is ticked `taught_by_all`, else by the Traditions in `CombatStyle.taught_by`
  (`styles_taught_by(tradition_id)` lists a Tradition's styles); every other Magic skill by every Tradition. It is not
  `favored_affinities`, which is a fit bonus and never decides who may teach. One rule module answers
  for creation, weekly training and courses: `services/tradition_teaching.py` (`tradition_teaches`,
  `is_tradition_governed`, `is_outsider`, `build_teaching_context` -> `TeachingContext`, `training_verdict` ->
  `TrainingVerdict.refusal`; value types in `types/tradition_teaching.py`). Build a `TeachingContext` once per
  call chain and pass it down, never store it; it must hold every student and mentor sheet asked about,
  their players and the student's lever when each is asked (`KeyError` otherwise, never "no Tradition" or
  "no lever"); `build_outsider_context` is the one for callers that never ask `training_verdict`. A skill that
  is both an affinity's and a style's follows the affinity's list. `tradition_teaches` and `is_tradition_governed`
  read the same context, so the one-question and batch answers cannot differ. Her own character is never her
  mentor, nor another character her player plays; a mentor who agreed and no longer qualifies gets one weekly line that names only the
  persona she typed (`MENTOR_CANNOT_TEACH`), whatever the reason. A mentor must agree (#5326, ruled 2026-11-28):
  naming a mentor only asks her (`training_asking_refusal` reads nothing about her), a mentor who has not agreed
  counts as no mentor in `training_verdict(..., mentor_agreed=)`, and she reads which of her own facts fails when she
  accepts (`mentor_acceptance_refusal`, `world/skills/mentoring.py`). The Tradition's state (self-taught, teachers gone, living) is
  never read. A student whose own Tradition does not teach a governed skill is an outsider: her Academy
  course sessions add `TraditionTeachingConfig.other_tradition_course_difficulty` (default 0), weekly mentoring
  carries no penalty. The exception is the `self_teaching` lever (`world.mechanics.levers.self_teaching_granted`),
  a staff-authored distinction effect. Do not read the rule anywhere else; call the module. See
  `docs/systems/magic.md`, "Which Traditions teach which skills"; Required content rows
  `affinity-skills-taught`, `governed-skills-taught` and `courses-taught-by-their-tradition`.

### Resonance Gain Surfaces (Resonance Pivot Spec C)

- **Room resonance data lives in the locations cascade.** What used to be tagged via
  the former `RoomAuraProfile` / `RoomResonance` models is now stored as
  `LocationValueModifier` rows with `key_type=RESONANCE`. See `world/locations/CLAUDE.md`
  and the `tag_room_resonance` / `get_residence_resonances` services in `services/gain.py`.

### Affinity skills and bonus checks (#5308, ADR-5308)

- **One skill per affinity, named in no code.** `Affinity.skill` (one-to-one to a Magic skill) is the only way
  code reaches Villainy, Heroism or Reflection (ADR-4450). The Primal skill Reflection is not the Reflection
  pose or creation step. `Affinity.clean`, `MAGIC_PICKER_SKILL_CHOICES` and `RitualCheckConfig.clean` keep an
  affinity's skill off every other magical roll, so one roll never adds a skill twice.
- **Every earned gain rolls once per affinity.** `grant_resonance` rolls `roll_gain_bonus`
  (`services/resonance_checks.py`) for a source in `GAIN_BONUS_ROLLED_SOURCES`; a source in
  `GAIN_BONUS_CALLER_ROLLED_SOURCES` (`KINDLED_DEED`, `ANIMA_RITUAL`, `TRICKLE_HARVEST`) must be given a
  `gain_bonus=` its caller rolled once per affinity; a source in `GAIN_BONUS_EXEMPT_SOURCES` refuses one. A
  new `GainSource` goes in exactly one set (`test_deed_classification.py`). Pass `act_stat=act_stat(check_type, extra_traits)`
  when the act rolled; otherwise the stat comes from `ResonanceGainSourceStat`. Pass the roll's terms: a magic
  check carries its Path's stats as terms and none on its check type (#5394), so `act_stat(check_type)` alone
  finds no stat for it. A recorded act stores the stat (`RecordedAct.stat`) and a mark reads it with
  `recorded_act_stat(act)`. Never roll a second time to
  grow something an earlier roll already grew: a stored ritual amount and a harvest take the
  result already rolled. A mark (`MARKED_ACT`) is in `GAIN_BONUS_ROLLED_SOURCES`: `grant_resonance` rolls it
  once, with the stat of the act it points at.

- **Trickles wait.** The residence and worn-piece ticks write `TrickleAccrual`, never a grant; a ritual's
  `harvest_trickles` is the only writer of `TRICKLE_HARVEST` and of `harvested_at`. Do not add a counter:
  `waiting_trickles(sheet)` sums the rows. Any reader of "what a worn piece fed her" reads accrual rows plus
  legacy `OUTFIT_TRICKLE` grants.

- **A pose can reach.** `pending_reach_from` before the pose posts, `record_pending_reach` after
  (`services/reach.py`); an unheld resonance is a valid reach, and it pays only when another player
  endorses the pose. Since #5327 only an authored choice pays at once, for every resonance, held or not,
  and a Primal resonance she lacks is never paid: a Celestial or Abyssal one she has no row for is paid
  only when she chose the deed (`kindled_resonances(include_named_unheld=True)`, set by
  `award_kindled_deeds` and the mission preview; the panel and casts never set it). "Chose" means a row on
  `CHOSEN_DEED_SITUATIONS`, today a mission option's theme. Every other row only suggests, a state she
  caused in her target included. The owner ruled on 2026-11-27 that gaining a resonance needs intent, and
  the game cannot read intent from a state. Do not add a situation to `CHOSEN_DEED_SITUATIONS` unless the
  act is itself a declared choice of the deed.

### Soul Tether (Resonance Pivot Spec B; Sineating and the Mire, #5177)

- **The Mire** (`services/mire.py`; `MireHolding`). The Mire is corruption on the Sineater's own
  `CharacterResonance.corruption_current`; `MireHolding.amount` records how much came from which Sinner,
  and **the holdings in a resonance never exceed that corruption**. `take_on_corruption` (the Sinner sheds
  through `reduce_corruption`, source `SINEATING`, no cleansing payout; the Sineater takes on through
  `accrue_corruption`, source `SINEATING_CARRIED`, after resistance) and `release_mire` (lowers the
  corruption and one holding through `reduce_corruption`, source `MIRE_SETTLED`) are the only writers of
  `amount`; every other reduction (`reduce_corruption` with `shrink_holdings=True`: decay, rescue, staff)
  takes unheld corruption first and then shrinks holdings in proportion. `corruption_that_can_move` and
  `corruption_ceiling` work out what fits under the stage cap, working backward through resistance.
  `add_to_largest_holding` carries what a Sineater adds by giving in to a Compulsion. `mire_carried_by`
  and `mire_for_sinner` read what is carried, with each resonance's stage and display name; the web shows
  it to the Sineater only (`SoulTetherDetailSerializer.mire`).

`seed_relationship_track_thread_unlock()` (`world/seeds/game_content/magic.py`) resolves the
paired RELATIONSHIP_TRACK `ThreadWeavingUnlock` + its "Sworn" `RelationshipType` (#3957) that
`accept_soul_tether`'s `_validate_unlock` gates on — `ThreadWeavingUnlock.unlock_type` is a
required FK, so both rows are needed to make Soul Tether formation reachable. The gate itself
is coarse: any RELATIONSHIP_TRACK-kind unlock the Sinner holds satisfies it, since
`ThreadWeavingUnlock` has no CAPSTONE-kind row to match against (the Sinner's specific
`unlock_type` need not match anything on the tie). Both rows are
content-repo-owned (#2698/#2973): resolved via `authored_or_sample`, never lazy-created
against a real deploy; `accept_soul_tether` raises `NoSoulTetherUnlockError` cleanly when
either is absent.

- There is no formation route of its own (#5479). A tether forms only through the two-person ritual
  session: `POST rituals/sessions/`, the partner's `.../<id>/accept/`, then `.../<id>/fire/`
  (`accept_soul_tether_via_session`; telnet `tether burden|bear` drafts the same session). A refused
  formation answers `fire` with 400 and the `SoulTetherError` sentence. A session with a row under a
  face other than the primary one is always refused (`SoulTetherFormationError`), worn or not.

### Dramatic Moment Tagging (#545 / #1139)

#### GM Prompt Queue: narration of mechanical events (#4101; was Dramatic Moment Suggestion, #2183)

A qualifying **Technique Entrance** (see "Technique Entrance" below) does not auto-tag a
Dramatic Moment; it surfaces a PENDING `GMPrompt` of kind `dramatic_moment` a GM later
confirms or dismisses. Recognition stays a human-adjudicated nudge, never a mechanical
auto-grant (ADR-0113). This kind has no `addressed_to` (it keeps the original scene
GM/owner/staff gate), no narration and no `route_narratable_event` call; since #4101 a new
suggestion is pushed live (`notify_gm_prompt`, on commit) to each scene GM who has not muted
the group, with the same `gm_prompt` frame a narration prompt gets.

### Technique Entrance (#2183, ADR-0113)

A "make an entrance" whose check IS a technique cast — one roll, not two (ADR-0113): the
technique's own success level substitutes for the entrance's social check entirely and
drives every downstream consequence (flourish, disposition, the Dramatic Moment Suggestion
above). See `docs/systems/magic.md`'s "Technique Entrance" section for the full deferral
matrix table; the summary:

- **Dispatch:** telnet `entry <technique>[=<target>]` (`CmdEnter`,
  `commands/social/entrance_flourish.py`) and the web `EntranceTechniqueAttachment`
  popover both reach `EntranceAction._execute_technique_entrance`
  (`actions/definitions/social.py`) via `action.run()`. The web REST caller
  (`SceneActionRequestViewSet._create_technique_entrance`,
  `world/scenes/action_views.py`, #2183 Task 8 fold-in) dispatches the identical seam —
  **not** the generic technique-as-`ActionEnhancement` consent path
  `SceneActionRequestViewSet.create()` otherwise uses (that path has no
  `ActionEnhancement` row for `"entrance"` and always 400ed before this fix).
- **Deferral matrix** (why a success level isn't always known immediately): resolved
  inline → full hooks now; hostile → seeds/feeds combat, flourish only, suggestion
  deferred to combat round resolution (`from_entrance` marker, see
  `docs/systems/combat.md`, "How a fight starts"); PENDING consent/risk-gated →
  `SceneActionRequest.originated_as_entrance` defers all hooks to
  `resolve_accepted_cast`; soulfray gate unconfirmed → a `PendingCast` carrying an
  `"entrance"` marker re-dispatches through the `"entrance"` REGISTRY action (not
  `"cast_technique"`) on `accept soulfray` (`world/magic/offer_handlers.py`
  `SoulfrayPendingHandler`).
- **Shared hook helper:** `run_entrance_success_hooks(actor, scene, *, success_level,
  target_persona_id, technique, interaction=None)` (`actions/definitions/social.py`) —
  one signature, three call sites (declaration-time inline/hostile branches,
  accept-time deferred hooks, combat round-resolution hook), no drift.

### Audere & Audere Majora (#873, #543)

**Found by designation (#4739):** Audere and Audere Majora are the templates
`AudereThreshold.audere_condition` / `audere_majora_condition` name, read through
`audere_condition_id()` / `audere_majora_condition_id()` (or the threshold's FK when a
template is applied or removed). Nothing finds them by name; unset means no offer is made,
nothing is applied, and the Required content dashboard lists it. The web client reads
`ParticipantSerializer.audere_state` (`audere` | `audere_majora` | null), never a condition
name.

Staff set them on the Affinity admin page: Celestial's range
is small (a Celestial-led character unsettles early by her own Abyssal acts), Primal and Abyssal keep the
general value. Never call the range "room" or "headroom" (the glossary's term is "range before Unsettled").

Unset designations skip the check and show on the Required content
dashboard, which also flags a conflict condition with `break_free_mode` NONE or no
`ConditionCheckModifier`. The penalty is the conflict condition's authored
`ConditionCheckModifier`; never set `alters_behavior` for it (use `ConditionCategory.self_shakeable`).

Stirring it up is an authored social action applying the condition at a severity (the higher wins), not code.

`models/renown_config.py` — `RenownAwardConfig`: **abstract base** (SharedMemoryModel)
shared by `DramaticMomentType` and `AudereMajoraThreshold`. Carries four authored
knobs consumed by `fire_renown_award`: `magnitude`, `risk`, `reach` (nullable
override), and `archetypes` (M2M to `PhilosophicalArchetype`). Provides
`as_renown_award_kwargs() -> dict`. When `risk == NONE`, `fire_renown_award` creates
no `LegendEntry` — the invariant that gates deed creation.

- `AudereMajoraThreshold` — one authored row per boundary level (5/10/15/20).
  Inherits `RenownAwardConfig` (magnitude/risk/reach/archetypes). Additional fields:
  gate thresholds (`minimum_intensity_tier`, `minimum_warp_stage`,
  `requires_active_audere`) + ceremony content + `deed_title` (public, non-spoiler
  CharField; blank → generic composed title). **`vision_text`/`manifestation_text`
  are spoiler-private: authored in the DB only; factories/tests use placeholders;
  never commit real ceremony wording.** `deed_title` is the only ceremony-adjacent
  field that may appear in code and tests.

**Ultimates (#4098):** `models/ultimates.py` - `KnownUltimate` (`character` CASCADE,
`technique` PROTECT, nullable `crossing` SET_NULL, `readied` bool; constraints: one
row per `(character, technique)`, at most one `readied=True` per character). An
ultimate is a `Technique` with `is_ultimate=True`, never a `CharacterTechnique` -
every ordinary cast surface reads `CharacterTechnique` and so excludes ultimates by
construction. Attaches via `PathGiftGrant.ultimate_techniques` (owned, major gifts
only), `WorshippedBeing.ultimate_techniques` / `CompanionArchetype.ultimate_techniques`
(bond, active-bond-only), `AlternateSelf.ultimate_techniques` (#4731, bond:
`UltimateSource.ALTERNATE_SELF` via `_alternate_self_pools`; choosing its card assumes the
self), and `Gift.ultimate_techniques` (#4118: MINOR gifts only,
`UltimateSource.GIFT` via `_gift_pools`; membership rules in `GiftAdminForm`, while
`Gift.clean()` only rejects flipping a gift with ultimates to MAJOR).

- **Reveal:** `services/ultimates.py`'s `ultimate_reveal_for(sheet)`
  derives the reveal fresh on every read, never an offer table - owned pools
  (current Path x major Gift for plain Audere, new Path x major Gift for Audere
  Majora), owned-known pools (any Path, still MAJOR), bond pools (active bond only),
  filtered through #4097's `exclude_unmet_technique_requirements`. Grouped by
  category (`Technique.archetype_alignment`, labels from
  `AudereThreshold.label_for_category`). A KNOWN card carries name + description; a
  CATEGORY (undiscovered) card carries the authored label only, never the
  technique's identity; an UPGRADE card carries `upgrade_of_name`.

## Fall / Redemption: Asymmetric Resonance Conversion (#1583)

  Conversions turn toward
  the main-affinity resonance the offering is tied to, else (`fallback_conversion_target`, which the
  preview's effect line also reads) the one with the largest open cap when the rite disowns the unsettling
  resonance, else the largest main-affinity resonance held,
  through `convert_resonance_amount` as `DRIFT_CORRECTION`; nothing after the roll raises (an effect
  that cannot happen is a line saying so). The check type is NOT a `RitualCheckConfig` sidecar.
  Never match the rite, check or affinities by name. `rite_is_ready(config=None)` (one query,
  through `outcome_tiers_without_a_share()`, which the Required content probe reads too) is the one
  readiness test. `SettlingRiteResult.lines` are the performer's alone.

## Kindled resonances (#5124, ADR-5124)

  `Resonance.feeling` (Property FK) is what the feeling situations match; `missions.MissionTheme`
  is what `MISSION_THEME` matches. Never match a feeling or theme by name.
- **Code compares `KindledStrengthTier.rank`, never a name.** Faint, Strong and Blazing are seed and
  test data that staff can rename; players read the name and never a number.

## Places that test casts (#3771, ADR-3771-B)

Full reference: `docs/systems/magic.md` "Abyssal places and room charge".

- **One writer.** `services/place_conditions.py` is the only writer of a character's stage against a
  place. Other apps call `move_one_level`, `worsen`, `resist`, `place_tests` or
  `reconcile_where_they_stand`; they never apply, remove or re-severity a place or Fortified
  condition themselves. One event moves at most one level.
- **A roll sends nothing.** Call `finish_place_resists` (a pull with no cast),
  `settle_cast_place_resists` (a cast) or `apply_place_second_stage` (a cast outside
  `use_technique`) so the lines arrive in order, with the harm inside them.

- **A place's conditions are marked by columns** (`ConditionInstance.place_room`, `place_scene`),
  never by `source_description`, which players read.
- **Compare rows, never names.** Which places test whom comes from `AffinityInteraction` rows with a
  `place_condition`, the skill from `affinity_skill_terms`, the difficulty and harm severity from
  the charge step, the harm itself from `harm_condition`. A blank value switches its effect off.
- **Penalty scope.** A place condition's check modifiers count only inside
  `conditions.services.place_cast_scope` for the matching affinity. A new cast roll path must run
  inside `use_technique`'s `resolve_fn` or open the scope itself. A roll that reads condition
  modifiers outside the aggregator sums them with `tapered_condition_total`.
- **Deliberate casts only.** A new automatic cast path passes `deliberate=False`.

- **Harm is a condition.** `harm_from_place` only applies the pairing's `harm_condition` at the
  step's severity; the condition's authored trigger calls
  `conditions.services.deal_condition_harm`. Never deal place damage directly, and never name an
  affinity, condition or damage type for it.
- **Harm never kills.** `deal_condition_harm` goes through
  `apply_resolved_damage(..., lethal=False)`.

## Recorded acts, marks, gain fatigue, the weekly table and undo (#5327, ADR-5327)

Gains from play are attested by the player and checked by people; code never detects intent. Only an
authored choice pays at once; every other gain is a mark. Full tour: `docs/systems/magic.md` "Recorded acts
and marks"; flow and diagrams: `docs/architecture/resonance-gain.md` §14.

- **Rules a change here must not break:**
  - **Every reader of a `ResonanceGrant` that counts what a character earned skips a grant with
    `nullified_at` set.** The reflectable deeds, `validate_reflection`, `weekly_percent_paid` and the
    Compulsion read `earned_in_scene` (`services/impulses.py`) do, and so must any new reader; the ledger
    views show the undo instead of hiding the row.
  - **A player never sees an account name.** An undone line names the role ("Staff", "The scene's GM"),
    a fatigue line names a character by the name its reader knows (`shown_names`), and a tag line names the
    moment type, the resonance and the tagger's role ("Staff", "The scene's GM", "Someone"). A pose's chip
    shows the target through each READER's eyes (`pose_marks._act_text`: the actor reads `label`, everyone
    else `act_phrase` plus the face the act was aimed at, `target_persona` (#5403), under the name they
    know for it, the live frame the phrase alone); never put the actor's
    `label` on a payload another player reads.
  - **A witness is never shown what is in someone's aura.** The Endorse menu on a pose that named no
    resonance lists every resonance, the same for every pose, and the pick waits for the poser. Entrance
    and outfit endorsements still list the aura's resonances (`get_endorsable_resonances`); do not copy
    that list onto a pose. The one exception is a look whose roll read the aura (#5642, ADR-5642):
    `aura_picture(sheet, live=True)` names every resonance, how strongly each is kindled and the Soulfray
    stage. Only that look and the character's own player may ask for `live=True`; a sheet read by anyone
    else, staff included, takes `live=False`, and a feeling's written reason is never in either.
  - **A new gain source goes in exactly one classifying set of each kind** (`constants.py`, guarded by
    `test_deed_classification.py`): accelerated or not, deed or not, rate-scaled or exempt, and one of the
    three bonus sets. `MARKED_ACT` is non-accelerated, a deed, rate-scaled, bonus-rolled and
    Compulsion-indulging; it is not in `PASSIVE_DEED_SOURCES`, so a mark earns pledge favor.
  - **Private lines are narrative messages.** The payer's, a proposal, a tag, an undo and a shrunk or refused
    settlement line go through `send_player_line` / `tell_player`, never `character.msg`, so an offline player
    reads them at login.
  - **Who may name a tag's resonance is one question.** `is_scene_gm_or_staff` (`world/scenes/services.py`)
    answers it for the tag, undo and answering a pick; never ask `is_owner` or `is_gm` by hand. Nobody tags a
    character she plays (`player_of_sheet`), enforced in `create_dramatic_moment_tag` so no path skips it.
  - **Player copy never says a character "holds" a resonance.** It says the resonance is in her aura.
  - **A situation never pays.** Do not add a situation to `CHOSEN_DEED_SITUATIONS` unless the act is itself
    a declared choice, and never pay a resonance from `fed_tier`.

## Corruption impulses (#5177, ADR-5177)

- **Display only.** `corruption_display_name(instance_or_template, stage_order, resonance=None)` names a
  corruption condition "Intrusive Thoughts: <resonance>" from `intrusive_thoughts_stage` and "Compulsion:
  <resonance>" from `compulsion_stage`; the condition serializers (`condition_display_name`, owner and
  observer), `mire_carried_by`, telnet `resonance kindled` and the Soul Tether panel use it. No template is renamed
  and it is never a lookup key. **This `Compulsion` is a name on a corruption condition; it is not the
  control-loss `Compulsion` model in `world/conditions/models.py`** (forbidden actions and resist bands on a
  condition template). The corruption Compulsion is a display name plus a penalty condition, and `refresh_impulses`
  never reads or writes that model. Staff may also author a `WORK_RESONANCE` `Compulsion` row on the same
  condition (#5347): a cast then reads it to force a burn (`forced_burn.compelled_burn`), and once she breaks
  free of it (Break Free, or a Rally that frees her) it is not laid again this scene: the Fortified
  `SceneConditionStage` row is the one "shaken off for the rest of the scene" record (`remember_shaken_off`,
  `shaken_off_in_scene` in `services/place_conditions.py`). The way to tell them apart is the code path: `corruption_display_name` and
  `CorruptionConfig.compulsion_condition` here, `Compulsion` rows in the conditions app.

## Key Rules

- Player-facing data is narrative, not numerical (aura shows prose, not percentages)
- Affinities and Resonances are proper models in this app, not ModifierTarget entries
- FKs to affinities/resonances point directly to Affinity/Resonance models (type-safe)
- Use SharedMemoryModel for lookup tables (via mechanics.ModifierTarget)
- Technique has intensity (power) and control (safety/precision) as base stats
- Technique tier is derived from level (1-5=T1, 6-10=T2, etc.)
- CG links a staff-authored catalog Gift + Techniques — it never mints new rows (#2426)
