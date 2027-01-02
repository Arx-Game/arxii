# Progression System

XP, kudos, development points, character-level XP, path history, and unlock system for
character advancement, built on three separate advancement currencies (see below).

**Source:** `src/world/progression/`
**API Base:** `/api/progression/`

---

## Tuning fixed awards

Choose a size from `src/world/award_sizes.py` for fixed XP, resonance and copper
awards. Edit a size there and restart the game processes to update all its uses.
For example, `XP_LARGE` sets the first weekly journal award and the base awards
for both random scene participants. `XP_TINY` also sets the increment after the
first nomination tier, including tagged nominations.

Keep authored rewards in their configuration. A successful embellishment adds
`MONEY_FULL_BONUS` copies of the authored base payout. Drift correction and Mire
settling use their configured shares and percentages.

## Three progression currencies

Character advancement runs on three separate currencies. Conflating them, or treating
development points as nothing more than skill growth, is the most common misreading of
this system.

- **XP** unlocks a mechanical benefit at an authored cutoff (a class level via
  `ClassLevelUnlock`, a major trait rating via `TraitRatingUnlock`). It stands for the
  roleplay and content creation that justify the unlock, and is largely player-driven:
  nominations, kudos claims, and GM story rewards are the production sources, not an
  automatic tick. See "ExperiencePointsData / CharacterXP" below.
- **Development** is progress toward a skill, stat, or thread cutoff. It stands for the
  time, effort, and resources the character invests, not fictional risk. It
  accrues from what the character spends doing: `DevelopmentPoints` on skills and stats
  (see "DevelopmentPoints" below), resonance invested into a `magic.Thread`'s
  `developed_points`, and Action Points spent through weekly training. Threads already
  carry both currencies on one row: every tenth internal thread level is an authored,
  separately-priced `ThreadXPLockedLevel` boundary, so Development alone gets a thread
  to the boundary and an additional XP spend (`cross_thread_xp_lock`, see "Magic (Spec A)"
  under Integration Points) is what lets it cross.
