# Clash Implementation Plan

> Historical plan. Since #5347 (ADR-5347-B) the clash tilt was removed (`clash.affinity_tilt` and `ClashConfig.affinity_tilt_coefficient`; it never reached a roll). Each affinity's edge over the one it beats is now an additive power term on casts and heals and a modifier on defence rolls (`world/magic/services/edges.py`); `AffinityInteraction` still serves the resonance environment.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Clash mechanic — multi-round contested struggles in combat across five flavors (Clash, Suppress, Break Free, Ward, Break), with anima-Strain as the lever.

**Architecture:** A `Clash` model (discriminator over four meter shapes) lives in `world/combat`. Each round, PC contributions run through the existing `use_technique` cast pipeline in "clash-commit mode" (a custom `resolve_fn` that captures the `CheckOutcome` instead of applying damage), convert to progress deltas, aggregate, and move a meter; threshold crossings resolve through authored consequence pools. `resolve_round` gains a clash post-pass mirroring the existing `_resolve_declared_challenges` post-pass. The new Strain mechanism is built general but consumed only by Clash in this plan.

**Tech Stack:** Django / Evennia, PostgreSQL, `SharedMemoryModel`, FactoryBoy, DRF. Source spec: `docs/architecture/clash-design.md`.

---

## Conventions for every task

- **TDD.** Every task: write the failing test → run it, confirm red → implement minimally → run it, confirm green → commit. Use the `superpowers:test-driven-development` discipline.
- **Tests:** `arx test` only. Targeted form: `arx test world.combat.tests.test_clash_models -k test_name`. Never `pytest`, never `python -m`.
- **Migrations:** every model-adding task generates its own migration **in the same commit** — the `check-migrations` pre-commit hook rejects a commit that adds/changes a model without its migration. Run `arx manage makemigrations combat` (and `magic` / `conditions` where the task touches those apps) and `arx manage migrate` within the task; uses the project's custom `makemigrations`.
- **Models:** all concrete models subclass `SharedMemoryModel` (`from evennia.utils.idmapper.models import SharedMemoryModel`). No `JSONField`. No `Meta.ordering` unless sequential. Constants/TextChoices go in `src/world/combat/constants.py`.
- **Type annotations:** annotate all new functions (args + returns). Run `ruff check` on touched files; the pre-commit hook enforces ANN rules.
- **Combat is flat-file:** models → `src/world/combat/models.py`, services → `src/world/combat/services/`, types/dataclasses → `src/world/combat/types.py`, constants → `src/world/combat/constants.py`, factories → `src/world/combat/factories.py`, serializers → `src/world/combat/serializers.py`, admin → `src/world/combat/admin.py`. Tests are flat files in `src/world/combat/tests/test_clash_*.py` — there is **no** `tests/integration/` subdir.
- **Commits:** one per task, present-tense conventional style (`feat(clash): ...`, `test(clash): ...`). Stage only the files the task touches — never `git add -A`.
- **Branch:** `clash-design` (already created; spec + positioning notes already committed there).
- **Pattern references** below point to exact `file:line` from the codebase map — open them and mirror the pattern rather than inventing a new one.

## File structure

| File | Responsibility | Phase |
|---|---|---|
| `src/world/combat/constants.py` | `ClashFlavor`, `LockPcRole`, `ClashStatus`, `ClashResolution`, `ClashActionSlot` TextChoices | 1 |
| `src/world/combat/models.py` | `Clash`, `ClashRound`, `ClashContribution`, `StrainConfig`, `ClashConfig`; new fields on `ThreatPoolEntry`, `ComboDefinition` | 1, 6 |
| `src/world/magic/models/techniques.py` | new `Technique.clash_capable` field | 1 |
| `src/world/combat/factories.py` | factories for the new models + configs | 1 |
| `src/world/combat/admin.py` | admin registration for the new models | 1 |
| `src/world/combat/types.py` | `ClashContributionResult`, `ClashRoundResult`, `ClashResolutionResult` dataclasses | 2, 3 |
| `src/world/combat/clash.py` *(new flat file)* | clash service layer — strain conversion, clash-commit, per-round resolution, NPC contribution, affinity tilt, opportunity detection, resolution | 2–5 |
| `src/world/combat/services/` | `resolve_round` clash post-pass; `declare_action` clash-contribution path | 5, 7 |
| `src/world/combat/serializers.py` | clash-contribution declaration serializer; clash read serializers | 7 |
| `src/world/combat/tests/test_clash_*.py` | unit + integration tests | all |
| `src/integration_tests/game_content/clash.py` *(new)* | `ClashContent` seed factory | 8 |

A new flat file `src/world/combat/clash.py` holds the clash service layer — `services.py` is already ~2300 lines, so clash logic gets its own module rather than bloating it further. `resolve_round` (in `services.py`) imports from `clash.py`.

---

