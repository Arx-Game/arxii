# Spec A — Threads and Resonance Currency (Design)

**Status:** draft, in active brainstorming
**Date:** 2026-04-18
**Scope:** Spec A of a four-spec resonance-pivot decomposition. Sibling specs B
(Relational Resilience / Soul Tether / Ritual Capstones), C (Resonance Gain
Surfaces), and D (Rituals + Ritual-Grade Items) are referenced here but authored
separately.


> **Superseded in part by #3957 (ties, redrawn — ADR-0308), 2026-09-21.** Every reference
> below to `RelationshipTrack`, `RelationshipTrackProgress`, track points,
> `developed_absolute_value` or per-track tiers describes a shape that no longer exists. A
> relationship is now two directed sides (`CharacterRelationship`) that pool one depth
> (`pair_depth()`), each holding `RelationshipLabel` rows and claiming its own tier on one
> shared ladder. `Thread.target_relationship` anchors to the SIDE row (was
> `target_relationship_track`), `ThreadWeavingUnlock.unlock_type` names a `RelationshipType`
> (was `unlock_track`), and weaving a RELATIONSHIP_TRACK thread is gated on the weaver's
> claimed tier reaching `RelationshipGrowthConfig.thread_min_tier`. For the current shape
> read `src/world/relationships/CLAUDE.md` and `docs/systems/magic.md`; this document stays
> as the record of the design as approved.

