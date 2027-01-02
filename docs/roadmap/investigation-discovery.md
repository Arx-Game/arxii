# Investigation & Discovery

**Status:** in-progress — core loop shipped. Epic: #1143. System doc:
[`docs/systems/investigation_and_discovery.md`](../systems/investigation_and_discovery.md).

## Built (2026-10-17, #4397: hooks at the table)

A table GM reads, in one place, every hook a seated character carries (a creation pick's
secret, a staff-written one, a line the player left) with the truths written under each, and
writes a truth the player cannot see yet or a hook of their own (`Secret.hook`, `author_truth`,
the table route and its Hooks tab). A past life is a hook until a GM makes it a truth.
Creation's own hook picks come with #4395.

## Why this matters

Mystery and investigation are the core loop — Arx 1's clue/research system was its most
beloved feature. Arx 2 is built around incremental discovery: hidden lore as a puzzle-box,
clues that always point at something real, and a discovery spine that lore, missions, and
rescues all reuse rather than each reinventing.

## The model

A **clue is a pointer** on three independent axes: a **target** (codex entry / mission /
rescue-a-captive / character secret / masked-identity pair; never empty), an **acquisition**
(room search, passive trigger, or an NPC revealing it, #3428), and a
**resolution** (granted automatically, or won through a collaborative research project).
Every player-facing detail — clue text, difficulties, eligibility, research magnitudes — is
**authored data**, never agent-generated; code ships the mechanism, GMs fill the menu.

## Shipped

- **Clue model** (#1144) — Target-polymorphic pointer; absorbs the old codex `CodexClue`.
- **Investigation skill + Search/Research CheckTypes** (#1145) — seed data.
- **`search` action + declarative AP/fatigue cost on the `Action` base** (#1154 A/B).
- **Secret exits and one search check** (#6300, ADR-6300): staff make one side of an exit secret
  and a search finds it. Clues, hidden people, traps and secret exits all roll the same Search
  check. Telling someone else about a secret exit is not built.
- **Eligibility gating** (#1154 C) — predicate access layer over the skill check.
- **RESEARCH project kind** (#1146) — collaborative, AP-funded, floored progress. The
  weekly setback is not on the game clock: it waits for its bad-luck roll.
- **Rescue-as-clue** (#931 / #1159) — capture plants a discoverable rescue clue; closes the
  captivity arc.
- **Passive enter-room triggers** (#1160 slice A) — clues revealed on entry by precondition.
- **PERSONA_LINK target kind** (#2120) — mask piercing as a clue: a GM-planted clue pointing
  at a `target_persona`/`target_persona_linked` pair; AUTOMATIC resolution `get_or_create`s
  the finder's `PersonaDiscovery` (the only in-game producer — no "study persona" roll,
  per ADR-0033). Journey test: plant → search → per-viewer reveal, with a non-discoverer
  negative (`world/clues/tests/test_persona_link_clue.py`).
- **The reveal rule reads for the character you are on** (#4413, ADR-4413-A) — a
  discovery reveals a mask to the one character that holds it, and a disguise sight (#4396)
  belongs to that one character too (since #5337 it eases the identification check and
  reveals nothing); the player's other characters still meet a stranger, in `look`, the feed
  and the sheet. Staff unchanged. Journey: `src/integration_tests/test_the_character_you_are_on_journeys.py`.
- **`author_clue` authoring surface** (#3432) — the last gap in the self-service authoring
  loop: minting the `Clue` row itself, previously Django-admin-only. `author_clue`
  (SENIOR GM or staff, staff-only for SECRET targets — canon-creating surfaces gate hard)
  + the shared `AuthorClueDialog` reached from `PlaceClueDialog` ("New clue…") and
  `StaffSecretsPanel` ("Author a clue to this secret"). See the system doc's "Authoring
  the clue itself" section.
- **NPC-held clues** (#3428) — a fourth acquisition surface: `OfferKind.CLUE_REVEAL` on the
  existing `npc_services` offer/interaction framework. Anchored to the `NPCRole` (every
  placed Functionary of the role can reveal it — persona-anchored Story-NPC knowledge is a
  later, deliberately deferred slice); fires GM-less; the offer's own `check_type` gates the
  reveal (the handler rolls it directly, mirroring `raise_court_grant`, since final offers
  skip the engine's own check application) and grants through the same
  `acquire_clue`/`grant_clue_target` chokepoint Search/Research use. Talking to NPCs is now a
  first-class discovery channel, not just flavor text.

## Remaining

- **More trigger sources** (#1160) — resonance / past-life soul-tie (item-acquisition
  shipped via `ItemClueTrigger`). Needs a verify-against-code pass on which predicate leaves
  exist before designing (likely a "flag the holes" moment — resonance probably exists,
  soul-tie may not).
- **Persona-anchored Story-NPC knowledge** (#3428 Decision 2) — a Story NPC's own persona
  knowing something distinct from its role, deliberately deferred at spec time.
- **Clue journal UI** — the web surface where players see held clues, known-target flags, and
  pursue research. Frontend; wants a UX design pass.
- **Scandal target kind** — the remaining social-information target; informational shape not
  yet settled (deliberately stubbed in the discriminator). (SECRET shipped in #1334;
  PERSONA_LINK shipped in #2120.)
- **Error-handling service** (#1164) — replace the interim log-and-continue in the trigger
  hooks with a Sentry-style report + user-facing error, per TehomCD's review.

## Design principles

- **No red herrings, no empty clues** — a clue always points at something real; a known
  target is surfaced ("you already know this"), not hidden.
- **Two-layer gating** — capability (the skill check) *and* access (an eligibility predicate);
  magic/threads raise effective capability so gifts light up options without per-gift wiring.
- **Reuse the spine** — search → acquire → resolve is one machine; rescue and research are
  consumers, not parallel systems.
