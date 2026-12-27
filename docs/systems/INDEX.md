# Arx II Systems Index

[Challenge meters](challenge-meters.md) covers staff presets, live ownership and progress in scenes and combat.

> Quick reference for AI agents and developers. For each system: what it does,
> key models, key functions/methods, and what it connects to.
>
> **For detailed documentation**, follow the links to individual system docs.

---

## Game Systems

### Events

Scheduled gatherings (`world/events`): an `Event` in a room, its `EventHost` faces,
`EventInvitation`s and the lifecycle actions (`actions/definitions/events.py`), reached by
`/api/events/` and the `event` command. Starting one creates its scene with owners; an
invitation records who sent it, so a block or a mute hides it
(`invitations_not_hidden`, `invited_event_ids`, `is_event_host`). Details:
[scenes.md](scenes.md) "Events obey the invariant", [../roadmap/events.md](../roadmap/events.md).

### Magic
Auras, resonances, gifts, techniques, threads and rituals: what a character can work, how a
cast resolves and what it costs. Code in `src/world/magic/`.

- Main entry points: `use_technique` (the cast), `AuthorTechniqueAction` (technique
  authoring) and `PerformRitualAction` (rituals).
- See [magic.md](magic.md), the cast lifecycle in
  [technique-use-pipeline.md](../architecture/technique-use-pipeline.md) and the power ledger
  in [power-derivation.md](../architecture/power-derivation.md).

### Scene Interaction Threads
Anchored, nestable reply threads for scene, place, and fixed-party whisper interactions,
plus the reachability rule (#3787).

- **Models:** `scenes.InteractionThread`, whose members are replies and whose anchor is
  derived as the first member with `thread_services.thread_anchor_ids` (`Min("id")`), with
  `parent` naming the enclosing thread and the top of the nesting tree derived by walking
  `parent`; nullable `scenes.Interaction.thread` identifies the thread containing an
  answer. The anchor is a member of its own thread. No dedicated anchor, timestamp, or
  top-of-tree fields or one-thread-per-anchor constraint are stored, and there is no
  `InteractionReply` bridge (ADR-0293, decision 4).
- **Write target:** serializer-only `reply_to` (`id` + RFC3339 `timestamp`).
- **Read payload:** `thread_id`, `root_thread_id` (the exchange key a nested back-and-forth
  groups by; null when the row's own thread is the root), `reply_to` (derived from the
  thread's anchor, gated on the parent's own `visible_to`); existing visibility and
  delivery rules remain canonical.
- **Reachability (#3787):** `world.scenes.reachability.persona_can_receive` is the shared
  predicate behind both the tagging refusal (`UnreachableError`, `create_interaction`) and
  the reply refusal (`InteractionThreadError`, `assign_interaction_thread`). Player-authored
  targets also pass through `block_services.social_control_excluded_target_ids` so active Block
  and IC Mute controls refuse the write without disclosing the matching moderation row. A
  Place-held
  draft may answer a Scene-held target in the same scene; the reverse direction remains
  refused. Both refusals preserve the writer's draft; reply refusals currently carry no
  venue hint. `tagReachability.ts` (#3810) mirrors tagging for a pre-emptive composer
  check. `replyReachability.ts` (#3787) remains permissive because there is no ratified
  pre-emptive refusal copy; the server remains authoritative. See ADR-0293.
- **Targeting vs. grouping (#3787):** `target_persona_ids` drives the involvement mark and
  `attention.ts`'s `direct` badge tier; it does not drive reader grouping - `getThreadKey`
  keys `action`/`outcome` mode rows by scene, not by target, so a multi-target combat round
  stays one reader group. Combat's ACTION/OUTCOME writers now pass `target_personas`
  through the shared `write_target_personas` helper, unvalidated by reachability (a
  resolved action's targets are already governed by the encounter's own targeting rules;
  Battle scenes have no location for `persona_can_receive` to test against). See ADR-0293.
- **Source:** [`scene-interaction-threads.md`](scene-interaction-threads.md).

### Traits
Character statistics and dice rolling mechanics.

- **Scale (ADR-5091, #5091; superseded ADR-0193):** storage is the fine-grained 1-100
  range for all trait values, and every surface shows the stored value for stats and
  skills alike (strength 20 reads 20, a skill at 35 reads 35). A stat point is
  `STAT_POINT_VALUE` (10); `whole_stat_points(value)` (`value // 10`) is an internal step
  for per-point formulas (fatigue capacity), never shown. CG allocates stats 10-50 in
  steps of 10 and writes them as allocated; it bridges CG skills into
  `CharacterTraitValue` rows.
- **Models:** `Trait`, `CharacterTraitValue`, `PointConversionRange`, `CheckRank`, `ResultChart`, `ResultChartOutcome`,
  `CharacterTraitChange` (#3055 acquisition-provenance ledger — durable record of every
  in-place `CharacterTraitValue.value` mutation: `character_sheet`, `trait`, `old_value`,
  `new_value`, `source` (`TraitChangeSource`: `CHARACTER_CREATION` / `DEVELOPMENT_LEVEL_UP`
  / `MATURATION` / `GM_GRANT`), optional `granting_tenure` FK (PROTECT, reserved for the
  #3055 slice-1c GM story-reward surface). Lives here rather than `world/progression/`
  despite `DevelopmentPoints.award_points` being its biggest writer — both `progression`
  and `character_creation` already depend one-directionally on `traits`, and the record
  answers a traits-domain question ("this value mutated") independent of which subsystem
  drove it. Writers: CG finalize's stat/skill baseline stamp (`_create_stat_values` /
  `_create_skill_values` / `_apply_post_cg_bonuses`, `world/character_creation/
  services.py`), `DevelopmentPoints.award_points` (level-up), and
  `world.progression.services.maturation.spend_maturation_point` /
  `sync_maturation_spends`. No production writer exists yet for `GM_GRANT`.
- **Handlers:** `TraitHandler` (via `character.traits`), `StatHandler` (via `character.stats`)
- **Key Functions:**
  - `character.traits.get_trait_value(name)` — with modifiers applied
  - `character.traits.get_base_trait_value(name)` — raw, no modifiers
  - `character.traits.get_traits_by_type(type)` — dict[name → value]
  - `character.traits.calculate_check_points(trait_names)` — weighted points
  - `character.stats.get_stat(name)`: the stored value
- **9 Primary Stats:** strength, agility, stamina, charm, presence, perception, intellect, wits, willpower
- **Trait Types:** stat, skill, modifier, other
- **Trait Categories:** physical, social, mental, magic, combat, general, crafting, war, other
- **Integrates with:** magic (intensity calculations), skills (bonuses), mechanics (modifier stacking), checks (point calculation)
- **Source:** `src/world/traits/`
- **Details:** [traits.md](traits.md)

### Skills
Character abilities with parent skills and specializations, plus weekly training
allocations that convert AP to development points.

- **Models:** `Skill` (a proxy of `Trait`, no table, #5008; see [traits.md](traits.md) "A skill
  is a Trait"), `Specialization`, `CharacterSpecializationValue`, `TrainingAllocation`
- **The rating is `CharacterTraitValue` (#5010):** a skill's rating is the skill's own
  `traits.CharacterTraitValue`, the one row the sheet shows and checks read (`skill_rating`, `set_skill_trait`
  in `world/skills/services.py`). `CharacterSkillValue` is gone. See skills.md.
- **One development ledger (#5010):** a skill's progress and rust live in its trait's
  `progression.DevelopmentPoints`; use, GM awards and training (`train_skill`) all go through
  `award_points`, which parks a skill at 19/29/39/49 and counts from its current rating. One
  weekly rust pass (the rollover's) spares a skill used or trained that week.
- **Actions:** `ManageTrainingAction` (`registry_key="manage_training"`) — shared by
  web `TrainingAllocationViewSet` and telnet `train skill` command
- **Cron:** `run_weekly_skill_cron()` (training only) registered as `skills.weekly_training` in
  `world/game_clock/tasks.py`
- **Weekly AP budget (shared with ties, #3957):** `create_training_allocation` /
  `update_training_allocation` validate the character's training total PLUS their standing
  `RelationshipAllocation` rows (`relationships.services.standing_tie_ap`) against
  `ActionPointConfig.get_weekly_regen()`. Ties and training are one weekly commitment paid
  from one `ActionPointPool`, and BOTH doors enforce it — the tie door reads
  `standing_weekly_ap` (ties + training), the training door reads its own training total
  plus `standing_tie_ap`, so neither counts a row twice.
- **Magic skills (#4450):** staff map skills to magical rolls (`MagicActivitySkill`) and to
  casts (`TechniqueStyle.skill`, `Technique.skill`; #5002), so a trained
  skill adds points to those rolls and develops from them. A new character starts with her Path's
  magic skill at 10 and character creation asks for no Anima Check (#5394). See [magic.md](magic.md) "Magical skills". Since #4457 a schooled
  character starts with the Magic skills the player spent their Tradition training points on (#4659) and CG points never buy one; `train_skill` (the one
  writer for development from training, shared with weekly training) and `points_to_next_boundary`
  are in `world.skills.services`.
- **Integrates with:** traits (skill checks), character_creation (skill selection),
  action_points (weekly AP spend), progression (`DevelopmentTransaction` rows),
  relationships (the shared weekly AP budget above)
- **Source:** `src/world/skills/`
- **Details:** [skills.md](skills.md)

### Distinctions
Character advantages and disadvantages. No CG stage of its own since #3675: each CG
chapter offers the distinctions that belong to it via `character_creation.DistinctionOffer`
rows, read through `world.character_creation.offers` (`offers_for`/
`reconcile_offer_picks`); see the Character Creation section below and
[distinctions.md](distinctions.md)'s "CG Integration".

- **Models:** `DistinctionCategory`, `Distinction`, `DistinctionEffect`,
  `DistinctionEffectRankSize` (#4660: an effect's size from one rank up),
  `DistinctionCrashoutCondition` (#5381: a condition, an amount and `needs_goal_tag`, read by
  `world.quirks.check_context.run_crashout` for every card the roller holds),
  `SocialFatiguePresenceRule` (#5381: one row for a card, four signed percents on social fatigue
  cost by how many other played characters are present, `percent_for(others)`; read by
  `world.fatigue.services.social_presence_percent`), `CharacterDistinction`
  (`from_glimpse` nullable FK → `magic.CharacterAura`, SET_NULL, #2427 — FK presence is
  the Glimpse-provenance state, mirroring `.secret`; set via
  `world.magic.services.glimpse.link_distinction_to_glimpse`/`unlink_distinction_from_glimpse`)
- **Key Methods:** `Distinction.calculate_total_cost()`, `Distinction.get_mutually_exclusive()`
- **Finalize grant sidecars (#4852, #4856, slice 6 of #4813):** `societies.DistinctionPrestigeGrant`,
  `societies.DistinctionOrganizationGrant`, `classes.DistinctionPathAspectGrant`,
  `scenes.DistinctionPersonaGrant` (a second face; worn gates the Officially dead door),
  `societies.DistinctionOrganizationTie`, read through
  `Distinction.*_grant_or_none` and priced in `effects_summary`; each raises its own ask at
  Final Touches (`character_creation.offers.final_touches_cards`). See
  [distinctions.md](distinctions.md)'s "The finalize grants of the life cards".
- **Check lane (#4638):** `DistinctionEffect.modifier_size` (Paramount refused): on a check-scoped
  target the effect reads the check value table at its holder's level and the size its held rank
  names (`DistinctionEffect.size_at_rank`: the highest `DistinctionEffectRankSize` at or below
  the rank, else `modifier_size`; rank never multiplies it, #4660, ADR-4660-A); blank keeps the
  flat per-rank value. Rank sizes are an inline on the standalone effect admin page. The list serializer's generated
  effect line names the size ("+Large <target>") for such an effect. See [checks.md](checks.md).
- **Enums:** `DistinctionOrigin` (`CHARACTER_CREATION`, `GAMEPLAY` vestigial, `GM_AWARD`,
  `ACHIEVEMENT_AUTO_GRANT`, `CONSEQUENCE_POOL`, `ENDORSEMENT_THRESHOLD`), `OtherStatus`
- **Key Services:** `grant_distinction(character, distinction, *, origin, rank=None,
  source_description="") -> CharacterDistinction` (#2037) — the single seam every in-play
  (post-CG) acquisition/rank-up goes through; `rank=None` advances one step, an explicit rank
  only raises; `origin` is stamped once at creation and never rewritten by a rank-up; raises
  `DistinctionExclusionError` on a mutual/variant conflict (service-layer port of the CG draft
  view's checks). No XP path. See [distinctions.md](distinctions.md) "Post-CG acquisition" for
  the four ratified sources (`GMAwardDistinctionAction`/telnet `grant_distinction`, achievement
  `RewardType.DISTINCTION`, consequence-pool `EffectType.GRANT_DISTINCTION`, magic's
  `ENDORSEMENT_THRESHOLD`) and the skip-on-conflict pattern each one uses.
- **Integrates with:** character_creation (draft storage; CG-only writer besides this seam and
  admin), traits (stat modifiers), gm/actions (`GMAwardDistinctionAction`, JUNIOR-tier),
  commands (telnet `CmdGrantDistinction`), achievements (`RewardType.DISTINCTION` reward
  dispatch), checks/mechanics (`EffectType.GRANT_DISTINCTION` consequence-pool dispatch), magic
  (`DistinctionResonanceGrant` — a distinction can grant/shape `Resonance` standing and
  potency, #1834; `DistinctionResonanceRankThreshold` — the reverse direction, #2037; both
  sidecar models live in `world.magic` per ADR-0010 — see below and
  [distinctions.md](distinctions.md) "Distinctions grant/shape Resonance")
- **No distinction stands for a feature's quality (#5283, ADR-5283):** a character holds a
  distinction once. The per-feature storage of #3739 and #5241 (`taken_per_feature`,
  `cg_max_rank`, `CharacterDistinction.feature_trait` / `feature_marking`, `feature_key`) is
  removed; a striking feature is stored as the allure, menace or majesty modifier itself. See
  [forms.md](forms.md) "Striking features".
- **Source:** `src/world/distinctions/`
- **Glossary:** `src/world/distinctions/AGENT_GLOSSARY.md`
- **Details:** [distinctions.md](distinctions.md)

### Checks
Check resolution engine — converts trait values to ranks and rolls against result charts.

- **Outcome tiers and the lift (#5381):** two tiers above Critical Success, Spectacular Success (3) and Inhumanly Successful (4), in `LIFTED_OUTCOME_LEVELS` (`world/traits/constants.py`) beside the five of `CANONICAL_OUTCOME_LEVELS`; Required content row `lifted-outcome-tiers`. `perform_check(..., outcome_lift=0)` moves a result up that many tiers after the outcome guarantees and stops at the top tier (`perform_check_with_modifiers` and `start_action_resolution` pass it through; the check context passes 1 when the roller spent a reverie). `world/checks/outcome_tiers.py` holds `lifted_outcome` and the one rule for a table keyed on a tier: a tier above Critical Success with no row reads the nearest lower success tier that has one (`nearest_tier_row`, `tier_read_by`, `level_read_by`, `tiers_needing_a_row`). See [checks.md](checks.md), "Outcome tiers and the lift".

- **Resisted rolls (#4418):** `ActionTemplate.resist_check_type` is the check a PC rolls when
  a story NPC uses the template on them; `mirrored_outcome(outcome)` reads that outcome from
  the NPC's side. Required content sentinel `npc-resist-checks`. See [checks.md](checks.md).
- **Models:** `CheckCategory` (`is_social`, #5381: staff tick it, and a crashout on a check in a social category pays from the social fatigue pool), `CheckType`, `CheckTypeTrait`, `CheckTypeAspect`, `CheckTypeCapabilityModifier` (#2505 — curated authored `(check_type, capability)` weight, `related_name="capability_modifiers"`), `CheckCall`/`CheckCallTarget` (#3295 — a GM's room-visible request that named targets roll a catalog check; one `CheckCallTarget` row per target, `status` PENDING/ANSWERED/DECLINED)
- **Scene check invocation (#3295, ADR-restating #2118's firewall):** every check anyone rolls in a scene is an authored `CheckType` at a `DifficultyChoice` band — never a freeform stat/skill/difficulty invention. `world.checks.catalog_invocation` is the shared resolve/find/band-validation core, consumed by the SENIOR ad-hoc `InvokeCatalogCheckAction` (#2118) and three new REGISTRY actions in `actions/definitions/scene_checks.py`: `SceneSelfCheckAction` (key `scene_self_check`, any player, SELF-only, rolls through `perform_check_with_modifiers` with the room's active scene so worn items, buffs, conditions and distinctions count (#4629), broadcasts to the room via `record_interaction`/`render_challenge_outcome_narration`), `CallForCheckAction` (key `call_for_check`, JUNIOR+ GM, creates a `CheckCall` + `CheckCallTarget` rows), `AnswerCheckCallAction`/`DeclineCheckCallAction` (keys `answer_check_call`/`decline_check_call` — a target's one-tap response; answering dispatches the same self-check core bound to the call's own check/band). None of these select, compose, or fire a `ConsequenceOutcome`/consequence pool. Telnet: `check`/`check call` (`commands/scene_checks.py`). Web: `SelfCheckPanel`/`CheckCallPromptCard` (`frontend/src/scenes/components/`) + a `CallForCheckTab` on `GMAdjudicationPanel`. When the catalog lacks a fitting check, `ProposeCheckAction` (key `propose_check_type`) routes a structured `CheckProposal` (`world.player_submissions.models`, `SubmissionCategory.CHECK_PROPOSAL`) to the staff inbox via `submit_check_proposal` — it never creates a live `CheckType` row; adoption is a separate manual staff act.
- **Seeded check types:** `Composure` (willpower-weighted; resistance-specific — seeded via `create_resistance_check_types()` in `checks/factories.py`; used by `compute_resist_increment`)
- **Key Functions:** `perform_check(character, check_type, target_difficulty, extra_modifiers) -> CheckResult`, `get_rollmod(character) -> int`, `compute_check_rating(character, check_type, extra_modifiers=0) -> int` (pre-roll total points, no dice roll — the one answer for "what does this character bring to this check"), `compute_resist_increment(defender_character, resist_effort_level, *, level_override=None, award_development=False) -> int` (#2707, ADR-0166: routes through `compute_check_rating` on the Composure CheckType, so it now carries the defender's full rating — trait, specialization, aspect, and capability points, but NOT perk points, since `compute_check_rating` takes no `situation_ctx` and `_situational_perk_check_bonus` short-circuits to 0 without one — plus the effort modifier, plus every modifier the defender carries on a Composure roll (#4720, ADR-4720: `collect_check_modifiers` with no scene, `extra_modifiers_total`; a `poise` modifier raises it, a condition's Composure penalty lowers it), clamped ≥ 0; the ACTIVE half of an opposed check. `level_override` SUBSTITUTES for the defender's resolved level so a `CombatOpponent`'s authored `level` reaches the resist path. `award_development=True` (#3066, opt-in, scene call sites only) awards the defender check-based dp for a player-declared resist effort via the same chokepoint `perform_check` uses internally), `level_opposition(check_type, *, level, character=None) -> int` (#2707, ADR-0166, #5093: the PASSIVE half — an NPC's difficulty is its level's CHECK baseline plus, when `character` is given, the acting check's aspects scored against the defender's Path (each match a share of one level's width) and the defender's active condition modifiers at their derived value, so a debuff lowers it; a player character (`is_player_character`) who is the obstacle counts as her full check total instead, `compute_obstacle_rating(character, check_type, *, extra_modifiers=0, level_override=None, stat_override=None)`, which `compute_resist_increment` is on Composure plus effort, and every other obstacle, sheeted NPC or not, counts as its level's baseline; `level_points(level)` is the character's level term, `CheckScaleConfig.level_share` x the baseline; deliberately exclusive with `compute_resist_increment` — a call site uses one or the other, never both, since an active rating already contains level points; combat's clash roll is the deliberate exception that opposes neither, staying at `target_difficulty=0` since a clash grades two rolls against each other instead)
- **Result-chart shape (#4593, slice (a) of #4551):** fifteen charts, rank difference -8 to +6; every "at least X" chance is non-decreasing across differences (data migration `0284` repaired charts -4 and -2 of production), charts -6 and -5 keep 1% and 5% Success, charts -7 (no Success, small Partial Success) and -8 (failures only) are the impossible zone, both named "Impossible", and a check read there is listed to the player with the difficulty word Impossible instead of dropped from the available-actions lists. See `docs/systems/checks.md`, "Result charts".
- **Result-chart direction (ADR-0165):** `rank_difference = roller_rank - target_rank`; positive means the roller is stronger and gets the easier chart — the convention `ResultChart.rank_difference`'s own `help_text` states and the engine computes; guarded by `world/checks/tests/test_chart_direction.py`.
- **Niche botch immunity (#4386, ADR-4386, amends ADR-0152):** a `botch_immunity` `ModifierCategory` (`world.mechanics.constants.BOTCH_IMMUNITY_CATEGORY_NAME`) whose targets name one `CheckCategory` (`target_check_category`) or one `CheckType` (`target_scope_check_type`); any modifier source can grant it. `world/checks/services.py`: `is_botch_immune(sheet, check_type)` (positive `get_modifier_total` + `get_condition_modifier_total`), `botch_immunity_sources` (the named sources), `botch_floor_level(levels)` (the level a botch rises to, for the odds previews). `_apply_outcome_guarantees(..., check_type)` floors a raw botch at Failure on every rolled check, no situation context needed, unannounced; `collect_check_modifiers` adds a value-0 `ModifierSourceKind.BOTCH_IMMUNITY` "Cannot botch: <source>" line shown to the roller and staff only. `compute_matchup(botch_immune=)` and `EvalContext.botch_immune` price it in the tuning previews. See `docs/systems/checks.md`, "Niche botch immunity".
- **The slide (#4601, slice (b) of #4551, ADR-4601-A; pin removed by #4723, ADR-4723-A):** `world/checks/slide.py` (`band_position`, `slide_chart`, `resolve_standing` -> `CheckStanding`, `CheckRoll`). Each total has a band position; the fractional difference picks chart `lo` and slides it toward `lo + 1` over its own outcomes only; one d100 face plus a fraction. Both totals count every point, modifiers included, so enough buffs lift a check off an impossible chart (#4723). Guarantees capped at the chart's best outcome. `CheckResult.standing` / `rank_text` / `standing_text`; tuning dashboard `compute_slide_table`. See `docs/systems/checks.md`, "The slide".
- **Key Types:** `CheckResult` (outcome, chart, roller_rank, target_rank, rank_difference, trait_points, aspect_bonus, level_points, specialization_points, capability_points, standing)
- **Pipeline:** trait points (weighted via CheckTypeTrait) + aspect bonus (path level) + level points (`level_points(class level)` = `CheckScaleConfig.level_share` x the CHECK baseline at the level, guaranteed on EVERY check — #2707, ADR-0166, #5093) + capability points (weighted via authored `CheckTypeCapabilityModifier` as `weight x capability_points_from_innate`, the levels above or below the innate level as points, curated gate — #2505, #5350, ADR-5350-B) + modifiers → CheckRank + band position (both sides) → the slid ResultChart (#4601) → roll+rollmod plus a fraction inside the face → outcome
- **Integrates with:** traits (lookup tables), skills (check bonuses), progression (`get_character_path_level` — sole source of a character's class level, #2707), conditions (check modifiers + `get_effective_capability_value` agency oracle for authored capability points), goals (bonuses), scenes (active resistance via `compute_resist_increment`), combat (opposed difficulty on offense/penetration/NPC-attack defense, and `CombatOpponent.level` fed into the resist path for social verbs), mechanics (`resolve_challenge()` gathers `collect_check_modifiers` once before the roll, adds the gathered `extra_modifiers_total` to `extra_modifiers` (no capability value of its own since #5350: a technique cast's value is weighed through the check's links, `cast_link_points`, and recorded as a CAPABILITY row in the stored breakdown so its modifiers add up to the roll), and stores that same breakdown on the `ConsequenceOutcome`, #4629)
- **One check display (#5373, ADR-5373-A):** `world/checks/display.py` `describe_check(character,
  check_type, target_difficulty, consequences=(), *, ...) -> CheckCard` (check name, `difficulty_word`,
  `rank_gap`, `can_kill`, one `CardResult` per success level with its `chance_percent` and `CardOutcome`
  rows, and `ModifierLine`s as size words; nothing is rolled), with `visible_modifier_rows`,
  `modifier_size`, `modifier_lines`, `pool_rows`, `hidden_consequence_ids`, `chance_percents` and
  `difficulty_word`; `world/checks/text.py` (`check_head`, `card_text`, `result_text`, `call_text`: the
  telnet form); `world/mechanics/services.py` `describe_challenge_check`. Serializers in
  `world/checks/serializers.py`: `CheckCardSerializer`, `CheckLineSerializer` (the public part of a
  stored roll, sent as `check_lines` on every Interaction payload), `ConsequenceOutcomeSerializer`
  (adds the roller's `modifiers` and `roll_breakdown`; `modifier_total` and `outcome_display` are
  gone). Endpoints: `GET /api/checks/difficulty-words/`, `/api/checks/call-preview/` (GM or staff who runs the scene) and
  `/api/checks/card/`. New fields (migration `0497`): `ConsequenceOutcome.rank_gap` and `.outcome`,
  `ConsequenceOutcomeModifier.size`, `DramaticSurgeRecord.rank_gap`, `ConditionTemplate.discovery_achievement`;
  migration `0498` renames placeholder chart names. Recorders: `roll_recorder`
  (`actions/definitions/scene_checks.py`) and `combat_roll_recorder`
  (`world/combat/interaction_services.py`). Frontend: `frontend/src/checks/` (`CheckCard`, `CheckLine`,
  `CheckModifiers`, `CheckWheel`, `useViewerSheetId`). See "One check display" in [checks.md](checks.md).
- **The GM's words (#5373, ADR-5373-B; #5405, ADR-5405):** `world/checks/gm_words.py`
  (`gm_word_difficulty`, `held_between_gm_words`, `gm_words`, `preview_check_call`);
  `GM_WORD_RANK_GAPS` (`world/scenes/action_constants.py`). Each of the six stored words is a rank
  gap from a level, and `gm_word_difficulty` is the only way from a word and a level to points.
- **What level a check is pitched at (#5405):** `world/scenes/level_services.py` (`scene_level`:
  `Scene.level`, else the running beat's `target_level`, else 1; `scene_for_character`;
  `level_for_character_scene`) and `mission_level` (`world/missions/services/resolution.py`). A
  difficulty is never scaled to the roller. See "What level a check is pitched at" in
  [checks.md](checks.md).
- **The one selection function and the wheel (#5373):** `select_consequence_from_result`
  (`world/checks/consequence_resolution.py`) is the one draw among consequence rows by tier and
  returns a `PendingResolution` with `rows` and `hidden_ids`. `world/checks/theater.py`
  (`build_wheel_payload`, `should_spin`, `deliver_wheel`) builds the two-level `roulette_result`
  payload from the chart and the authored outcomes, decides whether it spins, and delivers it on
  commit to everyone `outcome_recipients` (`world/scenes/interaction_services.py`) gives for the
  roll's Interaction, or the roller alone. See "The wheel" in [checks.md](checks.md).
- **Discoverable conditions (#5373, ADR-5373-C):** `ConditionTemplate` takes `DiscoverableContent`;
  an outcome applying an undiscovered condition is hidden on the card and the wheel;
  `_fire_condition_discovery` (`world/conditions/services.py`) credits the first character to gain it.
- **Call-time skill terms (#4450, ADR-4450):** `ExtraTraitTerm(trait, weight)` in
  `world/checks/types.py`; the keyword-only `extra_traits=()` on `perform_check`,
  `perform_check_with_modifiers`, `select_consequence`, `compute_check_rating`,
  `preview_check_difficulty` and `collect_check_modifiers` scores each term like an extra
  `CheckTypeTrait` row (a trait present twice scores twice), develops each trait once per roll,
  and adds the trait ids to the roll's `involved_traits` for capability and thread matching.
  Magic is the first user. See "extra_traits" in [checks.md](checks.md).
- **Check scale config (#5093):** `CheckScaleConfig` (`world/checks/scale_config.py`), a pk-1 singleton with `level_share` (seed 0.5); `get_singleton()`; `world.checks.services.level_points(level)` = `level_share` x the CHECK baseline at the level, plus `tier_bonus(level)`. Admin: Check scale config.
- **Tier jumps (#5093):** `LevelTier(start_level, bonus_points)` (`world/checks/modifier_models.py`, seeded 3 at 0 points and 6/11/16/21/26 at 24 points), `modifier_values.tier_bonus(level)` / `load_tier_table()`; the bonus is added in full to `level_points`, `level_opposition` and `difficulty_points`, and `slide.load_ranks()` runs the rank ladder past 30 (derived "Rank N" names). Admin: Level tiers.
- **Modifier level, size and taper (#4594, ADR-4594-A, #5093):** `ModifierSizeFraction`
  (`lane`, `size`, `fraction`: a modifier's value is fraction x one level's width), `ModifierValue`
  (an override at one exact `level`, `size`), `ModifierLevelBaseline`, `ModifierTaper`
  (`modifier_models.py`) with readers `load_value_table`, `load_taper_rules`, `level_baseline`,
  `level_width`, `rank_band_share`
  (`modifier_values.py`); enums `ModifierLane`, `ModifierSize`. `ModifierContribution` carries
  `level`/`size`/`vow_part`; `ModifierBreakdown(contributions, tapers)` tapers each kind's bonus
  and penalty piles (7/8, floor 2/3 in the example seed) and `counted()` shows the per-item count.
  `collect_check_modifiers` loads the check lane's tapers. First sized source: technique buffs
  (`TechniqueAppliedCondition.modifier_size`, `CastPowerLevel`, `CastOutcomeLevelShift`, see
  Magic). Seed cluster `modifier_values`; tuning dashboard modifier pile (`compute_modifier_pile`).
  Second sized source, worn items (#4628, ADR-4628-A): `ItemCheckModifier.modifier_size` at the
  worn instance's `QualityTier.modifier_level` (the item level rows), valued through
  `ValueTable.signed_value`; crafted modifiers are one EQUIPMENT contribution per worn piece; the
  equipment walk's vow terms (`equipment_walk_parts(...).vow_part`) ride untapered.
  Third and fourth, distinctions and scene surroundings (#4638, ADR-4638-A):
  `DistinctionEffect.modifier_size` at the holder's `CharacterSheet.current_level`, stepped up
  the size ladder by rank through `DistinctionEffectRankSize` (#4660, ADR-4660-A), through `get_modifier_breakdown(..., value_lane=ModifierLane.CHECK)` (kept in the
  CHARACTER kind); `SceneCheckModifier.modifier_level`/`modifier_size` authored together,
  valued in `_scene_check_contributions`.
  The stat lane (#4726, ADR-4726-A): `ModifierLane.STAT` rows value a buff to a stat in stored
  units and taper its piles; `TraitHandler._get_stat_modifier` totals the stat target's
  `modifier_target_contributions(sheet, target, lane=...)` (CHARACTER + EQUIPMENT, the builder
  the check seam shares) and `conditions.services.condition_target_contributions` (CONDITION),
  so every stat reader sees one buffed number.
  The maneuver effect lanes (#4876): `ModifierLane.DAMAGE`, `TO_HIT` and `PARTIAL_PROTECTION`
  value a sized modifier on those effect kinds (`EFFECT_KIND_LANE`, `ModifierTarget.value_lane`);
  `mechanics.effect_targets._modifier_total` reads a laned target through the same two builders
  and tapers by the lane's rows. A size on any other kind is refused.
  Derived amounts (#4878): `DerivedAmountMixin` (`mechanics/derived_amount_models.py`) gives
  `DistinctionEffect` and `ConditionModifierEffect` an input (`AmountInput`), a "per N" step and
  a cap; `mechanics.derived_amounts.derived_amount` computes it at read time. The target's soak
  input (#4892) is carried in `DerivedInputs.target_soak` from the technique damage step, which
  reads the opponent's before each profile (`combat.services.damage.soak.target_soak_of`), and
  from the basic Strike's damage (`_strike_damage`).
  The vow size step (#4747, ADR-4747-A): `ConditionInstance.modifier_vow_level` and
  `modifier_vow_tenths`, stamped at cast by `magic.services.modifier_sizing.caster_vow_step`
  (`VowStep`), add (value(L, size + 1) minus value(L, size)) x tenths / 10, rounded half up
  (`checks.types.round_half_up`), to each sized condition modifier as an untapered `vow_part`
  (`conditions.services._priced_sized_modifier`), on the check, opponent and stat paths.
- **Source:** `src/world/checks/`
- **Details:** [checks.md](checks.md)

### Authored Movement Redirection (#3416, ADR-0242)
Labyrinths, one-way thresholds and other special movement are authored as flow, trigger and
condition rows, never modeled per space. The seam is in `src/typeclasses/characters.py`.

- Main entry points: `Character.move_to` (emits `MOVE_PRE_DEPART`),
  `redirect_move_to_bearer_at_stage`, `redirect_move`, `advance_condition_stage`.
- See [movement.md](movement.md).

### Conditions
Lasting states on a character or object, such as poison, charm, concealment or drunkenness, and
what they change. Main entry points: `apply_condition`, `remove_condition`, `end_conditions` in
`src/world/conditions/`. See [conditions.md](conditions.md).

### Species
Species/race definitions with stat bonuses, trait-backed language fluency/comprehension (#2993,
ADR-0214), and species-gift provisioning.

- **Models:** `Species`, `SpeciesStatBonus`, `Language` (`trait` O2O to a `TraitType.LANGUAGE`
  `Trait` — per-character fluency is the ordinary `CharacterTraitValue`; `is_universal` grants at CG
  regardless of species/Beginnings), `CharacterSheet.current_language` / `Interaction.language` FKs,
  `SpeciesGiftGrant` (through-model: species → MINOR `Gift` + optional `drawback_condition`/
  `benefit_condition` FKs to `conditions.ConditionTemplate`, optional `drawback_distinction`
  FK to `distinctions.Distinction`, and `cg_point_cost` (PositiveInteger, default 0);
  natural key `(species, gift)`; `clean()` asserts `gift.kind=MINOR`; FK direction
  specific→general per ADR-0010. Four independent, freely-combinable balance shapes —
  condition drawback, benefit condition, drawback distinction, CG point cost — plus the
  all-null/0 free-weak-gift default; per-species shape assignment is lore-repo content.
  See [species.md](species.md).)
- **Key Services:** `provision_species_gifts(sheet, *, resonances=())` (`world/species/services.py`) —
  mints the MINOR `CharacterGift`, the latent level-0 GIFT thread (via
  `provision_latent_gift_thread`), applies any drawback/benefit condition, and grants any
  forced `drawback_distinction` (via `distinctions.services.grant_distinction`,
  `origin=DistinctionOrigin.SPECIES`) idempotently; called from `finalize_magic_data`
  (CG, after the Major-gift block). See ADR-0071. `cg_point_cost` is summed across the
  selected species + ancestors into the `"species"` line of
  `CharacterDraft.calculate_cg_points_breakdown()` (character_creation).
  Appetites (#2853, ADR-0182): `services/appetites.py` (upkeep/glut/Ravenous/regen-skip),
  `services/feeding.py` (`feed_anima` + feed/drain consent resolvers), models
  `AppetiteUpkeep`/`AppetiteUpkeepReceipt`/`FeedingRecord`, `FeedingRestraintAward` (graded
  restraint, #5353), `CharacterAnima.glut`;
  `vitals.mark_fed_to_death` is the NPC gorge-kill seam. See magic.md.
  Sunlight bane/allergy (#2846, ADR-0179): `sun_exposure.felt_sun_exposure` (graded
  breakdown), `sun_sensitivity.sun_sensitivity_for`/`sun_severity` (tag-anchored tier →
  severity), `reconcile_sunlight_exposure` + `reconcile_sun_exposure_safely` (movement/
  cron/equip/position triggers; staged condition sync), `sun_refuge.find_sun_refuge`/
  `flee_to_sun_refuge` (AFK auto-flee), `species_innate_distinction_ids` (CG gate),
  `tasks.sun_reconcile_tick` (`species.sun_reconcile` cron), factories
  `ensure_sunlight_exposure_content` (staged template) + `ensure_sunlight_distinctions`
  (Bane/Allergy: Sunlight anchor rows); PLACEHOLDER constants in `sun_constants.py`.
  Moon control (#2845, #4802, ADR-4802): `moon_pull.felt_moon_pull`/`moon_clarity_instance_value`,
  `moon_sensitivity.reconcile_moon_pull` (the sweep: fires the character's moon
  `ControlLossTrigger` through `world.conditions.control_loss`; band applies Berserk and forced
  shift) + `reconcile_cani_unease` (umbrella flavor state),
  `moon_provisioning.ensure_lycan_battle_form` (lazy battle-form provisioning),
  `tasks.moon_reconcile_tick` (`species.moon_reconcile` cron), factories
  `ensure_moon_bound_distinction`/`ensure_moonlit_unease_condition`; seeded content in
  `_seed_moon_content` ("The Wolf's Fury" grant); Berserk production seed + Restore-to-Sense
  removal effect and compulsion rows in `world/conditions/berserk_content.py`; compulsion
  resolution in `world/combat/compulsion.py` (see the Losing control entry below);
  `moon_constants.py` keeps only the pull's own magnitudes.
  Losing control (#4802, ADR-4802): see `docs/systems/conditions.md`.
  Language mechanics (#2993, ADR-0214): `language_constants.py` (`Fluency` bands
  broken/conversational/fluent, `BAND_KEEP_RATIO`, `FLUENT_GRANT_VALUE=70`),
  `language_services.py` (`garble_text`, `speech_seed`, `fluency_value`, `effective_band`,
  `render_speech` — deterministic per-viewer comprehension, live-recomputed on every render, never
  snapshotted), `provision_starting_languages(sheet, *, beginnings)` (universal + Beginnings/species
  grant at CG, called from `finalize_magic_data`); actions `set_language`/`train_language`
  (`actions/definitions/language.py`) + telnet `speak`/`train_language`
  (`src/commands/language.py`); `say`/`whisper`/`mutter` resolve a per-utterance language
  (`_resolve_spoken_language`, `actions/definitions/communication.py`); `GET
  /api/species/my-languages/` (`MyLanguagesViewSet`). See species.md's Language Mechanics section.
  **Comprehension from active conditions + XP locks (#4090, ADR-0214 amendment):**
  `comprehension_value(sheet, language)` / batched `comprehension_values(sheet_ids, language, *,
  trained_by_sheet=None)` (`language_services.py`): trained fluency plus active-condition
  `ConditionModifierEffect` bonuses toward the language trait's `ModifierTarget`, listener-side
  only, via `conditions.services.condition_modifier_totals_by_sheet`;
  `condition_language_bonuses(sheet)` backs the sheet's temporary rows. Weekly training dp rates
  are tuned on the singleton `LanguageTrainingConfig` (admin, TUNING dashboard entry;
  `language_progression.get_language_training_config`); a LANGUAGE trait's
  `DevelopmentPoints.award_points` parks one rating below an authored `TraitRatingUnlock`,
  discarding surplus dp instead of banking it, until `purchase_language_breakthrough(sheet,
  language)` spends XP (telnet `progression unlock language=<id>`; see progression.md's Unlock
  Shop).
- **Key Methods:** `Species.get_stat_bonuses_dict()`, `Species.is_subspecies`
- **Layered species (#5612, ADR-5612):** `Species.is_layered` / `base_from_parent`; the
  `base_species` FK on `CharacterSheet`, `Kinsperson` and the draft
  (`selected_base_species`, `second_parent_base_species`); `Beginnings.allowed_base_species`.
  `world.species.layers.species_layers(species, base_species)` (every species a character
  carries, base first), `has_eternal_youth`, `layered_display_name` ("Human Vampire").
- **Integrates with:** character_creation (Beginnings.allowed_species, CG points
  breakdown, `provision_starting_languages` at CG finalize), forms (physical traits — per-species
  palettes + `is_required` identity markers on `SpeciesFormTrait`), roster heredity (Parent Dominance
  species inheritance, #2815 / ADR-0173), magic (GIFT thread via
  `provision_latent_gift_thread`), scenes (`Interaction.language` + per-viewer comprehension in
  interaction serializers, #2993), conditions (drawback/benefit condition application),
  distinctions (forced drawback distinction grant)
- **Source:** `src/world/species/`
- **Details:** [species.md](species.md)

### Forms
What a character's body looks like: traits, markings, alternate selves, disguises and what a
viewer can read. Code in `src/world/forms/`. See [forms.md](forms.md).

### Appearance & Identity (architecture)
How the face a character wears, the real body, disguise and the written description combine
into what a viewer sees. See [appearance_and_identity.md](appearance_and_identity.md).

### Classes (Paths)
Character paths with evolution hierarchy through stages of power; also owns the
per-class, per-stage health rate authoring and the primary-class level service.

- **Models:** `Path`, `CharacterClass`, `CharacterClassLevel`,
  `ClassStageHealthRate` (authored per `(CharacterClass, PathStage)`;
  `health_per_level` SmallInt — the HP gained per level while in that stage band;
  unique `(character_class, stage)`), `DistinctionPathAspectGrant` (#4852, slice 6 of
  #4813: a card's bonus on the holder's Path's stronger Aspect, Capable Mentor; creation's
  finalize resolves the heaviest `PathAspect` through
  `character_creation.offers.strongest_path_aspect` and writes one `CharacterModifier`
  sourced to the pick; see [classes.md](classes.md))
- **Enums:** `PathStage` (Prospect L1, Potential L3, Puissant L6, True L11,
  Grand L16, Transcendent L21)
- **Key Services (`world.classes.services`):**
  - `stage_for_level(level) -> PathStage` — maps a class level to its PathStage band
    (breakpoints L1/3/6/11/16/21; clamps <1 to PROSPECT).
  - `set_primary_class_level(character, character_class, level) -> CharacterClassLevel`
    — upserts the primary class level and triggers a full `recompute_max_health_with_threads`
    so vitals reflect the new level immediately. **Always use this, never mutate
    `CharacterClassLevel` rows directly.**
  - `ensure_default_character_class() -> CharacterClass` — get-or-creates the single
    shared placeholder `CharacterClass` (`DEFAULT_CHARACTER_CLASS_NAME`, "Adventurer")
    every character is stamped with pre-class-selection (#3038); CG finalize and the
    #2121 `select_initial_path` recovery seam both call it before stamping level 1.
- **Key Methods:** `Path.parent_paths`, `Path.child_paths` (evolution hierarchy)
- **The Path's magic check (#5394, ADR-5394):** `Path.stats` (M2M to `Trait`, stats only,
  migration 0498) lists the stats a magic check of a character on the Path rolls, each at
  full weight; `Path.cached_stats` is its prefetch target, in name order. The Path's magic
  skill is its casting style's (`Path.style.skill`, read through
  `magic_skills.path_magic_skill`). A Path holds as many stats as its stage number:
  `PathAdminForm` refuses more and allows fewer, and the Required content row
  `path-stat-counts` lists every active Path whose count differs.
- **Integrates with:** progression (level requirements), character_creation (Prospect
  selection), vitals (`derive_base_max_health` reads `ClassStageHealthRate` + `stage_for_level`)
- **Source:** `src/world/classes/`
- **Details:** [classes.md](classes.md)

### Areas
The tree of areas that rooms sit in, from a building up to a plane, with the world map,
presence and travel, area quality, room descriptions and the staff world-builder. Code in
`src/world/areas/`.

- Main entry points: `containing_areas`, `get_rooms_in_area`, `where_listing`, `find_route`,
  `TravelAction`, `declare_elevation`, `set_footprint`, the `world_builder` actions.
- See [areas.md](areas.md).

### Locations (Ambient Value Cascade)
Room and area values that cascade through the `Area` hierarchy (ambient stats, resonance,
hazard shelter, comfort), plus deed ownership and tenancy. Code in `src/world/locations/`.

- Main entry points: `effective_value`, `hazard_is_covered`, `felt_exposure`,
  `effective_owner`, `has_standing`, `grant_tenancy`, `set_primary_home`.
- See [locations.md](locations.md).

### Positioning (#530 + #1017 + #1018 + #2006 + #2209)
Named places inside a room, the edges between them and who stands where: movement, flight,
falls, walls, Ramparts, features and the tactical map. Code in `src/world/areas/positioning/`.

- Main entry points: `move_to_position`, `force_move_to_position`, `find_path`,
  `instantiate_blueprint`, `position_graph`, `MoveToPositionAction`, `CmdPosition`.
- See [areas.md](areas.md), "Positioning Submodule".

### Apartments (#5819)
A bedroom for every new character, in buildings that grow by themselves off a staff-made
Circle. Code in `src/world/apartments/`.

- Main entry points: `grant_apartment`, `grant_for_beginnings`, `grant_for_mission`,
  `apply_template`, `KnockAction`, `VisitAction`.
- See [apartments.md](apartments.md).

### Instances
Temporary rooms spawned on demand for missions, GM scenes and the like, and torn down after.
Code in `src/world/instances/`.

- Main entry points: `spawn_instanced_room`, `complete_instanced_room`.
- See [instances.md](instances.md).

### Realms
The game world's realms (Arx, Luxen and others) and their public pages: testament, societies,
houses and organizations, boards and roster. Code in `src/world/realms/`.

- Main entry points: `RealmViewSet` (`/api/realms/`), `realm_by_slug`.
- See [realms.md](realms.md).

### Weather (Climate baseline + transient weather — #1522)
Regional climate and changing weather, which feed comfort and shelter and are readable from
telnet and the web. Code in `src/world/weather/`.

- Main entry points: `roll_and_echo_weather`, `roll_region_weather`, `current_conditions`,
  `get_effective_climate`, `get_effective_weather`.
- See [weather.md](weather.md).

### Societies
Social structures, organizations, reputation, and legend tracking.

- **Models:** `Society`, `OrganizationType`, `Organization` (`admits_player_characters` #4852 — a player may join from creation; the organizations of a realm with it are `character_creation.offers.organization_choices`), `DistinctionPrestigeGrant` and `DistinctionOrganizationGrant` (#4852, slice 6 of #4813 — a card's starting prestige, paid once at finalize by `renown.apply_starting_prestige` through `award_deed_prestige`, and the membership a card opens, seated through `join_organization`; see [societies.md](societies.md)), `DistinctionOrganizationTie` (#4856 — a card's tie at Final Touches: a membership at the entry rank or renown at `types.FAVORED_FLOOR` with one of the realm's admitting organizations of its `org_type`), `OrganizationRank` (`can_resolve_appeals` #3293 — leader gate for appeal resolution; `can_declare_standing` #3290 — leader gate for standing declarations, alongside `can_invite`/`can_kick`/`can_manage_ranks`/`can_lead_rituals`), `OrganizationMembership` (`favor` + `favor_note`, #4106, ADR-0327: the organization's verdict on a standing member, in favour / in disgrace / exiled, distinct from `exiled_at` which removes them), `OrganizationMembershipOffer`, `OrganizationOffice` (#2239 — named portfolio: `slug`/`title`/`holder`/`feeds_check`), `OrganizationObligation` (#2428 — personal Golden Hare debt: `debtor` CharacterSheet → `creditor` Organization, `origin`/`state` TextChoices, never deleted; distinct from `currency.OrgObligation`'s org-to-org tithe/tax), `OrgAppeal` / `OrgAppealSignon` (#3293 — appeals to organizations: free-text IC ask, OPEN → GRANTED/DECLINED/WITHDRAWN, partial-unique one OPEN appeal per (org, petitioner); see ADR-0231 for the Appeal/Petition vocabulary split), `SocietyReputation`, `OrganizationReputation`, `OrganizationReputationEvent` (#4448 - one recorded change to an organization's reputation of a persona: `reputation` FK, `cause` (`OrganizationReputationCause`), applied `amount`, `value_before`/`value_after` (staff only), `tier_before`/`tier_after`, nullable citation FKs `legend_entry`/`mission_deed`/`secret`/`stake_resolution`/`standing_declaration`/`source_event`; `clean()` enforces the citation per cause), `OrganizationReputationReasonLine` (#4448 - staff-authored player reason text, one row per cause, `{tier}`/`{title}`/`{organization}`/`{other_tier}` tokens), `NamedOrganization` (#4473 - an organization a `MissionRenownAward` or LEGEND_AWARD `ConsequenceEffect` names as HARMED/HELPED; one owner, `only_if_exposed` on harmed rows, `base_amount` on consequence rows), `DeedOrganization` (#4473 - which organizations a `LegendEntry` or `MissionDeedRecord` named), `OrganizationRelation` (#4473 - staff-authored RIVAL/ALLY follow of another organization's reputation changes, `share_percent` 1 to 50), `StandingDeclaration` (#3290 — leader favor/disfavor audit row: `organization`/`target_persona`/`declared_by_persona` FKs, `direction` (`StandingDirection` FAVOR/DISFAVOR), `delta_applied`, `citation`, `game_week` FK (rate-limit key), `created_at`; unique per (organization, target_persona, game_week)), `LegendEntry`, `LegendSpread`, `LegendHonor` (#3466 — paid testimony that
  raises a deed's `base_value`), `LegendLevelCalibration` (#3466 — per-level honor Hare
  cost/value-added/title-threshold dials)
- **`Vacancy` model (#3648, ADR-0273):** an opening on a staff-minted family's org
  (`organization`, `name`, `description`, `importance`/`presumed_importance`,
  `cg_point_cost`/`cost_per_influence` priced via `cost_for(influence)`, `rank`,
  `kin_pool`/`kin_node` (at most one; sets `basis` to `kin`, else `retainer`),
  `holder_kinsperson` (#3983 — the NPC filling a retainer opening; distinct from
  `kin_node`, which marks a *kin* vacancy on the family's claim path — a Household
  member is a retainer with a holder, never a kin vacancy),
  `count_remaining` (blank = standing, always open), `allowed_upbringings`,
  `is_active`). `NaturalKeyMixin` + `CreditedContent` (visible
  in the Authoring Workbench) but not in `CONTENT_MODELS`: it belongs to one
  installation's family, not the corpus. `OrganizationMembership.vacancy` FK records
  which Vacancy a membership was taken through. `houses.almanach.add_household_member`
  (#3983) is the service seam that mints/updates a FILLED retainer Vacancy for a house's
  household, and `open_household_position` the one that posts an EMPTY one; both refuse when the
  house has no `family` on record. Vacancy is unique on `(organization, name)`, so each row is
  KEYED by its holder (`Ward: <name>`) or by the job (`Master-at-arms`), never by the relation;
  `household_position_label` turns that key back into the label the household read shows.
- **`vacancy_services.py` (#3648):** `reachable_vacancies(draft, *, require_open=True)`,
  open (unless `require_open=False`, used by CG draft validation re-checking an
  already-selected Vacancy), realm-matched, Upbringing-gated CG offer;
  `take_vacancy(vacancy_id)`, locks and claims one opening inside the caller's
  `transaction.atomic()`, raising `VacancyExhaustedError` if closed. Consumed by
  `character_creation.services._bind_vacancy` at finalize.
- **Office services** (`office_services.py`, #2239): `appoint_office` / `vacate_office` / `office_holder` / `holds_office`
- **Obligation services** (`obligation_services.py`, #2428): `settle_obligation(obligation, token)` (redeems the Hare via `currency.redeem_favor_token`, flips `OWED` → `SETTLED`, stamps `settled_at`/`settled_by_token`; raises `ObligationNotOwedError` if not `OWED`) / `has_open_obligation(sheet, org)` (read-only gate for training/entrance flows)
- **Reputation reasons** (`reputation_reasons.py`, #4448): `reason_lines_by_reputation(reputation_ids)` (newest three lines each, one query), `reason_line(event, copy)`, `copy_by_cause()`; `notifications.notify_reputation_tier_change(event)` sends the RENOWN message on a tier change. `renown.bump_organization_reputation(persona, organization, delta, *, cause, <citation>, scale_gain=True)` is the one writer and records an `OrganizationReputationEvent` in the same transaction; after a change from play it ripples each `OrganizationRelation` follower's share as `RELATED_ORGANIZATION` (one step; #4473). **Named organizations** (`named_organizations.py`, #4473): `mission_reactions(award)` / `consequence_reactions(effect, tier_multiplier)` build `NamedReaction`s, `reaction_total(reaction, archetypes)` sizes one (principle adjustment capped at half the base, never across zero), `react_to_named_organizations(...)` applies them for an open act or holds the harmed ones as victims on a secret for a covert, contained or private act; `renown.fire_renown_award(named_reactions=, mission_deed=)` and `services.create_legend_event(named_reactions=)` are the two callers' seams; `RenownMagnitudeAward.named_organization_award` sizes a mission reaction.
- **Standing declarations** (`standing_services.py`, #3290): `declare_standing(*, organization, target_persona, declared_by_persona, direction, citation)` rank-gates on `can_declare_standing`, gates DISFAVOR through the #2170 antagonism-consent seam (the All Antagonism `SocialConsentCategory`, `ANTAGONISM_CATEGORY_KEY`, the same one `world.secrets.services.accusation_permitted` consults for frame-job denounce, #5412), rate-limits to one declaration per (organization, target_persona) per IC `GameWeek`, applies the PLACEHOLDER `STANDING_DECLARATION_FAVOR_DELTA`/`STANDING_DECLARATION_DISFAVOR_DELTA` (`constants.py`) via the existing `bump_organization_reputation` (never a parallel writer), and mints the `StandingDeclaration` audit row. Typed errors: `NotAuthorizedToDeclareStandingError`, `InvalidStandingTargetError`, `StandingConsentBlockedError`, `StandingRateLimitedError`.
- **Appeal services** (`appeal_services.py`, #3293): `lodge_appeal` / `signon_appeal` / `resolve_appeal` (rank `can_resolve_appeals` or staff) / `withdraw_appeal` (petitioner-only) / `can_resolve_org_appeals(persona, organization)`, `asks_hidden_from_members(asks, memberships)` (#5846: the open appeals and applications to join that a block or mute keeps out of a reader's list; `appeals_hidden_from_members` asks it for appeals)
- **Enums:** `ReputationTier`, `OrganizationMembershipOffer.Kind`, `OrganizationMembershipOffer.Status`, `StandingDirection` (#3290 — FAVOR/DISFAVOR), `OrgAppealState` (OPEN/GRANTED/DECLINED/WITHDRAWN)
- **Key Services:** `ensure_default_rank_ladder`, `join_organization`, `leave_organization`, `invite_to_organization`, `apply_to_organization`, `accept_invitation`, `decline_invitation`, `accept_application`, `decline_application`, `promote_member`, `demote_member`, `expel_member`
- **Action Keys:** `org_invite`, `org_apply`, `org_join`, `org_leave`, `org_promote`, `org_demote`, `org_expel`, `declare_standing` (#3290 — direction kwarg picks FAVOR/DISFAVOR, shared by both telnet subverbs and the web dialog), `org_appeal_lodge`, `org_appeal_signon`, `org_appeal_resolve`, `org_appeal_withdraw` (#3293)
- **Telnet:** `org <subverb>` command (`favor`/`disfavor <person> in <org>=<citation>` added #3290); `appeal <org>=<title>/<body>` / `appeal list <org>` / `appeal signon <id>[=<note>]` / `appeal resolve <id>=grant|decline/<answer>` / `appeal withdraw <id>` (`CmdAppeal`, #3293); `accept org` / `decline org` offer responses
- **DRF:** `OrganizationViewSet` (`?name=` iexact filter), `OrganizationMembershipViewSet`, `OrganizationRankViewSet`, `OrganizationMembershipOfferViewSet` (+ `respond` detail action, #3412 — `POST /offers/{id}/respond/` accept/decline via the existing `membership_services` functions, no staff bypass, matching telnet's `accept org`/`decline org`), `OrganizationReputationViewSet`, `OrgAppealViewSet` (list/retrieve + `signon`/`resolve`/`withdraw` actions, member-gated: members + own appeals), `StandingDeclarationViewSet` (#3290 — public read, unlike the self-scoped reputation viewset; writes go through `declare_standing_action`, never a POST here), `DeedViewSet` (#3466 — public read of active `LegendEntry` rows + `honor` detail action, `POST /deeds/{id}/honor/`), `LegendEventViewSet` (#3466 — public read of `LegendEvent` rows + `establish` detail action, `POST /events/{id}/establish/`; both honor actions dispatch through `PerformRitualAction` against the seeded "Rite of Honors" ritual, never `honor_deed` directly) at `/api/societies/organizations/`, `/api/societies/memberships/`, `/api/societies/ranks/`, `/api/societies/offers/`, `/api/societies/reputations/` (self-scoped org standing, #1446), `/api/societies/standing-declarations/`, `/api/societies/appeals/`, `/api/societies/deeds/`, and `/api/societies/events/`
- **Principle Axes:** mercy, method, status, change, allegiance, power (-5 to +5)
- **Battle Legend (#3467):** `apply_battle_legend_awards` delegates to
  `world.battles.legend_settlement`. A battle prices from the beat it was fought over
  (`activate_stakes_for_battle` locks that contract), so the flat 25/12/15 constants are
  retired. ADR-0080 is preserved: a war's *stakes* stay un-scaled by who turned up,
  while each individual's *Legend* prices on their own `personal_risk` — different
  questions. A battle with no staked beat has no target level, hence no station, hence
  no advancement Legend. ADR-0122's curation survives (RESCUE/ROUT/BREACH, per-kind
  titles) and its standout stacking is preserved battle-side.
- **Mission Legend (#3468):** both mission Legend paths price through
  `world.missions.services.legend_pricing`. A mission is its own settled context —
  its template's `risk_tier` is the declaration and the bottom of its level range
  (`mission_level`, #5405) is the threat level, so no `StakeContractActivation` is consulted (which is what makes the
  deferred POST_CRON payout tractable, since the contract has long closed by cron
  time). `_grant_legend_points` is unsealed: a queued `LEGEND_POINTS` row now mints a
  priced solo deed stamped at station, and a row that prices to **zero** still flips
  `applied` — "correctly priced to nothing" is a settled outcome, not a fault.
- **Legend settlement (#3463, ADR-0249):** Legend is **settled at the end of a story
  unit**, never minted at the act. `world.societies.legend_settlement.settle_legend_for`
  is the single seam (#4599, ADR-4599: per participant danger x worth x stage x fight
  size, every percent a `LegendSize` row, authored amounts are ceilings; the peril floor
  and `LegendSettlementConfig.risk_floor` are gone; adapters
  `world.combat.legend_settlement` and `world.missions.services.legend_pricing` join the
  stories and battles ones): personal danger (risk priced against each earner's OWN
  level via `SettlementParticipant.personal_risk`), held-objective share, station stamp (`LegendEntry.earned_at_level` =
  `min(earner level, threat level)`), and a standout pass that pays brilliance even on
  a lost unit (ADR-0122 generalized past `Battle`). New models: `LegendContribution`
  (the ledger, written at the `perform_check` chokepoint; `success_level` is
  SERVER-ONLY), `RenownMagnitudeAward` and `LegendSettlementConfig` (authored tuning,
  with the Python constants demoted to fallbacks). `societies` stays the reusable
  primitive — consumers adapt into the seam (ADR-0010);
  `world.stories.services.legend_settlement` is the stakes-contract adapter and
  `world.scenes.beat_selectors` shares the scene→running-beat precedence chain with
  the #3433 risk badge. Station is stamped but NOT folded into `base_value`, and
  `station_multiplier()` is applied on read by `LegendRequirement`, so retuning never
  requires recomputing history and `CharacterLegendSummary` stays the tale-worth total.
- **Rite of Honors (#3466, ADR-0252, ADR-0253):** `world.societies.honors.honor_deed` —
  spend Golden Hares + write a public journal to raise a witnessed deed's `base_value`, or
  establish a fresh solo deed for an act settlement never credited. Capped at
  double `LegendEntry.original_base_value` (**ADR-4599**, superseding ADR-0252), and it
  refuses any character one account plays. Establishing refuses when the honoree already has an
  active deed anchored to that event (one deed per act, not one per honorer); a struck
  (`is_active=False`) deed proves nothing, counts toward no station max, and blocks nothing.
  Unrestricted by life-state (honoring the dead is by design). New models: `LegendHonor`
  (the paid testimony — deed/honorer/journal/Hares spent/value added/`established_deed`;
  story-significant, never hard-deleted, struck via the deed's own `is_active`),
  `LegendLevelCalibration` (per-level Hare cost/value-added/title-threshold dials; authored,
  deliberately-unguarded lookups). Dispatched by the seeded "Rite of Honors" `magic.Ritual`
  row (`SERVICE` kind, `hedge_accessible=False` — a Gifted rite) via both telnet
  (`commands.ritual.CmdRitual`, free-text grammar special-cased for this one ritual) and web
  (`DeedViewSet.honor` / `LegendEventViewSet.establish`, both converging on
  `PerformRitualAction`, never calling `honor_deed` directly). **Titles retarget to Persona
  in the same PR (ADR-0253):** see the Achievements section's `PersonaTitle` entry — a deed
  earned behind a mask titles the mask and can never surface on the character sheet.
- **Legend deed from crossing:** `LegendEntry.audere_majora_crossing` — reverse OneToOne to `AudereMajoraCrossing` (magic app); set when `cross_threshold` mints a deed via `fire_renown_award` + `_mint_crossing_deed`.
- **Scandal reach fork (#1464, ADR-0082):** `world/societies/scandal.py` —
  `route_deed_reach` runs at scene-deed birth (`create_solo_deed` /
  `create_legend_event`, both now taking `archetypes=`): scandal = archetype
  dot ≤ `SCANDAL_THRESHOLD` per society (`scandalous_societies`); private or
  successfully-contained scandalous acts mint an act-anchored contained
  `Secret` (blackmail material); public news/leaks set `societies_aware`,
  fire `apply_archetype_society_reputation`, and scale `spread_multiplier`
  by the involved personas' fame (`FAME_SPREAD_FACTORS`). Containment (#1824):
  a declared `WitnessApproach` (`WITNESS_APPROACHES` registry — intimidation /
  seduction / manipulation→Con-or-Deceive / bribery / household;
  `witness_approaches_for(character, household=)` is the one eligibility
  predicate; a declared bribery attempt tags the deed with the `bribery`
  CrimeKind), else the legacy auto-pick (Household Command for own-household
  witnesses, Con/Intimidation by stat). Both rolls are Normal at the level of the roller's
  scene, harder for each witness (#5405). Act-time Stealth is wired:
  `concealed=True` on the deed services rolls `reduce_witnesses_by_stealth`
  (weakest link on group events; full success sheds all outsiders AND
  auto-contains via `fully_concealed`); a Stealth mission `ChallengeApproach`
  declares it (`ResolutionContext.chosen_approach` → `_legend_award`).
  Untagged deeds skip the fork.
- **`Organization`/`Society` as `NpcRegard` target (#1717):** either can now be the *target* (not
  holder) of a notable NPC's external opinion — see the Regard bullet in the NPC Services
  section above.
- **Integrates with:** realms (Society.realm FK), character_sheets (Persona for identity; `OrganizationObligation.debtor` FK, #2428), currency (`OrganizationObligation.settled_by_token` → `FavorTokenDetails`, string FK + `obligation_services.py` deferred-imports `redeem_favor_token`; FK direction societies→currency, ADR-0010 — currency never imports societies for this), magic (Audere Majora crossing deed via `AudereMajoraCrossing.legend_entry`), secrets (contained-scandal minting + exposure, #1464), justice (leaked crimes mint heat via the knowledge seam, #1765), actions (shared `action.run()` / `dispatch_player_action()` seam), battles (consumer — `world.battles.legend_wiring` calls `create_legend_event`/`create_solo_deed` from a battle-conclusion hook, win-gated Legend, #2184; FK direction battles→societies, ADR-0010 — this app never imports `world.battles`)
- **Source:** `src/world/societies/`
- **Details:** [societies.md](societies.md)

### Houses (#1884)
Noble and merchant houses: titles, domains, succession and house politics. Code in
`src/world/societies/houses/`.

- See [houses.md](houses.md). Organizations and societies are in [societies.md](societies.md).

### Goals
A character's goals with their goal points, written progress against one goal, a bonus on a check from one goal, and a monthly award for completing one. Goal domains were removed by #5381, and so were short term and long term: a character's goals are one numbered list.

- **Models:** `CharacterGoal` (`title`, `description`, `ordinal`, the goal's number, unique for its character, `points`, `status`; read off the sheet through the `goal_rows` handler, ADR-0278; who can see a goal is the goal's own since #5381, which replaced #4106's "the owner's and staff's only"), `GoalJournal` (points at one `goal`, or names none; an entry about a like or a struggle is one of these with a `QuirkJournalLink` in quirks, ADR-5381-K), `GoalBonusUsage` (shares the character sheet's key: `day`, `used`; what the day's budget of goal bonuses is counted from). A goal used on a stored check is recorded by `TaggedCheck` (Quirks below); `GoalApplication` was removed by #5381
- **Goal points:** `get_total_goal_points` (30 plus the `goal_points/total_points` lever) and `get_goal_point_limit` (30 plus `goal_points/per_goal_limit`); `validate_goal_points` is the one check, run by play, the character creation draft's save and finalize. Only active goals count; an active goal holds at least 1 point
- **Write services:** `set_character_goals` (no limit on how often; a row with an `id` changes that goal in place; completed goals are never touched), `log_goal_progress` (against one goal or none; the one journal and the one weekly XP cap for goal and quirk entries alike), `complete_goal` (the month's first completion pays 10 XP through `award_xp`) in `services.py`; `GoalError` user-safe exception in `types.py`
- **Bonus:** `get_goal_bonus(goal)` is the one goal's points plus the `goal_points/flat_bonus` lever, times the `goal_percent/all` lever; a player gets it through the check context (`open_check_context`), one use a day for the character (`get_daily_application_budget`). The budget is counted from use, in a stored scene, an ephemeral one or none: `use_goal_bonus(sheet)` counts one under the sheet's row lock and answers False past the budget, `goal_bonuses_used_today(sheet)` reads the count, `return_goal_bonus_use(sheet)` gives one back for a roll that did not happen (ADR-5381-J)
- **Action-backed (#1350, ADR-0001):** `set_character_goals` / `log_goal_progress` / `complete_goal` Actions wrap the services; web `CharacterGoalViewSet`/`GoalJournalViewSet` + telnet `CmdGoal` converge on `action.run()`. Telnet names a goal by its number (`goal set 2 points=5`), and `goal log like=<n>` or `struggle=<n>` writes the entry about a quirk; `GET /api/goals/journals/?goal=` gives one goal's entries. Telnet `goal record [<goal>]` lists each use of a goal and `goal note <record number>=<text>` writes the note on one (the `annotate_tagged_check` action, see Quirks below)
- **Web surface (#3045, #5381):** `GoalsPanel` (`frontend/src/goals/components/`), mounted on
  `XpKudosPage`, lists the goals with the points used out of the total, sets the active goals
  ("Edit Goals"), completes one ("Complete"), takes an inactive one up again ("Reactivate")
  and writes a progress entry against one goal ("Log Progress"). The character's own player
  also works on goals from the sheet (`frontend/src/quirks/components/sheet/OwnEntries.tsx`,
  #5381): one numbered list with the points used of the total, each goal opening to its
  record of uses, its notes and its journal, with Edit, Complete, Retire and Reactivate.
  Another player reads a goal only in the sheet's "Known for" list.
- **Integrates with:** progression (XP rewards), mechanics (the goal levers, read through `lever_total`), character creation (draft goals run the same check), actions (write paths Action-backed)
- **Who can see a goal (#5381):** each goal carries `visibility`, `is_shareable`, `public_reach` and `rumor_secret` from `world.secrets.entry_visibility.VisibleEntry`, set through `set_entry_visibility`; the goals update takes the four fields on each row. See Quirks below
- **Source:** `src/world/goals/`
- **Details:** [goals.md](goals.md)

### Quirks (#5381)
A character's likes and struggles, written by the player, the rule for who can see a like, a struggle or a goal, and the store of reveries. A roll its player says is about a goal or a quirk is a tagged check; a tagged check that fails is a crashout.

- **Reveries:** `ReveriePool` (shares the character sheet's key: `held`), `ReverieEarning` (character, game week, `source` like / struggle / goal, `count`; unique on the three; no column holds a weekly total), `QuirkConfig` (one row at pk 1, `get_singleton()` falls back to unsaved field defaults: 7 held, 1 a week from each source, the crashout's numbers, the goal completion XP). `reveries_held(sheet)`, `reverie_limit(sheet)`, `reveries_per_week(sheet, source)`, `earn_reverie(sheet, source) -> bool` (pays only while the source has count left this week and the character holds fewer than the limit; a full pool writes nothing), `spend_reverie(sheet) -> bool`. Levers `reverie` / `held_limit`, `likes_per_week`, `struggles_per_week`, `goals_per_week`. `GET /api/quirks/reveries/` returns `{held, limit}`. Written progress on a goal earns the goal source's reverie (`log_goal_progress`). The lift a reverie buys is `perform_check(outcome_lift=)`, see Checks

- **Names (ADR-5381-I):** what a like, a struggle and a goal are called is three rows of `EntryNames` in `world/secrets/constants.py` (`LIKE_ENTRY_NAMES`, `STRUGGLE_ENTRY_NAMES`, `GOAL_ENTRY_NAMES`; helpers `one_of_entries`, `either_entry_name`, `all_of_entries`). `QuirkKind` and `EntryKind` take their labels from them and expose `.names`; every refusal, lever reading, help text and telnet word that names a kind is put together from them. The web's rows are `ENTRY_LABELS` in `frontend/src/quirks/labels.ts`. The stored value (`struggle`) is separate. The negative quirk was named Hang-up before 2026-12-05
- **Models:** `Quirk` (character sheet, `kind` like or struggle, `name`, `description`, `status` active / inactive / hidden, and the four visibility columns). No point value. Read off the sheet through `CharacterSheet.quirk_rows`
- **Visibility (shared with goals):** `world/secrets/entry_visibility.py`: `VisibleEntry` (abstract base), `clean_visibility_choice`, `set_entry_visibility` (the one writer; makes, rewrites and lets go of a rumor's `Secret`), `sync_rumor_secret`, `entries_shown_to_others` (the one read rule), `rumor_levels`. A rumor is a `SecretProvenance.PERSONAL_ENTRY` secret at the level the player chose; level 1 is seeded with gossip (`gossip.seed_gossip`)
- **Services:** `create_quirk`, `update_quirk`, `delete_quirk`, `entry_has_record` (blocks deleting an entry with a record: any `TaggedCheck` naming it, and for a goal its written progress) in `services.py`; `QuirkError` in `types.py`
- **The check context (`check_context.py`):** `CheckContext` (a goal, a like or struggle, spend a reverie); `check_context_from_ids` reads the request fields `tag_goal_id`, `tag_quirk_id`, `spend_reverie`; `open_check_context(sheet, context, *, check_type) -> OpenedCheckContext` before a roll (the goal's bonus within the day's budget and counted against it, the `tagged_check_tier` difficulty step, the reverie taken) and `settle_check_context(opened, check_result, *, interaction=, consequence_outcome=, recorded_act=, ephemeral=)` after it (writes `TaggedCheck`, pays a reverie on Success or better, runs `run_crashout` on Failure or worse). Both functions also kindle the moments of the tags (#5618). A failed goal roll or a released context takes its own kindling back; `store_check_context` / `open_stored_check_context` / `release_check_context` for an action declared now and rolled later (`StoredCheckContext`); `tag_interaction` for a tag with no roll. Wired into the plain scene roll, the scene action, the scene cast, the mission step and the combat action (a focused declaration's dispatch kwargs, read in `CombatRoundContext` and rolled in `resolve_pc_technique`; `read_stored_check_context`, `move_stored_check_context` and `release_unrolled_combat_contexts` keep, carry and drop a context on a combat round row)
- **The crashout (`check_context.py`):** `run_crashout(sheet, tagged_check, check_result)` on a tagged roll whose final result is Failure or worse: `crashout_fatigue_for(sheet)` (`QuirkConfig.crashout_fatigue`, 10, scaled by the lever `crashout` / `fatigue_percent`) into the pool `crashout_pool(check_type)` names (social when `CheckCategory.is_social`, else mental, never physical); `QuirkConfig.crashout_dismay` (2) points of `QuirkConfig.dismay_condition` (none while it is empty; Required content row `dismay-condition`); each `distinctions.DistinctionCrashoutCondition` row of a card the roller holds (`needs_goal_tag` rows only on a roll about a goal), through `apply_condition` / `advance_condition_severity` so the bearer's build rate applies, a first application then placed at the stage its points reach by `conditions.services.set_stage_from_severity(instance)` (2 Dismay is below Alas's 10, so no level); and `crashout_line(pool, zone)`, the owner's one line, sent to the roller alone through `tell_player`
- **Records:** `TaggedCheck` (character, goal, quirk, `outcome`, `check_type`, `consequence_outcome`, `interaction` + `interaction_timestamp`, `recorded_act`, `goal_bonus`, `reverie_spent`, `note`, `game_week`, `development_settled`); nothing is written in an ephemeral scene. `GET /api/quirks/tagged-checks/` (`?goal=`, `?quirk=`; staff `?character=`), `PATCH /api/quirks/tagged-checks/{id}/` (the player's note). `TaggedCheck.rolled_check` names the check for a reader (the record's own `check_type`, else the stored roll's). Read-only admin list, limited to the records staff may read by `readers.records_staff_may_read()`, the filter the API applies to staff
- **Rewards from a tagged check (`rewards.py`):** `tagged_nomination_awards(nominations)` (a character's second nomination award of the week, on a curve of its own from `QuirkConfig.tagged_check_first_xp` (3): the distinct people who nominated the character's interactions that carry a rolled tagged check, paid once for the week whatever and however many the entries and interactions were, reason `ProgressionReason.TAGGED_NOMINATION`, read by the weekly nomination settlement); `process_weekly_tagged_development(game_week)` and `weekly_tagged_development_task()` (the levers `tagged_development` / `struggle`, `like`: development for a successful roll, once for the roll and once more for each nomination, to the skills and held specializations of `TaggedCheck.check_type`, up to `tagged_development_weekly_cap(sheet)`, 100 times the level; registered in the weekly rollover; `TaggedCheck.development_settled` stops a second run); `tagged_resonance_bonus(act)` (the levers `tagged_resonance` / `quirk`, `goal`, added once in `record_pending_mark`)
- **Who reads a tag (`readers.py`):** `check_context_payload(interaction, viewer)` feeds the scene feed's `check_context`: tags to their player and staff, "a reverie was spent" to the roller, the scene's GM and staff, a very private interaction to its player alone, nothing on the live frame
- **API:** `GET/POST /api/quirks/my-quirks/`, `PATCH/DELETE /api/quirks/my-quirks/{id}/`, scoped to the active character by `X-Character-ID`
- **Journal entries about a quirk (ADR-5381-K):** `log_quirk_entry(character=, quirk=, title=, content=, is_public=)` writes a `GoalJournal` entry through `log_goal_progress` (the shared weekly XP cap, no reverie) and a `QuirkJournalLink` (one-to-one to the entry, RESTRICT to the quirk) naming the quirk; an entry is about a goal, a quirk or nothing, never two; a quirk with an entry is never deleted (`entry_has_record`). `GET/POST /api/quirks/journals/` (`?quirk=`, `?kind=`, paginated, the writer's own); telnet `goal log like=<n>|struggle=<n> title=<text> content=<text> [public]`; web hooks `useQuirkJournalsQuery` / `useCreateQuirkJournalMutation` (no page yet)
- **Actions and telnet:** `create_quirk` / `update_quirk` / `delete_quirk` and `annotate_tagged_check` (the player's note on one use of their own record; the web PATCH and telnet both run it) in `actions/definitions/quirks.py`; telnet `quirk`, typed as `like` or `struggle` (`commands/quirks.py`), with `record [<n>]` and `note <record number>=<text>`, which `goal` takes too
- **Sheet:** `quirks` (owner and staff) and `known_for` (anyone else: well known entries and learned rumors of likes, struggles and goals; `character_sheets.serializers.known_for` is the one read, also behind telnet `sheet/known`; it takes a required `identity_revealed` and lists nothing while the character presents a mask the viewer has not seen through or a named alternate identity). On the web (`frontend/src/quirks/components/sheet/`): the character's own player works on Likes, Struggles and Goals on the private sheet (`OwnEntries`: visibility, each entry's record of uses with its notes, its journal, and the changes the server allows), another player reads the one "Known for" list (`KnownFor`), and staff and the waiting sheet read the entries with no control (`ReadOnlyEntries`); the page draws what the server sent and decides nothing about who may read an entry
- **Character creation:** `draft_data.quirks` and four visibility keys on each draft goal; finalize writes them in `_write_entry_visibility`
- **Integrates with:** secrets (a rumor is a Secret; gossip finds a level 1 rumor), goals (the shared visibility base), character sheets (the payload), character creation (draft and finalize), actions
- **Source:** `src/world/quirks/`, `src/world/secrets/entry_visibility.py`
- **Details:** [quirks.md](quirks.md)

### Journals
What a character writes, who may read it, and what happens to it after death. Code in
`src/world/journals/`. See [journals.md](journals.md).

### Fatigue
Physical, social and mental fatigue: what an action costs and how it comes back. Code in
`src/world/fatigue/`. See [fatigue.md](fatigue.md).

### Action Points
The pool of time and effort that actions spend, regained daily and weekly. Code in `src/world/action_points/`.
See [action_points.md](action_points.md).

### Codex
Lore storage and character knowledge tracking.

- **Models:** `CodexCategory`, `CodexSubject`, `CodexEntry`, `CharacterCodexKnowledge`, `OrganizationCodexGrant` (#3780: an entry an organization's active membership knows, the Deity Editor's Obscure tier; applied on `join_organization`),
  `CodexEntryFiling` (secondary cross-listing of an entry under a second subject;
  ADR-0275)
- **Key Methods:** Character learning from starting choices or teaching; `services.
  file_entry_under`/`unfile_entry` are the only sanctioned way to add/remove a filing.
  Reach tooling (#3775, ADR-0303): every grant model (`BeginningsCodexGrant`,
  `PathCodexGrant`, `DistinctionCodexGrant`, `TraditionCodexGrant`,
  `OrganizationCodexGrant`, `RealmCodexGrant`) has `holder_roster_entries()`, and
  `services.grant_to_current_holders(grant)` hands its entry to everyone already
  holding the group; `species_holder_roster_entries(entry)`/
  `grant_entry_to_species_holders(entry)` are the species-side equivalent.
- **Visibility (ADR-0221):** entries are the only unit of secrecy; categories/subjects
  with no visible entry in their subtree are hidden by every endpoint. Reader knowledge
  is the union across the account's characters (`?character=` narrows; `known_by`
  per-character breakdown in entry payloads) — `CodexVisibilityMixin` in
  `world/codex/views.py`; the account's knowledge map is `Account.cached_codex_knowledge`
  (#3597), cleared on every knowledge write, so the mixin holds no per-request state.
  Staff accounts (`is_staff`) see every entry with full content; GMs are not staff
  (#3775, ADR-0303)
- **Art (#2408):** `CodexEntry.art` — nullable FK → `evennia_extensions.Media`,
  `SET_NULL`; illustration rendered in the codex-modal lore-card (`CodexModal.tsx`).
  No art set falls back to the existing placeholder convention.
- **Quote (#3776 Task 10):** `CodexEntry.quote` — optional `CharField` (max 300, blank
  hides it), an italic intro line meant atop any entry's page; general-purpose (not
  worship-specific) so `worship.WorshippedBeing.codex_entry` (below) can reuse it.
  Exposed as `quote` on both entry serializers and drawn as the opener of the entry page
  and the modal (#3780).
- **Companion (#4198, ADR-4198):** `CodexEntryDetailSerializer.companion` - the facts an
  entry's owner shows beside the prose (a rail of groups) and under it (sections), from a
  provider the owner registers at `ready()` through `codex/companions.py`
  `register_companion`; the Codex imports no owner. Rides the prose's research gate; a
  line to another entry is drawn only when the reader may open it
  (`types.CompanionReader`). The deity's provider is `worship/companion.py`; cards,
  gifts and species are open slots. Web: `frontend/src/codex/components/Companion.tsx`.
- **Integrates with:** action_points (teaching costs), consent (visibility), character_creation (starting knowledge), evennia_extensions (`Media`, art)
- **Source:** `src/world/codex/`
- **Details:** [codex.md](codex.md)

### Help entries (#5346)
Out-of-character explanations a heading or field label links to. The codex is game lore and
never holds them (ADR-5346).

- **Store:** Evennia's own `HelpEntry` (read by telnet `help`). `world.help` adds
  `HelpHoverText` (the mouse-over text, one-to-one) and `HelpTextVersion` (each text a save
  replaced); `character_creation.CGExplanationVersion` does the same for CG copy.
- **Key functions:** `world.help.services`: `readable_help_entries`, `find_help_entry`,
  `save_help_entry`, `restore_help_text`, `follow_heading_rename`, `staff_contributor`.
  `world.character_creation.cg_copy`: `save_cg_copy`, `restore_cg_copy`, `before_text_change`.
- **API:** `/api/help/entries/` (read: signed in; write: staff; no delete) and the staff-only
  `/api/character-creation/copy/{key}/`.
- **Frontend:** `frontend/src/help/`: `HelpProvider`, `HelpWord`, `HelpPanelSlot`,
  `HelpEditSwitch`, `HelpEditor`, `CardWordsEditor`.
- **Rewording a card from the web (#5654, ADR-5654):** with the Edit switch on, a card on a
  character creation page opens `CardWordsEditor`: its name and description
  (`world.distinctions.card_words.save_card_words`, `/api/distinctions/card-words/{id}/`) and
  each effect's words and hover text (`world.mechanics.target_words.save_target_words`,
  `/api/mechanics/target-words/{id}/`; `ModifierTarget.player_words`, read through
  `world.mechanics.levers.target_words`). Staff only, text only, no delete; replaced texts are
  kept in `DistinctionTextVersion` and `ModifierTargetTextVersion`
  (`core.kept_text.KeptTextVersion`, `web.api.kept_text_views.KeptTextViewSet`).
- **Details:** `docs/systems/help.md`

### Investigation & Discovery
The mystery core loop: a clue points at something worth finding (codex entry, mission, a
held captive to rescue, a character secret, or a masked identity); players acquire clues by
**searching** a room, via passive **triggers**, or by an NPC **revealing** one (#3428), then
resolve them automatically or through a collaborative **research project**.

- **Models:** `Clue` (DiscriminatorMixin — `target_kind` ∈ CODEX / MISSION / RESCUE / SECRET /
  PERSONA_LINK / ITEM + a per-kind FK; never exists without a target. PERSONA_LINK (#2120) is
  the documented multi-discriminator exception: `target_persona` + `target_persona_linked`, both
  FKs → `scenes.Persona`, required together. ITEM (#2540 exact-pointer ruling) is a second such
  exception: `target_item_template` (required, FK → `items.ItemTemplate`) + optional
  `target_item_instance` (FK → `items.ItemInstance`, must match the template's instance when
  both set) — template-only means "any of this kind", instance-pinned means "this exact one".
  ITEM has no "already known"/AUTOMATIC-grant concept; the held `CharacterClue` row IS the
  knowledge, read by `scenes.boon_services.character_has_item_pointer`. Also carries a
  `NaturalKeyMixin` `slug`
  (#2451) and is a `CONTENT_MODELS` citizen — a `Clue` now exports/imports as
  lore-repo content, natural-keyed by slug), `CharacterClue` (held-clue, roster-scoped),
  `RoomClue` (search-anchored placement + `detect_difficulty_level` + `eligibility_rule` +
  `fixture_key`), `ClueTrigger` (passive on-entry placement + `eligibility_rule` +
  `fixture_key`), `ResearchProjectDetails`
  (the clue a `ProjectKind.RESEARCH` project researches toward)
- **Staff authoring (#2451, epic #2436 slice 4):** `RoomClue`/`ClueTrigger` both carry
  a nullable-unique `fixture_key` (same pattern as `RoomProfile.fixture_key`),
  set when placed from the staff world-builder canvas. `staff_place_clue`/
  `staff_remove_clue`/`staff_place_clue_trigger`/`staff_remove_clue_trigger`
  (`src/actions/definitions/world_builder.py`, `category="world_builder"`,
  `StaffOnlyPrerequisite`-gated) place/hard-delete these rows; the grid bundle
  format gains `clues`/`clue_triggers` sidecar sections (keyed by `fixture_key`,
  referencing rooms by their `fixture_key` and the clue by its `slug`), upserted
  by `grid_import.load_grid_bundles()`'s 5th pass and report-never-deleted when a
  fixture-keyed row is absent from a reimported bundle.
- **Authoring the clue itself (#3432):** `author_clue`
  (`src/actions/definitions/world_builder.py`, `category="world_builder"`,
  `MinimumGMLevelPrerequisite(GMLevel.SENIOR)` — staff bypass built in) mints the `Clue`
  row (name/description/target_kind/target ids; `slug` generated + uniquified), closing the
  admin-only gap the staff-authoring canvas above left. **SECRET-target clues are
  additionally staff-only** (no GM-scoped secrets listing exists yet) — canon-creating
  surfaces gate hard by owner ruling; see the system doc's "Authoring the clue itself"
  section. Frontend: the shared `AuthorClueDialog`
  (`frontend/src/clues/components/`), reached from `PlaceClueDialog`'s "New clue…" and
  `StaffSecretsPanel`'s "Author a clue to this secret".
- **Key functions (`world/clues/services.py`, `research.py`):** `find_clue(roster_entry, clue)`
  (#4331, the one "found a clue" entry point: `acquire_clue` + `grant_clue_target` when AUTOMATIC), `acquire_clue`
  (hold-only primitive),
  `target_already_known`, `clue_target_kind_allowed(account, target_kind)`
  (#3566 - the clue-authoring policy as one callable: staff → anything,
  SENIOR+ GM required otherwise, SECRET staff-only; shared by `author_clue`
  and the stake reward-line CLUE-sink gate), `search_room` (Search check per hidden clue), `grant_clue_target`
  (AUTOMATIC resolution — codex KNOWN / rescue mission / secret fact / persona-link
  `PersonaDiscovery` via `_grant_persona_link_target`, #2120 — the only in-game
  `PersonaDiscovery` producer; mask piercing stays GM-authored per ADR-0033), `maybe_grant_clue_triggers`
  (on room entry), `plant_rescue_clue` / `clear_rescue_clues` (#931), `start_research_project`
  / `contribute_research` (floored CHECK→progress) / `resolve_research` (RESEARCH handler —
  CODEX/SECRET/MISSION targets grant to every distinct contributor; MISSION grants via
  `staff_assign_mission`, log-and-continue per contributor, #3429)
- **Action:** `SearchAction` (`actions/definitions/investigation.py`) — AP + mental fatigue
  via the declarative cost on the `Action` base; rolls the seeded "Search" CheckType
- **NPC reveal (#3428):** `npc_services.OfferKind.CLUE_REVEAL` +
  `ClueRevealOfferDetails` — a role-anchored acquisition surface parallel to Search/triggers;
  see the "NPC Services" system entry above and `docs/systems/npc-lifecycle.md` for the
  interaction-loop side, and `investigation_and_discovery.md`'s "Acquisition surfaces"
  section for how it composes with `acquire_clue` / `grant_clue_target`.
- **Two-layer gating:** the detect (skill) check *and* an `eligibility_rule` predicate on
  each placement (access layer; empty rule = open to anyone)
- **Read surface (#1575):** `GET /api/clues/held/?character_sheet=<id>` (`MyHeldCluesView`,
  `HeldClueSerializer`) — the held-clue *journal*, scoped to characters the requester plays
  (`for_account`; no cross-player leak). Web `CluesTab` on `CharacterSheetPage` (own character
  only). A telnet `sheet/clues` section + active-research "pursuit" tracking are follow-ups.
- **GM search surface (#3566):** `GET /api/clues/search/?q=` (`ClueSearchView`,
  `IsAuthenticated` + `IsGMOrStaff`) - a small picker endpoint for the stake
  reward-line editor's CLUE sink, not a general clue browser. Filters to
  `RESOLVABLE_CLUE_TARGET_KINDS`, then policy-filters each row through
  `clue_target_kind_allowed` for the requester; returns at most 25
  `{id, name, target_kind}` rows (`ClueSearchResultSerializer`).
- **Integrates with:** codex (codex-target grant via `add_progress`), missions
  (`grant_rescue_mission` for RESCUE's AUTOMATIC mission target; `staff_assign_mission`
  for a RESEARCH-resolved MISSION target, #3429), projects (RESEARCH kind), captivity
  (RESCUE clues planted on capture / cleared on resolution), predicates (eligibility),
  checks (`perform_check`), actions (search), narrative (trigger notification + RESEARCH
  MISSION-grant story text), typeclasses (`Character.at_post_move` trigger hook)
- **Source:** `src/world/clues/`
- **Details:** [investigation_and_discovery.md](investigation_and_discovery.md)

### Secrets (#1334)
Hidden facts about a character — cover identities, crimes, private distinctions, secret
relationships. The privacy layer for the mystery loop: **bio/story stay public**, sensitive
info is *relocated* into Secrets that must be earned and shared. A Secret is the missing 4th
primitive alongside Distinction / Condition / Resonance. *Slices 1–3 (content model, discovery,
secret-tab display) + the #1269 distinction migration + the **act-anchor cross-link** (#1573 —
`legend_deed`/`mission_deed`/`scene`, one act = one secret) + the **blackmail → leverage loop**
(#1680) are built; action-anchored minting and the PersonaDiscovery subsumption are later slices.*

- **Models:** `Secret` (subject-anchored to a `CharacterSheet`, which **owns** it — single-owner,
  no shared/group rows; `level` 1–4 / `category` FK / `consequences` — each may be Unknown;
  `provenance` ∈ GM / action / player-flavor; `author_persona` for OOC attribution;
  `subject_item_template`/`subject_item_instance`, nullable FKs → `items.ItemTemplate`/
  `ItemInstance` — #2540 exact-pointer ruling, an optional "this secret is about an item"
  pointer, same shape as `Clue`'s ITEM target; dependency stays specific→general per
  ADR-0010, `secrets` points items-ward, never the reverse),
  `SecretCategory` (staff-editable lookup; null category = Unknown), `SecretKnowledge`
  (roster-scoped held record with partial-knowledge layers — fact / `knows_category` /
  `knows_consequences`, monotonic; tracks *others* learning a secret),
  `Leverage` (#1680 — standing coercive hold `holder_sheet → subject_sheet`, `founded_on` a
  `Secret`; minted by a successful Blackmail; over the face its secret is about, #5403).
  `Secret.subject_persona` (#5403) is the face a secret is about (null = the PRIMARY face);
  `Secret.subject_face` / `subject_name` and `about_face_q` are the one way to read it
- **Blackmail → leverage loop (#1680):** the `Blackmail` social action (register-gated by a
  `blackmail` `SocialConsentCategory` at `FRIENDS_WHITELIST` default, resolved by the defender's
  plausibility band, ammo = a `SecretKnowledge` you hold about the target) mints `Leverage`.
  Spend it two ways: **`coerce`** (`CoerceAssetAction`) extracts an NPC that does not answer for itself (unheld, or held by a GM or Guide; an NPC a
  staff account holds is refused like a player character, #5439) as a
  `COERCION` `NPCAsset` of a chosen kind (a played/piloted target keeps agency — routed back to
  the register); **`reveal_secret`** (`reveal_leveraged_secret`) exposes the secret to the
  subject's societies and spends the leverage. Services in `world/secrets/services.py`
  (`mint_leverage` / `has_leverage` / `character_knows_secret` / `reveal_leveraged_secret`) +
  `world/assets/services.py` (`coerce_into_asset`).
- **Invariant:** anchor-scales-with-level — only Level-1 player-flavor may be free-authored
  (it carries no mechanical effect, so its truth is moot); heavier secrets must be GM- or
  action-anchored, so player flavor can never masquerade as canon (`Secret.clean`)
- **Key functions (`world/secrets/services.py`):** `author_secret`, `author_player_flavor_secret`,
  `grant_secret_knowledge`, `secret_known_to`, `set_secret_act_anchor` /  `secrets_explaining`
  (the act-anchor cross-link both directions, #1573)
- **Frame-jobs / accusations (#1825, ADR-0114):** `SecretProvenance.ACCUSATION` — a
  player-authored false scandal about *someone else*, exempt from the player-flavor caps so it
  carries weight + mints heat/reputation like a true scandal (falsity emergent). `mint_accusation`
  (thin over `author_secret`) + `accusation_permitted` (consent gate: the target's All Antagonism
  group, #2170, #5412; NPC always frameable). `MintAccusationAction` (key `mint_accusation`), telnet
  `accuse <char> = <claim>` (`commands/social/accusations.py`). A *criminal* accusation bridges
  into pursuit heat justice-side via `AccusationCrimeClaim` + `file_criminal_accusation`
  (see Justice, #1825) — wild L2 (named crime, no real deed → easily refuted) vs L3 frame
  (a real deed pinned on someone who didn't do it → robust)
- **Counter-play, secrets side (#1825):** `gossip.plant_smear` (one-move L1 smear:
  Gossip roll gates mint + heat seed + counter-clue; the clue's level is the smearer's level
  plus the roll's tier minus one, #5405; `SmearAction`, `gossip smear`),
  `gossip.refute_accusation` + `AccusationRebuttal` (the consentless defense — partial
  compensating reversal; Normal at the author's level, else the refuter's scene's level,
  harder for a graver charge, #5405; `RefuteAccusationAction`, `accuse/refute`),
  `reverse_secret_exposure` (the shared compensating-bump seam; full reversal =
  justice's nullification), public `hub_area_for`/`societies_for_area`/`heat_for` seams.
- **Reach (#4085, ADR-0324):** `SecretGossip.area` is the highest area a rumor has climbed
  to; `gossip.climb_gossip` moves it up a parent each time heat meets that level's
  `GOSSIP_CLIMB_THRESHOLDS` entry (merging rows that meet), every hub inside the reach hears
  it (`areas.services.containing_areas`), and it never descends. No region rung exists.
  The evidence/frame/nullify/denounce/case-file machinery is justice-side (see Justice)
- **Discovery:** secrets are a `Clue` `target_kind` (`SECRET` + `target_secret` FK) — found
  through the same Search / `acquire_clue` loop; `grant_clue_target` teaches the fact
- **Staff authoring (#3266):** `AuthoredSecretViewSet` at `/api/secrets/authored/`
  (`IsAdminUser`, no player IC scope): list (`?subject=` required), create, patch, and a
  `categories` action; no delete (secrets are story data). `AuthoredSecretSerializer` fixes
  provenance server-side (`GM_AUTHORED` + `author_persona=None`) and exposes `author_secret`'s
  `subject_aware` kwarg; `SecretVictim`/`archetypes` (reputation) stay admin-only, off the API (a `SecretVictimInline` on the Secret admin, #4448; `secrets.services.add_secret_victim` is the service seam a spy job's residue uses).
  Frontend: `StaffSecretsPanel` + `AuthorSecretDialog`, staff-only-mounted on
  `CharacterSheetPage`.
- **Hooks and truths (#4397):** `Secret.hook` (nullable self-FK, `truths`; one level, same
  subject, `Secret.clean`); `author_truth` (subject-unaware, under a hook), `hooks_for_subject`
  + `truths_by_hook`; read and written by the table GM at
  `GET/POST /api/gm/tables/<table>/players/<sheet>/hooks/` (`gm.services.may_read_table_hooks`,
  `table_seats_sheet`); the Hooks tab on the table page. See secrets.md "Hooks and truths".
- **Codex boundary:** cut on *authorship* — Codex = canon lore (lore-authority, reviewed);
  Secret = self-serve hidden fact about a concrete entity
- **Source:** `src/world/secrets/`
- **Links (#4528):** `Secret.about_persona` (who it is about when not the subject) and `Secret.story` (the story anchor), staff-set; `CharacterDistinction.secret` is a plain FK so one secret holds many distinctions, ticked from the Secret admin (`set_secret_distinctions`).
- **Details:** [secrets.md](secrets.md)

### Justice (#1765)
Local law + persona pursuit heat: how actively local forces hunt a *persona* in an *area* —
distinct from `SocietyReputation` (regard). Laws are per-area data rows resolving
most-specific-wins up the `Area` tree; knowledge propagation is the accrual engine
(hot where the deed is *known*, falloff emergent); jurisdiction scopes minting and
reading to the enforcing society's dominion (ADR-0080 — sanctuary and cross-border
immunity are the same mismatch rule). Masks (TEMPORARY personas) deliberately soak
heat; identity-association copies it (`associate_heat` — the #1334 outing seam).
Lifecycle (#1826, `justice/lifecycle.py`): **lie low** (`LieLowState` — declared
go-to-ground: ×`LIE_LOW_DECAY_MULT` decay in the area + CRIME_KICKUP collection
malus for member orgs; broken by any IC action there — interaction or fresh heat);
**bribe** (`attempt_bribe` — coin sink scaled by heat, `perform_check`-banded;
botch mints a `bribery` crime); **pardon** (`pardon_persona` — magistrate office
or org leadership of the enforcing society; `PardonGrant` audit + public feed
item); **wanted visibility** (`wanted_rows_for_area` — at/above
`WANTED_VALUE_FLOOR` the warrant flips public: tier + presented name + crime
kinds, never numbers; `GET /api/justice/wanted/` also carries the area's
awaiting-trial `held` list — public record, the help-the-accused discovery
seam — and `viewer_can_pardon` for the lord's-grant control gate; the room
hub payload (`_get_hub`, flows room_state serializer) exposes `area_id` so
the frontend `WantedBoard` renders at notice boards/criers, and `CrimeTab`
shows the captive's own case + stand-trial control via `GET
/api/justice/my-case/`).
Pipeline (#2378, `justice/pipeline.py`): guard pressure is **event-driven rolls
against active public play** — the trigger ladder (`maybe_guard_encounter`) fires
on NPC transactions at wanted, any public interaction at hunted, room arrival at
max (hooks: `dispatch_offer_effect`, the interaction seam, `Character.at_post_move`;
never offline, never private rooms). Evasion check → escape / seen (+heat) /
captured (`resolve_guard_encounter`); capture brigs via captivity and opens a
`JusticeCase`. **The trial waits on the captive** (`initiate_trial` — the accused's
argument check, nobody prosecutes); others can only help
(`submit_exculpatory` — threshold releases outright; manufactured evidence
exposed backfires on the SUBMITTER). Sentences scale with prosecution weight
(fine/brig/humiliation/exile), a society's `SentenceLadderRung` can override the
kind on repeat offenses (`ARENA_TRIAL` seeded but INERT pending the combat
substrate); **the lethal wall holds** (ADR-0023):
`PlayerData.lethal_consequences_opt_in` + an exhausted case (`failed_outs`)
gate PC execution — NPCs may hang; a non-opted PC's terminal instead lands
BANISHMENT, the non-lethal terminal ADR-0233 adds (amends ADR-0023's scope
note, doesn't supersede it).

**Sentence enforcement (#2378, `justice/sentences.py`):** `schedule_sentence`
dispatches a TRIED case's verdict to its enforcement path; `sentence_sweep_tick`
is the daily cron (`justice.sentence_sweep`) that serves matured BRIG_TERM
releases and carries out (or voids, on rescue/pardon) due terminal sentences.
EXILE mints an `ExileDecree` + floors/holds heat at `pin_heat_for_decree`
(shared with terminal BANISHMENT) and ejects to `Area.exile_destination`
(`eject`, null-safe); returning under an active decree mints its own
`breach-of-exile` CrimeKind heat (`pipeline._mint_breach_heat`) and forces a
near-auto-botch evasion roll unless magically concealed (`is_magically_concealed`
— seam, always False today, TehomCD's detection substrate). CONFISCATION seizes
carried goods into the area's Brig room (`room_features.brig_services
.find_brig_for_area`/`brig_has_capacity` — also the capture-time custody route,
promoted from #1862) or falls back to a double-rate fine. HUMILIATION applies a
clamped deed-prestige hit (`apply_humiliation`, mechanics-only — Apostate authors
the real copy), persisted onto `JusticeCase.humiliation_prestige_hit`. **Two-layered
humiliation (#2378 follow-up, ADR-0235):** a PERMANENT physical brand
(`mint_humiliation_brand` — documented no-op seam, scar substrate, TehomCD's
domain) atop a TEMPORARY reputational layer (the prestige hit + a persona-scoped
examine/profile explanation, `active_humiliation_mark` → `PersonaSerializer
.humiliation_mark`) that fades at `HUMILIATION_TERM_DAYS`, restored by
`sentence_sweep_tick`'s `_sweep_humiliation_restores` leg (ADR-0081 "automatic
gain" nuance addressed in ADR-0235 — it's a reversal of the sweep's own earlier
automatic loss, not new value). `active_public_marks(area)` derives the wanted
board's public record (no stored row) from live humiliations/decrees/pending
terminals, surfaced on `GET /api/justice/wanted/`'s `records` field and `GET
/api/justice/my-case/`'s sentence/countdown fields; a sentenced verdict also
fires a `tidings` VERDICT feed item. `justice/notifications.py`:
`notify_verdict`/`notify_verdict_safely` deliver a verdict/carried-out/voided
notice (three DISTINCT bodies — a voided terminal never re-sends
sentence-affirming copy) to the case's reachable audience (accused + exculpatory
submitters — accusers/victims deliberately out of scope, ratified #2378
follow-up: broader reach lives in the area-scoped public record instead, never a
direct push); `notify_brig_visitation` OOC-adverts a served brig term to the
accused's active friends. Public records are permanent IC history — removed
only via pardon/exoneration (ratified #2378 follow-up, ADR-0235).

- **Models:** `CrimeKind` (normalized vocabulary; **content rule: no sexual crimes,
  ever**), `AreaLaw` (`heat_weight` posture + `exempts`), `DeedCrimeTag`
  (→ `LegendEntry`), `CharacterCrimeNote` (→ `CharacterSheet` × `CrimeKind` + a note: the
  crime Jailbird's card asked the player to name at Final Touches, written by creation's
  finalize, staff-only, no heat and no deed tag, #4846), `PersonaHeat` (persona × area × enforcing society;
  `pinned_until` — decay-exempt exile-pin hold, #2378), `HeatSource`
  (allegation provenance — false accusations are emergent, never flagged),
  `AccusationCrimeClaim` (→ `secrets.Secret` — the frame-job→heat bridge; `real_deed`
  null = wild L2, set = L3 frame for a real crime; `retracted_at` set by
  nullification, #1825), `CrimeEvidence` (physical evidence a crime-tagged deed
  left at its scene; → `items.ItemInstance` when gathered; states
  AT_SCENE→GATHERED→TAMPERING→OFF_GRID→PRODUCED/DISPOSED), `FrameJobDetails`
  (FRAME_JOB Project payload), `AccusationNullification` (proven-fabrication
  record + the authorship secret), `DenounceRecord` (once-only backfire guard),
  `ExileDecree` (persona × area × society banishment; `ends_at` null = permanent,
  #2378), `SentenceLadderRung` (per-society escalation step keyed on
  `(society, level)`, matched against `failed_outs - 1`, #2378),
  `WitnessReactionTarget` (`scenes.ReactionWindow` O2O sidecar for the WITNESS reaction
  kind, `legend_entry` FK to the public act bystanders react to, #2987;
  `checks.ConsequenceEffect.crime_kinds` is the authored M2M that makes a
  `LEGEND_AWARD` deed born crime-tagged, the seam that opens the window); `JusticeCase`
  gains `sentence_ends_at`/`terminal_due_at`/`terminal_carried_out_at` (#2378) and
  `humiliation_prestige_hit` (#2378 follow-up — the exact restorable hit);
  `areas.Area` gains `exile_destination` (RoomProfile the banished are ejected to,
  #2378)
- **Key functions (`world/justice/services.py`):** `law_for`, `enforcing_society_for`,
  `accrue_heat`, `accrue_for_deed_knowledge` (evidence-disposal dampener), `heat_for`,
  `associate_heat`, `report_witnessed_crime` (the shared report core: `accrue_heat` +
  a reputation sting; called by both `crime_watch.flag_crime` and the WITNESS
  reaction handler's "report" choice, #2987), `tag_deed_crimes` (+ evidence
  generation), `heat_decay_tick`
  (daily cron); accusation bridge (#1825): `record_accusation_crime`,
  `accrue_accusation_heat` (skips retracted claims), `file_criminal_accusation`
  (composes `secrets.mint_accusation` + claim + heat — justice→secrets, ADR-0010);
  counter-play (#1825): `evidence.generate_crime_evidence`/`gather_evidence`/
  `dispose_evidence`, `frame_jobs.start_frame_job`/`resolve_frame_job` (FRAME_JOB
  handler), `nullification.nullify_accusation`, `denounce.denounce_framer`,
  `case_file.has_local_authority`/`produce_case_evidence`/`examine_evidence`;
  sentence enforcement (`justice/sentences.py`, #2378): `schedule_sentence`,
  `sentence_sweep_tick`, `apply_exile`, `apply_confiscation`, `apply_humiliation`,
  `mint_humiliation_brand` (no-op seam, #2378 follow-up), `active_public_marks`,
  `active_humiliation_mark` (persona-scoped sibling, #2378 follow-up),
  `terminal_kind_for`, `pin_heat_for_decree`, `eject`, `is_magically_concealed`;
  seeds: `seeds.seed_placeholder_sentence_ladders`
  (Umbros/Inferna placeholder rungs, skips gracefully when a society is absent)
- **Writers:** deed-knowledge seam (`grant_deed_knowledge(room=…)`); mission report
  CRIME_WATCH sink (`missions.integrations.crime_watch.flag_crime` + the
  MOSTLY_ACCURATE dodge + masked-report association chance)
- **Surfaces (self-only):** room-desc tier line + `heat` on the room-state payload;
  safe-now relief line on movement; `sheet/crime` + web Crime tab over
  `GET /api/justice/heat/` (tiers only, never raw values; `PersonaHeatSerializer`
  also carries `society` id for the web Reputation tab's client-side join, #1446);
  public standing (#2378): the wanted board's `records` field (`PublicMarkSerializer`)
  and `GET /api/justice/my-case/` (`MyCaseSerializer` — `sentence_kind`,
  `sentence_amount`, `sentence_ends_at`, `terminal_due_at`, `failed_outs`) plus web
  sentence-countdown UI on the character sheet's Crime tab; examine/profile
  (#2378 follow-up): `PersonaViewSet`'s `PersonaSerializer.humiliation_mark`
  (`HumiliationMarkSerializer` — `kind`/`until`/neutral `explanation`), None once
  the term passes. Fix
  round (#2378 Task 7): `scenes` serializer identity leaks closed —
  `endorsee_sheet_id` and `dramatic_moment_tags`' sheet ids now gate behind the same
  reveal predicate as the rest of a masked persona's identity, so a disguised
  persona can no longer be unmasked through those two fields.
- **Source:** `src/world/justice/`
- **Details:** [justice.md](justice.md)

### Tidings / Public-reaction feed (#1450)
The public feed of recent events a character would have heard about. Code in
`src/world/tidings/`. See [tidings.md](tidings.md).

### Command syntax (#5350, ADR-5350)

- **Inputs, forms and shared refusals:** an `Action` declares `inputs` (kinds in
  `src/actions/inputs/kinds.py`: `Target`, `Tool`, `Record`, `Choice`, `Number`, `Flag`, `Text`,
  with `many=True` and `Pair`) and `needs`; a command declares `forms`
  (`src/commands/syntax/forms.py`: `Form`, `Clause`, `parse_line`) and its usage lines are
  generated (`syntax/usage.py`). `bind_inputs` (`actions/inputs/binding.py`) finds each input
  through its `Shape` (`shapes.py`: `Present`, `PersonSeen`, `KnownFace`, `RealPerson`,
  `ItemSeen`, `ContainerInReach`, `OpponentInFight`, `NamedRow` and others), checks its
  `Requirement` (`requirements.py`: `HasCapability`, `HasWayOfPerceiving`, `HasProperty`, `Open`,
  `IsItem`), and refuses with the shared lines of `actions/errors.py` (`not_found`,
  `TARGET_INVALID_MESSAGE`, `TARGET_UNAVAILABLE_MESSAGE` plus a `RefusalReason`,
  `NOT_ABLE_MESSAGE`, `NOT_IN_ROOM_MESSAGE`; `cannot_now` in
  `actions/definitions/state_refusals.py`). Web keys: `kwarg_for_web`, `sent_as`, `text_keys`,
  `id_keys`, `object_id_keys`, `wire`, `label`, and the web's `labels` dict. A shape that cannot be
  read at this moment says why (`Shape.closed_to`), and `bind_inputs` refuses with that line before
  looking anything up. The fight's ally and foe shapes use it: with no round taking declarations
  the line is the maneuvers' own (`not_in_round_message`), never that the name was not found. An
  optional input with no default that was left out is not asked, so `rally` outside a fight still
  works, and `AnyFighter` (`taunt`, `use ... on`) says it only to somebody in a fight. The
  `command-forms`
  hook rejects a command with a `key` and no `forms`; a suppression carries its reason. Details:
  [command-syntax.md](command-syntax.md).

### Consent
Out of character settings for who may see shared things and who may aim a social action at a
character. Code in `src/world/consent/`. See [consent.md](consent.md).

### Progression
XP, kudos, development points, and unlock system. Contains the most explicit prerequisite framework.

- **Models:** `ExperiencePointsData`, `XPTransaction`, `CharacterXP`, `DevelopmentPoints`, `DevelopmentTransaction`, `DevelopmentCostConfig` (singleton: the one geometric development cost curve, `services/dev_cost.py` `dp_cost_for_step` / `dp_cost_for_band` / `cumulative_dp_for_level`, #5093), `KudosPointsData`, `KudosTransaction`, `CharacterUnlock`, `XPCostChart`, `XPCostEntry`, `CharacterPathHistory`, `PathIntent` (player's declared next-path preference — one per character sheet; FK to `CharacterSheet` + `Path`), `KudosDifficultyWeight` (staff-tunable band→multiplier for good-sport kudos; one row per `DifficultyChoice`), `WeeklySocialEngagement` (per-account weekly pending-kudos accumulator; `pending_points`, `granted`, `game_week` FK; `distinct_initiators` is a derived property counting child rows), `WeeklyEngagementInitiator` (child row recording each unique initiator toward a ledger; `UniqueConstraint(ledger, initiator_account)`),
  **Class-Level Advancement (#1352):** `AbstractClassLevelAdvancement` (abstract base shared by `ClassLevelAdvancement` and `AudereMajoraCrossing`; carries `scene`, `declaration_interaction`, `level_before`, `level_after`, `created_at`), `ClassLevelAdvancement` (within-tier Durance receipt — `character_sheet`, `character_class`, `officiant`, `ritual`, `witnesses` M2M → `scenes.Persona`),
  **Training Site (#1700):** `DuranceTrainingSite` (room + trainer-of-record pair; enables site-convened sessions — `room_profile` FK → `RoomProfile`, `officiant` FK → `CharacterSheet`, `training_path` FK → `Path` (nullable), `is_active`; unique `(room_profile, officiant)`),
  **Maturation Points (#2756, ADR-0172; milestones retuned by #3635 to `MATURATION_MILESTONES` = 24, 27, 30, 34, 38, 42, 47, 52, 58, 64, 75, none after; `next_milestone_year` null past 75; since #4124 milestones at or below `CharacterSheet.maturation_floor`, the creation age, never bank, so a new character arrives with none; starting under 21 costs `UNDERAGE_CG_POINT_COST` in the CG breakdown):** `MaturationStatCap` (admin "Band caps": authored per-`PathStage` stat cap, seeded 50/60/110/160/210/250 (stored units, restated x10 by #5091) per the #3001 ruling — `seed_maturation_stat_caps` in `progression/seeds.py`, previously never authored; plus the nullable `skill_cap` (#4585, stored units since #5091, blank = no cap, unseeded) read by `skill_cap_for` and enforced on every skill raise path, see skills.md "Band skill cap") + `MaturationSpend` (sheet FK, trait FK, `milestone_year`, `is_active` — active iff `milestone_year <= sheet.matured_years`; unique per (sheet, milestone_year)). Services in `progression/services/maturation.py`: `milestone_count` / `available_points` / `spend_maturation_point` (+1 stat point = +10 stored, `STAT_POINT_VALUE`, stage-capped; caps are authored in stored units and compared directly, ADR-5091) / `sync_maturation_spends` (reversal deactivates, re-aging reactivates — every `matured_years` writer outside the birthday tick must call it). Both writers also stamp a `traits.CharacterTraitChange` row (`source=MATURATION`, #3055) for each ±1 stat point they apply

  **Level Stat Points (#3001, ADR-0205):** `LevelStatPointSpend` (sheet FK, trait FK, `level_granted` 2..N, `is_active`; unique per (sheet, level_granted)) — one point per class level past the first, balance derived (`level − 1` minus active spends, no grant hook). Services in `progression/services/stat_points.py`: `stat_points_earned` / `available_stat_points` / `spend_level_stat_point` (same `MaturationStatCap` stage cap) / `sync_level_stat_point_spends` (called from `apply_class_level_advance` so reversals refund). Both writers stamp `traits.CharacterTraitChange` rows (`source=LEVEL_STAT_POINT`, #3055). API: `GET /api/character-sheets/{id}/stat-points/` + `POST .../spend-stat-point/`; frontend `StatPointPanel` beside `MaturationPanel`
- **Unlock Requirements** (all have `is_met_by_character(character) -> tuple[bool, str]`):
  - `TraitRequirement` — checks CharacterTraitValue
  - `LevelRequirement` — checks character_class_levels
  - `ClassLevelRequirement` — checks specific class level
  - `MultiClassRequirement` — multiple class levels
  - `TierRequirement` — tier 1 vs tier 2
  - `AchievementRequirement` — checks `CharacterAchievement` for a granted `Achievement`
  - `RelationshipRequirement` — counts the character's own active **sides** that hold an open
    label and have claimed `tier >= minimum_tier`, optionally narrowed to one `required_type`
    (FK to `RelationshipType`, null = any), against `minimum_count`. The count is
    `.values("relationship_id").distinct()`, so two labels on one side count once: the gate
    is "N ties", never "N labels" (#2116, retargeted #3957)
  - `ItemRequirement` — possession-only check of a physical touchstone/trophy item, template or touchstone mode (#1859)
  - `CodexKnowledgeRequirement` — checks `CharacterCodexKnowledge` at `KNOWN` status for a specific `CodexEntry`; gates Path selection behind codex knowledge (#2603)
  - `GiftHeldRequirement` (#4097): holds a gift; named is lineage-aware, blank means any held gift
  - `TechniqueKnownRequirement` (#4097): already knows a specific technique; the row `world.magic.services.technique_prerequisites.prerequisite_technique_ids` walks to build the thread-carry closure (see `docs/systems/magic.md`'s "Thread Carry" section)
  - **Technique learning gate (#4097):** `AbstractUnlockRequirement` grew a fourth polymorphic target, `technique`, so any requirement type can gate learning a `Technique` directly (not just a class-level/thread-crossing/path unlock); `LegendRequirement`/`ItemRequirement` reject it. A fifth target, `thread_perk` (#4458), gates buying a thread perk (`check_requirements_for_thread_perk`; every kind accepts it, and `exclude_unmet_requirements(character, candidates, target_field)` is the batched filter). `concrete_requirement_types()` (below) replaced a hand-maintained requirement-type list with discovery over `apps.get_models()`, so a new type is picked up the moment its model is defined
- **Key Functions:**
  - `check_requirements_for_unlock(character, unlock) -> tuple[bool, list[str]]`
  - `check_requirements_for_technique(character, technique) -> tuple[bool, list[str]]` (#4097): the technique-learning-gate checker; called by `world.magic.services.gift_acquisition.charge_and_learn`, which raises `TechniqueRequirementsNotMet` on failure
  - `check_requirements_for_thread_perk(character, perk) -> tuple[bool, list[str]]` (#4458): the thread-perk-buying-gate checker; called by `world.magic.services.perks.buy_thread_perk`, which raises `PerkRequirementsUnmet` on failure
  - `concrete_requirement_types() -> list[type[AbstractUnlockRequirement]]` (#4097): every concrete requirement subclass, discovered rather than hand-listed; shared by every `_check_requirements` caller
  - `get_available_unlocks_for_character(character) -> AvailableUnlocks`
  - `ExperiencePointsData.can_spend(amount) -> bool`
  - `CharacterXP.can_spend(amount) -> bool` — a locked (CG) pool only; a `transferable=True` row is an attribution ledger, not a pool (#3748)
  - `award_xp(account, amount, ..., *, character) -> XPTransaction` (`services.awards`) — `character` is keyword-only with no default; `None` only for an award no character earned (#3748)
  - `spend_xp_for_character(sheet, amount, description, *, reason, gm) -> XPTransaction | None` (`services.xp_ledger`) — **the seam every XP purchase debits through** (class levels, skill breakthroughs, gift and thread-weaving unlocks, distinction sheet changes); raises `InsufficientXPError` / `NoAccountForCharacterError` (#3748, ADR-0288)
  - `character_xp_ledger(sheet) -> CharacterXPLedger` (`selectors.py`, #3748) — lifetime `earned`/`spent`/`locked` for one character; read by the sheet panel, the admin, and the death-kudos cap (ADR-0131)
  - `current_path_for_character(character) -> Path | None` (`selectors.py`) — returns the character's most-recent `CharacterPathHistory` path
  - `next_path_options(character) -> list[Path]` (`selectors.py`) — returns active child paths of the current path (or all top-level paths if no current path); used by `PathOptionsView`
  - `eligible_advanced_paths_for(sheet) -> list[Path]` (`selectors.py`, #1700) — active child paths at the next level's stage (for the semi-crossing resolver); empty when not at a stage boundary
  - `resolve_advanced_path_by_name(sheet, name) -> Path | None` (`selectors.py`, #1700) — case-insensitive name match against `eligible_advanced_paths_for`
- **API Endpoints (progression):**
  - `GET /api/progression/path-options/` — current path + selectable next paths (character via `X-Character-ID` header) → `PathOptions` schema; transition-generic, reused beyond any single transition type
  - `GET /api/progression/path-intent/` — declared `PathIntent` or `null` (character via `X-Character-ID` header)
  - `PUT /api/progression/path-intent/` — declare a path intent; body `{ path_id }` (character via `X-Character-ID` header)
  - `DELETE /api/progression/path-intent/` — clear declared intent (character via `X-Character-ID` header)
  - `GET /api/progression/unlocks/` — purchasable unlocks for the played character; paginated, filterable by `unlock_type` (`class_level` / `thread_xp_lock` / `skill_breakthrough`, #2115)
  - `POST /api/progression/unlocks/purchase/` — buy a `class_level`, `thread_xp_lock`, or `skill_breakthrough` unlock with XP; dispatches `PurchaseUnlockAction`
  - `GET /api/progression/durance/status/` — Durance readiness hub for the played character; mirrors telnet `durance status` exactly (#3045)
  - `POST /api/progression/durance/convene/` — open a site-convened Durance session at the played character's room; calls `convene_durance_at_site` directly, not a dispatch seam (#3045)
  - `GET /api/character-sheets/{id}/xp-ledger/` — what this character earned and what was spent on them (`{earned, spent, locked}`); owner-only. On the sheet viewset, not `/api/progression/`, because the question is per-character (#3748)
  - `GET`/`POST`/`PATCH`/`DELETE /api/skills/training-allocations/` — deliberate skill training allocations (`world.skills`, `TrainingAllocationViewSet`); dispatches `ManageTrainingAction`
- **Web Advancement tab (#3045):** `frontend/src/progression/components/advancement/` —
  `AdvancementTab` (mounted on `CharacterSheetPage`, own-sheet + active-puppet gated) hosts
  `BreakthroughsCard` / `ClassUnlocksCard` (both over the Unlock Shop above) / `TrainingCard`
  (over `TrainingAllocationViewSet`) / `DuranceCard` (over the Durance endpoints above, joining
  via the existing `RitualSessionViewSet.accept`, now auto-firing a site-convened session to
  match telnet's `ritual join` — see `docs/systems/progression.md`). Closed the "every SPEND
  path was telnet-only" gap; `RandomScenePanel` (earn-path, previously built-but-orphaned) now
  mounts on `XpKudosPage` instead.
- **Nominations (#3738, ADR-0286):** `Nomination` (`models/nominations.py`) replaced `WeeklyVote`/`WeeklyVoteBudget`:
  an OOC act by the account off a pose or public journal from the current week the nominator could
  see; one per account per nominee per week however many pieces cited; no budget; invisible to the
  nominee. A row names the face that was read (#5403). `services/nominations.py` (`nominate`, `withdraw_nomination`, `nominations_by_account`,
  `has_nominated`), `services/nomination_processing.py` (`stepped_xp`, `process_weekly_nominations`,
  `weekly_nomination_processing_task` on the weekly rollover: four paths, one stepped curve),
  `NominationViewSet` at `/api/progression/nominations/`. Frontend `NominateButton` + `NominationsPanel`.
- **Actions:**
  - `PurchaseUnlockAction` (`registry_key="purchase_unlock"`) — shared unlock purchase path for web and telnet
  - `ClaimKudosAction` (`registry_key="claim_kudos"`) — kudos→XP conversion; shared by web and telnet (#1348)
  - `NominateAction` / `WithdrawNominationAction` (`"nominate"` / `"withdraw_nomination"`) — nominating a character for good RP off a pose or journal (#1348 seam, #3738 replaced the vote budget)
  - `ClaimRandomSceneAction` / `RerollRandomSceneAction` (`"claim_random_scene"` / `"reroll_random_scene"`) — weekly random-scene bounty claims/rerolls (#1348)
  - `SetPathIntentAction` / `ClearPathIntentAction` (`"set_path_intent"` / `"clear_path_intent"`) — declare/clear preferred next path for Audere Majora (#1348)
- **New service module (#1348):** `world.progression.services.path_intent` — `set_path_intent(sheet, path)` / `clear_path_intent(sheet)`; single seam for `PathIntentViewSet` + `durance intent`
- **Telnet Commands:** `progression unlocks`, `progression unlock class=<id>`, `progression unlock thread=<id> level=<n>` (in `commands/progression.py`);
  `kudos`, `nominate`, `rscene` (alias `randomscene`) (in `commands/progression_rewards.py`, #1348, #3738);
  `durance [status|intent|convene]` (in `commands/durance.py`, #1700)
- **`award_kudos` real-time push + privacy guard (#2161):** every `award_kudos` call
  schedules `notify_kudos_received` via `transaction.on_commit`, pushing a `kudos_received`
  WS frame (amount/source_category/description) to the recipient's connected sessions —
  central to the service, not per-caller, so GM awards, writeup kudos, and
  the social-engagement roll below all get the toast for free. `KudosTransactionSerializer`
  no longer exposes `awarded_by`/`awarded_by_name` to the recipient (ADR-0033 structural
  guard — the awarder's identity never leaks to the person they kudos'd).
- **Good-sport kudos accrual:**
  - `accrue(account, initiator_account, points) -> WeeklySocialEngagement` (`services/engagement.py`) — adds points to the weekly pending ledger; tracks `WeeklyEngagementInitiator` rows for distinct-initiator anti-farm; resets stale ledgers lazily on the game-week boundary.
  - `grant_social_engagement_kudos() -> int` (`services/engagement.py`) — called at weekly rollover; for each ungranted ledger with `engagement_events > 0`, rolls the diminishing-chance curve once per event (`_roll_good_sport_points`, guaranteed first point, capped at `GOOD_SPORT_WEEKLY_CAP`) and awards kudos via `award_kudos` when the roll yields > 0; every ledger is marked `granted=True` regardless of the rolled amount. There is no distinct-initiator floor — `distinct_initiators` (from `WeeklyEngagementInitiator` rows) is tracked on the ledger but not read by this function. Requires the `"social_engagement"` `KudosSourceCategory` to exist (seeded by the "kudos" cluster, #2026) or it logs a warning and no-ops.
  - `KudosDifficultyWeight.weight_for(band) -> Decimal` — returns configured multiplier for the difficulty band; falls back to `Decimal("1.0")` when no row exists.
- **Class-level advancement spine (#1352 — `services/advancement.py`):**
  - `primary_class_level(character) -> CharacterClassLevel | None` — primary (or highest-level) class level row; None when absent.
  - `apply_class_level_advance(sheet, *, level_after) -> None` — shared level-write + cache invalidation; no receipt, no scene side-effects. Called by both `cross_threshold` and the Durance service.
  - `assert_can_officiate(*, officiant_sheet, inductee_sheet, target_level) -> None` — raises `OfficiantIneligibleError` when level gate or Path-lineage gate fails.
  - `advance_class_level_via_session(*, session) -> list[ClassLevelAdvancement]` — `fire_session` dispatch target for the Ritual of the Durance; advances each ACCEPTED inductee, posts their testament pose, records witnesses, writes receipts.
  - `convene_durance_at_site(*, inductee_sheet, room) -> RitualSession` (#1700) — drafts a Durance session using the room's `DuranceTrainingSite` trainer as initiator; raises `NoDuranceSiteError` when no eligible site is present.
- **Advancement exceptions (`exceptions.py`):** `ClassLevelAdvancementError` (base), `TierBoundaryRequiresCrossing`, `AdvancementRequirementsNotMet`, `AdvancementUnlockNotPurchasedError` (#2116 — missing `CharacterUnlock` purchase, an additional gate stacked alongside `AdvancementRequirementsNotMet`), `OfficiantIneligibleError`, `NoDuranceSiteError` (#1700) — all carry `user_message`.
- **Pattern:** `AbstractClassLevelRequirement` base class with polymorphic `is_met_by_character()` — extend this for new prerequisite types (society, relationship, etc.)
- **Integrates with:** traits (unlock requirements), classes (path unlocks), goals (XP rewards), magic (Audere Majora offer pre-selects from `PathIntent.intended_path_id` via `get_intended_path_id` on `PendingAudereMajoraOfferSerializer`; `advance_class_level_via_session` dispatched from `fire_session` on the Ritual of the Durance; `AudereMajoraCrossing` inherits `AbstractClassLevelAdvancement`), scenes (good-sport kudos accrued at consent; weekly grant via game-clock rollover)
- **Source:** `src/world/progression/`
- **Fixed XP, resonance and copper awards:** [Tuning fixed awards](progression.md#tuning-fixed-awards)
- **Details:** [progression.md](progression.md)

### Character Sheets
Character identity, appearance, demographics, and guise system.

- **Owner editing (#4418):** `can_edit_npc_sheet` (staff, or the GM who owns the story NPC)
  gates seven staff-edit actions (`staff-edit`, `-stats`, `-skills`, `-path`, `-magic`,
  `-magic-options`, `-options`); `can_staff_edit_sheet` stays staff-only.
- **Models:** `CharacterSheet`, `Profile` (bio + lineage, #1270; the three Actor's Sheet answers that replaced `personality` in #3621 were removed by #5381; `beginnings`, an M2M to `character_creation.Beginnings` through `ProfileBeginnings` (`source`, `note`, `gained_at`), every origin the character holds, #3775, ADR-0303), `ProfileBeginnings` (the through row; `source` is `character_creation`/`recovered_memory`/`past_life`, one `character_creation` row per profile), `CharacterEnemy` (the priced enemy, #3621, ADR-0279), `ProfileTextVersion`
  (#2631 — snapshot-on-write history for `ProfileTextField` prose; since #3988 every
  prose field: background, concept, real_concept, quote,
  obituary and the physical description (`CharacterSheet.additional_desc`, versioned on
  the true profile; `set_physical_description` writes through it): full text per version, stamped with IC datetime + active `stories.Era`;
  written ONLY through `services.update_profile_text`, which also captures the CG
  original on the first post-CG write; admin edits route through it via
  `ProfileAdmin.save_model`), `Heritage` (`first_appeared_ic`, #3663: nullable IC date
  the first of a heritage were born; `character_creation.services.age_bounds` caps CG
  age at the whole IC years since, floor 18 — Misbegotten 980 AS; `HeritageAdmin` sets
  it on production), `Gender`, `Pronouns`, `MoodOption`
- **Mood (#2994, #5614):** a character's mood is every feeling she carries, worked out by
  `mood_words(sheet)` (`magic/services/moods.py`) and never stored. `feel <mood>` declares one
  (`SetMoodAction`, key `set_mood`), `feel` alone lists them (`ListFeelingsAction`, `list_feelings`)
  and `feel clear` drops the free ones (`ClearMoodAction`, `clear_mood`). Silent by design: no room
  echo, no scene Interaction row, no look/appearance rendering. A feeling needs a running scene and
  ends with it. A word alone has no mechanical effect; a word declared with a reason lays a hidden
  condition (`MoodOption.condition`, `fatigue_category`) that kindles a resonance, see `magic.md`'s
  "A declared mood kindles". Owner/
  staff-only on `CharacterSheetSerializer`'s identity section; any other viewer learns it only on the
  scene's one look roll, in two ways that show the same words and depths: a study for mood (`study`
  with `purpose="mood"`, telnet `sense`, #5423), gated on a `skills.Specialization` named "Empathy"
  and raised by its value (a content gap that fails cleanly until the lore repo authors it), and a
  look with aura sight up (#5617). See
  `character_sheets.md`'s "Mood" section.
- **API:** `GET /api/character-sheets/{pk}/profile-text-versions/` — the prose-history
  timeline; staff see every version, the current player only those written since their
  own current tenure began (ADR-3988, amending #2631), everyone else an empty list;
  entries carry era/IC-date stamps + the applying request's reasoning caption.
  **Staff edit mode (#3988):** `PATCH .../staff-edit/` (any subset of the prose, identity
  scalars and identity choices; `services.staff_edit_sheet`, gated by
  `can_staff_edit_sheet`), `POST .../profile-text-versions/{version_id}/restore/`
  (`restore_profile_text_version`, a restore is a new version), `rename_character` (key,
  primary persona name and particled aliases together), `ensure_true_profile`; the sheet
  payload's `staff_edit` block (stored values, staff only); `GET
  /api/character-sheets/heritages/` for the picker. Group fit (#4229): the
  `staff-personas`, `staff-persona`, `staff-persona-remove`, `staff-titles`,
  `staff-title-remove`, `staff-noble-title`, `staff-tie-labels`, `staff-tie-label`,
  `staff-tie`, `staff-covenant-roles`, `staff-covenant-role`, `staff-mentor-bonds`,
  `staff-mentor-bond-end` and `staff-group-options` actions, written through
  `world.character_sheets.group_writer`. Table update requests stay limited to
  `PLAYER_REQUESTABLE_TEXT_FIELDS`.
- **Absence vocabulary (#2728 §5):** `CharacterSheet.objects` carries the single
  answer to "is this character absent?" — `.active()` (ACTIVE + ALIVE),
  `.dormant()` (its exact complement), `.claimable()` (delegates to
  `RosterEntryQuerySet.available_characters()`, never a second copy of the
  predicate), and `.inactive_at_least(tier)` (the DB-level twin of the
  `decay_tier` property, pinned to it by a parity test). Consumers ask these
  instead of each deriving absence from raw timestamps or flags — mothballing,
  the sanctum gates and applications previously used three different
  definitions. Derived, never stored: a stored tier would need maintaining on
  both the cron path and the login path. The manager is based on
  `SharedMemoryManager` (identity map preserved) but deliberately NOT
  `ArxSharedMemoryManager`, whose `cached_all()` is a footgun on a
  playerbase-scoped table.
- **State axes (#671, split #2728 §2):** `ActivityState` is OOC (is the player
  showing up); `LifecycleState` is IC (what is true in the fiction) — orthogonal
  by design. `LifecycleState.UNKNOWN` is separate from `CAPTURED`: captured means
  someone is holding them (the captivity system drives it), unknown means
  whereabouts are genuinely unknown and investigation can resolve it.
  `DecayTier.SHORT_INACTIVE` (30d) is named so it stops colliding with
  `ActivityState.INACTIVE` — a day-count tier and a swept flag are not the same
  thing.
- **Age axes (#2756, ADR-0172):** `matured_years` + `withered_years` +
  `aging_paused` + nullable `ic_birth_year` + `birthday_month`/`birthday_day`
  (celebrated date; Sleeper waking day — `Heritage.chronological_age_unknown`
  leaves the birth year null). Derived properties `biological_age` (= matured +
  withered), `apparent_age` (= biological; cosmetic overrides are free and live
  in the appearance layer), `chronological_age` (vs `get_ic_now()`, None =
  "Unknown"). Old `age`/`real_age`/`birthday` columns retired. Maturation
  Points live in progression; decline/Frailty/dying window live in vitals;
  the birthday digest lives in tidings. Sheet API: identity carries public
  `age` (apparent) + `birthday`, owner/staff-only `chronological_age`/
  `biological_age`/`withered_years`; owner actions `GET …/maturation/` +
  `POST …/spend-maturation-point/` (the character's present player and staff:
  `can_edit_character_sheet`, #5766).
- **The Reference Sheet (#3898):** the web sheet is an artist's reference sheet on the
  Folio system — a night plate (art, name + titles, concept, quote, two glance lines,
  the looks strip) over nine sections, six public (Gallery added by #4151) and three
  the owner alone reads (Knowledge, Estate, Growth). Friends moved to `/profile/friends`. Gating is
  render-or-vanish: a band a viewer may not read is absent, never an empty state.
  Payload additions: `looks` (#4151: every look the character may show, a picture
  with a saved 4:5 crop, at its cropped URL, with the `MoodOption` it shows),
  `viewer_is_friend` (the Gallery's NSFW veil), `plate_ink` (`PlateInk`, OOC chrome), `worn` (what the character has on,
  gated by the #2985 layer walk rather than a visibility tier), `mentors` (#1165
  Mentor's Vow bonds, owner and staff only), `domains` (#3901 — land the character's
  organizations hold, gated on active membership; owner and staff only), and `standing` +
  `covenants` (#3906 — org memberships and reputation off the presented persona, gated by
  the new `standing_visibility` field, which is the one visibility tier defaulting to
  FRIENDS rather than SELF; covenant roles are public). Standing and Covenant read the
  payload rather than the society/covenant-role endpoints, which answer only for the
  requester's own characters and so returned nothing to a visitor and everything on the
  account to an owner. Styles: `frontend/src/character_sheets/sheet.css` under
  `.refsheet`.
- **The Bonuses band (#5206):** the payload's `bonuses` (`_build_bonuses`, `BonusGroupEntry` /
  `BonusRowEntry` / `BonusSourceEntry` in `types.py`) lists every bonus total by kind and what
  gave it, built from `world.mechanics.bonuses.bonus_groups_for_sheet`. It is built only when
  the stats section shows, so it follows `stats_visibility`. `BonusesBand.tsx` draws it on the
  Sheet tab under Abilities. See `character_sheets.md` "The Bonuses band".
- **`compose_fullname(key, family_name)` (#5206):** the real full name, the family's name added
  only to a key that does not already end with it; the identity section and the
  character-creation waiting sheet both call it.
- **Integrates with:** roster (character management, `set_profile_picture` wears a look,
  `TenureMedia.look`), character_creation (sheet setup),
  gm (table update requests apply prose rewrites), stories (`Era` stamps),
  game_clock (chronological derivation + aging crons), progression (Maturation
  Points), vitals (Frailty decline, read as words on Physical), species (`eternal_youth`,
  `decline_start_age`), tidings (birthday digest), magic (`ThreadFilter.owner` narrows
  the thread list to one character), currency (the purse on Estate)
- **Source:** `src/world/character_sheets/`
- **Details:** [character_sheets.md](character_sheets.md)

### Character Creation
Multi-stage character creation flow with draft system. The rows finalize writes are public
services on a live sheet (`sheet_writers.py`, #4221), shared with staff edit mode; magic's are
`magic_writer.provision_magic` (#4224); kinship, estate and reputation's are
`estate_writer.py` (#4226).

- **A draft never expires.** It can be submitted and approved however long it has waited.
- **Models:** `CharacterDraft`, `StartingArea` (`crest_art` — nullable FK →
  `evennia_extensions.Media`, `SET_NULL`, #2408 — replaced a raw-URL field, gradient
  placeholder when unset), `Beginnings` (`art` — same `Media` FK shape, #2408; `prelude_mission`
  nullable FK → `missions.MissionTemplate`, #2470 — the Beginning's auto-granted first-hour Mission)
- **Key Functions:** Stage validation, draft progression, and at `finalize_character`
  `world.apartments.services.grant_for_beginnings` (#5819): a bedroom in the Beginning's
  apartment building, which becomes the character's home. No tenancy on the starting room.
- **Prelude mission auto-grant (#2470):** `_grant_prelude_mission()`
  (`world/character_creation/services.py`) — called from `finalize_character` right after
  the starting location is set. No-op when `draft.selected_beginnings.prelude_mission` is null;
  otherwise calls `world.missions.services.run.staff_assign_mission()` verbatim (no new
  missions-app surface). Deliberately NOT best-effort — a misconfigured template raises and rolls
  back the whole finalization transaction (a content-authoring bug, not contention).
- **First steps missions (placeholders, #5747, ADR-5747):** migration 0227 adds two missions
  whose every text is `[PLACEHOLDER]`. The first is the `prelude_mission` of each Beginning that
  had none: home, using the room, the Academy. The second, learning an anima ritual, is offered
  by the ritual teacher to a character who finished the first. It also adds a home room and an
  Academy room with exits to the starting room, and places the teacher. The home is one room
  everybody shares, with no tenants, until housing is designed. The Required content line
  `first-steps-placeholders` lists every row that still holds the mark.
- **Starting in Salvation (placeholders, ADR-5747):** migration 0233 gives each Beginning of the
  starting area "Salvation", except "The Blessed", a `starting_room_override` and a
  `prelude_mission` of its own: three rooms, one step in each, and an exit from the third into the
  placeholder Academy with no way back. Each step can also be taken at the Academy, for a
  character who walked out first. The teacher then offers the lesson mission.
- **Home after a starting city:** a `starting_room_override` is the character's `home` from
  approval. On the first arrival outside that city (the nearest area around the room that is a
  Barony or larger, and all that lies in it), `world.locations.services.leave_starting_city`, called by
  `Character.settle_into_room`, moves `home` to the fallback starting room, unless the character
  lives there by choice (`current_residence`). A room in no area does not count as outside.
- **Colors with a shade, a pattern or an Uncanny color (#5611, ADR-5611):** `DraftColoring`
  (one row per draft and color feature: the pick's exact shade, a pattern and the second
  color), written through `DraftColoringViewSet` (`/api/character-creation/draft-colorings/`)
  by `coloring.set_draft_coloring`, kept in line with the picks by
  `coloring.reconcile_colorings`, and turned into the character's natural coloring at
  finalize (`coloring.trait_colorings`, `sheet_writers.set_true_form_values`). The server
  names every color; see [character_creation.md](character_creation.md) and the Forms
  entry above.
- **The Path's magic check in creation (#5394, ADR-5394):** creation asks for no Anima Check and
  finalize writes no anima ritual (the character learns it from an NPC, #5603, or creates it from
  her sheet, #5210). The Path card
  names the stats and the skill the Path's magic check rolls (`PathSerializer.stats`, `skill`). The
  Path's skill starts at 10 (`PATH_SKILL_START`; `magic_training.path_skill`, `skill_start`,
  `training_capacity`, `magic_skill_ratings`; `constants.skill_headroom`), the training pool raises it, and
  `magic_training.skills` rows carry `base` beside `value`. The sheet and the waiting sheet carry
  `magic.magic_check` (`character_sheets.serializers.magic_check_section`). Staff Grant magic and
  the NPC powers form ask for no stat or skill.
- **Technique personalization (#4099, ADR-4099):** the Gift stage's "make it yours"
  panel (`GET drafts/{id}/personalization-options/`, `draft_data["technique_personalizations"]`,
  priced via the `"magic"` breakdown category) lets a player name, describe, price and
  early-form a chosen technique at creation. Full detail lives in `docs/systems/magic.md`'s
  "Technique personalization" section (service functions, models, visibility); the draft-side
  shapes are in `docs/systems/character_creation.md`'s "Magic (Gift/Technique Selection,
  #2426)" API section.
- **Seeded CG-world content (#1333):** `seed_character_creation_dev()` (`src/world/seeds/character_creation.py`) — the `"character_creation"` cluster; seeds the 12 stat Traits unconditionally, plus every `RosterType` shelf via `world.roster.seeds.ensure_rosters()` (#2728 — replaced two name-keyed `Roster.objects.get_or_create` calls that created duplicates of Active/Available while never creating Inactive, Frozen or Restricted at all), so `finalize_character` runs on a fresh DB. Species/Gender/HeightBand/Build/FormTrait family/Distinction family/CGExplanation are all `CONTENT_MODELS` (#2698, ADR-0168) — looked up via `authored_or_sample()` and invented only under `SEED_SAMPLE_CONTENT`; Realm/StartingArea/Beginnings/TarotCard/Path are open-ended world content gated behind the same flag. Part of `seed_dev_database()` (the admin "Load sane defaults" Big Button); surfaced in the superuser-only **Game Setup** hub.
- **Email notifications (#2162):** `world.character_creation.email_service.CGEmailService` —
  submission/approved/revisions-requested/denied notices, called (best-effort) from
  `submit_draft_for_review`/`approve_application`/`request_revisions`/`deny_application`.
  Extends `world.roster.email_service.EmailServiceBase` (split out of `RosterEmailService` in
  the same change so a sibling domain service can reuse `_send_email`/`_get_staff_emails`
  without subclassing `RosterEmailService` itself, whose approve/deny methods take a
  roster-specific `tenure` arg). See [character_creation.md](character_creation.md#email-notifications-2162).
- **Lineage stage: the beginning's route (#3617, #4395):** each beginning carries one
  `OriginTemplate` (its family route, formerly the "Upbringing" pick; since #4395
  assigned with the beginning by `services.route_for_beginning`/`assign_route` (saving one on the
  Upbringing Builder also gives it to the drafts that chose the beginning while it had none), never
  picked) with a CG point cost and a family path (claim a staff-authored family, name a
  new one, or none); a general write-in question never shows
  (`questionnaire.is_general_write_in`). Authoring recipes (a route, an orphan, a family with influence, a
  new `FamilyKind`, and more): [family-authoring-recipes.md](family-authoring-recipes.md);
  the design decisions: ADR-0268, ADR-0269.
- **Lineage stage: Family Templates and Vacancies (#3648, ADR-0273):**
  `OriginTemplate.family_templates` (M2M `HouseTemplate`, related_name
  `upbringings`) names which Family Template(s) the name path offers;
  `named_family_kind` is retired. `CharacterDraft.selected_vacancy`,
  `served_house`, and `resolve_family_template()` back the family block; the
  `GET .../vacancies/?draft=` endpoint (`vacancy_services.reachable_vacancies`)
  serves the open, priced Vacancy rows; `_bind_vacancy` (in
  `character_creation.services`) takes the Vacancy at finalize, before
  `_bind_kinship_node`. See [character_creation.md](character_creation.md)'s
  Lineage step section and [family-authoring-recipes.md](family-authoring-recipes.md)
  recipes 10-12.
- **Lineage stage: formative connections (#3660, ADR-0277):** an Upbringing
  prompt now has one of four `QuestionKind`s (text, pick, "pick a group", "name a
  person"); a group question ties the answer to a real `societies.Organization`
  (five `AnchorSource` rules: a pool, a named list, the same group as an earlier
  question, the served house, or the character's own family), tags when and what
  kind of tie it was, and may show only after an earlier question or only for one
  of its answers; an answer may grant a Distinction bundled free and seed the
  group's opinion at finalize. Staff author a whole route on one page, the
  Upbringing Builder (`src/web/admin/upbringing_builder/`); the character sheet's
  Origins panel (`OriginsSection.tsx`) shows the resulting ties, entity-linked and
  life-stage-tagged. See [character_creation.md](character_creation.md)'s "Question
  kinds and connections" subsection and ADR-0277.
- **Integrates with:** All character-related systems (traits, skills, magic, sheets)
- **The waiting sheet (#5206):** `sheet_preview.build_waiting_sheet(draft)` lays a submitted
  draft out in the in-game sheet's typed sections, reading only, plus the waiting page's own
  keys (`WaitingSheetPayload`). `GET /api/character-creation/drafts/{id}/sheet/`
  (`WaitingSheetSerializer`) serves it to the draft's account and staff while the
  application is in `sheet_preview.WAITING_STATUSES` (submitted, in review, revisions
  requested); anyone else gets 404. Finalize's writers gained read halves that finalize and
  the builder both call (`whisper_lines`, `planned_introductions`, `starting_locked_xp`,
  `origin_story_state_for`, `magic_writer.creation_affinity_base` / `creation_seed_amounts`,
  and outside the app `starting_grant_for`, `item_grants_for`, `starting_languages`,
  `species_gift_grants`, `creation_technique_forms`, `creation_next_perk`,
  `glimpse_nudged_shares`, `rounded_aura_shares`). `tests/test_waiting_sheet_parity.py`
  approves a full draft and compares the two sheets key by key. The page is
  `/characters/create/sheet` (`WaitingSheetPage.tsx`), linked "Review Sheet" from the Review
  stage. See character_creation.md "The waiting sheet".
- **Officially dead (#4396):** a Final Touches door names the established face the world meets
  while the character's own is believed dead (`draft_data.officially_dead`, `_write_officially_dead`:
  `create_persona` + `set_persona_profile` + `set_active_persona`, `believed_deceased` on the
  PRIMARY and the kin node); see `character_creation.md` "The Actor's Sheet".
- **Actor's Sheet (#3621, ADR-0279):** Final Touches holds the personality cards in one grid
  (#5381: `OfferChapter.PERSONALITY`; the three questions it once asked, `Profile.never_do`/
  `protect`/`fear`, are removed), likes and struggles, goals in one numbered list, one priced enemy
  (asked only of a draft holding a card whose `final_touches_prompt` is `enemy`, #5255, ADR-5255:
  `enemy_is_open`, `enemy_answer`; `character_creation/enemies.py`: `enemy_price`, `enemy_offers`, `resolve_enemy`;
  `BeginningEnemyOffer` rows; `CharacterEnemy` written at finalize with reputation and heat
  seeds and, since #3709, the picked `EnemyReason`; the degree's mark is a bundled offer line
  on `OfferChapter.ENEMY`) and The Introductions (white journals by `JournalKind`; Whispers
  lines as Level-1 secrets with gossip heat). See character_creation.md's "The Actor's Sheet".
- **Offers hang off the question and the reason (#3709, ADR-0282):** every chapter's offer line
  names its opener (an `EnemyReason` row or a marking
  degree on the enemy chapter; an `AppearanceSection` row on Appearance), the Beginning pins a
  first look (`OfferFirstLook`; its `preselected` flag is the beginning's suggested life, #4865:
  `offers.load_default_life` / `clear_life` behind the draft's `load-default-life` and
  `clear-life` actions), `offers_for` returns `opener_key`/`first_look`/`held`/
  `effect_line`, `degree_marks` replaces the retired `ENEMY_DEGREE_DISTINCTION_NAMES`, and the
  Distinction Builder's "Add from a table" (`web/admin/distinction_builder/paste.py`) lands new
  rows in bulk, additions only (an effect on a skill with no modifier target yet is not an
  error: the create step makes the target, #4820).
- **Import Data hub (#5001):** the admin header's Import Data button opens
  `web/admin/import_hub/` (`import_hub`): the table pastes (distinctions; place names,
  `place_names.py`, `culture | name | weight`, additions only, the production route for the
  realm place banks; a city grid, `grid.py`, `area`/`room`/`exit` rows, #5866), the JSON fixture upload (disaster recovery), the content-repo load. Pastes
  share `web/admin/paste_common.py` and `templates/admin/_paste_preview.html`; a superuser with
  no contributor is linked and credited on the spot. Details: `src/web/admin/CLAUDE.md`.
- **Distinctions are offered by CG chapter, not gated by a stage (#3675, ADR-0280):** the
  Distinctions stage is retired; `character_creation.DistinctionOffer` (`distinction`,
  `chapter` [`OfferChapter`: tradition_step/glimpse/lineage/appearance/personality/enemy/backgrounds/final_touches;
  a `personality` line, a card in the one grid on Final Touches, takes no opener, #5381],
  `arrives_as` [`OfferArrival`: choice/bundled/carried], `name`, `player_line`, exactly one opener
  of its chapter's kind [`schooling_line`/`glimpse_tag`/`origin_choice`/`enemy_reason`/
  `enemy_degree`/`appearance_section`/`beat`/`unlocked_by` (#4846: the Final Touches chapter, the card a draft must hold for the line to show; `Distinction.final_touches_prompt` is the optional question a held card asks there, `final_touches_prompts`), #3709], `first_look` [M2M `Beginnings` through
  `OfferFirstLook`, #3709]) is the one row that says where a distinction is shown, what opens
  it there and how it arrives, read by `world.character_creation
  .offers` (`offers_for`, `reconcile_offer_picks`, `visible_offers`). A
  tradition's slate line (`BeginningTradition.state`, `TraditionState`:
  SELF_TAUGHT/TEACHERS_GONE/LIVING_MASTERS) prints one of three staff-authored standard lines
  (`TraditionStateLine`, per-tradition `own_wording` override, never its own price) and, for
  LIVING_MASTERS (ranks 0-2) and TEACHERS_GONE (ranks 0-1, #4457), offers the standard schooling
  set (`SchoolingLine`, each granting a distinction at its rank, priced
  `grants.cost_per_rank * rank`, and granting the Tradition training points a draft spends on Magic skills, #4457, #4659). `OriginTemplate
  .closed_distinctions` names distinctions a route never offers, in any chapter; a closed one
  is absent for the player and named nowhere (#4979, ADR-4979). `GET
  /api/character-creation/drafts/{id}/offers/?chapter=<chapter>` returns
  `{"offers": [...], "terms": [...]}` for one chapter; `reconcile_offer_picks` runs after every
  draft PATCH, `select-tradition`, and once at the start of every finalize path. Four staff
  admin builders author this surface (Distinction Builder, tradition slate, the Upbringing
  Builder's per-answer offers + route closes, a `GlimpseTag` change-form inline), reachable
  from a Builders panel on the Authoring Workbench dashboard; see `src/web/admin/CLAUDE.md`.
  See [character_creation.md](character_creation.md)'s "Distinction offers" section and
  [distinctions.md](distinctions.md)'s "CG Integration".
- **Source:** `src/world/character_creation/`
- **Details:** [character_creation.md](character_creation.md)

### Market (#2066, standing gating #2995)
Market squares, player stalls and crafter shops. Code in `src/world/items/market/`.
See [market.md](market.md).

### Trade (#2990)
A trade of items and coin between two players that both confirm. Code in
`src/world/items/trade/`. See [trade.md](trade.md).

### Tavern Games (#3292)
Dice games for coin at a table in a social hub. Code in `src/world/tavern_games/`.
See [tavern-games.md](tavern-games.md).

### Roster
Character lifecycle management with web-first applications and player anonymity.

- **Playing major NPCs (#4418, ADR-4418):** `StoryNPCSettings` (O2O on `RosterEntry`:
  `listed_on_npc_roster`, `lend_policy`, `borrow_audience`, `notes_for_player`,
  `is_template`) and `NPCLoan` (`roster_entry`, `borrower`, `offered_by`, nullable `scene`,
  `status` OFFERED/REQUESTED/ACTIVE/DECLINED/ENDED; one ACTIVE loan per entry).
  Owner is `RosterEntry.created_by_account`. Services: `npc_lending` (`offer_npc`,
  `request_borrow`, `answer_loan`, `end_loan`, `end_scene_loans`, `playable_entries`),
  `npc_copy` (`copy_npc_section`, `copy_npc_as_new`), `npc_placement`
  (`place_npc_in_scene`), `activity.is_story_npc` / `story_npc_sheet_ids` /
  `is_pvp_protected_victim`, and `activity.answers_for_itself` /
  `is_staff_held_story_npc` (#5439, ADR-5439: a story NPC a staff account holds is asked
  first as a player character is; the target-side test for consent prompts and settings). `Character.active_account` returns a lent NPC's borrower;
  minted NPCs carry the `can_play()` puppet lock (`server/conf/lockfuncs.py`). API:
  `/api/roster/npcs/` (list, detail/PATCH, `templates`, `borrow`, `offers`, `answer`,
  `regard`, `preferences`, `copy-section`, `copy-as-new`; `IsGMOrGuide`);
  `entries/mine/` rows add `loan`, `npc_notes`, `is_crowd_voice`. Actions: `offer_npc`,
  `take_back_npc`, `answer_npc_loan`, `request_npc_borrow`. Copy sources are own NPCs,
  staff templates and any listed NPC; notes copy only for the owner or staff. An NPC's
  owner reads its `entries/{id}/` and manages its gallery (any story NPC they own).
  `Scene.finish_scene` and `conclude_battle` both end the scene's loans. Who plays or owns is shown through
  `cast_list_services.player_names`. Details: [roster.md](roster.md)
- **Models:** `Roster`, `RosterEntry`, `RosterTenure`, `RosterApplication`, `PlayerMail`
- **Character slots (#3996, ADR-0317):** `services/slots.py` is the only counter —
  `character_slots(account)` / `assert_slot_available(...)` over tenures (not frozen or
  retired), open drafts and pending applications, one activity-requirement slot,
  staff exempt, `CHARACTER_SLOTS_BASELINE` + `PlayerData.extra_character_slots`. Roster
  vs original character is `RosterEntry.creation_provenance`; `freeze_character` /
  `release_tenure` free a slot behind `POST entries/{id}/freeze|thaw|give-up/`.
- **`Roster.roster_type` is the key (#2728):** a `RosterType` TextChoices
  (`ACTIVE`/`INACTIVE`/`AVAILABLE`/`RESTRICTED`/`FROZEN`/`PENDING`/`NPC` — PENDING and
  NPC were previously real shelves living outside the enum, matched on `name` text)
  is the unique, DB-`CheckConstraint`-enforced identity for a shelf; `name` is a
  free-text display label only, editable by staff without creating a second shelf.
  `world.roster.seeds.ensure_rosters()` is the single seeding path (idempotent,
  `get_or_create` on `roster_type`) — service functions look up a shelf via
  `Roster.objects.get(roster_type=...)`, never by calling `ensure_rosters()` at
  runtime (that function is seeding-only).
- **Activity + auto-release (#2728 §4/§6/§7):** `RosterEntry.activity_requirement` is
  **authored per character** (staff-editable), deliberately not on `Roster` — approval
  moves a character Available → Active, which would flatten a shelf-level value. It
  governs which signals count (HIGH = IC action + login; LOW = login only) and whether
  inactivity also *releases*; it no longer decides whether a character is swept at all.
  `sweep_activity_states` is **demotion-only**, scoped to the Active shelf (NPCs are
  excluded by shelf, not by a special case); promotion is event-driven via
  `mark_character_active` from `at_post_puppet`. Hiatus expiry runs after demotion so a
  lapsed vacation doesn't cost the character in the same tick. Release is narrower than
  the flag — HIGH/LOW released, NONE and OCs never — and ends the tenure rather than
  deleting it, so `RosterApplication.approve` can re-seat a returning player onto their
  own row instead of renumbering them as a second player.
- **Sweep cost is writes-only (#2728):** the cron's population is the whole active
  playerbase, so its per-character cost is what matters. It `select_related`s the shelf
  and `true_profile` and prefetches the tenures + player account via
  `Prefetch(..., to_attr="cached_tenures")` — `decay_tier` otherwise walks
  `roster_entry → current_tenure → player_data → account` per sheet.
  `RosterEntry.cached_tenures` reads `.all()` (an `order_by` on a related manager always
  re-queries, silently voiding a caller's prefetch; newest-first now lives in
  `RosterTenure.Meta.ordering`). Because `SharedMemoryModel` reuses instances, any bulk
  fill or tenure mutation must call `RosterEntry.invalidate_tenure_cache()` or the fill
  answers with a stale snapshot for the life of the process — `test_sweep_query_slope`
  guards both the slope and the cleanup.
- **`RosterApplication` uniqueness (#2162):** a PENDING-only `UniqueConstraint` on
  `(player_data, character)` (was a status-blind `unique_together`, which blocked
  re-applying for a character after denial/withdrawal, not duplicate submissions —
  those were always serializer-blocked). The create serializer catches the two-tab
  race `IntegrityError` and returns the existing `DUPLICATE_PENDING_APPLICATION`
  error code. `web.api.serializers.PendingApplicationSerializer` gained
  `character_id` (alongside `character_name`) so the frontend can match a pending
  application against `available_characters`.
- **Email service split (#2162):** `world.roster.email_service.EmailServiceBase` now
  hosts the shared `_send_email`/`_get_staff_emails` primitives, and `mail_text(html)` beside
  it makes the text part of every HTML mail (#5751); `RosterEmailService`
  extends it unchanged. `world.character_creation.email_service.CGEmailService`
  extends the same base — see Character Creation above.
- **OOC mail web surface (#2160, ADR-0226):** `PlayerMailViewSet` gained two actions —
  `POST /api/roster/mail/{id}/mark-read/` (idempotent, recipient-scoped via the queryset) and
  `GET /api/roster/mail/unread-count/` (unread + unarchived, across the requester's tenures).
  Sending mail fires `notify_mail_arrived` via `transaction.on_commit` (the
  `notify_battle_state_changed` pattern), pushing a new `WebsocketMessageType.MAIL_ARRIVED`
  (`src/web/webclient/message_types.py`) payload — `mail_id`/`sender_display`/`subject` only, no
  account identifiers. Frontend: in-scene "Message the player" quick-compose
  (`MessagePlayerDialog` pre-filling `ComposeMailForm`) from the character card, an
  `UnreadMailBadge` in the header, and a mark-read-on-open flow in `ReceivedMailList`. An
  unsent letter stays in the pose draft store (`useDraftStore`, this browser tab) until the
  server has taken it, it is emptied or the player signs out. While it is on its way each form
  that shows it is locked (`useSendMail`), and a refused one is still there. It belongs to the
  chosen sender, or to the character being played until a sender is chosen; a reply is kept with the letter it answers. No
  telnet mail command exists or is planned. PlayerMail is OOC between players; IC missives
  are the separate, built system in `world.messengers` (#3289, ADR-0226; see
  [missives.md](missives.md)).
- **Game invites (#2483):** `GameInvite` model + `GameInviteViewSet` for
  player-to-friend contextual invites. Any authenticated player may send one;
  `registration_open` is the only gate (#3182, #3726 — the `PlayerTrust`
  threshold that used to sit beside it refused every player, since nothing ever
  granted a trust level). Token-in-URL flow: inviter creates invite with a message
  → friend registers via `/register?invite=TOKEN` → claims on first login
  → invite annotates their first `DraftApplication.invited_via` FK → inviter
  gets a websocket push on submission. Services use the `game_invite` prefix
  (`create_game_invite`/`claim_game_invite`/`revoke_game_invite`) to avoid
  collision with `world/gm/services.py`'s `GMRosterInvite` functions. See
  ADR-0141. **Gated on `RegistrationConfig.registration_open` (#3182):** while
  registration is closed, `create_game_invite` and `claim_game_invite` raise
  `RegistrationClosedError` (403 at the API) and `resolve_invite` returns None
  (404) — a player invite is never a side door around the staff
  `AccountInvite` gate.
- **Staff application review queue (#3265):** `RosterApplicationViewSet`
  (`/api/roster/applications/`, staff-only via `CanApproveApplications` →
  `PlayerData.can_approve_applications()`) surfaces the review workflow the admin
  bulk actions previously gated alone. List/detail use the new
  `RosterApplicationListSerializer` and the (now-wired) pre-existing
  `RosterApplicationDetailSerializer`; `review` posts through the pre-existing
  `RosterApplicationApprovalSerializer` to `RosterApplication.approve()`/`.deny()`.
  `withdraw` is the one action for the player who applied, gated by `IsApplicant` (#5751).
  Fixed in the same change: `character_name` on both serializers now sources
  `character.character.db_key` (was `character.db_key`, one hop short of the
  `ObjectDB` - `character` here is the `CharacterSheet`, not the game object).
  Frontend: `/staff/roster-applications` (queue) + `/staff/roster-applications/:id`
  (detail, approve/deny), linked from the staff hub's "Roster Character
  Applications" card; the pre-existing hub card was retitled "Character
  Applications" to disambiguate from CG's DraftApplication queue.
- **Durable character selection (#3412 slice 1, ADR-0241):** `PlayerData.selected_entry`
  is the account's server-side "who am I browsing as" fact (state 2.5 — selected but
  not necessarily puppeting). Sole mutator `world.roster.services.selection.set_selected_entry`;
  sole reader for "who is this request acting as" `selection.selected_character(account)`
  (missions journal, NPC interactions, the persona reveal rule's web viewer since #4413;
  ADR-0260 says why not `request.user.puppet`), which reads the account's
  `cached_selected_entry` (one query per account per process);
  `POST /api/roster/entries/select/` + `selected_entry`/`selected_entry_id` on
  `GET /api/user/`. Zero lifecycle/session/puppeting side effects — selection is not
  presence. Frontend mirrors it in `gameSlice` and surfaces it as `SelectedCharacterChip`
  in `Header` — see [roster.md](roster.md)'s "Frontend: Selection Chrome" section for
  the full detail. **Per-tab browsing identity (#3479, ADR-0302):** the column is the
  default, not the only identity. Each browser tab keeps its own `RosterEntry` id in
  `sessionStorage` (`frontend/src/store/browsingIdentity.ts`, mirrored as
  `gameSlice.browsingEntryId`, read through `useBrowsingIdentity()`); the account
  refetch seeds an empty tab and never overwrites one. Every web request carries it as the
  `X-Character-ID` header `apiFetch` sets, and a view reads it as
  `ActingPersonaMixin.acting_persona` (`src/web/api/mixins.py`, #5593, ADR-5593: own
  characters only, 403 otherwise; no header falls back to the column). A character a
  page is about is named by `?character_sheet=` and guarded by `PlaysCatalogSheet`.
- **The Hall — logged-in home surface (#3412 slice 2, ADR-0245):** `GET
  /api/roster/entries/mine/` annotates `unread_narrative_count` per character (one
  aggregated JOIN/GROUP BY over unacknowledged `NarrativeMessageDelivery` rows, not
  per-row queries); `MyRosterEntrySerializer.get_unread_narrative_count` reads the
  annotation off `obj.__dict__` when present, falling back to a direct count on the
  unannotated `select`-endpoint path. Drives the "Characters" band's tidings
  `CountChip` on `/` — see [roster.md](roster.md)'s API Endpoints section. The same
  band (`CharactersBand`) carries an extra grid tile for a staff/GM account
  (`account.is_gm`/`is_staff`) — `GMSlot` (#3478), the Hall's GM onboarding/edit
  surface; see the GM section's "GM onboarding lives on the Hall" entry.
- **Presence is a server fact (#4321, ADR-4321):** `GET /api/roster/entries/mine/`
  also carries `session_count` and `room_name`, read from the sessions puppeting each
  character (`world.roster.services.presence`), and
  `POST /api/roster/entries/{id}/disconnect/` closes every session on the account's
  own character with the `quit` reason. The header chip, the Hall card and the world
  menu state presence through one client rule (`useCharacterPresence`: this tab's
  socket first, the server's count when it has none), so a second tab or device never
  says "Not in the world" about a character in a room; "Disconnect Character" offers
  "This connection" / "Every connection" only with a local socket and another session
  (`useDisconnectCharacter`). See [roster.md](roster.md)'s API Endpoints section.
- **The offscreen-act gate (#3412 slice 3, ADR-0246):** `MyRosterEntrySerializer` also
  exposes `lifecycle_state` (plain read-only `CharField` mirror of
  `CharacterSheet.lifecycle_state`, no annotation, no migration), letting the Hall's
  OffscreenActsPlate render world-voice refusal prose for a docked
  CAPTURED/DEAD/RETIRED/UNKNOWN character instead of the offscreen-act rows. The
  actual gate — `actions.offscreen_gate.offscreen_act_state` — runs server-side in
  `Action.check_availability()` for journal/goal/persona/proclamation acts; see the
  [actions guide](../../src/actions/CLAUDE.md) and ADR-0246.
- **Integrates with:** accounts, character_sheets, scenes
- **Source:** `src/world/roster/`
- **Details:** [roster.md](roster.md)

### Kinship (#2062)
Person-node genealogy: typed parentage/union edges, truth-vs-public-record via
Secrets, souls with per-life-knowledge reincarnation chains, app-in slots/pools.

- **Models:** `Family` (`kind` FK `FamilyKind`, `influence`, #3617),
  `FamilyKind` (authored rows: Commoner, Noble, Crime, or any kind staff add;
  `styles_as_house`), `Kinsperson` (5 definition tiers; heredity stubs
  `species`/`power_band`, #2815; `believed_deceased` — the public record's
  belief about a death, independent of `is_deceased` the private truth,
  #3983; `is_missing` and `obituary`, the record's two further facts, #4239), `FamilyMembership`, `UnionKind`/`Union` (`is_betrothal` on the kind and `separated_at` on the union, #4870, with `kinship.betrothal_union_kind` and `separate_union`),
  `ParentageEdge` (6 kinds; step/in-law DERIVED; `is_ritual_invoker` marks the
  Tree of Souls dominant line), `KinspersonTraitValue` (lazily-pinned parent
  colors), `Soul`/`SoulIncarnation`, `KinSlotPool`; `Secret.subject_aware` delta
- **Enums:** `PowerBand` (Quiescent→Transcendent; null = assumed sub-Puissant)
- **Services:** `world.roster.services.kinship` — viewer-aware walks
  (`derive_relationship`, `family_tree_for`, `parents_of`...), writers
  (`record_parentage`/`record_union`/`record_incarnation`, memberships,
  `mint_from_pool`/`claim_appable_node`/`define_deferred`); `OMNISCIENT` sentinel.
  `world.roster.services.heredity` (#2815) — Parent Dominance:
  `derive_lines_for_child`/`derivable_species`/`allowed_trait_options` (#5605: the
  species' colors plus the parents', the one rule every color reader uses).
  `world.societies.houses.almanach.record_public_belief` (#3983) is the one
  writer of `believed_deceased` — a house's staff/service-placed retainer
  **household** (never a `FamilyMembership`) is a societies-side concept
  built alongside it; see `docs/systems/houses.md`'s Almanach de Catenys
  section.
- **Surfaces:** `families/` (+`has_open_positions`/`area_id` filters) +
  `families/:id/tree/` + `families/:id/slots/` REST — the same `FamilyViewSet`
  is also mounted at `/api/character-creation/families/` for CG; (#3003)
  `kin/tree/<character_id>/` (viewer-filtered graph payload for one character;
  since #4210 each node also carries `roster_entry_id`, the sheet route's id,
  beside `sheet_id`; since #4209 both tree payloads carry `house` (the gate
  shape), `realm_name`, and per node `full_name`/`short_name` from
  `houses.services.tree_names_for`, and `family_tree_for` reaches one hop
  past the name to a member's visible parents and children) +
  `kin/relationship/?a=&b=` (viewer-derived relationship
  label); (#4209) the family page `/families/:id`
  (`frontend/src/kinship/pages/FamilyPage.tsx`: gate, description, roll,
  tree, selected person, open seats; linked from the sheet's House row, the
  org house block's `family_id` and the realm hub's `family_id`); CG slot claim
  (draft `claimed_kin_slot/_pool`, `_bind_kinship_node` at finalize; FE
  `KinSlotPicker`; required on the claim path since #5130, ADR-5130: the list's
  `has_open_seat` via `open_seat_family_ids`, each seat's `head_relation` via
  `relations_to` and `houses.services.head_of_family`); CG invented parents
  (name and none paths only since #5130) (`second_parent_species` + draft_data
  names/genders → `_bind_invented_parents` + `_pin_heredity_back_inference` at
  finalize; FE `InventedParentsCard`); parent-aware
  `form-options/:species_id/?draft=` (inherited option groups + `is_required`);
  telnet `sheet/family`; staff admin. (#3003) Character-sheet FE:
  `KinshipPanel` (Kinship tab, `KinTreeGraph` + relationship readout). Seeds:
  cluster `kinship`
- **Consumed by:** #1884 recognition/succession law; #1985 estates (future);
  future child-generation spec (deferred, #2815)
- **Source:** `src/world/roster/models/families.py`, `services/kinship.py`,
  `services/heredity.py`
- **Details:** [kinship.md](kinship.md) · ADR-0097 · ADR-0173

### GM
Game Masters, their trust ladder, tables and tools, story areas and story NPCs. Code in
`src/world/gm/`.

- Main entry points: `cap_for_profile` (what a GM's level allows) and the `gm` telnet command.
- See [gm.md](gm.md) and the [GM roadmap](../roadmap/gm-system.md).

### Beta Reset (#3055 PR 2, PR 3)
Guarded management command that wipes every play-provenance row back to a pristine
CG/authoring-only baseline at the alpha→beta cutover, filtering on the acquisition-
provenance ledger (ADR-0206). Never an admin surface; four independent guards (hardcoded
constant, one-way DB latch, typed confirmation phrase, verified-fresh-backup precheck)
must all pass before `--execute` touches a row; defaults to a dry-run.

- **Models:** `ReleaseLatch` (`released_at`, `released_by` PROTECT AccountDB, `note`)
- **Services:** `world.beta_reset.services.wipe_pristine_world` /
  `preview_pristine_world_wipe` / `mark_released`; `SCOPE_TABLE` is the introspectable
  per-model delete/filter list (wholesale vs provenance-filtered)
- **Cutover policy (PR 3):** `world.beta_reset.cutover.run_beta_cutover` / `plan_cutover`
  (roster characters, reserved original characters and `--carry-over` characters are released
  to Available and progress-reset, then the wipe runs, one transaction);
  `world.beta_reset.progress.reset_character_progress` / `plan_progress_reset`;
  `world.roster.services.activity.is_reserved_against` /
  `end_all_tenures_to_available`; `world.distinctions.services.delete_character_distinction`
- **Commands:** `arx manage beta_reset [--execute --confirm "..." --backup-verified-at ...
  --carry-over <sheet id>]`,
  `arx manage mark_beta_release --released-by <username>`
- **Source:** `src/world/beta_reset/`, `src/world/management/commands/beta_reset.py`,
  `src/world/management/commands/mark_beta_release.py`
- **Details:** [beta_reset.md](beta_reset.md) · ADR-0206 · ADR-0207 · ADR-3055

### Scenes
Where roleplay is recorded: scenes, messages, who may read them, scene actions and consent,
rounds, places, reactions and perception. Code in `src/world/scenes/`.

- Main entry points: `create_scene_in_room`, `finish_scene_full`, `create_action_request` and
  `InteractionQuerySet.visible_to`.
- See [scenes.md](scenes.md). Block, mute and friendship are in
  `src/world/scenes/CLAUDE.md`.

### Stories
Player-driven narrative campaign system with hierarchical structure and task-gated progression.

- **Models:** `Story` (incl. `summary` - player-facing "The Story So Far"; `description` = GM pitch; `owner` = who it belongs to, `StoryOwner`; `scope` = how big it is, `ImpactTier`), `Chapter`, `Episode`, `Transition`, `Beat` (incl. `outcome_key`, denormalised from `BeatCompletion.outcome_key`, #3565), `BeatCompletion` (incl. `outcome_key`), `EpisodeResolution`, `TransitionRequiredOutcome` (incl. `required_outcome_key`, #3565), `StoryProgress`, `GroupStoryProgress`, `GlobalStoryProgress`, `AggregateBeatContribution`, `AssistantGMClaim`, `SessionRequest`, `StoryGMOffer` (directed CHARACTER-owned player→GM offer), `GroupStoryRequest` (covenant-scoped broadcast ask for a GM, #2119 - see below), `StoryNote` (append-only OOC authorial memory, never player-visible), `Era`, `StoryParticipation`, `TrustCategory` (a feedback-rating dimension, not a gate — #3726), `BeatOpponentLine`/`BeatStagedTemplate` (session prep child rows on ENCOUNTER/SITUATION beats, #3425 - see below), `BeatStagedBattle`/`BeatStagedBattleUnit` (a whole pre-staged battle on an ENCOUNTER beat, O2O + child rows, mutually exclusive with `BeatOpponentLine`, #3569 - see below), `StoryScenario` (`story` FK + `template` O2O onto `missions.MissionTemplate`, `related_name="story_scenario"`; the ownership link that makes the mission scenario graph a story beat's body, #3565 - see below and Missions & Living Grid)
- **The scenario graph is a beat's body, not a second option engine (#3565):** a `Beat` (SITUATION or TASK kind) points at a `missions.MissionTemplate` via `required_mission`; when that template is `StoryScenario`-owned, the story's Lead GM authored it under the trust ladder rather than staff. `Transition.mode`/`TransitionMode`/`AmbiguousTransitionError` are retired: routing is fully automatic, the lowest `(order, pk)` eligible outbound transition fires, and `services/routing.py`'s `routing_report`/`RoutingReport` (surfaced as `routing_problems` on the episode payloads and `EpisodeDetailSerializer.routing_ambiguous`, #3563) warns the author tree when two transitions could both be eligible at once, or when a beat/stake outcome has no accepting transition. `Beat.predicate_type` defaults to `OUTCOME_TIER` (was `GM_MARKED`) - a beat resolves from its graph, an encounter, a battle, or a decisive check by default; GM-marked is now the exception, authored only for an out-of-band fact a machine grader cannot see. See stories.md's "StoryScenario" section and Missions & Living Grid below.
- **Session prep + Run Beat (#3425, #3569):** a GM authors `BeatOpponentLine` (creature × count × position hint) on an ENCOUNTER beat, `BeatStagedTemplate` (situation XOR challenge template) on a SITUATION beat, or - mutually exclusive with `BeatOpponentLine` - a whole `BeatStagedBattle` (blueprint/region/name/party side + `BeatStagedBattleUnit` lines) on an ENCOUNTER beat, #3569 - nested read-write on `BeatSerializer`, including the id-based-diff update path for the child lists and an omitted-vs-null convention for the single nested `staged_battle`. `RunBeatAction` (`run_beat`)/`GMListRunnableBeatsAction` (`gm_list_runnable_beats`, `actions/definitions/gm_story.py`) instantiate the authored prep into the GM's live scene in one call: for ENCOUNTER, creates a `CombatEncounter`/spawns opponents, or - when a `BeatStagedBattle` exists - stages a `Battle` from its blueprint instead (`Battle.story_beat=beat`, units spawned by side/place, the running scene's present party enlisted on the declared side, idempotent re-run); for SITUATION, instantiates situations/challenges; and sets `scenes.Scene.running_beat` (the first-class "scene is running this beat" pointer, cleared by `finish_scene_full`). Web: `BeatFormDialog`'s kind-gated repeatable rows (plus an Opponents/Battle toggle for ENCOUNTER, mounting `BattlePrepEditor` in Battle mode) + `GMAdjudicationPanel`'s Run Beat tab ("Start siege" for a staged-battle row, navigates to `/scenes/{battle_scene_id}/battle`). See stories.md's "Session prep"/"Run Beat" sections and scenes.md's "Session prep: Run Beat".
- **Scene clock (#3567; ADR-0264):** `Beat.clock_size` (0 = no clock) authors a countdown that
  `RunBeatAction` opens as a `world.scenes.models.SceneClock` (`scenes` app, keyed by beat, one
  open row per beat) when the beat runs. Filled by two sources - combat round starts
  (`begin_declaration_phase`, `world.combat.services`; battle rounds never call it, so a staged
  battle's own rounds don't tick) and the GM `advance_clock` gesture (`AdvanceClockAction`,
  `actions/definitions/gm_story.py`, telnet `story clock [n]`) - both via `tick_scene_clock`
  (`world.scenes.clock_services`, the sole writer of `SceneClock` rows: also
  `start_scene_clock`/`open_clock_for_beat`/`close_open_clock_for_beat`/`close_scene_clocks`). A
  full clock stamps FILLED and schedules the beat's EXPIRED completion via
  `transaction.on_commit`, lock-then-checked so a later round-pipeline failure can never roll
  back a completion players were already told about. `finish_scene_full` closes every clock
  opened in that scene as SCENE_ENDED (no completion); any other beat completion closes the open
  clock as COMPLETED. Player-visible on every scene viewer as `SceneDetailSerializer.clock`
  (`{size, filled}`, no beat/consequence named) rendered by `SceneClockPips.tsx` on the scene
  header; the GM story rail additionally shows the beat's authored `clock_size` plus an Advance
  control. See stories.md's "Scene clock" (Run Beat section) and scenes.md's "Scene clock".
- **Declared-risk badge (#3433):** `SceneDetailSerializer.declared_risk` - the player-visible
  sibling of the GM-gated `running_beat` field, tier string only (`RenownRisk`, never a beat
  id/name). Precedence: `scene.running_beat.risk` → the active `CombatEncounter.story_beat.risk`
  → the scene's PENDING `DecisiveCheckMarker.beat.risk` → `null`; `RenownRisk.NONE` also renders
  nothing. Web: `SceneHeader.tsx`'s `DeclaredRiskBadge`, beside the "In Combat" badge. See
  scenes.md's "Declared-risk badge" section.
- **Room art backdrop (#3556):** `SceneDetailSerializer.art_url` - the scene room's resolved art
  (`world.locations.services.resolve_area_art`: room thumbnail, then the nearest ancestor area's
  art, #3477 cascade); `null` when nothing designates art anywhere. No new authoring surface.
  Web (render-or-vanish, never a card): `SceneHeader.tsx` as a scrimmed banner behind the title,
  and `TacticalMap.tsx`'s optional `artUrl` prop (wired only from `SceneTacticalMap.tsx`) as a
  dimmed backdrop behind the position-node graph. See scenes.md's "Room art backdrop" section.
- **Authoring backbone enums:** `StoryOwner.UNASSIGNED` (new default), `StoryMaturity` (PITCH/OUTLINE/PLOT — per-node authoring completeness on Story/Chapter/Episode), `BeatKind` (SITUATION/ENCOUNTER/TASK/REQUIREMENT), `ProgressStatus` (ACTIVE/WAITING_FOR_GM/RESTING/COMPLETED on the three Progress models; **not currently exposed to the frontend** — see stories.md follow-ups)
- **`BeatPredicateType.FACTION_STANDING_AT_LEAST` (#1760):** a Beat gates on accumulated `SocietyReputation`/`OrganizationReputation.value` — `Beat.required_society`/`required_organization` (exactly one) + `required_standing`; evaluator `_evaluate_faction_standing_at_least` (`world.stories.services.beats`). Read-side complement to the Stakes Contract Engine's `FACTION` `subject_standing_delta` writer (below)
- **`BeatPredicateType.NPC_REGARD_AT_LEAST` (#3570):** a Beat gates on a named NPC's `NpcRegard` for the character, using `Beat.required_npc_sheet` (the NPC, FK → CharacterSheet, SET_NULL) + `required_standing` (shared with the faction predicate above); evaluator `_evaluate_npc_regard_at_least` reads `NpcRegard` from the NPC's primary persona toward the character's primary persona (missing row = 0, never `NPCStanding.affection` or the relationships affection track). Read-side complement to the Stakes Contract Engine's `NPC_FATE` `npc_regard_delta` writer and the structured-consequence `SHIFT_NPC_REGARD` pool effect (below); GROUP/GLOBAL scopes fall through to UNSATISFIED like the faction sibling (neither is in the ANY-member predicate set)
- **GM↔player visibility contract:** `description`/`consequences` are GM/staff-only; `summary` is player-facing ("The Story So Far"), blanked while node `maturity == PITCH`. Enforced server-side in two places: the three Detail serializers' `to_representation` (via `_gm_text_gate`, default-deny when no request) **and** `serialize_story_log` (per-beat internals gated to privileged roles). No dedicated `pitch` field by design — `description`=GM pitch, `summary`=player recap
- **Reactivity entry points (Phase 3):** `stories.services.reactivity.on_character_level_changed` / `on_achievement_earned` / `on_condition_applied` / `on_condition_expired` / `on_codex_entry_unlocked` / `on_story_advanced`. The general-purpose `on_character_state_changed` also gets called directly (#3570): `world.npc_services.regard.record_npc_regard_event` (after its regard write) and `world.societies.renown.bump_society_reputation`/`bump_organization_reputation` (after a non-zero reputation write), so an `NPC_REGARD_AT_LEAST`/`FACTION_STANDING_AT_LEAST` beat can flip in the same request
- **Key Services:** `evaluate_auto_beats`, `record_gm_marked_outcome`, `record_scenario_outcome` (`world.stories.services.beats`; a scenario run's ending on an OUTCOME_TIER beat, #3565, closes #3560), `record_aggregate_contribution`, `get_eligible_transitions` (`services/transitions.py`), `routing_report` / `routing_reports_for_episodes` (`services/routing.py`, authoring-time dead-end + ambiguity report, #3563), `resolve_episode` (reconciles ProgressStatus on advance; distinguishes routing-block from authoring frontier; routing is now fully automatic, no `chosen_transition` input), `create_character_progress` / `create_group_progress` / `create_global_progress` (reject UNASSIGNED scope), `services.frontier.resolve_frontier` / `set_progress_status`, `services.maturity.promote_episode_maturity`, `services.dashboards.compute_story_status_line`, `catch_up_character_stories` (called from `Character.at_post_puppet`), `services.scenarios.create_scenario_for_beat` (#3565, the write side of `POST /api/beats/{id}/scenario/`)
- **API Endpoints:** `POST /api/episodes/{id}/promote/` (set node maturity; PLOT-gate mirrored in `PromoteEpisodeInputSerializer` → 400 on gate violation), `POST /api/episodes/{id}/resolve/` (fire `resolve_episode`; body `{progress_id?, gm_notes?}` - no `chosen_transition`, #3565, routing is automatic), `POST /api/beats/{id}/scenario/` (GM authors a scenario graph as the beat's body, #3565: creates the `MissionTemplate` + `StoryScenario` row, sets `beat.required_mission`; idempotent), `GET /api/scenes/{id}/scenario/` (#3565, `world.scenes` - the running scenario's node/options for the party, ballots + node for the GM, see stories.md), `POST /api/stories/{id}/assign-to-owner/` (lift a story out of UNASSIGNED; sets owner + creates the matching progress record; 400 if already-assigned or owner↔target invariant violated), `GET /api/stories/gm-queue/` + `GET /api/stories/staff-workload/` (now query-bounded with `assertNumQueries` locks; staff-workload per-GM membership is status-agnostic), plus standard ViewSet CRUD and the existing `log/` / `my-active/` / beat-`mark`/`contribute` / AGM-claim / session-request actions, and append-only `/api/story-notes/`
- **Authoring/run-control UI:** `StoryAuthorPage` (`/stories/author`, and
  `/stories/author/<id>` for the chosen story) carries the run-control surface — `PromoteMaturityButton` (inline PLOT-gate 400), `ScopeAssignDialog`, GM Notes tab (StoryNote), inline `ProgressStateBanner`, Resolve/Mark run-control, nimble +Beat/+Branch quick-add; `BeatFormDialog` exposes kind/advances/risk (risk staff-gated); forms use "Internal GM Description" / "The Story So Far" labels + episode `resting_conclusion`/`is_ending`
- **Integrates with:** scenes (episode content), roster (participants), achievements / conditions / codex / classes (predicate evaluation + reactivity hooks fire from their services), narrative (beat completions and episode resolutions emit NarrativeMessages)
- **Player→GM recruitment loop (#2119):** `GroupStoryRequest` — a covenant officer's open,
  broadcast ask for a GM (PENDING/ACCEPTED/WITHDRAWN; one PENDING per covenant, DB partial-unique
  constraint). Authoring gated by `covenants.CovenantRank.can_request_gm` (new flag, mirrors
  `can_lead_rituals`) via `covenants.services.can_request_gm_for_covenant`. Services
  (`stories.services.tables`): `request_gm_for_covenant`, `claim_group_story_request` (creates the
  GROUP-owned `Story` + `GroupStoryProgress` bound to the claiming GM's table, and seats every
  active `CharacterCovenantRole`'s persona at that table via the existing `gm.services.join_table`
  — no schema change to `GMTableMembership`), `withdraw_group_story_request`. Actions
  (`actions/definitions/gm_stories.py`): `RequestGMForCovenantAction`, `ClaimGroupStoryRequestAction`,
  `WithdrawGroupStoryRequestAction` — REGISTRY backend, reachable from web via the generic
  `POST /actions/characters/<id>/dispatch/` **and** telnet (`covenant request-gm`/
  `withdraw-gm-request`, `gm claim <id>`) — deliberately not a bespoke DRF `@action` (the gap that
  left `StoryGMOffer` telnet-less). Read-only `GroupStoryRequestViewSet`
  (`/api/group-story-requests/`; staff see all, any GM sees the PENDING queue + their own claims,
  others see only their own covenants' requests). `GMQueueView`/`GMDashboardView` gain
  `open_group_requests` (visible to any GM, not scoped to existing tables/stories).
- **Source:** `src/world/stories/`
- **Details:** [stories.md](stories.md)

### Stakes Contract Engine (#1770 PR1-4; web editor + GM-pick retirement #3561)
GM-authored, player-visible "what's actually at risk" contract backing a story
`Beat`'s risk declaration — named stakes with WIN/LOSS/WITHDRAWAL branches, banded
by designer-tunable calibration rows, priced for the actual party at scene-start
lock (activation wired at every commit surface, PR4), read by the Legend award,
resolved per-stake at beat completion (machine grading; a named branch is chosen
by the completing beat's authored `outcome_key`, never a runtime GM pick - #3561,
ADR-0259), and paying authored win-reward lines through an anti-farming activation
gate (PR3). ADR-0067. The full contract is now editable from the story author
page (`StakesPanel` on the beat, #3561) - see the "Web editor + GM-pick
retirement" entry below.

- **Models:** `RiskCalibration` (per-tier severity floor/ceiling + `max_fuse_hops`
  chain-rule bound; `reward_floor`/`reward_ceiling` band the WIN reward total —
  PR3, ceiling 0 = unconfigured), `StakeTemplate`
  (menu-first catalog, `min_risk`/`max_risk` band), `Stake` (beat FK
  `related_name="stakes"`; typed subject FKs incl. `subject_asset` (#3561, →
  `assets.NPCAsset`) + `subject_label`; `player_summary`),
  `StakeResolution` (stake FK `related_name="resolutions"`; `column`
  WIN/LOSS/WITHDRAWAL; `outcome_key` (#1760 — designer slug naming a branch
  within `column`'s polarity, blank = plain default; unique
  `(stake, column, outcome_key)`); `consequence_pool`; `escalates_to_risk`;
  PR2 writer payloads `forfeits_subject_item` / `subject_standing_delta`
  (dispatch by `subject_kind` — `NPC_FATE` writes `NPCStanding`, `FACTION`
  writes `SocietyReputation`/`OrganizationReputation`, #1760) /
  `sets_subject_lifecycle` — pillar-12 validated; `machine_match_lifecycle_state`
  (#1760 — generalizes the old NPC-vitals DEAD-only override to the full
  `LifecycleState` ladder; a match wins over the beat-derived column, even
  crossing WIN/LOSS polarity); `npc_regard_delta` (#2039 writer, exposed on the
  serializer #3561) and `transitions_subject_asset` (#3561 writer, `ASSET`-only,
  transitions `subject_asset` to COMPROMISED/LOST/DISMISSED)), `StakeRewardLine`
  (PR3; ITEM/CLUE/CODEX sinks added #3566; resolution FK
  `related_name="reward_lines"`; `sink` MONEY/RESONANCE/ITEM/CLUE/CODEX;
  `amount` per-participant money-equivalent scalar (pinned to
  `item_template.value` for ITEM); `resonance`/`item_template` (PROTECT)/
  `clue` (PROTECT)/`codex_entry` (PROTECT) each required iff `sink` matches),
  `StakeContractActivation`
  (lock + audit row; partial-unique open-per-beat; `effective_risk`),
  `StakeOutcome` (PR2 per-stake resolution audit/routing row; exactly one per
  stake; `method` is always MACHINE since #3561 retired `GM_PICK`);
  `Beat.target_level`; `TransitionRequiredOutcome.stake` +
  `required_stake_column` (PR2 stake-level transition routing, authorable via
  `TransitionFormDialog`'s stake-column routing mode, #3561).
- **Enums:** `StakeSeverity` (SETBACK…REMOVAL, 1-5), `StakeSubjectKind` (incl.
  `ASSET`, #3561), `StakeResolutionColumn`, `StakeOutcomeMethod` (`MACHINE` only
  since #3561 retired `GM_PICK`), `StakeRewardSink` (MONEY/RESONANCE/ITEM/CLUE/
  CODEX, #3566 added the last three - no Legend sink; Legend stays automatic),
  `RISK_LADDER`, `DEFAULT_RISK_CALIBRATIONS`.
- **Key Services (`world.stories.services.stakes`):** `compute_effective_risk`
  (party-level-vs-target-level curve, `LEVELS_PER_TIER=2`, bounded +1 under-level
  upgrade), `validate_stakes_readiness` (severity bands + WIN reward band (PR3)
  + jeopardy-reachability fuse walk over the failure cascade — PITCH episodes
  never count),
  `activate_stakes_contract` (idempotent lock; unready → effective `NONE`),
  `effective_risk_for_beat` (read seam consumed by `_legend_award`),
  `resolve_open_activation` (wired into the beat-completion tail).
- **Key Services (`world.stories.services.stake_resolution`, PR2; branch
  selection reworked #3561):** `resolve_stakes_for_completion` (completion-tail
  machine grading; NPC-vitals DEAD → LOSS override; `outcome_key`-matched named
  branch selection, #3561; withdrawal and revoked-consent branch firing both
  record the empty outcome when unauthored, Decision 2 #3561; idempotent audit
  rows), `_branch_for_column` (#3561 - the shared branch picker: lifecycle
  match, then `outcome_key` match, then plain default, then first authored),
  `stake_resolution_payload_problems` + `sheet_is_player_held` (pillar-12
  no-fiat validation; #3561 added the `transitions_subject_asset`-requires-ASSET
  check), `_apply_stake_rewards` (PR3 - WIN payout per line x
  participant, gated on a ready effective-risk-bearing activation; each
  line x participant delivery individually try/excepted since #3566 so one
  failure doesn't stop the rest; sinks: `currency.deliver_mission_money`,
  `magic.grant_resonance` with `GainSource.STAKE_REWARD`,
  `items.narrative_grants.grant_touchstone_item_to_character` (#3566),
  `clues.grant_clue_target` (#3566), `codex.grant_codex_entry` (#3566);
  deliberately NOT the missions deed router). CLUE/CODEX delivery
  (`_deliver_knowledge_reward_line`) skips an NPC participant with no
  `roster_entry_or_none` while MONEY/RESONANCE/ITEM still pay that
  participant (#3566).
  `resolve_stake_by_gm_pick` and `POST /api/stakes/{id}/resolve/` are removed
  (#3561, ADR-0259). Cross-app writers: `items.forfeit_item_instance`
  (soft-forfeit), `npc_services.adjust_npc_affection`,
  `roster.set_lifecycle_state`, `assets.transition_asset_status` (#3561);
  `vitals._mark_dead` now propagates
  `LifecycleState.DEAD` to the roster lifecycle.
- **Opt-in surfaces (PR4):** `check_stake_boundaries`
  (`world.stories.services.boundaries` — real hard-line/treasured-subject
  registry since #1771, see [Boundaries](#boundaries) below;
  `StakeBoundaryReport` in `world.stories.types`; `blocked_reason_private` is
  staff-only, ADR-0033); `stakes_summary_for_beat` +
  `StakesSummarySerializer`/`StakeSummarySerializer` (pillar 9 — branch contents
  never serialized; `StakeSummarySerializer.reward_kinds`, #3566, is the one
  exception in spirit only - sorted/deduped payout *category* labels
  (`REWARD_KIND_BY_SINK`: money/resonance/item/knowledge, CLUE and CODEX both
  read as "knowledge"), never an amount or a target); `GET
  /api/beats/{id}/stakes-summary/`; `GET
  /api/scenes/{id}/stakes-summary/` (#3561 - the scene-scoped sibling, since a
  player never receives the running beat's id from any scene payload; delegates
  to the same builder); `combat_stakes` on
  both consent-prompt serializers (`world.scenes.action_serializers`) rendered
  by `ConsentPrompt`; activation wired at `create_pvp_duel`/`create_lethal_duel`/
  `seed_or_feed_encounter_from_cast` (via `combat.beat_wiring.
  activate_stakes_for_scene` + `staked_unsatisfied_beats_for_scene`), at
  `issue_mission` (via `missions.services.beat.activate_stakes_for_instance`), at the first
  act of anyone on a mission run (`activate_stakes_for_party`, before the result, #5780),
  and via the `declare_stakes` GM action (freeform scenes);
  `missions.MissionRiskAcknowledgement` + `MISSION_RISK_ACK_TIER` gate with the
  two-phase `acknowledge_risk` opt-in inside `npc_resolve`
  (`MissionRiskUnacknowledgedError`); `InteractionOfferSerializer.risk_tier`
  pre-accept surfacing. NPC mission offers now carry the opt-in themselves
  (#1780): `MissionOfferDetails.source_beat` (staff-authored, exposed on
  `MissionOfferDetailsSerializer`) copies onto `MissionInstance.source_beat` at
  `issue_mission`, so the risk gate also fires — and surfaces the linked
  beat's `player_summary` stake lines — whenever that beat is staked
  (`risk != NONE`), independent of the template's own `risk_tier`; ADR-0085
  puts the FK on `MissionOfferDetails`, not the unified `NPCServiceOffer`.
  `MissionOfferDetails.target_project` (#2045) copies onto
  `MissionInstance.target_project` at `issue_mission` — same instance-binding
  shape as `source_beat`. A PROJECT reward sink (`DeedRewardSink.PROJECT`)
  routes through `apply_deed_rewards` → `add_contribution(kind=MISSION)` →
  `maybe_complete_immediately`. Loud refusal at issuance when PROJECT lines
  exist but no project is bound; soft-skip-with-notice at payout when the
  project is non-ACTIVE or null. ADR-0103.
  GM-tier mission assignment (#2048): `gm_assign_mission` creates a
  `MissionInstance` with `source_beat` set (direct drop, no accept gate).
  `Beat.required_mission` is wired as the beat's authoring pointer
  (writable on `BeatSerializer`). Stakes arm lazily on the player's first
  beat action (engagement-armed stakes), not at assignment time.
  `BeatViewSet.assign_mission` action (`POST /api/beats/{id}/assign-mission/`,
  `CanAssignMissionToBeat` — Lead GM or staff). ADR-0104.
- **Web editor + GM-pick retirement (#3561, ADR-0259):** `StakesPanel` mounted
  under the beat in `StoryAuthorTree` (collapsible) and `BeatFormDialog` (edit
  mode) - `StakeRow` (template, `SubjectRefFields` subject picker with a new
  ASSET case), `BranchColumns` (WIN/LOSS/WITHDRAWAL, per-subject-kind writer
  fields), `RewardLinesEditor`, `ReadinessStrip`. Every write goes through the
  existing CRUD viewsets - no new write endpoint. `TransitionFormDialog`'s
  `AddRoutingRow` gained a stake-column routing mode (writes
  `TransitionRequiredOutcome.stake`/`required_stake_column`). `GMStoryRail`
  gained a Stakes section (`rail_services._serialize_stakes`/
  `_serialize_activation`) showing each stake's outcome once fired plus the
  activation strip. `SceneHeader`'s declared-risk badge is now a toggle opening
  a "What is wagered" panel reading the scene stakes-summary endpoint above.
  `NPCAssetViewSet`'s search (`?name=`) backs the ASSET subject picker, widened
  for a non-staff GM to their own assets plus assets promoted within a story
  they lead (never every player's assets). Readiness gained two problems for
  named-branch authoring gaps: a column with a named branch but no default,
  and a named key the beat's scenario doesn't declare.
- **Three-concepts disambiguation:** `Beat.risk`+contract (stakes/reward) is
  distinct from `combat.RiskLevel` (cast-pull acknowledgement gate) and
  `combat.StakesLevel` (GM access scope) — see stakes.md.
- **Integrates with:** stories (`Beat.risk`/`target_level`, `Transition` fuse
  walk + stake-level routing), societies (`RISK_LEGEND_AWARDS`), mechanics
  (`_legend_award` scaling), checks (`Consequence.character_loss` reachability
  test; branch pools via the shared `_fire_pool_with_context`), combat
  (FLED/ABANDONED withdrawal wire + PR4 activation seams), items /
  npc_services / roster / assets (writers - `assets.transition_asset_status`,
  #3561), currency / magic (PR3 win-reward sinks),
  scenes / missions / actions (PR4 opt-in surfaces; #3561 adds the GM rail
  Stakes section + scene stakes-summary)
- **Source:** `src/world/stories/` (models/services/serializers/views — search `#1770`)
- **Details:** [stakes.md](stakes.md)

### Custody & Cross-GM Clearance (#2001)
GM-authorable protection guarding a story's load-bearing assets (NPCs, items, factions,
locations, custom subjects — `StoryProtectedSubject`, replaces the NPC-only
`StoryNPCDependency`) from being appeared-with/harmed/removed by actors at *other*
tables, absent an active `CustodyClearance` at sufficient scope (APPEAR < HARM <
REMOVE). One seam (`check_subject_custody`) gates every enforcement point: the NPC
death guard, stake authoring, `StakeResolution` writer fire-time recheck, and
`add_opponent` spawning. Clearance requests may name the protection by pk or (the only
self-serviceable path when the requester doesn't know the pk — see ADR-0099) by
`subject_kind` + typed identity ref, fanning out across every story independently
protecting that identity. Grant/deny is the protecting story's Lead GM only (no staff
bypass); a denied or stale request escalates to staff. Story-declared narrative
structure — distinct from `world.boundaries` (player-declared emotional safety, see
below); ADR-0098.
- **Key Models:** `StoryProtectedSubject`, `CustodyClearance`
- **Key Services (`world.stories.services.custody` / `custody_clearance`):**
  `check_subject_custody`, `is_death_prevented_by_story`, `request_clearance`,
  `grant_clearance`/`deny_clearance`, `escalate_clearance`, `resolve_escalation`,
  `revoke_clearance`, `matching_active_protected_subjects`
- **API:** `/api/protected-subjects/` (owner/lead-GM CRUD, soft-deactivate `DELETE`),
  `/api/custody-clearances/` (list/create + `grant`/`deny`/`escalate`/`resolve`/`revoke`
  actions)
- **Telnet:** `story protect`, `story clearance` (`src/commands/story.py`)
- **Frontend:** `ProtectedSubjectsPanel` (StoryAuthorPage tab), `ClearanceInbox`
  (GMQueuePage section) — `frontend/src/stories/components/`
- **Integrates with:** stakes (custody gates on `StakeSerializer`/`StakeResolution`
  writers), boundaries (shared `_subject_identity` matching, separate axis), combat
  (`add_opponent` APPEAR gate), GM (`GMProfile`/`GMTable.gm` custodian identity)
- **Source:** `src/world/stories/` (search `#2001`)
- **Details:** [custody.md](custody.md)

### Boundaries
Player-private content-boundary registry backing `check_stake_boundaries` (#1771):
hard lines (auto-blocked `ContentTheme` matches, always private) and treasured
subjects (specific entities requiring an explicit pre-scene sign-off), plus a
consent-style sharing layer, a scene "lines & veils" aggregate, and a privacy-safe
GM availability read. ADR-0086 (extends ADR-0024, ADR-0033).

- **Models:** `ContentTheme` (NaturalKey on `key`, staff-authored),
  `PlayerBoundary` (owner `PlayerData`; `kind` HARD_LINE/ADVISORY; `theme` FK,
  `PROTECT`; `detail`; + `VisibilityMixin`), `TreasuredSubject` (owner
  `RosterTenure`; `subject_kind`; typed subject FKs mirroring `Stake` —
  `character_sheets.CharacterSheet` / `items.ItemInstance` / `societies.Society` /
  `societies.Organization`, all `SET_NULL`; `subject_label`; + `VisibilityMixin`).
  Stories-side: `StakeTemplate.content_themes` (M2M → `ContentTheme`),
  `TreasuredSignoff` (beat/player_data/treasured_subject FKs; `active` property).
- **Enums:** `BoundaryKind` (HARD_LINE/ADVISORY), `TreasuredSubjectKind` (mirrors
  `StakeSubjectKind` values verbatim, no `stories` import — ADR-0010).
- **Two matching mechanisms:** hard lines are a coarse `ContentTheme` intersection
  (player hard-line ∩ `StakeTemplate.content_themes` blocks the whole contract);
  treasured subjects are a fine specific-entity identity match
  (`_subject_identity`, shared by the enforcement check and the withdrawal
  override) requiring a `TreasuredSignoff`, not a block.
- **Key Services (`world.boundaries.services`):** `scene_lines_and_veils(scene,
  viewer_tenure) -> SceneLinesAndVeils` — anonymized, hard-line-free scene
  aggregate (`world.boundaries.types`: `SharedAdvisoryBoundary`,
  `SharedTreasuredSubject`, `SceneLinesAndVeils`).
- **Key Services (`world.stories.services.boundaries`, per ADR-0010 dependency
  direction — `boundaries` never imports `stories`):** `check_stake_boundaries`
  (real registry since #1771, unchanged contract), `grant_treasured_signoff`,
  `withdraw_treasured_signoff`, `stake_availability(beat, character_sheets) ->
  StakeAvailability` (`world.stories.types`: `available`/`blocked`/
  `needs_signoff` counts only). Resolution override:
  `resolve_stakes_for_completion` routes a withdrawn treasured stake to
  `StakeResolutionColumn.WITHDRAWAL` at ordinary completion (siblings unaffected).
- **API:** `/api/boundaries/` — `content-themes` (read-only), `player-boundaries`,
  `treasured-subjects` (owner-scoped `ModelViewSet`s, no staff carve-out),
  `scenes/{id}/lines-and-veils/`; `/api/treasured-signoffs/` +
  `/api/beats/{id}/stake-availability/` (mounted on the stories router, same
  dependency-direction reason).
- **Frontend:** `frontend/src/boundaries/` — `BoundariesPage`
  (`/profile/boundaries`, a Profile tab): boundary authoring, treasured-subject
  flagging, pre-scene sign-off; `SceneLinesAndVeilsCard` on `SceneDetailPage`.
- **Privacy invariant (ADR-0033/ADR-0086):** hard-line `theme`/`detail` and
  `blocked_reason_private` never reach a player- or GM-facing surface —
  structurally (owner-scoped querysets, hard-line-only-ever-excluded queries,
  counts-only value objects), not by convention.
- **Seed data:** `world.boundaries.factories.make_default_content_themes()` — a
  small starter `ContentTheme` set (child endangerment, suicide/self-harm, sexual
  violence, torture); not yet wired into a `world/seeds/clusters.py` cluster.
- **Integrates with:** stories (stakes contract enforcement + resolution), consent
  (`VisibilityMixin` reuse), roster (`RosterTenure` ownership), character_sheets /
  items / societies (typed subject FKs), scenes (`persona_handler` participant
  resolution for the lines-&-veils aggregate).
- **Source:** `src/world/boundaries/`; enforcement/sign-off/availability in
  `src/world/stories/services/boundaries.py`
- **Details:** [boundaries.md](boundaries.md)

### Narrative
General-purpose IC message delivery — GM/Staff/automated messages to characters. Used by stories for beat and episode-resolution informs; also available for atmosphere, visions, happenstance.

- **Models:** `NarrativeMessage` (body, ooc_note, category, sender_account, optional related_story / related_beat_completion / related_episode_resolution FKs), `NarrativeMessageDelivery` (message + recipient_character_sheet, delivered_at, acknowledged_at), `AmbientEmoteLine` (authored prose + weight/cooldown/fire-chance), `AmbientEmoteCondition` (0+ leaf conditions per line, AND/OR-composed)
- **Categories:** STORY, ATMOSPHERE, VISIONS, HAPPENSTANCE, SYSTEM, COVENANT, RENOWN,
  WEATHER (weather tick emits),
  ABILITY (access-change notifications — gained/lost techniques or capabilities; also used
  by `announce_achievement` for first-ever Discovery ceremonies on discoverable content)
- **Key Services:**
  - `send_narrative_message(recipients, body, category, ...)` — atomic create + fan-out + real-time push to puppeted recipients via `character.msg()` with the `|R[NARRATIVE]|n` color tag (a VISIONS message gets `|G[VISION]|n`, #3779) and `{"type": "narrative", "category": ...}` on the frame, then a `story_messages_changed` frame on commit, on which the web client reads the list and unread numbers again; offline recipients stay queued
  - `deliver_queued_messages(sheet)` — drains queued deliveries at login (called from `at_post_puppet` via stories login service)
- **Pattern:** One message fans out to many recipients via NarrativeMessageDelivery rows (e.g., GM sends covenant message to 5 of 8 members — one message, five delivery rows). Messages are immutable; delivery rows track per-recipient state.
- **API Endpoints:** `GET /api/narrative/my-messages/?character_sheet=<id>` (required; a character the requester can act as, `PlaysCatalogSheet`; paginated, filterable by category / related_story / acknowledged), `POST /api/narrative/deliveries/{id}/acknowledge/`
- **Integrates with:** stories (beat completions + episode resolutions emit messages via `stories.services.narrative`), character_sheets (recipient), accounts (sender)
- **Ambient room reactions (#2471 v2):** `AmbientEmoteLine` (authored prose + weight/cooldown/
  fire-chance) + `AmbientEmoteCondition` (0+ leaf conditions per line, AND/OR-composed) — species/
  resonance-threshold/distinction/fame-tier/legend-deed conditions compile (`world.narrative.ambient_content
  .compile_line_filter`) to real Trigger-system filter conditions, extending the DSL's existing
  method-dispatch pattern (`Character.has_property`/`has_capability`/`shares_covenant_with`) with
  four methods (`has_resonance_at_least`/`has_public_distinction`/`fame_tier_at_least`/
  `has_legend_deeds`). The `LEGEND_DEED` condition (#2523) gates on the entering persona having
  common-knowledge, non-secret deeds (via `Persona.legend_murmur` handler, cached). Lines with
  `{name}`/`{deeds}` placeholders in their body are dynamically templated from the entering
  persona's display name and deed titles (`_render_body`); static lines pass through unchanged,
  and a line whose slot cannot be filled is not sent (#5422). `entry_line_problem(text)` refuses
  any other word in braces. One delivery path, `send_entry_text(EntryText, character, room, *, wait_keys)`
  (`narrative/types.py` holds `EntryText`), serves room and area lines and a Mage Scar's text
  (`MagicalAlterationTemplate.entry_line`/`own_entry_line`, #5422), which
  `deliver_scar_lines(character, room)` sends from `Character.at_post_move`. Every entry line waits
  in the room it fired in: `Room.line_cooldowns` (`narrative/line_cooldowns.py`, `LineCooldowns`,
  `line_key`, `scar_line_key`, `scar_bearer_key`), in memory only, the cooldown mechanism for
  lines (PR #5505).
  Dispatched via the existing Flows/Triggers `MOVED` event: at grid-bundle import
  (`core_management.grid_import._install_ambient_triggers`), lines are grouped by their compiled,
  identical condition set, and each distinct group gets one DERIVED `TriggerDefinition`/
  `FlowDefinition`/`Trigger` (not authored directly, not a fixed config singleton — computed from
  content, like `RegionWeatherState`). `deliver_ambient_group` only picks among an
  already-matched group's own lines (weighted + cooldown + fire-chance); it never re-decides
  whether a condition matched. Supersedes `world.societies.fame_reactions` (#881, retired).
- **Ambient room texture (#2988):** `AmbientEmit` (periodic room-*linger* flavor — fires
  while occupants remain, unlike entry-triggered `AmbientEmoteLine`; text-only, no NPC/
  encounter spawning). One model serves both roaming flavor and risk telegraphing — the only
  difference is whether `gate_stat_key` is set (a `StatKey` gate against
  `world.locations.services.effective_value`, single axis per row, mirrors `WeatherType`'s
  `min`/`max_temperature` shape). Plain nullable `area`/`room_profile` scope (not a
  `DiscriminatorMixin` pair — most rows are scope-free); selection
  (`world.narrative.ambient_texture.select_ambient_emit`) picks the most-specific non-empty
  scope pool (room > area > generic), filters season/phase flags (`WeatherEmit`'s exact
  shape) + cooldown + the state gate, then weighted-picks
  (`checks.outcome_utils.select_weighted`). Driver
  `roll_and_echo_ambient_texture` rides the `game_clock` scheduler exactly like
  `roll_and_echo_weather` (shared phase-transition guard,
  `game_clock.task_registry.phase_transitioned_since_last_run`); delivery audience is derived
  from **live sessions** (`evennia.SESSION_HANDLER`), never a grid-wide room scan. Delivered
  via `send_narrative_message` under `NarrativeCategory.ATMOSPHERE` (never `message_location`
  — this is a systemic emit, not actor-driven scene text). Content round-trip splits by scope
  like `AmbientEmoteLine`/`WeatherEmit`: room/area-scoped rows are meant to ride the
  grid-import bundle (not yet wired — admin-authored only today); scope-free gated-pool rows
  ride `content_export.py`'s natural-key round trip (`CONTENT_MODELS` entry
  `narrative.ambientemit`, filtered to `area`/`room_profile` both null via `EXPORT_FILTERS`).
  Risk telegraphing (a "seedy district can spawn pickpockets" read) is text-only here — actual
  encounter/NPC spawning off the gate is #2378's job, a later consumer of the same substrate.
- **Source:** `src/world/narrative/`

### Achievements
Cross-cutting meta-engagement layer: hidden milestones characters earn across every game system,
plus the shared access-change announcement surface that fires discovery ceremonies when a character
gains a discoverable content item for the first time.

- **Models:** `StatDefinition` (normalized stat key — dot-separated, e.g.
  `"relationships.total_established"`; `CONTENT_MODELS` since #2698), `StatTracker` (per-character integer counter),
  `Achievement` (staff-authored; `hidden` default True, `notification_level`, chained via
  `prerequisite` self-FK, `is_active`; natural key `slug`; `CONTENT_MODELS` since #2832),
  `AchievementStatRequirement` (stat threshold comparison per
  achievement; composite natural key `(achievement, stat, threshold, comparison)`; `CONTENT_MODELS` since #2832;
  renamed from `AchievementRequirement` by #2906's Task 3, disambiguating it from
  `progression.AchievementRequirement`),
  `Discovery` (OneToOne → `Achievement`; records first-ever earner timestamp plus a required
  `discovered_by_tenure` FK → `roster.RosterTenure` (`on_delete=PROTECT`) +
  `shared_with_tenures` M2M for simultaneous co-discoverers, anchoring the
  discovery to the (player-as-this-character) join object — a sheet with no player tenure is
  structurally incapable of claiming a first-ever slot, #3055),
  `CharacterAchievement` (earned record; required `earned_by_tenure` FK →
  `roster.RosterTenure` (`on_delete=PROTECT`, #3055) — stamped from the earning sheet's
  current tenure inside `grant_achievement`, giving every co-earner of a party grant their
  own individually durable (player, character) pairing, not just the primary `Discovery`
  slot's discoverer. No `discovery` FK exists — removed #3055 as a redundant parallel
  mechanism (credit died with the character, couldn't distinguish primary/shared);
  `is_discoverer()` derives discoverer status by comparing `earned_by_tenure` against the
  achievement's `Discovery.discovered_by_tenure`/`shared_with_tenures`),
  `RewardDefinition` (TITLE / BONUS / COSMETIC / PRESTIGE / DISTINCTION reward catalog;
  `distinction` nullable FK → `distinctions.Distinction`, mirrors `modifier_target`, #2037;
  natural key `key`; `CONTENT_MODELS` since #2832),
  `AchievementReward` (per-achievement reward with optional `reward_value` amount, or an
  explicit rank for DISTINCTION; composite natural key `(achievement, reward)`; `CONTENT_MODELS` since #2832),
  `PersonaTitle` (earned display-only title record on a `Persona`, not the character sheet,
  #3466; exactly one of `reward` (TITLE `RewardDefinition`) or `legend_entry`
  (`societies.LegendEntry`) is set — see `maybe_grant_deed_title`),
  `ConditionStatRule` (bridge: condition event type → stat increment; composite natural key
  `(stat, condition, event_type)`; `CONTENT_MODELS` since #2832),
  **`DiscoverableContent`** (abstract base — adds nullable `discovery_achievement` FK to any
  content model whose instances can be discovered for the first time; inherited by `Technique`,
  `CovenantRole`, and `CodexEntry`; null = not discoverable; see ADR-0061)
- **Enums:** `NotificationLevel` (PERSONAL / ROOM / GAMEWIDE), `ComparisonType` (GTE / EQ / LTE),
  `RewardType` (TITLE / BONUS / COSMETIC / PRESTIGE / DISTINCTION), `ConditionEventType` (GAINED),
  `AccessChangeSource` (ASSUMED_ALTERNATE_SELF / REVERTED_ALTERNATE_SELF /
  COVENANT_ROLE_ENGAGED / COVENANT_ROLE_DISENGAGED / CHARACTER_CREATION / PATH_ADVANCEMENT /
  GIFT_ACQUISITION / TECHNIQUE_GRANT / ACADEMY_TRAINING / CODEX_LEARNING)
- **Handlers:** `character_sheet.stats` (`StatHandler`) — `get(stat_def) -> int`,
  `increment(stat_def, n, *, check_achievements=True) -> int` (atomic F() expression; checks
  requirement thresholds after increment unless `check_achievements=False`, used by the batch
  seam below, #3075)
- **Key Services (`world/achievements/services.py`):** `grant_achievement(achievement,
  sheets) -> AchievementGrantResult` (`world/achievements/types.py` — frozen dataclass with
  `character_achievements: list[CharacterAchievement]` and `created_discovery: Discovery |
  None`, the latter non-None only when this call minted the achievement's Discovery row, the
  "first-ever" ceremony signal `execute_ceremony_beat` reads). Drops any sheet that fails
  `can_earn_achievements`, returning an empty result and creating no Discovery if none
  remain; for a first-ever grant, the Discovery's `discovered_by_tenure` is the *first*
  eligible sheet in the list — the triggering sheet for party grants; the remaining eligible
  sheets' tenures land in `Discovery.shared_with_tenures` as simultaneous shared credit;
  co-earners still get `CharacterAchievement` rows but no second Discovery, #3055; every
  earner's own `CharacterAchievement.earned_by_tenure` is stamped from that sheet's own
  current tenure, #3055),
  `can_earn_achievements(character_sheet) -> bool` (current, non-staff `RosterTenure`; #3024,
  ADR-0202), `apply_achievement_rewards(sheet, achievement)`,
  `get_stat(sheet, stat_def) -> int`, `increment_stat(sheet, stat_def, n) -> int`,
  `increment_stat_for_group(sheets, stat_def, n=1) -> None` (#3075, batch stat-check seam below)
- **Discoverers are named by face (#5403):** `grant_achievement` records the face each
  discoverer wore in `Discovery.discoverer_faces`, and `discoverer_names` reads those names
  (an older row with none falls back to the tenures' character names).
- **Display rule (#3063):** `DiscoverySerializer.shared` (`world/achievements/serializers.py`)
  is `True` iff `shared_with_tenures` is non-empty — the primary `discovered_by_tenure` FK is
  pure bookkeeping in the group case (it has to point somewhere) and must never be read as a
  display privilege; every co-discoverer displays symmetrically as "shared". **A group grant
  must be ONE `grant_achievement(achievement, sheets)` call, never a per-sheet loop** — looping
  `grant_achievement`/`execute_ceremony_beat` once per participant lets the first iteration's
  call claim the sole `Discovery` row before the others run, so co-participants earn the
  `CharacterAchievement` but never land in `shared_with_tenures`. `fire_combo_discovery`
  (`world/combat/combo_discovery.py`) is the reference implementation: it grants the whole combo
  participant group in one call rather than routing through the single-sheet
  `execute_ceremony_beat` helper (see that module's docstring).
- **Batch stat-check seam (#3075):** `increment_stat_for_group(sheets, stat, amount=1)`
  increments every sheet's tracker with the per-sheet achievement check deferred
  (`StatHandler.increment(..., check_achievements=False)`), then runs ONE group evaluation
  (`_check_achievements_for_group`, the same evaluator `_check_achievements` delegates into for
  the single-sheet case) — per candidate achievement, the crossing set is every sheet (caller
  order) that meets the requirements now and doesn't already hold it, and `grant_achievement` is
  called once per achievement with that set, so the first crossing sheet takes the primary
  Discovery slot and the rest share it. A sheet that doesn't cross this increment earns the
  achievement solo, non-shared, later. Wired callers: combat encounter completion
  (`world/combat/services/::_increment_completion_counters`, bucketed by outcome via
  `world/combat/achievement_counters.py::increment_combat_counter_for_group`) and relationship
  reciprocation (`world/relationships/services.py::create_first_impression`).
- **Access-change + discovery surface (`world/achievements/discovery.py` — ADR-0061):**
  - `announce_access_change(character_sheet, *, gained, lost, source)` — sends an ABILITY
    `NarrativeMessage` to the character listing what techniques/capabilities changed, then for
    each gained item with a non-null `discovery_achievement` FK fires `grant_achievement` and
    `announce_achievement`. Source-agnostic: callers never branch on covenant vs. form vs. CG.
    Gated by two eligibility checks before the per-item loop: (1) the same `can_earn_achievements`
    predicate `grant_achievement` enforces globally (#3024, ADR-0202), checked again here only to
    skip the ceremony (not the plain gained/lost message) early; (2) content reachable through a
    CG catalog table is excluded regardless of route (`_cg_catalog_exclusions`, #2899). Gate (2)
    remains local to this function by design; gate (1) is inherited by every `grant_achievement`
    caller, including paths outside this function such as `execute_ceremony_beat`; see
    `world/achievements/CLAUDE.md`.
  - `announce_achievement(earners, *, is_first, first_body, personal_body, category)` —
    gamewide to all active player sheets when `is_first` (first-ever Discovery); otherwise
    personal to the earner list.
- **Wired callers of `announce_access_change`:** `world/forms/services.py` (assume/revert
  alternate self), `world/covenants/services.py` (engage/disengage covenant role, via
  `_announce_capability_diff`), `world/character_creation/services.py` (CG starter-catalog
  Gift/Technique grant), `world/magic/services/technique_acquisition.py` (`learn_technique`),
  `world/magic/services/path_magic.py` (`grant_path_magic`), `world/codex/services.py`
  (`grant_codex_entry`, #2899)
- **API Endpoints:**
  - `GET /api/achievements/persona-titles/?persona=<id>` — a persona's earned titles, newest
    first; `persona` is required (400 if absent), #3466
- **Integrates with:** magic (`Technique` inherits `DiscoverableContent`; `discovery_achievement`
  FK), covenants (`CovenantRole` inherits `DiscoverableContent`), codex (`CodexEntry` inherits
  `DiscoverableContent`; `codex.entries_learned` stat, #2899), narrative
  (`send_narrative_message` with ABILITY category), roster (`active_player_character_sheets()`
  for gamewide first-ever recipient selection), mechanics (BONUS reward → `CharacterModifier`),
  societies (PRESTIGE reward → `award_deed_prestige`), distinctions (DISTINCTION reward →
  `grant_distinction(origin=ACHIEVEMENT_AUTO_GRANT)`, #2037), conditions (`ConditionStatRule`
  bridge), stories (reactivity hook `on_achievement_earned`)
- **Source:** `src/world/achievements/`
- **Glossary:** `src/world/achievements/AGENT_GLOSSARY.md`

### Tasking (covert orgs & spy networks)
The dual-fulfillment job primitive (#2820, all 5 phases): an org issues a discrete,
deadline-bearing `OrgTask` against an authored template; an NPC agent resolves it
offscreen as a double check (handler dispatch margin × agent tradecraft roll) with
outcome-tier payout routes, or a PC runs the template's linked mission into the
same routes. Spy networks, tax runs, crime jobs, and military actions are
consumers, not systems.

- **Models:** `TaskTemplate` (check + duration + `target_kind` + nullable
  `mission_template`/`consequence_pool`), `TaskOutcomeRoute` (per
  `traits.CheckOutcome` tier: money, clue-pool draw, report template; fail closed;
  nullable `collection_success_level` — set = this route lands the issuing org's
  `currency.collect_org_income` graded at that level via `success_level_override`,
  with the handler as collector; null = no collection, #696 item 2), `OrgTask`
  (status lifecycle, `DiscriminatorMixin` target, nullable `derived_difficulty`:
  the steward-set target every roll on the task uses via `task_difficulty`, #696
  gap 8), `TaskFulfillment`
  (`npc_asset` XOR `mission_instance`, stored dispatch check, report),
  `ListenerPost` (buzz meter on a LISTENER `NPCAssignment` + hidden counterplay
  state), `ListenerHarvest` (caught Secret XOR planted red herring)
- **Services:** `create_task` (derives `derived_difficulty` at issue: local order via
  the template's level moved by `locations.services.area_order_pressure` and then by the
  steward's own check, `BRIEFING_TENTHS_PER_SUCCESS` per success level, #5405; the roll is
  never stored), `assign_agent`
  (own or issuing-org agents),
  `resolve_task` (risk via consequence pool with `ResolutionContext.npc_asset`
  scoping per ADR-0092), `resolve_due_tasks` (hourly cron), `accept_task` +
  `resolve_task_for_mission` (PC path, `_finish_terminal` seam),
  `listener_services` (post/sweep/collect — weekly cron `tasking.listener_sweep`;
  mechanical residue only, ADR-0175), `counterplay_services`
  (suppress/flip/plant/detect/clear; `espionage` consent category)
- **Covert layer (societies/assets):** `Organization.is_covert` (#4570: on the organization, not its type),
  `Organization.parent_org`, `OrganizationMembership.covert_secret`
  (`sync_covert_membership_secret` — level tracks rank tier),
  `NPCAsset.promoter_org` XOR `promoter_persona` (`transfer_asset_to_org`),
  `SPYMASTER_OFFICE` + `can_oversee_org`/`overseen_org_ids` (parent READ access)
- **API:** `/api/tasking/` — staff `templates/`+`routes/`; member `tasks/`
  (create/assign/accept), `roster/`, `posts/` (+collect), `counterplay/`;
  React `OperationsSection` (Roster/Postings/Operations) on `OrgPage`
- **Spy Job Kit (#2833):** ten route payouts (`spy_payouts.py`) —
  movements report, unmask (PERSONA_LINK), gossip heat ±, building
  condition ±, suborn-NPC, the incriminating-residue rule (handler
  secret + hub trail), plus cross-system payouts: domain report, domain
  unrest ± (foment/soothe), organization report (treasury banded),
  military strength assay; issue-time espionage consent gate covers PCs
  AND PC-led orgs/domains; sample templates in `world/seeds/spy_tasks.py`
- **Domain collection worked example (#696 item 3):** "Collect the Levies" —
  a DOMAIN-target `TaskTemplate` (`category=DOMAIN`, `check_type=Tax
  Collection`) linked to a single-node CHECK `MissionTemplate` of the same
  name, so a member can `accept_task` it as a mission; each terminal
  `CheckOutcome` tier's route grades `collection_success_level` straight off
  `currency.COLLECTION_BAND_PCTS`' own floors (2/1/0/-1; Critical Failure
  below -1 = catastrophe) — one payout surface, no mission-side MONEY reward.
  PLACEHOLDER prose/tuning throughout; seeded by
  `world.seeds.domain_tasks.seed_domain_collection_task` (the `domain_tasks`
  cluster, after `governance` + `missions`/`checks`).
- **Actions + telnet:** 11 REGISTRY actions (`actions/definitions/tasking.py`)
  are the ADR-0001 seam — viewsets dispatch through them; telnet `network`
  family (`commands/network.py`: board/issue/assign/accept/post/collect/
  sweep/clear/suppress/flip/plant)
- **Boundary:** standing "stay until recalled" postings are `NPCAssignment`
  rows, never tasks — every task ends; prose is never a surveillance input
- **Source:** `src/world/tasking/` · **Doc:** `docs/systems/tasking.md` ·
  **ADRs:** 0174, 0175
- **Glossary:** `src/world/tasking/AGENT_GLOSSARY.md`

### NPC Lifecycle (tier ladder)
One identity climbs a ladder of tiers on the sheet-spine (ADR-0176: the sheet is
the person; personas are faces — identically for PCs and NPCs). #2827, all 5
phases.

- **Models:** `StaffingProfile`/`StaffingProfileLine` (BuildingKind → baseline
  crew, applied at building activation + weekly `staffing.weekly_refill` cron),
  `Functionary.persona` (the materialization link), `NameCulture`/
  `NameCultureEntry` (area-resolved name pools; `Family.name` surnames),
  `PersonalityTrait`/`NpcPreference` (likes/dislikes with check-easing teeth),
  `tasking.NpcTaskAptitude` (job-family bands)
- **Services:** `staffing.py` (ensure/refill), `instantiation.py`
  (`materialize_functionary` — sheet+persona minted at first engagement via the
  `npc_start` hook; NPC-roster shelf entry), `personality.py`
  (`preference_modifier` → cultivation + counterplay rolls),
  `assets.extract_asset` (dual-mode recruitment: in-place default, extraction
  as a choice), `lifecycle.py` (`promote_to_standing`/`demote_to_instantiated`/
  `standing_candidates`/`graduate_to_roster`)
- **API:** staff CRUD `staffing-profiles|staffing-lines`, staff ops
  `/api/npc-services/lifecycle/…`, player `/api/assets/{id}/extract/`
- **Source:** `src/world/npc_services/` · **Doc:** `docs/systems/npc-lifecycle.md`

### NPC Services
What a character can get from an NPC: offers, eligibility, standing, summons, staffing and
reactions. Code in `src/world/npc_services/`.

- Main entry points: `start_interaction`, `available_offers`, `resolve_offer` and
  `end_interaction`.
- See [npc-services.md](npc-services.md).

### NPC Guard Assignment (#2178)
Owner-gated NPC guard postings with post-arrival detection. A room owner
assigns a Functionary or NPCAsset as a GUARD; when an unauthorized character
enters, the intruder rolls Stealth vs. a difficulty constant.

- **Model:** `NPCAssignment` (`world.npc_services.models`) — join model with
  `DiscriminatorMixin` (Functionary XOR NPCAsset), `room` FK, `assignment_role`
  (GUARD/DOORMAN/SERVANT), `assigned_by` persona FK, `is_active`/`ended_at`.
  One active GUARD per room (partial unique constraint).
- **Detection service:** `check_guard_detection(character, room)`
  (`world.npc_services.guard_services`) — fires from
  `Character.at_post_move` as a `run_safely` block. Resolves the room's active
  GUARD; an unauthorized arrival branches on the sneak stance (#3288): a loud
  (non-sneaking) entrant is noticed automatically — no roll — while a sneaking
  entrant contests `resolve_security_check(SNEAK)` at
  Normal for the scene's level (#5405); a guard win strips the stance.
  On detection: room echo + owner `.msg()` if online and co-located.
- **Actions:** `assign_guard` / `unassign_guard` / `list_guard_assignments`
  (REGISTRY, `IsRoomOwnerPrerequisite`-gated, `target_type=SELF`).
- **Telnet:** `guard` command (`guard assign <npc>` / `guard unassign` / `guard`).
- **Deferred:** persistent security log.
- **Source:** `src/world/npc_services/guard_services.py`

### Mundane Stealth — sneak/unsneak stance (#3288, ADR-0228, ADR-5534)
Hidden identity, disclosed presence: a sneaking character drops off IC
surfaces via the #1225 `Concealed` condition (sneak-sourced instances only —
magical concealment is untouched), while every room they occupy discloses an
identity-free unseen presence. Disclosure is one-way: arrivals always announce
(anonymous echo + `room_state` flag), departures are silent (normal "X leaves"
broadcast suppressed while concealed by anything, and the logout line too, #4336, #5534).
Every arrival announces whatever moved the character (#5534): a quiet move and staff
`tel/quiet` still re-roll and announce, a hidden login and a dreamwalk announce the
same nameless line. One concealment roll per room per visit
(`.ndb` anti-spam token); arriving re-rolls automatically — failure strips the
stance and the arrival is a normal visible one. The room is not told of the attempt; the
character alone reads `SEEN_ON_ARRIVAL_LINE`, as one still hidden reads `SLIP_IN_LINE`.

- **Services:** `world.stealth.services` — `is_sneaking` / `start_sneaking` /
  `stop_sneaking` (instance-scoped by `source_description="sneaking"`),
  `roll_sneak` (SNEAK oracle at Normal for the scene's level, #5405),
  `reroll_on_arrival`, per-room token helpers (a concealment change pushes room
  state from `world.conditions.services._refresh_room_if_concealing`, #5534),
  `announce_unseen_arrival` (the one nameless arrival line, through the
  broadcast-exclusion seam). Player lines live in `world.stealth.constants`.
- **Presence marker (#5534):** `world.conditions.services.has_unseen_presence(room, viewer)`
  (someone here is hidden from this viewer, by `concealed_from`) is the one source: the web room panel, the scene badge (`has_unseen_observer`), the scene page
  (`SceneDetailSerializer.has_unseen_presence`) and the telnet room text ("Someone here is
  hidden.", `RoomState.get_display_characters`) all read it.
- **Allies (#5534):** `RevealToAction` (`reveal_to`; telnet `sneak/reveal <name>`, web
  persona menu "Let them see you", shown only while the viewer is hidden) writes the chosen
  person into `detected_by` through `reveal_concealment_to`. The list ends with the
  concealment (a failed re-roll, an unsneak).
- **Oracle:** `resolve_security_check` (`world.checks.security_services`) now
  delegates to `perform_check_with_modifiers` — conditions/equipment reach
  security rolls; first live caller of the #2180 SNEAK kind.
- **Actions:** `sneak` / `unsneak` (REGISTRY, `target_type=SELF`,
  `actions/definitions/stealth.py`). **Telnet:** `sneak` / `unsneak`
  (`commands/stealth.py`, `CmdHide`-style verb branch).
- **Movement hooks:** `Character.move_to` turns `quiet=True` into the `quiet_move` kwarg
  so the announce hooks always run; `announce_move_from` (silent while concealed or
  quiet) / `announce_move_to` (re-roll resolves BEFORE the announce; still concealed →
  anonymous echo, never silence; quiet drops only the origin). A caller with its own
  named arrival line passes `arrival_announced` (portal travel).
- **Disclosure:** `room_state` payload's `has_unseen_presence` — per recipient
  (an occupant concealed from that viewer; scene-independent). The scene badge
  `has_unseen_observer` reads the same check for the scene's room (#5534 removed the
  stored `SceneUnseenObserver` rows). A concealed character with no session is left
  out of `objects` too. Frontend:
  unseen-presence row in the room panel (`UnseenPresenceRow.tsx`) with the
  identity-free report dialog.
- **Report path:** `POST /api/player-submissions/player-reports/hidden-presence/`
  — `report_hidden_presence` (`world.player_submissions.services`) resolves the
  room's concealed occupants into staff-visible `PlayerReport`s; the reporter
  never learns identity.
- **Counter-play:** the existing `search` verb (`SearchAction`, AP+fatigue)
  already pierces concealed characters per-observer — no new discovery verb.
- **Source:** `src/world/stealth/services.py`

### Servant/Doorman Assignment, Pampering Ambience, Expulsion (#2989)
Household daily-life behaviors riding the #2178 `NPCAssignment` substrate:
SERVANT/DOORMAN assignment mirrors GUARD's action triplet; servants pamper
(meal/bath prep, servant-fetch's delay+echo idiom) and a doorman announces
every arrival (deterministic, no check). A separate, unresistable OOC
expulsion valve (`ExpulsionBar`) covers "get rid of a disruptive character" —
access-challenge doorman behavior stays deferred pending a real
invitation/guest-list primitive (see the #2989 spec's Decision 4).

- **Actions:** `assign_servant` / `unassign_servant` / `list_servant_assignments`
  and `assign_doorman` / `unassign_doorman` / `list_doorman_assignments`
  (REGISTRY, `IsRoomOwnerPrerequisite`-gated, `target_type=SELF`,
  `actions/definitions/npc_assignments.py`). `assign_guard`/`unassign_guard`/
  `list_guard_assignments` (#2178) were refactored onto the same
  `_assign_npc_role`/`_unassign_npc_role`/`_list_npc_role` helpers when
  SERVANT/DOORMAN shipped — one implementation of "assign/unassign/list an
  NPC role" parameterized by role, not three near-duplicate GUARD-only
  bodies plus three more for SERVANT/DOORMAN; guard behavior/messages are
  unchanged (existing guard tests are the regression oracle).
  `servant_prepare_meal` / `servant_prepare_bath` (REGISTRY, gated
  like servant fetch — owner/tenant standing + an active SERVANT in reach,
  not owner-only) and `expel_character` / `lift_expulsion_bar` (REGISTRY,
  `IsRoomOwnerPrerequisite`-gated) live in `actions/definitions/npc_ambience.py`.
- **Telnet:** `servant` (`servant assign <npc>` / `unassign` / `meal` / `bath`),
  `doorman` (`doorman assign <npc>` / `unassign`), `expel <character>` /
  `expel/lift <character>` (`commands/servant.py`, `commands/doorman.py`,
  `commands/expulsion.py`).
- **Doorman announcement:** `announce_arrival(character, room)`
  (`world.npc_services.doorman_services`) — fires from `Character.at_post_move`
  alongside `check_guard_detection`; deterministic room echo naming the
  arriver via the doorman's `get_active_target_name()`, excludes the arriving
  character. No check, no owner/tenant gate — announces everyone.
- **Servant pampering ambience:** `prepare_meal(actor)` / `prepare_bath(actor)`
  (`world.npc_services.servant_ambience`) — same delay+departure/arrival-echo
  shape as `servant_fetch.servant_fetch_item`. Meal is pure ambience (no
  mechanical payoff — "appetites"/"catering" don't verify as a hookable
  ordinary-meal system, see the #2989 spec's anti-reinvention ledger). Bath
  additionally recovers a flat amount of PHYSICAL fatigue via
  `world.fatigue.services.recover_fatigue` (the #2852 partial-recovery seam
  food/drink already ride) — a genuine one-line hook, so it's wired rather
  than staying prop-only.
- **Household word-spread — deferred, not one line:** `world.tidings.services
  .house_feed_for` is a read-only aggregator over other domains' own models
  (Stature shifts, proclamations, open crises) with no generic
  push-a-custom-message write path, so servant-carried household word-spread
  (ratified amendment 1) does not verify as a one-call hook and ships
  deferred, pending the future Arx-1-style messenger system.
- **Expulsion (unresistable OOC soft gate):** `world.npc_services
  .expulsion_services.expel_character(actor, target, imposed_by)` — moves the
  target through the room's first exit (deterministic, ordered by `db_key`)
  and writes/reactivates an `ExpulsionBar`. No check, no roll, no
  prerequisite bypass on the target, regardless of character power — a
  consent/disruption valve, not a combat surface. `lift_expulsion_bar(actor,
  room, name)` clears an active bar by the name of the face it was made against
  (`scenes.known_faces.matches_face_name`), worn now or not, and the reply names
  that face (#5403). The real name reaches it only for a viewer who may know who
  is behind that face. A bar with no stored face is matched by the face worn now.
- **Model:** `ExpulsionBar` (`world.npc_services.models`) — `room` FK
  (RoomProfile), `barred_sheet` FK (CharacterSheet), `barred_persona` FK
  (Persona, nullable, SET_NULL: the face shown out), `imposed_by` persona FK,
  `imposed_at`/`lifted_at` (null while active). Partial-unique per
  `(room, barred_sheet)` while `lifted_at IS NULL`, mirroring
  `NPCAssignment`'s active-row pattern.
- **Entry enforcement:** pre-traversal at every commit-a-move seam (not
  post-arrival like guard detection/ward reaction, since a barred character
  must never even land in the room) — all three read
  `expulsion_services.active_bar_for(destination, caller_sheet)` before the
  move. `flows.service_functions.movement.check_exit_traversal` raises
  `CommandError` (covers ordinary exit traversal and `TravelAction`'s
  walking hop-pacing, both call it). `world.magic.services.portal_travel
  .perform_portal_travel` raises the same `CommandError` before any anima
  debit or broadcast (covers `TravelAction`'s portal fast-path, the DEFAULT
  route when a portal exists — `_try_portal_travel` catches it and returns a
  failure `ActionResult`). `actions.definitions.movement.HomeAction` checks
  inline and returns a failure `ActionResult` (covers the `home` command, a
  narrower vector: only reachable when a barred character's declared home is
  the room they were shown out of).
- **Source:** `src/world/npc_services/doorman_services.py`,
  `src/world/npc_services/servant_ambience.py`,
  `src/world/npc_services/expulsion_services.py`

### Missions & Living Grid
Branching quest chains, and the node graph that also serves as a story beat's body: the player
picks, a pick or a check routes, and the consequences change the world. Code in
`src/world/missions/`.

- Main entry points: `resolve_option` and `resolve_group_node` (resolution), `start_scenario_for_scene` (story beats), `report_mission` (payout) and `CmdMission` (telnet).
- See [missions.md](missions.md), and the [roadmap](../roadmap/missions.md).

### Currency & Org Economy (#923–#932, #930 active collection)
Purses, treasuries, organization income, debts, physical coin, favor tokens and the org vault.
Money moves through `transfer` in `src/world/currency/`. See [currency.md](currency.md).

### Predicates (shared rule engine)
AND/OR/NOT rule trees over the acting character's own state, used by missions, NPC offers,
clues and standoffs to gate what a character qualifies for. Code in `src/world/predicates/`.

- Main entry points: `evaluate`, `CharacterPredicateContext` and `LEAF_RESOLVERS`.
- See [predicates.md](predicates.md).

### Projects (delayed multi-tick endeavors)
Project framework: kind-discriminated long-running endeavors with contributions and
outcome rolls. Kinds: BUILDING_CONSTRUCTION, ROOM_FEATURE_PROGRESSION, RESEARCH,
RANSOM (#1500), and PROPAGANDA (#1621 — the money→prestige sink; the only kind whose
completion fires a renown award; details/handler owned by `world.societies`, mirroring
captivity's RANSOM ownership).

- **Models:** `Project` (kind discriminator + status + completion_mode), `Contribution`
  (per-actor per-project contribution log; privacy-aware; `contribution_method` FK on
  CHECK rows), `ContributionMethod` (#1574 — admin-authorable, per-`ProjectKind`
  check-based method: `check_type` + `ap_cost` + `progress_on_success`), per-kind details
  models (`BuildingConstructionDetails`, `RoomFeatureProgressionDetails`)
- **Constants:** `ProjectKind`, `ProjectStatus`, `CompletionMode`, `ContributionKind`
  (AP/MONEY/ITEM/CHECK/**MISSION** — #2045 adds MISSION for mission→project payouts),
  `ContributionPrivacy`
- **`open_project` opens every project (#5350, #5685):** a system that starts a project calls
  `open_project(kind=, owner_persona=, lasts=, threshold_target=, description=)` and then creates the kind's details row. Never call `Project.objects.create`
  for one: `Project.status` defaults to PLANNING, while `add_contribution` and
  `scan_active_projects` handle ACTIVE only, so such a project can be neither funded nor
  finished. `open_project` sets the status, `started_at` and `time_limit` (now plus `lasts`)
  and accepts none of them. The kind decides the completion mode: a new kind that is graded at
  its time limit goes into `TIERED_PERIOD_KINDS` (`world/projects/constants.py`). `threshold_target` must be given; `None` is for a TIERED_PERIOD
  project with no target, and is refused for a SINGLE_THRESHOLD one. The one exception is `staff_install_feature`
  (`world/room_features/services.py`), which records a staff install as a COMPLETED project.
- **Contribution surface (#1574):** `donate_to_project` (money → progress at 1/100c),
  `contribute_check_to_project` (spends a method's AP, rolls its check, advances on
  success), `set_contribution_story`. Telnet `CmdProject` (`+project`, `project/donate`,
  `project/check`, `project/story`); web via `DonateToProjectAction` /
  `CheckContributeAction` / `StoryContributeAction`.
- **Instant-completion kinds (#1500):** `register_instant_completion_kind` marks a kind
  (RANSOM, PROPAGANDA) that resolves the moment its threshold is funded —
  `maybe_complete_immediately` fires the kind handler post-contribution instead of
  waiting for the cron resolver. Every other SINGLE_THRESHOLD kind is finalized by
  `scan_active_projects` in the tick that completes it (#4325): target met resolves
  with the canonical "Success" `CheckOutcome`, time limit lapsed with the target unmet
  with "Failure", through `resolve_project`; projects already stranded in RESOLVING are
  recovered on the next tick. `register_kind_handler(..., success_only=True)` marks a
  handler that ignores the tier (buildings, ships, room features, ransom, item
  refinement, org capability), so it never runs for a failure.
- **Expiry-only kinds (#4333):** `register_expiry_only_kind` marks a SINGLE_THRESHOLD kind
  (PLEDGE) that is completion-ready only when its time limit passes, never when its
  threshold is met: its own closing act (a pledge's closing rite) resolves it, by setting
  RESOLVING and calling `resolve_project` itself. `is_expiry_only_kind`; the registry is in
  `snapshot_registries` / `restore_registries`.
- **Propaganda campaigns (#1621):** `PropagandaCampaignTier` + `PropagandaDetails`
  (both inherit `RenownAwardConfig`; live in `world/societies/models.py`),
  `launch_propaganda_campaign` / `resolve_propaganda_project`
  (`world/societies/propaganda.py`; registered at societies app-ready). The handler
  fires `fire_renown_award` for `owner_persona` exactly once (`renown_fired` guard),
  only if the threshold was reached — under-funded deadline resolutions award nothing
  and refund nothing. `LaunchPropagandaCampaignAction`
  (key `"launch_propaganda_campaign"`); telnet `project/launch <tier>=<name>` (bare
  form lists active scales). Seeds: `propaganda` cluster (3 PLACEHOLDER tiers).
- **Stat definitions:** Project achievement stats are created lazily on first
  contribution (same pattern as combat achievement counters)
- **PROJECT_CONTRIBUTION resonance payout (#2038):** `ProjectKindResonanceAward`
  (per-`ProjectKind` opt-in: `kind` unique, `resonance_award_amount`; missing
  row/amount 0 = no payout) + `_maybe_grant_project_contribution_resonance`,
  called at the end of `add_contribution` for every `ContributionKind`. Grants
  `Project.resonance` via `grant_resonance(..., source=GainSource.PROJECT_CONTRIBUTION)`
  (see "Resonance Gain Surfaces" in [magic.md](magic.md)); exception-guarded (a
  payout failure never rolls back the contribution) and uncapped (repeat
  contributions each grant again). Seeded via `ensure_project_kind_resonance_awards`
  (`world/projects/seeds.py`, `project_resonance` cluster) — only
  `ORGANIZATION_CAPABILITY` opts in today, at +5.
- **Cross-app dependencies:** `world.scenes.Persona`, `societies.Organization`
- **Source:** `src/world/projects/`

### Captivity (held characters + crowdfundable ransom)
A character can be held captive (#931): captured into an instanced cell by an NPC
captor org, freed by escape, rescue, ransom, or release. #1500 reframes ransom as a
**crowdfundable RANSOM Project** standing in the cell.

- **Models:** `Captivity` (captive + cell + captor_organization + status; `ransom_project`
  FK → the crowdfundable RANSOM Project #1500 — the single ransom route since the
  org-treasury Contract path was retired), `CaptivityConfig` (singleton authored
  cell/clue/mission defaults)
- **Constants:** `CaptivityStatus` (HELD / ESCAPED / RESCUED / RANSOMED / RELEASED)
- **Ransom-as-project (#1500):** `demand_ransom_project` (GM surface creates the RANSOM
  project in the cell), `resolve_ransom_project` (kind handler — frees the captive on full
  funding via `resolve_captivity(RANSOMED)`; idempotent). Anyone pays via the generic
  `project/donate`; the cell-room appearance shows a red OOC captive-status banner. GM
  demand surfaces: telnet `CmdDemandRansom` (staff) + web `DemandRansomView`
  (`POST /api/gm/demand-ransom/`, `IsGMOrStaff`), both converging on `demand_ransom_project`.
- **Other services (`world.captivity.services`):** `capture_character` / `capture_party`,
  `resolve_captivity`, `rescue_captive`, `escape_captivity`
- **Integrates with:** projects (RANSOM kind + instant-completion), missions
  (escape/rescue loops), clues (rescue-clue planting), instances (the cell),
  the `LookAction` examine-extras seam (captive banner — ADR-0213)
- **Source:** `src/world/captivity/`

### Buildings (Permits + Construction + Materials)
Getting a building, laying out and furnishing its rooms, and keeping it in condition. Code in
`src/world/buildings/`.

- Main entry points: `hand_over_building` (a building built, granted or bought) and the
  `room` telnet command.
- See [buildings.md](buildings.md).

### Ships (#1832)
Persistent upgrades + repair + ship-as-sanctum + covenant-scale combat bridge, the
follow-up to #1714's battle-time-only `BattleVehicle`. A ship is a per-kind
extension of `buildings.Building` (composition, mirroring `Covenant`↔`Organization`);
the hull stat IS `Building.fortification_level`, reused not duplicated. Full detail:
[ships.md](ships.md).

- **Models:** `ShipType` (open catalog: base hull/handling/armament/crew/cargo),
  `ShipDetails` (OneToOne PK → `Building`; `ship_type`, `handling_level`,
  `armament_level`, `crew_capacity`, `cargo_capacity`, `needs_repair`;
  `effective_handling()`/`effective_armament()`/`effective_hull()`),
  `ShipDeployment` (links a `ShipDetails` to its in-battle `BattleVehicle` for one
  `Battle` — FK direction ships→battles per ADR-0010), `ShipConstructionDetails` /
  `ShipUpgradeDetails` / `ShipRepairDetails` (per-Project payload rows, `applied_at`
  idempotency marker, mirror `FortificationUpgradeDetails`'s shape).
- **Key functions** (`world.ships.services`): `start_ship_construction` /
  `complete_ship_construction` (spawns Area+Building+deck room+`ShipDetails`),
  `start_ship_upgrade` / `complete_ship_upgrade` (`SHIP_UPGRADE` Project,
  monotonic max-set), `start_ship_hull_upgrade` (thin wrapper over
  `buildings.fortification_services.start_fortification_upgrade` — no separate
  hull Project kind), `start_ship_repair` / `complete_ship_repair` (clears
  `needs_repair`). All four completion handlers registered via
  `world.projects.services.register_kind_handler` at `world.ships.apps.ready()`.
- **Ship-as-sanctum** (`world.ships.sanctum_bonus`): `ship_sanctum_bonus(ship) ->
  ShipStatBonus` / `ship_sanctum_capability_grants(ship) -> list[ShipCapabilityGrant]`
  read the ship's installed `SanctumDetails`' woven SANCTUM threads (at most one sanctum
  room per ship for MVP) — snapshotted at materialize time, not read live. Both halves
  are **authored content**: tier-0 `TargetKind.SANCTUM` `ThreadPullEffect` rows, the
  stat bonus via `VITAL_BONUS` + a `SHIP_HULL`/`SHIP_HANDLING`/`SHIP_ARMAMENT`
  `vital_target`, the capability via `CAPABILITY_GRANT` curved by
  `apply_capability_curve`. Unauthored resonance = inert, never an error (ADR-0188,
  #2736). Zero rows authored in the lore repo today.
- **Combat bridge** (`world.ships.battle_bridge`):
  `materialize_ship_as_battle_vehicle(ship, battle, side, place_name=None) ->
  BattleVehicle` — one-way snapshot of persistent stats (+ sanctum bonus) into a
  `create_battle_vehicle`-built `BattleVehicle` (hull integrity, `speed`
  capability, `strength`, the sanctum's authored capability rows); links a
  `ShipDeployment`. Mints no `CapabilityType` — it writes only what the catalog
  resolved (ADR-0188). From there REPOSITION/BREACH/sinking/ejection run through
  unmodified `world.battles` machinery — see [battles.md](battles.md#battlevehicle).
- **Repair writeback** (`world.ships.battle_wiring`): `apply_ship_battle_outcome`
  registered as a **battle-conclusion hook**
  (`world.battles.conclusion_hooks.register_battle_conclusion_hook`, new pattern
  for `battles`) — on `conclude_battle`, flags any deployed ship whose hull ended
  `breached` as `needs_repair`, gating further investment until a `SHIP_REPAIR`
  Project clears it. `battles` imports nothing from `ships` (ADR-0010).
- **Telnet:** `CmdShip` (`ship`, `src/commands/ships.py`) — `ship [status]`,
  `ship commission ship=<name> [covenant=<name>] name=<ship name>`,
  `ship upgrade stat=<handling | armament | hull> level=<n>`, `ship repair`; the three
  commission values each run to the next `key=`, and a ship reads as its area name
  (`Sloop 'Wavecutter'`; #3657 tranche 17).
- **Actions** (`actions/definitions/ships.py`, REGISTRY, `category="ships"`):
  `CommissionShipAction` (`commission_ship`), `UpgradeShipAction` (`upgrade_ship`)
  / `RepairShipAction` (`repair_ship`, both gated `IsShipOwnerPrerequisite`),
  `ShipStatusAction` (`ship_status`, read-only).
- **REST API:** `GET /api/ship-types/` (catalog), `GET /api/ships/`
  (`ShipViewSet` — read-only, scoped to the requester's owned ships, direct or
  covenant-held).
- **Cross-app dependencies:** `world.buildings`, `world.areas`, `world.projects`,
  `world.battles` (ships depends on battles' reusable primitives, never the
  reverse — ADR-0010), `world.magic` (read-only sanctum/thread reads),
  `world.locations`, `world.scenes`, `world.covenants`.
- **Source:** `src/world/ships/`

### Companions (#672)
Generic bound-creature substrate plus one concrete consumer: a Beastlord-style
Gift letting a PC bind a wild beast archetype as a persistent, room-present
companion. Full detail: [companions.md](companions.md).

- **Models:** `CompanionArchetype` (staff-authored catalog: `domain`, `name`,
  `bind_difficulty_level`, `capacity_cost` — binding is archetype-selection, no
  discrete in-room "wild creature" object), `Companion` (the bound instance:
  `owner` → `CharacterSheet`, `archetype`, `granting_gift` → `magic.Gift`,
  `name`, `objectdb` → live `CompanionObject`, `bonded_at`/`released_at`;
  never hard-deleted).
- **Companion Capacity** (`world.companions.services`): `companion_capacity` /
  `used_companion_capacity` compute a PC's capacity from the granting Gift's
  `Thread.level` via the existing `ThreadPullEffect` mechanism
  (`TargetKind.GIFT`, `EffectKind.FLAT_BONUS`, tier 0) — no new magic enum
  values (ADR-0088).
  `bind_companion` / `release_companion` create/tear down the `Companion` row
  + its live `CompanionObject` (release soft-deletes: `released_at` set,
  `objectdb` cleared, never a hard delete).
- **Typeclass:** `typeclasses.companions.CompanionObject` extends `Character`
  (ADR-0088), not `Object` — a valid future combat participant without a
  typeclass migration. `Character.companions`
  (`world.companions.handlers.CharacterCompanionHandler`) exposes a PC's
  active companions; `Character.at_post_move` moves them along with their
  owner between rooms.
- **Actions** (`actions/definitions/companions.py`, REGISTRY,
  `category="companions"`): `BindCompanionAction` (`bind_companion`) — gated
  by `HasCompanionCapacityPrerequisite`, executes via `perform_check` against
  `CompanionArchetype.bind_difficulty_level`. `CompanionEmoteAction`
  (`companion_emote`, #3294) — pose *as* a bonded, present companion, gated
  by `CompanionPresentPrerequisite` (owned + active + co-located).
- **Companion emote (#3294):** `world.scenes.models.Interaction
  .attributed_companion` — nullable FK → `Companion`, purely cosmetic feed
  attribution (`Interaction.persona` stays the owner for block/mute/consent).
  Telnet `companion emote <name|id> <text>`; web `POST
  /api/companions/companions/{id}/emote/` + a composer toggle gated on
  `CompanionSerializer.is_present`. Full detail: [companions.md](companions.md#companion-emote-3294),
  [scenes.md](scenes.md#companion-pose-attribution-3294).
- **REST API:** `world.companions.views.{CompanionViewSet,
  CompanionArchetypeViewSet}` — read endpoints are read-only; write endpoints
  (`bind`/`release`/`fight`/`deploy`/`order`/`emote`) converge on
  `action.run()` as the request's acting persona, mounted at `/api/companions/`.
- **Defeat resolution (#3652, #1873 Decision 4):** `resolve_companion_defeat`
  is now called at both completion seams - `_resolve_companion_defeats`
  (`world.combat.services`, inside `complete_encounter`) and
  `apply_companion_battle_outcome` (`world.companions.battle_wiring`, on the
  battle-conclusion hook registry). At EXTREME/LETHAL risk it draws from the
  authored `companion_defeat` `ConsequencePool` (seeded by
  `world.seeds.clusters._seed_companions` for a fresh database, staff-tunable
  in admin) between three outcomes: no effect, the **Savaged** condition
  (blocks `companion fight`/`companion deploy` via
  `CompanionFitToFightPrerequisite` for 72 IC hours, then self-expires), or
  `release_companion`. A death is narrated publicly
  (`narrate_companion_loss`) and named in the owner's private aftermath
  digest. `resolve_bonded_companion(opponent)` is the shared "is this ALLY
  opponent someone's living companion" resolver, also used by the #3575
  surge. `companion_opponent(companion, encounter)` asks the same from the
  companion's side: its own active place in that fight, if any (#5853). Full detail: [companions.md](companions.md#bond-with-the-owner-3575-adr-0272).
- **Cross-app dependencies:** `world.character_sheets`, `world.magic`
  (Gift/Thread/ThreadPullEffect), `world.checks` (`perform_check`).
- **Source:** `src/world/companions/`

### Assets (#1872)

Promotes a class-1 `Functionary` into a permanently-owned, named NPC
(informant/contact/personal-favor/guard/fan/minor-ally) once rapport crosses a
threshold and a capability trait gate is met. Modeled as a plain
`NPCServiceOffer` on the existing offer/effect-dispatch framework — see
ADR-0091.

- **Models:** `NPCAsset` (`promoter_persona`, `asset_persona` — both FK
  `scenes.Persona`; `role_context`; `source_functionary` FK `Functionary`
  (nullable — NULL for CG-granted assets); `acquisition_source` enum
  (`PROMOTION` runtime, `DISTINCTION_GRANT` CG, `COERCION` blackmail — #1680, both source FKs
  null); `source_distinction_grant` FK
  `DistinctionAssetGrant` (nullable — idempotency key for CG grants);
  `status`; `weekly_income` (coppers per cycle, 0 = none — #2294);
  `uncollected_pool` (accrued income awaiting active collection — #2294);
  `created_at`). No `standing` field — ongoing affection reads
  through the existing `NPCStanding` row for the same persona pair.
- **`DistinctionAssetGrant`** sidecar (`world.assets.models`): staff-authored
  mapping of a `Distinction` → `NPCRole` + `role_context` + `starting_affection`
  + `asset_display_name`. Reconciled at CG finalization via
  `reconcile_distinction_asset_grants` (#1906), mirroring the
  `DistinctionResonanceGrant` pattern. Lives in `world.assets` per ADR-0010.
- **`OfferKind`** additions: `INFORMANT`, `CONTACT`, `PERSONAL_FAVOR`
  (#1872); `GUARD`, `FAN`, `MINOR_ALLY` (#1907)
  (`world.npc_services.constants`).
- **Effect handlers** (`world.assets.effects`): resolve the Functionary from
  the PC's current location + the offer's role, roll `offer.check_type`
  directly (final offers don't auto-roll), and on success spawn a
  Character+CharacterSheet+PRIMARY Persona via
  `create_character_with_sheet`, place it in the Functionary's room, create
  the `NPCAsset` row, and deactivate the source Functionary. Registered via
  `world.assets.apps.ready()`.
- **Seed content** (`world.assets.content`): reuses the existing
  Stealth/Leadership/Persuasion/Scholarship check content
  (`world.seeds.stealth_checks`/`governance_checks`/`social_checks`) rather
  than inventing new Trait rows — framework-proving only. The #1907 variants
  gate on Persuasion (GUARD, FAN) and Scholarship (MINOR_ALLY), rolling
  Intimidation/Gossip/Domain Investment checks respectively.
- **Intel tasking** (#1905, #2293): `ASSET_TASK_INTEL` `OfferKind` +
  `run_asset_intel_task` effect handler. The PC directs an owned asset to
  gather intel — a `perform_check` gates success (failure = "nothing useful
  to report"), and on success a `Clue` is drawn from a weighted `CluePool`
  (#2293: replaced the single fixed `clue` FK with a `clue_pool` FK on
  `AssetTaskIntelDetails`). The draw excludes clues the promoter's
  `RosterEntry` already holds (via `CharacterClue`), and when the pool is
  exhausted (all clues held) the offer becomes ineligible — hidden from
  `available_offers` via `_intel_pool_has_unheld_clues` in
  `world.npc_services.services`. Per-(offer, persona) `OfferCooldown` still
  gates recurrence. The asset itself can be lost (`AssetStatus.COMPROMISED`/
  `LOST`/`DISMISSED`), removing the intel source entirely. This embodies
  ADR-0081: no dependable, entirely passive generation — the pool is finite,
  the check can fail, the cooldown gates recurrence, and the asset can be
  lost. Staff must add new clues to replenish an exhausted pool.
  - **`CluePool`** (`world.assets.models`): named, reusable collection of
    clues with weighted `CluePoolEntry` rows (default weight 1, min 1).
    Mirrors `ConsequencePool`'s shape but purpose-built for clues — no
    inheritance/exclusion machinery.
  - **`CluePoolEntry`**: links a `Clue` to a `CluePool` with a draw weight.
    Unique per (pool, clue). Drawn via the shared `select_weighted` utility
    (`world.checks.outcome_utils`).
- **Income collection** (#2294): `ASSET_TASK_COLLECT` `OfferKind` +
  `run_asset_collect_task` effect handler. An asset with `weekly_income > 0`
  accrues coppers into its `uncollected_pool` each weekly economy cycle
  (no cap — ADR-0081). The PC actively collects via an offer dispatch; a
  `Tax Collection` check (reusing `COLLECTION_BAND_PCTS`) decides how much
  arrives — catastrophe loses the entire pool. Money lands in the PC's
  `CharacterPurse` via `transfer()` with a `CurrencyTransfer` audit row.
  Offer is hidden when no active asset has `uncollected_pool > 0`
  (`_asset_has_collectable_income` in `world.npc_services.services`).
- **REST API:** `world.assets.views.NPCAssetViewSet` — read-only, mounted
  at `/api/assets/`, scoped by default to the requesting user's own promoted
  assets. **Widened for a non-staff GM (#3561):** own assets plus assets
  promoted by a persona whose character sheet participates in a story that GM
  leads (staff see every asset) - backs the stakes editor's ASSET subject
  picker; `NPCAssetFilter`'s `name` filter (`icontains` on the promoted
  persona's name) is the search field. Never every player's assets.
- **Source:** `src/world/assets/`

Deferred follow-ups: distinction-granted starting assets (`needs-design`),
voluntary asset sharing.

### Room Features (Plan 4 framework — Subsystem E)
Plan 4 (#669, shipped via #703). Generic per-room enhancement framework — a
`RoomFeatureInstance` decorates a `RoomProfile` and dispatches per-kind logic
via a strategy enum. Shipped kinds: **SANCTUM** (see Sanctum below),
**COMMAND_CENTER** (#930), **LAB** (#1234), and the civic-hub readers
**NOTICE_BOARD** / **TOWN_CRIER** (#1450 — `active_hub_feature(room_profile)`
resolves a room's hub; crier install places a "Town Crier" `Functionary` via
`handle_town_crier_progression`), **SOCIAL_HUB** (#1694 — the
owner-upgradeable amplifier on top of `RoomProfile.is_social_hub`; see Social
Hub below), and **SHRINE** (#3778 — founded by the room's holder through
`worship.consecration_services.found_shrine`, never by a project; the
`ShrineDetails` sidecar lives in `world.worship`, see Worship & Ceremonies). Future kinds (Library, Training Room, etc. — #675) plug in by
registering a service strategy + per-kind details model.

- **Models** (`world.room_features.models`):
  - `RoomFeatureKind` — open catalog row. Carries `service_strategy`
    (TextChoices: `SANCTUM`, `LIBRARY`, `TRAINING_ROOM`, `LAB`,
    `COMMAND_CENTER`, `GRANARY`, `SIEGE_DECK`, `CAPTAINS_QUARTERS`,
    `NOTICE_BOARD`, `TOWN_CRIER`, `SOCIAL_HUB`, `SHRINE`), `max_level` (cap on
    `RoomFeatureInstance.level`), display copy, install-cost knobs.
  - `RoomFeatureKindInstallRitual` — M2M-shape: which Rituals can install
    this kind. Lets one kind admit multiple install rites
    (Sanctification of own home vs. Covenant Sanctification).
  - `RoomFeatureKindOwnerType` — M2M-shape: which `RoomFeatureOwnerType` values
    (PERSONA / ORG_NOBLE / ORG_TRADE / ORG_CRIMINAL / ORG_COVENANT / ORG_DEVOTIONAL)
    may own this kind. No rows means no limit. Read with the kind's
    `allowed_building_kinds` by `room_features.services.building_rules_refusal` when a
    player's project installs a feature (not on an upgrade, not for staff; a room in no
    building fails a building-kind limit), and by Covenant Sanctification's leader gate
    (`world.magic.services.sanctum_install._covenant_ownership_allowed_for_sanctum`,
    #708). The other rituals do not read them. No organization type is a devotional
    order yet (`constants.OWNER_TYPE_ORG_TYPE_NAMES`).
  - `RoomFeatureInstance` — per-(room, kind) decoration. OneToOne to
    `RoomProfile`; `level` field mutable via upgrade projects. One
    instance per room (unique constraint). `dissolved_at` (nullable
    `DateTimeField`) marks soft-deleted instances; `.active()` queryset
    excludes them. A dissolved row still holds the room's key, so every path that
    puts a feature into a room calls `services.put_feature_in_room`. It replaces a
    dissolved row, except of a kind in `constants.STRATEGIES_THAT_KEEP_THEIR_ROW`
    (SANCTUM), whose threads and payouts hang off it. A project that began while the
    feature stood in the room is an upgrade. If staff removed the feature before the
    project ended, the same row comes back with its details.
    `services.feature_slot_refusal` answers the same question before anybody pays.
  - `RoomFeatureProgressionDetails` — Project per-kind payload for
    `ROOM_FEATURE_PROGRESSION` projects (install + upgrade). Carries the
    `feature_kind` + `target_level` + `existing_instance` (null for
    install; set for upgrade).
- **Dispatch:** each `service_strategy` value resolves to a
  `handler(project, target_level, outcome_tier) -> None` strategy
  function (`world/room_features/services.py`). SANCTUM strategy lives at
  `world.magic.services.sanctum.handle_progression`; future kinds
  register their own.
- **Tests:** `src/world/room_features/tests/`. SANCTUM install and
  upgrade are exercised end-to-end via the SanctumDetails layer below.
- **Source:** `src/world/room_features/`
- **Traps** (`world.room_features.models.Trap`, #1051/#520 Phase 6, position-scoped #1317):
  a room-anchored (or, optionally, `Position`-anchored) hazard resolved through the shared
  check/consequence-pool path — see `trap_services.py`'s `check_room_traps_on_entry` /
  `check_traps_at_position(character, position, *, caused_by=None)`. `caused_by` is whoever forced
  the character onto the spot. The trap's harm names them, unless another player's character made
  the trap: then it names its maker, so it never kills a player's character (#5664, ADR-0023). Not a `RoomFeatureInstance` kind; a plain FK to `RoomProfile`
  since a room may hold several.
  - **Placement is situation-driven** (ADR-0199): the authored blueprint is
    `mechanics.SituationTrapLink`, and `instantiate_situation` mints an armed `Trap` per
    link. There is no standalone trap catalog row and no `place_trap` verb; a GM places
    traps with `set_situation` (telnet `stage situation <name|id>`).
  - **GM management** (#3002, `actions/definitions/traps.py`): `list_room_traps`,
    `arm_trap` and `gm_disarm_trap`, telnet `gm trap list|arm <id>|disarm <id>`. Each is
    gated on `MinimumGMLevelPrerequisite(JUNIOR)`, and each resolves the trap strictly
    within the actor's own room - but WHICH traps in that room an actor may act on is a
    per-row rule (`_room_traps`): staff and the active scene's GM may act on every trap
    there; anyone else (e.g. a JUNIOR GM staging a room ahead of a scene) may only act on
    traps they placed themselves (`created_by_sheet` matches their own sheet).
    `list_room_traps` returns a filtered list rather than refusing outright. These actions
    also reach technique-conjured zone hazards (see "Lifetime" below), not just
    situation-placed traps - `arm_trap` refuses to re-arm one whose duration is already
    spent (`duration_rounds == 0`). `arm_trap` deliberately leaves `detected_by` alone, so
    a re-armed trap fires for newcomers and stays inert for anyone who already resolved
    it. `gm_disarm_trap` rolls nothing, unlike the player's `disarm_trap`, which rolls
    `disarm_check_type` and fires the trap on a failed roll.
  - **Lifetime:** a GM-placed trap carries `created_by_sheet` (stamped by
    `instantiate_situation`'s `placed_by_sheet` kwarg) and is disarmed at scene end by
    `teardown_conjured_hazards`, wired into `finish_scene_full` beside the obstacle and
    rampart teardowns. An admin-authored trap has a null `created_by_sheet` and stays
    armed permanently. That teardown saves per instance rather than bulk-updating,
    because a bulk `.update()` sends no `post_save` and leaves SharedMemoryModel's
    identity map serving a stale `is_armed`.
  - **Player half** (#3011): detect in `search`, see what you detected, disarm it.
    `search_room_traps` (`trap_services.py`) is a sibling of `world.clues.services
    .search_room` — traps carry their own per-trap `detect_check_type`/`detect_difficulty_level`
    (clues share one Search `CheckType`), so it does not slot into the clue roll for free;
    `SearchAction` (`actions/definitions/investigation.py`) calls both and folds detected
    traps into the same result message. `Trap.is_hidden` gets its first readers here:
    `is_hidden=False` skips the roll entirely on both detection paths (entry via
    `resolve_trap_on_character`, and `search_room_traps`) — an authored obvious hazard is
    just visible, no chance to fail spotting it. A hidden trap still rolls on entry
    (`check_room_traps_on_entry`/`check_traps_at_position`), which now also messages the
    detector directly (spotted vs triggered) since entry carries no `ActionResult` of its
    own. Read surface: `RoomTrapViewSet` (`views_traps.py`, `GET
    /api/room-features/traps/`) — personal like `ComfortViewSet`/
    `PortalDestinationsViewSet` (the acting character, `X-Character-ID`, doubles as
    "present in the room"); lists armed traps that are `is_hidden=False` OR already in the viewer's own
    `detected_by` (never another character's detection, never an unarmed trap); serializer
    exposes only `id`/`name`/`is_armed` (no consequence pool, no difficulties). Frontend:
    `TrapsBlock` (`frontend/src/game/components/room-panel/TrapsBlock.tsx`) in `RoomPanel`,
    reading `useRoomTrapsQuery` (`frontend/src/room_features/`) and dispatching
    `disarm_trap` via the standard registry-action seam; a failed disarm's consequence
    message surfaces through the same toast as a success. Telnet: `trap disarm <trap name>`
    (`commands/traps.py`, `CmdDisarm`) resolves by name among the traps visible to the
    caller (same leak rule as the ViewSet) and dispatches `DisarmTrapAction` directly.
- **`PreparedGround`** (`world.room_features.models`, #2646): a room a character has
  prepared as their battleground ahead of time — "the fight was won yesterday." Plain FK
  to `RoomProfile` (a room may hold several characters' prepared grounds) but `prepared_by`
  is a OneToOne to `character_sheets.CharacterSheet` — one active prepared ground per
  character; re-preparing elsewhere MOVES the row rather than stacking a second one.
  Recorded/refreshed by `world.covenants.perks.services.record_ground_preparation_from_cast`
  — a rider on an out-of-combat standalone cast of a perception (`magic.
  TechniqueFunction.PERCEPTION`, from `functions_of`) technique by a character holding an active engaged
  `CharacterCovenantRole` whose `covenant_role.prepares_ground` flag is set (data-authored;
  not every role prepares ground), called from `world.scenes.cast_services.
  _resolve_and_pose_cast` after the cast resolves — not a new player verb, an existing one's
  side effect. Consumed by `world.combat.chosen_ground.compute_on_chosen_ground`, which
  stamps `CombatEncounter.on_chosen_ground` ([combat.md](combat.md#how-a-fight-starts)) at
  encounter-CREATE time. Not a `RoomFeatureInstance` kind.
- **Installable exit/room defenses — bars/ward/alarm** (`world.room_features.models`,
  #2177): three independent details models, siblings of `RoomFeatureInstance` (like
  `Trap` above) — **NOT** `RoomFeatureKind` instances. A room can hold a
  `RoomFeatureInstance` (e.g. LAB or SANCTUM) *and* a `RoomWardDetails` *and* a
  `RoomAlarmDetails` simultaneously; an `ExitBarsDetails` hangs off a specific exit, not
  a room, so one room's several exits can each carry their own bars independently.
  - `ExitBarsDetails` — OneToOne to `evennia_extensions.ExitProfile`. `level` scales
    durability; gates `flows.object_states.exit_state.ExitState.can_traverse`
    **alongside** the pre-existing lock check (both must pass) rather than replacing it.
    Bypassed by breaking through: `BreakExitAction` (#2176, key `break_exit`) always
    succeeds and drops `level` by 1 per hit, dissolving the row (soft-delete via
    `dissolved_at`) at 0 rather than flooring it — the same intruder path that bypasses
    a locked exit.
  - `RoomWardDetails` — OneToOne to `RoomProfile`. `level` scales the reaction;
    `resonance` (FK to `magic.Resonance`) + `resonance_reserve` fund a daily upkeep
    cost drained by the `room_ward_upkeep_tick` cron job (`world/room_features/
    services.py`); reserve hitting 0 sets `lapsed_at` (ward stops reacting, but is
    never dissolved by lapsing alone — a lapsed ward can be refunded). Reaction is
    **deterministic, not a CheckType roll** (Decision 5): applies `reaction_condition`
    (FK to `conditions.ConditionTemplate`, filtered to `ConditionTemplate.is_negative=True`
    at install time per #2280) and/or `reaction_damage_amount` to an
    unauthorized entrant. Both fields are set at install/upgrade time through
    `StartDefenseInstallationAction` (kwargs `reaction_condition`/`reaction_condition_id`
    + `reaction_damage_amount`), carried by `DefenseProgressionDetails`, and applied
    by `_install_or_level_ward` on project completion.
  - **Who reads them:** `exit-bars/`, `room-wards/` and `room-alarms/` list the defenses
    of rooms the acting persona may build in (`can_modify_room_features`, the standing
    installing asks for); staff read all (#5692).
  - `RoomAlarmDetails` — OneToOne to `RoomProfile`, independent of `RoomWardDetails`
    (a room may hold both). No resonance upkeep — only the ward is magical. On an
    unauthorized entry, echoes to the room (identity-transparent, ADR-0083) and
    notifies the room's owner persona via `send_narrative_message` (offline-safe).
  - **Reaction dispatch:** both ward and alarm react from one shared entry point,
    `react_to_unauthorized_entry(actor, room)` (`world/room_features/services.py`),
    called by `flows.service_functions.movement.traverse_exit` immediately after a
    successful unauthorized move (`_trigger_ward` / `_trigger_alarm`) — the same seam
    every exit traversal already goes through, so no separate polling/trigger wiring
    was needed.
  - **Installation/upgrade** rides the pre-existing Project + Progression-details
    pattern (`DefenseProgressionDetails`, mirroring `RoomFeatureProgressionDetails`)
    via `StartDefenseInstallationAction` / `FundRoomWardAction`
    (`actions/definitions/room_features.py`); dispatched by both the web
    `DefenseInstallViewSet` (`world/room_features/views_defense.py`) and telnet
    `CmdDefense` (`commands/defenses.py`, `defense install <bars|ward|alarm>` /
    `defense upgrade` / `defense fund`) through the same seam. Ward installs
    accept optional `condition=<name>` (telnet) / `reaction_condition_id` (web)
    and `damage=<n>` / `reaction_damage_amount` kwargs (#2280) to configure the
    ward's reaction at install time; the condition must be a harmful
    (`is_negative=True`) one.

### Boards (player-postable bulletin boards - #3286)
The IC read/write layer the Notice Board room feature and org pages were
missing: a `Board` is anchored to EITHER a `RoomProfile` (LOCATION board,
riding the shipped NOTICE_BOARD room feature) OR an `Organization` (ORG
board) - never both (DB check constraint, no JSON). Posts are signed,
persistent, exact-text notices authored by a `scenes.Persona` - a masked
persona posts under its false identity. Distinct from #2986 rumors
(distorting, spreading) and the GM-only `TableBulletinPost` (OOC,
table-scoped) - see `docs/adr/0228-board-posts-are-authored-by-persona.md`.

- **Models** (`world.boards.models`): `Board` (nullable `room_profile` /
  `organization` FKs, exactly-one-set check constraint + a per-anchor unique
  constraint - one board per room, one per org; `max_active_posts`, default
  30, newest-first display cap - no auto-expiry at MVP, older posts stay in
  the DB), `BoardPost` (`board` FK, `author_persona` FK `scenes.Persona`,
  `title`, `body`, `created_at`, `edited_at`, soft-delete
  `removed_by_persona` / `removed_at` - moderation never hard-deletes).
- **Permission booleans** on `societies.OrganizationRank`: `can_post_to_board`
  (every default rank grants it - org boards are rank-and-file coordination),
  `can_moderate_board` (leadership-only by default, mirrors
  `can_manage_ranks`).
- **Services** (`world.boards.services`): `create_board_post` /
  `edit_board_post` / `remove_board_post` (permission logic lives here,
  raises typed `BoardError`) - LOCATION posting/remove-own requires physical
  presence in the board's room; ORG posting requires `can_post_to_board`,
  removing another member's post requires `can_moderate_board` or staff.
  `get_or_create_location_board` / `get_or_create_org_board`;
  `visible_posts_for_board` (display-cap + soft-delete filter);
  `exclude_blocked_and_muted_board_authors` (mirrors
  `journals.services.exclude_blocked_and_muted_authors`).
- **Room-feature integration:** `room_features.services.handle_notice_board_progression`
  get-or-creates the LOCATION board on install; `PostToBoardAction` also
  lazily get-or-creates it at first post (covers a NOTICE_BOARD room
  installed before #3286 shipped).
- **Action-backed (ADR-0001):** `PostToBoardAction` / `EditBoardPostAction` /
  `RemoveBoardPostAction` (`actions/definitions/boards.py`); telnet
  `CmdBoard` (`board`, `board read <n>`, `board post <title>=<body>`,
  `board remove <n>`, scoped to the caller's current room) and the web
  dispatch seam converge on the same Actions.
- **API:** `BoardViewSet` / `BoardPostViewSet` (`world/boards/views.py`,
  read-only - writes go through action dispatch); ORG board visibility is
  gated on active `OrganizationMembership` (mirrors
  `tasking.views.OrgTaskViewSet`), LOCATION boards are public reads.
- **Web:** OrgPage's Board section (`orgs/pages/OrgPage.tsx`), and the room
  panel's board block (`game/components/RoomPanel.tsx`,
  `boards/components/BoardPanel.tsx`) - both share one `BoardPanel` read/post
  component.
- **Examine integration:** `actions/definitions/examine_extras.py`'s room
  section renders the LOCATION board's current postings under the existing
  Notice Board hint line.
- **Source:** `src/world/boards/` (see the app's `AGENT_GLOSSARY.md` and
  `docs/systems/boards.md` for the full write-up).

### Missives (IC letters between personas - #3289)
In-character letters carried from one persona to another by a staff-tuned
`TransmissionMethod` (a seeded universal "Messenger" at MVP), delayed in game time, with
optional coin and items held until the recipient accepts or refuses them. Not `PlayerMail`
(OOC, tenure-routed, ADR-0226); authored and addressed by `scenes.Persona`. Full write-up:
[missives.md](missives.md); decision: ADR-3289-A.

- **Models** (`world.messengers.models`): `TransmissionMethod` (natural key `name`,
  `ic_delay_minutes`, `can_carry_items`/`can_carry_coin`, `is_universal`,
  `required_capability` hook; the only one with an admin), `Missive` (sender/recipient
  Persona PROTECT, `method`, `body`, `ic_sent_at`, `available_at`, `arrival_notified_at`,
  `undeliverable`, `read_at`, `in_reply_to`), `MissiveAttachment` (item XOR coin check
  constraint, one pending attachment per item, `AttachmentResolution`). No admin for
  `Missive`/`MissiveAttachment` (private letters).
- **Services** (`world.messengers.services`): `send_missive`, `read_missive`,
  `accept_missive`, `refuse_missive`, `visible_missives_for`, `unread_count_for`,
  `get_visible_missive`, `available_methods_for`, `addressable_personas`,
  `find_addressable_persona`, `addressable_persona`, `reply_sender_for`, `sent_by`/`sent_by_q`, `deliver_due_missives`.
  Display rule in `world.messengers.display` (`display_map_for`, `shown_name`,
  `missive_correspondents`): a mask stays a mask, a typed name stays as typed.
- **Delivery:** availability is lazy (`available_at` has passed); the `missives.deliver`
  cron (every 5 real minutes, `world.messengers.tasks`) announces arrivals; a block placed in
  transit is re-checked at read time as well as in the sweep. Blocks are write-then-suppress
  (`undeliverable`, never shown; attachments stay held).
- **Actions + telnet:** `send_missive`, `reply_missive`, `read_missive`, `accept_missive`,
  `refuse_missive` (`actions/definitions/missives.py`); telnet `CmdMissive`
  (`missive`, `/read`, `/send <name>[+coin 5s][+item x]=<msg>`, `/reply`, `/accept`,
  `/refuse`); web writes go through `POST /api/actions/characters/<id>/dispatch/`.
- **API:** read-only `MissiveViewSet` at `/api/missives/` (list with `direction`/`unread`
  filters, retrieve, `unread-count/`, `addressees/?search=` for the compose To picker, id and
  name only). Push frame `missive_arrived`
  (`MissiveArrivedPayload`): ids and persona-voiced names only.
- **Web:** `frontend/src/missives/` (`MissivesSheet`, `MissiveList`, `MissiveComposeDialog`),
  opened from the top bar.
- **Source:** `src/world/messengers/` (see the app's `AGENT_GLOSSARY.md`).

### Channels (player OOC channels - #3299)
Persistent named out-of-character chat: one PUBLIC channel, one ORG channel per
non-covert, non-covenant organization, optional STAFF channels. Our own models;
Evennia's `@channel`, bridge commands, `DEFAULT_CHANNELS` and `house_<pk>`
channels are retired (migration 0394 deleted the old rows, history discarded).
A speaker is a `RosterTenure` chosen per channel, never an account name
(ADR-3299).

- **Models** (`world.channels.models`): `Channel` (`kind` PUBLIC/ORG/STAFF,
  nullable O2O `organization`, check constraint ORG iff organization;
  `display_name` reads the org name live), `ChannelMessage` (`author_tenure`
  frozen at post time), `ChannelSubscription` (per account: `display_tenure`,
  `muted`, `collapsed`, `notification_level`, `sort_order`, `last_read_at`),
  `ChannelBan`. `RosterTenure.speaker_name` renders the speaker.
- **Services** (`world.channels.services`): `accessible_channels_for` /
  `can_access_channel` / `findable_channels_for`, `eligible_tenures` /
  `default_tenure_for`, `subscribe` / `update_subscription` / `unsubscribe`,
  `post_to_channel`, `deliver_channel_message`, `history_for`,
  `hidden_author_player_ids` / `hidden_author_sheet_ids`,
  `unread_counts` / `mark_read`, `delete_channel_message` /
  `ban_channel_author` (staff), `provision_org_channel`,
  `ensure_public_channel`, `prune_channel_history` (hourly
  `channels.prune_history` task). Raises `ChannelError`.
- **Access:** ORG = account-union of active memberships held by each
  character's primary persona (never an established face) in the org or a
  non-covert vassal house (the #1884 house vassal cascade; a covert vassal cuts
  its branch). Staff read every non-covert channel; posting stays
  identity-gated. Blocked authors (account-level, or a block on the author's
  primary persona) are hidden rows ("N hidden"), account-muted authors dropped.
- **Actions** (`actions/definitions/channels.py`, account-authorized,
  `actor=None`): `post_to_channel`, `join_channel`, `leave_channel`,
  `set_channel_mute`, `set_channel_identity`, `delete_channel_message`,
  `ban_channel_author`. `account` is in `SERVER_SUPPLIED_KWARGS`
  (`actions/player_interface.py`), stripped from client dispatch kwargs, so web
  writes go through REST.
- **Telnet:** `CmdChannel` (`commands/channels.py`, `channel`/`chan`/`channels`,
  AccountCmdSet).
- **API:** `/api/channels/channels/` (+ `identities/`), `subscriptions/`
  (+ `mark-read/`), `messages/?channel=` (POST to post; staff DELETE and `ban/`).
- **Frames:** `channel_message`, `channel_message_removed`
  (`web/webclient/message_types.py`).
- **Web:** `frontend/src/channels/` - channel lines are `channel` feed lines in
  the `/game` main column under the OOC chip (`useChannelFeedNotes`), posted from
  the rail's Channels group; the `/channels` page holds the controls; the
  `PlaySidebar` "Channels" mode is the opt-in "Channels in sidebar" setting.
- **Source:** `src/world/channels/` (see its `AGENT_GLOSSARY.md` and
  `docs/systems/channels.md`).

### Sanctum (Plan 4 §F — first Room Feature kind)
Plan 4 §F (#669 §F, shipped via #703). Per-resonance per-room
generation surface installed via the Ritual of Sanctification. Two
ownership modes (`SanctumOwnerMode`): `PERSONAL` (persona-owned home)
and `COVENANT` (covenant-owned sacred ground). Resonance income is
NOT stored on the Sanctum — it accumulates per-weaver into
`SanctumPendingPayout` "wells" via the daily cron tick, and weavers
drain the well by physically visiting and performing an absorb action.

- **Models** (`world.magic.models.sanctum`):
  - `SanctumDetails` — OneToOne to `RoomFeatureInstance` (the framework
    decoration), carrying `resonance_type` (FK to `Resonance`),
    `owner_mode`, optional `founder_character_sheet` (set at
    Sanctification; null only for seed/historical/test rows), ritual
    cooldown timestamps, and `pending_sacrifice_overflow` escrow. One
    PERSONAL Sanctum per founder (partial unique constraint).
  - `SanctumPendingPayout` — per-(sanctum, weaver) "well" with separate
    `pending_weaving` + `pending_owner_bonus` totals. Capped at
    `SANCTUM_PENDING_PAYOUT_CAP = 1000` (sum of both fields); ticks
    no-op once full. Unique per (sanctum, weaver_character_sheet).
- **Key functions** (`world.magic.services.sanctum_install`):
  - `perform_sanctification(room_profile, leader, resonance, *, owner_mode) -> SanctificationResult`
    — Ritual of Sanctification entry point. Validates physical
    presence, ownership match, no-existing-feature, founder-cap (1
    Personal per founder); creates `RoomFeatureInstance` + `SanctumDetails`.
  - `perform_dissolution(sanctum, leader) -> DissolutionResult` —
    Ritual of Dissolution. Tiered recovery (BOTCH 0% / FAIL 10% /
    SUCCESS 50% / CRIT 80%); founder-vs-non-founder difficulty
    multiplier 2.0×; cascades the Sanctum decoration off the room.
  - `absorb_sanctum_pool(sanctum, weaver) -> AbsorbResult` — drains
    the weaver's `SanctumPendingPayout` into `grant_resonance` ledger
    rows (`SANCTUM_WEAVING` + `SANCTUM_OWNER_BONUS` as separate
    sources) when the weaver is physically present in the room.
- **Cron** (`world.magic.services.sanctum_cron`):
  - `sanctum_resonance_generation_tick()` — daily, registered as
    `sanctum.resonance_generation_tick`. Walks every SANCTUM
    `RoomFeatureInstance`; per-Sanctum, computes per-weaver income
    `max(thread.level, 1) × effective_value(room, resonance) ×
    LEVEL_MULTIPLIERS[level-1] × K_INCOME_RATE` and bumps the well
    (capped). Owner / active-covenant-member weavers also accrue +1
    `pending_owner_bonus` per OTHER thread.
- **Dormancy gating (#671):** `_sanctum_is_dormant(sanctum, threads)`
  early-returns from `_payout_for_sanctum` when the Sanctum is
  Dormant. PERSONAL gates on `founder.is_dormant`; COVENANT gates on
  `all(t.owner.is_dormant for t in threads)`. Public
  `world.magic.services.sanctum_state.sanctum_is_dormant(sanctum)`
  for UI / API callers.
- **Dissolution is a soft-delete** (#1497): `perform_dissolution` sets
  `RoomFeatureInstance.dissolved_at` (nullable `DateTimeField`) rather than deleting
  the row. `RoomFeatureInstance.active()` excludes dissolved instances. SANCTUM-anchored
  threads are soft-retired (`Thread.retired_at`) on dissolution; the
  `one_personal_per_character_sheet` DB `UniqueConstraint` on `SanctumDetails` was
  removed — one-personal-per-founder is enforced in the service layer (excluding
  dissolved). A room with a dissolved Sanctum takes no new feature; re-sanctifying
  the same room is a deferred follow-up.
- **TELNET+WEB** (#1497): 7 REGISTRY Actions in `actions/definitions/sanctum.py`
  (keys `sanctum_install` / `sanctum_homecoming` / `sanctum_purging` / `sanctum_weave`
  / `sanctum_dissolve` / `sanctum_absorb` / `sanctum_sever`). `CmdSanctum`
  (`commands/sanctum.py`) is the namespaced telnet surface (`sanctum <subverb>`);
  the web `SanctumViewSet` dispatches the same Actions via `Action().run()`.
- **Component-gated Sanctification (#707):** both Sanctification `Ritual` rows carry seeded
  `RitualComponentRequirement` rows (a touchstone-mode row + 3 generic reagent rows, see the
  magic system doc's "Touchstones + reagents" section). `sanctum_install` validates/consumes
  them via `resolve_and_consume_ritual_components` before creating the Sanctum. `CmdSanctum`
  auto-gathers carried items (`_gather_components`); the web `install` endpoint takes an explicit
  `components` list of `ItemInstance` pks (`SanctifyActionSerializer.components`).
- **API endpoints** (`world.magic.views_sanctum`):
  - `POST /api/magic/sanctums/install/` — `perform_sanctification` wrapper.
  - `POST /api/magic/sanctums/<id>/dissolve/` — `perform_dissolution`.
  - `POST /api/magic/sanctums/<id>/absorb/` — `absorb_sanctum_pool`.
  - `GET /api/magic/sanctums/` — list + per-sanctum detail with
    viewer-context `pending_weaving` / `pending_owner_bonus` / `is_founder`.
- **Cross-app dependencies:** `world.room_features` (the framework),
  `world.locations` (`effective_value` / `LocationValueModifier`
  RESONANCE rows that feed the income pool, `effective_owner` for
  bonus eligibility), `world.magic.models.Thread` (SANCTUM-targeted
  threads with `SanctumSlotKind` PERSONAL_OWN / COVENANT / HELPER),
  `world.character_sheets` (`is_dormant` for #671 gating),
  `world.covenants` (`CharacterCovenantRole` for covenant-mode bonus).
- **Source:** `src/world/magic/models/sanctum.py`,
  `src/world/magic/services/sanctum*.py`.

### Agriculture (Field + Granary crop/food system — #1864)
Food for domains: fields to collect, granaries that cap the store, and weekly eating. Code in
`src/world/agriculture/`. See [agriculture.md](agriculture.md).

### Lab (crafting-station economy — #1234)
Second Room Feature kind (`RoomFeatureServiceStrategy.LAB`), registered by
`world.items`. A per-Lab durability meter gates and wears down under crafting
attempts, with a coppers-only repair economy.

- **Models:** `LabStationDetails` (`world.items.crafting.models`) — per-kind
  state, OneToOne to `RoomFeatureInstance` (mirrors `SanctumDetails`);
  `durability` / `max_durability` + `is_broken` property.
- **Key functions** (`world.items.crafting.station`):
  `handle_lab_progression` (the LAB strategy — installs/upgrades the feature
  instance, (re)setting durability to the new level's max on both), and
  `repair_station_durability` (coppers-only repair via
  `currency.services.transfer`, cost scales with level and points restored).
- **Crafting integration:** `CraftingRecipe.requires_station` gates
  `run_crafting_recipe` (raises `CraftingStationRequired` /
  `CraftingStationBroken`) and wears the station by 1 durability per attempt
  that reaches the roll; `CraftingQuote.station_status` surfaces a read-only
  snapshot. See [items.md](items.md) for the full pipeline.
- **TELNET+WEB:** `StartRoomFeatureProjectAction` / `RepairLabStationAction`
  (`actions/definitions/room_features.py`); `CmdLabStation` (`lab`,
  `commands/crafting_station.py`) and `LabStationViewSet`
  (`/api/items/lab-stations/`) converge on the same Actions.
- **Source:** `src/world/items/crafting/station.py`.

### Library, Training Room, Siege Deck, Captain's Quarters (#675)
Four Room Feature kinds that **broaden existing systems** via read-time
bonus lookups (mirrors Sanctum's pattern — `instance.level` is the bonus
input, no per-kind details model). Install/upgrade reuse the shared
`_install_or_level_feature` handler + `StartRoomFeatureProjectAction`.
Genuinely-new-mechanics features (Brig/prisoner, Stables/mount,
Field+Granary/crop) are split to `needs-design` follow-up issues.

- **Library** (`RoomFeatureServiceStrategy.LIBRARY`, `max_level=10`):
  discounts codex-learning AP. Consumer hook:
  `CodexTeachingOffer.accept(room_profile=...)` in
  `world/codex/models.py` calls `active_library_in(room_profile)` and
  reduces `learn_cost` by `level * LIBRARY_AP_DISCOUNT_PER_LEVEL` (floor 1).
- **Training Room** (`TRAINING_ROOM`, `max_level=3`): discounts
  technique-learning AP. Consumer hook: `learn_technique(..., location=...)`
  in `world/magic/services/technique_acquisition.py` resolves the room
  profile from the location, calls `active_training_room_in(room_profile)`,
  and reduces `ap_cost` by `level * TRAINING_ROOM_AP_DISCOUNT_PER_LEVEL`
  (floor 0). Callers `learn_technique_from_ritual` and
  `accept_technique_offer` pass `character.location`.
- **Siege Deck** (`SIEGE_DECK`, `max_level=5`, renamed from Cannon Deck —
  pre-gunpowder: ballistae/catapults/scorpions): adds to a ship's effective
  armament in battle. Maritime-gated via `allowed_building_kinds` (the
  Vessel `BuildingKind`; airship kinds added as a content edit when they
  arrive). Consumer hook: `_siege_deck_armament_bonus(ship)` in
  `world/ships/sanctum_bonus.py` sums `level *
  SIEGE_DECK_ARMAMENT_PER_LEVEL` across active Siege Decks on the ship's
  rooms; folded into the `armament` slot of `ShipStatBonus` consumed at
  `battle_bridge.py:96`.
- **Captain's Quarters** (`CAPTAINS_QUARTERS`, `max_level=1`):
  maritime-gated reachability feature (like Command Center). No numeric
  bonus; its "content" is that surfaces are reachable where it stands.
  Consumer hook deferred (`needs-design`).
- **Social Hub** (`SOCIAL_HUB`, `max_level=5`, #1694): the owner-upgradeable
  amplifier on top of `RoomProfile.is_social_hub` (#1572). Store/room owners
  (`PERSONA` / `ORG_TRADE`) install it via the plain ROOM_FEATURE_PROGRESSION
  project; `handle_social_hub_progression` flips `is_social_hub` on and
  reconciles a crowd-draw `TRAFFIC` `LocationValueModifier`
  (`sync_social_hub_traffic` → `world.locations.services.set_room_stat_modifier`,
  `level * SOCIAL_HUB_CROWD_DRAW_PER_LEVEL`). That bonus flows through the
  location cascade into `room_activity_band`, which the **deed-spreading path**
  already reads (`world/societies/spread_services.py`) — so a bigger hub spreads
  deeds further and earns more **fame** from the retelling. Prestige (awarded at
  the deed, no room context) is intentionally not hub-amplified. Dissolving
  clears the amplification (a reconcile drops the modifier; `active_social_hub_in`
  returns None) but leaves the baseline hub bool. Magnitudes PLACEHOLDER.
- **Helpers** (`world/room_features/services.py`): `active_library_in`,
  `active_training_room_in`, `active_siege_deck_in`,
  `active_captains_quarters_in`, `active_social_hub_in` — each filters by
  `service_strategy` + `.active()`, mirroring `active_hub_feature`.
- **Source:** `src/world/room_features/seeds.py`, `services.py`, `apps.py`.

### Mechanics
Modifiers, challenges, capability sources and the effects a consequence applies. Code in
`src/world/mechanics/`. See [mechanics.md](mechanics.md).

### Items & Equipment
What a character owns, carries and wears: item templates and instances, containers and theft,
outfits, crafting, gems, consumables and the organization vault. Code in `src/world/items/`.

- Main entry points: the item actions in `src/actions/definitions/items.py` (such as
  `EquipAction`, `StealAction` and `UseItemAction`).
- See [items.md](items.md). Markets and trade have their own entries.

### Covenants
Sworn group oaths with roles, a rank ladder, a Mentor's Vow for parties of unlike level and the
Court of a master and servants. Code in `src/world/covenants/`.

- A `CovenantRole` is combat power and a `CovenantRank` is authority to manage. The two are
  separate ([ADR-0043](../adr/0043-covenant-role-and-rank-are-orthogonal.md)).
- See [covenants.md](covenants.md).

### Standoffs (#4145, #4354, #4361, #4373, #4415, #4441, #4323)
The moment before a fight (round zero of a `CombatEncounter`): a party reads groups of
creatures, presses them with social approaches and names terms that settle them without
combat. Code in `src/world/standoffs/`.

- Main entry points: `open_standoff`, `standoff_read`, `standoff_press`, `standoff_terms`,
  `standoff_fight`, the `standoff_*` and `gm_standoff_*` actions and telnet `standoff`.
- See [standoffs.md](standoffs.md).

### Spectacle (#4147)
An earned display of power shakes the enemies who witness it and heartens allied NPCs.
Code in `src/world/combat/spectacle.py`.

- Main entry points: `apply_spectacle`, `deliver_spectacle`, `shake_witnesses`.
- See [combat.md](combat.md#displays-of-power),
  [standoffs.md](standoffs.md#display-of-power-and-morale-4147) and ADR-4147.

### Combat
The turn-based fight between player characters and opponents: rounds, strikes, techniques,
guarding, boss fights and duels. Code in `src/world/combat/`. See [combat.md](combat.md).

### Battles (#1592)
Large-scale war scenes (sieges, pitched fields, ships and great mounts) resolved in abstract
rounds for victory points; each `Battle` extends a `Scene`. Code in `src/world/battles/`.

- Main entry points: `declare_battle_action`, `resolve_battle_round`, `conclude_battle`,
  `stage_battle`, `BattleViewSet` and telnet `battle`.
- See [battles.md](battles.md).

### Worship & Ceremonies (#2355/#2289)
Worship of beings, favor, and the ceremonies characters hold. Code in `src/world/worship/` and
`src/world/ceremonies/`. See [worship.md](worship.md).

### Pacts with beings (#4341)
Bargains between a character and a being. See [pacts.md](pacts.md).

### Wills & Estate Settlement (#1985)
Death opens a settlement window; the estate executes through the first of three doors —
funeral finish, executor will-reading, or the deadline sweeper (14 real days, PLACEHOLDER)
— never blockable by an idler, never stealing RP (ADR-0133). Full doc:
[estates.md](estates.md).

- **Models** (`world/estates`): `Will` (OneToOne sheet; testament prose; frozen once a
  settlement exists), `WillExecutor` (persona; any one may read), `Bequest` (kind-major
  lines: SPECIFIC_ITEM/COIN_AMOUNT/ALL_COIN/BUILDING/BUSINESS/RESIDUARY/WRITINGS (#3287,
  no target FK — the corpus itself is the asset); typed persona-XOR-org recipient;
  items/businesses/WRITINGS persona-only), `EstateSettlement`
  (PENDING/SETTLED/PARKED + `settled_via`), `EstateClaim` (inherited theft grievance,
  claimant-visible only), `EstateConfig` (singleton window).
- **Services**: `open_settlement` (from `_mark_dead`, which now also stamps
  `Kinsperson.is_deceased` + fires `handle_death_for_pacts`); `execute_settlement` (ONE
  idempotent path: debts → bequests → residuary sweep → contract substitution → tenancy/
  employment end → claims → journal reveal + WRITINGS bequest grant, #3287; PARKED =
  zero-mutation rollback); `resolve_intestate_heir`
  (family-org head → public-record kin; hidden kin never auto-inherit);
  `resolve_escheat_org` (nearest `Domain.owner_org` by parent walk).
- **Ownership/theft**: `OwnershipEventType.INHERITED` (+ `PROVENANCE_EVENT_TYPES`);
  `items/services/provenance.py` hot-item reads; `receiving-stolen-goods` consent
  category (default-deny) gating `give()` + estate delivery via `RecipientConsentDenied`
  (category-generic refusal).
- **Integration**: funeral door via `ceremonies.execute_will` delegation; `will_reading`
  REGISTRY action; `estates.auto_settle` hourly cron; API `/api/estates/`
  (wills/bequests/executors CRUD own-scoped 404-not-filtered; settlements
  executor-scoped; claims claimant-scoped); `AgreementsPanel` sheet tab.
- **Source:** `src/world/estates/`
- **Details:** [estates.md](estates.md)

### Dreams (#2290)
The dream realm — a parallel layer on the room graph for sleeping/unconscious characters.
Dream reflections, mental fatigue dream danger, Dream Peril consequence pool (nightmares/
madness/death, narrated to the player via `character.msg`), thread-gated dreamwalking with
escape lever, and the deep dreaming area.
- **Models (#3003):** `DreamwalkPresence` — persisted dreamwalk anchor keyed on the host
  sheet (see ADR-0198), replacing the process-local `ndb.dreamwalk_destination` stash.
- **Services (#3003):** `dreamspace_for(sheet)` (the single "whose dreamspace does this
  character perceive" resolution point — every viewer-facing caller routes through it),
  `co_dreamers_for`, `start_dreamwalk`/`end_dreamwalk`, `has_dream_bond`,
  `dreamwalk_candidates_for`.
- **Surfaces (#3003):** `GET /api/dreams/<character_id>/` (dream-state payload — co-dreamers,
  dreamwalk host/candidates, descend/ascend availability, wake-blocked flag); FE
  `frontend/src/dreams/` (`DreamspacePanel`, takes over the play view's Room tab while
  dreamside).
- **Source:** `src/world/dreams/`
- **Details:** [dreams.md](dreams.md)

### Vitals
Health, wounds, dying and death, whatever dealt the harm. Main entry points: `take_damage`,
`process_damage_consequences` in `src/world/vitals/`. See [vitals.md](vitals.md).

### Relationships
The ties between characters: labels, depth, tiers, Affection and Conflict. Code in
`src/world/relationships/`. See [relationships.md](relationships.md).

## Core Infrastructure

### Actions
What a player does goes through one seam for each family of action, shared by web and telnet:
dispatch, the consent services or `action.run()`. Code in `src/actions/`. See
[the actions guide](../../src/actions/CLAUDE.md) and
[the three families](../architecture/unified-player-action.md#10-telnet-convergence-convention--three-player-action-families-ratified-1337).

### Flows
Authored flows and the triggers that run them when an event is emitted (`emit_event`). Code in
`src/flows/`. See [flows.md](flows.md).

### Commands
Thin telnet compatibility layer that delegates to Actions.

- **Key Classes:** `ArxCommand` (base with `action` + `resolve_action_args()`), `FrontendMetadataMixin` (for non-action commands)
- **Pattern:** Telnet text → `command.func()` → `resolve_action_args()` → `action.run()`. Web bypasses commands entirely.
- **Frontend Integration:** `ArxCommand.to_payload()` builds descriptors from action metadata. `serialize_cmdset()` aggregates them into the `commands` frame the server pushes on puppet and on every cmdset change. The web client keeps only the frame's `names` (`Session.commandNames`, read by the composer) and ignores the descriptors: it renders no form for a telnet command (ADR-4034, #4034).
- **Non-action commands:** CmdIC, CmdCharacters, CmdAccount, CmdSheet, CmdPage, builder commands
- **Dispatch families (#1337):** `DispatchCommand` (Family 1 → `dispatch_player_action()`),
  consent commands `ConsentRequestCommand`/`CmdAccept`/`CmdDeny` (Family 2 → consent
  services), `CmdWeaveThread` (Family 3 → `WeaveThreadAction.run()`). See
  [unified-player-action.md §10](../architecture/unified-player-action.md#10-telnet-convergence-convention--three-player-action-families-ratified-1337).
- **Magic ceremony/finisher commands (#1342):** `CmdRitual` (supports SERVICE and CEREMONY
  rituals; CEREMONY creates `PendingRitualEffect`), `CmdWeaveThread` (finisher for Rite of
  Weaving; consumes pending effect, calls `weave_thread`), `CmdImbue` (finisher for Rite of
  Imbuing; consumes pending effect, calls `spend_resonance_for_imbuing`).
- **Combat declaration pull (#1455):** A thread pull is a **modifier on `cast`/`clash`**
  or, since #5066, declared on its own (`combat pull <tier>=<thread>[:<resonance>][,...]`).
  `cast … pull=<thread>[:<resonance>][,…] [tier=<1-3>]` (`:<resonance>` names
  the held resonance paying for that thread, #5123; `resonance=` is refused with the
  `burn=<resonance>:<points>` usage, #5347) and
  `clash … pull=…` parsed by the shared `_CombatCommandMixin` pull parser. Both converge on
  `commit_combat_pull` / `request_technique_cast(cast_pull=…)` via
  `world/combat/pull_helpers.py`. Shared helpers: `build_cast_pull_declaration`,
  `resolve_pull_from_kwargs`, `commit_combat_pull`. Preview remains at
  `POST /api/magic/thread-pull-preview/` (read-only, unchanged).
- **Source:** `src/commands/`
- **Details:** [commands.md](commands.md)

### Behaviors
Database-driven behavior attachment for dynamic object customization.

- **Key Classes:** `BehaviorPackageDefinition`, `BehaviorPackageInstance`
- **Pattern:** Attach behaviors to objects without code changes
- **Integrates with:** typeclasses (objects), flows (behavior triggers)
- **Source:** `src/behaviors/`
- **Details:** [behaviors.md](behaviors.md)

### Typeclasses
Core Evennia object definitions (Character, Room, Exit, Account).

- **Key Classes:** `Character`, `Room`, `Exit`, `Account`, `Object`
- **Pattern:** Inherit from Evennia base classes, add Arx-specific behavior
- **Integrates with:** All systems (typeclasses are the foundation)
- **Source:** `src/typeclasses/`
- **Details:** [typeclasses.md](typeclasses.md)

### Evennia Extensions
Account data, stored images, description writers and the kept lists of identity-mapped models.
Code in `src/evennia_extensions/`. See [evennia-extensions.md](evennia-extensions.md).

### Dev Seed Orchestrator
Fills an empty development database with starter rows (`arx seed dev`). See
[content-authoring.md](content-authoring.md).

### Game Tuning & Game Ops Dashboards (#1220 / #1221)
Staff dashboards for balance values, game operations and loading the content repository. See
[tuning.md](tuning.md) and [content-authoring.md](content-authoring.md).

### Refusals a player reads

The web client prints the server's refusal as it is, so every refusal is a sentence in plain
words. `web.api.exceptions.plain_errors` says the REST framework's own sentences ("This field
is required.", 'Invalid pk "5" - object does not exist.') again with the name of the thing
("Title is missing."). The exception handler applies it; a view that answers
`serializer.errors` by hand calls it itself. The client (`frontend/src/lib/errors.ts`) puts no
field name in front, and reads the sentences of a nested body such as `draft_data`.

## Player Submissions & Staff Inbox

Player-to-staff contact surfaces plus the unified staff triage inbox.

- **Models** (`world.player_submissions.models`): `PlayerFeedback`, `BugReport` (optional
  GitHub-issue mirror via `github_issues.py`), `PlayerReport` (conduct), `SystemErrorReport`
  (auto-captured runtime errors, #1164 — deduplicated by `signature`, occurrence-counted),
  `Petition` (#2288 — emergency-only structured staff contact: `PetitionCategory`
  UNFAIR_DEATH / SCENE_CONDUCT_EMERGENCY / STUCK_UNPLAYABLE / OTHER_EMERGENCY, per-category
  required refs, one OPEN petition per account via partial unique constraint),
  `SubmitterStanding` (#2288 — per-account track record: `actioned_count` /
  `dismissed_count` / `ignored_count` + `is_ignored` perma-ignore bit).
- **Services** (`world.player_submissions.services`): `run_safely` / `report_error`
  (the #1164 error-capture boundary — never silent-suppress), `submit_petition`
  (one-open gate + category-ref validation), `resolve_petition` / `record_resolution`
  (stamps `SubmitterStanding`; `PlayerFeedbackViewSet.perform_update` stamps the same
  counters on feedback resolution), `set_ignored`, `kudos_total_for` /
  `sender_context` (kudos + standing columns for triage).
- **Endpoints:** `/api/player-submissions/` — `feedback/`, `bug-reports/`,
  `player-reports/` (creating one names the reported face by `reported_persona_name` or by
  `reported_persona`, the id a look window's Report link carries, #5403), `system-errors/`,
  `petitions/` (create/list/retrieve scoped
  self-or-staff; staff `resolve` action validates REVIEWED/DISMISSED; staff
  `ignore-sender` action flips the silent perma-ignore bit; `sender_context`
  serializes staff-only so the ignore bit never leaks to the sender).
- **Web:** player `/petition` page (`PetitionPage` — category picker with
  per-category refs, one-open notice, own-petition history; linked from the
  Profile menu beside feedback/bug-report); staff `StaffPetitionDetailPage`
  (`/staff/petitions/:id` — resolve with notes, sender track record,
  perma-ignore toggle); `StaffInboxPage` gains the Petitions category, sender
  kudos/standing chips, a sender-kudos sort, and the show-ignored reveal.
  Telnet: `petition` is a pointer + own-status check only
  (`commands/account/staff_contact.py`), never a filing surface.
- **Staff inbox** (`world.staff_inbox`): `get_staff_inbox(categories, include_ignored)`
  aggregates open items from every source into `InboxItem` rows (petition items carry
  `sender_context`; petitions from `is_ignored` senders are silently excluded unless
  `include_ignored=True`), `get_account_submission_history` for per-account drill-down.
  Endpoint `/api/staff-inbox/` (`IsAdminUser`).
- **Source:** `src/world/player_submissions/`, `src/world/staff_inbox/`

---

## Downtime Announcements (#3194)

Players get warned before the game goes down — staff-declared maintenance
windows plus the host's automatic security reboot, derived live from systemd's
scheduled-shutdown file rather than typed twice.

- **Models** (`world.downtime.models`): `DowntimeWindow` (`starts_at`,
  `expected_duration_minutes`, player-facing `message`, `canceled_at`;
  authored in the admin, the `RegistrationConfig` staff-surface pattern).
- **Services** (`world.downtime.services`): `get_next_downtime()` — merges the
  next un-canceled window with the scheduled reboot parsed from
  `settings.SCHEDULED_SHUTDOWN_FILE` (`/run/systemd/shutdown/scheduled`);
  returns the frozen `PlannedDowntime` dataclass or None.
- **Endpoints:** `/api/downtime/next/` (public GET, polled by the banner).
- **Web:** `DowntimeBanner` in `Layout` — 5-minute poll, renders within 24h of
  the window, flips to in-progress copy once it starts.
- **Source:** `src/world/downtime/`
- **Details:** [downtime.md](downtime.md)

## Registration (#3054)

Invitation-gated account registration — closed by default; staff issue per-email
single-use invites or flip a DB-singleton toggle to open registration for early
access, no deploy required.

- **Models** (`world.registration.models`): `RegistrationConfig` (singleton pk=1,
  `registration_open` bool, mirrors `world.scenes.SceneRoundDefaultsConfig`),
  `AccountInvite` (`email`, unique `token` via `secrets.token_urlsafe(32)`,
  `invited_by` PROTECT, `expires_at`, `redeemed_at`/`redeemed_by`, `revoked_at`,
  `note`; derived `status` property — `InviteStatus` PENDING/REDEEMED/REVOKED/
  EXPIRED, never stored), `AccountMailFailure` (#3193 — ledger of failed
  account-mail sends, written by the adapter's `send_mail` catch, read-only
  admin).
- **Services** (`world.registration.services`): `issue_invite` (active-invite
  dedup), `revoke_invite`, `signup_allowed` (the neutral bool predicate — never
  distinguishes *why* signup is refused), `redeem_invite` (stamps redemption from
  the adapter's `save_user`), `record_mail_failure`, `build_verification_link`
  (#3193 — on-demand allauth HMAC key for an unverified address; raises
  `AlreadyVerifiedError` when there is nothing to verify).
- **Adapter seam:** `evennia_extensions.adapters.ArxAccountAdapter
  .is_open_for_signup` overrides the previously-unused allauth hook, re-parsing
  the already-cached `request.body` JSON to read `email`/`invite_token` (the
  headless `SignupView.post` calls this hook before the validated `SignupInput`
  exists). Proven at the real endpoint by journey tests, not just unit tests.
- **Endpoints:** `/api/registration/status/` (public GET, `{"open": bool}`, no
  invite enumeration); `/api/staff/invites/` (staff `IsAdminUser` — issue/list/
  retrieve + `revoke` action); `/api/staff/verification-link/` (#3193 — staff
  POST `{email}` → verification URL for an unverified account, audit-logged).
- **Mail resilience (#3193):** `ArxAccountAdapter.send_mail` catches every
  provider failure — a mail outage must not 500 signup or login; failures land
  in `AccountMailFailure` and the client tolerates non-JSON error bodies.
- **Web:** `RegisterPage` (invite field auto-filled from `?invite=`, invite-only
  notice when closed with no token); `StaffInvitesPage` (`/staff/invites`, linked
  from the Staff Hub) — issue/list/filter/revoke/copy-link + Copy Verification
  Link (#3193).
- **Settings:** `NEW_ACCOUNT_REGISTRATION_ENABLED = False` closes telnet `create`;
  connect-screen copy points telnet users at the website.
- **Adjacent (already built, verified via anti-reinvention pass):** the staff
  manual-verify fallback for a Resend misdelivery already exists —
  `EmailAddressAdmin.mark_as_verified`/`mark_as_unverified` in
  `evennia_extensions/admin.py`.
- **Source:** `src/world/registration/`, `src/evennia_extensions/adapters.py`
- **Account settings (#3591):** `/profile/account` lets a signed-in player change
  email and password and manage two-factor authentication (2FA), all through
  `allauth.headless` endpoints (no home-grown credential views). The one
  first-party field is `PlayerData.block_telnet_login_with_2fa` (opt-in on top of
  opt-in 2FA, read by `Account.authenticate`, written by
  `GET`/`PATCH /api/account/security-settings/`); TOTP secrets and recovery-code
  seeds are encrypted at rest by `MFA_ADAPTER = evennia_extensions.mfa_adapter
  .ArxMFAAdapter` under `MFA_SECRETS_KEY`, checked at startup and by the
  `mfa-secrets-key` required-content probe. See ADR-0266 (telnet block is a
  second opt-in) and ADR-0267 (dedicated encryption key), and registration.md's
  "Account settings" section for endpoints and runbooks.
- **Bans and boot (#5679):** `evennia_extensions/ban_list.py:is_banned` is the one
  check at web sign-in, on signed-in web requests, on the game websocket and on telnet;
  `ServerSessionHandler.end_session` ends a session so that the web client stays out.
- **Checks on what a client sends (#5699):** `evennia_extensions/nicks.py` (nick limits and
  matching), `server/conf/screen_size.py` (screen size range), and the saved sign-in check in
  `server/portal/secure_websocket.py`.
- **Details:** [registration.md](registration.md)

---

## Frontend

### Character Creation UI
React components for the multi-stage character creation flow.

- **Key Components:** `CharacterCreationPage`, stage components (`OriginStage`, `MagicStage`, etc.)
- **Hooks:** `useDraft()`, `useAffinities()`, `useResonances()`, `useGifts()`
- **Source:** `frontend/src/character-creation/`

### Game Client
WebSocket-based game interface for MUD interaction.

- **Key Components:** `GamePage`, `CommandInput`, `OutputDisplay`
- **Hooks:** `useWebSocket()`, `useGameState()`
- **Wire vocabulary (#3933, ADR-0306):** `src/core/wire_options.py` is the home of the
  `text`-frame option keys and type values every layer shares: `TextFrameOption`
  (`console`, `interaction_echo`, `on_entry`), `TextFrameType` (`lifecycle`, `arrive`,
  `look`, `error`, `move` for the logout line #4336, `ooc` for `ooc <message>` #4337) and
  `LifecycleEvent` (`become`, `switch`, `puppet`). It lives in
  `core` because none of it is protocol-specific and `flows` sits below `web`;
  `src/web/webclient/message_types.py` re-exports the names through `__all__` and keeps
  the websocket frame names themselves. `WebsocketMessageType` gained `PUPPET` (the web
  client's puppet handshake, replacing the `@ic` line it used to send on every socket
  open), `CHARACTER_DIED`, `ESTATE_SETTLEMENT_OPENED` and `OOB`.
  `src/web/tests/test_message_type_parity.py` fails when a server type has no case in
  `frontend/src/hooks/types.ts`.
- **A game Server stopped and started alone:** the Portal keeps the web sockets, but no
  character is in the world on them. After a cold start `portal_sessions_sync`
  (`server/conf/sessionhandler.py`) closes each signed-in web socket that holds no
  character, with no reason, so the client connects again and takes its character up.
- **Source:** `frontend/src/game/`

### Roster UI
Character browsing and management interface.

- **Key Components:** `RosterListPage`, `CharacterSheetPage`
- **Source:** `frontend/src/roster/`

---

## Quick Reference: "Can This Character Do X?"

These are the existing patterns for querying character capabilities across all systems.

| Question | System | How to Check |
|----------|--------|-------------|
| What is a capability's value? | conditions | `get_capability_value(target, capability_type)` (0 = effectively blocked) |
| All capability values for a character? | conditions | `get_all_capability_values(target)` → `dict[str, int]` |
| What check modifier from conditions? | conditions | `get_check_modifier(target, check_type).total_modifier` |
| What resistance to damage type? | conditions | `get_resistance_modifier(target, damage_type)` |
| Does character have a condition? | conditions | `has_condition(target, condition_template)` |
| Can character afford AP cost? | action_points | `pool.can_afford(amount)` (atomic: `pool.spend(amount)`) |
| Can character afford XP cost? | progression | `xp_data.can_spend(amount)` |
| Does character meet unlock reqs? | progression | `check_requirements_for_unlock(character, unlock)` → `tuple[bool, list[str]]` |
| What trait/stat value? | traits | `character.traits.get_trait_value(name)` (with modifiers) |
| What is character's check rank? | checks | `perform_check(character, check_type, difficulty)` → `CheckResult` |
| What distinctions does char have? | distinctions | `CharacterDistinction.objects.filter(character=char)` |
| What techniques does char know? | magic | `char.sheet_data.character_techniques.select_related("technique")` |
| What gifts does char have? | magic | `char.sheet_data.character_gifts.select_related("gift")` |
| What's char's anima pool? | magic | `character.anima.current`, `.maximum` |
| Is char in an organization? | societies | `OrganizationMembership.objects.filter(guise=guise, organization=org)` |
| What's char's reputation tier? | societies | `SocietyReputation.objects.get(guise=guise, society=society).get_tier()` |
| What tie counts toward this person? | relationships | `world.relationships.faces.counting_side(sheet_a, sheet_b)` |
| Does relationship have condition? | relationships | `.filter(conditions__name="Trusts").exists()` |
| What modifier from distinctions? | mechanics | `get_modifier_total(sheet, modifier_target)` |
| Full modifier breakdown? | mechanics | `get_modifier_breakdown(sheet, modifier_target)` |
| Is content visible to player? | consent | `content.is_visible_to(tenure)` |
| Resolve a challenge | mechanics | `resolve_challenge(character, instance, approach, source)` |

**Established prerequisite pattern:** `AbstractClassLevelRequirement.is_met_by_character(character) -> tuple[bool, str]` in progression — extend this for new prerequisite types.

**Complete gate example:** `CodexTeachingOffer.can_accept()` in `src/world/codex/models.py` — checks identity, knowledge state, prerequisites, and AP cost in sequence.

## Quick Reference: Common Tasks

| Task | System | Entry Point |
|------|--------|-------------|
| Check character's trait value | traits | `character.traits.get_trait_value(trait_name)` |
| Get character's dominant affinity | magic | `character.aura.dominant_affinity` |
| Check if character has a gift | magic | `CharacterGift.objects.filter(character=char, gift__name=name).exists()` |
| Get character's skills | skills | `CharacterTraitValue.objects.filter(character=sheet, trait__trait_type=TraitType.SKILL)` |
| Get character's distinctions | distinctions | `CharacterDistinction.objects.filter(character=char)` |
| Check mutual exclusion | distinctions | `distinction.get_mutually_exclusive()` |
| Apply a condition | conditions | `apply_condition(target, condition_template, severity=2)` |
| Process round damage | conditions | `process_round_start(target)`, `process_round_end(target)` |
| Get character's goal points | goals | `CharacterGoal.objects.filter(character=char)` |
| Get goal bonus for domain | goals | `get_goal_bonus(character_sheet, "Standing")` |
| Spend action points | action_points | `ActionPointPool.get_or_create_for_character(char).spend(cost)` |
| Check character knowledge | codex | `CharacterCodexKnowledge.objects.filter(character=char, entry__name=name).exists()` |
| Get organization membership | societies | `OrganizationMembership.objects.filter(guise=guise)` |
| Get reputation tier | societies | `SocietyReputation.objects.get(guise=guise, society=society).get_tier()` |
| Get species stat bonuses | species | `species.get_stat_bonuses_dict()` |
| Get character's unlocks | progression | `CharacterUnlock.objects.filter(character=char)` |
| Get available unlocks | progression | `get_available_unlocks_for_character(character)` |
| Sum modifiers for target | mechanics | `get_modifier_total(sheet, modifier_target)` |
| Full modifier breakdown | mechanics | `get_modifier_breakdown(sheet, modifier_target)` |
| Get area ancestry | areas | `get_ancestry(area)` |
| Get rooms in area | areas | `get_rooms_in_area(area)` |
| Spawn instanced room | instances | `spawn_instanced_room(name, desc, owner, return_loc)` |
| Complete instanced room | instances | `complete_instanced_room(room)` |
| Resolve challenge action | mechanics | `resolve_challenge(character, instance, approach, source)` |
| Standalone roll + consequences | checks | `select_consequence(char, check_type, diff, pool)` + `apply_resolution(pending, ctx)` |
| Get runtime properties on object | mechanics | `ObjectProperty.objects.filter(object=obj)` |

---

## Adding New Systems

When adding a new system, create a doc at `docs/systems/<system>.md` following the template in [magic.md](magic.md), then add an entry to this index.