## Phase 1 — Core models, config, schema, factories, admin

Produces: the `Clash` / `ClashRound` / `ClashContribution` models, two config singletons, the new authored fields, all migrated and admin-registered. Testable via model unit tests.

### Task 1.1: Clash constants

**Files:** Modify `src/world/combat/constants.py`

- [ ] **Step 1: Write the failing test** — `src/world/combat/tests/test_clash_models.py` (new file)

```python
from django.test import TestCase
from world.combat.constants import ClashFlavor, LockPcRole, ClashStatus, ClashResolution, ClashActionSlot


class ClashConstantsTests(TestCase):
    def test_flavors_present(self):
        self.assertEqual(
            set(ClashFlavor.values), {"CLASH", "LOCK", "WARD", "BREAK"}
        )

    def test_lock_roles_present(self):
        self.assertEqual(set(LockPcRole.values), {"SUSTAINING", "ESCAPING"})

    def test_status_and_slots(self):
        self.assertEqual(set(ClashStatus.values), {"ACTIVE", "RESOLVED"})
        self.assertEqual(set(ClashActionSlot.values), {"FOCUSED", "PASSIVE"})

    def test_resolution_tiers(self):
        self.assertEqual(
            set(ClashResolution.values),
            {"PC_DECISIVE", "PC_MARGINAL", "MUTUAL", "NPC_MARGINAL", "NPC_DECISIVE", "ABANDONED"},
        )
```

- [ ] **Step 2: Run, confirm red** — `arx test world.combat.tests.test_clash_models -k ClashConstants` → `ImportError`.
- [ ] **Step 3: Implement** — add the five `models.TextChoices` classes to `constants.py`. `ClashResolution` is the superset enum (§7 of spec): `PC_DECISIVE`, `PC_MARGINAL`, `MUTUAL`, `NPC_MARGINAL`, `NPC_DECISIVE`, plus `ABANDONED` for `BREAK`.
- [ ] **Step 4: Run, confirm green.**
- [ ] **Step 5: Commit** — `feat(clash): add clash constants`.

### Task 1.2: StrainConfig and ClashConfig singletons

**Files:** Modify `src/world/combat/models.py`, `src/world/combat/factories.py`

Mirror `CorruptionConfig` (`src/world/magic/models/corruption_config.py:7`) — `SharedMemoryModel`, `updated_at = auto_now`, nullable `updated_by` FK to `accounts.AccountDB`.

- [ ] **Step 1: Write the failing test** — append to `test_clash_models.py`:

```python
from world.combat.models import StrainConfig, ClashConfig


class ClashConfigTests(TestCase):
    def test_strain_config_singleton_defaults(self):
        cfg, _ = StrainConfig.objects.get_or_create(pk=1)
        # diminishing-returns curve knobs + per-anima base conversion
        self.assertGreater(cfg.conversion_base, 0)
        self.assertGreaterEqual(cfg.diminishing_step, 1)

    def test_clash_config_singleton_defaults(self):
        cfg, _ = ClashConfig.objects.get_or_create(pk=1)
        self.assertGreater(cfg.affinity_tilt_coefficient, 0)
        self.assertGreater(cfg.passive_anima_cap, 0)
        # tier->delta knobs
        self.assertEqual(cfg.delta_great_success, 2)
```

- [ ] **Step 2: Run, confirm red.**
- [ ] **Step 3: Implement** — `StrainConfig` (anima→modifier curve: `conversion_base`, `diminishing_step`, `diminishing_floor`) and `ClashConfig` (`affinity_tilt_coefficient` Decimal, `passive_anima_cap` int, tier→delta fields `delta_critical_success`/`delta_great_success`/`delta_success`/`delta_partial`/`delta_failure`/`delta_botch`, `max_round_cap` for `CLASH`). Defaults chosen so the §1 tier→delta table holds (`+3/+2/+1/0/−1/−2`). Add a getter `get_clash_config()` / `get_strain_config()` using `get_or_create(pk=1)` (mirror `get_resonance_environment_config`).
- [ ] **Step 4: makemigrations + migrate + run green** — `arx manage makemigrations combat`, `arx manage migrate`, then run the config tests green.
- [ ] **Step 5: Commit** — `feat(clash): add StrainConfig and ClashConfig singletons`.

> **Migration handling (corrected during execution):** the `check-migrations` pre-commit hook rejects any commit that adds a model without its migration, so migrations **cannot** be consolidated. Each of Tasks 1.2–1.5 runs `arx manage makemigrations combat` (+ `magic`/`conditions` where it touches those apps) and `arx manage migrate` within the task, commits the migration file alongside the model, and runs its tests green within the task. Task 1.6 is therefore a migration-consistency + regression checkpoint (confirm `makemigrations` reports "no changes", run the Phase-1 suites), not the place migrations are first generated.

### Task 1.3: The `Clash` model

