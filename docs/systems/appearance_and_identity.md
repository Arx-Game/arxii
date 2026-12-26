# Appearance & Identity Architecture

> Cross-cutting architecture that unifies **who a character is known as** (Persona),
> **what their body actually is** (Form), **what they're projecting over it**
> (disguise/illusion), and **what their canonical body is** (true form + natural
> baseline). Per-system mechanics live in [`forms.md`](forms.md) (form trait
> machinery), [`scenes.md`](scenes.md) (Persona, scene recording), and
> [`character_sheets.md`](character_sheets.md) (the source-of-truth anchor). This doc
> is the layer that says how those compose.

> **Status:** design — captured 2026-06-15 from a long design conversation. The
> implementation lands in slices (see *Decomposition*); slice 1 is the only one fully
> scoped here. Builds on **#1044** (active-persona resolution — merged), which made
> `active_persona_for_sheet` the canonical "which face right now."

## Tenets it inherits (already canon — do not duplicate, reference)

From [`docs/roadmap/design-tenets.md`](../roadmap/design-tenets.md):

- **Players are always aware when another player can see their RP** (tenet). The
  concealment floor here is **OOC presence disclosure** — you can hide *who* you are
  and *what you look like* (an invisibility effect may hide your traits), never *that
  you are present*: a concealed/invisible presence still surfaces an OOC tell ("an
  invisible presence is here"). "Watch a scene without participating" = enter as a
  separate persona.
- **IC-meaningful state FKs to Persona, not AccountDB** — descriptors, reputation,
  and identity all hang off Persona (the IC layer), never the account (the OOC
  player).
- **Per-PC visibility; UI displays are by persona, never by account** — rendering is
  scoped to what the *viewer's* persona would know.

One **new** cross-cutting tenet this work proposes adding to that corpus:

- **Named faces are public; concealment is opt-in.** A persona with a public name is
  shown by name to *everyone*, familiar or not (accessibility of RP). Obfuscation is
  something a player *does* (a mask, a disguise, an anonymous throwaway persona) — it
  is never the default state of being unknown. (Classic MUD name-scrambling
  conflates "I don't know you" with "you're hidden"; we reject that.)

## The core model: four independent questions

The system must always be able to answer these **separately** — the bugs all come
from collapsing two of them together:

| # | Question | Layer | Real? | Changed by | Reverts / reveals to |
|---|----------|-------|-------|-----------|----------------------|
| 1 | Who are they **known as**? | **Persona** | — (identity) | switching persona | — |
| 2 | What is their body **actually, now**? | **Current real form** | **REAL** | shapeshift | the return point (true form) |
| 3 | What are they **projecting** over it? | **Fake overlay** | **FAKE** | disguise / illusion | the current real form, when pierced |
| 4 | What's their **canonical / natural** body? | **True form + natural baseline** | **REAL** | nothing (it's the anchor) | — |

Form and Persona are **orthogonal axes** — proven by the worked examples: a con
artist changes persona with an *identical* body; a curse changes the body and
*suppresses* the persona. Neither can be derived from the other.

## Layer 1 — Persona (identity, social)

