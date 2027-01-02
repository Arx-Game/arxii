# Arx II Roadmap

[#5495](../systems/challenge-meters.md) brings combat, conditions, health and social progress onto shared, staff-authored rules.

> For AI agents and developers: this is the big-picture view of what needs to be built
> for Arx II to reach MVP and start alpha playtesting. Each domain links to a stub file
> with more detail. Check those stubs before starting work on any system.
>
> **Planned-but-unbuilt systems** (designed/intended, no code yet — battles, mounts, companions,
> ships, the spell system, racial framework, dreamstates, …) are recorded in
> [`planned-systems.md`](planned-systems.md) so design intent stops getting lost. **Current
> player-reachability** of built capabilities is tracked in
> [`../audits/2026-06-25-player-reachability-coverage.md`](../audits/2026-06-25-player-reachability-coverage.md).

---

## What Is Arx II?

Arx II is a **web-first multiplayer RPG** — an MMO designed for collaborative roleplay at
a scale no tabletop game or traditional MUSH can achieve. Hundreds of adventuring parties
share one persistent world where every player's actions affect everyone else. The React
frontend is the primary interface; telnet is a secondary compatibility goal.

The game has three interconnected gameplay pillars. Most systems span all three — these are
loose conceptual groupings, not rigid boundaries.

### The Three Pillars

1. **Living Grid** — Characters roam the world solo or in small groups, taking missions,
   interacting with rooms and objects, and changing the world through their actions. A
   character might assassinate a target for their guild, protect a caravan, go harvesting,
   or fight in a war — and the consequences ripple outward.

2. **Character Relationships** — Players RP together, develop relationships, grow emotionally,
   strengthen bonds that improve combat effectiveness, share secrets, and discover magic through
   their connections. This is the heart of the game — MUSH players already love relationship RP,
   and our systems mechanically reward it.

3. **GM Tables** — Staff and volunteer GMs run stories for players. Each GM manages a "table"
   of PCs, overseeing their story arcs and adventures. GMs level up with trust, gaining the
   ability to run higher-impact stories. One staffer coordinates all GMs to maintain a single
   connected world.

## Design Principles

These are **hard requirements**, not aspirations. If a system doesn't meet these, it ships
broken regardless of technical correctness.

- **Engagement is survival.** The game lives or dies on social energy. If players aren't having
  fun and falling in love with their characters and the world, the self-sustaining RP ecosystem
  collapses. Systems must actively create fun, not just be mechanically correct.

- **Reward what players already enjoy.** RP, relationships, creative writing, dramatic moments —
  these are what MUSH players do naturally. Our systems give mechanical rewards for them.

- **Escape valves everywhere.** Encourage dramatic intensity and rivalry, but always provide easy
  de-escalation and opt-out. Players must never feel trapped or obligated. When drama stops being
  fun, there must be an easy exit.

- **No PVP killing.** This frees us from symmetrical balance concerns and lets us optimize for
  "feels cool" rather than "perfectly fair." Combat is always Players vs. the Bad Guys.

- **Heroic by design.** Systems should consistently set the stage for breakthrough moments — being
  battered down, on the edge of defeat, then breaking through to become who you were meant to be.
  Think superhero team-up arcs, not grindy attrition.

- **Web-first UX.** Design for modern web interfaces with interactive components, visual feedback,
  and responsive layouts. Don't design around text-command-and-response patterns. Let telnet
  support follow where it can.

For the day-to-day rules that flow from these pillars — player respect
hard rules, cooperative-RP constraints, risk visibility, GM authority
limits, IC-vs-UI placement, etc. — see [`design-tenets.md`](design-tenets.md).

## System Domains

| Domain | Status | Summary |
|--------|--------|---------|
| [Character Creation & Identity](character-creation.md) | skeleton | 11-stage CG flow, backstory, appearance, species, paths. CG-world content now seedable (#1333); admin Game Setup hub for clone hosts. **#5381:** Final Touches offers the personality cards in one grid and a player writes likes, struggles and goals; the three open questions are gone. |
| [Character Progression & XP](character-progression.md) | in-progress | XP, skills, path steps, Audere Majora, power tiers, the Durance. **#5381:** goals without domains, likes and struggles, tagged checks, reveries, the crashout, and fatigue that comes back by a regain, Sleep and Rest. |
| [Magic System](magic.md) | in-progress | Affinities, resonances, gifts, techniques, threads, spells |
| [Capabilities & Challenges](capabilities-and-challenges.md) | in-progress | Properties, capabilities, applications, action generation, challenges, situations |
| [Combat](combat.md) | in-progress | Party combat (Phases 1–9 + clash + web UI, now including the GM lifecycle panel [#3067: create/spawn NPC/manual round control/ready-toggle] + escalation/passives/aftermath complete; NPC-tier gap tracked), battle scenes, duels — champion-duel/battle staging still telnet-first |
| [Missions & Living Grid](missions.md) | in-progress | Branching narrative quests, world consequences, co-op group beats, support moves |
| [Crafting, Fashion & Economy](crafting-economy.md) | in-progress | Crafting expressiveness arc (#2881) + market/fence + fashion cachet economy (#2959) shipped; housing purchase, harvesting (#2998) remain |
| [Items & Equipment](items-equipment.md) | in-progress | Worn items, body slots, layered coverage + Reveal (#2965) shipped; body markings (#2985) and visible-equipment web polish remain |
| [Rooms, Buildings & Estates](rooms-and-estates.md) | skeleton | What ownership of rooms/buildings/estates unlocks — servants, decoration, vaults, special-purpose rooms |
| [Relationships & Bonds](relationships.md) | shipped | **#3957 — ties, redrawn:** a tie is two directed sides; each names the other with labels at one of three forward-only awareness stages (Private, Clandestine, Public) and never deletes one; both sides pool one depth grown by scenes together and weekly AP; each claims its own tier on one ladder with a capstone journal entry and XP; Affection and Conflict are moved only by play. Mutual hostile labels are the antagonism consent (consent's RIVALS mode, journals' Retort and Condemn). Remaining: Relationship Prestige (its own issue) and companions in combat (a later expansion). ADR-0308 |
| [RP Interaction & Scenes](rp-scenes.md) | in-progress | Rich text editor, action-attached poses, scene engagement, three-mode round framework. **One check display (#5373):** one describe service and one set of React components show every check as the chart's difficulty word plus the whole rank gap, with the chance of each result and a can-kill mark. A recorded roll draws as a check line on every Interaction, one two-level wheel reaches everyone who sees the roll, and a GM's words are rank gaps from the story's level. |
| [Events](events.md) | **MVP complete** | Scheduled RP gatherings, calendar, invitations, room modifications |
| [Stories & GM Tables](stories-gm.md) | in-progress | Story arcs, GM tables, GM trust tiers (`GMProfile.level`; there is no player-trust axis, ADR-0292), time reconciliation |
| [Codex & Knowledge](codex.md) | in-progress | Lore repository, character-scoped knowledge, research, secrets |
| [Investigation & Discovery](investigation-discovery.md) | in-progress | Clue model, room search, passive triggers, NPC-held clues (#3428), collaborative research projects, gating, rescue-as-clue — core loop shipped; more trigger sources + journal UI remain |
| [Journals & Expression](journals.md) | in-progress | IC writing, praises/retorts, freeform tags, weekly XP rewards. Action-backed (#1350): web+telnet (`CmdJournal`/`CmdGoal`) converge on `action.run()`. Web frontend shipped (#2160): `/journals` page + in-scene sidebar tab |
| [Societies & Organizations](societies.md) | in-progress | Societies, organizations, reputation, legend, alter egos |
| Almanach de Catenys | shipped (staff + definer) | **#3983 (ADR-0309–0313, ADR-0316):** a staff feudal-ladder builder over `Title`/`Area`/`Domain` — plant/batch/name rungs down to a barony seat (new `AreaLevel` rungs BARONY/COUNTY/DUCHY/EMPIRE between CITY and CONTINENT), liege-by-containment with vassal re-homing (only where the new holder is interposed, ADR-0316; a definer's own house swears to that containment liege, the charter's own `liege` being the fallback), and a ladder + house-document API/React console (permissioned per endpoint — see `docs/systems/houses.md`'s API section). House charter/fealty/demesne/estate/holdings editing, kin + household authoring (with the `believed_deceased` public-belief layer), and publish/unpublish round it out; `HouseState` and a schema-only `Title.claimant_org` land the house-state/contested-title axes, a claim's actual resolution left to a later loop. **Plan B (definer self-serve claims) SHIPPED (ADR-0314/ADR-0315):** `OriginTemplate.max_claim_tier` + `Area.is_capital` gates, `claim_grants` (the claimed chain + loose baronies it swallows, never a vassal's own held seat), the shared `record_kin` kin-writing engine, nested `HouseClaimKin`/`HouseClaimLand` rows on `submit_house_claim`, `materialize_house_claim` seating the whole grant + placing the definer-written kin tree + an optional estate, the definer-facing serializer + "Define a house" CG panel (browser-held draft until one submit, ADR-0314), and a demo definer ladder + Playwright journey spec — see `docs/systems/houses.md` "Definer mode". **Every family, every person SHIPPED (#4239, ADR-4239):** the Almanach as the one place every family lives: a front page of three rolls (Noble, Crime, Commoner) with search, a page per person, per family and per domain, Create in place on every slot (Create Family carrying its holding by default, Create Kin with only a family, links to anyone in any family, Status Alive/RIP/Missing with the record's obituary, tier that rises, appable, link or mint a sheet), the crime ladder's authoring (#4081 folded in), and Books, Forces and Openings on the house, domain and crime pages. **The continental map SHIPPED (#4242, ADR-0328):** region maps on one world grid of 10-mile pips, geography uploaded as a Fantasy Map Generator file and rasterized to `TerrainPip` rows (staff paint survives re-uploads, every file kept in the database), politics carved by hand as `AreaFootprintPip` rows (a barony is one pip, containment enforced), the staff `region-maps` API and the Atlas's region-map view (carve, paint, colour by holder, click through to the Almanach title). The organizational ledger is #4243. **Realm layout SHIPPED (#4983, ADR-4983, ADR-4983-B):** staff draw a kingdom's outline by hand and the layout tool plants and partitions everything below it from a typed layout. Slice 1 (#4984): `Title.station` (seated, titular, potential), `CharteredFief` (what a title's charter holds, drawn on the map as the union of its fiefs), `TitleClaim` (a character's or a house's claim to rule a title, replacing `Title.claimant_org`), `Title.pledged_liege`, a staff re-parent of a held rung, the title page's Present Holdings and Historical Charter, and a character creation picker that offers seated titles below the crown only. Slice 2 (#4986): `parse_layout`, `preview_layout` and `lay_out_realm` (`houses/layout.py`, `houses/partition.py`), the `almanach_lay_out` action and the Lay out dialog on the realm ladder, with place names drawn from `NamePart.PLACE` entries of the realm's name culture. Slice 3 (#4988): Adjust takes pips from a sibling rung in one stroke, and a seat drag moves a barony's pip. Slice 4 (#4994): the place-name seed for the five realms and three regional cultures, and a kingdom line's `names <culture>` word. A kingdom is laid out from its counties up since #5029 (ADR-5029). Still owed on production, by the owner: the kingdom outlines, the place-name paste and the five layouts. **Nobility is macro (#5069, ADR-5069-A), slice 1 (#5071) shipped:** a `Domain` only at barony and county (a duchy is its counties, a kingdom its duchies, their numbers sums on read and their prose on their Area), population as a read-time formula toward a terrain-set capacity (`TerrainCalibration` authored per terrain, `DomainTerrainCount` cached at every carve, `DominionConfig` dials), a noble's land income by people (ADR-0319 amended); the sited developments of ADR-0320/0321/0322 stay as the grid layer. Slice 2 (#5076): layout seeds people by capacity, the title page's Held/Vassals split, a population column. Slice 3 (#5078): dormancy, a house nobody plays stops accruing. Slice 4 (#5080): regional events, one row the formula and the Atlas both read, the land beneath struck and recovering by formula, an awake house's crisis as the player-facing half. Founding and exploration are #5070. **Region map tiers and capitals (#5157, ADR-5157):** four tier toggles under the view picker (Kingdom, Duchy, County, Barony), capital markers sized by tier and named, baronies marked and named when Barony is on or their county is selected, Adjust reaching across the carved area's kingdom so a county's border can cross a duchy line, and a seat drag that grabs the drawn marker and shows where it may drop. **Rivers drawn by hand (#5189, ADR-5189):** a river is one unbroken line, Paint mode draws and erases rivers, an upload seeds only the twenty longest and no longer rewrites them, and Reset rivers puts back the file's major rivers plus the river beside each inland kingdom capital. |
| [Achievements & Discoveries](achievements.md) | in-progress | Achievement tracking, first-to-discover, stat tracking, chains |
| [OOC Social & Community](ooc-social.md) | in-progress | Kudos, friend tracking, visibility controls, engagement tools |
| [World Clock & Scheduled Systems](world-clock.md) | in-progress | Game clock, scheduler, weather, timed emits, holidays, rate limit resets |
| [Tooling](tooling.md) | in-progress | Player building tools, GM tools (level-gated), staff tools |
| [Covenants](covenants.md) | in-progress | Roles, speed ranks, gear compatibility, Thread anchor + API shipped — covenant entity / lifecycle / formation ritual still post-MVP |
| Vitals | in-progress | CharacterVitals model; #521 shipped the sheet surface over an owner/staff-gated `GET /api/vitals/<id>/`, FatigueBars extraction wiring the formerly-unmounted fatigue display (FatigueStatusView removed). **#3898** took the bars off the character sheet: condition reads as sentences on its Physical section for the owner and staff, and as one observational line for everyone else — a player checks their health, they do not watch it. `VitalsPanel` still serves the in-game `StatusPanel`. Needs non-combat integration |
| Character sheet | shipped | **#3898 — the Reference Sheet:** the web sheet is the reference sheet an artist makes for a character, on the Folio system. A night plate (art, name + titles, concept, quote, two glance lines, a clickable looks strip the owner wears) over eight sections replacing sixteen tabs — five public, then a marked break and three the owner alone reads (Knowledge, Estate, Growth). Gating is render-or-vanish, so the page keeps its shape for a stranger, a friend and the player alike. New payload: `looks` (tenure media tagged with the `MoodOption` each shows), `plate_ink`, `worn` (what the character has on, visible to anyone the #2985 layer walk says can see it, rather than only to the player who owns them) and `mentors` (#1165's Mentor's Vow bonds, which had no read surface before). Relationships, Kin, Standing, Titles, Distinctions and the spellbook were re-skinned into entries and rails, taking with them a duplicate header, an empty-state card and a second navigation bar. Friends left the sheet for the account. Remaining, all three needing Apostate's call rather than more building: the rumor a stranger sees in place of the gated bands is wired to nothing yet (the gossip system exists; which guideline it may draw from is the open question); a look does NOT follow the character's declared mood, because that mood is inward and owner-only (#2994) and driving a public portrait from it would publish the one thing that ruling keeps private, so the plate's caption no longer promises it; and the Gift sentence names no tradition, because `GiftEntry` carries none. Estate and Growth still place their existing panels inside the new headings, and the dwelling and tenancy cards are shared with the Renown page, so both keep their own chrome. Estate also has no "Owed and Owing" block: every debt model in `world` is organization-to-organization, so a character has no personal debt to read, and `currency.Contract` (persona to persona) has no frontend surface anywhere yet, so the other half would have to be built from nothing. Worship and the Tarot row are carried forward from the old page and re-skinned; the demo draws neither. The three remaining calls became their own issues: the rumor system (#3903), image rights and viewer filters (#3904), and tradition provenance on a taught gift (#3905). Ties visibility was ruled and built in #3906. **#4151 — the Gallery:** a public Gallery tab (looks as a 4:5 grid, every other picture in a tall frame with thumbnails, words and tools on hover only), a 4:5 look cropper with edge and corner handles, NSFW flag veiled for non-friends, staff-commissioned character art players can hide but not delete, one Delete that frees storage, and every portrait surface reading the worn look's crop; the Profile Media page and named galleries are retired. The rights-attestation half of #3904 stays open **#4730:** a stat a buff changes shows its stored value and the one the game uses (`buffed_stats` on the payload, "2 (9 with buffs)" in the Abilities band); an unbuffed stat shows one number. |
| Character sheet: Estate | shipped | **#3901:** the sheet's owner-only Holdings section is **Estate** — "holdings" reads as fiefs and the section is one person's money, things, roof and record, which is also the word its own will copy uses. Its dead "Domains your organizations hold will appear here" placeholder became a real read: `domains` on the sheet payload names the land the character's organizations hold, whose it is and where, gated on ACTIVE membership alone. Kept rather than deleted on Apostate's ruling, because a player new to a roster character may not know their house holds a keep and has nowhere else to learn it. Render-or-vanish does the heavy lifting: most organizations hold no land, so the block is usually absent. Fixed on the way past: `_persona_organization_ids` counted departed and exiled members as current, so an exile kept the organization's tenancies and vault access |
| Character sheet: Ties visibility | shipped | **#3906:** Covenant is PUBLIC — a covenant role is a thing a character IS in the world, the way a title is, and the Titles block beside it was always public. Standing is FRIENDS by default, with a new `standing_visibility` tier as the opt-in to PUBLIC; it is the only `SheetVisibility` field that does not default to SELF, because which houses someone belongs to is the kind of thing a friend knows and a stranger asks about. Both blocks now ride the sheet payload (`standing`, `covenants`) instead of the society and covenant-role endpoints, which was the actual reason a friend saw nothing: all three answer only for the characters the REQUESTER plays, so a visitor got an empty rail whatever the visibility said, and an owner got every character on the account and had to filter client-side. Fixed on the way past: #3901 had nested the Ties rail's Kin block inside Mentors, so every character without a Mentor's Vow lost their family from the page |
| Location access ladder | shipped | **#3902 (ADR-0305):** a key is not a tenancy. Apostate's four roles land as one field with three values on the existing grant (`LocationTenancy.kind` = GUEST / TENANT / TRUSTEE), with OWNER staying on `LocationOwnership` where the deed's one-active-holder lifecycle already lives. Guest is visitation only (locked exits, guards, wards, reaching a portal anchor); Tenant adds the servants, room features, setting a home, locking doors and handing out guest keys; Trustee adds structural building work and granting tenancy; Owner adds the deed and appointing or revoking a trustee. Revocation follows `granted_by`, not rank: the holder departs, the owner ends anything, otherwise only the granter takes it back. `is_tenant` was REMOVED rather than redefined -- it meant "holds any grant" and would have silently become "guest included" at all eleven sites that composed `is_owner or is_tenant` -- so each now names its rung via `has_standing`. Granting is authorized in `grant_tenancy` instead of deferred to callers who did not do it, and `granted_by` records who handed a key over. A key is actually giveable: `AssignRoomTenantAction` takes `kind`, the building manager's tenant section offers Key / Tenant / Trustee, and telnet has `room/key` and `room/trustee`. Two axes were separated on the way: the ladder is AUTHORITY, `is_primary_home` is RESIDENCE, and stables capacity / the Tenanted Rooms card want the latter. The **keyring** on Estate is the payoff and the reason the issue existed: every active grant a character holds, so a new player of a roster character can learn both that a friend's house is open to them and that their family holds a keep. Remaining: residence has no multi-place fact, so a non-resident trustee still clears the stables proxy |
| Wills & Estates | shipped | #1985: `world/estates` — wills (bequests/executors/testament), player-first timer-backed settlement (funeral / will-reading / sweeper doors, ADR-0133), intestacy cascade + escheat, debts-first execution, stolen-goods consent gate, inherited theft claims, Agreements sheet tab |
| Accusation counter-play | shipped | #1825 (ADR-0135): the full frame-job loop — `gossip smear` (one-move L1), crime evidence (gather/dispose/tamper — physical items), Workshop of Iniquity + FRAME_JOB projects (evidence-grown L3), hub counter-clues → LAB investigation → nullification + author-unmask, consentless refute vs consent-gated denounce (Tom/Bob/Fred rule), case-file produce/examine, Skulduggery rename + criminal specializations. Lethality + enforcement shipped, see Justice row below; achievements → #2377. **#4085 (ADR-0324, ADR-0325):** gossip has no boundary; a rumor's reach is the highest area its heat has climbed to (`climb_gossip`, per-level thresholds, high-water mark) and every hub below hears it; counter-clues, frame trails, spy trails and CG Whispers start at the room's own area; `AreaLevel` lost Region and merged City into Barony at 40, so the ladder is sizes only |
| [Justice](../systems/justice.md) | shipped | Local law + persona pursuit heat (#1765), lifecycle (#1826: lie low/bribe/pardon/wanted boards), pipeline (#2492: guard encounters → captivity → captive-initiated trial), and sentence enforcement (#2378, ADR-0233): daily sweep (`sentence_sweep_tick`) serves brig terms and carries out/voids terminal sentences past their rescue window; EXILE (`ExileDecree` + heat pin riding the existing pursuit ladder) and breach-of-exile re-capture; CONFISCATION into brig-backed custody (`room_features.brig_services`); per-society `SentenceLadderRung` escalation; the terminal fork (EXECUTION behind ADR-0023's unchanged lethal wall, BANISHMENT the new non-lethal terminal); verdict/brig-visitation notifications + a `tidings` VERDICT feed item; wanted-board public marks + my-case sentence fields. **HUMILIATION (#2378 follow-up, ADR-0236, 2026-08-27):** two-layered — a PERMANENT physical brand (`mint_humiliation_brand`, documented no-op seam pending TehomCD's scar substrate) atop a TEMPORARY reputational layer (the mechanics-only prestige hit, persisted + restored exactly at `HUMILIATION_TERM_DAYS` by the sweep's `_sweep_humiliation_restores` leg, plus a persona-scoped examine/profile explanation, `active_humiliation_mark` → `PersonaSerializer.humiliation_mark`). Verdict-notification audience (area-feed only) and public-records permanence ratified as-built, no code change. **Remains:** arena/trial-by-combat mechanics (`ARENA_TRIAL` rungs seeded but inert — TehomCD's combat substrate); magical-detection wiring for the `is_magically_concealed` seam (TehomCD); the humiliation brand's real minting (TehomCD's scar system); realm sentencing-ladder content, execution-method prose, and all other PLACEHOLDER copy in the sentencing paths, plus humiliation prose specifically (lore/Apostate pass) |
| [GM System](gm-system.md) | in-progress | Phases 0-3 complete: identity, tables, roster/invites. Phase 4 dissolved into Stories; Phase 5 UI deferred until after Stories |
| NPC Lifecycle (tier ladder) | shipped | #2827 all 5 phases: sheet-spine identity (ADR-0176), venue auto-staffing on building activation, instantiate-on-engagement with regional name cultures, dual-mode recruitment (in-place default + extraction), personality/aptitude layer, standing promotion/demotion + roster graduation. Content authoring (staffing profiles, name pools, personality vocabulary) pending — same #2692 sequencing. See `docs/systems/npc-lifecycle.md` |
| Mundane stealth (sneak/unsneak) | shipped | #3288 (ADR-0228): hidden identity, disclosed presence — sneak stance over the #1225 `Concealed` seam via the previously-uncalled `resolve_security_check(SNEAK)` oracle (upgraded to modifier-aware); per-room silent rolls with arrival re-rolls; one-way disclosure (anonymous arrival echo + room-derived `has_unseen_presence` on room_state, silent departures); guard contest replaces the per-entry dice tax; identity-free hidden-presence report path (server-side resolution, staff-eyes-only); `search` already pierces per-observer. Completes the burglary loop (locks #2176, theft #1909, guards #2178) |
| Tasking (covert orgs & spy networks) | shipped | #2820 all 5 phases: `world/tasking` dual-fulfillment primitive (NPC double-check offscreen resolution OR PC mission into one outcome table); covert org types with membership Secrets + parent-org spymaster oversight; org-held agents; listener posts (weekly buzz from mechanical residue only, ADR-0175) with in-person harvest collection; spy-vs-spy counterplay (suppress/flip/plant/detect/clear, `espionage` consent category); org board API + OrgPage panels. Content authoring (templates, covert org rows) pending — sequence with Tehom's #2692 pass. See `docs/systems/tasking.md`, ADR-0174/0175 |
| [Staff Inbox & Player Submissions](staff-inbox.md) | in-progress | Staff frontend complete; player-facing submission forms pending (Phase 5b) |

### Cross-cutting initiatives

- [Seed Mechanism + Integration Test Coverage](seed-and-integration-tests.md) — making the project clonable and every L1 user story regression-tested. Three phases: magic completeness → integration test framework expansion → seed for clone use. Audit at `docs/audits/2026-04-26-seed-and-integration-coverage-audit.md`. **Sequenced before broad UI work.** Phase 3's cluster-master relocation (3.2, #1220) is done — masters now live in `src/world/seeds/game_content/`, with a compatibility facade in `integration_tests/game_content/`. The "Phase B #1221 makes them tunable" follow-on also shipped: admin-hosted Game Tuning & Game Ops dashboards (`/admin/_tuning/`, `/admin/_ops/`) plus a superuser content-repo load surface — see [tuning.md](../systems/tuning.md) and ADR-0093.

### Recent Infrastructure Changes

- **Single-app collapse (#2906, complete):** every first-party Django app (66 `world.*`
  apps, plus 27 models folded in from `actions`/`flows`/`behaviors`/`evennia_extensions`/
  `web.admin` via an explicit `Meta.app_label`) collapsed into one: package `world`,
  label `arxii`. `world/` directories did not move - `world.magic`, `world.roster`, etc.
  still work as import paths and `just test-fast world.<app>` targets - but there is now
  one Django app, one `src/world/migrations/` history (102 files: 100 cost-weighted
  chunks carrying the 1,026 `CreateModel` operations, plus 2 tail migrations), and one
  `max_migration.txt` sentinel repo-wide. Measurement after the fact found the collapse
  alone was *not* the speed win the original hypothesis claimed - topologically inlining
  deferred FKs down from Django's 2,321 to the schema's true floor of 49 is what actually
  produced the ~1.3x faster fresh `migrate`, and the collapse's real payoff is that the
  floor without it stays at 1,153 (46 of the 68 pre-collapse apps shared one dependency
  cycle). The single `max_migration.txt` sentinel also raises merge-collision odds rather
  than lowering them, per CLAUDE.md's Git Workflow section; since #4879 CI renumbers a PR
  whose only conflict is that sentinel (ADR-4879). See ADR-0195 for the full
  decision, the rejected alternatives, and the consequences (dev DBs must be rebuilt and
  reseeded; `core.app_domains.domain_of()` now supplies the authoring-domain grouping
  `app_label` used to carry, for the admin index, the lore repo's `fixtures/<domain>/`
  layout, and the admin pin/exclude keys; model names must stay globally unique for
  `resolve_model_by_name`; `tools/build_schema.py` remains the right path for fresh-
  database bootstrap, migration-replay speed only matters for deploys that replay
  history). Also renamed
  `achievements.AchievementRequirement` to `AchievementStatRequirement` (Task 3) to
  disambiguate it from the pre-existing, distinct `progression.AchievementRequirement`.

- **Admin-hosted Game Tuning & Game Ops dashboards + content-repo load (#1220/#1221, complete):**
  - **Game Tuning** (`/admin/_tuning/`, `admin_tuning`) - six HTMX-fragment panels: check-engine
    probability distributions (`web/admin/tuning/checks_analytics.py`), a consequence-pool inspector
    (`consequence_analytics.py`), condition danger ranking (`condition_analytics.py`), a Monte
    Carlo party-vs-boss simulation form backed by `world.combat.simulation.run_party_vs_boss_simulation`
    (drives the real `resolve_round` pipeline inside rolled-back transaction savepoints - nothing
    persists), a technique combat-power league table (#3279,
    `web/admin/tuning/technique_analytics.py`), and a capability DE-per-point league table (#3390,
    `web/admin/tuning/capability_power_analytics.py`).
  - **Game Ops** (`/admin/_ops/`, `admin_ops`) - six panels: progression/economy/story/reports
    analytics (`web/admin/tuning/metrics.py`), a refresh-on-demand Technical Health panel
    (`tech_health.py`: idmapper RAM, process RSS/CPU, open system errors, deploy SHA), and a
    required-content sentinel panel (#3444, `required_content.py`) - one central
    `_declarations()` table of 48 code-level hard dependencies on specific authored database
    rows (44 REQUIRED, 4 TUNING), probed live against the database rather than any repo
    artifact, since seeds are clone-bootstrap/E2E scaffolding only (ADR-0238). See ADR-0251.
  - Superuser-only external content-repo load surface (`web/admin/content_load_views.py`,
    `CONTENT_REPO_PATH` env var) upserting into the DB via `core_management.content_fixtures`;
    linked from the Game Setup hub alongside both new dashboards. Phase 2 (#2266, complete):
    extended past `stats`/`skills` to `npc_roles`, `items`, `building_kinds`,
    `decoration_kinds`; fixed `DecorationKind`/`ArchitecturalStyle` seeder rows that carried
    `PLACEHOLDER` in the *name* (silently orphaning the seeded row instead of being
    superseded by content); rooms/areas remain deferred (no natural key today). Game Setup
    inventory now also tracks `Trait` (the #944 Phase-1 domain had none) and
    `BuildingKind`/`DecorationKind`.
  - Built on the existing `ArxAdminSite` with `django-htmx` + vendored `htmx.min.js`, not
    `django-unfold` (deviation from the original #1221 spec — see ADR-0093, which narrows
    ADR-0022's admin-hosted-not-React decision). Details: [tuning.md](../systems/tuning.md).

- **Scene-adaptive cast + three-mode round framework (#1351, complete):**
  - `SceneRoundMode` TextChoices (`OPEN` / `POSE_ORDER` / `STRICT`) on `SceneRound`. Social rounds
    default to `POSE_ORDER` (immediate, quorum-driven advancement). Danger rounds are `STRICT` (#1466).
    STRICT rounds gather declarations and resolve batch. `SceneRoundDefaultsConfig` (singleton pk=1)
    lets staff tune `default_mode`, `advance_quorum_pct`, `max_actions_per_round`,
    `per_target_repeat_lock`, and `anti_spam_seconds`.
  - `SceneActionDeclaration` is now a multi-action-per-round ledger: `is_immediate` bool, `target_persona`
    FK, no unique-per-round constraint. `actions_this_round` / `distinct_actors_this_round` helpers in
    `round_services.py`. `record_pose_order_action` + `advance_pose_order_round_if_quorum` for action-driven
    quorum. `scene_round_is_complete` / `maybe_resolve_scene_round` for STRICT social rounds.
  - `SceneRoundContext.is_declaration_open` now requires `mode==STRICT`. `is_repeat_blocked` branches
    on mode. `record_immediate_action` writes the POSE_ORDER ledger and advances quorum.
  - `ActionBackend.SCENE_ADAPTIVE` + `_dispatch_scene_adaptive` in `actions/player_interface.py`:
    anti-spam floor → `round_declaration` hook → `is_repeat_blocked` → immediate execution with
    pose-order side-effects.
  - `Action.round_declaration` hook in `actions/base.py` (default None). `CastTechniqueAction` returns
    a combat declaration when inside a `CombatRoundContext`, else None (immediate in social rounds).
  - `CastTechniqueAction` (key `"cast_technique"`, `actions/definitions/cast.py`) + soulfray consent
    gate via `confirm_soulfray_risk` / `SoulfrayPendingHandler` (`world/magic/offer_handlers.py`) +
    in-memory anti-spam + pending-cast store (`commands/pending_actions.py`).
  - Unified `cast` command (`CmdDeclareTechnique`, `commands/combat.py`; key `cast`): parses
    `cast <technique> [at <target>] [effort=<level>]`, emits a SCENE_ADAPTIVE `ActionRef`. The
    prior `CmdAttempt` in `commands/magic.py` was deleted.

- **ModifierTarget rename (Phase 1 complete):** `ModifierType` has been renamed to `ModifierTarget`
  across the entire codebase for clarity. Stat-category targets now have a `target_trait` FK for
  type-safe lookups. Remaining categories (action_points, development, etc.) will get target FKs
  when their respective systems are built. See `src/world/mechanics/TECH_DEBT.md` for the tracking
  table.

- **Durable character-selection foundation (#3412 slice 1, complete, ADR-0241):** the
  four-state model (logged out / logged in-no-selection / selected / puppeting) gets its
  state-2.5 substrate. Backend: `PlayerData.selected_entry` (nullable FK → `RosterEntry`,
  `SET_NULL`), sole mutator `world.roster.services.selection.set_selected_entry`
  (zero lifecycle/session/puppeting side effects by design), `POST
  /api/roster/entries/select/`, `selected_entry`/`selected_entry_id` added to `GET
  /api/user/`. Frontend: `gameSlice` mirrors the server fact (hydrated every account
  fetch, so a hard reload or a second device reproduces the same selection); app-wide
  `SelectedCharacterChip` in `Header` (portrait, reused `PersonaSwitcher`, "Enter the
  world" link, "step away" clear); `GamePage`'s mount-path effect auto-starts the
  session on arrival when a selection exists but nothing is puppeting yet — the one
  deliberate selection→presence crossing. **#3812 (ADR-0294) made login itself the
  presence step:** `Account.at_post_login` puppets the selection (then Evennia's last
  puppet, then a sole character) on every protocol instead of rendering Evennia's OOC
  screen; puppeting records the selection back (ADR-0241 amended); sessions share a
  character (`MULTISESSION_MODE = 3`, unlimited simultaneous puppets); and accounts
  that skipped first-save setup (`createsuperuser`, pre-adapter signup) heal on server
  start, at login, and at creation. **#4321 (ADR-4321) made presence a server
  fact:** `GET /api/roster/entries/mine/` carries `session_count`/`room_name` read
  from the session handler, `POST /api/roster/entries/{id}/disconnect/` closes every
  session with the `quit` reason, and one client rule (`useCharacterPresence`: this
  tab's socket first, the server's count when it has none) feeds the chip, the Hall
  card and the world menu, so a second tab or device never says "Not in the world"
  about a character in a room; "Disconnect Character" offers "This connection" /
  "Every connection" only with a local socket and another session; the words are
  "Log Out Account" and "Disconnect Character" everywhere; the Who tab's Online list
  opens the account menu from your own name; the form switcher hides with no form to
  switch to. Degradation sweep + hygiene fold-ins done in
  the same slice (fold in, don't file): tidings/wardrobe loading states, a mute-settings
  link, three message-tab fixes, notification badge routing, nine feed-kind labels,
  consent-notifier gating, and a second remedy on `RequireCharacter`'s zero-character
  guard. Slice 1 is deliberately chrome + substrate only — **no Hall page, no 2.5 act
  gates, no offscreen acts** (those are slices 2-3). Rulings for slice 2 (Apostate,
  2026-08-27/28): the state's player-facing label is **"Playing: Currently Offscreen"**
  (refined from "Not In World" for consistency with the project's offscreen vocabulary);
  the load-bearing state signal is the selected character's portrait displayed
  prominently (played-by portraits are near-universal) with the text label as the
  accessible equivalent; the Hall's visual direction is **Direction B, the Commonplace
  Book** (folio typography + squared hairline plates + modern scanning affordances —
  see the Three Halls comparison, session 2026-08-27); the character band is titled
  **"Characters"** (not "Your People" — mixed OOC/IC terminology is deliberate,
  playing to player familiarity with MU conventions); the exit triad is Log out (account)
  / quit (telnet, leave world but stay selected) / **Clear Active Character** (drop
  selection, control lives bottom-right of the Characters band — the header chip
  deliberately carries no clear control); characters with multiple personas show
  **persona tiles beneath the portrait** (players correctly assume personas nest under
  characters — match that mental model, don't hide it behind a bare switch button);
  tidings split ratified — state 2 shows the general skim only, the persona-scoped
  digest unlocks at 2.5, and the state-2 screen must still SIGNAL waiting per-character
  tidings (the portrait badge), which needs the per-character unread-count backend
  filter already ledgered as a slice-2 seam. See
  [roster.md](../systems/roster.md) for full model/service/endpoint/frontend detail and
  ADR-0241 for the rejected alternatives.
  - **Known seams for slice 2/3:** per-character narrative unread counts need a new
    backend filter/field — `narrative/views.py`'s unread queryset is account-only today,
    verified absent rather than assumed. `gameSlice`'s name-keyed shape (not
    `RosterEntry` id) is a deliberately deferred wart; the entry-id refactor touches an
    estimated 25 call sites and is out of this slice's scope. Migration-number and
    ADR-number collisions with in-flight PRs are expected and resolve at enqueue time
    per the standard recipe (`arx manage rebase_migration arxii` /
    renumber-at-merge) — not a defect of this slice.

- **Realm pages (#3725, complete, ADR-0285):** each realm's testament (the reviewer's
  pitch prose, authored as `RealmTestamentSection` movements with motto lines through a
  `RealmAdmin` inline) becomes `/realms/<slug>`, the realm's page in its own palette with
  a rail to Societies, Houses and organizations (shop-window fields; covert kinds to
  members only), Names spoken here (two top tens, renown and legend, Active-roster
  characters of the realm, names and band labels only, #676's per-realm addition) and
  Characters (the roster filtered by realm). `/realms` is the hub: six cards, name,
  formal name, first motto, each a link, reached from World › Realms. The front page's
  realm row and the Origin index entry link to the page. `/api/realms/` amends
  ADR-0227. **Remains:** the six testaments are entered by the reviewer (18 rows, three
  per realm). Trust gates on starting areas came out under #3726 (ADR-0292), so Begin
  here now hides only for a staff-only or inactive area — never for a player who has
  not earned something.
- **The Hall — logged-in home surface (#3412 slice 2, complete, ADR-0245):** ships
  the page slice 1 deferred. Backend: `unread_narrative_count` annotated onto
  `RosterEntryViewSet.mine`'s queryset (single aggregated JOIN/GROUP BY, not a
  per-row query — closes the slice-1 seam below) and surfaced on
  `MyRosterEntrySerializer`; `POST /api/societies/offers/{id}/respond/` (accept/decline
  an org membership offer through the existing `membership_services` functions,
  telnet parity — no staff bypass). Frontend: `frontend/src/components/folio/`
  primitives (`Plate`/`PlateHead`/`CountChip`/`PersonaTiles`) establish the
  Commonplace Book idiom (ADR-0245); `SelectedCharacterChip` restyled
  portrait-forward. The Hall mounts at `/` for any authed account (visitors keep the
  Gatefold byte-identical; the zero-character remedy reuses `WelcomePanel` behind an
  `isLoading` gate so it never flashes for a character-having account): **Your
  Characters** (portrait cards, tidings `CountChip`s, `PersonaTiles`, select-on-click,
  "Clear Active Character" disabled when empty), **Needs Attention** (OOC mail group +
  per-character pending groups: tidings, event-invitation respond, org-offer respond —
  **no boards row**, see seams below), **The World** (clock plate rendered plainly,
  upcoming occasions, the Crier as the state-2 tidings skim with no archive
  affordance, persona tidings digest plate docked-only). See
  [roster.md](../systems/roster.md) and ADR-0245.
  - **Seams closed this slice:** per-character narrative unread counts — **DONE**
    (was the top slice-1 seam).
  - **Character slots (#3996, ADR-0317, built):** a new-character tile after the
    cards (`used of total`, browse the roster / create a character, disabled when full
    with the holders and their free-up action listed) and a per-card menu (Freeze /
    Thaw for an original character, Give up for a roster character). One backend
    ledger enforces four slots per account, one of them for a roster character with
    an activity requirement, at draft, application and approval; staff exempt.
  - **Seams still open:** no boards-index surface exists anywhere in the app
    (`src/boards/` only mounts a `BoardPanel` at a room/org) — "Needs Attention" ships
    with **no boards row at all**, deliberately; a `/game` placeholder link was tried
    during review and ruled out as a false affordance, so the seam stays unbuilt
    rather than patched over. A full gemit-archive page is likewise absent, so the
    Crier plate ends at its last gemit with no "full record" link — same ruling.
    `gameSlice`'s name-keyed shape (not `RosterEntry` id) remains deferred, unchanged
    from slice 1 (~25 call sites). The header chip's "Playing: Currently Offscreen"
    sub-line still has no real presence wiring — slice 2 dropped it entirely on
    `/game` (stating an offscreen fact while the character is actually in-world was
    the actual bug) rather than replacing it with a live presence read; presence
    wiring for that label stays open for a future slice.

- **The offscreen-act gate (#3412 slice 3, complete, ADR-0246):** the "2.5 acts" a
  player can still do on a degraded-lifecycle character's behalf without that
  character being onscreen. Backend: `actions.offscreen_gate.offscreen_act_state`
  (`OFFSCREEN_ACT_KEYS`: journal entries, character goals, persona swaps,
  proclamations) runs inside `Action.check_availability()` immediately after the
  existing #2287 dead gate and before `get_prerequisites()` — a pure predicate keyed
  on `CharacterSheet.lifecycle_state` plus one cheap unconscious-overlay query,
  resolving ALLOWED/ROUTED/BLOCKED; a degraded character (CAPTURED, unconscious,
  DEAD, RETIRED, UNKNOWN) gets refused (ROUTED refusals name a rescue channel,
  BLOCKED do not), everything else passes untouched with zero lifecycle read.
  End-to-end web coverage: journals/goals/persona all gate-covered with a
  standardized `{"detail"}` refusal payload (fixed a persona-endpoint bare-list
  coercion bug in the process); proclamations now route through a new
  `issue_proclamation` action (`IssueProclamationAction`,
  `actions/definitions/organizations.py`) instead of calling the `proclamations`
  service functions directly, gate-covered with a byte-identical happy path.
  Frontend: the Hall's `OffscreenActsPlate` (journal/goals link-out for the docked
  character); `MyRosterEntrySerializer` gained `lifecycle_state` (plain read-only
  mirror of the sheet column, no migration) so the plate can render world-voice
  refusal prose (serif body voice, PLACEHOLDER copy) for a
  CAPTURED/DEAD/RETIRED/UNKNOWN docked character instead of the act rows; the
  persona-switcher's `setActivePersona` fetcher now surfaces the response's
  `{"detail"}` (via `readErrorDetail`) so a failed switch's toast carries the real
  gate reason instead of a fixed generic message. See ADR-0246 for the
  extend-the-dead-gate architecture, the rejected `CharacterCapabilities`-facade-now
  and DB-config-table-now alternatives, and the COMA-is-unwritten finding.
- **State-3 mode coherence (#3412 slice 4, complete, ADR-0247):** the final slice —
  closes the loop between "logged in, browsing" (state 2, the Hall) and "live in the
  world" (state 3, `/game`). `GatefoldPage` now redirects an authed account straight
  to `/game` when its active character has a **live connection**
  (`active && sessions[active].isConnected`) — the same selection-is-not-presence
  distinction ADR-0241 drew; **superseded by #5137 (ADR-5137): `/` is the Hall for
  every signed-in account, connected or not, and "ARX II" in the game's top bar
  links there**; a selected-but-unconnected account still gets the Hall,
  since there's nothing live to jump back into. `GameTopBar` gained an own-sheet link
  (new tab, `RosterEntry.id`-keyed, mode-preserving — leaving the live session
  untouched in the background) and a compact IC clock readout reusing the Hall's
  `useClockQuery` directly (no import-boundary rule blocks `game/` importing from
  `home/`). Review fold-in: the new clock readout initially duplicated
  `WeatherWidget`'s existing `hh:mm` (both trace to `game_clock`'s `get_ic_now`) —
  narrowed to show only what weather lacks (season + paused indicator), full
  date and time moved into the tooltip (the phase is `WeatherWidget`'s alone); `WeatherWidget` itself untouched. The
  composer-consolidation item from #3412's original scope was verified rather than
  rebuilt: one shared `CommandInput` has served every composer since #2156/#2166,
  and #2197 already folded the standalone `CombatScenePage` into `SceneDetailPage`
  (carrying `speakingAs` along) — the one real gap (`speakingAs` not threaded
  through `SceneDetailPage`'s composer call site) was fixed in task 1, closing the
  item by verification (Apostate's 2026-08-28 ruling). Zero backend changes this
  slice. See ADR-0247 for the rejected selection-keyed-redirect and
  in-client-sheet-drawer alternatives.
- **Per-tab browsing identity (#3479, complete, ADR-0302):** the account column
  (`PlayerData.selected_entry`) becomes the DEFAULT, not the only identity. Each
  browser tab keeps its own `RosterEntry` id in `sessionStorage`
  (`frontend/src/store/browsingIdentity.ts`; per tab by the browser's contract, in
  try/catch), mirrored as `gameSlice.browsingEntryId` and read by every ambient page
  (Hall, tidings, journal, wardrobe, magic, missions, NPC interactions, weather)
  through `useBrowsingIdentity()`; `useAccountQuery`'s hydration seeds an empty tab
  and never overwrites one, which closes the cross-tab stomp at its source. `active`
  and `sessions` stay the live-session fields (ADR-0247's redirect untouched). The
  Hall picker writes the tab identity and the column; in-game switches write the tab
  identity always and the column only when they open a socket, just before the
  connect (login puppets the column, ADR-0294). Backend, as first built: `missions`,
  `npc_services` and `weather` reads took an explicit `entry_id`. Since #5593
  (ADR-5593) every web view reads `ActingPersonaMixin.acting_persona` instead: the
  frontend's request function sends the tab's character as the `X-Character-ID`
  header on every request, the account must be able to control it now (403
  otherwise), and no header falls back to `selected_character()`. Telnet is untouched and independent by
  design (stated at the top of `selection.py`).
- **Game entry repairs (#3818, 2026-09-13):** three things Apostate hit on the first
  production login after #3813. (1) A character with no location, no
  `prelogout_location` and no `home` was left nowhere by Evennia's `at_pre_puppet`,
  and the fallback room (renamed "City Center" by staff) was looked up by its seeded
  name, so `/game` waited forever for a `room_state`. `Character.at_pre_puppet` now
  sends such a character to the fallback room, which every reader resolves by
  `RoomProfile.fixture_key` through `resolve_fallback_starting_room`. (2) The top-bar
  hamburger was a `<Link to="/">`, and `/` redirects an in-world player straight back
  to `/game`, so it flickered and did nothing. It is now a real menu: Your
  characters (`/hall`, a new always-reachable Hall route; `/` keeps its redirect;
  since #5137 the redirect and `/hall` are both gone and this goes to `/`),
  Roster, Settings, "Leave the world as <name>" (closes that character's socket so
  the server unpuppets them, keeps the account signed in and the selection intact,
  goes to the Hall), Log out. Sessions live in Redux/module scope, so navigating
  away keeps every character tab connected; leaving explicitly is the only way a
  character drops off the grid short of logging out, which already closes every
  socket. (3) The composer now sends on Enter with Shift+Enter for a line break, the
  convention every chat RP client uses; `CommandInput` already did this, and
  `GameWindow` was the one caller overriding it.

**#3412 status: slices 1-4 all complete.** Remaining scope is phased seams only,
carried forward as future work rather than blocking anything in this issue:
  - **No web-native exit from state 3** (slice-4 final review): with the `/`
    redirect live, leaving the world back to the Hall takes logout, telnet
    `quit`, or closing the tab — a deliberate structural gap until a web "quit"
    affordance exists (its label is already ruled: the exit triad's `quit` =
    leave the world, stay selected).
  - **Smuggle channel (CAPTURED)** has zero substrate today — needs real
    check-design (perform_check philosophy: no flat probability) before it can be
    scoped.
  - **Dream channel (unconscious)** needs a one-way variant of whatever
    dream-contact mechanics magic builds — Tehom coordination
    (combat/soulfray/scars/zones/magic is his domain); canonically the unconscious
    character can be reached but should not be able to reach back the same way a
    waking character would.
  - **Messenger gating with #3289's** IC messaging system (built; see
    `docs/systems/missives.md`) — the séance/smuggle/dream channels are conceptually
    adjacent to it but not wired to it. A magical channel would be a
    `TransmissionMethod` with a `required_capability`.
  - **DB authorability** of the `OFFSCREEN_ACT_KEYS`/`OFFSCREEN_LIFECYCLE_DISPOSITIONS`
    tables (currently Python constants — a config-table facade was explicitly
    rejected for slice 3, ADR-0246).
  - **Unconscious display-state overlay** is NOT exposed on `MyRosterEntry` (it's a
    conditions-system read, not a sheet column — recorded as a seam, not built, to
    avoid a new per-row query on a payload every Hall visit fetches).
  - **Proclamation FE compose surface** — no existing surface to route the Hall's
    Offscreen Acts plate through (the boards-row precedent: never ship a link to
    nothing).
  - **Boards surface** — no boards-index page exists anywhere in the app
    (`src/boards/` only mounts a `BoardPanel` at a room/org); the Hall's "Your
    Attention" ships with no boards row at all, deliberately (a `/game` placeholder
    link was tried during slice-2 review and ruled out as a false affordance).
  - **Gemit archive** — the Hall's Crier plate ends at its last gemit with no "full
    record" link; same ruling as boards.
  - **Name-keyed `gameSlice` refactor** — `gameSlice` mirrors sessions by character
    name rather than `RosterEntry` id, a deliberately deferred wart from slice 1
    (ADR-0241); an entry-id refactor touches an estimated 25 call sites and stays
    out of scope for every slice of this issue.

### Critical Infrastructure Gap: Reactive Layer Activation

The flows/triggers system in `src/flows/` is a fully-implemented reactive engine —
`Event`, `TriggerDefinition`, `Trigger`, `TriggerRegistry`, `FlowDefinition`,
`FlowExecution` all exist with passing tests. But it has **no content**: no events
are emitted at most reactive moments, no FlowDefinitions or TriggerDefinitions live
in the database, and no system declares triggers to attach. This means the entire
architectural answer to "something happens when X" — curses, environmental hazards,
item reactions, divine wrath, allergies, contact effects, observer reactions —
**currently cannot be authored at all**, despite the machinery existing.

This gap was not previously called out in any roadmap doc and blocks reactive
features across every gameplay domain. It is scheduled to be addressed as
[Magic Scope #5.5 (Reactive Foundations)](magic-build-history.md), sequenced immediately after
Magic Scope #5. Mage scars are the wedge consumer; the resulting plumbing is
cross-cutting infrastructure that combat, items, environments, and missions all
inherit. **This work needs to follow Scope 5 sooner rather than later.**

**Update (#3416/#3417):** Scope 5.5 shipped the reactive engine itself (events
emitted, triggers dispatched, `FlowExecution` runs steps). #3416 (ADR-0242)
then established that new mechanics should be authored as
Flow/Trigger/Condition rows rather than modeled as bespoke classes, and found
that the only authoring surface was raw Django admin with no step inlines.
#3417 closed that authoring gap: a staff-only DRF API
(`docs/systems/flows.md#authoring-api-3417`, ADR-0244) plus a visual tree
editor at `/staff/flows-builder`. What remains open is the original claim
above, unchanged by #3417: still no `FlowDefinition`/`TriggerDefinition`
content actually lives in the database. The authoring tool exists; the
content does not yet.

### Status Key

- **skeleton** — Core structure and models exist, but major features are still missing
- **in-progress** — Some pieces are built, significant work ahead
- **not-started** — Nothing meaningful built yet
