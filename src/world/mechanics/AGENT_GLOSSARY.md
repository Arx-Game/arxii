# Mechanics glossary

**ModifierCategory**:
A broad grouping for modifier targets (stat, magic, affinity, resonance, goal_points). A cached lookup table that organizes the unified target registry for display and filtering.
_Avoid_: modifier group, modifier kind

**ModifierTarget**:
A single entry in the unified registry of everything that can be modified — one row per stat, capability, check type, damage resistance, resonance, or lever (goal domains were removed by #5381). Replaces the former separate Affinity and Resonance models; optional FKs link it to the concrete trait, capability, check type, or damage type it represents.
_Avoid_: modifiable, affinity/resonance (as separate models), attribute

**Favor categories** (`favor_invocation`, `favor_earning`, #4333):
The two modifier categories that carry favor with a worshipped being. A `ModifierTarget` in them names its being through `target_being` (a plain FK; one target per being per category); null there means the target applies to any being. `favor_invocation` values are difficulty points eased on an invocation check, `favor_earning` values are percentage points added to the earning rate. Read only by `world.worship.favor_services.favor_modifier_total`; created by `ensure_being_modifier_targets`.
_Avoid_: a being-specific modifier model, "blessing" as a category name

**Maneuver effect** (#4783):
One named part of a combat maneuver with one number, held as a row of the fixed `ManeuverEffect` catalog (`key` unique, `base_value`, staff `notes`; twelve rows: Charge to hit 10, Charge damage 5, Charge reach 5, Cover escape bonus 10, Succor partial protection 50, Interpose partial protection 50, Rally morale 15, Rally surge intensity 100, Strike base damage 3, Strike bare-hands damage 2, Miss intensity gained 1, Intensity to hit per point 1). Staff edit a base value in the admin and can neither add nor delete a row; code finds a row by `key`, never by name (`ensure_maneuver_effects`, `get_maneuver_effect`). A character's value for an effect is `effect_value(sheet, key)`: the base plus every modifier on a `ModifierTarget` in the "maneuver_effect" category that is scoped to that effect (`scope_maneuver_effect`) or to its kind (`scope_effect_kind`), summed from distinctions, crafted recipe modifiers on worn items, facet and mantle crossing-choice conditions, vow stat scaling and active conditions (a facet's own flat bonus does not reach an effect). A target with neither scope matches nothing. The value is never below 0, and partial protection never above 100. `effect_modifier_total` is the same sum unclamped, for a caller that scales the base itself (a lance doubles Charge's base only).
_Avoid_: maneuver stat, maneuver tuning, action scaling (the removed vow-only table)

**Derived amount** (#4878):
A modifier row's amount worked out at read time from an input the row picks (`AmountInput`: character level, the holder's thread on a named trait or facet, a named check's rank, or the soak of the opponent a technique damage hit or a basic Strike lands on, #4892), one step per `amount_per` units of it, held at `amount_cap`. The row's own number is the amount per step. Carried by `DerivedAmountMixin`; computed by `derived_amount`. Distinction effects and condition modifier effects have it. An input replaces the row's own scaling (size, severity, stage).
_Avoid_: dynamic modifier, formula, scaling expression

**Effect kind** (#4783):
What sort of number a maneuver effect is (`EffectKind`: to hit, damage, reach, escape bonus, partial protection, morale, surge intensity; and, for technique scopes (#4822), condition severity and condition duration in rounds). A broad target names a kind, such as "partial protection, any maneuver". Each kind fixes the unit of every modifier that targets it, so a modifier on a kind adds the same sort of number wherever it applies. Derived from the key by the `MANEUVER_EFFECT_KIND` map, not stored on the row. A modifier on a maneuver effect is a flat amount; a vow adds its `bonus_per_level` once per 10 thread levels (`thread_rung`).
_Avoid_: effect type, effect category (a `ModifierCategory` is the registry grouping, and "maneuver_effect" is one of them)

**Technique scope** (#4822):
A narrowing on a "maneuver_effect" `ModifierTarget` that names the technique it changes: `scope_technique`, `scope_gift`, `scope_technique_function`, `scope_damage_type` or `scope_resonance`. Scopes combine (every one set must match), an unset scope means any, and a technique scope needs `scope_effect_kind` and no `scope_maneuver_effect`; the damage type scope is for the damage kind only. A gift scope matches the technique's gift and that gift's parent, so an umbrella gift reaches its child gifts' techniques. The kinds a technique scope narrows are damage, condition severity and condition duration (rounds), all flat. A technique-scoped target never reaches a maneuver. Matching uses the technique as authored, not the caster's specialized variant.
_Avoid_: technique filter, technique modifier (the modifier is the source's; the scope is the target's), effect scope (a maneuver scope is `scope_maneuver_effect`)

**Opponent scope** (#4823):
A narrowing on a "maneuver_effect" `ModifierTarget` to who the effect lands on: `scope_opponent_property` (the opponent has this property) or `scope_opponent_condition` (the opponent is under this condition). It follows the technique scope rules: it combines with every other scope, an unset scope means any, and it needs `scope_effect_kind` and no `scope_maneuver_effect`. It narrows damage, condition severity and condition duration, all flat; a maneuver never matches an opponent-scoped target. For a condition, "the opponent" is whoever the condition lands on, which can be the caster or an ally.
_Avoid_: target filter, enemy scope (the condition can land on an ally), defender modifier (that is `PropertyDamageModifier`, a row on the property, not on a modifier target)

**Opponent facts** (#4823):
The frozen `OpponentFacts` that `opponent_facts(target)` returns: `property_ids` (a stored `ObjectProperty`, a property an active condition's template or current stage grants, a player character's primary persona tag) and `condition_ids` (the templates of its active, unsuppressed conditions). Read only when an opponent-scoped target exists, once per opponent for damage and once per target for conditions, in four bounded queries.
_Avoid_: opponent snapshot

**Technique effect context** (#4822):
The frozen `TechniqueEffectContext` that `technique_effect_context(sheet, technique, damage_type_id=None)` builds for one cast: the technique id, its gift and parent gift ids, its function set, the resonance ids its gift manifests as for the caster and the resolved damage type id. `technique_effect_total(sheet, context, targets)` sums the modifiers of the targets whose technique scopes all match it. Built once per cast, and the damage type slot is filled per damage profile. It also carries the opponent's property and condition ids (#4823), filled per opponent or target.
_Avoid_: technique snapshot

**Botch immunity category and its scope fields** (`botch_immunity`, #4386, ADR-4386):
The modifier category whose targets make a character unable to botch. A `ModifierTarget` in it names its scope with exactly one of two plain FKs: `target_check_category` (a `CheckCategory`, the usual niche) or `target_scope_check_type` (one `CheckType`, a narrow niche); `clean()` allows them only in this category and a unique constraint keeps one target per scope. `target_scope_check_type` exists because `target_check_type` is one-to-one and belongs to the check-bonus target. Any modifier source can grant it (distinction effect, condition effect, achievement, form, worn crafted item); a positive total means immune. `ModifierTarget.botch_immunity_targets_for(check_type)` returns the active targets for a check.
_Avoid_: niche tag, a botch flag on the sheet, reusing `target_check_type` for scope

**ModifierSource**:
The provenance record for a character's modifier — where it came from (e.g. a distinction effect template plus the character-distinction instance). It answers WHICH target a modifier grants and its base value, and drives cascade cleanup when the source is removed.
_Avoid_: origin, provider, grantor

**CharacterModifier**:
A materialized modifier value on a character (`value`, `source`, optional `expires_at`) for fast lookup. All modifiers for a given target stack (values sum); zero-value rows are hidden from display. Its target is derived from the source, stored directly for efficient queries.
_Avoid_: stat bonus, buff value, character stat row

**ConsequenceEffect**:
A structured mechanical effect applied when a consequence is selected (typed `effect_type` with validated fields, ordered execution). All mechanical outcomes must be such structured primitives — GMs pick pre-authored consequences and never freehand effects; `mechanical_description` is display flavor only.
_Avoid_: outcome, result effect, freeform effect

**Property**:
A neutral descriptive tag on a target or environment describing what something IS, not what can be done to it (flammable, locked, magical, frozen). Grouped under a `PropertyCategory`.
_Avoid_: trait, flag, tag (generic), attribute

**ObjectProperty**:
A runtime attachment of a `Property` to a specific game object — the instance binding that gives an individual object its descriptive tags.
_Avoid_: object flag, object tag, attribute row

**PropertyDetonation** (#2210, #4154):
A `Property`'s one-shot detonation sidecar (OneToOne) carrying a `consequence_pool` that
the enemies at the object's `Position` catch when it goes off, and an `amplify_percent`
(default 100) that multiplies each enemy's damage when a technique sets the object off.
Marks the `Property` — not an individual object — as "the kind of thing that can detonate";
whether a *specific* object actually can is a separate question (see **Volatile**,
below). Mirrors how `room_features.Trap.consequence_pool` is declared.
_Avoid_: detonation profile, blast config, explosion template

**Volatile** (#2210, #4154):
Said of a game object carrying an `ObjectProperty` whose `Property` has a
`PropertyDetonation` row (`world.mechanics.services.volatile_object_property`). In a
fight three things set it off, all through one service
(`world.combat.services.detonation.detonate_volatile_object`): a guardian's redirect of
saved damage into it (`world/combat/AGENT_GLOSSARY.md`'s **Redirect**), a character whose
capability from a trait or condition has an `Application` on its property (a bare-object
attempt declared as the round's one action, within one step of the object), and a
technique cast at it (a technique's capability sets a volatile object off only by casting
it). A detonation catches only the active
enemy-allegiance opponents at the object's `Position`; player characters and ally
opponents there take nothing. A technique trigger deals the cast's own damage times
`amplify_percent` / 100; any other trigger applies the pool's damage effects for the
check's outcome tier. The pool's other effects land on each caught enemy, except an
effect on the place, which applies once at the spot. A failed attempt sets nothing off,
and a setter whose object has already gone up or left reach is told so. A successful one deletes the
triggering `ObjectProperty` and deactivates any `ChallengeInstance` aimed at the object:
the volatility is spent, not reusable. An object with no `Position` is never volatile in
practice for a fight (position-anchored only, no room-wide fallback).
_Avoid_: explosive, detonatable (prefer "volatile" as the canonical adjective), primed

**Set off** (#4154):
The player-facing word for detonating a volatile object: the label on the combat screen's
"Set off" rows, the telnet `apply <capability> to <object>` command and the room line "<persona> sets off
<object>: <n> enemy caught." (or "<object> goes up: <n> enemies caught." to a viewer the caster is
concealed from). In code and in the glossary's other entries the same act is
"detonate" (`detonate_volatile_object`, `PropertyDetonation`).
_Avoid_: blow up, ignite, trigger (in player copy)

**Approach**:
A way to resolve a challenge (`ChallengeApproach`), connecting what a character can do (an `Application`) with how it is rolled (a `CheckType`) for a specific challenge template, optionally gated by a required effect property.
_Avoid_: method, tactic, option, resolution path

**Application** (way of moving, dodges; #5066, ADR-5066):
What a capability means in a given spot: a capability, a target property and an optional
required effect property. Since #5066 an application also says what it means for moving:
`way_of_moving` (a `CreatureTraversal`: a matching source moves that way on her turn) and
`dodges` (a matching source dodges attacks automatically, landing by that way). A null
`target_property` means "anywhere she moves" (Evade, Blink, Fly) and is never a challenge
approach (`ChallengeApproach.clean` refuses it); a set one means only where the thing crossed
carries it (Phase Through against `solid`). A source **matches** an application when it raises
the application's capability above its innate baseline and carries the required effect property
(`source_matches_application`). _Avoid_: movement mode, blink capability (a blink is `traversal`
from a source marked `teleport`).

**Movement source** (#5066):
One of her capability sources paired with one movement application it matches
(`MovementSource`, `world/areas/positioning/traversal.py`; `matched_movement`). A technique's
marks are its own `Technique.properties`, a condition's are its template's and current stage's
properties; trained ability, species and distinctions carry none. _Avoid_: movement capability.

**Strength** (of a movement use, #5066):
How strong one use of a movement power is: for a technique source, its grant's value at the
cast's power scaled by the cast roll's success level (`scaled_strength`; a failure gives none);
for any other source, its value. A dodge adds it to her defense roll; it sets the use's
**reach band**. It lasts only that use and never raises the standing capability (ADR-0248).
_Avoid_: capability value (that is the standing number), power (the cast's ledger figure).

**Reach band** (#5066):
How far one movement use may take her, from its strength through the one shared set of
`MovementConfig` thresholds (`reach_for_strength`): in place, a neighbouring place
(`reach_neighbour_at`), two places away (`reach_two_places_at`) or anywhere in the room
(`reach_anywhere_at`). The same bands for every power, dodge landing and turn move alike.
_Avoid_: dodge reach, `reaction_reach` (the removed per-capability setting).

**World-interaction template** (#2503):
A `ChallengeTemplate` wired onto an `Application.default_template` — the curated,
authored resolution content (approaches, check type, consequence pool) a bare-object
affordance mints into a real `ChallengeInstance` the moment a player acts on it. A null
`default_template` is the deliberate default: most Applications never grant ambient
world presence outside a GM-staged Situation.
_Avoid_: default template (ambiguous — say which model it's a default *for*), ambient
challenge

**Bare-object affordance** (#2503):
An `AvailableAction` synthesized by `get_available_actions`'s second source
(`_bare_object_actions`) straight from an `ObjectProperty` match — no authored
`ChallengeInstance` exists until the player dispatches it (via the `WORLD_INTERACTION`
action backend, which mints one lazily). See ADR-0147.
_Avoid_: object action, environmental action, ambient action

**SituationTrapLink**:
An authored trap blueprint carried by a `SituationTemplate` — name, consequence
pool, detect/disarm check types and difficulties, hidden/obvious default.
Materialized into a real `room_features.Trap` row by `instantiate_situation`;
carries no runtime state (no armed/detected/position — those are fresh per
instantiated Trap).
_Avoid_: trap template, trap blueprint (as a class name), situation trap

**SituationChallengeLink.target_object_name** (#1895):
The authored display name for the ObjectDB `instantiate_situation` auto-creates
to embody a Situation-carried Challenge (e.g. "the locked door"). Player-visible
via `ChallengeInstanceSerializer.target_object_name`. Not to be confused with an
actual room prop — the object exists solely as the Challenge's mechanical anchor.
_Avoid_: target prop, challenge prop, door object (as a literal expectation)

**Common ModifierTargets** (the "is X a stat?" answer — they're targets, not Traits):
Recurring named axes accumulate as `ModifierTarget` rows (category `roll_modifier`),
totalled via `mechanics.services.get_modifier_total(sheet, target)`. Canonical rows:
- **allure** — social hotness; feeds attraction conditions (`world/seeds/social_relationships.py`,
  Attractive distinction ranks grant it) and any "how good do they look" read
  (e.g. NPC reaction-line bands, `npc_services.reactions`).
- **menace** — the fear-facing sibling (named by ApostateCD 2026-07-23); feeds
  Intimidation checks via its check-scoped ``target_check_type`` (the #767/#512
  check-contribution seam carries character + equipment + fashion menace into the
  roll); seeded in ``world/seeds/social_checks.ensure_menace_target``. Clothing/
  cosmetics/distinctions grant it exactly like allure.
- **poise** — keeping one's cool in social situations (named by ApostateCD 2026-10-26);
  scoped to the Composure check type (``ensure_poise_target``). Counts on every roll of
  that check (a condition's resist or break-free check pointed at Composure) and on a
  defender's social resist (#4720, ADR-4720). It does not reach the other checks that
  weigh the Composure stat (Concentration, Magic Defense). The row is authored content
  (named "Poise" on production, "poise" in the example seed) and is read by its scope,
  never by name; the Required content dashboard lists it when no active target is scoped
  to Composure.
- **the five levers** (#4394): `income`, `reputation_gain` (+ `_society`, `_organization`),
  `relationship_gain`, `comfort`, `fatigue_cost`, each its own category with a target of the
  same name, read at one seam each through `world/mechanics/levers.py` (allowance and asset
  payout, regard writes, affection shifts, the residence comfort read, the fatigue charge).
  Percent levers are percentage points on a gain or a charge; comfort is whole levels.
  _Avoid_: a second reader for any of them, or scaling a loss (a sting, conflict).
- **disguise sight** (#4396): the `disguise_sight` category, one target per `DisguiseKind`
  value (`mundane`, `magical`); the total eases the identification check against a
  disguise of that kind (`forms.services.identification.disguise_sight_ease`, #5337). Never a
  reveal. _Avoid_: true sight (a magic term), a second reader.
- **lever reading** (#5337): what a lever or botch immunity target reads as to a player,
  its words and whether its number is a `percent`, a `number` or `yes_or_no` (`ReadsAs`),
  from `world.mechanics.levers.lever_reading`. The unit lives beside the readers, never on
  `ModifierTarget`. The words are staff's own when the row has any (**player words**, below)
  and the code's otherwise.
- **player words** (#5654, ADR-5654): staff's own words for a modifier target
  (`ModifierTarget.player_words`), read by every card line, the sheet's Bonuses band and the
  distinctions list through `world.mechanics.levers.target_words`. Blank reads as a lever's
  words from code, or as the target's name. Written from a card's editor on the web or on the
  admin page; each replaced text is kept (`ModifierTargetTextVersion`). _Avoid_: display name,
  label (the frontend's word for the resolved text), renaming the target (code finds it by
  `name`).
Bare/unknown `ModifierSource` rows contribute NOTHING to totals (#909) — grants must
ride a recognized source (distinction effect, achievement reward, comfort, equipment).
_Avoid_: inventing an "Allure" Trait/skill row; it is a modifier target.

**durability** (#5350, ADR-5350-E):
How tough a thing is. A thing is tough when it holds a property that has a `PropertyDurability` row; the property's value is its toughness level, and `PropertyDurability.default_level` on the one default property covers a thing that holds none, so nothing is unbreakable. Staff set the repair cost and days on the same row. Not the item `durability` count (`ItemInstance`, the wear a tool takes), which is a different number.
_Avoid_: hit points, health (of a thing), armor class

**pool** (of a thing, #5350):
The damage a thing can take before it breaks: the toughness level's value on the HEALTH lane. `ObjectDamage.damage_taken` counts what it has taken and `broken_at` stamps the moment the pool empties; a repair project clears both. One pool per object, and an exit's pool stands for its bars while bars stand and then for its door.
_Avoid_: health bar, integrity (that is a conjured barrier's own count)

**retry limit** (#5350):
`ChallengeTemplate.once_per_scene` and `once_ever`, both off by default and counted per character. A scene's wait is scene memory, never a table; an `once_ever` limit is a `CharacterChallengeRecord` row.
_Avoid_: cooldown (a cooldown is the timed wait the line cooldowns keep), reroll (a retry is a new attempt, never a reroll of a roll)