- Existing `Persona` (`world/scenes`): `PRIMARY` / `ESTABLISHED` / `TEMPORARY`,
  `is_fake_name`, plus prestige/fame fields (reputation is **per-persona** — a
  criminal alt's infamy never touches the primary).
- **Creation flow (#1127).** PRIMARY is minted once at character creation; everything else goes
  through the designed, validated services `scenes.services.create_persona` (durable ESTABLISHED,
  capped by `settings.MAX_ESTABLISHED_PERSONAS_PER_SHEET`, staff bypass) and `create_mask` (a
  TEMPORARY anonymous mask, optionally applying a #1110 disguise overlay and switching the worn
  face). Faces: telnet `persona create <name>` / `persona mask <name>` and the web
  `PersonaViewSet` `create-established` / `create-mask` actions. The raw `ModelViewSet` create was
  removed — these are the only creation surfaces. A name the sheet already uses is refused with a
  sentence (`PersonaCreationError`). They create the persona and **nothing else**, so
  the *Privacy invariant* below holds structurally (no descriptor is ever copied from a sibling).
- **Guise Sheet — the cover's own bio (#1270).** An established/cover persona carries its OWN
  fabricated bio (`Persona.profile → character_sheets.Profile`: concept / quote / personality /
  background) so the *absence* of a bio doesn't instantly out it as fake; the sheet's `true_profile`
  stays the real face's bio (presented by PRIMARY). `scenes.services.set_persona_profile` is the
  **sole mutator** (PRIMARY rejected; narrative text only — **lineage stays display-only**, every
  *mechanical* lineage read pinned to `true_profile` via the sheet's forwarding properties).
  Authored on telnet via `persona profile <name> [concept=… quote=… personality=… background=…]`
  and on the web (#1682) via `POST /api/personas/set-profile/` (`PersonaViewSet.set_profile` —
  ownership-gated like set-active; absent fields stay untouched, blank fields clear), reached
  from the persona switcher's "Edit guise sheet…" dialog (`GuiseSheetDialog`, prefilled from
  the `guise_*` read fields now on `PersonaSerializer`). The web profile serializer renders the
  *presented* face's profile cover-aware (slices 1–3), so a guise authored anywhere shows
  correctly. (Telnet `@sheet` is self/staff-only, so a non-privileged viewer never sees
  another's cover there; the `<cover> (<real>)` reveal is a web-profile concern.)
- **Officially dead (#4396; a card's door since #4856).** A character may start as someone the world believes dead:
  the Final Touches door, shown only to a draft holding a card with a worn
  `scenes.DistinctionPersonaGrant` (Presumed Dead), writes `draft_data.officially_dead` (`face_name` plus the guise
  texts), and finalize (`character_creation.services._write_officially_dead`) mints an
  ESTABLISHED face through `create_persona`, gives it the guise through
  `set_persona_profile`, wears it (`set_active_persona`) and sets `believed_deceased` on the
  PRIMARY and on the kin node the kinship bind made (`record_public_belief`). The face is a
  named alt: its link to the true face is discovered, never seen through.
  `PersonaSerializer` reads `believed_deceased` back. A hidden persona grant (Shady Alter
  Ego) mints a second ESTABLISHED face the same way from `draft_data.alter_ego`, unworn, no
  one believed dead (`_write_alter_ego`).
- **Named/public personas** (PRIMARY, ESTABLISHED) render **by name to everyone** —
  the accessibility guarantee.
- **Anonymous personas** (`is_fake_name`, typically TEMPORARY — the mask) render as a
  composed **sdesc** ("a man in a stag mask") until discovered.
- **No list ties a mask or a named alter ego to its character for a stranger** (#4888,
  #5403). One function decides it, `identity_revealed_to_viewer`: a PRIMARY face is linked
  for everyone; any other face only for its own character and staff, and a mask also for a
  viewer whose `PersonaDiscovery` rows lead from that mask to the character's PRIMARY face
  (since #5337 a sight reveals nothing here). A link between two masks, or between a mask and
  a named alter ego, says they are one figure and not who that figure is, so on its own it
  clears nobody; `look` still names the linked face in parentheses.
  `PersonaSerializer` (the scene detail's `personas` and `/api/personas/`) also sends the
  link to the account that plays the character, and sends null `character_sheet` and
  `roster_entry` to everyone else. The scene list's `participants` send a null
  `roster_entry` the same way, and the scene feed a null `endorsee_sheet_id` and null
  dramatic moment tag sheet ids, so the entry and style endorsement buttons are absent on
  such a face's pose. A named alter ego's `PersonaDiscovery` does not yet link it here:
  `identity_revealed_to_viewer` reads discoveries for masks only. The persona rows carry no consent setting of the character
  (#5412). The scene's GM also gets the link, but only in the scene detail
  (`GET /api/scenes/<id>/`, which passes the scene in context and is what the GM panels
  read); on `/api/personas/?scene=` a GM is treated like any other viewer. That list names the
  speakers of a scene only to a viewer who may read the scene (#5034).
  `/api/personas/?character_sheet=` / `?character=` return anything but the PRIMARY face
  only to the character's player and staff. The scene's `persona_positions` place only the face a character presents
  now, so a mask never shares a square with the face behind it. Combat's roster applies the
  same rule to `character_sheet_id` (#4802), and the combat map matches bystanders by
  `persona_id`.
- **A face has its own description and portrait (#4033, #4889).** A player writes a
  description (`Persona.description`, one text, no history, 4000 characters) and picks or
  uploads a portrait for each of her masks, and a portrait for each alternate self
  (`world.scenes.face_services`). The reveal rule picks the prose: a viewer who has not seen
  through the face reads `mask_description(persona)` where the real description used to be
  hidden, in `look` (`CharacterState.get_display_desc`),
  and the worn items and markings stay appended; a viewer who has seen through it, the owner
  and staff read the real one. A mask with no description shows only its short line. The
  portrait is one picture everywhere: a pick is stored as a private copy under the opaque
  `faces/` Cloudinary folder (no player or character number in its URL, no gallery owner, no
  media id in any payload) and counts against the player's storage; `persona_face_url` (poses,
  combat and battle rows, the persona list) and `resolve_thumbnail` (room state, the owner's and
  staff's persona entries on the sheet; it skips a PRIMARY face's own picture while an alternate self is worn) both end in `placeholder_portrait_url()` for a face that hides the real one
  and has no picture: staff's `FacePlaceholderConfig.placeholder`, else a built-in grey
  silhouette, never a letter and never the real face. A worn alternate self hides the real
  face the same way, and its picture reaches only the face presented now, and only a mask it is tied to (a true
  face presented over a worn self tied to a mask shows the placeholder). A kit disguise over the
  true face hides its picture the same way, in every list (#5403). It also withholds the
  written description from everyone but the character and staff in `look` and `glance`
  (`kit_hides_written_description`); the text is kept and reads again once the kit comes off.
  No discovery lifts this, since a kit with no mask under it hides no name. The room list reads the face worn now (`BaseState.presented_persona()`), not the one a
  room's persistent state was built with, so a mask switch reaches its persona id and portrait.

- **A roster page is a persona's page and a mask changes nothing on it (#5403, ADR-5403-F).**
  The character page, its sheet payload and the roster entry show the primary persona to
  everyone but the owner and staff, whatever is worn, and leave off what only the body as it is
  now could say (`docs/systems/character_sheets.md`). A masked person in a room opens the
  mask's look card and has no link to a character page (`roster_page_entry_id`). Only the
  primary persona has a page.
- **Two kinds of secret**, both driving mystery loops:
  - **Hidden link** between two *public* faces (Bob *is* Robert) — the protected
    unit; discovered via `PersonaDiscovery` / investigation. Showing each public
    face freely never leaks the link.
  - **Hidden face** — a deliberately anonymous presentation; the name beneath is
    discovered through play.
- **Descriptor overlay** — the per-trait flavor string, scoped **`(Persona × FormTrait)`**
  (e.g. red hair rendered "Rusty Auburn" as Bob, "Crimson" as Robert). This is the
  **privacy-bearing layer**: distinctive, identifying, and therefore **never
  auto-attached across personas** (see *Privacy invariant*). It is *not* on the form
  value — one shared form must be able to carry different descriptors per persona.
- Active face resolves via `active_persona_for_sheet` (**#1044**).
- **Switching the active face** flows through `SetActivePersonaAction` (key
  `"set_active_persona"`, `actions/definitions/personas.py`, **#1347**) — a REGISTRY
  action with `target_type=SELF` and kwarg `persona_id`. Both the web
  (`PersonaViewSet.set_active`) and telnet (`CmdPersona`,
  `commands/persona.py`) route through `dispatch_player_action` → `action.run()`;
  `world.scenes.services.set_active_persona` remains the sole mutator underneath.
  It sends the room its list again, built for each viewer, so a switch, a new mask and an
  alternate-self swap all reach the others without a reload (#5403). The list is sent
  after the change commits (`broadcast_room_state_after_commit`), so a change that rolls
  back sends nothing. A swap from one alternate self to another sends one list, of the
  last face (`single_room_list`), never the face between the two. `edit_details` sends the
  list too when the face edited is the one worn (the persona or the kit).
  Bare `persona`/`persona list` on telnet renders the caller's own personas and marks
  the active one; `persona <name>` triggers the switch.
  **Scope boundary:** the pose/sdesc read-path (`record_interaction` /
  `_characters_to_active_personas`) is **not** changed here — making poses reflect the
  presented persona (with privacy/discovery/freeze) is **#1109**'s scope.
- **Web surface** (`world/forms/views.py:AlternateSelfViewSet`,
  `frontend/src/game/components/FormSwitcher.tsx`, #1111 slice 4) —
  `GET /api/forms/alternate-selves/` lists caller-owned alternate selves with an
  `is_active` flag; `POST /api/forms/alternate-selves/shift/` and `revert/` dispatch
  `ShiftFormAction` / `RevertFormAction` through `dispatch_player_action`. The
  top-bar `FormSwitcher` mirrors `PersonaSwitcher` and surfaces revert errors
  returned by the action.
- **Telnet `form` namespace** (`commands/form.py`, #1111 slice 4) — `form list` shows
  the active alternate self, the available alternate selves, and whether revert is
  blocked; `form shift <name or id>` triggers `ShiftFormAction`; `form revert` triggers
  `RevertFormAction`. All dispatch through `dispatch_player_action`, converging with
  the web form dispatcher on the same action seam.

## Layer 2 — Form (physical body, REAL)

- Normalized traits via `FormTrait` / `FormTraitOption` / `CharacterForm` /
  `CharacterFormValue` (`world/forms`). `TraitType` is `COLOR` / `STYLE`.
- **Body markings (BUILT, #2985):** `FormMarking` rows on the form — tattoos, scars,
  brands, birthmarks, runes, each on a `BodyRegion`. Anchored on the FORM (not the
  sheet) precisely so this document's composition holds: a worn fake overlay
  presents the overlay form's markings and covers the true form's (identifying marks
  are what a disguise exists to hide). A look that finds a covered marking reads it
  beside the kit's, a best result reads every one, and clothing still covers what it
  covers (#5403). Owner/staff ground truth reads the real form. Concealment rides #2846's
  skin-coverage predicate (`covered_regions`); Reveal/Cover manage a `revealed_at`
  state whose clearing path is dressing over the region. Write seam: `grant_marking`
  (CG `DraftMarking` materialization, GM grant, future combat/soulfray scar writers).
- **Three real anchors, not one:**
  - `current_real_form` — what the body is right now (= true form unless shapeshifted).
  - `true_form` — the **shapeshift return point**: the current real *human* body
    *including* accumulated cosmetics (blue-dyed hair, etc.).
  - `natural baseline` — the **origin/genetic** values per mutable trait (the brown
    hair under the dye). The "wash it out / reset to natural" target. *Distinct from
    the return point.*
- **Cosmetic change** (the common case — hair dye, makeup, restyling) = a **real,
  in-place edit** of `current_real_form`'s *mutable* traits. There is no concealment
  and nothing to "see through" — her hair simply *is* blue now. It updates the
  baseline a later disguise overlays on / a shapeshift returns to.
  - Requires a **mutability tag** on traits: cosmetically self-editable (hair
    color/style, makeup) vs fixed (height, base build, species markers — magic only).
  - Requires a **change log** (when, which persona/player, from→to, optional note) +
    the persisted **natural value** — so a *roster handoff* doesn't lose "what was it
    originally," and "let's wash it out" has an answer.
- **Shapeshift** = swap `current_real_form` to a different **real** form (`FormType.ALTERNATE`),
  with a **return point** (true form). Dimensions:
  - **Voluntary vs involuntary** — Lily's controlled wolf-out (self-toggled,
    self-revertible, persona intact) vs a rage/curse (triggered, self-revert blocked,
    reverts only when an external `revert_gate` clears).
  - **Duration** — reuse `DurationType` (`SCENE` / `GAME_TIME` "until the full moon" /
    `REAL_TIME` / `UNTIL_REMOVED`) + `expires_at`. Permanent = no expiry.
  - **Persona-suppression** is a property of the *instance*, not of shapeshifting —
    a flag/state ("in control" vs "not herself"), identity unchanged.
  - **Combat profile** — a battle form / dragon carries mechanical stats. The form
    record is the shared anchor; the combat profile is the **senior dev's** side
    hanging off it.
- **Available-forms repertoire** — which forms a character *can* take (innate
  werewolf, learned dragon shape), gated by species/magic. `SpeciesFormTrait` is a
  start; the "forms I can become" set is its own thing.

## Layer 3 — Fake overlay (disguise / illusion, FAKE)

- A layer painted **over** `current_real_form`; the real form is unchanged beneath,
  and the overlay carries **reveal metadata**:
  - **Mundane disguise** (wig, dye-to-deceive, fake horns) → defeated by
    perception/inspection.
  - **Magical illusion** → defeated by dispel / see-magic.
  - Pierce it → the viewer sees `current_real_form`.
- **Cosmetic vs disguise is structural, not physical** — same hair dye in-fiction.
  The distinguisher is **whether a different real form is being preserved underneath
  to hide.** Cosmetic edits reality (no hidden truth); disguise overlays over a
  preserved, hidden reality. Two player actions: "change my appearance" vs "apply a
  disguise."
- **Stacking** (open decision) — disguise over a shapeshift, illusion over a disguise.
  Decide single-slot vs an ordered stack pierced layer-by-layer.
- Descriptors can attach to overlays too (a disguise has its own flavor).

## Layer 4 — True form & natural baseline (the anchors)

Covered in Layer 2's "three real anchors." The key non-collapse: **natural baseline
(origin) ≠ true form (return point)** — washing out dye returns to *natural*;
reverting a shapeshift returns to the *current real* (cosmetics included).

## Alternate-self lifecycle (slice 4)

The alternate-self (shapeshift / cover-identity) seam is intentionally decoupled:
**control is independent of the shift**.

- **Assumption** — `world.forms.services.assume_alternate_self(sheet, alt)` swaps the
  form and/or persona facets, creates the stat-suite (`ModifierSource` +
  `CharacterModifier`) and ability-suite (`CharacterTechnique` rows tagged to that
  source), and records return anchors on `ActiveAlternateSelf`. Assumption is **not**
  gated by `in_control`; forced/inadvertent shifts (moon madness, rage) are the point.
- **`CharacterSheet.in_control`** — a `@cached_property` derived from active conditions
  whose `ConditionCategory.alters_behavior` is True (rage / possession / charm /
  mind-control). It is **not** a stored flag and not a per-status name lookup.
- **Revert** — `world.forms.services.revert_alternate_self(sheet)` restores the captured
  form/persona anchors and deletes the granted modifier + technique rows. `revert_alternate_self`
  is the system path (Audere end, TALKED_DOWN) and stays **blocked** while
  `not sheet.in_control` (`RevertBlockedError`). A player reverts through
  `attempt_revert_form`: a compulsion rolls its `REVERT_FORM` resist check; with none, a
  `TALKED_DOWN` self Audere brought out is refused while its `emergence_condition` holds
  her and nobody has talked her down (an ally's rally, or her own break-free); anyone else
  reverts freely, a character whose compulsion has ended included (#4887). Assumption is
  never blocked.
- **Removing an `alters_behavior` condition does NOT auto-revert the form.** It
  re-derives `in_control=True`, which unblocks a later self-revert. The form persists
  after the condition clears. The canonical instance is the fury `Berserk` condition,
  seeded with a `Control` category carrying `alters_behavior=True`; it is cleared by
  the existing `RestoreSenseAction` (`restore_sense`) calm-down action.

## Player-facing action seam

The two alternate-self verbs are real `actions.base.Action`s on the shared
`action.run()` seam (ADR-0001):

- **`ShiftFormAction`** (`actions/definitions/forms.py`, key `"shift_form"`) —
  assumes an `AlternateSelf` owned by the actor's sheet. `target_type=SELF`, kwarg
  `alternate_self_id`. **Not gated by `in_control`**; forced/inadvertent shifts
  (moon madness, rage) use the same path. A foreign or unknown id returns a
  uniform failure message to avoid leaking repertoire information.
- **`RevertFormAction`** (`actions/definitions/forms.py`, key `"revert_form"`) —
  reverts the active alternate self. `target_type=SELF`, no kwargs. Calls
  `attempt_revert_form` (compulsion roll, talked-down block, or free revert) and surfaces
  a refusal as a failure `ActionResult`. No active alt-self also returns a failure result.

Both wrap `world.forms.services.assume_alternate_self` / `revert_alternate_self`;
  telnet and the web dispatcher converge on the same action path.

Service details and the stacking guard (permanently-known techniques are not
overwritten) live in [`forms.md`](forms.md).

## The single render composition

There is **one** resolution, used by telnet **and** web (built in #5403, ADR-5403-A). A
persona claims and one resolver shows: `world/forms/services/appearance.py`
(`resolve_appearance`; the functions are listed in [`forms.md`](forms.md)). For a viewer **V**:

1. A worn kit disguise lays over the persona being worn and over no other persona, and the
   persona lays over the body. A kit is worn as one persona and shows that persona's box; it
   brings only its concealment level (`forms.md`, "Disguise kits worn as personas").
2. The primary persona reads the character sheet and the body. Any other persona reads only its
   own `DetailsBox` and `PersonaTraitDescriptor` rows, and a line it never filled reads `???`.
3. A physical feature shows on every persona unless the persona says how it hides it, or
   clothing covers it. A shapeshift's or temporary change's value shows wherever the persona
   claims nothing.
4. **V reads a real value only where V's `AppearanceReveal` asks for it.** The reveal comes from
   a stored look roll, a cast sight, or being the owner or staff
   (`world/forms/services/looks.py`). A glance never rolls.
5. The **name** is a separate rule: a public persona renders by name, an anonymous one by a
   composed sdesc, and only a `PersonaDiscovery` row gives V the real identity (per viewer). The
   producers are the `PERSONA_LINK` clue kind (#2120) and a study for identity (#1107, #5423). Seeing
   through a detail with a look never names the character (ADR-0033).
6. V is **always told a presence is there**: a concealed or invisible presence surfaces an OOC
   marker ("an invisible presence is here") and never silence.

**Look and glance (#5403).** `LookAction` and `GlanceAction`
(`actions/definitions/perception.py`) read a character as parts: the details box, the
Oddities, a Health line, the markings and visible worn items, and for a look the description
the player wrote, the aura, Mage Scar readings and perk lines
(`flows/object_states/character_look.py`). A persona id is answered only for the persona the
target wears now, unless the viewer is that character, is staff, or has discovered the link.

**Truth query** (the owner, staff, and game mechanics) reads the real body through
`real_traits` / `real_claims`.

## The persona menu

Right-clicking a persona on the web asks the server for the menu
(`GET /api/actions/characters/<id>/personas/<pid>/menu/`, `actions.persona_menu.build_persona_menu`).
The server composes it and the client only draws it.

- Most items take their availability from the action's `check_availability()`. The menu works out
  Look, Treat, Mute and Block itself, and leaves out items that a block, mute or consent setting
  closes.
- When Look is unavailable (the target is concealed, elsewhere, or the face named is not the one
  worn), the menu has the same shape as for a person who is not there. Listing Challenge or a
  scene action would tell the viewer that the person is nearby.
- For your own persona it holds Look only. Which social actions a target's settings remove is in
  [consent.md](consent.md).

## Visibility, accessibility & attribution rules

- **Named public faces are shown to all** (PC *and* named NPC) — accessibility. The
  divide is **named/public vs unnamed/faceless**, not PC vs NPC. ("If it has a name,
  you can talk to it" is the new-player signal.)
- **sdesc is triggered by concealment, never by unfamiliarity.** The composing
  machinery exists; only its trigger changes.
- **NPC/world deed attribution is probabilistic** — whether a faceless NPC / the
  world pins a deed on your persona is a *chance*, not automatic (deniability, and the
  humour of a deed misattributed). This is the existing **room-traffic / deed-spreading**
  system; the appearance layer only supplies *which persona acted*.
- **Presence is always disclosed to the player** (hard tenet). An invisibility effect
  may hide traits but never bare presence (an OOC "invisible presence is here" tell).
  Undisclosed lurking / scry-from-a-distance → redesign to surface presence, or use a
  separate persona.
- **Recorded scenes freeze the presented persona.** A logged scene where Robert acted
  stores *Robert* forever — never re-resolved to Bob later, or it retroactively outs
  people. (Scene/interaction records already carry `persona_ids`.)

## Real vs fake — the truth ledger

- `current_real_form` is **REAL** — a shapeshift genuinely *is* the toad; there is
  nothing "underneath" to see through; it has a return point.
- `fake_overlay` is **FAKE** — pierceable, real form beneath.
- **True-seeing ≠ pierce-a-fake.** Revealing "this dragon is actually Lily" reads the
  shapeshift's `return_form`/persona link — a different reveal verb than dispelling an
  illusion. Both exist; don't conflate them.

## Privacy invariant (the whole guarantee, in one rule)

> A descriptor is authored **independently per persona** and **never auto-attaches**
> from another persona of the same character — blank by default, no "copy from my
> real face" pre-fill, no template that carries it over. Deliberate reuse (a chosen
> tell) is allowed; accidental/default reuse is structurally impossible.

Outing-by-descriptor happens *only* when one distinctive string appears on two
personas of the same character. Search is fine (a search for "crimson" surfacing many
crimson-haired people is the feature working). The single failure mode is accidental
cross-persona sameness — and the invariant above makes it impossible. It is **testable
as one assertion**: creating a persona/disguise leaves its descriptors empty; no code
path copies a descriptor from a sibling persona.

## Anti-reinvention ledger

| Surface | Verdict | Evidence |
|---|---|---|
| `Persona` + `active_persona` resolution | **BUILT & WIRED** | `world/scenes/models.py`; `active_persona_for_sheet` (#1044); set-active wired via `SetActivePersonaAction` (web + telnet, #1347) |
| `PersonaDiscovery` | **BUILT & WIRED — two producers** | `world/scenes`; GM-authored producer: `PERSONA_LINK` clue kind (`world/clues`, #2120); player-rolled producer: `attempt_identification` (`world/forms/services/identification.py`, #1107 slice 5) — same writer (`world.scenes.services.record_persona_discovery`), so pair-normalization isn't duplicated |
| `CharacterForm` / `FormType` (TRUE/ALTERNATE/DISGUISE) / `CharacterFormState` / `switch_form` / `get_apparent_form` | **BUILT, partly wired** | `world/forms/models.py:202-302`, `services.py:18-64`; wired to a forms API endpoint; character appearance is read by the #5403 resolver (`forms/services/appearance.py`), which lays the active form over the true form |
| `DurationType` + `TemporaryFormChange` | **BUILT** | `world/forms/models.py:215-318` — covers shapeshift/overlay durations |
| Legacy `Characteristic` skin/eye/hair | **BUILT & WIRED (to retire)** | `character_sheets/factories.py:280-393`; read by telnet `item_data` — **duplicates** the FormTrait definitions |
| Persona ↔ Form link | **ABSENT** | grep → 0; the two systems are disconnected |
| `(Persona × FormTrait)` descriptor | **ABSENT** | genuinely new — the core net-new surface |
| Trait **mutability** tag | **BUILT** | `FormTrait.is_cosmetic` (`world/forms/models.py:97`, #1120); retained as validation guard on `ItemTemplateAppearanceEffect.clean()` (#1126) |
| Natural baseline + change log | **BUILT (#1120)** | `CharacterFormValue.natural_option` + `AppearanceChangeLog` (`world/forms/models.py:300+`, #1120); `change_appearance` writes both |
| Item-declared cosmetic scope | **BUILT & WIRED (#1126)** | `ItemTemplateAppearanceEffect` sidecar (`world/items/models.py`); `use_item` calls `change_appearance` per declared effect (`world/items/services/usage.py`); admin inline + seed data |
| Two-slot active state (`current_real_form` + `active_fake_overlay`) | **BUILT (#1110)** | `forms.CharacterFormState.active_form` (real) + `active_fake_overlay` + `overlay_kind` (`DisguiseKind`); `apply_disguise`/`remove_disguise`; `get_presented_appearance(pierced=)` swaps the overlay in unless pierced (the pierce *contest* stays the senior dev's) |
| Single render composition (gated by viewer) | **PARTLY WIRED (#1325, #4030)** | scalar fields ARE viewer-gated: `_build_appearance` exposes exact `height_inches` only to owner/staff (others get the coarse `height_band` label via `get_height_band`) and sends the roster page persona's `description` to everyone else (ADR-5403-F); `look` applies the reveal rule (`identity_revealed_to_viewer`, #4030), so `CharacterState.get_display_desc` returns nothing for an undiscovered mask instead of leaking the real description; the form traits, box claims, markings and Mage Scars all come from the one resolver since #5403, the worn kit disguise included |

**Consolidation to ratify:** retire the legacy `Characteristic` path for skin/eye/hair
so `FormTrait` is the single home (kills the telnet-vs-web duplication).

## Ownership boundaries

- **This substrate (ours):** persona-scoped descriptors, form trait values, cosmetic
  editing, natural baseline + change log, the render composition, and the *slots*
  other systems write into (`current_real_form`, `return_form`, `active_fake_overlay`,
  `revert_gate`, in-control flag).
- **Magic / combat / conditions / scars (senior dev's domain):** illusion casting &
  dispel, shapeshift spells & triggers, the **berserker-rage condition + calm-down
  contest**, the **illusion-piercing contest** (perception vs. a MAGICAL overlay —
  "can this fake even be seen through at all," still future work), scars/aging, and
  the **combat profiles** of forms. The substrate exposes slots; those systems fill
  them.
- **PC-to-PC identification (ours, built — slice 5, #1107):** a separate question
  from illusion-piercing above — not "can this disguise be seen through" but "*who*
  is really underneath, once you're looking." An Identification check (intellect +
  Investigation) staged by familiarity, rolled against the target's presentation
  baseline. See "Identification loop (slice 5)" below.

## Decomposition (slices)

1. **Slice 1 — everyday appearance (ours, no magic).** Retire legacy → FormTrait;
   `(Persona × FormTrait)` descriptors; cosmetic in-place editing of mutable traits;
   natural baseline + change log; mutability tags; per-persona scoping that **degrades
   gracefully** to the single-persona case; the single render composition. Serves the
   noblewoman *and* roster continuity. **Shippable; the spec target.**
2. **Slice 2 — multiple identities (ours).** Multi-persona descriptors → the privacy
   invariant (Bob/Robert); anonymous personas → sdesc; `PersonaDiscovery` wiring;
   recorded-scene persona freezing.
3. **Slice 3 — concealment (ours + perception).** Fake overlays (disguise/illusion),
   reveal metadata, stacking. **Substrate shipped (#1110):** `active_fake_overlay` + `overlay_kind`
   (`DisguiseKind` MUNDANE/MAGICAL) on `CharacterFormState`; `apply_disguise`/`remove_disguise`;
   `get_presented_appearance(character, *, pierced=False)` presents the overlay unless pierced, with
   the owner/staff ground-truth read passing `pierced=True` (since #5403 a thin name over the
   one resolver). **Single-slot** for now (the ordered-stack
   open decision is deferred). The **pierce contest** (perception-vs-disguise / dispel) is the senior
   dev's domain and writes into these slots — a separate issue.
4. **Slice 4 — shapeshift (mostly senior dev).** Voluntary alternate forms first (Lily
   controlled, near-free from `ALTERNATE`); then involuntary/rage as a
   conditions-driven state; durations; combat profiles.
5. **Slice 5 — PC-to-PC identification loop (ours, built, #1107).** "Who's really
   under this mask" gets its missing other half: a viewer-rolled Identification
   check, staged by familiarity, that pierces a mask/disguise for that viewer via
   `PersonaDiscovery`. Distinct from the illusion-piercing contest above (still
   deferred to the senior dev). See "Identification loop (slice 5)" below.

## Identification loop (slice 5)

**Status:** built, #1107 (Apostate's 2026-07-03 ruling on the epic comment). A player
who suspects the masked stranger at the bar can *try to find out* — wearing a mask is
now a bet, not a lock.

**Check composition.** A dedicated **Identification** `CheckType` — **intellect +
Investigation** — seeded idempotently in `world/seeds/investigation_checks.py`
(`ensure_identification_check`). Deliberately *not* the existing `Search` CheckType
(perception + Investigation): recognizing a face is an intellect act, not a perception
act, per the ruling. The baseline difficulty comes from what the target is actively
presenting, checked in order (`world/forms/services/identification.py`,
`identification_difficulty`): an active fake overlay (`DisguiseKind` ×
`ConcealmentLevel`). A mundane overlay holds a difficulty word read at the target's own
level (Easy, Normal or Hard by concealment, #5405). A magical overlay keeps fixed points
(45, 75 and 100, #5424), and MAGICAL/FULL deliberately sits far past the rest, unbeatable
by this check alone without heavy familiarity ease. Failing an overlay, a name-only
TEMPORARY mask persona is Trivial at the target's level (the "mask floor" — a familiar
glance can still catch a bare fake name). Auto-fail starts at `AUTO_FAIL_GAP` past
Harrowing at the target's level, or at 100 points for a magical overlay. A mundane
difficulty may fall below 0; a magical one is floored there. Failing both, `IdentificationOdds(applicable=False, ...)` — nothing to
identify.

**Familiarity staging.** Two eases apply against the baseline: an active
`CharacterRelationship` any of the viewer's faces holds toward the wearer's TRUE face, or a
face the viewer has linked to it ("I know this person," a large flat ease; a tie with the mask
itself eases nothing, #5403), and the `fame_tier` of the target's TRUE persona (a
famous face is recognized regardless of which persona is currently worn). **Both
eases stack additively.** This combine rule is a **PLACEHOLDER**, not a spec mandate —
an implementer choice pending playtest tuning. It is called out because it cuts
against a nearby precedent: `world/scenes/social_difficulty.py::_exploitable_easing`
deliberately takes `max()` across its easing sources ("two exploitable conditions
never stack"). Additive stacking here means "I personally know the famous person under
the mask" eases *more* than either fact alone — plausible, but unreviewed; revisit
alongside the module's other PLACEHOLDER magnitudes.

**Sight through one kind of mask (#4396, #5337).** A `disguise_sight` lever target per
`DisguiseKind` value (`mundane`, `magical`; `world/mechanics/constants.py`, content rows
like the other levers). The viewer's total on the target named for the presented disguise's
kind (the worn overlay's `overlay_kind`, or MUNDANE for a bare false name) is eased off the
identification difficulty beside the familiarity eases (`disguise_sight_ease` in
`identification_difficulty`, reported as `IdentificationOdds.sight_ease`). Until #5337 a
positive total revealed the face as `<mask> (<real>)` with no check at all; the owner ruled
that wrong on 2026-11-29 ("what the distinction buys you is a bonus to that check", ADR-5337),
so a strong enough disguise still beats a keen eye and only the check or a discovery shows a
real name. The sight belongs to the one character doing the looking (#4413, ADR-4413-A).

**Guess semantics.** `identify <target>[=<guess>]` accepts an optional named guess
(Decision 3). A guess that case-insensitively names the target's TRUE persona eases
the target difficulty (`_target_difficulty` in `identification.py`); a wrong guess is
just a failure, same as no guess at all. Critically, **a correct guess only eases a
still-rollable check — it never rescues the auto-fail band** (ratified this run):
`identification_difficulty` computes `auto_fail` from familiarity alone, *before* any
guess is known, and `attempt_identification` checks `odds.auto_fail` before ever
computing the guess-eased difficulty. A player cannot out-guess an unrollable illusion.

**No-PC red herrings.** A botch (`success_level <= -2`, the repo's shared
critical-failure threshold) never fingers a real PC. It fake-IDs a random active
`Functionary` NPC instead, via the new `random_active_functionary()` picker
(`world/npc_services/functionaries.py`) — `order_by("?")` over active functionaries,
acceptable at this scale. A botch with no Functionary in the world degrades to a plain
FAILURE (same message — see the oracle rule below) rather than crash or reach for a
PC.

**`PersonaDiscovery` as the sink.** Success writes a `PersonaDiscovery` row via the
same `world.scenes.services.record_persona_discovery` writer the GM-authored
`PERSONA_LINK` clue kind uses (#2120) — `attempt_identification` is the second
in-game producer, not a parallel write path. The row is per-viewer: the viewer now
sees through that mask everywhere, not just in this scene. A repeat `identify` against
an already-linked pair short-circuits to `ALREADY_KNOWN` before rolling.

**One roll per face per scene (#5403, #5423).** A viewer gets one roll against a face (the
persona and any kit disguise on it) per scene, or per day with no scene, stored as a
`LookResult`. The look, every study and `identify` read that one row: identify is a study for
identity (#5423). A repeat tells the stored outcome and rolls nothing; a repeated botch reads as
a plain failure, so it never names a new person. The identity reading is the stored roll, one
level higher for a correct named guess (`GUESS_READING_LEVELS`), less the disguise's
concealment (`identity_concealment`: the rest of the Identification difficulty read as levels
above Normal at the target's level; negative when familiarity makes the face easy). A reading
above 0 succeeds. The roll itself is Perception at Normal for the target's level, eased by the
viewer's eye for the kind of disguise (`disguise_sight_ease`). A failed look shows nothing; a
Partial Success or better follows the staff's `LookOutcomeAward` chances, and the target's
notice roll needs a success. A target who blocked or IC-muted the looker's face is told nothing
(`account_ids_hiding_ic_rows`). Putting on a kit disguise drops the rows for the shared disguise
form, so each viewer rolls once more; using the kit already worn drops none. A look that
sees through a detail still names nobody; only a study for identity reads identity on the roll
(ADR-5423-A).

**Oracle rules.** Three structural guarantees keep this check from leaking more than
the fiction allows: (1) **roller-only** — `StudyAction.execute` returns
the study's answer to the actor alone; an identity study lands as a generic,
outcome-blind scene `Interaction` (`_log_identity_study`) so *that* someone made an
attempt is visible (containing "silent stalking") without narrating *at what* or *with
what result*. (2) **`FAILURE` == `AUTO_FAIL`** — both share the literal same
player-facing string (`_FAILURE_MESSAGE`), so a player can never distinguish "you
rolled and missed" from "this was never rollable," which would otherwise oracle "there
IS someone/something identifiable here, you just aren't strong enough" vs. "there's
truly nothing to find." (3) **the prerequisite reveals nothing new** —
`StudyTargetPrerequisite` (gating whether a study for identity is even offered) only
confirms the target is seen here and presenting a fake-name persona (`is_masked_from`); per the "named
faces are public; concealment is opt-in" tenet, an anonymous/masked persona already
renders visibly as such via sdesc (it's the *identity*, not the *fact of concealment*,
that's hidden) — so the prerequisite adds no oracle beyond what the sdesc render
already shows.

**The mask-vs-overlay boundary.** Identification targets a **fake-name persona** —
either a TEMPORARY mask on its own, or a fake overlay (`active_fake_overlay`) layered
under one. An **overlay-only** disguise that never swaps the active persona (i.e.
`apply_disguise` was called without ever minting/wearing a fake-name persona, so
`active_persona_for_sheet` still resolves to the TRUE persona) has nothing to
*identify* in the persona sense — there's no fake name to unmask, only an illusion to
pierce, which is the still-deferred illusion-piercing contest above. Guarded twice,
defense-in-depth: `StudyTargetPrerequisite` gates it at the action seam (Task 3
ruling 1a), and `attempt_identification` degrades the degenerate presented==true pair
to a plain `FAILURE` if a caller ever reaches the service directly (Task 3 review
ruling 1b) — checked *after* the `AUTO_FAIL` check so an overlay-only target that's
*also* past the auto-fail band still reports indistinguishable `AUTO_FAIL`, not a
reclassified `FAILURE`.

**Crafted disguise kits (#2249).** Built and wired. A `DisguiseKitEffect`
item-effect model declares the overlay's `DisguiseKind` + `ConcealmentLevel`;
`use_item` dispatches to `apply_disguise` over the character's form for that kit
(`CharacterForm.kit_instance`, the one record of the kit behind an overlay).
`identification_difficulty` reads the overlay form's kit, so every way of putting the form on
carries the bonus. It reads the kit's `QualityTier.stat_multiplier` for an additive baseline
bonus, so a better-crafted kit is harder to see through. Since #5403 each kit is worn as one persona
(`CharacterForm.persona`): using it switches to that persona, and what it shows is the
persona's details box. Narratively-applied disguises (no
kit instance) are unaffected (baseline unchanged). The Manipulation-folding
"convince someone the kit disguise is genuinely you" check remains out of scope.

**Built surfaces:** `world/forms/services/identification.py` (`identification_difficulty`,
`identity_concealment`, `attempt_identification`, `is_masked_from`); `world/forms/types.py`
(`IdentificationOdds`, `IdentificationResult`, `IdentificationOutcome`);
`world/npc_services/functionaries.py` (`random_active_functionary`). Since #5423 identify is
the `study` action's identity purpose (`actions/definitions/study.py`); telnet `identify
<target>[=<guess>]` is an alias of `study` (`commands/study.py`), and the web persona menu's
Study submenu offers "Identity". The answers are "That is {name}.", "You can't place who is
underneath.", "You already know this face." and, on a botch, "That is {wrong name}.", which reads
exactly like a success (owner ruling on PR #5508). An identity study puts no line in the room;
only the target may notice, privately. See "Studying" below.

## Studying (#5423, ADR-5423-A) [BUILT & WIRED]

**Study** is one act: a closer look at a person or a thing that reads the scene's one stored
roll (`LookResult`) for something more. A **finding** is one thing a study can find: a hidden
condition, an enchantment a worn item gives, the identity under a mask, a mood, or a piece's
credits. The client names a finding only by an opaque handle (`handle_for`, a hash of the stored
roll and a server-side key); it never sees an item id or a condition name before the study reads
it.

| Piece | Where | What it does |
|---|---|---|
| `LookResult` | `world/forms/models.py` | The one roll: `viewer`, `persona` (nullable) or `item_instance` (nullable; exactly one, `look_result_face_or_item`), `disguise_form`, `scene` or `day`, `success_level`. No `kind` since #5423. |
| "Already studied" | `Room.line_cooldowns` (`world/narrative/line_cooldowns.py`) | In memory, not a table (owner ruling on PR #5508): `studied_finding_key(look_result_pk, finding_key)` waits in the viewer's room for a day, and a finished scene forgets every one in its room (`LineCooldowns.forget_kind`). So a target's notice roll and a botch's wrong answer happen once per found thing per scene. A restart forgets them: a repeat study may give the target another notice roll, and a botch may give a different wrong answer. |
| `StudyKind` | `world/forms/constants.py` | The purposes and finding kinds: `identity`, `mood`, `threat`, `credits`, `enchantment`, `hidden_condition`. |
| `read_look(viewer_sheet, face) -> SightRead` | `world/forms/services/study.py` | What a look the player chose shows and what her senses read: the details true sight raises, the aura: its split in words, its live picture with each resonance named (#5642, [magic.md](magic.md) "The picture of an aura"), and what she feels and how deeply (`_aura_reading`, #5617; less the target's veil; left out of a look at oneself, since `feel` lists it), scar detail, perks, and the category line of each hidden thing a sense finds (`findings`). Rolls only when there is something to read, and the target may notice only when the look read something. |
| `study_person(viewer_sheet, target_sheet, *, purpose, guess, discreet, tell)` | same | A general study (blank purpose) lists the lines found, numbered; a handle, a number or a worn piece's name studies one finding, answered by its sight text alone (its name when it has none); `identity`, `mood` and `threat` ask a named question. |
| Threat (`_study_threat`) | same | How dangerous a person is next to the viewer, on anyone present (owner ruling on PR #5508). On an opponent the viewer fights it is `consider_opponent`'s reading. Anywhere else it reads the look's one roll through consider's own bands (`world.combat.consider.read_band`): the level gap between the two characters, and a failed roll reports a confidently wrong band, seeded by the stored roll so it reads the same each time. "{name} is {band}." names the face shown; fine bands need an assessing covenant role and a face the viewer is cleared to see under (`sees_real_face`), and a mask she has not seen through reads in the coarse bands. Benign: never noticed. |
| `study_after_cast(participant, action)` | same | Round resolution calls it right after a caster's main action (`pc_action.resolve_pc_action`): a study made with a sight in a fight ("Cast {sight}") is held in the room's memory (`Room.studies_after_cast`, `world/forms/studies_after_cast.py`) and read in the round that resolves its cast, so cast and study are one round in or out of a fight. A restart before the round resolves forgets the study; the cast still goes off. |
| `study_item(viewer_sheet, item, *, purpose, discreet)` | same | A thing's enchantments and, for a viewer the credits do not name, its credits. |
| `reads`, `reading_level`, `condition_concealment`, `hidden_findings`, `item_findings` | same | The reading rule: the stored roll plus `sight_levels` of the capability the finding needs, less its concealment; above 0 reads. A finding whose category names a `revealed_by` capability is closed to a viewer at 0 in it. |
| `target_may_notice(key, target_sheet, *, line, word, ease)` | `world/forms/services/looks.py` | The target's silent Perception roll against the look or study. A look reads "{name} watches you closely."; an invasive study reads "{name} studies your face.", "{name} studies you." or "{name} studies your attire.". |
| `StudyAction` (`study`), `StudyItemAction` (`study_item`) | `actions/definitions/study.py` | The registry actions. `technique_id` casts a sight first through the scene-adaptive dispatch ("Cast {sight}"); in a fight the cast is declared for the round, the player reads "You ready your action for this round.", and the study is read when the round resolves the cast. `purpose="threat"` with `opponent_id` reads `consider_opponent`; without one it studies the person. A face that has left reads "You can't see them from here."; a thing no longer seen, "'<id the client sent>' not found." (the shared not-found line quoting the id; "That cannot be done now." when the study was held for a round and the thing has since gone). |
| `CmdStudy` | `commands/study.py` | `study <name> [for <thing>] [with <sight>]`, `study <name>'s <item>`, `/discreet`, `/tell`; aliases `identify` and `sense`. |
| Web | `LookDialog.tsx`, `PersonaMenu.tsx`, `ItemDetailPanel.tsx` | The look panel's Study menu, its numbered finding lines with a Study link each, the persona menu's Study submenu, and the item panel's Study button. |

**Who notices.** A look with no sense up that sees through nothing tells nobody and rolls
nothing. A look or a general study that read something may be noticed once. An invasive study
(identity, a hidden condition, an enchantment on what she wears) gives the target one notice
roll per finding per scene; `discreet` asks it at Hard, and the `study` lever category's
`sense_being_studied` (target) and `discreet_study` (studier) totals ease and harden it. A
benign study (mood, threat, credits) is never noticed. `study/tell` makes the bearer of a
behaviour-altering hold aware of it (`is_aware`); the studier reads "You tell {name} what you
see." and the bearer gets no line. No study puts a line in the room.

**Mood.** A mood study needs the Empathy specialization, and reads on the one roll raised by
`sight_levels` of the Empathy value. The "Sense Mood" check type is no longer read. It reads every
word she feels and the depth of each feeling that has one, never her reason (`sensed_feeling_lines`,
`world/magic/services/moods.py`, which a look with aura sight shows too, #5617). With no mood set it
reads "You sense nothing special.".

**Credits.** An item's credits ("Made by X for Y. Designed by Z.") are shown only to the people
they name, and staff (`world.items.services.crafted_display.is_credited`); anyone else reads
them by studying the piece.

**Lost in the move.** The old Reveal Condition action added magic-sensing skill terms to its
check for loss-of-self conditions; the one roll has no such terms.

## Open decisions (resolve at spec time)

- Overlay **stacking**: single slot vs ordered stack.
- **Eye colour**: default to *not* freely cosmetic (contacts = a mundane disguise)?
- **Cosmetic friction**: free, or gated by a consumable/salon? (Lean low-friction —
  it's a common action.)
- **Persona-suppression** representation (flag on the form-state vs on the persona).
- **Natural baseline** granularity: per-trait snapshot vs full-form snapshot.

## Worked examples (every case maps cleanly)

| Case | Form | Persona | Descriptor | Notes |
|------|------|---------|-----------|-------|
| **Bob the Great** | true form (red hair, human ♂) | PRIMARY: Bob | "Rusty Auburn" | the public primary |
| **Robert D'Vile** | **same** true form | ESTABLISHED: Robert | **"Crimson"** | shared body, hidden *link* |
| **Stag Mask** | same form | TEMPORARY (anonymous) | — | sdesc until discovered; concealment = the temp persona |
| **Slimy Toad** | toad form (swap, involuntary) | suppressed & **locked** | — | curse; reverts on `revert_gate` |
| **Noblewoman dyeing hair** | edits her *real* form's mutable traits | her one persona | "Robin's-egg" | cosmetic; natural baseline = brown |
| **Roster handoff** | current real (blue) | inherited | — | change log + natural baseline answer "what was it originally" |
| **Lily — controlled wolf-out** | ALTERNATE real form (voluntary) | persona intact (still Lily) | — | self-revertible; combat profile |
| **Lily — rage** | same wolf form (involuntary) | in-control flag = false | — | reverts when allies *calm her down* (a condition) |
| **Dragon duel** | high-power ALTERNATE form | (could be suppressed or kept) | — | combat profile mandatory; true-seeing reveals it's her |
