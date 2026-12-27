# NPC services

What a player can ask an NPC for, what the NPC thinks of them, and what a posted NPC does in a
room. An NPC role carries offers (permits, missions, loans, training, styling, clues and more).
The same package holds NPC standing and regard, and the household postings: guard, doorman,
servant and the owner's expulsion valve. Related docs: [npc-lifecycle.md](npc-lifecycle.md)
(the tiers an NPC climbs), `src/world/missions/`, [assets.md](assets.md), [stealth.md](stealth.md),
[tasking.md](tasking.md) (the listener post), [magic.md](magic.md) (training and the anima
ritual).

**Code:** `src/world/npc_services/` (models, services, REST views), `src/actions/definitions/`
(`npc_services.py`, `npc_assignments.py`, `npc_ambience.py`, `functionaries.py`).

## Kinds of NPC (ADR-0070)

- A **Functionary** (`Functionary`: an `NPCRole` placed in a room) is a nameless fixture that
  anchors a room's services. Nobody plays it. It appears on `look`.
- A **Standing NPC** is a named persona with its own object.
- A **Story NPC** has an object and a sheet and is played.

`functionaries_in_room` and `functionary_in_location` (`functionaries.py`) answer who is here.
`hire <name>` prefers a functionary in the room and falls back to a role lookup anywhere. A staff
member with the builder permission places or removes one (`functionary place/remove`); anyone may
list them.

A building kind can keep a baseline crew: `ensure_staffing_for_building` (`staffing.py`) fills the
entry room from the kind's `StaffingProfile` when a granted property is activated, and a weekly sweep
refills vacated slots with a new nameless worker. To stop a slot refilling, delete the profile
line, not the placement. `instantiation.py` mints a real identity (name, character, persona) when
a player engages a nameless functionary.

## Offers

An `NPCServiceOffer` belongs to a role. Its `kind` (`OfferKind`) selects a handler, and most kinds
have a one-to-one details row. `draw_mode` is `MENU` (every eligible offer is listed) or `POOL`
(the NPC draws a few per visit).

`OFFER_EFFECT_HANDLERS` (`effects.py`) maps kind to handler. Kinds owned by another package are
registered from that package's `ready()` hook: MISSION (missions), PERMIT (buildings, replacing
the stub in `effects.py`), and the asset promotion and asset task kinds (assets).

### One interaction

The state lives in the Django session (web) and is not stored in a table. A character has one
conversation at a time: on the web `start` replaces the one that character left, and on telnet
`hire` refuses until `hire end`. `start_interaction`,
`available_offers`, `resolve_offer`, `end_interaction` (`services.py`) are the steps.

- Starting rapport is `NPCRole.default_rapport_starting_value` plus the stored `NPCStanding`
  affection for this pair of personas, when the NPC has a persona.
- `resolve_offer` checks eligibility again, charges `NPCServiceOffer.ap_cost` (short AP raises and
  rolls back), then runs the handler. A final offer writes its `OfferCooldown` and closes the
  interaction. A non-final offer rolls `check_type` (none means success), changes rapport and
  stays open.
- A final offer does **not** roll the offer's check. A handler that needs a roll makes it itself
  (clue reveal and court grant do).
- Most handlers refuse by returning a message, and the AP charge, cooldown or rapport change
  still applies. A handler that raises (mission, permit) rolls everything back. So TRAIN and
  skill course offers must keep `ap_cost` at 0 and charge inside the handler, after every
  refusal.
- A non-final choice adds its rapport to the lasting `NPCStanding.affection` after its effect
  succeeds. `end_interaction` writes no affection, it only makes
  sure the row exists. A nameless functionary has no standing row.
- `missions_offered_by` asks the eligibility rule for many roles at once, for a list that sends
  a character to them (`mission opportunities`).

### Eligibility

One function, `_is_offer_eligible`, filters the menu and re-checks at grant time. In order: the
role is active; rapport meets `rapport_requirement`; no role cooldown and no offer cooldown for
this persona; the kind's own gate; then `eligibility_rule` (a predicate (`src/world/predicates/`)).

The kind gates fail closed:

- MISSION: the caps and template gates in `src/world/missions/`.
- CLUE_REVEAL: she does not hold the clue yet.
- ASSET_TASK_INTEL: the pool has a clue she does not hold. ASSET_TASK_COLLECT: an asset has
  income to collect.
- ANIMA_RITUAL: she can still learn the ritual.

`npc_would_offer` asks the same question for a caller that must send her to the NPC first.

### How many pool offers

`mission_pool_count` (`offer_policy.py`) is the larger of two counts: one from her standing with
this NPC, and one from her reputation with the organization the role fronts
(`NPCRole.faction_affiliation`). The bands are in `constants.py`. Which offers fill the slots:
explicit `draw_priority` tiers first, then missions of the active Era that win their
`percent_replace` roll, then a weighted draw.

