# Design Tenets

> **Read order:** [ROADMAP.md](ROADMAP.md) covers the top-level pillars
> ("Engagement is survival", "No PVP killing", "Heroic by design", "Web-first
> UX"). This document elaborates the more specific rules that flow from those
> pillars — the day-to-day judgment calls that come up while designing
> systems. Per-system docs (e.g. `combat.md`, `missions.md`) cover
> system-specific design; this doc is the cross-cutting layer.

---

## Player respect (hard rules)

These are structural defenses against abuse. They don't bend for cool-sounding
features — when a tradeoff is between "could a bad actor abuse this" and "cool
mechanic," the hard rule wins.

### Players are always aware when another player can see their RP

The guarantee is about **OOC knowledge, not IC perception**: a player is never
watched without knowing it. A *character* may be IC-unaware of a concealed
watcher, but the *player* always gets an OOC tell that someone is present.
That tell is delivered on a structurally distinct OOC/system channel — never as
IC room description or pose text — specifically so no player is tempted to have
their *character* react to knowledge the character doesn't have. Concealment
(a mask, a disguise, an invisibility effect) may hide *who* or *what* is there;
it never hides *that* someone is there. See ADR-0083 for the mechanism.

So there is no hidden-observer mode that conceals presence from the watched
player — no `staff_only_can_see`, no "system can see hidden characters" backdoor,
no quiet presence that omits the OOC tell. Any feature that would otherwise hide
presence (silent lurking, undisclosed scry-from-a-distance, omniscient unseen
observation) is redesigned around the constraint: surface the presence, or enter
as a separate (visible) persona to watch a scene without participating.

(The mechanism: `world.conditions.services.has_unseen_presence(room, viewer)` is the one
identity-free flag, true while someone here is hidden from that viewer, read by the web room panel, the scene badge, the
scene page and the telnet room text, and every arrival is announced, nameless while
hidden (#5534, ADR-5534; it replaced #1225's stored per-scene rows). It is
independent of any IC detection check.)

### Public means public

Public-room sessions are open to all players — no allowlist, no quiet-presence
mode, no "I'm here but don't show up in the participant list." If a player
wants privacy, the session goes in an instanced room (party-only); if it's in
a shared world room, anyone in that room can engage with it.

Story-info visibility is per-PC scoped (you see what your character would know),
not per-account or per-player. A player with two PCs in a room sees what each
PC's identity would let them see, not the union.

### Never out alts

Account-scoped surfaces (an account's full PC list, their cross-PC activity
log, OOC details that would link two PCs to the same person) are staff-only
and explicitly permission-gated. UI displays are by persona — never by
account. Even staff tooling that necessarily reveals the linkage should
require an explicit "you are about to view account-linked data" gate.

### Named faces are public; concealment is opt-in

A persona with a public name is shown **by name to everyone** — familiar or not.
Obfuscation is something a player *does* (put on a mask, apply a disguise, present
an anonymous throwaway persona), never the default state of being unknown. The
classic MUD move — scrambling a stranger's name to an sdesc — conflates "I don't
know you" with "you're hidden," and that conflation is an accessibility wall: a new
player can't tell PCs from set-dressing, can't find RP, and bounces.

The divide is **named/public vs unnamed/faceless**, spanning PCs and named NPCs
alike ("if it has a name, you can talk to it"). An sdesc is therefore triggered by
*concealment*, never by *unfamiliarity*. This composes with — does not weaken — the
privacy rules above: what's protected is the **link between two faces** and a
**deliberately anonymous face**, never the visibility of a public name. See
`docs/systems/appearance_and_identity.md`.

## Cooperative RP bedrock

### PC antagonism only happens when both players want it

Conflict between PCs (combat, theft, betrayal, social attacks) requires consent
from the targeted player. This subsumes "no PVP killing" (a stronger ROADMAP
pillar) — even non-lethal antagonism needs buy-in from the target. Systems
must never put players at cross-purposes unintentionally.

The friction this introduces (a thief can't just steal from any PC) is
intentional. Drama between PCs is high-value when both players are invested;
toxic when one player is being targeted without consent.

Realized by the antagonism-consent register (`world/consent/`, #1698/#1141/#1909) and its
hierarchical default tree (#2170, ADR-0113): antagonism categories hang under an
**All Antagonism** root that defaults to `FRIENDS_WHITELIST` (opt-in — only OOC friends +
whitelist until the player widens it), and a player sets one node to move all of them.

### Constrained bystander reactions

Witnesses to a scene get **pop-up choice menus** (predefined reactions:
"report to authorities later", "intervene now", "do nothing"), not free-form
mechanical interference. This preserves the active player's agency over their
own scene while still giving witnesses real choices.

The "report afterwards" path runs **after** the active player's action
resolves, not during. The thief steals; the witness reacts later. No
"witnessed mid-action" mechanic that interrupts the player's turn.

## Risk & consequence

### Risk is a conscious player choice

Players always know what they're walking into before they commit. Risk LEVEL
is predictable from visible room state (a "seedy" district can spawn
pickpockets; a "lawful" one cannot). Dangerous areas are clearly marked. No
pop-up ambushes that surprise players with consequences they couldn't foresee.

The corollary — **opt-in risk**: dungeon delves, mission infiltrations, and
combat encounters are explicitly opted into. Once inside, surprise within the
encounter is fine (that's the heroic-arc engine). Surprise *getting into* the
encounter is not.

Roaming is mostly atmospheric. The overwhelming majority of room flavor when
traveling is non-engaging — ambient texture, not required encounters. Players
do not have to stop and resolve things while traveling.

**Built (#2988):** `world.narrative.AmbientEmit` + `roll_and_echo_ambient_texture`
deliver both halves of this promise off one substrate — periodic roaming
flavor for occupied rooms, and a room-state risk telegraph (gated on the same
`world.locations` crime/order stats this paragraph names) that makes danger
legible in text before anything happens. Text only: the *spawner* that would
actually put a pickpocket in a seedy room is #2378's job, a later consumer of
the same gate. See `docs/systems/narrative.md`'s "Ambient Room Texture" section.

### Consequences make narrative sense

Consequences (wounds, conditions, outcomes) must make narrative sense for the
triggering situation. A player receiving an outcome they don't know how to RP
about is a major red flag. Nonsensical outcomes (a physical scar from psychic
damage, a wound to the wrong body part for the attack type) break immersion
immediately.

Consequence pools should be "dumb" — just weighted lists. The routing logic
upstream selects the right pool based on damage type, severity, body context,
etc. Never let a generic pool produce outcomes that don't fit the triggering
context.

### Bite-sized encounters

Story encounters should resolve cleanly enough per-session that PCs can return
to normal RP and normal life between sessions. Avoid persistent "PC is stuck
in X" states that block the player from engaging with the rest of the game
between GM sessions.

A GM session might run multiple shorter encounters; what matters is that the
PC's situation is wrappable at session end, not that the entire arc concludes.

## Player agency

### Frictionless RP entry

Zero ceremony to start RPing. A player who logs in and wants to RP with
whoever is in the room shouldn't have to enable a mode, declare a session,
register a participation token, or click anything beyond the actual pose.
Organic RP must remain unmarked even when the DB *could* detect it — adding
a confirmation step kills momentum.

The corollary: systems that reward RP must work on detected-but-undeclared
activity. Rewards run after the fact based on what the system observed, not
based on what the player opted-in to.

### Never parse pose text for mechanics

The system never reads what a player writes for mechanical effects. No "if
your pose contains the word 'attack' then trigger an attack roll." Mechanical
inputs come from explicit opt-in toggles (mood, stance, action buttons) — pose
text is purely narrative expression.

Reasons: parsing is brittle (typos, RTL text, creative phrasing), it punishes
expressive writing, and it creates an arms race where players game the parser.
The mood/stance system gives players the same expressive surface without the
parsing trap. BUILT (#2994): an internal, sticky `Mood` declared via the
`feel` verb (silent, no room echo) and read by others only through the
earned, empathy-gated `sense` verb — never by parsing pose text.

### GM authority is constrained

GMs **author** story trees with pre-defined rolls and outcomes. Live play
runs through that authored content. GMs apply check modifiers based on
creative play (umpire role) and branch the tree on the fly, but they don't
decide outcomes by fiat — the player roll resolves what happens.

This means: live tools (the GM-during-session UI) are secondary to authoring
tools (the GM-pre-session UI). The thing GMs spend the most time on must be
the thing the staff frontend is best at.

Corollary: a GM saying "you take damage" without rolling for it is a system
failure, not a feature. Always route through `perform_check` with the
appropriate CheckType — character stats, conditions, buffs, relationships
all influence the outcome.

**GM choice happens while designing, never after the players act** (ruling
2026-09-01, #3565, ADR-0258): the runtime GM-choice transition mode is
retired - two eligible episode transitions fire by authored order, never a
post-hoc GM pick, and a story beat's body is the same authored
option -> check -> tier -> consequence graph missions already run, playable
in the scene instead of adjudicated after the fact. Pausing at the frontier
to author what comes next is still a GM's job; picking among outcomes once
the party has already rolled is not.

### Visibility = eligibility (no greyed-out locked options)

For any gated player-facing surface (NPC service menus, crafting recipes,
story branches, ritual options, mission picklists, action buttons), use a
**single** predicate that drives both "does this option appear" and "can
this player select it." Don't show locked options with red unlock prompts;
don't surface options the player can't act on with a "you need X to use
this" tooltip.

Progressive disclosure happens through how staff **author the predicate**,
not through a separate visibility layer. Staff can write rules like "show
after standing tier ≥ X" or "show after the player has been told about
this option by NPC Y." Being told about an option is itself a state change
that feeds the same predicate.

Players see fewer options because they satisfy fewer predicates — not
because the UI is masking things from them. New players experience a
small, focused surface; depth becomes visible as they engage with the
world. The corpus of authored options can be huge; any one player's view
is small.

Concrete code consequence: gated surfaces have ONE `eligibility_rule`
JSONField (or equivalent), not a `visibility_rule` + `eligibility_rule`
split. If the predicate fails, the option isn't surfaced. If staff need
"visible but currently blocked" UX (NPC cooldown, used your one-shot),
that's something the predicate authors into its return shape, not a
schema-level concept.

## UX placement

### IC vs UI placement test

The question to ask for any new feature: would this make sense as a thing a
character does in a physical place (IC), or as a UI panel a player interacts
with (out-of-character)?

- **Abstract bookkeeping** (inventory list, character sheet, achievement
  log, settings, social feeds) → UI panels / commands. These don't need
  to exist as physical places.
- **Room-bound concrete features that players invest in** (a shop the
  character built and stocked, an estate they own, a research library
  they curated) → physical space the character visits IC. These reward
  the character's investment by living in the world.

The test: would a player feel a sense of ownership / pride about the
existence of this thing in the world? If yes, IC space. If it's just
admin, UI.

### Distributed RP hubs over one crowded square (#2066)

Concentrating everything players need in one location paradoxically
squelches RP: a gigantic, OOC-busy crowd nobody dares pose in front of.
Instead, give small places a *coded reason to be visited* (a crafter's shop
holds the stations, bonuses, and standing service offers; the market square
holds only the transactional trade) so traffic spreads into many small hubs
that generate chance meetings. Apply this to any system that creates a
destination: prefer several distinct, purposeful places over one
all-in-one hall.

### The description belongs to the player (#2066)

Prose is the product's soul and the buyer's labor of love: never
auto-generate item descriptions (template mad-libs or AI prose alike).
Mechanical defaults are stats-only and are superseded the moment a player
writes their own words. Markets therefore trade *materials, mechanical
designs, and skill* — not finished prose; hand-written pieces remain the
personal channel crafters use to delight people they like. Dual provenance
credits both hands: "Crafted by X, Designed by Y".

### IC vs OOC ownership boundary

**IC possessions belong to the character.** Items, gold, in-game reputation,
society standing, in-game property — these are tied to the character. If the
character dies (or is permanently removed from play), these go with them.

**OOC rewards belong to the account.** XP, kudos, friend tracking,
achievements, OOC reputation — these are tied to the player behind the
screen. They persist across characters. Account #2's old character earned
kudos for great RP; the new character starts from zero but the account keeps
the kudos count.

The line is: does this reward the *character's existence in the world* or
the *player's craft and contribution*? Character → IC. Player → OOC.

Concrete code consequence: IC-meaningful state FKs to **Persona** (the IC
identity layer), not to **AccountDB** (the OOC player). A player's noble
character and their criminal alt are different personas; they must not
share inventories, permits, society standing, or item-CRUD visibility.
Account-scoped FKs on IC surfaces collapse this boundary silently. See
[#684](https://github.com/Arx-Game/arxii/issues/684) for the audit + sweep
moving `ItemInstance.owner` from AccountDB to Persona.

## Drama & immersion

### What you do, you see (#3807)

A player acts, then sees what happened, live, on whatever transport they are
connected through, so they can roleplay off of it in the moment rather than
reconstruct it later from a scene-log reread. This holds for a resolved social
check's outcome, a treatment's result, a cast's outcome pose, and anything
shaped like them: the row exists so a player can react to it, not merely so a
later query can find it.

Whether to deliver a resolved outcome to the person whose action produced it is
never a design question: it is the core of the game, and treating it as an
open choice is itself a defect, not a deferred decision. The only question that
is ever legitimately open is *audience*: who else, besides the actor, should
see this, and the answer is always the scoping the row was already written
with (a whisper's receivers, a mutter's fragment vs. its full text, a place's
presence set, a concealed cast's attribution tier), never wider and never
narrower. A persisted outcome nobody live receives is a bug, not a stub.
Enforced by `tools/lint_undelivered_interaction.py` (the `undelivered-interaction`
pre-commit hook) for the mechanical shape, and the `outcome-delivery-reviewer`
agent for the audience and transport judgment the linter can't make.

### Default to the narrative roll

For any IC system, never shy away from a chance for drama. When a mechanic
*can* be expressed as a narrative roll — a moment with visible stakes, a beat
the player and the room would *feel* — default to making it one rather than a
silent calculation. A quiet stat adjustment that could have been a dramatic
beat is a missed opportunity, not a clean design.

Lore-building rituals — telling, naming, founding, swearing, spreading a tale —
are especially high-value: they turn a mechanic into a piece of the world the
players author. When a system offers a natural hook for one, take it.

The bounds: this never overrides the player-respect hard rules, frictionless-RP
entry, or consent. Drama is opt-in and foreseeable (per "Risk is a conscious
player choice") — never sprung on a player as a non-consented consequence.
Within those bounds, lean in.

### Exact numbers in the ledger, descriptive labels in the fiction

Show-the-number and default-to-narrative aren't really in tension — they live in
different registers, and the line between "a currency" and "a merely descriptive
quantity" is genuinely fuzzy, so don't try to sort every number into one bin. The
rule that actually holds: **the player's own decision-making surface shows the
exact quantity; the IC fiction renders that same quantity with adjectives and
labels.** Keep the figure precise wherever a player budgets or races on it; never
let an IC mouth or a piece of prose emit a raw number.

A player weighing whether a deed was worth the action points, or how close they
are to a path threshold, needs legend as an exact figure — that's the ledger, and
the ledger is exact. But an NPC never *says* "nineteen resonance" in character;
they say "two knights less a pawn." Legend, resonance, how hard a blow lands, how
much power stands behind a working — all are exact where the player acts and
qualitative where the world speaks them.

A sketch we're carrying for that descriptive register (well past MVP, noted so it
stays consistent as it comes up): resonance magnitudes map onto chess pieces —
~1 a pawn, ~10 a knight, ~100 a bishop, ~1,000 a rook, ~10,000 a king, ~100,000 a
queen — so "19 resonance" is spoken as "two knights less a pawn." A scale to grow
into, not a committed system.

## Designing systems

### Walk every user's view, end to end

A system isn't designed until it's been walked from the seat of *every* user it
touches — the actor, the observers in the room, the target, the GM, the staff
author. For each, narrate concretely: what do they see, how do they interact,
what does it look like, how does it feel — at every step, from entry to result.

This is the discipline that catches the missed step, the surface left unwired,
and the assumption that turned out not to be what we wanted. A design described
only as backend mechanics (models, formulas, multipliers) is half-finished; the
screen-by-screen experience is the other half, and the two are designed
together, not sequenced. If you can't narrate what a user sees at a step, that
step isn't designed yet.

**The frontend is where the game lives.** "What the user sees" means the React
web client first — the primary interface, not a coat of paint on a MUD. Telnet
compatibility is a goal we design *toward*, but it follows the web; it never
leads. The completion bar for any player-facing feature is the web client: **if
it isn't wired into the React frontend, it isn't implemented.** A green backend
with no player-reachable web surface is an unfinished feature, not a done one.

### No improvised mechanics — cover plausible intent

Anything a player should *plausibly* be able to do — or any event that can plausibly
happen (a war, a charm, a summons) — must have a **real system** to resolve it. A GM
forced to make up mechanics on the spot for an uncovered capability is a system failure,
not flexibility: an improvised ruling puts the canonical veracity of everything touching it
in question, puts fairness in question, and can force retcons. That damage is retroactive
and hard to undo.

So the MVP bar is **coverage of plausible player/GM intent**, not exhaustive handling of
rare permutations. When scoping, ask: "could a player or GM plausibly need this and find no
system?" → a real gap, build it. "Is this a rare permutation nobody raised?" → cut it; don't
dignify it with an issue. Even Phase-2 capabilities (mounts, flying) can't be left to
improvisation once an in-fiction trigger for them is plausible.

This composes with **closed-issue ≠ proven**: a capability counts as covered only when an
end-to-end test demonstrates the outcome — "we think it works" is not safe to hand a GM. The
live coverage map is [`player-capability-ledger.md`](player-capability-ledger.md).

### The sheet describes; the scene does

Sheet centers (web tabs, telnet `sheet/<section>`) are declarative — they
describe what a character has and is. DOING things (casting, weaving, rituals)
is invoked in-scene via context-menu actions dispatching `action.run()`, never
sheet navigation. Corollary: "more findable places is a feature" — a
main-sheet identity link complements a dedicated section, never replaces it.
(Apostate, #1446.)

### Checks are skill + situational stat (+ specialization)

A check's composition defaults to **the relevant skill + a situational stat**,
plus a **specialization when the character owns one** (e.g. *Charm + Persuasion
+ Seduction*; *Charm + Persuasion + Gossip*). The skill is the CheckType's
identity; the stat is determined by the calling system from situation context
(weapon type, barrier type, approach). A check's STAT-type `CheckTypeTrait`
rows carry the default stat; the calling system may override it via
`stat_override`. **stat + stat is the rare exception, not the norm** — a check
resolving on two raw attributes with no trained skill must be a deliberate
choice, never a default. Character identity (the trained skill, the owned
specialization) should almost always matter to the roll. Specializations compose
as **parent skill + specialization** and require the spec-in-checks engine
foundation (#1688) before they can participate in a `CheckType`.

Single-stat resist checks (Endurance, Mortal Resolve, Reflexes, Escalation Pace)
and fixed multi-stat checks (penetration, flee) are the documented exceptions —
they do not use situational stats. See ADR-0182.

Auto-scaffolded check seeds are **PLACEHOLDER** until a real composition pass: the social
`CheckType`s (Intimidation/Persuasion/Deception/Seduction/Performance/Presence) shipped as
stat+stat boilerplate and were redesigned to stat + skill (+ spec) (#1689); the combat + vitals
checks (penetration/flee retrofitted, Reflexes/Endurance/Mortal Resolve/Escalation Pace seeded,
Melee Combat skill catalog + the combat offense check added) followed in #1706. #2757 merged
Melee Attack + Melee Defense into a single "Melee Combat" CheckType with a situational stat,
and Break and Enter + Escape Through Window into "Athletics". The resist-style
checks (single-stat) are the tenet-permitted exception.

---

## What's NOT here

This doc covers cross-cutting design principles. System-specific design lives
in the per-system docs (`combat.md`, `missions.md`, etc.). Engineering
conventions (code style, project structure, testing tiers) live in
[`CLAUDE.md`](../../CLAUDE.md). If you're looking for "how should I structure
this view" or "where do I put this model", those are the right files.