> **Superseded in part by #5123 (ADR-5123-A, ADR-5123-B), 2026-11-14.** A thread no longer
> belongs to one resonance: it is one thread per anchor holding several resonances on
> `ThreadResonance` rows, `Thread.resonance` is the leading one, and every uniqueness constraint
> below is `(owner, target)` without the resonance. `spend_resonance_for_imbuing` takes the
> resonance that pays, each pulled thread names its paying resonance, and a pull's perks are the
> payer's. "Drift" (off-aura balance weighted by `conflict_weight`) is replaced by the unsettled
> reading on the aura (`drift_for`, `settled_percent`; #5123's `mire_lifetime` went in #5177). Read
> `docs/systems/magic.md` for the current shapes.

---

## 1. Scope & Core Pivot

### The pivot in one sentence

Resonance stops being a rank that passively boosts magic and becomes a per-resonance
**currency** you earn from identity-expressive RP, spend to develop **Threads** (which
anchor to specific stats/skills/techniques/items/places/relationships), and spend again
to **pull** on those Threads during actions for authored mechanical payoff.

### What this spec covers

The Thread + Resonance-currency system as the primary identity-expression and
magic-amplification lever. Data model, economy, pull mechanics, ThreadWeaving unlocks,
migration/cleanup of the old magic.Thread family, and the Magical Scars → Mage Scars
rename.

### What this spec does NOT cover

- **Spec B** — Relational Resilience (the aggregate survivability bonus from having many
  deep relationships), Soul Tether grounding/Sineater mechanics, Ritual Capstones (the
  authoring pipeline for ritual-flavored capstones like Ritual of Devotion / Ritual of
  Betrayal / Accepting a Soul Tether).
- **Spec C** — Resonance gain surfaces: social scenes, peer endorsement, environment/outfit
  tagging, and anything that *writes* to `CharacterResonance.balance`. Spec A exposes the
  service function interface Spec C will call; Spec A does not author any gain sites.

### Consequences that fall out of the pivot

1. **Thread model replaced.** The existing `magic.Thread` 5-axis model (romantic, trust,
   rivalry, protective, enmity 0–100, plus `is_soul_tether`) is replaced with a uniform
   "thread attachment" model. The 5-axis emotional content is already captured better
   in the relationships app's tracks; `is_soul_tether` migrates to `CharacterRelationship`.
2. **Satellite magic models deleted.** `ThreadType`, `ThreadJournal`, `ThreadResonance`,
   and `CharacterResonanceTotal` go away. Rationale below.
3. **Resonance semantics change.** `CharacterResonance` collapses identity and
   currency into one model. The old rank/level semantics are dropped; the row now
   carries `balance` (spendable currency) and `lifetime_earned` (monotonic audit)
   in addition to identifying which resonances a character has personally
   developed. A separate `ResonancePool` model was considered and rejected — it
   would key identically on `(character, resonance)` and need to stay in lockstep
   with CharacterResonance, which is bad-smell parallel modeling. See §2.2.
4. **ThreadWeaving unlock family.** A new authored catalog of unlocks gates which
   categories/instances a character can weave threads into, with Path-based in-band
   pricing and out-of-Path penalties. Taught by Gift-specific teachers.
5. **Cosmetic rename.** Magical Scars → Mage Scars throughout strings, docs, and model
   verbose_names. No schema change.

### Journaling preservation

Deleting `ThreadJournal` does not lose journaling — the need is served by richer existing
systems:

- **Relationship-anchored threads** inherit evolution narrative from the relationships
  app's existing `RelationshipUpdate`, `RelationshipDevelopment`, `RelationshipCapstone`,
  and `RelationshipChange` writeup models. Each writeup is authored with title/body/author
  and IS the mechanism by which the track's points move — the narrative *why* for a thread
  anchored to a track or capstone is already stored alongside it.
- **Non-relationship threads** (traits, techniques, items, rooms) get narrative through
  the general `journals.JournalEntry` model, via a new optional M2M
  `JournalEntry.related_threads`. A player can tag an entry as "this is about my
  grandfather's sword" and the thread's sidebar aggregates it.
- **"Who I Am" character page** in the UI aggregates: each Thread's anchor + resonance +
  related narrative writeups. This is a feature gain over ThreadJournal's flat
  character-pair evolution log.

---

## 2. Data Model

### 2.1 New models

#### `Thread`

Replaces the existing magic.Thread entirely. Uses a **discriminator + typed FK columns**
pattern (not a GFK and not a pseudo-GFK with `(target_type, target_id)` ints).

```
owner                     FK CharacterSheet
resonance                 FK Resonance
target_kind               CharField choices:
                            TRAIT | TECHNIQUE | FACET | RELATIONSHIP_TRACK |
                            RELATIONSHIP_CAPSTONE | COVENANT_ROLE | MANTLE | SANCTUM

# Player-authored narrative — optional but UI-encouraged
name                      CharField max_length=120 blank=True
                          # If blank at render time, defaults to
                          # "{Resonance} thread on {anchor display name}".
                          # Not unique — players can have two "Promise" threads
                          # on different anchors.
description               TextField blank=True
                          # Player's prose: why I'm good at this, what this
                          # bond means, the story behind the imbuement.

# Progression — mirrors the skills system
developed_points          PositiveIntegerField default=0
                          # Bucket of unspent progress toward the next level,
                          # earned by spending resonance via Imbuing. Decrements
                          # when a level increments.
level                     PositiveSmallIntegerField default=0
                          # Current thread level. Internal scale matches skills
                          # (10, 20, 30... — see §3.2 / §5.5 for resolution).
                          # Capped per §2.4.

created_at, updated_at

# Typed target FKs — exactly one populated, keyed by target_kind
target_trait              FK Trait                      null=True on_delete=PROTECT
target_technique          FK Technique                  null=True on_delete=PROTECT
target_facet              FK Facet                      null=True on_delete=PROTECT
target_relationship_track FK RelationshipTrackProgress  null=True on_delete=PROTECT
target_capstone           FK RelationshipCapstone       null=True on_delete=PROTECT
target_covenant_role      FK CovenantRole               null=True on_delete=PROTECT
target_sanctum_details    FK SanctumDetails             null=True on_delete=PROTECT
                                                        # SANCTUM room anchor; cap =
                                                        # sanctum.feature_instance.level × 10
```

**STAT and SKILL collapse into TRAIT** (the `Trait` table's own `trait_type` disambiguates).
SANCTUM is the leveled room anchor; its anchor cap is `sanctum.feature_instance.level × 10`.
Gifts are NOT thread anchors; they appear only as unlock scopes in `ThreadWeavingUnlock`.
The bare ROOM `target_kind` (with `target_object` FK to ObjectDB) was removed; use SANCTUM
for room-anchored threads.

**All deletes are PROTECT.** Nothing with character history gets hard-deleted in this
project; retirement flows through an explicit service, not cascades.

**Integrity enforced at three layers:**

1. **`clean()`** — asserts exactly one `target_*` FK is populated and matches `target_kind`.
   For ITEM and ROOM, additionally validates `target_object.db_typeclass_path` against
   the expected typeclass family.
2. **Database `CheckConstraint`s** — one `Q()` expression per `target_kind` value
   confirming the right column is not-null and the others are null. PostgreSQL enforces
   this even on raw writes.
3. **Partial unique indexes** — one per `target_kind`, e.g.
   `UniqueConstraint(fields=["owner","resonance","target_trait"],
   condition=Q(target_kind="TRAIT"), name="uniq_thread_trait")`. Prevents duplicate
   threads per kind without needing a composite across mutually-exclusive columns.

**Helper:** `Thread.target` property returns the populated FK object, picked by
`target_kind`. Django ORM `select_related("target_trait", "target_technique",
"target_object", ...)` works natively because each FK column is real.

#### `ThreadPullCost` (lookup, SharedMemoryModel)

```
tier             PositiveSmallIntegerField unique   # 1, 2, 3
resonance_cost   PositiveSmallIntegerField          # 1, 3, 6 at launch
anima_per_thread PositiveSmallIntegerField          # per thread pulled (#5066)
label            CharField                          # "soft", "hard", "max"
```

**Pull-cost tuning surface — expected to change in playtest.** Three
rows at launch (one per tier). This is the single canonical source of
truth for pull pricing, deliberately split out as data so staff can
tweak without code changes. Likely playtest churn:

- **Per-tier resonance prices** (the `1 / 3 / 6` curve) — pure data
  edit. Change row values via admin or factory; no code touched.
- **Per-extra-thread anima cost** — pure data edit, same as above.
- **Cost formula shape** (e.g. "flat anima regardless of thread count"
  vs. current "per extra thread"; "scaled resonance per thread" vs.
  current "flat per tier") — *not* expressed in this table. The
  formula lives in `spend_resonance_for_pull` (§7.4) and is computed
  in §5.4 step 2. Change the formula there if the shape needs to
  shift; the table values stay as the per-tier knobs the new shape
  reads from. Both the model docstring and the service docstring
  should explicitly call out this split so the next person tweaking
  prices knows where each kind of change lives.

The implementation should land model + service docstrings that say
literally "Pull-cost tuning surface — see Spec A §2.1 / §5.4 step 2"
and link both directions, so a future tweak isn't a search exercise.

#### `ThreadXPLockedLevel` (lookup, SharedMemoryModel)

```
level     PositiveSmallIntegerField unique   # 20, 30, 40, ... (every 10, internal scale)
xp_cost   PositiveIntegerField               # XP required to cross this boundary
```

The set of internal levels at which thread advancement is XP-locked, mirroring
the skills system. Internal scale matches skills: every multiple of 10 is a
boundary (internal 20 = display 2, internal 30 = display 3, etc.). At an
XP-locked level the character must additionally spend XP (per this row) to
permit the thread to advance into that level. Between XP-locked levels,
advancement is paid for purely with resonance via `developed_points`.

#### `ThreadLevelUnlock` (per-thread record)

```
thread          FK Thread on_delete=PROTECT
unlocked_level  PositiveSmallIntegerField    # which boundary the player has crossed
xp_spent        PositiveIntegerField         # actual XP paid (audit)
acquired_at     DateTimeField auto_now_add=True
class Meta: unique_together = (thread, unlocked_level)
```

Records that the character has paid the XP cost for a specific thread to be
permitted to cross a specific XP-locked level. Without this row, accumulating
`developed_points` past the boundary is rejected by the spend service.

#### Thread development cost formula

Identical structure to skills (#5093): between XP-locked boundaries, the resonance cost
to advance from level N → N+1 is `dp_cost_for_step(N)` developed_points, the shared
geometric curve held in the `DevelopmentCostConfig` row (a step costs a tenth of its
character-level band, `N // 10`: 10 for 0-19, 15 for 20-29, 22 for 30-39 with the defaults),
times the thread kind's `ThreadPullCost.imbue_cost_multiplier` (2 for Gift threads). The
`developed_points` bucket on `Thread` is filled by spending resonance via the
Imbuing ritual (Imbuing converts pool resonance into developed_points at a
1:1 ratio at launch — staff-tunable). When the bucket reaches the cost of
the next level, the level ticks up and the bucket decrements by that cost
(overflow carries). At an XP-locked boundary, the level cannot tick up
unless a `ThreadLevelUnlock(thread, unlocked_level=boundary)` row exists.

#### `ThreadPullEffect` (authored templates, SharedMemoryModel)

```
target_kind        CharField choices (same 6 as Thread.target_kind)
resonance          FK Resonance                # required; matches the pulled
                                                # thread's resonance exactly at
                                                # lookup time (no fallback)
tier               PositiveSmallIntegerField   # 0, 1, 2, 3 — see tier-0 = passive note
min_thread_level   PositiveSmallIntegerField default=0
                                                # Authored gate on the thread's level.
                                                # Effect applies only when
                                                # thread.level >= min_thread_level.
                                                # Internal scale: 0, 10, 20, 30...
                                                # Lets authors back-load powerful
                                                # effects behind investment without
                                                # adding a separate "tier 4+" axis.
effect_kind        CharField choices:
                     FLAT_BONUS | INTENSITY_BUMP | VITAL_BONUS |
                     CAPABILITY_GRANT | NARRATIVE_ONLY

# Typed payload — no JSON. Resolver reads the field matching effect_kind.
flat_bonus_amount       SmallIntegerField   null=True
intensity_bump_amount   SmallIntegerField   null=True
vital_bonus_amount       SmallIntegerField   null=True
vital_target             CharField choices null=True   # required for VITAL_BONUS
                          # MAX_HEALTH | DAMAGE_TAKEN_REDUCTION | future enum values
                          # (e.g. MAX_ANIMA, DAMAGE_DEALT_BONUS) — added as
                          # downstream specs need them. Authored constants live
                          # in world/magic/constants.py VitalBonusTarget.
capability_grant        FK Capability        null=True

# Optional inline prose for ANY effect_kind. Substituted into the action's
# narrative output when this row applies. Replaces the prior ThreadNarrativeTag
# model (which was a separate lookup just to hang a string on a row — overkill).
# A NARRATIVE_ONLY row's snippet IS its entire effect. Snippets on FLAT_BONUS,
# INTENSITY_BUMP, VITAL_BONUS, and CAPABILITY_GRANT rows are also collected and
# rendered alongside the mechanical payload — the snippet is additive, not
# exclusive.
narrative_snippet       TextField   blank=True
```

**Tier 0 is passive (always-on); tiers 1–3 are paid pulls.** When a thread's anchor
is involved in an action, tier-0 effects always apply — no pull, no cost. Pulls at
tier N additionally apply effects at tiers 1..N. `ThreadPullCost` has rows only for
paid tiers (1, 2, 3); tier 0 is implicit-zero.

Resolution order when an action lands: for each thread whose anchor is involved,
find ThreadPullEffect rows matching `(target_kind=thread.target_kind,
resonance=thread.resonance, tier in 0..chosen_tier,
min_thread_level <= thread.level)`. The resonance match is exact — no fallback
row exists. If a (target_kind, resonance, tier) triple has no authored row,
that combination simply produces no effect at that tier. Apply every matching
row's effect (scaled per §5.4) and substitute its snippet.

**Authoring expectation:** every (target_kind, resonance) pair that should
have meaningful pull behavior needs explicit ThreadPullEffect rows authored
for it. Factories and admin bulk-create patterns make per-resonance
duplication cheap. The benefit is no surprise behavior at runtime — what
you author is exactly what fires.

**`clean()` enforces payload/effect_kind alignment**: exactly one of
`flat_bonus_amount`, `intensity_bump_amount`, `vital_bonus_amount`,
`capability_grant` must be populated, matching `effect_kind`; for
`VITAL_BONUS`, `vital_target` is required; for `NARRATIVE_ONLY`, all
numeric payloads must be null and `narrative_snippet` must be non-blank.
Database `CheckConstraint`s mirror this.

**VITAL_BONUS is allowed at any tier.** Tier-0 rows are passive (always
on while the anchor is in scope); tier 1+ rows are pulled and persist
under the standard pull-duration model (see §3.8). The earlier draft
restricted VITAL_BONUS to tier-0 only to avoid the snap-back-instakill
problem (a one-shot MAX_HEALTH boost expiring mid-fight could put the
character below 0 HP); the duration model in §3.8 plus clamp-not-injure
expiry semantics resolve that without restricting authoring.

**Why VITAL_BONUS exists in Spec A:** Spec B (Relational Resilience + Soul Tether)
needs to express "this thread grants +N max_health" and "this thread reduces
incoming damage by N." Rather than retrofit the schema later, VITAL_BONUS is
introduced now with `MAX_HEALTH` and `DAMAGE_TAKEN_REDUCTION` as the launch
enum values. Spec A authors **no** `VITAL_BONUS` rows itself; the column and
enum exist so Spec B's authoring lands as data, not migration. Resolution at
runtime uses existing infrastructure: `MAX_HEALTH` is folded into
`vitals.recompute_max_health()` as a thread-derived addend; `DAMAGE_TAKEN_REDUCTION`
is applied by a subscriber to combat's existing `DamagePreApply.modify_amount`
hook (see §5.8).

**Thread survivability baseline — universal passive contribution (#1175):**
In addition to authored `VITAL_BONUS` `ThreadPullEffect` rows (which are per-resonance
pull effects), every character receives a **universal passive survivability bonus** from
their aggregate thread investment. This is separate from authored pull effects and fires
unconditionally regardless of whether a pull is active.

The bonus for each `VitalBonusTarget` is:

```
S = coefficient × Σ thread_level_multiplier(thread.level)   # over all owned threads
baseline = round(cap × S / (S + half_saturation))
```

`thread_level_multiplier` (`world/magic/services/threads.py`, #1718) is the single
source of truth for level-bucketing, shared by every FLAT_BONUS/VITAL_BONUS/RESISTANCE
scaling call site: it returns `Decimal(level // 10)` unchanged for level ≥ 10 (the
original anchor), `Decimal(1)` at level 0 (the freshly-provisioned-thread floor), and a
linear ramp from `0.1` (level 1) to `1.0` (level 10) for levels 1-9 — strictly below the
level-10 anchor throughout, so a thread never scores higher pre-milestone than at the
milestone itself (previously a flat `1` for the whole 1-9 range — #1718's coarseness fix).

`S` is the breadth × depth investment score — a character with many threads or
high-level threads has a higher `S`. The formula is a soft cap: every additional
thread or level increases the bonus with diminishing returns toward `cap`; a character
with no threads (`S=0`) receives 0. The parameters are authored per
`VitalBonusTarget` via `ThreadSurvivabilityTuning` (one row per target, staff-tunable
in admin, seeded via `seed_thread_survivability_tuning()`):

| Target                   | coeff | cap | half_saturation | S=3 example |
|--------------------------|-------|-----|-----------------|-------------|
| `DAMAGE_TAKEN_REDUCTION` | 1     | 20  | 8               | ≈ 5 DR      |
| `MAX_HEALTH`             | 1     | 80  | 10              | ≈ +18 HP    |

The baseline is injected at two existing call sites:
- `recompute_max_health_with_threads(character_sheet) -> int` — MAX_HEALTH baseline
  added on top of the character's base max-health. Called at weave and imbue time so
  the bonus updates whenever thread investment changes.
- `apply_damage_reduction_from_threads(character, damage_amount) -> int` — DR baseline
  subtracted before returning adjusted damage. Called by the `DamagePreApply` subscriber.

The invariant from #566 is unaffected: encounter difficulty scales on party size + average
level only. Thread-rich parties are simply stronger; they are not matched by tougher
enemies.

**Which threads a rule reads (#5093, ADR-5093).** Only thread survivability sums over every
thread a character owns, because a broad investment should make her sturdier with diminishing
returns. A vow perk, a covenant role's blend term and a specialty row read only the holder's vow
thread (the COVENANT_ROLE thread on the role's anchor), as a share of one level's width at that
thread's rung (`thread_rung`, `level // 10`), so a Gift-heavy character does not out-power a
vow-focused one and a covenant mate's perk is sized by the mate who holds it. The per-rung pools
and caps a thread feeds (the Sinner's Sineating cap and the Hollow's maximum, the outfit trickle,
techniques per gift, the moon tuning, the rescue budget, the facet effect bonus and the vow
added-effect scaling) are baseline rows on their own `ModifierLane`, read at the thread's rung
through `level_baseline`; see `docs/systems/checks.md`. The cost to raise a thread is the shared
development curve (see "Thread development cost formula").

**Field-name note:** `target_kind` is used uniformly across `Thread`,
`ThreadPullEffect`, and `ThreadWeavingUnlock`. Avoid the synonym `target_type` to
keep query/serializer code consistent.

#### `ThreadWeavingUnlock` (authored catalog, SharedMemoryModel)

Same discriminator + typed FK pattern as `Thread`. Each anchor type has its natural
granularity — there's no uniform "scope" enum; the right FK is the right granularity.

```
ThreadWeavingUnlock
  target_kind             CharField choices        # same as Thread.target_kind minus
                                                    #   RELATIONSHIP_CAPSTONE
                                                    #   (subordinate to track unlock)

  # Discriminator-driven FKs — exactly one populated per target_kind
  unlock_trait              FK Trait              null=True   # TRAIT: per specific Trait
  unlock_gift               FK Gift               null=True   # TECHNIQUE: covers all
                                                              #   techniques under Gift
  unlock_item_typeclass_path CharField   blank=True            # ITEM: typeclass path,
                                                              #   e.g. "typeclasses.
                                                              #   weapons.Sword"
                                                              # validated against a
                                                              # module-level constant
                                                              # in world/magic/constants.py
                                                              # (THREADWEAVING_ITEM_TYPECLASSES)
                                                              # at save; covers all
                                                              # item subclasses by
                                                              # typeclass inheritance
  unlock_track              FK RelationshipTrack  null=True   # RELATIONSHIP_TRACK:
                                                              #   per track type
  # SANCTUM threads do not need a separate unlock row — a character may weave a
  # SANCTUM thread on any SanctumDetails they are associated with. The anchor cap
  # (sanctum.feature_instance.level × 10) is enforced at imbue time.

  xp_cost                 PositiveIntegerField
  paths                   M2M Path                 # which Paths treat as in-band
  out_of_path_multiplier  DecimalField default=2.0
```

**No `name` or `description` columns.** YAGNI — every authored unlock
maps cleanly to "ThreadWeaving: <target>" derived from the discriminator
FK (`unlock_trait.name`, `unlock_gift.name`, etc.); the
`ThreadWeavingTeachingOffer.pitch` carries the per-teacher narrative
flavor when an unlock is being offered. A derived `__str__` /
`display_name` property on the model produces the label for admin and
API surfaces:

```python
@property
def display_name(self) -> str:
    if self.target_kind == TargetKind.TRAIT:
        return f"ThreadWeaving: {self.unlock_trait.name}"
    if self.target_kind == TargetKind.TECHNIQUE:
        return f"ThreadWeaving: Gift of {self.unlock_gift.name}"
    if self.target_kind == TargetKind.ITEM:
        return f"ThreadWeaving: {self.unlock_item_typeclass_path.rsplit('.', 1)[-1]}"
    if self.target_kind == TargetKind.RELATIONSHIP_TRACK:
        return f"ThreadWeaving: {self.unlock_track.name} bonds"
```

**Uniqueness via per-discriminator partial unique constraints** (PostgreSQL
partial indexes, already an established pattern in this codebase):

```python
class Meta:
    constraints = [
        UniqueConstraint(
            fields=["unlock_trait"],
            condition=Q(target_kind="TRAIT"),
            name="unique_threadweaving_unlock_trait",
        ),
        UniqueConstraint(
            fields=["unlock_gift"],
            condition=Q(target_kind="TECHNIQUE"),
            name="unique_threadweaving_unlock_gift",
        ),
        UniqueConstraint(
            fields=["unlock_item_typeclass_path"],
            condition=Q(target_kind="ITEM"),
            name="unique_threadweaving_unlock_item",
        ),
        UniqueConstraint(
            fields=["unlock_track"],
            condition=Q(target_kind="RELATIONSHIP_TRACK"),
            name="unique_threadweaving_unlock_track",
        ),
    ]
```

This guarantees one unlock per anchor (one Strength unlock, one Sword
unlock, etc.) without needing a contrived `name` to enforce it.

Granularity by target_kind:

- `TRAIT` — one unlock per specific Trait (Strength, Seduction, Agility, etc.). NPC
  teachers like "Path-of-Steel master teaches ThreadWeaving for Strength" or "succubus
  teaches ThreadWeaving for Seduction" map directly.
- `TECHNIQUE` — one unlock per Gift, covering all techniques under it. Buying
  "ThreadWeaving for the Gift of the Blade" lets the character weave into every
  blade-Gift technique they know.
- `ITEM` — one unlock per item typeclass path. "ThreadWeaving for Swords" maps to
  `typeclasses.weapons.Sword` and covers any subclass by typeclass inheritance. New
  item categories normally come into existence as new typeclasses, so this dimension
  is the natural fit. Allowed paths are registered (small registry) and validated at
  save. If we ever need orthogonal categories that don't match typeclass boundaries,
  add an `ItemCategory` model later — the discriminator can carry both.
- `SANCTUM` — no separate unlock row needed. Characters may weave SANCTUM threads
  on any SanctumDetails they are associated with. The anchor cap
  (`sanctum.feature_instance.level × 10`) is the gate; Imbuing raises it as the
  Sanctum levels up.
- `RELATIONSHIP_TRACK` — one unlock per RelationshipTrack type. "ThreadWeaving for
  Romantic Bonds" / "for Antagonistic Bonds" / "for Mentorship Bonds." Capstones
  inherit from the parent track's unlock.

`clean()` enforces discriminator/FK match exactly like `Thread.clean()`. Database
`CheckConstraint`s enforce the same at the row level.

#### `CharacterThreadWeavingUnlock` (record of purchase)

```
character        FK CharacterSheet
unlock           FK ThreadWeavingUnlock
acquired_at      DateTimeField auto_now_add=True
xp_spent         PositiveIntegerField    # actual cost paid (in-Path or out-of-Path)
teacher          FK RosterTenure null=True   # who taught it (audit, not enforcement)
class Meta: unique_together = (character, unlock)
```

A new model, parallel to `progression.CharacterUnlock` (which is class-level-only,
not a generic unlock catalog). Records that a character has bought the right to
weave threads against the unlock's anchor scope. Path multiplier (out-of-Path)
applies at acceptance time and is captured in `xp_spent`, not stored on the offer.

Eligibility check when a player attempts to weave a new thread on an anchor:

- TRAIT → `CharacterThreadWeavingUnlock(unlock__unlock_trait=anchor)` exists
- TECHNIQUE → `CharacterThreadWeavingUnlock(unlock__unlock_gift=anchor.gift)` exists
- ITEM → `CharacterThreadWeavingUnlock(unlock__unlock_item_typeclass_path=p)` exists
  for some `p` such that `anchor.db_typeclass_path` is `p` or a subclass of it
  (typeclass-inheritance walk)
- SANCTUM → no unlock row required; character must be associated with the Sanctum
- RELATIONSHIP_TRACK / RELATIONSHIP_CAPSTONE →
  `CharacterThreadWeavingUnlock(unlock__unlock_track=anchor.track_type)` exists

#### `CombatPull` and `CombatPullResolvedEffect` (live in `world/combat`)

A committed pull declared during a combat round. Persists the resolved
effects so the round resolver can apply them to every action of the
participant, and so a `DamagePreApply` subscriber can read VITAL_BONUS
contributions without re-running pull resolution. Cleared when the
encounter advances past `round_number` (see §3.8).

```
CombatPull
  participant      FK CombatParticipant on_delete=CASCADE
  encounter        FK CombatEncounter   on_delete=CASCADE
  round_number     PositiveIntegerField              # encounter.round_number
                                                     #   when committed
  resonance        FK Resonance         on_delete=PROTECT
  tier             PositiveSmallIntegerField         # 1, 2, or 3 (tier-0 is
                                                     #   passive, not pulled — §3.8)
  threads          M2M Thread                        # the threads pulled
  resonance_spent  PositiveIntegerField              # audit
  anima_spent      PositiveIntegerField              # audit
  committed_at     DateTimeField auto_now_add=True
  class Meta:
    unique_together = (participant, round_number)    # one pull per round
                                                     #   per participant
```

The resolved per-effect snapshot is stored in a child table — one row
per scaled effect — rather than a JSONField, per the project's
"no JSONField" rule:

```
CombatPullResolvedEffect
  pull                FK CombatPull on_delete=CASCADE  related_name="resolved_effects"
  kind                CharField choices                # FLAT_BONUS | INTENSITY_BUMP |
                                                       #   VITAL_BONUS | CAPABILITY_GRANT |
                                                       #   NARRATIVE_ONLY (mirrors
                                                       #   ThreadPullEffect.effect_kind)
  authored_value      IntegerField null=True           # the row's authored amount
                                                       #   (null for non-numeric kinds)
  level_multiplier    PositiveSmallIntegerField        # round(thread_level_multiplier(
                                                       #   source_thread.level)) (#1718)
                                                       #   from §5.4
  scaled_value        IntegerField null=True           # authored_value × level_multiplier
                                                       #   (null for non-numeric kinds)
  vital_target        CharField choices null=True      # populated for VITAL_BONUS only
                                                       #   (MAX_HEALTH | DAMAGE_TAKEN_REDUCTION)
  source_thread       FK Thread on_delete=PROTECT      # which thread contributed this
  source_thread_level PositiveSmallIntegerField        # thread.level at commit
                                                       #   (frozen — thread can imbue
                                                       #    higher mid-round without
                                                       #    re-scaling the pull)
  source_tier         PositiveSmallIntegerField        # the tier this row applies at
                                                       #   (0..pull.tier per §5.4)
  granted_capability  FK Capability null=True          # populated for CAPABILITY_GRANT only
  narrative_snippet   TextField blank                  # captured from
                                                       #   ThreadPullEffect.narrative_snippet
                                                       #   so display text doesn't drift
                                                       #   if authoring changes mid-round
```

The deliberate choice to freeze a snapshot at commit rather than
re-derive at apply-time:

- The pull's effects must not change if the underlying `ThreadPullEffect`
  or `Thread.level` rows are edited mid-round (rare, but possible during
  staff authoring or imbuing between actions).
- Read paths (round resolver, `DamagePreApply` subscriber) stay query-free
  beyond the initial fetch — the rows carry everything they need.
- Expiry is a single cascading delete (CombatPull → resolved effects),
  followed by `recompute_max_health_with_threads` for the participant
  to apply clamp-not-injure.

`source_thread`, `granted_capability`, and `vital_target` keep proper FK /
enum integrity. `clean()` enforces the same payload alignment as
ThreadPullEffect — exactly one of `scaled_value` / `granted_capability` /
`narrative_snippet` populated per `kind`.

**Why a model and not in-memory only:** the encounter outlives a single
request. The DECLARING → RESOLVING → next-round transition can span
multiple HTTP calls (or websocket events) and a server restart mid-encounter
would otherwise lose all committed pulls. The identity-mapped
SharedMemoryModel cache means reads still don't hit the database after
warm-up.

### 2.2 Modified existing models

#### `CharacterRelationship` gets three new optional fields

- `is_soul_tether` BooleanField default=False (migrated concept from old Thread)
- `soul_tether_role` CharField choices (ABYSSAL | SINEATER | null) — Spec B uses this
- `magical_flavor` TextField blank — short player-authored descriptor of the bond's
  magical quality ("the weight of debts owed," "a shared dream we both remember").
  Distinct from journals; a one-line identity for the bond.

#### `CharacterResonance` — identity + currency, unified

CharacterResonance becomes the single per-character per-resonance row. It is both
the identity anchor (the row's existence = "this character is associated with
this resonance") and the currency bucket (the row carries spendable balance and
monotonic lifetime).

```
character_sheet  FK CharacterSheet      on_delete=CASCADE
resonance        FK Resonance           on_delete=PROTECT
balance          PositiveIntegerField default=0   # spendable; no cap
lifetime_earned  PositiveIntegerField default=0   # audit/metrics, never decremented
claimed_at       DateTimeField auto_now_add=True
flavor_text      TextField blank                  # player-authored manifestation
class Meta: unique_together = (character_sheet, resonance)
```

Field changes from the existing model:
- **Add** `balance`, `lifetime_earned`, `claimed_at` (the merged-in pool fields).
- **Drop** `scope`, `strength`, `is_active`, `created_at` — the old `is_active`
  flag was the only field with consumers (`_apply_magical_scars`); post-merge,
  row existence replaces the flag (deleting the row is the deactivation path).
  `scope`, `strength`, and the old `created_at` had no code reading them
  (serializer-only), and are dropped. `claimed_at` replaces `created_at` with
  clearer naming.
- **Re-FK** `character` (was `FK ObjectDB`) → `character_sheet` (FK CharacterSheet).
  Aligns with the project rule "Avoid direct FKs to ObjectDB" and matches every
  other per-character model in this spec.

Rows are created either:
- explicitly at character creation / through a Spec C identity moment
  (with `balance=0`, `lifetime_earned=0`), OR
- lazily on first `grant_resonance` call (the row is the bucket — the bucket
  *is* the identity).

The semantic shift from the prior spec draft: there is no longer a distinction
between "claimed identity without earned currency" and "earned currency without
claimed identity" — earning currency *is* claiming the identity. Chargen and
Spec C author rows-with-zero-balance to express claim-without-earn; the inverse
(currency-without-claim) is impossible by construction.

Mage Scars (`world/mechanics/effect_handlers.py::_apply_magical_scars`) updates
its origin-derivation query: previously `CharacterResonance.objects.filter(
character=character, is_active=True).order_by("-pk").first()`, now
`character.resonances.most_recently_earned()` (handler method that picks the
row with the highest `lifetime_earned`, ties broken by `-pk`). The `is_active`
filter is dropped because row existence replaces it.

#### `JournalEntry` gains `related_threads` M2M to `Thread`

Purely for UI aggregation on the "Who I Am" page. Optional, no mechanical effect.

### 2.3 Deletions

- `magic.Thread` (5-axis model) — axis values discarded (no live data confirmed by user);
  `is_soul_tether` migrates to CharacterRelationship.
- `magic.ThreadType` — superseded by `RelationshipTrack` for relationship flavor.
- `magic.ThreadJournal` — replaced by relationships-app writeups + `JournalEntry.related_threads`.
- `magic.ThreadResonance` — superseded by `Thread.resonance` single-FK.
- `magic.CharacterResonanceTotal` — obsolete (no rank).

### 2.4 Constraint summary

- `Thread.level ≤ effective_cap(thread)` — enforced in `clean()` and at every
  spend site (§3.2). All caps share a **common internal scale matching skills**
  (10/20/30…), so the math composes uniformly.

#### Anchor cap rules (per `target_kind`)

The `compute_anchor_cap(thread)` helper normalizes each anchor's "how much
investment can this carry?" to the common scale:

  - **TRAIT** — `cap = CharacterTraitValue.value` for that Trait. Trait/skill
    internal values are already 1–100 on the same scale; no conversion needed.
  - **TECHNIQUE** — `cap = Technique.level × 10`. Techniques are 1–5 internal
    today; multiplying by 10 lands them on the common scale (level-3 technique
    → cap of 30, matching a level-3 skill). When the Technique system gains a
    finer-grained level, the multiplier adjusts; the formula stays.
  - **RELATIONSHIP_TRACK** — `cap = RelationshipTrackProgress.tier_index × 10`.
    Tracks are tier-driven (1–N); multiplier matches the technique normalization.
    If `tier_index` exposes a finer internal value in the future, drop the
    multiplier accordingly.
  - **RELATIONSHIP_CAPSTONE** — `cap = path_stage × 10` (path-derived). Capstones
    are rare and earned; the path stage is the only meaningful gate beyond the
    fact of having earned the capstone at all.
  - **SANCTUM** — `cap = sanctum.feature_instance.level × 10`. SANCTUM is the
    leveled room anchor; as the Sanctum is upgraded its Thread can be imbued
    further. A SANCTUM Thread is also pull-applicable ("in-sanctum boost") while
    the character is physically inside the Sanctum's room.
  - **ITEM** — TBD (deferred to Spec D). Spec D's ritual-grade item authoring
    introduces "magical significance" as a first-class concept; the cap formula
    lands there. Until Spec D ships, the spend service rejects ITEM-anchored
    Imbuing. Threads may still be woven on items (free) and pulled (existing
    tier-0/1/2/3 mechanics work because effects are authored, not derived from
    level), but level is pinned at 0.
  - **Bare ROOM** — removed. Room-anchored threads use the SANCTUM `target_kind`.

#### Path cap (universal ceiling)

Independently of the anchor cap, every thread is also capped by the character's
level (#4585; this replaced the original Path-stage cap):

```
level_cap = get_character_path_level(character) × PATH_LEVEL_CAP_MULTIPLIER (10)
         (get_character_path_level returns at least 1, so a character with no
          class level can carry a thread stored at 10, shown 1, at most)
```

A level-4 character's threads stop at stored 40 (shown 4). This guarantees no
thread is shown higher than its owner's level even if the anchor itself (e.g., a
high-tier trait inherited from CG) would permit higher.

#### Effective cap

```
effective_cap(thread) = min(level_cap(thread.owner), anchor_cap(thread))
```

The spend service uses `effective_cap`. The My Threads page surfaces both
component values so players see *which* gate is the active one ("path-locked"
vs. "anchor-locked").
- `CharacterResonance.balance ≥ 0` — enforced at spend sites.
- `Thread` uniqueness: one thread per (owner, target) anchor (#5123; it was per resonance too), via partial
  unique indexes keyed to `target_kind`. One partial unique per `target_kind` value,
  each constraining the matching `target_*` FK column. **Note:** Capstone *threads* still
  get their own partial unique (`target_capstone` keyed to
  `target_kind="RELATIONSHIP_CAPSTONE"`) even though capstone *unlocks* are inherited
  from the parent track per §6.5 — unlock inheritance and thread uniqueness are
  independent concerns.

---

## 3. Resonance Economy

### 3.1 Earn interface

Spec C will author the gain surfaces (social scenes, peer endorsement, environment/outfit
tagging). Spec A exposes the service function those gain surfaces will call:

```python
def grant_resonance(
    character: CharacterSheet,
    resonance: Resonance,
    amount: int,
    source: str,           # short audit label, e.g. "social_scene_endorsement"
    source_ref: int | None = None,   # optional FK pk to the originating event
) -> CharacterResonance:
    """
    Atomically grant `amount` of `resonance` to `character`'s row.
    Creates the CharacterResonance row lazily if it doesn't exist
    (earning currency claims the identity — see §2.2).
    Increments both `balance` and `lifetime_earned`.
    Emits a `ResonanceGranted` event.
    """
```

`CharacterResonance.balance` has no cap (decision from Q13). The balance grows freely;
the strategic tension is over allocation, not over hitting a ceiling.

### 3.2 Spend interface

Two distinct spend paths:

#### Imbue spend (development-point bucket fill via Imbuing ritual)

```python
def spend_resonance_for_imbuing(
    character: CharacterSheet,
    thread: Thread,
    resonance: Resonance,        # #5123: the held resonance that pays
    amount: int,                 # resonance to convert into developed_points
) -> ThreadImbueResult:
    """
    Convert `amount` of resonance from the matching pool into
    `amount` developed_points on `thread` (1:1 at launch — staff-tunable
    via a single config row). Then advance `thread.level` greedily as
    long as the bucket affords the next level's cost AND the level isn't
    blocked by an XP-locked boundary.

    Validates:
      - character owns thread
      - character_resonance.balance >= amount
      - thread.level < effective_cap(thread)   (per §2.4)
      - amount > 0

    Within the greedy advancement loop, for each candidate next level N+1:
      cost = dp_cost_for_step(N) * imbue_cost_multiplier   (shared curve, #5093)
      if developed_points < cost:
          stop — bucket holds remainder
      if (N + 1) % 10 == 0:       # crossing an XP-locked boundary
          if not ThreadLevelUnlock(thread, unlocked_level=N+1).exists():
              stop — XP gate not paid; bucket holds remainder
      if (N + 1) > effective_cap(thread):
          stop — capped; bucket holds remainder
      thread.level = N + 1
      thread.developed_points -= cost

    Atomic (single transaction, in-memory mutation of the SharedMemoryModel
    instances): decrements character_resonance.balance, increments
    thread.developed_points, advances thread.level as far as the bucket and
    gates allow.

    Returns a ThreadImbueResult dataclass with:
        - resonance_spent: int
        - developed_points_added: int
        - levels_gained: int
        - new_level: int
        - new_developed_points: int
        - blocked_by: Literal[
              "NONE", "XP_LOCK", "ANCHOR_CAP", "LEVEL_CAP", "INSUFFICIENT_BUCKET"
          ]
    Emits a `ThreadImbued` event.
    Raises `ResonanceInsufficient`, `AnchorCapExceeded`, `LevelCapExceeded`,
    or `InvalidImbueAmount` on failure.
    """
```

This is the function `Ritual("Rite of Imbuing")` dispatches to. Called only via
`PerformRitualAction`, never directly from the My Threads page.

#### Cross XP-locked boundary (separate spend)

```python
def cross_thread_xp_lock(
    character: CharacterSheet,
    thread: Thread,
    boundary_level: int,         # the XP-locked level being unlocked, e.g. 20
) -> ThreadLevelUnlock:
    """
    Pay XP to permit `thread` to advance into `boundary_level`.

    Validates:
      - character owns thread
      - boundary_level matches a ThreadXPLockedLevel row
      - boundary_level == thread.level + (some increment that the bucket
        could currently reach)  — UI prevents pre-paying boundaries the
        thread has no near-term shot at, but the service only enforces
        "boundary_level > thread.level" (no double-unlock; idempotency
        via unique_together on ThreadLevelUnlock)
      - character.xp_balance >= ThreadXPLockedLevel.xp_cost
      - boundary_level <= effective_cap(thread)

    Atomic: decrements XP, creates ThreadLevelUnlock row.
    Emits a `ThreadXPLockUnlocked` event.
    Raises `XPInsufficient` or `AnchorCapExceeded` on failure.
    """
```

This is the function the "Unlock next tier" UI button calls (separate from
the Imbuing ritual flow). Players unlock a boundary *before* attempting to
imbue past it; in practice the UI surfaces the unlock as the next-step CTA
when a thread's bucket is approaching the boundary.

#### Pull spend (in-action amplification)

```python
def spend_resonance_for_pull(
    character: CharacterSheet,
    resonance: Resonance,
    tier: int,                          # 1, 2, or 3 from ThreadPullCost
    threads: list[Thread],              # the threads being pulled this action
    action_context: ActionContext,      # for anchor-involvement validation
) -> ResonancePullResult:
    """
    Atomically debit the matching CharacterResonance row's `balance` for
    the chosen tier's `resonance_cost` times `len(threads)`, plus
    `anima_per_thread * len(threads)` anima from the character's
    `CharacterAnima` row: every thread pulled pays both, the first
    included (#5066; computed once in `pull_cost_totals`).

    PULL-COST TUNING SURFACE (expected to churn in playtest):
      - Per-tier numbers (resonance_cost, anima_per_thread) live in
        ThreadPullCost rows — see Spec A §2.1 ThreadPullCost. Change
        values via admin / factory; no code edit needed.
      - Cost formula shape (since #5066 "resonance_cost × n_threads" +
        "anima_per_thread × n_threads") lives in one place,
        `pull_cost_totals` (`world/magic/services/threads.py`), which the
        commit, the preview and the auto-pull all read. Do NOT add a
        second recomputation site.

    Validates:
      - all threads owned by `character`
      - all threads share `resonance`
      - anchor-involvement per §5.2 (system check for non-relationship anchors;
        player-asserted for relationship anchors — caller passes the assertion
        through `action_context`)
      - character_resonance.balance and CharacterAnima.current sufficient
    Returns a structured ResonancePullResult dataclass (defined in
    `world/magic/types.py`) with:
        - resonance_spent: int
        - anima_spent: int
        - resolved_effects: list[ResolvedPullEffect]
            # Each ResolvedPullEffect carries the source ThreadPullEffect plus
            # `level_multiplier`, `scaled_value`, and source-thread metadata
            # so the action layer can apply the per-effect scaled outcome
            # without re-deriving it from the raw row.
    Emits a `ThreadsPulled` event.
    """
```

Both spend functions run in a single Django transaction and mutate the
SharedMemoryModel-cached `CharacterResonance` and `CharacterAnima` instances
in-memory before saving. Because Evennia runs as a single process and
all spend paths route through the same identity-mapped instances, no
row-level locking (`select_for_update`) is needed — concurrent spend
calls from different actors in overlapping turns serialize naturally
on the GIL and the in-memory state is the source of truth.

This is consistent with the project-wide "Trust the Identity Map"
principle (see CLAUDE.md): SharedMemoryModel instances are the canonical
Python objects for these rows; once loaded, every reader/writer in the
process sees the same instance. We would only need `select_for_update`
if (a) writes happened via raw queryset `.update()` calls bypassing the
identity map, or (b) the project moved to a multi-process worker model.
Neither applies. If either becomes true later, lock semantics get
revisited then.

**Dependency note:** `CharacterAnima` (current/maximum) is the existing magic-system
anima model in `world/magic/models.py`. Spec A reuses it directly — no new pool
model is introduced for anima.

### 3.3 Allocation is player-driven

There's no automatic allocation of incoming resonance to specific threads. Resonance
accumulates as `CharacterResonance.balance`; the player decides via Imbuing rituals
which threads to spend on. This makes specialization a deliberate choice (lean hard
into one resonance → develop fewer threads more deeply, or spread → many shallow
threads).

The dashboard surfaces decision-support (which threads are imbue-ready, which are
near an XP-locked boundary, which are at effective_cap) but never auto-spends.

### 3.4 Lifetime metrics

`CharacterResonance.lifetime_earned` is monotonically incremented and never debited. Useful
for:

- Achievements ("earned 1000 lifetime Celestial resonance")
- Soft retro-unlocks if we ever want to gate something on cumulative identity work
- Analytics on which resonances different player archetypes converge on

### 3.5 Concurrency model

All spends and grants run in single Django transactions and mutate the
SharedMemoryModel-cached `CharacterResonance` / `CharacterAnima` instances
in-memory before saving. Single-process Evennia + identity-mapped instances
means concurrent reads/writes converge on the same Python object and
serialize naturally on the GIL — no row-level locks (`select_for_update`)
needed. See §3.2 for the full rationale and the conditions under which
locks would need to come back.

### 3.6 CharacterResonance service helpers

```python
def get_or_create_character_resonance(
    character, resonance
) -> CharacterResonance: ...

def imbue_ready_threads(character) -> list[Thread]:
    """Threads whose matching character_resonance.balance > 0 and whose
       level < effective_cap — i.e. threads the player could productively
       imbue right now."""

def near_xp_lock_threads(
    character, within: int = 100
) -> list[ThreadXPLockProspect]:
    """Threads whose developed_points are within `within` of crossing
       the next XP-locked boundary AND that boundary isn't already
       unlocked. UI hint surface — the 'Unlock next tier' CTA appears
       on these. ThreadXPLockProspect is a small dataclass:
         (thread, boundary_level, xp_cost, dev_points_to_boundary)."""

def threads_blocked_by_cap(character) -> list[Thread]:
    """Threads at effective_cap — no more imbuing helps until either
       the anchor advances (e.g., underlying trait improves) or the
       character's path stage increases. UI shows 'capped' badge."""
```

These power the My Threads page. None mutate.

### 3.7 Caching and character handlers

Pull resolution is on the hot path of every action with thread involvement.
Per-action queries against `Thread`, `CharacterResonance`, and the lookup tables
would grind the system to a halt; caching is required, not optional.

Two tiers of caching, both following established project conventions.

#### Lookup-table caching (free via SharedMemoryModel)

Every config/lookup model in this spec uses `SharedMemoryModel` (project
default) and rides the Evennia identity map. After the first read, all
rows are persistent Python objects — subsequent reads are pure dict
lookups, no SQL. Models in this category:

- `ThreadPullCost` (3 rows)
- `ThreadPullEffect` (authored content; expected order ~10²–10³ rows)
- `ThreadXPLockedLevel` (~10 rows)
- `ThreadWeavingUnlock` (authored content; expected order ~10²)
- `ImbuingProseTemplate` (authored content; expected order ~10¹–10²)
- `Ritual`, `RitualComponentRequirement` (authored content)
- `Resonance`, `Affinity` (existing — already SharedMemoryModel)

The pull-resolution algorithm (§5.4) walks these in-memory dictionaries
indexed by `(target_kind, resonance, tier)` — no per-action queries.
Index helpers on the Effect lookup model preload the
`(target_kind, resonance, tier) → list[ThreadPullEffect]` map at first
access via `@cached_property` on a manager method, populated from the
identity-mapped queryset.

#### Per-character handlers (mirror existing pattern)

Per-character data hangs off character handlers, matching the project's
established pattern (`character.traits` → `TraitHandler`, etc.).

- **`character.threads`** → `CharacterThreadHandler`
  - `.all()` — `Thread.objects.filter(owner=...).select_related(resonance,
    target_trait, target_technique, target_facet, target_relationship_track,
    target_capstone, target_covenant_role, target_sanctum_details)` cached as a
    list on first access via `@cached_property`
  - `.by_resonance(resonance)` — filtered view, cached per resonance
  - `.with_anchor_involved(action_context)` — returns the threads whose
    anchors are in scope for an action (per §5.2 rules); used by both
    pull resolution and tier-0 passive collection
  - `.passive_vital_bonuses(vital_target)` — sum of scaled VITAL_BONUS
    contributions for `MAX_HEALTH` recomputation and `DAMAGE_TAKEN_REDUCTION`
    subscription (called from outside the action loop, but still wants the
    cache for hot-loop combat)
  - `.invalidate()` — called by `weave_thread`, `spend_resonance_for_imbuing`,
    `cross_thread_xp_lock`, `update_thread_narrative`, and any future
    mutation; clears the `@cached_property` slots

- **`character.resonances`** → `CharacterResonanceHandler`
  - `.balance(resonance)` — returns `int` from the cached `{resonance:
    CharacterResonance}` dict (0 if no row exists yet)
  - `.lifetime(resonance)` — same shape, returns `lifetime_earned`
  - `.get_or_create(resonance)` — returns the SharedMemoryModel instance,
    creating with balance=0/lifetime_earned=0 if absent
  - `.most_recently_earned()` — returns the row with the highest
    `lifetime_earned` (ties broken by `-pk`); used by Mage Scars
    `_apply_magical_scars` to derive origin (affinity, resonance)
  - `.all()` — list of `CharacterResonance` rows for the character;
    used by the character-sheet "Who I Am" identity surface
  - `.invalidate()` — called by `grant_resonance`,
    `spend_resonance_for_imbuing`, `spend_resonance_for_pull`

Both handlers follow the project's "mutation invalidates the cache, reads
trust the cache" rule. Service functions are the only callers that
mutate; they always invalidate after mutation.

#### Why this matters

A naïve implementation of pull resolution would issue queries per
thread × per tier × per stacking pass. With caching:
- First action of the scene: ~3-5 queries to warm the per-character
  handler caches.
- Every subsequent action: zero queries on the read path. Pull commit
  issues `UPDATE` statements only for the rows that actually changed
  (the character_resonance, anima, thread).

Combat in particular hits damage-reduction subscribers per
`DamagePreApply` event; the `passive_vital_bonuses` cache is what
keeps that subscriber from being a query-per-hit disaster.

### 3.8 Pull duration and expiry

A pull's effects last from commit until the pulling participant's next
turn comes around — long enough to feel like a real investment, short
enough that pulling is a per-round decision, not a per-action cantrip.
Tier 0 stays passive (always-on while the anchor is in scope, no spend);
tiers 1–3 are pulls and follow the duration model below.

**Lifetime by context:**

| Context | Pull lifetime | State storage |
|---------|---------------|---------------|
| Combat | Round N — declared/edited during DECLARING phase, applies during RESOLVING, expires when the encounter advances to round N+1 | `CombatPull` row (§2.1), keyed unique on `(participant, round_number)` |
| Mission / Challenge with rounds | Same — borrow the round semantics; the round-aware system (Mission stage, Challenge resolution) is the unit of expiry | Same `CombatPull` model is reused if the round-aware system runs through combat infrastructure; otherwise a parallel scope-keyed model is added when that system lands. Spec A wires the combat case only. |
| Pure RP / no rounds | Ephemeral — resolves during the action, no persistence | None — `spend_resonance_for_pull` returns the resolved effects, the action layer applies them once, nothing carries forward |

**Edit-until-commit (combat):**

Players don't always know which threads to pull until they've decided
their actions for the round — pulled threads constrain which resonance
matters, which drives action choice. So the pull declaration is a
*draft* during DECLARING, not an immediate commit:

1. **Phase: DECLARING.** The player opens the pull UI, selects a
   resonance, picks threads, picks a tier. Live preview via
   `/api/magic/thread-pull-preview/` (§5.6) shows resolved effects.
   This is **client-side draft state only** — Redux slice on the
   frontend, no server write. The player can change selections freely
   while ranking their three actions (primary/secondary/tertiary)
   for the round.
2. **Commit.** When the player commits their action declarations for
   the round, the pull commits in the same atomic API call:
   `spend_resonance_for_pull(...)` debits the resonance/anima and
   writes the `CombatPull` row + `CombatPullResolvedEffect` children.
   `unique_together=(participant, round_number)` enforces "one pull
   per round per participant" at the database layer; an attempted
   second commit in the same round is rejected.
3. **Phase: RESOLVING.** The round resolver applies the committed
   pull's effects to every action of the participant for that round.
   `FLAT_BONUS`, `INTENSITY_BUMP`, `CAPABILITY_GRANT`, and
   `NARRATIVE_ONLY` rows feed the action resolver per §5.8;
   `VITAL_BONUS` rows route per §5.8 (max-health recompute,
   damage-pre-apply subscriber) and remain in effect until expiry.
4. **Round advance.** When `start_next_round(encounter)`
   (`world/combat/services/`) increments `encounter.round_number`,
   it also calls `expire_pulls_for_round(encounter)` (§7.4) which
   deletes every `CombatPull` row with `round_number < new round_number`
   for the encounter. The cascading delete drops the
   `CombatPullResolvedEffect` children with it.

**Clamp-not-injure expiry semantics.** When a pull's `VITAL_BONUS`
contribution to `MAX_HEALTH` expires, the snap-back must not retroactively
"injure" the character. If a participant pulled +20 max_health, took 15
damage during the round (current=85, max=100), and the pull then expires:
naive recomputation drops max to 80; current of 85 would imply an
overflow. The recompute service therefore clamps current to the new
max rather than reducing it below: `current_health = min(current_health,
new_max_health)`. If the character is already at or below the new max,
nothing changes. The character can never *die* from a pull expiring,
only stop being supernaturally bolstered. `apply_damage_reduction_from_threads`
(the `DamagePreApply` subscriber) reads from the *currently active*
pulls and passive contributions only — once a pull's row is deleted,
its DR no longer applies to subsequent damage events.

**Why a model and not in-memory only:** see §2.1 — the encounter outlives
a single request, the DECLARING → RESOLVING → next-round transition can
span multiple HTTP calls (or websocket events), and a server restart
mid-encounter would otherwise lose all committed pulls.

**Why edit-until-commit and not commit-on-each-edit:**
- Players need to iterate ("which threads do I pull?" depends on
  "which resonance is most relevant?" depends on "which actions am
  I declaring?"). Per-edit commits would double-debit anima or
  require a refund pipeline — strictly worse than client-side draft.
- The `CombatPull` row is the *audit* artifact; it should reflect
  what the player actually committed, not their false starts.
- Identity-mapped reads in DECLARING are zero-query (per §3.7), so
  the live preview is fast even with frequent edits.

**Multi-participant timing.** Combat is simultaneous-round, not
initiative-ordered: every participant declares for round N during
DECLARING, then RESOLVING resolves all declared actions together,
then `start_next_round` advances. So "until the puller's next turn"
collapses to "until the next round" — there's no per-actor turn
ordering inside a round. If the project ever adds initiative-ordered
combat, the same model works: expire pulls when the participant's
next turn begins (turn_index + 1), keyed on a turn cursor instead of
round number. Spec A doesn't ship that; the round-keyed implementation
is sufficient for the simultaneous model in `world/combat`.

**Ephemeral pulls (RP / no rounds).** Outside any round-aware system —
free RP scenes, social pose exchanges, one-off social/mental checks —
there is no DECLARING/RESOLVING phase to anchor a persisted pull to.
The pull commits as part of the action submission itself and applies
to that one action only:

1. **Preview (optional but recommended).** The same
   `/api/magic/thread-pull-preview/` endpoint (§5.6) works regardless
   of context — pure read, no commit. The player's UI calls it as
   they tweak thread selection; resolved effects are returned for
   display. Same caching benefits (§3.7) apply.
2. **Commit.** Whatever endpoint the action layer exposes for
   submitting an RP/social action accepts an optional pull payload
   (`{tier, thread_ids}`; the threads may mix resonances, each paid
   from its own, #5066). When present,
   `spend_resonance_for_pull(...)` runs in the same transaction as
   the action's resolution: validates, debits resonance/anima,
   resolves effects, and returns the `ResonancePullResult` to the
   action resolver. **No `CombatPull` row is written** — there is
   no combat encounter, no round number, nothing to key the row to.
3. **Apply once.** The action resolver applies the resolved effects
   to *this action only* per §5.8. The pull does not carry forward
   to subsequent actions; if the player wants the same bonus on
   their next pose, they pull again (and pay again).

**VITAL_BONUS in ephemeral context.** Defensive bonuses
(`MAX_HEALTH`, `DAMAGE_TAKEN_REDUCTION`) have no consumer outside
combat — there is no `DamagePreApply` event to subscribe to, and
ad-hoc max-health bumps for one social pose make no sense. The
spec resolves this with **visible no-op + inactive flag**:

- The preview API marks any VITAL_BONUS row in its `resolved_effects`
  list with `inactive: true` and `inactive_reason:
  "requires combat context"` when the action_context is non-combat
  (see §5.6 schema addendum below). `scaled_value` is reported as 0
  for those rows so the player sees no spurious "+20 max_health" in
  what should be a pure-RP preview.
- Commit still succeeds if the player goes through with it — the
  resonance/anima cost is paid in full, but VITAL_BONUS effects
  no-op. This is a deliberate design call: hard-rejection would be
  paternalistic and surprising; silent no-op without preview
  signalling would be a footgun. Visible no-op trusts the player
  while protecting the common case.
- The frontend UI is expected to use the inactive flag to grey out
  or hide VITAL_BONUS-only threads during RP-context pull selection,
  so the question rarely comes up in practice.

**Why no model for ephemeral pulls.** YAGNI — there is no audit
requirement, no carry-over, no concurrent-read need. The
`ThreadsPulled` audit event (§5.3) still fires and lands in the
event log for staff review of any pull (combat or RP). Without a
round number or scope object to key against, persisting an
"ephemeral pull" row would just be a stale log of single-action
spends — strictly worse than the audit event we already emit.

**Out-of-combat Situations (Mission / Challenge).** When Spec D's
Mission/Situation work introduces rounds outside combat, this model
generalizes by scoping `CombatPull` to the round-aware container
(currently `CombatEncounter`). The fields generalize cleanly:
`encounter` → `scope_object`, `round_number` stays. Spec A wires
the combat case only; the generalization is a Spec D concern.

---

## 4. UX, API, and Ritual Foundation

### 4.1 The two UI surfaces

**ThreadWeaving unlock acquisition** does NOT live in a generic XP-spend UI. It happens
through the in-game teaching system — players must be in the same scene as a teacher
who offers the unlock.

**Thread management** lives on a dedicated "My Threads" page that is inspection +
planning, not transactional. Direct level-ups don't happen here; the page surfaces
"this thread is ready to imbue" and routes the player to perform the Rite of Imbuing
in-world.

### 4.2 ThreadWeavingTeachingOffer

Mirrors the existing `CodexTeachingOffer` model exactly:

```
ThreadWeavingTeachingOffer
  teacher       FK RosterTenure
  unlock        FK ThreadWeavingUnlock
  pitch         TextField                  # what the teacher offers narratively
  gold_cost     PositiveIntegerField default=0
  banked_ap     PositiveIntegerField       # teacher's AP commitment
  created_at    DateTimeField auto_now_add=True
```

NPC Academy teachers are seeded as RosterTenure-backed offers tied to specific
ThreadWeaving unlocks. Path multiplier (in-band vs. out-of-band) is computed at
acceptance time, not stored on the offer.

### 4.3 Ritual foundation

#### `Ritual` (registry)

```
Ritual
  name                    CharField unique
  description             TextField
  hedge_accessible        BooleanField default=False
  glimpse_eligible        BooleanField default=False
  narrative_prose         TextField     # template with variable substitution

  # Execution dispatch — exactly one populated, enforced in clean()
  execution_kind          CharField choices: SERVICE | FLOW
  service_function_path   CharField blank
  flow                    FK FlowDefinition null=True on_delete=PROTECT

  # Atmosphere
  site_property           FK Property null=True on_delete=SET_NULL
                          # optional matching room-tag for a soft bonus per Q15b
```

No `kind` discriminator. Rituals can do anything a Flow or service function can do;
categorizing them up front would be the same anti-pattern as categorizing Techniques
by effect.

#### `RitualComponentRequirement` (join)

```
RitualComponentRequirement
  ritual                FK Ritual
  item_template         FK ItemTemplate
  quantity              PositiveSmallIntegerField default=1
  min_quality_tier      FK QualityTier null=True
  authored_provenance   TextField blank   # GM-facing note on narrative weight
```

All components are items. Narrative-weight components ("a liar's promise") become
ItemTemplates whose creation rules carry the narrative requirement. The authoring
machinery for ritual-grade items is **deferred to Spec D**; Spec A's Ritual model
just declares "consumes N of this template" and trusts the items system.

#### `PerformRitualAction` (ephemeral)

Runtime action object. Not a model. Composed when a ritual is invoked, executes,
emits events, exits.

```
PerformRitualAction(
    actor: CharacterSheet,
    ritual: Ritual,
    components_provided: list[ItemInstance],
    kwargs: dict,                      # ritual-specific parameters
)

execute():
    1. Validate components_provided satisfy all ritual.requirements
       (matches template, quantity, min_quality_tier)
    2. Atomically consume the components
    3. Apply site_property bonus if room property matches (Q15b)
    4. Dispatch:
        SERVICE: import path, call(actor=actor, **kwargs)
        FLOW:    trigger ritual.flow with (actor=actor, **kwargs)
    5. Emit RitualPerformed event
    6. Render narrative_prose with substitution
```

Authoring a new ritual is data + (optionally) a Flow. No code change required for
content-authored rituals.

#### Imbuing ritual concrete authoring

```
Ritual(
    name="Rite of Imbuing",
    description="A focused meditation in which you pour your earned resonance "
                "into a thread, hardening it into deeper magical purchase.",
    hedge_accessible=False,
    glimpse_eligible=False,
    execution_kind=SERVICE,
    service_function_path="world.magic.services.spend_resonance_for_imbuing",
    site_property=None,    # any room works; the site-bonus mechanism for
                           # matching properties is deferred to Spec D's
                           # broader ritual-site-bonus design (see §8.3)
    narrative_prose="<varied per resonance + anchor kind, see prose template>",
    requirements=[],       # no components for Imbuing
)
```

#### `ImbuingProseTemplate` (lookup, SharedMemoryModel)

Authored prose for the Rite of Imbuing, indexed by the resonance and the anchor's
kind. PerformRitualAction selects the matching row at execution time and falls
back to a generic prose if no specific row exists.

```
ImbuingProseTemplate
  resonance     FK Resonance null=True       # null = any resonance (fallback)
  target_kind   CharField choices null=True  # null = any kind (fallback)
  prose         TextField                    # template with {actor}, {anchor}, etc.
  class Meta:
    unique_together = (resonance, target_kind)
```

Selection precedence at runtime: exact (resonance, target_kind) match → match on
resonance only → match on target_kind only → both null (universal fallback).
Authored content; no schema migration carries content (factories seed test data,
out-of-band script seeds dev/prod).

### 4.4 The "My Threads" page

Layout:

- **Header strip** — character's aura (existing `CharacterAura` prose, not numbers) +
  per-resonance pool tiles showing balance + lifetime_earned + a soft "this resonance
  is hungry" indicator.
- **Threads list**, default-grouped by resonance (toggle to anchor type — see Q16).
  Each row:
  - Player-authored `name` (defaulted to "{Resonance} thread on {anchor}" if
    blank) + anchor name + kind icon
  - Resonance tag + level (the stored level since #5091, e.g. 30 → "Lv 30")
  - Player-authored `description` collapsed by default; "✎" affordance to
    edit in place
  - `developed_points` progress bar — fill = `developed_points / next-level cost`,
    plus a tick mark on the bar at the position of the next XP-locked boundary
    (so the player can see "I'm 60 dev points away from needing to spend XP")
  - Cap badges: shows `effective_cap` and which gate is active
    ("Path-locked at 30" or "Anchor-locked at 50")
  - State-aware action button (one CTA at a time, prioritized in this order):
    - "Find a Teacher" — if anchor kind isn't unlocked (links to teaching-offer
      discovery filtered to that anchor type)
    - "Unlock Lv N" — if `developed_points` is within sight of an XP-locked
      boundary AND the player has enough XP for it (calls
      `cross_thread_xp_lock`)
    - "Begin Imbuing Ritual" — if pool has spendable balance and the thread
      is below `effective_cap` (links to in-game ritual flow which calls
      `spend_resonance_for_imbuing`)
    - "Capped" badge — if at `effective_cap`, with hover text explaining the
      gate (path stage / anchor value / Spec D pending for ITEM)
  - Pull-tier cost preview (informational only; pulls happen in action UI),
    annotated with "scales with thread level (Lv {n} = ×{n} multiplier)" so
    players see the level investment paying off
  - Anchor link (jumps to relationship/item/room/technique detail)
- **Relationship-anchored threads also appear inside the relationship page itself**
  as a sidebar card with the same affordances.

The page never mutates threads directly except for in-place edits to `name` and
`description` (pure narrative, no mechanical effect). All level-ups route
through `PerformRitualAction("Rite of Imbuing", thread_id=N, amount=X)`;
all XP-lock crossings route through `cross_thread_xp_lock`.

### 4.5 API surface

```
GET    /api/magic/threads/                       own threads + display data
GET    /api/magic/threads/{id}/                  single thread detail
POST   /api/magic/threads/                       weave a new thread (gated by
                                                  CharacterThreadWeavingUnlock for
                                                  the anchor's kind+target — see
                                                  §6.1; weaving itself is free,
                                                  the strategic spend is Imbuing)
DELETE /api/magic/threads/{id}/                  soft retire (kept for history)

GET    /api/magic/character-resonances/          own per-resonance balance +
                                                  lifetime_earned (the existing
                                                  CharacterResonance endpoint,
                                                  reshaped per §2.2)

POST   /api/magic/rituals/perform/               body: {ritual_id, kwargs,
                                                        components: [item_ids]}
                                                  invokes PerformRitualAction
                                                  Imbuing uses kwargs={thread_id}

POST   /api/magic/thread-pull-preview/           pre-commit pull preview;
                                                  read-only; full request /
                                                  response shape in §5.6

GET    /api/magic/teaching-offers/               extends codex teaching-offer
                                                  discovery surface (Q17 lean)
                                                  filterable by anchor type
```

`/api/magic/aura/` already exists; the page consumes it.

### 4.6 Carry-over questions still open

- **Q16** — Default grouping on My Threads page (resonance vs. anchor type). Lean:
  resonance.
- **Q17** — Whether the teaching-offer discovery surface is extended in Spec A or
  deferred. Lean: extend, since landing on a teacher should show all their offers
  in one place.

These are UX details that don't block the data/service layer; can be confirmed at
implementation time.

---

## 5. Pull Mechanics in Detail

### 5.1 Pull commitment timing

Pulls are **pre-roll commitment** (Q21=a). The player chooses a resonance, picks
threads to pull, picks a tier (1/2/3), commits the spend, and *then* the action
resolves. No mid-action or post-roll pulls. Reasons:

- Predictable: a player knows what they paid for before the dice land.
- Dramatic: pre-commitment is the "I'm going all-in" moment, not a hedge after seeing
  the result.
- Matches existing magic-system intensity-tier resolution (intensity is set before
  resolution, not after).
- Removes mid-resolution decision paralysis.

The pull-preview endpoint (`/api/magic/thread-pull-preview/`) lets the player see the
resolved effect list *before* committing — informed pre-commitment, not blind.

### 5.2 Anchor-involvement rules per target_kind

A thread's tier-0 passive auto-applies, and a player may declare a pull on a thread,
only when the thread's anchor is "involved in the action." Definitions per kind:

- **TRAIT** — the trait is checked or contributes to the check. Direct.
- **TECHNIQUE** — the technique is being used in the action. Direct.
- **ITEM** — the item is wielded/equipped/being used in the action. Direct.
- **SANCTUM** — the action is happening inside the Sanctum's room. The pull is
  also applicable ("in-sanctum boost") when the character is in that room.
- **RELATIONSHIP_TRACK / RELATIONSHIP_CAPSTONE** — hybrid (Q20=d):
  - **Tier-0 passive** auto-applies when the relationship's other party is a
    participant in the scene (present and engaged). Clean system trigger.
  - **Pulls** are player-asserted: the player declares the relationship is relevant
    ("I channel my dead mentor's resolve as I make this stand") with no system
    presence/target check. Maximum narrative agency. Pull cost is the throttle.

### 5.3 GM audit-trail backstop

Every pull emits a `ThreadsPulled` event recording: actor, action, threads pulled,
tier, resonance/anima spent. Player-asserted relationship pulls are reviewable
post-hoc. Staff can intervene narratively if a player treats pulls as a slot
machine; no upfront enforcement code is needed. Trust + audit + remediation, not
gatekeeping. (Pre-empting Arx-1-era over-engineering for abuse cases that may
never arise.)

### 5.4 Pull resolution algorithm

Given an action with the pulling character, the chosen resonance, the chosen tier,
and the list of threads to pull:

```
1. Validate:
   - All pulled threads are owned by the actor.
   - All pulled threads share the chosen resonance.
   - For non-relationship anchors: anchor is involved (per 5.2).
   - For relationship anchors: player has asserted involvement (no system check).
   - character_resonance.balance >= ThreadPullCost(tier).resonance_cost *
     len(threads).
   - CharacterAnima.current >= ThreadPullCost(tier).anima_per_thread *
     len(threads).
   # ── Pull-cost formula (TUNING KNOB — see §2.1 ThreadPullCost) ──
   # Since #5066 every thread pulled pays the tier's resonance_cost and
   #   its anima_per_thread, the first included (`pull_cost_totals`).
   # Per-tier numbers are pure data in ThreadPullCost rows — change via
   #   admin / factory.
   # Formula shape is `pull_cost_totals`; validation and debit both
   #   read it.

2. Atomically debit (single transaction, in-memory mutation of the
   SharedMemoryModel-cached character_resonance and anima instances):
   - CharacterResonance.balance -= resonance_total
   - CharacterAnima.current -= anima_total
   # ── Both totals come from `pull_cost_totals(tier, n_threads)` (#5066),
   #    the one place that computes pull cost. Do NOT introduce another.

3. For each pulled thread:
   For each effect_tier in 0..tier:
     Find ThreadPullEffect rows matching:
       (target_kind=thread.target_kind, resonance=thread.resonance,
        tier=effect_tier, min_thread_level <= thread.level)
     For each matched row, scale its authored amount by the thread's
     display level (`scaled = round(authored × thread_level_multiplier(thread.level))`
     — `thread_level_multiplier`, #1718, is the single shared level-bucketing
     helper: `Decimal(level // 10)` unchanged for level ≥ 10, `Decimal(1)` at
     level 0, and a linear ramp from 0.1 (level 1) to 1.0 (level 10) for
     levels 1-9).
     The level-scaling rule applies to all numeric
     effect_kinds (FLAT_BONUS, INTENSITY_BUMP, VITAL_BONUS).
     **In this pull-commit path** (`resolve_pull_effects`, tiers 0-3, feeding
     `CombatPull`/`CombatPullResolvedEffect`), CAPABILITY_GRANT and NARRATIVE_ONLY do
     not scale — granting a capability here is still binary, and `min_thread_level` is
     the gating mechanism instead of scaling; a narrative snippet is text either way.
     **A separate, newer mechanism curves CAPABILITY_GRANT for the capability-value
     oracles** (`get_effective_capability_value`/`get_all_capability_values`, not this
     pull-resolution path): `ThreadPullEffect.capability_grant_value` (#2708) is read by
     `CharacterThreadHandler._passive_capability_grants_cache`, which applies the same
     geometric power curve as `TechniqueCapabilityGrant.calculate_value()` (sensitivity =
     `thread_level_multiplier(thread.level)`) — see `docs/systems/conditions.md`'s
     "Capability magnitude curve" section and ADR-0169. The two mechanisms read the same
     authored `ThreadPullEffect` row differently: this pull-commit path answers "is the
     capability granted for this committed pull," the other answers "what is this
     capability's standing value right now" — do not assume a fix to one applies to the
     other.
     A thread at level 0 (just-woven, never imbued) applies effects at
     ×1 baseline so freshly-woven threads still feel like something.
     Add (effect_row, scaled_amount, source_thread) tuples to the active
     effect list.

4. Also collect tier-0 effects from any non-pulled threads whose anchors are
   involved in the action (passive layer fires regardless of pulls). Same
   `min_thread_level` filter and level-scaling apply.

5. Persist the committed pull (combat-context only, per §3.8):
   - Create one `CombatPull` row keyed `(participant, round_number)` with
     `resonance`, `tier`, M2M to the pulled threads, and audit
     `resonance_spent` / `anima_spent`.
   - For each `(effect_row, scaled_amount, source_thread, source_tier)`
     tuple from steps 3–4, create a `CombatPullResolvedEffect` child row
     freezing the snapshot (kind, authored_value, level_multiplier,
     scaled_value, vital_target, source_thread_level, narrative_snippet).
   - In non-combat (pure RP) contexts there is no `CombatPull` row;
     the resolved effects are returned to the caller and applied
     ephemerally for that single action.

6. Resolve and apply effects per stacking rules (5.5). For combat-context
   pulls, "apply" extends across every action declared by the participant
   for the round, until expiry per §3.8.

7. Emit ThreadsPulled event with full audit payload (including per-effect
   scaled amounts and source thread IDs for transparency in scene logs).

8. Return ResonancePullResult dataclass to the action resolver, which applies
   the effects to the action's check / intensity / capabilities at pre-roll time.
```

### 5.5 Stacking rules by effect_kind

When multiple effects apply to the same action (after per-effect level-scaling
from §5.4):

- **FLAT_BONUS** — sum the **scaled** amounts. Three level-3 threads each
  authoring +2 = three contributions of +6 = +18 total. No cap (designer
  authoring restraint is the throttle).
- **INTENSITY_BUMP** — sum the scaled amounts, capped at the system's highest
  IntensityTier. The pull preview displays the effective (capped) outcome so
  players never spend anima for intensity past the cap; they can downsize their
  pull or shift to other resonances.
- **VITAL_BONUS** — sum the scaled amounts **per `vital_target`** across
  two contribution sources: (a) tier-0 passive rows on every thread of
  the character whose anchor is passively in scope, and (b) tier 1+ rows
  from any active `CombatPull` for the character (per §3.8 duration
  semantics). Both sources sum into the same per-`vital_target` total —
  passive and pulled VITAL_BONUS stack additively. Effects with different
  `vital_target`s do not stack with each other (a `MAX_HEALTH` row and a
  `DAMAGE_TAKEN_REDUCTION` row are independent contributions to two
  different consumers). For `MAX_HEALTH`, the sum is added to the
  character's `vitals.max_health` recomputation; clamp-not-injure semantics
  on pull expiry per §3.8. For `DAMAGE_TAKEN_REDUCTION`, the sum is
  supplied to combat's `DamagePreApply.modify_amount` subscriber, which
  re-reads the active-pull + passive sum on every event so a mid-round
  pull commit is reflected on subsequent damage. No cap in Spec A;
  Spec B owns any per-stat ceilings if playtest demands them.
- **CAPABILITY_GRANT** — union. All granted capabilities are available for this
  action. Capabilities are categorical, not numerical; granting the same capability
  twice is a no-op. **`min_thread_level` is the gating mechanism for capability
  power tiering** — author "minor capability X at min_thread_level=10, full
  capability X at min_thread_level=30" if you want graduated unlocks.
- **NARRATIVE_ONLY** — collect all `narrative_snippet` strings; the action's
  narrative output presents them all (deduplicated, in pull order).

The user's principle: stacking should feel good. Sum-and-union is the rule;
take-highest creates "wasted anima" traps and is rejected. Level investment
must matter — that's why all numeric effects scale linearly with thread level.

### 5.6 Pre-commitment preview API

```
POST /api/magic/thread-pull-preview/
Body: {
  resonance_id: int,
  tier: int (1..3),
  thread_ids: [int],
  action_context: {                    # action this pull would attach to
    action_kind: str,
    anchors_in_play: [...],            # for relationship-pull validation
    combat_encounter_id?: int          # present iff this pull would attach
                                       #   to a combat round; absent for RP /
                                       #   non-round actions (drives
                                       #   inactive flagging on VITAL_BONUS
                                       #   rows — see §3.8)
  }
}
Response: {
  resonance_cost: int,
  anima_cost: int,
  affordable: bool,                    # pool/anima sufficient
  resolved_effects: [
    {
      kind,                            # FLAT_BONUS | INTENSITY_BUMP |
                                       #   VITAL_BONUS | CAPABILITY_GRANT |
                                       #   NARRATIVE_ONLY
      authored_value,                  # raw value on the authored row
      level_multiplier,                # source thread's display level (×1, ×2…)
      scaled_value,                    # authored × level_multiplier
                                       #   (0 when inactive — see below)
      vital_target,                    # populated for VITAL_BONUS only
      source_thread_id,
      source_thread_level,             # internal level (10/20/30…)
      source_tier,
      narrative_snippet?,
      inactive: bool,                  # true when the effect would resolve
                                       #   but has no consumer in this
                                       #   action_context — currently only
                                       #   VITAL_BONUS rows in non-combat
                                       #   context (no DamagePreApply hook,
                                       #   no max_health relevance per §3.8)
      inactive_reason?: str            # human-readable reason, e.g.
                                       #   "requires combat context"
    }
  ],
  capped_intensity: bool,              # warns if INTENSITY_BUMP hit cap
}
```

Pure read-only. No state mutation. The player's UI calls this whenever a tier or
thread selection changes; the player commits via the action endpoint that triggers
the actual debit. Same endpoint serves both combat and RP — the
`combat_encounter_id` presence is the only context-discriminator;
the resolver does the rest.

### 5.7 Failure handling

- **Pool exhausted between preview and commit.** The atomic commit re-checks balance
  in the same transaction; if insufficient, returns an error and no debit occurs.
  Player retries with a lower tier or different threads.
- **CharacterAnima exhausted.** Same — re-check at commit. Player picks fewer threads.
- **Anchor uninvolvement detected at commit** (for non-relationship pulls). Returns
  an error; no debit. Edge case: anchor fell out of play between preview and commit.
- **Relationship pull on a relationship that no longer exists** (deleted between
  preview and commit). Returns an error; no debit. PROTECT on the FK makes this
  rare in practice.

### 5.8 Integration with action resolution

The action resolver (existing/future check/action machinery) receives the
`ResonancePullResult` and applies effects pre-roll:

- `FLAT_BONUS` (scaled) is added to the check's modifier total.
- `INTENSITY_BUMP` (scaled) is added to the action's effective intensity tier.
- `CAPABILITY_GRANT` capabilities are added to the action's capability set for the
  duration of the resolution.
- `narrative_snippet`s are appended to the action's narrative output buffer for
  rendering.

`VITAL_BONUS` effects do NOT route through the action resolver — they target
character-level vital pools, not per-action checks. Routing per `vital_target`,
with both contribution sources from §5.5 folded together:

- **`MAX_HEALTH`** — `vitals.recompute_max_health(character)` is the canonical
  recomputation entry point (already invoked when stats change). Spec A adds
  two thread-derived addend sources: (a) `sum(scaled_amount for tier-0
  VITAL_BONUS rows with vital_target=MAX_HEALTH on every active-passive thread)`,
  and (b) `sum(scaled_value for CombatPullResolvedEffect rows with
  vital_target=MAX_HEALTH belonging to any active CombatPull for this
  character)`. "Active passive" means tier-0 ThreadPullEffect rows on threads
  whose anchor is currently in scope — for relationship anchors that means
  the relationship exists; for trait anchors that means the trait exists;
  etc. `recompute_max_health` is invoked when a thread is woven, imbued,
  retired, its anchor's involvement-state changes, *and* when a `CombatPull`
  is created or expired (the thread-mutation services and the round-advance
  service emit the recompute call; no Django signals). Pull expiry uses the
  clamp-not-injure rule from §3.8.
- **`DAMAGE_TAKEN_REDUCTION`** — a subscriber registers against combat's
  existing `DamagePreApply` event and uses the `modify_amount` hook (already
  used by combat's reactive system; see `src/world/combat/tests/
  test_reactive_integration.py::DamageModifyPayloadTest`). On the
  damage-pre-apply event, the subscriber computes (passive tier-0 sum +
  active-pull sum) for the target character and reduces incoming damage
  by the total (clamped at 0). The active-pull contribution comes from
  `CombatPullResolvedEffect` rows belonging to any `CombatPull` of the
  participant in the encounter's current round. No new event types; no
  combat-system changes; the integration is purely subscribing to an
  existing reactive hook.

Spec A authors **zero** VITAL_BONUS rows itself — these routes exist as
installed plumbing for Spec B (Relational Resilience). The implementation
plan should include smoke-test rows authored only in tests to prove the
wiring at both tier 0 (passive) and tier 1+ (pulled) so the duration
semantics are exercised.

The action resolver's API contract for receiving pull results is a downstream
consumer concern — Spec A delivers the dataclass; the resolver knows how to apply
it. Coordination point with the broader action-system work.

---

## 6. ThreadWeaving Unlocks and Path Gating

### 6.1 Acquisition pipeline

A character acquires a `ThreadWeavingUnlock` by:

1. **Finding a teacher.** A `ThreadWeavingTeachingOffer` exists for that unlock,
   posted by a teacher (NPC or PC) whose character is in the same scene. Discovery
   uses the extended teaching-offer surface (codex + threadweaving) per Q17 lean.
2. **Accepting the offer.** Spends gold (per offer) + AP (per offer) + XP at the
   computed cost (per Path-multiplier rule below).
3. **A `CharacterThreadWeavingUnlock` row is created** linking the character to
   the unlock, with `xp_spent` recording the actual cost paid (in-Path or
   out-of-Path) and `teacher` recording the offer's teacher.

**Out-of-Path purchasing is allowed but gated** (Q23=b):
- The character must still find a teacher willing to teach them.
- The XP cost is multiplied by `unlock.out_of_path_multiplier` (default 2.0).
- The unlock is *usually* less relevant in play because the character's Path-aligned
  actions don't intersect the out-of-Path anchor often (a Path-of-Steel character
  who buys Seduction-weaving rarely makes Seduction checks, so the thread's passive
  rarely fires and its pull is rarely declarable). This is emergent specialization,
  not an extra mechanic.

### 6.2 Cost formula

```python
def computed_xp_cost(unlock: ThreadWeavingUnlock, learner: CharacterSheet) -> int:
    unlock_paths = set(unlock.paths.all())
    # Path-neutral unlocks (no paths assigned) cost everyone the base — these are
    # authored as "available to anyone" and should not be penalized.
    if not unlock_paths:
        return unlock.xp_cost
    # Character paths come from progression.CharacterPathHistory (FK to ObjectDB
    # with FK to classes.Path). Latest selection per stage is the "current" path;
    # for in-Path checks we accept any historically selected path as in-Path,
    # because progression is forward-only and a character's full path arc is
    # part of their identity.
    # CharacterSheet.character is the OneToOne FK to ObjectDB; path_history
    # reverse-relates from progression.CharacterPathHistory.
    learner_paths = {
        h.path
        for h in learner.character.path_history.select_related("path")
    }
    if learner_paths & unlock_paths:
        return unlock.xp_cost
    return int(unlock.xp_cost * unlock.out_of_path_multiplier)
```

Once unlocked, threads behave identically regardless of in-Path or out-of-Path
acquisition. The Path coupling lives entirely at the purchase layer; runtime
treatment is uniform. (Avoiding the parallel "in-Path effects" / "out-of-Path
effects" authoring burden.)

### 6.3 Granularity rules summary

(Recap of Section 2 for cross-reference.)

| target_kind | unlock granularity | example |
|---|---|---|
| TRAIT | per specific Trait | "ThreadWeaving for Seduction" |
| TECHNIQUE | per Gift (covers all techniques under it) | "ThreadWeaving for the Gift of the Blade" |
| FACET | per Facet | "ThreadWeaving for the Spider facet" |
| ITEM | per item typeclass path (with inheritance) | "ThreadWeaving for Swords" |
| SANCTUM | per SanctumDetails | "ThreadWeaving for this Sanctum" (cap = sanctum level × 10) |
| RELATIONSHIP_TRACK | per RelationshipTrack type | "ThreadWeaving for Romantic Bonds" |
| RELATIONSHIP_CAPSTONE | (no separate unlock — inherits from track) | n/a |

### 6.4 Path-affinity catalog (initial authoring suggestions)

This is a starter catalog for the five Prospect Paths. Authors can extend.

**Steel (Manifestation style)** — physical/combat:
- TRAIT: Strength, Stamina, Endurance
- TECHNIQUE: Gift of the Blade, Gift of the Bow, Gift of Endurance
- ITEM: Swords, Polearms, Heavy Armor

**Whispers (Subtle style)** — intrigue/social manipulation:
- TRAIT: Seduction, Subterfuge, Intuition
- TECHNIQUE: Gift of Veiled Words, Gift of Shadow
- ITEM: Daggers, Concealable Items
- RELATIONSHIP_TRACK: Romantic Bonds, Antagonistic Bonds

**Voice (Performance style)** — oratory/influence:
- TRAIT: Charisma, Performance, Composure
- TECHNIQUE: Gift of Voice, Gift of Presence
- RELATIONSHIP_TRACK: Mentorship Bonds, Followership Bonds

**Chosen (Prayer style)** — religious/divine:
- TRAIT: Faith, Theology, Composure
- TECHNIQUE: Gift of Prayer, Gift of Sacrament
- ITEM: Holy Symbols, Vestments

**Tome (Incantation style)** — scholarly/arcane:
- TRAIT: Intellect, Lore, Memory
- TECHNIQUE: Gift of Symbol, Gift of Cipher
- ITEM: Tomes, Foci

These are starter authoring; staff add/remove unlocks freely. The 5×N catalog is
**authored content seeded via FactoryBoy** (for tests) and an **out-of-band seeding
script** (for dev/prod), per §7.1's no-data-migrations rule. The catalog above is
the design intent for that authoring pass; no migration carries the data.

### 6.5 Capstone-weaving inheritance

A character with `CharacterThreadWeavingUnlock(unlock__unlock_track=Romantic)` can
weave threads on:
- `RelationshipTrackProgress` rows whose track is Romantic
- `RelationshipCapstone` rows whose parent track is Romantic

No separate capstone unlock is required. Capstones are subordinate to their parent
track's unlock. This keeps the catalog tractable (5 track types × N relationship
unlocks, not 5 + 5 doubled).

---

## 7. Migration and Cleanup

### 7.1 No data migrations

There is no live magic data — no players, no authored magic content, no production
state to preserve. Following the project's "no data migrations, dev DB is disposable"
guidance:

- All migrations in this spec are **schema-only**.
- **Lookup seed data lives in FactoryBoy factories**, not in data migrations.
- Out-of-band seeding for dev/prod environments (one-shot scripts run when the schema
  is ready) is a future concern — not part of Spec A.

### 7.2 Schema migration order

Migrations are written and applied in this order. Each is a single self-contained
schema migration with no data steps.

#### Step 1 — Add new models

In `world/magic`:
- `Thread` (new model — replaces old Thread completely; includes
  `name`/`description`/`developed_points`/`level`)
- `ThreadPullCost` (lookup, SharedMemoryModel)
- `ThreadXPLockedLevel` (lookup, SharedMemoryModel)
- `ThreadLevelUnlock` (per-thread record of XP-lock crossings)
- `ThreadPullEffect` (lookup, SharedMemoryModel; includes `min_thread_level`,
  `VITAL_BONUS` effect_kind allowed at any tier with `vital_target` and
  `vital_bonus_amount` columns; tier-0 rows are passive, tier 1+ rows are
  pulled and persist per §3.8)
- `ThreadWeavingUnlock` (lookup, SharedMemoryModel)
- `CharacterThreadWeavingUnlock` (purchase record)
- `ThreadWeavingTeachingOffer`
- `Ritual` (registry, SharedMemoryModel)
- `RitualComponentRequirement` (join, SharedMemoryModel)
- `ImbuingProseTemplate` (lookup, SharedMemoryModel)

In `world/combat`:
- `CombatPull` (per §2.1; persists a committed pull for the duration of a
  combat round; `unique_together=(participant, round_number)`)
- `CombatPullResolvedEffect` (per §2.1; child rows freezing the resolved
  effect snapshot, replacing what would otherwise be a JSONField — keeps
  the project's no-JSONField rule)

In `world/relationships`:
- Add fields to `CharacterRelationship`: `is_soul_tether`, `soul_tether_role`,
  `magical_flavor`.

In `world/journals`:
- Add `related_threads` M2M to `JournalEntry`.

#### Step 2 — Delete obsolete models (runs BEFORE Step 1's new `Thread` creation)

Because the new `Thread` reuses the table name, the deletion migration is sequenced
**first** to drop the old table, then Step 1's create-`Thread` migration creates the
new table cleanly. No `RunPython` data step is needed because no data exists.

Single migration in `world/magic`:
- `Thread` (the old 5-axis model)
- `ThreadType`
- `ThreadJournal`
- `ThreadResonance`
- `CharacterResonanceTotal`

The actual migration order applied is therefore: Step 2 (delete-old) → Step 1
(create-new + add fields elsewhere) → Step 3 (CharacterResonance trim) → Step 4
(rename strings).

#### Step 3 — Reshape `CharacterResonance` (identity + currency merge)

The existing `CharacterResonance` model is reshaped per §2.2 in a single
schema migration:
- **Add fields**: `balance` (PositiveIntegerField default=0), `lifetime_earned`
  (PositiveIntegerField default=0), `claimed_at` (DateTimeField auto_now_add).
- **Drop fields**: `scope`, `strength`, `is_active`, `created_at` (no consumers
  for the first three; `claimed_at` replaces `created_at`).
- **Re-FK**: `character` (was FK ObjectDB) → `character_sheet` (FK CharacterSheet,
  on_delete=CASCADE). Aligns with project rule against direct ObjectDB FKs.
- **Update `unique_together`**: `(character_sheet, resonance)`.
- **Update related_name**: `resonances` (read from CharacterSheet).

Knock-on edits in the same migration / commit:
- `_apply_magical_scars` in `world/mechanics/effect_handlers.py` switches from
  `CharacterResonance.objects.filter(character=character, is_active=True)
  .order_by("-pk").first()` → `character.resonances.most_recently_earned()`.
- `CharacterResonanceSerializer` and `CharacterResonanceViewSet` in
  `world/magic/serializers.py` / `views.py` drop the dropped fields from
  `Meta.fields` and add `balance`, `lifetime_earned`, `claimed_at`.
- `CharacterResonanceFactory` in `world/magic/factories.py` updates field
  defaults; the `is_active=True` kwarg used in
  `integration_tests/pipeline/test_alteration_pipeline.py` is removed
  (existence of the row is the activation signal post-merge).
- `CharacterResonanceAdmin` in `world/magic/admin.py` updates
  `list_display` / `fields`.

No `RunPython` data step — the dev DB is disposable per CLAUDE.md, and there
is no production data to preserve.

#### Step 4 — Mage Scars rename

Pure string/verbose_name change, no schema delta in most places. Touchpoints:
- `MagicalAlterationTemplate` model `verbose_name` and class docstring
- `PendingAlteration` model `verbose_name` and class docstring
- `world/magic/CLAUDE.md` references
- `docs/roadmap/magic.md` references (Scope 5 entry)
- `docs/systems/INDEX.md` magic system entry
- `docs/systems/magic.md` "Scars" section heading and prose
- Frontend strings (any UI labels rendering "Magical Scars")
- API serializer field labels (if any are user-facing)

This is a single PR's worth of find-and-replace plus verbose_name edits, applied
alongside (or right after) the Spec A migrations.

### 7.3 Factories for lookup data

The old `ThreadFactory`, `ThreadJournalFactory`, and `ThreadResonanceFactory` (which
build instances of the deleted models) are **removed first**. The new factories
below replace them — same module path (`world/magic/factories.py`), names reused
where appropriate (the new `ThreadFactory` replaces the old one with the new
discriminator-aware shape).

- `ThreadPullCostFactory` — three preset rows: `tier=1` (resonance_cost=1),
  `tier=2` (resonance_cost=3), `tier=3` (resonance_cost=6), each with a matching
  `anima_per_thread` value. **Staff-tunable defaults — exact numbers are
  expected to churn during playtest.** The factory is the data home; the
  cost-formula shape lives in `pull_cost_totals` (per thread, #5066). See §2.1 ThreadPullCost for the full tuning-surface callout.
- `ThreadXPLockedLevelFactory` — preset rows at internal levels 20, 30, 40,
  50… with placeholder xp_costs (parallels skill XP-lock authoring)
- `ThreadLevelUnlockFactory` — per-thread record of an XP-lock crossing;
  flexible by (thread, unlocked_level)
- `ThreadPullEffectFactory` — flexible factory for authoring sample effects per
  test, with traits `as_flat_bonus`, `as_intensity_bump`, `as_capability_grant`,
  `as_narrative_only`, and `as_vital_bonus(vital_target=...)` to exercise the
  VITAL_BONUS payload schema for Spec B's eventual authoring
- `ThreadWeavingUnlockFactory` — flexible factory for authoring sample unlocks per
  test, with traits for in-Path / out-of-Path examples and discriminator-aware
  traits (`as_trait_unlock`, `as_gift_unlock`, `as_item_unlock`, `as_room_unlock`,
  `as_track_unlock`)
- `CharacterThreadWeavingUnlockFactory` — records a character's purchase
- `ThreadWeavingTeachingOfferFactory` — wraps the existing teaching pattern
- `RitualFactory` — preset for "Rite of Imbuing" + flexible for hedge/binding
  rituals authored later
- `RitualComponentRequirementFactory` — empty by default, flexible for component-rich
  rituals
- `ImbuingProseTemplateFactory` — flexible by (resonance, target_kind), plus a
  catch-all fallback row trait
- `CharacterResonanceFactory` — existing factory, updated for the merged shape:
  flexible `balance` / `lifetime_earned`, drops the removed `scope` / `strength`
  / `is_active` kwargs. Add traits `with_balance(amount)` and `claimed_only`
  (balance=0, lifetime_earned=0) for chargen-style identity claims.
- `ThreadFactory` (new) — discriminator-aware traits (`as_trait_thread`,
  `as_item_thread`, `as_room_thread`, `as_technique_thread`, `as_track_thread`,
  `as_capstone_thread`) to set the right FK and `target_kind` together

**Implementation note:** The Mage Scars rename in Step 4 has zero overlap with
Steps 1–3 and the rest of Spec A's data-layer work. The implementation plan
should split it into its own commit/PR for cleaner review — bundling it here
is purely for spec organization.

### 7.4 Service-layer migrations

Service functions to add in `world/magic/services.py`:
- `grant_resonance(character, resonance, amount, source, source_ref=None)`
- `spend_resonance_for_imbuing(character, thread, resonance, amount)` — bucket-fill +
  greedy advancement; the Imbuing-ritual dispatch target (called by
  `PerformRitualAction("Rite of Imbuing", thread_id, amount)`)
- `cross_thread_xp_lock(character, thread, boundary_level)` — pays XP for
  the next XP-locked boundary; called by the My Threads "Unlock Lv N" CTA
- `spend_resonance_for_pull(character, resonance, tier, threads, action_context)`
  — atomic pull commit: validates and debits per §5.4 steps 1–4, then
  branches on `action_context.combat_encounter`:
  - **Combat context** (`action_context.combat_encounter` is not None):
    creates the `CombatPull` row keyed
    `(participant=action_context.participant, round_number=encounter.round_number)`
    plus its `CombatPullResolvedEffect` children (per §5.4 step 5),
    invalidates the participant's `CharacterCombatPullHandler` cache,
    and triggers `recompute_max_health_with_threads(character)` so any
    `MAX_HEALTH` contribution flows through immediately.
  - **Ephemeral context** (no `combat_encounter`): no row written; the
    returned `ResonancePullResult` carries the resolved effects for
    the action layer to apply once. VITAL_BONUS rows are flagged
    `inactive=True` with `scaled_value=0` in the result (see §3.8 —
    no combat DR consumer, no max-health relevance for a single
    social pose); the cost is still paid in full since the player
    explicitly chose to commit after seeing the preview's inactive
    flag. `ThreadsPulled` event fires the same way as combat for
    audit.

  Same `unique_together=(participant, round_number)` enforcement at the
  database layer guarantees one combat pull per round per participant.
- `weave_thread(character, target_kind, target, resonance, *, name="", description="")`
  — eligibility check (CharacterThreadWeavingUnlock for the anchor's
  kind+target) + Thread row creation; no resonance cost (weaving is free,
  Imbuing carries the strategic spend); accepts optional name/description
- `update_thread_narrative(thread, *, name=None, description=None)` — pure
  narrative edit, no mechanical effect; used by the My Threads in-place edit
- `accept_thread_weaving_unlock(learner, offer)` — mirrors codex teaching-acceptance;
  creates the `CharacterThreadWeavingUnlock` row
- `compute_thread_weaving_xp_cost(unlock, learner)` — Path-multiplier resolver
- `compute_anchor_cap(thread)` — returns the §2.4 anchor cap for a Thread,
  with per-`target_kind` normalization to the common scale (TRAIT direct,
  TECHNIQUE × 10, SANCTUM = sanctum.feature_instance.level × 10, etc.). ITEM
  is pending Spec D.
- `compute_level_cap(character)` — character level × 10 (#4585; was `compute_path_cap`, `path_stage × 10`), defaulting to 10 for
  characters with no path history yet
- `compute_effective_cap(thread)` — `min(compute_level_cap(owner),
  compute_anchor_cap(thread))`; used by both spend services and the My Threads
  page
- `recompute_max_health_with_threads(character)` — wrapper that calls
  `vitals.recompute_max_health` with thread-derived MAX_HEALTH VITAL_BONUS
  contributions folded in. Sums two sources: (a)
  `character.threads.passive_vital_bonuses(MAX_HEALTH)` for tier-0 passive,
  and (b) `character.active_pull_vital_bonuses(MAX_HEALTH)` for any
  currently-active `CombatPull` (handler method on the new
  `CharacterCombatPullHandler`, see below). Invoked from the thread
  mutation services (weave/imbue/retire), from any anchor-state change
  that would alter which threads are passively contributing, and from
  `commit_combat_pull` / `expire_pulls_for_round` so pull-driven changes
  flow through the same recompute. Pull expiry uses the §3.8
  clamp-not-injure rule: `current_health = min(current_health,
  new_max_health)` — current never gets pushed below its existing value
  by a max reduction.
- `apply_damage_reduction_from_threads(character, incoming_damage)` — the
  subscriber body for combat's `DamagePreApply.modify_amount` hook;
  reads (`character.threads.passive_vital_bonuses(DAMAGE_TAKEN_REDUCTION)`
  + `character.active_pull_vital_bonuses(DAMAGE_TAKEN_REDUCTION)`) and
  reduces incoming damage by the sum (clamped at 0). Cache hit on every
  call after the first per scene.
- `expire_pulls_for_round(encounter)` — called from
  `world/combat/services/` (`start_next_round`) immediately after
  `enc.round_number += 1`. Deletes every `CombatPull` row in the encounter
  with `round_number < enc.round_number` (cascading-deletes the
  resolved-effect children). Then for each affected participant, calls
  `recompute_max_health_with_threads(participant.character)` so any
  expiring `MAX_HEALTH` pulls trigger the clamp-not-injure recompute.
  Invalidates `CharacterCombatPullHandler` caches for affected
  participants. Side-effect-free for participants without active pulls.

Handler classes in `world/magic/handlers.py`:
- `CharacterThreadHandler` — exposed via `character.threads`. See §3.7
  for full method list. Mutation methods on `Thread` go through the
  service functions, which call `.invalidate()` after writes.
- `CharacterResonanceHandler` — exposed via `character.resonances`.
  See §3.7 for method list. Same invalidation pattern as the thread handler.
  Replaces the prior draft's `CharacterResonancePoolHandler` /
  `character.resonance_pools` since `CharacterResonance` is now the single
  identity+currency model (§2.2).

Handler class in `world/combat/handlers.py`:
- `CharacterCombatPullHandler` — exposed via `character.combat_pulls`.
  Methods:
  - `.active()` — returns the participant's currently-active `CombatPull`
    rows (one per encounter the character participates in;
    typically zero or one). Cached on first access.
  - `.active_for_encounter(encounter)` — narrowed lookup; the typical
    "this character's pull this round" caller.
  - `.active_pull_vital_bonuses(vital_target)` — sum of `scaled_value`
    across `CombatPullResolvedEffect` rows belonging to the active pulls,
    filtered by `vital_target`. Used by
    `recompute_max_health_with_threads` and
    `apply_damage_reduction_from_threads`.
  - `.invalidate()` — called by `commit_combat_pull` and
    `expire_pulls_for_round` after mutations.

All three handlers wire onto the existing `Character` typeclass alongside
the established handlers (`character.traits`, etc.) — no new typeclass
machinery, just added handler attributes.

Dataclasses in `world/magic/types.py`:
- `ResonancePullResult(resonance_spent: int, anima_spent: int,
   resolved_effects: list[ResolvedPullEffect])`
- `ResolvedPullEffect(...)` — per-effect record carrying `kind`,
  `authored_value`, `level_multiplier`, `scaled_value`, `vital_target`,
  `source_thread`, `source_thread_level`, `source_tier`, `narrative_snippet`,
  `inactive: bool` (true when the effect is suppressed in the current
  context — e.g., VITAL_BONUS in an ephemeral RP pull), and
  `inactive_reason: str | None` (human-readable explanation matching the
  preview API's `inactive_reason` field, so combat log lines can reuse the
  same wording the player saw in the preview)
- `ThreadImbueResult(resonance_spent: int, developed_points_added: int,
   levels_gained: int, new_level: int, new_developed_points: int,
   blocked_by: str, bonus_developed_points: int, bonus_percent: int, bonus_line: str)` —
   return shape for `spend_resonance_for_imbuing`; the last three are the bonus check's share
   (#4456), and `developed_points_added` is the total, the amount plus that share
- `ThreadXPLockProspect(thread, boundary_level: int, xp_cost: int,
   dev_points_to_boundary: int)` — return shape for `near_xp_lock_threads`
- `ActionContext(...)` — at minimum carries:
  - `anchors_in_play` (for non-relationship involvement check)
  - `asserted_relationship_anchors` (player declarations)
  - `combat_encounter: CombatEncounter | None` — present when the action is
    being taken inside a combat round; absent for ephemeral RP pulls. This
    is the discriminator the spend service branches on (§7.4) and that
    drives the `combat_encounter_id` field on the preview API (§5.6).
  - `participant: CombatParticipant | None` — the acting character's
    participant row when `combat_encounter` is set; needed so
    `CombatPull.participant` can be written without a second lookup
  Exact shape coordinates with the action-system work, but these four
  fields are load-bearing for Spec A and must be present.

Service functions to remove (tied to deleted models):
- Anything that mutates the old Thread's 5-axis fields
- ThreadJournal / ThreadResonance creation helpers

### 7.5 Test migration

- Existing tests touching the old Thread/ThreadType/ThreadJournal/ThreadResonance
  models are deleted (alongside their factories).
- New tests cover:
  - thread weaving eligibility (per anchor kind, including typeclass-inheritance
    walk for ITEM); name/description optional; default-name rendering when blank
  - bucket-fill imbue spend (success at sub-boundary level, no XP needed;
    success crossing a boundary that has a `ThreadLevelUnlock`; rejection
    at an unlocked boundary; greedy multi-level advancement when bucket
    overflows; insufficient resonance; anchor cap exceeded; path cap exceeded;
    `blocked_by` field correctly set per case)
  - XP-lock crossing (`cross_thread_xp_lock`): success, insufficient XP,
    boundary already crossed (idempotency), boundary above effective_cap
  - cap normalization (`compute_anchor_cap`):
    TRAIT cap = trait_value (no multiplier), TECHNIQUE cap = level × 10,
    SANCTUM cap = sanctum.feature_instance.level × 10, RELATIONSHIP_TRACK cap =
    tier_index × 10, RELATIONSHIP_CAPSTONE cap = path_stage × 10, ITEM pending Spec D
  - `compute_level_cap` (was `compute_path_cap`, #4585): no class level → 10, level N → N × 10
  - `compute_effective_cap`: chooses the tighter of path/anchor; surfaces
    which gate is active
  - pull cost + stacking (FLAT_BONUS sum-of-scaled, INTENSITY_BUMP cap,
    CAPABILITY_GRANT union, NARRATIVE_ONLY collection, mixed-kind snippet
    collection)
  - **level-scaling** — three threads at levels 10/20/30 each with the same
    authored +2 FLAT_BONUS produce contributions of +2/+4/+6 (sum = +12);
    `min_thread_level` correctly filters effects below the gate (a level-2
    thread doesn't trigger a `min_thread_level=30` row)
  - **VITAL_BONUS routing — passive (tier 0)** — a tier-0 VITAL_BONUS
    row with `vital_target=MAX_HEALTH` increases `vitals.max_health` after
    weaving; a tier-0 VITAL_BONUS row with
    `vital_target=DAMAGE_TAKEN_REDUCTION` reduces damage in a
    `DamagePreApply` flow (smoke test using a sample authored row, not
    real Spec B authoring)
  - **VITAL_BONUS routing — pulled (tier 1+)** — a tier-1 VITAL_BONUS
    row with `vital_target=MAX_HEALTH` is committed via `CombatPull`
    during DECLARING and increases `vitals.max_health` for the
    participant immediately; a tier-1 `DAMAGE_TAKEN_REDUCTION` row
    reduces damage in `DamagePreApply` events that fire during the
    same round
  - **Pull persistence across actions in a round** — the participant
    declares two actions for the round; both apply the committed pull's
    `FLAT_BONUS` / `INTENSITY_BUMP` / `CAPABILITY_GRANT` contributions
    without re-debiting resonance/anima
  - **Pull expiry on round advance** — `start_next_round(encounter)`
    increments `round_number`, which triggers `expire_pulls_for_round`;
    the previous round's `CombatPull` row is deleted (and its
    `CombatPullResolvedEffect` children cascade); subsequent damage
    events no longer apply the pull's DR; subsequent
    `recompute_max_health` no longer includes the pull's MAX_HEALTH
    contribution
  - **Clamp-not-injure on MAX_HEALTH pull expiry** — participant has
    base max=100 and pulls a tier-1 +20 MAX_HEALTH so max=120; takes 25
    damage so current=95; round advances and pull expires; current
    stays at 95 (clamped via `min(current, new_max=100)` = 95), not
    forced down to 95-25=70 or any retroactive injury. Repeat with
    the pull persisting at 0 damage taken: current=120, expiry, new
    max=100, current clamped to 100 — no death, no overflow.
  - **Edit-until-commit behavior** — exercises the API contract: a
    preview call (`/api/magic/thread-pull-preview/`) returns resolved
    effects without any server write (asserted via
    `assertNumQueries(<n>)` for read-only paths and the absence of a
    `CombatPull` row); only the commit path (action declarations
    submitted with the pull payload) writes the row; a second commit
    in the same round for the same participant is rejected by the
    `unique_together` constraint
  - **VITAL_BONUS at any tier** — `clean()` permits VITAL_BONUS rows
    at tiers 0, 1, 2, and 3; `vital_target` is required at all tiers;
    the prior "tier-0 only" constraint is gone (regression guard
    against re-introducing it)
  - **Ephemeral pull (RP / no rounds)** — `spend_resonance_for_pull`
    called with an `action_context` lacking a `combat_encounter`:
    debits resonance/anima, returns a populated `ResonancePullResult`,
    writes **zero** new `CombatPull` rows (assert via a count delta
    around the call: `count_after - count_before == 0`, not an
    absolute `count() == 0` — the test DB may carry CombatPull rows
    from setup or other test cases), and emits a `ThreadsPulled`
    event for audit. A second ephemeral pull in the same scene
    succeeds (no `unique_together` constraint applies — that's
    combat-only)
  - **VITAL_BONUS in ephemeral context** — pulling a tier-1
    `MAX_HEALTH` VITAL_BONUS row in an ephemeral context: the
    returned `ResolvedPullEffect` carries `inactive=True`,
    `inactive_reason="requires combat context"`, and `scaled_value=0`;
    the character's `vitals.max_health` is unchanged before and
    after; resonance/anima costs are still debited as paid. Same
    assertion for `DAMAGE_TAKEN_REDUCTION` rows.
  - **Preview API context discrimination** — calling the preview
    endpoint with `combat_encounter_id` set returns VITAL_BONUS rows
    with `inactive=False` and the real `scaled_value`; calling
    without it returns the same rows with `inactive=True` and
    `scaled_value=0` (proves the preview is the trustworthy
    pre-commit signal for the player)
  - **handler caching** — `character.threads.all()` issues one query then
    serves repeats from the cache; `weave_thread` / `spend_resonance_for_imbuing`
    invalidate the cache so the next read sees the mutation; same for
    `character.resonances.balance(resonance)` after `grant_resonance` /
    `spend_resonance_for_pull`. Includes a "no queries on the hot path"
    assertion using `assertNumQueries(0)` after warmup
  - **CharacterResonance merged shape** — `grant_resonance` creates the row
    on first call (lazy) and increments both `balance` and `lifetime_earned`
    on subsequent calls; `most_recently_earned()` picks the row with the
    highest `lifetime_earned`; `_apply_magical_scars` derives origin
    `(affinity, resonance)` from that row (no `is_active` filter)
  - pull anchor-involvement (system-checked for non-relationship, asserted for
    relationship; commit re-validation when anchor falls out of play)
  - ritual dispatch — both the SERVICE path (Imbuing) AND the FLOW path (a sample
    flow-driven ritual) so both execution kinds are exercised
  - `is_soul_tether` flag round-trip on CharacterRelationship
  - `CharacterThreadWeavingUnlock` purchase + idempotency (same offer twice
    rejected)
  - `ThreadWeavingUnlock` per-discriminator partial unique constraint —
    two TRAIT-kind unlocks for the same Trait raise IntegrityError; two
    TRAIT-kind unlocks for *different* Traits coexist; an ITEM-kind
    unlock and a TRAIT-kind unlock pointing at unrelated targets coexist
    (cross-discriminator independence)
  - `ThreadWeavingUnlock.display_name` derives correctly per
    `target_kind` from the populated discriminator FK (one assertion per
    target_kind variant)
  - in-Path / out-of-Path / Path-neutral cost paths in `computed_xp_cost`
  - `update_thread_narrative` round-trip (name/description edits persist;
    no level/cap changes)

---

## 8. Open Deferrals

### 8.1 Handoff to Spec B (Relational Resilience + Soul Tether + Ritual Capstones)

Inheriting from Spec A:

- `CharacterRelationship.is_soul_tether`, `soul_tether_role`, `magical_flavor`
  fields exist and are settable but have no mechanical effect yet.
- `Ritual` model and `PerformRitualAction` are usable for authoring Soul Tether
  and other ritual-flavored capstone moments.
- **`ThreadPullEffect.VITAL_BONUS` effect_kind with `vital_target` enum**
  (`MAX_HEALTH`, `DAMAGE_TAKEN_REDUCTION`) is installed and wired at
  **all tiers**: `MAX_HEALTH` rows feed `vitals.recompute_max_health`;
  `DAMAGE_TAKEN_REDUCTION` rows feed combat's
  `DamagePreApply.modify_amount` subscriber. Tier-0 rows are passive
  (always-on while the anchor is in scope), tier 1+ rows are pulled
  and persist for the round per §3.8 (pull-duration semantics with
  clamp-not-injure expiry). Spec B can therefore author resilience as
  *either*: (a) tier-0 always-on flavors of belonging (you are *more
  durable* because of this bond), or (b) tier 1+ committed pulls
  (you *channel* the bond at the start of a round to draw on its
  protective resonance). Both are first-class. The investment lever
  is still the thread's level: VITAL_BONUS scales linearly with
  `thread.level` per §5.4, so a level-3 relationship thread with an
  authored "+5 max_health" tier-0 row contributes +15 passively;
  the same row at tier 1 would contribute +15 for the round when
  pulled. Combine with `min_thread_level` for graduated unlocks
  (small bonus from the start, larger bonus only after the thread
  is imbued past a threshold). The earlier draft restricted
  VITAL_BONUS to tier-0 to avoid the snap-back-instakill problem;
  the §3.8 duration model + clamp-not-injure expiry resolve that
  without restricting authoring.

Spec B owns:

- Aggregate relational-resilience formula expressed as authored VITAL_BONUS
  rows on relationship-anchored ThreadPullEffects, with the tier choice
  carrying narrative meaning (passive presence vs. active channeling)
  and gated by `min_thread_level` for the meaningful values. Existing
  `CharacterRelationship.mechanical_bonus = cube_root(developed_value)`
  may still play a role for the always-on ungated baseline, but the
  *meaningful* survivability (the part the user flagged as needing to
  be xp/resonance-gated) lives on threads.
- Soul Tether grounding scaling formula (depth × caster tier; vulnerability of
  Abyssal-side and burden of Sineater-side).
- Soul Tether break consequences and societal-gating expression (some societies
  *require* Soul Tether for Abyssal magic — how that's enforced).
- The Ritual Capstone authoring pipeline (Capstones can optionally point to a
  Ritual; rituals like Ritual of Devotion / Ritual of Betrayal / Accepting a Soul
  Tether are authored as Ritual rows + companion FlowDefinitions).
- Any new `vital_target` enum values Spec B needs beyond `MAX_HEALTH` and
  `DAMAGE_TAKEN_REDUCTION` (e.g. `MAX_ANIMA`, type-specific resistances).
  These are additive enum values, not schema changes.

### 8.2 Handoff to Spec C (Resonance Gain Surfaces)

Inheriting from Spec A:

- `grant_resonance(character, resonance, amount, source, source_ref)` service
  function is the universal entry point for awarding resonance.
- `CharacterResonance` model carries `balance` (spendable) and
  `lifetime_earned` (cumulative tracking) on the same row that identifies
  the character's resonance affiliation. Earning currency lazily creates
  the row — see §2.2 for the identity-claims-via-earning semantics.

Spec C owns:

- Social-scene endorsement mechanics (peer upvote, gain rate per scene).
- Environment/outfit Resonance tagging (atmospheric gain surfaces).
- Spec C may be a smaller scope than originally framed, since "threads as designed
  now are really just expanding" and the gain surfaces are largely additive
  authoring against a stable Spec A foundation. Possible to fold into a single
  Spec B+C if size warrants.

### 8.3 Handoff to Spec D (Rituals + Ritual-Grade Items)

Inheriting from Spec A:

- `Ritual` registry model with `hedge_accessible` and `glimpse_eligible` flags
  (already structurally present, defaulting to False).
- `RitualComponentRequirement` join model FK'd to ItemTemplate.
- `PerformRitualAction` dispatcher (handles SERVICE and FLOW execution kinds).

Spec D owns:

- Ritual-grade item authoring — the ItemTemplate provenance system that makes
  "a Liar's Promise" authorable as an item with creation requirements.
- **ITEM anchor-cap formula** — Spec D's "magical significance" authoring (on
  ItemTemplate / ItemInstance) is the natural source for the ITEM cap. Until Spec D
  ships, ITEM-anchored Imbuing is rejected; Spec D extends `compute_anchor_cap` with
  the appropriate normalized formula (matching the common × 10 scale used by
  TECHNIQUE / RELATIONSHIP_TRACK so the math composes uniformly). ROOM is handled via
  SANCTUM; there is no separate bare-ROOM `target_kind`.
- ~~Hedge-magic rules for Quiescent characters~~ — RESOLVED by #3001 (ADR-0205):
  `hedge_accessible` is wired as the browse+perform eligibility predicate
  (`ritual_visible_to`), and the cost is the anima pool — a quiescent pays in
  blood (prick/gash/sacrifice) what the Gifted channel from their own pool.
  The success-chance mechanic is the deficit-bumped check in
  `resolve_pool_gate` (`world/magic/services/ritual_pool.py`).
- Glimpse-triggering integration (when does a glimpse_eligible ritual actually
  trigger awakening; coordination with the progression/awakening design).
- The catalog of witchy rituals (binding, summoning, divination, etc.).
- Scavenger-hunt Situations targeting ritual components (uses the existing
  Situation/Challenge architecture).

### 8.4 Open UX questions (non-blocking)

- **Q16 — Default grouping on the My Threads page.** Resonance grouping (lean) vs.
  anchor type. Both should be toggleable; the question is which renders by default.
  Decide at frontend implementation.
- **Q17 — Teaching-discovery surface scope.** Whether to extend the codex
  teaching-discovery surface to include ThreadWeaving offers within Spec A or defer
  to a broader teaching-discovery refactor. Lean: extend within Spec A's frontend
  work for the "Find a Teacher" button to land somewhere useful.
- **TECHNIQUE-anchor cap multiplier may need revisiting.** §2.4 caps
  TECHNIQUE-anchored thread level at `Technique.level × 10`. Techniques are
  1–5 today; if the Technique system gains finer-grained levels (1–100,
  matching skills), drop the multiplier. The formula stays; the multiplier
  is the only thing that floats with the underlying scale.
- **Ritual site-property bonus mechanism.** Both Ritual and PerformRitualAction
  declare `site_property` and an "apply site-property bonus if room property
  matches" step, but the bonus's actual mechanic (XP-cost reduction? extra
  developed_points? success-chance bump on hedge rituals?) is unspecified in
  Spec A. Defer to Spec D, which will design ritual outcomes generally and can
  give site-property a uniform meaning across all rituals. For Imbuing
  specifically, `site_property=None` so this is dormant in Spec A.

### 8.5 Possible future expansion (not blocking)

- **`ItemCategory` model.** If we ever need item-unlock categories that don't match
  typeclass boundaries (e.g., "magical heirlooms" cutting across sword/dagger/staff),
  add an ItemCategory model and extend `ThreadWeavingUnlock` with
  `unlock_item_category FK ItemCategory null=True`. Not anticipated for Spec A
  launch.
- **Per-Path runtime effects.** Currently in-Path vs out-of-Path matters only at
  unlock-purchase time; runtime treatment is uniform. If playtest reveals players
  feel out-of-Path threads should *also* mechanically underperform (in addition to
  emergent irrelevance), add a Path-aware modifier in pull resolution. Not planned
  for Spec A launch.