## Kinds worth knowing

**Loans, collections, improvements** run over the currency services. An organization-facing kind
resolves the organization from the persona's single treasury authority.

**Styling** (`StylingOfferDetails`): one offer per cosmetic trait and target option. It charges the
purse, applies the change through `change_appearance` (the same seam player stylists use) and
teaches the style. An authored reaction line leads the reply.

**Profile recording**: pays for a sitting and creates a `RecordedProfile` in COMMISSIONED state.
The player writes it later (`complete_recorded_profile`), which sets the character's description
and archives the text with the in-game date and Era. A recorded profile is never edited.

**Clue reveal** (`ClueRevealOfferDetails`): staff attach an authored clue to a role. With a
`check_type` the handler rolls it; success grants the clue through `acquire_clue` and
`grant_clue_target`. A character with no roster tenure gets nothing. See
[investigation_and_discovery.md](investigation_and_discovery.md). Staff edit it in the NPC role
editor (`NPCRoleEditorPage`).

**Anima ritual** (ADR-5603): the handler changes nothing. The player writes the ritual in the web
form. See [magic.md](magic.md), "Learning the anima ritual from an NPC".

**Settle obligation**: the Academy Registrar takes one Golden Hare and clears the learner's owed
entrance debt (`societies.obligation_services.settle_obligation`). The offer has no gate, so a
debtor can always find someone to pay.

## Reaction lines

`NPCReactionLine` rows let an NPC react to the character served, with no per-NPC code. A line
bands on a metric (`ReactionMetric`: allure or menace, resolved in `reactions.METRIC_RESOLVERS`);
the highest `band_floor` at or below the value wins and `<name>` is replaced. If a functionary has
any line for a metric, its own set replaces the role's set. Styling is the caller today and asks
for allure.

## Academy training

