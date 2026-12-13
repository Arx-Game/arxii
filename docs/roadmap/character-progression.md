# Character Progression & XP

**Status:** in-progress
**Depends on:** Traits, Skills, Magic, Paths, Relationships, Missions
**Capability tiers + MVP sequencing:** [`player-capability-ledger.md`](player-capability-ledger.md) (GROW + COMBINE pillars).
**Decisions:** XP buys unlocks that gate, never grant (ADR-0053); strength in a gift comes from the woven thread (ADR-0051); Major/Minor gifts, species abilities as Minor Gifts (ADR-0050); power-tier breakthroughs at fixed thresholds (ADR-0046); one specialization engine, resonance × entity (ADR-0055).

## Overview
The central spine connecting every system in the game. Characters develop through XP (earned via RP activities), skill development (through use and training), and Path steps (leveling their magical calling). Progression touches all three gameplay pillars and is the primary long-term motivation loop.

## Key Design Points
- **XP economy:** Earned through RP activities across all pillars — scene participation, kudos from other players, GM rewards, journal writing, GMing (for the GM's own character)
- **Skills:** Develop through use, with XP spent at threshold unlocks (10, 20, 30, 40, 50). Development points accumulate through skill use on missions, in training scenes, and during GM adventures
- **Path steps:** Levels on a character's magical calling. Requirements get harder as you climb — need legend, XP, skills, magical affinity. Paths progress through tiers: Prospect, Potential (3-5), Puissant (6-10), and beyond
- **Audere Majora / Crossing the Threshold:** Dramatic breakthrough moments at steps after multiples of 5 (6, 11, 16, 21). The true power tier gates — characters must have a narrative breakthrough to advance
- **Rituals ("spells"):** Independent of Path — generalized rites anyone may attempt when they can pay the anima pool's price (#3001, ADR-0205). Hedge-accessible rites are the folk floor; the deep ones demand pools a quiescent can only fill with blood. In the hands of the truly powerful, the same rites are routine
- **Path discovery:** Characters can research and unlock new Paths, eventually switching their calling
- **The Durance:** Each character's overarching story of magical discovery and who they truly are

## What Exists
- **Models:** Trait, CharacterTraitValue, PointConversionRange, CheckRank, ResultChart (traits). Skill (a proxy of Trait, #5008), Specialization (skills); a skill's rating is its trait's CharacterTraitValue and its development and rust live in DevelopmentPoints (#5010). Path with evolution hierarchy through 6 tiers, Aspect, PathAspect (classes). XP and kudos models in progression app
- **Legend system:** LegendEntry, LegendSpread, LegendEvent (group deeds), LegendSourceType, LegendDeedStory (player narratives), SpreadingConfig. Materialized views for fast character/guise legend totals. Service functions for deed creation, spreading with cap enforcement. LegendRequirement for path leveling. LegendHonor + LegendLevelCalibration (#3466) for the Rite of Honors — see below
- **Unlock system:** XPCostChart, ClassLevelUnlock, requirement types (Trait, Level, ClassLevel, MultiClass, Achievement, Relationship, Legend, Tier), CharacterUnlock, spend_xp_on_unlock service
- **APIs:** Full viewsets/serializers for traits, skills, progression, classes (paths, character classes, aspects)
- **Frontend:** XP/Kudos page in progression section (now also hosts `RandomScenePanel`,
  #3045 — see below); character sheet "Advancement" tab (#3045) for every SPEND/advance path
- **Web character sheet mechanics (#3042):** the 12 stats and skill ratings (with
  specializations + `at_boundary` breakthrough-ready flag) render on the character sheet's
  Sheet tab, and claimed-resonance balances render on the Spellbook tab — the sheet API already
  serialized all three (`CharacterSheetSerializer`), they just had no frontend consumer.
  Per-trait development-point progress display is deferred to #3039's landing (not part of the
  sheet payload yet). **Since #3898** those stats and skills live in a folding "Abilities"
  band on the sheet's front page rather than a flat list, and everything a player SPENDS
  (XP ledger, advancement, stat points, maturation, sheet-change requests) moved to the
  owner-only "Growth" section — the numbers you check and the numbers you spend are now
  two different places.
- **One scale for stats, skills and threads (#5091, ADR-5091; supersedes ADR-0193):** every
  surface (web sheet, CG, telnet, admin, narration) shows a stat, a skill or a thread at its
  stored value: a stat of 20 reads 20, a thread at 30 reads 30. Nothing divides by 10 for
  display any more. Authored numbers written in the old shown unit were restated x10 by
  migration `0399_one_scale_values` so every gate fires where it did: band caps
  50/60/110/160/210/250, CG stats 10-50 in steps of 10, crossings at thread levels
  30/60/110/160/210, vow focus picks at 10/20/30 (thread perks since #4458 open at any thread level their authors set), species stat bonuses, NPC preset stat lines,
  thread unlock and pull-effect levels. Formulas tuned per old shown level keep their numbers
  through `thread_rung` and `whole_stat_points`, internal steps never shown.
- **Audere Majora / Crossing the Threshold (#543):** the unified tier-crossing event. Per-boundary `AudereMajoraThreshold` rows (levels 5/10/15/20) gate a cast-time offer (intensity tier + deep Soulfray + engagement + active Audere + eligible next-stage path). Accepting atomically advances the level boundary, writes `CharacterPathHistory`, records an irreversible `AudereMajoraCrossing` receipt, and applies the Audere Majora power-spike condition (DeathDeferred — consequences resolve when the blaze ends). Ceremony content is DB-authored and spoiler-private. `PathIntent` lets players pre-declare their next path; the offer pre-selects it. REST + React offer surfaces mirror the Audere offer family
- **Audere Majora legend-deed minting (#953):** `cross_threshold` now mints a full
  renown deed for the crosser. `AudereMajoraThreshold` inherits the new abstract
  `RenownAwardConfig` base (shared with `DramaticMomentType`), which carries
  `magnitude` / `risk` / `reach` / `archetypes` used by `fire_renown_award`. The
  threshold's `deed_title` field (public, non-spoiler) provides the deed name;
  blank falls back to a generic composed title. `AudereMajoraCrossing.legend_entry`
  (OneToOneField → `societies.LegendEntry`) is the permanent link between receipt
  and deed. Personas present in the scene are recorded as `WITNESSED` via
  `grant_deed_knowledge` + `scene_witness_personas`. No deed is created when
  `threshold.risk == NONE` or the character has no primary persona.
- **Technique training meters, check-based sessions, and their player-facing trigger
  (#2711/#2727/#2739):** `TechniqueProgress` per-(character × technique) development
  meters (mounted via a teaching offer or an Academy TRAIN offer, #2711) accrue
  through checked training sessions — `resolve_training_check` (#2727) rolls
  intellect plus the `TECHNIQUE_LEARNING` skills against a tier/level/teacher-scaled difficulty and maps
  the outcome to a dev-point multiplier (botch/failure 0×, partial 0.5×, success
  1.0×, critical 1.5×; AP is always spent regardless of outcome). #2739 built the
  missing production caller: `TrainTechniqueAction` is the shared `action.run()`
  seam telnet (`train technique <technique>[=<ap>]` / bare `train technique` for the meter list) and
  web (`GET`/`POST /api/magic/technique-progress/`) converge on, with a frontend
  meter panel (`TechniqueProgressPanel`, mounted in the character sheet's Spellbook
  tab) making the loop visible — progress bar/fraction, teacher-or-self-study,
  weekly remaining, a Train button with an optional AP input. See
  `docs/systems/magic.md`'s "Check-Based Training Session Trigger" section.
- **Acquisition-provenance ledger (#3055 slice 1b):** durable "I got this thing and here's
  how" records for the surface that previously mutated in place with no receipt.
  `traits.CharacterTraitChange` records every `CharacterTraitValue.value` mutation
  (old_value/new_value/source) — written by the CG finalize baseline stamp, the
  `DevelopmentPoints.award_points` level-up, and the maturation spend/reconciliation
  writers (and the skill XP breakthrough and staff and creation skill writes, through
  `set_skill_trait`; since #5010 the skill's trait row is its only rating store); `magic.CharacterTechnique`/`magic.CharacterGift` gained an `origin` field
  (`AcquisitionOrigin`) stamped at every creation site. Existing receipts
  (`CharacterXPTransaction`, `ResonanceGrant`, `ClassLevelAdvancement`,
  `distinctions.DistinctionOrigin`) were already adequate and untouched. This is the
  substrate the beta reset (in progress, #3055) derives pristine state from — strip
  play-time-provenance rows; CG/authoring provenance IS the baseline — and the future GM
  story-reward surface (#3055 slice 1c, `GM_GRANT` origin values already reserved) will
  write into. See `docs/systems/magic.md`'s "Acquisition provenance" section and
  `docs/systems/INDEX.md`'s Traits entry.
- **Advancement on web (#3045) — BUILT.** Every SPEND/advance path a level-1 player used
  had to be reached over telnet, while every EARN path (journals, kudos, nominations,
  endorsements, technique training meters) already had web UI — this closed that half. A
  character-sheet "Advancement" tab (own-sheet + active-puppet gated, mirroring the
  Locations tab's Ships-section precedent for the same puppet-vs-viewed-character
  constraint) hosts four cards: **Breakthroughs** and **Class Unlocks** (both thin readers/
  writers over the pre-existing Unlock Shop, `/api/progression/unlocks/`), **Training**
  (thin reader/writer over the pre-existing `TrainingAllocationViewSet`,
  `/api/skills/training-allocations/`), and **Durance** (new `DuranceStatusView`/
  `DuranceConveneView` mirroring telnet `durance status`/`durance convene` exactly, joining
  via the existing `RitualSessionViewSet.accept` — which now auto-fires a site-convened
  session on join, closing a REST parity gap telnet's `ritual join` already had). The
  0-cost `ClassXPCost`/`TraitXPCost` fallback (this issue's flagged tuning gap) renders as
  an honest "Cost unset (staff)" marker rather than inventing a number — the real number
  is still Tehom's call, deferred. `RandomScenePanel` (built-but-orphaned since inception,
  zero frontend callers) now mounts on `XpKudosPage` alongside a new `GoalsPanel` — the
  spec's "goal-log affordance rides the existing goals UI" premise did NOT hold on
  inspection (no "current goals" display existed anywhere outside the one-time
  character-creation allocator), so `GoalsPanel` is a small new component reading
  `GET /api/goals/my-goals/` and writing `POST /api/goals/journals/` (both previously
  uncalled from the frontend) rather than an extension of pre-existing UI. See
  `docs/systems/progression.md`'s "Durance Readiness Hub (web, #3045)" and
  `docs/systems/INDEX.md`'s progression entry.
- **Guarded beta-reset wipe (#3055 PR 2, built):** `arx manage beta_reset` performs the
  pristine-world wipe the ledger above derives from — hardcoded-constant + one-way DB
  latch + typed confirmation + verified-fresh-backup guards, dry-run by default.
- **Beta cutover policy layer (#3055 PR 3, built):** the same command first ends every
  roster tenure, returns held roster characters to Available and progress-resets each
  (`reset_character_progress`, reading the ledger), keeps player original characters
  reserved to their creator (only that account may apply again), and carries over named
  characters (`--carry-over`). The wipe deletes what `SCOPE_TABLE` names; which further tables it
  should cover is the open question in #5227. See `docs/systems/beta_reset.md` and
  ADR-0206/ADR-0207/ADR-3055.
- **Tests:** Extensive tests for traits, skills, kudos, character XP, path history, legend

## What's Needed for MVP

### Legend settlement (#3463, ADR-0249) — BUILT

Legend now settles at the end of a story unit instead of being minted at the act.
`world.societies.legend_settlement.settle_legend_for` is the single seam; twelve
mint sites were retargeted through it or zeroed.

- **Per-person danger.** Risk priced against each earner's own level, not the
  party average. No floor since #4599: a level-10 obliterating level-1 mooks earns
  nothing (danger None) while the level-1 beside them earns.
- **Held-objective share, station, standouts.** The shared deed pays the
  severity-weighted fraction of stakes held; each entry is stamped
  `min(earner level, threat level)`; a crucial contribution resolved brilliantly
  pays even on a lost unit (ADR-0122 generalized past `Battle`).
- **The advancement wall bands on station** — `LegendRequirement` counts only
  recent-station deeds, so a bank accrued while development points ticked stops
  qualifying. This is the second bottleneck working as designed alongside dp.
- **Every number is authored** — `RiskCalibration.legend_award`,
  `RenownMagnitudeAward`, `LegendSettlementConfig`; constants are fallbacks only.
  All surface on the Game Setup inventory when unauthored.
- **`RenownAwardConfig.risk` became a wager rather than a payout**, closing the
  hole where an authored `risk=EXTREME` paid 1500 to anyone with nothing at stake.

**Reworked by #4599 (ADR-4599).** The per-person peril floor is gone: a deed is
danger x worth x stage x fight size, every size a percent in the staff-editable
`LegendSize` table (placeholder defaults), and authored amounts are ceilings. Built:
seven-step scope on stories, stakes and missions with a GM level cap; a story-end
payout once per table; notable-foe deeds in combat; a standoff priced from its
fight risk; danger declared after a beat; and honors capped at double a deed's
`original_base_value`, refusing any character one account plays. Open for the owner:
whether the double cap covers spreading a tale, and whether spreading refuses a
player's own characters (spreading is unchanged).

**Still to author (not code):** the escalating `minimum_legend` curve per
`ClassLevelUnlock` — the wall itself. The machinery is built; the numbers are
staff's. This is the remaining half of the "path step requirements engine" below.

### Rite of Honors (#3466, ADR-0252, ADR-0253) — BUILT

A character spends Golden Hares and writes a public journal to honor another
character's legendary deed — raising a witnessed deed's `base_value`, or
establishing a fresh solo deed for an extraordinary act the automatic settlement
never credited. `world.societies.honors.honor_deed` is the single seam,
dispatched by a seeded "Rite of Honors" `magic.Ritual` row through both telnet
(`ritual Rite of Honors ...`, free-text grammar special-cased for this one
ritual) and the web (`DeedViewSet.honor` / `LegendEventViewSet.establish`, both
converging on `PerformRitualAction`). It works posthumously by design — nothing
in `honor_deed` checks life-state.

- **The ceiling rule (ADR-0252).** Honoring is clamped to
  `anchor_event.base_value - deed.base_value`: peer judgment redistributes
  recognition inside an envelope a settled event already proved, and never
  invents peril that never happened. This is why the rite does not reopen the
  hole ADR-0249 closed. Establishing refuses when the honoree already has an
  active deed anchored to that event (one deed per act, not one per honorer); a
  struck (`is_active=False`) deed proves nothing and blocks nothing.
- **The titles retarget (ADR-0253).** `achievements.PersonaTitle` (renamed from
  `CharacterTitle`) now hangs on `Persona`, not `CharacterSheet` — a deed earned
  behind a mask titles the mask and can never surface on the character sheet to
  out the player. Achievement-sourced titles resolve to the sheet's PRIMARY
  persona, never the active one.
- **New models:** `LegendHonor` (the paid testimony), `LegendLevelCalibration`
  (per-level Hare cost / value-added / title-threshold dials; authored,
  deliberately-unguarded lookups).
- **Web:** the single deed detail page (`frontend/src/legend/DeedPage`) the rite
  needed — a deed, its honors, an honor form when eligible. **Not** deed
  browsing, search, or the spreading interface — those remain on the "Legend
  (remaining)" list below unchanged.

### Legend (remaining)
- Legend spreading check formula — exact social check mechanics and audience factor calculations (tuning, depends on check system integration)
- Legend UI — viewing legendary deeds, writing deed stories, spreading interface (the Rite of Honors above built only the single deed page it needed, not this broader browse/search/spread surface)
- Item legend — items carrying legend that transfers to possessors (depends on items system)
- Organization legend sharing — org deeds shared to members by rank
- Achievement stat hooks — firing legend.deeds_earned, legend.personal_total, legend.times_spread etc.
- Legend achievement definitions (Noteworthy, Legendary, Mythic, Bard's Favorite, etc.)

### Skill Development
- Post-CG skill advancement mechanics — development point scaling (one geometric curve in the `DevelopmentCostConfig` row, #5093: with the defaults 10 dp a step from 10→20, 15 from 20→30, 22 from 30→40, and so on), XP thresholds at every 10 (10, 20, 30, 40, 50)
- Skill rust mechanics — debt accumulation (character_level + 5 per week, capped at current level's dev cost), must pay off before forward progress
- Development point sources — all the ways dp are earned (scene participation, training, missions, combat, crafting, social, exploration). The primary source is a `perform_check` hook: every check that uses a trait flags that trait as "used this week." Weekly cron converts usage flags to development points and applies rust to unused skills. The hook MUST live on `perform_check`, not on downstream consumers (resolve_challenge, combat) so that social scene checks earn development too. See `docs/architecture/check-resolution-spectrum.md`
- **Training system** — persistent TrainingAllocation model (skill + optional mentor guise + AP amount). Formula: `base_gain = 5 × AP × path_level`, `mentor_bonus = (AP + teaching) × (mentor_total / student_total) × (relationship_tier + 1)`. Overflow carries over across levels. See `docs/plans/2026-03-10-training-system-design.md`
- **TODO: Relationship tier calculation** — training mentor bonus uses relationship tier (currently stubbed at 0). Need to define tier breakpoints from affection/impression values
- Weekly cron processes training + rust (depends on world clock)
- Scene check dev points — certain scene checks award dp and prevent rust (defined in scenes roadmap)

### Path Leveling
- **Ritual of the Durance (#1352) — BUILT.** The within-tier class-level advancement
  ceremony is complete end-to-end:
  - `AbstractClassLevelAdvancement` — abstract model shared by `ClassLevelAdvancement`
    (this receipt) and `AudereMajoraCrossing` (Audere Majora receipt).
  - `ClassLevelAdvancement` — receipt for one within-tier advance (`character_sheet`,
    `character_class`, `officiant`, `ritual`, inherited `scene` / `declaration_interaction`
    / `level_before` / `level_after`).
  - `apply_class_level_advance(sheet, *, level_after)` — shared level-write spine (no
    receipt, no scene effects); called by both the Durance service and `cross_threshold`.
  - `assert_can_officiate(officiant_sheet, inductee_sheet, target_level)` — level gate +
    Path-lineage guard (`OfficiantIneligibleError`).
  - `advance_class_level_via_session(*, session)` — `fire_session` dispatch target;
    tier-boundary refusal (`TierBoundaryRequiresCrossing`), unlock requirements check
    (`AdvancementRequirementsNotMet`), testament pose, receipt creation.
  - `RitualOfTheDuranceFactory` — seeds the `Ritual` row (SERVICE / INDUCTION) and its
    companion `RitualLiturgy` (the authored opening call).
  - Exceptions: `ClassLevelAdvancementError` (base), `TierBoundaryRequiresCrossing`,
    `AdvancementRequirementsNotMet`, `OfficiantIneligibleError` — all with `user_message`.
  - **Telnet Durance (#1700) — BUILT.** Both a live-officiant ceremony and a
    site-convened session are now supported from telnet:
    - `DuranceTrainingSite` model: room + trainer-of-record pairs; `is_active` flag;
      unique per `(room_profile, officiant)`.
    - `ClassLevelAdvancement.witnesses` M2M → `scenes.Persona` (populated by
      `_record_witnesses` via `scene_witness_personas`).
    - `eligible_advanced_paths_for(sheet)` / `resolve_advanced_path_by_name(sheet, name)`
      in `selectors.py` — support the `path=<name>` adapter token.
    - `DuranceAdapter` in `ritual_adapters.py`: `parse_join` translates `testament=` +
      `path=<name>` → `participant_kwargs`; `should_auto_fire` returns True for
      site-convened sessions (inductee's `ritual join` auto-fires).
    - `convene_durance_at_site(*, inductee_sheet, room) -> RitualSession` in
      `services/advancement.py`; `NoDuranceSiteError` exception.
    - `CmdDurance` (`durance`, Progression) in `commands/durance.py`: status hub,
      `durance intent <path|clear>`, `durance convene`, `durance selectpath <path>` (#2121).
    - `CmdRitual` gains `_maybe_auto_fire`, `_handle_fire`,
      `_advancement_error_message` for auto-fire + error surfacing.
    - E2E tests: `integration_tests/pipeline/test_durance_telnet_e2e.py`.
    - ADR-0065: trainer-of-record-bound-to-room enables automated self-conduct.
  - **Launch bootstrap ✅ shipped (#2121).** Three real launch-blocking gaps closed:
    - `seed_canonical_rituals()` (`world/seeds/game_content/magic.py`) now also calls
      `RitualOfTheDuranceFactory()` — the Ritual of the Durance itself was previously seeded
      only in test factories, so even a live officiant's
      `ritual draft "Ritual of the Durance"` failed by name on a fresh DB.
    - `seed_durance_officiants()` (`world/progression/seeds.py`, the `"progression"` cluster)
      seeds one NPC officiant `CharacterSheet` per CG-selectable PROSPECT `Path` (built via
      `create_character_with_sheet`, the same non-CG path NPCAsset promotion uses — not a full
      CG run), each bound as trainer-of-record via a `DuranceTrainingSite` at the canonical
      fallback starting room (see character-creation.md) — so the first-ever Durance is
      conductible without a live higher-level PC.
    - `SelectPathAction` (key `select_path`, `actions/definitions/progression_rewards.py`) +
      `select_initial_path(character, path)` service (`services/advancement.py`) — a late-Path-
      selection recovery surface for characters created via a CG-bypassing path
      (`finalize_gm_character` GM-quickstart, NPCAsset → PC promotion) that never write a
      `CharacterPathHistory` row and so are permanently Durance-blocked
      (`current_path_for_character` returns `None`, `assert_can_officiate` can never establish
      lineage). One-time only — `PathAlreadySelectedError` if a path is already on record.
      Deliberately does NOT grant the path's magic (unlike `cross_into_path`) — narrower scope
      than a full CG replay. Telnet `durance selectpath <path>`; REST
      `GET`/`POST /api/progression/select-path/` (`SelectPathViewSet`).
    - **CG class-level stamp ✅ shipped (#3038).** A fourth launch-blocking gap: no
      production path ever wrote a `CharacterClassLevel` row for a player character
      (only `seed_durance_officiants`'s NPCs got one), so
      `advance_class_level_via_session` raised `AdvancementRequirementsNotMet`
      unconditionally for every real PC and the class term of
      `derive_base_max_health` was always 0 — the Durance was reachable in principle
      but never actually completable by a CG-finalized character.
      `world.classes.services.ensure_default_character_class()` centralizes the
      shared placeholder `CharacterClass` get-or-create (previously duplicated in
      `seeds.py`); CG finalize (`_apply_character_mechanics`) now stamps a level-1
      primary `CharacterClassLevel` on every character, and `select_initial_path`
      stamps the same for CG-bypassing characters that have none yet (without
      clobbering an existing one).
- Path step requirements engine — scaling requirements from trivial (level 2: 100 XP, 30 in primary skill, 10 legend, find a trainer, some gold) to nearly impossible (level 21: Audere Majora 4th crossing, extreme achievements, god-tier trainer quest). The Audere Majora crossing itself is built (see What Exists); this engine adds the legend/XP/trainer prerequisites for the non-boundary steps and feeds the boundary steps
- Trainer system — finding trainers, training costs, trainer tiers
- Path switching/discovery mechanics

### Other
- Spell system (distinct from techniques — learnable magic independent of Path)
- XP rewards integration across all pillars (scenes, kudos, journals, GM rewards) — kudos→XP conversion done, see below for scene/GM notes
- Level caps for content participation (minimum/maximum level for joining activities)

### Magic XP Sinks (Spec A — done)
- **ThreadWeaving unlock acceptance spend** — `accept_thread_weaving_unlock` /
  `compute_thread_weaving_xp_cost` charge a Path-multiplied XP cost to open a new
  thread anchor kind for the character
- **XP-lock crossing** — `cross_thread_xp_lock` charges XP when a thread crosses an
  `ThreadXPLockedLevel` boundary, gating high-tier thread growth behind character XP
- Cross-reference: `docs/systems/magic.md` for the full model lineup

## Notes

### XP Rewards Integration Status

**Done:**
- Journal XP: Weekly awards for posts, praise, retorts (already wired)
- Kudos → XP: `claim_kudos_for_xp()` orchestrates atomic kudos claim + XP award
- First Impression XP: 3 XP to author, 5 XP to target on first relationship update
- Nominations (#3738, replaced the 7+1 weekly vote budget and Memorable Poses 3/2/1 on
  2026-09-09): one nomination per account per character per week, hung off a pose or journal
  from this week the nominator could see, no budget, invisible to the nominee; weekly cron
  settles four paths on one stepped curve (in general from 3 by distinct people; most
  nominated prose 1; best in scene by scene wins from 1; most nominated journal 1 game-wide).
  One scene with one friend pays 5; twenty scenes and a hundred people pay 19. A journal entry
  is nominable only while public and from the current game week; a post mortem (revealed at
  death, never public) is not nominable, even after it surfaces (#3941 Decision 16,
  `progression/services/nominations.py:_visible_journal_sheet`).
- Random Scene bounties: 5 weekly targets (strangers + relationships), auto-validated claims
  (5+5 XP, first-time bonus +10), one reroll per week, weekly cron generation
- Scene completion no longer pays a vote bonus (#3738); `on_scene_finished` settles reaction windows only
- **Telnet surface for progression rewards (#1348) — BUILT.** Seven REGISTRY / `target_type=SELF`
  Actions in `actions/definitions/progression_rewards.py` + four telnet commands
  (`kudos`, `nominate` (ex `vote`, #3738), `rscene`/`randomscene`; `pathintent` was removed in favor of `durance intent`, #5406) in `commands/progression_rewards.py`
  now share the same `action.run()` seam as the web views; closes the ADR-0001 "web bypasses
  actions" gap for kudos-claim, nominate, random-scene, and path-intent capabilities. New service
  module: `world.progression.services.path_intent` (`set_path_intent` / `clear_path_intent`);
  `get_author_account_for_target` promoted from views to `world.progression.services.voting`.

**Done (fatigue/effort system):**
- 12 stats in 4 categories: Physical (str/agi/sta), Social (cha/pre/com), Mental (int/wit/stb), Meta (lck/per/wil)
- Simplified CG stat allocation: budget = 2 * stat_count + bonuses (allocated 10-50 in steps
  of 10 and stored as allocated since #5091)
- Three independent fatigue pools (physical/social/mental) with capacity from endurance stats + willpower
- Five fatigue zones (fresh/strained/tired/overexerted/exhausted) with threshold-based check penalties
- Five effort levels (very low/low/medium/high/extreme) with cost multiplier and check modifier
- Two-stage collapse mechanic via unified check system (endurance check → willpower power-through)
  - Medium collapses at exhausted only, high/extreme at overexerted+, very low/low never
- Fatigue recovery (#5381): the dawn wipe and its scene deferral are removed. Each pool
  regains 30% of capacity every 8 in-character hours (`fatigue.regain`, an in-character
  task); the first Sleep of an in-character day wipes fatigue, outside a fight; Rest costs
  25 AP, wipes fatigue, has no daily limit and no longer raises capacity. A condition or a
  card can cut what a pool gets back (Dismay cuts mental recovery by 25, 50 and 100%), a
  card can change what one pool costs (Shy) or by who is present (Extrovert, Introvert), and
  a card can raise capacity. See `docs/systems/fatigue.md`
- Action fatigue pipeline (execute_action_with_fatigue orchestrates full cycle)
- (Vote budget retired in #3738; nominations have none)
- Frontend: fatigue status display, effort selector with color gradient. The game's Status
  panel has Rest (with the server's action point cost), Sleep and Wake under its fatigue
  line, each run for the tab's character with the server's line for the outcome shown
  (#5381). Before that the rest button existed and was mounted nowhere

**Done (goals, quirks and reveries, #5381):**
- Goals have no domain. A goal is a title, a description and its points. An active goal
  holds 1 point or more, up to the limit for one goal. Active goals together hold up to the
  character's total. Both numbers are 30 before any card, and a player moves points as
  often as they like. The first goal a character completes in a real month pays 10 XP, and written
  progress is recorded against one goal. No GM signs off on a goal. A character's goals are
  one numbered list: short term and long term were removed on the owner's ruling of
  2026-12-06
- A player writes a journal entry about a like or a struggle as about a goal (owner ruling
  2026-12-06). There is one journal: the entry shares the goal entries' weekly XP cap and
  earns no reverie, and a quirk with an entry is never deleted (ADR-5381-K). The sheet
  lists an entry's journal and writes in it
- A quirk is a like or a struggle that a player writes for their character, and it has no
  point value (`world/quirks`). A like, a struggle and a goal are each Private or Public, and a public
  one is a rumor (a `Secret` another character learns) or is well known. An entry with a
  record is never deleted: its player makes it inactive or hides it
- A tagged check: a player says that a roll they are already making is about one goal, one
  like or struggle, or both. The goal adds its points to the roll once a day, and each
  tagged roll is recorded (`TaggedCheck`, ADR-5381-A). The plain scene roll, the scene
  action, the cast in a scene, the mission step and the combat action all take the same
  three fields; a pose with no roll can carry a tag too
- Reveries: a character holds up to 7 and earns up to 3 a week, one from the first
  successful roll about a like, one from the first about a struggle and one from written
  progress on a goal. A reverie is spent before the roll and lifts the final result one
  tier, up to two new tiers above Critical Success (ADR-5381-E; the rule for tables with no
  row at those tiers awaits TehomCD's confirmation)
- The crashout: a tagged roll that ends in Failure or worse adds a flat 10 fatigue to the
  social pool for a social check and the mental pool for any other, adds 2 points of
  Dismay, and builds each condition the roller's cards name. The player alone is told one
  line, and it gives no reason
- A tagged check pays three rewards after it settles. The people who nominate a
  character's tagged rolls in a week are counted on a second nomination curve, apart from
  the regular one, and it pays the writer one more XP award for the week from a first step
  of 3. A card pays development in the
  weekly run for a successful roll about a like or a struggle, up to 100 times the
  character's level a week. A card adds a point of resonance when the roll's act is marked
- A player reads the record of each use of an entry and writes a note on it. The web reads
  `/api/quirks/tagged-checks/`, and telnet has `quirk record` and `goal note`
- The web sheet shows all of it (`frontend/src/quirks/components/sheet/`). The character's
  own player has Likes, Struggles and Goals on the private sheet: each entry shows who can
  see it (changed there), opens to its record of uses with a note under each and to its
  journal, and takes the changes the server allows (edit, hide, make inactive or active
  again, delete while nothing is on it; for a goal its points, complete and retire). The
  goals are one numbered list with the points used of the total, and goals no longer
  active are listed apart. Another player reads the "Known for" list the server sends.
  Staff and the waiting sheet read the entries with no control, and the Review step of
  character creation lists a draft's entries. Every word on these sections but the three
  kinds' names is a placeholder for the owner
- The personality cards work through levers, which are numbers staff attach to a card and
  the code asks for by name. #5381 built levers for goal points, reveries, the crashout,
  fatigue (cost by pool, cost by who is present, capacity and regain) and a condition's
  build rate and penalty (ADR-5381-B, ADR-5381-C). It also built levers for gear's allure
  and majesty, social defense, thread costs, reputation loss, fame gain and rank on social
  checks, plus a random purse drain and a condition a card gives. Each lever reads 0 until
  staff author its row. The full list is in `docs/systems/quirks.md`, "Every lever #5381
  added"

**Goals, quirks and reveries: remaining work:**
- On the web sheet: a use's nomination count is not shown (the record's payload has no
  such field), staff read a character's entries but not their records or journals, the
  journal of a like or a struggle shows its newest 20 entries with no way further back,
  and the reveries held are not on the sheet (the roll set-ups show them)
- The Status panel is not told whether the character is asleep or whether the day's Sleep
  wipe is used, so it offers Rest, Sleep and Wake at all times and relies on the server's
  line
- Staff still author these on production (#5341). The Dismay condition needs its three
  levels (Alas at 10 points, Alack at 30, Woe at 90, fading 10 a day) and its cut to mental
  recovery. The two outcome tiers above Critical Success need their rows. Each check
  category needs the setting that says whether it is social. Each new lever needs its
  target, and the personality cards need their effects
- Not built in combat: a Strike, the other maneuvers and a clash contribution take no
  check context, and the telnet `cast` verb in a fight passes none
- The goal's bonus is not a labelled line in a roll's breakdown
- The day's budget of goal bonuses is counted from use (`GoalBonusUsage`, the owner's
  ruling of 2026-12-06): a roll in an ephemeral scene, or outside any interaction, uses
  the day's bonus as a stored roll does
- Deferred to their own issues: addiction and withdrawal (#5427), sharing an entry with a
  chosen reader (#4113), cheering a character up (#5411)

**Fatigue — remaining work:**
- ~~"At home" location check for rest~~ — built: `CanRestPrerequisite` requires the
  character's own home and no combat
- **Social action conditions** — map each contested action (intimidate, seduce, persuade, etc.) to
  its applied condition on success, with target consent and kudos rewards
- **Aura farming / making an entrance / flourishing** — uncontested actions that affect resonance
  and use the fatigue pipeline, need action type definitions and resonance integration
- **Action type definitions** — define base fatigue costs per action, which pool each draws from,
  and wire into the scene action request system
- ~~**Development point hooks**~~ — DONE (#3039 chokepoint + #3066 caller threading):
  dp awarded at the `perform_check` chokepoint (`world.checks.services
  ._award_check_development`), threshold-based level-ups, WeeklySkillUsage
  accumulator, weekly rust + audit cron. Previously this lived only in
  `world.fatigue.action_pipeline._execute_action_with_fatigue`, whose public
  wrapper (`execute_action_with_fatigue`) had zero production callers — no
  character ever accrued dp organically. The pipeline no longer awards; hooking on
  `perform_check` instead covers every check path (combat, scenes, the test-rig
  forced-outcome path included) in one place. **#3039 built the chokepoint but no
  production caller actually passed `effort_level` into `perform_check`** — combat's
  `CombatTechniqueResolver._roll_check`, the two scene `start_action_resolution`
  call sites, and the resist path all computed `EFFORT_CHECK_MODIFIER` themselves
  and folded it into `extra_modifiers`, always calling with `effort_level=None`, so
  dp never accrued in production despite the chokepoint being wired and unit-tested
  in isolation. #3066 threaded the caller's already-in-hand `effort_level` straight
  into `perform_check`/`start_action_resolution` at every one of those sites and
  deleted the caller-side fold (so the roll math stayed byte-identical — see the
  regression test in `world.checks.tests.test_services
  .PerformCheckDevelopmentAwardTests.test_threading_effort_level_matches_pre_3066_manual_fold`),
  closing the gap end to end.
- **Integration test for fatigue → check pipeline** — end-to-end test with real CheckRank/ResultChart
  fixture data (currently mocked)
- **Unified dice roll system** — fatigue checks use perform_check but the broader game needs a
  consistent roll resolution mechanic across all systems

**Done (GameWeek & unified weekly systems):**
- GameWeek/GameSeason models — formal week tracking, all weekly systems FK to GameWeek
- Unified weekly rollover cron — single orchestrator advances week then processes all systems
- All weekly models migrated: Nomination (#3738, ex WeeklyVoteBudget/WeeklyVote), WeeklySkillUsage, RandomSceneTarget,
  WeeklyJournalXP, CharacterRelationship, DevelopmentTransaction
- Concurrent-safe: partial unique constraint on is_current, select_for_update in advance

**Not yet built (other progression):**
- **GM compensation:** Needs GMing system defined first
- **Training system:** Persistent TrainingAllocation with mentor bonuses
- **Path leveling requirements:** Scaling prerequisites engine


### Future Design: Aspect Focus as Path Evolution Guide

**Idea to explore:** Let players choose an aspect to "lean into" on their current path, creating both a mechanical bonus (stronger weight in that aspect for checks) and a narrative breadcrumb toward compatible higher-stage paths.

**Context:** Aspects (formerly called "spheres" in brainstorming) are broad archetypes (Warfare, Subterfuge, Diplomacy, etc.) that bridge paths and checks via `PathAspect` and `CheckTypeAspect` weights. Currently aspects are staff-configured on paths and invisible to players beyond display. The check bonus formula is `check_aspect_weight * path_aspect_weight * character_level`.

**Design questions to resolve:**
- When does the player choose their aspect focus? At path selection in CG, or after a few steps/levels?
- Does the chosen aspect focus increase that aspect's weight for checks, or is it purely a signal for path evolution eligibility?
- Could the focus narrow the set of available evolution paths (e.g., leaning into "Warfare" on Path of Steel opens Vanguard/Warlord but not Daredevil)?
- How does this interact with Audere Majora breakthrough moments — is the aspect focus part of the narrative threshold?
- Should players be able to shift their focus over time, or is it a commitment?