- **Legend** is progress toward a character level (a Durance step, an Audere Majora
  crossing), gated by `LegendRequirement` (see "Requirements" below). It comes only
  from legendary achievement at great personal risk, settled at the end of a story unit
  and priced against the earner's own level and station rather than asserted at a flat
  authored value (#3463, ADR-0249). Legend is deliberately a separate currency: neither
  time nor effort, however much Development or XP they produce, levels a character on
  their own.

Most unlocks cost both XP and Development together (the XP purchase gates the spend,
the authored Development threshold gates the readiness); Legend gates level advancement
on its own axis and never substitutes for either. See
`docs/adr/adr-4088-xp-development-and-legend-are-three-currencies.md` for the full
decision record, and the root `AGENT_GLOSSARY_MAP.md` / this app's
`AGENT_GLOSSARY.md` for the glossary entries.

## Enums (types.py)

```python
from world.progression.types import (
    UnlockType,          # LEVEL, SKILL_RATING, STAT_RATING, ABILITY, OTHER
    DevelopmentSource,   # SCENE, TRAINING, PRACTICE, TEACHING, QUEST, EXPLORATION, CRAFTING, COMBAT, SOCIAL,
                         # RUST, TAGGED_CHECK (#5381: a card's development for a successful check
                         # about a like or a struggle, see quirks.md), OTHER
    ProgressionReason,   # XP_PURCHASE, CG_CONVERSION, SCENE_AWARD, GM_AWARD, SYSTEM_AWARD, REFUND,
                         # CORRECTION, KUDOS_CLAIM, FIRST_IMPRESSION, NOMINATION, MOST_NOMINATED_PROSE,
                         # BEST_IN_SCENE, MOST_NOMINATED_JOURNAL (#3738), TAGGED_NOMINATION (#5381),
                         # RANDOM_SCENE,
                         # GM_STORY_REWARD (#2123 — GM Story Reward, see gm-system.md), OTHER
)

# Typed data structures
from world.progression.types import (
    AwardResult,   # Dataclass: points_data (KudosPointsData), transaction (KudosTransaction)
    ClaimResult,   # Dataclass: points_data (KudosPointsData), transaction (KudosTransaction), reward_amount (int)
)
```

---

## Models

### Account-Level Rewards (XP)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ExperiencePointsData` | Account XP balance (one per account) | `account` (PK, OneToOne AccountDB), `total_earned`, `total_spent` |
| `XPTransaction` | Audit trail for all account XP changes; `character` names who it was earned on or spent on (#3748) | `account`, `amount`, `reason` (ProgressionReason), `description`, `character`, `gm`, `transaction_date` |

### Character-Level XP

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Nomination` | One piece of this week's prose a player cited when nominating its writer for good RP (#3738); one account nominating one character in one week is one nomination however many rows | `nominator` (AccountDB), `game_week`, `nominee` (CharacterSheet), `nominee_persona` and `nominee_face_name` (the face that was read, shown in every list, #5403), `target_type` (`NominationTargetType`: interaction, journal), `target_id`, `processed`, `created_at` |
| `CharacterXP` | Per-character totals, partitioned by `transferable`: the attribution ledger (True) or the locked CG pool (False) — see below | `character`, `total_earned`, `total_spent`, `transferable` |
| `CharacterXPTransaction` | Audit trail for character-level XP changes | `character`, `amount`, `reason` (ProgressionReason), `description`, `transferable`, `transaction_date` |

### Development Points (Auto-Applied Trait Growth)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `DevelopmentPoints` | Per-character, per-trait development tracker | `character`, `trait`, `total_earned` |
| `DevelopmentTransaction` | Audit trail for all development point awards | `character`, `trait`, `source` (DevelopmentSource), `amount`, `reason`, `description`, `scene`, `gm`, `transaction_date` |
| `DevelopmentCostConfig` | Singleton (pk 1, `get_singleton()` creates it from the defaults on first read; `seed_development_cost_config` writes the same values explicitly): the one geometric cost curve every levelling trait shares (#5093). A band (character level `value // 10`) costs `base_cost x (growth_percent / 100)^(band - start_level)`; each of its ten steps costs a tenth, minimum 1. `services/dev_cost.py` holds `dp_cost_for_band`, `dp_cost_for_step`, `cumulative_dp_for_level`; skills, specializations, thread imbue (times the kind's `ThreadPullCost.imbue_cost_multiplier`), the XP-lock prospect and the rust cap all read them | `start_level` (1), `base_cost` (100), `growth_percent` (150) |

### Kudos ("Good Sport" Currency)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `KudosSourceCategory` | Staff-configurable award categories (SharedMemoryModel) | `name`, `display_name`, `description`, `default_amount`, `is_active`, `staff_only` |
| `KudosClaimCategory` | Staff-configurable claim/conversion types (SharedMemoryModel) | `name`, `display_name`, `description`, `kudos_cost`, `reward_amount`, `is_active` |
| `KudosPointsData` | Account kudos balance (one per account) | `account` (PK, OneToOne AccountDB), `total_earned`, `total_claimed` |
| `KudosTransaction` | Audit trail for all kudos awards and claims | `account`, `amount`, `source_category`, `claim_category`, `description`, `awarded_by`, `character`, `transaction_date` |

### XP Cost System (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `XPCostChart` | Reusable cost curves for classes/traits | `name`, `description`, `is_active` |
| `XPCostEntry` | Individual level/cost entries within a chart | `chart`, `level`, `xp_cost` |
| `ClassXPCost` | Links classes to cost charts with optional modifier | `character_class`, `cost_chart`, `cost_modifier` (percentage, 100 = normal) |
| `TraitXPCost` | Links traits to cost charts with optional modifier | `trait`, `cost_chart`, `cost_modifier` (percentage) |

### Unlock Types

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ClassLevelUnlock` | Unlocking a new level in a character class | `character_class`, `target_level` |
| `TraitRatingUnlock` | Unlocking a major trait rating threshold. Wired for skill XP boundaries via `purchase_skill_breakthrough` (`world.skills.services`, #2115), where `trait` resolves to `Skill.trait` and `target_rating` to the skill's next rating (20/30/40/50); and for language XP locks via `purchase_language_breakthrough` (`world.species.language_progression`, #4090), where `trait` resolves to `Language.trait` and `target_rating` to the next rating a language's weekly training parks one below. A language parks ONLY where staff authored a row here, unlike a skill, which parks at every x9 boundary regardless of authoring | `trait`, `target_rating` (divisible by 10) |
| `CharacterUnlock` | Records what class levels a character has unlocked | `character`, `character_class`, `target_level`, `unlocked_date`, `xp_spent` |

### Requirements (Abstract Hierarchy)

All requirements inherit from `AbstractUnlockRequirement` (the former
`AbstractClassLevelRequirement` name is now a backwards-compat alias to it), which
provides `description`, `is_active`, and a **five-way polymorphic unlock target**:
exactly one of `class_level_unlock` (Durance path), `thread_crossing_threshold`
(thread crossing gate), `path` (hybrid path entry gate, #2538), `technique`
(technique learning gate, #4097) or `thread_perk` (thread perk buying gate, #4458) is
set, enforced by a `CheckConstraint` built by `exactly_one_target_q`.
`LegendRequirement` and `ItemRequirement` deliberately narrow this to only
`class_level_unlock`, `thread_crossing_threshold` and `thread_perk` (never
`path`/`technique`), enforced by their own `Meta.constraints` rather than the base
constraint (#4097 fix round 1, #4458). `check_requirements_for_thread_perk` is the
`thread_perk` check, and `exclude_unmet_requirements(character, candidates, fk_name)`
is the batched filter (one query per requirement kind) that
`exclude_unmet_technique_requirements` calls with `"technique"`. Each
concrete type implements `is_met_by_character(character)` returning `(bool, str)`.
See "Path and Technique Requirements" below for the per-target check functions.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `TraitRequirement` | Minimum trait value required | `trait`, `minimum_value` |
| `LevelRequirement` | Minimum character level in any class | `minimum_level` |
| `ClassLevelRequirement` | Minimum level in a specific class | `character_class`, `minimum_level` |
| `MultiClassRequirement` | Multiple classes at specific levels (via `MultiClassLevel` through model) | `required_classes`, `description_override` |
| `TierRequirement` | Character has reached a specific tier | `minimum_tier` (1 for levels 1-5, 2 for 6-10) |
| `AchievementRequirement` | Character has been granted a specific Achievement | `achievement` (FK `achievements.Achievement`) |
| `RelationshipRequirement` | Character's own labelled ties at a claimed tier (#2116, retargeted #3957) | `required_type` (nullable FK `relationships.RelationshipType`, null = any type), `minimum_tier` (the side's claimed `CharacterRelationship.tier`), `minimum_count` (default 1) |
| `ItemRequirement` | Possesses a physical touchstone/trophy item (#1859) | `item_template` XOR `min_touchstone_tier` (FK `magic.ResonanceTier`), `quantity`, `min_quality_tier` — possession-only, not consumed |
| `LegendRequirement` | Minimum **banded** legend: only deeds whose station (`LegendEntry.earned_at_level`) is at or above `target_level - counts_from_level_offset`, each multiplied by `station_multiplier()` on read (#3463, ADR-0249). Station 0 qualifies nothing. | `minimum_legend`, `counts_from_level_offset` |
| `MajorGiftTechniqueRequirement` | Knows >= N techniques of a MAJOR gift (#2440 ruling 4): a COUNT gate, not completeness; minor-gift techniques never count. `gift` named (#4097) counts only that gift's techniques (lineage-aware, via `resolve_owned_gift`); `gift` blank counts the best of any single held major gift (counts are never summed across multiple major gifts a character holds). Seeded onto the level-2 `ClassLevelUnlock` via `world.progression.seeds.seed_major_gift_technique_level_requirement` | `minimum_techniques` (default 3), `gift` (nullable FK `magic.Gift`, #4097) |
| `GiftHeldRequirement` | Holds a gift (#4097). `gift` named is lineage-aware (a held descendant gift counts); `gift` blank means any gift the character holds satisfies it. Typically gift-agnostic at level 3, gift-named at level 6+. | `gift` (nullable FK `magic.Gift`) |
| `TechniqueKnownRequirement` | Already knows a specific technique (#4097); the row `world.magic.services.technique_prerequisites.prerequisite_technique_ids` walks to build the technique-prerequisite closure consumed by thread carry (see `docs/systems/magic.md`'s "Thread Carry" section) | `required_technique` (FK `magic.Technique`) |
| `CodexKnowledgeRequirement` | Gates Path selection (and class-level unlocks / thread crossings) behind codex knowledge. A character must have learned the specified `CodexEntry` (at `KNOWN` status in `CharacterCodexKnowledge`) before they can select that Path at a crossing. Fail-open: a Path with no `CodexKnowledgeRequirement` authored → gate passes. Composes with the existing `check_requirements_for_path` → `cross_into_path` gate — zero new gate wiring. Any discovery route that lands a KNOWN codex entry (CG grants, teaching offers, clue resolution, research projects) satisfies the gate (#2603) | `codex_entry` (FK `codex.CodexEntry`) |

### Class-Level Advancement Receipts (#1352)

`AbstractClassLevelAdvancement` is an **abstract** Django model that provides the
shared shape for a single class-level advance, whether within-tier (Ritual of the
Durance) or a tier crossing (Audere Majora). Both concrete models inherit it.

| Field | Purpose |
|-------|---------|
| `scene` FK → `scenes.Scene` | Scene in which the advance occurred (nullable, SET_NULL) |
| `declaration_interaction` FK → `scenes.Interaction` | Declaration pose; soft FK (`db_constraint=False` — partitioned table) |
| `level_before` PositiveSmallIntegerField | Class level immediately before the advance |
| `level_after` PositiveSmallIntegerField | Class level granted by the advance |
| `created_at` DateTimeField (auto) | Timestamp |

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ClassLevelAdvancement` | Receipt for one within-tier advance via the Ritual of the Durance. Survives character death. | inherits `AbstractClassLevelAdvancement` + `character_sheet` FK, `character_class` FK, `officiant` FK (nullable CharacterSheet — the trainer), `ritual` FK (nullable — the `Ritual` row that fired the session), `witnesses` M2M → `scenes.Persona` (`related_name="witnessed_advancements"`) |
| `DuranceTrainingSite` | A room registered as a Durance training site, bound to a trainer-of-record (officiant). Enables site-convened sessions without a live higher-level PC. (#1700) | `room_profile` FK → `RoomProfile` (PROTECT), `officiant` FK → `CharacterSheet` (PROTECT), `training_path` FK → `Path` (SET_NULL, nullable — display hint only), `is_active` Bool; unique `(room_profile, officiant)` |

`AudereMajoraCrossing` (in `world/magic`) inherits `AbstractClassLevelAdvancement` for
the same shape on tier crossings. The two share the `apply_class_level_advance` spine
in `world.progression.services.advancement`.

---

### Path History

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CharacterPathHistory` | Tracks which path a character selected at each stage milestone | `character`, `path`, `selected_at` |

### Path Intent

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `PathIntent` | Player's declared preferred next path — one per character sheet | `character_sheet` (OneToOne FK → `CharacterSheet`), `intended_path` (FK → `Path`) |

### Progression Exceptions (`exceptions.py` — #1352 / #1700)

All carry a `user_message` attribute for safe API responses (no `str(exc)` in views).

| Exception | Raised when |
|-----------|-------------|
| `ClassLevelAdvancementError` | Base class for all advancement failures |
| `TierBoundaryRequiresCrossing` | The step would cross a tier boundary; must use Audere Majora instead |
| `AdvancementRequirementsNotMet` | Authored `ClassLevelUnlock` requirements not met; `.failed: list[str]` carries the failed requirement descriptions |
| `AdvancementUnlockNotPurchasedError` | The `CharacterUnlock` XP purchase for this class/target_level is missing (#2116) — an additional gate stacked alongside `AdvancementRequirementsNotMet`, never a substitute |
| `OfficiantIneligibleError` | Officiant level ≤ target level or wrong Path lineage |
| `NoDuranceSiteError` | `convene_durance_at_site` — no active `DuranceTrainingSite` with an eligible trainer in the room |
| `PathAlreadySelectedError` | `select_initial_path` — the character already has a `CharacterPathHistory` row; this is a one-time recovery, not a general path-change tool (#2121) |

---

## Key Methods

### Nominations (#3738)

Nominations replaced the budgeted weekly vote. A nomination is an OOC act by the
**account** ("I am voting this person for good RP because of this"), hung off a pose
or a public journal entry from the current game week that the nominator could see
(`Interaction.objects.visible_to`); the nominee is the **character** whose prose it
was. One account nominating one character in one week is one nomination however many
pieces it cites. No budget. **Invisible**: no toast, no count, no names; the nominee
learns only the settled XP.

```python
from world.progression.services.nominations import (
    nominate, withdraw_nomination, nominations_by_account, has_nominated,
)
nominate(account, NominationTargetType.INTERACTION, interaction.pk)   # ProgressionError on
# your own characters (any alt), an unplayed character, last week's prose, an invisible piece,
# or a piece you already cited
```

Settlement (`services.nomination_processing.process_weekly_nominations`, run by the weekly
rollover) pays five paths, each with a count of its own on one stepped curve,
`stepped_xp(count, first_xp)`, whose tiers
are the reviewer's exact floors to 133 (`NOMINATION_TIER_FLOORS`: 1 | 2-3 | 4-6 | 7-10 | 11-16
| 17-25 | 26-38 | 39-58 | 59-88 | 89-133) and then widen by half:

| Path | Counts | Pays |
|---|---|---|
| Nominations in general | distinct people who nominated the character on anything | curve from 3 (`NOMINATION_FIRST_XP`) |
| Most nominated prose | the character's own most-cited piece (one instance per week) | flat 1 |
| Best in scene | scenes in which their pose was the most nominated (ties count for all) | curve from 1 |
| Most nominated journal | the one journal entry game-wide with most nominators (ties pay all) | flat 1 |
| Nominations for a goal or a quirk (#5381) | distinct people who nominated the character, among nominations of the character's poses whose roll its writer said was about a goal, a like or a struggle | curve from 3 (`QuirkConfig.tagged_check_first_xp`), once for the week, as its own award |

Worked examples (ruled 2026-09-09): one scene, one friend nominates you, 3 + 1 + 1 = 5;
twenty scenes, a hundred people, your pose best in every scene, 12 + 1 + 6 = 19.

The fifth path (#5381 ruling 50) is a second nomination award beside the first path, with a
count of its own. The owner's rule (2026-12-06): "What I meant was that a regular
nomination (ie an old school vote) that for any interaction, vs one for a goal or a quirk,
are separate xp awards, with different diminishing returns. Like if someone has had 50
interactions nominated, that is on the far downward curve of xp. If then someone has
another interaction with a struggle tagged, that's their 51st interaction nom, but first
quirk/goal nom, so tiny + full". Fifty people and fifty-one both pay 10 on the first path,
and the fifty-first, as the first person on the fifth, pays its whole first step of 3. The
first path still counts every nomination, of a tagged pose or a plain one. The fifth is one
curve for the character's week: a person who nominated several tagged poses is one person,
and a pose about a goal and a struggle counts once.

The award has its own reason, `ProgressionReason.TAGGED_NOMINATION`, and its own line
("Nominated for good RP about a struggle"). `world.quirks.rewards.tagged_nomination_awards`
works out the awards from the rows the settlement is paying, and the settlement pays them
in the transaction that marks the nominations processed, so a second run pays nothing on
any path. Only a tag with a rolled result counts, and no weekly limit is added. A nominator
is paid nothing on any path and nothing a nominator reads changes, so a nominator cannot
tell a tagged pose from a plain one. The rule is in `quirks.md`, "Rewards from a tagged
check".

API: `POST /api/progression/nominations/` (`target_type`, `target_id`), `DELETE
/api/progression/nominations/<id>/`, `GET /api/progression/nominations/` (your own list only).
Frontend: `NominateButton` beside the reaction row on each `PoseUnit` and on public journal
rows; `NominationsPanel` on `/xp-kudos`. The scene highlight reel ranks on all-time
nominations but its payload carries only `reaction_count`. See ADR-0286.

### ExperiencePointsData / CharacterXP

```python
from world.progression.models import ExperiencePointsData, CharacterXP

# Account-level XP
xp_data = ExperiencePointsData.objects.get(account=account)
xp_data.current_available  # Property: total_earned - total_spent
xp_data.can_spend(100)     # Check if enough XP
xp_data.spend_xp(100)      # Spend XP (returns bool)
xp_data.award_xp(50)       # Award XP

# Character-level XP (partitioned by transferable flag)
char_xp = CharacterXP.objects.get(character=character, transferable=True)
char_xp.current_available  # Property: total_earned - total_spent
char_xp.spend_xp(50)       # Returns bool
char_xp.award_xp(25)       # Awards XP
```

**`transferable` says which of two things a row is (#3748, ADR-0288).**

- **`transferable=True` — the attribution ledger.** Maintained by
  `services.xp_ledger` on every award and every purchase. It answers "what has this
  player earned on, and invested in, this character", which is what the death-kudos
  cap is sized on (ADR-0131) and what character-loss reimbursement will read. **It is
  not a pool**: nothing is drawn from it, and `total_spent` may exceed `total_earned`,
  because XP earned on one character is routinely spent on another. `current_available`
  / `can_spend` / `spend_xp` are therefore meaningless on this row, and `clean()`'s
  no-overdraft rule deliberately skips it.
- **`transferable=False` — a real locked pool**, written once by
  `award_cg_conversion_xp` for unspent CG points. This one is drawn from, so the
  no-overdraft invariant applies to it. A purchase for that character draws on it
  first and on the account's XP for the rest (#5828); `CharacterXPLedger.locked` is
  what is left of it.

Read the ledger through `selectors.character_xp_ledger(sheet) -> CharacterXPLedger`
(`earned` / `spent` / `locked`) rather than aggregating the rows again — that
selector is what the sheet panel, the admin and `world.vitals.death_kudos` all use,
so the cap and the panel cannot disagree.

### DevelopmentPoints

```python
from world.progression.models import DevelopmentPoints

dev = DevelopmentPoints.objects.get(character=character, trait=trait)
# Awards points AND automatically applies them to CharacterTraitValue
dev.award_points(5)
```

**The one ledger for skills (#5010).** `DevelopmentPoints` is the only development and
rust ledger a skill has: use (`award_check_development`), GM awards
(`award_development_points`) and training (`world.skills.services.train_skill`, weekly
training and Academy courses) all come through `award_points`. For a SKILL trait:

- `award_points` first raises `total_earned` to `cumulative_dp_for_level(current rating)`
  (`services/dev_cost.py`),
  so the ledger counts from the rating the character has, not from 10. Every writer that
  sets a skill rating directly (character creation, staff edit, the XP breakthrough, the NPC
  copy, a preset) aligns the ledger through
  `services.skill_development.align_development_floors(sheet, {trait: rating})`, which
  raises it to the rating's floor, or brings it down when the rating was lowered, keeping any
  progress toward the next level. The language breakthrough uses the same helper.
- It parks at the next XP boundary (19, 29, 39, 49) until the breakthrough is bought
  (`_rating_ceiling`); rust is still paid off and the surplus dissipates.
- One weekly rust pass: the weekly rollover's skill development step
  (`weekly_skill_development_task` -> `process_weekly_skill_development(ended_week)` ->
  `_apply_weekly_rust`) adds `path level + 5` of `rust_debt` to every ledger row above the
  base level, except a trait used in the ended week (`WeeklySkillUsage`) or trained in it (a
  `TRAINING` `DevelopmentTransaction` stamped with that `game_week`). Outstanding debt never
  exceeds the current level's cost, and only characters on an active, non-dormant roster
  rust (NPCs and dormant characters do not). Languages never rust. It runs once per week (a `RUST` transaction for the week is its idempotency guard).

Stats and languages still count from the base level, and stats still develop through use
exactly as before (#5008 decision 6).

**Acquisition provenance (#3055).** When `award_points` crosses a level threshold, it
also writes a `traits.CharacterTraitChange` row (`old_value`/`new_value` spanning every
level-up in the call, `source=DEVELOPMENT_LEVEL_UP`) — the durable record that
`CharacterTraitValue.value` changed and why, distinct from `DevelopmentTransaction`
(which audits the dp award itself, not the resulting value mutation). No level-up means
no `CharacterTraitChange` row. For a SKILL trait that trait row is the skill's one rating
store, the one the sheet shows (#5010; see skills.md "The rating is `CharacterTraitValue`"). The
row's fields are on the `CharacterTraitChange` model (`world/traits/models.py`).

**Band skill cap (#4585).** For a SKILL-typed trait, `award_points` stops leveling at
the level band's skill cap (`MaturationStatCap.skill_cap`, stored units since #5091, read
via `world.skills.services.stored_skill_cap`) and lets surplus `total_earned` dissipate,
as at an XP wall; `at_skill_cap()` reports it, and `award_development_points` appends the
cap message to the transaction description. Stat and other traits are unaffected. See
skills.md's "Band skill cap" section for every raise path the cap binds.

**Language XP locks (#4090).** For a LANGUAGE-typed trait only, `award_points` stops
leveling one rating below an authored `TraitRatingUnlock` and lets surplus `total_earned`
dissipate instead of banking it, the same ephemerality skills follow at their XP
boundaries (both through `_rating_ceiling`); see species.md's "Language XP locks and breakthroughs" section.
`purchase_language_breakthrough` (`world.species.language_progression`) is the
counterpart purchase, writing its own `CharacterTraitChange` with
`source=TraitChangeSource.XP_BREAKTHROUGH` when it clears the lock.

**GM story-reward stat raise (#3055 slice 1c).** `world.progression.services.awards
.award_stat_raise(sheet, trait, *, granting_tenure)` is the pure-fiat counterpart to
`spend_level_stat_point` (`services/stat_points.py`): same cap enforcement
(`stat_cap_for`, authored in stored units and compared directly, #5091), same
get-or-create-then-raise-by-one-stat-point (`STAT_POINT_VALUE`, 10) shape, but no
`LevelStatPointSpend` row is created — this is GM fiat, not an earned point. Writes a
`CharacterTraitChange` with `source=TraitChangeSource.GM_GRANT` and `granting_tenure`
set to the GM's own current tenure (`None` for a staff-piloted GM with no tenure — the
grant still succeeds). Refuses non-`TraitType.STAT` traits and an at-cap raise, both as
`ValueError`. Sole caller: `GMAwardAction`'s `award_type="stat"` branch (see
[gm.md](gm.md#adjudication-toolkit)).

**Check-based accrual (#3039 chokepoint, #3066 caller threading).**
`world.progression.services.skill_development
.award_check_development(character_sheet, check_type, effort_level, path_level)`
writes both `WeeklySkillUsage` (accumulator for the weekly audit, and the use that exempts a
trait from that week's rust) and
`DevelopmentPoints` (via `award_points`) for every trait the check used. Its sole
caller is `world.checks.services._award_check_development`, hooked at the
`perform_check` chokepoint — every check path (combat, scene actions, the test-rig
forced-outcome path) awards, whether or not it goes through the fatigue action
pipeline. Effort-gated: `effort_level is None` (or an effort level with 0 base dp,
e.g. very-low/low) is a no-op, so the hook self-scopes to effort-bearing checks. A
character with no `CharacterSheet` (objects, ephemeral opponents) is skipped
silently. **#3039 wired the chokepoint but no production caller passed
`effort_level` into `perform_check`** — every real caller computed
`EFFORT_CHECK_MODIFIER` itself and folded it into `extra_modifiers`, always calling
with `effort_level=None`, so dp never accrued outside unit tests that called
`perform_check` directly. #3066 threaded the caller's already-in-hand
`effort_level` straight into `perform_check`/`start_action_resolution` at every
production site (combat's `CombatTechniqueResolver._roll_check`, the two scene
`start_action_resolution` call sites, and — opt-in via
`compute_resist_increment(award_development=True)` — the two resist-declaration
call sites) and deleted the caller-side fold, so the roll math stayed
byte-identical while dp accrual actually reaches players.

### KudosClaimCategory

```python
from world.progression.models import KudosClaimCategory

claim_cat = KudosClaimCategory.objects.get(name="xp")
claim_cat.calculate_reward(kudos_amount=20)       # How much reward for 20 kudos
claim_cat.calculate_kudos_needed(reward_amount=5)  # How many kudos for 5 reward units
```

### XP Cost Lookups

```python
from world.progression.models import XPCostChart, ClassXPCost, TraitXPCost

chart = XPCostChart.objects.get(name="Standard")
chart.get_cost_for_level(3)  # Base XP cost for level 3

class_cost = ClassXPCost.objects.get(character_class=my_class)
class_cost.get_cost_for_level(3)  # Modified cost (applies cost_modifier percentage)

trait_cost = TraitXPCost.objects.get(trait=my_trait)
trait_cost.get_cost_for_rating(20)  # Modified cost for rating threshold
```

### Unlock / Requirement Checking

```python
from world.progression.models import ClassLevelUnlock

unlock = ClassLevelUnlock.objects.get(character_class=my_class, target_level=5)
xp_cost = unlock.get_xp_cost_for_character(character)
```

---

## Service Functions

### Awards (`services.awards`)

```python
from world.progression.services import award_xp, award_development_points, get_or_create_xp_tracker
from world.progression.types import DevelopmentSource, ProgressionReason

# Award account-level XP (atomic, creates transaction). `character` is keyword-only
# with no default (#3748): every call site names the character whose play earned this,
# or passes None for an award no character earned.
transaction = award_xp(
    account, 50, reason=ProgressionReason.GM_AWARD, description="Quest reward",
    gm=gm_account, character=sheet,
)

# Award development points (auto-applies rate modifiers from distinctions)
transaction = award_development_points(
    character=character,
    trait=trait,
    source=DevelopmentSource.COMBAT,
    amount=5,
    scene=scene,
    reason="Combat training",
    description="Earned during sparring scene",
    gm=gm_account,
)

# Get or create XP tracker
xp_tracker = get_or_create_xp_tracker(account)
```

**GM Story Reward (#2123):** the sole GM-side XP source in the game — `world.gm.services.award_gm_story_reward`
calls this same `award_xp` with `reason=ProgressionReason.GM_STORY_REWARD` (`gm=None` — it is a
system-issued award, not a manual GM correction; and `character=None`, because running the
scene is the GM's own work, not a character's play — #3748). See [gm-system.md](../roadmap/gm-system.md) and
[gm.md](gm.md#gm-story-reward) for the full players-served formula, weekly cap, and the three
convergence points (a GM-marked beat, a resolved episode, a completed story) plus the positive
story-feedback path.

### Spends (`services.spends`)

```python
from world.progression.services import spend_xp_on_unlock, check_requirements_for_unlock, get_available_unlocks_for_character

# Spend XP on an unlock (checks requirements, spends XP, creates records)
success, message, unlock = spend_xp_on_unlock(character, unlock_target, gm=None)

# Check requirements only
all_met, failed_messages = check_requirements_for_unlock(character, unlock_target)

# Get categorized unlocks for a character
result = get_available_unlocks_for_character(character)
# Returns: {"available": [...], "locked": [...], "already_unlocked": [...]}
```

### The XP debit seam (`services.xp_ledger`, #3748)

**Every XP purchase in the game debits through `spend_xp_for_character`.** Five sites
used to repeat the same four steps by hand, and while all five stamped
`XPTransaction.character`, not one touched `CharacterXP` — so the death-kudos cap, which
reads that ledger, read a number nobody was feeding. Do not write a sixth by hand.

```python
from world.progression.services import spend_xp_for_character

# Pays from the character's locked XP first and the account pool for the rest, with a
# record of each part. Returns the account's XPTransaction, or None when the account
# paid nothing (a free purchase, or one the locked XP covered).
spend_xp_for_character(sheet, xp_cost, "Unlocked Duelist 4", gm=None)
```

Raises `InsufficientXPError` (carrying `required`/`available`, the latter the locked and
account XP together, so a caller can phrase its own refusal) or `NoAccountForCharacterError` (the sheet has no current roster tenure; the
paying account is `account_for_sheet(sheet)`, never `character.account`, which Evennia clears
when the player stops puppeting, #4132) — both from
`world.progression.exceptions`, both carrying `user_message`. Current callers:
`spend_xp_on_unlock` (class levels), `world.skills.services.purchase_skill_breakthrough`,
`world.species.language_progression.purchase_language_breakthrough` (#4090),
`world.magic.services.gift_acquisition.spend_xp_on_gift_unlock`,
`world.magic.services.threads.accept_thread_weaving_unlock`,
`world.magic.services.threads.cross_thread_xp_lock`, and
`world.distinctions.services.approve_sheet_update_request`.

### Path and Technique Requirements (#2538, #4097)

`AbstractUnlockRequirement` supports a `path` target FK (#2538) alongside
`class_level_unlock` and `thread_crossing_threshold` (ADR-0090 pattern), and a
fourth `technique` target FK (#4097) for gating technique learning directly, and a fifth
`thread_perk` target FK (#4458) for gating a thread perk's purchase.
`TraitRequirement` and `CodexKnowledgeRequirement` rows authored against a `Path`
gate hybrid path entry.

```python
from world.progression.services.spends import (
    check_requirements_for_path,
    check_requirements_for_technique,
    check_requirements_for_thread_perk,
)

# Check if a character meets a path's requirements
all_met, failed_messages = check_requirements_for_path(character, path)
# Returns: (True, []) when no requirements authored (fail-open)

# Check if a character meets a technique's learning requirements (#4097)
all_met, failed_messages = check_requirements_for_technique(character, technique)

# Check if a character meets a thread perk's purchase requirements (#4458)
all_met, failed_messages = check_requirements_for_thread_perk(character, perk)
```

**Thread perk gate (#4458):** `buy_thread_perk` (`world.magic.services.perks`) calls
`check_requirements_for_thread_perk` last of its checks and raises `PerkRequirementsUnmet`
(naming each unmet requirement) when an active requirement on the perk is unmet. Every
requirement kind gates a perk: achievement, relationship, legend, codex knowledge, item, gift
held, technique known, trait, and the level and class kinds. `perks_open_to` hides a perk with an
unmet requirement from the player, using `exclude_unmet_requirements(character, perks,
"thread_perk")`, one query per requirement kind however many perks fit.

**Hybrid path entry:** `cross_into_path` calls `check_requirements_for_path`
before switching, raising `PathRequirementsNotMet` when unmet. The semi-crossing
catches this for a non-breaking level-only advance; Audere Majora lets it propagate.

**Technique learning gate (#4097):** `charge_and_learn`
(`world.magic.services.gift_acquisition`) calls `check_requirements_for_technique`
right after the duplicate-knowledge check and before the gift-ownership/cap logic,
raising `TechniqueRequirementsNotMet` (`world.magic.exceptions`) when an active
requirement on the technique is unmet. Both front doors (`accept_technique_offer`
for player-to-player teaching, and the Academy TRAIN offer handler) route through it.
Character creation's own pick list
(`world.magic.services.cg_catalog.get_technique_options(..., exclude_gated=True)`)
excludes any technique carrying an active requirement outright, since a draft has
no character yet to evaluate the gate against; every in-play caller keeps the
default `exclude_gated=False` and lets `charge_and_learn`'s per-character check be
the gate. Note: there is no cross-path technique-learning gate keyed on `Path`
style anymore; that mechanism (`can_learn_technique`) was removed by #2700/ADR-0167
in favor of gift-ownership curation gating learning and `StyleCapabilityRequirement`
gating casting, so the `path` target here serves hybrid path entry only.

**Eligible-paths selectors:** `eligible_advanced_paths_for` and
`eligible_paths_for_threshold` filter out paths whose requirements are unmet.

**Discovery, not a hardcoded list (#4097):** every `_check_requirements` caller
(`check_requirements_for_unlock`, `_for_thread_crossing`, `_for_path`, and
`_for_technique`) evaluates `concrete_requirement_types()`, which returns every
concrete `AbstractUnlockRequirement` subclass registered with Django (found via
`apps.get_models()`, sorted by class name) instead of a hand-maintained list. A
new requirement type is picked up the moment its model is defined; there is no
second registration step to forget.

### CG Conversion (`services.cg_conversion`)

```python
from world.progression.services import award_cg_conversion_xp

# Award locked (non-transferable) XP for unspent CG points
award_cg_conversion_xp(character, remaining_cg_points=10, conversion_rate=2)
# Creates CharacterXP with transferable=False and CharacterXPTransaction
```

### Kudos (`services.kudos`)

```python
from world.progression.services import award_kudos, claim_kudos, InsufficientKudosError

# Award kudos (atomic: updates balance + creates transaction)
result = award_kudos(
    account=account,
    amount=5,
    source_category=source_cat,
    description="Great roleplay during scene",
    awarded_by=gm_account,
    character=character,  # optional: associate with specific character
)
# Returns AwardResult(points_data, transaction)
#
# Post-commit side effect (#2161): every award — regardless of caller (GM award,
# writeup kudos, social-engagement roll, …) — schedules
# `notify_kudos_received(account, amount=..., source_category=..., description=...)`
# via `transaction.on_commit`, pushing a `kudos_received` WS frame to the recipient's
# connected sessions so the toast surfaces in real time. `KudosTransactionSerializer`
# never exposes `awarded_by` to the recipient (ADR-0033 structural guard) — the push
# payload mirrors that: no awarder identity, only amount/source_category/description.

# Claim kudos for conversion (atomic: updates balance + creates transaction)
result = claim_kudos(
    account=account,
    amount=10,
    claim_category=claim_cat,
    description="Converting to XP",
)
# Returns ClaimResult(points_data, transaction, reward_amount)
# Raises InsufficientKudosError if not enough kudos
```

### Class-Level Advancement (`services.advancement` — #1352)

```python
from world.progression.services.advancement import (
    primary_class_level,
    apply_class_level_advance,
    assert_can_officiate,
    advance_class_level_via_session,
)

# Resolve the primary CharacterClassLevel for a character (is_primary=True, or highest level).
# Returns None when the character has no CharacterClassLevel rows.
cl = primary_class_level(character)  # -> CharacterClassLevel | None

# Write level_after to the primary CharacterClassLevel and invalidate the sheet cache.
# Pure level-write — no receipt creation, no scene side-effects.
# Shared by cross_threshold (Audere Majora) and the Durance action.
apply_class_level_advance(sheet, level_after=target_level)

# Guard: raise OfficiantIneligibleError if the officiant may not induct this advance.
# Gates: (1) officiant.current_level > target_level; (2) same Path lineage.
assert_can_officiate(
    officiant_sheet=officiant,
    inductee_sheet=inductee,
    target_level=target_level,
)

# Advance each ACCEPTED inductee one class level via the Ritual of the Durance.
# Called by fire_session inside the session's transaction.
# Raises ClassLevelAdvancementError subclasses on failure (rolls back the transaction).
# Returns list of created ClassLevelAdvancement receipts.
receipts = advance_class_level_via_session(session=locked_ritual_session)
```

**Per-inductee order inside `advance_class_level_via_session`:**
1. Resolve primary class level → `target_level = level + 1`.
2. Refuse a tier boundary (`TierBoundaryRequiresCrossing`) if an `AudereMajoraThreshold` row exists at `level_before`.
3. Officiant guard (`assert_can_officiate`).
4. Resolve authored `ClassLevelUnlock`; check requirements (`AdvancementRequirementsNotMet` when absent or unmet).
4b. **Multi-gate rule (#2116):** require the purchased XP unlock (a `CharacterUnlock` receipt
    for this exact class/target_level, bought via `progression unlock class=<id>`) —
    `AdvancementUnlockNotPurchasedError` (names the unlock + its XP cost) when missing. This is
    an *additional*, independently-required gate stacked alongside step 4's requirements, never
    a substitute — see ADR "XP unlocks, never grants — major acquisitions stack gates."
5. Post the testament oration (+ cited deeds) as a POSE in the active scene, or in the room when no scene runs.
6. Apply the level write and create the `ClassLevelAdvancement` receipt.
7. Record scene witnesses (`_record_witnesses`) into `receipt.witnesses` via `scene_witness_personas`,
   excluding inductee + officiant.

`convene_durance_at_site` pre-checks the same two gates (requirements + purchase) up front so a
doomed session is never drafted. `durance status` (telnet) surfaces both: the requirements-met
line and an "XP unlock: purchased / not purchased (cost N)" line.

### Site-Convened Sessions (#1700)

```python
from world.progression.services.advancement import convene_durance_at_site
from world.progression.exceptions import NoDuranceSiteError

# Opens the rite with the room's trainer-of-record as initiator: the registration rite for a
# character who has not registered, the level rite for one who has. The trainer must stand in
# the room and speaks the ritual's opening call. Convening again returns the rite that waits.
# Does NOT fire — the inductee's acceptance does (DuranceAdapter.should_auto_fire).
# Raises NoDuranceSiteError if no active DuranceTrainingSite with eligible trainer is here.
session = convene_durance_at_site(inductee_sheet=sheet, room=room)
```

Everyone in either Durance rite stands in one room, an NPC officiant included:
`refuse_apart(session)` refuses the rite otherwise, and a refused acceptance is rolled back by
`world.magic.services.sessions.join_session`, so the inductee can walk in and accept again.

### Launch Bootstrap + Late-Selection Recovery (#2121)

`seed_canonical_rituals()` (`world/seeds/game_content/magic.py`, the `"magic"` cluster) now
also creates `RitualOfTheDuranceFactory()` — previously the Ritual of the Durance row itself
existed only in test factories, so a fresh DB's `ritual draft "Ritual of the Durance"` failed
by name even with a live officiant present.

`seed_durance_officiants()` (`world/progression/seeds.py`, the `"progression"` cluster, after
`"character_creation"` and `"magic"`) seeds one NPC officiant `CharacterSheet` per
CG-selectable PROSPECT `Path` — built via `create_character_with_sheet` (the same non-CG path
NPCAsset promotion uses), given a level comfortably above the first Durance target (2) via
`set_primary_class_level`, and a matching `CharacterPathHistory` — each bound as
trainer-of-record via a `DuranceTrainingSite` at the canonical fallback starting room (see
`docs/roadmap/character-creation.md`). Idempotent and staff-edit-preserving: the officiant's
level/path-history are written only at first creation, never re-clobbered on a later seed run.

```python
from world.progression.services.advancement import select_initial_path
from world.progression.exceptions import PathAlreadySelectedError

# Late-selection recovery for a character created via a CG-bypassing path
# (finalize_gm_character GM-quickstart, NPCAsset -> PC promotion) that never
# writes CharacterPathHistory — permanently Durance-blocked otherwise
# (current_path_for_character stays None; assert_can_officiate can never
# establish lineage). Raises PathAlreadySelectedError if a path is already
# on record — one-time only, NOT a general path-change tool (cross_into_path
# is that seam). Deliberately does NOT call grant_path_magic. Also stamps a
# level-1 primary CharacterClassLevel when the character has none yet (#3038) —
# never overwrites an existing one.
select_initial_path(character, path)
```

`SelectPathAction` (key `select_path`, `actions/definitions/progression_rewards.py`) is the
action.run() seam both telnet (`durance selectpath <path name or id>`) and the web converge
on; only the 5 PROSPECT paths are offered.

**CG class-level stamp (#3038).** Before this, no production path ever wrote a
`CharacterClassLevel` for a player character — only `seed_durance_officiants`'s
NPCs got one — so `advance_class_level_via_session` raised
`AdvancementRequirementsNotMet` unconditionally for every real PC.
`world.classes.services.ensure_default_character_class()` centralizes the
shared placeholder `CharacterClass` get-or-create that used to be duplicated
across `seed_durance_officiants` and `seed_major_gift_technique_level_requirement`
in `world/progression/seeds.py`. CG finalize (`character_creation.services.
_apply_character_mechanics`) now calls `set_primary_class_level(character,
ensure_default_character_class(), 1)` for every finalized character, and
`select_initial_path` (above) does the same for CG-bypassing characters that
have none yet.

### Path Selectors (`selectors.py` — #1700)

```python
from world.progression.selectors import eligible_advanced_paths_for, resolve_advanced_path_by_name

# Active child Paths at the character's next level's stage (for the semi-crossing resolver).
# Empty when not at a stage boundary or no current path.
paths = eligible_advanced_paths_for(sheet)  # -> list[Path]

# Case-insensitive name match against eligible_advanced_paths_for(sheet); None if not found.
path = resolve_advanced_path_by_name(sheet, "Path of the Pale")  # -> Path | None
```

### XP Ledger Selector (`selectors.py` — #3748)

```python
from world.progression.selectors import character_xp_ledger

# One aggregate over the character's CharacterXP rows. Zeroes for a character
# nothing has moved on yet — rows exist only once something has.
ledger = character_xp_ledger(sheet)  # -> CharacterXPLedger(earned, spent, locked)
```

The single answer to "what has this player earned on, and invested in, this
character". Read by `GET /api/character-sheets/{id}/xp-ledger/` (the sheet's
Advancement tab card), the `CharacterXP` admin, and
`world.vitals.death_kudos._lifetime_xp_spent` — so the death-kudos cap (ADR-0131)
and the panel a player reads can never disagree.

---

## Stat points after character creation

Two pools raise a stat by one point (`STAT_POINT_VALUE`, 10 stored units) after creation. Both
refuse a non-stat trait, refuse when nothing is unspent, and refuse at the stat cap of the
character's level band. Each change writes a `traits.CharacterTraitChange` row
(`source=MATURATION` or `LEVEL_STAT_POINT`). A spend is never deleted: a reversal sets
`is_active` false and takes the point off the stat, and it comes back if the character qualifies
again. Both pools are spent on the web only, from the sheet's Growth section
(`StatPointPanel`, `MaturationPanel`). The endpoints are on the sheet viewset, for whoever plays
the character and staff: `GET /api/character-sheets/{id}/maturation/`,
`POST .../spend-maturation-point/`, `GET .../stat-points/` and `POST .../spend-stat-point/`.

### Maturation points (`services.maturation`, #2756, ADR-0172)

A character earns one point at each age in `MATURATION_MILESTONES` (`progression/constants.py`)
that `matured_years` has reached. There are no milestones past the last one.

- `CharacterSheet.maturation_floor` is the age the character was created at. Milestones at or
  below it never count, so a new character arrives with none. A starting age under
  `MATURATION_UNDERAGE_YEAR` costs `UNDERAGE_CG_POINT_COST` CG points. A sheet with floor 0
  keeps every milestone.
- A species with eternal youth never earns points.
- A `MaturationSpend` belongs to one milestone year and is active only while that year is at or
  below `matured_years`. The birthday tick (`vitals.aging.run_birthday_tick`) calls
  `sync_maturation_spends`, and so must every other writer of `matured_years`.

### Level stat points (`services.stat_points`, #3001, ADR-0205)

Every class level past the first gives one point (level 1 is the creation baseline). The balance
is derived as `level - 1` minus the active `LevelStatPointSpend` rows, so nothing is granted when
a level is reached. `apply_class_level_advance` calls `sync_level_stat_point_spends`, so a level
reversal takes the point back.

### Band caps

`MaturationStatCap` (admin label "Band caps") holds one row per `PathStage`. `stat_cap` caps any
single stat for both pools above, and for the GM stat raise. `skill_cap` caps skills and
specializations (blank means no cap; see [skills.md](skills.md)'s "Band skill cap").
`seed_maturation_stat_caps` (`progression/seeds.py`) creates missing rows with the starting stat
caps and never overwrites a staff edit.

---

## Good-sport kudos

Accepting an action request from another player earns a little kudos, paid once a week.

- When a request is accepted, `scenes.action_services` calls `services.engagement.accrue` for the
  accepting target. It skips when either side is a story NPC, when the target or initiator has no
  account, and when both are the same account.
- `accrue` keeps one `WeeklySocialEngagement` ledger per account. A new game week resets it on
  the next accrual. Each call adds one `engagement_events` and records the initiator once in
  `WeeklyEngagementInitiator`.
- The weekly rollover runs `grant_social_engagement_kudos`. It rolls once per event: the first
  point is certain, each further point is less likely (`GOOD_SPORT_CHANCE_BY_POINTS_LOCKED`,
  then `GOOD_SPORT_FLOOR_CHANCE`), and a week pays at most `GOOD_SPORT_WEEKLY_CAP`. The player
  is never shown the odds or the running total. A ledger is marked `granted` whatever it rolls.
- There is no minimum number of different initiators. The count is tracked and not read.
- The grant needs the `social_engagement` `KudosSourceCategory`. Without it the step logs a
  warning and does nothing.
- `accrue` also adds `default_amount` times `KudosDifficultyWeight.weight_for(band)` (1.0 when
  no row) to the ledger's `pending_points`. The weekly grant does not read `pending_points`, so
  neither the weight rows nor `default_amount` changes what is paid.

---

## API Endpoints

### Path Options (transition-generic)

- `GET /api/progression/path-options/` — Returns `{ current_path, options }` (`PathOptionsSerializer`); character resolved via `X-Character-ID` header
  - `current_path` — the character's current `Path` from `CharacterPathHistory`, or `null`
  - `options` — active child paths of the current path; empty when the character has no current path or the path has no children
  - **Transition-generic:** reused beyond Audere Majora; any feature needing "what can this character pick next?" should use this endpoint
  - **Selectors:** `current_path_for_character(character)` + `next_path_options(character)` in `world.progression.selectors`

### Path Intent

- `GET /api/progression/path-intent/` — Returns `{ intent: { id, intended_path: { id, name, stage, stage_display, description }, declared_at } | null }` (character via `X-Character-ID` header)
- `PUT /api/progression/path-intent/` — Declare intent; body `{ path_id }` (character via `X-Character-ID` header); upserts one `PathIntent` row per character sheet
- `DELETE /api/progression/path-intent/` — Clear declared intent (character via `X-Character-ID` header)

**Crossing pre-selection wire:** `PendingAudereMajoraOfferSerializer.get_intended_path_id` (`src/world/magic/serializers.py:2353`) reads the character's `PathIntent` and returns `intended_path_id` only when it is among the offer's `eligible_paths` — ensuring the Audere Majora dialog pre-selects the declared path.

### Select Path (late-selection recovery, #2121)

- `GET /api/progression/select-path/` — Returns `{ current_path, options }` (`InitialPathOptionsSerializer`) — `current_path` should be `null` for a character that needs this; `options` are the 5 PROSPECT paths (character via `X-Character-ID` header)
- `POST /api/progression/select-path/` — Select a starting path; body `{ path_id }` (PROSPECT-stage only); dispatches `SelectPathAction`; 400 when the character already has a `CharacterPathHistory` row (`PathAlreadySelectedError`) — a one-time recovery, not `PathIntentViewSet`'s general declare/replace

### Unlock Shop

- `GET /api/progression/unlocks/` — List purchasable unlocks for the played character; returns a paginated wrapper (`{ count, next, previous, page_size, num_pages, current_page, results: [...] }`)
  - Items are discriminated by `unlock_type`: `class_level` (authored `ClassLevelUnlock`), `thread_xp_lock` (next `ThreadXPLockedLevel` boundary), `skill_breakthrough` (a skill parked at an XP boundary, via `world.skills.services.skills_at_boundary`, #2115, with the `skill_id` field populated for that variant), or `language_breakthrough` (a language parked at an authored XP lock, via `world.species.language_progression.languages_at_lock`, #4090, with the `language_id` field populated for that variant); `requirements_met=False`/`locked_reason="Not yet authored"` when no `TraitRatingUnlock` exists yet for that boundary
  - Query parameter `unlock_type` filters the list to a single variant
  - Requires a played character (set by the Evennia session / test client)
- `POST /api/progression/unlocks/purchase/` — Purchase an unlock with XP; body `{ unlock_type, class_level_unlock_id }`, `{ unlock_type, thread_id, boundary_level }`, `{ unlock_type: "skill_breakthrough", skill_id }`, or `{ unlock_type: "language_breakthrough", language_id }` (#4090); dispatches `PurchaseUnlockAction` (`registry_key="purchase_unlock"`) and returns the action result on success. Telnet: `progression unlock language=<id>` (`CmdProgressionUnlock`, `src/commands/progression.py`)

**Web surface (#3045):** `AdvancementTab` sits in the sheet's Growth section. It shows its
spend cards only when the viewed character is the one being played. `RandomScenePanel` (the
random-scene targets) is on the XP and kudos page (`XpKudosPage`).

Its Breakthroughs and Class
Unlocks cards (`frontend/src/progression/components/advancement/`) are thin readers/writers
over this endpoint — no new backend surface was needed. Both cards render the server's
`xp_cost` verbatim and show a "Cost unset (staff)" marker rather than "Free" when
`xp_cost === 0` (the `ClassXPCost`/`TraitXPCost`-fallback sentinel — see "XP Cost System" and
"Unlock Types" above) — the UI never invents a number for an unauthored cost chart.

### Durance Readiness Hub (web, #3045)

- `GET /api/progression/durance/status/` — the web face of telnet `durance status`
  (`DuranceStatusView`, `world/progression/views.py`). Reuses the exact same selectors/services
  `CmdDurance._status` calls (`primary_class_level`, `check_requirements_for_unlock`,
  `eligible_advanced_paths_for`, `AudereMajoraThreshold`, `DuranceTrainingSite`) and returns
  the same information — no wider read than the player's own telnet prompt already shows them.
  Character resolved via the played character (`request.user.puppet`), like the Unlock Shop —
  no `X-Character-ID` header. Response (`DuranceStatusSerializer`):
  `{ level, target_level, is_tier_boundary, unlock_gate: { has_class_level,
  advancement_authored, requirements_met, failed_requirements, purchased, xp_cost,
  class_level_unlock_id, ready } | null, eligible_paths: [{ id, name }], intent: { path_id,
  path_name } | null, site_present }`. `unlock_gate` is `null` only when `is_tier_boundary` is
  true (that step belongs to Audere Majora, not the Durance).
- `POST /api/progression/durance/convene/` — the web face of telnet `durance convene`
  (`DuranceConveneView`). Calls `convene_durance_at_site` directly — a plain service call, not
  a registered Action, so this is not a `dispatch_player_action` seam — mirroring
  `CmdDurance._convene`. Returns `{ session_id }` on success; 400 with `{ detail }` (the
  exception's `user_message`) on any `ClassLevelAdvancementError` subclass (no site, tier
  boundary, unmet requirements, unpurchased unlock).

**Join, and the REST auto-fire parity fix:** the inductee then joins the drafted session via
the existing `POST /api/magic/rituals/sessions/{id}/accept/` (`RitualSessionViewSet.accept`,
`world/magic/views.py`) — same endpoint any ritual session uses. Before #3045, `accept()` had
no equivalent to telnet's auto-fire, so a site-convened Durance
session (drafted with no live initiator to separately call `fire`) would strand PENDING
forever when joined over REST. Both now call `world.magic.services.sessions.join_session`, which
accepts and, where `DuranceAdapter.should_auto_fire` says so, fires in the same transaction;
`accept()` then returns `{ detail, fired: true }` instead of a session-detail body once the session (and
its row) is gone. Every other adapter's `should_auto_fire` returns `False`, so this is a no-op
for ordinary sessions drafted via `ritual draft` — they still complete only on an explicit
initiator `fire`.

**Web surface (#3045):** the Advancement tab's Durance card (`DuranceCard.tsx`) shows the status.
Convening, the testament and accepting happen in the room, in `RoomRituals` on `/game` (see
`frontend/src/rituals/CLAUDE.md`). The card also holds intent declare/clear, which reuses the **existing** `PathIntent` seam (`usePathIntent`/
`useDeclarePathIntent`/`useClearPathIntent`, #954) against this card's own `eligible_paths`
list. It deliberately does NOT read `GET /api/progression/path-options/`
(`useNextPathOptions`) for that list — `next_path_options` is unfiltered by stage, a
materially different query from `eligible_advanced_paths_for` (see "Path Selectors" above).

### Account Progression Dashboard
- `GET /api/progression/account/` - Current user's XP balance, kudos balance, recent transactions, and claim options

**Query Parameters:**
- `limit` (int) - Max transactions per type (default: 50, max: 200)
- `offset` (int) - Pagination offset (default: 0)

**Response shape:**
```json
{
    "xp": {"total_earned": 100, "total_spent": 20, "current_available": 80},
    "kudos": {"total_earned": 50, "total_claimed": 10, "current_available": 40},
    "xp_transactions": [...],
    "kudos_transactions": [...],
    "claim_categories": [...]
}
```

### Per-Character XP Ledger (#3748)
- `GET /api/character-sheets/{id}/xp-ledger/` — what this character earned and what was
  spent on them. **Owner-only** (`_check_ownership`: whoever plays the character now, and
  staff, #5766): XP is the player's business, not
  something a visitor reads off a public sheet. Lives on the sheet viewset, not
  `/api/progression/`, because the question is per-character; the account dashboard above
  stays the account-wide view.

**Response shape:**
```json
{"earned": 1240, "spent": 900, "locked": 60}
```

Frontend: `XpLedgerCard` (`frontend/src/progression/components/advancement/`), mounted
at the top of the sheet's Advancement tab. It sits outside that tab's
`isActiveCharacter` gate — it reads by sheet id and writes nothing, so it does not care
which character is currently puppeted.

### Path Intent (`services.path_intent` — #1348)

```python
from world.progression.services.path_intent import set_path_intent, clear_path_intent

# Declare or replace the character's intended next path (re-declaring overwrites).
intent = set_path_intent(sheet, path)   # -> PathIntent

# Clear the declared intent (idempotent — no error if absent).
clear_path_intent(sheet)
```

These are the single mutation seam shared by the web `PathIntentViewSet` (`PUT` / `DELETE`) and
the telnet `CmdPathIntent` via `SetPathIntentAction` / `ClearPathIntentAction`. The answer says
"Path" once when the path's name already begins with "Path of".

---

## Actions (#1348)

Seven REGISTRY, `target_type=SELF` actions in `actions/definitions/progression_rewards.py`
close the ADR-0001 "web bypasses actions" gap — web views and telnet commands now converge
on the same `action.run()` seam:

| Action key | Class | Wraps |
|---|---|---|
| `claim_kudos` | `ClaimKudosAction` | `claim_kudos_for_xp` |
| `nominate` | `NominateAction` | `services.nominations.nominate` (#3738) |
| `withdraw_nomination` | `WithdrawNominationAction` | `services.nominations.withdraw_nomination` (#3738) |
| `claim_random_scene` | `ClaimRandomSceneAction` | `services.random_scene.claim_random_scene` |
| `reroll_random_scene` | `RerollRandomSceneAction` | `services.random_scene.reroll_random_scene_target` |
| `set_path_intent` | `SetPathIntentAction` | `services.path_intent.set_path_intent` |
| `clear_path_intent` | `ClearPathIntentAction` | `services.path_intent.clear_path_intent` |

---

## Telnet Commands

Defined in `commands/progression.py` (training/unlock), `commands/progression_rewards.py`
(#1348, kudos/nominate/random-scene/path-intent), and `commands/durance.py` (#1700, Durance
readiness + site-convene); all use namespaced subverb commands to avoid one-word key collisions.
The training, unlock and reward verbs are typed through the command handler in
`integration_tests/test_earning_your_keep_journeys.py` (#3657 tranche 12). A kudos claim too
small to pay any XP is refused by `claim_kudos_for_xp` before the claim is written: it used to
write and roll back, and the idmapper-shared `KudosPointsData` kept the rolled-back amount
until the cache next flushed.

### `training` — Manage weekly skill-training allocations

```
training                           — list allocations and weekly AP budget
train skill add skill=<id> ap=<n> [mentor=<id>]
train skill add spec=<id> ap=<n> [mentor=<id>]
train skill update id=<id> [ap=<n>] [mentor=<id>]
train skill remove id=<id>
```

Dispatches `ManageTrainingAction` (`registry_key="manage_training"`) through the same
`dispatch_player_action` seam the web API uses.

**Web surface (#3045):** the Advancement tab's Training card
(`frontend/src/progression/components/advancement/TrainingCard.tsx`) is a thin reader/writer
over `TrainingAllocationViewSet` (`GET`/`POST`/`PATCH`/`DELETE
/api/skills/training-allocations/`, `src/world/skills/views.py:161-287`) — no new backend
surface was needed. The mentor picker is the same generic Persona search other invite/mentor
pickers use (`usePersonaSearch`) — no eligible-mentor filtering exists or is invented here;
this does not preempt the NPC-trainer check-composition design question (#2740/#2741).

### `progression` — Browse/purchase XP unlocks

```
progression unlocks              — list class-level, thread XP-lock, skill-breakthrough, and
                                    language-breakthrough unlocks
progression unlock class=<id>    — purchase a class-level unlock
progression unlock thread=<id> level=<n>
                                 — purchase a thread XP-lock boundary
progression unlock skill=<id>    — purchase a skill's XP-boundary breakthrough (#2115)
progression unlock language=<id> - purchase a language's XP-lock breakthrough (#4090)
```

`progression unlocks` reads the same service functions as `GET /api/progression/unlocks/`.
`progression unlock` dispatches `PurchaseUnlockAction`
(`registry_key="purchase_unlock"`). See `docs/systems/skills.md`'s "XP Boundaries" section
for the skill-breakthrough purchase's mechanics (rust payoff, ephemeral dev points,
`purchase_skill_breakthrough`); see species.md's "Language Mechanics" section ("Language
XP locks and breakthroughs") for the language-breakthrough purchase's mechanics
(`purchase_language_breakthrough`, #4090).

`progression unlocks` also prepends the caller's **XP balance** (`ExperiencePointsData
.current_available` plus the character's locked XP, named apart when there is any, #5828) and last-5 `XPTransaction` rows (#2122) — the only telnet display of
account XP; previously it only leaked into failed-purchase error text. Account lookup mirrors
`CmdKudos._show_balance`'s pattern exactly (`get_account_for_character`, `world.roster
.selectors`), so a stray character with no active tenure reports a zero balance rather than
erroring. Deliberately not duplicated onto `sheet` — one canonical place avoids two surfaces to
keep in sync (see `CmdProgressionUnlock._render_xp_balance` in `commands/progression.py`).

### `kudos` — Claim kudos for XP (#1348)

```
kudos                          — show kudos balance and claim categories
kudos claim <category_id> <n> — claim <n> kudos via category for XP
```

Dispatches `ClaimKudosAction` (`registry_key="claim_kudos"`); mirrors the web
`ClaimKudosView`.

### `nominate` — Nominate another player's character for good RP (#1348, #3738)

```
nominate                          — list your nominations this week (they cannot see these)
nominate <pose|journal> <id>      — nominate the writer of that piece
nominate remove <pose|journal> <id> — take a nomination back
```

Dispatches `NominateAction` / `WithdrawNominationAction` (`registry_key="nominate"` /
`"withdraw_nomination"`); mirrors the web `NominationViewSet`. Replaced the `vote`
command and its budget in #3738.

### `rscene` / `randomscene` — Weekly random-scene bounties (#1348)

```
rscene                — list weekly targets
rscene claim <id>     — claim a target (must share a scene with them)
rscene reroll <id>    — reroll a target slot (once per week)
```

Dispatches `ClaimRandomSceneAction` / `RerollRandomSceneAction`
(`registry_key="claim_random_scene"` / `"reroll_random_scene"`); mirrors the web
`RandomSceneViewSet`.

### `durance` — Ritual of the Durance readiness hub (#1700)

```
durance [status]                      — show level, unlock gate, eligible paths, intent, site
durance intent <path name or id>      — declare path intent (reuses SetPathIntentAction)
durance intent clear                  — clear path intent (reuses ClearPathIntentAction)
durance convene                       — open a site-convened Durance session at this room
durance selectpath <path name or id>  — one-time recovery: pick a path when you have none on
                                         record at all (SelectPathAction, #2121)
```

`durance convene` calls `convene_durance_at_site` and echoes the session pk. The inductee
then completes the rite via `ritual join <id> testament=<oration> [path=<name>]`. For a
live-officiant ceremony the trainer drafts with `ritual draft`, the inductee joins, and
the initiator fires with `ritual fire <id>`.

**Web surface (#3045):** see "Durance Readiness Hub (web, #3045)" under API Endpoints above —
the Advancement tab's Durance card reaches the identical readiness hub, and `RoomRituals` the
convene and (now auto-firing) join flow, over REST.

The path intent is declared with `durance intent` above (the `pathintent` command was removed in #5406;
it did the same thing). It dispatches `SetPathIntentAction` / `ClearPathIntentAction`
(`registry_key="set_path_intent"` / `"clear_path_intent"`); mirrors the web
`PathIntentViewSet` (`PUT` / `DELETE`).

---

## Integration Points

- **Mechanics**: Development rate modifiers from distinctions (e.g., Spoiled reduces physical skill development by 20%) are applied via `get_modifier_total(sheet, modifier_target)` with string-based ModifierTarget lookup (pending target FK).
- **Traits**: `DevelopmentPoints.award_points()` auto-applies to `CharacterTraitValue`.
- **Classes**: `ClassLevelUnlock`, `ClassXPCost`, and requirements reference `CharacterClass` and class levels.
- **Scenes**: Scene completion (`on_scene_finished`) settles reaction windows (the vote-budget
  bonus went with votes in #3738). It does
  not award development points — development comes from resolved checks (hooked at the
  `perform_check` chokepoint, #3039 — see "Check-based accrual" above) and GM fiat
  (`GMAwardAction`). Awarding development from scene participation itself (independent
  of any check resolved within it) is recorded as intent in
  `docs/roadmap/planned-systems.md`.
- **Character Creation**: CG-to-XP conversion via `award_cg_conversion_xp()` creates locked (non-transferable) `CharacterXP`.
- **Vitals — death kudos (#3748)**: `world.vitals.death_kudos` sizes the graceful-death
  kudos cap (ADR-0131) on `character_xp_ledger(sheet).spent`. Every XP purchase feeds
  that number through `spend_xp_for_character`; before #3748 only CG conversion did, so
  the cap was the CG-locked amount rather than a lifetime spend.
- **Magic — Ritual of the Durance (#1352):** `advance_class_level_via_session` is
  dispatched by `fire_session` for the "Ritual of the Durance" `Ritual` row (seeded via
  `RitualOfTheDuranceFactory`). The `ClassLevelAdvancement` receipt links back to the
  `Ritual`, the scene, and the officiant. `AudereMajoraCrossing` (magic app) and
  `ClassLevelAdvancement` both inherit `AbstractClassLevelAdvancement` and share the
  `apply_class_level_advance` spine.
- **Magic (Spec A)**: XP sinks for thread progression live in `world.magic.services`:
  - `accept_thread_weaving_unlock(learner, offer)` (returns `LessonPurchase`, #4456) / `compute_thread_weaving_xp_cost(unlock, learner)` — Path-multiplied XP spend that opens a new thread anchor kind via `ThreadWeavingUnlock` → `CharacterThreadWeavingUnlock`
  - `cross_thread_xp_lock(character, thread, target_level)` — XP charged when a thread crosses a `ThreadXPLockedLevel` boundary. This is reachable on the web via the legacy `POST /api/magic/threads/{id}/cross-xp-lock/` action and on both web and telnet through the shared `PurchaseUnlockAction` seam in the Unlock Shop (`/api/progression/unlocks/purchase/` and `progression unlock thread=<id> level=<n>`).
  See `docs/systems/magic.md` for the full thread model lineup.

---

## Admin

All models are registered with appropriate filters, search, and inline editing:

- **Rewards**: `ExperiencePointsDataAdmin`, `XPTransactionAdmin`, `DevelopmentPointsAdmin`, `DevelopmentTransactionAdmin`
- **Character XP ledger (#3748)**: `CharacterXPAdmin` (counters read-only — they are
  maintained by `services.xp_ledger`, and hand-editing `total_spent` silently resizes the
  death-kudos cap), `CharacterXPTransactionAdmin` (view-only receipts)
- **Kudos**: `KudosSourceCategoryAdmin`, `KudosClaimCategoryAdmin`, `KudosPointsDataAdmin` (with transaction link), `KudosTransactionAdmin`
- **Unlocks**: `XPCostChartAdmin` (with `XPCostEntryInline`), `ClassXPCostAdmin`, `TraitXPCostAdmin`, `ClassLevelUnlockAdmin`, `TraitRatingUnlockAdmin`, `CharacterUnlockAdmin`
- **Requirements**: Individual admin classes for each requirement type, `MultiClassRequirementAdmin` (with `MultiClassLevelInline`)
- **Paths**: `CharacterPathHistoryAdmin` with `list_select_related` for performance
