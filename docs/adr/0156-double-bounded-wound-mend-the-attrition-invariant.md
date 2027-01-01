# Wound HP mends are double-bounded — once per healer per wound, and never to full

Ratified design (lore repo `design/covenant-vows-consolidated.md` §3.1) rewrote the old
no-healing-ever rule: heals exist, but the party must always be net-weaker for having fought.
#2644's audit found the load-bearing gap upstream of any mend mechanic — the permanent-wound
tier (`process_damage_consequences` → `_apply_wound_tier`, `world/vitals/services.py`) rolled and
recorded a graded outcome but `ensure_default_wound_pool` (`world/vitals/seeds.py`) authored every
outcome as an effect-free narrative label. A healer had nothing to tend: no condition ever landed
on the wounded character.

## Decision

**Wounds now apply real, mechanical `ConditionTemplate`s** (`ensure_wound_conditions` —
Lingering Ache / Crippling Wound / Bleeding Wound; vocabulary, not lore content, mirroring the
existing `Bleeding Out` precedent). `ensure_default_wound_pool`'s partial/failure outcomes wire
APPLY_CONDITION effects onto them. **Condition cleansing stays unrestricted** — technique
dispel/cleanse and severity-decay `TreatmentTemplate`s work on wound conditions with no cap;
"the wound remains; the suffering ends."

**HP mending is real but double-bounded**, composing two independent bounds:

1. **Once per healer, per wound, forever (scene-independent).** `TreatmentAttempt` gains a
   partial `UniqueConstraint` on `(helper, target_condition_instance)` guarded by a new
   `once_per_wound_guard` flag (denormalized from `TreatmentTemplate.once_per_wound_per_helper`
   at insert time — mirrors the existing `once_per_scene_guard` pattern exactly). An incompetent
   healer's one attempt cannot burn the wound's only chance for everyone else; each healer gets
   their own shot, but only one, ever — not once per scene.
2. **The never-to-full fraction.** `WoundDetails` (new model, `world/vitals/models.py`; OneToOne
   → `conditions.ConditionInstance`, CASCADE, FK direction specific→general per ADR-0010) stamps
   `damage_taken` (the debit that caused the wound) at the moment the wound tier applies the
   condition, and tracks `health_mended_total` — the running sum every `mend_wound()` call has
   ever restored on that wound, across every healer. `mend_wound(healer_sheet, target_sheet,
   wound_instance, amount) -> int` (`world/vitals/services.py`) caps the mend at
   `NEVER_TO_FULL_FRACTION x damage_taken - health_mended_total`, additionally clamped to
   `max_health`. `NEVER_TO_FULL_FRACTION` (`world/vitals/constants.py`, `Decimal("0.75")`) is a
   tunable plain constant — mirrors `PERMANENT_WOUND_THRESHOLD`'s precedent (a game-balance dial,
   not a per-deploy admin-config field). The remaining 25% of every wound's damage is permanent
   attrition, by design: the sum of every wound's remainder across a fight is the cost of having
   fought it.

