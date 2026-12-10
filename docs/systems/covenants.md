# Covenants

Magically-empowered group oaths with roles, a per-covenant rank
ladder, and (as of #1165) a Mentor's Vow bond system for level-mismatched parties.

**Standing invariant:** `CovenantRole` = combat power (SWORD/SHIELD/CROWN blend
weights, speed_rank, Thread pulls). `CovenantRank` = administrative authority
(invite/kick/manage). These two axes are orthogonal — never re-merge them.

## Models

### Core covenant models

- **`CharacterCovenantRole`** — per-character membership row; `left_at IS NULL` =
  currently active. Fields include `covenant` FK, `covenant_role` FK, `engaged`
  boolean, `rank` FK → `CovenantRank`, `is_secondary` boolean (#2641 — see "Secondary
  vows" below), `standing` (`MembershipStanding.CORE`/`MINOR`, #2992 — see "Minor
  covenant membership" below), and `sworn_as` (#4208, ADR-4208): the **sworn face**,
  the `Persona` the vow was sworn under, one of the character's own and PRIMARY or
  ESTABLISHED (a temporary mask cannot swear; `clean()` and `services.resolve_sworn_face`
  both refuse a foreign or temporary face). Presentation only: the mechanics of the vow
  (engaged bonuses, COVENANT_ROLE thread pulls, command tiers, the Durance gate) stay
  keyed on the sheet. `add_member` and `assign_covenant_role` take `sworn_as`, the
  character's active persona when not given; a founder swears under the face worn at
  the founding; `change_role`'s replacement row keeps the face; the induction ritual
  reads the candidate's active persona when it fires (`RitualSessionParticipant` stays
  sheet-keyed). A row saved with no face named gets the primary (`save()`), so the
  column is NOT NULL; the three migrations 0212-0214 added it nullable, backfilled every
  existing vow to the primary face, then made it required. Readers: the sheet's
  covenant block follows the presented face (`docs/systems/character_sheets.md`, "Ties
  visibility"), `CharacterCovenantRoleSerializer.display_name` names the sworn face
  (never "Character #n"), and the telnet `sheet/covenant` section, self-only, marks a
  vow sworn under another of your own faces "(as Robert)".
- **`GearArchetypeCompatibility`** — **REMOVED in #4975** (slice 3 of #4844, migrations
  0365 and 0366). Formerly an existence-only join of `CovenantRole` x `GearArchetype`.
  Which gear works with a vow is now read from the character's `CombatStyle` (see "Gear
  compatibility through the combat style" below); migration 0365 carried each row onto a
  placeholder style's `CombatStyleGear` and `compatible_roles` (ADR-4975).
- **`CovenantRole.sword_weight` / `.shield_weight` / `.crown_weight`** (#2529, ADR-0149)
  — `DecimalField`s (max_digits=4, decimal_places=3) forming the combat-identity blend.
  Weights are stored on primary roles only and sum to 1; sub-roles carry all-zero
  weights and delegate via `blend_weight_for(axis) -> Decimal`, which reads from
  `parent_role` when set. Replaced the single-value `archetype` field (SWORD/SHIELD/
  CROWN enum) — a role can now be meaningfully both a striker and a rallying voice.
  Authored blend values are lore-repo content (`NaturalKeyMixin`, `covenants.covenantrole`
  in `content_export.py`'s `CONTENT_MODELS`); arxii's own seeds carry only
  placeholder-pure 1/0/0 blends for the three canonical roles.
- **`CovenantRole`** sub-role fields — a sub-role is a `CovenantRole` with a non-null
  `parent_role` (self-FK) and `resonance` (FK → `magic.Resonance`). Additional fields:
  - `unlock_thread_level` (PositiveIntegerField, default 0 for primary roles; >0 for
    sub-roles) — the COVENANT_ROLE thread level a character must reach to manifest this
    sub-role variant.
  - `discovery_achievement` (FK → `achievements.Achievement`, nullable) — sub-roles only;
    the achievement granted (with a global-first `Discovery` row) on first threshold crossing.
  - `codex_entry` (FK → `codex.CodexEntry`, nullable) — sub-roles only; the lore entry
    unlocked (`CharacterCodexKnowledge(KNOWN)`) on threshold crossing.
- **`CovenantRoleBonus`** — authored config: one row per `(CovenantRole, ModifierTarget)`
  with `bonus_per_level` SmallInt. `role_base_bonus_for_target(role, target,
  char_level)` returns `char_level × bonus_per_level`; no row → 0. Lore-repo content
  as of #2533 (`NaturalKeyMixin` NK `["covenant_role", "modifier_target"]`,
  `covenants.covenantrolebonus` in `CONTENT_MODELS`).
- **`VowStatScaling`** (#2022) — authored config: one row per
  `(CovenantRole, ModifierTarget, focus_pick)` (the pick is null for the base vow, #4783;
  `vow_stat_scaling_unique_role_target`, NULLS NOT DISTINCT) with `bonus_per_level` scaling by the
  **COVENANT_ROLE thread level** (not character level, which `CovenantRoleBonus`
  already handles). `vow_stat_scaling_bonus(sheet, target)` returns
  `thread_level × bonus_per_level`; no row → 0. Rows on an engaged role's anchor role count too
  (#4783), and on a maneuver-effect target the level counts in rungs of 10 (see below). The mechanical heart of "solo
  darkness" — a deepened vow is a substantially stronger character. When the vow
  dims (#2051), the scaling drops to 0. This is ADR-0149 Layer 3's stat-power pillar
  and stayed unaffected by the #2533 rework; as of #2533 it rides the lore-repo
  content pipeline too (`NaturalKeyMixin` NK `["covenant_role", "modifier_target",
  "focus_pick"]`, `covenants.vowstatscaling` in `CONTENT_MODELS`) — a wiring-proof test shows
  thread-level scaling aggregating into `equipment_walk_total` end-to-end.
- **`VowGearScaling`** — **REMOVED in #2533.** Formerly authored config keyed on
  the removed `CovenantRole.archetype` field (`(gear_archetype, role_archetype)`
  → `thread_level_multiplier`), short-circuited to a flat 0 by #2529 because it was
  never seeded in a real game. ADR-0149's Layer 3 decided its fate: rather than
  re-key a second per-archetype gear multiplier onto the new blend model, the single
  authored fraction on `CovenantRoleDefenseProfile.gear_additive_tenths` (since removed
  by #4975, the combat style's armor share now plays that part) subsumed what
  `VowGearScaling` would have done — one dial per role instead of a
  full `(gear_archetype × role_archetype)` matrix. The model, its migration
  (`covenants.0031_delete_vowgearscaling`), `vow_gear_scaling_bonus`, and both its
  call sites in `world.mechanics.services` (`equipment_walk_total` and
  `equipment_walk_total_unblended`) are gone.
- **`DefenseStyle`** (`TextChoices` in `world.covenants.constants`, #2533) — how a
  character defends: `GEAR_SOAK` (armor is the defense; labelled "Mitigation" since
  #4759, stored value still `gear_soak`), `EVASION` (not being there is the defense),
  `BARRIER` (force/warding is the defense). Read through `CombatStyle.defense_style`
  (see "Vow focus picks and combat styles" below); it was keyed per vow on the removed
  `CovenantRoleDefenseProfile` until #4975. Code-defined
  vocabulary (not lore-repo content) per the shared-vocabulary ruling — ADR-0149
  Layer 4's situational perks (#2536) key on these labels, and the 2026-07-20 niche
  ruling requires each style to have distinct shine-situations in that perk set
  (exact tuning numbers are secondary to that coverage).
- **`CovenantRoleDefenseProfile`** (#2533) — **REMOVED in #4975** (slice 3 of #4844,
  migrations 0365 and 0366). Formerly the per-role defense tuning (`style`,
  `gear_additive_tenths`) and `gear_additive_fraction`. A character's defense style and
  armor share now come from their `CombatStyle` only; migration 0365 carried each
  distinct profile onto a placeholder style named "Placeholder <Defense> Style <n>"
  (ADR-4975).
- **Maneuver effects through `VowStatScaling`** (#4783, ADR-4783-A; **removed**
  `CovenantRoleActionScaling`, `CovenantScaledAction` and
  `covenant_role_action_scaling_bonus`, which #2529 and #4739 built to scale Interpose, Rally
  and Rally's surge intensity per vow thread level; the rows were placeholders and were
  discarded by owner ruling 2026-10-31). A vow now makes a maneuver stronger the way it makes
  a stat stronger: a `VowStatScaling` row whose `modifier_target` is in the "maneuver_effect"
  category (scoped to one effect such as "Charge: damage", or to a kind such as "partial
  protection, any maneuver"). `effect_value(sheet, key)`
  (`world/mechanics/effect_targets.py`) adds that target's modifier total to the effect's
  catalog base value. See `docs/systems/mechanics.md` "Maneuver effects" for the catalog and
  the five maneuvers' wiring. Vow scaling reads the holder's engaged PRIMARY roles only. Two rules are specific to vows:
  (1) `vow_stat_scaling_bonus` looks up rows on both an engaged role and its anchor role, so a holder who graduated to a
  sub-role keeps rows authored on either, and they sum; the thread level is always read from
  the anchor's thread. (2) On a maneuver-effect target the bonus multiplies the thread rung
  (`thread_rung`: whole steps of 10 thread levels, an internal step never shown), because an
  effect is in natural units (damage, percent, hops, morale), so it counts "per 10 thread
  levels"; every other category multiplies the thread level itself. The Rally
  roll line notes a surge intensity above 100% as "surge +N" (stored on
  `DramaticSurgeRecord.vow_scaling`). A vow's old "Surges given" row is gone: author a row
  on a target scoped to "Rally: surge intensity" instead.
- **`CovenantRoleTechniqueSpecialty`** (#2443, ADR-0149's 2026-07-20 amendment; **Layer 2**
  of the vow-power model) — one row per `(covenant_role, function)`, `function` drawn
  from `magic.TechniqueFunction` (a shared fine-grained vocabulary also consumed by
  Layer 4's situational perks, #2536). `multiplier_tenths` (integer-tenths, default 10 =
  ×1.0) scales the boost for that function while the role is engaged. Unlike the blend
  weights, rows are valid on **both primary roles and sub-roles** — a sub-role's rows ADD
  to the parent's rather than replacing them, so a specialized (promoted) member reads as
  strictly more specialized than an unpromoted one. Read by
  `covenant_role_specialty_power_term` (`world.magic.services.power_terms`, see
  `docs/systems/magic.md`), and since #4747 (ADR-4747-A) by `caster_vow_step`: a sized buff
  or debuff cast by a holder whose first engaged vow specializes in the technique's function
  counts one size step stronger at her vow thread's rung (`thread_rung`), scaled by the same
  `multiplier_tenths` (the larger when role and sub-role both match; a secondary vow's tenths
  times `SecondaryVowConfig.potency_tenths / 10`), never tapered. Points only. Lore-repo content
  (`covenants.covenantroletechniquespecialty` in `CONTENT_MODELS`).
- **`VowSituationalPerk`** (#2536, ADR-0151/ADR-0152/ADR-0153; **Layer 4** of the vow-power model
  — "the point of vows") — the authoring model for deterministic, situational bonuses:
  `covenant_role` FK (anchor OR sub-role, ADD semantics like `CovenantRoleTechniqueSpecialty`
  above — no restriction to primary-only), `name` (the announced label, e.g. "Scout's
  Instinct"), `beneficiary` (`PerkBeneficiary`: `SELF`/`COVENANT_ALLIES`/`WHOLE_GROUP` —
  group-granting perks are first-class, not an edge case), `effect_kind` (`PerkEffectKind`: all
  four values are live — `POWER_BONUS`/`CHECK_BONUS` shipped slice 1; `TIER_FLOOR`/
  `BOTCH_IMMUNITY` fire in `perform_check`'s outcome resolution as of slice 2, see "Outcome
  guarantees" below), `magnitude_tenths` (integer-tenths, `PositiveIntegerField` — no negative
  magnitudes anywhere in this table; a vow's weakness is the absence of a perk, never a malus),
  `announce_template` (player-facing line with `{holder}`/`{subject}`/`{target}`/`{ally}` placeholders, #5092: `{target}` is the subject's declared opponent this round in combat, else the action's target; `{ally}` is the covenant-mate whose action made a held situation true, named by that situation's ally finder in `perks.evaluators.SITUATION_ALLY_FINDERS` (ENEMY_HELD_BY_ALLY, TARGET_SWAYED_BY_ALLY, SHIELDED_BY_ALLY, TARGET_IS_MARKED_BY_ALLY, ALLY_INTERCEPTED_FOR_ME, ALLY_SENT_FLYING; deliberately not ALLY_LOW_HEALTH or BARRIER_CONTESTED). `clean()` refuses any other placeholder or a stray brace; the perk admin's situation inline refuses `{ally}` when no base situation or rung extra situation supplies one (a firing below that rung says "an ally"); `render_announce` never raises and falls back to "an ally" / "the foe". The admin edits it in a three-row, full-width box), an optional
  `check_type` FK (`CHECK_BONUS` scope; null = any check — `clean()` rejects a `check_type` on a
  non-`CHECK_BONUS` row), and an optional `floor_success_level` (`SmallIntegerField`, canonical
  −10..+10 `success_level` scale — `TIER_FLOOR`-only, `clean()`-required on `TIER_FLOOR` rows and
  rejected on every other `effect_kind`, ADR-0152). Natural key `(covenant_role, name)`,
  lore-repo content (`covenants.vowsituationalperk` in `CONTENT_MODELS`).
  Three scope columns narrow WHEN a fired perk applies (#2536 slice 3, ADR-0153 — Court/Battle
  scoping, distinct from a `Situation`, which asks whether the game state itself holds):
  `mission_category`/`mission_template` (FKs to `missions.MissionCategory`/`MissionTemplate`,
  `SET_NULL`, `CHECK_BONUS`-only — `clean()` rejects either on any other `effect_kind`) and
  `battle_action_kind` (`BattleActionKind` CharField, blank-default, valid on `CHECK_BONUS` **or**
  `POWER_BONUS` — `clean()` rejects it on `TIER_FLOOR`/`BOTCH_IMMUNITY`). Every non-empty scope
  column on a row must match (AND); an empty scope always matches — see `perk_scope_matches`
  below.
  A fourth, `roll_kind` (admin label **"Applies to"**, `PerkRollKind`: blank "Any roll" or
  `ATTACK` "Attack rolls", #5092), narrows a `CHECK_BONUS` perk (`clean()` rejects it on any other
  `effect_kind`) to the roll of an attack on an opponent, **once per attack**: a plain Strike's
  hit roll, an attack technique's roll (a cast at an opponent, a joust pass) and an enchanted
  Strike's technique roll, never that Strike's hit roll (ADR-5026's counted-once table). Dodges,
  defense rolls, casts at oneself or an ally, clash contributions and damage
  rolls never take it. It ANDs with `check_type` like every other scope column. The roll's
  caller marks it: `CombatTechniqueResolver._roll_kind` (from `is_attack_on_opponent`, skipping an
  enchanted Strike's hit roll) and `EnchantedStrikeCast._roll_technique`.
- **`SituationRequirementMixin`** (#2623, ADR-0154) — abstract mixin shared by
  `VowSituationalPerkSituation`/`VowSituationalPerkRung`/`VowAddedEffect`; carries five typed,
  nullable/blank parameter columns (Situation Parameters): `condition_property` (#4759, nullable
  FK to `mechanics.Property`, read only by the two condition-property situations), `threshold_percent` (0-100, percent-shaped floors —
  aura-axis floor, ally-health fraction), `count_threshold` (count-shaped floors — surrounded
  lock count, minimum affection), `affinity` (nullable FK to `Affinity` for attacker typing),
  `origin_side` (`SituationOriginSide.OURS`/`THEIRS`, blank = side-blind). No JSON (ADR-0007) —
  every knob is a real column. Which situation reads which params — and requires which — is
  `SITUATION_PARAM_SPECS` (`perks/constants.py`); the mixin's `clean()` enforces both directions
  (an authored param the situation doesn't read is rejected; a required param missing is
  rejected), mirroring the per-effect-kind gating on `VowSituationalPerk.clean()`. All-null/blank
  rows behave byte-identically to pre-#2623 (the old module-constant defaults) — parameterless
  rows are the parameterless default of a parameterized family, not a breaking change. `.params`
  builds the frozen, hashable `SituationParams` dataclass (`perks/context.py`) an evaluator reads.
- **`VowSituationalPerkSituation`** — `(perk FK, situation choice)` join plus the mixin's four
  param columns; every attached situation must hold (AND composition). `situation` is drawn from
  `world.covenants.perks.constants.Situation`, a code-defined library (see
  `world.covenants.perks`'s module docs below) — attaching situations to a perk (and tuning their
  params) is a content edit; adding a NEW situation to the library is a code change (one
  evaluator + one enum value + a `SITUATION_PARAM_SPECS` entry). Natural key `(perk, situation)`
  (unchanged by #2623 — one row per situation per perk; multi-row same-situation composition is
  out of scope), content.
- **`VowSituationalPerkRung`** — `(perk FK, rung_number, extra_situation, magnitude_tenths)` plus
  the mixin's four param columns — escalation tiers on top of a perk's base situations (e.g. a
  "Last Bulwark" perk that intensifies further when allies are hurt, further still against
  Primal attackers). A rung can re-require its `extra_situation` at a TIGHTER parameter than the
  base row (#2623) — e.g. base `ALLY_LOW_HEALTH` at the module default (50%), rung 1 at
  `threshold_percent=25`. Resolution is strictly cumulative: rung N's required
  `(situation, params)` pairs = the perk's base pairs ∪ the extra pairs of rungs 1..N, so a
  higher rung can never fire without every lower rung's condition also holding; the highest
  qualifying rung's magnitude REPLACES the base (never sums with it). `clean()` enforces
  `rung_number >= 1`; contiguity is not enforced (resolution handles gaps). Natural key
  `(perk, rung_number)`, content.

**`world.covenants.perks`** (the logic modules — models above live in `covenants.models`,
migration graph, per the "no new app" ruling; import direction still honors ADR-0010, perk
modules import combat/checks contexts at function level, never the reverse):

- **`constants.py`** — `Situation`/`PerkEffectKind`/`PerkBeneficiary`/`SituationOriginSide`
  `TextChoices`, plus the `SituationParamSpec`/`SITUATION_PARAM_SPECS` contract (#2623,
  ADR-0154). `Situation` ships 37 values as of #5347 and #3771 (32 as of #5124, 22 as of #2664, 26 before #5124): slice 1's 9 plus
  `CHAMPION_DUEL` (Battle wiring, Task 3), `COMBAT_OPENED_FROM_PARLEY`/`AMBUSH_UNDERWAY`
  (origin-marker addition, Task 4), `ALLY_INTERCEPTED_FOR_ME` (declared-guard, Task 5), and
  `ATTACKER_AFFINITY` (defense-side seam, Task 6; originally Abyssal-only, renamed and
  parameterized to all three affinity rows by #2623, ADR-0154) from #2536 slice 3, plus
  `ON_CHOSEN_GROUND` (#2646 — see "Chosen Ground" below) — see each value's own docstring entry
  for its evaluator's data source, its Situation Parameters, and any v1 approximation.
  #4759 slice 1 added `TARGET_HAS_CONDITION_PROPERTY`, `ENEMIES_WITH_CONDITION_PROPERTY_NEARBY`
  (both require `condition_property`, allow `count_threshold`) and `TARGET_LOW_HEALTH` (allows
  `threshold_percent`); slice 3 wired their evaluators, see "Target-state situations" below
  [BUILT & WIRED]. The `situation`/`extra_situation` columns are 48 characters wide for them.
  #5124 added six kindling situations that also work as vow perk situations (they read the
  optional `SituationContext.act`; shared reads live in `world.magic.services.kindling`):
  `THREAD_ANCHOR_PRESENT` (allows `enemies_only`), `OWN_FEELING`, `SHARED_FEELING` and
  `TARGET_IN_STATE_THEY_CAUSED` (each allows `condition_property` and `count_threshold`),
  `SOMEONE_IN_TROUBLE` (no params) and `MISSION_THEME` (requires `mission_theme`). The
  `SituationRequirementMixin` therefore has seven param columns (`mission_theme` and
  `enemies_only` are the new ones). #5347 added four more: `THREAD_TIE_IN_DANGER` (no params; someone she has a
  thread to is in danger here, a kindling situation), `COVENANT_IN_BAD_SHAPE` (requires `threshold_percent`; the
  covenant members present are below that percent of their health together, a kindling situation),
  `TARGET_AFFINITY` (requires `affinity`, allows `threshold_percent`; the target's affinity, read through
  `entity_affinity`) and `WOUND_SOURCE_AFFINITY` (requires `affinity`; the wound being healed was caused by that
  affinity, read from `Wound.source_affinity` of the wound the heal mends). `ATTACKER_AFFINITY` reads through `entity_affinity` too, so
  an NPC opponent's authored affinity counts. #3771 added `PLACE_CHARGED` (no params), which only a kindling
  row can use: it takes its affinity from the resonance being kindled, so it never holds on a vow
  perk, rung or added effect, and those admin pickers leave it out (`KINDLING_ONLY_SITUATIONS`).
  `SITUATION_PARAM_SPECS` (#2623) names, per situation, which of the seven `SituationRequirementMixin`
  columns are ALLOWED and which are REQUIRED — `ATTACKER_AFFINITY` requires `affinity`;
  `ALLY_LOW_HEALTH`/`SURROUNDED`/`TARGET_FAVORABLY_DISPOSED` allow (but don't require) their
  threshold; `AMBUSH_UNDERWAY`/`COMBAT_OPENED_FROM_PARLEY` allow `origin_side`; every other
  situation allows none (an authored param on one of those rejects at `clean()`).
- **`context.py`** — `SituationContext` (frozen dataclass: four required fields — `holder`,
  `subject`, `target`, `resolution` — plus three optional slice-3 fields (ADR-0153), all
  defaulting to `None`/byte-identical to pre-slice-3 behavior when unset: `mission` (the live
  `MissionInstance` for a mission-driven check, Court scoping), `battle_action_kind` (the
  declared `BattleActionKind` for a warfare roll, Battle scoping), and `attacker` (the attacking
  entity — a `CombatOpponent` or ObjectDB-backed attacker — populated ONLY on a defense-side
  resolution; `None` on every offense-side one, the defense-side seam), plus `roll_kind` (#5092,
  the `PerkRollKind` of this roll, blank unless the caller marks an attack roll) and
  `roll_kind_perks_only` (only `roll_kind`-scoped perks reach the roll and outcome guarantees
  skip it: an enchanted Strike's technique roll, whose other terms stay the hit roll's). See the class docstring
  for the full field contract and the missing-field-returns-False convention.
- **`evaluators.py`** — `SITUATION_EVALUATORS` registry (`register(situation)` decorator,
  mirrors `magic.services.power_terms`'s `_PROVIDERS` registry pattern) + one evaluator per
  `Situation` value (32 as of #5124). Every evaluator is a pure read (one query or a
  cached-handler read, never a write, never a query per situation-per-perk).
- **`services.py`** — `applicable_perks(subject, *, effect_kind, resolution, target, attacker=None)
  -> list[FiredPerk]`, the beneficiary evaluation point every delivery seam calls (see the
  module's own extensive docstring for the exact candidate-set rules, the two-different-answers
  "covenant-mate" split, and the tested query ceiling). `effect_kind` accepts a single kind or a
  `tuple[str, ...]` (slice 2) — a tuple fetches every listed kind in one call, same fixed query
  ceiling either way; the outcome-guarantee seam below uses this to fetch `TIER_FLOOR` +
  `BOTCH_IMMUNITY` together. `attacker` (slice 3, ADR-0153) threads the defense-side attacking
  entity into every candidate holder's `SituationContext`, defaulting to `None` for every
  offense-side caller. `perk_scope_matches(perk, ctx, *, mission_category_ids=None) -> bool`
  (slice 3) — every non-empty scope column on `perk` must match `ctx` (AND); shared by both
  fired-perk providers below. `mission_category_ids_for(ctx)` hoists the mission's authored
  category-id set ONCE per resolution (a review fix — the naive per-perk-call form issued one
  categories query per fired perk); callers checking more than one mission-scoped perk against
  the same `ctx` MUST call this first and pass the result through `perk_scope_matches`'s
  `mission_category_ids` kwarg. `announce_fired_perks(fired, *, subject, location)`, the
  dual-dispatch presentation-contract seam (see "Presentation contract" below).
  `dormant_perk_firings(subject, *, effect_kind, resolution, target, mission=None,
  battle_action_kind=None, attacker=None, roll_kind="", roll_kind_perks_only=False) ->
  list[FiredPerk]` / `announce_dormant_perks(dormant,
  *, subject)` (slice 3, Task 7, ruling 2) — see "Dormant-vow messaging" below.

**Delivery seams:** `POWER_BONUS` (slice 1) rides a conditional power-term provider
(`vow_situational_power_term`, `world.magic.services.power_terms` — see `docs/systems/magic.md`);
`CHECK_BONUS` (slice 1) rides `perform_check`'s optional `situation_ctx` parameter
(`world.checks.services._situational_perk_check_bonus`, scoped by `perk.check_type`, null = any
check). Both size a fired perk as a buff (#5093, ADR-0149 amendment):
`magnitude_tenths / 10 ×` one CHECK level's width at `thread_rung` of the **holder's** COVENANT_ROLE
thread on the perk's role (`sum_potency_scaled_magnitudes(fired)`; the holder is `FiredPerk.holder`,
so a covenant mate's perk helping someone else is sized by the mate). Only that vow thread counts:
a holder's other threads and the helped character's threads add nothing, and a holder with no vow
thread (or one under rung 1) adds 0 without raising. Layers 1-2 read the vow thread the same way.
A 1.0 perk on a rung-11 vow thread adds one level's width at that rung (8 on the example ladder). The
arithmetic truncates as before (`Decimal` sum, `int()` truncation). As of slice 3 (ADR-0153), both also
filter their fired set through `perk_scope_matches` before scaling — a `mission_category`/
`mission_template`/`battle_action_kind` scope column that doesn't match `situation_ctx` drops the
firing even though its `Situation`s all held.

**Court/Battle scoping + defense-side seam (slice 3, ADR-0153):** `situation_ctx` now reaches
mission checks — all six mission `perform_check` call sites thread
`world.missions.services._situation.mission_situation_ctx(character, instance)`
(`SituationContext(mission=instance, ...)`, `None` when the character has no `CharacterSheet`) —
and Battle warfare rolls — `BattleTechniqueResolver.__call__`/`resolve_battle_technique`
(`world.battles.resolution`) thread `_battle_situation_ctx(character, declaration.action_kind)`
(`SituationContext(battle_action_kind=..., ...)`) into `perform_check`/`use_technique`. On the
defense side, `world.combat.services.resolve_npc_attack` threads a `SituationContext(attacker=
opponent_action.opponent, resolution=CombatRoundContext(participant), ...)` into the defender's
real `perform_check` — the only defense-check site doing so in v1, making CHECK_BONUS/
TIER_FLOOR/BOTCH_IMMUNITY perks (including `ATTACKER_AFFINITY`-gated ones) live on defense rolls
for the first time. See ADR-0153 for why each of these is a `SituationContext` field/threading
addition rather than a parallel pipeline.

**Outcome guarantees (slice 2, ADR-0152):** `TIER_FLOOR`/`BOTCH_IMMUNITY` also ride
`perform_check`, but AFTER the outcome is determined (rolled or test-rig forced), via
`world.checks.services._apply_outcome_guarantees`. Both are ABSOLUTE — no thread-level scaling,
no thread-level gate (ungated ruling, 2026-07-20) — unlike `POWER_BONUS`/`CHECK_BONUS` above.
`TIER_FLOOR` guarantees `success_level >= perk.floor_success_level`; `BOTCH_IMMUNITY` binds only
when the raw outcome is a botch (`success_level <= world.checks.constants
.BOTCH_SUCCESS_LEVEL_MAX`, the centralized botch-boundary constant) and floors it at the
least-bad non-botch level. Both fetch through `applicable_perks(effect_kind=(TIER_FLOOR,
BOTCH_IMMUNITY), ...)` — one call, the tuple form above; slice 3 threads `attacker=situation_ctx
.attacker` through this call too, so a defense-side guarantee can key on `ATTACKER_AFFINITY`. The
replacement outcome is the current `ResultChart`'s lowest outcome at/above the effective floor,
falling back to the global `CheckOutcome` table when the chart has no row there, or a no-op when
no such outcome is authored anywhere (never invents rows). `announce_fired_perks` fires only for
the binding perk(s), only when the outcome actually changed — a guarantee that was eligible but
never bound stays silent (no announce-on-fire spam).

**Dormant-vow messaging (slice 3, Task 7, ruling 2, ADR-0153) — the "loud OFF state":** a
disengaged vow says so out loud, at the exact moment it would have answered, instead of silently
doing nothing. `dormant_perk_firings` enumerates the subject's own active-but-DISENGAGED
memberships (`_dormant_self_candidates`, the inverted mirror of `_self_candidates` — never a
co-present mate's disengagement, only the subject's own), runs the same situation evaluation (`_PerkResolver`, via its
`SituationCheck`) as the live path plus the slice-3 scope filter, and returns the set that
WOULD have fired if the vow were engaged. `announce_dormant_perks` delivers the exact line
`"your vow lies dormant — {perk.name} would have answered here"` to the HOLDER ALONE — a
narrator-authored WHISPER-mode `Interaction` (receiver-scoped to the subject's primary persona,
sent directly to `subject.character` rather than resolved via `push_interaction`'s
writer-location lookup — the narrator persona's own location is unrelated) plus a direct
`subject.character.msg(text)` telnet companion — NEVER the room, deliberately unlike
`announce_fired_perks`'s room broadcast for live firings (see ADR-0153 for why). Wired into all
three fired-perk seams (`_situational_perk_check_bonus`, `_apply_outcome_guarantees`,
`vow_situational_power_term`), each making one dormant pass right after its own live
`applicable_perks` call — including the wholly-disengaged case where the existing "no engaged
role" cheap-exit guard would otherwise skip announcing entirely. For outcome guarantees, a
dormant `TIER_FLOOR`/`BOTCH_IMMUNITY` perk announces ONLY when it WOULD have bound against the
RAW outcome (its floor exceeds the raw `success_level`) — never merely because a disengaged
guarantee perk exists. Zero extra queries when the subject has no disengaged active membership
(reads the same cached `character.covenant_roles.active_memberships` list the live path's call,
made immediately before, has already warmed).

**Presentation contract (ruling 1, HARD):** a firing perk must be a loud, visible moment in BOTH
clients. `announce_fired_perks` dual-dispatches per firing — a persisted, Narrator-authored
`OUTCOME` `Interaction` broadcast over the WS interaction payload (the same machinery
`combat.interaction_services.broadcast_action_outcome` uses, including its `scene=` link —
resolved via `get_active_scene(location)` — so a perk announce appears in scene-log replay like
the precedent it's modeled on) PLUS a direct `location.msg_contents(text)` text companion so bare
telnet renders the identical line. `broadcast_action_outcome` was WS-only when this was built
(see ADR-0151 for why it wasn't reused); it reaches telnet itself since #4640, but takes an
encounter, which a perk firing outside a fight does not have. The telnet companion
calls `location.msg_contents` directly rather than `flows.service_functions.communication
.message_location` — `message_location` resolves its broadcast room from its caller's own
location, not from an explicit `location` argument, and this function has no single acting
character reliably co-located with the room a perk fires in (a group-beneficiary firing may name
a `holder` elsewhere); `location` itself is the one value guaranteed correct (see the function's
own docstring; a review cycle initially shipped this seam building a caller state from the
Narrator's own persona, whose location is unrelated to `location` and broke telnet delivery
silently — never repeat that shape). Each rendered line is `"{perk.name}: {announce_template
rendered with holder/subject}"`. Called from inside each delivery provider (never from
`applicable_perks` itself) exactly once per real resolution — see ADR-0151's "call-site
discipline" section for the no-double-announce proof.

- **`CovenantRoleGiftGrant`** (#2022) — through model for
  `CovenantRole.granted_gifts` M2M to `magic.Gift`. Carries
  `unlock_thread_level` — the COVENANT_ROLE thread level at which the gift's
  techniques become available while engaged (0 = always while engaged).
  Lore-repo content (NK `["covenant_role", "gift"]`,
  `covenants.covenantrolegiftgrant` in `CONTENT_MODELS`, #2847).
- **`CovenantRole.granted_capabilities`** (#2022) — M2M to
  `conditions.CapabilityType`. Read directly by `passive_capability_grants()`
  in `handlers.py` alongside the existing `ThreadPullEffect`-based capability
  grants. Capabilities apply while the role is engaged; drop automatically when
  the vow dims.
- **`CovenantRank`** — per-covenant administrative authority tier. Fields: `covenant`
  FK (CASCADE, `related_name="ranks"`), `name` (max 60, player-chosen), `tier`
  (PositiveInt; 1 = top authority), `description`, `can_invite` bool, `can_kick` bool,
  `can_manage_ranks` bool, `can_lead_rituals` bool (may lead this covenant's group
  rituals), `can_request_gm` bool (#2119 — may post an open `GroupStoryRequest` ask
  for a GM; deliberately separate from `can_invite`, see stories.md's "Player→GM
  recruitment loop"). Unique `(covenant, tier)` and `(covenant, name)`. Ordered by
  `["covenant", "tier"]`.

### Mentor's Vow models (#1165)

- **`MentorBondConfig`** (pk=1 singleton) — global parameters for Mentor's Vow
  scaling. Fields:
  - `band_width` (PositiveSmallInt, default 2) — level-range half-width for eligible
    mentor/sidekick pairs. The covenant band is `[covenant.level − band_width,
    covenant.level + band_width]`.
  - `adjacency_offset` (PositiveSmallInt, default 1) — additional level offset applied
    when computing the adjusted party's effective level.
  - `max_sidekicks_per_mentor` (PositiveSmallInt, nullable; null = unlimited) — cap on
    active bonds per mentor per covenant.
  - `updated_at` / `updated_by` — audit timestamps. Seeded via
    `seed_mentor_bond_defaults()` in factories.py, called from
    `wire_covenant_lifecycle_rituals()` (`world.magic.factories`, #2114) as part of
    `seed_magic_dev()` — reachable in a real deploy, not only under test setup.
    Staff-tunable in Django admin (re-running the seed resets to authored defaults).

- **`MentorBond`** — one active bond record per (covenant, sidekick_sheet) pair (via
  partial unique constraint `unique_active_sidekick_bond`). Dissolved bonds are retained
  as an audit trail. Fields:
  - `covenant` FK (CASCADE, `related_name="mentor_bonds"`)
  - `mentor_sheet` FK → `CharacterSheet` (`related_name="mentor_bonds_as_mentor"`)
  - `sidekick_sheet` FK → `CharacterSheet` (`related_name="mentor_bonds_as_sidekick"`)
  - `adjusted_party` CharField (`MentorBondAdjusted.MENTOR` / `SIDEKICK`) — records
    which party the level adjustment is applied to.
  - `formed_at` DateTimeField (auto)
  - `dissolved_at` DateTimeField (null = still active; set on dissolution)
  - Custom manager method: `.active()` → filters `dissolved_at__isnull=True`.

### Secondary vows (#2641, ADR-0159)

A character may hold a SECONDARY vow — `CharacterCovenantRole.is_secondary=True` —
alongside their PRIMARY (`is_secondary=False`) vow, at most one engaged of each per
(character_sheet, covenant type). Fills a group gap or enables a hybrid fantasy;
never a replacement for a real specialist (the specialist-supremacy invariant).

- **Exclusivity** — `_another_same_type_engaged_exists` and the
  `set_engaged_membership` un-engage loop are both scoped by `is_secondary`, so
  engaging a new PRIMARY never un-engages an already-engaged SECONDARY of the same
  type, and vice versa. The covenant-scoped SUPREME/Champion guards are NOT scoped
  by `is_secondary` — a secondary engaged Champion row still trips them.
- **Engage-time validation** (`validate_secondary_engage_rules`, called from both
  `CharacterCovenantRole.clean()` and `set_engaged_membership`) — a secondary
  requires an engaged primary of the SAME covenant type
  (`SecondaryVowRequiresEngagedPrimaryError` otherwise), must not share its ANCHOR
  role with that primary (`SecondaryVowSameAnchorError` — "no same-vow secondary":
  doubling down on one vow is allocation, not a second vow), and its COVENANT_ROLE
  thread level is capped at the primary's (`SecondaryVowThreadExceedsPrimaryError`
  — a missing thread on either side counts as level 0). `set_engaged_membership`
  gains a keyword-only `as_secondary: bool = False` that stamps the flag before
  validation.
- **Layer split** — chassis layers (Layer 1 combat-identity blend, Layer 3
  defense/gear/stat scaling) read ONLY `currently_engaged_primary_roles()`; a
  secondary membership never contributes to them (zero chassis leak). Layer 2
  (technique specialty) and Layer 4 (situational perks) read
  `currently_engaged_roles_with_flags()` / the perk candidate gatherers'
  `is_secondary`-tagged `FiredPerk`s, and scale a secondary-sourced contribution by
  `SecondaryVowConfig.potency_tenths / 10` (via the shared
  `sum_potency_scaled_magnitudes` / the Layer 2 partition-and-scale helpers) —
  situational, never raw. `covenant_level_bonus` (mechanics app) is a conservative
  extra flip: not one of the four layers proper, but chassis-shaped, so it stays
  primary-only too.
- **Depth stays primary-only** — a secondary membership resolves at its ANCHOR
  role only (`currently_engaged_roles_with_flags`, `currently_engaged_roles`, and
  the Layer 4 candidate gatherers `_self_candidates`/`_ally_candidates`/
  `_ally_sub_role_candidates`) — no sub-role graduation, no deep rungs, no
  signature, no unique name. Outcome guarantees from a secondary-sourced
  `TIER_FLOOR` firing bind one tier weaker (`floor_success_level - 1`);
  `BOTCH_IMMUNITY` is deliberately left unweakened (no numeric field to soften).
- **`SecondaryVowConfig`** (pk=1 singleton, `potency_tenths` default 6 = ×0.6, the
  ratified batch-2 F-2 seed) — lazy-created via `secondary_vow_config()`
  (`world.covenants.services`, `cached_singleton()` + `get_or_create` fallback —
  unlike `MentorBondConfig`'s fail-loud seeded pattern, this dial ships with a
  sane default so no pre-launch seeding step is required). Staff-tunable in admin.
- **Typed exceptions** (`world.covenants.exceptions`) —
  `SecondaryVowRequiresEngagedPrimaryError`, `SecondaryVowSameAnchorError`,
  `SecondaryVowThreadExceedsPrimaryError`.

### Minor covenant membership (#2992, ADR-0213)

`CharacterCovenantRole.standing` (`MembershipStanding.CORE`/`MINOR`) is a third,
orthogonal membership axis — alongside `CovenantRole` (power) and `CovenantRank`
(authority) — answering "how fully is this character sworn in." CORE is today's
full member (default). MINOR is a guest standing that reuses the secondary-vow
machinery (#2641, ADR-0159) rather than adding a parallel guest tier — see
ADR-0213 for the rationale.

- **DURANCE-only** — `CharacterCovenantRole.clean()` raises
  `MinorStandingDuranceOnlyError` if a MINOR row's covenant is not
  `CovenantType.DURANCE`.
- **Secondary lane only** — `set_engaged_membership` raises
  `MinorStandingRequiresSecondaryEngageError` up front when a MINOR-standing
  membership tries to engage with `as_secondary=False`, before any other
  engage-time work runs. `clean()` mirrors this at the model layer.
- **Solo-secondary waiver** — `validate_secondary_engage_rules` normally requires
  an engaged PRIMARY of the same covenant type before a secondary may engage
  (`SecondaryVowRequiresEngagedPrimaryError`). A MINOR-standing row is the one
  exception: when no primary is engaged, a MINOR row's secondary vow may stand
  alone — "a guest's minor vow may be their only lit vow." Every other secondary
  rule (anchor-role exclusivity, thread-level cap) still applies once a primary
  exists.
- **Level-band bypass** — `add_member(..., standing=MembershipStanding.MINOR)`
  skips `assert_membership_level_allowed` entirely (the Vow gate protects the
  full swearing a guest never took). `swear_core` re-runs the gate when
  upgrading a MINOR row to CORE.
- **Standing transitions** — `swear_core(*, membership)` upgrades MINOR → CORE
  (no-op on an already-CORE row); `step_back_to_minor(*, membership)` steps a
  CORE member down to MINOR, first un-engaging a primary-lane engagement (a
  MINOR row may only hold the secondary lane) — rank is untouched by either.
- **Two-pass auto-engage** (`_auto_engage_durance`) — co-presence auto-engage now
  fills two independent lanes: the PRIMARY slot from CORE-standing memberships
  (existing behavior), then — independently — a vacant SECONDARY slot from
  MINOR-standing memberships. Manual engagement sticks per lane; a fill no-ops
  when that lane already has an engaged row for the Durance type.
- **Co-presence counts a minor guest** — a lone core member with an engaged
  minor guest is no longer "dark" for co-presence purposes; a Minor Member
  credits legend fully while engaged (no code needed — legend credit is already
  engagement-driven, not standing-gated).
- **Induction + API** — the induction session gains a `standing` select field
  (defaults CORE); `CharacterCovenantRoleSerializer` exposes `standing` on the
  membership payload. Re-inducting an existing MINOR row upgrades to CORE via
  `swear_core` only when the session's `standing` pick is CORE; picking MINOR
  again is a no-op — the existing row is returned unchanged, with no
  level-band re-check and no `COVENANT_SWORN` act.
- **Typed exceptions** (`world.covenants.exceptions`) —
  `MinorStandingRequiresSecondaryEngageError`, `MinorStandingDuranceOnlyError`.

## Handlers

- `character.covenant_roles` (`CharacterCovenantRoleHandler`):
  - `has_ever_held(role)` — True if the character has ever held this role (active or ended).
  - `currently_held_role_in(covenant)` — active role in the specified covenant, or None.
  - `currently_engaged_roles()` — list of **resolved (effective) roles** for every
    active+engaged membership (PRIMARY and SECONDARY). Calls `resolve_effective_role` per
    PRIMARY row: if the character's COVENANT_ROLE thread qualifies for a resonance sub-role,
    the sub-role is returned instead of the parent. A SECONDARY row resolves at its stored
    ANCHOR role only (#2641 — no sub-role graduation). Non-layer callers (eligibility gates,
    precedence fallbacks) use this; chassis (Layer 1/3) callers use
    `currently_engaged_primary_roles()` instead, and Layer 2/4 callers use
    `currently_engaged_roles_with_flags()`. Consumers that must key on the stored anchor
    identity should use `anchor_role_in()` instead.
  - `currently_engaged_primary_roles()` (#2641) — resolved roles for engaged PRIMARY
    (`is_secondary=False`) memberships only; sub-role graduation is unrestricted (primary
    depth has no cap). Read by every chassis (Layer 1/3) consumer.
  - `currently_engaged_roles_with_flags()` (#2641) — `(role, is_secondary)` pairs for every
    active+engaged membership. PRIMARY rows resolve like `currently_engaged_primary_roles()`;
    SECONDARY rows resolve at the anchor only. Read by Layer 2's
    `covenant_role_specialty_power_term`.
  - `anchor_role_in(covenant)` — returns the **stored parent (anchor) role** for the active
    membership in `covenant`, ignoring sub-role resolution. Use this when the consumer must
    key on the thread's `target_covenant_role_id` or the raw membership row.
  - `invalidate()` — clear the cached assignment list; called by mutator services.

## Key Services

### Resonance sub-role resolution

- **`resolve_effective_role(*, character, role) -> CovenantRole`** (`world.covenants.services`) —
  derive-on-read. Given a primary role, walks the character's COVENANT_ROLE threads and finds the
  highest-qualifying resonance sub-role (highest `unlock_thread_level` the thread has crossed).
  Returns `role` unchanged when no qualifying sub-role exists, or when `role` is already a
  sub-role (single-depth; no re-promotion). Called per-row by `currently_engaged_roles()`.

- **`fire_subrole_discoveries(*, thread, starting_level, new_level) -> None`**
  (`world.covenants.discovery`) — fired by `spend_resonance_for_imbuing` after every COVENANT_ROLE
  thread imbue. For each sub-role whose `unlock_thread_level` was newly crossed (i.e.,
  `starting_level < unlock_thread_level <= new_level`):
  - Grants `discovery_achievement` via `grant_achievement` (creates a global-first `Discovery` row
    when this is the first ever earner).
  - Unlocks `codex_entry` via `CharacterCodexKnowledge.objects.get_or_create(status=KNOWN)`,
    keyed on `roster_entry`.
  - Sends a `NarrativeMessage(category=COVENANT)`: gamewide to all `active_player_character_sheets()`
    on first-ever discovery; personal to the discovering sheet otherwise.
  - Idempotent: an already-existing `CharacterAchievement` row gates the whole beat (no duplicates
    on replay).

### Core covenant services

- `add_member(*, covenant, character_sheet, role, standing=MembershipStanding.CORE) ->
  CharacterCovenantRole` — creates the active membership row; MINOR standing bypasses
  the level-band gate (see "Minor covenant membership" above).
- `assign_covenant_role(sheet, role) -> CharacterCovenantRole`
- `end_covenant_role(role_assignment) -> None`
- `swear_core(*, membership) -> None` — upgrades MINOR to CORE (re-runs the level-band
  gate); no-op for CORE rows (#2992).
- `step_back_to_minor(*, membership) -> None` — steps CORE down to MINOR, un-engaging
  a primary-lane engagement first; no-op for MINOR rows (#2992).
- `leave_covenant(*, membership) -> None` — soft-ends the membership. Covenants never
  dissolve from attrition (#2992, ADR-0042 amendment) — the covenant persists at any
  active-member count, including zero. Idempotent; raises `LastManagerRankError` if the
  member holds the last `can_manage_ranks` rank and ≥1 other active member would remain.
- `kick_member(*, target, actor) -> None` — actor's rank must have `can_kick=True`
  and `actor.rank.tier < target.rank.tier` (lower tier = higher authority); raises
  `CannotKickEqualOrHigherRankError`, `NotAuthorizedToKickError`, `CannotKickSelfError`.
  Same no-attrition-dissolve rule as `leave_covenant` (#2992, ADR-0042 amendment).
- `style_gear_reach(character).allows(role, archetype) -> bool` (`world.covenants.style_fit`,
  #4975) — whether the role's
  bonuses add to the character's gear of this kind, read from their combat style (clothing,
  jewelry and other kinds always; a weapon or armor kind when the style lists the kind and
  the vow). See "Defense styles + gear compatibility through the combat style" below.
- `role_base_bonus_for_target(role, target, char_level) -> int` (in
  `world.mechanics.services`) — reads `CovenantRoleBonus`; returns
  `char_level × bonus_per_level`; 0 if no row
- **Rank management** — all require `actor.rank.can_manage_ranks=True`:
  `create_rank`, `rename_rank`, `set_rank_capabilities`, `reorder_ranks`,
  `delete_rank`, `assign_rank`, `transfer_top`. Lock-out invariant:
  `LastManagerRankError` if an op would leave zero active managers.
  `set_member_rank(*, membership, rank)` (#4229) is `assign_rank`'s write with the actor
  check left out; staff edit mode calls it directly. The cross-covenant and lock-out
  rules still hold.

### Mentor's Vow services (`world.covenants.mentorship`)

- **`covenant_band(covenant) -> tuple[int, int]`** — returns `(low, high)` inclusive
  level band `[covenant.level − band_width, covenant.level + band_width]`.
- **`is_in_band(covenant, raw_level) -> bool`** — True if raw_level is within the band.
- **`active_bond_adjusting(sheet) -> MentorBond | None`** — returns the active,
  non-graduated bond where `sheet` is the adjusted party; None if absent, dissolved,
  or graduated.
- **`bond_adjusted_level(sheet) -> int | None`** — returns the adjusted effective level
  when an active non-graduated bond reshapes `sheet`; None otherwise.
- **`effective_combat_level(sheet) -> int`** — the bond-adjusted combat level. When an
  active non-graduated bond exists, returns the adjusted level; otherwise returns the
  raw primary class level via `get_character_path_level`. This is what
  `compute_party_profile` calls per participant — outlier distortion is absorbed here.

  Adjustment rule:
  - **SIDEKICK adjusted**: `effective = clamp(mentor_raw − adjacency_offset, band)`
  - **MENTOR adjusted**: `top` = max raw primary level over all active MENTOR-adjusted
    sidekick bonds (one bulk query); `effective = clamp(top + adjacency_offset, band)`
  - **Graduated** (adjusted party's raw primary level is already in band) → treated as
    inactive → returns raw primary level.

- **`is_bond_graduated(bond) -> bool`** — True when the adjusted party's raw primary
  level has re-entered the covenant band (bond is mechanically inactive).
- **`establish_mentor_bond(*, covenant, mentor_sheet, sidekick_sheet, staff_override=False)
  -> MentorBond`** — atomically determines `adjusted_party` (exactly one must be out of
  band), enforces the `max_sidekicks_per_mentor` cap (counts all active bonds where this
  character is the mentor in this covenant), and creates the `MentorBond`. Raises
  `MentorBondError` on constraint violations. `staff_override` (#4229, staff edit mode)
  bonds a pair that breaks the band rule anyway, the sidekick as the adjusted party; the
  cap still holds.
- **`mentor_band_problem(*, covenant, mentor_sheet, sidekick_sheet) -> str`** — why the
  pair breaks the band rule, else "". `establish_mentor_bond` raises it; staff edit mode
  shows it on the bond's row.
- **`dissolve_mentor_bond(bond) -> None`** — sets `dissolved_at = now()`.
- **`assert_membership_level_allowed(*, covenant, character_sheet) -> None`** — the
  **Vow gate**. Raises `VowGateError` if the character's raw primary level is outside
  the covenant band AND they have no active bond (as mentor or sidekick) in this
  covenant. Called by `add_member`; `create_covenant` (formation) is ungated. Gate is
  inactive only if `MentorBondConfig` has never been seeded at all (e.g. a DB that
  predates #2114 and hasn't re-run `seed_magic_dev()`) — a fresh deploy always seeds it.

### Mentor's Vow ritual service

- **`establish_mentor_bond_via_session(*, session: RitualSession) -> MentorBond`** —
  the service function wired to `MentorsVowRitualFactory` (in `world.magic.factories`).
  The ritual is a consensual BILATERAL_SERVICE ritual; the session's leader and
  co-performer are the two bond parties. Unpacks the session, identifies which
  participant is mentor vs. sidekick based on band position, and calls
  `establish_mentor_bond`.

### The Sphinx of Black Quartz — vow-suitability oracle (#2640, ADR-0157)

`src/world/covenants/sphinx.py` — a read-only report re-running the same kit∩demand join
`covenant_role_specialty_power_term` uses, but as a verdict instead of a resolution-time
bonus. No writes anywhere; never gates anything (soft-gate ruling — a player may swear a
vow the Sphinx warned about).

- **`judge_vow(sheet, role) -> SphinxVerdict`** — one character × one role.
  - Demand = `role`'s (+ `role.parent_role`'s, when judging a sub-role) `CovenantRoleTechniqueSpecialty`
    functions, UNION the creator-functions demanded by `situation`s attached to `role`'s
    (+ parent's) **SELF**-beneficiary `VowSituationalPerk` rows (base `situations` + rung
    `extra_situation`s) that appear in `SITUATION_CREATOR_FUNCTIONS`.
  - Supply = the sheet's known-technique function tags (`CharacterTechnique` →
    `Technique.cached_function_tags`, one prefetch, no N+1).
  - **`SphinxTier`** (`world.covenants.constants`) — `TAKES` (every demand covered, or the
    role is unauthored and makes no demands — an unauthored vow cannot reject), `DORMANT`
    (≥1 covered, ≥1 not — "the vow would lie dormant in places"), `NOT_YET` (0 covered —
    paired with a shopping list).
  - `SphinxVerdict.shopping_list` — up to 3 learnable `Technique` rows per uncovered
    function, excluding techniques already known. "Learnable" = the sheet already owns
    the technique's `Gift` (#2700) — `learn_technique`'s own first gate, so every row is
    something the character can actually go and learn. Replaced the former
    `can_learn_technique` path-style filter, which both recommended techniques from
    unowned gifts and hid ones the character's own path had granted (ADR-0167).
  - `SphinxVerdict.style` (#4921, slice 5 of #4844) - a `SphinxStyleLine` (`style_name`,
    `suits`) for a character with a `CharacterSheet.combat_style`, None without one.
    `suits` is `style_fit.style_lists_vow(style, role)`: the style's `compatible_roles` hold
    the role or, for a sub-role, its anchor (the same rule the roll's vow lapse uses). The
    endpoint returns it as `style`; the `sphinx` verb adds "Your style suits it." or "Your
    style does not suit it: no style benefits while it is active." after the tier line. It
    never blocks the vow.
- **`SITUATION_CREATOR_FUNCTIONS: dict[str, frozenset[str]]`** (`world.covenants.perks.constants`)
  — code-defined: which `TechniqueFunction` casts can CREATE each DB-state `Situation` (the
  `TARGET_DISTRACTED`/`TARGET_SWAYED_BY_ALLY` provenance mapping run in reverse). v1 rows:
  `TARGET_SWAYED_BY_ALLY`/`TARGET_DISTRACTED` → `{CHARM, DISTRACTION}`,
  `TARGET_FAVORABLY_DISPOSED` → `{CHARM}`. A situation absent here demands nothing (positional/
  encounter states). Extending it is a deliberate one-line change.
- **`audit_vow_coverage() -> list[SphinxCoverageRow]`** — the staff instrument (build-order
  FIRST per the spec): every active anchor `CovenantRole` (`parent_role IS NULL`) × every
  active `Tradition`, comparing the role's specialty-function demand set (situation demands
  excluded — they read live per-character DB state, not a catalog's technique pool) against
  the union of functions over the tradition's `TraditionGiftGrant.special_techniques`: their
  function tags, plus perception for a technique that puts up a magical sight (#5403).
  `coverage` is `"full"`/`"partial"`/`"none"`. Rendered at `_sphinx/` (`admin_sphinx_audit`,
  staff-only, linked from the Game Setup hub) via `templates/admin/sphinx_audit.html`.

## Telnet Surface

### CmdCovenant (`covenant`, #1346)

`src/commands/covenant.py` — one `ArxCommand` routes a leading subverb to the matching
covenant Action via `action.run()`, sharing the same service layer as the web viewsets.

| Subverb | Action key | Effect |
|---|---|---|
| `covenant [list]` | — | List the caller's memberships (hub) |
| `covenant engage [<covenant>]` | `engage_covenant_membership` | Engage a role for the current scene |
| `covenant disengage [<covenant>]` | `disengage_covenant_membership` | Disengage a role |
| `covenant leave [<covenant>]` | `leave_covenant` | Voluntarily end membership |
| `covenant kick <char> [in <covenant>]` | `kick_covenant_member` | Rank-gated removal |
| `covenant rank <char> <rank> [in <covenant>]` | `assign_covenant_rank` | Promote/demote a member |
| `covenant transfer <char> [in <covenant>]` | `transfer_covenant_top_rank` | Transfer the top rank |
| `covenant standdown [<covenant>]` | `stand_down_battle_covenant` | Return a risen STANDING Battle covenant to dormancy |
| `covenant deposit <amount> [in <covenant>]` | `deposit_covenant_funds` | Move coppers purse → covenant treasury (any active member, #2992) |
| `covenant withdraw <amount> [in <covenant>]` | `withdraw_covenant_funds` | Move coppers treasury → purse (rank-gated, #2992) |

Supply the covenant name when the character belongs to more than one. `standdown` is STANDING
Battle covenants only; `engage`/`disengage` are gated by the same `can_engage_membership` logic
the web uses. `deposit`/`withdraw` resolve the caller's own membership and pass it directly via
the `membership` kwarg — see "Covenant Treasury" below. `CovenantError` subclasses surface as
`ActionResult(success=False)` with a `user_message`.

### Induction and Banner-Call Rise via CmdRitual

Covenant **induction** (adding a new member) and the **banner-call rise** (raising a dormant
STANDING Battle covenant) are session-driven ceremonies that go through `CmdRitual` with
adapter-dispatched token parsing (`src/commands/ritual_adapters.py`):

**Induction:**
1. Initiator: `ritual draft "Covenant Induction" invite=<char> covenant=<name>` — drafts a
   session; the `CovenantInductionAdapter` emits a session-level COVENANT reference.
2. Inductee: `ritual join <id> role=<covenant role name>` — the adapter emits a COVENANT_ROLE
   reference the induction service reads to assign the role.
3. Initiator: `ritual fire <id>` — calls `induct_member_via_session`, which creates the
   `CharacterCovenantRole` row.

**Banner-call rise:**
1. Initiator: `ritual draft "Call the Banners" invite=<char>[,<char>] covenant=<name>` —
   `BannerCallAdapter` emits a session-level COVENANT reference; no join tokens are required.
2. Members: `ritual join <id>` — simply accept (no role kwargs needed).
3. Initiator: `ritual fire <id>` — calls `rise_battle_covenant_via_session`, which flips the
   covenant risen and auto-engages all accepted participants.

### CmdSphinx (`sphinx`, #2640)

`src/commands/sphinx.py` — `sphinx <vow name>` renders the same three-tier verdict as the
REST endpoint (both call `judge_vow` directly; no parallel logic). v1: invocable anywhere
(Academy-room anchoring is presentation/content, not mechanics). Output prose: "The vow
will take." / "The vow would lie dormant in places: ..." / "The vow will not take — yet.
Seek: ...".

### Selectors (`world.covenants.selectors`)

`src/world/covenants/selectors.py` — shared read-only lookups used by the covenant viewsets
and the Actions (one copy, not two):

- `resolve_actor_membership(*, covenant, character_sheets, capability=None) -> CharacterCovenantRole | None`
  — first active membership in `covenant` among `character_sheets` that carries `capability`
  (a rank flag such as `can_kick` or `can_manage_ranks`), or any active membership if `None`.
- `get_active_memberships(*, character_sheet) -> list[CharacterCovenantRole]`
  — all active (`left_at IS NULL`) memberships for one character sheet, with related covenant,
  rank, and covenant_role pre-fetched.

## Induction Round-Trip

The covenant induction flow is wired end-to-end through the UI:

1. **Draft** — initiator opens `RitualSessionDraftDialog`; the COVENANT reference is
   set so `assert_initiator_can_induct` can validate the initiator's rank at draft time.
2. **Candidate accepts with role** — `RitualSessionResponseDialog` renders the
   `candidate_only` `CovenantRolePickerField` (from `input_schema.participant_fields`),
   resolves the COVENANT reference from `session.session_references` to populate the
   role picker's `covenant_type` filter, and converts the `emits_reference: "COVENANT_ROLE"`
   field value into a typed `RitualSessionReference` in the accept request's `references`
   array.
3. **Initiator fires** — `POST /api/magic/ritual-sessions/{id}/fire/` dispatches the
   induction service function, which reads the COVENANT_ROLE reference and calls
   `assign_covenant_role` to create the `CharacterCovenantRole` row.

**Test coverage:** `RitualInductionRoundTripTests`
(`src/world/magic/tests/test_session_views.py`) covers the full draft → accept-with-role
→ fire → `CharacterCovenantRole` created backend path. Frontend component tests in
`frontend/src/rituals/__tests__/RitualSessionPages.test.tsx` cover the role-picker
rendering, `emits_reference` → `references` conversion on accept, and `candidate_only`
field hiding for the initiator.

## Covenant of the Court (#1589)

A `CovenantType.COURT` covenant models a single powerful master and the servants/apprentices sworn
to them across a ≥1-tier power gulf. See ADR-0057 (amended 2026-06-30) for the design rationale.

### Model additions

- **`Covenant.leader`** — FK → `character_sheets.CharacterSheet` (`null=True`,
  `on_delete=SET_NULL`, `related_name="led_courts"`). Required for COURT, forbidden for other
  types (enforced in `Covenant.clean()`). The structural analogue of `campaign_story` on Battle
  covenants. An NPC master is an account-less `CharacterSheet` seated as the `is_leader` founder.

- **`CourtPact`** — per-(Court, servant) sworn-fealty bond.
  - `covenant` FK (PROTECT, `related_name="court_pacts"`)
  - `servant_sheet` FK → `CharacterSheet` (PROTECT, `related_name="court_pacts"`)
  - `granted_pull_cap` (PositiveSmallIntegerField) — master-set ceiling on the servant's
    Court-role thread pull level. A servant with no active pact has an effective cap of 0 and
    cannot pull their Court-role thread.
  - `sworn_at` (auto DateTimeField), `released_at` (null = still active)
  - Partial-unique constraint `uniq_court_pact_active`: at most one active pact per
    `(covenant, servant_sheet)`. Released pacts are retained as an audit trail.
  - Custom queryset: `.active()` → `released_at__isnull=True`.

### Services (`world.covenants.services`)

- **`swear_court_pact(*, covenant, servant_sheet, granted_pull_cap) -> CourtPact`** — creates an
  active pact. Raises `CourtPactExistsError` if an active pact already exists for the pair.
- **`release_court_pact(*, pact) -> None`** — soft-releases by setting `released_at = now()`.
- **`active_court_pact_for(*, covenant, servant_sheet) -> CourtPact | None`** — returns the single
  active pact or `None`.

### Gulf enforcement (`world.covenants.mentorship`)

`assert_membership_level_allowed` (COURT arm) enforces the ≥1 power-tier gulf before a servant
may join. Uses `power_tier_for_level(level) -> int` (`world/covenants/power_tier.py`): levels
1–5 → tier 1, 6–10 → tier 2, 11–15 → tier 3, etc. (band width = `TIER_ONE_MAX_LEVEL` = 5).
Raises `CourtGulfViolationError` if `power_tier_for_level(servant) >= power_tier_for_level(leader)`.
This check runs before the `MentorBondConfig` gate so it fires even without a seeded config.

### Business-driven engagement (`world.societies.on_business`, #2731)

`is_on_organization_business(character_sheet, covenant.organization) -> bool` is the one
test, shared with the organization thread's free boost (ADR-2731). It is true when any one
of three holds: a place the Court holds (owned room, a tenant or trustee lease, or an area),
a person she is dealing with whom the Court has an opinion of (its reputation for that
persona outside the Unknown band, or a nonzero `NpcRegard` held by the Court's leader), or an
active mission whose offer's NPC role fronts the Court (`faction_affiliation`), or an active
story whose `Story.organization` is the Court. A `NULL` `source_offer` (a room-trigger run)
never matches. The leader is the Court's one head: the opinion source is the Court's own
`leader.primary_persona`.

`can_engage_membership` (COURT branch in `world/covenants/handlers.py`) gates engagement on
this function. `_auto_engage_court` in `services.py` auto-engages Court servants when it holds.
Battle covenants use `not is_dormant` as their gate. Before #2731 the Court's gate was an
active Court mission alone (`court_missions.has_active_court_mission`, removed).

## Integrates With

- Magic (`COVENANT_ROLE` Thread anchor cap = `current_level × 10`, bounded for COURT roles by
  `CourtPact.granted_pull_cap` via `_bound_covenant_role_cap_by_court_grant`; `MentorsVowRitualFactory`;
  `spend_resonance_for_imbuing` hooks `fire_subrole_discoveries` after each imbue)
- Societies (`is_on_organization_business` reads missions, stories, locations, reputation and
  `NpcRegard` to gate COURT engagement; #2731)
- Mechanics (`covenant_role_bonus` in modifier walk; `level_override` via `bond_adjusted_level`)
- Items (`gear_archetype` on `ItemTemplate`)
- Combat (level terms for attack, defense, toughness and damage; the combat style's
  `armor_share_tenths` scales worn armor, #4975; `compute_party_profile` via `effective_combat_level`)
- Achievements (`CovenantRole.discovery_achievement` FK; `grant_achievement` on sub-role
  threshold crossing; `Discovery` row created on first-ever earner)
- Codex (`CovenantRole.codex_entry` FK; `CharacterCodexKnowledge(status=KNOWN)` created per
  roster_entry on threshold crossing)
- Narrative (`send_narrative_message(category=COVENANT)` for gamewide / personal discovery
  announcements; `active_player_character_sheets()` from `world.roster.selectors` selects
  gamewide recipients on first-ever discovery)

## Source

`src/world/covenants/`

- `models.py` — all covenant + mentor bond + CourtPact models
- `handlers.py` — `CharacterCovenantRoleHandler`; `currently_engaged_roles()` calls
  `resolve_effective_role` (defined in `services.py`) per row; `can_engage_membership` (COURT arm)
- `services.py` — covenant lifecycle + `resolve_effective_role` + `establish_mentor_bond_via_session`
  + `swear_court_pact` / `release_court_pact` / `active_court_pact_for` + `induct_member_via_session`
  (extended for COURT)
- `selectors.py` — `resolve_actor_membership` / `get_active_memberships`; shared by viewsets
  and the covenant Actions
- `discovery.py` — `fire_subrole_discoveries` (sub-role discovery beat)
- `mentorship.py` — `effective_combat_level` and Mentor's Vow math; `assert_membership_level_allowed`
  (COURT gulf arm)
- `power_tier.py` — `power_tier_for_level` (gulf enforcement helper)
- `factories.py` — `seed_resonance_subrole_slice`, `SubroleCovenantRoleFactory`
- `treasury.py` — `covenant_treasury`, `deposit_covenant_funds`,
  `withdraw_covenant_funds` (#2992)
- `added_effects.py` / `added_effect_summary.py` - the vow added effect read seam and the
  plain-words summary (#4581)
- `exceptions.py` — all exceptions

`src/actions/definitions/covenants.py` — nine covenant lifecycle REGISTRY Actions (seven
membership/rank lifecycle actions + `DepositCovenantFundsAction`/`WithdrawCovenantFundsAction`,
#2992)

`src/commands/covenant.py` — `CmdCovenant` telnet namespace

`src/commands/ritual_adapters.py` — `SoulTetherAdapter`, `CovenantInductionAdapter`,
`BannerCallAdapter` + `get_adapter(ritual)` registry lookup