**Files:** Modify `src/world/combat/models.py`

Mirror the `Thread` discriminator pattern (`src/world/magic/models/threads.py:266–610`) — discriminator field + `clean()` + per-kind `CheckConstraint`s.

- [ ] **Step 1: Write the failing test** — append to `test_clash_models.py`: tests for (a) a valid `CLASH` row, (b) `lock_pc_role` required when `flavor=LOCK` and rejected otherwise (via `full_clean()`), (c) `status` defaults to `ACTIVE`.

- [ ] **Step 2: Run, confirm red.**
- [ ] **Step 3: Implement** the `Clash` model:
  - FKs: `encounter` → `CombatEncounter` (CASCADE, `related_name="clashes"`), `npc_opponent` → `CombatOpponent` (PROTECT), `initiator` → `character_sheets.CharacterSheet` (SET_NULL, null/blank), `resolution_consequence_pool` → `actions.ConsequencePool` (PROTECT), `per_round_consequence_pool` → `actions.ConsequencePool` (PROTECT, null/blank)
  - Fields: `flavor` (ClashFlavor), `lock_pc_role` (LockPcRole, null/blank), `progress` (IntegerField, default 0), `pc_win_threshold` (IntegerField), `npc_win_threshold` (IntegerField, null/blank), `status` (ClashStatus, default ACTIVE), `started_round` (PositiveIntegerField), `resolved_round` (PositiveIntegerField, null/blank), `resolution` (ClashResolution, null/blank), `ward_ends_on_round` (PositiveIntegerField, null/blank — WARD only)
  - `clean()`: `lock_pc_role` non-null iff `flavor == LOCK`; `npc_win_threshold` non-null iff `flavor == CLASH`; `ward_ends_on_round` non-null iff `flavor == WARD`.
  - `CheckConstraint`s mirroring the `Thread` pattern for the same three flavor/field couplings.
- [ ] **Step 4: makemigrations + migrate + run green** — `arx manage makemigrations combat magic conditions`, `arx manage migrate`, then run this task's tests and confirm green. Commit the migration file alongside the model in Step 5.
- [ ] **Step 5: Commit** — `feat(clash): add Clash model`.

### Task 1.4: `ClashRound` model

**Files:** Modify `src/world/combat/models.py`

- [ ] **Step 1: Write the failing test** — round row with `clash` FK, `round_number`, deltas; `UniqueConstraint(clash, round_number)`.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `ClashRound`: `clash` FK (CASCADE, `related_name="rounds"`), `round_number` (PositiveIntegerField), `pc_progress_delta` (IntegerField), `npc_progress_delta` (IntegerField), `progress_after` (IntegerField), `UniqueConstraint(clash, round_number)`.
- [ ] **Step 4: makemigrations + migrate + run green** — `arx manage makemigrations combat magic conditions`, `arx manage migrate`, then run this task's tests and confirm green. Commit the migration file alongside the model in Step 5.
- [ ] **Step 5: Commit** — `feat(clash): add ClashRound model`.

### Task 1.5: `ClashContribution` model + schema additions

**Files:** Modify `src/world/combat/models.py`, `src/world/magic/models/techniques.py`

- [ ] **Step 1: Write the failing test** — contribution row; the `UniqueConstraint(clash_round, character)` rejects a second contribution from the same PC in one round.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement:**
  - `ClashContribution`: `clash_round` FK (CASCADE, `related_name="contributions"`), `character` FK → `character_sheets.CharacterSheet` (CASCADE), `action_slot` (ClashActionSlot), `anima_committed` (PositiveIntegerField), `technique` FK → `magic.Technique` (SET_NULL, null/blank, `related_name="+"`), `check_outcome` FK → `traits.CheckOutcome` (PROTECT), `progress_delta` (IntegerField), `was_overburn` (BooleanField, default False), `was_audere` (BooleanField, default False), `soulfray_severity_accrued` (PositiveIntegerField, default 0). `UniqueConstraint(clash_round, character)`.
  - `ThreatPoolEntry` new fields: `clash_capable` (BooleanField, default False), `is_sustained_attack` (BooleanField, default False), `sustained_duration_rounds` (PositiveIntegerField, null/blank), `is_lock_applying` (BooleanField, default False), `clash_break_free_force` (PositiveIntegerField, null/blank), `clash_npc_pressure` (PositiveIntegerField, null/blank — the NPC per-round push for CLASH/WARD/LOCK), `clash_resolution_pool` FK → `actions.ConsequencePool` (PROTECT, null/blank), `clash_per_round_pool` FK → `actions.ConsequencePool` (PROTECT, null/blank).
  - `CombatOpponent` new fields: `barrier_strength` (PositiveIntegerField, null/blank — BREAK threshold source), `barrier_break_pool` FK → `actions.ConsequencePool` (PROTECT, null/blank).
  - `ComboDefinition` new field (used Phase 6): `required_clash_flavor` (CharField, ClashFlavor choices, null/blank), `required_clash_window_condition` FK → `conditions.ConditionTemplate` (PROTECT, null/blank, `related_name="+"`).
  - `Technique` new field: `clash_capable` (BooleanField, default False) — in `src/world/magic/models/techniques.py`.
  - `magic.Technique` lock-applying is *derived* (a technique whose `applied_conditions` includes a lock-type condition) — no new flag; add a `is_lock_applying` property on `Technique` that checks for an applied condition flagged lock-type. The lock-type marker: add `is_clash_lock` (BooleanField, default False) to `ConditionTemplate` (`src/world/conditions/models.py`) + a `clash_lock_strength` (PositiveIntegerField, null/blank) on `ConditionTemplate` for the LOCK `MAX` threshold.
