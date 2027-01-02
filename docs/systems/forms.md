# Forms System

Physical appearance options (height, build, hair/eye colors) with true form, alternate form, disguise, and temporary override support.

**Source:** `src/world/forms/`
**API Base:** `/api/forms/`

---

## Enums (models.py)

```python
from world.forms.models import (
    TraitType,        # COLOR, STYLE, FEATURE - categorizes form traits
                      # (FEATURE = structural species markers: horns, wings, fangs — #2815)
    FormType,         # TRUE, ALTERNATE, DISGUISE - type of saved character form
    DisguiseKind,     # MUNDANE, MAGICAL - how a fake overlay is pierced (#1110)
    ConcealmentLevel, # NONE, DESCRIPTOR, FULL - what a disguise hides from an unpierced viewer (#1272)
    SourceType,       # EQUIPPED_ITEM, APPLIED_ITEM, SPELL, SYSTEM - source of temporary changes
    DurationType,     # UNTIL_REMOVED, REAL_TIME, GAME_TIME, SCENE - how temporary changes expire
)
```

---

## Models

### Lookup Tables (SharedMemoryModel - cached, rarely change)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `HeightBand` | Height ranges mapping to descriptive bands; `CreditedContent` because `cg_hint` is player-facing prose (#3675) | `name`, `display_name`, `min_inches`, `max_inches`, `weight_min`, `weight_max`, `is_cg_selectable`, `cg_hint` (staff copy shown on the CG option, e.g. what opens a band players cannot normally take), `hide_build`, `sort_order`, `written_by`, `written_on`, `reviewed_by`, `reviewed_on` |
| `Build` | Body type with weight calculation factor | `name`, `display_name`, `weight_factor` (Decimal), `is_cg_selectable`, `sort_order` |
| `FormTrait` | Physical characteristic type (e.g., hair_color); `CreditedContent` because `oddity_line` is player-facing prose (#5403) | `name`, `display_name`, `trait_type` (TraitType), `sort_order`, `composite_option` (the blend umbrella, #2632), `unnatural_option` (the option that stands for a color the species does not normally have, #3739; players read "Uncanny", #5611; never in a species' CG palette, see below), `body_region` (where clothing covers the trait; blank means clothing never covers it), `oddity_line` (the line read when the species shown does not have the trait, #5403) |
| `FormTraitOption` | Valid value for a trait (e.g., "black" for hair_color) | `trait` (FK), `name`, `display_name`, `color_hex` (the colour drawn for a colour option where a player picks it, `#rrggbb`, blank for an option with no single colour, #5241), `height_modifier_inches` (nullable), `sort_order` |
| `SpeciesFormTrait` | Links species to available traits/options in CG | `species` (FK), `trait` (FK), `is_available_in_cg`, `is_required` (species identity marker, #2815), `allowed_options` (M2M, empty = all) |

### Character Data (models.Model - per-character instances)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CharacterForm` | A saved set of form trait values | `character` (FK ObjectDB), `name`, `form_type` (FormType), `is_player_created`, `concealment_level` (ConcealmentLevel, #1272), `created_at` |
| `CharacterFormValue` | Single trait value within a form | `form` (FK), `trait` (FK), `option` (FK), `natural_option` (the option the character was born with) |
| `NaturalColor` | One color of the coloring a character was born with (#5611, ADR-5611) | `value` (FK CharacterFormValue, `related_name="natural_colors"`), `sort_order` (0 the base, 1 the second color of a pattern), `option` (the listed color it is named for, or the trait's `unnatural_option`), `color_hex` (the exact color; blank is the option's own), `shade` (`ColorShade`), `description` (the player's words for an Uncanny color, 60 characters), `pattern` (`ColorPattern`, on the second row only: where that color sits). A check constraint allows a base row with no pattern or a second row with one, nothing else |
| `FormMarking` | A permanent skin feature of a specific body (#2985): tattoo/scar/brand/birthmark/rune | `form` (FK CharacterForm, `related_name="markings"`), `body_region` (items.BodyRegion), `kind` (MarkingKind), `name`, `description`, `source` (MarkingSource: CHARGEN/GM_GRANT/SYSTEM), `created_at` — no visibility state: the #2985 layer walk decides (ADR-0199) |
| `CharacterFormState` | Tracks active form + disguise overlay (OneToOne per character) | `character` (OneToOne ObjectDB), `active_form` (FK CharacterForm, nullable), `active_fake_overlay` (FK CharacterForm, nullable, #1110), `overlay_kind` (DisguiseKind, #1110) |
| `TemporaryFormChange` | Temporary override on top of active form | `character` (FK), `trait` (FK), `option` (FK), `source_type`, `source_id`, `duration_type`, `expires_at`, `expires_after_scenes` |
| `FormCombatProfile` | Battle-form stat-suite (alt-self modifiers) | `form` (FK CharacterForm), `display_name`, `depth` (band-selection axis; crit→highest, mid→middle, fail→lowest) |
| `FormCombatProfileEffect` | One stat modifier inside a profile | `profile` (FK), `target` (FK mechanics.ModifierTarget), `value` |
| `AlternateSelf` | A character's access to an alternate self/facet bundle | `character` (FK CharacterSheet), `form` (FK CharacterForm, nullable), `persona` (FK scenes.Persona, nullable), `combat_profile` (FK FormCombatProfile, nullable), `techniques` (M2M magic.Technique), `tuning_value`, `display_name` |
| `ActiveAlternateSelf` | Currently-assumed alternate self + return anchors | `character` (OneToOne CharacterSheet), `alternate_self` (FK AlternateSelf, nullable), `return_form` (FK CharacterForm, nullable), `return_persona` (FK scenes.Persona, nullable), `assumed_at_audere` |

### What a face shows, hides and has been seen through (#5403)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `PersonaTraitDescriptor` | A face's own value or words for one trait | `persona`, `trait`, `option` (nullable: the value the face shows), `text` (may be blank); a row needs an option or text (`persona_descriptor_option_or_text`), and `clear_trait_descriptor` keeps a row that still has an option |
| `DetailsBox` | What a non-primary persona claims | `persona` (one-to-one); `shown_species`, `shown_gender`, `shown_pronouns`, `shown_age`, `shown_height_band`. A primary persona has no box, and neither has a kit disguise: a kit is worn as a persona and shows that persona's box |
| `HiddenFeature` | How a box hides one thing | `box`, at most one of `trait`, `marking`, `scar_template` (a body-marking Mage Scar), `corruption_condition` (a corruption condition others can see), `how` (200 characters, shown to nobody who has not passed) |
| `LookResult` | The one stored roll against a face or a thing | `viewer`, exactly one of `persona` or `item_instance` (#5423), `disguise_form` (nullable), exactly one of `scene` or `day`, `success_level`. The look, every study and identify read it (#5423 dropped `kind`) |
| `LookOutcomeAward` | Staff's chance per hidden detail for an outcome | an `OutcomeTierAward` with `detail_chance_percent` |

---

## Key Methods

### HeightBand

```python
from world.forms.models import HeightBand

# Get midpoint of a band's range
band.midpoint  # (min_inches + max_inches) // 2

# The band's range for one gender: both ends plus Gender.height_shift_inches.
# The stored range is a man's; a woman's Average (68 to 71) is 62 to 65.
band.inches_for(gender)  # (shortest, tallest)
# Under a mask the real height word is read in the ranges of the gender the mask shows.
```

### SpeciesFormTrait

```python
from world.forms.models import SpeciesFormTrait

# Get available options (respects allowed_options filter)
species_trait.get_available_options()
# Returns allowed_options if set, otherwise all options for the trait
```

### TemporaryFormChange

```python
from world.forms.models import TemporaryFormChange

# Query active (non-expired) temporary changes
TemporaryFormChange.objects.active()

# Check if a specific change has expired
change.is_expired()  # Checks real-time expiry; game_time/scene require external tracking
```

### Service Functions

```python
from world.forms.services import (
    get_apparent_form,
    switch_form,
    revert_to_true_form,
    get_cg_form_options,
    create_true_form,
    get_height_band,
    calculate_weight,
    get_apparent_height,
    get_apparent_build,
    get_cg_height_bands,
    get_cg_builds,
    apply_disguise,
    remove_disguise,
    get_presented_appearance,
)
from world.forms.services.markings import (  # body markings (#2985)
    grant_marking,          # THE write seam: CG finalize, staff grant, future combat/soulfray scar writers (source=SYSTEM)
    remove_marking,         # admin-only MVP
    visible_markings_for,   # observer-filtered read: presented-form resolution + covered_regions + revealed_at
    marking_is_concealed,
    ensure_true_form,       # get-or-create — species without required form traits legally lack one
)

# The body as it is now (active form over true form, plus temporary changes). No mask,
# kit or clothing applies; use the resolver for what a viewer reads.
apparent = get_apparent_form(character)
# Returns: dict[FormTrait, FormTraitOption]

# Switch a character to a different form
switch_form(character, target_form)  # Raises FormOwnershipError if wrong character

# Revert to true form (with no true form on record the body goes back to no active form)
revert_to_true_form(character)

# Get CG options for a species (respects SpeciesFormTrait restrictions, and
# always excludes the trait's `unnatural_option` — #3739)
options = get_cg_form_options(species)
# Returns: dict[FormTrait, list[FormTraitOption]]

# Create true form during character creation
form = create_true_form(character, {hair_trait: black_option, eye_trait: blue_option})
# Raises ValueError if true form already exists

# Height/build calculations
band = get_height_band(70, sheet.gender)  # HeightBand or None, in that gender's ranges
weight = calculate_weight(70, build)  # height * factor, clamped by band bounds
apparent_height, band = get_apparent_height(character)  # Includes trait modifiers
apparent_build = get_apparent_build(character)  # None if band.hide_build

# CG-selectable queries
bands = get_cg_height_bands()  # HeightBand.objects.filter(is_cg_selectable=True)
builds = get_cg_builds()       # Build.objects.filter(is_cg_selectable=True)

# Disguise overlay (#1110, #1272)
apply_disguise(character, disguise_form, kind=DisguiseKind.MUNDANE,
               concealment_level=ConcealmentLevel.NONE)
# Paints a fake overlay over the real form. kind = how it's pierced
# (MUNDANE → perception, MAGICAL → dispel). concealment_level controls what
# an unpierced viewer sees (#1272): NONE = full trait + descriptor,
# DESCRIPTOR = value only, FULL = nothing. Single-slot; replaces any current overlay.

remove_disguise(character)  # Drop the overlay; idempotent

presented = get_presented_appearance(character, pierced=False)
# A thin name over the resolver below: presented_traits() for a viewer, or
# real_traits() with pierced=True (the owner's and staff's read of the body).

# Alternate-self lifecycle (slice 4)
active = assume_alternate_self(sheet, alt_self)  # Raises AlternateSelfActiveError if
                                                 # a different alt-self is active;
                                                 # FormOwnershipError / ActivePersonaError
                                                 # on a cross-sheet form/persona FK.
revert_alternate_self(sheet)                     # System path: RevertBlockedError while not
                                                 # in_control; ValueError if none active.
attempt_revert_form(sheet)                       # Player path (#4802): rolls a compulsion,
                                                 # holds an Audere talked-down self until
                                                 # she is talked down (#4887); else free.
```

### Blends and exotic styles

- **A blend adds a color.** `change_appearance(..., blend=True)` moves the trait to its
  `composite_option` (multihued hair, mismatched eyes) and keeps the real colors as ordered
  `FormValueComponent` rows. A viewer then reads "red-green", not only the umbrella word, even
  when a disguise hides the descriptor. A plain change clears the components. A trait with no
  composite option refuses a blend.
- **An exotic option has to be learned** (`FormTraitOption.requires_teaching`). A choose-at-use
  cosmetic refuses it unless the character using it holds a `CharacterKnownStyle`. Having it done
  teaches it: an NPC stylist's service or a knowing player stylist grants the row
  (`learn_style`). `knows_style` answers yes for any option that needs no teaching.

### The one appearance resolver (#5403, ADR-5403-A)

`world/forms/services/appearance.py` answers what a character looks like to a viewer, and every
reader of a body or a face goes through it. A face is composed in layers:

1. **A worn kit disguise** (`CharacterFormState.active_fake_overlay`) lays over the persona
   being worn, and over no other persona. A kit writes nothing of its own: it is worn as one
   persona (`CharacterForm.persona`) and what it shows is that persona's box. It brings its
   concealment level, and a disguise form staff filled in brings its trait values.
2. **The persona.** The primary persona reads the character sheet and the body. Any other
   persona reads its own `DetailsBox` and `PersonaTraitDescriptor` rows, and a line it never
   filled is unknown (`UNKNOWN_VALUE`, `???`). Nothing is copied from the sheet.
3. **The body** (the active form over the true form, plus temporary changes). A trait of type
   `FEATURE` is a physical part, so every persona shows it unless the persona hides it. A
   changed value shows wherever the persona claims nothing.

A trait is hidden by a `HiddenFeature` row or by clothing over its `body_region`. A feature the
shown species is not offered in character creation reads under **Oddities** (its `oddity_line`,
else "trait: value"); a vampire has the parts of its base species too (#5612). An ordinary feature the body lacks in one direction is left out. A kit at
the strongest concealment shows nothing and lists no features.

**Corruption on the Status line.** A corruption condition (a `ConditionTemplate` with a
`corruption_resonance` that is visible to others) is part of how the character looks, so the
strongest concealment hides its `observer_description` from the Status line and from the
observed-conditions list, by the same test that hides a Mage Scar (`face_conceals_fully` in
`world/magic/services/sight_reading.py`). A persona with no kit hides one by saying how in its
box (`HiddenFeature.corruption_condition`), as it hides a Mage Scar; the details editor offers
only the corruption conditions the character bears that others can see
(`visible_corruption_ids`). A look turns it up like any hidden detail: its key is
`corruption:<condition template pk>`, listed in `revealable_keys`, and `corruption_kept_from`
is the one decision both readers call. The owner and staff read it whole. A condition a
corruption sets off, and every other visible condition (wounds, fatigue, hunger), is an event or
a state and stays on the line (owner ruling 2026-12-06: a mask may hide corruption, never what it
triggers).

| Function | Purpose |
|----------|---------|
| `resolve_appearance(sheet, *, reveal=NOTHING_REVEALED, persona=None) -> Appearance` | The details box, the Oddities, the visible traits and the claims a viewer reads. `AppearanceReveal(keys, everything)` says what the viewer turned up. |
| `FaceRead(sheet, persona=None)` | One reading of a face for one render: `appearance(reveal)`, `revealable_keys`, `scar_marks`, `claims`, `pronouns`, and the rows they share (`conditions`, `hidden_rows`, `scar_templates`, `markings`), each read at most once. Look and glance make one and pass it as `face=` to the reveal functions, `study.read_look`, `scar_oddity_lines`, `read_details` and the status and marking lines. Never stored (ADR-0260). |
| `face_markings(sheet, persona=None)` | The markings a face shows and the ones beneath a worn kit, in one read (`FaceMarkings`). `visible_markings_for(..., markings=)` and `revealable_marking_keys(..., markings=)` take it so a render reads the form once. |
| `revealable_detail_keys(sheet, *, persona=None)` | What a look could still turn up (traits, box fields, `scar:<pk>`, `marking:<pk>`). Server side only, because sending the keys would say that something is hidden. |
| `presented_traits(sheet, *, persona=None)`, `real_traits(sheet, *, through_clothing=True)` | The visible traits alone, and the real ones. |
| `shown_claims` / `real_claims`, `shown_reading` / `real_reading` | The species, gender, age, height and pronouns presented or real, alone or with the traits. |
| `unknown_box_lines(reading)` | The box lines a `FaceReading` leaves unfilled, the ones look reads as `???`. The web sheet sends them as `appearance.unknown_lines`. |
| `apparent_height_inches`, `shown_species`, `face_kinds(personas)` | Height from what shows, the species presented, and the species and gender words list pages and `compose_sdesc` use. |
| `body_values(sheet)`, `presented_form(sheet, *, pierced)` | The body now, and the form whose markings a face puts on show (a worn kit's until pierced, else the true form's). `visible_markings_for` adds the true form's markings a kit covers to a reveal that found them (#5403). |

`get_apparent_height` adds nothing for a trait that is hidden, covered or replaced by a kit.

### Looking: one roll per face (#5403)

`world/forms/services/looks.py`. A face is the persona worn and any kit disguise on it. A
viewer gets one roll against a face per scene, or per day where there is no scene, stored as a
`LookResult`.

- `study.read_look(viewer_sheet, face)` (#5423; was `look_reveal`): a look the player chose.
  Rolls only when there is something to reveal or a sense to read with, and no roll is stored: Perception at Normal for the target's Path level,
  eased by `disguise_sight_ease`, silently. When a new roll shows something the target rolls to
  notice, and on a success is told privately that the viewer's persona is looking closely.
- `glance_reveal(...)`: every other read. Never rolls and writes nothing, and reads nothing of
  the face when the stored roll shows nothing.
- `roll_once(key, ...)`, `face_roll_once(key, target_sheet)`: the one stored roll, made on first
  need; a stored roll is returned before anything else is read (#5423).
- The owner and staff read everything (`SEES_EVERYTHING`).
- `chance_for_success_level` reads `LookOutcomeAward`; a failure shows nothing, and so does an
  outcome with no row. `drawn_detail_keys` draws each hidden detail from the stored roll, so a
  repeat reads the same details.
- `forget_disguise_rolls(disguise_form)` runs when a kit is put on, so each viewer gets one
  new roll. Editing the persona a worn kit is worn as never calls it.

Since #5423 the look, every study and `identify` share the one row; a sight raises the
reading made on it rather than replacing the roll. What a study reads is in
`world/forms/services/study.py` (see `appearance_and_identity.md` "Studying").

### A repeat look reads nothing (#5403)

Owner's rule: "Looking at the same person twice should never do queries in the second look."
The first look, and the first look after a write, may read the database. Every read on the
look and glance path is a cached list, and each list's writers clear it:

- A child row whose parent keeps a list of it is a `PopsParentRowsMixin` model
  (`evennia_extensions/cached_property.py`): its `save()` and `delete()` pop the parent's list,
  and `core.managers` pops it on `bulk_create`, `update_with_reason` and
  `bulk_update_with_reason`. A queryset or cascade delete nulls the row's pk, and
  `PrunedCachedProperty` drops it on read. The lists: the sheet's `cached_forms`,
  `cached_temporary_form_changes` (a real-time change past `expires_at` is skipped on each read),
  `cached_scar_looks`, `cached_techniques`, `cached_look_results` (today's rolls and those of a
  running scene), `cached_persona_discoveries` and its combat, battle and scene-round
  participations; the form's `cached_values` and `cached_markings`; the value's
  `cached_components`; the persona's `cached_trait_descriptors`, `cached_details_box` and
  `cached_shown_perks`; the box's `cached_hidden_features`; the thread's `cached_perk_holdings`;
  an object's `cached_behavior_packages` and `cached_mission_givers`. `EquippedItem` pops the
  wearer's `equipped_items` handler, which also drops a row a queryset delete removed.
- Authored catalogs are read whole through `cached_all()`: `HeightBand`, `FormTrait`,
  `FormTraitOption`, `SpeciesFormTrait`, `MagicalAlterationTemplate`,
  `TechniqueAppliedCondition`, `LookOutcomeAward` and `ActionEnhancement`. A species link's
  `cached_allowed_options` is dropped by every edit of the options (ADR-5789), and also by hand in
  `SpeciesFormTrait.set_allowed_options` (the seeds), `SpeciesFormTraitAdmin.save_related`
  and an admin data import's merge.
- A look that stores a roll reads the viewer's rolls again at once and after the commit, so the
  next look reads none. A `Scene` save or delete clears its room's cached active scene.

`integration_tests/pipeline/test_look_queries_e2e.py` pins every scene at zero queries for the
second look and glance, and makes each write above once to prove the next look shows it.
- Who has detected a concealment is read from the instance's `cached_detections`.
  `ConditionInstance.detected_by` runs through the explicit model `ConditionInstanceDetection`,
  which keeps the table Django made for the many-to-many (migration 0156 changes only Django's
  state). Its rows pop the list on `add`, `remove`, `set`, `clear`, an admin inline save and a
  cascade, so a concealed person or worn item costs nothing on a repeat look either.

### The details editor (#5403)

`world/forms/services/details_editor.py` is the one read and write of what a non-primary
persona shows: `read_details_editor`, `edit_details(sheet, *, persona_id, claims, traits=(),
hidden=())`, `editable_persona`, `worn_kit_disguise`, `worn_kit_persona`. A `persona_id` of
None names the persona the worn kit disguise is worn as. A write
changes only what the caller sends: a claim, option or description left out is kept, and one
sent blank is taken back. Only Eyes, Hair and Skin, the body's other features, the character's
markings and body-marking Mage Scars, and what the box already hides can be set. A refusal is a
`DetailsEditError` subclass with a `user_message`. The action is `edit_details_box`
(`actions/definitions/details_box.py`). A kit at the strongest concealment ignores what the
box says.

### Disguise kits worn as personas (#5403)

A character has one `DISGUISE` `CharacterForm` per kit she uses (`CharacterForm.kit_instance`,
unique per character and kit), made by `use_item` (`world/items/services/usage.py`,
`_apply_disguise_kit_effects`). The form names the persona the kit is worn as
(`CharacterForm.persona`, nullable, `SET_NULL`). Several kits may name one persona.
The form's `kit_instance` is the only record of which kit an overlay came from:
`identification_difficulty` reads the kit-quality bonus from
`CharacterFormState.active_fake_overlay.kit_instance`, and the details editor opens on it
(`CharacterFormState` keeps no kit column of its own). A form with no kit is a narrative disguise
and earns no bonus.

- Using a kit linked to a persona switches the character to that persona
  (`set_active_persona`), then lays the kit on. The room is sent one list.
- Using a kit not yet linked links it to the persona worn, unless that is the primary persona,
  which has no box. The kit then lies over the primary face with nothing written, and the web
  opens no editor (`wears_kit_disguise` is false).
- What the kit shows is the persona's: its `DetailsBox`, `PersonaTraitDescriptor` and
  `HiddenFeature` rows. Nothing the player wrote is on the kit, so nothing is lost or carried
  when the kit changes hands: a kit handed to another character starts blank for her (her own
  form for that kit), and the first holder's form and persona stay as they were.
- Staff may point a kit's form at another of its character's personas in the admin.

### Alternate-self services

- `assume_alternate_self(sheet, alt)` — assume an `AlternateSelf` grant. Swaps form
  and/or persona, creates one `ModifierSource` + `CharacterModifier` rows per profile
  effect and `CharacterTechnique` rows per technique, and stores return anchors. Not
  gated by `in_control`. **Strictly-one-active**: raises `AlternateSelfActiveError`
  if a *different* alt-self is already active (assumption over an active one would
  orphan its grants with no revert path) — revert the active one first. The same call
  raises `FormOwnershipError` / `ActivePersonaError` (both `ValueError` subclasses)
  if the alt-self's `form` or `persona` FK points at another sheet (bad seed/admin
  edit — neither FK has a cross-sheet DB guard).
- `revert_alternate_self(sheet)` — restore return anchors and delete the granted
  modifier / technique rows. This is the system entry point (Audere end, talked-down
  reverts): it stays blocked while `not sheet.in_control` and raises `RevertBlockedError`.
  A player's own revert goes through `attempt_revert_form(sheet)` (#4802), in order:
  (1) a character carrying a compulsion rolls its resist check for `REVERT_FORM` and
  changes back only when the roll lets them (an NPC changes back with no roll); a failed
  roll waits before the next try (the next round in a fight, the compulsion's
  `retry_wait_minutes` outside one), and a try inside the wait rolls nothing and says
  when to try again;
  (2) with no compulsion, a `TALKED_DOWN` self Audere brought out
  (`ActiveAlternateSelf.assumed_at_audere`) whose emergence condition is still active
  holds her until she is talked down, raising `RevertBlockedError`. Two things talk her
  down (ruled 2026-11-12, #4887): an ally's rally that lands on the emergence condition (the conditions `rally` action or
  the combat Rally maneuver, both through `record_rally_landed`, set
  `ConditionInstance.rallied`, which lasts the instance's life, unlike its consumed
  `pending_rally_bonus`), after which she changes back while the condition still runs; or her own successful `breakfree`,
  which ends the condition. (3) Otherwise she changes back at once: Charmed, Calm or any
  other `alters_behavior` condition, a self she put on herself, and a self a compulsion
  forced once the compulsion has ended, even while its condition still runs (ruled
  2026-11-01, #4887). A fresh application of the condition is a new, unrallied instance. A
  talked-down self never drops away on its own: Audere's end skips it and the system path
  stays blocked while not in control. A compulsion is cleared by the existing
  `RestoreSenseAction` (`restore_sense`) calm-down action.
- `trigger_transformation(sheet, alt, *, cause, instance_value=1.0)` (in
  `world/forms/services/transformation.py`) — the single seam both non-command
  cause-paths call. Wraps `assume_alternate_self(sheet, alt, instance_value=...)`;
  `cause` is a `TransformationCause` (`COMMAND`, `TECHNIQUE`, `AUDERE`, `MOON`, `TRIGGER`; #5347): the first three are voluntary (`VOLUNTARY_TRANSFORMATION_CAUSES`) and pay the self's `AlternateSelf.assumption_act` through `grant_compromise_resonance` when she was not already wearing it, the other two never pay; and
  `instance_value` is the per-instance multiplier (default `1.0` = no scaling).
  Scales each granted `CharacterModifier.value` by `alt.tuning_value` (the
  per-character baseline; `None`/`1` = neutral) and `instance_value`, divided by
  `SCALE = 10`. The **neutral case** (`tuning_value` is `None`/`1` AND
  `instance_value == 1.0`) short-circuits to the raw `effect.value` — a
  regression guard so existing grants are unchanged. This is how two characters
  sharing a form-template get differently-tuned stat-suites (#1604), and how a
  strong cast / violent onset scales a single assumption.
- `RevertBlockedError(user_message=...)`, the exception surfaced when the system
  revert (`revert_alternate_self`) is blocked. The player path never raises it.
- `AlternateSelfActiveError(user_message=...)` — raised when a different alt-self is
  already active (strictly-one-active).
- `FormOwnershipError(user_message=...)` — raised by `switch_form` on a cross-sheet
  `CharacterForm` FK; surfaced as a safe failure by the actions.

- `AlternateSelf.ultimate_techniques` / `revert_kind` / `emergence_condition` (#4731): an
  alternate self with ultimates is a bond source in the Audere reveal.
  `assume_alternate_self_for_audere(sheet, alt)` runs on the commit of the reveal choice
  (`choose_ultimate` registers it with `transaction.on_commit`), swaps out a different worn
  self or tells her why it cannot, and marks `ActiveAlternateSelf.assumed_at_audere`
  (`assume_alternate_self` and `revert_alternate_self` reset it). `revert_audere_alternate_self(sheet)`
  is called by `end_audere` and `revert_audere_alternate_selves(sheet_ids)` by
  `cleanup_completed_encounter`; both revert only a marked AUTOMATIC self.
  `AlternateSelf.shown_name` is the player-facing name (display name, else persona name,
  else "an alternate self"). See `docs/systems/magic.md` "Audere alternate self".

### Alternate-self actions

Both verbs are thin REGISTRY actions in `actions/definitions/forms.py` so telnet
and the web share the same `action.run()` path:

- `ShiftFormAction` (key `"shift_form"`) — wraps `assume_alternate_self`. Receives
  kwarg `alternate_self_id`; validates the grant belongs to the actor's sheet.
  **Not `in_control`-gated**. Gated instead by `needs = (HasCapability("at_will_shifting", minimum=1),)`:
  only characters holding the seeded `at_will_shifting` capability (effective
  value `>= 1`) may shift at will — a niche escape hatch for characters who can
  shift between forms freely without casting. Everyone else is refused with a clean failure result (never an exception): "You are not able
  to do that." and a reason naming the capability and level. Catches
  `AlternateSelfActiveError`, `ActivePersonaError`, and `FormOwnershipError`
  and surfaces each `user_message` as a failure result — a cross-sheet
  `form`/`persona` FK never propagates uncaught (`Action.run` calls `execute`
  bare, so an uncaught exception would 500 on web).
- `RevertFormAction` (key `"revert_form"`) — wraps `attempt_revert_form` (the player
  path; a refused compulsion roll comes back as the roll line plus "You cannot change
  back."). Catches `RevertBlockedError` (an Audere talked-down self not yet talked down),
  `ActivePersonaError`, `FormOwnershipError`, and `AlternateSelfActiveError` (each →
  `exc.user_message`); the no-active case uses a
  safe constant. Never surfaces `str(exc)` — the viewset maps every failure to a
  safe 400 via `detail.message`.

### Transformation cause-paths (#1604)

Transformation is normally driven by a technique cast or an involuntary trigger,
not by the at-will command above. All three paths converge on the
`trigger_transformation` seam (and thus on `assume_alternate_self`) — the at-will
command routes through it too (`cause=TransformationCause.COMMAND`, default `instance_value=1.0`):

1. **Technique (primary).** A weave/technique carries an `EffectKind.ASSUME_ALTERNATE_SELF`
   pull effect (in `world/magic/models/threads.py`), whose `target_form` FK names
   which `CharacterForm` to assume. At cast resolution (`use_technique` in
   `world/magic/services/techniques.py`), the success band selects a
   `FormCombatProfile` by `depth` (fail → lowest, ordinary success → middle, crit
   → highest) and scales the suite via `instance_value` (fail → `1.0`,
   mid → `1.5`, crit → `2.0`), then calls `trigger_transformation(..., cause=TransformationCause.TECHNIQUE)`.
   The selected `AlternateSelf` grant must already exist for
   `(sheet, form, combat_profile)`; a missing grant is a silent no-op with a
   logged warning.
2. **Involuntary trigger (primary).** A reactive condition (e.g. lycanthropy rage)
   fires `CONDITION_APPLIED` → a `TriggerDefinition` launches a flow → a
   `CALL_SERVICE_FUNCTION` step invokes `flow_trigger_transformation` (registered
   in `flows/service_functions/forms.py`). The wrapper resolves the
   `AlternateSelf` by `(sheet, form__name)` — the trigger author picks the form —
   and calls `trigger_transformation(..., cause=TransformationCause.TRIGGER)`. A resist-check branch
   (`flow_perform_check` → `EVALUATE_EQUALS` on the failure outcome) authors the
   "fail a check to *not* change" journey: the shift is forced only when the
   resist fails. While the rage is active `sheet.in_control` is `False`. The system
   revert (`revert_alternate_self`) still raises `RevertBlockedError`, but the player's
   own revert rolls against the rage's compulsion (see `attempt_revert_form`), so a
   raging character can try to change back and is never simply refused.
3. **At-will command (niche).** `ShiftFormAction` above — only for characters with
   the `at_will_shifting` capability.

The gift-level modulation of the resist check (minor-gift level easing/hardening
the resist) is deferred to #1578 (the specialization engine).

`frontend/src/game/components/FormSwitcher.tsx` mirrors `PersonaSwitcher.tsx`: a
 top-bar control next to the face switcher that shows the active alternate self (or
"True self") and lets the player shift or revert. `frontend/src/game/formQueries.ts`
holds the React Query hooks (`useAlternateSelvesQuery`, `useShiftFormMutation`,
`useRevertFormMutation`) that hit the endpoints above. Revert errors from the action
(e.g. the compulsion roll line ending "You cannot change back.") are surfaced inline.

### Telnet surface

- `form` / `form list` — status hub: shows current alternate self (or true self),
  available alternate selves, and, for a player character carrying a compulsion, the
  line "You are compelled; changing back takes a roll against it."
- `form shift <name or id>` — assume a named alternate self (the usage spells
  "name or id": `<name|id>` reached telnet as `<named>`, #3657 tranche 17).
- `form revert` — revert to the true self.

Implemented in `commands/form.py` as `CmdForm`; routes through
`dispatch_player_action` to the same REGISTRY actions the web uses.

The decoupling of control from the shift and the stacking guard are documented in
[`appearance_and_identity.md`](appearance_and_identity.md).

---

## API Endpoints

### Form Traits
- `GET /api/forms/traits/` - List all form trait definitions with nested options
- `GET /api/forms/traits/{id}/` - Get single trait with options

### Character Forms
- `GET /api/forms/character-forms/` - List forms for current user's characters
- `GET /api/forms/character-forms/{id}/` - Get single form with values
- `GET /api/forms/character-forms/apparent/` - Get apparent form for active character (base + temporaries)

### Details box (#5403, `world/forms/editor_views.py`)

All act on the character named by `X-Character-ID` (else the puppet).

- `GET` / `POST /api/forms/details-box/persona/{persona_id}/` - Read or save what one of the
  character's non-primary personas shows
- `GET` / `POST /api/forms/details-box/kit/` - The same for the persona the worn kit disguise
  is worn as (404 "No kit disguise is worn." when no kit is worn as a persona)
- `GET /api/forms/details-box/kit/worn/` - The persona the worn kit is worn as
  (`persona_id`, `persona_name`; null and blank when there is none)

### Height Bands
- `GET /api/forms/height-bands/` - List CG-selectable height bands with their stored ranges (staff too: the draft accepts no other band); the draft's own `height_bands` carry the ranges for its gender
- `GET /api/forms/height-bands/{id}/` - Get single height band

### Builds
- `GET /api/forms/builds/` - List CG-selectable builds (staff too). Staff passing `?all=true` get every build;
  the staff sheet editor's build picker reads that, since a sheet may hold any build
- `GET /api/forms/builds/{id}/` - Get single build

### Alternate Selves
- `GET /api/forms/alternate-selves/` - List the played character's alternate selves
  (`character_sheet` filter required at the API level; the viewset scopes results to the
  caller's played character). Response is paginated; each entry carries `id`,
  `display_name`, `persona_name`, `form_name`, `has_combat_profile`, `has_techniques`,
  and `is_active`.
- `GET /api/forms/alternate-selves/{id}/` - Get a single alternate self (caller-owned
  via the viewset queryset scoping).
- `POST /api/forms/alternate-selves/shift/` - Assume an alternate self; body is
  `{"alternate_self_id": <id>}`. Dispatches `ShiftFormAction` (key `"shift_form"`)
  through `dispatch_player_action` → `action.run()`. A foreign/unknown id returns 400
  with a uniform safe message (no repertoire leak).
- `POST /api/forms/alternate-selves/{id}/set-portrait/` (#4889) - Pick, upload or remove the
  played character's alternate self's portrait (`media_id` | `image_file` | `clear`, the same
  body and the same upload limit as `POST /api/personas/set-portrait/`). Sets
  `AlternateSelf.thumbnail` and, when the self has a persona, that persona's two portrait fields
  (`sync_persona_portrait`). A staff-authored picture it replaces is never deleted. Another
  player's alternate self is a 404. The list entries also carry `persona_id` and `thumbnail_url`
  (the self's own picture, else its persona's, else the placeholder). A worn self with no
  portrait shows the placeholder, never the character's real face. Staff setting the thumbnail
  in the admin sets the persona's portrait fields too. A self whose persona belongs to another
  character's sheet is refused (`FaceError`), and a self's picture shows only on its own persona.
- `POST /api/forms/alternate-selves/revert/` - Revert the active alternate self.
  Dispatches `RevertFormAction` (key `"revert_form"`) through the same action seam.
  Returns the compulsion roll line when a compulsion makes it a roll (400 with the
  line when the roll fails).

All endpoints require `IsAuthenticated`.

---

## Integration Points

- **Species System** (`world.species`): `SpeciesFormTrait` links species to available traits/options, controlling what appears in CG.
- **Character Sheets** (`world.character_sheets`): `CharacterSheet.true_height_inches` and `CharacterSheet.build` provide base values for apparent height/build calculations.

---

## Admin

All models registered with appropriate filters, search, and inline editing:

- **`HeightBandAdmin`** - List-editable sort order, CG selectability, and hide_build flag.
- **`BuildAdmin`** - List-editable weight factor and CG selectability.
- **`FormTraitAdmin`** - Inline `FormTraitOptionInline` for managing options.
- **`FormTraitOptionAdmin`** - Custom changelist template with grouped display by trait. List-editable height modifier.
- **The colour field** (#5241) - on both of those, `color_hex` is a short text input with a
  browser colour picker beside it (`SwatchFieldMixin`, `admin/js/swatch_widget.js`). The
  field stays text because an option that is not a colour leaves it blank, and a colour
  input can never be blank; the picker has no name and only writes into the text input.
- **`SpeciesFormTraitAdmin`** - Custom form that filters `allowed_options` to only show options matching the selected trait. Uses `filter_horizontal` for option selection.
- **`CharacterFormAdmin`** - Inline `CharacterFormValueInline` with autocomplete fields.
- **`CharacterFormStateAdmin`** - Simple list of character-to-active-form mappings.
- **`TemporaryFormChangeAdmin`** - Filtered by source type and duration type.
- **`DetailsBoxAdmin`** (#5403) - Edit only (`world.admin_utils.EditOnlyAdmin`: no add, no
  delete), with `HiddenFeature` inline, so staff can correct what a player wrote. Staff can
  delete any inline row; nothing deletes a row whose target was deleted by itself.
- **`PersonaTraitDescriptorAdmin`** (#5403) - Staff correct a persona's value or words.
- **`LookOutcomeAwardAdmin`** (#5403) - The chance per hidden detail for each outcome. The
  Required content row `look-outcome-awards` reports an empty table.

---

## Striking features (#3739, #5283)

A **feature** is any trait row or any marking, species-required markers included. A
**striking feature** is a feature that is Alluring, Menacing or Majestic. It is not a row
of its own (ADR-5283): it is one `CharacterModifier` of `STRIKING_FEATURE_VALUE` (2) on the
`allure`, `menace` or `majesty` target, whose `ModifierSource` names the feature
(`feature_trait` or `feature_marking`). One feature can hold each quality once.

- **The three qualities** are `world.forms.constants.StrikingQuality`. Each value is the
  name of its modifier target and each label is the word a player reads. Nothing is authored
  for a quality. `services.striking.quality_targets()` finds the targets by name without
  regard to case (production spells one "Majesty") among the active ones, preferring the
  `roll_modifier` category; a quality whose target is missing is not offered. The Required
  content row `forms.striking_quality_targets` reports a missing one.
- **The write seam** is `services.striking.add_striking_feature(sheet, *, quality, trait=None,
  marking=None)`. It refuses a quality the character already has on that feature
  (`StrikingFeatureHeldError`), a row naming both or neither kind of feature, and a quality
  with no target. Character creation calls it at finalize, once for each of the draft's rows.
  Nothing adds or removes one after creation yet.
- **The sheet's lines** are `services.striking.striking_features(sheet, *,
  visible_only=False, lasting_only=False)`: one `StrikingFeatureLine` per feature (`feature`, `qualities`), the
  qualities in the page's order. A marking is named with its place, "Burn scar (face)"
  (`marking_feature_label`). The sheet returns them as `appearance.striking_features`. The
  owner and staff read every one. Anyone else reads only the lasting ones (`lasting_only`):
  no marking, covered or bare, and no trait with a spot on the body (#5403, ADR-5403-F,
  which replaces #5283's uncovered markings). A page that does not reveal who the character
  is lists none.
- **A covered marking gives nothing.** `mechanics.services.visible_feature_modifiers` drops
  a modifier whose source names a marking while the worn layers cover that marking's region.
  A trait has no covering rule.
- **The bonus is flat.** It is added as a recognized non-distinction source, like an
  achievement's bonus: no amplification, no rank size table.
- **Who reads the feature's name.** The sheet's Bonuses band names the feature as the source
  ("Eye Color", "Burn scar") to the owner and staff. Anyone else shown the band, and every
  roll's modifier line, reads "Striking feature" (`mechanics.constants.FEATURE_SOURCE_LABEL`).
  The modifier list endpoint is the character's own player's and staff's.

In character creation a striking feature is a row of `DraftStrikingFeature`; see
[character_creation.md](character_creation.md), "Striking features". Holding one keeps a
**trait's description**: `PersonaTraitDescriptor` is written at finalize only for a trait
that holds a striking feature; a marking's own name and description were always free and
are unaffected.

A striking feature opens no colors (#5605, ADR-5605). Until #5605 it widened its trait's
palette to every option the trait carries, the Uncanny option (then named Unnatural)
included. A character's colors now come only from the species list and the parents
(`world.roster.services.heredity.allowed_trait_options`; see
[kinship.md](kinship.md)), and an Uncanny color is reached only from a parent who has
that option recorded.

### How a described trait reads (#5283)

A trait's description never replaces its value. `world.forms.types.described_value(value,
description)` gives "Grey (grey as a winter sea)", or the value alone with no description,
and every reader composes through it: `PresentedTrait.display` (the look and telnet's
`item_data`), the sheet's `appearance.form_traits` and the waiting sheet. A disguise that
hides descriptions still shows the value alone. Until #5283 the description was shown in
place of the value.

### Colour swatches (#5241)

A colour option carries `FormTraitOption.color_hex`, and the Appearance stage draws each
colour trait (`TraitType.COLOR`) as a strip of swatches in those colours, the chosen
colour's name printed beside the trait's name. An option with a blank value (Prismatic,
Multihued, Mismatched, Mottled, or one staff have not set) is drawn striped. A first pass
of values lives in `world/forms/swatches.py` (`DEFAULT_SWATCHES`): the sample seed uses it
when it creates an option, and migration `swatch_colour_fill` wrote the same values onto
the 62 single-colour options production held, only where the value was blank. Staff own
the values from there.

`FormTrait.unnatural_option` is the option that stands for a color the species does
not normally have. Players read the word "Uncanny" for it (owner ruling 2026-12-19,
#5611); the field keeps its name. It has the same honest-under-concealment shape as
`composite_option` ("multihued", "mismatched"). The sample seed puts it on hair color,
eye color and skin tone; no trait on production had one set on 2026-12-20, so staff
author the option and record it on a parent before any character there can have such a
color.

### Natural coloring: exact shades, a second color, Uncanny colors (#5611, ADR-5611)

A color feature's value says more than its option. Character creation lets a player give
a hair, eye or skin color an exact shade, a second color with a place for it, and, for a
color the species does not normally have, a name and a few words of their own. That is
the character's **natural coloring**, kept apart from what a dye does in play.

**Where it is kept.** A plain pick is the option alone. A feature of one color with an
exact shade has one `NaturalColor` row on its `CharacterFormValue`. A feature with a
pattern has two rows (the base, then the second color), the second row's `pattern`
names where it sits, and the value is stored on the trait's `composite_option`
(Multihued hair, Mismatched eyes), so a viewer who cannot make out the detail still
reads one true word. No cosmetic edit writes or deletes these rows:
`change_appearance` replaces `option` or lays `FormValueComponent` rows over the value,
and `reset_trait_to_natural` puts `option` back on `natural_option` and deletes the
components, which brings the whole natural coloring back. The rows are written only by
`services.coloring.set_natural_coloring`, which character creation's finalize calls
through `sheet_writers.set_true_form_values(sheet, selections, colorings)`.

**What a value reads as.** `services.coloring.value_look(value)` gives a `ValueLook`
(`plain`, `described`, `pattern`, `colors`, `eye`) and is the one reader: the appearance
resolver, the sheet's `appearance.form_traits` and telnet's `sheet` all go through it.

| The body shows | It reads |
|---|---|
| A blend made in play (components on the composite option, #2632) | the components joined by hyphens: "Auburn-Blonde-Green" |
| The natural coloring (`natural_colors_showing`: `option` is `natural_option`, the rows agree with it, and a pattern has no components over it) | `colors.coloring_words`: "Auburn, deep", "Auburn, deep, with light blonde streaks", "Deep auburn over pale blonde", "Green (left), grey (right)", "Teal (sea-glass)". Two-tone and an eye each are two colors side by side, so both read shade first; in the other patterns the second color is a detail of the first |
| Anything else (a plain pick, a dye over the natural color) | the option's name |

`plain` leaves the player's description out and `described` keeps it; a disguise that
hides descriptions (`ConcealmentLevel.DESCRIPTOR`) shows `plain`, so the shade and the
pattern stay and "(sea-glass)" goes. `colors` is each color as `#rrggbb` for a page to
draw, and `eye` says the feature is an eye (`EYE_TRAIT_NAMES`), drawn with a pupil. The
sheet sends `plain` too, for the sentence at its head (#6286).

**How an exact color gets its name** (`world/forms/colors.py`, pure functions with no
database). A listed color has five shades: pale, light, as listed, deep, dark
(`shade_of`). A color off the wheel is named by where it falls
(`services.coloring.resolve_exact_color`):

- Within `CLOSE_DISTANCE` (26) of a listed color the character is allowed, it is that
  color, with the shade word for how it differs (`near_shade`). The nearest allowed
  color wins.
- Close only to listed colors the character is not allowed, it is refused
  (`ColorNotAllowedError`, "Invalid color for current heritage."): it is another
  line's color.
- Close to no listed color, it is stored on the trait's `unnatural_option` when the
  character is allowed that option, and refused otherwise. Such a color is named by one
  of sixteen **color bands** (`ColorBand`: Black, Gray, White, Red, Auburn, Pink, Brown,
  Copper, Blonde, Hazel, Amber, Green, Teal, Blue, Violet, Magenta; `band_of`), so the
  name always matches the color, and it alone keeps a player's description.

The shade word is stored on the row, never worked out again from the color, so a
reworded band or a retuned listed color changes no character's words.

**Patterns.** `ColorPattern` has Streaks, Tips, Roots and Two-tone for hair, and
Heterochromatic Irises (an eye of each color), Colored Pupil Rings and Colored Flecks for
eyes; `COLOR_PATTERNS_BY_TRAIT` maps them by `FormTrait.name` (`hair_color`, `eye_color`)
with the place each color takes and the name of the choice that is no pattern ("Single
Colored", "Standard Eyes"). The wording a player reads in the Customize panel is the
owner's (2026-12-21).
Skin tone has none: freckles and the like are markings. A pattern is offered only to a
character allowed the trait's composite option (`offered_patterns`). Each color of a
pattern is a single color: a listed one, or an Uncanny one with its exact color, never
the composite option itself (`resolve_listed_color(..., one_color=True)`).
`services.coloring.look_of(trait, parts, pattern)` builds the `ValueLook` of a coloring
for a finished value and for a draft alike.

In character creation the choices live on `DraftColoring` and are set through
`/api/character-creation/draft-colorings/`; see
[character_creation.md](character_creation.md), "Colors with a shade, a pattern or an
Uncanny color".

**A bonus travels with visibility.** `mechanics.services.get_modifier_breakdown`
drops a modifier whose `CharacterDistinction` names a `FormMarking` while the
worn layers cover that marking's region (`items.services.appearance.covered_regions`,
zero queries). The scar that makes you menacing does nothing under a sleeve.
Trait features have no covering rule today — nothing in the form layer conceals a
trait row, and descriptor concealment hides the player's *words* about a trait,
never the trait itself — so that is the seam a future covering rule extends.
