# Species System

Species/race definitions with stat bonuses, subspecies hierarchy, and trait-backed language
fluency/speech comprehension (#2993, ADR-0214).

**Source:** `src/world/species/`

---

## Enums

The species app has no local enums. Stat bonuses reference `PrimaryStat` from the traits system:

```python
from world.traits.constants import PrimaryStat
# STRENGTH, AGILITY, STAMINA, CHARM, PRESENCE, COMPOSURE, INTELLECT, WITS, STABILITY,
# LUCK, PERCEPTION, WILLPOWER
```

---

## Models

All models use `NaturalKeyMixin` (fixture support). `Species` and `Language` use `SharedMemoryModel` (cached).

### Lookup Tables (SharedMemoryModel)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Species` | Core species/subspecies with optional parent hierarchy | `name`, `description`, `parent` (FK self), `sort_order`, `starting_languages` (M2M to Language) |
| `Language` | A catalog tongue, backed by a `TraitType.LANGUAGE` Trait for per-character fluency (#2993) | `name`, `description`, `trait` (O2O to `traits.Trait`, `limit_choices_to={"trait_type": "language"}`, nullable only for pre-#2993 rows — `clean()` requires it on new rows), `is_universal` (bool, default False — granted to every character at CG finalize regardless of species/Beginnings, e.g. Arvani Common) |

### Per-Species Data (models.Model)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `SpeciesStatBonus` | Permanent stat modifier for a species | `species` (FK), `stat` (PrimaryStat choices), `value` (SmallInt) |

### Species Gift Grants (models.Model)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `SpeciesGiftGrant` | A Minor Gift (and optional drawback/benefit) a species grants its members (ADR-0050) | `species` (FK), `gift` (FK to `magic.Gift`, must be `kind=MINOR`), `drawback_condition` (FK to `conditions.ConditionTemplate`, nullable — permanent negative condition applied at CG finalize, e.g. sunlight vulnerability), `benefit_condition` (FK to `conditions.ConditionTemplate`, nullable — permanent beneficial condition applied at CG finalize, e.g. a resist-check bonus, #1738), `drawback_distinction` (FK to `distinctions.Distinction`, nullable — forced drawback distinction applied at CG finalize, a social/reputation price rather than a mechanical one), `cg_point_cost` (PositiveInteger, default 0 — CG points charged for this grant) |

`provision_species_gifts` (`world.species.services`) mints the gift and applies
`drawback_condition`, `benefit_condition`, and `drawback_distinction` idempotently
at CG finalization — see
`docs/adr/0071-species-gift-drawbacks-mitigated-by-gift-thread.md`. The forced
distinction is granted via `world.distinctions.services.grant_distinction` with
`origin=DistinctionOrigin.SPECIES`.

`SpeciesGiftGrant` expresses species balance in four independent shapes, freely
combinable per grant (all four fields default to null/0, so an "empty" grant is
a free weak gift with no attached price):

- **Condition drawback** — `drawback_condition` set (mechanical downside, e.g.
  sunlight vulnerability).
- **Benefit condition** — `benefit_condition` set (mechanical upside, e.g. a
  resist-check bonus). It is also how a species has a capability every member holds
  with no cast (a Sireni breathing water): a `ConditionCapabilityEffect` on the benefit
  condition. A technique's capability grant counts only when cast (#5503, ADR-5503), so a
  species' always-on capability never comes from its species gift's techniques.
- **Drawback distinction** — `drawback_distinction` set (social/reputation
  downside, e.g. feared-and-distrusted, rather than a mechanical one).
- **CG point cost** — `cg_point_cost` > 0 (a straight points price; summed
  across the selected species + its ancestors into the `"species"` line of
  `CharacterDraft.calculate_cg_points_breakdown()` — see
  [character_creation.md](character_creation.md)).

Which species uses which shape (or combination) is **lore-repo content** — this
app never authors species/gift/distinction data itself. (Exception: the
`Bane: Sunlight` / `Allergy: Sunlight` Distinction anchor rows are seeded
unconditionally by `ensure_sunlight_distinctions()` because the sun-exposure
mechanics resolve against them; the species/gift rows that *use* them stay
content-owned.)

---

## Language Mechanics (#2993, ADR-0214)

Fluency in a `Language` is trait-backed, not a bespoke progression model — see ADR-0214 for the
full rationale (why not a dedicated `CharacterLanguage` model, why comprehension recomputes live
instead of snapshotting per ADR-0170's pattern).

- **Model** — `Language.trait` is an O2O to a `TraitType.LANGUAGE` `traits.Trait`; a character's
  1-100 fluency is the ordinary `CharacterTraitValue` row for that trait. `Language.is_universal`
  flags a tongue granted to every character at CG regardless of species/Beginnings (content-authored,
  no hardcoded name lookups). `CharacterSheet.current_language` (FK, nullable) is the sticky
  default a bare `say` speaks in; `Interaction.language` (FK, nullable = untagged/universal) records
  which tongue a recorded pose/say/whisper was spoken in.
- **Fluency bands** (`world/species/language_constants.py`, PLACEHOLDER tuning) — `Fluency.BROKEN`
  (1-29), `.CONVERSATIONAL` (30-69), `.FLUENT` (70+), `.NONE` (0/absent); `FLUENT_GRANT_VALUE = 70`
  is what CG/universal grants set. `BAND_KEEP_RATIO` maps each band to the fraction of a heard
  sentence's words that survive garbling (broken 1/6, conversational 1/2, fluent 1.0).
- **Comprehension services** (`world/species/language_services.py`) — `fluency_value(sheet,
  language)` reads the `CharacterTraitValue`; `trained_languages(sheet_id)` is the one read of the
  languages a character has trained above 0, for the refusal of an unknown tongue
  (`actions/definitions/language.py`) and for a standoff; `effective_band(speaker_band, listener_band)` is
  `min()` (a broken speaker is hard for everyone, not just a weak listener); `garble_text(text,
  keep_ratio, seed_key=...)` does deterministic per-word survival keyed on `speech_seed(language_id,
  text)` so live delivery, the WS push, and every later scene-log read garble identically for a
  given viewer's fluency — the retroactive-readability property ADR-0214 calls out (learn the
  language later, reread old logs in the clear). A stored line is read by the viewer's characters
  that wrote or received a line in its scene. When there is none, the
  character the viewer is playing reads what the room heard, whether or not she was there: the
  page shows that line to everybody, and the language hides its meaning only from people who do
  not speak it. This does not cover a private scene or a line told to named people, such as a whisper. `render_speech(...)` composes the three into the
  full per-listener render. Deafness has degrees (#5350): `speech_band_for(sheet)` reads the
  listener's best way of following speech, the highest effective level among `hearing` and every
  capability an `Application` marks `way_of_perceiving = follows_speech` (lip reading, mind
  reading are authored this way), through the `SpeechFollowingBand` rows (the smallest row whose
  `up_to_level_tenths` is at or above her level gives the band; above every row is full; level 0
  follows nothing, `"..."`; no hearing row or no band rows degrade nobody). `render_speech`'s
  `speech_band` joins the speaker's and the listener's language bands as the lowest of the three.
  A condition that nullifies the compensating capability leaves her on her hearing alone. Say is
  delivered per listener whenever anyone follows less than fully
  (`actions/definitions/communication.py` `_deliver_say`); a whisper, a mutter's full text to its receivers and a mutter's fragment to the room are
  graded by the listener's hearing the same way (`_heard_by_ear`; the audience's language never
  garbles them), on telnet, in the live push and in the stored read
  (`FOLLOWED_BY_EAR_MODES`); a pose or an emit is read, not heard. `garble_text(seed_key=None)` (SystemRandom, non-reproducible) is
  `mutter_fragment`'s pre-existing behavior — mutter still garbles randomly per-read, not
  per-language.

### Comprehension from active conditions (#4090, ADR-0214 amendment)

A listener's comprehension is trained fluency plus any active-condition bonus toward that
language, never the speaker's. `comprehension_value(sheet, language)` (the single-sheet entry
point) and its batched sibling `comprehension_values(sheet_ids, language, *,
trained_by_sheet=None)` are the ONE comprehension rule: trained fluency (`fluency_value`, or the
caller's own already-batched read when `trained_by_sheet` is passed) plus
`condition_modifier_totals_by_sheet` (`world.conditions.services`) summed over the active
instances on each sheet, floored at 0. Live delivery and the scene-log reread both compute
through here, never a parallel re-derivation. The bonus is listener-side only: the speak gate,
the speaker's own band, teaching, and self-study all keep reading `fluency_value` (trained).
Only an active CONDITION counts; a `CharacterModifier` row from a distinction or equipment does
not. A condition granting a bonus toward a language reads clear while it lasts and garbles again
once it ends, the same live-recompute the rest of comprehension already follows.

`condition_language_bonuses(sheet)` returns every language an active condition on the sheet
changes, keyed by `Language` pk, as a `ConditionFluencyBonus(language_id, total, sources)`. Used
to build the sheet's temporary rows; a language whose contributions sum to 0 is left out, and
`sources` names each contributing condition once, in the order read.

**Authoring recipe** for a condition that grants language comprehension: one
`mechanics.ModifierCategory`, one `mechanics.ModifierTarget` per language with `target_trait` set
to that language's `Trait`, then a `ConditionTemplate` (or a technique's
`TechniqueAppliedCondition`, applied the ordinary way) carrying one `ConditionModifierEffect` per
covered language, pointed at that language's `ModifierTarget`. No seeding anywhere; every row is
staff-authored content.

`mutter_fragment`'s untagged, per-read-random garble (`garble_text(seed_key=None)`) is
unaffected; mutter never resolves a language, so it never reads comprehension.

- **CG provisioning** — `provision_starting_languages(sheet, *, beginnings)`
  (`world/species/services.py`, called from `character_creation.services.finalize_magic_data`)
  grants the union of every `is_universal` `Language` and `Beginnings.get_starting_languages(species)`
  (which itself folds in the species' own `starting_languages` M2M AND every ancestor
  species' `starting_languages` when `Beginnings.grants_species_languages` is set — via
  `Species.lineage` (species + ancestors, nearest first, cycle-safe), #3162 — e.g. a
  Cani character inherits Khati's parent-tongue row as well as any Cani-specific one;
  `grants_species_languages=False` skips ALL species-derived languages, inherited or not)
  as `FLUENT_GRANT_VALUE` `CharacterTraitValue` rows,
  with `CharacterTraitChange` provenance. Idempotent — re-finalize and post-CG growth never clobber
  an existing fluency value.
- **Actions & commands** (`actions/definitions/language.py`, `src/commands/language.py`) —
  `SetLanguageAction` (`set_language` / telnet `speak <language>`) flips the actor's sticky
  `current_language`; it never teaches, only requires fluency ≥ 1. `TrainLanguageAction`
  (`train_language` / telnet `train_language <language>[=<teacher>]`) is a weekly-gated (per
  `GameWeek`) `DevelopmentPoints` award session. The dp a session awards is staff-tuned on the
  singleton `LanguageTrainingConfig` (`teacher_dp_per_session`, default 15, with a co-present
  FLUENT teacher; `self_study_dp_per_session`, default 8; lazily created at its defaults by
  `world.species.language_progression.get_language_training_config`, admin-editable, TUNING
  dashboard entry), mirroring `TrainTechniqueAction`'s teacher/self-study split; a
  `LANGUAGE`-typed trait is exempt from rust decay. `say`/`whisper`/`mutter` resolve a
  per-utterance language via `_resolve_spoken_language` (`actions/definitions/communication.py`):
  a `(tongue) rest of the line` prefix on `CmdSay` (`_LANGUAGE_TAG_RE`) switches just that
  line's language without touching the sticky default. Delivery is per-listener (telnet send and
  WS push each render the speaker's text through `render_speech`, keyed on the LISTENER's
  `comprehension_value` for that language, #4090); `mutter`'s fragment stays untagged (delegates
  to `garble_text` with no seed, unchanged random-per-read behavior).