- [ ] **Step 4: makemigrations + migrate + run green** — `arx manage makemigrations combat magic conditions`, `arx manage migrate`, then run this task's tests and confirm green. Commit the migration file alongside the model in Step 5.
- [ ] **Step 5: Commit** — `feat(clash): add ClashContribution and clash schema fields`.

### Task 1.6: Migration-consistency + regression checkpoint

Migrations are generated within Tasks 1.2–1.5 (see the corrected migration note above). This task is the checkpoint that confirms the schema is consistent and nothing regressed.

- [ ] **Step 1:** `arx manage makemigrations combat magic conditions --check --dry-run` — confirm it reports **no changes** (every model edit already has its migration). If it reports changes, a prior task missed a migration — generate it and commit `fix(clash): missing migration for <model>`.
- [ ] **Step 2:** `arx manage migrate` — confirm all migrations apply cleanly on the dev DB.
- [ ] **Step 3:** `arx test world.combat.tests.test_clash_models` — all Phase-1 model tests pass.
- [ ] **Step 4:** `arx test world.combat world.magic.tests.test_models world.conditions` — confirm no regressions from the schema additions.
- [ ] **Step 5:** No code change expected; if Step 1 surfaced a missing migration, that fix is the commit. Otherwise this task produces no commit — record the checkpoint result in the task report.

### Task 1.7: Factories and admin

**Files:** Modify `src/world/combat/factories.py`, `src/world/combat/admin.py`

- [ ] **Step 1: Write the failing test** — `test_clash_models.py`: build each factory and assert a valid persisted row (`full_clean()` passes).
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `StrainConfigFactory` / `ClashConfigFactory` (`django_get_or_create = ("pk",)`, `pk = 1` — mirror `CorruptionConfigFactory`), `ClashFactory` (+ per-flavor variants `LockClashFactory`, `WardClashFactory`, `BreakClashFactory`), `ClashRoundFactory`, `ClashContributionFactory`. Register `Clash` (with `ClashRoundInline`), `ClashRound` (with `ClashContributionInline`), `StrainConfig`, `ClashConfig` in admin — mirror `CombatPullAdmin` + `CombatPullResolvedEffectInline`.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): factories and admin for clash models`.

---

## Phase 2 — Strain mechanism + clash-commit

Produces: the Strain anima→modifier conversion, and a `commit_to_clash` function that runs a contribution through `use_technique` and returns a `ClashContributionResult`. Testable via service tests.

### Task 2.1: Strain conversion

**Files:** Create `src/world/combat/clash.py`; modify `src/world/combat/types.py`

- [ ] **Step 1: Write the failing test** — `src/world/combat/tests/test_clash_strain.py` (new): with a `StrainConfig`, `strain_to_modifier(anima_committed, config)` returns a check modifier that (a) rises with committed anima, (b) shows diminishing returns (the marginal modifier of the 20th anima point < that of the 1st).
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `strain_to_modifier(*, anima_committed: int, config: StrainConfig) -> int` in `clash.py` — a diminishing-returns curve driven by `conversion_base` / `diminishing_step` / `diminishing_floor`. Pure function, no DB writes.
- [ ] **Step 4: green** — `arx test world.combat.tests.test_clash_strain`.
- [ ] **Step 5: Commit** — `feat(clash): strain anima-to-modifier conversion`.

### Task 2.2: tier→delta mapping

**Files:** Modify `src/world/combat/clash.py`

- [ ] **Step 1: Write the failing test** — `outcome_to_delta(check_outcome, config)` maps `CheckOutcome.success_level` bands to deltas per the `ClashConfig` knobs (`+3/+2/+1/0/−1/−2`).
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `outcome_to_delta(*, check_outcome: CheckOutcome, config: ClashConfig) -> int` — band the `success_level` using the six-band model that matches `ClashConfig`'s six `delta_*` fields: `>= 3` → `delta_critical_success`; `== 2` → `delta_great_success`; `== 1` → `delta_success`; `== 0` → `delta_partial`; `== -1` → `delta_failure`; `<= -2` → `delta_botch`. (Distinct from the Soulfray service's four-band helper, which lacks a "great" tier and merges failure/botch.)
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): check-outcome to progress-delta mapping`.

