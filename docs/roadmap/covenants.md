# Covenants

**Status:** in-progress (Slice A entity + membership FK + engagement context shipped; Slice B RitualSession primitive + formation ritual + engagement UI shipped; Slice D covenant progression + Story integration shipped; Slice E Battle covenants + Durance×Battle combat-precedence shipped; Slice F covenant rites shipped including role-aware level-banded severity-scaling stat packages (#753); per-role powers (#751: tier-0 passive capability application surface + per-(role,resonance) `ThreadPullEffect` catalog) shipped; rite stat-buffs now flow into checks (#783); battle/group-ability/role-power/promotion frontend (#518) shipped; covenant rank passive bonus (#762: authored `CovenantLevelBonus` config, engagement-gated, level-scaled, derive-on-read via `covenant_level_bonus` in the modifier pipeline) shipped; exit lifecycle — voluntary leave + leader-gated kick + below-2 auto-dissolve, soft-only (#519) — shipped; Slice G use-based COVENANT_ROLE anchor cap (#517: additive legend-earned-in-role + time-held-in-role on top of the covenant-level floor, derive-on-read, no migration) shipped; the Slice G use-based weave gate still post-MVP; rank ladder — `CovenantRank` per-covenant authority tier, two-axis `CovenantRole`/`CovenantRank` model, rank management services, `CovenantRankViewSet` API, rank-ladder UI (#1027) — shipped; covenant-role armor-soak gate — compatible→additive, incompatible→`max(physical, resonant pool)`, level-scaled; #1174 — shipped; resonance sub-role runtime resolution (derive-on-read via `resolve_effective_role` + `fire_subrole_discoveries` discovery beat; `discovery_achievement`/`codex_entry` FKs on sub-role `CovenantRole`; `anchor_role` API field; #1277) — shipped; telnet membership lifecycle — `CmdCovenant` (`covenant engage/disengage/leave/kick/rank/transfer/standdown`), seven `action.run()` REGISTRY Actions in `actions/definitions/covenants.py`, `world.covenants.selectors` shared by Actions + viewsets, covenant induction + banner-call rise via `CmdRitual` adapter registry (`commands/ritual_adapters.py` — `CovenantInductionAdapter` + `BannerCallAdapter`) (#1346) — shipped; combat-identity blend — `CovenantRole.archetype` single-enum replaced by `sword_weight`/`shield_weight`/`crown_weight` (sum to 1 on primaries, sub-roles delegate via `blend_weight_for`), `CovenantRoleActionScaling` replacing `ArchetypeActionScaling` (since removed by #4783: vows scale maneuvers through `VowStatScaling` rows on maneuver-effect targets), always-on `covenant_role_blend_power_term` baseline cast power term — Layer 1 of ADR-0149's four-layer vow-power model (#2529) — shipped; per-vow finer technique specialty — `CovenantRoleTechniqueSpecialty` (NK `(covenant_role, function)`, valid on primaries AND sub-roles, sub-role rows ADD) + always-on `covenant_role_specialty_power_term`, keyed on the shared code-defined `magic.TechniqueFunction` vocabulary also consumed by Layer 4's situational perks — Layer 2 of ADR-0149 (#2443) — shipped; defense styles + gear substitution — `DefenseStyle` (GEAR_SOAK/EVASION/BARRIER) + per-role `CovenantRoleDefenseProfile.gear_additive_tenths`, `gear_additive_fraction` scaling the compatible-armor bucket once at the #1174 soak seam, `VowGearScaling` removed (subsumed by the profile fraction) — Layer 3 of ADR-0149 (#2533) — shipped; the profile table and `GearArchetypeCompatibility` were then retired in favor of the character's combat style (#4975, slice 3 of #4844, ADR-4975); Layer 4 slice 1 of 3 — the deterministic situational-perk machinery: code-defined `Situation` library + evaluator registry, `VowSituationalPerk`/`VowSituationalPerkSituation`/`VowSituationalPerkRung` authoring models, `POWER_BONUS`/`CHECK_BONUS` delivery, and the dual-dispatch (WS + telnet) announce presentation contract — ADR-0151 (#2536) — shipped; Layer 4 slice 2 of 3 — outcome guarantees: `VowSituationalPerk.floor_success_level` (authored, canonical −10..+10 scale, `TIER_FLOOR`-only), the centralized `world.checks.constants.BOTCH_SUCCESS_LEVEL_MAX` botch boundary, multi-kind `applicable_perks(effect_kind=tuple[...])`, and `TIER_FLOOR`/`BOTCH_IMMUNITY` wired into `perform_check`'s outcome resolution (`_apply_outcome_guarantees`, both the rolled and test-rig forced paths) — absolute (never thread-scaled), ungated, announce-on-bind-only — plus the covenant-mate reversal (ally `COVENANT_ALLIES`/`WHOLE_GROUP` group-perks now scope on membership + co-presence, the mate's own `engaged` flag is irrelevant — no death-spiral) — ADR-0152 (#2536) — shipped; Layer 4 slice 3 of 3 — Court/Battle situation scoping + dormant-vow messaging: three `VowSituationalPerk` scope columns (`mission_category`/`mission_template`/`battle_action_kind`) + `perk_scope_matches` (AND semantics, per-`effect_kind` `clean()` gates); `situation_ctx` threaded into all six mission `perform_check` sites (`world.missions.services._situation.mission_situation_ctx`) and every Battle warfare-roll check/cast (`world.battles.resolution._battle_situation_ctx`); five new `Situation` values — `CHAMPION_DUEL` (`CombatEncounter.is_champion_duel`, stamped by `open_champion_duel`), `COMBAT_OPENED_FROM_PARLEY`/`AMBUSH_UNDERWAY` (`CombatEncounter.opened_from_parley`, stamped by `seed_or_feed_encounter_from_cast` on CREATE only, both v1 approximations), `ALLY_INTERCEPTED_FOR_ME` (declared-guard INTERPOSE semantics), `ATTACKER_AFFINITY` (authored `CombatOpponent.affinity` then `CharacterAura` fallback); the defense-side seam — `SituationContext.attacker` threaded through `applicable_perks`/`_PerkResolver` and `resolve_npc_attack`, making CHECK_BONUS/TIER_FLOOR/BOTCH_IMMUNITY perks live on defense rolls for the first time; and dormant-vow messaging (ruling 2's "loud OFF state" — `dormant_perk_firings`/`announce_dormant_perks`, holder-only WHISPER + telnet, wired into all three fired-perk seams) — ADR-0153 (#2536) — shipped. **Layer 4 (four-layer vow-power model, ADR-0149) is complete; #2536 closed.** #2623 follow-up (ADR-0154) parameterized the situation library: `SituationRequirementMixin`'s four typed columns (`threshold_percent`/`count_threshold`/`affinity`/`origin_side`, no JSON — ADR-0007) shared by `VowSituationalPerkSituation` AND `VowSituationalPerkRung`, a per-situation `SITUATION_PARAM_SPECS` allowed/required contract enforced by `clean()`, the Abyssal-only attacker-typing situation renamed to `ATTACKER_AFFINITY` and made authorable against any affinity row, and `CombatEncounter.initiated_by_pc_side` (nullable — recorded honestly, no NPC-initiated encounter-creation path exists yet) feeding `origin_side`-gated `AMBUSH_UNDERWAY`/`COMBAT_OPENED_FROM_PARLEY` perks — shipped; all 14 pre-#2623 situation rows behave byte-identically (parameterless = each family's parameterless default). #2646 follow-up added `ON_CHOSEN_GROUND` (15th situation): `room_features.PreparedGround` (OneToOne `prepared_by` — one active prepared ground per character, re-preparing elsewhere MOVES it) recorded by `record_ground_preparation_from_cast`, a rider ("the vow never hands you a new verb") on an out-of-combat standalone cast of a PERCEPTION-tagged technique gated on a new `CovenantRole.prepares_ground` data-authored flag; `world.combat.chosen_ground.compute_on_chosen_ground` stamps the new `CombatEncounter.on_chosen_ground` at CREATE time in the three PC-vs-NPC encounter-creation seams (`seed_or_feed_encounter_from_cast`, `create_lethal_duel`, `open_place_encounter`; `create_pvp_duel` deliberately unstamped) — shipped.) The Sphinx of Black Quartz (#2640, ADR-0157) — read-only, never-gating vow-suitability oracle: `world.covenants.sphinx.judge_vow` (three-tier `SphinxTier.TAKES`/`DORMANT`/`NOT_YET` verdict re-running the kit∩demand join as a report, code-defined `SITUATION_CREATOR_FUNCTIONS` reverse-provenance mapping, bounded shopping list) + `audit_vow_coverage` (staff coverage-audit instrument, `_sphinx/` admin page) + `GET /api/covenants/roles/sphinx/?role=` + the `sphinx <vow name>` telnet command — shipped. Secondary covenant vows — `CharacterCovenantRole.is_secondary` (at most one engaged PRIMARY + one engaged SECONDARY per (character_sheet, covenant type), `set_engaged_membership(as_secondary=...)`, engage-time validation requiring an engaged primary of the same type + a distinct anchor role + a capped COVENANT_ROLE thread level), the four-layer split (Layers 1/3 strictly primary-only via `currently_engaged_primary_roles()`; Layers 2/4 read both standings and scale a secondary-sourced contribution by the new `SecondaryVowConfig.potency_tenths` dial, seeded ×0.6), depth-stays-primary-only (a secondary resolves at its anchor role only — no sub-role graduation, no deep rungs), and secondary-sourced `TIER_FLOOR` guarantees binding one tier weaker (`BOTCH_IMMUNITY` unweakened) — ADR-0159 (#2641) — shipped. The Insight — the Know need's once-per-fight ace, distinct from Layer 4's always-deterministic perks: `InsightTableEntry` (NK `["name"]`, lore-repo content, never seeded in arxii) is a curated weighted-random table of large, narrowly-scoped, ONE-ROUND conditions (never instant-win, enforced editorially by curation); `CovenantRole.grants_insight` is the rider flag (rides an engaged parent role too); `CombatParticipant.insight_used` is the once-per-encounter stamp; `world.covenants.insight.maybe_produce_insight` fires when an engaged `grants_insight` role's PERCEPTION-tagged technique cast resolves in combat, resolving SELF/ALLY/TEAM targets and announcing on both the web broadcast and telnet channels — #2645 — shipped. Minor covenant membership + attrition-dissolve removal + covenant treasury (#2992, ADR-0213) — `CharacterCovenantRole.standing` (`MembershipStanding.CORE`/`MINOR`), a guest tier riding the secondary-vow lane (#2641, ADR-0159) rather than a parallel model: MINOR is DURANCE-only, engages the secondary lane only (with a solo-secondary waiver — no engaged primary required), bypasses the level-band join gate, and transitions via `swear_core`/`step_back_to_minor`; the auto-engage trigger gained a second, independent pass filling the vacant secondary lane from MINOR-standing memberships; the attrition auto-dissolve (below-2 active members) is REMOVED — `leave_covenant`/`kick_member` never dissolve, only formation still enforces the two-founder floor (ADR-0042 amended); and a Covenant Treasury (`world.covenants.treasury`, wiring the existing `OrganizationTreasury`) — open deposits, rank-gated withdrawals (`spend_rank_max`), telnet `covenant deposit/withdraw`, and a web `TreasuryPanel` — shipped. A fourth perk scope column, `VowSituationalPerk.roll_kind` (admin "Applies to": "Any roll" / "Attack rolls"), limits a check-bonus perk to one boost per attack on an opponent (a Strike's hit roll, an attack technique's roll, an enchanted Strike's technique roll), never a dodge or defense roll — ADR-5092 (#5092) — shipped.
**Depends on:** Magic (Threads, Rituals), Combat (uses speed_rank), Items (gear archetype compatibility), Character Sheets

## Overview

Covenants are magically-empowered oaths — blood rituals that enshrine each
participant's role and bind them to a shared goal. Every covenant has a sworn
objective that all members commit to achieving together. The magic is real: the
oath grants power, and the roles shape how that power manifests.

This domain owns the Covenant entity, character memberships (with engagement
context), role definitions, gear compatibility, combat speed integration, and
(#1027) the rank ladder that provides per-covenant administrative authority.
Slice A landed the foundational entity + membership FK + engagement gating in
the modifier pipeline and Thread pull eligibility. Later slices added the
formation ritual, progression, group abilities/rites, the exit lifecycle (#519
— voluntary leave and rank-gated kick, both soft; the below-2 auto-dissolution
half of #519 was REMOVED by #2992, ADR-0042 amendment — see "Covenant Exit
Lifecycle" below), and the two-axis authority model (#1027 — `CovenantRole` for
power, `CovenantRank` for administrative authority; see "Two Orthogonal
Authority Axes" below).

## Key Design Points

### Covenant Types

- **Covenant of the Durance** — The foundational type. An adventuring party
  swears to support each other as they pursue the Durance (their overarching
  story of magical discovery). Long-lived, deeply personal, built around
  relationship bonds.
- **Covenant of Battle** — Formed for a specific war or battle scene. Assigns
  war roles that empower participants for large-scale conflict. Shorter-lived,
  can stack with a character's existing Durance covenant. Dissolved when the
  battle ends or objective is achieved.
- **Other types TBD** — The covenant framework should support different oath
  types with different durations, goals, and role sets (investigation,
  vengeance, trade pact — anywhere a sworn magical oath with defined roles
  makes narrative sense).

The `CovenantType` `TextChoices` enum (`world.covenants.constants`) currently
ships `DURANCE` and `BATTLE`.

### Covenants Are Group-Only

A covenant cannot be founded with a single character. Formation requires at
least two distinct character sheets, each with a role, supplied as the
initial set of founder memberships. The entire point of the system is to
require collaborative play to be significant — there will never, ever be a
"solo" covenant.

`create_covenant(*, founders: Sequence[CovenantFounder])` enforces this at
the service layer with typed exceptions (`InsufficientFoundersError`,
`DuplicateFounderError`). The Slice B `CovenantFormationRitualFactory` gates
participant selection so the API layer never receives fewer than two founders.
**Formation is the only place the two-founder floor is enforced.** Active
membership dropping below 2 (or to zero) no longer auto-dissolves the covenant
— that attrition rule was removed by #2992 (ADR-0042 amendment) — see the
"Covenant Exit Lifecycle (#519)" design decision below.

### Membership is Non-Exclusive

While each individual covenant has ≥2 members, an individual character can
be an active member of multiple covenants simultaneously — including
multiple Durance covenants, plus a Battle covenant. This is a deliberate
design call (Slice A §3.1) so the social structure stays resilient to
varying player activity: an active player naturally supports several groups
as "primary" in some, "supporting" in others, without having to leave any.

The active-uniqueness DB constraint enforces "at most one active role per
character per covenant" — *not* "per character per covenant_type" and *not*
"per character per role". Same role across two covenants (Vanguard of A +
Vanguard of B) is permitted; that's two distinct memberships, not a conflict.

"Primary covenant" as a player-declared designation is **future** work
(probably a boolean on membership with a partial unique, or an FK on
`CharacterSheet`). It is not the same concept as membership uniqueness.

### Engagement (Runtime Context)

`CharacterCovenantRole.engaged` is a per-row boolean indicating the character
is currently *fulfilling* this role for this covenant. **At most one engaged
active row per (character, covenant_type)** — i.e., a character can be engaged
with at most one Durance covenant AND at most one Battle covenant
simultaneously. Cross-type stacking is additive; same-type engagement is
mutually exclusive.

The invariant lives at the service layer (`set_engaged_membership` un-engages
any same-type row before engaging the target) plus a `clean()` validator on
the model. There is no DB-level CHECK or partial unique on the engagement
flag — Postgres can't put a partial-index WHERE on a joined column
(`covenant.covenant_type` lives on the related Covenant row), and
denormalizing the type onto the membership row would violate the project's
"avoid denormalization" rule.

**Surfaces gated by engagement** (Slice A):
- Modifier pipeline (`covenant_role_bonus`) iterates `currently_engaged_roles`
  and SUMs contributions across engaged roles (additive across types).
- COVENANT_ROLE Thread pull eligibility (`_anchor_in_action`) checks
  ANY-match against engaged memberships; mismatch raises
  `CovenantRoleNotEngagedError`.
- Combat speed_rank stays encounter-scoped via `CombatParticipant.covenant_role`
  (set at combat setup). Slice E implemented combat-side precedence:
  `precedence_role_for_combat` returns the engaged Battle role over the Durance
  role whenever both are active — Battle wins unconditionally (no war-context
  flag). This is set as the default in combat `add_participant`/`join_encounter`.

**Surfaces NOT gated by engagement** (persistent character properties):
- Thread anchor cap — additive (Slice G / #517): `max(covenant.level across all
  CCR rows for this role) × ANCHOR_CAP_COVENANT_LEVEL_MULTIPLIER` (covenant floor)
  `+ legend_earned_in_role // ANCHOR_CAP_COVENANT_LEGEND_DIVISOR
  + days_held_in_role // ANCHOR_CAP_COVENANT_DAYS_DIVISOR` (personal investment).
- Thread weave gate — `has_ever_held(role)`.

Auto-set via scene context is wired in Slice B: `evaluate_scene_engagement`
fires on every change of room (`settle_vows`, which `Character.at_post_move` calls), at
`ensure_scene_for_location` and at `_ensure_scene_participation`. Manual engage/disengage
endpoints also landed in Slice B. Mission-driven engagement is post-MVP.

### Foundational Role Archetypes (for Durance covenants)

Three axes capture combat identity — **Sword** (offense), **Shield** (defense), **Crown**
(support). As of #2529 (ADR-0149) a role does not pick exactly one of these; it carries a
`sword_weight`/`shield_weight`/`crown_weight` blend (summing to 1 on primary roles) so a
role can be meaningfully hybrid. As the covenant or members level up, specialized
sub-roles unlock within a role's blend (e.g., Vanguard, Sentinel, Arbiter) — sub-roles
carry no weights of their own and delegate to their parent's blend via
`blend_weight_for(axis)`. Battle covenants and other types may have their own role sets.
Specific role names are authored content (`CovenantRole` rows).

### Combat Integration

- `CovenantRole.speed_rank` drives combat resolution order. Lower is faster.
  Combat reads the role directly from the per-character `CharacterCovenantRole`
  assignment — speed is **never denormalized** onto combat participants.
- Characters with no role default to `NO_ROLE_SPEED_RANK = 20` (slowest). NPCs
  default to `~rank 15`.
- See `docs/roadmap/combat.md` for the full combat resolution pipeline.

### Gear × Role Compatibility (Spec D §4.4, #985, #1174, #2533)

Gear compatibility governs two distinct seams:

**Weapon damage** (`_weapon_augmented_budget`, #985): per-slot marginal blend.
Compatible slot adds `role_bonus`; incompatible slot adds `max(0, role_bonus - gear_stat)`.
Routes through `get_modifier_total` → `covenant_role_bonus`.

**Armor soak** (`armor_soak._worn_soak`, #1174; read through `equipped_armor_soak` as part of the defender's toughness since #5424): whole-character pool blend.
Worn armor is split into compatible vs incompatible buckets. The *resonant soak pool* =
facet + `covenant_role_base_total` + covenant-level (`covenant_level_bonus`) + mantle +
motif-style (role base × character level, summed once per character, not per slot). Final soak:

    compat_soak = compat_soak * armor_share_tenths // 10
    incompat_soak = incompat_soak * armor_share_tenths // 10
    soak = compat_soak + max(incompat_soak, resonant)

Compatible armor's physical soak adds directly to the final total; incompatible armor competes
with the resonant pool via `max` — at low levels physical armor wins; at higher levels
the resonant pool overtakes it. Durability wears only on armor whose physical soak
contributed. Compatibility comes from the character's combat style (#4975, ADR-4975): a
weapon or armor kind is compatible when the style lists the kind (`CombatStyleGear`) and the
held vow (`compatible_roles`, a sub-role by its anchor); clothing, jewelry and every other
kind are always compatible (owner ruling 2026-11-02, no style can forbid them); with no style
no weapon or armor kind is. `StyleGearReach` (`world.covenants.style_fit.style_gear_reach`)
reads the style once per walk.

**Defense style and armor share** (#2533, ADR-0149 Layer 3; moved onto the combat style by
#4975): the character's `CombatStyle` authors a `DefenseStyle` (GEAR_SOAK/EVASION/BARRIER)
and an `armor_share_tenths` (default 10 = all armor counts) that scales BOTH armor buckets
once, before the blend above. A character with no style has no defense style and all armor
counts. A style whose defense is not armor can author a lower share so its own defense
substitutes for gear. The per-vow `CovenantRoleDefenseProfile` and
`gear_additive_fraction` this layer first shipped are removed, and `VowGearScaling`, the
per-(gear_archetype, role_archetype) multiplier this layer was originally slated to use, went
before them.

Not built: a cap on how much mitigation worn sources give per style (additive-source tuning).
An open idea, no commitment.

### Magic Integration: COVENANT_ROLE Thread Anchors

`world.magic.constants.TargetKind` includes `COVENANT_ROLE`. Characters can
weave Threads anchored on a `CovenantRole` and invest resonance in them.

- **Weave gate:** the character must have **ever held the role** (active or
  ended) in any covenant. `CharacterCovenantRoleHandler.has_ever_held(role)`
  enforces this. Violations raise `CovenantRoleNeverHeldError`.
- **Anchor cap formula** (Slice G / #517): additive — `max(covenant.level
  across the character's all-time CharacterCovenantRole rows for this role) ×
  ANCHOR_CAP_COVENANT_LEVEL_MULTIPLIER` (covenant floor, the prior Slice A
  behaviour) `+ legend_earned_in_role // ANCHOR_CAP_COVENANT_LEGEND_DIVISOR
  + days_held_in_role // ANCHOR_CAP_COVENANT_DAYS_DIVISOR` (personal investment).
  Cap is a persistent character property — independent of current engagement.
  Derive-on-read; the personal terms are 0 for a fresh holder, so the covenant
  floor preserves the original behaviour.
- **Pull eligibility** (Slice A §3.6): COVENANT_ROLE Thread pull effects fire
  only when the character is currently engaged with a covenant where they
  hold the anchored role. Mismatch raises `CovenantRoleNotEngagedError`
  (subclass of `InvalidImbueAmount`). Out-of-context, the Thread is dormant.
- **Court regard modulation (#1831) — SHIPPED.** For Court (`COVENANT_ROLE`)
  threads specifically, a pull's numeric payload can additionally be empowered
  by the covenant leader's signed `NpcRegard` (#1717) for the pull's live
  target: `court_regard_modulation` (`world/magic/services/pull_modulation_court.py`)
  resolves the leader's persona for the servant's engaged Court membership
  anchored on the thread, reads their regard for the target, and empowers the
  pull when the effect row's `ThreadPullEffect.regard_polarity` matches the
  regard's sign (OFFENSIVE ⇔ disfavored target, PROTECTIVE ⇔ favored target,
  NEUTRAL ⇔ either). This rides the magic app's target-aware pull seam
  (`apply_target_modulation`, dispatched on `thread.target_kind`) — see
  `docs/systems/magic.md` for the full mechanism. The combat-UI picker flags a
  Court thread `COURT_LEADER_NO_STAKE` when no candidate effect would ever be
  empowered against the chosen target.

### Constraints (cross-cutting)

- One active role per character per covenant (enforced via partial unique
  constraint `covenants_one_active_role_per_covenant`). The same role can be
  active across multiple covenants — that's two memberships.
- "Roles unique within a covenant" (no two members hold the same role) is
  *not* a Slice A constraint and is unlikely to be added: Slice A intentionally
  permits non-exclusive memberships, including multiple members holding the
  same role within one covenant.
- Covenant bonds will function like enhanced Threads with shared resonance.
- Covenant role influences which techniques are empowered during group content.
- Covenant-level progression unlocks group abilities.
- Battle covenants stack with Durance covenants — a character can be engaged
  with both simultaneously, and their role bonuses sum additively.

## What Exists

### Data Layer (`src/world/covenants/`)

- **Models:**
  - `Covenant` — the social/magical structure (Slice A). Fields: `name`,
    `covenant_type`, `level` (default 1; Slice D drives growth),
    `sworn_objective` (TextField; intentionally free-text — see "Durable
    Design Decision: Sworn Objective" below), `formed_at`, `dissolved_at`.
    SharedMemoryModel.
  - `CovenantRole` — staff-authored lookup (SharedMemoryModel) with
    `name`, `slug`, `covenant_type`, `sword_weight`/`shield_weight`/`crown_weight`
    (combat-identity blend, #2529, ADR-0149), `speed_rank`, `description`.
    Unique `(covenant_type, name)`.
  - `CharacterCovenantRole` — per-character membership row.
    `character_sheet`, `covenant` FK (PROTECT, related_name=`memberships`),
    `covenant_role`, `engaged` boolean, `joined_at`/`left_at`. Partial
    unique constraint `covenants_one_active_role_per_covenant` on
    `(character_sheet, covenant)` where `left_at IS NULL`. `clean()`
    enforces engagement invariants.
  - `GearArchetypeCompatibility` — **removed in #4975** (was an existence-only join of
    CovenantRole x `world.items.constants.GearArchetype`). Compatibility is read from the
    character's combat style; the marginal blend for incompatible gear (§5.6, #985) is
    unchanged.
  - `CovenantRoleBonus` (#985) — authored config: FK `covenant_role`, FK
    `modifier_target` (`mechanics.ModifierTarget`), `bonus_per_level`
    SmallInt, unique per (role, target). `role_base_bonus_for_target(role,
    target, char_level)` returns `char_level × bonus_per_level`; no row → 0.
    Admin-registered. Default authoring empty → no live numeric effect until
    staff author rows.
  - `CovenantRank` (#1027) — per-covenant administrative authority tier
    (the rank ladder). Fields: `covenant` FK (CASCADE, `related_name="ranks"`),
    `name` (max 60, player-chosen), `tier` (PositiveInt; lower = higher
    authority, 1 = top), `description` (optional flavor text),
    `can_invite` bool, `can_kick` bool, `can_manage_ranks` bool. Unique
    `(covenant, tier)` and `(covenant, name)` enforced by DB constraints.
    `Meta.ordering = ["covenant", "tier"]`. See "Two Orthogonal Authority
    Axes" above for the full model contract.

- **Constants** (`world.covenants.constants`): `CovenantType` (DURANCE,
  BATTLE), `RoleArchetype` (SWORD, SHIELD, CROWN).

- **Service functions** (`world.covenants.services`):
  - **Lifecycle (Slice A):**
    - `create_covenant(...)` — atomically creates a covenant + founder
      membership.
    - `add_member(...)` — creates a new active membership.
    - `change_role(...)` — closes old membership, creates new one in same
      covenant.
    - `dissolve_covenant(...)` — idempotent; ends all active memberships
      and stamps `dissolved_at`.
    - `assign_covenant_role(*, character_sheet, covenant, covenant_role)` —
      creates a new active membership row, invalidates handler cache.
    - `end_covenant_role(*, assignment)` — un-engages and sets `left_at`,
      idempotent, invalidates cache.
  - **Engagement (Slice A):**
    - `set_engaged_membership(*, membership)` — atomically un-engages
      same-type rows, then engages target. Cross-type independent.
    - `clear_engaged_membership(*, membership)` — idempotent un-engage.
    - `clear_engaged_for_type(*, character_sheet, covenant_type)` —
      bulk un-engage by type.
  - `style_gear_reach(character).allows(role, archetype)` (`world.covenants.style_fit`, #4975)
    — reads the character's combat style (clothing and jewelry always; weapon and armor kinds
    need the style's kind and vow).
  - **Rank ladder (#1027):** all require `actor.rank.can_manage_ranks=True`;
    raise `NotAuthorizedToManageRanksError` otherwise. The lock-out invariant
    (`_assert_keeps_a_manager`) is applied atomically inside each operation.
    - `create_rank(*, covenant, actor, name, tier, can_invite, can_kick, can_manage_ranks)`
    - `set_rank_capabilities(*, rank, actor, name, **flags)` — raises
      `LastManagerRankError` if the change would leave no active manager.
    - `reorder_ranks(*, covenant, actor, ordered_rank_ids)` — atomically
      rewrites tier values to match the supplied ordering.
    - `delete_rank(*, rank, actor, reassign_to)` — moves affected memberships
      to `reassign_to` before deletion; raises `CrossCovenantRankError` if
      `reassign_to` belongs to a different covenant, `LastManagerRankError` if
      deletion would remove the last manager seat.
    - `assign_rank(*, membership, actor, rank)` — promotes/demotes a member.
    - `transfer_top(*, covenant, actor, new_top_membership)` — moves tier=1
      rank to a different member.

- **Cached handler** (`world.covenants.handlers.CharacterCovenantRoleHandler`,
  attached as `character.covenant_roles`):
  - `has_ever_held(role)` — enforces the COVENANT_ROLE thread weave gate
    (covers all-time rows, any covenant).
  - `currently_held_role_in(covenant)` — active role in the specified
    covenant, or None.
  - `currently_engaged_roles()` — list of roles where `engaged AND
    left_at IS None`.
  - `max_covenant_level_for_role(role)` — drives the COVENANT_ROLE
    anchor cap formula. Includes historical rows.
  - `invalidate()` — called by mutator services.

- **Typed exceptions** (`world.covenants.exceptions`):
  - `CovenantError` (base, with `user_message` and `SAFE_MESSAGES` allowlist).
  - `CovenantRoleNeverHeldError` — raised by Thread weaving.
  - `CannotKickEqualOrHigherRankError` (#1027) — actor's tier is not strictly
    lower than target's tier.
  - `NotAuthorizedToKickError` (#1027) — actor's rank lacks `can_kick`.
  - `NotAuthorizedToManageRanksError` (#1027) — actor's rank lacks
    `can_manage_ranks`.
  - `LastManagerRankError` (#1027) — proposed change would leave the covenant
    with zero active members who can manage ranks.
  - `CrossCovenantRankError` (#1027) — rank and membership belong to different
    covenants.
  - `CannotKickSelfError` — self-kick attempt.
  - `IncompleteRankReorderError` (#1027) — `ordered_rank_ids` does not cover all
    covenant ranks.
  - `CannotTransferToDepartedMemberError` (#1027) — attempted to transfer top rank
    to a departed member.

- **REST API** (`/api/covenants/`):
  - `GET /covenants/` — `CovenantViewSet` (read-only). Non-staff scoped to
    covenants where the user has an active membership; staff see all.
    FilterSet: `covenant_type`, `is_active`. Detail endpoint exposes
    `member_count` + `is_active`.
  - `GET /character-roles/` — `CharacterCovenantRoleViewSet` (read-only).
    Non-staff scoped to character sheets the user currently plays via the
    active RosterTenure chain. Staff see all. Serializer exposes
    `covenant` (PK), `engaged`, nested `rank`, and `viewer_capabilities`
    block (`can_invite`/`can_kick`/`can_manage_ranks` for the requesting
    user's own active membership).
  - `GET /gear-compatibilities/` — **removed in #4975** with the table it listed.
  - Engage/disengage actions + `RitualSessionViewSet` landed in Slice B.
    Voluntary leave + rank-gated kick landed in #519 (originally paired with a
    below-2 auto-dissolve, REMOVED by #2992 — ADR-0042 amendment); kick
    re-gated on `CovenantRank` capability + tier precedence in #1027 (see "Two
    Orthogonal Authority Axes" above). Deposit/withdraw against the covenant
    treasury (`deposit_covenant_funds`/`withdraw_covenant_funds`) landed in
    #2992.
  - `CovenantRankViewSet` (#1027) at `/api/covenants/ranks/`:
    - `GET/POST /ranks/` — list / create (create requires `can_manage_ranks`).
    - `GET/PATCH/DELETE /ranks/{pk}/` — retrieve / partial-update / delete
      (write requires `can_manage_ranks`).
    - `POST /ranks/reorder/` — bulk tier reorder.
    - `POST /ranks/{pk}/assign-member/` — assign a member to this rank.
    - `POST /ranks/{pk}/transfer-top/` — move the top rank to a member.

- **Selectors** (`world.covenants.selectors`):
  - `resolve_actor_membership(*, covenant, character_sheets, capability=None)` — first
    active membership in `covenant` among `character_sheets` carrying `capability` (a rank
    flag: `can_kick` or `can_manage_ranks`), or any active membership when `None`. Shared by
    the covenant viewsets and the Actions (one copy, not two).
  - `get_active_memberships(*, character_sheet)` — all active (`left_at IS NULL`) memberships
    with `covenant`, `rank`, and `covenant_role` pre-fetched.

- **Telnet Actions** (`actions/definitions/covenants.py`, #1346) — seven REGISTRY Actions,
  all `target_type=SELF`, thin wrappers over `world.covenants.services`. `CovenantError`
  subclasses surface as `ActionResult(success=False, message=exc.user_message)`:
  | Class | Key |
  |---|---|
  | `EngageCovenantMembershipAction` | `engage_covenant_membership` |
  | `DisengageCovenantMembershipAction` | `disengage_covenant_membership` |
  | `LeaveCovenantAction` | `leave_covenant` |
  | `KickCovenantMemberAction` | `kick_covenant_member` |
  | `AssignCovenantRankAction` | `assign_covenant_rank` |
  | `TransferTopRankAction` | `transfer_covenant_top_rank` |
  | `StandDownBattleCovenantAction` | `stand_down_battle_covenant` |

- **Telnet Command** (`commands/covenant.py`, #1346) — `CmdCovenant` (`covenant`) routes a
  leading subverb to the Action above via `action.run()`. Namespaced to avoid bare-key
  collisions (mirrors `CmdCombat`/`CmdDuel`). Bare `covenant`/`covenant list` renders the
  caller's memberships.

- **Ritual adapters** (`commands/ritual_adapters.py`, #1346) — per-ritual draft/join adapter
  registry keyed on `ritual.service_function_path`. Adapters translate flat `key=value` tokens
  from `CmdRitual._handle_draft`/`_handle_join` into typed `DraftParse`/`JoinParse` structures:
  - `CovenantInductionAdapter` — `covenant=<name>` on draft → COVENANT session reference;
    `role=<name>` on join → COVENANT_ROLE participant reference. Wired to
    `"world.covenants.services.induct_member_via_session"`.
  - `BannerCallAdapter` — `covenant=<name>` on draft → COVENANT session reference; no join
    tokens. Wired to `"world.covenants.services.rise_battle_covenant_via_session"`.
  - `SoulTetherAdapter` (pre-existing, moved here from inline CmdRitual) — `role=` /
    `resonance=` / `writeup=`.
  - `RitualDraftAdapter` (base no-op) — returned for unregistered rituals; preserves
    prior behavior for plain SINGLE_ACTOR rituals.

- **Tests** (`world/covenants/tests/`): exceptions, handler caching,
  models (incl. `Covenant` model + constraint + clean tests),
  services (incl. lifecycle + engagement), views (incl. `Covenant`
  endpoints + serializer exposure).

### Cross-App Integration

- **Magic** (`world.magic`):
  - `Thread.target_covenant_role` typed FK + `COVENANT_ROLE` `TargetKind`.
  - Anchor cap formula (Slice A): `max_covenant_level_for_role(role) × 10`
    in `compute_anchor_cap`. Reads from membership covenant.level; cap
    persists across engagement changes.
  - Thread weaving validates `has_ever_held(role)` before allowing weave.
  - Pull eligibility (Slice A): `_anchor_in_action` ANY-matches engaged
    roles for COVENANT_ROLE Threads. Mismatch raises
    `CovenantRoleNotEngagedError(InvalidImbueAmount)`.
  - Integration tests: `test_covenant_role_thread_pipeline.py`,
    `test_pull_engagement_gate.py`,
    `test_modifier_total_no_query.py::CovenantRoleAnchorCapQueryBudgetTests`.

- **Mechanics** (`world.mechanics.services`):
  - `covenant_role_bonus(sheet, target)` (Slice A, marginal semantics #985):
    iterates `currently_engaged_roles()` × equipped items and SUMs marginal
    contributions — compatible slot: adds `role_bonus`; incompatible slot: adds
    `max(0, role_bonus - gear_stat)`. Returns 0 when no roles engaged. Stacks
    additively across covenant types (Durance + Battle).
  - `role_base_bonus_for_target(role, target, char_level)` (#985): reads
    `CovenantRoleBonus`; returns `char_level × bonus_per_level`; 0 if no row.
  - `item_mundane_stat_for_target(item, target)` (#985): returns
    `item.effective_weapon_damage` / `item.effective_armor_soak` for the seeded
    target names; 0 otherwise.

- **Items** (`world.items`):
  - `GearArchetype` enum lives in `world.items.constants`; `CombatStyleGear` keys on it (#4975).
  - `StyleGearReach.allows()` is the gate consulted by the gear×role math.

- **Combat** (`world.combat`):
  - `CombatParticipant.covenant_role` FK → `CovenantRole`.
  - Combat resolution order sorts by `speed_rank`; characters without a
    role fall back to `NO_ROLE_SPEED_RANK = 20`.
  - Combat-side precedence between Durance and Battle is implemented (Slice E):
    `precedence_role_for_combat` returns the engaged Battle role over Durance
    whenever both are active; this feeds `CombatParticipant.covenant_role` in
    `add_participant`/`join_encounter`. Modifier bonuses still stack additively.

### What Slice B Added

- **`RitualSession` primitive in `world/magic`** — multi-participant ritual
  coordination (draft/accept/decline/fire/cancel lifecycle), discriminator-M2M
  `RitualSessionReference` for typed FK references, factory-driven Ritual rows
  (no data migrations). Participation rules: `SINGLE_ACTOR`, `BILATERAL`,
  `OPEN_ENROLLMENT`. Session-level role choices propagate through `reference_kind`
  to the fired service.
- **Covenant ritual wrappers** — `create_covenant_via_session` and
  `induct_member_via_session` thin shims around Slice A services;
  `CovenantFormationRitualFactory` and `CovenantInductionRitualFactory` build the
  backing Ritual rows. **Reachability fixed in #2114** — until then these factories
  were called only from tests, so `ritual draft "Covenant Formation"` failed on a
  real server; `wire_covenant_lifecycle_rituals()` (`world.magic.factories`) now
  seeds Formation/Induction plus Call the Banners/Mentor's Vow/Renew the
  Oath/Organization Induction from `seed_magic_dev()`, reachable via the Big Button.
- **Soul Tether BILATERAL retrofit** — Soul Tether ritual factory now `BILATERAL`
  with sineater + sinner role choices; `accept_soul_tether_via_session` wrapper.
  `soul_tether_rescue` stays `SINGLE_ACTOR` (rescue inherently can't require
  consent). All `SoulTetherRole.ABYSSAL` references renamed `SINNER` everywhere
  (models, tests, services, frontend).
- **Engagement** — manual UI (POST engage/disengage endpoints with
  `can_engage_durance_membership` prerequisite check) + scene auto-engage via
  three subscription points: every change of room (`Character.at_post_move`, by way of
  `settle_vows`), `ensure_scene_for_location`, `_ensure_scene_participation`. `evaluate_scene_engagement` selects the best
  membership for the room context (most co-present covenant members).
- **API** — `RitualSessionViewSet` at `/api/magic/rituals/sessions/` with
  list/detail/draft/accept/decline/fire/cancel actions; engage/disengage actions
  on `CharacterCovenantRoleViewSet`.
- **Frontend** — `RitualSessionInboxPage`, `RitualSessionDetailPage`,
  `RitualSessionDraftDialog`, `RitualSessionResponseDialog`; new field types
  (`covenant_picker`, `covenant_role_picker`, `soul_tether_role_picker`);
  `CovenantsListPage`, `CovenantDetailPage`; inbox notification badge in header.

### Durable Design Decision: Covenant Exit Lifecycle (#519)

The covenant exit lifecycle now exists (issue #519 was the dedicated design
session the earlier "languish" constraint reserved this for). All exits are
**soft** — nothing is ever hard-deleted, so a covenant persists inactive and is
resurrectable:

- **Voluntary leave** — `leave_covenant` ends the calling member's active
  membership (stamps `left_at`); the membership row is retained for history.
- **Rank-gated kick** — `kick_member` lets a member whose `CovenantRank` has
  `can_kick=True` remove a member of a **strictly lower tier** (lower tier number
  = higher authority). Equal or higher tier cannot be kicked. The removed
  membership is soft-ended (`left_at`). See "Rank Ladder (#1027)" below for the
  full two-axis model.
- **No attrition auto-dissolution (REMOVED by #2992, ADR-0042 amendment)** —
  originally, active membership dropping below 2 (by leave or kick)
  auto-dissolved the covenant immediately. That rule is gone: covenants are
  magically core to their characters and accrue shared legend
  (`CovenantLegendCredit` → covenant level); destroying that identity through
  member churn was an artifact of thinking of covenants as ad-hoc clubs. A
  covenant now persists at any active-member count, including zero (an empty
  covenant is inert but its legend endures; a lone core member with an
  engaged minor guest is not "dark" at all). Formation still requires two
  founders — see "Covenants Are Group-Only" above; that floor is unaffected.

### Durable Design Decision: Two Orthogonal Authority Axes (#1027)

**`CovenantRole` and `CovenantRank` are ORTHOGONAL and must NEVER be merged.**
This is a standing invariant — do not add `is_leadership` or any authority flag
back to `CovenantRole`, and do not encode combat/role bonuses onto `CovenantRank`.

- **`CovenantRole`** = the **power** a member wields on behalf of the covenant
  (Sword/Shield/Crown combat-identity blend weights, `speed_rank`, `CovenantRoleBonus`
  Thread pulls). `CovenantRole` has no `is_leadership` field — authority is on
  `CovenantRank`.
- **`CovenantRank`** (new in #1027) = **administrative authority** over the
  covenant. Per-covenant, player-named ordered tiers with integer `tier`
  (1 = top authority), capability flags (`can_invite`, `can_kick`, `can_manage_ranks`),
  and optional flavor `description`. `CharacterCovenantRole.rank` FK holds each
  member's current authority tier. Rank is role-agnostic and per-person.

The separation means a member's combat power (role) and their covenant authority
(rank) are independently managed: a powerful Sword can be a junior member; a quiet
Shield can be a senior administrator.

#### Rank Ladder

- Formation builds a **default two-tier ladder**: top rank "Founder" (all three
  capability flags true) + base rank "Member" (no flags). The designated founder(s)
  are seated at the Founder rank; other members default to Member. Passing
  `flat=True` to `create_covenant` produces a single-rank covenant (no authority
  distinctions).
- Each covenant's ladder is **player-named** — staff/players rename tiers via
  `set_rank_capabilities` after formation.
- Kick precedence: actor's `rank.can_kick` must be True AND `actor.rank.tier` must
  be **strictly less than** `target.rank.tier` (lower tier number = higher authority).
  Equal or higher tier is always refused (`CannotKickEqualOrHigherRankError`).
- A lock-out invariant (`LastManagerRankError`) guarantees the covenant always
  retains at least one active member whose rank has `can_manage_ranks=True`. Any
  rank management operation that would violate this is refused atomically.
- Invite gating: `can_invite` flag (no invite endpoint exists yet — induction
  remains ritual-driven via `RitualSession`; the flag is reserved for a direct
  invite flow post-MVP).

#### Rank Management Service Functions

All require the actor's `rank.can_manage_ranks=True`; raise
`NotAuthorizedToManageRanksError` otherwise:

- `create_rank(*, covenant, actor, name, tier, can_invite, can_kick, can_manage_ranks)`
- `set_rank_capabilities(*, rank, actor, name, **flags)`
- `reorder_ranks(*, covenant, actor, ordered_rank_ids)` — atomically rewrites all
  tier values to match the supplied ordering.
- `delete_rank(*, rank, actor, reassign_to)` — moves all members on the deleted
  rank to `reassign_to` before deletion; cross-covenant reassign raises
  `CrossCovenantRankError`.
- `assign_rank(*, membership, actor, rank)` — promotes or demotes a member.
- `transfer_top(*, covenant, actor, new_top_membership)` — moves the top
  (tier=1) rank to a different member.

#### API

`CovenantRankViewSet` at `POST/GET/PATCH/DELETE /api/covenants/ranks/` (CRUD) with
additional actions: `POST /ranks/reorder/`, `POST /ranks/{pk}/assign-member/`,
`POST /ranks/{pk}/transfer-top/`. `CanManageCovenantRanks` permission class gates
write operations. Membership serializer exposes nested `rank` + a
`viewer_capabilities` block (can_invite/can_kick/can_manage_ranks for the requesting
user's own active membership).

### Durable Design Decision: Sworn Objective Is an Enduring Mission Statement

`Covenant.sworn_objective` is intentionally a free-text TextField, and is
intended to stay that way. It is **not** an achievable goal that triggers
events when "completed":

- Examples that fit the intent: "Defense of the Umbral Empire", "The
  Reformation of my lost Noble House", "To protect the innocent from Evil".
- Sworn objectives are enduring mission statements / oaths — closer to a
  Player's House motto or a knightly Order's vow than to a quest objective.
- Achieving the objective should NOT dissolve the covenant. The covenant
  persists as long as members care to engage with it.
- There is no `SwornObjective` model planned. Earlier roadmap drafts and
  Slice A's spec speculated about structuring this into a separate model
  ("Slice C structures it"); that speculation was AI-authored and never
  validated. Discard it.

**Future slices must respect this constraint.** If a future system wants
covenants to participate in goal/objective mechanics, route that through a
different concept (Stories, Missions) and link the covenant to those — do
not retrofit `sworn_objective` into structured data.

## What's Needed for MVP

Slices A and B are shipped. The remaining work is decomposed into independent
slices, each with its own design+plan+implementation cycle:

### Slice B — Lifecycle + UI (SHIPPED)

- Formation ritual via `RitualSession` — DONE
- Member induction via `RitualSession` — DONE
- Scene/mission engagement auto-triggers — DONE
- Manual engage/disengage API — DONE
- Covenant + RitualSession frontend pages — DONE
- Soul Tether BILATERAL retrofit — DONE
- Exit lifecycle (voluntary leave, leader-gated kick) — DONE (#519; soft-only;
  the below-2 auto-dissolve half of #519 was REMOVED by #2992, ADR-0042
  amendment — see "Covenant Exit Lifecycle" above)

### Slice C — Dropped (was: Sworn Objective + Stories)

The original Slice C scope ("structure `sworn_objective` into a model;
hook objectives into Stories/Missions to mark fulfillment") was AI-authored
speculation, not user-validated design. See "Durable Design Decision: Sworn
Objective Is an Enduring Mission Statement" above. Sworn objective stays
free-text.

The "Stories integration" half of the original Slice C is preserved in
**Slice D** below (covenants can be tied to Stories; story-beat completion
is the primary covenant XP source). The "structured objective" half is
discarded entirely.

### Slice D — Covenant progression + Story integration (SHIPPED)

Combines the original Slice D (covenant XP / leveling) with the surviving
half of Slice C (covenants can be tied to Stories; story participation is
where XP comes from). Sworn objective stays free-text per the design
decision above.

**What landed:**

- **`NarrativeCategory.COVENANT`** — new narrative category for covenant
  level-up messages, so level milestones surface in the narrative feed.
- **`CovenantLevelThreshold`** — staff-authored legend→level mapping table.
  Each row maps a `min_legend` score to a `level` integer. The curve lives
  entirely in authored data; the service recomputes `Covenant.level`
  whenever the summary changes.
- **`CovenantLegendCredit`** (in `world/societies`) — per-deed-per-covenant
  snapshot created when a `LegendEntry` is created and the character holds
  any active membership in that covenant. One row per (legend_entry,
  covenant) pair; additive across engaged covenants.
- **`CovenantLegendSummary`** — PostgreSQL materialized view (no Django
  migration; managed separately) summing `total_legend` and `deed_count`
  per covenant. Refreshed atomically by `recompute_covenant_level`.
- **`credit_engaged_covenants`** service — fan-out called from `LegendEntry`
  creation: iterates all engaged memberships for the character at the moment
  of deed, writes one `CovenantLegendCredit` snapshot per covenant, then
  calls `recompute_covenant_level` for each affected covenant.
- **`recompute_covenant_level`** service — refreshes the materialized view,
  reads the new `total_legend`, walks `CovenantLevelThreshold` rows to find
  the highest threshold met, updates `Covenant.level`, and emits a
  `NarrativeMessage(category=COVENANT)` on level-up.
- **Sub-role fields on `CovenantRole`** — `parent_role` (self-FK, nullable),
  `resonance` (FK → `magic.Resonance`), `unlock_thread_level` (PositiveIntegerField, 0 for
  primary roles, >0 for sub-roles). Together these encode the sub-role lattice: a sub-role is
  a `CovenantRole` with a non-null `parent_role`. Uniqueness: `(covenant_type, name)` still
  enforced; `(parent_role, resonance, unlock_thread_level)` ensures each slot is unique.
  Additional nullable sub-role-only FKs: `discovery_achievement` (→ `achievements.Achievement`)
  and `codex_entry` (→ `codex.CodexEntry`) for the discovery beat.
- **Runtime sub-role resolution (derive-on-read)** — `resolve_effective_role(*, character, role)`
  in `world.covenants.services` derives the effective sub-role at read time from the character's
  COVENANT_ROLE thread level, without mutating the stored membership row. The membership row
  always stores the parent role; `CharacterCovenantRoleHandler.currently_engaged_roles()` returns
  the resolved sub-role. `anchor_role_in(covenant)` returns the stored parent for consumers that
  need the anchor identity.
- **`fire_subrole_discoveries(*, thread, starting_level, new_level)`** in
  `world.covenants.discovery` — the discovery beat, hooked into `spend_resonance_for_imbuing`.
  On threshold crossing: grants the sub-role's `discovery_achievement` (+ global-first `Discovery`
  row), unlocks `codex_entry` (`CharacterCodexKnowledge(KNOWN)`), and sends a
  `NarrativeMessage(category=COVENANT)` (gamewide on first-ever; personal otherwise). Idempotent.
- **Beat consequence pool framework** — `LEGEND_AWARD` added to
  `ConsequenceEffectType`; `ConsequenceEffect` gains `legend_amount`
  (IntegerField) and `award_covenant` FK (nullable, → `Covenant`).
  `ResolutionContext` extended with `participants`, `beat`, `scene`, `story`.
  `apply_pool_deterministically` handles non-weighted pool application
  (all-consequences-at-once). `handle_legend_award` in
  `world/mechanics/services` calls `credit_engaged_covenants` for each
  participant with the consequence's `legend_amount`.
- **`Story.covenant` FK** — nullable FK on `Story` declaring the storyline's
  owning covenant. Beat resolution now passes `story` through
  `ResolutionContext` so consequence handlers can read it.
- **API surface** — `CovenantLevelThresholdViewSet` (staff-only, read-only); serializer
  additions for `parent_role`, `resonance`, `unlock_thread_level` on
  `CovenantRoleSerializer`; `covenant` FK on `StorySerializer`.
  `CharacterCovenantRoleSerializer` exposes `covenant_role` (resolved effective sub-role,
  derive-on-read) and `anchor_role` (stored parent role). The `promote` action on
  Sub-role promotion is derive-on-read; `CharacterCovenantRoleViewSet` has no `promote` action.

**Not in Slice D (explicitly out-of-scope per spec):**

- Authored sub-role content (Vanguard of Flame, Sentinel of the Deep, etc.)
  — sub-role rows are empty; authoring is future staff work.
- Legend totals dashboard, threshold curve
  editor.
- Higher-tier sub-role promotions (sub-role → sub-sub-role).
- `GLOBAL`-scope `LEGEND_AWARD` (awards to all covenant members regardless
  of scene presence) — only `SCENE`-scope is wired.
- Mission-driven covenant XP (missions reference Situations, not Beats —
  separate integration point).

**Group-ability unlocks** at covenant level remain in Slice F.

### Slice E — Battle Covenants + Durance × Battle stacking (SHIPPED)

Battle covenants gained their own lifecycle primitives and the combat-side
precedence rule was implemented. A character can be simultaneously engaged
in a Durance covenant and a risen Battle covenant; modifier bonuses sum
additively while combat speed precedence goes to the Battle role.

**What landed:**

- **Type-gated Battle-only fields on `Covenant`** — `battle_binding`
  (`BattleBinding` TextChoices: `STANDING` = banner/unit covenant that can
  rise again; `CAMPAIGN` = one-time event covenant that dissolves when
  concluded) and `is_dormant` (bool). `Covenant.clean()` enforces: BATTLE
  requires a binding; DURANCE forbids binding/dormancy; only STANDING
  covenants may be dormant.
- **"Call the Banners" rise ritual** — `BattleCovenantRiseRitualFactory`
  (a `Ritual` reusing the Slice-B `RitualSession` primitive,
  `ParticipationRule.FORMATION`, SERVICE dispatch) + service
  `rise_battle_covenant_via_session` (flips a dormant STANDING battle
  covenant risen and auto-engages accepted participants, fires a
  `NarrativeMessage`). Complementary `stand_down_battle_covenant` service
  sets dormancy and clears participant engagement.
- **Dormancy-aware engagement gate** — `can_engage_durance_membership`
  renamed to `can_engage_membership` (`world.covenants.handlers`); a BATTLE
  membership is only engageable when its covenant is risen (not dormant).
- **Combat-side precedence** — `precedence_role_for_combat(character_sheet)`
  (`world.covenants.services`) returns the engaged Battle role over the
  Durance role. Feeds `CombatParticipant.covenant_role` as the default in
  combat `add_participant`/`join_encounter`, which is the FK that
  `get_resolution_order` already reads. Battle wins unconditionally whenever
  both types are engaged — there is no war-context flag. Modifier bonuses
  continue to stack additively (unchanged).
- **Integration test** —
  `src/world/combat/tests/test_covenant_stacking_integration.py`: character
  engaged in both a Durance and a risen Battle covenant; covers simultaneous
  engagement, Battle speed precedence, dormancy blocking, and Durance fallback.

**Deferred (future seams):**

- ~~Structured `Story` link for CAMPAIGN dissolution~~ — **SHIPPED (#759/#1185).**
  A dedicated `Covenant.campaign_story` FK names the defining story; completing
  that story (via the new `complete_story` primitive) dissolves the linked
  CAMPAIGN covenant through the existing `dissolve_covenant` path. STANDING
  covenants are untouched. This also required building the story-completion
  primitive itself (#1185): `complete_story` + `POST /stories/{id}/complete/`
  set `Story.status=COMPLETED`/`completed_at` and honestly foreclose in-flight
  progress (new `ProgressStatus.FORECLOSED`) rather than orphaning or
  falsely-completing it. (Returning-player wrap-up of foreclosed threads is a
  tracked follow-up.)
- Battle auto-engage on roster join (Slice B §629 hook).
- Battle covenant frontend (#518).
- Group abilities (#516, Slice F).

### Slice F — Covenant Rites (group-activated buff rituals) — SHIPPED

Group-activated covenant **rites**: authored rituals gated by **covenant level
≥N** AND **≥N engaged members present**, where the gathered members renew their
vows and each participant gains a temporary **role-aware, level-banded** buff for
the coming battle — stacking on top of their individual covenant role bonuses,
scaled by turnout. A member who arrives mid-battle is **folded into the active
rite and re-empowers everyone** (severity recomputed upward for all participants,
ratchet-only). The buff is swept when the combat encounter ends.

Reuses the Slice B `Ritual`/`RitualSession` substrate (the rite is a SERVICE
ritual; the session coordinates) + the conditions system (`apply_condition`,
`UNTIL_END_OF_COMBAT`). Models:

- **`CovenantRite`** — authored sidecar O2O on `Ritual`, carrying the gate + buff
  config (`min_covenant_level`, `min_members_present`, `base_severity`,
  `severity_per_extra_participant`, `max_severity`). Has a `package_for(role,
  covenant_level)` method that returns the correct `ConditionTemplate` for a given
  role/level combination.
- **`CovenantRiteRolePackage`** (#753) — through model binding a `ConditionTemplate`
  to a `(rite, covenant_role, min_covenant_level)` triple. `package_for` selects
  the highest band whose `min_covenant_level ≤ covenant.level`; falls back to
  `rite.granted_condition` when no band matches (unmapped role or level too low).
- **`CovenantRiteInstance`** — the live fired rite, scoped to a combat encounter.
- **`CovenantRiteParticipant`** (#753) — through model (M2M between
  `CovenantRiteInstance` and `CharacterSheet`) that records each participant's own
  `granted_condition`. Late-join rescale and combat-end sweep act on each
  participant's OWN recorded condition rather than a single shared template.

`wire_covenant_rite_content()` seeds the "Renew the Oath" reference rite plus the
following role/level-banded stat packages (all effects `scales_with_severity=True`).
**Reachability fixed in #2114** — until then this helper was called only from tests;
`wire_covenant_lifecycle_rituals()` (`world.magic.factories`) now calls it from
`seed_magic_dev()` so the rite (Ritual + `CovenantRite` sidecar + packages together)
exists in a real deploy, not only under test setup:

| Role | Level band | Condition | Stats buffed |
|---|---|---|---|
| (default / unmapped) | any | Oathbound Resolve | willpower, composure, stability |
| Oath Rite: Sword Role (`oath-rite-sword-role`) | ≥1 | Oathbound Fury I | strength, presence |
| Oath Rite: Sword Role (`oath-rite-sword-role`) | ≥4 | Oathbound Fury II | strength, presence, wits |
| Oath Rite: Shield Role (`oath-rite-shield-role`) | ≥1 | Oathbound Bulwark | stability, stamina |
| Oath Rite: Crown Role (`oath-rite-crown-role`) | ≥1 | Oathbound Grace | composure, charm |

The `ConditionModifierEffect.scales_with_severity` flag (also added in #753)
causes `get_condition_modifier_total` to multiply each effect's `value` by the
condition's `effective_severity`, so higher turnout → higher modifier totals for
everyone.

**What the buff pipeline looks like end-to-end:**

1. `fire_session(session)` → `perform_covenant_rite(session)` — resolves each
   beneficiary's role via their active `CharacterCovenantRole`; calls
   `rite.package_for(role, covenant.level)` to select the right template; creates
   one `CovenantRiteParticipant` row per beneficiary; calls
   `bulk_apply_conditions(applications)`.
2. Mid-combat arrival → `evaluate_scene_engagement` → `fold_arrival_into_active_rites`
   — newcomer's template is selected by role/level; all prior participants'
   conditions are rescaled upward via `advance_condition_severity`.
3. Combat end → `cleanup_completed_encounter` → `complete_rites_for_encounter`
   — iterates `participant_records` (each with its own `granted_condition`);
   removes that specific template via `remove_condition`.

**Consumption note:** `get_condition_modifier_total` is consumed by the magic
power-resolution pipeline (`world/magic/services/techniques.py` line ~303) for
the multiplier stage of technique casting. Covenant rite buffs therefore
mechanically amplify a character's next spell/technique — the buff is live, not
computed-but-unconsumed. A follow-up issue (#TBD) should verify this path is
exercised in combat integration tests.

This is deliberately **not** "every member is granted an identical castable
power at covenant level N" (rejected as anti-individualization). Per-**role**
unique powers ship via the existing `Thread`-on-`COVENANT_ROLE` +
`ThreadPullEffect` machinery (**#751**, delivered): the tier-0 passive
application surface is `CharacterThreadHandler.passive_capability_grants()`
(engagement-gated, derive-on-read), folded into the capability read in
`world/conditions/services.py`; a reference per-`(role,resonance)` catalog is
seeded by `wire_covenant_role_powers_catalog()`. Two holders of the same role
anchoring different Resonances unlock different capabilities — the
individualization lever. **#783** (delivered) folds condition-sourced stat
buffs into `TraitHandler._get_stat_modifier`, so a rite buff now raises
effective trait values and stat checks, not only the technique multiplier.

### Slice G — Use-based Thread mechanics

- **Use-based anchor cap (#517) — SHIPPED.** The COVENANT_ROLE anchor cap is now
  additive: `max_covenant_level_for_role(role) × ANCHOR_CAP_COVENANT_LEVEL_MULTIPLIER`
  (covenant component — the prior Slice A behaviour, kept as a non-zero floor) plus
  `legend_earned_in_role // ANCHOR_CAP_COVENANT_LEGEND_DIVISOR` plus
  `days_held_in_role // ANCHOR_CAP_COVENANT_DAYS_DIVISOR` (personal-investment
  components). Derive-on-read with **no new model and no migration**: tenure from
  existing `CharacterCovenantRole.joined_at`/`left_at` via
  `CharacterCovenantRoleHandler.days_held_in_role`; legend from Slice D
  `CovenantLegendCredit` rows via `world.societies.services.get_character_role_legend`
  (per-character, distinct-entry, active deeds only). The three divisor/multiplier
  knobs are admin-tunable constants in `world.magic.constants`. Because the covenant
  component is a use-independent floor, a fresh holder keeps a non-zero cap and can
  develop the thread immediately — so the `has_ever_held` weave gate is not an
  experience↔access catch-22 (sub-role promotion stays reachable).
- **Use-based weave gate — FUTURE.** Tehom's "force people to actually use the
  role before they could weave threads into it" — replacing/augmenting today's
  `has_ever_held` gate with a tenure/legend threshold — remains future work
  (out of scope for #517, which changed only the cap).

### Minor Membership + Covenant Treasury (#2992) — SHIPPED

- **`MembershipStanding.CORE`/`MINOR`** on `CharacterCovenantRole.standing` — a
  third, orthogonal membership axis (alongside `CovenantRole` for power and
  `CovenantRank` for authority). MINOR rides the secondary-vow lane (#2641,
  ADR-0159) rather than a parallel guest tier — see ADR-0213. DURANCE-only
  (`MinorStandingDuranceOnlyError`); may only engage the secondary lane
  (`MinorStandingRequiresSecondaryEngageError`); the one exception in
  `validate_secondary_engage_rules` — a MINOR row's secondary vow may stand
  alone with no engaged primary ("a guest's minor vow may be their only lit
  vow"); bypasses `add_member`'s level-band gate; transitions via
  `swear_core`/`step_back_to_minor`.
- **Two-pass auto-engage** — `_auto_engage_durance` now fills the PRIMARY slot
  from CORE-standing memberships and, independently, a vacant SECONDARY slot
  from MINOR-standing memberships; manual engagement still sticks per lane.
- **Attrition auto-dissolve REMOVED** — see "Covenant Exit Lifecycle (#519)"
  above (ADR-0042 amendment). `leave_covenant`/`kick_member` never dissolve
  the covenant; only formation still enforces the two-founder floor.
- **Induction + API** — the induction session's role picker gained a
  `standing` select (defaults CORE); `CharacterCovenantRoleSerializer` exposes
  `standing`; the frontend shows a Minor Member badge.
- **Covenant Treasury** — `world.covenants.treasury` wires the existing
  `OrganizationTreasury` (`world.currency`) that every Covenant's backing
  `Organization` already carries: `covenant_treasury(covenant)`,
  `deposit_covenant_funds` (any active member, core or minor),
  `withdraw_covenant_funds` (rank-gated: `membership.rank.tier <=
  treasury.spend_rank_max`, default 1 = Founder tier). Two new REGISTRY
  Actions (`deposit_covenant_funds`/`withdraw_covenant_funds`), telnet
  `covenant deposit/withdraw`, a member-gated `treasury_balance` field on the
  covenant API payload, and a frontend `TreasuryPanel`.
- See `docs/systems/covenants.md`'s "Minor covenant membership" and "Covenant
  Treasury" sections for the full mechanical writeup, and ADR-0213.

### Vow added effects (#4581, slice 1 of #4573) - SHIPPED

A covenant vow can add staff-authored effects to technique casts: conditions, strips,
treatments and damage riding the cast, authored in plain Django admin. What was built:

- **Models**: `VowAddedEffect` (role, technique function, optional gift or technique,
  in or out of combat, one situation, whose casts it rides, a frequency limit, the holder's
  vow thread level it needs, three per-thread-level scalers, an `upgrades` link) and four
  payload children (applied conditions, removed conditions, treatments, damage). The combat
  ledger `VowAddedEffectFiring` backs once-per-round and once-per-fight. Migration
  `0281_vow_added_effects`. Content export covers the header and three children; the
  treatment child cannot (`TreatmentTemplate` has no natural key).
- **Authoring rules** in `clean()`: limits need the In Combat context, a narrowing technique
  must carry the function, an upgrade names a same-function row on this role at a lower unlock
  or on the parent role, damage needs a fight, and a behavior-altering condition is refused
  (consent is decided before resolution, ADR-4581-A).
- **Read seams** (`world.covenants.added_effects`): the rows that fire for a cast, applied in
  and out of combat on casts at success level 1 or higher; the upgrade rule runs before the
  frequency ledger; thread-level scaling and secondary-vow potency.
- **Supporting changes**: `Situation.TARGET_IS_BOSS`; `TechniqueFunction.STRIKE` / `MEND`;
  bonus and row-override kwargs on the shared condition, removal and treatment seams (the
  treatment seam now skips a sheetless target); the perk machinery's `VowHolderCandidate`,
  `vow_holder_candidates`, `vow_holder_thread_levels` and `SituationCheck` made reusable.
- **Admin**: `VowAddedEffectAdmin` with a plain-words summary built only from the row's
  fields, and a read-only inline on `CovenantRole`.
- **Journeys**: combat, scene and admin journeys (`docs/testing/journeys.md`).
- **Known gaps**: on AREA / FILTERED_GROUP casts vow damage reaches every resolved opponent
  while the situation reads the primary target only; out of combat the payload is applied but
  not narrated in the pose. The static view `vow_added_effects_on_technique` is built and not
  wired, pending #4565 (the workbench, vow board, vow page and spellbook vow section).
- See `docs/systems/covenants.md` "Vow added effects" and ADR-4581-A.

### Vow focus picks and combat styles (#4805, slice 1 of #4759) - SHIPPED (authoring only); picks replaced by thread perks in #4458

Staff could author, in the admin, everything #4759's combat roles need; play read none of it
until slices 2 to 7. The pick tables here were replaced by thread perks in #4458 (see "Thread
perks" below): `VowFocusPick` is now a proxy over `ThreadPerk`, `VowFocusPickLimit` and
`VowFocusPickConfig` became `ThreadPerkLimit` and `ThreadPerkConfig` (the per-level budget was
dropped), and `CharacterVowFocusPick` was removed. The combat style work stays. What was built:

- **Models**: `VowFocusPick`, `VowFocusPickLimit`, `VowFocusPickConfig` (per-level budget),
  `CharacterVowFocusPick` (all four replaced by thread perks in #4458) and `CombatStyle`; a nullable `focus_pick` on added effects,
  situational perks and action scaling (action scaling was later removed by #4783, and vow stat
  scaling carries the `focus_pick` instead); `CharacterSheet.combat_style`;
  `SituationRequirementMixin.condition_property`; `StandoffApproach.target_condition` /
  `ally_condition`; `ConditionTemplate.spares_source`; `WoundDetails.created_encounter` (now `Wound`, #5436) /
  `created_round`. `DefenseStyle.GEAR_SOAK` is labelled "Mitigation". Migration
  `0328_vow_focus_picks_and_combat_styles` (schema-only).
- **Situations**: `TARGET_HAS_CONDITION_PROPERTY`, `ENEMIES_WITH_CONDITION_PROPERTY_NEARBY`,
  `TARGET_LOW_HEALTH` with their param specs; evaluators never hold until slice 3.
- **Service**: `world.covenants.focus_picks` (`pick_price`, and the choice rules
  `CharacterVowFocusPick.clean()` ran; those rules were replaced by the perk service in #4458).
- **Admin**: pick inline with a computed price on CovenantRole; limits inline on the pick;
  admins for combat styles, the config and, until #4458, character picks.
- See `docs/systems/covenants.md` "Vow focus picks and combat styles" and ADR-4759.

### Styles complete (#4884, slice 2 of #4844) - SHIPPED

- `CombatStyle.skill` (Magic skill, one per style), `hit_stat`, `taught_by` (Traditions),
  `compatible_roles` (vows) and `CombatStyleGear` (weapon and armor kinds), all on the
  style's admin page; four TUNING Required content rows (no skill, no hit stat, no weapon
  kind, a Tradition teaching no style). Migrations `0356` (the style's fields and gear, weapon
  and armor kinds only) and `0357` (the Strike and defense roll snapshot on
  `ConsequenceOutcome`: style fields, `combat_roll_kind`, `against_label`,
  `armor_share_tenths`, `combat_round`).
- `world.covenants.style_fit`: the style skill adds to the Strike, a technique's hit roll and
  the PC defense roll while the weapon, worn armor and every held vow are the style's, and
  lapses otherwise; a Strike hits with the style's hit stat either way, a technique keeps
  its own stat. The Strike breakdown shows the style skill, or the style struck through with
  the reason. The PC defense roll is recorded too and shows on the
  defender's Last Outcome card: "Defense against <attacker>", the defense skill, the style
  skill or its lapse, "Armor, N of 10". Journeys:
  `src/integration_tests/test_combat_style_journeys.py`.

### Vow tables retired (#4975, slice 3 of #4844) - SHIPPED

- `CovenantRoleDefenseProfile` and `GearArchetypeCompatibility` are dropped, with their
  admins, the read-only `gear-compatibilities` endpoint, factories and content-export entries.
  Migration `0365` (data) carried every row onto PLACEHOLDER combat styles, one per distinct
  (defense style, armor share, weapon and armor kinds), named "Placeholder <Defense> Style
  <n>" and listing every role in the group; kinds a style cannot hold are skipped and counted
  in its output. `0366` (schema) dropped the tables. Staff fill the placeholders out.
- A character's defense style and armor share come from their `CombatStyle` only
  (`defense_style_for`; no style: no defense style, all armor counts). `style_gear_reach`
  takes the character: clothing, jewelry and other kinds always fit, a weapon or armor kind
  fits when the style lists the kind and the held vow. See ADR-4975.
- Built in #5961: eleven starting styles that a player can picture, taught by every Tradition,
  made by the default rows button. A page of its own removes the old placeholder styles. Small
  weapons are a gear kind of their own. A mitigation style in light or no armor relies on its vow
  and techniques for its toughness. See ADR-5961.
- Built in #5967: a vow her style does not list gives her nothing, a vow's strengths count from the
  day it is sworn, and the default rows button makes each vow's defense, offense and healing sizes
  and the vows each starting style works with. Both are suggestions still to be tuned. See ADR-5967.
- Not built: a cap on how much mitigation worn sources give per style (additive-source
  tuning).

### Players choose vow picks (#4929, slice 6 of #4844) - SHIPPED; replaced by thread perks in #4458

Previously the choosing described below spent a budget per vow level. Now a vow pick is a thread
perk bought with the perk points the vow thread earns, on the thread page, with
`threads perk buy` on telnet; the vow-picks endpoint, `choose_vow_focus_pick`, the `vow` command and
the "Vow level 20: 4 pts of new picks." line were removed. What #4929 built:

- A vow holder saw every pick each primary vow offers by level (the anchor's and the
  sub-role's together), chosen ones marked and locked ones with why, and each level's spend
  against its budget: the sheet's Covenant block (owner only), `GET
  /api/covenants/character-roles/vow-picks/`, and telnet `vow picks`.
- Choosing (`choose_vow_focus_pick` through `ChooseVowFocusPickAction`, the sheet's Choose
  button or `vow pick <name>`) runs the admin's rules, plus a held vow and no repeat; over
  budget, above the vow level, a secondary vow and a pick already chosen are refused with the
  rule. Unspent budget waits; changing a pick is slice 7's rite.
- Imbuing a vow thread into a new pick level says "Vow level 20: 4 pts of new picks." on
  telnet and the web (with "Choose picks" to the sheet); joining with a vow thread already at
  a level is told the same. No migration. Journeys:
  `src/integration_tests/test_choosing_vow_picks_journeys.py`.

### Rite of Re-swearing (#4940, slice 7 of #4844) - SHIPPED; replaced by refunding a thread perk in #4458

Previously changing a chosen pick took a staff-authored rite. Now a player refunds the perk
(refused in a scene or a fight, costs `ThreadPerkConfig.refund_ap_cost` action points) and buys
another, the same way on every thread; the rite, its service function, its endpoint and its
Required content rows were removed. What #4940 built:

- A vow holder gave up one chosen pick for another of the same level through a
  staff-authored SERVICE ritual (`reswear_vow_pick`, found by `RESWEAR_SERVICE_PATH`). It costs
  `VowFocusPickConfig.respec_ap_cost` action points from the weekly pool (a placeholder 3,
  edited on the config's admin page) plus the rite's own anima and components, and has no
  waiting timer.
- `check_reswear` runs before anything is spent and refuses: a character in a fight (combat
  encounter or battle), a pick not chosen, a pick already held, a pick of another level, a swap
  that leaves the level over its budget, a secondary or left vow, and too few action points.
  Nothing is spent on a refusal.
- The sheet's vow picks panel has Change picks, opening the rite (demo screen 9: Give up, Take
  instead, the level before and after, the cost); `GET
  /api/covenants/character-roles/reswear-options/` gives it the rite, its costs and the carried
  items that pay it. Telnet: `vow reswear <chosen>=<new> [in <covenant>]`, or `ritual Rite of
  Re-swearing old_pick_id=<id> new_pick_id=<id>`.
- Required content: a missing rite (REQUIRED), a second one, and a target-resonance offering it
  can never pay (TUNING). Migration `0364_vow_pick_respec_ap_cost`. Journeys:
  `src/integration_tests/test_reswearing_vow_picks_journeys.py`.

### Thread perks (#4458, ADR-4458) - SHIPPED

One catalog of staff-authored perks, `ThreadPerk`, replaced three separate ways a thread gave a
player a named choice: the vow focus pick budget and the Rite of Re-swearing, the signature
bonus on a technique thread, and the choice offered at a crossing level. A thread earns perk
points by level (`ModifierLane.THREAD_PERK_POINTS`) and buys a perk with them; `VowFocusPick`
stays as a proxy over the perks made for a vow, and the vow payload rows (`VowAddedEffect`,
`VowSituationalPerk`, `VowStatScaling`) keep pointing at the same perk rows, so a vow pick fires
only while its perk is active. What was built for covenants:

- **Vow perks at any thread level.** A vow perk opens at the `min_thread_level` staff set (any
  level, no longer 10, 20 or 30) and is bought on her primary vow's thread. A perk can grant a
  condition outright, carry situational bonuses of its own (`VowSituationalPerk.covenant_role` is
  nullable, so a row with no role belongs to its perk alone) and require another perk.
- **Shared screens.** The thread page, `threads perks <thread>` on telnet and the sheet's held
  perks list replaced the sheet's vow picks panel and the `vow` command (removed whole).
- **Vow Builder and flags.** The Vow Builder authors perks at any level, warns that points
  already paid stay spent, and refuses deleting a perk a thread holds or has held. The holder
  over budget and Rite of Re-swearing flags and Required content rows are gone.
- See `docs/systems/magic.md` "Thread perks", `docs/systems/covenants.md` "Vow focus picks and
  combat styles" and ADR-4458.

### Vow scaling of maneuver effects (#4783, ADR-4783-A) - SHIPPED

Vows scale combat maneuvers through the same `VowStatScaling` rows they use for stats, and
the vow-only action scaling table is gone. What was built:

- **Removed**: `CovenantRoleActionScaling`, `CovenantScaledAction`,
  `covenant_role_action_scaling_bonus` and the "Surges given" row (migration
  `0335_drop_action_scaling`; deliberate discard of placeholder rows, owner ruling 2026-10-31).
- **Replacement**: a `VowStatScaling` row on a `ModifierTarget` in the "maneuver_effect"
  category, scoped to one effect or one kind of effect. The holder's thread rung (`thread_rung`, whole steps
  of 10 thread levels; the "shown level" before #5091) times `bonus_per_level` is added to the effect's catalog base value (`effect_value`).
- **Sub-role fix**: `vow_stat_scaling_bonus` counts rows on an engaged role and on its anchor
  role, so a holder graduated to a sub-role keeps their scaling; this also changes existing
  stat rows for sub-role holders, as intended. The thread level always comes from the anchor.
- **Sized modifiers on effects** (#4876): damage, to-hit and partial protection take a size,
  valued from their own `ModifierLane` at the holder's level (the owner's "likely grants only"
  ruling on #4824); other kinds stay flat.
- **Derived amounts** (#4878): distinction effects and condition modifier effects can derive
  their amount from character level, a thread on a named trait or facet, or a named check's rank,
  with a "per N" step and a cap (the owner's shared menu, #4824). The target's soak input
  (#4892) reads the soak of the opponent a technique damage hit or a basic Strike lands on, Charge
  included; other
  row kinds get the menu when one needs it. The technique scopes
  (technique, gift, function, damage type, resonance; damage, condition severity and condition
  duration) shipped in #4822, and the opponent scopes (the opponent's property or condition, for
  the same three kinds) in #4823; neither reaches a single maneuver effect or to hit. A gear
  facet's own bonus to a maneuver effect it names (`FacetEffectBonus`, scaled by item and
  attachment quality and the shown facet thread level) shipped in #4815. See
  `docs/systems/mechanics.md` "Maneuver effects", "Technique effect scopes" and "Opponent
  scopes".
- **Focus picks**: `VowStatScaling` gained the nullable `focus_pick` #4805 gave action scaling,
  so a focus pick can still carry maneuver (and stat) scaling rows. As with the other payload
  tables, no reader filters by the chosen pick yet.
- See `docs/systems/covenants.md` and ADR-4783-A.

### Cross-cutting (post-Covenants)

- **Thread situational gating for non-COVENANT_ROLE kinds** — bringing
  RELATIONSHIP_TRACK / RELATIONSHIP_CAPSTONE / FACET into the same
  "in-action" model that Slice A added for COVENANT_ROLE. Project-wide
  Thread-discipline work, not Covenant-specific.
- **Frontend UI (remaining)** — covenant-Story linkage UI (Slice D). Covenant
  browser, engage/disengage controls, and formation/induction flows landed in
  Slice B. Battle-covenant state (dormant/rise/stand-down), group-ability/rite
  triggers and per-member role-power display landed in **#518** (`frontend/src/covenants/components/` +
  `CovenantDetailPage`, backed by the `/powers/` + `/stand_down/` endpoints).
  (No
  sworn-objective tracker — sworn_objective is intentionally free text;
  see the durable design decision above.)

## Cross-References

- **`docs/roadmap/combat.md`** — uses `CovenantRole.speed_rank` for
  resolution order; the "What Exists" section already documents the
  covenants integration accurately.
- **`docs/roadmap/items-equipment.md`** — Spec D PR1 section documents
  the covenant gear compatibility integration.
- **`docs/roadmap/magic.md`** — Resonance Pivot Spec D PR1 documents the
  COVENANT_ROLE Thread anchor and weave gate. (The "Covenants (Post-MVP)"
  section there has been superseded by this file.)
- **Spec (Slice A):** `docs/architecture/items-fashion-mantles.md`
  — the design that landed the role/gear/Thread integration.
- **Spec (Slice B):** `docs/architecture/covenants-slice-b-design.md`
  — the design for the RitualSession primitive, Soul Tether BILATERAL retrofit,
  formation/induction wrappers, engagement auto-triggers, and frontend pages.

## Notes

- The Slice A spec is `docs/architecture/covenants-slice-a.md`
  and the implementation plan is
  `docs/superpowers/plans/2026-05-10-covenants-slice-a-implementation.md`.
- The Slice B spec is `docs/architecture/covenants-slice-b-design.md`
  and the implementation plan is
  `docs/superpowers/plans/2026-05-10-covenants-slice-b-implementation.md`.
- The COVENANT_ROLE anchor cap formula reads from `covenant.level` via the
  membership table (additive formula, derive-on-read). When covenant-level XP
  changes `Covenant.level`, the cap scales naturally without changing call sites.
- Forward-looking nods elsewhere in the roadmap: `gm-system.md` references
  "Covenants stub" as a prerequisite (now understated — should read
  "Covenants Slices A+B"); `seed-and-integration-tests.md` task 2Q
  authors the canonical CovenantRole seed set so combat resolution order
  becomes meaningful.
- The "Frontend UI" bullet in Cross-cutting is delivered by Slice B (covenant
  browser, engage/disengage, formation/induction ritual flow) plus **#518**
  (battle-covenant state, group-ability/rite triggers, role-power display). What remains: sworn-objective tracker, advanced
  dissolution flows.
