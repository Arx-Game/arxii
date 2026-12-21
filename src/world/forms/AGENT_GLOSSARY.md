# Forms glossary

Domain-local vocabulary for physical identity, appearance, and shapeshift.

## Identity / physical

**Form**:
A saved set of `FormTrait`/`FormTraitOption` values describing a character's physical
body at a point in time. `FormType` distinguishes `TRUE` (current real human body +
cosmetics), `ALTERNATE` (a shapeshifted real body), and `DISGUISE` (a fake overlay).
_Avoid_: shape, body.

**True Form**:
The character's real, cosmetic-bearing body as it exists right now before any
shapeshift — the return point for an alternate form. _Avoid_: natural form.

**Alternate Self**:
A bundle of optional facets (`form`, `persona`, `combat_profile`, `techniques`) that a
character may assume as a single shapeshift/identity shift. Stored in
`forms.AlternateSelf`; the currently assumed one is tracked per-character in
`forms.ActiveAlternateSelf`. _Avoid_: alt form, shape.

**Feature** (#3739):
Any single physical thing about a character: one `FormTrait` row (hair color, eye color,
horns) or one `FormMarking` (a scar, a tattoo). A species-required marker is a feature
like any other.
_Avoid_: characteristic (retired model name), body part, appearance slot.

**Striking feature** (#5283, ADR-5283):
A feature that is Alluring, Menacing or Majestic. It is stored as one `CharacterModifier`
on the `allure`, `menace` or `majesty` target whose `ModifierSource` names the feature;
on a character-creation draft it is a `DraftStrikingFeature` row. One feature can be
striking in more than one way. A trait that holds one may take any option the trait
carries and keeps a written description.
_Avoid_: distinctive feature and made distinctive (the names until #5283), per-feature
distinction (the removed storage), enhanced, upgraded.

**Quality** (of a striking feature, #5283):
Alluring, Menacing or Majestic: `forms.constants.StrikingQuality`, each value the name of
the modifier target it adds to. A striking feature has one quality and no tiers. In code
and docs say "striking quality" where an item's quality could be meant.
_Avoid_: feature quality tier (removed with the tiers), presence axis (an older name),
accent (that word belongs to items).

**Audere alternate self**:
An `AlternateSelf` the character took on by choosing one of its ultimates in the Audere reveal (`AlternateSelf.ultimate_techniques`); `ActiveAlternateSelf.assumed_at_audere` marks it. A character may have several to choose from. `revert_kind` is `AUTOMATIC` (drops when Audere ends) or `TALKED_DOWN` (stays, holding its `emergence_condition`, until she is talked or broken out of it). _Avoid_: Audere form, rage form.

**Uncanny color** (#3739, #5611):
A color the species does not normally have. Stored on `FormTrait.unnatural_option`, the
umbrella `FormTraitOption` that is the off-species sibling of `composite_option`. Never
in a species' CG palette; a character takes it only from a parent who has it recorded
(#5605, ADR-5605; a striking feature no longer opens it). Players read "Uncanny" (owner
ruling 2026-12-07: the colors chosen in character creation are the natural coloring, so
"your unnatural natural color" was awkward). The code name `unnatural_option` stays. With
an exact shade it is named by its color band ("Teal") and may carry the player's own
description ("sea-glass").
_Avoid_: Unnatural (in player text), custom color, freeform value, magical color,
otherworldly.

**Natural coloring** (#5611):
The hair, eye and skin colors a character was born with, as chosen in character
creation: `CharacterFormValue.natural_option` and its `NaturalColor` rows (exact
shade, second color and where it sits, the player's description). A dye, wig or lens in play
lays over it and never rewrites it.
_Avoid_: base color (that is the first color of a pattern), true color.

**Color band**:
One of the sixteen fixed words (`world.forms.constants.ColorBand`: Teal, Violet, Pink and
so on) that name an exact color which is close to no listed color. Worked out from the
color; staff do not author it.
_Avoid_: hue family, color family.

**Pattern** (of a coloring, #5611):
Where a feature's second natural color sits: streaks, tips, roots or two-tone for hair;
an eye each, a ring or flecks for eyes (`ColorPattern`). A feature with a pattern is
stored on its trait's `composite_option`.
_Avoid_: blend (that is a dye mixed in play, `FormValueComponent`), mix style.

**Marking**:
A permanent skin feature of a specific body — tattoo, scar, brand, birthmark, or rune
(`MarkingKind`; RUNE = magical inscription, Apostate's 2026-08-05 ruling replacing the
blurry RITUAL_MARK). Stored as `forms.FormMarking` rows on a `CharacterForm` (#2985),
so disguises/shapeshifts present their own form's markings. Concealed by non-revealing
garments at the region (the shared `covered_regions` predicate); bared by Reveal,
re-hidden by Cover or by dressing over it. All writes go through `grant_marking`.
_Avoid_: tattoo model, scar model, body art (as system names).

**In Control**:
Whether the character is currently in control of their own actions. Derived from active
conditions whose `ConditionCategory.alters_behavior=True` — e.g. the fury `Berserk`
condition (category `Control`), possession, charm, mind-control. It is a read-time
derivation on `CharacterSheet`, not a stored column.
_Avoid_: self-control flag, dominated flag.

## Web / telnet labels

- **Shift** (verb shown in the `FormSwitcher` dropdown label and telnet `form shift`):
  assumes an alternate self.
- **Revert** (verb shown on the `FormSwitcher` revert button and telnet `form revert`):
  restores the captured return anchors.

## Shapeshift lifecycle

**Assume**:
To activate an alternate self, swapping in its form/persona facets and granting its
stat and ability suites. Not gated by `in_control`. Strictly-one-active: raising a
second while one is active raises `AlternateSelfActiveError` (would orphan the
prior grants) — revert first. A cross-sheet `form`/`persona` FK raises
`FormOwnershipError` / `ActivePersonaError`. _Avoid_: shift, activate.

**Shift Form**:
Player-facing verb for the assume action (registry key `"shift_form"`,
`ShiftFormAction`). The backend canonical term remains **Assume**; this is the
surface label shown to players. _Avoid_: activate, transform.

**Revert**:
To restore the return anchors captured at assume time and remove the granted stat/ability
rows. Under a compulsion it rolls; a talked-down self Audere brought out is refused
(`RevertBlockedError`) until she is talked down (an ally's rally, or her own break-free);
otherwise free, a character whose compulsion ended included (#4887). _Avoid_: shift back.

**Talked down**:
An ally has reached a character held in a talked-down self: a rally (out of combat, or
the combat Rally maneuver) landed on its emergence condition (`ConditionInstance.rallied`), or she broke free of that condition. From then on she may change back. _Avoid_: calmed (Calm is a
condition).

**Revert Form**:
Player-facing verb for the revert action (registry key `"revert_form"`,
`RevertFormAction`). The backend canonical term remains **Revert**. _Avoid_:
shift back, return to normal.

## PC-to-PC identification (#1107 slice 5)

**Identification check**:
The `CheckType` (intellect + Investigation) a viewer rolls to recognize who's really
under a target's fake-name persona/overlay — `world/forms/services/identification.py`,
seeded by `ensure_identification_check`. Distinct from `Search` (perception +
Investigation) and from the illusion-*piercing* contest (perception vs. a MAGICAL
overlay, still senior-dev/future work) — Identification answers "who," piercing
answers "is this even fake." _Avoid_: recognize check, unmask roll.

**Disguise sight** (#4396, #5337):
A character's eye for one `DisguiseKind`: her total on the `disguise_sight` lever target
named for the kind eases the look roll (Perception since #5423) against a disguise of that kind
(`disguise_sight_ease` in `identification_difficulty`, reported as `IdentificationOdds.sight_ease`).
A bonus on the check, never a reveal (ADR-5337): a strong enough disguise still beats her.
The disguise's kind is the worn overlay's `overlay_kind`, or MUNDANE for a bare false name.
_Avoid_: true sight, auto-identify.

**Familiarity tier**:
How much a viewer's prior connection to the target eases an Identification check's
difficulty: an active `CharacterRelationship` toward the sheet under the mask ("knows
personally"), and/or the target's TRUE persona `fame_tier` ("famous likeness"), each
contributing its own ease (currently combined additively — a PLACEHOLDER combine
rule, see `appearance_and_identity.md` §"Identification loop (slice 5)"); neither
present is the "stranger" case (no ease). _Avoid_: recognition bonus, familiarity
score.

**Fake-ID botch**:
An Identification check's worst outcome band (`success_level <= -2`): the viewer
mistakenly and confidently names a random active `Functionary` NPC
(`random_active_functionary()`, `world/npc_services/functionaries.py`) as who's under
the mask — never a real PC (the spec's oracle rule against false-fingering another
player). Degrades to a plain failure when no Functionary exists to blame. _Avoid_:
false positive, misidentification.

## What others see (#5403)

**Details box** (#5403, ADR-5403-A):
What a persona that is not the primary persona claims about a character: species, gender,
pronouns, age, height band and trait lines, plus how it hides some body features (`DetailsBox`).
A line the player never filled reads `???`. The primary persona claims nothing and reads the
sheet. A kit disguise has no box of its own: it shows the box of the persona it is worn as. `look` and `glance` head these lines "Physical characteristics".
_Avoid_: disguise sheet, fake sheet, claim card.

**Kit disguise** (#5403):
A disguise put on by using a disguise kit. Each character has one `DISGUISE` form per kit
(`CharacterForm.kit_instance`, the only record of which kit an overlay came from), and the form names the persona the kit is worn as
(`CharacterForm.persona`): using the kit switches to that persona, and what it shows is that
persona's details box. The kit brings only its concealment level and kind. Shown to players as
"Disguise: (persona name)". _Avoid_: kit persona, kit box.

**Oddities** (#5403):
The part of a look or glance that lists what the naked eye reads of a character's Mage Scars and
corruption marks, one line each. A scar that is hidden, covered or marks no body is not listed.
Not the same as markings (tattoos and birthmarks), which have their own lines. _Avoid_:
conditions list, visible scars list.

**Corruption look** (#5403):
A corruption condition's `observer_description` on the Status line. It is part of how the
character looks, so a persona that says how it hides it, or the strongest kit concealment,
hides it by the rule that hides a Mage Scar, and a look that turns up its key (`corruption:<pk>`) shows it. What the corruption sets off
around the character is a triggered effect and is never hidden. _Avoid_: corruption mark (that
is a Mage Scar from the Abyss), corruption status.

## Studying (#5423)

**Study** (#5423, ADR-5423-A):
A closer look at a person or a thing that reads the scene's one stored look roll for something
more: a hidden condition, an enchantment, the identity under a mask, a mood, a threat (anyone
present, in or out of a fight, in consider's bands), or a piece's credits. Identify and sense
are studies for identity and for mood. An invasive study may be noticed, once per found thing
per scene; the room remembers what was studied in memory (`Room.line_cooldowns`), never in a
table. A benign one is never noticed. A study made with a sight ("Cast {sight}") is one action
and one round, in a fight too. _Avoid_: analyze, inspect, reveal, scan, examine (that is the
item details panel).

**Finding** (#5423):
One thing a study can find, named to the client only by an opaque handle until it is read.
_Avoid_: clue (that is the investigation system's), secret, discovery.