### Task 2.3: `commit_to_clash` via the cast pipeline

**Files:** Modify `src/world/combat/clash.py`, `src/world/combat/types.py`

The hook (per the codebase map): `use_technique` calls `resolve_fn()` and stores its opaque result; everything else (anima, Soulfray, events, corruption) is orchestrator-owned. Clash-commit passes a `resolve_fn` that performs the contribution's check and returns the `CheckResult` — no damage, no condition application.

- [ ] **Step 1: Write the failing test** — `test_clash_commit.py` (new): a character with a technique and anima commits to a `CLASH`; assert the returned `ClashContributionResult` carries a `check_outcome`, a `progress_delta`, `anima_committed`, and `was_overburn`/`was_audere` reflecting the `TechniqueUseResult`. Use `CharacterAnimaFactory`, `TechniqueFactory`, `ClashFactory`.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement:**
  - `ClashContributionResult` dataclass in `types.py`: `check_outcome`, `progress_delta`, `anima_committed`, `was_overburn`, `was_audere`, `soulfray_severity_accrued`, `technique_use_result`.
  - `commit_to_clash(*, character, technique, clash, strain_commitment, action_slot, config_clash, config_strain) -> ClashContributionResult` in `clash.py`:
    - Build a clash `resolve_fn` that calls `perform_check(character, check_type, target_difficulty, extra_modifiers=strain_to_modifier(...))` and returns the `CheckResult` (no effect application). The `check_type` comes from `technique.action_template`.
    - Call `use_technique(character=..., technique=..., resolve_fn=clash_resolve_fn, ...)`. The `strain_commitment` overrides cost: pass it so total anima drawn = `effective_cost` + strain. (Per the spec's plan-phase open item — implement as: `use_technique` gains an optional `strain_commitment: int = 0` kwarg that `calculate_effective_anima_cost` adds after the `max(...)` floor. Make that small additive change in `world/magic/services/techniques.py`; existing callers default to 0 and are unaffected — verify existing `test_use_technique.py` still passes.)
    - **Search-first:** `techniques.py` is ~2300 lines. Before editing, locate `calculate_effective_anima_cost` (codebase map says line ~211) and the `use_technique` signature (line ~236) with Grep; thread `strain_commitment` from the `use_technique` signature through to the cost call.
    - Extract the `CheckResult` from `TechniqueUseResult.resolution_result`; map via `outcome_to_delta`; build and return `ClashContributionResult`.
- [ ] **Step 4: green** — `arx test world.combat.tests.test_clash_commit`; then `arx test world.magic.tests.test_use_technique` to confirm the `strain_commitment` kwarg is non-breaking.
- [ ] **Step 5: Commit** — `feat(clash): commit_to_clash routes a contribution through use_technique`.

---

## Phase 3 — Per-round resolution engine (flavor-agnostic)

Produces: aggregation, NPC contribution, affinity tilt, meter update, threshold detection. Testable via service tests with hand-built `Clash` rows.

### Task 3.1: NPC per-round contribution

**Files:** Modify `src/world/combat/clash.py`

- [ ] **Step 1: Write the failing test** — `test_clash_resolution.py` (new): `npc_round_contribution(clash, round_number)` returns the NPC delta — for `CLASH`/`WARD`/`LOCK` derived from `clash.npc_opponent` threat data + boss phase, for `BREAK` returns 0.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `npc_round_contribution(*, clash, round_number) -> int` — `BREAK` → 0; `WARD` → the sustained attack's per-round pressure; `CLASH` → threat-pattern attack power + boss-phase modifier + small variance; `LOCK` → the authored break-free / maintenance force. Pull authored values from `ThreatPoolEntry.clash_npc_pressure` / `clash_break_free_force` / `CombatOpponent` boss phase. **Before inventing the variance roll:** Grep `world/combat/services/` for how `_resolve_npc_action` / NPC damage already applies variance — reuse that convention rather than a new RNG pattern.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): NPC per-round contribution`.

### Task 3.2: Affinity tilt

**Files:** Modify `src/world/combat/clash.py`

- [ ] **Step 1: Write the failing test** — `affinity_tilt(contributor_technique, npc_attack_affinity, config)` returns a positive modifier when the contributor's affinity dominates per the RPS cycle, negative when dominated, `0` for same-affinity and for affinity-less attacks. Use `AffinityFactory` / `AffinityInteractionFactory`; call `AffinityInteraction.objects.clear_cache()` in `setUp`.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `affinity_tilt(*, contributor_technique, npc_attack_affinity, config: ClashConfig) -> int` — look up `AffinityInteraction.objects.interaction_for(tech_affinity, npc_affinity)`; `ALIGNED` diagonal or no row → 0; `OPPOSED` → `severity_multiplier × config.affinity_tilt_coefficient`, signed by which side the RPS cycle favors. Per-contributor.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): per-contributor affinity tilt`.

### Task 3.3: Round aggregation + meter update

**Files:** Modify `src/world/combat/clash.py`, `src/world/combat/types.py`

- [ ] **Step 1: Write the failing test** — given a list of `ClashContributionResult`s + an NPC delta, `aggregate_clash_round(clash, round_number, pc_results, npc_delta)` writes one `ClashRound` and one `ClashContribution` per PC, sums PC deltas, applies the NPC delta with the correct sign per flavor, updates `clash.progress`, and returns a `ClashRoundResult`.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `aggregate_clash_round(...)` — atomic; write `ClashRound` (`pc_progress_delta`, `npc_progress_delta`, `progress_after`) + `ClashContribution` rows; update and save `clash.progress`. Sign convention per flavor: `CLASH` PC delta positive / NPC negative; `LOCK` per `lock_pc_role`; `WARD`/`BREAK` PC positive, NPC pressure as defined in §3 of the spec.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): per-round aggregation and meter update`.

### Task 3.4: Threshold detection

**Files:** Modify `src/world/combat/clash.py`

- [ ] **Step 1: Write the failing test** — `check_clash_threshold(clash)` returns a `ClashResolution` (or `None` for ongoing): meter past `pc_win_threshold` → decisive/marginal by overshoot magnitude; `CLASH` max-round cap → `MUTUAL`; `WARD` past `ward_ends_on_round` → endurance band; `BREAK` at threshold → `PC_DECISIVE`/`PC_MARGINAL`.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `check_clash_threshold(*, clash, config: ClashConfig) -> ClashResolution | None` — pure read; decisive-vs-marginal from overshoot at the crossing.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): threshold and resolution-tier detection`.

