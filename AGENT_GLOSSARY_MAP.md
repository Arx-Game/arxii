# Arx II agent glossary map

Ubiquitous-language reference for agents and developers. This file holds the
**cross-cutting (root) terms** that span apps; each app keeps its own
`AGENT_GLOSSARY.md` next to its code for domain-local vocabulary. Definitions
describe what a term **IS**, not what it does; when synonyms exist one canonical
term is chosen and the rest are listed under `_Avoid_`.

## Per-app glossaries

- [character_sheets](src/world/character_sheets/AGENT_GLOSSARY.md) - also holds Bonuses band (#5206)
- [character_creation](src/world/character_creation/AGENT_GLOSSARY.md) - beat, life stage, unknown beat, frame, strike, route, the Final Touches terms, suggested life, clear the life, and Waiting sheet (#5206: the sheet a submitted character's player reads before approval, built from the draft)
- [magic](src/world/magic/AGENT_GLOSSARY.md) - also holds Thread perk, Perk points and Held perk (#4458, ADR-4458), Substance, Primum, Primum step, Sighting, Conjuring and Present (#5018, #5125, #5406), Charge step, Place condition, Fortified and Kind of source (#3771), technique marks (#5066), Acting aura (#4731), Glimpse Memory and Glimpse Card (#5292), and the Ultimates terms (#4098):
  Ultimate, Known ultimate, Readied ultimate, Reveal, Owned ultimate, Bond ultimate, Gift
  ultimate (#4118); the manifestation terms (#4118): Manifestation option, Character
  manifestation; the creation-personalization terms (#4099): Hold, Price, Early form,
  Personalized name; and Prepared Text (#4101); and Cosmetic Mage Scar (#4501); and Magical training points and Teaching fit (#4659,
  ADR-4659-B; replaced the #4457 Magic skill floor); and Thread level / level cap (#4585; one scale since #5091); and Drift, Drift correction, Conversion offer,
  Rite of settling (#4733, #5124); and Thread retune (#4735, slice 6 of #4672, reshaped by #5123); and the several-resonances terms (#5123,
  ADR-5123-A and B): Unsettled, Range before Unsettled (_Avoid_: room, headroom; #4751), Settled share, Leading resonance, Paying resonance; and the kindled-resonance terms (#5124, ADR-5124): Kindled (_Avoid_: stirred), Kindling situation, Kindled strength, Reflection, Embrace, Disown; and the earning terms (#5181, ADR-5181, partly superseded by ADR-5327): Drawing strength ("feed" is for Abyssal only), Earn rate, Learn rate; and the attested-gain terms (#5327, ADR-5327): Recorded act, Mark (replaces the Claim of #5181, which is gone), Proposal (a witness's pick that waits for the poser); and the Abyss terms (#5347, ADR-5347-A and B): Safe amount, Surplus, Containment roll, Infection, Forced burn (players read and type "burn" for every burn, ruling 2026-12-06; _Avoid_: stoke), Affinity edge, Thread-share kindling, Crowded aura; and the Sineating terms (#5177, ADR-5177): Mire (the corruption a Sineater carries for their Sinners, held per Sinner in `MireHolding`; _Avoid_: Mire share, burden share; replaces the Mire share of #5123), Sineating, Sinner, Sineater, Burden reflection, Absolve, Condemn, Succumb, Jackpot, Fall of a Sineater, Intrusive Thoughts, and the corruption Compulsion (not the conditions app's `Compulsion` model); and the resonance-in-casting terms (#5231, ADR-5231): Worked in (the one resonance a cast is made in; _Avoid_: cast in), Own-side range (a Primal character's range on the side she leans to; _Avoid_: room, headroom), and Earn rate now read by the resonance earned; and the affinity-skill terms (#5308, ADR-5308): Affinity skill (Villainy, Heroism, Reflection; the Primal skill Reflection is not the Reflection pose or the creation step), Bonus resonance check, Resonance worth, Trickle, Trickle harvest, Reach (since #5327 a pose that names a resonance and no act; one that points at an act is a Mark); and the teaching terms (#5326, ADR-5326): Taught skill (_Avoid_: favored skill; not `favored_affinities`), Teacher, Governed skill, Self-study (of a magical skill); and the magic check terms (#5394, ADR-5394): Magic check (the roll of a technique: the Path's stats and the technique skill; _Avoid_: cast, cast check, personal check), Path stat, Path's magic skill, and Anima Check (now only the anima ritual's own stat and skill); and Damage size (#5424, ADR-5424-B); and Lesson bonus (#4456, ADR-4456); and the declared-mood terms (#5614, ADR-5614): Declared mood (_Avoid_: emotion, reach), Depth (_Avoid_: intensity, stacks); and the clear-moment term (#5618, ADR-5618): Clear moment (_Avoid_: discovery for the feeling of revelation)
- [covenants](src/world/covenants/AGENT_GLOSSARY.md) - also holds the #4581 vow added effect terms
  (ADR-4581-A): Vow added effect, Upgrade (of a vow added effect), Added-effect firing
  (_Avoid_: vow rider, vow switch); and Focus pick (a thread perk made for a vow, #4458) and Combat style (#4759, ADR-4759)
- [help](src/world/help/AGENT_GLOSSARY.md) - Help entry, Mouse-over text, Alias (of a help entry), Earlier version, Edit switch (#5346, ADR-5346)
- [scenes](src/world/scenes/AGENT_GLOSSARY.md), also holds Scene level (#5405) and the #4418 playing-the-cast terms (ADR-4418):
  Cast list, Crowd voice, Resist card, Flipped roll (_Avoid_: "cast" alone for the list, which is a technique cast);
  and the #4889 face terms (ADR-4889): Placeholder portrait, Mask description, Face portrait
- [combat](src/world/combat/AGENT_GLOSSARY.md), also holds the #4091 allegiance terms, and hop budget, tactics level and move plan (#4607), the waiting strike (#4608), unanswerable attacker, progress guarantee and bash (#4609), the encounter state ping (#4644), and dodge, dodge plan and area attack (#4676), and rolled surge, surge tuning, degree band and taunt potency (#4737, ADR-4737), and feeding condition (#4739), and steadying and compulsion resist (#4802), and Strike and strike skill (#4858), and turn blink (#5019), and dodge settings (#5066), and thrown Strike, enchanted Strike, technique roll and wall (#5026), and the level terms (#5424, ADR-5424-B), and Taunted (#5328): Damage level, Toughness, Impact roll, Attack shape, Resistance profile
  (ADR-4091): Allegiance (stored vs effective), Turned, Won over, Bind window; (ADR-4120)
  Settled round; (ADR-4147) Spectacle, Spectacle kind; and (#4581, ADR-4581-A) Added-effect firing
  (the once-per-round / once-per-fight vow effect ledger)
- [standoffs](src/world/standoffs/AGENT_GLOSSARY.md) (#4145, ADR-4145-A, ADR-4361-A,
  ADR-4373-A, ADR-4415-A, ADR-4441-A): Standoff, Group, Named NPC group, Language gate, Drive, Cause, Cause
  effect, Clock, Broken-hold re-test, Faction, Faction rule, Angle, Association, Affiliation,
  Placement, Proposal, Terms, Approach, Read/Press, Profile (a player character's opt-in, #4441)
  (_Avoid_: motive, reaction, regard rule, spark, ask, hook, aura, sway, persona opponent,
  aggro, re-aggro, timer)
- [battles](src/world/battles/AGENT_GLOSSARY.md)
- [conditions](src/world/conditions/AGENT_GLOSSARY.md), also holds the #4091 settle terms, and vulnerability, control-loss trigger, compulsion and band (#4802) (the corruption Compulsion of #5177 is a different thing, in the magic glossary), and capability level and way of perceiving (#5350, which retired the capability ladder), and Sight (a capability since #5423), Aura veil and Revealed by (#5423), and the Break Free terms (#5353, #5354; the word for people since 2026-12-06, where the code names still say `struggle`): Break Free meter, Break Free roll, Break Free band (a condition's own row per outcome, #5347), Rally (one action in a scene or a fight)
  (ADR-4091): Settle, Settle pool, Hold strength; and (ADR-4120) Settled round / Settle round
  effects
- [vitals](src/world/vitals/AGENT_GLOSSARY.md) - also holds Certain death (deferred) (#4098), Mend fraction (#4600), Wound, Minor wound, Major wound and Healable share (#5436)
- [worship](src/world/worship/AGENT_GLOSSARY.md) - also holds the #4333 favor terms
  (ADR-4333-A): Favor, Invocation, Earning rate, Favor modifier; and the pledge terms (slice 2,
  ADR-4362): Pledge, Favor target, Deed, Sacrifice, Pledge credit, Closing rite, Lapse; and
  the answer terms (slice 3, ADR-4333-B): Answer, Sacrifice line, Held answer, and the
  amended Vision; and the steward terms (slice 4, ADR-4333-C): Steward, god sign, Catalogue
  clue; and the live route (slice 5): Live route / live answer; and the worn-piece terms
  (#4520): Worn piece, Resonance fed; and the slice 4 terms (#4530): Requested item, Relic
  ease; and the being pact terms (#4341, ADR-4341; code in `world/pacts`): Pact (being pact,
  follower pact), Pact offer, Pact commitment, Holder, Pact period, Patronage, Chosen, Patron
  target (_Avoid_: bond, compact, contract, terms, obligation, vow, oath, tithe, debt, deal); and the #4349 intervention terms (ADR-4349): Divine Intervention (one graded roll),
  Backfire, Lesser answer, Intervention pool, Owed favor, Minimum wait
- [ceremonies](src/world/ceremonies/AGENT_GLOSSARY.md)
- [estates](src/world/estates/AGENT_GLOSSARY.md)
- [checks](src/world/checks/AGENT_GLOSSARY.md) - also holds defenseless and level table (#5350), Favor as a modifier source (#4333); band position, the slide and own standing (#4601; the hopeless pin was removed by #4723); and modifier level, size, value table, level baseline, taper and lane (#4594), and size fraction, level width, level tier and tier bonus (#5093), with worn items' level from quality (#4628) and distinctions' from their holder (#4638); the stat lane (#4726); niche and botch immunity (#4386); and check card, difficulty word and rank gap (#5373); and Level share, Size ladder and Level term (#5424, ADR-5424-B)
- [mechanics](src/world/mechanics/AGENT_GLOSSARY.md) - also holds durability, pool and retry limit (#5350), the favor categories and
  `ModifierTarget.target_being` (#4333), and maneuver effects and effect kinds (#4783), and
  Application (way of moving, dodges), movement source, strength and reach band (#5066), and the botch_immunity
  category's scope fields (#4386), and Volatile, PropertyDetonation and Set off (#4154)
- [progression](src/world/progression/AGENT_GLOSSARY.md) - also holds the development cost curve, the one geometric scale every levelling trait pays on (#5093)
- [classes](src/world/classes/AGENT_GLOSSARY.md)
- [societies](src/world/societies/AGENT_GLOSSARY.md) - also holds the Almanach de Catenys, and title station, chartered fief, claim and pledged liege (#4983), layout and place-name bank (#4986), and Domain (land at barony and county only), hinterland, rural pool, Capacity, Dormant and Regional event (#5069)
  feudal-ladder builder terms (#3983): Almanach de Catenys, Rung (stub, canonical in areas),
  Seat, Hall, Land Shape, Demesne, House State, Household, Contested Title, and (#3983 Plan B
  Task 7) Claim Grants, Definer Place, Capital (canonical; areas holds a stub), Claim Tier, and (#4982)
  Undefined House, Define (a house) and Definer, with founder / founding / found a house as `_Avoid_`
  (the glossary notes the old wire and column names that stay: `founder_relation`, `founder_is_heir`,
  `?for=founder`) (though `OriginTemplate.max_claim_tier` itself is a `character_creation` field —
  `character_creation` now has `src/world/character_creation/AGENT_GLOSSARY.md` (#4124: beat, life stage, unknown beat, kept beat, told background, maturation floor; #5178: Background, the one free text a player writes at Final Touches); see houses.md's Definer mode
  section)
- [realms](src/world/realms/AGENT_GLOSSARY.md)
- [relationships](src/world/relationships/AGENT_GLOSSARY.md), including Bond depth, the one bond measure every kind of help reads (#5354)
- [secrets](src/world/secrets/AGENT_GLOSSARY.md)
- [justice](src/world/justice/AGENT_GLOSSARY.md)
- [clues](src/world/clues/AGENT_GLOSSARY.md)
- [codex](src/world/codex/AGENT_GLOSSARY.md)
- [stories](src/world/stories/AGENT_GLOSSARY.md)
- [boundaries](src/world/boundaries/AGENT_GLOSSARY.md)
- [companions](src/world/companions/AGENT_GLOSSARY.md) - also holds Savaged (#3652),
  the companion-defeat pool's condition for surviving a lethal mauling
- [gm](src/world/gm/AGENT_GLOSSARY.md) - also holds the GM Prompt Queue terms (#4101):
  GM Prompt, Narratable Event, GM Prompt Filter, Prompt Narration; and Guide (#4418, ADR-4418;
  _Avoid_: helper, co-GM, assistant GM)
- [flows](src/flows/AGENT_GLOSSARY.md) - the authoring-API vocabulary (#3417); root Flow/Trigger/Event terms stay in this file's Architecture seam section
- [roster / kinship](src/world/roster/AGENT_GLOSSARY.md) - the #4418 playing-major-NPCs terms (ADR-4418): Story NPC, Staff-held Story NPC (#5439), NPC roster, Loan, Owner, Template (_Avoid_: major NPC, held NPC); character slots, original vs roster character, freeze / give up (#3996); Acting persona, the face a web request acts as (#5593, ADR-5593; _Avoid_: viewer, observer, a parameter naming the caller's own character); the family page, the roll, the tree name, no tier words on player kin surfaces (#4209); also holds the CG Lineage-step
  terms (#3617): Upbringing, Family Path, Prompt (Upbringing), Choice (Upbringing), Family
  Kind, Influence, plus (#3648) Family Template, Vacancy, Importance / Presumed importance,
  Served house, (#3660) Connection, Anchor, Stance, Follow-up, Question kind, (#3675)
  Offer, Opener, Arrives as, Chapter, Tradition state, Standard lines, Schooling line,
  Closed by route, and (#3983) Believed Dead. Character Creation's own terms live in its
  glossary file, listed above.
- [species](src/world/species/AGENT_GLOSSARY.md) - also the #5612 layered species terms: layered species, base species ("Life Before Undeath"), born into the layer (ADR-5612)
- [missions](src/world/missions/AGENT_GLOSSARY.md), incl. MissionTheme (#5124) and Mission level (#5405)
- [journals](src/world/journals/AGENT_GLOSSARY.md)
- [npc_services](src/world/npc_services/AGENT_GLOSSARY.md), incl. the #2827 tier-ladder terms and the anima ritual teacher (#5603)
  and a pointer to where the #4091 allegiance terms actually live (combat and conditions, above); and (#4457, ADR-4457-A)
  Skill course / Course enrollment (_Avoid_: remedial training, TRAIN offer for a course)
- [tasking](src/world/tasking/AGENT_GLOSSARY.md)
- [tavern_games](src/world/tavern_games/AGENT_GLOSSARY.md)
- [tarot](src/world/tarot/AGENT_GLOSSARY.md)
- [currency](src/world/currency/AGENT_GLOSSARY.md)
- [beta_reset](src/world/beta_reset/AGENT_GLOSSARY.md)
- [achievements](src/world/achievements/AGENT_GLOSSARY.md)
- [goals](src/world/goals/AGENT_GLOSSARY.md) - Goal, Goal Points, Goal number (goals are one numbered list; Goal Horizon, short term and long term, was removed 2026-12-06), Journal entry (about a goal, a like or a struggle, or nothing), Goal bonus use (#5381)
- [quirks](src/world/quirks/AGENT_GLOSSARY.md) - Quirk, Like, Struggle (the negative quirk, named Hang-up before 2026-12-05; the conditions system's word for a character fighting off a condition is Break Free since 2026-12-06, and only its code names still say `struggle`), and Entry, the word for a like, a struggle or a goal where the three share a rule (#5381); also Reverie and Reverie source, and Check context, Tagged check, Tag, Record, Journal entry about a quirk, Crashout, Dismay, Crashout condition and Social check; Entry names, the one row per kind that holds what people read for it; the visibility terms are in the secrets glossary
- [fatigue](src/world/fatigue/AGENT_GLOSSARY.md) - Fatigue pool, Capacity, Endurance, Regain, Wipe, Sleep wipe, Regain percent, Others present (#5381)
- [game_clock](src/world/game_clock/AGENT_GLOSSARY.md) - Clock jump, Age handling, Birth-year shift (#5248, ADR-5248)
- [items](src/world/items/AGENT_GLOSSARY.md) - also holds Keepsake and Trophy (#4530), and natural weapon (#4898), and also protects against and can be thrown (#5026), and item template family (#5041), and Primum item and Carried substance (#5125), and Worn condition (#5074), and Capability grant (item) (#4445)
- [traits](src/world/traits/AGENT_GLOSSARY.md)
- [areas](src/world/areas/AGENT_GLOSSARY.md) - also holds Rung (#3983), the canonical
  feudal-ladder-step definition Almanach de Catenys vocabulary (societies glossary) points back to,
  plus Ward (#3983 Plan B, `AreaLevel.WARD` vs. the unrelated household Ward position) and a
  Capital stub pointing to societies' canonical entry
- [areas/positioning](src/world/areas/positioning/AGENT_GLOSSARY.md) - also holds wall integrity and the walker rule (#4606), and traversal, hop and strike reach (#4607), and roofed position, screened position and grounding (#4608), and held ground, pass and player traversal (#4663), and place area, square and map terrain (#4670), and feature type, feature, reach and stunt (#4675)
- [buildings](src/world/buildings/AGENT_GLOSSARY.md)
- [locations](src/world/locations/AGENT_GLOSSARY.md)
- [apartments](docs/systems/apartments.md) (#5819): Circle (the staff-made room a site's buildings open off), Apartment room (one character's bedroom; _Avoid_: flat, dorm room, quarters), Hall (a corridor of up to 20 bedroom doors), Wing (a hall's place on its floor: central or one of the eight directions)
- [forms](src/world/forms/AGENT_GLOSSARY.md) - also holds Audere alternate self (#4731); and feature, striking feature and quality (#5283, replacing distinctive, feature quality tier and feature points); and Details box, Kit disguise and Oddities (#5403); and Study and Finding (#5423); and Uncanny color, Natural coloring, Color band and Pattern (#5611)
- [ships](src/world/ships/AGENT_GLOSSARY.md)
- [assets](src/world/assets/AGENT_GLOSSARY.md)
- [distinctions](src/world/distinctions/AGENT_GLOSSARY.md) - also holds rank size, the size a sized effect steps to at a rank (#4660), and Presence rule (#5381)
- [narrative](src/world/narrative/AGENT_GLOSSARY.md) - also holds Scar entry line (#5422, ADR-5422-A) and Line cooldowns (PR #5505)
- [boards](src/world/boards/AGENT_GLOSSARY.md)
- [messengers](src/world/messengers/AGENT_GLOSSARY.md) - IC missives (#3289): Missive, Transmission method, Messenger, Undeliverable, Attachment resolution (_Avoid_: letter, mail for an IC missive)
- [channels](src/world/channels/AGENT_GLOSSARY.md) (#3299, ADR-3299): Channel (OOC only), ORG channel, Speaker,
  Display tenure, Subscription, Muted channel, Channel ban (_Avoid_: IC channel, account handle)

## Relationships (how the root concepts connect)

Both the web frontend and telnet converge on **`action.run()`** — the **Seam**. An
**Action** owns its prerequisites and execution and calls **Service Functions** for
state changes; **Commands** are the thin telnet layer. **Flows** are a separate
reactive layer where **Triggers** run flows in response to **Events**. A **Check**
resolves an attempt through the rank/chart/outcome pipeline into a graded
**CheckOutcome** that draws from a **Consequence Pool**; **Modifiers** adjust it. A
**Round** (action-driven) sequences declarations inside a **Scene**; **combat** is
one specialization. **Personas** are the IC identities that own reputation and
appear in scenes; **Threads** are the magic currency that anchors to traits,
techniques, sanctums, relationships and other targets. A **Tie** is two people: each
**Side** names the other with **Labels** at one of three forward-only awareness stages,
both sides pool one **Depth** grown by scenes together and weekly AP, and each side
claims its own **Tier** with a capstone journal entry and XP. Progression runs along a
**Path** of **Levels**, narrated as **the Durance**, measured by **Legend** and
awarded live through **Renown**.

## Architecture seam

**Action**:
A self-contained unit of game behavior (`src/actions/`, base class `actions.base.Action`)
that owns its own prerequisites (permission checks) and execution; anything a player
can do is a real Action. _Avoid_: command, handler.

**Seam**:
The single `action.run()` doorway that both the web dispatcher and telnet commands
converge on, so one Action serves both interfaces. _Avoid_: entrypoint, gateway.

**Service Function**:
A function in `src/flows/service_functions/` that performs an actual state change;
Actions and Flows call service functions rather than mutating state inline. _Avoid_: helper, util, manager method.

**Command**:
The thin telnet-compatibility wrapper (`src/commands/`) that declares its typed line as `forms`
and calls `action.run()`; it carries no business logic and no parser of its own. _Avoid_: action.

**Input**:
One thing an Action takes, declared by name in `Action.inputs` (#5350, ADR-5350) as a kind:
Target, Tool, Record, Choice, Number, Flag or Text. A command or a web control reads it, and
`bind_inputs` finds, reads and checks it the same way for both. A player types an input as a
plain word. _Avoid_: argument, parameter, kwarg.

**Shape**:
The one rule for what a Target, Tool or Record input may be (`src/actions/inputs/shapes.py`):
`admits` is the rule, `named` finds what typed text names, `offered` is the web picker's list.
_Avoid_: filter, resolver.

**Form**:
Where one Action's inputs sit in a typed line: the verb and sub-verb, the head, the clauses,
then switches and `name=value` options. A Command declares `forms`, and `parse_line` is the one
parser. _Avoid_: syntax string, usage block.

**Requirement**:
What an act needs of an input or of the actor (`HasCapability`, `HasProperty`, `Open`,
`IsItem`), checked beside the shape. A miss is refused with a shared line and a reason.
_Avoid_: precondition, gate (a Prerequisite is the older check on the action itself).

**Named free text**:
A Text input typed in a clause whose word is a name ending in `=` (`note=`, `reason=`,
`description=`). It runs to the next such word or the end of the line and keeps its spacing.
_Avoid_: keyword argument, option text.

**`many`**:
A flag on an input that lets it take a list: typed as comma-separated entries, sent by the web as
a list, each entry found and checked as one value would be. _Avoid_: multi-select.

**Pair**:
An input kind of two parts typed `a:b` and bound to `PairValue(first, second)`, each half any
input kind. `cast` pulls and burns are `many` Pairs. _Avoid_: tuple argument.

**ActionRef / dispatch_player_action**:
The reference and dispatch path by which the web frontend names an Action (by registry
key) and routes intent through the seam. _Avoid_: command string.

**SCENE_ADAPTIVE**:
The `ActionBackend` for actions that work both inside a combat/scene round and outside
one (e.g. a standalone technique cast); the round rules decide immediate, deferred, or
blocked execution. _Avoid_: combat-only, always-immediate.

**Flow**:
A database-defined workflow (`FlowDefinition` + steps) in the reactive layer that
executes game logic in response to events. _Avoid_: script, pipeline.

**Trigger**:
A `TriggerDefinition`/`Trigger` that listens for a named **Event** and runs a Flow in
response. _Avoid_: signal, hook, listener.

**Event**:
A named occurrence (`EventName` choice) emitted during play that Triggers can react to;
the codebase uses explicit service-function calls, not Django signals. _Avoid_: signal.

**Object State (BaseState)**:
A mutable wrapper (`flows.object_states.BaseState` and subclasses like `CharacterState`,
`RoomState`) placed around an Evennia object during flow execution to expose dynamic
permissions and scene state. _Avoid_: proxy, adapter.

**Behavior**:
A reusable package of game logic attached to an object that supplies actions/handlers
it can participate in. _Avoid_: mixin, component.

**Interaction Echo**:
The plain compatibility text line a producer sends for telnet alongside a submission it
also records as a structured **Interaction**. It is tagged `{"type": <mode>,
"interaction_echo": True}` (`core.wire_options`, ADR-0306) so a structured client drops
it and renders the Interaction instead. _Avoid_: duplicate pose, legacy line.

**Lifecycle Frame**:
A `text` frame typed `lifecycle` that reports a puppet milestone (`become`, `switch`,
`puppet`) rather than story content; the web client treats it as a session state change
and adds no feed note. _Avoid_: system message, login text.

**Enhancement / Effect**:
An `ActionEnhancement` links a source (item, condition, technique) to a base Action and
contributes typed **Effects** (handlers in `actions/effects/`) that modify how the action
resolves. _Avoid_: buff, modifier (Effect is the action-layer term; Modifier is the
mechanics-layer term).

## Stories & missions: the scenario graph (#3565)

**Scenario / Scenario Graph**:
`world.missions`' authored option -> check -> tier -> consequence -> next node graph
(`MissionTemplate`/`MissionNode`/`MissionOption`/`MissionOptionRoute`) is a shared
primitive, not owned by either app (ADR-0258). **Scenario** is the GM-facing name used on
the stories side (a story beat's "Design scenario" action, the scene's Scenario Card/rail);
**scenario graph** is the code and glossary term for the primitive itself, used whether the
wrapper is a story beat (`StoryScenario`, see the stories glossary) or a mission (below).
_Avoid_: GM choice (the runtime transition-picking mode this work retires - see Beat
Outcome Key in the stories glossary and `docs/adr/0258-story-beats-reuse-the-mission-
scenario-graph.md`), option engine (there is exactly one, shared by both wrappers).

**Mission** (as a wrapper):
A scenario graph in its **quest** wrapper - the giver economy (`MissionTemplate`'s
cooldown, draw weight, era replacement, visibility) plus contract bookkeeping
(`MissionInstance`'s report style, ransom target). See the missions glossary's Mission
entry and the stories glossary's StoryScenario entry for the sibling story-beat wrapper.
_Avoid_: scenario (a mission with a giver is not what "scenario" names - reserve that word
for the graph wrapped in a story beat).

**Trial** (#4343):
A mission whose good outcome tiers make a codex entry known, train or grant the technique it
opens, and apply a cost. No trial model; see the missions glossary's Trial entry and the magic
glossary's Cosmetic Mage Scar. _Avoid_: reveal (that is the Audere ultimates' set).

## Identity

**Persona**:
An in-character identity a player presents (`PRIMARY` / `ESTABLISHED` / `TEMPORARY`);
reputation and IC-meaningful state hang off the Persona, never the account. _Avoid_: character, alt, mask.

**CharacterSheet**:
The source-of-truth anchor for a character's mechanical data (traits, vitals, sheet
state) that personas and forms compose over. _Avoid_: profile, stats blob.

**Guise**:
A projected fake overlay (a mask/disguise/illusion) shown over the real form; it reverts
to the current real form when pierced. _Avoid_: disguise, alias.

**Roster**:
A category group of characters (Active, Inactive, Available, etc.) used for character
lifecycle and applications. _Avoid_: cast list.

**RosterEntry**:
The bridge record linking one character (ObjectDB) to its Roster. _Avoid_: membership.

**RosterTenure**:
A player↔character relationship over a span of time, carrying anonymity (player number)
and approval data; `end_date` null means current. _Avoid_: ownership record.

**Channel**:
A persistent named out-of-character chat room (PUBLIC, ORG or STAFF, `world.channels`).
Always OOC; a player speaks in one as a roster tenure they choose, never as their account
(#3299, ADR-3299). _Avoid_: "IC channel" for say/pose/whisper, Evennia channel.

**Two-factor authentication (2FA)**:
The player-facing name for an account's second sign-in factor (TOTP plus recovery
codes), opt-in and never required (#3591, ADR-0266). `MFA` is allauth's code-level
name for the same feature and stays in code (`MFA_ADAPTER`, `MFA_SECRETS_KEY`,
`allauth.mfa`); player-facing copy always says 2FA. _Avoid_: "MFA" in copy.

**Reauthentication**:
allauth's recent-sign-in window: a sensitive account change (adding an email,
enrolling or disabling 2FA) is refused with a 401 until the player re-proves
identity with their password or a 2FA code, inside a five-minute window of their
last sign-in (#3591). _Avoid_: confirm password, sudo mode.

**Pending email change**:
The unverified second `EmailAddress` row that exists between a player changing
their email and verifying the new address, under `ACCOUNT_CHANGE_EMAIL`; it
promotes to primary and replaces the old address on verification, and there is
never more than one on an account (#3591). _Avoid_: secondary email.

## Resolution

**Check**:
A resolved attempt run through the rank/chart/outcome pipeline; it exposes a graded
outcome and never leaks raw roll numbers. _Avoid_: roll, dice check.

**CheckType / CheckRank / ResultChart / CheckOutcome**:
A **CheckType** is the database-defined kind of check (weighted traits + aspects); a
**CheckRank** names a rank, the level someone is acting at (rank N starts at the level-N baseline total, #5093, ADR-5093); a **ResultChart** maps the rank difference
and points to a graded **CheckOutcome**. Level rides both sides of every check (#2707,
ADR-0166, numbers superseded by ADR-5093): a guaranteed level-points term on the roller's side, and one of two mutually
exclusive helpers (level opposition / resist increment — see [checks
AGENT_GLOSSARY](src/world/checks/AGENT_GLOSSARY.md)) on the opposing side. Combat's own
per-opponent level axis (distinct from tier) has its full entry in [combat
AGENT_GLOSSARY](src/world/combat/AGENT_GLOSSARY.md). `rank_difference = roller_rank -
target_rank`, positive favors the roller (ADR-0165). _Avoid_: difficulty class, DC,
pass/fail.

**Check card / Difficulty word / Rank gap** (#5373, ADR-5373-A):
A **check card** is what a screen shows about a check before it is rolled; its **difficulty word**
is the name of the result chart the check is read on (Trivial to Impossible), shown with the
**rank gap**, the whole number of ranks between the roller and the difficulty (`Hard (-1)`). A
difficulty is never shown as a number of points. See [checks
AGENT_GLOSSARY](src/world/checks/AGENT_GLOSSARY.md). _Avoid_: difficulty number, DC, grade,
difficulty indicator.

**Extra trait term** (#4450, ADR-4450):
A trait and weight a caller adds to one roll on top of its **CheckType**, scored like an extra
trait row. See [checks AGENT_GLOSSARY](src/world/checks/AGENT_GLOSSARY.md). _Avoid_:
bonus skill, synthetic check type.

**Consequence Pool / graded outcome**:
The authored pool of consequences a graded outcome draws from; difficulty comes from
authored model/config fields routed through the pool, never hardcoded constants or binary
pass/fail. _Avoid_: loot table, success/failure flag.

**Capability**:
A gating ability that determines whether a character may attempt or benefit from
something, granted by conditions, progression, or a technique's cast. _Avoid_: permission, perk.

**Capability grant** (#5503, ADR-5503):
What one cast of a technique can do; knowing the technique gives none of it. An action the
grant opens casts the technique and pays its anima; a lasting power is a cast's applied
condition; a species-wide one is the species grant's benefit condition. _Avoid_: "passive
technique", "standing grant". Full entry: [magic AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md)
("Capability grant").

**Challenge / ChallengeInstance**:
A **Challenge** is the authored obstacle definition resolved through checks; a
**ChallengeInstance** is one live instantiation against participants. _Avoid_: encounter (combat-specific), test.

**Modifier / ModifierTarget**:
A **Modifier** adjusts a resolved value; its **ModifierTarget** names which derived value
or check the adjustment applies to. _Avoid_: bonus, buff.

**Round / RoundContext**:
A **Round** is one action-driven cycle of declarations; the **RoundContext** is the seam
object carrying its mode and state. Rounds advance on actions, never on wall-clock time
(dangerous progression must never advance while AFK). _Avoid_: turn timer, tick.

**Round mode (OPEN / POSE_ORDER / STRICT)**:
The resolution mode of a Round — **OPEN** (free declaration), **POSE_ORDER** (informal
turn order), or **STRICT** (enforced order); a danger round is `STRICT` specialized with
`DANGER`. _Avoid_: forced mode, combat mode.

**Focused vs Secondary action**:
Within a round a character takes one **focused** action plus up to two **secondary**
actions; focused-vs-secondary is the per-round choice, not a trait of the technique.
_Avoid_: passive (for "secondary"), main/off (for the pairing).

## Four character primitives

**Distinction**:
An authored, individualizing trait-tag that marks what makes a character particular
(and can anchor threads/checks). _Avoid_: feat, tag.

**Condition**:
A time-bound state applied to a character (template → instance → stage) that can alter
checks, capabilities, or behavior. _Avoid_: status effect, buff/debuff.

**Resonance**:
A magical affinity-tied charge a character earns and spends (a `balance` with
`lifetime_earned`); resonance gains feed dramatic and progression mechanics. _Avoid_: mana, essence.

**Secret**:
A piece of concealed canon scoped per knower; the `secrets` app stays dependency-free and
other systems FK into it. _Avoid_: rumor, mystery.

## Covenants

**Court Pact**:
The per-(Court covenant, servant) sworn-fealty bond carrying the master's `granted_pull_cap`; the
cap bounds the servant's Court-role thread pull level. The grant is the gate: no active pact → an
effective cap of 0 → cannot pull. _Avoid_: mentor bond, patron, indenture.
Full entry: [covenants AGENT_GLOSSARY](src/world/covenants/AGENT_GLOSSARY.md).

**Court Regard Pull Modulation** (#1831):
A Court servant's COVENANT_ROLE thread pull can be empowered by the Court leader's signed
`NpcRegard` (#1717) for the pull's live target, sign-directed by the pull effect's authored
`RegardPolarity` (offensive/protective/neutral). Wired through the magic app's per-`target_kind`
Pull Target Modulation seam (`apply_target_modulation`) — one of two rules registered today
(the sibling `RELATIONSHIP_TRACK` rule, Relationship Bond Pull Modulation, is unconditional
and unsigned — see the magic AGENT_GLOSSARY).
_Avoid_: regard bonus (the polarity match gates empowerment, not the raw regard value).
Full entry: [magic AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md) ("Regard Polarity", "Court
Regard Modulation", "Relationship Bond Pull Modulation", "Pull Target Modulation"); covenants-side
framing in [covenants AGENT_GLOSSARY](src/world/covenants/AGENT_GLOSSARY.md).

**Focus pick** (#4759):
A thread perk made for a vow (`VowFocusPick`, a proxy of `ThreadPerk`; #4458): a holder buys it
with the perk points her vow thread earns, and the vow rows pointing at it through `focus_pick`
reach only holders whose thread holds it while it is active. Priced from its value and limits.
The pick levels 10, 20 and 30, the per-level budget and the Rite of Re-swearing are gone.
_Avoid_: talent, feat, perk.
Full entry: [covenants AGENT_GLOSSARY](src/world/covenants/AGENT_GLOSSARY.md).

**Combat style** (#4759, ADR-4759):
How a character was taught to fight with magic (`CombatStyle` on `CharacterSheet.combat_style`):
a Defense Style and an armor share (they replaced the per-vow defense profile, #4975), and (#4884) a style
skill, a hit stat, its Traditions, vows (#5961: or every one of either) and gear kinds; chosen in creation from the
Tradition's styles (#4921). _Avoid_: technique
style (`TechniqueStyle`, how a Path or Gift casts).
Full entry: [covenants AGENT_GLOSSARY](src/world/covenants/AGENT_GLOSSARY.md).

**Style lapse** (#4884):
A combat style's skill not counting on one roll: a weapon, worn armor or held vow the style
does not list. _Avoid_: style penalty.
Full entry: [covenants AGENT_GLOSSARY](src/world/covenants/AGENT_GLOSSARY.md).

**Maneuver effect** (#4783):
One named part of a combat maneuver with one number (Charge damage, Cover escape bonus, Succor
partial protection and so on), a row of the fixed `ManeuverEffect` catalog. A `ModifierTarget`
scoped to one effect, or to an **effect kind** (to hit, damage, reach, escape bonus, partial
protection, morale, surge intensity), lets any modifier source change it. _Avoid_: maneuver stat,
action scaling.
Full entry: [mechanics AGENT_GLOSSARY](src/world/mechanics/AGENT_GLOSSARY.md).

**Technique scope** (#4822):
A narrowing on a "maneuver_effect" `ModifierTarget` to one technique, gift, technique function,
damage type or resonance (they combine; unset means any). It lets a modifier change a technique's
damage, or the severity or duration of the conditions it applies. _Avoid_: technique filter.
Full entry: [mechanics AGENT_GLOSSARY](src/world/mechanics/AGENT_GLOSSARY.md).

**Opponent scope** (#4823):
A narrowing on a "maneuver_effect" `ModifierTarget` to the opponent's property or condition (the
condition's target, for condition severity and duration). Follows the technique scope rules and
combines with them. _Avoid_: target filter, enemy scope.
Full entry: [mechanics AGENT_GLOSSARY](src/world/mechanics/AGENT_GLOSSARY.md).

**Opponent facts** (#4823):
The properties and active conditions an opponent carries, as an opponent-scoped target sees them,
read only when such a target exists. _Avoid_: opponent snapshot.
Full entry: [mechanics AGENT_GLOSSARY](src/world/mechanics/AGENT_GLOSSARY.md).

**Technique effect context** (#4822):
What one cast is, as a technique-scoped target sees it: the technique, its gift and parent gift,
its functions, the caster's resonances for the gift and the resolved damage type. _Avoid_:
technique snapshot.
Full entry: [mechanics AGENT_GLOSSARY](src/world/mechanics/AGENT_GLOSSARY.md).

**Vow-scaled maneuver effect** (#4783):
A `VowStatScaling` row on a "maneuver_effect" target (such as "Rally: surge intensity"): the
holder's thread rung (whole steps of 10 thread levels) x `bonus_per_level` is added to that
maneuver effect. Replaced
`CovenantRoleActionScaling`. _Avoid_: surges given, covenant scaled action, action scaling.
Full entry: [covenants AGENT_GLOSSARY](src/world/covenants/AGENT_GLOSSARY.md).

## Combat-magic surface (#1584)

**Allegiance**:
Which side a `CombatOpponent` fights on — `ENEMY` (hostile to PCs, the default) or
`ALLY` (fights for the party). Mutable: summons create `ALLY` opponents; future charm
or switch-sides flips an existing `ENEMY`. One `CombatOpponent` model covers both cases
(ADR-0059). _Avoid_: faction, team (as names for which side a `CombatOpponent` fights
on). Faction is a standoffs term: how a group views a character (see the standoffs glossary).

**Summon** (in-combat):
An `ALLY` `CombatOpponent` summoned during combat by a technique
(`CombatOpponent.allegiance=ALLY`, `summoned_by` FK → `CharacterSheet`,
`bond_expires_round`). It attacks `ENEMY` opponents via
`CombatOpponentAction.opponent_targets`. The per-app glossary (combat) has
the full entry. _Avoid_: familiar, pet, companion (for the in-combat row).
DISTINCT from **GM Summon** below — the two are unrelated mechanics sharing an
English word only.

**GM Summon** (#3071):
A consent-prompted GM invitation moving a player to the GM's scene room —
`SummonPlayerAction` creates a `gm.GMSummonOffer`; the target accepts
(`AcceptGMSummonAction`, moves them) or declines (`DeclineGMSummonAction`,
no-op) — never a unilateral GM move. DISTINCT from in-combat **Summon** above
(that's a summoned `CombatOpponent`, not a player relocation). _Avoid_:
teleport, GM-fiat move (implies no consent gate).

**Intangibility** (conditions gate):
The untargetable-in-combat status conferred by a `ConditionInstance` whose
`ConditionCategory.grants_intangibility` is `True`. Checked by `is_untargetable(objectdb)`
in `world/conditions/services.py`. Seeded as Ghostform and Earthmeld by the effect palette.

**Reactive interceptor**:
A mutation-only `DAMAGE_PRE_APPLY` flow handler: force-field (`absorb_pool`, priority 10),
reflect (`reflect_damage`, priority 20), or blink (`blink_dodge`, priority 30). Sets
`payload.amount = 0` on success; fizzles on insufficient `reactive_anima_cost`. No
`CANCEL_EVENT` child step — mutation-only (ADR-0060).

**Effect palette**:
The seeded set of nine castable combat effects (`ensure_effect_palette_content()` in
`world/magic/effect_palette_content.py`). See the magic per-app glossary for the full entry.

**Guardian reaction** (#2207):
The declared protect-with-technique reaction armed via `declare_interpose(technique=...)`.
Interpose (a plain `declare_interpose(technique=None)`) is its mundane case, rolling
best-of Reflexes/Melee Defense; supplying a known technique that classifies to a
non-`redirect` protective flavor (`world.magic.services.targeting.protective_flavor`)
instead rolls the guardian's own cast check and pays anima, not fatigue (ADR-0118). The
combat per-app glossary has the full entry. A **Standing guard** (#4584, ADR-4584-A) is
the same mundane interpose made by a `source_guards_bearer` condition instead of a
declaration: it spends the guardian's reaction and answer budget like a declared one. _Avoid_:
guardian ward, protect action.

**Sustained Action** (#2705, ADR-0190):
The PC-side mirror of the combat per-app glossary's Wind-up entry: a `SustainedAction`
row commits a PC to a multi-round technique wind-up or a ritual conducted under fire,
declared once and matured later — Concentration is rolled ONCE at declaration to set an
`absorption_budget` (clamped `2 + success_level`), and a held commitment resolves at full
effect or fizzles entirely (no damage ramp, unlike the NPC-side wind-up). Spans both
`world.combat` (the model + round seam) and `world.magic` (the deferred-ritual dispatch);
full entries: [combat AGENT_GLOSSARY](src/world/combat/AGENT_GLOSSARY.md),
`docs/systems/magic.md`'s "Sustained rituals" section. _Avoid_: channeled action, casting
time.

**Rampart** (#2209, epic #2040 decision 3):
A projected living barrier covering a `Position` — one shared `integrity` pool, an
authored elemental profile (Stone/Wind/Fire/Thorn), map-rendered crack state. Owned by
`world.areas.positioning` (the model + ADR-0125's "why an entity" rationale); combat owns
interception (runs before `DAMAGE_PRE_APPLY`, ahead of personal reactives and Guardian
reactions) and the WARD-Clash meter binding. Full entries:
[areas/positioning AGENT_GLOSSARY](src/world/areas/positioning/AGENT_GLOSSARY.md),
[combat AGENT_GLOSSARY](src/world/combat/AGENT_GLOSSARY.md).

**Technique Entrance** (#2183):
An Entrance whose check IS a technique cast — the cast's success level substitutes for the
entrance's social roll entirely (ADR-0113). Distinct from Entry Flourish (the resonance
self-grant it unlocks), Dramatic Moment (the GM-tagged reward category it may *suggest*, never
auto-grant), and Dramatic Surge (an unrelated combat intensity-modifier jump). Full entry:
[magic AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md) ("Technique Entrance"); Dramatic
Surge lives in [combat AGENT_GLOSSARY](src/world/combat/AGENT_GLOSSARY.md).

## Magic spine

**Magic Activity / Technique skill** (#4450, ADR-4450):
A **Magic Activity** is a kind of magical roll (anima ritual, dispelling, sensing magic,
worship rite, ...) that adds the skills staff mapped to it; the **Technique skill** is the one
skill a technique cast adds, set by the technique, else the skill of the casting style the cast
is worked in (the Gift's own style, else the caster's Path style, #5002). Both ride the roll as **Extra trait terms**. See [magic
AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md) ("Magic Activity", "Technique skill") and
[checks AGENT_GLOSSARY](src/world/checks/AGENT_GLOSSARY.md) ("Extra trait term"). _Avoid_:
magic check type, casting skill.

**Magic check / Path stat** (#5394, ADR-5394):
The **Magic check** is the roll a character makes when she uses a technique. With a current
Path she rolls the shared "Magic Check" check type, which weights nothing itself, plus each
**Path stat** (`Path.stats`, as many as the Path's stage number) at full weight and the
**Technique skill**, all as **Extra trait terms**. With no Path she rolls the technique's
template check. The **Anima Check** is now only the stat and skill of the anima ritual's own
roll, defined after character creation. See [magic
AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md) ("Magic check", "Path stat", "Path's magic
skill", "Anima Check") and [classes AGENT_GLOSSARY](src/world/classes/AGENT_GLOSSARY.md)
("Path stat"). _Avoid_: cast or cast check for the roll (the owner retired "cast" on
2026-12-02; code names keep it), personal check, anima stat.

**Thread**:
The magic currency/anchor (`world.magic.Thread`) that ties a character to a typed target
(trait, technique, facet, relationship side, capstone, covenant role, or sanctum) and is
levelled and pulled. _Avoid_: bond, string, link.

**Anima**:
A character's animating magical reserve (`CharacterAnima`) drawn on to perform rituals and
weave threads, and spent to block **Lethal damage** (#5664, ADR-5664; entry in
[vitals AGENT_GLOSSARY](src/world/vitals/AGENT_GLOSSARY.md)). _Avoid_: mana, energy.

**Ambient Activation** (#2708, ADR-0169):
The test for whether a thread contributes, uncast, to a capability — strictly stricter
than anchor-in-action: a thread pull may be authorised by player assertion because it is
paid for; a free passive contribution costs nothing, so it must be demonstrable (real worn
items, real current room, the technique/trait actually in play). _Avoid_: "passive anchor
check", "auto-pull". Full entry: [magic AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md)
("Ambient Activation"); it feeds the availability oracle's uncast preview of a technique
grant (ADR-5503).

**Designation / designated condition** (#4122, #4739):
A nullable config FK naming which `ConditionTemplate` *is* Soulfray, Audere, Audere Majora,
Berserk, Bleeding Out, Plummeting, Surrounded or Rally's success condition; code reads it,
never the name, and unset means the mechanic does nothing. _Avoid_: canonical name.
Full entry: [conditions AGENT_GLOSSARY](src/world/conditions/AGENT_GLOSSARY.md).

**Thread carry** (#4097):
A thread woven into a technique also empowers, at the thread's full level, every
technique that technique is a transitive prerequisite for, read on demand via the
prerequisite closure (`prerequisite_technique_ids`), never moved or stored. Applies to
the in-action pull/cast predicate (`_anchor_in_action`) only; the passive Ambient
Activation sweep above is deliberately left unwidened. Full entry: [magic
AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md) ("Thread carry"). Decision record:
`docs/adr/adr-4097-threads-carry-through-technique-prerequisites.md`.
_Avoid_: thread inheritance, prerequisite thread.

**Technique morale effect** (#4619): a technique's own payload row that removes morale from the
enemies a cast lands on. Full entry: [magic AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md)
("Technique morale effect"); combat side under "Morale".

**Effect Summary** (#2898):
What a Technique actually does, derived on read from its payload families (capability grants, applied and removed conditions, damage, treatments, morale effect) and cached on
the row — never a stored field. One serialized block (`effect_summary`) shared by every
technique surface across four apps (`magic`, `character_creation`, `scenes`,
`character_sheets`), carrying a **plain-words line** authored server-side so the web client
and telnet show the same sentence. Its two authoring-gap flags (**underspecified** — nothing
derivable; **ambiguous** — payload rows disagree about who the technique targets) are
reported rather than guessed around. _Avoid_: re-wording the sentence client-side; an
`is_self_buff`-style stored relationship. Full entry:
[magic AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md) ("Effect Summary",
"Underspecified Technique").

**Intensity vs Power**:
**Intensity** is the authored tier/magnitude band of a technique's effect; **Power** is the
realized force a particular casting brings to bear. Keep them distinct — they are not synonyms. _Avoid_: using "power" for "intensity".

**Technique thread**:
A Thread woven into a single Technique. The perks it holds (`ThreadPerkHolding` rows of a
staff-authored `world.magic.ThreadPerk`) are an **additive payload** (intensity delta,
conditions, damage profiles, cosmetic prose), NOT a `TechniqueVariant` and NOT a
resonance-divergence. A perk opens at its `min_thread_level` and is active while the thread
fits it. The signature bonus these perks replaced was removed in #4458. (ADR-0065, #1582,
#4458.)
_Avoid_: signature, signature bonus, signature variant, signature specialization.

**Thread perk** (#4458, ADR-4458):
A staff-authored perk a Thread buys with the **perk points** its level earns, held as a
`ThreadPerkHolding` (the **held perk**, with the player's own name and description beside
staff's). One catalog replaced the vow pick budget, the signature bonus and the crossing
option. _Avoid_: signature, signature bonus, crossing option, flourish (for a perk; Entry
Flourish is a different thing), vow pick budget.
Full entry: [magic AGENT_GLOSSARY](src/world/magic/AGENT_GLOSSARY.md) ("Thread perk", "Perk
points", "Held perk").

## Progression & legend

**Technique prerequisite** (#4097):
A requirement row authored against `AbstractUnlockRequirement.technique`, gating
whether a character may *learn* that technique (distinct from the
Path/ClassLevelUnlock/ThreadCrossing targets the same base class also supports).
Checked by `check_requirements_for_technique`, enforced by `charge_and_learn`. Also
the prerequisite graph thread carry (below) walks. Full entry:
[progression AGENT_GLOSSARY](src/world/progression/AGENT_GLOSSARY.md) ("Technique
prerequisite", "MajorGiftTechniqueRequirement").
_Avoid_: unlock requirement (reserve for the other three targets).

**Durance**:
"The Durance" is a character's whole life-journey through the world; it is the narrative
frame over the Class/Level backend, not a single event. _Avoid_: "a Durance" (singular event), career.

**Ritual of the Durance**:
The dramatic ceremony that advances a character a Level — one rite within the Durance.
_Avoid_: "a Durance", level-up.

**Audere Majora**:
A dramatic advancement event (a threshold-crossing) that can mint a legend deed; treated
purely as a neutral progression/resolved-pool surface. _Avoid_: restating its ceremonial wording or any in-world purpose.

**Path / PathStage / Level**:
A **Path** is the progression track a character follows; a **PathStage** is a named band
along it; a **Level** is the discrete advancement step within the backend. _Avoid_: class tree, tier.

**Legend / Legend Points**:
**Legend** is the metric of how storied a character is; **Legend Points** are awarded only
for storied/dangerous deeds, never as a combat/XP grind. _Avoid_: XP (for Legend), score.

**Renown**:
The live award mechanism (`RenownAwardConfig`, `fire_renown_award`) that fires legend/
resonance awards for qualifying deeds; Renown is the mechanism, Legend is the metric.
A second, narrower Legend-award pathway exists for the stakes-consequence engine
(#1716): `ConsequenceEffect.LEGEND_AWARD` -> `_legend_award` ->
`create_legend_event` (`world/mechanics/effect_handlers.py`,
`world/societies/services.py`) fires Legend only (no Fame/Prestige/reputation) from a
Beat's consequence pool, scaled by `Beat.risk` x outcome tier — as of #1770, the
risk term is read via `effective_risk_for_beat(beat)`, which prefers the beat's
open stakes-contract `StakeContractActivation.effective_risk` (party-level-priced)
over the raw declared `Beat.risk` when a contract is active; see
`src/world/stories/AGENT_GLOSSARY.md` for the stakes-contract vocabulary
(Stake / Severity / Fuse / Effective Risk / Activation). `fire_renown_award`
stays the mechanism for GM-authored public events that also move Fame/Prestige/
reputation; the two pathways are deliberately separate (#1716 stays Legend-only) and
both reuse `RenownRisk`/`RISK_LEGEND_AWARDS` for the risk axis. _Avoid_:
blanket-avoiding "renown"; fame, reputation; assuming `fire_renown_award` is the only
Legend-award path.

**Stature**:
A landed org's perceived-vs-true deterrence (#3091, ADR-0209): true strength recomputes
weekly from embodied renown + military + economic + one-hop allied net − open-threat
drag; perceived strength lags truth and is what predation targets. Deliberately NOT
called "standing" (Reputation's avoid-word). Consort/paramour union vocabulary and
rank-relative `PrestigeRankBand` benefits (ADR-0210) ride it — see
`src/world/societies/AGENT_GLOSSARY.md` and `src/world/roster/AGENT_GLOSSARY.md`.
_Avoid_: standing, deterrence score, power rating.

**Being pact**:
A character's pact with a being (`CharacterPact`, `world/pacts`, #4341), offered on a pledge
and accepted at its closing rite; the being becomes her patron. One of the pact family beside
the Court Pact, Marriage Pact and Org Pact. Full entry: [worship
AGENT_GLOSSARY](src/world/worship/AGENT_GLOSSARY.md).
_Avoid_: bond (bond ultimates), compact, contract, terms, obligation, vow, oath, tithe, debt,
deal.

**OrgPact / Betrothal / Match Dossier**:
The #2999 diplomacy layer riding Stature: OrgPact (lever-based paper pacts, sibling of
MarriagePact — ADR-0212), Betrothal (promised unions the WEDDING rite solemnizes), and
the any-viewer Match Dossier. See `src/world/societies/AGENT_GLOSSARY.md`.
_Avoid_: treaty, engagement, org report.

**The three progression currencies (XP, Development, Legend)**:
Three separate currencies drive advancement, and conflating them is the most common
reading mistake in this codebase. **XP** unlocks a mechanical benefit at an authored
cutoff (a class level, a trait rating): it stands for the roleplay and content
creation that justify the unlock, and is largely player-driven (nominations, kudos
claims, GM story reward) rather than automatic. **Development** is progress toward a
skill, stat or thread cutoff: it stands for the time, effort and resources the
character invests, and mostly accrues from ordinary play (`DevelopmentPoints` on
skills/stats; resonance invested into a `Thread.developed_points`; Action Points
spent through weekly training). Threads already carry both currencies at once: every
tenth internal thread level is an XP-locked boundary (`ThreadXPLockedLevel`), so
crossing it needs accrued Development AND a separate XP spend. **Legend** is
progress toward a character level (a Durance step, an Audere Majora crossing): it
comes only from legendary achievement at great personal risk, kept deliberately
separate so neither time nor effort alone levels a character (`LegendRequirement`,
#3463, ADR-0249; see **Legend / Legend Points** above). Most unlocks cost both XP and
Development; Legend gates level advancement on its own axis and never substitutes
for either. See `docs/adr/adr-4088-xp-development-and-legend-are-three-currencies.md`
for the full decision record, `docs/systems/progression.md` for the model lineup,
and `progression/AGENT_GLOSSARY.md` / `magic/AGENT_GLOSSARY.md` for per-app detail.
_Avoid_: using "XP" loosely for any advancement currency; treating Development or
time-played as something that can level a character on its own.

**XP / Kudos / Development Points**:
Out-of-character advancement currencies for creating content and developing a character;
XP is never a combat reward (combat merits Legend, not XP). _Avoid_: using XP for in-combat awards.
XP is earned, held and spent by the **account** (ADR-0053), and every movement of it also
names the character it was earned on or spent on — the per-character **attribution ledger**
(#3748, ADR-0288; see `progression/AGENT_GLOSSARY.md`), which is what character-loss
reimbursement reads. Attribution is not ownership: there is one balance, and it is the
account's. `Kudos` is a fourth, separate "good sport" currency (claimable for XP, never
for Development or Legend) and is not one of the three progression currencies above.

## Achievements & discovery

**DiscoverableContent**:
A Django abstract base (`world.achievements.models.DiscoverableContent`) that adds one
nullable `discovery_achievement` FK (→ `Achievement`) to any content model whose instances
can be discovered for the first time. Inherited by `Technique` (magic app) and `CovenantRole`
(covenants app); null FK means the content is not discoverable. Chosen over GenericFK (rejected per
ADR-0015) and per-model field duplication (rejected per ADR-0016). _Avoid_: discoverable mixin, achievement holder.

**Access change**:
The event of a character gaining or losing access to techniques or capabilities, regardless of
source (alternate-self shapeshift, covenant role, character creation). Handled by the single surface
`announce_access_change` in `achievements/discovery.py`; callers never branch on source.
_Avoid_: ability grant, capability notification, technique change.

**Eligible earner**:
A character sheet currently piloted by a regular player, holding a current, non-staff RosterTenure.
Only eligible earners can earn a CharacterAchievement, claim a first-ever Discovery, receive
rewards, or fire the stories reactivity hook. Enforced by the single `can_earn_achievements`
predicate inside `grant_achievement`, so every caller inherits it (#3024, ADR-0202).
_Avoid_: ceremony eligible (the narrower pre-#3024 term), tenured sheet (staff tenures are still ineligible).

## Perception (#2997)

**Perception Axis**:
One of three genuinely different answers to "who perceives what is real" — room-
broadcast membership (Axis 1), per-viewer content shape/tiering on a recorded event
(Axis 2, split further by ADR-0170 snapshot vs ADR-0214 live recompute), and
downstream read-time feed filtering (Axis 3). Deliberately NOT unified behind one
interface — each axis keeps its own canonical seam. Full taxonomy:
`docs/systems/scenes.md`'s "Perception & altered reality" section; per-app framing in
[scenes AGENT_GLOSSARY](src/world/scenes/AGENT_GLOSSARY.md). _Avoid_: perception
layer, visibility mode (too broad — always name the axis).

**Broadcast Exclusion**:
Axis-1 registration: `register_broadcast_exclusion(resolver)` /
`resolve_broadcast_exclusions(location)` (`flows/service_functions
/perception_registry.py`) — a mechanism registers a resolver naming which occupants
of a location should NOT receive a room broadcast; `message_location` unions every
registered resolver instead of importing one mechanism by name. Dependency-free by
design (ADR-0010) — mirrors `commands.offer_registry.register_offer_handler`.
_Avoid_: perception filter, visibility gate (too broad — this is specifically the
room-broadcast-membership registry).

**Perception Check**:
The single canonical roll for "does this character notice something is off" —
`resolve_perception_check(observer_sheet, *, difficulty, specialization=None)`
(`world/checks/perception_services.py`), resolved on the seeded stat-only
"Perception" `CheckType`. ADR-0033 boundary: may reveal wrongness, never identity —
identification stays clue-driven (PERSONA_LINK), never an automatic roll. Full
entry: [checks AGENT_GLOSSARY](src/world/checks/AGENT_GLOSSARY.md). _Avoid_:
awareness roll, spot check, notice check (Perception Check is the one canonical
name).

## Public-event vectors

**Scene**:
A unit of recorded roleplay among personas; scenes are provisional/ephemeral by default
with explicit keep-vs-discard agency, and interaction (targeting another PC) is what makes
one. _Avoid_: log, session.

**Gemit**:
A staff/GM real-time **push** broadcast, hand-authored verbatim and persisted for
reach-scoped retroactive viewing — the push vector of the public-reaction center. _Avoid_: broadcast, news, gossip.

**Tidings**:
The **pull**/browse feed of the public-reaction center, scoped to the societies a persona
hears through. _Avoid_: news feed, inbox.

**Civic hub**:
A room carrying a Notice Board or Town Crier room feature (#1450) — an in-world reader
surfacing the *local* tidings slice (room → area → local societies). Distinct from a
**venue** (a PC-owned RP hub, future umbrella); a room can be both. _Avoid_: news kiosk,
bulletin board (Notice Board is the canonical kind name).

## Admin tooling surface (#1220 / #1221)

**Game Tuning dashboard**:
The superuser-only admin page at `/admin/_tuning/` (`admin_tuning`) with four HTMX-fragment
panels — check-engine probability distributions, a consequence-pool inspector, condition danger
ranking, and a Monte Carlo party-vs-boss simulation form — for previewing mechanics tuning without
touching live content. Read+preview only; edits still flow through normal admin change forms. See
`docs/systems/tuning.md`. _Avoid_: balance panel, difficulty editor.

**Game Ops dashboard**:
The superuser-only admin page at `/admin/_ops/` (`admin_ops`) with six HTMX-fragment panels -
progression, economy, story/GM, player-submissions reports, a refresh-on-demand Technical
Health snapshot, and a required-content sentinel - for watching the live game's throughput and
process health. See `docs/systems/tuning.md`. _Avoid_: GM dashboard (that term names the
separate `gm` app's table-management surface), monitoring page.

**content dependency**:
A specific authored database row a code path hard-depends on - a named `ConditionTemplate`, a
`CheckType`, a tuning config singleton - declared as a `ContentDependency` row in
`src/web/admin/tuning/required_content.py`'s `_declarations()` table. Tiered REQUIRED (a code
path a player or staff member can hit today breaks or goes silently inert if the row is
missing) or TUNING (a config singleton the game runs without, just with worse numbers). See
`docs/adr/0251-content-dependencies-are-a-live-db-registry.md`.

**required-content sentinel**:
The Game Ops panel (`ops_required_content_fragment`, `admin_ops_required_content`) that
reports which declared content dependencies are absent from the live database, probed by
`collect_required_content()`. Not a repo-side check - only the database actually being asked
can answer the question (ADR-0238).

**Monte Carlo simulation (tuning)**:
`world.combat.simulation.run_party_vs_boss_simulation` — a batch of independent, fully-synthetic
party-vs-opponent encounters driven through the real `world.combat.services.resolve_round`
pipeline inside rolled-back transaction savepoints, tallied into a win-rate distribution for the
Game Tuning dashboard's simulation panel. Never reimplements combat math and never persists
anything. _Avoid_: dry-run combat, mock battle.

**Content load**:
The superuser-only admin flow (`/admin/_content_load/`, `web/admin/content_load_views.py`) that
builds and upserts (`update_or_create` by natural key) the maintainers' private content repository
— located via the `CONTENT_REPO_PATH` env var — into the database. Distinct from the "Load sane
defaults" seed button, which is create-if-missing over in-repo seed content, not an external
upsert. _Avoid_: seed run, import (Import Data is the separate ad-hoc-fixture-upload path).

**Import hub** (#5001):
The admin header's Import Data page (`/admin/_import/`, `web/admin/import_hub/`) listing every
way authored content comes into the database: the **table pastes** (additions-only, previewed,
digest-guarded; distinctions and place names), the JSON fixture upload (disaster recovery) and
the content load. A paste credits the operator automatically. _Avoid_: bulk edit (a paste never
updates), seed (that is the clone-time path), import (alone; say which route).

## Content authoring (#2980)

**Content contributor**:
A person credited for authored content: a writer, a reviewer, or an artist. Identified by
name, not by account, so someone with no game account can be credited. _Avoid_: author,
artist (an `Artist` is the separate player-commission profile), staff writer.

**Credited content**:
A content row that records who wrote its prose and who reviewed it. A row with no writer is
still a placeholder.

## Process & design tenets

**Journey**:
An unbounded coverage goal for a domain (combat/social/magic), tracked as a GitHub
Milestone and sliced into plain-language gap issues. _Avoid_: epic, issue (a Journey is neither).

**Gap**:
A concrete, observed shortfall in a journey, filed as a single actionable issue. _Avoid_: bug, feature request (when it is a journey slice).

**Consent-gates-behavior**:
The rule that consent for an effect on another PC depends on whether it alters that PC's
*behavior* (compulsion/charm/fear), not on benign-vs-hostile; pure capability/stat changes
are consent-free. The consent is asked of the condition, which lands held as a **Nudge**
(`world/conditions/AGENT_GLOSSARY.md`), never of the whole cast (ADR-5347-C).
_Avoid_: consent-gates-harm.

**PvP non-lethality**:
The structural rule that PC-vs-PC combat never kills or injures — it resolves to yield or
knockout; lethality is exclusive to PC-vs-significant-NPC. _Avoid_: suppressed death branch.

**AFK-safe**:
The invariant that tempo is action-driven and dangerous progression never advances while a
character is away. _Avoid_: real-time, timed.

**Drama-maximizing**:
The standing design preference for the high-drama/ceremony path over the minimal switch
(e.g. a War Covenant "rises" via a banner-call ritual). _Avoid_: minimal/MVP framing as the goal.

**Individualization**:
The principle that mechanics should make characters more particular; homogenizing
"everyone gets the same grant" designs are rejected. _Avoid_: standardization, parity-by-default.

**Visibility = eligibility**:
The rule that what a viewer can see defines what they are eligible to act on; UI displays
are per-persona, never per-account. _Avoid_: global visibility.

**Provisional scene**:
A scene that is ephemeral by default and only persists on an explicit keep decision;
observation alone never auto-persists RP. _Avoid_: auto-saved scene, draft.