`TreatmentTemplate` gains `mend_on_crit`/`mend_on_success`/`mend_on_partial` (PositiveSmallInt,
default 0 — every pre-existing severity-decay-only treatment is unaffected) and
`once_per_wound_per_helper` (bool, default False). `perform_treatment` routes any nonzero mend
amount through `mend_wound()` alongside its existing severity-decay path; the actual amount
mended (which may be less than `mend_on_*` — the fraction cap or `max_health` clamp may bite) is
recorded on a new `TreatmentAttempt.health_mended` field. Costs (action turn, resonance/anima)
ride the existing gates — heals are never free, never time-based, never passive; regeneration
stays forbidden to players (enemy anti-attrition, e.g. regenerating monsters, is legal and
explicitly out of this ADR's scope — it belongs with enemy-design content).

**Documented judgment calls** (both left open for a future content-authoring pass, not schema
changes):

- **Which wound each pool outcome applies:** the default wound pool's worst tier (failure)
  applies Crippling Wound, not Bleeding Wound. The pool-entry machinery supports a per-damage-type
  wound pool via `DamageType.wound_pool`, but authoring a *second* worst-tier consequence at the
  same tier would need weighted alternation, not a real per-hit pick — out of this pass's scope.
  Crippling was chosen as the single authored default because it applies universally (any damage
  type can cripple; not every damage type plausibly bleeds). Bleeding Wound is fully authored and
  available — a future slashing/piercing-specific wound pool can route to it with zero schema
  change.
- **Check type for wound treatments:** no Medicine/first-aid `CheckType` exists anywhere in the
  codebase's seeded content. `ensure_wound_treatment_content` reuses the vitals-owned `Endurance`
  CheckType (already seeded for the wound/knockout resist checks) rather than authoring a new
  stat+skill composition (a Medicine Skill/Trait plus its CheckType) — a bigger content lift than
  this mechanics-vocabulary pass calls for. `TreatmentTemplate.check_type` just gets repointed
  when a proper composition lands; no migration required.

## Rejected alternatives

- **Free/unbounded healing** — directly contradicts the ratified design's attrition invariant;
  would make every fight fully reversible with enough healers, eliminating the "net-weaker for
  having fought" cost the vow-power rework depends on.
- **Once-per-wound-total (not per-healer)** — the exact anti-pattern the ratified design calls
  out: a single incompetent or unlucky healer could burn the wound's *only* tending, locking out
  every other healer for the rest of the wound's life. Per-healer bounding fixes this without
  removing the fraction cap.
- **A config-field tunable for `NEVER_TO_FULL_FRACTION`** — considered for consistency with
  `VitalsConsequenceConfig`'s other tunables (`knockout_base_difficulty` etc.), but
  `PERMANENT_WOUND_THRESHOLD` (the sibling wound-tier threshold constant) is already a plain
  module constant, not a config field — matched that precedent rather than mixing conventions.
- **Reusing `ConditionInstance.severity` as the mend-cap basis** — severity already carries
  cleansing/dispel semantics (decays to 0 → resolved) and is a coarse tier label (1/2), not a
  damage-shaped quantity; a separate `WoundDetails.damage_taken` keeps the mend math anchored to
  the actual debit that caused the wound, independent of how severity gets tuned.

## Addendum (#3391, 2026-08-26)

Cast power now feeds a third input into the mend amount: `TreatmentTemplate
.mend_intensity_multiplier` (default 0) scales the outcome-tier mend by the caster's effective
intensity, added to `amount` strictly before `mend_wound()` is called. This does not reverse or
supersede this ADR — the two bounds above (once-per-healer-per-wound, and the never-to-full
fraction clamp inside `mend_wound()`) are unchanged and remain authoritative over whatever
`amount` is offered, however that amount was computed. Power scaling composes with the
double-bound; it cannot bypass either half of it.

## Addendum (#4600, 2026-10-23): the fraction comes from the technique

Healing now depends on the technique (Part F of #4573). Bound 2 keeps its shape but its
fraction is no longer one global number:

- **The fraction is authored per technique.** `TechniqueTreatment.mend_cap_fraction`
  (`DecimalField(3,2)`, default `0.75`, a `CheckConstraint` keeping it above 0 and below 1,
  and field validators holding it between `0.01` and `NEVER_TO_FULL_FRACTION`, so an admin form
  names the field and the limit) is how far that technique may
  heal a wound, as a share of the damage the wound did. The same field sits on
  `TechniqueDraftTreatment`, the builder's `TreatmentSpec`, and `VowAddedEffectTreatment` (a
  vow's treatment rides a cast as its own tending, so it carries its own fraction). It lives on
  the technique row, not on `TreatmentTemplate`: the template is a shared, named recipe that
  mundane first aid uses too, and a fraction there would need a new template for every fraction.
- **`NEVER_TO_FULL_FRACTION` is now the ceiling**, not the only value. `mend_wound(...,
  cap_fraction=None)` caps the mend at `int(min(F, CEIL) x damage_taken) - health_mended_total`,
  where `F` is `cap_fraction`, or `CEIL` when it is `None` (a 0 fraction mends nothing; it never
  reads as "no fraction"). No fraction reaches full, so the attrition invariant holds.
- **First aid means a mundane treatment, and it has its own lower fraction**,
  `FIRST_AID_MEND_FRACTION` (`0.50`, a tuning value set beside the ceiling in
  `world/vitals/constants.py`). A treatment is mundane when `is_magical_treatment`
  (`world/conditions/services.py`, the same test that decides whether a roll adds the Magical
  treatment skills, #4450) is False: no technique drives it, it costs no resonance or anima, and
  it needs no bond. The scene `treat` path passes the first-aid fraction for a mundane treatment
  only; a magical treatment offered through `treat` (a tending that costs anima, say) keeps the
  `NEVER_TO_FULL_FRACTION` ceiling. So a healing technique authored at or above 0.50 is never
  worse than a bandage.
- **The highest-fraction rule.** Each mend reads the running `health_mended_total`, so after any
  mend the total is at most that mend's own fraction of the damage. The total therefore never
  passes the highest fraction any mend on the wound used: a 0.40 mend then a 0.70 mend on a
  20-damage wound restore 8 then 6 (14); a later 0.40 mend restores nothing; the reverse order
  also stops at 14. Nothing new is stored.

Bound 1 (one tending per healer per wound) is unchanged. Where a template sets
`once_per_wound_per_helper`, one healer's tendings never stack on the same wound and the fraction
rule governs different healers. Where it does not, a healer may tend the same wound again, and the
fraction rule alone keeps the total at or below the highest fraction used.

Rejected: putting the fraction on `TreatmentTemplate` (a prose template per fraction, and first
aid would share it); storing the highest fraction used on `WoundDetails` (derivable from the
running total, so a stored copy could only drift).

## Addendum (#ISSUE_TBD, 2027-01-01): a wound's size is the health its harm took

`damage_taken` is "the debit that caused the wound". Since anima began to block lethal damage
(ADR-5664), one number did two jobs: the whole blow, blocked part included, both judged the injury
and was stored as the wound's size. A character at 10 health who took a 30-point blow and blocked
20 of it lost 10 health and carried a wound of 30, so one heal at the ceiling gave back 22 and
left her 12 above where she stood before the blow. A character at 0 health who blocked every blow
in full lost nothing and gained a wound to heal from each one. That breaks "net-weaker for having
fought".

The two jobs are now apart. The whole blow still judges the injury, as ADR-5664 rules: whether
the wound is major or minor, how hard the wound check is, and the knockout and death checks are
unchanged. The stored size, which Bound 2 takes its fraction of, is the health the harm took
(`HarmResult.health_lost`, set in `_lower_health`). In the example the wound is 10 and a heal
gives back at most 7.

- **One rule for every kind of harm.** A harm that stops at 1 health (`SparingHarm`, a place's
  harm) and a blow in a story its GM marked non-lethal (ADR-6146) had the same fault: the injury
  was judged by the whole harm and the wound stored it, while health lost less. Their wounds are
  now the health lost too.
- **A harm that took no health leaves no wound.** A blow blocked in full at 0 health or below
  still rolls its wound check when the whole blow is a major one, and the check may apply a wound
  condition, but no `Wound` row is made. The condition can still be treated; there is nothing to
  mend.

Rejected: keeping the whole blow as the size and capping the mend at the health lost in
`mend_wound` (a second stored number for the same debit); sizing by the whole blow less what
anima blocked (the same value for a plain harm, and it leaves the sparing and non-lethal cases
over-sized); a wound row of size 0 for a harm that took nothing (a heal aimed at the condition
would pick that row and mend nothing, where it now falls back to the wound with the most left).

> Status: accepted · Source: issue #2644 (lore repo `design/covenant-vows-consolidated.md` §3.1)
> · Related: ADR-0010 (FK direction specific→general), ADR-0007 (no JSON fields), ADR-0013 (no
> data migrations pre-production)
>
> Partly superseded by ADR-5436: a wound is now its own record (`Wound`), not a condition's
> one-to-one `WoundDetails`. The one-try-per-healer and never-to-full limits stand, keyed on the wound.