---

## Phase 4 — Resolution + consequence pools

Produces: firing the resolution + per-round consequence pools, producing window-state conditions. Testable via service tests.

### Task 4.1: Per-round consequence pool firing

**Files:** Modify `src/world/combat/clash.py`

- [ ] **Step 1: Write the failing test** — when a `Clash` has a `per_round_consequence_pool`, `fire_clash_per_round(clash, clash_round)` selects a consequence by meter band and applies its effects (assert via a pool with a known `ADD_PROPERTY` / `DEAL_DAMAGE` effect).
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `fire_clash_per_round(...)` — band the current `progress`, select within the pool (reuse `select_consequence_from_result` / the weighted-selection helpers in `src/world/checks/consequence_resolution.py`), apply effects via `apply_all_effects` (`src/world/mechanics/effect_handlers.py`). No-op when the pool is null.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): per-round consequence pool firing`.

### Task 4.2: Resolution + window-state

**Files:** Modify `src/world/combat/clash.py`, `src/world/combat/types.py`

- [ ] **Step 1: Write the failing test** — `resolve_clash(clash, resolution)` sets `status=RESOLVED`, `resolution`, `resolved_round`; fires `resolution_consequence_pool` keyed on the tier; a won Suppress applies the "boss held" `ConditionInstance`, a won `BREAK` the "barrier down" condition (assert the `ConditionInstance` exists on the opponent).
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `resolve_clash(*, clash, resolution) -> ClashResolutionResult` — atomic; mark resolved; select the resolution-pool consequence by `resolution` tier; `apply_all_effects`. Window-state conditions are authored as `APPLY_CONDITION` effects in the resolution pool — no special-casing.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): clash resolution and consequence-pool firing`.

---

## Phase 5 — Opportunity detection + `resolve_round` orchestration

Produces: clash opportunities formed from declared/threat content, and the clash post-pass wired into `resolve_round`. Testable via round-orchestration tests.

### Task 5.1: Opportunity detection

**Files:** Modify `src/world/combat/clash.py`

