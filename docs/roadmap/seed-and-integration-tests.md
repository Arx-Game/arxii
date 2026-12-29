# Seed Mechanism + Integration Test Coverage

**Status:** Phase 1 complete; Phase 2 in-progress; Phase 3 core delivered (3.1–3.7, 3.9–3.10 done; 3.8 optional); Phase B (#1221 tuning/ops dashboards) done
**Audit:** [`docs/audits/2026-04-26-seed-and-integration-coverage-audit.md`](../audits/2026-04-26-seed-and-integration-coverage-audit.md)

## Why this exists

Two outcomes unlock the rest of the project:

1. **Anyone can clone the repo and run `arx seed dev` to get a fully-populated, playable game state.**
   This is what makes Arx II "open-source style" — zero-config onboarding for contributors and would-be hosts.
2. **Every game system has user-story integration tests that prove it works end-to-end.**
   Tests organized by player journey (not by code module) double as living documentation of the play loop.

The same factories drive both. Test setup and `arx seed dev` share one code path. If you can't seed it, you can't author it through the game either.

UI is the last-mile surface. Once all systems are seedable AND user-story-tested at the service layer, the UI just exposes what already works.

## Priority ordering

The phases below run in sequence:

1. **Phase 1 — Magic completeness.** Close magic-cluster gaps. Magic is the most-developed system; finishing it gives a model the rest of the work follows.
2. **Phase 2 — Integration test framework expansion.** Apply the same pattern to every other system. Pipeline tests become the source of truth for "does this work end-to-end?"
3. **Phase 3 — Seed for clone use.** Promote the integration-test seed orchestrators into a production-callable layer with `arx seed dev` as the entry point.

These can overlap at the boundaries — for example, the magic-cluster seed helpers built in Phase 1 are the prototype for Phase 3's promotion pattern. But the *priority* is firmly magic → tests → seeding.

## Foundational rules (apply to all phases)

- **Always factories, never fixtures.** Project rule, no exceptions.
- **Seed semantics: create-if-missing, never overwrite, never delete.** Use `get_or_create(natural_key, defaults={...})`, never `update_or_create`. Re-running on an edited DB preserves edits.
- **No hard-reset / `--force` flag.** Drop the database manually if you want to start fresh.
- **No engineering for seed-default propagation.** If a default changes, existing rows keep the old value. Don't add `seed_origin` flags or edit-detection.
- **Tests via `just test` or `arx test`.** No raw pytest.

---

## Phase 1 — Magic completeness

**Goal:** every magic user story is end-to-end tested, every magic singleton has a seed function, and the magic content needed for those tests is composed into a `seed_magic_dev()` orchestrator.

### Phase 1 tasks (in dependency order)

| Task | Unlocks |
|------|---------|
| ✅ **1.1** — `seed_magic_config()` orchestrator: lazy-create the 5 singletons (AnimaConfig, SoulfrayConfig, ResonanceGainConfig, CorruptionConfig, AudereThreshold) with sensible defaults. Includes IntensityTier reference rows (AudereThreshold's FK target) and MishapPoolTier rows. | `use_technique` no longer errors on cast. Anima daily regen actually fires. Soulfray accumulation works. Audere eligibility check has data to work with. |
| ✅ **1.2** — Seed canonical Rituals: "Rite of Imbuing" and "Ritual of the Durance" (the Rite of Atonement it once seeded was removed in #4751). Factories already exist (`ImbuingRitualFactory`, `RitualOfTheDuranceFactory`); just need an idempotent seed call. | Imbuing ritual dispatches. It silently fails because the service code looks them up by hardcoded name. |
| ✅ **1.3** — Seed `ThreadPullCost` rows for tiers 1, 2, 3. Also seeds `ThreadPullEffect` catalog (FLAT_BONUS, INTENSITY_BUMP, VITAL_BONUS, CAPABILITY_GRANT) via `seed_thread_pull_catalog()`. | `spend_resonance_for_pull` no longer errors. Thread pulls become a real mechanic. |
| ✅ **1.4** — Pipeline test: `test_thread_pull_pipeline.py`. Resonance spend → CombatPull written → ThreadPullEffect resolved → effect applied (FLAT_BONUS, INTENSITY_BUMP, VITAL_BONUS, CAPABILITY_GRANT). | Proves the entire Spec A thread system works in combat context. |
| ✅ **1.5** — Pipeline test: `test_anima_regen_pipeline.py`. Full daily regen tick: AnimaConfig + character with depleted anima + Soulfray-gated property → tick fires → anima restored unless gated. | Confirms the AnimaConfig + ConditionStage `blocks_anima_regen` property + tick scheduler all integrate correctly. |
| ✅ **1.6** — Pipeline test: `test_situation_pipeline.py`. SituationTemplate → SituationInstance → ChallengeInstance chain → resolution. | Situation system covered end-to-end. |
| ✅ **1.7** — Pipeline test: `test_corruption_per_cast_pipeline.py` covering the full per-cast hook landed in PR #403 — Audere caster takes corruption from non-Celestial cast, multiple resonances accrue per their involvement. | Per-cast corruption hook validated end-to-end. |
| ✅ **1.8** — ~~Cantrip starter catalog via `seed_cantrip_starter_catalog()`~~ **Superseded (#2426 Task 7), then retired (#2474):** `seed_starter_gift_catalog()` used to lazy-create 5 TechniqueStyle rows, 6 EffectType rows (each stamped with a `TechniqueCategory`), 5 MAJOR Gift rows + 25 authored Technique rows (5 per gift), 5 PathGiftGrant rows, 5 PROSPECT Path rows, the Unbound Tradition + its 5 TraditionGiftGrant rows. **#2474 retired this function entirely** — that catalog is now real lore-repo content, loaded via `core_management.content_fixtures.load_world_content()` ahead of every cluster seeder in `seed_dev_database()`, not synthesized in-repo. Consumers (`world/npc_services/seeds.py`'s Academy trainer roles) now read the loaded catalog via `Technique.objects.filter(name__in=...)`, logging a warning (not raising) when it's absent rather than falling back to synthesizing rows. No Cantrip rows are seeded anymore — the CG magic stage picks a catalog Gift + Techniques instead of a Cantrip template (`Cantrip` model removed in Task 8). | CG magic stage works on a fresh dev install (given a loaded content repo). New characters pick a starter Gift + techniques from their Path/Tradition's availability pool. |
| ✅ **1.9** — `seed_magic_dev()` master function in `integration_tests/game_content/magic.py` that calls 1.1, 1.2, 1.3, 1.8 plus `author_reference_corruption_content()` and `MagicContent.create_all()`. Two idempotency fixes: `_make_magical_endurance_check_type()` switched from factory to direct ORM (converges with seed_magic_config's row); `MagicContent.create_all()` switched to get_or_create (no duplicate Technique/ActionEnhancement rows on re-run). 7 new tests covering idempotency and convergence. | One call seeds the entire magic cluster. Ready to become the magic-cluster contribution to Phase 3's `seed_dev_database()`. |
| ✅ **1.10** — Magic-story pipeline slice (resonance-environment-based): `AffinityInteraction` rows (9 directed pairs) + `ResonanceEnvironmentConfig` singleton seeded into `seed_magic_dev()`; rooms seeded via `tag_room_resonance` (cascade substrate). Universal-path redesign (2026-05-16): dropped "Magically Attuned" condition + universal trigger + universal flow seeding; replaced with OPPOSED `ConsequencePool`/`Consequence`/`ConsequenceEffect` rows for the celestial-place pairs (#4/#7) and ALIGNED `ResonanceAlignmentBoonTier` rows with named buff `ConditionTemplate`s for the abyssal/abyssal pair (#5). Pipeline test `test_magic_story_pipeline.py` — subtests cover OPPOSED backfire (4 `CheckOutcome` tiers × 2 place-intensity bands via the real `resonance_environment_for_cast` orchestrator call), ALIGNED presence buff apply/clear/swap via `refresh_resonance_alignment`, Quiescent (no `CharacterAura`) inert case, CASTER_DOMINANT stub (fill-in for deferred defilement), and second-earner Discovery. `setUp` applies no condition — exercises the production path directly. | Magic-story resonance-environment pipeline provably works seed-through-pipeline on the production code path. The universal-path redesign removes the marker-condition anti-pattern; magic-capability is now derived from `CharacterAura` presence. The primitive (`evaluate_resonance_environment`) is the shared substrate for deferred presence-escalation, defilement (CASTER_DOMINANT), and combat clash-of-wills. |
| ✅ **1.11** — `game_content/combat.py` now exists with `seed_penetration_contest()` composed into `seed_magic_dev()` step 9 (#767). Seeds the trait-weighted penetration `CheckType` (willpower × 1.00 + intellect × 0.50), the 4-rung `PenetrationOutcomeFactor` ladder (bounce / partial / clean / overpenetration), and the check-scoped penetration `ModifierTarget` so caster-side `CharacterModifier` rows (e.g. "+penetration vs warded foes" distinctions) flow through `collect_check_modifiers` into the penetration contest's `extra_modifiers`. Generic `CHARACTER` source added to `collect_check_modifiers` — any check with a linked `ModifierTarget` gains `+X to <check>` support. Penetration check routed through the shared modifier seam in `_apply_penetration`. | Any check-scoped distinction (e.g. Wardbreaker) automatically applies to the penetration contest without additional wiring. |

### Phase 1 not in scope

- Soul Tether (Spec B) — separate spec/scope, builds on hooks already shipped in Scope #7.
- Tradition gameplay mechanics (what does belonging to a tradition *do* during play?) — design-incomplete; needs a brainstorm before seeding makes sense.
- Magical discovery during RP — design-incomplete.
- Aura farming via scene perception — design-incomplete on the perception side.

These get added to the magic roadmap as design tasks, not seed tasks.

### Phase 1 design decisions needed

None blocking. The math is settled, the models are stable, the factories exist. This phase is mechanical composition.

---

## Phase 2 — Integration test framework expansion

**Goal:** every L1 player user story has a passing pipeline test. The seed helpers needed by those tests get built as a side effect.

### Phase 2 — hard CG blockers

A new player cannot complete character creation today without these. Listed in dependency order — each batch must complete before the next batch starts.

| Batch | Tasks | Unlocks |
|-------|-------|---------|
| **2A — World scaffolding** | `Realm` rows; `Area` hierarchy; `Roster` rows ("Active"/"Available"/"Inactive"); `Family` rows; `OrganizationType` rows (6 standard) | Society creation. Character roster assignment. Beginnings family picker. Org membership. |
| **2B — Character lookups** | `Heritage` rows; `Gender` + `Pronouns` lookups; `Characteristic` + `CharacteristicValue` rows; `Species` (min: Human) + `Language` (min: Arvani); SpeciesStatBonus where applicable | CG Heritage stage. CG Appearance stage. Beginnings species/language M2M targets. |
| **2C — Forms catalog** | `HeightBand`, `Build`, `FormTrait`, `FormTraitOption`, `SpeciesFormTrait` rows | CG Appearance form has selectable options. |
| **2D — Origin scaffolding** | `StartingArea` rows; `Beginnings` rows (Normal Upbringing / Sleeper / Misbegotten); `CGPointBudget` row; `CGExplanation` lore strings | CG Origin stage. CG Heritage stage's heritage selector. CG copy text not blank. |
| **2E — Stat & skill spine** | 12 stat `Trait` rows; `TraitRankDescription` rows; `Skill` catalog; `SkillPointBudget` row | CG Attributes stage. CG Stage 5 skill allocation. Without `SkillPointBudget` row, Stage 5 validation **raises DoesNotExist**. |
| **2F — Resolution tables** | Tuned `PointConversionRange`, `CheckRank`, `ResultChart` + `ResultChartOutcome`, `CheckOutcome` rows | Every system using `perform_check` returns real outcomes. Today integration tests use placeholders; fresh DB has no rows. **Needs design pass on tuning curves first.** |
| **2G — Class & path** | `CharacterClass` rows; 5 PROSPECT `Path` rows (Steel/Whispers/Voice/Chosen/Tome); `Aspect` + `PathAspect` rows | CG Stage 5 path picker. `sheet.current_level`. Path-aspect check bonuses. |
| **2H - Distinctions offers** | Superseded by #2698 (`DistinctionCategory`/`Distinction`/`DistinctionEffect` are `CONTENT_MODELS`, looked up via `authored_or_sample()`, invented only under `SEED_SAMPLE_CONTENT`) and #3675 (the CG Distinctions stage this row unblocked is retired; distinctions are offered per CG chapter via `character_creation.DistinctionOffer` rows, never a stage of their own). What clone-bootstrap still seeds: `world.seeds.character_creation._ensure_living_masters_schooling` / `ensure_unbound_drawback_distinction` / `ensure_orphaned_tradition_distinction` create the `TraditionStateLine` (SELF_TAUGHT/TEACHERS_GONE/LIVING_MASTERS) and `SchoolingLine` rows and their `DistinctionOffer` rows, E2E/clone-bootstrap defaults only, gated `SEED_SAMPLE_CONTENT`. | Every CG chapter (Gift tradition step, Glimpse, Lineage, Appearance, Actor's Sheet) offers its own distinctions; no design pass needed to unblock CG. |
| **2I — Naming ritual** | `TarotCard` deck (full 78 cards: 22 Major Arcana with Latin names + 56 Minor Arcana). Authorable from canonical reference, no design pass needed. | Naming ritual works for orphan/Misbegotten characters. |
| **2J — Relationships library** | The `RelationshipType` catalogue (twenty-three PLACEHOLDER types in five families, with counterparts) and the single `RelationshipTier` ladder (#3957) | Declare a label. Depth from a shared scene and from the weekly AP turn. Claim a tier with a capstone entry. |
| **2K — Codex starter** | `CodexCategory` rows; `CodexSubject` rows; `CodexEntry` starter set; CG codex-grant tables (BeginningsCodexGrant, PathCodexGrant, DistinctionCodexGrant) referencing real entries | CG codex grants. Knowledge browser has content. Today CG grants FK to nothing → silent failures or FK violations. |

### Phase 2 — hard runtime blockers

Gameplay outside CG fails on a fresh install today without these.

| Task | Unlocks |
|------|---------|
| **2L** — `FlowDefinition` seed library (movement, look, speak minimum). The single most critical gap — known since project inception. | Any flow-wired command no longer raises DoesNotExist. The reactive layer becomes useable. |
| **2M** — Promote `ChallengeContent.create_all()` from test infrastructure into a real seed module. Includes CapabilityType (~19), Property (~27), Application (~44), ChallengeCategory (5), ChallengeTemplate (6), TraitCapabilityDerivation (11). | Capabilities, properties, applications, challenges all have authored content on fresh install. Action generation pipeline produces non-empty results. |
| **2N** — `StatDefinition` rows for stat-tracking system. | Achievement triggers no longer raise DoesNotExist when systems try to increment stats. |
| **2O** — 6 goal domain `ModifierTarget` rows + `goal` `ModifierCategory` + AP-related `ModifierTarget` rows (`ap_daily_regen`, `ap_weekly_regen`, `ap_maximum`). | Goals system functional. AP modifier system functional. Both today blocked by missing ModifierTarget rows. |
| **2P** — `CharacterVitalsFactory` (does not exist today) + include vitals row in character seed helpers. | Combat services no longer raise DoesNotExist for any character. Combat pipeline test becomes writable. |
| **2Q** — Canonical `CovenantRole` seed set (~6-8 rows: Vanguard/Sentinel/Arbiter for DURANCE; Battle equivalents). | Combat resolution order becomes meaningful. Today every PC defaults to NO_ROLE_SPEED_RANK=20. |
| **2R** — `GameClock` singleton row + verify `GameTickScript` creation runs at server start. | `get_ic_now()` returns a real time. All IC-time-dependent features (day/night, fatigue reset, condition expiry) become functional. |
| **2S** — `ActionPointConfig` row (singleton; has hardcoded fallback but should be staff-visible). | Staff can tune the AP economy from admin without knowing to create a row first. |

### Phase 2 — pipeline tests

Each test starts from a focused seed slice and walks an actor through a complete play loop.

| Test | Story | Enabled by |
|------|-------|-----------|
| **2T** — `test_character_creation_pipeline.py` | New player completes CG start to finish, character placed in starting Area, assigned to Roster | Tasks 2A through 2K |
| **2U** — `test_combat_pipeline.py` | Two PCs join combat, declare actions, NPCs select from threat pool, round resolves, damage applied | Tasks 2P, 2Q + new combat seed module (ThreatPool + ComboDefinition) |
| **2V** — `test_relationship_pipeline.py` | Character submits first-impression → track advances → tier crosses milestone | Task 2J |
| **2W** — `test_codex_pipeline.py` | CG codex grants apply at character creation; teaching offer accepted; codex progress tracked | Task 2K |
| **2X** — `test_journal_pipeline.py` | Character writes journal entry, peers praise, weekly XP awarded | None (zero-config system) — just needs the test |
| **2Y** — `test_progression_pipeline.py` | Character spends XP on a class-level unlock | Tasks 2G + XPCostChart/ClassXPCost seeding |
| **2Z** — `test_world_clock_pipeline.py` | Tick advances world clock → fatigue resets → conditions decay | Task 2R |

### Phase 2 design decisions needed (block specific tasks)

- **PointConversionRange / CheckRank / ResultChart tuning values** (blocks 2F). Integration test values are placeholders. Real game values need a design call on the conversion curve.
- ~~**Distinction starter catalog** (~20 entries) (blocks 2H)~~. Resolved: `Distinction`/`DistinctionCategory`/`DistinctionEffect` are lore-repo `CONTENT_MODELS` since #2698; 29 active distinctions exist in production as of #3675's design pass (2026-09-06 database check).
- **ClassLevelUnlock content** (blocks parts of 2Y). What does each class level give? No spec exists. Can be deferred — XP-spend can land without unlocks authored.

The two remaining (PointConversionRange tuning, ClassLevelUnlock content) can run in
parallel with the mechanical seeding work.

---

## Phase 3 — Seed for clone use

**Goal:** `git clone && arx seed dev` produces a playable game state. The integration-test seed helpers built in Phases 1-2 become a production-callable layer.

### Phase 3 tasks

| Task | Unlocks |
|------|---------|
| ✅ **3.1** — Seed module location: `src/world/seeds/` with `database.py` (orchestrator), `clusters.py` (per-cluster dispatch), `checks.py` (check-resolution cluster), and `types.py` (SeedReport). | A clear home for production-callable seed code. |
| ✅ **3.2** — Cluster masters relocated: `src/integration_tests/game_content/{battles,challenges,characters,checks,clash,combat,conditions,items,magic,social}.py` moved (`git mv`) to `src/world/seeds/game_content/`. `src/world/seeds/clusters.py` now imports masters from `world.seeds.game_content` directly (no more call-time facade import). `integration_tests/game_content/` keeps a thin per-module compatibility facade (each module re-exports every name from its `world.seeds.game_content` counterpart via explicit `__all__` lists) so every existing `integration_tests.game_content.<module>` test import keeps working unchanged — zero test-file edits. `integration_tests/game_content/tests/` (the moved-masters' own test suite) stays put. | Single source of truth for seed orchestration; `integration_tests.game_content` is now purely a compatibility shim, not the canonical home. |
| ✅ **3.3** — `arx seed dev` CLI command added (`src/core_management/management/commands/seed.py`). Wraps `seed_dev_database()` with `--verbose` support. **Project-rule exception:** the "no management commands" rule has been overridden by user request for this specific command. | Anyone running `arx seed dev` gets a populated dev DB. |
| ✅ **3.4** — Create-if-missing semantics enforced: all seed functions use `get_or_create(natural_key, defaults={...})`, never `update_or_create`. | Re-running on an edited DB preserves edits. Per project rule. |
| ✅ **3.5** — Idempotency regression test: `test_idempotency.py` verifies a fresh `seed_dev_database()` run followed by a second run produces zero additional DB writes. | Guarantee against accidental destructive seeds. |
| ✅ **3.6** — Non-overwrite regression test: `test_database.py` edits a seeded row, re-runs the seed, verifies the edit is preserved. | Guarantee against accidental data loss. |
| ✅ **3.7** — "First-run seeding" section added to project README explaining `arx seed dev` and the Django admin "Load sane defaults" button. | New contributors / clone hosts have onboarding docs. |
| **3.8** — Optional: extract per-cluster seed regression tests so each cluster's seed function is independently verified to not crash. | Catches regressions in seed orchestration when models change. |
| ✅ **3.9** — Check-resolution spine + playable slice (#651; ladder + direction fixed by #2707, ADR-0166/ADR-0165). `src/world/seeds/checks.py` `seed_check_resolution_tables()` seeds the rows `perform_check` needs to turn a roll into a real `CheckOutcome` — STAT/SKILL `PointConversionRange` (1 pt/level over 1-100), the 31-rank `CheckRank` ladder (ranks 0 to 30; since #5093 a rank is the level someone is acting at, its threshold is the CHECK lane's level baseline rather than a stored `min_points`, and the nine old names sit on the ranks nearest their old thresholds; #2707 had widened the original four rungs to nine so a level-30 character did not pin at the top rung), the five-outcome catalog (Critical Failure…Critical Success), and the fifteen `ResultChart` rows (rank-diff −8…+6; −6…+6 widened alongside the ladder, −7 and −8 added by #4593 with no Success outcome) with their per-roll `ResultChartOutcome` bands — all via `get_or_create` on natural keys (idempotent). #2707 also fixed an inverted difficulty gradient in the seeded chart content: `rank_difference = roller_rank - target_rank` was always the engine's convention (the field's own `help_text` said so), but the bands attached to each value had the gradient backwards — an Expert roller against a Trivial target succeeded only 15% of the time pre-fix, an Incompetent roller against an Expert-level target 80%. Nothing had asserted chart direction for the life of the project; `integration_tests/fuzz/test_band_and_slide_properties.py` now guards it. The checks spine is the **single authority** for the global resolution charts/outcomes: the magic cluster's `_seed_endure_hallowed_ground_check()` calls `seed_check_resolution_tables()` rather than seeding its own `rank_difference=0` chart (which previously collided on the diff=0 key with contradictory bands). Values are initial sane defaults aligned with the integration-test setup (`PerformCheckTests` / the traits tests), not promoted verbatim from a single factory (Phase B #1221 makes them tunable). Registered as the `"checks"` cluster in `CLUSTER_SEEDERS` (seeded first). `test_playable_slice.py` proves a fresh `seed_dev_database()` resolves a factory character's check (against the seeded `flee` CheckType) to a real non-null `CheckOutcome`. | A fresh seeded DB resolves a real check to a real outcome — the check-resolution spine is provably playable, level-aware on both sides of a check, and direction-correct. |
| ✅ **3.10** — Character-creation world content + admin Game Setup hub (#1333). `src/world/seeds/character_creation.py` `seed_character_creation_dev()` seeds the CG-"world" content a fresh DB needs to run character creation: `Realm` ("Arx"), `StartingArea` ("Arx City", access_level=ALL), `Beginnings` ("Commoner" + allowed_species M2M), `Species` ("Human"), `Gender` (key `unspecified`), `TarotCard` ("The Fool", MAJOR/rank 0), `HeightBand`/`Build` (average), the 12 stat `Trait` rows, the two `Roster` rows ("Available"/"Active Characters"), and a `Path` ("The Wanderer", PROSPECT) — all via `get_or_create` (idempotent, never overwrites edits). Registered as the `"character_creation"` cluster, seeded last (after `magic`, which provides the gift/technique/resonance `finalize_character` picks). `test_playable_slice.py::TestSeededCharacterCreation` proves `finalize_character` runs end-to-end against a seeded-only DB; `test_idempotency.py::test_edited_cg_row_survives_reseed` proves non-overwrite. `seeded_models_by_cluster()` exposes a per-cluster inventory (one key per registered seeder) for the admin hub. The hub itself — `admin_game_setup` view + `admin/game_setup.html` — is a superuser-only landing page ("Welcome to a new Arx-based instance") with the clone→seed→tweak→export flow, a per-cluster content inventory with live row counts, and links to the Big Button, Export/Import, and the World authoring apps. The Big Button's post-seed redirect now lands on the hub. | A clone host seeds CG-world content in one click and has a wayfinding hub to configure their game; a fresh seeded DB can run character creation end-to-end. |

✅ **Check math, slice b (#4601 of #4551, ADR-4601-A)** — every point counts. Built here:
band positions for both sides of a check, the fractional rank difference, the slide toward the
next chart over the current chart's own outcomes (`world/checks/slide.py`, one d100 face plus a
fraction), the hopeless pin decided on own standing (`extra_standing` / `target_modifiers` on
`perform_check`, `level_opposition_points`), outcome guarantees capped at the chart's best
outcome, result text with ranks, numbers and band positions, the slid chart on the outcome
wheel, and the tuning dashboard's matchup (modifiers on either side, the pin) and slide table.
Journey: `integration_tests/test_every_point_counts_journeys.py`. The pin and its own-standing
plumbing were removed by slice 7 (below).

✅ **Check math, slice 7 (#4723 of #4551, ADR-4723-A)** - the owner reversed decision 3: big
effects make the impossible possible. Built here: `resolve_standing` picks the chart from both
sides' full totals, modifiers included, with no pin. Removed with it: `extra_standing` /
`target_modifiers`, `PendingActionResolution.extra_standing`, `ModifierBreakdown.standing_total`,
`OWN_STANDING_SOURCE_KINDS`, `level_opposition_points` / `OppositionPoints`,
`chart_is_impossible`, `CheckStanding`'s own-standing, `hopeless` and `pinned` fields, and the
tuning panel's Own standing, Hopeless and Pinned rows. Kept: the slide, charts -7 and -8, the
Impossible listing at the current total, guarantees capped at the landed chart's best outcome,
the light taper. Journey: `integration_tests/test_every_point_counts_journeys.py` (a crowd of
buffs lifts a character from chart -8 onto chart -2; too few leave her on chart -8 with no
Success band).

✅ **Check math, slice 9, the vow size step (#4747 of #4551, ADR-4747-A)** - built here:
`ConditionInstance.modifier_vow_level` and `modifier_vow_tenths`, stamped at cast by
`caster_vow_step` when the caster's first engaged vow (or its sub-role or anchor) has a
`CovenantRoleTechniqueSpecialty` for one of the technique's functions; the level is her vow
thread's rung (`thread_rung`, whole steps of 10 levels; the "shown level" before #5091), uncapped by the buff's own level, and the tenths are the row's
`multiplier_tenths` (a secondary vow's scaled by its potency). Each sized modifier of the
instance adds (value(L, size + 1) minus value(L, size)) x tenths / 10, rounded half up, as an
untapered `vow_part` on the check lane, the opponent path and the stat lane. Every amount is
data; only the one-size-up shape is code. Points only: #4551 section 5.4's outcome floors and ceilings were dropped
by the owner on 2026-10-27. Journey: `integration_tests/test_vow_size_step_journeys.py`.

✅ **Check math, slice 8, the stat lane (#4726 of #4551, ADR-4726-A)** - built here:
`ModifierLane.STAT`; `TraitHandler._get_stat_modifier` totals a stat target's CHARACTER,
EQUIPMENT (`modifier_target_contributions`, shared with the check seam) and CONDITION
(`condition_target_contributions`) contributions as a tapered `ModifierBreakdown`, so a sized
technique buff or distinction effect on a stat reads the stat lane's table and a pile of one kind
tapers, wherever the stat is read (checks, fatigue, stamina, carrying capacity, scandal, the
sheet). The table and taper rows load only when needed (the #552 hot path runs the same queries
as before). Example stat-lane rows in the `modifier_values` seed cluster equal the check lane's
(1 check point per stored stat unit). Journey:
`integration_tests/test_stat_buffs_valued_and_tapered_journeys.py`.

✅ **Check math, slice c1 (#4594 of #4551, ADR-4594-A)** — the tuning-curve design pass 2F asked
for is spec #4551. Built here: modifiers carry a level and a size (`ModifierSize`); the
`ModifierValue` table, `ModifierLevelBaseline` and `ModifierTaper` rows (one lane column, check
lane only so far) with admin pages and Required content entries; the light taper by kind in
`ModifierBreakdown` (7/8, floor 2/3, own standing and the vow part outside it); technique buffs as
the first sized source (`TechniqueAppliedCondition.modifier_size`, `CastPowerLevel`,
`CastOutcomeLevelShift`, the admin size check); a modifier pile on the tuning dashboard; example
rows in the `modifier_values` seed cluster. Still open in #4551: result-chart repair and the
impossible charts (slice a), the slide and hopeless rule (slice b), items, distinctions, scene
modifiers and every other lane (rest of slice c), the vow size shift (slice d).

✅ **Check math, slice c, worn items (#4628 of #4551, ADR-4628-A)** — worn items are the second
sized source on the check lane. Built: the item level rows (`QualityTier.modifier_level`, editable
in the tier list, example levels in the provisioning seed, a Required content entry) and an
authored size on `ItemCheckModifier` (Paramount refused). A worn item's sized check modifier counts
at the quality-tier level of the best worn instance of its template and reads the shared value
table through `ValueTable.signed_value`; unsized rows stay flat and still taper. Crafted modifiers
are one EQUIPMENT contribution per worn piece, so they taper as a pile; the equipment walk's
covenant role, covenant level and vow stat scaling terms ride untapered as `vow_part`. Deferred,
with reasons in the ADR: sizing crafted recipe modifiers and accents (generic-target sources read
by every lane), the walk's thread passives, and fashion. Journey:
`integration_tests/test_worn_items_on_checks_journeys.py`.

✅ **Check math, slice c, distinctions and scene surroundings (#4638 of #4551, ADR-4638-A)**: the
third and fourth sized sources on the check lane. Built: an authored size on `DistinctionEffect`
and an authored level and size on `SceneCheckModifier` (Paramount refused; surroundings take both
or neither), on the distinction's effect inline and a new surroundings inline on the scene admin.
A sized distinction effect counts at its holder's level (`CharacterSheet.current_level`), scaled
by rank the way its authored value scales (replaced by #4660: rank now steps the size, see
below), with amplification and immunity applied on top; sized
surroundings count at their own level. Distinctions stay in the CHARACTER kind and taper with the
achievement-reward and form-profile rows on that path, which stay flat. Unsized rows stay flat and
still taper. The value-table Required content entry names every sized source. Still open in
#4551: the other lanes, crafted modifiers and walk passives (see ADR-4628-A), and the vow size
shift (slice d). Journey: `integration_tests/test_distinctions_and_surroundings_on_checks_journeys.py`.

✅ **Check math, slice 6, distinction ranks step the size (#4660 of #4551, ADR-4660-A)**: rank no
longer multiplies a sized distinction effect on checks. Built: `DistinctionEffectRankSize`, one
row per effect and rank (rank 2 or more, at most `max_rank`, Paramount refused), authored as an
inline on the distinction effect admin page. An effect's size at a rank is the highest authored
row at or below it, else its `modifier_size`; so one distinction can step one effect Minor,
Minor, Large while another stays flat. Unsized effects still follow `value_per_rank` /
`scaling_values`. Same journey file.

✅ **Check math, rank means level (#5093, ADR-5093; supersedes ADR-0166's five points a level and
amends ADR-4594-A)**: a check rank is the level someone is acting at, and every number that feeds
a check or a level-driven rule reads rows. Built here, as one PR:
- The rank ladder is the CHECK lane's `ModifierLevelBaseline`, plus the tier rows since #6080 (one row per level, 1 to 30, seeded
  18 + 8 per level); `CheckRank.min_points` is gone and the rows keep only the rank and its name.
  One level's width is the gap between two baselines (`level_width`).
- A modifier's value is its size's `ModifierSizeFraction` times one level's width at the level it
  applies at; `ModifierValue` rows are overrides. The stat, to-hit, damage and partial protection
  lanes got baselines and fractions of their own, and the vow step is the gap between two sizes'
  fractions times the width at the vow thread's rung.
- Level on both sides: `CheckScaleConfig.level_share` (0.5) times the level's baseline on the
  roller's side, an NPC opposing with its level's baseline, a debuff lowering it by its derived
  value, and a player character who is the obstacle counting as her full check total.
- About 45 authored point difficulties became `*_level` columns, and the per-step ones became
  `*_tenths` columns, with their data carried across in expand, convert and contract migrations
  (migrations 0416 to 0424 for the bulk of them).
- A vow perk and vow power read only the holder's vow thread, sized as a buff; thread
  survivability still sums every thread.
- One development cost curve, `DevelopmentCostConfig` (100 for a band at level 1, 150 percent a
  band), replaced four copies of `(N - 9) x 100`; a thread still multiplies it by its kind.
- Pools and caps (anima, the soul tether cap, the Hollow maximum, the outfit trickle, techniques
  per gift, the rung effects) read per-level baseline rows on their own lanes, and fatigue
  capacity reads a `FatigueConfig` row plus a level bonus lane.
- Tier jumps: `LevelTier` rows (levels 3 at 0 points, 6, 11, 16, 21 and 26 at 24) add points in
  full to a character's level term, an NPC's opposition and every difficulty level, and the rank
  ladder ran past rank 30 so a level-6 character stood four ranks above a level-5 NPC. Since
  #6080 (ADR-6080) the ranks rise by the same points, and that gap is one rank.
- A read-only Scaling settings panel on the Tuning dashboard lists every one of these numbers.
Journey: `integration_tests/test_rank_means_level_journeys.py`. Authoring, not open: the rank
names, tier rows, size fractions, cost growth and per-level pool rows are staff-tuned from the
seeded starting values.

✅ **Phase B (#1221)** — "makes them tunable," referenced at 3.9 above, has shipped: admin-hosted
Game Tuning (`/admin/_tuning/`) and Game Ops (`/admin/_ops/`) dashboards, plus a superuser
content-repo load surface (#1220). See [docs/systems/tuning.md](../systems/tuning.md) and
`docs/adr/0093-admin-hosted-tuning-dashboard-htmx-without-unfold.md`.

### Phase 3 not in scope

- Production seed strategy. The dev seed is the foundation; production data lives in production's DB.
- Migration strategy for evolving seed defaults. Existing rows keep their values per agreed semantics.
- Frontend onboarding flow (how does a new clone host configure the admin?). UI work; downstream of this phase.

---

## What this work unlocks

Once Phase 3 lands:

- **Anyone can run an Arx clone.** `git clone && uv sync && arx manage migrate && arx seed dev` produces a playable game.
- **Every L1 user story is regression-tested.** Pipeline tests run in CI, catching breaks at the integration layer.
- **Backend gaps are discoverable.** When Phase C exposed "we can't write this test because the service doesn't exist," that became the next backend spec list. The same pattern continues.
- **The eventual config-admin UI has a data shape to expose.** The seed layer already knows what's tunable — the UI just surfaces it.
- **UI work becomes additive.** No more "we need UI to make this real" — every backend system is provably real before any UI ships.

## Tracking

Each phase task should land as its own PR, against this roadmap doc. Update the table cells with status markers (✅ done, 🟡 in progress, ❌ blocked) as work progresses. The audit doc (`docs/audits/2026-04-26-seed-and-integration-coverage-audit.md`) is the static record of where things stood at the start; this roadmap is the running record of execution.
