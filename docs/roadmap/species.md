# Species & Identity — Status

**Status:** "what you can BE" today = species **stat-bonuses** + **distinctions**. The entire
**supernatural-identity layer** (lineage powers, species abilities, species vulnerabilities) is
greenfield — **designed (ADR-0050) but unbuilt**.

Per-capability tiers live in [`player-capability-ledger.md`](player-capability-ledger.md) (BE pillar).
Code wins over this doc.

## What's PROVEN

- `Species` (stat-bonuses + name hierarchy), applied to traits at character finalize.
- `CharacterDistinction` (effects→modifiers, trust gating; can grant *rituals*).
- **Species-gift grant + provisioning (#1580)** [BUILT & WIRED]: `SpeciesGiftGrant`
  (through-model: `species → MINOR Gift + optional drawback_condition`) +
  `provision_species_gifts(sheet, *, resonances=())` called from `finalize_magic_data`.
  Mints the `CharacterGift`, the latent GIFT thread (via `provision_latent_gift_thread`, holding each CG resonance pick, #5123),
  and applies any drawback idempotently. GIFT anchor cap built: `path_stage × 10`.
  The gift's GIFT thread carries a tier-0 `ThreadPullEffect` with `effect_kind=RESISTANCE`
  that nets against the drawback vulnerability at the combat-damage seam (`apply_damage_to_participant`).
  ADR-0071. E2E: `world/magic/tests/integration/test_species_gift_e2e.py`.

- **Parent Dominance / species inheritance (#2815, 2026-07-27)** [BUILT & WIRED]:
  the heredity rules engine (`world/roster/services/heredity.py` — maternal default,
  paternal flip on strictly-greater power band, chimeric gate at Grand+ both sides),
  `Kinsperson.species`/`power_band` + lazily-pinned `KinspersonTraitValue` stubs,
  `ParentageEdge.is_ritual_invoker` (Tree of Souls dominant line), CG invented
  parents + approval-time back-inference pinning, one-directional creation-time
  validation (ADR-0173), parent-aware form options endpoint + CG UI (inherited
  "from your father's line" option groups, required structural traits), and
  structural FEATURE traits (horns/tail/wings/ear_shape/fangs/patches) with
  `SpeciesFormTrait.is_required`. Pending content: real per-species palettes and
  the full roster (Infernals, Daeva, Vampires, Dhampir, Lycan, elf lines) are
  content-repo authoring, coordinated with TehomCD's species content pass (#2692
  follow-up). Child generation is deliberately deferred to its own spec.

## The design (ADR-0050): species abilities are Minor Gifts

khati (special blood → lineage / animal-feature abilities), vampires, lycans, and other species powers
are delivered as **species-granted Minor Gifts** — *not* a bespoke per-species system — so they inherit
techniques, threads, resonance, and progression through the existing gift pipeline. Strength in a
species ability grows by weaving a thread into its Minor Gift (ADR-0051); its affinity follows that
thread's resonance (ADR-0052); the same ability specializes per character via the one engine (ADR-0055).
Acquisition rides the XP-unlock contract (ADR-0053). See the gift/resonance economy ADRs (0050–0056) and
[`planned-systems.md`](planned-systems.md).

## Gaps

- **khati / vampire / lycan / lineage** — no game data yet (lore-only). The plumbing is now
  built (#1580: `SpeciesGiftGrant` + `provision_species_gifts`). Seed a MINOR Gift per species
  + an optional drawback `ConditionTemplate` to bring abilities live.
- **Species abilities beyond stat-bonuses** — [BUILT & WIRED] for the infrastructure (#1580);
  pending species data (no species → Minor Gift rows seeded yet; see ADR-0050).
- **Species vulnerabilities** (e.g. vampire ↔ sunlight) + broad immunity/vulnerability framework —
  [BUILT & WIRED] (#1740/#1588): `toughness_level` (formerly `resolve_damage_type_resistance`, removed in #5424) is the single unified seam —
  combat, traps, and DoT round-tick all net condition-resistance + gift-thread resistance against a
  `damage_type`; immunity is high resistance, not a boolean (ADR-0073, extends ADR-0071). Sunlight
  Exposure is the first live environmental vulnerability: `reconcile_sunlight_exposure` applies a
  radiant DoT outdoors during day via the existing peril pipeline (E2E:
  `test_sunlight_exposure_e2e.py`). Pending: seed hazards beyond sunlight. **Cover against a hazard**
  (an ally sheltering a target, or a room granting shelter) is the companion mitigation layer →
  **#1744** (ADR-0069): Succor maneuver + the location `DAMAGE_TYPE` cascade axis.
- **Racial languages** — [BUILT & WIRED] (#2993, ADR-0214): `Language.trait` links a
  `TraitType.LANGUAGE` Trait, so fluency is an ordinary 1-100 `CharacterTraitValue`;
  `provision_starting_languages` grants CG starting/universal languages at `finalize_magic_data`,
  `TrainLanguageAction`/`speak`/`say (tongue)` cover post-CG training and speech, and comprehension
  garbles live per viewer (telnet, WS, scene-log reads) rather than persisting a snapshot.
- **Comprehension from active conditions + language XP locks** - [BUILT & WIRED] (#4090, ADR-0214
  amendment): a listener's comprehension is trained fluency plus any active-condition bonus
  toward that language (`comprehension_value`/`comprehension_values`, batched on the scene-log
  reread by `conditions.services.condition_modifier_totals_by_sheet`), listener-side only, never
  the speaker's own band, teaching, or self-study. The DE pricing pipeline reports a
  language-comprehension `ConditionModifierEffect` as `NOT_COMBAT_POWER` rather than mispricing it
  as a roll bonus (see magic.md). Weekly training dp rates moved off hardcoded constants onto the
  staff-tunable `LanguageTrainingConfig` singleton; a language's training now parks one rating
  below an authored `TraitRatingUnlock` until an XP breakthrough
  (`purchase_language_breakthrough`, telnet `progression unlock language=<id>`), the same
  ephemeral-surplus pattern skills already follow at their XP boundaries.

## Deeper detail

- Capability tiers: [`player-capability-ledger.md`](player-capability-ledger.md) (BE pillar)
- Decisions: [`../adr/README.md`](../adr/README.md) (0050–0056)
- Planned machinery: [`planned-systems.md`](planned-systems.md) (Species & racial framework; Gift & resonance economy)