- [ ] **Step 1: Write the failing test** — `detect_clash_opportunities(encounter, round_number)` forms a `Clash` for each: opposed clash-capable attacks → `CLASH`; a lock-applying technique landing → `LOCK`/SUSTAINING; a lock-applying threat entry → `LOCK`/ESCAPING; a sustained-attack threat entry → `WARD`; an opponent with `barrier_strength` → `BREAK`. One subtest per flavor.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `detect_clash_opportunities(*, encounter, round_number) -> list[Clash]` — inspect `CombatRoundAction` (declared `focused_action.clash_capable` / `is_lock_applying`) and `CombatOpponentAction` (`threat_entry` flags) and `CombatOpponent.barrier_strength`; create `Clash` rows with thresholds derived per §3/§7 (CLASH from attack power; LOCK from `ConditionTemplate.clash_lock_strength`; WARD from sustained pressure; BREAK from `barrier_strength`) and pools pulled from the triggering authored content.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): clash opportunity detection`.

### Task 5.2: Per-clash round driver

**Files:** Modify `src/world/combat/clash.py`

- [ ] **Step 1: Write the failing test** — `run_clash_round(clash, round_number, contributions)` (contributions = declared focused/passive clash actions) drives one round: `commit_to_clash` per contribution, `npc_round_contribution`, `affinity_tilt`, `aggregate_clash_round`, `fire_clash_per_round`, `check_clash_threshold` → `resolve_clash` if crossed. Assert the meter moved and a `ClashRound` exists.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `run_clash_round(...)` composing the Phase 2–4 functions. **Exhaustion handling (resolve explicitly — the spec leaves this open):** a round with zero PC contributions is not a special case for `CLASH` / `LOCK` / `WARD` — `npc_round_contribution` still moves the meter (NPC keeps pushing), which naturally drives toward an NPC-favored resolution; just run the normal flow with an empty PC-contribution list. `BREAK` *is* a special case (NPC contributes 0): track consecutive zero-contribution rounds on the `Clash`, and force-resolve as `ABANDONED` after `ClashConfig.break_abandon_idle_rounds` idle rounds (add that field to `ClashConfig` in Task 1.2) or when the encounter ends. Add an explicit test for both the `CLASH`-drifts-to-NPC-win case and the `BREAK`-abandoned case.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): per-clash round driver`.

### Task 5.3: `resolve_round` clash post-pass

**Files:** Modify `src/world/combat/services/`

- [ ] **Step 1: Write the failing test** — `test_clash_round_integration.py`: a full `resolve_round` with a declared clash contribution runs the clash post-pass; assert `RoundResolutionResult` carries clash outcomes and the meter advanced.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** — add a `_resolve_clashes(encounter, round_number, resolution_order)` post-pass in `services.py`, called right after `_resolve_declared_challenges` (line ~2199), mirroring that function's initiative-ordered structure. It detects new opportunities, gathers declared contributions, calls `run_clash_round` per active `Clash`. Add `clash_outcomes` to `RoundResolutionResult` (`types.py`).
- [ ] **Step 4: green** — `arx test world.combat.tests.test_clash_round_integration world.combat.tests.test_round_orchestrator`.
- [ ] **Step 5: Commit** — `feat(clash): wire clash post-pass into resolve_round`.

---

## Phase 6 — Combo integration

Produces: `ComboDefinition` clash-prerequisite enforcement. Testable via combo-eligibility tests.

### Task 6.1: Clash-prerequisite combo gating

**Files:** Modify `src/world/combat/services/` (`detect_available_combos` at line 1405)

- [ ] **Step 1: Write the failing test** — `test_clash_combo.py`: a `ComboDefinition` with `required_clash_window_condition` set is excluded from `detect_available_combos` unless the opponent carries that `ConditionInstance`; a combo with `required_clash_flavor` is gated on an active `Clash` of that flavor.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** — extend `detect_available_combos` with a clash-prerequisite filter: skip combos whose `required_clash_window_condition` is not an active `ConditionInstance` on an opponent, or whose `required_clash_flavor` has no active `Clash`. Keep it query-bounded (one prefetch of active conditions / clashes).
- [ ] **Step 4: green** — `arx test world.combat.tests.test_clash_combo world.combat.tests.test_combos`.
- [ ] **Step 5: Commit** — `feat(clash): clash-state combo prerequisites`.

---

## Phase 7 — Player-facing surface

Produces: PCs can declare clash contributions; clashes surface in the action list. Testable via declaration + serializer tests.

### Task 7.1: Declare a clash contribution

**Files:** Modify `src/world/combat/services/`, `src/world/combat/serializers.py`

