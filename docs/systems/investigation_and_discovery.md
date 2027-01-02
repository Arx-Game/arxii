# Investigation & Discovery

The mystery core loop, built as one reusable spine over existing systems. Players
discover hidden things — lore (codex entries), missions, held captives to rescue,
character secrets, and masked identities — by **acquiring clues** and **resolving**
them. Lives in `src/world/clues/`. Epic: #1143.

## The model: a clue is a pointer, on three independent axes

A `Clue` is a pointer defined by three orthogonal things:

1. **Target** — *what it points at.* `target_kind` (DiscriminatorMixin) ∈ `CODEX` /
   `MISSION` / `RESCUE` / `SECRET` (#1334) / `PERSONA_LINK` (#2120) / `ITEM` (#2540),
   with a matching per-kind FK (`target_codex_entry`, `target_mission`,
   `target_captivity`, `target_secret`, `target_persona`, `target_item_template`).
   **Invariant:** a clue cannot save without a target (`clean()` enforces exactly one) —
   no red herrings, no empty clues. The target also drives the "you already know this"
   flag (`target_already_known`) — a known-target clue is surfaced, not hidden.
   **PERSONA_LINK is the documented multi-discriminator exception:** it points at a
   *pair* of `scenes.Persona` rows (`target_persona` + `target_persona_linked`, both
   required together — `clean()` folds in the second FK, per `DiscriminatorMixin`'s
   multi-discriminator override guidance). **ITEM is a second such exception (the
   2026-08-27 exact-pointer ruling, #2540):** `target_item_template` is the required
   discriminator target ("any of this kind"); the optional `target_item_instance`
   narrows it to "this exact one" (must be an instance of the same template when both
   are set). ITEM has no "already known" concept and no `AUTOMATIC` grant — the held
   `CharacterClue` row *is* the knowledge, read by
   `world.scenes.boon_services.character_has_item_pointer`, the exact-pointer predicate
   a named-item boon ask will gate on (alongside the equivalent `CodexEntry`/`Secret`
   item pointers — same shape, own FKs, no clue involved).
2. **Acquisition** — *how you come to hold it.* A room **search** (`RoomClue` + the Search
   action) or a passive **trigger** (`ClueTrigger`, fired on room entry). Both record the
   holding via `CharacterClue` (roster-scoped, idempotent `acquire_clue`). Every surface that
   hands a clue to a character (search, triggers, visions, asset intel, org-task clue pools,
   spy payouts, listener real catches, the twisted-rite leak) calls the one entry point
   `find_clue(roster_entry, clue)` (#4331): `acquire_clue`, then `grant_clue_target` when the
   clue is AUTOMATIC. `acquire_clue` alone stays the hold-only primitive (research evidence,
   the accusation counter-clue). A listener's planted red herring grants whatever its mode, so
   it collects like a real catch. The twisted-rite leak mints a RESEARCH clue: a witness's
   hunch is a lead to investigate, never an on-the-spot reveal.
3. **Resolution** — *how holding it becomes having the target.* `resolution_mode` ∈
   `AUTOMATIC` (granted on acquisition — `grant_clue_target`) or `RESEARCH` (won through a
   collaborative research project).

## Rows and staff placement (#2451)

- `Clue` has a natural-key `slug` and is in `CONTENT_MODELS`, so it exports to the content repo.
- `CharacterClue` is the held clue, per roster entry. `ResearchProjectDetails` names the clue a
  `ProjectKind.RESEARCH` project works toward.
- `RoomClue` and `ClueTrigger` carry a nullable unique `fixture_key`, set when staff place them
  from the world-builder canvas with `staff_place_clue`, `staff_remove_clue`,
  `staff_place_clue_trigger` and `staff_remove_clue_trigger`: staff, or a GM with an
  `AreaBuildGrant` covering the room (`BuildWarrantPrerequisite`).
- Grid bundles carry `clues` and `clue_triggers` sections, naming rooms by `fixture_key` and the
  clue by `slug`. `load_grid_bundles` upserts them and reports, never deletes, a fixture-keyed row
  missing from a reimported bundle.

## The held-clue journal (#1575)

`GET /api/clues/held/?character_sheet=<id>` (`MyHeldCluesView`, `HeldClueSerializer`) lists held
clues, newest first, only for characters the requester plays. The web `CluesTab` shows it on the
character sheet. Telnet has no full journal. `search start` lists only the held leads that want
research at a lab.

## Acquisition surfaces

- **Search (active):** `RoomClue` anchors a clue to a room with a `detect_difficulty_level`.
  `SearchAction` (`actions/definitions/investigation.py`) charges AP + mental fatigue (via
  the declarative cost on the `Action` base) and calls `search_room`, which rolls the
  seeded **Search** CheckType (Perception+Investigation) against each hidden clue's
  difficulty and acquires the ones spotted.
- **One check for everything hidden (#6300, ADR-6300).** A search also looks for concealed people
  and things, secret exits (`search_room_exits`) and traps (`search_room_traps`). Each of them,
  and each clue, is one roll of `search_finds` (`checks/services.py`): the Search CheckType with
  the searcher's gathered modifiers, against that thing's own difficulty. Anything new that a
  search can find rolls there too. The roll is made only when something is hidden, so it is
  silent and a miss leaves no sign of it (#5618). A find is no secret any more:
  `settle_silent_find` records its Legend and its long odds and spends the once-only conditions
  that helped, as for any roll. The result names everything found. The web room panel's "Search
  the room" button sends the same `search`.
- **Trigger (passive, room):** `ClueTrigger` anchors a clue to a room; `maybe_grant_clue_triggers`
  fires from `Character.at_post_move` (alongside the mission ROOM_TRIGGER dispatch) and
  grants eligible, not-yet-held clues with no roll — the world reveals it because of who you
  are / where you are. The player is told via the clue's authored description
  (`send_narrative_message`).
- **Trigger (passive, item):** `ItemClueTrigger` anchors a clue to an item **kind**
  (`items.ItemTemplate`); `maybe_grant_item_acquisition_clues` fires from the inventory
  give/pick-up chokepoint (`_fire_item_acquisition_triggers`, scheduled `on_commit` +
  `run_safely` so a hiccup never breaks the transfer) when a character acquires an instance of
  that kind — "acquiring an item your past-life soul is tied to". Same eligible/not-yet-held
  semantics as the room trigger (the two share `_grant_triggered_clues`). Player-facing
  acquisition only (`give` / `pick_up`); reward/factory-created items are a deferred follow-up.
- **NPC reveal (active, #3428):** `OfferKind.CLUE_REVEAL` on `npc_services.NPCServiceOffer` —
  staff attaches a pre-authored clue to an **NPCRole** (every placed Functionary of that role
  can reveal it; persona-anchored Story-NPC knowledge is a deliberately deferred later slice).
  Fires GM-less through the existing interaction loop: `available_offers()` excludes the offer
  once the character's roster entry already holds the clue (the "you already know this" rule
  stays the journal's job, not a re-offered NPC line); the `run_clue_reveal_offer` effect
  handler rolls the offer's own `check_type`/`check_difficulty_level` (final offers skip the engine's
  check application — see `run_clue_reveal_offer`'s docstring) and, on success or a null
  check_type (auto-success), calls `acquire_clue` + `grant_clue_target` — the same chokepoint
  Search and Research use. Reveal voice is reaction-line flavor + the clue's authored
  description; a persona with no roster tenure fails closed with a clear message rather than
  silently no-op-ing.

## Resolution paths

- **AUTOMATIC** (`grant_clue_target`): CODEX → the character learns the entry
  (`CharacterCodexKnowledge.add_progress`, firing the codex KNOWN reactivity hook); RESCUE →
  the finder is handed the rescue mission (`grant_rescue_mission`, captive as
  `rescue_target`); SECRET → the finder learns the secret's fact
  (`grant_secret_knowledge`, #1334); PERSONA_LINK → the finder pierces the mask
  (`_grant_persona_link_target`, #2120): a normalized `scenes.PersonaDiscovery` row is
  `get_or_create`d for the finder's character sheet — the **only in-game producer** of
  `PersonaDiscovery`. Piercing stays GM-authored per ADR-0033: a linking clue must exist
  and be planted (Search / triggers / research all work, like any clue kind); there is
  no direct "study persona" roll against an arbitrary masked character. MISSION →
  the finder is handed the target mission through `grant_clue_mission` (#4327), the
  same grant RESEARCH makes per contributor; it grants silently, skips a holder of an
  ACTIVE instance, and logs rather than raises on a failed grant. The surfaces that
  follow acquire-then-grant for AUTOMATIC clues are room search and clue triggers
  (`clues/services.py`), visions (`send_vision`, #4327; a vision's clue is CODEX or SECRET,
  `VisionClueNotFact`), a pledge's written-ahead answer (#4333 slice 3: its fact clue rides
  the vision, its follow-up clue goes through `find_clue` on Partial Success and above;
  `worship/answer_services.py`), NPC effects, tasking listeners, spy payouts and stake
  resolution.
- **RESEARCH** (`world/clues/research.py`): a `ProjectKind.RESEARCH` project (on the shared
  `world/projects` framework) targeting a clue. Contributors spend AP to make Research rolls
  (`contribute_research`); progress scales with the outcome, **floored at 0** (a failed help
  never detracts). The weekly setback #1146 asks for would be the only negative.
  `apply_research_setbacks` is `[BUILT, NOT WIRED]`: it waits for the bad-luck roll that
  picks which projects are hit, which is `[ABSENT]`.
  On completion, `resolve_research` grants the clue's target to every distinct
  contributor: CODEX (`grant_codex_entry`), SECRET (`grant_secret_knowledge`, plus
  accusation nullification), and MISSION (#3429 — `grant_clue_mission`, the shared grant
  AUTOMATIC clues use (#4327), with a per-contributor STORY notification) are wired; RESCUE /
  PERSONA_LINK / ITEM targets remain a documented RESEARCH-resolution extension point
  (#1143) — their AUTOMATIC-mode grants above are unaffected. `search start` lists and
  opens exactly the wired kinds (`RESEARCHABLE_CLUE_TARGET_KINDS`, #5710). A mission is paid
  out once to each character who has held its contract (`target_already_known`): a lead to one
  the character has held is not listed, `search start` with its name says why, and a finished
  project tells a contributor who has held it. Coming along on somebody else's does not count.

## Two-layer gating

Every placement gates on two independent things (via `world.predicates`; the epic's "gating
is layered"):

- **Capability / skill** — the detect (Search) check, against `detect_difficulty_level`.
- **Access** — an `eligibility_rule` predicate (`JSONField`, same shape as
  `MissionTemplate.visibility_rule`) on `RoomClue` / `ClueTrigger` / `ItemClueTrigger`. Empty
  `{}` = open to anyone (the clue default, unlike missions' default-locked); a rule restricts
  on identity / org / resonance / species via `world.predicates`.

### Authoring "who is eligible" — convention

Gate on existing predicate leaves; **do not add a bespoke leaf per concept.** Pick the leaf by
the fact's lifetime:

| Fact | Leaf | Note |
|---|---|---|
| Permanent identity — "umbral noble", "old soul", (a permanent) "sineater" | `has_distinction` | by Distinction slug; Distinctions already model nobility ("Noble Blood" + variants) and Old Soul |
| Live, lifecycle-bound state — "currently soul-tethered" | `has_condition` | by `ConditionTemplate.name` |
| Magic alignment / attunement | `has_resonance` / `min_resonance_level` | |
| Org / society standing | `is_member_of_*` / `min_org_rank` | |
| A capability at a strength - "with aura sight at 5 she sees this" | `min_capability` (#5423) | `{"name": "aura_sight", "value": 5}`; the effective capability value, so a sight cast, worn gear or a perk condition counts; `has_capability` is the same at above 0 |

Compose with `{"op": "AND"|"OR"|"NOT", "of": [ … ]}`. Example — *clue for an umbral noble who is
a sineater and has an old soul*:

```json
{"op": "AND", "of": [
  {"leaf": "has_distinction", "params": {"slug": "noble-blood-umbral"}},
  {"leaf": "has_distinction", "params": {"slug": "sineater"}},
  {"leaf": "has_distinction", "params": {"slug": "old-soul"}}
]}
```

A new "kind of person/magic" = a **Distinction row (data) + author the rule**, never new code.
The `eligibility_rule` is marker-agnostic, so a subsystem owner can choose distinction-vs-condition
for their own state (e.g. how a sineater is marked is TehomCD's call) without touching the
predicate or clue layers. The only foreseen new leaf — `min_distinction_rank` (rank-thresholded
gates; `has_distinction` checks slug presence only) — is deferred until a rank gate is authored.

## Rescue-as-clue (#931)

Capture plants discovery, reusing the whole spine. Authored at mission-design time: the
CAPTURE consequence effect and `CaptivityConfig` carry the rescue clue's name / description /
detect difficulty + the rescue mission template (override-then-default). On capture,
`_apply_capture` stamps `Captivity.rescue_template` and `plant_rescue_clue`s a RESCUE clue at
the capture site; allies who `search` there are handed the rescue. `resolve_captivity` calls
`clear_rescue_clues` when the captive is freed.

## Authoring the clue itself (#3432)

Minting the `Clue` row (as opposed to placing an existing one, see "Acquisition
surfaces" above) is `author_clue` (`actions/definitions/world_builder.py`, beside
the placement actions), the last piece of the self-service authoring loop: write
the secret (`StaffSecretsPanel`/`AuthorSecretDialog`), mint the clue pointing at it,
place it, players discover it — no Django admin round-trip.

**Gate: SENIOR GM or staff** (`MinimumGMLevelPrerequisite(GMLevel.SENIOR)`, staff
bypass built in) — one tier above the JUNIOR trust most GM-authoring verbs use.
Lore invention is treated as the single most dangerous GM power (owner ruling,
2026-08-28): a canon-creating surface like this — a clue can point at any codex
entry, mission, secret, or masked identity, and once discovered its target is
*granted* — gates harder than a mechanical GM verb, not the same tier. **SECRET-target
clues are additionally staff-only** (Decision 1a): no GM-scoped secrets listing
exists (`AuthoredSecretViewSet` is `IsAdminUser`-only, and `Secret` records no
authoring GM account), and the entry point ("Author a clue to this secret") lives
on the already staff-only `StaffSecretsPanel`. CODEX / MISSION / RESCUE / ITEM /
PERSONA_LINK targets are open to SENIOR GMs. When in doubt on this axis, the rule
is to gate harder, not looser.

**The policy is one callable, shared beyond authoring (#3566).**
`world.clues.services.clue_target_kind_allowed(account, target_kind)` holds
the SENIOR-GM-or-staff / SECRET-staff-only rule above as a single function:
staff may target anything, a non-staff account needs a `GMProfile` at SENIOR
or above, and SECRET targets are refused regardless of level. `author_clue`
calls it (unchanged prerequisite; the extraction just moved the check out of
the action body), and `world.stories.serializers.StakeRewardLineSerializer`
now calls the same helper to gate a CLUE-sink `StakeRewardLine`'s
`clue.target_kind` (see `docs/systems/stakes.md`'s "Two-sided Contract" - a
stake reward can only point at a clue the authoring GM would also be allowed
to mint).

Kwargs: `name`, `description` (the clue text), `target_kind`, `target_id` (the
primary target pk per `Clue.DISCRIMINATOR_MAP`), optional `target_secondary_id`
(the paired persona for PERSONA_LINK — required — or the narrowing item instance
for ITEM — optional). Validation delegates entirely to `Clue.clean()` (the
target-kind/FK discriminator invariants); the action only resolves each id against
the model's own FK relation first so a dangling pk fails cleanly rather than an
`IntegrityError` at save time. `slug` is generated explicitly (`slugify(name)` +
numeric-suffix uniquify on collision) — `Clue.slug` has no auto-populate, and both
place actions resolve a clue by slug, so a null slug would silently break the
placement handoff. Result returns the new slug (actor-only, no room emit).
Acquisition tuning (detect difficulty, eligibility) stays at placement, not
authoring — no new target kinds or resolution modes.

Frontend: `PlaceClueDialog`'s "New clue…" affordance and `StaffSecretsPanel`'s
"Author a clue to this secret" both open the shared `AuthorClueDialog`
(`frontend/src/clues/components/`); on success the returned slug pre-fills the
placement flow. The frontend hides the SECRET target kind from a non-staff
account, but this is show/disable only — the server refusal above is the
authority. No telnet verb — authoring tools are web-only by standing rule.

## GM clue search (#3566)

`GET /api/clues/search/?q=` (`ClueSearchView`, `IsAuthenticated` +
`IsGMOrStaff`) is a small, purpose-built picker endpoint for the stake
reward-line editor (`RewardLinesEditor`'s CLUE sink), not a general clue
browser. It filters to `RESOLVABLE_CLUE_TARGET_KINDS` (codex, rescue, secret,
persona link - the same set `StakeRewardLine.clean()` accepts; an ITEM-target
clue is a bare pointer, not a coherent reward target), then runs each
candidate through `clue_target_kind_allowed` for the requesting account so a
GM is never offered a clue they aren't permitted to aim. Returns at most 25
`{id, name, target_kind}` rows (`ClueSearchResultSerializer`) - no
description or target FK, since the picker is for choosing which clue to
grant, not for browsing clue content.

## Build constraint (authoring vs. mechanism)

Everything player-facing is **authored data**, never agent-generated: clue text, detect
difficulties, eligibility rules, research magnitudes, the Search/Research CheckTypes, and the
Investigation skill are all staff-editable rows (admin), with sane defaults. Code ships the
mechanism + schema; *which* clues exist and *how much* each adds are deferred to author
passes.

## Reuse ledger (what this is built on)

| Concern | Reuses |
|---|---|
| Clue → codex pointer | absorbed the old `codex.CodexClue` (now generalized `Clue`) |
| Hidden room-anchored findable | mirrors `room_features.Trap` |
| Research projects | `world/projects` `Project`/`Contribution` + a `RESEARCH` kind |
| Check resolution | `perform_check` + data `CheckType`/`CheckTypeTrait` |
| AP / fatigue | declarative cost on `Action` base → `ActionPointPool` + fatigue pipeline |
| Access gating | `world/predicates` rule trees |
| Rescue grant | `missions.grant_rescue_mission` (#1134) |
| Player notification | `narrative.send_narrative_message` |

## Status

Shipped: clue model, Investigation skill + CheckTypes (seed), search action + declarative
cost, eligibility gating, RESEARCH kind, rescue-as-clue (closes #931), passive enter-room
triggers, the `author_clue` mint-then-place authoring loop (closes #3432 — no more
Django admin round-trip), and NPC-held clues via `OfferKind.CLUE_REVEAL` (closes #3428 —
talking to NPCs is now a first-class discovery channel, role-anchored). Remaining (see
`docs/roadmap/investigation-discovery.md`): more trigger sources (resonance / soul-tie),
persona-anchored Story-NPC knowledge (#3428 Decision 2, deliberately deferred), and the error-handling service (#1164) that replaces the interim
log-and-continue in the trigger hooks.
