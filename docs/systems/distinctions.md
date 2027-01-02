# Distinctions System

Character advantages and disadvantages that mechanically modify stats, rolls, and abilities.
No CG stage of its own -- since #3675 each CG chapter (the Gift tradition step, the
Glimpse, Lineage answers, Appearance, the personality grid on Final Touches (#5381), since #3709 the enemy, and
since #4124 the beats of a life) offers the distinctions that belong to it, each line
hanging off the thing the player is answering (a tag, an answer, a schooling line, a
question, an enemy reason or degree, an Appearance section, a beat) with a first look
pinned per Beginning; see "CG Integration" below, `docs/systems/character_creation.md`
and ADR-0282. The personality and history catalogue's home is the Backgrounds chapter:
a distinction no beat offers is unreachable in CG, so the beat library is authored from
the catalogue backward.

**Source:** `src/world/distinctions/`
**API Base:** `/api/distinctions/`

---

## Enums (types.py)

```python
from world.distinctions.types import (
    DistinctionOrigin,     # CHARACTER_CREATION, GAMEPLAY, GM_AWARD, ACHIEVEMENT_AUTO_GRANT,
                            # CONSEQUENCE_POOL, ENDORSEMENT_THRESHOLD, SPECIES,
                            # UNLOCK_PURCHASE, STAFF
    OtherStatus,           # PENDING_REVIEW, APPROVED, MAPPED
)

# Typed data structures
from world.distinctions.types import (
    ValidatedDistinction,    # Dataclass for validated add operations
    DraftDistinctionEntry,   # TypedDict for draft_data storage
)
```

---

## Models

### Lookup Tables (SharedMemoryModel - cached, rarely change)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `DistinctionCategory` | Categories like Physical, Mental, Social | `name`, `slug`, `description`, `display_order` |
| `DistinctionTag` | Searchable tags | `name`, `slug` |
| `Distinction` | The advantage/disadvantage definition | `name`, `category`, `cost_per_rank`, `max_rank`, `is_variant_parent`, `allow_other`, `secret_by_default`, `default_secret_level`, `final_touches_prompt` (#4846: the optional question the card asks at Final Touches, `FinalTouchesPrompt`), `asks_figure_name` (#4872: a person card; the player names the figure when picking it, the name lands in the pick's `notes`) |
| `DistinctionEffect` | Mechanical effects | `distinction`, `target` (FK `mechanics.ModifierTarget`), `value_per_rank`, `scaling_values`, `amplifies_sources_by`, `grants_immunity_to_negative`, `modifier_size` (#4638, check lane: on a check-scoped target the effect counts as the check value table's number at the holder's level and the size its held rank names; this field is the rank-1 size; blank keeps the flat per-rank value; Paramount refused; a size on a maneuver-effect target is refused unless its kind is damage, to-hit or partial protection, which are valued from their own lane, #4783, #4876; `amount_input`, `amount_per`, `amount_cap` and their anchors (`DerivedAmountMixin`, #4878): the amount per step of an input read at evaluation time (character level, a thread on a named trait or facet, a named check's rank, or, on technique and Strike damage only, the soak of the opponent hit, #4892), never with a size; see `docs/systems/checks.md`, ADR-4638-A and ADR-4660-A), `description` |
| `DistinctionEffectRankSize` | The size a sized effect has from one rank up (#4660, ADR-4660-A) | `effect` (FK `DistinctionEffect`, CASCADE, related_name `rank_sizes`), `rank` (2 or more, at most the distinction's `max_rank`), `size` (`ModifierSize`, Paramount refused). Unique (effect, rank). `DistinctionEffect.size_at_rank(rank)` takes the highest row at or below the rank, else `modifier_size`; a sized effect with no rows is the same size at every rank. Rank never multiplies a sized effect on checks. Edited as an inline on the standalone `DistinctionEffect` admin page (Django cannot nest it under the distinction page's effect inline). |
| `DistinctionCrashoutCondition` | A condition a card builds on its holder on a crashout (#5381): a failed roll its player said is about a goal, a like or a struggle | `distinction` (FK, CASCADE, related_name `crashout_conditions`), `condition` (FK `conditions.ConditionTemplate`, PROTECT, related_name `distinction_crashout_rows`), `amount` (severity added on each crashout, 1 or more, before the holder's build rate for the condition; rank does not multiply it), `needs_goal_tag` (apply only when the failed roll was about a goal). Unique (distinction, condition, needs_goal_tag). Read by `world.quirks.check_context.run_crashout` for every card the character holds except a cover story; see `docs/systems/quirks.md`, "The crashout". Anger Issues and Vainglorious use it on any crashout; Hubris names Dismay itself with `needs_goal_tag`. Edited as an inline on the distinction's admin page. Staff author the rows; none is created by code. |
| `SocialFatiguePresenceRule` | How much more or less social fatigue a card's holder pays, by who else is present (#5381). One row for a card (Extrovert, Introvert) | `distinction` (OneToOne, CASCADE, related_name `social_fatigue_presence_rule`), `percent_alone`, `percent_per_other`, `least_percent`, `most_percent`: signed percents on the cost, as a fatigue cost lever is written (-10 pays 9 of 10). Check constraint `least_percent <= most_percent`. `percent_for(others)` is `percent_alone + percent_per_other x others`, held between least and most. Extrovert is 0, -10, -90, 0; Introvert is -60, 10, -50, 0. Read by `world.fatigue.services.social_presence_percent` for the social pool only, summed over the cards the character holds (a cover story's card is not read), and added to the fatigue cost levers, so Shy's +50 and a 50 percent cut cancel. Rank does not multiply it. See `fatigue.md` |

**Mutual exclusion is not a separate model.** `Distinction.mutually_exclusive_with` is a
symmetrical self-referential `ManyToManyField` — adding `a.mutually_exclusive_with.add(b)`
automatically makes the pair conflict in both directions. There is no
`DistinctionMutualExclusion` model/table.

**There is no `effect_type` enum/column.** `DistinctionEffect` targets a single
`mechanics.ModifierTarget` row, and the effect's *kind* is derived on read from
`target.category.name` — not stored as a separate discriminator. The consumer loop
(`create_distinction_modifiers` / `update_distinction_rank`, `world/mechanics/services.py`)
branches on `target.category.name`:
- `category.name == "resonance"` (`RESONANCE_CATEGORY_NAME`) — skipped by the ordinary
  `ModifierSource`/`CharacterModifier` loop entirely; see "Distinction → Resonance (#1834)"
  below for how this axis is actually granted.
- `category.name == "power"` (`POWER_CATEGORY_NAME`), optionally gated by
  `target.target_resonance` — still writes a normal `CharacterModifier` row (this is the
  **potency** axis; see below).
- Everything else (stat, affinity, goal, …) — writes a normal `CharacterModifier` row as
  always, via `ModifierSource(distinction_effect=effect, character_distinction=...)`.

### Character Data (models.Model - per-character instances)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CharacterDistinction` | Character's acquired distinctions | `character` (FK → `character_sheets.CharacterSheet`), `distinction`, `rank`, `origin`, `is_temporary`, `notes`, `secret` (→ `secrets.Secret`), `is_cover` (#4872: a cover story held in a secret answer's place; grants nothing) |
| `CharacterDistinctionOther` | Freeform "Other" entries | `character` (FK → `character_sheets.CharacterSheet`), `parent_distinction`, `freeform_text`, `status`, `staff_mapped_distinction` |

Both `character` FKs point at **`CharacterSheet`**, not `ObjectDB` (#2608 — the first
re-point in the ObjectDB FK audit). `CharacterSheet.pk ==
ObjectDB.pk` (primary-key O2O), so the change was a pure `AlterField`. Read
`character_distinction.character` and get the sheet directly — no `.sheet_data` hop.

A character holds a distinction once: `characterdistinction_unique_plain` is a unique
constraint on (`character`, `distinction`). From #3739 to #5283 a distinction could be
held once per feature (a trait or a marking), to carry a feature's Alluring, Menacing or
Majestic quality. That storage is removed (ADR-5283): a striking feature is stored as the
allure, menace or majesty modifier itself, with the feature as the modifier's source, and
no distinction stands for a quality. See [forms.md](forms.md), "Striking features".

---

## Post-CG acquisition — the `grant_distinction` seam (#2037)

Character creation grants distinctions through `CharacterDraft.draft_data` and
`_create_distinction_modifiers_bulk` (`world.character_creation.services`) — the CG-only path.
Every **in-play** (post-CG) acquisition or rank-up, from any source, goes through exactly one
function: `world.distinctions.services.grant_distinction(character, distinction, *, origin,
rank=None, source_description="")`. It is the single writer of `CharacterDistinction` outside
CG finalization and Django admin — no in-play caller re-implements the create/rank-up branching.

**Staff edit mode (#4221, `world.distinctions.staff`):** `staff_add_distinction` (origin
`STAFF`, through `grant_distinction`; exclusions and the rank range hold;
it also mints the default Secret, grants the codex and links the Glimpse, as CG does),
`staff_set_distinction_rank` (up or down, modifiers recalculated) and `staff_remove_distinction`
(modifiers and Secret torn down, the row deleted). No XP, no `SheetUpdateRequest`, no narrative.

**Semantics:**

- `rank=None` **advances one step**: 1 for a brand-new grant; `current.rank + 1` (clamped to
  `distinction.max_rank`, a no-op returning the row unchanged if already at max) for an existing
  holder.
- An explicit `rank` **sets/raises only — never lowers**: a no-op if `rank <= current.rank`.
  Monotonic, matching the "rank-down never claws back" ethos `reconcile_distinction_resonance_grants`
  already established.
- **`origin` is first-acquisition provenance, not latest-touch** — it is stamped once, at
  creation, and is **never rewritten by a rank-up**. A GM re-award/rank-up of a distinction
  originally earned via `ENDORSEMENT_THRESHOLD` keeps that origin; the `origin` kwarg on a
  rank-up call is accepted but has no effect on an existing row. Deliberate (#2037 review
  fold-in) — a future toucher must not "fix" this into latest-touch without realizing it's
  ratified.
- Internally: mutual/variant exclusion check → branch on existing `CharacterDistinction` → create
  (`world.mechanics.services.create_distinction_modifiers`) or bump-and-recalculate
  (`update_distinction_rank`) → narrate via `send_narrative_message` (ABILITY category) → return
  the row. The modifier/resonance-seed cascade (see "Distinctions grant/shape Resonance" below)
  fires automatically either way, since both branches reuse the same CG-time modifier services.
- **XP path via SheetUpdateRequest (#2628).** Player-initiated requests to add or
  remove distinctions go through a `SheetUpdateRequest` model — the player
  submits with justification, the GM at their table approves or denies, and XP
  is auto-debited on approval. The sign-based cost model: adding a beneficial
  distinction (positive `cost_per_rank`) costs XP; adding a detrimental one
  (negative `cost_per_rank`) is free; removing is the inverse. The GM-direct
  path (`gm_award_distinction`) creates an auto-approved request — same XP model,
  no free bypass, ensuring consistency. Automated sources (achievement,
  consequence pool, endorsement threshold) continue to call `grant_distinction`
  directly with no XP charge — those are system-driven rewards, not purchases.
  CG-time distinctions remain point-costed (`Distinction.calculate_total_cost`); that
  budget economy does not extend past character creation.

## Table routing on top of the request framework (#2631, on the #2628 engine)

`gm.TableUpdateRequest` (kind `DISTINCTION_CHANGE`, payload on
`gm.DistinctionChangeRequestDetails`) is the table-routed, web-first face of the #2628
`SheetUpdateRequest` framework above:

- A player at a GM table submits a concrete add/rank-up/remove with a `Reason:`
  (`world.gm.services.submit_distinction_change_request`).
- **Review pool (#2631 ruling):** staff, or any GM whose table the requesting persona
  actively sits at (`gm_may_review_for_persona`) — shopping among GMs who know you is
  allowed; a GM the player has never sat with never sees their sheet. The same rule
  gates the #2628 `review_sheet_update` action.
- Approval (`signoff_table_update_request`) creates AND approves a `SheetUpdateRequest`
  through `create_sheet_update_request` + `approve_sheet_update_request` — XP auto-debits
  atomically on the sign-based model, the change fires, and the table request goes
  straight to COMPLETED. Insufficient XP fails loud and leaves it PENDING. There is no
  separate player accept step.

### Exclusion checks

`check_distinction_exclusions` (`services.py`; public since #5292, which also calls it before
a Glimpse write saves anything) is a service-layer port of
`DraftDistinctionViewSet._check_mutual_exclusions`/`_check_variant_exclusions` — the same
`mutually_exclusive_with` (symmetrical M2M) and variant-sibling rules the CG draft view enforces,
run against a character's **currently-held** distinctions instead of a draft. It raises
`DistinctionExclusionError` (`world.distinctions.exceptions`, carries a `user_message`) instead
of a DRF `ValidationError`, since `grant_distinction` has non-HTTP callers (GM action, telnet,
achievement engine, consequence-effect handler, resonance-threshold check).

**In-play exclusion behavior differs from CG:** at CG time an exclusion conflict never blocks a
stage (no stage owns distinctions, #3675) -- `offers.offers_for` marks the conflicting offer
`is_locked` with a `lock_reason` (`"Cannot be held with {other.name}"`), so only that one choice
is unpickable; every other offer in the chapter stays open. In play, every calling source catches
`DistinctionExclusionError` at its own call site and **skips just that grant** — logging it and
continuing — rather than failing the surrounding operation (an achievement award, a
consequence-pool resolution, an endorsement's resonance grant). This mirrors
`_apply_capture`'s `AlreadyCapturedError` skip pattern in `world/checks/consequence_resolution.py`.
The one exception is the GM action/telnet path, which surfaces the conflict as a failed action
(`exc.user_message`) since a GM issuing the award is present to see and correct it.

### The five ratified sources

| `DistinctionOrigin` | Caller | Where |
|---|---|---|
| `GM_AWARD` | `GMAwardDistinctionAction` (`registry_key="gm_award_distinction"`, JUNIOR-tier `MinimumGMLevelPrerequisite`, staff bypass) — now goes through the `SheetUpdateRequest` framework (#2628): creates an auto-approved request and processes it (XP debited on the sign-based model). Supports add (default) and remove (`/remove` switch). Telnet face `CmdGrantDistinction` (`grant_distinction <character>=<distinction slug>[,rank]` / `grant_distinction/remove <character>=<slug>`) in `src/commands/grant_distinction.py` | `src/actions/definitions/distinctions.py` |
| `UNLOCK_PURCHASE` | `SubmitSheetUpdateRequestAction` (player-initiated, `registry_key="submit_sheet_update"`) → GM approves via `ReviewSheetUpdateRequestAction` (`registry_key="review_sheet_update"`, JUNIOR-tier). `SheetUpdateRequest` model tracks PENDING → APPROVED/DENIED. XP auto-debited on approval (#2628). Telnet face `CmdSheetRequest` (`sheet/request add <slug> justification=<text>`, one rank a request, `sheet/request remove <slug> justification=<text>`, and `cancel`, `approve` or `deny <id>`) in `src/commands/sheet_request.py` | `src/world/distinctions/services.py` (`create_sheet_update_request` / `approve_sheet_update_request`); `src/actions/definitions/distinctions.py` |
| `ACHIEVEMENT_AUTO_GRANT` | `RewardType.DISTINCTION` on `achievements.RewardDefinition` (`distinction` FK, nullable, mirrors `modifier_target`) dispatched by `apply_achievement_rewards` → `_grant_distinction` | `src/world/achievements/services.py`. `AchievementReward.reward_value` parses as an explicit rank when a valid int, else `rank=None` (advance one step — **not** a no-op, unlike `_grant_bonus`'s parse-or-skip for BONUS rewards) |
| `CONSEQUENCE_POOL` | `EffectType.GRANT_DISTINCTION` on `checks.ConsequenceEffect` (`distinction` FK, CASCADE, mirrors `property`; `distinction_rank` nullable, mirrors `property_value`, null = advance one step) dispatched by the `_grant_distinction` handler | `src/world/mechanics/effect_handlers.py`, registered in the `EffectType` → handler dispatch table |
| `ENDORSEMENT_THRESHOLD` | `check_distinction_rank_thresholds(character_sheet, resonance)`, called from `grant_resonance` only for `ACCELERATED_GAIN_SOURCES` (sustained in-character endorsement play) | `src/world/magic/services/distinction_resonance.py` — see "Reverse direction — resonance thresholds rank up a held distinction (#2037)" below for the full mechanic (ranks up held distinctions only, never mints a new grant, multi-level catch-up) |

The other origins: `SPECIES` (a species gift's forced drawback), `STAFF` (staff edit mode),
`CHARACTER_CREATION` (finalize) and `GAMEPLAY` (a system consequence of play that fits no other
source, such as the drawback re-applied when a character leaves a Tradition).

All five sources are lazy-imported callers of the single seam — none reimplements exclusion
checking, the create/rank-up branch, or the narrative message.

---

## Distinctions grant/shape Resonance (#1834)

A distinction can affect a character's `magic.Resonance` standing along **two independent
axes**. Both are authored per-distinction; neither is automatic.

### Standing / currency axis — `DistinctionResonanceGrant`

`DistinctionResonanceGrant` (`world/magic/models/grants.py` — lives in `world.magic`, not
`world.distinctions`, per ADR-0010: the general primitive `magic.Resonance` must not import
back into a dependent app) is a sidecar join authoring two rank-scaled currency knobs for a
`(distinction, resonance)` pair:

| Field | Purpose |
|-------|---------|
| `distinction` | FK → `distinctions.Distinction` |
| `resonance` | FK → `magic.Resonance` |
| `flat_amount_per_rank` | Flat resonance seeded per rank held in the distinction |
| `earn_rate_bonus_per_rank` | Percent bonus to the character's *earn rate* for this resonance, per rank |

Two consumer services in `world/magic/services/distinction_resonance.py`:

- **`reconcile_distinction_resonance_grants(character_distinction)`** — called at grant time
  by `create_distinction_modifiers` and at rank-change time by `update_distinction_rank`
  (`world/mechanics/services.py`). For every `DistinctionResonanceGrant` authored on the
  distinction: `get_or_create`s a `CharacterResonance` row for that resonance (establishing
  the character in it even before any seed is owed), then tops off a rank-scaled flat seed
  (`flat_amount_per_rank * rank`) via `grant_resonance(..., source=GainSource.DISTINCTION,
  source_character_distinction=character_distinction)`. Ledger-idempotent: sums this
  distinction's prior `DISTINCTION`-source grants for the resonance and only grants the
  shortfall. A second reconcile at the same rank grants 0; a rank-down never claws back
  (`CharacterResonance.lifetime_earned` is monotonic).
- **`distinction_earn_rate_for(character_sheet, resonance)`** — sums
  `earn_rate_bonus_per_rank * rank` across all of a character's distinctions that grant a
  bonus for `resonance`. Read by `grant_resonance` (`world/magic/services/resonance.py`) to
  scale up `amount` **before** writing, but only when `source` is one of
  `ACCELERATED_GAIN_SOURCES` (ADR-0041 — perception/presence-driven sources a character
  actively performs to be seen). Authored/system sources — including the `DISTINCTION` seed
  itself, to avoid a circular self-accelerating grant — are in `NON_ACCELERATED_GAIN_SOURCES`
  and are never scaled. Every `GainSource` member is asserted to land in exactly one of the
  two sets (a total-classification test in `world/magic/tests/`).

`GainSource.DISTINCTION` (`world/magic/constants.py`) is the ledger discriminator for the
seed grants above; `ResonanceGrant.source_character_distinction` is its typed source FK.

Wired at both distinction-acquisition sites: gameplay grant/rank-up
(`create_distinction_modifiers` / `update_distinction_rank`) and character creation
(`_create_distinction_modifiers_bulk` in `world/character_creation/services.py`, followed by
`recompute_aura` after `CharacterAura` is created during `finalize_magic_data`).

### Reverse direction — resonance thresholds rank up a held distinction (#2037)

`DistinctionResonanceRankThreshold` (`world/magic/models/grants.py`, beside
`DistinctionResonanceGrant`, same ADR-0010 placement) authors the opposite direction:
`(distinction, resonance, rank)`-unique rows saying "reaching `lifetime_earned_threshold`
lifetime-earned in this resonance unlocks this rank of this distinction."

Consumer: `check_distinction_rank_thresholds(character_sheet, resonance)`
(`world/magic/services/distinction_resonance.py`), called from `grant_resonance` **only when
`source` is in `ACCELERATED_GAIN_SOURCES`** — the "sustained endorsements" identity-
reinforcing-play cluster. Semantics:

- **Ranks up held distinctions only** — never mints a new `CharacterDistinction`; only rows
  whose threshold matches exactly `current_rank + 1` are candidates. That keying is also the
  re-fire guard: once a threshold fires, `current_rank + 1` moves past it, so repeated
  over-threshold grants are no-ops.
- **Multi-level catch-up loops to the final state** — one grant that crosses several
  thresholds ranks all the way up in that call (deterministic final state per grant), rather
  than one rank per grant.
- Rank-ups go through `grant_distinction(..., origin=DistinctionOrigin.ENDORSEMENT_THRESHOLD)`
  (`world/distinctions/services.py`), so the modifier/resonance-seed cascade fires normally;
  a `DistinctionExclusionError` is caught, logged, and skipped.
- **Never fires for `DISTINCTION`-source grants** (that source is not in
  `ACCELERATED_GAIN_SOURCES`), preventing a feedback loop where a distinction's own resonance
  seed re-triggers its own rank-up. The whole check is one query when no thresholds match;
  a crash in it is caught in `grant_resonance` (`logger.exception`) so the resonance grant
  itself always stands — mirrors the `PROJECT_CONTRIBUTION` bonus-isolation precedent in
  `world/projects/services.py`.

### Potency axis — POWER-category `DistinctionEffect`

A distinction expresses **potency** for a resonance (as opposed to standing/currency above)
using the ordinary authoring surface — a `DistinctionEffect` whose `target` is a
POWER-category `ModifierTarget`, optionally gated by `target.target_resonance`. This writes a
normal `CharacterModifier` row (unaffected by the resonance-category skip described in
"Enums" above). Two consumers read it: a technique cast's FLAT power stage
(`_derive_power` in `world/magic/services/techniques.py`), and a standalone thread pull via
`power_flat_bonus_for_resonance` (`world/mechanics/services.py`) folded in by
`_fold_distinction_pull_bonus` (`world/magic/services/resonance.py`). See
`docs/systems/mechanics.md` and `src/world/magic/CLAUDE.md` "Distinction Potency (POWER
axis)" for the full wiring — **note the pull path only folds this one modifier; it does not
include condition-sourced POWER contributions that a cast's FLAT stage also sums.**

The dead resonance-category `CharacterModifier` write that predated this axis split (the
distinction wrote a modifier nothing read) was removed from both grant paths as part of
#1834; the `resonance` `ModifierCategory` itself stays live for non-distinction sources
(facet/mantle/motif-coherence passive bonuses via `equipment_walk_total`).

---

## A condition a card gives — `Distinction.granted_condition` (#5381)

A card may name a condition its holder has from the moment they gain it
(`granted_condition`, a nullable link to `conditions.ConditionTemplate`, PROTECT). Somehow
Always Spotless gives Spotless. `apply_granted_condition(sheet, distinction)`
(`world/distinctions/services.py`) applies it once through
`world.conditions.services.apply_condition_once`, the helper species gifts use, and is
called by `grant_distinction` for a new holder (a rank-up gives nothing more) and by
character creation's finalize for each card of the draft. How long the condition lasts is
the condition's own setting: staff author a lasting one as permanent with no decay.
Removing the card (`remove_distinction`, `delete_character_distinction`, the staff sheet
page) leaves the condition on the character. The waiting sheet does not show it yet.

## Economic axis — `DistinctionPurseDrain` (#2613)

A distinction can empty its holder's purse every week. **"Somehow Always Broke"** is the
first: a large negative (`cost_per_rank=-50`) that a player takes so their perpetually-broke
concept cannot be undone by another player's generosity — a consent mechanic (like the
antagonism register #2170), not an economic balance knob.

`DistinctionPurseDrain` (`world/currency/models.py` — lives in `world.currency`, not
`world.distinctions`, per ADR-0010: the sidecar points at the primitive) is a per-distinction
config: `drain_percent` (1–100) and `floor_coppers`. Somehow Always Broke is one row at
`100% / floor 0`; siblings (a 50% Spendthrift, a 10% tithe) are data rows, no new code.

The drain runs as **two anchored weekly cron tasks** ordered by `CronPhase` (ADR-0150):
`currency.purse_drain_snapshot` (`SNAPSHOT` band) records each holder's opening purse balance
*before* income lands; `currency.purse_drains` (`DRAIN` band, after building upkeep) empties
the purse down to `opening_balance − outflows`, where outflows is any coin that left since the
snapshot. Net effect: the holder keeps exactly that week's fresh income and nothing carried
over. `PurseDrainWeek` persists the per-holder baseline between the two bands and is the audit
trail. Every drain is an audited `currency.services.transfer` sink, never a silent write.
Services: `snapshot_purse_drains` / `run_purse_drains` (`world/currency/services.py`).

Two settings change the week's share (#5381). `is_random` makes it a random whole percent
from 1 to `drain_percent` (`draw_drain_percent`), drawn once for each holder and week and
kept on `PurseDrainWeek.percent_drawn` before anything is taken, so a week run again takes
the share it first drew. `takes_whole_purse` takes the share from the whole balance, that
week's income included; the floor still holds. Somehow Always Broke ticks both at 100.

Deliberately untouched: physical minted coin (`CurrencyInstrumentDetails`, an `ItemInstance`
possession), org treasuries, and coin held by anyone else — the laundering routes are the
concept being played, not defects. See the #2613 issue spec.

Seeded (idempotent `get_or_create`) by `ensure_somehow_always_broke_distinction`
(`world/seeds/character_creation.py`, in the `character_creation` cluster): the `Distinction`
(Personality category, `-50`) and its `DistinctionPurseDrain` row (`100% / floor 0`).

---

## Economic axis — `DistinctionStartingGrant`, an inheritance (#4062)

The mirror image of the drain: a distinction that pays a flat sum into its holder's purse
when the character is finalized. `DistinctionStartingGrant` (`world/currency/models.py`,
same ADR-0010 sidecar placement as the drain) holds only `coppers`; the distinction's own
`description` says what was inherited and the player's pick `notes` say what it means to
them. It is deliberately tied to nothing else - no organization, no income stream - by the
maintainer's ruling (2026-09-28): the simple half of "starts with money". A family whose
books pay an allowance is #4060.

Paid once, by `apply_starting_grant` (`world/currency/services.py`) from character
creation's `_create_distinction_modifiers_bulk`, through the audited `transfer` faucet with
reason `inheritance: <name>`. It is not a `reconcile_*`: an inheritance is where a character
started, so a distinction added in play grants nothing and no repeatable path may call it.
The player sees it priced before picking: `DistinctionListSerializer.effects_summary` adds
`Starts with 12g 3s 4c` (via `Distinction.starting_grant_or_none`, select_related by the
list viewset). Authored in the plain admin (Distinction Starting Grants), like the drain.

## Keepsake axis — `DistinctionItemGrant`, an object from the start (#4398)

The inheritance's sibling: a distinction that puts an object in its holder's hands when the
character is finalized. `DistinctionItemGrant` (`world/items/models.py`, same ADR-0010
sidecar placement) holds `item_template`, one row per object (a kit is several rows), and skips a retired template (`is_active=False`) at mint and in the summary; the distinction's own
`description` says what the keepsake is and why it matters, and when the distinction is
`secret_by_default` its auto-minted Secret is where the keepsake's truth lives. Nine of the
sixty-nine Arx 1 lives studied for the creation rework carried one (a pendant that warms, a
ring that brought the dreams, a quill that answers).

Minted once, by `apply_item_grants` (`world/items/services/narrative_grants.py`, over the
same `grant_touchstone_item_to_character` primitive the GM item award uses, which puts the
pendant in the character's inventory) from character creation's `_create_distinction_modifiers_bulk`, beside `apply_starting_grant`. It is not a
`reconcile_*`: a keepsake is where a character started, so a distinction added in play mints
nothing and no repeatable path may call it. The one other caller is the species path
(`_grant_species_distinction_once`, `world/species/services.py`, #6272): the first time a
species puts its weakness on a character, the weakness brings its items, and they are put on
at every slot nothing else fills (`equip_at_every_free_slot`, `world/items/services/equip.py`).
Items from a picked card stay in the inventory. A later staff change to such a species brings
the items too, once. The player sees it before picking:
`DistinctionListSerializer.effects_summary` adds `Comes with <template>` (via
`Distinction.cached_item_grants`, prefetched with its templates by the list viewset).
Authored in the plain admin (Distinction Item Grants); exported with the content as
`items.distinctionitemgrant`, keyed `(distinction, item_template)`.

## The finalize grants of the life cards (#4852, slice 6 of #4813)

More sidecars in the same ADR-0010 shape, each paid once from character creation's
finalize and never by a `reconcile_*`, each raising its own optional ask at Final Touches
(`character_creation.offers.final_touches_cards`; the card needs no `final_touches_prompt`
for it). `Distinction` reads each through a `ReverseOneToOneOrNone` (`prestige_grant_or_none`,
`organization_grant_or_none`, `path_aspect_grant_or_none`), select_related by the list
viewset, and `effects_summary` prices each in words.

- **Starting prestige**: `societies.DistinctionPrestigeGrant` (`amount`, non-zero; negative
  valid, decision 3 of #4813). Renowned and Miraculous Survival at +150, Infamous and
  Explosive Drama at -300. Paid by `renown.apply_starting_prestige` beside the inheritance,
  through `award_deed_prestige`: no Legend row, no deed (decision 6). The player writes what
  people say happened at Final Touches, and that becomes the pick's `notes`. Summary:
  "Starts with -300 prestige". The paste's `+150 prestige` effect token makes one.
- **The membership a card opens**: `societies.DistinctionOrganizationGrant` (`organization`
  nullable, `rank` nullable). With Honors leaves the organization blank, so the player picks
  one of the realm's organizations that `admits_player_characters` at Final Touches; finalize
  seats it through `join_organization`. Summary: "Opens a membership in <organization>" or
  "... in an organization of your realm, your pick at Final Touches".
- **Capable Mentor**: `classes.DistinctionPathAspectGrant` (`value`, non-zero). Finalize
  writes one `CharacterModifier` on the aspect target of the Path's heaviest `PathAspect`,
  sourced to the pick with no effect template (`ModifierSource.character_distinction` alone;
  `source_display` names the card). Summary: "+5 to your Path's stronger Aspect".

- **A second face** (#4856): `scenes.DistinctionPersonaGrant` (`worn`). Worn is Presumed Dead,
  the price of the Officially dead door (#4396), which now opens only to a draft holding such a
  card; not worn is Shady Alter Ego, a second established face minted unworn. Summary: "Opens
  the Officially dead door" / "Opens a second face".
- **An organization tie** (#4856): `societies.DistinctionOrganizationTie` (`org_type` nullable).
  The Catspaw's gang, Cloistered's temple: at Final Touches a membership at the entry rank or
  renown at the Favored tier's floor with one of the realm's admitting organizations of that
  kind, free. Summary: "Opens a tie with a gang of your realm".

Full mechanics in [character_creation.md](character_creation.md)'s "The grants reconciled at
finalize" passage.

---

## Profile Visibility — relocated into Secrets (#1109 → #1334)

A sensitive distinction is no longer flagged public/private; it is **relocated into a Secret**
(the privacy primitive of the mystery loop — see [secrets.md](secrets.md)):

- **Kind default** — `Distinction.secret_by_default` + `default_secret_level`. Taking a
  criminal / scandalous kind auto-mints a `Secret` at finalize, so it never lands on the public
  list. (Which kinds are secret is a content/author pass.)
- **Per-grant state** — `CharacterDistinction.secret` (`ForeignKey(secrets.Secret, SET_NULL)`;
  a one-to-one until #4528, when one secret came to hold several of the subject's distinctions,
  ticked from the secret's side on the Secret admin through `set_secret_distinctions`).
  **The FK's presence *is* the secret-state** — `CharacterDistinction.is_secret` reads it; there
  is no separate boolean. A player self-gating an otherwise-public distinction mints a
  player-flavor secret on that grant.

Minting/clearing go through `world.distinctions.services.mint_distinction_secret` /
`clear_distinction_secret` (the single authority). The profile serializer filters on
`is_secret`: a non-owner (not staff, not the playing account) receives only **non-secret**
distinctions; the owner and staff see all, and the `DistinctionEntry` payload carries `is_secret`
so the owner's gate UI can show which are relocated. A relocated distinction surfaces for a
*learner* on the **secret tab** (via the ordinary `SecretKnowledge` loop), not back on this list.
The old `DistinctionVisibility` enum / `default_visibility` / `visibility_override` /
`effective_visibility` / `is_publicly_visible` are removed.

- **A cover story (#4872)** — a beat answer the player marks secret at creation may hide
  behind another answer of the same row. The cover is a `CharacterDistinction` with
  `is_cover` on, written only by `character_creation.services._write_cover_stories` at
  finalize: rank 1, no modifiers, no price, no sidecar grant. It is what a stranger's
  sheet lists where the secret is absent; the owner and staff see it flagged
  (`DistinctionEntry.is_cover`). A cover is held like any card, so a post-CG exclusion
  check may treat it as held: the character claims it, so that is the point.

`DistinctionEntry` also carries `is_from_glimpse` (#2427) — `True` when
`CharacterDistinction.from_glimpse` points at the character's `CharacterAura` (the
distinction was born from the guided Glimpse flow). `from_glimpse` is a nullable FK
(`SET_NULL`) whose presence is the whole state, set and cleared by
`world.magic.services.glimpse.link_distinction_to_glimpse` /
`unlink_distinction_from_glimpse`. The own-character sheet's
Glimpse editor (`GlimpseEditorDialog`, `frontend/src/magic/components/glimpse/`)
reads this flag to seed which distinction chips show as already linked, and links
new ones via `character_distinction_id` — this `DistinctionEntry.id` (the
CharacterDistinction pk), not a catalog `Distinction` id.

---

## The effect line of a sized check effect

The list serializer's generated effect line names the size ("+Large <target>") for an effect with
`modifier_size` on a check-scoped target.

---

## Key Methods

### Distinction

```python
# Calculate total cost at a specific rank
distinction.calculate_total_cost(rank=2)  # Returns cost_per_rank * rank

# Get all effect descriptions
distinction.effects.all()

# Check if has variants
if distinction.is_variant_parent:
    variants = distinction.variants.filter(is_active=True)
```

### Mutual exclusion (`Distinction.mutually_exclusive_with`)

```python
# Get all distinctions that conflict with a given distinction
excluded = distinction.mutually_exclusive_with.all()
# Symmetrical M2M — a.mutually_exclusive_with.add(b) makes each exclude the other.
```

### CharacterDistinction

```python
# Calculate total cost for character's rank
char_distinction.calculate_total_cost()  # Uses self.rank

# Get all distinctions for a character
CharacterDistinction.objects.filter(character=character)

# Get by origin
CharacterDistinction.objects.filter(
    character=character,
    origin=DistinctionOrigin.CHARACTER_CREATION
)
```

---

## API Endpoints

### Categories
- `GET /api/distinctions/categories/` - List all categories

### Distinctions
- `GET /api/distinctions/distinctions/` - List active distinctions
- `GET /api/distinctions/distinctions/{id}/` - Get distinction details

**Query Parameters:**
- `category` - Filter by category slug
- `search` - Search name, description, tags, effects
- `exclude_variants` - Hide variant children (show only parents)
- `draft_id` - Add lock status based on draft's distinctions

### Rewording a card from the web (#5654)
- `GET /api/distinctions/card-words/{id}/` - Staff only. The card's `name` and `description`,
  and `effects`: the modifier target of each effect, once, in the card's order, with its words
  (`mechanics.target_words_serializers.TargetWordsSerializer`)
- `PUT /api/distinctions/card-words/{id}/` - Staff only. Saves `name` and `description` and
  nothing else (`card_words.save_card_words`). A blank name is refused
- `GET /api/distinctions/card-words/{id}/versions/` - The names and descriptions a save
  replaced (`DistinctionTextVersion`), newest first
- `POST /api/distinctions/card-words/{id}/restore/` - Puts one back (`{"version": id}`)

There is no create, list or destroy. `Distinction.save` keeps a replaced name or description
whoever writes it (the admin page, the Distinction Builder, a shell); the service records it
first with the account that saved. A draft's pick stores a copy of the card's name from when
it was taken, so the three readers that print a pick look the name up as it stands now
(`card_words.current_card_names`): the draft's list of picks (`views._entries`), the
creation points line (`CharacterDraft._append_distinction_costs`) and the age-scaled list
(`offers.age_scaled_points_spent`). An effect's words are saved through
`/api/mechanics/target-words/` (`mechanics.md`). The editor is `CardWordsEditor` (`help.md`).

### Draft Distinctions

Every CG add/swap/sync goes through an offer gate (#3675): the request must carry the
`offer_id` of a `character_creation.DistinctionOffer` row the draft has actually earned
(`world.character_creation.offers.visible_offers`), naming the same distinction and
arriving `choice` -- a client can never pick a `bundled`/`carried` offer directly, since
`reconcile_offer_picks` applies those on its own. An unresolvable `offer_id` is a 400, not
a silent drop.

- `GET /api/distinctions/drafts/{draft_id}/distinctions/` - List draft's distinctions
- `POST /api/distinctions/drafts/{draft_id}/distinctions/` - Add a distinction; body carries
  `distinction_id`, `rank`, `notes`, and `offer_id`
- `DELETE /api/distinctions/drafts/{draft_id}/distinctions/{pk}/` - Remove distinction
- `POST /api/distinctions/drafts/{draft_id}/distinctions/swap/` - Swap mutually exclusive;
  body carries `remove_id`, `add_id`, `offer_id` (for the added distinction), `rank`, `notes`
- `PUT /api/distinctions/drafts/{draft_id}/distinctions/sync/` - Replace every CHOICE-arrival
  distinction on the draft in one call; body `{"distinctions": [{"id", "rank", "offer_id"},
  ...]}`. The chapter mounts (`ChapterOffers`) use this rather than one POST per pick.
  `reconcile_offer_picks` runs after every one of these four calls, so a `bundled`/`carried`
  entry the client never sent survives the write. The sync reads the draft's
  `visible_offers` once and the species' innate distinctions once and resolves every entry
  against those (#5134): it used to read both once per entry, so a save cost more with
  every card the draft held. It answers with the draft's whole list, and the client puts
  that answer in its cache in place of a second request (`useSyncDistinctions`). The
  same answer re-prices the cached draft's CG point totals at once (#5141), because every
  entry carries the `cost` it was charged; while the save is in flight the page shows the
  totals for the picks being saved (`useShownPicks`).

---

## CG Integration

There is no Distinctions stage (retired #3675). Each CG chapter offers the distinctions
that belong to it -- a `character_creation.DistinctionOffer` row per (distinction,
chapter, opener) -- and a chapter's own component (`ChapterOffers`, `GlimpseAxes`, the
Upbringing answer block, the schooling stances) is where a player picks one. See
`docs/systems/character_creation.md`'s "CG Stages" table and its `offers` endpoint for
which chapter shows which offer, and `world.character_creation.offers` for the reader
module (`offers_for`, `reconcile_offer_picks`).

During character creation, distinctions are stored in
`CharacterDraft.draft_data["distinctions"]` as a list; each entry carries offer
provenance (`world.distinctions.types.DraftDistinctionEntry`) rather than a single
static cost:

```python
draft.draft_data["distinctions"] = [
    {
        "distinction_id": 1,
        "distinction_name": "Strong",
        "distinction_slug": "strong",
        "category_slug": "physical",
        "rank": 2,
        "cost": 20,
        "notes": "",
        # Offer provenance (#3675): one entry per distinction, every offer that put
        # it there. offer_ids mixes int (a real DistinctionOffer row id) and the
        # synthetic str key "state:<TraditionState value>" a tradition-state-carried
        # drawback uses (it has no DistinctionOffer row of its own).
        "offer_ids": [7],
        "sources": ["Mark"],       # the opener's label, one per offer_id
        "arrivals": ["choice"],    # OfferArrival value, one per offer_id
    },
    # A carried drawback (e.g. the SELF_TAUGHT Unbound pick) instead reads:
    # {"offer_ids": ["state:self_taught"], "sources": ["Self-taught"],
    #  "arrivals": ["carried"], "cost": 0, ...}
]
```

The draft distinctions API (the list and the sync answer) adds `max_rank` to each entry, read
from the card and never stored, so Review prints a rank only on a card that can take more than
one (#5203).

`reconcile_offer_picks(draft)` is the only writer of that provenance: it runs after every
draft PATCH (`CharacterDraftViewSet.perform_update`), after `select-tradition`, and once
at the start of every finalize path (`_prepare_draft_entries`, shared by
`finalize_character`/`finalize_gm_character`). It applies `carried`/`bundled` offers the
draft's current answers earned, strips an entry's sources whose offer is no longer
visible (a tradition switch, a route re-picked), drops an entry once its last source is
gone, and reprices every survivor (`entry_price` -- free when any surviving source
arrived `bundled`/`carried`, else `distinction.calculate_total_cost(rank)`). A legacy
entry saved before #3675 (no `offer_ids` key at all -- a pre-offers catalogue pick) is
left exactly as stored until the player changes it through a path that does carry
`offer_ids`.

Character creation has no per-distinction completion gate of its own: a chapter's own
stage-completion check covers whatever it offers (e.g. the Gift stage's magic-selection
gate), and the purse (`calculate_cg_points_remaining() >= 0`) is what actually blocks
Final Touches/Review when a player is over budget.

---

## Frontend Hooks

```typescript
import {
    useDistinctionCategories,
    useDistinctions,
    useDraftDistinctions,
    useAddDistinction,
    useRemoveDistinction,
} from '@/hooks/useDistinctions';

// Categories for tabs
const { data: categories } = useDistinctionCategories();

// Distinctions with filtering and lock status
const { data: distinctions } = useDistinctions({
    category: selectedCategory,
    search: searchQuery,
    draftId: draft.id,
});

// Draft's current distinctions
const { data: draftDistinctions } = useDraftDistinctions(draft.id);

// Mutations
const addDistinction = useAddDistinction(draft.id);
const removeDistinction = useRemoveDistinction(draft.id);

addDistinction.mutate({ distinction_id: 1, rank: 2 });
removeDistinction.mutate(distinctionId);
```

---

## Admin

All models are registered in Django admin with appropriate filters, search, and inline editing:

- `DistinctionAdmin` - Full editing with effects inline, an inline for the conditions
  the card builds on a crashout (`DistinctionCrashoutConditionInline`, #5381), and an inline
  for the card's presence rule (`SocialFatiguePresenceRuleInline`, #5381; at most one row)
- `CharacterDistinctionAdmin` - With `list_select_related` for performance
- `CharacterDistinctionOtherAdmin` - Bulk approve action for freeform entries