- [ ] **Step 1: Write the failing test** — `test_clash_declare.py`: a service `declare_clash_contribution(participant, clash, action_slot, technique, strain_commitment)` records the intent (a `CombatRoundAction`-adjacent record or a dedicated `ClashContributionDeclaration` row — see note); one contribution per PC per round; passive `strain_commitment` capped at `ClashConfig.passive_anima_cap`.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** — add a lightweight `ClashContributionDeclaration` model (mirrors `RoundChallengeDeclaration` at `models.py:798` — `encounter`, `round_number`, `participant`, `clash`, `action_slot`, `technique`, `strain_commitment`; `UniqueConstraint(encounter, round_number, participant)`), its migration, the `declare_clash_contribution` service, and a `DeclareClashContributionSerializer`. `_resolve_clashes` (Task 5.3) reads these declarations and deletes them post-pass, exactly as `_resolve_declared_challenges` does.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): clash-contribution declaration`.

### Task 7.2: Surface clashes in the action list

**Files:** Modify `src/world/combat/services/` / the unified-actions integration point

- [ ] **Step 1: Write the failing test** — when a `Clash` is `ACTIVE` in a participant's encounter, `get_player_actions` (or the combat backend feeding it) includes a `COMBAT`-backend `PlayerAction` for committing/lending to that clash.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** — emit clash-contribution `PlayerAction` descriptors from the combat action backend for each `ACTIVE` clash. Route visibility through the existing POV-filtered seam (every PC in the encounter for v1).
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `feat(clash): surface clash contributions in the player action list`.

---

## Phase 8 — End-to-end integration tests + seed content

Produces: full-pipeline coverage and a reusable seed factory.

### Task 8.1: `ClashContent` seed factory

**Files:** Create `src/integration_tests/game_content/clash.py`

- [ ] **Step 1: Write the failing test** — `ClashContent.create_all()` returns clash-capable technique(s), a sustained-attack threat entry, a lock-applying technique + lock condition, an opponent barrier, per-flavor consequence pools, and a combo with a clash-window prerequisite.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** `ClashContent` as a static-method class mirroring `MagicContent` (`src/integration_tests/game_content/magic.py:106`) — idempotent (`get_or_create`), returns a result dataclass.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `test(clash): ClashContent seed factory`.

### Task 8.2: Per-flavor end-to-end tests

**Files:** Create `src/world/combat/tests/test_clash_flow.py`

- [ ] **Step 1: Write the tests** — one full-pipeline scenario per flavor (see spec §12): `CLASH` (opposed big attacks → meter → resolution → damage), Suppress (lock lands → sustain to MAX → "boss held" condition → a gated combo becomes eligible), Break Free (NPC lock → push to 0 → escape), `WARD` (sustained attack → endure the duration → per-round mitigation → endurance outcome), `BREAK` (barrier → breach → "barrier down" → combo eligible).
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** any glue gaps the scenarios expose; do not weaken assertions to pass.
- [ ] **Step 4: green** — `arx test world.combat.tests.test_clash_flow`.
- [ ] **Step 5: Commit** — `test(clash): per-flavor end-to-end integration tests`.

### Task 8.3: Cross-cutting Audere scenario

**Files:** Modify `src/world/combat/tests/test_clash_flow.py`

- [ ] **Step 1: Write the test** — a contributor overburns across rounds → Soulfray accrues → the Audere offer fires mid-clash → accepting wins the clash; assert a Mage Scar `PendingAlteration` was queued.
- [ ] **Step 2: red.**
- [ ] **Step 3: Implement** any glue gaps.
- [ ] **Step 4: green.**
- [ ] **Step 5: Commit** — `test(clash): Audere-during-clash end-to-end scenario`.

### Task 8.4: Full regression

- [ ] **Step 1:** `arx test world.combat world.magic world.mechanics world.conditions world.checks --keepdb`.
- [ ] **Step 2:** Fix any regressions (do not skip tests).
- [ ] **Step 3:** `echo "yes" | uv run arx test` — full suite, **no `--keepdb`** (fresh DB, matches CI; integration tests create `CombatNPC` typeclasses).
- [ ] **Step 4:** `ruff check .` on all touched files; resolve violations (refactor, do not blanket-`noqa`).
- [ ] **Step 5: Commit** any fixes — `fix(clash): resolve regressions from clash integration`.

### Task 8.5: Roadmap update

**Files:** Modify `docs/roadmap/combat.md`, `docs/roadmap/magic.md`

- [ ] **Step 1:** Update the "Clash of Wills" entry in `combat.md` from "undesigned" to shipped, documenting what was built.
- [ ] **Step 2:** Note the Strain mechanism in `magic.md` (built general, Clash-only consumer; regular-cast integration still deferred).
- [ ] **Step 3: Commit** — `docs(clash): mark Clash shipped in the roadmap`.

---

## Out of scope (do not build)

- Frontend / web UI for clash declaration and round visibility
- Authored game content beyond the test seed factory
- Positioning / zones (`docs/plans/2026-05-21-positioning-zones-design-notes.md`)
- The reactive-layer `TECHNIQUE_PRE_CAST` block/modify capability
- Fury (the control-lowering lever)
- Wiring Strain into ordinary non-clash technique casts

## Risks / watch-items for the executor

- **`use_technique` `strain_commitment` kwarg** (Task 2.3) touches a core, widely-called function. Keep it strictly additive (`= 0` default) and re-run `world.magic` tests in the same task.
- **Migration consolidation** (Task 1.6) spans three apps (`combat`, `magic`, `conditions`). Generate them together; review each for phantom Evennia migrations (the project's custom `makemigrations` guards this, but verify).
- **`resolve_round` is large and central** (Task 5.3). The clash post-pass must mirror `_resolve_declared_challenges` exactly — atomic, initiative-ordered, declarations deleted post-pass — and must not alter existing phases.
- **Combo eligibility query budget** (Task 6.1) — add the clash-prerequisite filter without introducing an N+1; prefetch active conditions/clashes once.