- **Language XP locks and breakthroughs** (#4090, `world/species/language_progression.py`):
  a language's weekly training parks one rating below an authored `TraitRatingUnlock` the same
  way skills park at their XP boundaries. `DevelopmentPoints.award_points` stops leveling the
  trait at `target_rating - 1` for a LANGUAGE-typed trait when an unlock row exists at
  `target_rating`, and any surplus dp from GM awards or check-use that session would have earned
  dissipates rather than banking (the training message reads "Your X is at threshold N: training
  maintains, does not advance until the breakthrough is unlocked."). Unlike skills, which park at
  every x9 boundary regardless of authoring, a language parks ONLY where staff authored a
  `TraitRatingUnlock`; an unauthored lock would strand a language with nothing to buy.
  `language_lock_rating(sheet, language) -> int | None` reads the single language's parked
  rating; `languages_at_lock(sheet) -> list[LanguageBreakthroughProspect]` lists every language
  the sheet is parked in, with its XP cost. `purchase_language_breakthrough(sheet, language) ->
  tuple[bool, str]` spends account XP to clear the lock: the value rises to the unlock's
  `target_rating`, a `CharacterTraitChange` records `TraitChangeSource.XP_BREAKTHROUGH`
  provenance, and the dp tracker is raised to that rating's cumulative floor so training resumes
  from zero toward the next rating. Reached through `PurchaseUnlockAction`
  (`unlock_type="language_breakthrough"`, `language_id`) and telnet `progression unlock
  language=<id>`; see progression.md's Unlock Shop.
- **Scene-log read-time comprehension**: `interaction_serializers.py`'s list and detail
  serializers apply the same live per-viewer garble on read (including the muted-reveal path, which
  no longer bypasses language garbling); `InteractionPayload`/`Interaction` querysets
  `select_related("language")`. The reread batches every listener's `comprehension_values` call
  (trained fluency plus active-condition bonuses) through the shared `trained_by_sheet` map
  instead of re-querying `CharacterTraitValue` per row.
- **Endpoint**: `GET /api/species/my-languages/` (`MyLanguagesViewSet`,
  `world/species/views.py`): the caller's active character's known languages, self-scoped only,
  no `character` query param. Each `MyLanguage` row (`MyLanguageRow`/`MyLanguageSerializer`) carries
  `fluency`/`band` (trained: the speak gate, speaker's own band, teaching, self-study) alongside
  `effective_fluency`/`effective_band` (listener-side: trained plus active-condition bonuses,
  #4090) and `temporary_sources` (the contributing conditions' names, empty when none). A
  condition-only language (no trained fluency, present only through
  `condition_language_bonuses`) appears too; a row with neither a trained value nor a positive
  bonus is omitted. On the sheet (`LanguagesSection.tsx`), the gloss reads "from <Condition>" with
  no trained text when there is no training, or "from <Condition> · trained <Band>" when there is.
  Frontend: the composer's `LanguageSelector` and the character sheet's `LanguagesSection`.

### Starting-language authoring (#3162)

Languages are content, authored in the private content repo's fixtures and loaded through the
round-trip (`tools/build_content_fixtures.py --load` / the admin load button). The authored grant
graph (Apostate's regional table, 2026-08-14):

- **Universal** — Arvani Common (`is_universal=True`): every character, every beginning.
- **Regional, via `Beginnings.starting_languages`** — Tenebrum/Umbros beginnings → Umbral;
  Salvation/Luxen and Inferna beginnings → Luxeri; Ariwn beginnings → Sanguinen; Aythirmok
  beginnings → Aythiren; City-of-Arx beginnings → nothing beyond the universal.
- **Species, via `Species.starting_languages`** (ancestor-inherited through `Species.lineage`) —
  Khati (parent row; all khati subspecies inherit) → Khati; Sireni → Sireni; Cinderi → Cinderi;
  Nox'alfar → Nox'alfar.
- **No starting grants** — Ancient Chimeran (the tongue Khati derives from) exists as a
  language + trait only; reaching it is a future distinction gate.
- **Restricted tongues** (`Language.restricted`, #3162) — a gameplay-gated flag for tongues
  that must not be reachable by grinding alone. `TrainLanguageAction` blocks self-study from
  zero fluency when `restricted=True` and no co-present FLUENT teacher is resolved (`"No one
  can teach you {name}, and it is not a tongue you can puzzle out alone."`); a co-present
  FLUENT teacher can still teach it from zero at the normal `TEACHER_DP_PER_SESSION` rate, and
  once a character reaches fluency ≥ 1 by any path, ordinary self-study opens up for them.
  Entry points are therefore: a GM grant, a `Distinction`, or a story hook that seeds the
  first fluent speaker(s) — from there the tongue spreads person-to-person through the
  teacher-training path. The flag never touches CG or content-attachment grants — species
  `starting_languages`, `Beginnings.starting_languages`, and `is_universal` all bypass it
  entirely, so e.g. Nox'alfar characters still start fluent in Nox'alfar even though it is
  restricted for everyone who didn't get it at CG.

Every `Language` row pairs with a same-named `LANGUAGE`-type `Trait` row (both in the fixture
corpus); a `Language` without its trait grants nothing (CG provisioning skips it silently).
Content renames go in the corpus root's `RENAMES.json`
(`{"species.language": {"Old": "New"}}`), applied idempotently by the load before any upsert —
never rename by hand in admin and never hand-edit a name in a fixture without a matching
rename entry, or the name-keyed upsert creates a duplicate row.

## Sunlight Bane & Allergy (#2846, ADR-0179; extends ADR-0073)

Sun vulnerability is a graded continuum, not a boolean:

- **`sun_exposure.felt_sun_exposure(character, room) -> SunExposure`** — one
  non-negative residual with a full breakdown: base (the area's time of day × sky exposure —
  `is_outdoor`, authored ROOFED/SEALED enclosure blocks; only the sun ever
  counts) − graded shade (radiant cascade `effective_value` + position
  shelter) − clothing coverage (non-revealing garments protect their equipped
  sun-relevant `BodyRegion`s, capped; `ItemTemplate.is_revealing` exposes
  skin) − authored `GarmentMitigation` SUN rows (hoods/veils/parasols;
  resonance-imbued rows tracked as their own field — the sun-flex read) −
  `sun_mitigation` ModifierTarget magic.
- **`sun_sensitivity.sun_sensitivity_for(sheet)`** — worst held tier by
  `DistinctionTag` (`sun-bane`/`sun-allergy`, #2752 pattern); innate
  (species-stamped) and voluntarily-taken (CG reimbursement) resolve
  identically. `sun_severity(tier, exposure)` maps residual → condition
  severity; the bane floor clears only under real shadow
  (`shade_only_residual`), never via clothing/magic.
- **`services.reconcile_sunlight_exposure(character, room)`** — syncs the
  staged Sunlight Exposure condition (Sun-Struck / Sun Sick / Burning / Searing;
  impairment below Burning, stage-level fixed radiant DoT at Burning+) to the
  computed severity, with an escalation bonus for sustained exposure: the in-game time the
  clock ran since the condition began (`game_clock.services.get_ic_elapsed`).
  Triggers: movement (typeclass hook), the `species.sun_reconcile` cron
  (5-min, DRAIN — stationary dawn pickup), and equip/position-change hooks via
  `reconcile_sun_exposure_safely`. The bearer is told the line of the stage they are in when
  the sun reaches them and when it gets worse, and nothing when it eases (#6280).
  `ensure_sunlight_exposure_content` makes the rows once; staff edit them in admin after that.
  A stage burns when it has a damage row, wherever staff set its threshold. Stage order must
  rise with the threshold, or the bearer is not told of a worse stage. To add Sun Sick to a
  database with the three older stages, save one change at a time: Searing to order 4, Burning
  to order 3, then Sun Sick at order 2 with threshold 4. A check category made after the rows
  takes no sun penalty until staff add its check modifier.
- **What they start with** (#6272): the default-rows group "Parasol and hooded cloak" makes a
  Black Parasol (left hand) and a Black Hooded Cloak (head, shoulders, back), each stopping 8
  of noon's 10, and hangs both on the two sunlight distinctions. A character whose species
  forces one starts out holding and wearing them. At noon a vampire is at 11 bare, 3 under
  either one (6, where burning begins, after 6 in-game hours) and 1 under the two (never
  more than 5). Under either one a dhampir or Nox'alfar feels nothing.
- **The bane wins over the allergy** (#6272): nobody holds the two together. A vampire who was
  Nox'alfar gets the bane alone (`forced_distinctions`). When staff change a living
  character's species, the bane replaces a held allergy, a held bane stays, and the items do
  not come twice (`_grant_species_distinction_once`). Character creation offers no card that
  clashes with one the species forces (`offers._innate_ids`).
- **`sun_refuge.find_sun_refuge` / `flee_to_sun_refuge`** — bounded BFS over
  exits to the nearest shade-safe room (non-public wins ties); the AFK guard
  (`world.conditions.hazard_prompt`, `HazardResponseState`) prompts once on a
  damaging stage and auto-flees after the second unanswered damage instance.
  Player answers are the `hazard_endure` / `hazard_retreat` actions. Enduring stamps
  `HazardResponseState.endured_until` `ENDURE_IC_HOURS` in-game hours on, through
  `game_clock.services.get_real_time_after_ic_delay`, so it works while the clock is
  paused (#5712). The answer counts until then; afterwards the guard is back and counts
  damage anew.
- **CG gate** — `species_innate_distinction_ids(species)` backs the draft
  validator: an innately-granted distinction is unselectable as a choice.
- Tuning constants (all PLACEHOLDER) live in `sun_constants.py`. Headline
  invariants are `test_the_five_promises_hold` in
  `integration_tests/fuzz/test_sky_exposure_properties.py`; the sweeps that run the sun and
  the moon are walked in `integration_tests/test_the_sky_over_her_journeys.py`.

### Hierarchy Design

Species uses a single-level parent/child hierarchy:
- **Top-level** (parent=null): Directly playable (e.g., Human) or category-only (e.g., Elven)
- **Subspecies** (parent set): Playable subspecies under a category (e.g., Rex'alfar -> Elven)

Access control for which species are available in CG is handled by `Beginnings.allowed_species` in the `character_creation` app, not in this model.

### Codex entries follow the hierarchy (#2880)

`Species.codex_entry` is a nullable FK to one `codex.CodexEntry`. The grant at CG
finalize (`character_creation.services._finalize_species_codex`) does **not** read
that field directly — it reads `Species.codex_entries`, which walks `Species.lineage`
(the species followed by every ancestor, nearest first) and collects each non-null
entry. So a Vulpi character is granted the Vulpi entry *and* the Khati umbrella entry.

This is what makes the authored split work: the umbrella entry (Khati, Elf, Infernal)
carries what the kinds share, and each kind entry carries the kind. Reading only the
leaf's own field — the pre-#2880 behavior — left the three umbrella entries reachable
by nobody who picked a subspecies. Ancestors whose `codex_entry` is still null drop
out rather than contributing a `None`.

### Layered species (#5612, ADR-5612)

A **layered species** (`Species.is_layered`) sits on top of another species, its
**base species**. Vampire and Dhampir are layered. The player sees the base species as
"Life Before Undeath". A character of a layered species carries both: a Human Vampire
has every Human trait and every Vampire trait, and picks from the Human colors.

- **Where the base is stored.** `CharacterSheet.base_species`,
  `CharacterDraft.selected_base_species`, `CharacterDraft.second_parent_base_species`
  and `Kinsperson.base_species`: nullable FKs to `Species`, set only when the species
  beside them is layered. `Beginnings.allowed_base_species` (M2M) lists the bases a
  beginning allows; empty means every species with no children that is not layered
  (`Beginnings.get_allowed_base_species`).
- **Born into the layer.** `Species.base_from_parent` marks a layered species a
  character is born into (Dhampir). Its base is never asked: it is the claimed slot's
  dominant vampire parent's base (`CharacterDraft.layered_base_species`). A dhampir
  always comes from a claimed slot with a vampire parent; a slot whose dominant
  parent is a vampire only takes a species with this flag.
- **One reader.** `world.species.layers.species_layers(species, base_species)` returns
  the base species' lineage, then the layered species' own lineage, each species once.
  Gifts (`species_gift_grants`, `provision_species_gifts`,
  `species_innate_distinction_ids`, `total_species_gift_cost`), species techniques
  (`get_species_technique_options`), languages (`Beginnings.get_starting_languages`),
  codex grants (`grant_species_codex`), form traits (`get_cg_form_options`), eternal
  youth (`has_eternal_youth`: true when any carried species has it) and the
  `has_species` predicate (true when either layer matches) all read both layers. The
  draft adds both species' stat bonuses and both prices.
- **Display.** `layered_display_name` gives "Human Vampire"; the sheet's identity, the
  look box, the draft list and the CG point line use it. `FaceClaims.base_species` carries
  the base to whoever looks, so the base's body parts read as ordinary and not under
  Oddities. A species claimed by a persona's box has no base.
- **Heredity.** `ParentLine.living_species` is a vampire parent's base species, so a
  vampire passes what a living parent of their base would. `derivable_species` matches
  on living species and sets `born_layered_base` when the dominant parent is a vampire.

Staff edit the authored Vampire and Dhampir rows in the admin ("Layered species"
fieldset); no migration writes them. The default-rows button sets both once, and allows
Human as the base for the Peerage of Ariwn (group "Layered species", #5662).

## Appetites (#2853, ADR-0182)

Hunger is tag-anchored like sun sensitivity: `Appetite: Blood` (Vampire, Dhampir),
`Appetite: Essence` (Vulpi, Vesperi, Shades), `Undeath: Shade` (the drain anchor).
`world.species.appetites` carries the tags + `appetite_for(sheet)` probe + Ravenous
constants; the economy (regen skip, upkeep, glut, feeding) lives in
`world.magic.services.appetites` / `.feeding` — see `docs/systems/magic.md` and the
ADR. `ensure_appetite_distinctions` / `ensure_ravenous_condition` /
`ensure_shade_condition` / `apply_shade_undeath` (factories) are the runtime ensures;
seeded content routes through `authored_or_sample` in `_seed_appetite_content`
(Vesperi is the eighth khati subspecies). In production the default-rows button makes the
blood appetite with its upkeep, both sunlight distinctions, and the Minor Gifts through
which Vampire and Dhampir carry them, and Nox'alfar the sunlight allergy, under PLACEHOLDER
names (group "Sunlight and hunger", #5662). It makes neither the essence appetite nor the Shade's.

## Moon Control & Lycans (#2845, #4802, ADR-4802)

The moon is a *control* pressure, not exposure damage, and since #4802 it is one
`ControlLossTrigger` row (`fires_on=MOON_PULL`) hung on the **Lycan blood** vulnerability, not code.
In production the default-rows button makes that condition under a PLACEHOLDER name, with the
trigger, its five bands and the Minor Gift that gives it (group "The Lycan's moon", #5662).
`world.species.moon_pull` computes the felt pull (`illumination × sky exposure − radiant
shade`; NIGHT only; cloud cover rides ADR-0180 shelter rows for free; clothing and magic never
enter an instinct read) plus `moon_clarity_instance_value` (the battle-form stat multiplier at
shift time, voluntary and forced alike). `world.species.moon_sensitivity.reconcile_moon_pull`
is the sweep: a character carrying a condition with a moon trigger, above the trigger's
`min_moon_pull`, has `fire_control_loss_triggers` run (`world.conditions.control_loss`). The
trigger holds the check type, base difficulty, difficulty per pull, relief per level, the relief
gift (picked by FK, no gift name in code), thread relief and cap, the tier exemption
(`exempt_from_level`, impaired by `impaired_willpower_drop`) and its bands. The roll goes
through `perform_check_with_modifiers`, so condition and equipment modifiers count. A band can
apply the shared **Berserk** condition and set `forces_form`, which forces the battle-form
shift (`trigger_transformation(cause="moon")`, battle form lazily provisioned by
`world.species.moon_provisioning.ensure_lycan_battle_form`). Lycan blood reaches new lycans
through the lycan `SpeciesGiftGrant.drawback_condition`; migration `0333` created the trigger
and the existing characters' instances. The Moon-Bound distinction (the grant's
`drawback_distinction`) is CG flavour no runtime reads; the Required content moon probe lists
any holder of it without Lycan blood. `moon_constants.py` keeps only the pull's own magnitudes.
Berserk's seed, Restore-to-Sense removal effect and compulsion live in
`world.conditions.berserk_content`; the compulsion's resolution in `world.combat.compulsion`
(see `docs/systems/conditions.md`, "Losing control"). Cani (the umbrella subspecies) get the
flavor-only Moonlit Unease under the open night moon (`reconcile_cani_unease`). Cron:
`species.moon_reconcile` (5-min DRAIN).

---

## Key Methods

### Species

```python
from world.species.models import Species

# Check if a species is a subspecies
species.is_subspecies  # Returns True if parent_id is not None

# Get stat bonuses as a dict
species.get_stat_bonuses_dict()
# Returns: {"strength": 10, "charm": -10}  (stored units, one stat point is 10, #5091)

# Access children (subspecies)
species.children.all()

# The species and every ancestor, nearest first (cycle-safe)
species.lineage  # [Vulpi, Khati]

# Every codex entry a character of this species is owed (#2880)
species.codex_entries  # [<CodexEntry: The Vulpi>, <CodexEntry: The Khati>]

# Access starting languages
species.starting_languages.all()

# String representation includes parent
str(subspecies)  # "Rex'alfar (Elven)"
str(top_level)   # "Human"
```

### SpeciesStatBonus

```python
from world.species.models import SpeciesStatBonus

# Access all bonuses for a species
species.stat_bonuses.all()

# String includes sign
str(bonus)  # "Infernal: -10 Charm"
```

---

## Integration Points

- **Forms System** (`world.forms`): `SpeciesFormTrait` links species to available physical appearance traits and options for CG — the per-species **palette**; `is_required=True` marks species identity markers (horns and a tail for Infernals) that CG must fill.
- **Character Creation** (`world.character_creation`): `Beginnings.allowed_species` controls which species are selectable during character creation.
- **Traits System** (`world.traits`): `SpeciesStatBonus.stat` uses `PrimaryStat` choices from `world.traits.constants`.
- **Heredity / Parent Dominance** (#2815): a child's species derives from its parents via `world.roster.services.heredity` — maternal by default, flipping to the father's line only when his power band strictly exceeds hers, with chimeric (unique authored `Species` rows) possible only when both parents are Grand+ (level 16+). Cross-species parents unlock *their actual colors* for the child in CG; palettes are broad with pointed per-species exclusions, and wearing an excluded color is the visible tell of cross-line blood. See `docs/systems/kinship.md` and ADR-0173. NB: "crossing" remains the magic-progression term — this system's vocabulary is "Parent Dominance" / "power band".

---

## Admin

All models registered in Django admin:

- **`SpeciesAdmin`** - List display with parent filter, stat bonus summary, and language count. Includes `SpeciesChildrenInline` (read-only subspecies list with change links), `SpeciesStatBonusInline` (editable stat bonuses), and `SpeciesGiftGrantInline` (#2846). Fieldsets cover `codex_entry` and the aging axes (`eternal_youth`, `decline_start_age`, and `cg_point_cost`, #4124: the species' own CG price, added to the purse's species line beside its gift grants, which is how eternal youth is paid for). Uses `filter_horizontal` for starting languages.
- **`SpeciesGiftGrantAdmin`** (#2846) - Standalone grant editing with species/inheritable filters.
- **`LanguageAdmin`** - Simple list with name search (list display not yet extended to `trait`/
  `is_universal`, #2993).