A TRAIN offer teaches one technique (`TrainOfferDetails`: technique, `learn_ap_cost`,
`gold_cost`, `instruction_bonus`), so there is one offer row per technique. `run_train_offer`
runs: owed entrance debt refuses; availability; lock one unredeemed Golden Hare issued by the
Academy; `charge_and_learn` (shared with player teaching); redeem the Hare. The charge is atomic.
The Hare is redeemed to the Academy (the role's `faction_affiliation`), whatever the trainer's own
Tradition. Skill courses and the training roll are in [magic.md](magic.md).

Availability (`_technique_available_to_learner`):

- The technique must be on the learner's own Path list for the gift.
- A technique no Tradition lists is taught by any Academy trainer.
- A technique a Tradition lists needs a trainer whose `teaches_tradition` is that Tradition and the
  learner's **active** membership in it (`CharacterTradition.left_at` empty).
- A trainer with no Tradition also teaches the list of any Tradition the learner holds a
  `GhostTutelage` for.

**Ghost tutors.** The "Summon Ghostly Tutor" ritual (`summon_ghost_tutor`) is for active members of
the Tradition. It records a permanent `GhostTutelage`; a second summoning is refused.

**Great Archive self-study.** A librarian role's TRAIN offers are gated by `eligibility_rule` on a
`has_achievement` leaf. The quest that grants the achievement is content. It teaches the shared
list only.

**Tradition membership** (`magic.services.tradition_membership`). Accepting membership in an
organization that has a `tradition` calls `join_tradition`. That ends the old membership row and
creates a new one, and joining a Tradition that still has teachers removes the
`traditionless-drawback` distinctions. `leave_tradition` re-applies the self-taught drawback; no
player action calls it yet. Techniques already learned are never taken away.

**Seeds** (`npc_services/seeds.py`): the builders guild clerk, librarian, registrar and generalist
trainer roles. NPC
roles are content, so these look the role up and invent sample rows only when sample content is on.

## Standing, disposition and allegiance

- `NPCStanding` is durable affection per (PC persona, NPC persona). `adjust_npc_affection` is the
  atomic accumulate. A social action against an NPC with a persona adds to it by success level
  (`apply_social_disposition_delta`); this path only warms.
- `ephemeral_disposition.py` holds a session store for the disposition of a mook with no persona
  (ADR-0058). It is built, and nothing reads or writes it yet.
- `NPCStanding` also carries petition debt and a failed-petition streak (`incur_npc_debt`,
  `outstanding_debt`, `record_petition_outcome`).
- `PersonalityTrait` and `NpcPreference` are an NPC's likes and dislikes; `preference_modifier`
  eases or hardens a check made against that persona.
- Allegiance (charmed, turned, calmed) is derived on read, never stored, from conditions whose
  `ConditionTemplate.sets_allegiance` is set (`allegiance.py`, ADR-4091). Rules are in
  [combat.md](combat.md), "Allegiance".

## Regard

`NpcRegard` is a notable NPC's signed opinion (-1000 to 1000) of a persona, organization or
society. It is separate from `NPCStanding` (ADR-0085). Read it with `get_regard`.

Play moves a persona-target opinion through **`record_npc_regard_event` only**. One event is one
`NpcRegardEvent` with a typed reason. It clamps the amount to
`RegardEventConfig.max_event_delta`, mirrors the change onto the PC's own relationship toward the
NPC (positive is affection, negative is conflict), and re-checks the character's open beats.

The sources are combat (a PC defeats, or is critically hurt by, a notable opponent), the
`SHIFT_NPC_REGARD` consequence effect, a stake resolution's `npc_regard_delta`, and
`DistinctionRegardSeed` rows applied at character creation.

Citations (`NpcRegardEvent.clean()`): a distinction seed cites nothing; a GM adjustment cites at
most one record; the two combat reasons cite their combat action or the scene; the social reason
cites the scene; a stake cites its resolution. A reason never rests on free text.

`author_npc_regard` is the GM authoring door. It sets the value directly, records one event for
the net change for a persona target (an organization or society target records none), with no
cap, and does not mirror onto the PC or re-check beats.
`is_bond_story_vital` derives "story vital" from the size of the value and
`story_vital_threshold`; there is no stored flag.

## Summonses

`OfferSummons` is an offer directed at a persona (`summons.py`). For a Court's role, a refused or expired
summons drops affection and can fire an escalation, and accepting resets the streak. Other roles
record only the status.

## Endpoints

Under `/api/npc-services/`:

| Path | Who |
|---|---|
| `standings/`, `roles/`, `offers/`, `cooldowns/`, `permit-details/`, `clue-details/`, `mission-details/`, `staffing-profiles/`, `staffing-lines/`, `lifecycle/` | staff |
| `reaction-lines/` | staff |
| `personality-traits/` | GMs, Guides and staff, read only |
| `interactions/{start,resolve,end}/` | any signed-in player, as their acting character; one interaction per character |
| `summons/` | GMs and staff create and see all; a player lists and answers their own |
| `recorded-profiles/` | the owner's list and `complete` |

Telnet uses `hire` for the same interaction and summonses.

## Posted NPCs

`NPCAssignment` posts a functionary or an owned asset to a room as GUARD, DOORMAN, SERVANT or
LISTENER, one active posting per room and role. The listener post is made and ended through
[tasking.md](tasking.md). For guard, doorman and servant, only the room's owner assigns, unassigns
or lists (`guard`, `doorman`, `servant` on telnet; actions in `npc_assignments.py`). The owner can
post a functionary standing in that room, or an asset their persona owns. Guard and doorman checks read the room's cached list, so
a move costs no query.

A new posting retires the old one for that room and role. The guard actions are `assign_guard`,
`unassign_guard` and `list_guard_assignments`, with the same triplet for doorman and servant.

### Guard

`check_guard_detection` runs after a character arrives. It ignores anyone with at least guest
standing in the room.

- A sneaking arrival rolls Stealth (`SecurityCheckKind.SNEAK`, Normal for the scene's level). A
  success ends it. A failure removes the sneak stance.
- Anyone else is noticed with no roll.

The guard calls out to the room, and the owner is told if in the room (every member there, for an
organization owner). The owner's line names the intruder by character key, not the face worn. No
security log is kept.

### Doorman

`announce_arrival` names every arrival to the room, except to the arriver. There is no check, no
standing test and no concealment test. Each listener reads the name of the face they see.

### Servant

- **Fetch** (`servant_fetch.py`): when `get`, take-out or wearing an outfit fails only because the
  item is in another room, a servant posted anywhere in the area chain brings it after a delay.
  The actor needs owner or tenant standing. Moving cancels it.
- **Meal and bath** (`servant_ambience.py`): the same standing. The meal is description only. The
  bath also recovers physical fatigue. Leaving the room before it finishes gives nothing.
- Servants carry no household news. `tidings.services.house_feed_for` only reads other systems'
  records, so there is nothing to push a message into.

### Expulsion

`expel <character>` is an out-of-character safety valve. It cannot be resisted: no check, whatever
the target's power. Only the room owner may use it. A servant on duty is named as the escort, and
does nothing more. The target is moved through the first exit by key order (in a building, an exit that leaves it comes first) and an `ExpulsionBar`
is written for that room and **character**, keeping the face seen. `expel/lift` finds the bar by
that face's name, whatever is worn now.

The bar is checked before the move by ordinary exit traversal (including walked travel), portal
travel and `home`. A move made another way does not check it.
