

<<<ISSUE #2377>>> Achievements backlog — ongoing tracking (conditions + authored flavor + real rewards per entry)
labels: priority:later, needs-design | assigned:  | opened 2026-07-14 | updated 2026-09-05

Ongoing tracking issue for achievements we want to ship. Achievements are **never bundled into feature branches** — each one needs three parts, and each part needs real care:

1. **Firing conditions** — wired and tested (the feature work that makes the condition observable may land separately; the achievement waits for it).
2. **Name + flavor text** — authored by Apostate (never agent-placeholder prose).
3. **Rewards** — real, designed bonuses (`RewardDefinition` rows), not stubs.

An entry here is done only when all three are checked. Substrate: `world/achievements/` (`Achievement`, `AchievementRequirement`, `AchievementReward`/`RewardDefinition`, `grant_achievement`, `StatTracker` auto-grant — see `docs/systems/INDEX.md`).

## Candidates

- [ ] **Frame an NPC for your own crime** (from #1825): the framed NPC suffers the ultimate penalty of the automated justice pipeline for a deed the framer actually committed. Blocked on the justice-pipeline design (#2378: arrest → NPC judge → sentencing) — no execution machinery exists today, so the firing condition is not yet observable. Conditions/flavor/rewards: none yet.

(Add new candidates as they surface in feature work; update entries as parts land.)

--- comment 2026-07-29 by ApostateCD
Candidate entry from the sunlight bane/allergy arc (#2846), per Dan's direction (2026-07-29):

**Sun-flex sibling of "Hot Flex But Okay"** — a sunlight-vulnerable character (Bane: Sunlight, i.e. typically a vampire) stands in direct sun in *revealing* clothing and shrugs it off purely through high-resonance imbued garments / wards (felt sun exposure residual = 0 with near-zero mundane coverage). Same show-off pattern as the comfort flex: inappropriate outfit, magic does the work, everyone can tell.

Firing condition is deliberately made detectable by #2846's implementation: `world.species.sun_exposure.felt_sun_exposure()` returns a breakdown separating mundane coverage, authored garment sun values, resonance-imbued garment values, and magic modifiers — so the condition is `residual == 0 AND coverage ≈ 0 AND resonance-imbued share dominant` with no new plumbing. ("Hot Flex But Okay" itself currently exists only as a test-fixture name in `test_title_views.py` — not wired.)

Name + flavor + rewards reserved for Dan per the three-parts rule.


--- comment 2026-09-05 by ApostateCD
Apostate, 2026-09-04: the sun-flex achievement stays queued (no authoring yet); the framing-an-NPC achievement stays on the board until the justice pipeline (#2378) lands. No action; this remains a living backlog.


<<<ISSUE #2829>>> Path stages: only stage-1 (Prospect) paths authored — no advancement tree past level 1
labels: epic:magic, priority:later, level:3, authoring | assigned:  | opened 2026-07-28 | updated 2026-10-21

## Where to author

Mostly an authoring task, with one small code fix first: the Path form leaves out `style`, `action_category` and `icon_name`, so a new path cannot set them in admin.

- Paths for stages 2 to 6, with their parent paths: https://play.arx2.com/admin/arxii/path/
- Their techniques: https://play.arx2.com/admin/arxii/technique/ (the "No cast template" filter and the "Wire to shared Technique Cast" action find and fix unwired ones)
- Gift pools per path: https://play.arx2.com/admin/arxii/pathgiftgrant/

---

## The gap

All 278 `Technique` rows are `level=1`. That is a symptom: `PathStage` defines six stages and only the first is authored.

```
PROSPECT     = 1  Level 1-2   ← 5 live paths authored
POTENTIAL    = 2  Level 3     ← 0 paths
PUISSANT     = 3  Level 6     ← 0 paths
TRUE         = 4  Level 11    ← 0 paths
GRAND        = 5  Level 16    ← 0 paths
TRANSCENDENT = 6  Level 21+   ← 0 paths
```

All 8 `Path` rows are `stage=1, minimum_level=1`, and `parent_paths` is empty on every one — so the path-evolution tree that `Path.parent_paths` models does not exist yet. `arx2/paths/path-stages.md` documents the intended arc (Prospect → Potential → Puissant → True → Grand → Transcendent, tied to Audere Majora at the Threshold); no data was authored past Prospect.

Until stage-2 (Potential) paths are authored with their own techniques, a character has nothing to advance into — the level-1 technique set is the whole game.

## Why this is level 3

Stage-2 (Potential) paths unlock at level 3. A new player at level 1 never touches this — it's about what they advance into after their first few sessions.

## Scope

Content authoring in the lore repo (`fixtures/classes/path.json` + new technique rows). Each stage-2 path needs its own technique set and `parent_paths` wiring back to the stage-1 paths it evolves from.

Split from #2693 (tradition special_techniques are level 1 and tracked in #2828).




<<<ISSUE #2831>>> Author achievement definitions in the production admin (Achievement, stat requirements, rewards)
labels: priority:next, authoring | assigned:  | opened 2026-07-28 | updated 2026-10-21

## Where to author

This is an authoring task with no code. Rows go in the production admin, not as lore-repo fixtures (ADR-0238).

1. Reward definitions first: https://play.arx2.com/admin/arxii/rewarddefinition/add/
2. Then each achievement, with its stat requirements and rewards inline on the same page: https://play.arx2.com/admin/arxii/achievement/add/

State on the production copy of 2026-10-21: 3 achievements, each with a stat requirement (https://play.arx2.com/admin/arxii/achievement/). There are no reward definitions and no rewards.

---

Pure-content authoring of achievement definitions as arx2-lore fixtures. **Zero code changes** — the import/export plumbing (natural keys, `CONTENT_MODELS` registration, seeder refactor) lands in #2832 first.

## Blocked on

- **#2832** — once that merges, `Achievement`, `AchievementRequirement`, `AchievementReward`, and `RewardDefinition` are registered in `CONTENT_MODELS` and can be authored/exported as arx2-lore fixture JSON, the same way `StatDefinition` already is (#2698).

## What to author

The four achievement models, as fixture JSON under the arx2-lore content repo, consistent with `StatDefinition` and the rest of `CONTENT_MODELS`:

- **`Achievement`** — name, flavor/description, `hidden` (default True), `notification_level` (Personal/Room/Gamewide), `is_active`. Per AGENTS.md: "All achievements are hand-crafted by staff (no auto-generation)."
- **`AchievementRequirement`** — stat (FK to `StatDefinition`), threshold, comparison (gte/eq/lte).
- **`RewardDefinition`** — key, name, `reward_type` (title/bonus/cosmetic/prestige/distinction), `modifier_target`, `distinction`.
- **`AchievementReward`** — links an achievement to a `RewardDefinition` with optional `reward_value` (amount for bonus/prestige; explicit rank for distinction).

Authored prose (names + flavor text) is by Apostate, never agent-placeholder prose (per #2377's three-part definition).

## Related

- #2832 — code prerequisite (import/export plumbing)
- #2698 — moved `StatDefinition` into the content repo (precedent)
- #2377 — achievements backlog tracking (firing-conditions + authored flavor + real rewards per entry)




<<<ISSUE #2844>>> Content pass: PLACEHOLDER pots from the spy/crisis/proclamation run (#2833, #2837, #2842)
labels: priority:now, authoring | assigned:  | opened 2026-07-29 | updated 2026-12-05

## Status on main, 2026-12-05

- Previously this issue held both the admin rows and the Python constants. Now the admin rows (spy task templates, crisis types and their options, stances, edicts and the Spywork Exposure pool) are on the running list #5341, and this issue keeps the Python constants, which need a code change before staff can edit them.
- Previously staff typed ids or scrolled whole-table dropdowns to link a task template, crisis option or consequence pool. Now PR #4559 (#4556) added type-to-search pickers on those forms: `src/world/tasking/admin.py:28` for the task template, `src/world/societies/admin.py:1421` for a crisis type's mission option, and `src/actions/admin.py:23` for the entries of a consequence pool.
- The tuning constants are still Python constants, not rows, so they still need a code change before staff can edit them: `src/world/tasking/spy_payouts.py:26`, `src/world/societies/houses/constants.py:43` and `src/world/societies/proclamations.py:31`.
- The seed rows still carry PLACEHOLDER text, for example `src/world/seeds/spy_tasks.py:26`, and the crisis seed still binds MISSION options to an existing mission as a placeholder (`src/world/seeds/crisis_types.py:9`).

## Where to author

Most of this is an authoring task. ~~Production still holds the seed placeholder text for every row listed below (checked on the production copy of 2026-10-21: 14 of 14 spy task templates, 14 of 17 crisis types, 9 of 9 stances, 6 of 6 edicts).~~ [The admin rows moved to #5341, with the placeholder-row counts.]

- ~~Spy task templates: https://play.arx2.com/admin/arxii/tasktemplate/~~ [Moved to #5341.]
- ~~Crisis types, with their options inline: https://play.arx2.com/admin/arxii/domaincrisistype/~~ [Moved to #5341.]
- ~~Proclamation stances: https://play.arx2.com/admin/arxii/stancearchetype/~~ [Moved to #5341.]
- ~~Edicts: https://play.arx2.com/admin/arxii/edictkind/~~ [Moved to #5341.]
- ~~"Spywork Exposure" pool: https://play.arx2.com/admin/arxii/consequencepool/?q=Spywork~~ [Moved to #5341.]

The tuning constants listed below (`spy_payouts.py`, `houses` constants, `societies/proclamations.py`) are still Python constants, not rows, so they need a code change before staff can edit them.

---

Tracking issue so the placeholder content from the July spy-network arc is never lost. All mechanics are shipped and tested; every row below is admin-editable data or a named constant tagged PLACEHOLDER, awaiting Apostate's rewrite (sequence with Tehom's #2692 content pass where they overlap).

## Spy Job Kit (#2833, merged as #2834)
- [ ] ~~14 spy `TaskTemplate` rows in `world/seeds/spy_tasks.py` — names/descriptions/difficulties (all 10)/durations (all 3d)~~ [Moved to #5341.]
- [ ] ~~"Spywork Exposure" consequence-pool prose ("Agent Compromised")~~ [Moved to #5341.]
- [ ] Constants in `tasking/spy_payouts.py`: `MOVEMENTS_REPORT_DAYS=14`, `RESIDUE_TRAIL_DIFFICULTY=25`, coin bands (empty/thin<10k/comfortable<100k/deep)

## Threat & opportunity loop (#2837, merged as #2839)
- [ ] ~~14 `DomainCrisisType` rows in `world/seeds/crisis_types.py` — prose + severities + spawn weights; option menus (PAY base 2 000c, WAIT 20% blow-over / 15% worsen)~~ [Moved to #5341.]
- [ ] ~~**MISSION options bind to ANY active MissionTemplate as a stopgap** — real per-type crisis missions need authoring~~ [Moved to #5341.]
- [ ] Constants in `world/societies/houses/constants.py` [was `houses/constants.py`]: `COVERT_WINDOW_DAYS=7`, `OPPORTUNITY_LIFETIME_DAYS=21`, ambient spawn pcts (10/8 domain, 8/6 org), `OPPORTUNITY_BOON_COPPERS` (5k/15k/40k), `OPPORTUNITY_PROSPERITY_BOON` (2/4/8)

## Proclamations & edicts (#2842, PR #2843)
- [ ] ~~9 `StanceArchetype` rows in `world/seeds/proclamations.py` — wordings + axis magnitudes~~ [Moved to #5341.]
- [ ] ~~6 `EdictKind` rows — prose + payload magnitudes (income %, weekly unrest, upkeep)~~ [Moved to #5341.]
- [ ] Reception scaling in `societies/proclamations.py`: `_SUPPORT_PCT` / `_PROVOKE_PCT` per success level

## Related (already tracked elsewhere, listed for one-stop visibility)
- Covert org rows, listener tuning, staffing profiles, personality vocabulary, name cultures (#2820/#2827 memory notes; #2692)
- Tasking/operations UI affordance polish (issue/post/counterplay buttons — APIs exist, panels read-only)




<<<ISSUE #2986>>> needs-design: gossip & rumor authoring — players plant and spread rumors (tidings authoring, RUMOR reward sink, relationship gossip)
labels: status:spec-review, priority:later | assigned: ApostateCD | opened 2026-08-05 | updated 2026-12-05

## Status on main, 2026-12-05

- Previously the spec routed relationship gossip visibility through real discovery (the third gap, Decision 4, Decision 5, design item 5 and the relationship test seams). Now #3957 redrew ties as labels and removed `UpdateVisibility` from the code, so no update carries a GOSSIP visibility any more (`src/world/relationships/AGENT_GLOSSARY.md:197` lists it as retired vocabulary); those parts are struck or folded into `<details>` blocks below.
- Previously the spec proposed a `Rumor.region` foreign key to a REGION-level Area. Now #4085 deleted `AreaLevel.REGION` (`src/world/areas/constants.py:43`), and gossip rows carry an `area` that climbs the area tree as heat rises (`SecretGossip.area`, `src/world/secrets/models.py:452`; `climb_gossip`, `src/world/secrets/gossip.py:129`). A `Rumor` would carry an area in the same way; the design itself is not redone here.
- Still not built: there is no `Rumor` model, `src/world/tidings/` has no `models.py`, and the missions RUMOR reward is still a stub that raises `NotImplementedError` (`src/world/missions/integrations/rumor_stub.py:31`).
- Person-anchored gossip works as the spec describes (`plant_gossip`, `seek_gossip`, `suppress_gossip` and `gossip_decay_tick` in `src/world/secrets/gossip.py:216,353,388,407`). Character creation also turns each "Whispers" line into a Level-1 Secret with starting heat at the start room's area (`_seed_whispers`, `src/world/character_creation/services.py:1048`). The spec does not mention this.
- Issue #3903 ("What a stranger hears: the rumor system reaching the character sheet") needs the rumor machinery this issue proposes, so what a rumor may say should be settled once for both issues.

## Gap

Three shipped systems point at a rumor/gossip mechanism and get nothing back:

- **Tidings is read-only and entirely derived** — `src/world/tidings/` has no `models.py`; the feed is computed from LegendEntry/Secret/Proclamation/pardons. No authoring model, no posting/reacting/commenting (`src/commands/social/tidings.py` is browse-only).
- **Missions' `RUMOR` reward sink is a stub** pending exactly this (docs/systems/stakes.md names it unbuilt, loss-flavored).
- ~~**Relationships' gossip-visible updates** (updates discoverable by third parties) were designed in docs/roadmap/relationships.md and never started.~~ [Gone with #3957: ties became labels and `UpdateVisibility` no longer exists, `src/world/relationships/AGENT_GLOSSARY.md:197`.]

The spread substrate already exists (`spread_services.py`, scandal reach/containment #1464, listener-post buzz ADR-0175) — what's missing is the player-authored artifact: planting a rumor, it spreading with distortion, others hearing and reacting to it.

## Why

The classic "city feels alive" loop. Currently information moves only through mechanical residue (deeds, secrets, proclamations); players can't lie, embellish, or seed narratives — which is half of what a social RP game's information economy is for.

Related shipped: #1450 (civic-hub reader, closed), #1464 (scandal reach), ADR-0175 (listener posts).

<!-- spec:start -->

<!-- spec:start -->

## Gossip & rumor authoring: generalize the Gossip substrate to un-anchored Rumor content, wire the RUMOR mission sink, and route relationship GOSSIP-visibility through real discovery (#2986)

**Status:** spec-draft · **Date:** 2026-08-15

### Goal

Players can plant a rumor — about a place, an event, a portent, a price, a rival house's doings,
not just about a specific character — have it spread through a region with decaying "heat," and
have others overhear it ambiently or actively seek it out. The three named gaps close as three
thin adapters onto one substrate: Tidings gets a real authored/reactable feed item, the missions
`RUMOR` reward sink mints one, and ~~`RelationshipUpdate.visibility=GOSSIP` actually requires
discovery instead of being flatly readable~~ [the relationship gap is gone, #3957: `UpdateVisibility` was removed, `src/world/relationships/AGENT_GLOSSARY.md:197`].

### The load-bearing finding

**This is much smaller than the issue's "Gap" section suggests, because person-anchored gossip is
already fully built.** `world/secrets/gossip.py` (#1572, shipped) is a complete plant/seek/suppress
rumor-spreading mechanic: a Gossip check (charm + Persuasion + Gossip specialization) gates three
verbs at a `RoomProfile.is_social_hub` room, driving a decaying **regional heat** row
(`SecretGossip`, keyed `(secret, region)`) that crosses a public threshold into an ambient hub echo
+ formal `expose_secret` exposure. `plant_smear` even covers the adversarial case (mint a
consent-gated false accusation and seed its heat in one move). **What Gossip cannot do is originate
content that isn't a `Secret` about one `CharacterSheet`** — because `Secret.subject_sheet` is
mandatory and the model's entire contract (`docs/systems/secrets.md`) is "a hidden fact about one
subject, and its sole owner." A rumor that a smuggler's cove was raided, that grain prices are
about to spike in Umbros, or that a Menace band is closer than the crier admits has no subject
to hang a `Secret` off of. That gap — **un-anchored, place/event/faction rumor content** — plus the
~~two adjacent wiring gaps (RUMOR sink, relationship GOSSIP visibility)~~ [one adjacent wiring gap now, the RUMOR sink; the relationship gap is gone, #3957] is the actual scope of #2986.

### Decisions to propose (Apostate — none resolved yet, this is spec-draft)

1. **Person-targeting stays on the existing Secret/Gossip/accusation rails — confirm, don't
   rebuild.** A rumor *about a specific character* (true gossip, a smear, an affair) should keep
   going through `author_player_flavor_secret` + `plant_gossip`, or `plant_smear` for the
   adversarial case — both already consent-gated (`hostile` antagonism-consent category, #2170)
   and already capped at Level-1/unverified content (`SecretProvenance.PLAYER_FLAVOR`, `clean()`).
   **Open question:** does Apostate want a single unified `rumor` verb that dispatches internally
   (person-subject → secrets path, no-subject → new Rumor path), or two visibly distinct verbs
   (`gossip` stays person-only, a new verb for place/event rumors)? The unified-verb UX is
   friendlier; the split is more honest about the mechanical difference. Recommend unified, since
   the whole point is "the rumor mill," not "which system rumor lives in."
2. **New model shape for un-anchored content.** Proposed: `world.tidings.models.Rumor` — the
   `tidings` app currently has **no `models.py` at all** (confirmed: `find src/world/tidings -name
   models.py` → nothing), so adding one is the literal fix for "tidings is read-only and entirely
   derived." Fields (draft, PLACEHOLDER magnitudes throughout — mechanism now, tuning later, per
   the placeholders-now convention): ~~`region` (FK `areas.Area`, required — same `AreaLevel.REGION`
   tier `SecretGossip` uses)~~ [`AreaLevel.REGION` was deleted by #4085, `src/world/areas/constants.py:43`; `SecretGossip` now keys on an `area` that climbs the tree, `src/world/secrets/models.py:452`, so the field would be an `area` FK and every later `region` in this spec reads as that area], `subject_sheet` (FK `character_sheets.CharacterSheet`, **nullable** —
   set only when a rumor happens to reference a known person incidentally, e.g. "House X's envoy
   was seen at the smugglers' cove," without that reference alone gating it through the consent
   system; the *primary* person-targeting path stays decision 1's Secret rails), `content` (text,
   player-authored), `author_persona` (FK `scenes.Persona`, nullable for mission/system-minted
   rows), `heat` (int, mirrors `SecretGossip.heat`), `went_public` (bool), `provenance`
   (reuse-or-mirror `SecretProvenance`'s shape: PLAYER_FLAVOR / MISSION_DEED / RELATIONSHIP_GOSSIP
   — **no JSON field**, an actual `TextChoices`). **Open question:** does this live in `tidings`
   (closes the "no models.py" gap directly, keeps the feed's own app owning feed-authorable
   content) or in a new small app? Recommend `tidings` — no new first-party subsystem needed
   (CLAUDE.md: sub-package of `world`, and `tidings` already exists for exactly this purpose).
3. **Heat/decay/hub mechanics: extend `gossip.py`'s functions to be generic over
   `Secret | Rumor`, or duplicate a parallel `rumor.py` module?** The five behavioral pieces
   (hub-gate, Gossip check, plant/seek/suppress deltas, decay tick, public-threshold echo) are
   identical in shape between `SecretGossip` and the proposed `Rumor.heat`. Duplicating is simpler
   and avoids a risky generic/polymorphic refactor of shipped code; sharing risks destabilizing
   #1572/#1825 for a marginal DRY win. **Recommend duplicate**, but factor the truly-shared bits
   (hub/region resolution, the Gossip check invocation, the decay-tick shape) into small private
   helpers `gossip.py` and the new module both call, rather than copy-pasting the whole file.

<details>
<summary>Decision 4 no longer applies: #3957 removed relationship GOSSIP visibility from the code.</summary>

4. **Relationship GOSSIP visibility — this is close to a bug, not just a gap.** Right now
   `UpdateVisibility.GOSSIP` is stored but `_can_view_writeup` / `_timeline_visibility_q` treat it
   identically to `SHARED`/`PUBLIC` (`services.py:517`, `views.py:329`: "Non-PRIVATE rows
   (SHARED/GOSSIP/PUBLIC) are visible to anyone") — so a GOSSIP-flagged update is **already**
   fully readable by anyone who queries `?about_character=`, with no spreading, no heat, no need to
   have "heard" anything. `docs/roadmap/relationships.md:167` calls this out explicitly: "Gossip-
   visible updates should be discoverable by other players. No gossip system exists yet." **Open
   question needing Apostate's call:** tightening this (excluding GOSSIP from the direct
   `about_character` read, same as the commend-list mixin already does at `views.py:314`, and
   requiring a `Rumor` row minted from it + discovered through `seek_rumor`) is a **visibility
   narrowing** for any GOSSIP-flagged rows already in play. Given no active players yet
   (project memory: no legacy/compat concerns), this is safe to just do — but flag it since it's a
   behavior change to a shipped, tested surface (#2159), not a pure addition.

</details>

<details>
<summary>Decision 5 no longer applies: with no GOSSIP-visibility update there is nothing to mint a headline from, so its open question about a headline field is moot.</summary>

5. **What exactly gets minted from a GOSSIP-visibility update.** Per the `seek_gossip` precedent
   (grants **fact only**, never category/consequences) and ADR-0033 (privacy is MVP-gating, ships
   same-increment), a minted `Rumor` from a `RelationshipUpdate` must **never** carry the full
   `writeup` prose — only a short, distilled, third-person-safe headline. **Open question:**
   author-supplied headline field on the writeup dialog (extra authoring burden, precise) vs.
   auto-generated from track+title (zero burden, blander, risks leaking more than intended if the
   title itself is spicy). Recommend an explicit, separate "what the rumor mill would say" field,
   required only when `visibility=GOSSIP` is chosen — keeps the privacy boundary an author decision,
   not an inference.

</details>

### Anti-reinvention ledger (verify-against-code, 2026-08-15)

| Proposed surface | Verdict | Evidence |
|---|---|---|
| Person-anchored rumor spread (plant/seek/suppress, heat, hub-gate, decay, public threshold) | **BUILT & WIRED** | `world/secrets/gossip.py` (#1572): `plant_gossip`/`seek_gossip`/`suppress_gossip`/`gossip_decay_tick`; model `SecretGossip` (`world/secrets/models.py`); telnet `gossip` (`commands/social/gossip.py`); daily `game_clock` decay task; docs `docs/systems/secrets.md` "Gossip — the casual, regional tier" |
| Consent-gated false-accusation mint ("smear") | **BUILT & WIRED** | `gossip.plant_smear` / `SmearAction` (`smear_accusation`) / telnet `gossip smear`; consent via `accusation_permitted` → antagonism-consent `hostile` category (#2170); counter-clue via `clues.create_accusation_counter_clue` |
| Regional public-reaction feed (deeds, scandals, pardons, crises, proclamations, stature, menace, birthdays) | **BUILT & WIRED** | `world/tidings/services.py` — `public_feed_for` / `hub_feed_for_room` / `house_feed_for`, merge-on-read over each domain's own awareness M2M/queryset, no feed model; `FeedItemKind` enum (`world/tidings/constants.py`) |
| Tidings authoring / posting / reacting / commenting | **ABSENT** | `find src/world/tidings -name models.py` → no file exists; `commands/social/tidings.py` and `world/tidings/views.py` are both pure reads over the derived-feed services; no `Rumor`/`TidingPost`/reaction/comment model anywhere in the app |
| Missions `RUMOR` reward sink | **ABSENT (stub, deliberately loud)** | `world/missions/constants.py:273` (`DeedRewardSink.RUMOR`); `world/missions/services/rewards.py:263,310-323` routes PROPAGATION/RUMOR to `rumor_stub.propagate_rumor`, which unconditionally raises `NotImplementedError` (`world/missions/integrations/rumor_stub.py`) unless the caller opts into `skip_unbuilt`; `docs/systems/stakes.md:477` names it unbuilt |
| ~~Relationship `UpdateVisibility.GOSSIP` value~~ | ~~**BUILT, NOT WIRED (misleadingly permissive today)**~~ | ~~`world/relationships/constants.py:36-42` defines PRIVATE/SHARED/GOSSIP/PUBLIC; stored on `RelationshipUpdate`/`Development`/`Capstone`/`Change` (`models.py:635,743,803,1002`); but `services._can_view_writeup` (`:517-524`) and `views._timeline_visibility_q` (`:326-345`) both treat GOSSIP identically to SHARED — fully open-read, no spread/discovery mechanic exists. `docs/roadmap/relationships.md:130-133,167` confirms: "partially DONE... a standalone appropriate filtering browse UI... is not built" / "No gossip system exists yet"~~ [Gone: #3957 removed `UpdateVisibility`; `src/world/relationships/AGENT_GLOSSARY.md:197` lists it as retired.] |
| Antagonism-consent register (the abuse guard a person-targeting rumor must ride) | **BUILT & WIRED** | `world/consent/services.py`: `consent_blocks_targeting`, `effective_consent_mode`, category tree (#2170, ADR-0113); already the gate under `accusation_permitted` |
| `SecretProvenance` / free-authoring caps (the pattern un-anchored Rumor content should mirror) | **BUILT & WIRED** | `world/secrets/constants.py` `SecretProvenance`; `Secret.clean()` enforces Level-1-only for `PLAYER_FLAVOR`, `ACCUSATION` explicitly exempted (ADR-0114) |
| Generic polymorphic content-anchor pattern (GenericForeignKey or similar) for Rumor's subject | **Rejected by design convention, not absent-but-missing** | `docs/systems/secrets.md` "Originating systems — the back-reference pattern": deliberately no `kind`/polymorphic-content discriminator on `Secret`; ADR-0007 (no JSON fields) and the codebase's avoid-polymorphism convention (`relationships/CLAUDE.md` writeup-feedback note, "ADR-0015 no polymorphism") both argue against a generic anchor — confirms decision 2/3's plain-FK, duplicate-module approach over a shared generic model |
| `RoomProfile.is_social_hub` hub gate | **BUILT & WIRED** | consumed by `gossip._require_hub_region`; reused as-is by the new Rumor verbs |
| `DeedRewardLine`/`MissionDeedRewardLine` typed payload (what the RUMOR sink would consume) | **BUILT & WIRED** | `world/missions/types.py:31-45` — `payload: tuple[tuple[str, str], ...]`, never free-form JSON; `MissionDeedRewardLine` has `recipient`/`ref`/`amount` fields already used by other sinks (`rewards.py:305-307`) |

### Design

**1. `world/tidings/models.py` (new file) — `Rumor`.**
```python
class RumorProvenance(models.TextChoices):
    PLAYER_FLAVOR = "flavor", "Player flavor (unverified)"
    MISSION_DEED = "mission", "Mission deed propagation"
    RELATIONSHIP_GOSSIP = "relationship", "Relationship gossip visibility"

class Rumor(SharedMemoryModel):
    region = models.ForeignKey("arxii.Area", on_delete=models.CASCADE)
    subject_sheet = models.ForeignKey("arxii.CharacterSheet", null=True, blank=True,
        on_delete=models.SET_NULL)  # incidental mention only — see Decision 1
    author_persona = models.ForeignKey("arxii.Persona", null=True, blank=True,
        on_delete=models.SET_NULL)
    content = models.TextField()
    provenance = models.CharField(max_length=20, choices=RumorProvenance.choices)
    heat = models.PositiveIntegerField(default=0)
    went_public = models.BooleanField(default=False)
    source_relationship_update = models.ForeignKey(
        "arxii.RelationshipUpdate", null=True, blank=True, on_delete=models.SET_NULL)
    source_deed = models.ForeignKey(
        "arxii.MissionDeedRecord", null=True, blank=True, on_delete=models.SET_NULL)
```
[Stale in this sketch: ~~`region`~~ becomes an `area` FK because `AreaLevel.REGION` is gone (#4085, `src/world/areas/constants.py:43`); ~~`RELATIONSHIP_GOSSIP`~~ and ~~`source_relationship_update`~~ have nothing to serve because relationship GOSSIP visibility was removed (#3957).]
`source_relationship_update`/`source_deed` are the back-reference pattern from `docs/systems/secrets.md`
applied here too: `tidings` is the more-specific consumer, so it points at the general act records —
not the reverse. FK-direction review needed at implementation time for which app is "more general";
tentative call: relationships and missions are both older/more foundational than tidings' new
authoring layer, so `tidings` pointing in is correct (mirrors `Secret.legend_deed`/`mission_deed`).

**2. `world/tidings/rumor.py` (new, mirrors `secrets/gossip.py`'s shape, not its code) —**
`plant_rumor(character, content, *, region_room) -> RumorResult`, `seek_rumor(character, *,
room) -> RumorResult`, `suppress_rumor`, `rumor_decay_tick` (new daily `game_clock` task
registration, same pattern as `gossip_decay_tick`). Same Gossip `CheckType`/specialization reused
(no new check type). Guard: `plant_rumor` requires `subject_sheet is None` OR (if set)
`accusation_permitted`-style consent when the mention reads negatively — **needs a design call
during implementation**, not resolved here; simplest safe default is "no `subject_sheet` allowed
from the free-author verb at all, full stop" and defer incidental-mention support to a later slice
if wanted. Public threshold → `Rumor.went_public=True` + a room-arrival ambient echo, following
`Room._echo_public_gossip`'s existing pattern (`public_gossip_lines` equivalent for Rumor).

**3. Tidings feed integration.** `FeedItemKind.RUMOR` added to the enum (`world/tidings/constants.py`).
`public_feed_for_societies`/`hub_feed_for_room` gain a `_rumor_items` source following the exact
shape of `_menace_items`/`_pardon_items` (query `Rumor.objects.filter(went_public=True,
region__in=...)`, no new merge-model needed — matches the app's "no feed model, each source owns
its data" invariant). "Reacting/commenting" from the issue title: scope to a **reaction only** for
this slice (reuse `scenes.ReactionEmoji`'s pattern if it fits a Rumor row cheaply) — full threaded
commenting on tidings items is a materially bigger UI/data surface across *every* feed kind (deeds,
scandals, pardons...) and isn't needed to close the stated gap; flag as deferred (Scope section).

**4. Missions `RUMOR` sink.** Replace `rumor_stub.propagate_rumor`'s unconditional raise with a
real implementation: read `line.payload` for `content`/region context (needs a payload-shape
convention added to the mission-authoring docs — `docs/systems/stakes.md` and
`docs/plans/2026-05-18-missions-design.md` DESIGN §13.3), resolve the deed's room/region, call
`plant_rumor`-equivalent minting (system-authored, `provenance=MISSION_DEED`, no Gossip check
needed since it's a guaranteed propagation, not a player action) at a starting heat scaled to the
deed's severity (PLACEHOLDER constant, mirrors `DEFAULT_VICTIM_SEVERITY_BY_LEVEL`'s pattern).
Remove `RUMOR` from `_UNBUILT_PROPAGATION_SINKS`. Existing tests in
`test_services_apply_deed_rewards.py`/`test_integrations_stubs.py` that assert the raise must be
updated to assert the mint instead — expected, not a regression, since #1765 already did the same
migration for `CRIME_WATCH`.

<details>
<summary>Design item 5 no longer applies: #3957 removed relationship GOSSIP visibility, so there is nothing to wire.</summary>

**5. Relationship GOSSIP wiring.** `create_first_impression`/`create_development`/
`create_capstone` (`relationships/services.py`) gain: when `visibility=UpdateVisibility.GOSSIP`,
require a new `gossip_headline` argument (Decision 5) and mint a `Rumor`
(`provenance=RELATIONSHIP_GOSSIP`, `subject_sheet` = the relationship's target,
`source_relationship_update` set, region resolved from the caller's current room same as
`linked_scene` defaulting). `_timeline_visibility_q` (`views.py`) and `_can_view_writeup`
(`services.py`) both change GOSSIP from "visible to anyone" to "visible only via the minted Rumor's
own discovery" — concretely, drop GOSSIP from the non-PRIVATE open clause and leave it reachable
only through `?relationship=` (the tenure-owned source's own full history, unaffected — an author
can always see their own writeup) — matching the existing commend-list mixin's narrower
`[SHARED, PUBLIC]` precedent at `views.py:314`.

</details>

### Test seams

- `world/tidings/tests/test_rumor.py` (new): plant/seek/suppress/decay/public-threshold parity
  tests mirroring `world/secrets/tests/test_gossip.py`'s structure; hub-gate and Gossip-check-type
  reuse assertions.
- `world/tidings/tests/test_services.py`: extend for `_rumor_items` merge-in (public feed + hub
  feed + house feed, matching existing `_menace_items`/`_pardon_items` coverage shape).
- `world/missions/tests/test_services_apply_deed_rewards.py`,
  `test_integrations_stubs.py`: flip the "RUMOR raises" assertions to "RUMOR mints a Rumor row";
  remove `RUMOR` from any `_UNBUILT_PROPAGATION_SINKS`-keyed skip-list tests once live.

<details>
<summary>These two relationship test seams no longer apply: #3957 removed relationship GOSSIP visibility.</summary>

- `world/relationships/tests/`: a GOSSIP-visibility creation test asserting (a) a `Rumor` row is
  minted with the headline, never the full writeup text, and (b) the timeline `?about_character=`
  read no longer returns GOSSIP rows directly (regression guard for Decision 4's narrowing).
- Privacy check (ADR-0033 gate): a test that a GOSSIP-flagged writeup's private prose never appears
  in any Rumor/tidings-serialized payload, only the author-supplied headline.

</details>

### Scope / deferred

**In scope (this issue):**
- `Rumor` model + plant/seek/suppress/decay verbs, hub-gated, reusing the Gossip check.
- Tidings feed integration (`FeedItemKind.RUMOR`) + reactions on rumor rows only.
- RUMOR mission-reward-sink real implementation.
- ~~Relationship GOSSIP-visibility → real discovery wiring (headline field + narrowed direct read).~~ [Gone with #3957: `UpdateVisibility` was removed, `src/world/relationships/AGENT_GLOSSARY.md:197`.]
- Telnet + web surfaces for the new verbs, following the existing `gossip`/`RelationshipUpdate`
  patterns (thin command / ViewSet action over the service functions).

**Deferred (verified absent, filed as follow-up scope, not this PR):**
- **General threaded commenting on every tiding kind** (deeds, scandals, pardons, proclamations,
  crises, stature, menace, birthdays) — a materially larger cross-cutting UI/data surface; the
  issue's stated gap is "no authoring model" for rumor content specifically, not "no comment thread
  on legend deeds." A future issue if wanted.
- **Rumor "distortion" as it spreads** (the issue's phrase "spreading with distortion") — i.e. the
  content mutating/telephone-gaming as heat rises and `seek_rumor` grants it to new holders. The
  existing Gossip substrate grants **fact only**, verbatim; content mutation is a new mechanic with
  its own design questions (is distortion random, authored-range, GM-nudged?) — out of scope here,
  flag as a real follow-up if the flavor is wanted, not a silent drop.
- **Incidental person-mentions inside a free-authored Rumor** (Decision 2/3's `subject_sheet`
  nullable field) — ship `subject_sheet` always-null in the first slice per Decision 3's
  recommendation; open the door later only with an explicit consent-gate design.

<!-- spec:end -->
<!-- spec:end -->




<<<ISSUE #2998>>> Harvesting/gathering loop for crafting materials — the missing input side of the crafting economy
labels: priority:later | assigned:  | opened 2026-08-05 | updated 2026-08-06

## Gap

Crafting's material *demand* side is deep (MaterialCategory, CraftingMaterialRequirement, the #2878/#2881 expressiveness arc, value-denominated requirements) — but there is no player loop that *produces* crafting materials. `world/agriculture` yields food only (CropType/FieldDetails/Granary/FoodStockpile) and never touches ItemInstance or MaterialCategory. No foraging, mining, logging, skinning, or salvage-into-materials action exists.

## Why

Roadmap pillar 1 names harvesting as a living-grid activity ("go harvesting"), and without a production loop, materials can only enter via seeds/GM grant — the crafting economy has a mouth but no hands. A gathering loop also gives non-combat characters a grid reason to travel (feeding the ambient-texture and travel systems).

Scope note: domain-level material production is #2540's territory — this issue is the *personal* gathering loop (skill-gated, location-dependent, perform_check-driven yields).


<<<ISSUE #3000>>> Ships: crew as named NPCs and cargo as tracked goods — the two PLACEHOLDER integers
labels: priority:later | assigned:  | opened 2026-08-05 | updated 2026-08-06

## Gap

Sea travel shipped end-to-end (Voyage/participants/invites, ship-handling speed, six voyage actions + telnet) and ships persist with upgrades/repair (#1832) — but `crew_capacity` and `cargo_capacity` are still flat integers flagged PLACEHOLDER (`src/world/ships/models.py:51-96`). No named NPC crew (hiring, loyalty, casualties, the bosun with a name), no cargo manifest (what goods are aboard, piracy/spoilage/smuggling stakes).

## Why

A ship with a crew you know and a hold you loaded is a *place*; a ship with two integers is a menu option. The substrates are all live now: NPC lifecycle instantiate-on-engagement (names/personalities for crew), the market + domain economy (#2540) for cargo goods, tasking aptitudes for crew roles, battle vehicles for casualties mattering.

Related closed: #1714, #1832.


<<<ISSUE #3064>>> needs-design: resonance conversion targets are player-chosen through play, not an authored mapping
labels:  | assigned:  | opened 2026-08-08 | updated 2026-08-08

## Context

Cleaning the invented resonances out of the content repo (arxii-lore `148a7167`, `8a1c...` follow-up) exposed that the `ResonanceConversion` example table (#1583) was authored as if Praedari were Primal. It now holds three rows following the canonical opposed pairs (Bene -> abyssal -> Praedari; Praedari -> celestial -> Bene; Maligna -> celestial -> Misera), and **Falls to Primal have no conversion rows at all** — the opposition table cannot derive them (Celestial opposes Abyssal; Primal pairs internally).

## Apostate's ruling (2026-08-08, in-session)

Rather than closing that gap with more authored mapping rows: **let the player choose the conversion target through play** — a meditation, or a journey quest, where they concentrate the converted balance into actions representing the new resonance. The conversion is earned and directed by the character, not looked up from a table.

## Design questions for @TehomCD

- Does the player-choice flow replace `ResonanceConversion` entirely, or do the three opposed-pair rows survive as the *default/fast* path with the journey as the free-choice alternative?
- What gates the choice — a Ritual (the #3001 anima-pool substrate is now available), a mission/journey arc, or a meditation action with checks over time?
- `convert_resonance` (`world/magic/services/conversion.py`) currently resolves its target from the authored row; the player-pick presumably becomes a parameter validated against the target affinity.

Refs: #1583, ADR-0134, ADR-0205; conversation context on #3001.

--- comment 2026-08-08 by ApostateCD
Provenance correction after checking git: the six-path example scaffold is @TehomCD's deliberate seeding from #2374 (`wire_fall_redemption_content` — one conversion per affinity-pair direction, resonances picked by the affinity resolver). Only the resolver's inputs were bad at export time (primal ref resolved to Praedari, abyssal to the invented Dissolution). Per Apostate's ruling (Tehom's seeding stays; agent guesses change), the content repo now carries the six-path structure re-derived against the canonical 24: Bene <-> Praedari cross-affinity, Arderi as the primal reference (the resolver's first-authored-by-name fallback). The earlier three-row opposed-pairs reduction and the guessed Maligna->Misera row are reverted.

The player-directed-conversion design question in this issue stands unchanged — it's about whether the authored table remains the mechanism at all.


<<<ISSUE #3158>>> needs-design: how we take money - in-game currency sales, merchant-of-record vs. direct Stripe
labels: priority:later, needs-design | assigned: ApostateCD | opened 2026-08-13 | updated 2026-10-21

Recorded 2026-08-12 from a session on #2236 Phase 1. **Not launch-blocking and not an alpha concern** — this is an LLC-era decision, filed so the reasoning isn't re-derived later.

## Why this needs its own issue

#2236's Phase 1 donations bullet is under-specified. It weighs only *platform* merchant-of-record (Patreon, itch.io in "Collected" mode) against *raw* Stripe/PayPal, and concludes "prefer a merchant-of-record platform." Two gaps:

1. It assumes **donations**. The likely actual product is **sale of in-game currency**, which has a materially different risk profile (chargeback fraud, closed-loop/money-transmission questions, per-state digital-goods taxability).
2. It misses an entire middle category — **merchant-of-record providers whose checkout runs on our own site**. The stated objection to Patreon/itch (sending players to a third-party platform) does not apply to these, so the issue's binary framing forced a false choice.

## The three options

**A. Direct Stripe.** ~2.9% + 30c. We are merchant of record; all tax compliance is ours.

**B. Merchant-of-record, checkout on our site.** Paddle, Lemon Squeezy (Stripe-owned), FastSpring, **Xsolla** (built specifically for games and in-game currency). Provider becomes the legal seller of record, absorbs sales tax/VAT globally and usually chargeback handling; we take a payout. Roughly 5% all-in. Players never leave our domain.

**C. Platform merchant-of-record.** Patreon / itch.io "Collected" mode. Cheapest to operate, but sends players off-site and is a poor fit for currency sales. This is what #2236 currently recommends.

## Caveats that drive the decision

- **US sales tax is manageable at our size.** Post-*Wayfair* economic nexus is typically $100k or 200 transactions *per state per year*; we will be under those everywhere except the home state, where presence creates nexus from the first dollar. Many states do not tax digital goods at all. This is one registration and one filing cadence, not fifty.
- **Foreign VAT is the real argument for MoR.** The EU has **no threshold for non-EU sellers** on digital services to consumers — liability from the first euro, via the non-Union OSS scheme. The UK is equivalent. Enforcement against micro-sellers is rare, but the obligation is real, not folklore.
- **Stripe Tax calculates; it does not file.** It flags where obligations have triggered and computes rates. Registration and remittance in each jurisdiction stay ours. Third-party filing (TaxJar, Avalara) is an additional cost.
- **Chargeback fraud is the sleeper cost of virtual currency.** Stolen card buys currency, currency is spent or moved in-game, chargeback arrives weeks later with a fee attached. Disproportionately painful for a tiny team with nobody to fight disputes. MoR providers typically absorb this.
- **Never a personal PayPal** (carried over from #2236): PayPal closes personal accounts used commercially and the upgrade is irreversible. Business account under the LLC from day one.

## Design constraint to lock in NOW, before it gets expensive

**Keep the in-game currency closed-loop** — purchasable and spendable in-game, never cashable out and never tradeable for real money. Closed-loop stays clear of money-transmitter regulation entirely. Allowing conversion back to money puts us in a far worse regulatory regime, and it is very costly to reverse once players hold balances. This constraint should be recorded against the currency system's design regardless of which payment option we pick.

## Decision needed, and when

Pick A/B/C at the point real money is first taken — which per #2236 is after the LLC exists and after alpha. Good use of the Phase 0 attorney hour. Current lean from the session: **B**, on the grounds that ~2% buys away the entire international compliance surface plus chargeback handling, and keeps checkout on our own domain.

## Follow-up

- [ ] Amend #2236's Phase 1 donations bullet to point here rather than recommending platform-MoR outright.
- [ ] Record the closed-loop currency constraint wherever the currency system gets designed.


---

## Decision document: how we take money — merchant-of-record vs. direct Stripe

**Status:** needs-design (business decision, not a build spec). This document exists to make
the human call easy — it recommends an option and shows the evidence, but does not authorize
any payment code. Per the issue itself: the decision point is **when real money is first
taken**, which is post-alpha, post-LLC (#2236 Phase 0/0.5). Nothing here is launch-blocking.

---

### 1. Context — what would actually get sold

Two candidate products exist in the backlog today, both still speculative:

- **Extra media-upload quota (#3164).** Spec-drafted 2026-08-15, `status:spec-draft`. Its own
  design explicitly reuses "whatever payment mechanism #3158 settles on" and builds only a
  plain mutable field (`PlayerData.media_quota_bytes`) as the seam — no purchase flow, no
  product/SKU model, no ledger. This is the most concrete near-term consumer of a payment
  decision, but it is itself blocked on this issue, not the other way around.
- **In-game currency (coppers).** #2236's Phase 1 donations bullet originally assumed
  *donations*; #3158 corrected that framing — the more likely real product is **sale of
  in-game currency**, which carries a different risk profile (chargeback fraud, money-
  transmission questions, per-state digital-goods tax) than a donation/tip.
- Cosmetics are mentioned nowhere in the current issue text as a distinct SKU — #3164 covers
  storage quota, not cosmetic items. Any future cosmetic-item sale would ride the same payment
  decision but doesn't exist as a spec yet; not scoping it in further here.

**What already exists in the codebase (verified 2026-08-15):** a real in-game currency system,
`world/currency` (`CharacterPurse`, `OrganizationTreasury`, `CurrencyTransfer`,
`CurrencyInstrumentDetails` — `src/world/currency/models.py`), balances stored as integer
"coppers," body-anchored to `CharacterSheet` per the items precedent (#684). A grep of the
model and its transfer/service code shows no cash-out or real-money-conversion path — it is
closed-loop today by construction, not just by policy. That matches #3158's stated design
constraint ("keep the in-game currency closed-loop... never cashable out, never tradeable for
real money") — worth recording as **already true**, not just a future promise, but there is no
code-level *guard* against ever adding one; the constraint currently holds because no such
feature has been built, not because anything blocks it. If/when a "sell currency for real
money" flow is built, the closed-loop direction (money → currency only, never currency → money)
needs to be enforced as an explicit constraint on that flow, not left implicit.

---

### 2. The merchant-of-record question

Three options, as framed in #3158 (evidence below is general knowledge as of the model's
training; anything with a "**verify before acting**" tag should be re-checked against the
provider's current terms/pricing at decision time, since fee schedules and regulatory
thresholds move):

**A. Direct Stripe.** ~2.9% + $0.30 per transaction (US card-present-not-present rate; **verify
before acting** — Stripe's published rates and any volume discounts change). We are the
merchant of record: Stripe Tax can *calculate* what's owed where, but registration and
remittance in every triggered jurisdiction stay ours (this is explicit in #3158, not disputed).
Chargebacks are ours to fight, with Stripe's standard per-dispute fee. Lowest headline fee,
highest compliance and operational burden.

**B. Merchant-of-record, checkout stays on our domain.** Paddle, Lemon Squeezy (Stripe-owned),
FastSpring, Xsolla (game-specific, built for in-game currency/virtual goods — worth weighting
higher given the product is virtual currency, not a SaaS subscription, which is what Paddle/
Lemon Squeezy are more commonly used for). Provider becomes the legal seller of record: it
collects and remits sales tax/VAT globally, and typically absorbs chargeback handling as part
of the fee. Roughly 5% all-in (**verify before acting** — MoR pricing varies by provider and
sometimes by product category; game-currency-specific rates from Xsolla in particular should be
checked directly, as they may differ from a generic MoR quote). Players never leave the site.

**C. Platform merchant-of-record.** Patreon, or itch.io in "Collected" mode. Cheapest to
operate (near-zero integration cost, platform handles everything), but sends players off-site
to complete a purchase and is a poor structural fit for buying a specific quantity of in-game
currency (these platforms are built around subscriptions/pay-what-you-want tips, not itemized
virtual-currency SKUs). This is what #2236's Phase 1 currently recommends, and #3158 was filed
specifically because that recommendation didn't consider the actual product (currency, not
donations) or option B.

**Where the two source issues land:** #3158's session lean is **B**, on the argument that ~2%
above direct-Stripe pricing buys away the entire international compliance surface (VAT/GST
registration and filing in every triggered jurisdiction) plus chargeback absorption — a
disproportionately good trade for a two-person team with no dedicated ops/legal staff.

---

### 3. Regulatory red flags for selling in-game currency specifically

These are the reasons virtual-currency sales are NOT the same decision as "how do we take a
donation," and why #3158 was worth splitting out from #2236:

- **US sales tax nexus (economic nexus, post-*Wayfair*).** Thresholds are typically $100k
  revenue or 200 transactions **per state per year** (**verify before acting** — several states
  have since dropped the 200-transaction leg and kept only the revenue threshold; state rules
  are not static). At a two-person-team scale, likely under every state's threshold except the
  home state, where physical presence creates nexus from dollar one. Many states don't tax
  digital goods at all. Manageable directly, but "manageable" assumes someone is actually
  tracking it — Stripe Tax calculates, it does not register or file.
- **EU/UK VAT has no minimum threshold for non-EU digital-service sellers.** Liability exists
  from the first sale via the non-Union OSS scheme (EU) and the equivalent UK regime. Real
  obligation, not folklore, even though enforcement against micro-sellers is rare in practice.
  This is the single biggest argument for option B — MoR absorbs this entirely.
- **Chargeback fraud is a known pattern against virtual currency specifically**, distinct from
  physical-goods chargebacks: a stolen card buys currency, the currency is spent or moved
  in-game before the chargeback lands (weeks later, with a fee attached), and the merchant has
  no way to "return" a virtual good the way it could refund a shipment. A tiny team with no
  fraud/dispute staff absorbs this asymmetrically hard under option A; MoR providers typically
  build chargeback handling into their fee under option B.
- **Money-transmission / gambling-adjacent regulation is the reason the closed-loop constraint
  matters.** A currency that can be purchased with real money but never cashed out or traded
  back for real money generally stays outside money-transmitter licensing regimes (which
  license the *movement* of money, not one-directional purchase of a digital good/service).
  Allow any redemption-for-cash path — including player-to-player trading with implicit real-
  money value, or a marketplace that lets currency flow back out — and the regulatory posture
  changes materially (potential state money-transmitter licensing, AML/KYC obligations). This
  is genuinely costly to reverse once players hold balances they expect to be able to
  liquidate, which is why #3158 calls for locking the closed-loop constraint in now, independent
  of which payment option gets picked.
- **Loot-box / gambling-adjacent rules** are a second-order concern only if currency purchases
  ever gate a randomized-outcome mechanic (e.g., currency buys a "mystery" reward rather than a
  fixed-price known good). Nothing in the current backlog proposes that, but it's worth flagging
  explicitly so a future spec doesn't casually cross this line without recognizing it as a
  regulatory (several jurisdictions, including parts of the EU and some US state proposals,
  treat loot-box mechanics as gambling-adjacent) and reputational trip-wire.
- **Minors / COPPA.** #2236 Phase 5 already flags an age statement (13+, COPPA - no knowingly
  collecting under-13 data) as a pre-player-checklist item independent of payments. Relevant
  here too: a payment flow is an additional surface where age-gating and parental-consent rules
  (COPPA for under-13; several MoR providers, Xsolla included, have specific compliance tooling
  for underage purchasers in games) matter more than for a text signup form. Worth confirming
  whichever provider is chosen has a story for this before launch, not necessarily before this
  decision.

---

### 4. What the codebase has today

Verified 2026-08-15 by grep across `src/` (excluding an unrelated stacked worktree directory
that shares the checkout):

- **No payment/billing code exists.** Targeted grep for `stripe`, `paddle`, `lemonsqueezy`,
  `xsolla`, `fastspring`, `billing`, `premium`, `subscription`, `merchant.of.record`,
  `payment_intent`, `checkout.session` across `src/**/*.py` returns no real hits — the loose
  hits from a broader `payment|currency` sweep are false positives (`upkeep`/`renown`-style
  building-economy code, unrelated uses of the word "premium," etc.), confirmed by reading
  representative files. **ABSENT**, not built, not stubbed.
- **In-game currency (`world/currency`) is real and built** — see Section 1. This is the thing
  a future "sell currency" flow would credit, not something a payment integration needs to
  invent.
- **#3164's seam is spec-drafted, not yet built** — `PlayerData.media_quota_bytes` doesn't
  exist in `evennia_extensions/models.py` yet; the spec proposes it as a plain field a future
  fulfillment step would write to, explicitly deferring any purchase flow, product/SKU model,
  or ledger until #3158 resolves.
- **No product/SKU/ledger/transaction model exists anywhere in `src/`.** Any of the three
  options would need this built from scratch regardless of which is chosen — it is not a sunk
  cost that favors one option over another.

---

### 5. Recommended sequencing

What to decide, and in what order, BEFORE any payment code gets written:

1. **Lock the closed-loop currency constraint as a written design rule** (not code yet — the
   code already happens to satisfy it, per Section 1, but there's no guard preventing a future
   PR from adding a cash-out path without anyone re-deriving why that's dangerous). This costs
   nothing to do now and is cheap insurance against the most expensive-to-reverse mistake in
   this space. Natural home: `docs/systems/` currency doc (create if none exists) or an ADR,
   per CLAUDE.md's glossary/ADR conventions — pick a form when this issue is actioned.
2. **Confirm the business-formation gate from #2236 Phase 0** is satisfied before any real
   money moves: LLC formed, EIN issued, business bank account open, "never a personal PayPal"
   honored. #3158 explicitly ties the payment decision to this gate ("the point real money is
   first taken... after the LLC exists and after alpha").
3. **Pick A/B/C** (this document's job) — ideally spend the Phase 0 attorney hour on this too,
   since it's a genuine legal/tax question, not just an engineering one.
4. **Re-verify time-sensitive facts at decision time**, not now: MoR provider fee schedules
   (especially Xsolla's game-currency-specific terms), current state economic-nexus thresholds,
   and current EU/UK VAT registration mechanics. All flagged "verify before acting" above.
5. **Only then build the minimal first integration** — recommended minimal scope regardless of
   which option wins: a single SKU (e.g., "buy N coppers" or "buy N bytes of media quota," not
   both at once), one webhook/fulfillment endpoint, and a `Transaction`/ledger model sized for
   that one SKU — not a general-purpose product catalog. Let #3164's `media_quota_bytes` field
   or an equivalent currency-credit call be the first real caller; avoid building speculative
   breadth ahead of a second SKU actually existing (this follows the codebase's standing
   anti-reinvention rule against building surface for callers that don't exist yet).

---

### 6. Open decisions for Apostate

1. **A, B, or C?** Recommendation carried over from the #3158 session: **B** (on-site
   merchant-of-record — Paddle/Lemon Squeezy/FastSpring/Xsolla), specifically weighing Xsolla
   given it's purpose-built for in-game currency rather than SaaS subscriptions. Needs a final
   call, not just a lean, and needs current fee-schedule verification at decision time.
2. **Which MoR provider, if B?** Xsolla's games/virtual-currency focus vs. Paddle/Lemon
   Squeezy's more general SaaS-checkout focus vs. FastSpring — worth a direct quote/terms
   comparison before committing, not assumed from general reputation.
3. **First SKU: currency or media quota?** #3164 is already spec-drafted and only needs a
   field write to fulfill; in-game currency sale needs more design (denomination, pricing,
   anti-fraud posture per Section 3). Media quota is very plausibly the cheaper first
   integration to prove the payment pipeline end-to-end before touching currency's larger
   regulatory surface.
4. **Who owns tax registration/remittance if A or a hybrid is ever chosen?** Confirm this is
   genuinely "one state" at launch scale, and confirm with the Phase 0 CPA/attorney rather than
   relying on this document's general-knowledge nexus figures.
5. **Should the closed-loop constraint be written down as an ADR now**, independent of the A/B/C
   decision, given it costs nothing today and is expensive to reverse later? (Recommendation:
   yes — see Section 5, item 1.)
6. **Timing:** confirm the "post-alpha, post-LLC" gate still holds, or whether #3164's media-
   quota feature creates enough near-term pressure to move this decision earlier than the rest
   of the payments question implies.

---

*This document does not green-light any implementation. Per CLAUDE.md's spec-review
convention, this issue stays `needs-design` — a decision, once made, would move to
`status:spec-draft` for an actual build spec covering the chosen provider's integration.*



<<<ISSUE #3321>>> Rehearse migrations against a prod database copy on the ephemeral stage box before deploying (post-alpha)
labels: enhancement | assigned:  | opened 2026-08-23 | updated 2026-11-20

Rehearse migrations against a restore of the prod database before a deploy
applies them to prod.

**Timing: deferred until after alpha.** This is not an alpha blocker. It is the
process hardening we want once the game carries data that matters and a bad
migration costs more than a rebuild.

## The gap today

| Check | Exists | Runs migrations against prod data |
| --- | --- | --- |
| Per-PR CI | builds schema from model state (ADR-0083) | no - never replays migrations at all |
| Nightly migration replay | yes | no - replays from an EMPTY database |
| `rehearse.sh` | yes | no - full site.yml converge, empty data |
| Nightly prod dump | yes, daily timer | n/a |

An empty-database replay proves the migration chain is valid and the DDL is
legal. It cannot prove the DDL survives contact with real rows. These fail only
against real data:

- a `NOT NULL` column added where prod rows hold nulls
- a unique constraint that existing rows violate
- a migration that holds a lock on a large table long enough to matter

There is also no dump immediately before the migration. `app_deploy` runs
build -> migrate -> collectstatic -> flip `current`, with no pre-migrate
snapshot, so the newest restore point during a deploy is the last nightly dump,
up to 24 hours old.

<!-- spec:start -->

## Goal

A deploy that would break prod fails on a stage box first, against a copy of
the prod database, and blocks the prod migration.

## Design

**Reuse the ephemeral-stage ladder.** `rehearse.sh` already stands up a
throwaway stage box with a separate tofu root, separate state, and a
stage-scoped Linode token that is never the prod token, and it always tears
down. `restore-rehearsal.sh` already restores a dump on such a box. This work
joins those two: restore the newest prod dump, run the migration, report.

Steps:

1. Stand up the ephemeral stage box (existing pattern, stage-scoped creds).
2. Restore the newest prod dump from the backups bucket into its Postgres.
3. Record the migration state, then run `python -m django migrate --noinput`
   from the release under test.
4. Report: applied migrations, wall-clock per migration, and any error.
5. Tear down the box unconditionally, including on failure.

**Blocking behaviour.** The prod deploy consumes the result. A failed rehearsal
stops the deploy before `app_deploy` reaches its migrate task.

**Pre-migrate dump (ship separately, sooner).** Add a `pg_dump` task to
`app_deploy` immediately before the migrate task, and fail the deploy if the
dump fails. This is small, independent of the rehearsal, and worth doing on its
own: it reduces worst-case loss from a day to seconds.

**Surface `migrate --plan`** in the deploy output so a human can read what is
about to run before approving the gated `prod` environment.

## Decisions that need approval

1. **Prod player data lands on a stage box.** The rehearsal restores a real
   dump onto an ephemeral instance. The always-teardown trap must be treated as
   a hard requirement, not a convenience, and the stage box must never be
   reachable by players. The alternative - a temporary database on the prod box
   itself - keeps data in place but consumes prod resources during a deploy.
   This spec proposes the stage box.
2. **Blocking or advisory.** A blocking gate adds a stage-box stand-up to every
   deploy that carries a migration. An advisory gate reports but does not stop
   the deploy.
3. **Which deploys are gated.** Every deploy, or only deploys whose diff adds a
   migration.

## Out of scope

- Automatic rollback of a failed prod migration. The pre-migrate dump makes
  recovery possible; performing it stays manual.
- Replacing the nightly empty-database replay. It catches chain breakage
  cheaply and should stay.
- Alerting for the nightly replay's failures, which today surface only as a
  cron-failure email (see that workflow's own header).

## Acceptance criteria

- A migration that fails against prod data fails the rehearsal and stops the
  deploy before prod is touched.
- The rehearsal reports per-migration wall-clock time.
- The stage box is destroyed on success and on failure.
- No prod credential is used by the rehearsal.
- A pre-migrate dump exists on the box before any prod migration runs.

<!-- spec:end -->

## Note

Not to be worked before alpha ends. When picked up, it needs the normal
`status:spec-review` -> `spec:approved` gate first; it is filed without a status
label deliberately so it does not sit in the review queue meanwhile.


--- comment 2026-11-20 by TehomCD
Status as of 2026-11-20. The maintainer ruled that this stays open for after alpha and nothing is built now.

Three things already cover most of the risk this issue describes:

- Every deploy takes a database dump before it migrates and stops if the dump fails (ADR-0237, PR #3407).
- `just prod-migration-check` restores the newest production dump into a scratch database and migrates it forward, back and forward again. A PR author runs it for any migration that touches production rows.
- The deploy guard checks the real pending migration plan on each deploy. It reports without refusing during alpha (ADR-5183).

What is still not built is the rehearsal on the stage box itself: restoring a production dump there, migrating it with per-migration timing, and gating the deploy on the result. That needs three decisions the spec lists and nobody has made: whether production player data may sit on a stage box, whether the gate blocks or only advises, and which deploys it covers.



<<<ISSUE #3436>>> Builder trigger surface: design the submission/approval pipeline for GM-authored flows and triggers
labels: feature, needs-design | assigned:  | opened 2026-08-28 | updated 2026-08-28

## Question

How do builders (GM-bit holders) get a trigger-authoring surface, given that flow
authoring stays staff-only and `FlowDefinition`/`TriggerDefinition` rows are global
content?

Tehom's ruling while approving the #3417 spec (2026-08-28): builders should be able
to build *triggers* on content they own and *select* existing flows to call, never
author flows. And, approving the spec: "Probably in the future for the GM gap we'll
have some sort of design->submission->approval process, where they can create a flow
in some preliminary state that won't go active until/unless it's approved."

So this is a design question about a submission/approval pipeline, not a
trust-level write toggle.

## What exists today (verified against code at #3417's merge)

- `api/flows/` authoring API: reads are `IsGMOrStaff`, ALL writes are `IsAdminUser`
  (`StaffWriteGMReadPermissionMixin`, `src/flows/views.py`). Builders can already
  browse flows/trigger definitions/the catalog.
- `/staff/flows-builder` frontend is `StaffRoute`-gated.
- Ownership scoping precedent: `story_builder.py`'s `_resolve_owned_instance` /
  `_resolve_owned_story_area` (GMProfile ownership + staff bypass) - candidate for
  extraction into a shared `world.gm` helper.
- Nothing models a "preliminary/inactive/pending-approval" state on
  `FlowDefinition` or `TriggerDefinition` - that state, the submission queue, and
  the approval surface are all `[ABSENT]` and would need design.

## Open design questions

1. What carries the draft/pending/approved state - a status column on the authored
   rows, or a separate submission model wrapping them?
2. Who approves (staff only, or high-trust GMs per the #1999 ladder), and where
   (web queue like roster applications, or per-row admin)?
3. Scope of builder-installed `Trigger` rows: own story areas / instanced rooms
   only (story_builder scoping), or wider?
4. Does an approved-then-edited flow revert to pending (re-approval on change)?

Refs: #3417 (spec Decisions section + deferred list), ADR-0242, ADR-0244, #3297
(GMs are GMs), #1999 (trust ladder).



<<<ISSUE #3536>>> Player build permits: the IC economy riding the warrant
labels: feature, needs-design | assigned:  | opened 2026-08-31 | updated 2026-08-31

The IC permit economy — #3477 spec §3's designed-for later phase, deliberately excluded from phase 1 (§7). A permit is a warrant anchored in the game: bought from an NPC functionary, one location, one kind (open-air rooms onto a neighborhood, or an interior), with a room cap and cost ceiling, expandable in-game. A permit produces one **build** (glossary term shipped with PR #3533 — a player-designed construct of any size, deliberately not "building").

Verified against code (2026-08-31): the landing pad is fully built — `AreaBuildGrant` (who/where/ceiling/budget), `BuildWarrantPrerequisite` with declarative per-action targets, level ceilings, and `room_budget` enforcement on the creating verbs (budget = total rooms in the grant's subtree, creator-agnostic — sized for exactly this: a permit anchors a fresh subtree where total == the build). `[ABSENT]`: the purchase flow (NPC functionary vendor interaction), pricing, the permit→grant minting service, in-game expansion, and any player-facing entry to the builder (the atlas route is staff/GM-gated today).

Open design questions before building (why this is needs-design, not ready-to-build):
- Where the vendor lives: `npc_services` has the interaction machinery (`npc_start`/`npc_resolve`) — is a permit an NPC service offer, or its own flow?
- Pricing/cost-ceiling semantics ("cost ceiling" in the spec — cap on what the build may spend, or on the permit price?) — needs Dan's ruling.
- Whether the three existing action vocabularies (39 world_builder / 15 story_builder / 24 owner-facing location verbs) converge on warrant checks in this phase or later — spec says "over time rather than growing a fourth."

Refs: #3477 spec §3+§7, PR #3533, `docs/roadmap/tooling.md`.



<<<ISSUE #3537>>> Public world map: the Atlas visitor lens
labels: frontend, needs-design | assigned:  | opened 2026-08-31 | updated 2026-08-31

The public read-only world map — the #3477 spec's lens seam (§1), built with exactly one consumer and explicitly a non-goal for phase 1 (§7).

Verified against code (2026-08-31): `AtlasPage` takes `lens?: 'warrant'` — a typed prop union with one implemented member, documented as the visitor seam ("a future public world-map page hands it a visitor lens (read-only, publicly-known content only, art assets when they exist)"). `[ABSENT]`: the visitor lens member, read-only atlas bodies, a public route, and the visibility predicate for "publicly-known content only."

Open design questions (why needs-design):
- What "publicly known" means for the map — published rooms only, or a codex-knowledge-gated reveal? (Visibility = eligibility, one predicate — the standing convention.)
- Whether this lands on the public site (Gatefold/Folio idiom, pre-login) or the logged-in app — it's plausibly a public-site marketing surface riding the region-ad-pages arc.
- Lore-exposure tiers: ALL private until launch — this ships no earlier than the exposure ruling allows.

Not urgent; filed so the seam's intended consumer is on the board rather than only in a code comment.

Refs: #3477 spec §1+§7, PR #3533 (`AtlasPage.tsx` lens docs).



<<<ISSUE #3618>>> Rackets: crime families track what vice they run, where, for how much, and who works it (one enterprise loop across crime, commoner business, and noble domain)
labels: feature, needs-design | assigned:  | opened 2026-09-03 | updated 2026-12-05

## Status on main, 2026-12-05

- Previously the issue listed the turf state row as `NeighborhoodTurf`. Now the model is `Turf` (`src/world/societies/models.py:3300`), and it holds ground at outdoor rooms and at neighborhood, ward and barony areas from #4060.
- Previously a crew under an organization was absent. Now `CrewSlot` (`src/world/societies/models.py:3632`, #4061) is an authored corner under a gang that a player claims at character creation, and the Almanach authors crews and wards with `almanach_claim_ward`, `almanach_add_gang` and `almanach_open_crew_slot` (`src/actions/definitions/almanach.py:2009`, `:2041`, `:2075`, #4239).
- Previously the only income vocabulary was `CRIME_KICKUP`. Now `IncomeStreamKind` also has `TERRITORY` and `LEVY` (`src/world/currency/constants.py:98`, #4060).
- Still not built: a link from an organization to a crime kind, rivalry between organizations, and the racket itself.
- #4243 (organizational income and debit streams) asks for a crime family's ledger of kick-up, protection, fencing and bribes. The two issues overlap on the same income, so they should be settled in one conversation.

From the 2026-09-02 Apostate/TehomCD meeting. TehomCD asked whether we have any way of knowing what crimes a crime family is actually involved in. We do not: crime is act-level (`CrimeKind` x `AreaLaw`, ADR-0185), an Organization has no link to any crime kind, and the only crime income vocabulary is a single `CRIME_KICKUP` stream flavor. Filed now so the shape is not lost; this is a design arc with its own PR(s), not a fold-in.

## What Apostate wants

**Rackets.** A racket is a crime family's area of control over one illegal enterprise: blackmail, gambling, smuggling, drug dealing, extortion, murder for hire, spying, any vice. Each racket should carry:

- **what** the enterprise is (the vice / crime kind it runs on)
- **where** it operates: its turf, the area(s) it controls
- **how much** income it produces
- **who pushes back**: the other families contesting it
- **how many crews** work it, with PCs able to be a member of a crime family's crew or a higher-up in the family

**Same gameplay, three strata.** Criminal enterprise, commoner family business, and noble land management should feel like *one* loop played in different elements of society: a holding of some kind, an area it sits in, income it throws off, people who run it, rivals who contest it. The design should reuse the domain/holding/income machinery rather than build a parallel crime economy.

**CG.** Families cannot really be designed in character generation today (TehomCD is likely to revamp CG separately; this issue does not own that). Whatever "define a crime family" needs from CG should ride that revamp, not a bespoke panel.

## Verified against code (2026-09-03)

| Surface | Role | Verdict | Evidence |
|---|---|---|---|
| `Organization.family` FK + `OrganizationType` row `gang` | a crime family IS an Organization with a family (docstring: "noble/merchant/crime houses") | BUILT & WIRED | `src/world/societies/models.py:284`; `gang` seeded in `src/world/seeds/underworld.py:39` |
| `Family.FamilyType.CRIME` | kinship-level "crime family" | BUILT, NOT WIRED to CG | `src/world/roster/models/families.py:51`; `LineageStage.tsx:139-140` filters only `noble`/`commoner` |
| `Turf` [was `NeighborhoodTurf`] (area O2O at NEIGHBORHOOD, `controlling_org`, `grip`) + `apply_turf_push` | the turf/contested-control state row; one controller per area | BUILT & WIRED (telnet `CmdTurf`; zero React callers) | `src/world/societies/models.py:3300` [was :2274]; `src/world/societies/turf_services.py:39` |
| `ProjectKind.GANG_TURF` + `start_gang_turf_project` / `complete_gang_turf` | the org-driven push that moves grip | BUILT & WIRED (telnet only) | `src/world/societies/gang_turf.py:120,92` |
| Retaliation crisis, `CrisisAudience.CRIMINAL_ORG` | the NPC-gang pushback loop | BUILT & WIRED | `src/world/societies/houses/crisis_services.py:108`; `houses/constants.py:242` |
| `OrgIncomeStream` (`area` FK) + `IncomeStreamKind = {DOMAIN_TAX, CRIME_KICKUP}` [now also `TERRITORY` and `LEVY`, `src/world/currency/constants.py:106,109`] | org income by flavor; kick-ups retarget on turf flips | BUILT & WIRED | `src/world/currency/models.py:270,300`; `src/world/currency/constants.py:98` |
| `Domain` (area O2O) -> `DomainHolding` -> `HoldingKind` (`stream_kind`, `base_gross`) -> income stream | the noble land-management loop: holding of a kind in an area producing income | BUILT & WIRED (telnet `CmdDomain`; read-only list in React `OrgPage`) | `src/world/societies/houses/models.py:273,326,346`; `houses/services.py:769,801` |
| `Business` | commoner enterprise, but owned by a **Persona**, no creation path, no action, no UI | BUILT, NOT WIRED | `src/world/currency/models.py:727` |
| `MarketStall.StallKind.FENCE` + `sell_to_fence` | the one live vice enterprise | BUILT & WIRED (telnet only) | `src/world/items/market/services.py:419` |
| `CrimeKind` catalog | act-level illegality | BUILT & WIRED | `src/world/seeds/justice.py:27-108` has smuggling, contraband, bribery; **no** extortion, blackmail, gambling, racketeering, murder-for-hire |
| Org <-> crime kind link ("what does this family do") | | ABSENT | no `organization` field anywhere in `src/world/justice/models.py` |
| ~~Crew / cell sub-grouping under an org~~ [Built by #4061: `CrewSlot`, `src/world/societies/models.py:3632`.] | | ABSENT | only `Organization.parent_org` (`models.py:288`), read by spymaster access + spy payouts |
| Org-vs-org rivalry / feud / contest state | | ABSENT | `OrgPact` is alliances only; `OrganizationReputation`/`StandingDeclaration` are org->persona; turf has one controller per area |

Constraints already recorded: ADR-0185 (underworld is wiring, not invention; rejected a Gang model, a contraband item flag, and PvP-gang turf pending a consent pass), ADR-0091 (tiered-period projects), ADR-0081 (income must be collected), ADR-0007 (no JSON). `docs/roadmap/societies.md:30` still says "contested control is not built", which is stale relative to `Turf` [was `NeighborhoodTurf`]; fix in the PR.

## Design questions the spec must answer

1. **Is a racket a `HoldingKind`?** The cheapest unification: a racket = a `DomainHolding`-shaped row whose `kind` is a vice (`stream_kind=CRIME_KICKUP`, a new `crime_kind` FK on `HoldingKind` naming what it runs on), sitting on turf instead of a Domain. That makes "what crimes is this family in" a query over its holdings and answers TehomCD's question directly. The alternative is a separate `Racket` model; the spec should argue for one or the other against ADR-0185's "wiring, not invention".
2. **Turf vs Domain.** `Domain.area` and `Turf.area` [was `NeighborhoodTurf.area`] are both O2Os. Does a racket's "where" point at turf, at an Area, or does the holding generalize so noble Domain and gang turf become one "control" row with two fictions (the `IncomeStreamKind` precedent, #926)?
3. **Crews.** ~~Is a crew an `Organization` with `parent_org` set (already what the docstring imagines: "a gang's enforcement crew"), with PC membership through the existing `OrganizationMembership`, or something lighter? Count-of-crews is then derivable, and PC-as-crew-member is already wired.~~ [Largely answered by #4061 (PR #4083): staff open a `CrewSlot` under a gang (`src/world/societies/models.py:3632`), and a player claims it at character creation, which creates the crew's `Turf` and its fealty to the gang. Whether a crew counts as a racket's workforce is not built.]
4. **Pushback.** Turf grip already models one contest at a time. Does "other families pushing back" need a rivalry row, or is it the set of orgs with open GANG_TURF projects against the same area plus the Retaliation crisis? ADR-0185 deferred PvP turf to a consent design pass; that pass is probably this issue's dependency.
5. **Commoner businesses.** `Business` is Persona-owned and has no creation path. Retarget it to an Organization of a `business`/`commoner_family` type (so it can hold a stream and sit in an area like a holding), or fold it into the same holding row. The three-strata goal is only met if this is decided here.
6. **Missing `CrimeKind`s**: extortion, blackmail, gambling, murder-for-hire (spying already has covert org types). Authored rows, content-repo data; the spec lists them.
7. **Web wiring.** The whole domain/turf management loop is telnet-only today (ADR-0028: not-wired-into-React is not implemented). The rackets UI is where the org "enterprise" panel finally lands; scope it so the same panel serves all three strata.

## Non-goals

- Not the CG family-definition revamp (TehomCD's).
- Not a smuggling/patrol simulation (rejected in ADR-0185).
- Not a bespoke crime economy separate from `OrgIncomeStream`.




<<<ISSUE #3619>>> Mysteries: questions the world poses, tracked per character, answered by a codex entry; clues give progress, research gates on held clues and surfaces trails
labels: feature, needs-design | assigned:  | opened 2026-09-03 | updated 2026-09-03

From the 2026-09-02 Apostate/TehomCD meeting. Apostate's read: the shape of codex research is wrong. The codex is a pile of entries a character either knows or does not; nothing tells the player there is a question worth answering, nothing tracks how close they are, and a clue either hands over the whole entry or does nothing. Filed now so the shape is not lost; this is a revamp with its own PR(s).

## What Apostate wants

**Mysteries.** A Mystery is a question the world poses, and it tracks a character's progress toward answering it. The answer lives in a codex entry. Examples:

- What really happened the night of the Luxen revolution
- Where is the Penitent
- What caused the Great Affliction that stalled the Umbral-Luxen war
- Why did the Shroud drop
- Personal: for Crucible, "What am I for?"

**The loop.**

1. A Mystery tells the player there is something to be discovered. That sets up a quest-like environment for finding the answer.
2. Clues provide progress toward that answer. A clue gives a snippet of information; a codex entry reached along the way gives a great deal of information. Both can count as progress.
3. The Mystery is finished for the player only when they reach the codex entry that resolves it.
4. Codex entries can in turn be clues pointing at other codex entries that answer other Mysteries. Answers open questions.

**Research.** For characters doing research, clues provide a large share of the progress toward the target codex entry. Research should require passing a threshold of a number of held clues pointing at the entry before it can move forward and succeed. Research should also be able to surface discovery trails toward other existing clues for the Mystery being unravelled, so a researcher who is stuck learns where to look next.

## Verified against code (2026-09-03)

| Surface | Role | Verdict | Evidence |
|---|---|---|---|
| `CodexEntry` + `CharacterCodexKnowledge` (`status` UNCOVERED/KNOWN, `learning_progress`, `learn_threshold`) | per-character knowledge with a progress accumulator that already exists | BUILT & WIRED | `src/world/codex/models.py:168,313,341`; `add_progress` at `:368` |
| `grant_codex_entry(roster_entry, entry, *, learned_from=None)` | the single grant chokepoint; it pushes the FULL `learn_threshold`, so progress is only ever 0 or done | BUILT & WIRED | `src/world/codex/services.py:26,75`; callers in CG, clues, ceremony |
| `CodexEntry.prerequisites` M2M | must-know-first DAG; the only consumer is `CodexTeachingOffer.can_accept` | BUILT, NOT WIRED (teaching offers have no action/command/UI) | `codex/models.py:197,492` |
| `Clue` (one-target discriminator: codex entry, mission, captivity, secret, persona, item) + `CharacterClue` | the pointer a character holds | BUILT & WIRED (5 acquisition surfaces) | `src/world/clues/models.py:23,207`; `acquire_clue` at `clues/services.py:27` |
| `grant_clue_target` -> `_grant_codex_target` | AUTOMATIC clues grant the whole entry, all-or-nothing | BUILT & WIRED | `clues/services.py:123,145` |
| `Clue.research_value` | authored "how much progress this clue is worth" | BUILT, NOT WIRED (no live reader) | `clues/models.py:155` |
| `Clue.resolution_mode = RESEARCH` + `start_research_project` (ProjectKind.RESEARCH, SINGLE_THRESHOLD) | the research loop's opener, gated on standing at a LAB | BUILT & WIRED (telnet `search start`) | `clues/research.py:44`; `actions/definitions/investigation.py:130` |
| `contribute_research` | adds check success levels to the project | BUILT, NOT WIRED (test callers only). The live path `CheckContributeAction` needs a `ContributionMethod` row and **none is seeded for RESEARCH** | `clues/research.py:67`; seeds only in areas/battles/buildings/justice |
| `resolve_research` | RESEARCH kind handler: grants the codex entry / secret / mission | BUILT & WIRED as handler, but **no caller ever reaches `resolve_project` for RESEARCH** (the four live callers are areas/battles/gang turf) | `clues/research.py:120`; `clues/apps.py:14` |
| `apply_research_setbacks` | decay sweep | BUILT, NOT WIRED (no scheduler caller) | `clues/research.py:106` |
| Held-clues journal | name + description only; target and research state not surfaced | BUILT & WIRED (read-only) | `frontend/src/clues/components/CluesTab.tsx`; `clues/serializers.py:19-23` |
| Web surface for search / research | | ABSENT (ADR-0028: telnet-only is not implemented) | `grep investigation frontend/src` = 0 |
| Mystery / question / trail model | | ABSENT | `grep -i mystery|enigma|riddle` = prose only; `world.goals` is aspirations, not questions |
| Threshold-of-held-clues gate on research | | ABSENT | nothing counts `CharacterClue` rows per target entry |
| Research surfacing trails to other clues | | ABSENT | "trail" is prose only (`clues/services.py:43`) |

Constraints already recorded: ADR-0079 (style discovery rides the clue -> codex -> RESEARCH pipeline; do not add a parallel unlock model), ADR-0221 (codex knowledge is account-union for reads, per-RosterEntry for writes), ADR-0015/0007 (a Mystery's pointer at its answer uses a per-kind FK + discriminator like `Clue`, never a GenericFK or JSON), ADR-0028.

Stale docs to fix in the PR: `docs/systems/codex.md:35-36` still documents `CodexClue` / `CharacterClueKnowledge`, which no longer exist (absorbed into `world.clues`); `docs/roadmap/codex.md:47` lists the research project system as unbuilt.

## What the spec has to decide

1. **Mystery as a row.** `Mystery` (question text, the answering `CodexEntry` FK, scope: world / regional / personal-to-a-character, how it becomes visible to a character) plus a per-character `MysteryProgress` (roster_entry, mystery, status, progress). Personal mysteries like Crucible's need a subject FK (RosterEntry or Persona) and are probably authored per character.
2. **Progress instead of all-or-nothing.** `grant_codex_entry` pushes the full threshold. The clue -> codex path should push `Clue.research_value` instead, so a clue is a partial step, and reaching the answering entry is what completes the Mystery. Decide whether Mystery progress is derived from `CharacterCodexKnowledge.learning_progress` on the answering entry (no second accumulator) or tracked on `MysteryProgress`.
3. **Entries as clues.** "A codex entry is a clue toward another entry" can be a `Clue` whose acquisition trigger is learning an entry (a new trigger source alongside `RoomClue`/`ClueTrigger`/`ItemClueTrigger`), so the trail machinery stays one system per ADR-0079. Retire or reuse `CodexEntry.prerequisites` deliberately (see the removal table).
4. **Research gate and payoff.** Held-clue threshold: count `CharacterClue` rows whose `target_codex_entry` is the project's target (or whose Mystery matches) against an authored minimum before `start_research_project` opens or before the project can resolve. Trails: a research outcome tier below success surfaces one of the un-held clues for the same Mystery (its placement or a hint), reusing `resolve_research` outcome tiers.
5. **Finish the research loop as part of this.** Seed a RESEARCH `ContributionMethod`, give RESEARCH a completion caller, wire the setback sweep or delete it, surface `Clue.research_value`. These are the not-wired rows above; the revamp is the place they get wired or removed.
6. **Web surface.** The Mystery is the player-facing object: a "questions" page or sheet section listing open Mysteries, progress, held clues per Mystery, and the research action. Search/research get their React surface here. Mission discovery stays taught-not-listed; Mysteries are what a character has been told exists, not a global feed.

### Surfaces this may remove or strand

| Removed / stranded | Traced intent | What breaks if it goes |
|---|---|---|
| `CodexEntry.prerequisites` | must-know-first ordering for `CodexTeachingOffer` (teaching offers themselves unwired) | teaching offers lose their only gate; decide whether Mystery ordering replaces it or teaching is wired |
| `grant_codex_entry` pushing full `learn_threshold` | every CG/ceremony grant relies on this to land KNOWN immediately | CG grants must keep landing KNOWN; partial progress applies only to the clue path |

## Non-goals

- Not a new unlock model beside clue -> codex (ADR-0079).
- Not a global quest log or mission feed.



<<<ISSUE #3620>>> Family owners define open positions (a brother, a son) and review OC applications into them
labels: feature, priority:later, needs-design | assigned:  | opened 2026-09-03 | updated 2026-09-03

## Question

When a player joins an existing family, especially a prominent one, there should be defined positions to step into: "a brother", "a sister", "a son", each placed somewhere specific in the family tree. The family's owner defines those positions and reviews the applications for them. At alpha start staff would leave this ungated; later, when players create families for their own tables, a family owner could accept OC applications into the slots they define.

Raised by TehomCD while approving the #3617 spec (2026-09-03). Not needed for alpha; captured so it is not lost.

## What exists today (verified against code, 2026-09-03)

- **Appable positions in a family tree** [BUILT & WIRED]: `Kinsperson.is_appable` (`src/world/roster/models/families.py:246`) marks a node an OC may claim at CG; `claim_appable_node` (`src/world/roster/services/kinship.py:402`) binds the new sheet to it at finalize, with slot constraints checked (`_check_slot_constraints`, `:384`).
- **Slot pools** [BUILT & WIRED]: `KinSlotPool` (`families.py:651`) mints a fresh node from a pool with remaining capacity (`mint_from_pool`, `kinship.py:347`); house templates mint a pool for a newly founded house (`HouseTemplate.starting_kin_slots`).
- **Deferred definition** [BUILT & WIRED]: `define_deferred` (`kinship.py:433`) fills in a position after the fact.
- **The CG picker** [BUILT & WIRED]: `KinSlotPicker` in `frontend/src/character-creation/components/LineageStage.tsx` lets a draft claim a node, mint from a pool, or defer; `FamilyViewSet` exposes `slots/` and `?has_open_positions=`.
- **Review of the application** [BUILT & WIRED, staff only]: the CG application (`DraftApplication`) is reviewed by staff; the set-aside house claim is reviewed by staff (`approve_house_claim`).
- After #3617: an Upbringing's claim path shows these positions for claimable families.

## What is absent

- **A family owner or steward** [ABSENT]: `Family` has no owner/steward field and no notion of who speaks for it; the house Organization has leadership ranks, but the family record itself does not (`grep owner|steward|head_of_family src/world/roster/models/families.py` returns nothing).
- **Owner-defined positions** [ABSENT]: appable nodes and pools are authored in admin by staff; there is no player surface for a family owner to define "a brother, here" as an open position.
- **Owner review** [ABSENT]: no application-to-a-slot object, and no path for a non-staff owner to accept or decline an OC into a position. Staff review of the whole CG application is the only gate.

## Design questions to settle before this is work

1. Who owns a family: a `Family` field, the rooted Organization's leadership, or the persona who founded it at CG.
2. Whether "open positions" are simply `is_appable` nodes the owner may toggle plus pools they may size, or need a richer position definition (relationship to a named anchor, constraints).
3. Whether slot applications ride the existing `DraftApplication` (owner as an additional reviewer) or a separate per-slot application the owner resolves before the staff review.
4. Gating: ungated at alpha start (staff-authored families, staff review) and how the owner review switches on later for player-created families.

Refs: #3617 (Upbringings; claim path), #2062 (kinship graph and slot mountain), #1884 (houses and house claims).



<<<ISSUE #3638>>> Feast days and realm holidays: the IC calendar's named days, tied to the gods and to each realm (split from #2762)
labels: feature, needs-design | assigned:  | opened 2026-09-04 | updated 2026-12-05

## Status on main, 2026-12-05

- Previously a feast day was only a weather date with no link to a god. Now `WorshipFeastDay` (`src/world/worship/models.py:188`) gives each worshipped being its own recurring feast days, kept apart from weather's `FeastDay`, and the god's Codex companion lists them (`src/world/worship/companion.py:118`).
- Previously a feast day changed nothing but the weather. Now a worship rite performed on its being's feast day pays double through `reward_multiplier_percent` (`src/world/worship/rite_services.py:112`, `src/world/worship/constants.py:66`).
- Previously only gods and weather had dated days. Now a house has its own dated day of remembrance, `OrganizationObservance` (`src/world/societies/houses/models.py:2114`, #4206); it carries no mechanic yet.
- Still not built: realm holidays, a link from a feast day to a realm, and any tiding, seeded event or social hook on the day. The questions about those stay open.

Split out of #2762 by Apostate on 2026-09-04: feast days and holidays are their own thing because they hang off the gods (#3298's catalog, `WorshippedBeing`) and off realm-specific holidays, not off the month rename. #2762 keeps only the month-name config table.

## What exists (verified against code, 2026-09-04)

| Surface | Role | Verdict | Evidence |
|---|---|---|---|
| `FeastDay` (`world/weather/models.py`) | a named IC date (`ic_month`, `ic_day`, `is_active`) that forces a special `WeatherType` (Eclipse, Moon Madness) | BUILT & WIRED, weather only | `world/weather/services.py:323-337` matches the current IC date from `game_clock` and returns the forced weather |
| `WorshippedBeing` (`world/worship/models.py:61`) | the gods and beings a character may worship | BUILT & WIRED (CG worship picks, declarations, worship secrets) | `world/character_creation/services.py:925-940` |
| Realm | the region a holiday belongs to | BUILT (starting areas / realms) | `world/character_creation` StartingArea, `Domain.area` |
| A feast day's link to a god or a realm | which being or realm a holiday honours | ABSENT | `FeastDay` has no FK beyond weather |
| Non-weather consequences of a feast day (Town Crier tidings, event-calendar seed, social or comfort hooks, worship rites on the day) | what a holiday does in play | ABSENT | no reader of `FeastDay` outside weather |

## Questions the spec must answer (needs-design)

1. ~~Does `FeastDay` grow the god and realm links (nullable FKs to `WorshippedBeing` and the realm), or does a new `Holiday` row own the calendar entry and point at `FeastDay` only for its weather effect?~~ [Answered as a new model: `WorshipFeastDay` (#3776) is a per-god row separate from weather's `FeastDay`, `src/world/worship/models.py:188`, and weather's model gained no keys. It links a god only; a realm link is not built.]
2. Which consequences ship first: a tiding on the day, a seeded event, ~~a worship rite bonus~~ [Built by #3777: a rite's reward doubles on the being's feast day, `FEAST_DAY_REWARD_MULTIPLIER_PERCENT` in `src/world/worship/constants.py:66`, applied at `src/world/worship/rite_services.py:112`.], a comfort or social hook?
3. Are realm holidays authored per realm by Apostate (content rows through the Authoring Workbench, per ADR-0238) with the gods' feast days derived from the worship catalog, or all authored by hand?
4. Sequencing with the gods themselves (#3298 miracle catalog is TehomCD's; the pantheon content is Apostate's): can holidays be authored before the pantheon is final?

Refs: #2762 (month names, proceeds without this), #3298, ADR-0238.




<<<ISSUE #3658>>> Postgres-tier tests with --parallel fail unreliably on two machines: diagnose (clone/locks/idmapper/memory) and make the worker heuristic cgroup-aware
labels: bug, tests, tooling, priority:later, needs-design | assigned:  | opened 2026-09-05 | updated 2026-09-05

## Problem

Postgres-tier tests run with `--parallel` fail unreliably on two different machines. On Dan's 16 GB laptop (4 GiB devcontainer cap, #3649) heavy runs OOM-kill the container and take the Claude session with them. TehomCD reports the same shape on a stronger machine: Postgres tests in parallel "always go down in flames", and several diagnosis attempts have not found the cause. That second data point matters: it says this is not only a memory-cap problem.

What is known today, from the code rather than from the failures:

- `arx test --parallel` derives its worker count from `/proc/meminfo` (VM-wide), not from the cgroup limit (`docs/devcontainer-setup.md` "Memory-aware test parallelism"; `src/cli/arx.py`). Inside a capped container that overestimates available memory by design, and the doc calls the resulting OOM "the intended failure mode".
- The parity tier reuses a pre-built test database with `--keepdb` (`tools/build_schema.py`, ADR-0083). Django's parallel runner clones the test database once per worker (`CREATE DATABASE ... TEMPLATE`); with a partitioned table, materialized views and composite FKs in the template, and `max_locks_per_transaction` already needing a bump for the chain's cumulative FK count (`.github/workflows/nightly-migration-replay.yml:30`), the clone step is a plausible place for lock or connection exhaustion that would look like random failures.
- The idmapper (SharedMemoryModel) is process-global; a parallel run forks workers after Django setup, so any identity-map state populated before the fork is shared by inheritance. Rolled-back mutations are known to survive in the cache (memory: idmapper rollback staleness).
- The local `db` container is limited to 1 GiB on Dan's machine and has `fsync` off; TehomCD's setup is different, which argues against a purely Postgres-tuning cause.

None of this is a diagnosis. The failure signatures from TehomCD's runs have not been captured in one place.

## Ask

A diagnosis first, then a fix. Steps that would settle it:

1. Collect the actual failure output from both machines (first error type, `Ran N tests`, worker count, Postgres log lines at the same timestamps) into this issue.
2. Reproduce with a fixed worker count (`--parallel 2`) to separate memory pressure from a correctness problem.
3. Check the template clone path: connection count and `max_locks_per_transaction` on the local `db` versus the CI container's bumped setting; whether every worker's clone carries the partition, matviews and composite FKs.
4. Make the worker-count heuristic read the cgroup's `memory.max` and `memory.current` when they exist (cheap, and removes the machine-specific half regardless of the rest).

Not critical for launch. Filed so it stops being tribal.

Related: #3649 (container limits), #3656 (the migrate-side cost on the same machines), ADR-0083, ADR-0008 (SharedMemoryModel).



<<<ISSUE #3770>>> Automate contest/event resolution (races, duels, tournaments, gladiatorial contests)
labels:  | assigned:  | opened 2026-09-11 | updated 2026-09-11

## Context

Arx 1 had a wide range of live event formats — races, duels, tournaments, gladiatorial
contests, and similar — but every one of them was resolved entirely by hand: bespoke GM
adjudication, zero mechanical automation. Building real automated mechanics for this class
of event is a core part of the motivation for Arx 2 existing at all.

This surfaced while designing the gods/pantheon worship system (in-progress brainstorm,
not yet its own issue): a tier-3 (rare, socially-demanding) worship rite was floated as a
Ceremony that wraps a hosted Event — e.g. a gladiatorial fight held in a god's honor, with
the officiant's own reward resolved via the Ceremony/Rites path (already designed) and
participants earning resonance for distinct beats via the existing Dramatic Moment system
(already built, just needs being-themed content). That design deliberately does NOT try to
build contest resolution itself — it stays a thin wrapper around whatever event is
happening — so this issue exists to track the underlying need separately.

## Scope

**Not scoped yet — this is a backlog placeholder, not a spec.** To be fleshed out later:

- What event formats to support first (races? duels? tournaments? gladiatorial contests?)
- How resolution actually works mechanically (rounds, checks, participant actions)
- How it plugs into the existing Events (`world/events`?) / Scenes / Ceremony chassis, since
  Ceremonies already optionally nest inside an Event
- How it interacts with Dramatic Moment tagging for participant rewards

## Why filed now

Noted explicitly so it's on record as a real, load-bearing future need rather than lost in
a design conversation — full spec deferred until it's picked up properly.


<<<ISSUE #3903>>> What a stranger hears: the rumor system reaching the character sheet
labels: feature | assigned:  | opened 2026-09-18 | updated 2026-09-18

The Reference Sheet (#3898) renders a "Heard of them" band where a stranger would otherwise see the character's goals and guidelines. The band is built, styled and correctly placed. It is passed nothing, because `CharacterSheetPage` hardcodes `rumor={null}`.

That was deliberate. Shipping a fabricated rumor would be worse than shipping none, and the question of what a rumor may say is not a wiring question.

**Apostate's ruling: this needs a more robust system around it. What a stranger hears must be mechanically determined, and that machinery does not exist yet.** So this is the rumor system interacting with sheets, as its own feature, not a loose end on the sheet.

## What exists to build on

- The gossip system is real: `GossipPanel` works the rumor mill at a social hub with seek / spread / quiet, over Level-1 secrets, each carrying regional `heat`.
- Secrets carry partial knowledge: a `KnownSecret` has a level, an author, a category and consequences, with unlocked layers rendering as "Unknown" (#1334).
- The sheet's goals and guidelines are the material a rumor would distort: `never_do`, `protect`, `fear`, the public enemy line and the character's goals, gated by `goals_visibility` (SELF / FRIENDS / PUBLIC).
- The sheet already renders the band and vanishes it when there is nothing — render-or-vanish, no empty-state card.

## What has to be decided, and is the point of the issue

- **Which material a rumor may draw from.** A guideline the character has set to SELF is the most interesting and the most private; a PUBLIC one is barely a rumor. Whether the tier gates what can be gossiped, or only who can read it directly, is the core question.
- **In whose words.** A rumor is not the character's own sentence repeated. Something has to garble, exaggerate or invert it, and that transformation is either authored, mechanical, or player-supplied via the existing gossip verbs.
- **How it is earned.** Whether a stranger opening a sheet sees whatever is currently hot in their region, whether they must have heard it in play, or whether the sheet shows only what the rumor mill has actually planted.
- **Whether it decays.** `heat` is already regional and already moves; a rumor on a sheet with no decay becomes a permanent line the subject cannot answer.

## Scope note

The sheet's side is one prop. Everything real here is the rumor system. When this lands, `CharacterSheetPage`'s `rumor={null}` becomes the read, and the band is already waiting for it.



<<<ISSUE #3982>>> Regiments per barony and vassal levies by social roll (house military, CK2 style)
labels: epic:combat, feature, needs-design | assigned:  | opened 2026-09-23 | updated 2026-09-23

## Ruling to design against

From ApostateCD, 2026-09-23, while designing the house builder (the Almanac): military strength is raised **per barony**, Crusader Kings style. Each barony a house holds personally (its demesne, wherever the barony lies, including baronies inside a vassal's county) fields its own regiment. When a liege calls its vassals to war, each **vassal brings a percentage of its forces**, and that percentage is decided by **social rolls between liege and vassal**, not by a flat obligation.

This is TehomCD's domain (combat, military, Soulfray). Filed so the ruling is not lost; the house builder deliberately leaves regiments and levies out of its own plates and only guarantees the per-barony rows they hang off. cc @TehomCD

## What exists (verified against code, 2026-09-23)

- `world.military.MilitaryUnit` [BUILT & WIRED]: `owner_org`, `commander`, `summoned_by`, `quality`, `strength`, `morale`, `individual_count`, properties and capabilities. Owned by an org, not tied to any land.
- `DomainGarrisonPost` (`world/societies/houses/models.py`) [BUILT & WIRED]: one unit posted to one `Domain`; `assign_garrison` / `relieve_garrison` gated by `can_administer_domain`; `effective_defenses(domain)` reads `Domain.defenses` plus `garrison_term(domain)`, a seam that returns 0 today (`houses.services.garrison_term`).
- `Domain` decorates one `Area` (1:1). With the Almanac, every barony is an Area with a Domain, so "one regiment per barony" has a row to hang on.
- `FealtyEdge` (vassal -> liege, `vassals_of(liege, recursive=True)`, `liege_chain_of`) [BUILT & WIRED]: the tree a levy call walks.
- `HouseStature.military_strength` (#3091) [BUILT]: already sums a house's units by quality (`UNIT_QUALITY_STATURE_MULTIPLIERS`); `STATURE_ALLY_FACTOR` counts allied strength one hop.
- `Battle` (#1592) [BUILT]: the engagement a raised host would fight.
- `perform_check` and the social-difficulty seam (`scenes/social_difficulty.py`, affection-derived difficulty) [BUILT]: what "social rolls with the vassal" would ride.

## What is absent

- A unit **raised from a barony**: `MilitaryUnit` has no FK to a `Domain`/barony; garrison posts link a unit to a domain after the fact, they do not raise one from it. Regiment size and quality per barony (population, prosperity, holdings) have no source.
- A **levy call**: no action or service walks `vassals_of` and asks each vassal for forces; no record of a call, a response, or the percentage brought.
- **Social-roll-determined contribution**: nothing maps a liege/vassal check result to a share of a vassal's forces; the Boon dials (#2540) are the nearest shape but target persons, not houses.
- A liege holding a barony inside a vassal's county (Seawatch inside Ardor, in the Almanac example) has no fealty edge for that barony; the barony's holder is the house, the county's holder is the vassal. A levy design has to decide whether that regiment answers the liege directly (it should, the liege owns it) without inventing an edge.

## Design questions

1. How a barony's regiment is sized and re-sized (population, prosperity, holdings, garrison posts), and whether it is a standing `MilitaryUnit` row or minted at the call.
2. The levy call as an action on the liege's org: who may issue it, how far down the tree it reaches, and how a vassal's response is recorded (a percentage, a refusal, a delay).
3. The social check: which CheckType, whose traits (the liege's persona against the vassal's head), what the affection/stature seams contribute, and how the result maps to a share.
4. Whether a vassal's own vassals answer the vassal's call or the liege's (CK2: the former).
5. What the Almanac shows read-only once this exists: a regiment line per barony under Lands, and a "when called" line per vassal under Realm.

Refs: #3091 (stature, military strength), #1592 (battles), #696 gap 5 (garrison posts), #2540 (Boon dials, the social-roll precedent).



<<<ISSUE #3984>>> Per-realm house trait shapes beyond a catalog pick (Progenitor, Founding Day, the Order, temple sponsorship)
labels: backend, needs-design | assigned:  | opened 2026-09-23 | updated 2026-12-05

## Status on main, 2026-12-05

- Previously the catalog model was `HouseAspectOption` and had no link to a god. Now it is `HouseCharterOption` (`src/world/societies/houses/models.py:1861`) and carries a nullable `being` foreign key (line 1892) from #4205 (PR #4216, merged 2026-10-10), so Umbros temple sponsorship and the Aythirmok totem are built.
- Previously the Umbros patron was an option row. Now a patron question draws its choices from the active public gods of one worship and stores the pick as `Organization.patron` (`src/world/societies/models.py:399`), from #5110 (PR #5111).
- Previously the Lycan Founding Day was listed as a dated fact on the trait row. Now `OrganizationObservance` (`src/world/societies/houses/models.py:2114`, #4206) holds a house's dated day of remembrance.
- Still not built: the Ariwn Progenitor link, the Ariwn house tradition, the Luxen Order pick, and the Aythirmok geas. The questions under "What needs deciding" stay open for those.

## Question

The Almanach de Catenys (#3983) lets staff pick a house's trait from the realm's `HouseCharterQuestion` [was `HouseAspectDefinition`] / `HouseCharterOption` [was `HouseAspectOption`] catalog (Inferna's Quiddity is the worked example). The 2026-09-22 rulings on per-realm house traits need shapes that catalog cannot hold, and this is a design question for a human, not asserted work:

- **Ariwn**: a vampire house's Progenitor (a `Kinsperson` link) plus a house tradition; ~~a Lycan clan's Founding Day (a dated fact)~~ [Built by #4206 (PR #4215) as `OrganizationObservance`, a house's own dated day of remembrance, `src/world/societies/houses/models.py:2114`. The Progenitor link and the house tradition are not built.]
- **Luxen**: the Order a house belongs to (a pick from another system: knightly orders, the Whispers' patrons, the Cumberward khati) plus the exile-or-gentry state (the state part shipped as `Organization.house_state`).
- ~~**Umbros**: temple sponsorship of a god (a pick from the pantheon, `WorshippedBeing`) with Proving kept.~~ [Built by #4205 (PR #4216) and reshaped by #5110 (PR #5111): a patron question's choices are the active public gods of a worship, and the pick is stored as `Organization.patron`, `src/world/societies/models.py:399`.]
- **Aythirmok**: Geas + ~~Totem~~ [The totem is built by #4205 (PR #4216): `HouseCharterOption.being` points a catalog option at a god or totem, `src/world/societies/houses/models.py:1892`. The geas is not a house trait: #4205 ruling 5 made it a personal Distinction, and no geas row exists in the code yet.] (catalog picks; may already fit).

Verified against code (2026-09-23): `HouseCharterOption` [was `HouseAspectOption`] (`src/world/societies/houses/models.py:1861`) carries name, description, `codex_entry` and order only; ~~no FK to `WorshippedBeing`~~ [PR #4216 added the nullable `being` foreign key, `src/world/societies/houses/models.py:1892`.], no FK to `Organization` or `Kinsperson`, and no date. Four data shapes are asked for, not one catalog: an authored pick, an other-system pick, a kinsperson link, and a dated fact.

## What needs deciding

1. Whether these become typed columns on a per-realm trait row (a `HouseTrait` with nullable `option` / `being` / `organization` / `kinsperson` / `date` and a `kind`), or four small models keyed off `Organization`.
2. Where the founder picks them at character creation (the House chapter's trait entries today render the catalog only).
3. The mechanics that hang off them (ruled deferred until every realm's trait is settled: likely a roll bonus for anyone brought up in the house).

## Why this is its own issue

The Almanach ships the catalog-shaped pick and the `house_state` column; the rest changes the trait model's shape for four realms at once and needs a ruling before code. Filed at PR time per the #3983 spec's "Deferred, verified against code" list.




<<<ISSUE #3985>>> Secret Identity distinction and the Hidden Heir: variants, a distinction-gated Vacancy, the claimant path
labels: backend, needs-design | assigned:  | opened 2026-09-23 | updated 2026-09-23

## Question

Ruled 2026-09-23 alongside the Almanach de Catenys (#3983): a **Secret Identity** distinction whose variants include the **Hidden Heir** of an exterminated house (mostly Luxen). The shape is two personas plus a kinship `Secret` (the true parentage edge carries `is_true=False` / `via_secret` on the public record), with the world allowed to believe the person dead. The Almanach shipped the data the ruling needs: `Kinsperson.believed_deceased`, `Persona.believed_deceased`, `Title.claimant_org` (the contested title's claimant, read-only in the ladder), and `Organization.house_state = extinct`.

Verified against code (2026-09-23): distinction variants and auto-minted Secrets are BUILT (`src/world/distinctions/models.py`, the variant and secret paths); a `Vacancy` gated on holding a distinction is ABSENT (`Vacancy` gates on Upbringing only, `src/world/societies/models.py`). So "the hidden heir's seat is appable only by someone taking the Secret Identity distinction" has no gate to hang on.

## What needs deciding

1. The distinction's variants and what each auto-mints (which Secret, which persona facts, whether the public persona is created at character creation or by staff).
2. Whether `Vacancy` gains a distinction gate (a nullable FK to the distinction, checked at application) or the hidden-heir slot is a Kin vacancy on the extinct house's family with a staff-only marker.
3. How the claimant path resolves in play: `Title.claimant_org` is written by staff today; the hidden heir surfacing should flip the title, and nothing does that yet.

## Why this is its own issue

Filed at PR time per the #3983 spec's "Deferred, verified against code" list: a new distinction plus a new gate on `Vacancy` is a separable system with a design call in it, not a fold-in.



<<<ISSUE #4025>>> CG: a character's callings, past and present, mapped to institutions, with secret and notorious histories and their distinctions
labels: frontend, needs-design | assigned:  | opened 2026-09-26 | updated 2026-09-26

## Product brief (maintainer, 2026-09-26; working notes, not yet a spec)

Character generation does not capture what a character has been doing with their life, and it should. It is a big part of a character. Not its own stage: a durable section, reached in more than one place, covering both **past** and **present** callings, mapped to existing on-grid institutions, with many distinctions attached.

### Worked example: the kitsune Whisper

- **Present:** she holds a job with a Whisper house. On grid she can work that job between her Covenant's business and attending Shroudwatch Academy, earning income and prestige.
- **Past:** she was an assassin for the Revanche. That history is **secret**, kept for a future reveal to her friends, and it carries **notoriety**: she has an alternate persona as a famous assassin.
- **Both** past and present give her bonuses on rolls that draw on that experience.

### What a calling can be

- **Past, present, or both.** A former calling is history; a current one is a job she can work on grid. Some callings are one and not the other.
- **Public or secret.** A past calling can be part of the character's secrets.
- **Known or notorious.** A calling can give her something she is known by now, or notoriety tied to another face (an alternate persona).
- **Mapped to an institution:** a noble house, the Whispers, the Revanche, an academy, a guild.
- **Priced, with distinctions:** life skills and bonuses from the work cost CG points like other distinctions; secret and notorious ones carry their own.
- **Mechanical earning:** a present calling seeds a starting job, so the character can earn money and prestige on grid.

This is where Service belongs: serving a house is a calling, independent of family (an orphan can be a knight sworn to a great house; see #4024, which leaves Service in Lineage until this lands).

## What exists today (verified against code, 2026-09-26)

| Piece | Status | Evidence |
|---|---|---|
| `CharacterSheet.vocation`, free text "will be FK later" | [BUILT, NOT WIRED]: the maintainer's intended seed for a starting job; CG never writes it, play never reads it | `src/world/character_sheets/models.py:608` |
| `currency.Profession` + `CharacterEmployment` (wage per AP, weekly AP reservation, chore check) | [BUILT & WIRED] for play; **no link to an organization and no prestige** today | `src/world/currency/models.py:662`, `:697` |
| Retainer `Vacancy` on an `Organization` (Service) | [BUILT & WIRED] in CG, inside Lineage | `societies.Vacancy.basis`, `lineage/ServicePanel.tsx` |
| `Organization` (houses, the Whispers, the Revanche, Shroudwatch Academy) | [BUILT & WIRED] | `src/world/societies/models.py:256`; Shroudwatch seeded by `ensure_shroudwatch_academy` |
| Secret distinctions (`CharacterDistinction.secret`, `Distinction.secret_by_default`) | [BUILT & WIRED] | `src/world/distinctions/models.py:253`, `:479` |
| Alternate personas (`Persona` type ESTABLISHED) | [BUILT & WIRED] in play; **CG creates none** | `src/world/scenes/constants.py:79`; no persona creation in `character_creation/services.py` |
| Chapter distinctions (`OfferChapter`, `ChapterOffers`) | [BUILT & WIRED]; a calling chapter would be a new value | `src/world/distinctions/constants.py:109` |

## Mechanics ruling (maintainer, 2026-09-26)

"Sphere bonuses" were the early name for what is now built as **Aspects** (confirmed by the maintainer 2026-09-26). An Aspect is a named, weighted, **overlapping** grouping of check types: the original examples were Intrigue (seduction and other social rolls, not stealth) and Spycraft (seduction and stealth, not other social rolls). The ruling for callings:

- **A past calling** (assassin training, a former job) is a distinction giving a **flat bonus to a kind of roll** associated with it.
- **A present calling** adds **development points toward related skills**, and may give a **slight bonus** to related rolls.
- **Stacking and weight over time** (maintainer, 2026-09-26): a past calling and a Path that touch the same rolls **both** apply. A past calling's bonus is flat and does not scale with level, while a Path's aspect bonus scales with class level, so the past matters most at the start and the Path takes centre stage as the character levels. Worked case: a former spy on Path of the Voice.
- **Skills are provisional.** The maintainer plans to revamp the skill list and specializations entirely. This design targets Aspects and check types, not named skills, so the revamp does not block it; only the present calling's development points name skills, and they wait on the revamp.

What that maps onto (verified 2026-09-26):

| Need | Status | Evidence |
|---|---|---|
| A distinction adding a flat bonus to rolls | [BUILT & WIRED] per single check type: `DistinctionEffect` on a roll `ModifierTarget`, which scopes to one `CheckType` | `ModifierTarget.target_check_type` is a OneToOne, `src/world/mechanics/models.py:182` |
| Grouping rolls into kinds | [BUILT & WIRED]: `CheckCategory` groups `CheckType`s | `src/world/checks/models.py:50` |
| A bonus to a whole **kind** of roll | [BUILT & WIRED] as **Aspects**: `Aspect` + `CheckTypeAspect` (check type to aspect, weighted, many-to-many, so groupings overlap); `PathAspect` weights per Path; every check adds `check weight x path weight x level` via `_calculate_aspect_bonus`. Only the character's **most recent Path** counts today; nothing else carries aspect weights | `src/world/classes/models.py:300`, `:332`; `src/world/checks/models.py:184`; `src/world/checks/services.py:827` |
| Aspect content | [BUILT, NOT WIRED] in the dev database: 10 aspects, only Arcana and Devotion map any check types (8 `CheckTypeAspect` rows), so Diplomacy, Martial, Shadow, Subterfuge, Warfare and the rest add nothing; production unverified | dev DB, 2026-09-26 |
| Path skill suggestions | [BUILT & WIRED] as display only; they grant nothing | `PathSkillSuggestion`, `src/world/skills/models.py:302` |
| Awarding development points to a skill | [BUILT & WIRED] as a service, called only by GM awards | `award_development_points`, `src/world/progression/services/awards.py:128`; caller `src/actions/definitions/gm_adjudication.py:370` |
| A recurring development source from a job | [ABSENT]: nothing awards development points on a schedule | no periodic caller |
| Distinction-driven development **rate** | [BUILT, NOT WIRED]: `_get_development_rate_modifier` is a stub returning 0 with a TODO | `src/world/progression/services/awards.py:89` |

## Questions for design

1. **Where it is asked:** which existing questions carry past and present callings (the Upbringing's questions, Path, the Actor's Sheet), and does a calling need a new chapter value for its distinctions?
2. **Institutions:** does a calling point at an `Organization`, and does a present one become a `CharacterEmployment` whose `Profession` gains an organization and a prestige payout?
3. **Secrets and notoriety:** does a secret past calling create a `Secret` at finalize, and does notoriety create an ESTABLISHED persona in CG (a first for CG)?
4. **Service:** does the retainer `Vacancy` choice move out of Lineage into this section?
5. **`vocation`:** replace the free-text field with the structured record, or keep it as the display line?
6. **Kinds of rolls:** settled toward Aspects: a calling carries aspect weights the way a Path does (a new calling-to-aspect link), and `_calculate_aspect_bonus` sums calling weights alongside the Path's. A past calling's weight is flat (ruled). Open: whether a present calling's weight scales with level like a Path's, or is flat like a past one.
7. **Development from a present calling** (waits on the skills revamp): a weekly award through `award_development_points` for the job's related skills, the stubbed development-rate modifier, or both?

Relates to #4024.



<<<ISSUE #4069>>> Epic: Arx 1 characters in the Arx 2 creator
labels: epic:arx1-translation | assigned: ApostateCD | opened 2026-09-29 | updated 2026-10-21

### Goal
Use Arx 1's most elaborate PCs and NPCs as a test of Arx 2 character creation: can
we build who each of them is, as a PC or an NPC, with everything that made them
unique expressed as authored distinctions or other creator choices that are priced
in character creation and that matter in play without depending on a GM to
remember them.

### The core problem
Arx 1 characters were often defined by things in their background with no system
behind them: secret identities, crimes they committed, connections to powerful
beings, favors owed to or by them, relics they carried. Some came up in play; many
mattered only if a GM chose to make them matter. In Arx 2 each of these should be:
1. expressible in character creation;
2. priced appropriately there;
3. settable by a player (for a PC) or a GM (for an NPC);
4. mechanically live in play, so it matters without a GM deciding it should.

### Unit of work: one character, two separate tracks
1. **Current form, loaded as an NPC.** Where a character still matters in Arx 2,
   rebuild them as they are now, in Arx 2 terms. This is a reinterpretation, not a
   port: a different nature, or far more powerful (e.g. a major NPC who ascended).
   The result goes into the database as an NPC on the NPC shelf, with all the data
   that supports it (sheet, distinctions, techniques, family and organization ties,
   relationships) and human-written description and backstory.
2. **Original form, a character-creation test.** Separately, test whether the
   character as they were in Arx 1 could be built by a player through Arx 2
   character creation. The character itself is not loaded. What it takes to make
   that build possible is: new distinctions and other authored creation data go
   into the database, and code gaps become issues, because the point is that a
   player can make a character like this.

Not every character needs both tracks; the dossier records which apply.

### Per-character dossier (private)
- Concept, drawn from the Arx 1 record. Stats and skills are set by judgment:
  Arx 1 stat values can be pulled from the archived database, but they were
  largely arbitrary and are a loose hint at most, never a target.
- Current form (where that track applies): the Arx 2 NPC and the data it needs.
- Original form: the path a player would take through creation, and where it
  fails.
- Trait table, filled for the original form (the current form reuses what
  applies): every quirk, background hook and secret, each ruled as one of
  - covered by an existing distinction or creator choice;
  - needs a new authored distinction;
  - needs a system that does not exist yet (public gap issue, generic);
  - magical ability or magical event, handed to the GM-rulings epic;
  - flavor only, no mechanical weight.
  Each non-flavor row also records whether it is priced in creation and what, if
  anything, makes it matter in play.

### Children
- #4070 Pilot: three characters end to end
- #4071 Distinction coverage sweep
- #4072 Background hooks: expressible, priced and live in play

Further children are filed as real gaps surface, never speculatively.

### Depends on
#4066 (ledger and dossier format) and #4068 (the skill), both under #4065.

### Privacy
Follows the privacy boundary in #4065: public issues never name an Arx 1 character, plot, player or record, never quote Arx 1 text, and never name the private content repo. Dossiers and the ledger live in the private content repo.




<<<ISSUE #4070>>> Arx 1 characters: pilot three characters end to end
labels: epic:arx1-translation | assigned: ApostateCD | opened 2026-09-29 | updated 2026-10-21

Part of #4069. Follows the privacy boundary in #4065.

Three hand-picked characters of deliberately different shapes: one heavily
magical, one mundane political or noble, one major NPC whose Arx 2 form is far
above a starting character. Each goes through the #4068 skill on both tracks from #4069
where they apply: the original form tested through character creation (with the
enabling distinctions and data authored), and the current form finished as an
NPC-shelf character. A blocked track is documented, not skipped. Outputs: the three dossiers (private), any
generic gap issues (public), and changes to the skill or dossier format the pilot
exposed.

Known question for this pilot to answer rather than assume: whether the creator
and its budgets can produce a character far above starting-PC power, and if not,
what the route is.




<<<ISSUE #4072>>> Arx 1 characters: background hooks expressible, priced and live in play
labels: epic:arx1-translation | assigned: ApostateCD | opened 2026-09-29 | updated 2026-12-05

## Status on main, 2026-12-05

- Previously the sweep had no record of what Arx 2 already holds for these hook kinds. Now keepsake grants exist: `DistinctionItemGrant` (`src/world/items/models.py:3261`) puts a template item in a character's hands at character creation finalize through `apply_item_grants` (`src/world/items/services/narrative_grants.py:63`), so a significant relic has a home.
- Previously a secret identity or a past crime had no stated home. Now a distinction with `secret_by_default` (`src/world/distinctions/models.py:237`) mints a Secret when taken and drops off the public distinctions list, so those two kinds have a home.
- Previously a favor owed had no stated home. Now `OrganizationObligation` (`src/world/societies/models.py:3837`) records a personal debt from a character to an organization, but its only origin today is `academy_entrance` (`src/world/societies/constants.py:372`), so it serves the favor owed kind for that one case only.
- Previously #4071 was a separate issue. Now it is folded into this one as the first section below, and #4071 is closed.

## From #4071: distinction coverage sweep

Part of #4069. Follows the privacy boundary in #4065.

Run the original-form trait table (without full authoring) over the top-ranked characters from
#4067. Report, grouped generically and with counts only in public, which kinds of
trait have no authored distinction, which need a system, and which are well
covered. Humans author the new distinctions in the Distinction Builder; that is
database work, not issues.

## Background hooks (the original text of this issue)

Part of #4069. Follows the privacy boundary in #4065.

Catalogue the recurring kinds of non-magical background hook from the dossiers
(secret identity, past crime, connection to a powerful being, favor owed or held,
significant relic, and whatever else surfaces). For each kind, verify against code
and record:
- how it is expressed in Arx 2 today, if at all;
- whether and how it is priced in character creation;
- whether a player and a GM can each set it;
- what makes it matter in play automatically (a check modifier, a consequence, a
  story beat, a trigger), or that nothing does.
Each kind that fails one of these becomes a scoped issue of its own. This is the
issue most likely to produce design work, so its output is a ruling table for
review, not code.



<<<ISSUE #4082>>> Crown vote page: the web face of the underworld's crown bid and vote
labels: needs-design | assigned:  | opened 2026-09-29 | updated 2026-09-29

## Why its own issue

#4061 built the crown vote's mechanics and its first surfaces: two actions, the telnet `crown` command, and a read API (`GET /api/societies/crown/<city_id>/`: the sitting crown, the open bid without its tally, the last closed bid's tally, the viewer's own vote and weight, `may_call`). The web is the primary face of the game, and a month-long weighted vote with bribery campaigns deserves a real page rather than a telnet command; that page is a design of its own (where it lives, what a voter sees while the tally is hidden, what a crimelord sees when they may call), so it is filed separately rather than tacked onto the mechanics PR.

## What it needs (maintainer rulings, 2026-09-29)

- The tally is hidden until the close; a voter sees only their own vote and weight.
- Votes are changeable until the close.
- NPCs vote only when staff puppet them.
- A term is three IC years; a later majority may call the ouster during it.

## Anchors

- API: `src/world/societies/crown_views.py` (`CrownPageSerializer`); actions `call_crown_vote`, `cast_crown_vote` (`src/actions/definitions/crown.py`).
- Design rules: `docs/roadmap/design-tenets.md`; the CG folio and sheet design systems for the visual language.

Relates to #4061 and #4081.



<<<ISSUE #4113>>> Sheet sharing: show a private part of my sheet to one chosen reader (a per-viewer grant, not a tier)
labels: needs-design | assigned:  | opened 2026-10-02 | updated 2026-10-02

A design question, not scoped work. Raised by ApostateCD while reviewing #4107 (#4106), where a per-goal secret flag turned out to be the wrong shape:

> What we want is for a player to have the option to share parts of their sheet OOCly with someone that they think should see it, whether this is their GM at the table they are on that really needs to have access to it to GM, or a character that has a tight bond with theirs and they want to show some proof mechanically of what they have been RPing about. So it's not really a 'share goals' so much as, 'I want to be able to show private parts of my sheet, and maybe just this part, or that part, but not this part', which is probably a different shape than what we are thinking about.

## What exists today (verified against code, 2026-10-02)

- **Per-section tiers** (`SheetVisibility` SELF / FRIENDS / PUBLIC, #1271): `stats_visibility`, `skills_visibility`, `magic_visibility` on `CharacterSheet`, plus `standing_visibility` (#3906, the only FRIENDS default). The serializer gates each section through `_section_visible(access, tier)` (`world/character_sheets/serializers.py`). **No write endpoint and no frontend control sets any of them** (grep `stats_visibility` outside tests, models and the serializer: nothing); they are set only by tests and the admin. `goals_visibility` was removed in #4106 for that reason. `[BUILT, NOT WIRED]` as a player feature.
- **FRIENDS** resolves through `PlayerAllowList` (`world/relationships`), an account-level allow list: one list for every FRIENDS section, no per-section or per-reader choice.
- **The owner/staff gate** (`_viewer_is_privileged`): owner or `is_staff`. There is no assigned-GM read of a sheet; the enemy row's docstring says "assigned GM" but the code gates on `privileged`. A GM is an account with a `GMProfile` (#2004, `is_gm` on the user payload) and a table is a `DuranceCohort` / scene; neither grants sheet access.
- **Goals** are the owner's and staff's only (#4106). The three actor's-sheet answers (`never_do` / `protect` / `fear`) read from the presented face's profile with no tier at all.
- **Journals**: `GoalJournal.is_public` is the one existing "I choose to publish this" surface, per entry, about a goal.

## The question

The ruling describes a **grant**: a player chooses a reader (an account, or a character of theirs) and a part of the sheet (goals, stats, skills, magic, the actor's-sheet answers, standing, ...), and that reader sees that part until the grant is withdrawn. Open points for the design:

1. Reader identity: an account (OOC, the GM) or a character (IC-adjacent, the bonded PC), or both. The GM case is OOC by nature; the bond case is a player showing "proof mechanically of what they have been RPing about".
2. Granularity: per section, like the tiers, or finer (one goal, one skill).
3. What the existing tiers become: if a grant model lands, the SELF/FRIENDS/PUBLIC tiers and `PlayerAllowList` are either the public-facing half of the same system or a surface to retire; they are unwired today, so the cost of retiring them is one migration.
4. Whether a table (the GM's cohort or scene) implies a grant automatically for its GM, or the player always grants by hand.
5. Where it lives on the page: a "Show to..." door on each private band, with a list of who can see what.

Not in scope here: anything that changes what a stranger sees by default (everything stays private by default).



<<<ISSUE #4119>>> Moderation on the web client: boot is undone by reconnect and bans are never checked
labels: backend, frontend, needs-design | assigned:  | opened 2026-10-02 | updated 2026-12-25

A design question, not scoped work: staff have two commands for removing a player, `boot` and `ban`, and neither holds against a player on the web client. Found while fixing `/quit` (#4116); read from the code, not reproduced against a live server.

## What exists

| Surface | Role | State | Evidence |
|---|---|---|---|
| `boot` (Evennia `CmdBoot`) | Staff end an account's live sessions now. No lasting effect: the player may log straight back in. Used for a stuck session, to force a fresh login after a permission change, to get someone out of a scene, and as the second half of a ban. | Built, in the command set; **undone on the web** | In `CharacterCmdSet` through `super().at_cmdset_creation()` (`src/commands/default_cmdsets.py:211`; Evennia `cmdset_character.py:60`). It calls `disconnect_session_from_account(session)` with **no reason** (Evennia `commands/default/admin.py:106`). The close reaches the browser as a plain 1000, and `useGameSocket.ts`'s close handler reconnects every close it cannot classify, one second later (#4007). |
| `ban` / `unban` (Evennia `CmdBan`, `CmdUnban`) | Staff refuse future logins for an account name or an IP range. Does not disconnect a session that is already connected, which is why it is normally followed by `boot`. | Built, in the command set; **not consulted on the web** | The ban list (`ServerConfig` `server_bans`) is read only by `Account.is_banned`, called from `Account.authenticate` and `Account.create` (Evennia `accounts/accounts.py:737`, `:1065`): the telnet username/password path. Web sign-in goes through Django's backends (`AUTHENTICATION_BACKENDS`, `src/server/conf/settings.py:371`) and `ArxAccountAdapter`, which has no ban check. The websocket then signs in from the session cookie (`ServerSessionHandler.portal_connect`, `login(sess, account, force=True)`) with no check either. |
| A web-side way to suspend an account | Would let staff keep a web player out, which nothing does today | Absent | No suspend, deactivate or ban surface in `src/` outside the two Evennia commands. |

The `/quit` fix (#4115) added the mechanism a deliberate server close needs: the server gives the disconnect a short reason, the Portal sends it on the close frame, and the client matches it (`SERVER_QUIT_CLOSE_REASONS`, pinned by `src/web/tests/test_quit_close_reason_parity.py`). `tools/agents/server-close-intent-reviewer.md` names `boot` as the open case.

## Questions

1. **What is `boot` for here?** If it stays "out, now, and you may come back", the change is small: give the disconnect a reason, and have the client leave the world and show the staff message instead of reconnecting. If staff expect it to keep someone out for a while, that is a different tool.
2. **What does a booted player see?** The Hall with the staff message, or the sign-in page.
3. **What keeps a player out on the web?** Options include honouring the existing ban list at web sign-in and at websocket sign-in, or a suspension on the account itself (Django's `is_active`, which web sign-in respects and the websocket's cookie sign-in does not check). Whichever it is has to end live sessions too, since a ban alone leaves the current one running.
4. **Should removal reach the REST API?** A booted or banned player's browser still holds a signed-in session for every `/api/` endpoint.
5. **Where do staff do this?** Today it is two typed commands. The web client is the game; a staff surface on the account may be the better home.

## Out of scope

Rate limiting, IP reputation, and anything about the content of moderation policy.


--- comment 2026-12-25 by TehomCD
#5755 is merged and settles questions 1 to 4. It is not on the live game yet.

1. **What `boot` is for:** out, now, and the player may come back. The server gives the web client a reason, and the web client no longer reconnects.
2. **What a booted player sees:** the web client leaves the game screen and shows what staff wrote.
3. **What keeps a player out:** the ban list that `ban` writes. Web sign-in and the game websocket both check it, and a ban ends the sessions that are open.
4. **The REST API:** requests from a banned account count as signed out until `unban`. A booted player stays signed in to the website.

Only question 5 is open: whether staff should also be able to do this from a page, and not only with the typed commands. That is a decision for the maintainers.



<<<ISSUE #4243>>> Organizational income and debit streams: the noble ledger by barony, vassal and trade taxes, goods, overhead, debts; a crime ledger of its own
labels: needs-design | assigned:  | opened 2026-10-11 | updated 2026-10-11

## Why

A house's income should read as a ledger: the income of each barony it controls, plus vassal taxes, plus trade taxes, plus raw materials produced and sold, less overhead and debts. A crime family's books run on different fictions (kick-up, protection, fencing) and need their own treatment. The Almanach (#4239) will show Books on the house, domain and crime pages, and ApostateCD wants what it shows to be solid. Ruled in chat on 2026-10-11: one issue for every organizational income and debit stream, separate from #4239, which reads whatever this settles.

## The ledger, as ruled

Noble income is an aggregate:

- income from each barony the house controls
- vassal taxes
- trade taxes
- raw materials produced and sold

less

- overhead
- debts

Crime families get their own pass within this issue; their streams are not the noble ledger with the names changed.

## Where the code stands (verified against main, 2026-10-11)

| ledger line | in the code | standing |
|---|---|---|
| income per barony | land yields at the lowest controlled rung (`world/societies/territory.py`): one TERRITORY stream per controlled Domain or Turf, gross recomputed from land units and prosperity or grip; each DomainHolding has its own stream with a catalog `base_gross` | built |
| vassal taxes | `swear_fealty` mints an `OrgObligation` (percent of declared income, vassal to liege), settled treasury to treasury by `settle_obligations` against unsettled `IncomeDeclaration` rows | built |
| trade taxes | `Levy` of kind TAX: the Domain owner's cut of every business on the rungs below; a market square host's cut per sale (`items/market`). No tariffs or tolls on goods moving between domains | partial |
| raw materials sold | a holding yields coppers directly (flat gross per cycle). Nothing is produced as goods, nothing is sold into the materials market | abstract |
| overhead | Building weekly upkeep with arrears and decay (`buildings/models.py`); `EdictKind.weekly_upkeep_coppers`. MilitaryUnit has no upkeep; the household draws no wages | partial |
| debts | `DebtInstrument`: principal, monthly interest to arrears, serviced by withholding at the income source (`_weekly_debt_service`); `diverting` is the cheat and the story hook | built |
| crime | CRIME_KICKUP streams; `Levy` of kind PROTECTION taken by the Turf holder; graft leak on collection (1 to 75 percent); fence sales in the market | built, separate fictions |

Two mechanics frame all of it and are rulings, not gaps: income never lands passively (each stream pools into `uncollected_pool` until an active collection run whose graded outcome decides how much arrives, ADR-0081), and every stream belongs to an Organization and points at its Area, so the per-barony roll-up is derivable from rows that exist.

## Gaps this issue decides

- Upkeep for soldiers and the household (the largest missing overhead). The military side is TehomCD's; agree the seam with him before adding a cost to a unit.
- Whether holdings produce goods into the materials market or stay coppers.
- Tariffs or tolls, if trade tax is to mean more than the business levy.
- The crime family's ledger: kick-up, protection, fencing, bribes, and what a gang owes the family above it.
- The read shape: a ledger per organization (gross by source, obligations in, obligations out, upkeep, debt service, net) and a per-barony view, for #4239 and the org API to consume.

## Relation to #4239

The Almanach shows Books on the house, domain and crime pages as a read of whatever this issue settles. Until then those rows show income per week, uncollected and treasury, which exist today.



<<<ISSUE #4340>>> Past lives found in fragments over real play, with a known past self invocable for a small check bonus
labels: feature, needs-design | assigned:  | opened 2026-10-13 | updated 2026-12-09

## Status on 2026-12-09

The Related lines below were brought up to date. #4333 is closed, and its parts 6 and 7 were dropped, so the `Answer.mystery` field and the ritual closing rite this issue builds on do not exist. Previously #4331 was open, so clues from clue pools and ceremony leaks were held but never resolved. Now PR #4332 has merged and they are granted. The rest of this issue is unchanged.

## Related

- #4333 Favor with beings (the answer engine this issue uses: pledge, favor, invocation, authored answers, and the Vision glossary amendment). Its parts 1 to 5 merged through PRs #4367, #4383, #4419, #4446 and others. The issue was closed on 2026-10-21. Its part 6 (a magic `Ritual` as a closing rite) and part 7 (an answer linked to a Mystery, `Answer.mystery`) were never built and were dropped by owner decision on 2026-10-21. `Answer` exists (`world/worship/models.py:2080`) and belongs to a being only.
- #3619 Mysteries (the question "Who was I" is a personal Mystery; progress is held clues). Open.
- #2062 Kinship graph (closed): `Soul` and `SoulIncarnation` already store a hidden chain of lives.
- #4025 CG callings, past and present (open): adjacent; a calling is not a past life, but both describe what the character was before.
- #3675 Distinctions stage retired (closed): removed the only creator of `Reincarnation`.
- #4331 Clues from clue pools and ceremony leaks are held but never resolved. PR #4332 finished it on 2026-10-14, and the issue is closed. Any fragment source that goes through those paths can rely on it.
- #4326 and #4328 (merged 2026-10-13): research projects now finish; a clue found through a vision or as a mission target now grants its target.
- #4073, #4077 (open): the parent epic and the content-loop ruling this belongs under.

## The feature

A character can have a past life. Staff author that past life once, as a hidden record, and attach its fragments to sources in the world. The player works toward it over weeks through a pledge (#4333), a finished research project, handling an item tied to the past life, or visiting a place. Each success returns one fragment, delivered as a vision. When the last fragment is delivered the past life becomes visible: it appears on the sheet, in the kin tree, and in the codex entries about that life. Knowing a past life gives story and knowledge, never levels. While the question is open, a character who knows at least one fragment can invoke the past self for a small bonus on one check, and the player writes how it shows.

It is mostly authoring on top of existing systems. The one new piece is the fragment: an authored vision that a successful pledge close, research step, item or search delivers. It is the same authored answer #4333 introduces, keyed to a Mystery instead of a being.

## The experience (PRD)

All names below are invented identifiers. Every piece of narrative text is a slot filled by authored content (staff-written, or written by the player), not by this issue.

Example: Perrin Sallowby is a player character. Staff approved his sheet with a hidden past life: Ottoline Reck, who kept the toll lamp on the Wren Bridge.

### Player seat

1. Perrin sees a Past life card with four empty slots. The card does not say where fragments are. Each slot fills in the order the fragments are found, not in story order.
2. He completes a pledge at the Lamplighters' shrine over several game days (a #4333 pledge, closed with the being's rite). On a Success at the close, a fragment arrives as a vision in the standard vision frame. Its text is [staff-authored vision text for this fragment]. On earlier days nothing is delivered.
3. A week later he picks up an item from a pawnbroker. The item's template has an `ItemClueTrigger`, so acquiring it delivers a second fragment: [staff-authored fragment text].
4. On a Perception check he invokes the past self. The check's breakdown shows a "+1 Ottoline" line. He types an optional line into the `player_line` box (player-written). Favor with that past self is not spent.
5. After the fourth fragment the life is no longer hidden. His sheet shows "Past life: Ottoline Reck", the codex entries about her are added to his codex, and the card closes with the last fragment, which covers how that life ended [staff-authored vision text].
6. A failed pledge close delivers a text-only answer (silence, unease or a small cost). It never delivers a fragment. A fragment is a fact, so it only comes from a successful check or technique.

### Staff or GM seat

1. At approval, or later, staff open the Past Life builder for Perrin's character. One page writes the past self (a kin-graph person), the soul chain, the hidden record that gates it, and the fragments. For each fragment the author picks where it can be found: a pledge answer for a named being, a research clue at a lab, an item, a room, or a mission. The page shows what is already attached to each source, so two fragments are not attached to the same item by accident.
2. The author can make two characters share one soul chain, and mark a fragment as shared so each gets their own version of the same fragment (this is the "Seen together" feature, E8).
3. A table GM can author the life for their own player's character if they are SENIOR, with the same page scoped to that character. Lore invention gates higher than mechanics, so a lower-level GM cannot.
4. Afterward the author sees which fragments each holder has found, and can retire a fragment or add one. Nothing is written on demand. A player cannot ask staff for the next fragment.

### Onlooker seat

1. A character in the same room when a fragment is delivered sees the answer's `onlooker_line` [staff-authored public line]. They do not see the fragment text.
2. Until the life is public record, nobody sees it on his sheet. If the life is marked public record (for example because Ottoline was a known figure), anyone who can see kin sees "Past life: Ottoline Reck" through the same relationship label the kin tree already uses, and kin of hers see the link.
3. A character who shares the soul chain sees nothing of Perrin's fragments. They get their own.

### What each seat must be able to do

- Player: see the Past life card fill as fragments are found.
- Author: write a life once, attach it to sources, and have it deliver over weeks.
- Onlooker: see that something happened to the character, without seeing what.

## How it composes with #4333 and the other features

- **Answer rows keyed to a Mystery.** #4333 slice 7 adds `Answer.mystery`. Fragments are those rows. No fragment model is added here. The five-part answer shape (`delay_text`, `answer_text`, `fact_text` with `fact_clue`, `cost_text` with `cost_pool`, `follow_up_text` with `follow_up_clue`) carries over: the fact is the fragment's name or deed, and the follow-up points to where the next fragment can be found.
- **The closing rite and the pledge.** A character can take a pledge to recover the past life (a pledge whose deeds are the resonances that life favored), which gives the fragment its time gate and its favor, as #4333 designs. The closing rite is #4333's slice 6 (a magic `Ritual` as a closing rite) when the pledge is hedge magic rather than worship.
- **Invocation.** Invoking the past self is #4333's invocation, not a new bonus. Spec decision below: the past self is an invocable source.
- **Steward.** #4333's steward feature (a table GM answers for a being they wrote) covers a table GM writing a player's life.
- **Items and clues.** Fragments reach the character through `ItemClueTrigger`, `RoomClue`, `ClueTrigger`, research and mission clues. Those exist. The item that grants a repeatable effect or clue (E7) is the carrier for a fragment someone holds.
- **Shared fragments** are E8. **A being from that life responding** is E3. **Doubles** (a power carried over from that life) are an E6 outcome: a Minor Gift or technique the reveal makes learnable, never a level.

## What exists (verified ledger)

Checked on `origin/main` at `5c122aae6` (2026-10-13). Labels follow `verify-against-code`.

| Surface | Role (what it lets someone express) | Verdict | Evidence |
|---|---|---|---|
| `Soul`, `SoulIncarnation` | A soul with an ordered chain of lives; each membership can sit behind a `Secret`, so the viewer sees only lives they know; `is_true=False` models a falsely believed past life | BUILT & WIRED (read; writers are staff-only) | `src/world/roster/models/families.py:598,618`; read by `incarnation_chain_of` `src/world/roster/services/kinship.py:568`, shown at `src/commands/account/sheet_sections.py:651` (telnet sheet line) and as the PAST/LATER_INCARNATION relationship label `kinship.py:684`; writer `record_incarnation` `kinship.py:256` (also mints the hidden Secret from `secret_content`), called only by seeds `src/world/seeds/kinship.py:80-81` and the admin `src/world/roster/admin.py:521` |
| `fact_visible` | The per-viewer test that hides a membership until its secret is known | BUILT & WIRED | `kinship.py:88` |
| `Kinsperson` (a person node, optionally bound to a sheet) | A past self as a node in the kin graph | BUILT & WIRED | `families.py:145`; `create_person` `kinship.py:106` |
| `ProfileBeginnings` source `PAST_LIFE` (#3775 per the code) | A remembered former life adds that origin's codex entries | BUILT & WIRED, admin only | `src/world/character_sheets/models.py:296`, `types.py:784`; written from the Profile admin, no in-play writer |
| `Reincarnation` (Atavism gift) | Intended: record which past life an Atavism gift manifests | BUILT, NOT WIRED | `src/world/magic/models/reincarnation.py:9`; only `magic/admin.py:1222` and tests touch it; its docstring says it is created at finalization for the Old Soul distinction, which #3675 removed; no Atavism gift exists in seeds (grep: docstrings only); its own docstring anticipates being replaced by a shared past-life model, which `SoulIncarnation` now is |
| Clue to a Secret, automatic grant | A fragment can hand over the secret that reveals the life | BUILT & WIRED | `ClueTargetKind.SECRET` `src/world/clues/constants.py:16`; `_grant_secret_target` `src/world/clues/services.py:274` via `grant_clue_target` `:165`; `grant_secret_knowledge` `src/world/secrets/services.py:226` |
| Clue to a Codex entry | A fragment as lore the character now holds | BUILT & WIRED | `clues/services.py:244` |
| `ItemClueTrigger` | Holding an item of a kind hands over a clue (the code comment describes it as acquiring an item the character's past-life soul is tied to) | BUILT & WIRED, keyed to the item template, so any instance of that kind fires it | `src/world/clues/models.py:397`; fired from `src/flows/service_functions/inventory.py:285` |
| `RoomClue`, `ClueTrigger`, `search_room` | A fragment found by searching or entering a place | BUILT & WIRED | `clues/models.py:273,337`; `clues/services.py:359,430` |
| Research projects | A held RESEARCH clue opens a real-time project; success grants the target to every contributor | BUILT & WIRED since #4326: the cron scan now resolves funded and lapsed single-threshold projects (the earlier analysis called this not wired; that is fixed) | `src/world/clues/research.py:46,126`; `src/world/projects/services.py:536,601`; opened by action `src/actions/definitions/investigation.py:141` (needs a lab room; no dedicated web page found) |
| Mission and Secret clue grants | A clue found through a vision or as a mission target now grants its target | BUILT & WIRED since #4328 | `clues/services.py:186,190`; `src/world/worship/prayer_services.py:209` |
| One entry point for finding a clue | Any surface that finds a clue acquires and grants the same way | ABSENT on main: PR #4332 is open and no `find_clue` symbol exists. Callers that hold a clue without granting it remain, per #4331 (clue pool draws `src/world/tasking/services.py:328`, ceremony leaks `src/world/ceremonies/leak.py:129`) | `git grep find_clue origin/main` returns nothing |
| `send_vision` | Delivers a being's prose in the vision treatment and hands a clue | BUILT & WIRED, staff only; spends 10 from the being's pool; a vision's clue must be a Codex target | `prayer_services.py:223`, guard `:254` |
| Vision treatment on web and telnet | The one look reserved for visions | BUILT & WIRED | per #4333 ledger (`visionStyle.ts`, `narrative/services.py:363`) |
| The Past life question and progress toward it | A tracked question whose progress the player can see | ABSENT, planned | #3619 |
| Authored answer per tier, keyed to a Mystery | The fragment as a scene | ABSENT, planned | #4333 slices 3 and 7 |
| Invocation of a favored source | The small bonus | ABSENT, planned | #4333 slice 1 |
| Automatic `ProfileBeginnings` write when a life is fully known | The codex entries about the life arrive with the reveal | ABSENT | no writer outside admin |
| Admin builder pattern | A custom admin page writing several models with context | BUILT & WIRED (pattern) | `src/web/admin/upbringing_builder/views.py`, `distinction_builder/views.py`, `soulfray_builder/views.py`; routes `src/web/admin/urls.py:201` |

### Surfaces this change removes or strands

| Removed / stranded | Traced intent | What breaks if it goes |
|---|---|---|
| `Reincarnation` (proposed for retirement, see direction 6) | Recorded which past life an Atavism gift manifested; created for the retired Old Soul distinction; docstring planned its own replacement by a shared past-life model | Admin loses a page; `magic/tests/test_models.py` loses its model tests. No play path reads it. The one thing it expressed that `SoulIncarnation` does not is "this gift is the past life showing through"; that becomes a Minor Gift or technique the reveal makes learnable (E6). Data disposition: believed empty in production (no creator since #3675); this is a claim to check against production before the migration, not assume from a dev database |

## Direction to settle in the spec

1. **Fragments are `Answer` rows keyed to a Mystery.** Do not add a fragment model. #4333's `Answer` already has the five parts, the fact clue (refused on a failing tier), the cost pool and the follow-up clue.
2. **The reveal is a Secret clue.** The last fragment's clue targets the hidden record's `Secret`, which flips `fact_visible` and shows the life on the sheet and in the kin tree. Earlier fragments target Codex entries about the life. This needs no new reveal mechanism.
3. **A past self is an invocable source.** Recommend the past self is a `WorshippedBeing` row of a "former self" kind, which #4333 already allows for "the dead of a family", so invocation, favor bands and the weekly use limit apply unchanged. The spec confirms the row's required fields do not force deity-shaped content, and that `DevotionStanding.favor` stands for how well the character remembers.
4. **Delivery must not charge a worship pool.** `send_vision` spends 10 from the being's resonance pool and refuses on an empty pool (`prayer_services.py:223`). A past self has no worshippers to fill a pool. The spec decides with #4333's author: either fragments deliver in the vision treatment without a pool charge, or the pool charge is waived for a former-self being. Do not hand-fund pools.
5. **Cap and time gate.** One fragment per past life per game week regardless of source (example numbers throughout), so a character cannot clear the life in one evening by stacking a pledge close, a research project and an item. Each source keeps its own real-time gate.
6. **Retire `Reincarnation`.** Declare ADR-0237 disposition in the PR (restructure not needed, deliberate discard not needed, "empty in production" to be checked against production first), and migrate nothing. Do not grow both models.
7. **Writer for the Beginnings row.** When a life's last fragment lands and staff have authored a Beginnings for it, a service writes the `PAST_LIFE` row, which already grants the origin's codex entries. If no Beginnings is authored, nothing happens. Authored content never blocks building; tests seed their own rows.
8. **Who may author.** Staff at approval or later; a SENIOR table GM for their own player's character only. A past life shared by two characters is staff-authored.
9. **No power from remembering.** Knowing a life grants lore, a secret and a small invocation. A double (a gift carried over) is delivered by the E6 mechanism and priced by it. Levels still come only from Legend.
10. **Telnet parity.** The sheet already prints "Past life". Fragments arrive as VISIONS messages in the reserved colour. A status command (name not yet chosen) reads the Mystery.

## Spec requirement

The spec starts from one real worked example of this experience, supplied by the project owner and re-cast with invented names and details, as #4333 did with its walkthroughs. It must not quote or cite the source.

The spec includes:

1. A high-fidelity demo with three seats switchable on one page: the player (card, fragment scene, sheet reveal, invocation control), the staff or table-GM author (the Past Life builder and the "who has found what" view), and the onlooker (trace line, kin label once public).
2. Mockups of the actual Django admin authoring forms, at the fidelity of #4333's demo:
   - **Past Life builder** (custom page, `web/admin/<builder>/views.py`, routes beside `_upbringing_builder/`, templates that link `admin/css/forms.css` themselves): writes the past self, the soul chain and membership, the hidden record, the fragment answers and clues together, and shows while typing which soul chains already exist, which characters share one, which items, rooms and labs already carry a fragment, the codex entries available to attach, and each fragment's gate and weekly cap. Several models change together and the author needs context from others, so this must be a custom page.
   - Stock change forms elsewhere (the former-self being, the optional Beginnings), with a read-only context fieldset only where it helps.
3. Tests seed their own rows. The cron-driven paths (research, pledge lapse) are exercised through the real scan.





<<<ISSUE #4342>>> Rite outcomes: one authored line per offering, plus lasting effects on the performers, an item or the room
labels: feature, needs-design | assigned:  | opened 2026-10-13 | updated 2026-12-09

## Status on 2026-12-09

The Related lines below were brought up to date. #4333 is closed. Its part 6 was dropped, so a magic `Ritual` cannot own an `Answer`; a being is still the only owner. #3771 shipped a room's resonance charge. A rite's lasting effect on a place must build on that charge. #4329 has merged. The rest of this issue is unchanged.

## Related

- #4333 Favor with beings (authored answers with one staff-authored line per sacrificed item, delivered as a vision). Parts 1 to 5 merged and the issue was closed on 2026-10-21; `Answer`, `AnswerSacrificeLine` and `deliver_answer` exist (`world/worship/models.py:2080`, `world/worship/answer_services.py:319`). Its part 6, a magic `Ritual` as a closing rite, was never built and was dropped by owner decision on 2026-10-21. This issue extends the same answer shape to magic rites.
- #3771 was retitled "New: casting in Abyssal places", and PR #5342 finished it on 2026-11-30. It built a room's resonance charge. The charge is the magnitude of the resonance `LocationValueModifier` rows on the room and its areas. `room_resonance_values` reads it (`world/magic/services/resonance_environment.py:182`). `ResonanceChargeStep` names its steps (`world/magic/models/resonance_environment.py:526`), and `place_charge_step` finds a room's step. A rite's lasting effect on a place must build on that charge, not on a parallel room-magic system.
- #4329 Room descriptions: walking in shows Evennia's stock look. PR #4334 finished it on 2026-10-13, and the issue is closed. A condition line shown in the room description can now appear on arrival as well as in `look`.
- #3001 and the ritual pool work (closed): anima requirement, spectacular tier, group channeling. The rites this issue adds outcomes to.
- #4073, #4077 (open): parent epic and content-loop ruling.

## The feature

Rites in this game are common and personal. A character, or a few together, perform one with offerings, and today the rite does only what its service function does. This feature lets a rite produce an authored outcome. Each offering gets one staff-authored line, chosen by the offering's facet. The rite then leaves a lasting effect that is different in kind from a one-off message: on the performers (a condition with a visible cost or benefit), on an item, or on the place, where later visitors see an added line in the room description without being told the cause. A failed rite also leaves an effect, and staff author what it is.

Without a GM present the rite still has an effect: the effect is mechanical and intentionally unspecific, and the player writes how it shows. The authored per-offering lines and the authored room line apply only to rites staff have written an outcome for, and are less frequent than the mechanical effect.

## The experience (PRD)

Example: Every piece of narrative text is a slot filled by authored content, not by this issue. The Brannock family has a cold spot on the third stair of their house. Tilde, Joss and Marit agree to perform a cleansing rite, and each brings one item to consume.

### Player seat

1. Tilde starts the cleansing rite at the stair. It is a normal hedge rite that the Ritual page already lists. It names its requirements (three offering items, a candle) and the group rite flow asks Joss and Marit to join. They accept in their own time, up to the session's expiry.
2. When the last participant has joined and Tilde fires the rite, each offering produces its answer line in turn, sent privately to its owner. Each is [staff-authored offering line, selected by the offering's facet]. Each participant also receives one [staff-authored shared line] that is the same for all of them.
3. After the rite, three lasting effects apply.
   - Each performer gets a time-limited condition (example: one week) that gives a small bonus to composure checks. The condition's name and stage text are [staff-authored condition text]. Each player writes their own description of how it shows.
   - The stair room gets a condition that adds a line to the room description for anyone who enters later. The line is [staff-authored room line].
4. A failed rite applies a different set of effects: a cost on the performers, and a room line on the place. Both are [staff-authored failure text], authored per tier.
5. A place can host one such rite per period. A second attempt while the room's condition from that rite is active is refused with the reason, and the old condition stays until it expires.
6. If staff have not written an outcome for this rite, the performers still get the rite's mechanical effect and write their own description. Nothing is blocked.

### Staff or GM seat

1. Staff open the Rite Outcome builder on a rite. One page writes the outcome rows for each result tier: the shared line, the per-offering lines keyed by the offering's facet, the lasting effects, and the failure room line.
2. Lasting effects are chosen from what exists: a condition on the performers (with its stages and duration), a condition on the place that carries the room line and expires, a property on an item. The builder shows each choice's duration and mechanical effect.
3. The author sees which facets items actually carry in play, so they write lines for offerings players really bring. A coverage grid shows tiers and facets with no line yet. A missing line falls back to a plain system line, never an error.
4. The author sees which rooms currently carry a condition from this rite and when each expires.
5. A SENIOR table GM can author an outcome for a rite their own table performs. Staff author the rest.

### Onlooker seat

1. During the rite, onlookers in the room see the scene actions and the group. They see the rite's `onlooker_line` [staff-authored public line]. They do not see the per-offering lines each performer received.
2. After the rite, anyone who enters the stair sees the added room line and nothing about the cause. Someone who was told the rite happened can connect it. Someone who was not told cannot.
3. A performer's condition shows only as far as conditions already show.

### What each seat must be able to do

- Performer: receive one line per offering and see a lasting effect applied.
- Author: write what the rite can leave behind, including the failure tiers.
- Onlooker: see a changed room description without learning the cause.

## How it composes with #4333 and the other experiences

- **Same answer, a second owner.** #4333's `Answer` belongs to a being. A rite's outcome is the same row owned by a magic `Ritual` instead (exactly one owner). The five-part shape (`delay_text`, `answer_text`, `fact_text` with `fact_clue`, `cost_text` with `cost_pool`, `follow_up_text` with `follow_up_clue`), the failing-tier rule (no fact clue on a failure), the cost pool and the public `onlooker_line` all carry over. `AnswerSacrificeLine` (answer, facet, text) is exactly "one line per offering by facet", so ritual components reuse it instead of a second table.
- **The room line is the persistent form of #4333's `onlooker_line`.** #4333's `onlooker_line` is a one-time room outcome line. This issue adds a version that persists and expires.
- **Group rites are E8.** Each participant's own line is a per-participant fragment; this issue delivers the per-offering half and E8 the per-participant half. A pledge that runs several real nights (E1) can end in one of these outcomes.
- **E7.** An item effect, or an item produced by the rite, is E7's item.
- **E6.** An effect on a performer that reveals something about their gift is E6's cost and reveal, using the same condition machinery.

## What exists (verified ledger)

Checked on `origin/main` at `5c122aae6` (2026-10-13).

| Surface | Role (what it lets someone express) | Verdict | Evidence |
|---|---|---|---|
| `Ritual` (SERVICE / FLOW / CEREMONY / SCENE_ACTION) | Staff or a player account authors a procedure; `hedge_accessible` rites are open to anyone | BUILT & WIRED | `src/world/magic/models/rituals.py:52`; dispatch `src/world/magic/services/ritual_dispatch.py:30`; action `src/actions/definitions/ritual.py:36` |
| `RitualComponentRequirement` and consumption | The offerings a rite demands, by item template or by touchstone tier; consumed all or nothing | BUILT & WIRED | `rituals.py:230`; `src/world/magic/services/ritual_components.py:85` |
| Consumed components reach the outcome step | The outcome knows which items were consumed | ABSENT: the action pops `components_provided` and dispatches without it | `src/actions/definitions/ritual.py:86,126` |
| Facets on item instances | The attribute a line would be keyed on | BUILT & WIRED | `ItemFacet` `src/world/items/models.py:1549`; the worship side already reads favored facets, `_favored_offering_ids` `src/world/ceremonies/services.py:350` |
| `RitualSession` and participants | Several characters join one rite asynchronously; fires when the threshold is met; deleted on fire | BUILT & WIRED. Role references are covenant, covenant role or organization only | `src/world/magic/models/sessions.py:21,54,78`; `ReferenceKind` `src/world/magic/constants.py:285`; `draft_session` `src/world/magic/services/sessions.py:38`, `fire_session` `:210` (calls the ritual's service function with `session=`, then deletes the session) |
| Anima pool and spectacular tier | A bigger price makes a bigger result | BUILT & WIRED | `src/world/magic/services/ritual_pool.py:45,194` |
| Rite outcome per tier (authored text and lasting effects) | What a rite says and leaves at each result | ABSENT. `Ritual.narrative_prose` describes the rite; the rite's effect is whatever its service function does | `rituals.py:86` |
| Lasting effect on a person | A lasting, visible change | BUILT & WIRED | `APPLY_CONDITION`, `MAGICAL_SCARS` `src/world/checks/constants.py:24`; handler registry `src/world/mechanics/effect_handlers.py:1539` |
| Condition on a place | A lasting, expiring state on a room | BUILT & WIRED (as an effect) | `ConditionInstance.target` may be a room (`src/world/conditions/models.py:1340`); a consequence effect with target LOCATION applies it (`src/world/mechanics/effect_handlers.py:87`); `INGAME_TIME` durations expire it (`src/world/conditions/constants.py:19`) |
| A place's condition shown in its description | The line later visitors read | ABSENT: `RoomState.get_display_desc` reads only the season/phase variant, the event overlay and the area-quality suffix | `src/flows/object_states/room_state.py:42` |
| Property on an item or room | A durable fact other mechanics can read | BUILT & WIRED, permanent only: `ADD_PROPERTY` writes `ObjectProperty` with a value and no source or expiry | `effect_handlers.py:320`; `src/world/mechanics/models.py:631` |
| A room's persistent bonus to checks | "This place helps" | ABSENT: scene surroundings are per scene, not per room | `SceneCheckModifier` `src/world/scenes/models.py:1661`, read at `src/world/checks/services.py:1545` |
| One rite per place per period | A cooldown on a room | ABSENT | no model |
| Place accrues worship | A place changed by use | BUILT & WIRED | `ShrineDetails` `src/world/worship/models.py:869` |
| Show a rite's pose and result in the room | Onlookers see it | BUILT & WIRED | scene actions and room outcome lines (#4333 ledger) |
| Authored answer, lines by facet, vision delivery | The lines and the delivery | ABSENT, planned | #4333 slice 3 (`Answer`, `AnswerSacrificeLine`, `deliver_answer`) |

### Surfaces this change removes or strands

None.

## Direction to settle in the spec

1. **Extend `Answer`, do not add a second outcome model.** Give #4333's `Answer` an alternative owner: a magic `Ritual`. Exactly one of being or ritual. Reuse `AnswerSacrificeLine` for components. Settle the field names with #4333's author before either is built.
2. **The outcome step must see what was consumed.** Forward the consumed component instances (or a snapshot of name, template and facets taken before consumption) to the dispatch, as a keyword the outcome service reads. Take the snapshot before the items are destroyed, because the instances are gone afterward.
3. **The place effect is a condition on the room.** The lifetime, the stages and the expiry are all there. Add one flag so a condition renders its current stage description in the room's look (render after the area-quality suffix in `RoomState.get_display_desc`), and let the stage description change as the condition ages. Reject a new room-line table; a single-slot overlay (`temporary_description`) would overwrite an event's overlay.
4. **One rite per place per period is the room condition itself.** A prerequisite refuses a second performance while the room's condition from that rite is active. No cooldown table.
5. **Performer effects, not room bonuses.** For contexts without a GM, the mechanical effect rides the performers as a condition (a small, time-limited check bonus the player describes), not the room. A persistent per-room check bonus does not exist and this issue does not add one.
6. **Item effects.** An item effect uses `ADD_PROPERTY` on the item, which is permanent. If an item effect must expire, tie it to a condition on the item instead. Say which in the spec for each authored case.
7. **Depends on #4329.** The room line is correct in `look` the moment it ships and correct on arrival once #4329 merges. Say so in the PR and test it through `look`.
8. **#3771.** If #3771 lands first, the room condition may change a room's magical charge through that axis; if not, nothing here depends on it.
9. **Time gate.** A multi-participant rite already waits on participants and expires; a long rite rides a pledge (E1). The per-place period is the room condition's duration. No rite is instant by default if its outcome row says otherwise.
10. **Hidden information.** A line never carries a fact clue on a failing tier. A fact in a success line is delivered as a clue, as in #4333.
11. **Rituals and hedge magic stay in the Ritual system.** Nothing here becomes a technique; a technique is a Gift and Path intersection.
12. **Telnet parity.** Authored lines arrive as narrative messages in the vision colour; the room line appears in `look`; `ritual` commands are unchanged.

## Spec requirement

The spec starts from one real worked example of this experience, supplied by the project owner and re-cast with invented names and details. It must not quote or cite the source.

The spec includes:

1. A high-fidelity demo with three seats switchable on one page: the performer (the rite flow, the per-offering lines arriving one by one, the lasting effects), the author (staff, and a table GM for their own rites), and the onlooker (the public line during the rite and the changed room afterward). Narrative text in the demo is shown as labelled slots, not written prose.
2. Mockups of the actual Django admin authoring forms:
   - **Rite Outcome builder** (custom page): writes the outcome rows, the per-facet lines and the lasting effects together, and shows while typing the rite's components and the facets items carry in play, the condition choices with their stages and durations, the rooms that currently carry this rite's condition and when each expires, and the coverage grid of unwritten cells. Several models change together and the author needs context from others, so this must be a custom page.
   - A stock form for the new flag on a condition template, with a note on where its text appears.
3. Tests seed their own rows. The room line is asserted through the real `look` path and, once #4329 lands, through arrival.





<<<ISSUE #4344>>> Items that grant a repeatable effect or clue after a vision
labels: feature, needs-design | assigned:  | opened 2026-10-13 | updated 2026-12-09

## Status on 2026-12-09

The Related lines below were brought up to date. #4333 is closed with its answer, cost pool and follow-up clue built. Previously #4331 was open, so clues from clue pools and ceremony leaks were held but never resolved. Now PR #4332 has merged and they are granted. The rest of this issue is unchanged.

## Related

- #4333 Favor with beings (an answer's follow-up clue; the cost pool). An item is the most common follow-up. Parts 1 to 5 merged and the issue was closed on 2026-10-21; the answer, its cost pool and its follow-up clue exist (`Answer`, `world/worship/models.py:2080`).
- #4331 Clues from clue pools and ceremony leaks are held but never resolved. PR #4332 finished it on 2026-10-14, and the issue is closed. It was the same class of gap this issue would hit if an item handed over a clue without granting it.
- #707 and #2117 narrative item grants (closed): the grant primitive the mission ITEM reward and the GM `grant_item` command already share.
- #509 Item use and charges, #3430 attunement, #1160 passive clue triggers (closed): the item machinery this issue builds on.
- #4073, #4077 (open): parent epic and content-loop ruling.

## The feature

An authored answer, an errand for a being or a rite can leave a character holding a special item (a **token**). Handling or using the token over time can grant a clue, give a bonus to a check, or leave the player with a choice about what to do with it. Staff author each token and what it can grant in advance.

Most of the machinery exists: items can be granted by a mission or a GM, used to run an authored outcome, consumed, equipped for a check bonus, and attuned to one character. The gaps are specific:

- An authored answer cannot grant an item.
- The outcome an item runs on use cannot grant a clue or a mission.
- A use cannot be limited to once per game week.
- A clue trigger on an item cannot be tied to one particular token.

## The experience (PRD)

Example: Every item description, outcome text, vision text and room line below is a slot filled by authored content (staff-written, or written by the player), not by this issue.

Brisa Thornley is a player character who completed a pledge to a river-spirit being (#4333). The answer's `follow_up_text` [staff-authored text] announces that a brass key has been left for her, and the answer's consequence pool grants the key item.

### Player seat

1. The key is added to her inventory. Examining it shows its public description [staff-authored item description] and nothing about what it can do.
2. She uses the key. It runs its authored outcome, rolled on a check. Once per game week the outcome may grant a clue about a locked door, which she keeps.
   - At a Success: the outcome shows [staff-authored outcome text] and the clue (its target is a secret) is acquired and granted.
   - At a Failure: the outcome shows [staff-authored failure text] and no clue is granted.
3. If she uses the key a second time in the same game week, nothing happens and the action result states the reason [staff-authored refusal text, shown from the item template].
4. A second item is a consumable with one charge. Using it gives a small, time-limited bonus to persuasion checks. The player writes how the bonus shows (a `player_line`, as in #4333). She can use it, keep it, or give it to another character, who can use it the same way.
5. A third item is worn. While equipped it adds a modest bonus to a check she rolls, through `ItemCheckModifier`, shown as an equipment line in the breakdown. She writes how it shows.
6. A fourth item is a consumable with one charge that is destroyed at zero charges.
7. A delayed delivery is not a token but a related case: the answer's follow-up clue is delivered when a time gate opens (see direction 7).

### Staff or GM seat

1. Staff open the Token builder. One page writes the item template, its description, what using it does at each outcome tier, its limits, and where it is attached as an answer's reward or a mission's deed reward.
2. While the author types, the page shows: the clue or codex entry each use would grant and whether that target is public; the check the use rolls; the consequence pool with its conditions; the bonuses the item gives when equipped; how many of the item exist in play; and a preview of the weekly limit.
3. A GM in a scene can give the same item with the existing `grant_item` command.
4. A SENIOR table GM can author tokens for their own table. Staff author the rest.
5. Afterward the author sees who holds each token, who has used it this week, and what it has granted.

### Onlooker seat

1. Anyone who examines the item sees its public description [staff-authored text].
2. They cannot see what it can grant. Used in a scene it produces the standard action line (format: "<name> uses <item>"), and at most an `onlooker_line` [staff-authored public line].
3. A token given to someone else works for that character only, and affects only that character's story.

### What each seat must be able to do

- **Holder:** keep and use the item over time, see each use's result, and see why a use is refused.
- **Author:** write the item once and have its grants pay out over time.
- **Onlooker:** see the item's public description and the public action line, and nothing about what it can grant.

## How it composes with #4333 and the other experiences

- **An answer's follow-up can be an item.** #4333's answer carries a cost pool and a follow-up clue. An item is granted by a grant-item effect in the answer's consequence pool, so the same pool that applies the cost also grants the item. Ask #4333's author to name that field a consequence pool rather than a cost pool, since E4, E6 and E7 all attach rewards to it.
- **Equipped and consumable bonuses.** Equipped items and consumables give the small check bonus, with a player-written line, as the everyday payoff. The authored grant on use is the less frequent one.
- **E2.** A token tied to a past life carries one of its fragments.
- **E4.** The bonded blade or bottle is a token that is attuned and tied to a being.
- **E5.** A rite can leave a token or mark an item.
- **E8.** A token can be shared, and each holder's use returns their own result.

## What exists (verified ledger)

Checked on `origin/main` at `5c122aae6` (2026-10-13).

| Surface | Role (what it lets someone express) | Verdict | Evidence |
|---|---|---|---|
| Item grant by a mission | A deed grants an item template | BUILT & WIRED | `DeedRewardSink.ITEM` `src/world/missions/constants.py:277`; routed at `src/world/missions/services/rewards.py:370` to `grant_touchstone_item_to_character` `src/world/items/services/narrative_grants.py:22` |
| Item grant by a GM | A GM awards an item at a story moment | BUILT & WIRED | `GrantItemAction` `src/actions/definitions/items.py:1231`; `src/commands/grant_item.py` |
| Item grant by an authored check outcome | A rite, answer, item or flow grants an item | ABSENT: `EffectType` has no grant-item member | `src/world/checks/constants.py:24` |
| Use an item to run an authored outcome | Using a token runs a consequence pool, deterministic or check-gated | BUILT & WIRED | `ItemTemplate.on_use_pool`, `on_use_check_type`, `on_use_difficulty` `src/world/items/models.py:399-424`; `use_item` `src/world/items/services/usage.py:375`; action `UseItemAction` `src/actions/definitions/items.py:848` |
| Consumable charges and destruction | One-shot or few-shot tokens; a one-read item that is destroyed at zero charges | BUILT & WIRED | `is_consumable`, `max_charges` `src/world/items/models.py:391,395`; `consume_item_charges` `usage.py:229`; destroyed at zero |
| Every use is logged | Each use, consumable or reusable, writes an `ACTIVATED` ownership event | BUILT & WIRED | `src/world/items/services/usage.py:245` (charge spend) and `:446` (reusable use) |
| A use limited to once per week | A reusable item usable again next game week | ABSENT: reusable items have no cooldown; charges never recharge | grep `usage.py` |
| What an outcome can grant | Codex entry, secret, condition, scar, flow, legend, property | BUILT & WIRED for GRANT_CODEX and GRANT_SECRET; ABSENT for a clue or a mission | `EffectType` list `checks/constants.py:24`; handler registry `src/world/mechanics/effect_handlers.py:1539` |
| Clue granted on acquiring an item | Acquiring an item of a kind grants a clue | BUILT & WIRED, keyed to the item template, so any instance of that kind fires it | `ItemClueTrigger` `src/world/clues/models.py:397`; fired at `src/flows/service_functions/inventory.py:285` |
| A trigger tied to one particular token | Only the holder of this instance, or only a given character | ABSENT | the trigger is anchored on `ItemTemplate` |
| Equipped bonus to a check | A worn item adds a modest bonus | BUILT & WIRED | `ItemCheckModifier` read in `src/world/checks/services.py:1572`; `ModifierSourceKind.EQUIPMENT` `checks/constants.py:80` |
| Attunement to one character | A token that only works for its holder | BUILT & WIRED | `requires_attunement` `items/models.py:433`, `attuned_to_character_sheet` `:916`; `attune_touchstone` `src/world/magic/services/touchstones.py:23` |
| A being's sacred item | A named relic of a being | BUILT, NOT WIRED to mechanics (read by the staff dashboard only). Role: marks a particular item as a being's | `Relic` `src/world/worship/models.py:849`; `src/world/worship/staff_views.py:190` |
| Technique taught by an item | A scroll or token that teaches | BUILT & WIRED | `TechniqueGrant` `src/world/magic/models/technique_grant.py:13` |
| A delayed arrival | Something arrives after real time | BUILT & WIRED through time-gated owners: a task route with a duration draws clues; a project resolves on the cron. There is no generic "deliver later" scheduler | `src/world/tasking/services.py:328`; `src/world/projects/services.py:601`. Follow-on summons carry an expiry, not a delay: `rewards.py:566` |
| Authored answer carrying an item | The follow-up as an item | ABSENT, planned | #4333 slice 3 |

### Surfaces this change removes or strands

None.

## Direction to settle in the spec

1. **Add two effects to the consequence DSL, not a bespoke model.** A grant-item effect that calls `grant_touchstone_item_to_character`, and a grant-clue effect that calls `acquire_clue` then `grant_clue_target` (or, once PR #4332 merges, the single `find_clue` entry point). Each adds one nullable FK on `ConsequenceEffect` and a handler entry (`checks/models.py:595`, `effect_handlers.py:1539`). E4 and E6 add their own siblings through the same registry. Authored content never blocks building: an item with no outcome is still an item.
2. **The clue effect grants the clue's target.** The clue grant must acquire and grant, never just hold. Today several callers hold a clue and never grant it (#4331). Do not add another.
3. **A weekly limit without a new column.** Every use already writes a timestamped `ACTIVATED` ownership event (`usage.py:245,446`). A prerequisite that refuses a second use in the same game week reads those rows and returns a reason the player can read [staff-authored refusal text on the item template]. Consumables use their charges. No cooldown table.
4. **A token tied to one holder.** Where a clue trigger should fire only for a particular token or only for the character it was made for, use attunement plus an eligibility check on the trigger, rather than adding a second trigger table. The spec confirms the eligibility field can name "holds this instance" (the existing predicate hook is the place); `ItemClueTrigger.eligibility_rule` is an existing JSON field, so do not extend it with more JSON, and raise its replacement as its own decision.
5. **The bonus is small and the player describes it.** Equipped and consumable tokens give a small check bonus, with a player-written line. The authored grant on use is the less frequent payoff. Neither raises a level.
6. **A choice the player already has.** Use, keep or give needs no new surface: a consumable can be used or handed to another character. A consequence for giving an item away is an authored outcome on the item's give action, which is out of scope here unless the spec ties it to a flow.
7. **A delayed delivery is a time gate with an owner.** Deliver it as an answer that resolves later (a pledge project) or a task route with a duration; do not build a scheduler. A follow-on summons delivers at once and expires, so it is not a delayed delivery.
8. **Hidden information only from a check.** A use that grants a clue rolls its check; a failing tier cannot carry the fact.
9. **Mark a relic.** Where a token belongs to a being, create the `Relic` row so the being's dashboard lists it. It stays a marker; nothing here makes it mechanical.
10. **Telnet parity.** `use`, `grant_item` and the narrative messages already exist; the grant announcement and the weekly refusal use the normal action result text.

## Spec requirement

The spec starts from one real worked example of this experience, supplied by the project owner and re-cast with invented names and details. It must not quote or cite the source.

The spec includes:

1. A high-fidelity demo with three seats switchable on one page: the holder (the item, the use, the weekly refusal, the use/keep/give choice), the author (staff and a table GM), and the onlooker (the examine screen and the action line). Text in the demo is shown as labelled authored-text slots.
2. Mockups of the actual Django admin authoring forms:
   - **Token builder** (custom page): writes the item template, its on-use pool and check, its equipped bonuses, its limits and its attachment to an answer or a mission reward together, and shows while typing the target of each clue it can grant and whether that target is public, the consequence pool's conditions, how many exist in play and who uses them, and a preview of the weekly limit. Several models change together and the author needs context from others, so this must be a custom page.
   - Stock forms for the two new effects on a consequence, with a read-only context fieldset.
3. Tests seed their own rows. A test proves the weekly refusal across a game-week boundary and a test proves a failing tier cannot grant a clue.





<<<ISSUE #4345>>> Group pledges and rites: shared vision text plus a private fragment per participant
labels: feature, needs-design | assigned:  | opened 2026-10-13 | updated 2026-12-09

## Status on 2026-12-09

The Related lines below were brought up to date. #4333 is closed with its pledge, answer and vision delivery built. Previously #4331 was open, so clues from clue pools and ceremony leaks were held but never resolved. Now PR #4332 has merged and they are granted. The rest of this issue is unchanged.

## Related

- #4333 Favor with beings (the pledge, the authored answer and its delivery as a vision). This is a mode of that answer, not a separate system. Parts 1 to 5 merged and the issue was closed on 2026-10-21; the pledge, `Answer` and `deliver_answer` exist (`world/worship/models.py:2080`, `world/worship/answer_services.py:319`).
- #3619 Mysteries (open): a fact split across several fragments is what a Mystery tracks.
- #4331 Clues from clue pools and ceremony leaks are held but never resolved. PR #4332 finished it on 2026-10-14, and the issue is closed. Every fragment's clue must still be granted, not just held.
- #4326 (merged 2026-10-13): research and other single-threshold projects now finish; group projects with several contributors resolve on the cron.
- #4073, #4077 (open): parent epic and content-loop ruling.

## The feature

When several characters make a group pledge or rite together, each participant receives a shared vision text plus a private fragment of their own. The fragment is selected by something the system knows about that participant (the being they serve, a clue they hold, the facet of the item they offered, or their role in the working). Participants do not have the full picture until they compare what they received. Players share the information with each other.

This is a small addition once the single-character answer exists. It adds a way to key pieces of an answer to each participant, and a delivery step that sends the shared part to everyone and a different fragment to each participant.

## The experience (PRD)

Example: All names are identifiers. All narrative text is a slot filled by staff-authored content, not written in this issue. Four player characters, Corwen, Ilse, Dunstan and Petra, make a group pledge at a location called the drowned bell. Corwen starts it. Each brings an offering item (a coil of rope, a loaf, a child's slate, a lantern).

### Player seat

1. Corwen opens the working and invites the others. It is a group pledge that runs for several real-time nights (#4333's pledge as a project with several contributors). Each participant contributes on their own schedule by rolling their own check and bringing their offering.
2. When the project resolves, every participant receives the shared part of the answer as a vision: [staff-authored shared vision text].
3. Each participant then receives one private fragment. The fragment is chosen by the participant's key:
   - Ilse serves a river-spirit being, so she receives the fragment keyed to that being: [staff-authored fragment text].
   - Dunstan offered the slate, so he receives the fragment keyed to the slate's facet: [staff-authored fragment text].
   - Petra holds a clue about the harbour ledger, so she receives the fragment keyed to that clue: [staff-authored fragment text].
   - Corwen started the pledge, so he receives the fragment keyed to the starter role: [staff-authored fragment text].
4. A participant whose own check failed receives a text-only fragment (silence or unease) instead of a fact. A failure never delivers a fact clue, and it does not remove any other participant's fragment.
5. The fragments do not add up automatically. The players compare them in play. A codex entry one participant holds can be taught to the others, as codex entries can already be taught. Once enough fragments are held, the question they point to closes.
6. In contexts with no GM, the working also gives each successful participant a small, time-limited bonus tied to the working's purpose, and each participant writes their own line describing how it shows (`player_line`).

### Staff or GM seat

1. Staff open the Shared Answer builder on an answer. One page writes the shared part, then adds fragment rows. Each fragment row has one key: a clue the participant holds, the being they serve, the facet of the offering they gave, or their role in the working (led or helped). A fallback fragment with no key is used for every participant no other row matches, so every participant gets a fragment.
2. While the author types, the page shows how many participants a typical working has, which keys real characters match (so the author does not write a fragment no one can receive), the clues and codex entries each fragment hands over, and a preview of what each seat receives.
3. The fact can be split across fragments. Each fragment carries a clue toward one Mystery, and the Mystery closes when enough clues are held (#3619).
4. A SENIOR table GM can author a shared answer for their own table. Staff author the rest.
5. Afterward the author sees which fragments were delivered to which characters and which keys never matched.

### Onlooker seat

1. People outside the working can see that the group is at the location for several nights, through the normal presence display.
2. When the project resolves, everyone present sees the answer's `onlooker_line` [staff-authored public line]. Each fragment may also have its own `onlooker_line` [staff-authored public line describing what the participant visibly did, not what they received].
3. Nobody outside the working sees any fragment.

### What each seat must be able to do

- Participant: receive a fragment that other participants do not receive, and compare it with theirs.
- Author: write one shared part and several keyed fragments, and see which keys were used.
- Onlooker: see that the participants received something, without seeing what.

## How it composes with #4333 and the other experiences

- **A mode of the answer.** Everything in #4333's answer (the five parts, the failing-tier rule, the cost, the follow-up clue, the `onlooker_line`) applies to the shared part. Fragments are extra rows beneath the answer, keyed to a participant. They use the same rule for the fact clue: no fact clue on a failing tier.
- **The group pledge.** #4333's pledge is single-character. A group pledge is the same time-limited project with several contributors, each rolling their own check. The project framework already supports many contributors.
- **E5.** A group rite's per-offering lines (`AnswerSacrificeLine`) and per-participant fragments are the same row with two keys.
- **E2.** Two characters who share a past life each receive their own fragment of the same moment.
- **E4, E6, E7.** Group bonds, group trials and shared items each reuse this delivery.
- **Steward.** A table GM who wrote a being can answer for it in a group working the way #4333 designs for one character.

## What exists (verified ledger)

Checked on `origin/main` at `5c122aae6` (2026-10-13).

| Surface | Role (what it lets someone express) | Verdict | Evidence |
|---|---|---|---|
| Group performance of a magic rite | Several characters join one rite; it fires when the threshold is met; the session is deleted on fire | BUILT & WIRED. Role references are covenant, covenant role or organization only; participant data lives in a JSON column | `RitualSession` `src/world/magic/models/sessions.py:21`; `RitualSessionParticipant` `:54`; `fire_session` `src/world/magic/services/sessions.py:210` (calls the ritual's service function with `session=`, then deletes the session); `ReferenceKind` `src/world/magic/constants.py:285` |
| A project with several contributors | Many personas contribute over real time, each with their own check outcome; resolves on the cron | BUILT & WIRED | `Contribution` `src/world/projects/models.py:124`; `add_contribution` `src/world/projects/services.py:41`; `scan_active_projects` `:601`; research already grants its target to every distinct contributor `src/world/clues/research.py:195` |
| Tiered outcome of a project | A graded result rather than a pass or fail | BUILT & WIRED | `CompletionMode.TIERED_PERIOD` `src/world/projects/constants.py:60`; tiered resolvers `projects/services.py:439` |
| Shared dream space | Dreamers in one place share a dream room | BUILT & WIRED; no authored dream scenarios | `co_dreamers_for` `src/world/dreams/services.py:78`; `DreamReflection` `src/world/dreams/models.py:37` |
| What a participant is | The being they serve; a clue they hold; the facet of what they offered | BUILT & WIRED | `DevotionStanding` `src/world/worship/models.py:396`; `CharacterClue` `src/world/clues/models.py:216`; `ItemFacet` `src/world/items/models.py:1549` |
| Role in a non-covenant rite | "Led" versus "helped" | ABSENT. A project contribution has a persona and a kind but no role; the session has an initiator | `sessions.py:21`, `projects/models.py:124` |
| Deliver different text to each participant | One message per recipient | BUILT & WIRED | `send_narrative_message` `src/world/narrative/services.py:43` takes a recipient list and a category; one call per participant when the text differs |
| A player teaches another what they learned | Participants sharing what they received | BUILT & WIRED for codex entries | `CodexTeachingOffer` `src/world/codex/models.py:509`. No clue-sharing action was found |
| Mystery that closes on several clues | A question answered by a codex entry once enough clues are held | ABSENT, planned | #3619 |
| Per-participant fragment | A piece of the answer for one participant | ABSENT, planned | #4333 slice 3 plus this issue |
| A shared task from the answer | A group follow-up | BUILT & WIRED | a MISSION clue `src/world/clues/constants.py:14`, granted since #4328 (`clues/services.py:186`) |
| Delivery of a clue found through a vision | The fragment's clue is held and granted | BUILT & WIRED since #4328 | `src/world/worship/prayer_services.py:209` |

### Surfaces this change removes or strands

None.

## Direction to settle in the spec

1. **Fragments are rows beneath an `Answer`.** Do not add a second answer model. A fragment row (proposed name `AnswerFragment`) names the answer and exactly one key kind: a held clue, a being the participant serves, an offering facet, or a role in the working. A fallback row (no key) is required for the answer to be publishable as a group answer, so every participant gets a fragment.
2. **Resolve the key at fire time.** A magic rite session is deleted when it fires, so the participant set and each participant's keys must be read inside the firing service function, before the session is deleted. For a group pledge, read them from the project's contributions at resolution.
3. **Per-participant gating.** The shared part is drawn from the working's tier. Each participant's own fragment is gated by that participant's own check outcome, so one failure does not remove other participants' fragments. A failing outcome delivers a text-only fragment, never a fact clue.
4. **A role needs a source.** A group pledge as a project records contributors but not roles. Either add a role column on the contribution (a real column, not JSON), or key only on being, clue and facet and drop the role key. Recommend dropping the role key for the first slice; a "started it" key can be the project's initiator.
5. **Group pledge is a tiered project.** Use the tiered completion mode so the working has a graded outcome from contributions, as #4333 asks for a pledge's closing rite. The cron resolves it; nothing is instant.
6. **The fact may be split.** Each fragment's clue points toward one Mystery (#3619) or codex entry whose gate needs several. Until #3619 exists, the same split uses a codex entry whose technique or unlock gate lists several codex requirements. The spec says which one is used and does not build both.
7. **Participants compare fragments in play, helped by teaching.** Codex entries can already be taught between players. Do not add a share-clue action.
8. **Onlooker lines are authored per fragment, optionally.** A fragment may carry an `onlooker_line`. A missing `onlooker_line` is never an error.
9. **Bonus when no GM is present.** Each successful participant gets a small time-limited condition and writes a `player_line`; the authored fragments are the less frequent payoff. The bonus does not stack across several workings in a week.
10. **Group size.** Cap participants to what the author can key (example: up to six). Above the cap, extra participants get the fallback fragment.
11. **Telnet parity.** Each participant receives their own VISIONS message; the group project is driven by the existing `project` commands.

## Spec requirement

The spec starts from one real worked example of this experience, supplied by the project owner and re-cast with invented names and details. It must not quote or cite the source.

The spec includes:

1. A high-fidelity demo with three seats switchable on one page: a participant (the pledge, the shared part, their own fragment, a failed-check text-only fragment, comparing fragments), the author (staff and a table GM, with the fragment table), and the onlooker (the group at the location, the shared `onlooker_line`, the per-fragment `onlooker_line`).
2. Mockups of the actual Django admin authoring forms:
   - **Shared Answer builder** (custom page): writes the shared part, the fragment rows with their keys, the clues each hands over and the `onlooker_line` values together, and shows while typing which keys real characters match, the group sizes seen in play, the clues' targets and whether they are public, a coverage grid of keys by tier, and a per-seat preview. Several models change together and the author needs context from others, so this must be a custom page.
   - A stock form for any new contribution column, if one is added.
3. Tests seed their own rows. A test proves that one participant's failed check does not remove another's fragment, and a test proves the participant set is read before a rite session is deleted.





<<<ISSUE #4357>>> ObjectDB audit: the three combat and positioning rooms (CombatEncounter.room, DuelChallenge.room, Position.room) are TehomCD's ruling
labels: chore, backend, needs-design | assigned:  | opened 2026-10-14 | updated 2026-10-14

Split out of #4217 so that issue can close with its PR. These are the three room-shaped `ObjectDB` relation fields the #2608 audit (verdict table: https://github.com/Arx-Game/arxii/issues/2608#issuecomment-6091645851) left to @TehomCD's ruling, because combat and positioning are his domains. Nothing here is built; this is the place to rule.

| Field | Audit's suggestion | Where |
|---|---|---|
| `combat.CombatEncounter.room` | `RoomProfile` (body axis: a room, never a vase) | `src/world/combat/models.py` |
| `combat.DuelChallenge.room` | `RoomProfile`, same | `src/world/combat/models.py` |
| `areas.positioning.Position.room` | `RoomProfile` | `src/world/areas/positioning/models.py` |

**The two outcomes, either of which closes this**

1. *Retarget.* `RoomProfile` shares the room's pk (`primary_key=True` one-to-one on `ObjectDB`), so each is an `AlterField` with no data moved, the way `Scene.location` went in #4217 (`src/world/scenes/models.py`, with a `room` accessor handing back the Evennia object for `contents` and `msg_contents`). Readers that want the room object get an accessor; writers pass the profile. Prove no orphans with a LEFT JOIN on a copy of production before merge (alpha play state, so none expected).
2. *Keeper.* The field stays `ObjectDB` with a stated reason as its `# noqa: OBJECTDB_FIELD` token (the shape `ConditionInstance.source_character` took in #4217, where a sheetless ephemeral mook turned out to be a real source).

Either way the models file then joins the `objectdb-param` hook's `files:` list in `.pre-commit-config.yaml`; the hook comment names both files as waiting on this.

Why it is not a fold-in: the three fields sit under combat and positioning, whose owner decides their shape; the audit was explicit that these are his call, not the agent's.



<<<ISSUE #4364>>> CG codex links dead-end for non-public entries; is_perspective flag does two jobs and is unused
labels: codex, backend, frontend, needs-design | assigned:  | opened 2026-10-15 | updated 2026-12-24

Raised by ApostateCD while authoring traditions. This states the verified mechanism and the open design question; it is not yet scoped work.

## What happens today (verified against code)

**1. The CG codex link dead-ends for any non-public entry.**
`TraditionPicker` renders `CodexLine` from the tradition's first `TraditionCodexGrant` (`codex_entry_ids?.[0]`); `HeritageStage` does the same for beginnings. `CodexLine` renders whenever a grant exists. `CodexModal` then reads the entry through `/api/codex/`, whose `_visible_entry_ids()` returns only `is_public` entries plus entries a *selected character* has a knowledge row for. A mid-CG player has no character, so a non-public entry returns 404 and the modal shows "Codex entry N is not available. It may not exist, or none of your characters have learned it yet." The player is handed a link we already know they cannot open.

In the dev database (a prod copy at the last pull), all 18 `TraditionCodexGrant` rows and all 232 `BeginningsCodexGrant` rows point at non-public entries, so this is the normal case, not an edge.

**2. `is_perspective` is the only thing that currently gets non-public content in front of a CG player, and it does two unrelated jobs.**
ADR-0224 solved "CG players can't read non-public entries" narrowly: `GET .../beginnings/{id}/perspectives/` and `GET .../traditions/{id}/perspectives/` serve `is_perspective=True` grants with no knowledge gating. So the flag means both (a) "this is the holder's biased in-world voice, attribute it" (ADR-0222) and (b) "this entry is shop-window content, readable ungated in CG" (ADR-0224). Neither job needs the other.

**3. The flag has no users.** Zero `is_perspective=True` rows exist on either grant table in the dev database. Per the repo's rule that caller-absence is not evidence, the role it was meant to fill is stated above (attributed in-voice entries, shown in the CG `PerspectivesPanel`), but the authoring decision since is that the IC pitch for a tradition or beginning lives in the **description**, which CG already shows to everyone. The codex entry is the neutral lore. Nothing in practice asks for a flagged entry.

## Position to react to (ApostateCD)

- A text written from a perspective is evident from the text; a convention does not need a stored flag, and a flag nobody can say when to set is a bad flag. If we ever want to track unreliable narrators it is a flag on the entry, not on a grant row.
- **Restricting the public website is not the same thing as blocking CG.** `is_public` answers "can an anonymous visitor read this". It should not also answer "can a player deciding on this tradition read about it inside CG". A non-public entry that a tradition or beginning grants should be readable inside the CG modal for that option, even though it stays out of the public codex.
- We should not show a link a player cannot open.

## Open questions for the design pass

1. **Which grants are shop-window?** If every non-public grant of a tradition or beginning becomes CG-readable, then any entry attached as a grant is readable by any CG-eligible user, so a spoiler or secret entry (the resonance codex plans gated secret entries) cannot be granted on the same row. Options: (a) all plain grants are CG-readable and secrets are simply never attached as grants; (b) a column on the grant row (a real column, not a perspective flag) saying "show in CG" vs "learned on pick"; (c) CG-readable follows a property of the entry itself. This is the real decision.
2. **How does the viewer get the entry?** Reuse the ADR-0224 pattern (an ungated read served from the grant tables for the option being viewed), widened to the plain grants and to the modal, so `CodexModal` has one path. Needs a decision on whether the modal's history navigation (following links to other entries) can leave the readable set.
3. **What happens to the existing perspective surface?** Remove `is_perspective` from both grant tables, the two partial unique constraints, the cross-table `clean()`, `perspective_of` on entry payloads and the "As told by" line, the two `perspectives/` endpoints and `PerspectivesPanel`; or keep attribution as something other than a grant flag. Removal is a column drop on an authored-content-adjacent table: it needs a data disposition per ADR-0237 (currently zero rows, which must be rechecked against production, not assumed from dev).
4. **Link only when readable.** Whatever (1) decides, `CodexLine` should render only for an entry the player can actually open.

## Decisions this touches

ADR-0222 and ADR-0224 were both ruled by TehomCD in session (the second on 2026-08-20, extending the first). This reverses them in part, so they need TehomCD's eyes and a superseding ADR. Prior issues: #3277 (perspective entries), #3281 (CG perspective panels), both closed.

--- comment 2026-12-24 by TehomCD
One part of this is now built on its own: creation shows a codex link only when the reader can open the entry. The bug is #5689 and the pull request is #5719.

That is item 4 of the open questions here, "Link only when readable". It holds whatever is decided about the rest. The pull request does not touch `is_perspective` or the two `perspectives/` addresses, and it does not choose which entries a player should be able to read during creation. This issue stays open for that.

On the development copy of the database, none of the entries a Beginning or a Tradition grants is public. A new player there will see no codex link on those cards until staff make entries public, or until the question here is decided.



<<<ISSUE #4399>>> Uncontrolled abilities: a technique that fires on its own until mastered (needs design with TehomCD)
labels: epic:magic, needs-design | assigned:  | opened 2026-10-17 | updated 2026-10-17

Study: https://claude.ai/artifact/QRMFjYc5mfBx77S2iRVzt7

**Needs design, with TehomCD.** Magic and combat are his domain; this files the shape and the examples so the design conversation has them.

## The shape
Eight of sixty-nine Arx 1 characters carried an uncanny knack with no control over it: Bonnie opens any lock, Simon's stories sway more than they should, Malcolm is lucky right after a good deed, guest right simply holds around Zara, Mailys hears whispers of what people want when she needs them, Macda's songs work on monsters, Mirk calms a storm by shouting at it, Edris hears the forest's song. In our terms each is a technique on a Minor Gift. What they share, and what ApostateCD wants (2026-10-17), is that the character does not control it: it fires on its own, under a condition, until mastered.

## The precedent
`world/combat/berserk_compulsion.py` (#2845) is a character genuinely going uncontrolled: an auto-declared action at the round boundary, refusals of flee and parley, a rampage window out of combat. Uncontrolled abilities are the same idea pointed at a technique instead of a rage: a technique the character holds but cannot invoke, with an authored trigger (an event, a check outcome, a danger threshold) that casts it for them, and a path to control (a crossing, a thread level, a rite) that turns it into an ordinary hold.

## Questions for the design
1. Is an uncontrolled technique a `CharacterTechnique` with a flag and a trigger, or a `TechniqueGrant` vehicle that fires through the reactive layer?
2. What is the path to control: a GIFT-thread crossing, a `TechniqueProgress` meter filled by the ability firing, or a rite?
3. Can it be a creation pick (a Glimpse option "something you cannot control yet"), and if so at what price and with what GM visibility (the hooks issue)?
4. Which triggers are authored content and which are code (a danger threshold, a successful deception, a touch, a selfless act)?

## Out of scope
Distinctions. The knacks were first proposed as distinctions with triggers and ruled techniques instead (ApostateCD, 2026-10-17); the condition-or-trigger sidecar on distinctions is dropped.


--- comment 2026-10-17 by ApostateCD
Ruling from ApostateCD (chat, 2026-10-17), recorded so the design conversation starts from it:

> What they would be is secret abilities that players don't yet have control over but fire at random, and eventually as PCs level they could get control over them. A lot of the stories around past lives and atavistic behavior from old souls followed this, as did berserkers and transformations PCs yet don't have control over.

What that settles of the questions above:

- **Secret.** The ability is hidden from the player at first: it is not on the sheet as a pick, it shows up as something that happened. That makes it a hook the GM sees (#4397) and the player discovers, not a priced Glimpse option (question 3 answered: not a creation pick with a price; it arrives with the past life, the bloodline or the transformation).
- **Fires at random, not on an authored trigger alone.** Question 4 narrows: the trigger may be an event (danger, a lie, a touch) but there is a random element the character cannot steer; the berserk compulsion's rampage window is the closest shape.
- **Control comes with leveling.** Question 2: the path to control is progression, so a mastery threshold on the held technique (or its gift thread) flips it from uncontrolled to invocable. Which meter is TehomCD's call.
- **Three families named:** old-soul atavism (a past life surfacing), berserkers (#2845), and transformations the PC does not yet govern (the shades prototype from the study, never a start).



<<<ISSUE #4400>>> A staff record for beginnings, beats and traditions in the Almanach's manner (needs design, after the creation rework)
labels: frontend, needs-design | assigned:  | opened 2026-10-17 | updated 2026-10-17

Study: https://claude.ai/artifact/QRMFjYc5mfBx77S2iRVzt7

**Needs design, after the creation rework lands.** ApostateCD found the Django admin for traditions and the Upbringing Builder janky and the surfaces scattered (2026-10-16), and named the Almanach as the measure: one record with chapters, a "record so far", drafts and a submit.

## The shape
One staff record for what a player meets in the first stages of creation, in the Almanach's manner, in the React frontend: a library view of beats by stage (grids and marks rows, options with their distinctions and prices, "see more" ordering), and a beginning view that is a frame paragraph, species, station and the things it strikes out, with the strikes shown as the beats the player would see. Traditions and their gift grants (one row per gift, exclusives as the rare note, per TehomCD) are a chapter of the same record or a sibling record; codex grants per owner are authored in one place.

## Questions for the design
1. One record per beginning with the library as a shared chapter, or the library as the record and beginnings as its readers.
2. Whether traditions belong inside it or stay a sibling with a mass gift picker (#4380's picker is folded here).
3. What of the Distinction Builder and the tradition slate remains once beats carry the offers.

## Depends on
The creation rework issue (beginning as frame and strikes; beats as the upbringing).



<<<ISSUE #4506>>> eMudhra trust fix rollout: record evidence that running hosts and clients reject the compromised chains
labels:  | assigned:  | opened 2026-10-20 | updated 2026-12-09

## Follow-up from #4505
Assess and remediate Linux and Node CA trust paths affected by the public eMudhra intermediate CA compromise:
https://emudhra.we-have-a-problem.com/

The maintainer explicitly requested that system trust-policy work remain separate from the straightforward certifi/uv dependency updates in #4505.

## Status on 2026-12-09

PR #4566 (merged 2026-10-22) shipped the repository mitigation, and `docs/operations/tls-trust.md` records it. Only the rollout evidence is left. The doc itself says to keep this issue open until that evidence is recorded (`docs/operations/tls-trust.md:258-260`), because a change in the repository does not show that a running host rejects the compromised chains.

What PR #4566 built:

- The devcontainer image requires Ubuntu `ca-certificates >= 20260816ubuntu0.24.04.1`, installs mise 2026.10.17 and pins native pnpm 12.15.0 (`docs/operations/tls-trust.md:9-41`).
- Previously `mise.toml` pinned Node 24.4.1 and CI used Node 22.12. Now `mise.toml:8` pins Node 24.22.1 and CI uses Node 22.23.4 (`.github/workflows/ci.yml:91`). Both releases reject the compromised keys natively.
- The Ansible roles upgrade the CA package on old hosts, require NodeSource Node 22.23.4 or later, and restart Caddy when the CA store changes.
- The doc gives the rollout steps for an existing devcontainer and for production (`docs/operations/tls-trust.md:42-95`), and the client checks to run afterwards (`docs/operations/tls-trust.md:96-260`).
- Rehearsals on disposable containers showed that the patched Node, curl and pnpm reject all twelve incident chains while normal HTTPS works. A second Ansible run changed nothing, and the result held after a CA package reinstall (`docs/operations/tls-trust.md:262-353`).

What remains is to apply the change where it runs and to record what each check showed:

- Rebuild and recreate the existing devcontainer, check every active worktree's Node and pnpm pins, restart agents and long-running TLS clients, and run the diagnostic.
- Converge production through the normal deploy, check package versions and the diagnostic on the real host, and restart the TLS clients that hold old trust. Those are Caddy and both the Evennia Server and the Portal, because a Server reload does not refresh the Portal.
- Check the clients the image does not cover: the VS Code server's own Node, Git's libcurl backend, the Playwright browser stores, Docker image pulls and the hosted CI runners.
- Test production's real HTTPS destinations after the rollout (backup storage, Sentry, Resend, Cloudflare, NodeSource and the PostgreSQL package hosts).
- Prime Agent stays inactive until the reviewed 0.10.1 build proves it rejects the incident chains and passes a valid normal API control (`docs/operations/tls-trust.md:193-260`).

## Original scope

Verified repository surfaces at the time of filing: .devcontainer/Dockerfile installs Ubuntu ca-certificates; mise.toml pinned Node 24.4.1; CI used Node 22.12. A repository search found no existing emSign/Comodo distrust rules or Node trust-store overrides in infra, .devcontainer, or .github. Presence of these tools is not proof of live exploitability; verify effective stores and upstream fixes first.

Scope:
- [x] Assess effective Linux and Node trust paths, including cross-signed chains and current vendor fixes. PR #4566 did this.
- [x] Compare vendor package updates with the published Linux workaround; propose the smallest supported managed mitigation and its compatibility implications. PR #4566 chose the vendor updates over a local root blacklist.
- [ ] Verify compromised chains fail specifically at certificate validation while normal HTTPS works. Disposable rehearsals passed; the running devcontainer and production host still need this check.
- [x] Rehearse configuration idempotence and persistence across CA package updates/rebuilds. PR #4566 recorded the rehearsal.
- [x] Define existing-host rollout and process restart requirements separately from merge status. `docs/operations/tls-trust.md:42-95` defines them.
- [ ] Carry out that rollout and record the evidence here.

Do not modify trust policy as part of #4505. No exploitation or deployed-host remediation is claimed.



<<<ISSUE #4529>>> Secrets surfaces: the sheet section, the staff view with knowers and timestamped GM notes, and a staff index that cross-references secrets by what they link to
labels:  | assigned:  | opened 2026-10-21 | updated 2026-10-21

## Discovery assessment

- **Outcome:** secrets are read and worked in three places. (1) A Secrets section on the character sheet, in the Arx 1 shape. (2) For staff, on that same sheet: every secret of the character, who knows each one and at what layer, its share scope, and timestamped GM notes that also show on the secret's story page when it has one. (3) A staff Secrets index across all characters, to cross-reference secrets by type and find the ones linked to the same thing (an item, a persona, a story, a hook), so nobody again hand-searches every PC for the ones holding the same ring.
- **Success signal:** a staff member opens a sheet, sees the subject's secrets with knowers and scope, adds a dated note; opens the story the secret anchors to and sees the same note; opens the index, filters by category or by the linked item, and gets every character whose secret points at it.
- **Stakeholder provenance:** maintainer (ApostateCD), design conversation 2026-10-21, quoted below. Implementer: agent. Decision-maker: maintainer.
- **Impact:** player sheet section (exists, may be reshaped), staff sheet panel (extend), one new model for GM notes on a secret, one staff index page and an unscoped staff list endpoint. Player visibility of secrets does not change.
- **Lane rationale:** standard. Staff-facing, several surfaces, one small model; the product shape is ruled below and the walk should get a demo at pickup before the technical spec.

<!-- discovery:lane=standard;state=complete -->

## The ruling (maintainer, 2026-10-21)

> So for secrets, about where it should display: a section on a character's sheets, much like the Arx 1 sheet/secrets. For staff, being able to look at a character's sheet and see that section, as well as the permission/views of the secret, who knows, and being able to add any GM notes (with time stamps/updates) about the secrets, that would also show on the story page for the secret, if one exists. There could be secrets without a story, such as deep background for a character that could provide context for stories but not really be a hook in and of itself for an ongoing story (a character is a murderer and is haunted by it: psychologically important while not a story in and of itself). A secrets index for staff to be able to cross reference types of secrets as we add them, and find linked ones. A gigantic pain in Arx 1 was an item shared across several characters' secrets: way too much time manually searching for the PCs that had it, with no easy way to cross reference.

## What exists (verified against code 2026-10-21)

- **Sheet section** [BUILT & WIRED]: the sheet's Knowledge group has a Secrets heading with `SecretsTab` (what the active viewing character knows about this person, with partial layers: category, consequences, "the truth behind" anchors) and, for staff, `StaffSecretsPanel` on the same sheet (level, category, subject aware, provenance, content; an author dialog). `frontend/src/character_sheets/components/sheet/panels.tsx`, `frontend/src/secrets/components/`.
- **Staff API** [BUILT & WIRED]: `AuthoredSecretViewSet` (`world/secrets/views.py`, IsAdminUser) lists, creates and patches secrets, but its list REQUIRES a `subject` parameter: it is per character, never across characters.
- **Who knows** [BUILT, NOT WIRED to the panel]: `SecretKnowledge` rows (knower, `knows_category`, `knows_consequences`, `found_at`) exist and are an inline on the Django admin's Secret page; the staff sheet panel does not show them.
- **Share scope** [BUILT & WIRED]: `Secret.level` is the narrative weight and the default share scope; `subject_aware` is the player's own view of it.
- **Types** [BUILT & WIRED]: `SecretCategory` (player-visible label, staff description).
- **The thing the secret is about** [BUILT, NOT WIRED to any list]: `Secret.subject_item_template` ("any of this kind") and `subject_item_instance` ("this exact one"), both with `related_name="secrets_about"`. The shared-item cross-reference is already answerable by one query; no surface asks it. Persona and story links are #4528.
- **Secrets without a story** [BUILT]: every anchor on `Secret` is nullable; a background secret with no story is the default case.
- **GM notes** [ABSENT on secrets]: `StoryNote` (`world/stories/models.py`) is append-only, timestamped, never player-visible, but hangs off a Story, not a Secret.
- **Index** [ABSENT]: no page and no endpoint lists secrets across characters or filters by category, item, persona, story or hook.

## Proposed change

1. `SecretNote`: append-only GM note on a Secret (author account, body, created_at), never player-visible, the same shape as `StoryNote`. The story page shows, beside its own notes, the notes of every secret anchored to it (`Secret.story`, #4528). A note is written once; an update is a new note, so the history reads as a timeline.
2. Staff sheet panel: per secret, the knowers with their layers and found dates, the level as the share scope, the subject-aware flag, the linked distinctions (#4528), the anchors, and the notes timeline with an add box.
3. Staff Secrets index (`/staff/secrets`): a cross-character table from an unscoped staff list endpoint with filters for category, level, provenance, subject, item template or instance, persona, story, hook, and "linked to the same thing as this secret". Row click opens the subject's sheet at the section.
4. The player sheet section keeps `SecretsTab`'s knowledge scoping; any reshaping toward the Arx 1 layout is a demo question at pickup, not a rule change.

## The shared-item case, worked (maintainer question 2026-10-21)

Arx 1 had thirteen rings of one recipe carrying a shard of one soul, among thousands of ordinary rings of the same recipe, remembered by dbref. In Arx 2 the kind is never the marker: `Secret.subject_item_template` is "any of this make"; `subject_item_instance` is the exact row. The set becomes one secret per ring and holder, each pointing at its exact instance, all anchored to one story (`Secret.story`, #4528). The index therefore offers both "every secret on this story" and "every secret about this instance / any of these instances", and the item's staff view lists `secrets_about` so a ring says it carries a secret. A secret has one subject and one instance, so a holder of three rings has three secrets. If the shard does something mechanical, that is an `ObjectProperty` on the ring, not the secret.

Depends on #4528 for the persona and story links and the distinction set. Not in scope: changing who may know a secret or how knowledge is granted.



<<<ISSUE #4536>>> Self-taught and orphaned characters: drop the 'Unbound' name, and separate how much training a character had from who paid their Academy entrance
labels: epic:magic, needs-design | assigned:  | opened 2026-10-21 | updated 2026-10-21

## Problem

"Unbound" names three different things, and none of them is what a player would guess from the word:

- **A Tradition row called "Unbound"** that a player picks at character creation to mean "self-taught". Self-taught is not a tradition. Runtime code already identifies it by its slate state (`TraditionState.SELF_TAUGHT`, `src/world/character_creation/offers.py:60`), so the row is only standing in for an option.
- **A drawback distinction called "Unbound"** (slug `unbound`), carried by that pick. It refunds 2 CG points and adds 50% to the AP cost of every magic-learning activity in play (technique sessions, resonance rites; `magic_learning_ap_cost_surcharge_percent`, `src/world/magic/services/gift_acquisition.py:233`). ADR-0137 records the surcharge (ruled 2026-07-17).
- **"Unbound Prospect"** in code and docs, meaning a self-taught newcomer with no sponsor, who starts owing Shroudwatch Academy one Golden Hare.

Two separate facts are also tied together:

- **How much formal training a character had.** Today a living Tradition offers schooling stances; an orphaned Tradition (teachers gone) and self-taught offer none.
- **Who paid the character's Academy entrance.** Today only self-taught characters owe the entrance Hare (`academy_entrance_obligation`, `src/world/character_creation/magic_writer.py:313`, via `tradition_is_self_taught`). An orphaned character counts as sponsored, and a patron who is not a Tradition is not considered at all.

The surcharge also makes an untrained character pay more to train. The direction for #4457 is the opposite: a character without formal training starts without it and catches up, and never pays more than anyone else to train.

## Expected

- Self-taught is a character creation option, not a Tradition row. No player-facing text says "Unbound". Working name: Orphan, with a choice between no tradition and a tradition whose teachers are gone; staff set the final wording in admin.
- How much training a character had is its own fact, with three levels: none (self-taught, or orphaned right as they joined), a little (orphaned), normal (a living Tradition).
- Whether the character is sponsored at Shroudwatch is its own fact: sponsored (by a living Tradition, or by a patron) or paying their own way (orphaned, self-taught, no patron). The entrance Hare follows this fact, not the training.
- No AP surcharge on learning for lacking formal training. ADR-0137's surcharge clause is marked superseded.
- Characters already in play keep what they have (play state is resettable per ADR-0237); the "Unbound" Tradition row, its drawback and their slate rows are authored content, so the PR states their data disposition.

## Notes

- Found while specifying #4457, which gives schooled characters a starting level in every Magic skill and sells Academy skill courses to everyone else. #4457 ships against today's states; this issue changes which characters count as untrained and who owes the entrance Hare.
- "Patron" here means a sponsor who is not a Tradition. Nothing models that yet, so the design needs to say what a patron is before the sponsorship rule can read it.
- Name lookups to remove along the way: `UNBOUND_TRADITION_NAME` (`src/world/character_creation/constants.py:73`) is read only by the seeds, and the drawback's AP target is found by name (#4524).



<<<ISSUE #4565>>> Gift and vow workbench: author techniques with every vow's effect in view, and let vows add effects that suit their role
labels: epic:magic, epic:covenants, feature, backend, frontend, complexity:high | assigned:  | opened 2026-10-22 | updated 2026-12-09

Demo (approved direction, examples only): https://claude.ai/artifact/UuUduyzjhgjZnnsV29VeLv

## Status on 2026-12-09

Most of what this issue first asked for has shipped through two other issues. What remains is a Gift workbench, a vow board, and a player-side display of what a vow does.

What shipped:

- **Vows add effects to techniques.** #4573 Part D (PR #4583) built the vow added-effect row (`VowAddedEffect`, `world/covenants/models.py:2552`), its cast wiring for the holder's own casts and co-present covenant allies' casts, and its admin. Each added effect names the techniques it rides and the thread level it unlocks at. It also says when it applies, whose casts it rides, what it adds and how often. Its strength grows with the vow thread's level.
- **The vow page, kit view, combo map and power preview.** #4843 built them. Its PRs were #4859, #4883, #4895, #4916, #4920, #4931 and #4933. Their routes are at `src/web/admin/urls.py:287-311`. The vow page edits one vow's own fields, which include the five switches on `CovenantRole` (`grants_insight`, `reveals_weakness`, `prepares_ground`, `calls_out_windups`, `enhances_assessment`) and a sub-role's parent vow. It also edits the vow's power boosts, perks, added effects, stat scaling and focus picks. It lists the techniques each added effect rides. The kit view shows a real character's techniques and what the vow adds to each (`vow_added_effects_on_technique`, `world/covenants/added_effects.py:270`). The power preview shows a technique's damage with and without the vow. Previously the vow page was screen 3 of this issue. Now it is built, and this issue no longer covers it.

## Problem

Most of a character's power in a fight comes from their covenant vow, and the tools for authoring Gifts and techniques still show little of it.

- **Staff can't see vow effects while writing techniques.** The Technique and Gift admin pages show no vow information. The vow page and kit view show a vow's effects from the vow's side and from a character's side, but nothing shows them from a Gift's side while its techniques are edited. What a Gift needs (codex entry, the Paths and Traditions that teach it, each technique) is spread across separate admin pages.
- **Vows can't be compared or balanced in one place.** The vow page shows one vow at a time. Nothing sets every vow's boosts side by side.
- **Players can't see what their vow does to a technique.** The cast power breakdown builds its labels from function names, so a vow line reads "vow situational power" (`_power_term_label`, `world/magic/services/techniques.py:358`). Nothing in the spellbook or cast picker names the vow.
- **Placeholder techniques have no rework path.** Every catalog technique is a placeholder that needs a staff pass before it is playable. Today the only readiness signal is the cast template field (ADR-0284), which says nothing about whether a technique has been reworked.
- **The technique builder cannot author an ally-targeted condition.** Its applied-condition rows have no target field (`AppliedConditionRow` in `frontend/src/magic/components/TechniquePayloadEditors.tsx:65`), although the model has one (`target_kind` on `AbstractAppliedCondition`). The maintainer added this to the scope on 2026-10-22.

## Who gains

- **Staff** rework a Gift's techniques in one sitting, seeing each vow's effect on each technique as they edit.
- **Players** see on each technique what their vow adds, and the power breakdown names the vow.

## Expected

The demo shows each screen. Its vow page screen is superseded by the vow page #4843 built.

1. **Gift workbench** (staff), opened on one Gift:
   - The Gift's codex entry, resonances and technique skill. The Paths and Traditions that teach it. Vows that grant it. For a Minor Gift, the species and organizations it connects to.
   - Its techniques, filterable by Path and by vow. Each row shows its Paths, any Tradition restriction, its function tags, every vow that changes it in plain words (boost, added effects, resonance versions), and whether it is a placeholder or reworked.
   - An inline editor for each technique. A "Vows on this technique" panel sits at the top. Ticking a function shows which vows the technique would gain or lose before saving. The editor also has Paths, Tradition, what a cast does, the design budget meter, and Previous, Copy, Discard, Save and Save and next.
   - Saving a technique from the workbench marks it reworked, and a reworked technique is playable. There is no separate ready step, draft state or name to enter.
2. **Vow board** (staff):
   - A grid of every vow against every technique function, showing each vow's boost and its sword, shield and crown blend. Vows are grouped by that blend. A cell sets that vow's boost, and a boost with no technique behind it in any Gift is flagged.
   - Each vow's added effects, perks and resonance-version coverage.
   - Cast power compared across vows at a chosen thread level.
3. **Player side:**
   - The spellbook card has a vow section listing what the engaged vow does to that technique, in each added effect's authored text. A disengaged vow greys the section out and says so.
   - The cast power breakdown names the vow on its lines.
   - The cast picker badges the techniques the engaged vow changes.
4. **Technique builder:** the applied-condition rows gain a target field, so a technique can apply a condition to an ally.

## Decided

- Resonance versions are first-class on every vow screen. They are already modeled as sub-roles (`CovenantRole.parent_role` + `resonance` + `unlock_thread_level`, ADR-0055).
- The five existing switches stay as they are and are shown alongside the added-effect rows.
- Vow grouping comes from the existing sword, shield and crown blend (ADR-0149); no new field.
- Playable means reworked, and saving from the workbench marks a technique reworked with no other step. This supersedes the cast template part of ADR-0284's readiness rule.
- A technique is offered only on its Paths, and a Tradition grant restricts which Traditions may learn it (#4555).

## Existing pieces to build on

- The vow page, kit view, combo map and power preview from #4843 (`src/web/admin/vow_builder/`, `kit_view/`, `combo_map/`).
- `vow_added_effects_on_technique` and `vow_added_effects_on_techniques` (`world/covenants/added_effects.py:270`). The player-side display can read what a vow adds through them.
- `VowAddedEffect` and its condition, treatment and damage rows from #4573 Part D.
- `CovenantRoleTechniqueSpecialty` (vow boost by function tag), `VowSituationalPerk` and its situation library and beneficiary, `CovenantRoleGiftGrant`, the five `CovenantRole` switches, sub-role resonance versions and their crossing ceremony.
- `TechniqueTreatment` (mend), `TechniqueRemovedCondition` (remove), the technique builder's design budget, `cached_effect_summary`, and `technique_effect_authoring_gaps`.
- The Required content dashboard links from #4553 point at the Technique list and its bulk cast template action. They move to the workbench, and the bulk action goes.

## Not in scope

- Authoring the content itself. A separate authoring task follows once the tools work. It will say whether each piece blocks release and what it blocks.
- Turning the five existing switches into rows.


--- comment 2026-10-22 by TehomCD
Scope change: the vow added-effect row itself (the model and its cast wiring) moves to #4573 Part D, which ships first with plain admin inlines. This issue keeps the workbench, vow board, vow page and player-side screens, built on top of it. Also in scope here: the technique builder's applied-condition rows have no target field, so it cannot author an ally-targeted condition.


<<<ISSUE #4647>>> Alpha authoring walkthrough: registration to playable stories and level 2
labels: authoring | assigned:  | opened 2026-10-24 | updated 2026-10-25

## Goal and working agreement

Be ready to begin inviting alpha players by **Monday, October 26, 2026**. Work in dependency order: registration → character creation → social scenes → a GM-run story scene for a table → combat and progression through a possible level 2.

This is the master walkthrough queue, not a claim that production has been audited or that all entries can be finished by Monday. Advance one entry at a time with the owner, slowly, on production. Author actual content together; do not bulk generate placeholder prose. Reuse existing issues; split a new authoring issue when a live audit identifies an uncovered, concrete batch. Track implementation blockers separately.

**Production is the master copy (ADR-0237/0238).** Use the production admin/workbench; never load the retired content corpus or run seed/reset actions against this populated database.

### Evidence as of October 24
- Live public /register displays the expected invite-only notice.
- Live staff inspection completed for entry 0.1: registration_open=False; /staff/invites loads with issue-invite and verification-link controls; two existing invites show redeemed; the unfiltered Account Mail Failures list contains zero records. These observations do not prove current mail delivery or a fresh signup journey.
- Code implements per-email expiring single-use invites, resend/copy-link support, mail-failure records, and staff-generated verification links.
- Existing issues below describe earlier production-copy findings; their counts and gaps must be checked live before editing.
- Stage-2 Paths unlock at level 3 (#2829); they are outside the level-2 endpoint.

## Wave 0 — Can an invited person register?
No content sweep begins before the account path is understood.

- [x] **0.1 Inspect staff invitation readiness.** Open /staff/invites and registration config. Confirm staff can issue invitations while public registration stays closed. Inspect recent mail failures. Record live findings, without contacting anyone.
- [x] **0.2 Rehearse one invited account journey with an owner-designated test inbox.** Staff issue invite → received message or documented copy-link fallback → invite URL → username/email/password validation → successful account creation → invite redeemed once. Send only to the explicitly designated test address. Account/password entry is completed by the human where required.
- [ ] **0.3 Verify email and sign back in.** Received verification link works; staff verification-link fallback is available if mail fails. Test logout/login and access to character creation. Record any code/config failure separately.
- [ ] **0.4 Review the minimum welcome instructions.** Invitation/verification copy, how to begin, alpha reset expectations, feedback route, and where a stuck tester gets staff help. Confirm the links actually work.

**Gate:** a fresh invited tester can reach character creation with a verified account. Public signup being closed is intentional, not itself a failure.

## Wave 1 — Finish character generation
Audit the full exposed offering. Virtually all Gifts, Traditions and techniques need substantive review, not merely removal of a placeholder marker. Do not silently reduce the available catalog; agree explicitly if any option must wait.

- [ ] **1.1 Capture the live CG offering and dependency map.** Starting areas, Beginnings/species, each Beginning's assigned route, Paths, Traditions, Gifts, technique pools, and required configs. Use /admin/_ops/ Required content plus the actual player flow. Record missing, placeholder, invalid, and finished separately.
- [ ] **1.2 Establish the game clock and opening date if missing.** #4027. Choose the lore-consistent IC year, checking species/heritage appearance dates and age bounds, then verify the clock responds. Do this before making the rehearsal characters whose birth years matter.
- [ ] **1.3 Author origins and heritage.** Opening-area/room descriptions; Beginning pitches and restrictions; species descriptions and mechanical grants; languages and valid age/appearance choices. Verify every offered choice leads onward.
- [ ] **1.4 Author lineage and life history.** Beginning-to-route links, family templates/available families, any offered vacancies, prompts, priced answers, life-stage beats and granted connections/distinctions. Verify at least one complete route through each exposed Beginning.
- [ ] **1.5 Review distinctions and other CG offers.** Names, descriptions, costs/ranks, exclusions, grants, modifiers and placement in CG. Include appearance and Actor's Sheet offers, enemy reasons and introduction hooks where exposed. Verify prices and choices resolve.
- [ ] **1.6 Author starting Paths.** Identity/pitch, technique skill, aspects, budgets and starting grants. Confirm a valid starting kit for each offered Path.
- [ ] **1.7 Rework Traditions one at a time.** Pitch, neutral lore, Beginning availability/sponsorship, Gift grants, restrictions, teachings and any starting obligations. Do not just polish old placeholder wording.
  - [ ] Since #4659, a Tradition's Gift grant rows mean "Gifts its teachers favor" (more magical training at creation, easier Academy courses), and each Tradition also has favored affinities. Set both deliberately for every Tradition. **Metallic Order** first: its 17 Gift rows were copied from Unbound by an old seed, so every Metallic Order student currently gets the Gift bonus until they are trimmed to the Gifts it actually favors. Edit in the Tradition admin's Favored gifts and Favored affinities (#4665).
- [ ] **1.8 Rework Gifts one at a time.** Identity and scope, resonance support, linked lore, granted access, and coherent technique families.
- [ ] **1.9 Rework techniques one at a time within each Gift.** Purpose, player-facing text, function, targets, costs, check/resist rules, concrete effects, duration, outcome/consequence text, and any price/flourish/form personalization. Ensure actual cast behavior matches the text. #4565 is an open tooling/readiness dependency: check deployed behavior before using a readiness rule or bulk action.
- [ ] **1.10 Wire every intended starting kit.** Path Gift Grants and Tradition restrictions; #4563. Check the actual eligible pool and pick budget for each offered Path/Tradition/Gift combination. A row existing does not make it selectable.
- [ ] **1.11 Finish CG resonance and anima choices.** Resonance descriptions/identity, supported Gift resonance, offered anima stat/skill combinations and necessary templates/config. Verify finalization grants the selected Gift, techniques, thread and personal anima ritual.
- [ ] **1.12 Resolve CG reading and instructions.** CGExplanation text, readable codex links (#4364), prerequisites and clear pick instructions. Keep discovery-only lore private; do not make all entries public as a shortcut.
- [ ] **1.13 Rehearse submission through arrival.** Fresh-account draft → resume → all stages → submit → any required staff approval → active character in the intended room, with usable sheet, resources, languages, equipment and magic. Audit every exposed combination's dependencies; use representative live characters for materially different routes.

**Gate:** all offered character choices have authored meaning, valid mechanics and reachable completion. A newly created character can enter play. Record any deliberately deferred options explicitly.

## Wave 2 — Minimum social roleplay, including magic
Scope is what the alpha characters can actually do in a social room. Include consequences of their exposed magic even if those consequences cross into conditions or recovery.

- [ ] **2.1 Author the starting social spaces.** A small connected set of places with descriptions, usable arrival routes, locations/seating as needed, basic context and playable hooks.
- [ ] **2.2 Review every reachable social check.** Stat/skill/specialization/aspect composition, difficulty/rank/outcome tables, consequences and player/target prose. Include persuasion, deception, insight, intimidation, performance, etiquette and gossip only where actually exposed. #4499 covers cleanup, not this complete composition pass.
- [ ] **2.3 Author consent and resistance dependencies.** Categories/defaults, hostile-social consent, resist checks and target-visible results for exposed actions; verify accepted and refused targeting.
- [ ] **2.4 Author the social magic subset.** Every offered noncombat cast's actual effects and limits: perception/revelation, expression/illusion, influence, language or other available powers. Link the checks, conditions and consequences needed by those casts.
- [ ] **2.5 Author resonance gain and settlement content/config.** Claimed resonances, scene/pose endorsement or other enabled gain routes, room resonance where needed, caps/settlement, feedback and any boon/consequence pools. Verify a legitimate scene interaction yields the configured result.
- [ ] **2.6 Author anima recovery and rituals.** Personal anima ritual presentation, check config, costs/gain, participation, outcomes and practical repeat use. Shared/other rituals only if exposed for this wave. Review factory ritual leftovers in #4389.
- [ ] **2.7 Finish reachable magical risk and recovery.** Soulfray stages/pools, durations, recovery and other consequences reachable through the social magic subset; #4138 and #4389. Follow effects all the way through, not just the happy path.
- [ ] **2.8 Rehearse a two-player scene.** Join, pose, interact, make social checks, cast, endorse/gain resonance, recover anima, finish and reread the scene. Verify private information remains private.

**Gate:** two fresh alpha characters can sustain a social scene and use its enabled mechanics without invented GM rules or placeholder outcomes.

## Wave 3 — One GM can run a story scene for a table
Start with one complete playable packet rather than a large library.

- [ ] **3.1 Author a starter story and scene brief.** Premise, stakes, invitations/table entry, expected context, boundaries and an achievable opening.
- [ ] **3.2 Author its people and places.** Named NPC motivations/voices, roles, relevant checks/resistance, scene locations and usable objects.
- [ ] **3.3 Author challenges and branches.** What players can attempt, valid methods/capabilities, difficulties, contributions, success/failure/partial outcomes and consequences. Use authored catalogs and supported adaptations; do not depend on improvised mechanical invention.
- [ ] **3.4 Author discoveries and their delivery.** Clues, pools/reveals, player-safe text, prerequisites and links to neutral codex entries. Verify acquisition produces actual readable knowledge.
- [ ] **3.5 Author endings and reward definitions.** Branch-sensitive resolution, deeds/Legend/rewards where used, follow-up hooks and replay/repeat policy.
- [ ] **3.6 Rehearse the GM/table lifecycle.** Create/run scene in a story, seat participants, use NPCs/challenges, resolve outcomes, distribute discoveries, close and inspect player receipts.

**Gate:** another GM can run the packet from its authored content, and each player receives the correct outcome and discoveries. A noncombat packet may satisfy this gate.

## Wave 4 — Combat, missions, Legend and a possible level 2
Expand after the earlier gates. This is the eventual alpha endpoint, not a reason to author higher tiers now.

- [ ] **4.1 Choose and author the first combat packet.** Small enemy roster, attacks/defenses/checks, AI/telegraphs where used, equipment/WeaponClasses (#2892), positions/map if needed, and stakes. Reuse Wave 1 techniques.
- [ ] **4.2 Author reachable combat dependencies.** Conditions, resistance, wounds/defeat/recovery, healing, escape and encounter outcomes; covenant vows/perks only to the extent exposed. #4565 is relevant tooling, not completed content.
- [ ] **4.3 Author one complete mission.** Eligibility, offering/entry, scenario, steps and challenges, discoveries, success/failure endings, cooldown/repeat limits and reward routing.
- [ ] **4.4 Author Legend and XP award/settlement requirements.** Deed kinds, actual awards, magnitude/settlement config and any gates the packet needs. Verify completion awards the intended receipts once and to the correct participants.
- [ ] **4.5 Author a small set of real achievements.** #2831 / #2377: firing condition, staff-authored name/flavor and a real reward; verify trigger and delivery. No automatic placeholder achievement text.
- [ ] **4.6 Author level-2 eligibility and purchase.** ClassLevelUnlock, LegendRequirement and other requirements, XP price/unlock catalog, and readable guidance. Legend qualifies and is not spent; XP purchase is a separate gate.
- [ ] **4.7 Author the Durance route.** Ritual/config, eligible higher-level officiant or reachable training site with trainer-of-record, testament/session expectations and completion effects.
- [ ] **4.8 Rehearse the complete loop.** Fresh level-1 character → story/mission → discoveries/readable codex → achievement/reward → Legend and XP → unlock purchase → Durance → level 2 with correct resources and receipt.

**Gate:** the authored content makes this complete loop attainable under intended rewards, without staff granting progress by hand. #2829 advanced Paths start at level 3 and are deferred.

## How each walkthrough entry is closed

1. Open the exact live row or smallest coherent linked group; inspect its current text, mechanics and consumers.
2. State the one decision needed now. The owner and assistant author it together.
3. Save the agreed edit in production and read it back.
4. Exercise its player-facing behavior and dependencies; record evidence and any residual issue.
5. Mark only that entry complete. Present the next single entry.

A green Required-content sentinel proves the declared presence/shape check, not prose quality or a complete player journey.

## Current position

**Paused at 0.3 — account recovery and login defects, October 24.** The owner-designated test invitation was delivered, the owner registered, and production now shows that invitation redeemed. The verification email arrived. The owner reported verification success followed by a forced redirect to a blank home area. Subsequent username/email login attempts returned HTTP 400 `username_password_mismatch`; a recorded-password mistake remains possible. Password recovery was missing, so login and character-creation access are not yet passed.

Fix PR: https://github.com/Arx-Game/arxii/pull/4652 (closes #4649 and #4650). Adds recovery pages, stable verification success, validation feedback and dark-mode contrast. A real backend journey also exposed stale allauth verified-email caching on identity-mapped accounts; the PR refreshes it at login. Local checks: 69 frontend tests, 75 registration tests, 16 verification/login integration tests, typecheck/build and repository hooks. CI/review/deployment and the production recovery rehearsal remain pending.

**Next single step after deployment:** the owner requests a reset for the existing test account, sets the new password themselves, then signs in. Keep 0.3 unchecked until verified login reaches character creation. User constraint: do not delete anything; preserve the test account and authored content.



<<<ISSUE #4760>>> Modifier lanes beyond checks and stats: tune after the combat audit
labels: priority:later, needs-design | assigned:  | opened 2026-10-27 | updated 2026-12-09

## Goal

Bring the remaining modifier lanes onto the level-and-size model that checks and stats use, once we know how those quantities should work.

## Status on 2026-12-09

Previously this issue waited on the combat audit, #4759. That audit finished on 2026-10-31. PR #5437 (merged 2026-12-07 for #5424) then moved the core combat quantities onto levels. Now level tables set damage, toughness, healing, barrier pools and anima cost (ADR-5424-B). The lanes of those tables are listed in `ModifierLane` (`world/checks/constants.py:143`). The function `collect_level_terms` reads them (`world/mechanics/level_terms.py:145`). That function has six targets: attack, defense, toughness, damage, healing and barrier (`LevelTarget`, `world/checks/constants.py:287`).

The lanes below are marked against the code on 2026-12-09. The lanes not yet on levels are what this issue still covers.

## Background

#4551 moved check and stat modifiers onto a value table by (level, size), with a light taper on piles and an untapered vow step. These lanes used authored fixed amounts when this issue was filed:

- **Cast power, including the percent buffs `power_multiplier` and `team_damage_percent`: not moved.** They still compose as one percent multiplier stage on the cast's power (`_apply_power_multiplier_stage`, `world/magic/services/techniques.py:486`).
- **Technique intensity and control: moved.** Both are levels, and a cast's anima cost is its base cost times a multiplier read at the gap between them (ADR-5424, `anima_cost_multiplier` at `world/magic/services/techniques.py:877`).
- **Damage bonuses: moved.** A boost is a sized modifier that adds a share of a level to the hit's damage level, and the damage is read from the `DAMAGE_MIN` and `DAMAGE_MAX` lanes (`damage_range`, `world/checks/levels.py:132`).
- **Damage over time: not moved.** A condition's damage over time is still a flat `base_damage` per tick (`ConditionDamageOverTime`, `world/conditions/models.py:1581`).
- **Damage-type resistance: moved.** Resistance adds levels to toughness (`resistance_levels`, `world/combat/services/damage_level.py:696`), and an NPC reads it from a `ResistanceProfile`.
- **Armor soak: partly moved.** A player's worn armor adds to toughness as a share of a level at the armor's level (`_armor_toughness_levels`, `world/combat/services/damage_level.py:764`). The flat `base_armor_soak` column is still on the item template (`world/items/models.py:634`). It still feeds `effective_armor_soak` (`world/items/models.py:1486`). A technique's derived amount reads that soak (`target_soak_of`, `world/combat/services/damage/soak.py:50`), and armor wear (`wear_armor_that_stood`) uses it too.
- **Barriers (absorb pools and ramparts): moved.** When this issue was filed, the pools were fixed at 20 and 24. Now a barrier pool is read from the `BARRIER_POOL` lane at the owner's level plus its barrier terms (`world/magic/services/effect_handlers.py:314`, `world/combat/services/encounter/sustained_absorption.py:56`).
- **Healing: moved.** Healing is read from the `HEALING_MIN` and `HEALING_MAX` lanes (`healing_range`, `world/checks/levels.py:140`).
- **Maximum health: not moved.** PR #5437 seeded a `HEALTH` lane, but nothing reads it yet. Maximum health is still `base_max_health` plus flat thread bonuses (`recompute_max_health`, `world/vitals/services.py:2102`).
- **Capabilities (movement, flight): not moved.** A technique's capability grant is still a flat `base_value` with an intensity multiplier (`world/magic/models/techniques.py:1133`).
- **Turn order and aggro: not moved.** `collect_level_terms` has no target for them.
- **Battle command: not moved.** `collect_level_terms` has no target for it.
- **Economy levers (income, reputation, relationship gain, fatigue cost, travel speed): not moved.** `collect_level_terms` has no target for them.

Each remaining lane's table needs a baseline (the typical amount at each level), and that baseline depends on how the underlying quantity should play. Not designed yet.

#4551 section 5.5 has the lane inventory with file references, checked against code on 2026-10-23.



<<<ISSUE #4779>>> Character sheet: staff-only notes section with open slots for distinction figures
labels: needs-design | assigned:  | opened 2026-10-27 | updated 2026-10-27

## Discovery assessment

Outcome: staff and GMs have a private place on each character sheet to keep track of things, including an open slot naming who a distinction's connected figure is (a Rival, an Imaginary(?) Friend, a patron).

Success signal: a staff member opens a character's sheet, sees a staff-only notes section, and can record against a distinction such as Rival who the rival is, without that being visible to the player or other characters.

Stakeholder provenance: ApostateCD (maintainer), 2026-10-27, during the character-creation card pass. Rival is now a 5 point disadvantage with no mechanical penalty, and Imaginary(?) Friend a 5 point advantage with none; both are carried entirely by a figure a seeded NPC or staff fills in. He wants "some spot where as staff I could detail who someone's distinction connections like that are to."

Impact: character sheet (new staff-only section), permissions, possibly a model linking a staff note to a CharacterDistinction. Privacy-sensitive: the section must never reach a player-facing payload. Reversible.

Lane rationale: standard. It adds a sheet surface and a visibility rule, and what the section holds (free notes only, or structured slots per distinction) is the maintainer's call.

<!-- discovery:lane=standard;state=awaiting-stakeholder -->

## Observations

- Rival and Imaginary(?) Friend carry no stat; their whole content is the figure and the hook, per the "a card that is a person carries no stat" rule in the creation authoring plan.
- Not yet checked against code: whether a staff-notes surface already exists on the sheet or on `CharacterDistinction`.

## Open questions for the maintainer

- Free-text notes only, or a structured open slot per distinction (distinction, named figure, notes)?
- Who can read and write it (staff only, or the character's assigned GM too)?
- Does the slot link to an NPC/persona row when one exists, or stay prose?

Scope was not verified against code (`verify-against-code` still owed before any spec).



<<<ISSUE #5034>>> Red-team Arx and penetration-test infrastructure before production launch
labels:  | assigned:  | opened 2026-11-09 | updated 2026-11-09

## Goal

Before opening Arx to production users, assess the application and its supporting infrastructure from an attacker's perspective, remediate findings, and make an explicit launch decision on any remaining risk. The deployed environment may already hold durable data, so define the launch gate and test safely around that data.

## Scope and work

- [ ] Inventory the in-scope application, APIs, game connections, admin/staff interfaces, hosting, network, databases, storage, CI/CD, secrets and third-party integrations. Define exclusions, ownership, test accounts and rules of engagement, including provider permissions, data handling, rate limits and stop conditions.
- [ ] Perform application red-teaming, including authentication and account recovery, authorization and privilege escalation, cross-account access, private player/staff information, session handling, input and injection paths, uploads and abuse of game or administrative workflows.
- [ ] Perform conventional infrastructure and network penetration testing, including exposed services, configuration, identity and access, secrets, deployment pipeline and relevant cloud/host controls. Include an independent external assessment where feasible.
- [ ] Evaluate [ARTEX](https://github.com/BaaRai/ARTEX) as a possible starting point for authorized automated testing: assess suitability, deployment, data sent to model providers, licensing and operational risks; run it within the agreed scope if appropriate. Automated results supplement manual testing.
- [ ] Document coverage, evidence and severity; track findings privately where disclosure would expose exploitable details. Assign owners and remediation deadlines, then retest fixes.
- [ ] Record residual risks and obtain an explicit go/no-go decision before launch. Establish a cadence for recurring testing and reassessment after significant changes.

## Done when

The agreed scope has been tested, results and coverage are recorded, critical and high-severity findings have been fixed and verified or explicitly accepted by the responsible owner, and remaining risks have owners and a documented launch decision.


<<<ISSUE #5070>>> Founding and exploration: should players settle county pips and grow a manor into a barony
labels: needs-design | assigned:  | opened 2026-11-11 | updated 2026-12-05

## Status on main, 2026-12-05

- Previously this issue waited on the first two slices of #5069. Now #5069 is closed and the roadmap records its four slices as shipped (#5071, #5076, #5078 and #5080 in `docs/roadmap/ROADMAP.md:94`), including the county population formula, terrain capacity, dormancy and regional events.
- Nothing else in the issue has changed: founding and exploration are still unbuilt, and every call below is still the owner's to make.

## Question

Should players be able to found and grow land on the world map, from a manor or village on an empty county pip up to a new barony, drawing people from the county's rural population, with abandoned player-founded land decaying back to the wilds?

Filed as a design question, not as work: the owner ruled on 2026-11-11 that founding and exploration are "their own issue, I would rather take my time on those since a lot of calls there." Nothing below is decided except where it says so.

## Verified against code (2026-11-11)

- No sub-barony holding exists: grep for manor, hamlet, village, homestead, settlement across `src/world` and `src/actions` finds nothing outside legend prose. `[ABSENT]`
- No player path to found land: the only domain creators are staff Almanach actions (`almanach_plant_rung`, the carve actions) and the CG house definer's `HoldingChoice.CREATE` (`world/societies/houses/almanach.py:1201-1242`), which plants a seat for a defined house, not a settlement on open ground. `[ABSENT]`
- The ground exists: `AreaFootprintPip` holds one row per pip for the lowest area holding it, so a county's open ground between its baronies is already the county's by construction (`world/areas/worldmap/models.py:132`, ADR-0328). `TerrainPip` gives every pip a terrain (`:104`). `[BUILT & WIRED]`
- `HouseState.GENTRY` exists (`world/societies/houses/constants.py:121`, ADR-0313) and nothing founds or promotes into it. `[BUILT, NOT WIRED]`; its role is the house that holds land and no title, which is exactly the founder.
- The pool it would draw from is specified in #5069 (county rural population with terrain-set capacity, population as a read-time formula). ~~This issue is sequenced after #5069's first two slices.~~ [#5069 is closed (2026-11-12) with all four slices shipped, so the sequencing no longer holds.]

## The owner's working model (from the 2026-11-10/11 conversation)

- Pips can be developed, at most one thing per pip, but overwhelmingly stay empty; a county should feel like open land.
- A PC establishing something on a county pip defines it out of the county's offscreen rural total; the holding's people come from the pool and return to it when the holding is reclaimed.
- Growth runs manor or minor village, then village, then barony, with the holder investing massively to make a barony; a new barony is a Title planted under the county (`plant_rung` exists).
- Arvum is the frontier for a civilization-and-survival style exploration game over unclaimed land; frontier counties have small pools so founding there is slow and worth something.
- Player-founded holdings with no active players deteriorate until the wilds reclaim them (the owner wants this; staff-made holdings never decay). Agent's guardrails, not yet ruled: an in-character year of grace, a warning at the halfway point, a countdown on the page; a small holding goes to wild, a built-up village reverts to the liege as an NPC holding rather than vanishing.
- The gang leader running a tavern and the countess running a county must never be shown each other's machinery (ruled in #5069).

## Calls to make (each a fork only the owner can call)

1. The catalog of minor holding kinds and what each does: manor, village, royal forest (controlled resource), mine camp, fishery, waystation; which are player-foundable and which are staff flavor.
2. Who may found, and where: anyone on wild ground; a count's leave on a held county; a charter from the crown; what a founding costs and whether it is an action, a mission or a project over weeks.
3. The founder's house: a new gentry organization (`HouseState.GENTRY`) per founding, or an existing commoner or noble house taking a manor; what a founder's CG looks like (an "undefined house" at gentry tier, the #4983 rule that CG defines and never founds).
4. Growth thresholds: people absorbed, coin invested, time; what a village unlocks that a manor does not; when a holding may become a barony and who must consent (the county's holder, the crown).
5. Decay: the grace, the warning, the reversion rule above, and whether decay is read-time (as #5069 does population) or a sweep.
6. Whether a minor holding ever becomes a grid place (the micro seam from #5069: a manor's hall as a `Building`, its farm as a sited development), or stays macro like a barony.
7. The exploration loop itself: how a player reaches and learns about a wild pip (the Atlas, travel on the grid, a survey mission), what danger is there (predators, afflictions, the #4060 territory rules), and what "survival" means mechanically before anything is founded.
8. The county holder's side: whether a count sees and can refuse or tax foundings in their hinterland, and how the rural tithe from a gentry manor is set (an `OrgObligation` from the manor's house to the county's, or a `Levy`).

## Related

- #5069 the dominion restructure this builds on (county pool, terrain capacity, dormancy, regional events).
- #4983 ladder, chartered fiefs and claims; #4060 territory and developments; ADR-0313 house states; ADR-0328 footprint pips.




<<<ISSUE #5103>>> A player adds family of their own after character creation
labels: needs-design | assigned:  | opened 2026-11-12 | updated 2026-11-12

## Question

How does a player add family of their own (a spouse, children, a twin, a betrothed) after character creation?

## Why this exists

The maintainer ruled (2026-11-12, during the CG walk-through) that building one's own family inside creation is confusing: a player applying through creation should not be assembling a household, and family-building belongs after creation. #5102 removes the Lineage step's Kin section (its draft validation and finalize seating with it). The named parents and their fates stay in creation.

## What exists (verified against code)

- [BUILT & WIRED] The family-tree primitives: `world.roster.services.kinship.create_person`, `record_union`, `end_union`, `separate_union`, `record_parentage`, `betrothal_union_kind`, `wedlock_union_kind`.
- [BUILT & WIRED, staff only] The Almanach's `almanach_create_kin` / `almanach_link_kin` actions (`src/actions/definitions/almanach.py`, gated by `StaffOnlyPrerequisite`) and the ruler slot's "Add family member" (`frontend/src/almanach/title/RulerSlot.tsx`).
- [ABSENT] Any player-facing way to add a person to one's own family after creation.

## Open design points for the maintainer

- Where it lives: the character's sheet, the family page, or the Almanach.
- Whether additions need staff or GM approval, or are free for some kinds (a dead spouse) and gated for others (a living heir).
- Whether these people are NPC stubs only, or can become roster characters.
- How it squares with "relationships are established in RP": which kinds are background facts and which must be played.



<<<ISSUE #5179>>> Authoring: affinities, conversion rates, the settling rite's offering, Sineating, the Mire and impulses
labels: authoring | assigned:  | opened 2026-11-17 | updated 2026-11-17

Staff authoring that follows from the Sinner, Sineater and settling work (#4751, merged as #5176, and #5177). None of this is code. Each item is a value set in admin.

## From #4751, ready to set now

- [ ] **Primal casts stop corrupting.** On the Primal Affinity page, set the corruption number to 0. The maintainer ruled that only Abyssal casts add corruption. The code already reads this number per affinity; production still holds the old value until it is changed.
- [ ] **Celestial is easy to drift out of.** On the Celestial Affinity page, set "Range before Unsettled (percentage points)" to a small number and "Each further step (percentage points)" to how wide each further step of severity should be. Blank uses the general values from the drift configuration (5 and 5). Primal and Abyssal can be left blank.
- [ ] **Conversion rates for every pair of affinities.** The Required content page now lists each ordered pair of affinities that has no conversion rate. Disowning across such a pair converts nothing and tells the player so, and embracing across it pays no direction rate. Author a rate for each listed pair: above 1 where the direction is a fall toward the Abyss, below 1 where it is a climb away from it.

## Optional, whenever wanted

- [ ] **What the settling rite costs.** The rite already refuses to run without an offering and consumes it whatever the roll. The offering is set on the rite's own Ritual page (the ritual named on the Drift correction config page), as its component requirements: a specific item, a touchstone of a minimum tier, or an item tied to the resonance the rite moves. To make settling cost more, require an item that is expensive to buy or craft, or raise the quantity. No code change is needed.

## From #5177 (merged as #5182), ready to set now

Every item has a starting value, so the bond works before any of this is tuned, except the two marked **required**.

**Sineating (Soul Tether config page)**
- [ ] **Required: the check the Sineating ritual rolls** ("Sineating check type") and its difficulty level. Until it is set, the ritual refuses with "Sineating has not been set up yet." The Required content page lists it.
- [ ] The share of earnings for each outcome of that roll (Sineating outcome awards; starting values 0.00, 0.25, 0.50, 1.00 and 1.50 from worst to best).
- [ ] How much corruption one unit moves, and how much resonance one unit earns each of them.
- [ ] The skills that add to the roll, mapped to the Sineating activity on the magic activity skills page.
- [ ] The point at which a Sineater's resistance is at its fullest.

**Settling the Mire (Soul Tether config page)**
- [ ] The Sineater's reward for absolving or condemning, as a percent of what clears.
- [ ] How far Absolve moves affection, Condemn moves conflict, and Succumb moves both.
- [ ] The Sinner's bonus when a Sineater succumbs, and the jackpot percent.
- [ ] The payout when a Sineater falls, and the extra share for the Sinner who pushed him over.

**Impulses (Corruption config page and each Resonance page)**
- [ ] **Required for the penalty: the Compulsion condition.** Author one condition that lasts for the scene and carries a check penalty that scales with severity, then name it on the Corruption config page. Until then a Compulsion shows on the character but costs nothing. The Required content page lists it.
- [ ] The stages at which Intrusive Thoughts and Compulsion begin, and the stage a Sineater's carried corruption stops at.
- [ ] How much corruption giving in to a Compulsion adds.
- [ ] The impulse words for each resonance ("Impulse text" on the Resonance page). A resonance with none uses a plain fallback line.

**Achievements**
- [ ] Achievements for the new counters on a Sinner: a Sineater succumbing to them, the amount succumbed, and a Sineater broken.

## From #5181, once its PR merges

Every number here has a working default, so nothing breaks while these are unset.

**Each Affinity page**
- [ ] The claiming verb. Suggested: gloat for Abyssal, inspire for Celestial, relish for Primal. An affinity with none uses "claim".
- [ ] Earn rate percent: how much resonance a character led by this affinity earns. Abyssal highest, Primal at the midpoint, Celestial lowest. 100 means unchanged.
- [ ] Learn rate percent: how fast a character led by this affinity fills a technique's training meter. Same ordering.
- [ ] Ritual partner fatigue: what an Anima ritual naming a resonance of this affinity does to the partner. A positive number for Abyssal (takes fatigue), a negative number for Celestial (eases it), zero for Primal.

**Kindling settings page**
- [ ] Instant percent and claim percent: how much of a kindled deed arrives at once and how much waits to be claimed. They may sum to more than 100. They start at 100 and 50.
- [ ] What the Anima ritual earns at each outcome (the "Anima ritual earns" section). With no rows, a ritual with a partner earns no resonance.
- [ ] Check each kindled strength tier's earn percent. It scales kindled deeds, and it is also the extra a ritual earns when its resonance is kindled.

## Linked issues

- #4751 (merged as #5176): one settling rite, the range before Unsettled, embrace at direction rates.
- #5177 (merged as #5182): Sineating as a ritual, the Mire, succumbing and impulses.
- #5181: earning resonance through poses and the Anima ritual, and per-affinity earn and learn rates. Its authoring items are listed above.




<<<ISSUE #5227>>> Which character-linked tables should the beta reset wipe?
labels: backend, needs-design | assigned:  | opened 2026-11-20 | updated 2026-11-21

The beta cutover command built for #3055 deletes only the tables that its list in `world/beta_reset/services.py` (`SCOPE_TABLE`) names, and nothing else. This issue asks which further tables the reset should wipe. Nothing is built on any answer.

## What the code does today

The wipe deletes the tables `SCOPE_TABLE` names: provenance-filtered rows of techniques, gifts, trait changes and distinctions, the XP and resonance ledgers, class-level advancements, achievements and discoveries, combat encounters and treatments, scenes and their interactions, journals, justice records, secrets, NPC standing, the currency ledgers and purses, and the legend ledgers. Every other table is left as it is.

## Which further tables should the reset wipe

The candidates, grouped by system, are these. Magic state: anima pools, auras, resonances, threads that are not anchored on a capstone, technique progress, motifs, known rituals, pacts, unlocks, pending offers, appetite and Sineating records, Primum sightings and sanctums. Progression: the XP balance, unlock receipts, path history, development points, weekly skill usage, specializations and training allocations. Relationships and relationship labels. Worship: standing, prayers, pledges, miracles, visions, shrines and temples. Vitals, fatigue, conditions and captivity. Forms and alternate selves. Companions, armies and military units. Items, outfits, crafting, markets, trade and vault records. Buildings, ships, room features and locations. Societies, organisations, houses and covenants. Stories, beats and GM tools. Missions. NPC dealings, assignments and tasks. Estates and wills. Events, ceremonies, voyages and tavern games. Mail, channels and boards. Consent settings. Player submissions. Roster bookkeeping such as applications, the family graph and tenure photos. Goals and justice notes.

Seven of these tables are already partly deleted because their rows cascade from a table the wipe clears: kindling, Primum call-ups, reflections, persona titles, keepsakes, NPC loans and character modifiers.

## Four more questions

**Should codex knowledge and clue knowledge reset wholesale, or does each need an origin field first?** `CharacterCodexKnowledge` and `CharacterClue` have no field that says whether a row came from character creation or from play, so the code cannot tell a creation grant from a research payoff. A wholesale reset would also remove what a character was made knowing.

**Who deletes the alpha characters that are neither roster characters, reserved original characters nor named for carry-over, and by what rule?** Character creation writes the player-created provenance and an authoring account for every player-made character, so almost every tester character is a reserved original character and survives progress-reset. What is left is an original character with no recorded author that nobody names, and a character sheet with no roster entry. The cutover deletes neither kind.

**Do organisation treasuries and the other organisation books survive the reset?** The code keeps `OrganizationTreasury`, `OrgEconomicsProfile`, `OrgIncomeStream`, `IncomeDeclaration`, `OrgObligation` and `ContributionRecord` on purpose, because organisations themselves survive. The #3055 spec lists "economy ledgers" as wiped, so the spec and the code disagree.

**Should authored clues survive a wipe of secrets?** Deleting a `Secret` cascades to every `Clue` that targets it (`Clue.target_secret` is CASCADE), and also to any `ConsequenceEffect` row tied to that secret and the `NamedOrganization` rows hanging off it. A staff-authored clue about a roster character's secret would be deleted silently. When the clue has other rows pointing at it the wipe instead stops with a database error, and six PROTECT relations can cause that: `Answer.fact_clue`, `Answer.follow_up_clue`, `CluePoolEntry.clue`, `ClueRevealOfferDetails.clue`, `StakeRewardLine.clue` and `Vision.clue`. The cutover rolls everything back and the command names the blocking model, but it cannot proceed. Staff decide whether those clues should survive (and the secrets' targets be detached), be deleted with the secret, or whether roster characters' authored secrets should be excluded from the wipe.



<<<ISSUE #5229>>> Author the worship outcome rows, intervention answers and Faith protection left by #4349
labels: authoring | assigned:  | opened 2026-11-20 | updated 2026-11-20

Staff authoring left behind by the scaled worship outcomes work (#4349). None of it blocks play: each item below says what a player gets until it is authored.

## Where to author

The award rows for the new kinds are written in the Devotion config admin page, in the award table at the bottom. Each row names a kind, a result tier and an amount. The kinds to fill are the officiant award, the Chosen anima, the intervention spend, the intervention debt and the intervention wait. A tier with no row pays 0, except the intervention wait, where a missing row uses the cooldown hours on the Divine Intervention Config page.

Each being's intervention answers are written in two places. The being's admin page has an Intervention answers field that picks a consequence pool. The pool itself, with its rows by result tier, is written in the Consequence pool admin page: Critical Failure rows are backfires, Failure rows are optional signs that give no help, and Partial Success rows are the lesser answers, one drawn by weight.

The Faith check category is written in the Check category admin page. Put the invocation check type, and any per-being override check type, in it. The botch-immunity grant for that category is a modifier target in the botch immunity category, scoped to the Faith check category. A distinction or condition that belongs to active devotion grants it, written on that distinction's effects in the Distinction admin page. The Chosen distinction does not carry it.

Each miracle's minimum result tier is written in the Miracle admin page. The field offers Success and Critical Success, and an empty field means Success. The same page lists the being's other miracles for the same danger, so every tier can be seen at once.

Miracle thresholds that sit above the prayer gate are listed on the Divine Intervention Config admin page, under miracles whose own favor threshold is above the gate. Lower the ones you want a character with less favor to be able to bring, on each miracle's own page. Existing miracles keep the threshold of 50 they were saved with, because the migration does not change authored rows.

The divine intercession threshold is a field on the Divine Intervention Config admin page. The stored value stays 50, which was the old trigger threshold. Change it there if a being should step in by itself at a different favor.

## What a player gets until each is authored

Until the spend, debt and wait rows exist, a rescue costs no favor, leaves nothing owed, and the being waits only the default cooldown hours before it will consider that character again.

Until the officiant rows exist for a tier, an officiant whose Rites result lands on that tier earns no favor with the being. The migration wrote the old flat amount, 10 by default, to the Success row only, so Success still pays and every other tier, Critical Success included, pays 0.

Until the Chosen anima rows exist for a tier, a Chosen's patron adds no anima when their anima ritual lands on that tier. The migration carried the old amount, 5 by default, to the Success row only.

Until a being has intervention answers, a roll below Success gives nothing: no backfire, no sign and no lesser answer, though the roll still sets a wait. A being with miracles and no answers is listed on the Divine Intervention Config page and flagged on the Being Service builder checklist.

Until the Faith check category and its botch-immunity grant exist, nobody is protected from a backfire. Because a being with no backfire rows does nothing on a botch, that only matters once a pool has backfire rows.

Until a miracle has a minimum result tier it is a Success-tier miracle, so no bigger miracle exists and a Critical Success brings the best Success-tier miracle.

Until miracle thresholds above the gate are lowered, a character with favor from 20 up to the miracle's threshold can roll, but no miracle is available to them, so a Success falls back to a lesser answer.

Until the intercession threshold is changed, a being steps in by itself for a character with 50 or more favor who falls. It is now a graded roll at that character's own odds and cost, where it used to be a free rescue every time.



<<<ISSUE #5233>>> Authoring: which magical items put which conditions on their wearers, mantle levels and per-use anima costs
labels: authoring | assigned:  | opened 2026-11-20 | updated 2026-11-20

## Where to author

Staff author this in the production admin. On an item's page (Items, Item instances), the new "Item worn conditions" section lists the conditions that item puts on whoever wears it. Condition templates are under Conditions, Condition templates. Mantles and their levels are under Items, Mantles.

## What to author

Magical gear can now put a condition on the person wearing it (#5074). Nothing is authored yet, so no item does anything until a staff member adds a row.

1. **Pick the items that are magical gear** and decide what each one does for its wearer. A mantle gets one row per level it grants something at.
2. **Author the condition** each item gives, if one does not exist yet. The condition carries everything the gear does: check bonuses, resistances, and the capabilities and properties that let the wearer reach new uses (a cloak that lets her step through shadow carries a movement capability and the property that move needs).
   - Set the duration to Permanent, so it lasts as long as she wears the item.
   - Untick "can be dispelled" where the condition should never come off. A dispelled gear condition stays off until she takes the item off and puts it back on.
   - A condition that gear gives cannot also be applied by a technique. The admin refuses the pairing both ways.
3. **Add a row on the item's page** naming the condition. For a mantle, also set the mantle level: the condition then works only for a wearer attuned to that level or higher. A plain enchantment on an ordinary item works for whoever wears it.
4. **Set the anima cost of its powers.** On a condition that gives a way of moving or a dodge, "Reactive anima cost" is what each use costs the wearer. She is never refused for lack of anima; she overspends into Soulfray. A cost of zero makes each use cost physical fatigue instead, so set a cost on any gear power that should wear people down. Bonuses that only add to a roll or a resistance stay free while the item is worn.

Two worn items that give the same condition give one condition. Authors who want two items to stack give them different conditions.

Nothing here changes code. When a row is saved or deleted on an item someone is wearing, it reaches that wearer at once.



<<<ISSUE #5236>>> Author the reactive condition narration lines
labels: authoring | assigned:  | opened 2026-11-20 | updated 2026-11-20

## Where to author

Open a condition template in the admin (Conditions, then Condition templates) and use the collapsed "Reactive narration" section. It has five lines, one for each moment a reactive condition can fire. Staff write each line for the conditions that have the matching effect, once the narration change for #4587 is deployed.

## What staff write

- Strike-back line: for each condition with strike-back damage or a strike-back condition. You can use {bearer}, {source} and {attacker}.
- Guard line: for each condition that has "source guards bearer" turned on. You can use {bearer} (the one guarded), {source} (the guard) and {attacker}.
- Provoked line: for each condition that has "forces attack on source" turned on. You can use {bearer} (the provoked foe) and {source}.
- Grace line: for each condition that has "prevents knockout" turned on. You can use {bearer} and {source}.
- Spent line: for each condition whose duration is "Until Used". You can use {bearer} and {source}.

A line is optional. When it is blank, players see a plain system line, such as "Cassian's Thorn Ward strikes Hired Brute back." The admin refuses a line that uses a placeholder the moment cannot fill, or that is written for an effect the condition does not have.

## What players see

The line goes to everyone in the fight. If the condition is not visible to others, or the bearer or the source is concealed, only those two people are told. Names are the faces the characters are presenting.

## Done when

Every condition that strikes back, guards, provokes, holds a grace or is used up once has the line staff want for it, or has been left blank on purpose.



<<<ISSUE #5238>>> Author charged-room band words, arrival hindrances and the match power cap
labels: authoring | assigned:  | opened 2026-11-21 | updated 2026-11-21

## Where to author

Staff author the charged-room rows in the Django admin, on two pages. The Resonance environment config page holds the charge steps and the most match power a cast can gain. The Resonance alignment boon tier page holds the arrival hindrance for each opposed pairing where the place acts, and each hindrance needs a condition template of its own. Room resonance rows are set in the builder's Resonance panel, as they are today.

## What to author

1. **Charge steps.** Four placeholder steps came with the change (Faint from 1, Marked from 25, Heavy from 60, Overwhelming from 100). Rename them, set the real Starts at values so each step takes more charge to reach than the one before, and set Match power and Corruption per round on each.
2. **The cap.** Set "Most match power a cast can gain" on the config page. It starts at 6.
3. **An arrival hindrance for each opposed pairing where the place acts.** With the seeded affinity table these are five pairings: a Celestial visitor in an Abyssal place, a Celestial visitor in a Primal place, an Abyssal visitor in a Celestial place, a Primal visitor in a Celestial place, and a Primal visitor in an Abyssal place. For each, write one condition template per gradation and one tier row per condition with its Min magnitude. The tier's player description is the line the visitor reads on arrival, so write it for the pairing and never name a resonance. The Required content page lists each pairing that has no tier yet.
4. **The Primal visitor in an Abyssal place.** Its tier text is how the visitor learns the place is working on her, so it says that staying is what changes her. The corruption itself comes only from the charge steps' Corruption per round.
5. **Corruption conditions.** A Primal visitor who lingers takes corruption in the place's resonances. Corruption stage conditions for those resonances are authored the same way as for any other corruption.
6. **Room resonance rows.** Charge the rooms that should read as magical, in the builder's Resonance panel.



<<<ISSUE #5249>>> Set the instruction bonus on each Academy training offer
labels: authoring | assigned:  | opened 2026-11-21 | updated 2026-11-21

## Where to author

In the Django admin, open NPC services, then Train offer details. Each teachable technique at an Academy trainer is one row, and each row has an "Instruction bonus" number beside Learn AP cost and Gold cost.

## What to set

The instruction bonus is the number of check points an Academy trainer's teaching adds to every training session the learner runs on that technique. The trainer is never present at a session, so the number is copied onto the learner's training meter when she accepts the offer. Changing it later affects only learners who accept afterwards.

Every row starts at 0, which adds nothing. A learner who pays an Academy trainer already skips the self-study penalty whatever the number is. A staff member who wants a trainer to teach better than that sets a positive number on that trainer's rows.

The Great Archive librarian's offers are Academy offers as well and follow the same rule. Leave their number at 0 if the librarian should teach no better than a learner studying alone.

Two related things staff already author and should check for the same technique: the skills mapped to technique learning in the Magic activity skills table, and the casting skill on each Technique style page. The technique's style skill now joins the learning roll once, so a style with no skill adds nothing.

Filed from the work that adds the Academy instruction bonus and the technique's own skill to the learning roll (issues 2741 and 2740).



<<<ISSUE #5250>>> A paused, sped-up or jumped clock makes domain population and sun exposure count the wrong time, and staff should choose whether domains change across a jump
labels: bug, backend, needs-design | assigned:  | opened 2026-11-21 | updated 2026-12-23

## What is wrong

Domain population and sun exposure measure in-game time by taking a stored real time and converting it through the clock's **current** anchor. The clock's anchor moves every time staff pause, resume, change the speed or set the date, so the conversion gives the wrong answer after any of those.

Found while reviewing the spec for the staff game clock page (#5248), verified against `main` on 2026-11-21. It is filed separately on the owner's word, because it needs a product decision of its own (below).

**Where.**

- `world/societies/houses/demography.py`, `populations_now` (lines 78 to 82): `clock.get_ic_now(real_now=domain.population_rebased_at)` and `clock.get_ic_now(real_now=moment)`, and the months between them drive growth toward capacity. `ic_months_between` (line 42) does the same through `get_ic_date_for_real_time`.
- `world/species/services.py`, `_sun_escalation_bonus` (lines 170 to 174): `get_ic_date_for_real_time(instance.applied_at)` against `get_ic_now()`.
- `GameClock.get_ic_now` (`world/game_clock/models.py:62`) returns the anchor when paused, and otherwise `anchor_ic_time + (real_now - anchor_real_time) * time_ratio`.

**What happens.**

| Staff action | What these two readers see | What should happen |
|---|---|---|
| Pause | No time passes while paused. Correct so far. | The same. |
| Resume | The whole pause is counted at once, at the time ratio, because the stored real time is now far behind the new anchor. A clock paused for a week grows every domain by three in-game weeks the moment it resumes. | Nothing counted for the pause. |
| Change the speed | All the time since the stored real time is re-counted at the new ratio, including the time that passed at the old one. | Only time after the change runs at the new ratio. |
| Set the date (a jump) | Nothing: the elapsed time is always real time times the ratio, so a twenty-year skip grows no domain at all. | A staff choice, below. |

The production clock was created paused on 2026-11-21, so the Resume row is live: resuming it counts the pause for every domain that has a `population_rebased_at` before the resume.

## The decision this needs (owner, 2026-11-21)

When #5248 was approved the owner said that "I do not want domains to change" and "I want domains to change" is another of the important options on a clock change, beside whether characters age. So a jump of the date should let staff choose whether domains live through the skipped time (population moves toward capacity across the gap) or stay as they are.

Open points for the design:

- Whether the choice is one switch on the Set the date dialog beside the characters' one, or follows it.
- Whether a backward jump can ever change domains, or always leaves them alone, as it does characters' ages.
- Whether sun exposure and any other elapsed-time reader follow the domains' choice or are simply made correct (a jump is not time spent in the sun).

## What a fix looks like

The readers need in-game elapsed time that is true across anchor changes. Two shapes worth weighing in the spec: store an in-game timestamp beside the real one (`population_rebased_at` gains an in-game twin, written from `get_ic_now()`), so elapsed time is a subtraction of two in-game dates and a jump is visible to it; or re-base the stored values inside the clock services whenever the anchor moves (`pause_clock`, `unpause_clock`, `set_time_ratio`, `set_clock`), which is where the "domains change or not" choice would be applied. A sweep for any other reader that converts a stored real time through the anchor belongs in the same work (`get_ic_date_for_real_time` has callers in `societies/association.py`, `actions/prerequisites.py` and `events/services.py`).

## Done when

- A clock paused for any length of time and then resumed changes no domain's population and no one's sun exposure.
- A speed change does not re-count past time.
- A jump of the date changes domains or leaves them alone as staff chose, and the Recent changes list on the staff clock page says which.


--- comment 2026-12-23 by TehomCD
The pause, resume, and speed-change part of this issue is now #5674, and PR #5696 fixes it. The clock counts the in-game time that passed from its own recorded changes, so a pause adds nothing and a speed change does not re-count earlier time. The same fault in two more places is fixed there: how long somebody still counts as tied to an organization, and how long a dead character may speak.

**What stays open here:** whether staff may choose that domains live through the time a new date skips, with the three open points listed above. PR #5696 leaves a change of date as it was: it adds no in-game time to a domain or to sun exposure. `GameClockHistory` has a row for each change of date, so the choice could be stored there.

**Correction to the table above:** the paused case was not correct before. While the clock was paused, a holding dropped back to its last recorded population, and the growth from before the pause returned only on resume.



<<<ISSUE #5309>>> Author the affinity skills, bonus check and award table for Villainy, Heroism and Reflection (#5308)
labels: epic:magic, authoring | assigned:  | opened 2026-11-24 | updated 2026-11-27

Staff authoring left by #5308 (Villainy, Heroism and Reflection). Until staff set these up, every gain and spend behaves exactly as before, apart from trickles, which now wait for the anima ritual.

- [ ] **Create the three Magic skills:** Villainy, Heroism and Reflection.
- [ ] **Link each skill to its affinity** in the Affinity admin: Villainy to Abyssal, Heroism to Celestial, Reflection to Primal.
- [ ] **Set the Abyssal spend floor** (`spend_worth_floor_percent` on Abyssal) to the least percentage an Abyssal pull or kindled cast is worth, whatever the check rolls. A high floor keeps the Abyssal option in a cast tempting. The other affinities can stay at 0, which sets no floor.
- [ ] **Author the bonus check type** with exactly one stat, and set it as `bonus_check_type` on the resonance gain config. Then set `bonus_difficulty_level` on the same config. Nothing rolls until the check type is set.
- [ ] **Fill the resonance check award table**, one row per check result. Each row names one check result, the percent that result adds to an earned gain (0 adds nothing), and the percent a spend is worth (100 means unchanged). A result with no row adds nothing and leaves a spend at 100.
- [ ] **Set a default stat for each kind of gain** the game awards without a roll of its own, such as combat deeds, treatment, standoff endings, clashes, mission rewards, endorsements and the entrance flourish.
- **Nothing to set per Tradition.** Once the three skills exist in the Magic category, any character can train any of them with her magic training in creation. No admin field ties one of the three to a Tradition. A Tradition's favoured affinities still give its students extra magical training.
- [ ] **Make outfit accents for the skills:** mark each skill's modifier target as styleable, so crafted pieces can carry +Villainy, +Heroism or +Reflection.
- [ ] **Tie a mission theme to each Celestial and Abyssal resonance whose deed a mission option can offer.** Add a kindling situation of the kind "What the scene is about" on the resonance and pick the theme. A character who takes an option carrying that theme earns the resonance whether or not she holds it yet, because choosing the option is her intent. Every other kindling situation feeds only a character who already holds the resonance, and so does every situation on a Primal resonance. A character can also earn a resonance she does not hold through a pose that reaches for it and is endorsed, or through an entrance flourish.






<<<ISSUE #5318>>> The sheet colours what only its own player can see
labels: frontend, needs-design | assigned:  | opened 2026-11-26 | updated 2026-11-26

## The direction

The owner (ApostateCD), 2026-11-26, while settling what a player's own sheet shows (#5206): "What a sheet shows to its own player is everything but GM and staff notes. Therefore, a player always sees the secret for them even if other players never see it unless explicitly shared. We should probably in practice have everything that is self only color coded".

## What exists now

The in-game character sheet already marks some material as the player's own:

- The section row puts Knowledge, Estate and Growth after a "Yours only" break (`frontend/src/character_sheets/components/sheet/SectionRow.tsx`).
- The Sheet tab sets the life apart as the "Private sheet" with a tone shift and one heading (`SheetPanel.tsx`, `refsheet-private`).
- Other self-only material sits on the public tabs with no mark: the goals, the full enemy row, the beats, the secret cards in the Distinctions list, the exact height, the reputation reasons, the character's own secrets on Knowledge (#5206), and any section whose visibility tier the player has left at "self".

The copy rules (`frontend/CLAUDE.md`, #4193) forbid captions saying who may see a thing: "privacy is a tone shift or a word in the label". A colour code is that kind of tone shift.

## The question

How should the sheet colour what only the character's own player (and staff) can see, so a player reading their own sheet can tell at a glance what other players do not see? This covers which sections and rows count as self-only, whether a section opened to friends or the public stops being coloured, and the colour itself in light and dark themes. It needs a demo before a spec.



<<<ISSUE #5333>>> Author what marked acts need: the weekly table, gain fatigue, mark verbs, resonance descriptions and the marked-act stat (#5327)
labels: epic:magic, authoring | assigned:  | opened 2026-11-28 | updated 2026-11-28

Staff authoring left by #5327 (a character earns resonance by marking a pose or journal entry that points at something she did). The Required content page lists the first five items below and shows which are missing.

Until staff set these up, an act still records and a mark still pays, but nothing limits how often she marks, a gain costs nobody any fatigue, and her private line has no verb in it.

- [ ] **Fill the weekly table of marks** (Weekly mark returns). Each row reads "once she has gained at least this much from marks this game week, the next mark pays this percent". With no rows, her tenth mark of the week pays as much as her first. A row of 0 percent stops marks for the rest of the week, and she is told why. Authored mission choices, endorsements and GM tags are not counted by this table.
- [ ] **Set `Gain fatigue` on each affinity.** It is what one gain costs whoever pays for it, before any fatigue reduction that character has. The character who gains pays for a Primal gain. The character who acted pays for a Celestial gain. The character it was done to pays for an Abyssal gain, and a game-run opponent pays nothing. A payer who is too worn makes the gain smaller, and at nothing left the mark is refused without using up the act. 0 charges nothing.
- [ ] **Write each affinity's `Claim verb`.** A mark's private line opens with it: with the verb "gloat" she reads "You gloat. Your Cruelty grows by 9." Left blank, the line starts at the second sentence.
- [ ] **Check the kindled deed awards.** Every success result needs an award row above 0, because the award for the act's result is what a mark is worth. An act whose result has no award row is not recorded at all.
- [ ] **Check the strength tiers.** At least one tier needs an earn percent above 0. Without one, a mark pays only the 1 point minimum and a situation cannot suggest a resonance.
- [ ] **Add a default stat for "Marked act"** in the resonance gain source stats. The bonus resonance check uses it when the act had no stat of its own. Without the row the check falls back to its own stat.
- [ ] **Check `Recorded act days`** on the kindling config. It is how long an act she has not marked stays available to point at. It starts at 90.
- [ ] **Re-read every reason text on a kindling situation row.** A player now reads it under her act as a suggestion, for example "Suggested: Cruelty. You left Hale in the grip of Terror.", so it has to make sense to her at that moment. Where a row has no reason text the game writes its own, such as "Someone here is in trouble".
- [ ] **Retire kindling situation rows that existed only to pay.** Outside an authored mission choice a situation no longer pays anything. It suggests a resonance for an act, and she decides whether to mark it.
- [ ] **Write a description for each resonance**, with an example of an act that fits it and one that does not. The pose and journal forms show it as help text under the resonance she picks.
- [ ] **Give mission options a theme that names a resonance** wherever an option is a clear act of that resonance. The option then reads "Pays you Mercy at once" and the theme's player text before she picks it, and pays in full when she does, whether or not the resonance is in her aura.

Nothing to author for removed claiming: the claim step is gone, and with it the two percentages on the kindling config.



<<<ISSUE #5334>>> Author what each Tradition teaches, trainer Traditions and courses for the magical skills (#5326)
labels: epic:magic, authoring | assigned:  | opened 2026-11-28 | updated 2026-11-28

Staff authoring left by #5326 (a Tradition decides which of Villainy, Heroism and Reflection it teaches, and a magical skill is learned from a teacher). The Required content page has three rows for this and shows which are missing.

Until staff set these up, nobody can raise Villainy, Heroism or a fighting style's skill by training, because weekly training in a magical skill needs a mentor whose Tradition teaches it and no course exists for those skills. Every Tradition teaches Reflection with nothing to tick. Learning by use and an XP breakthrough are unchanged.

- [ ] **Tick the skills each Tradition teaches** (`Taught skills` on the Tradition). Villainy and Heroism each need at least one active Tradition that a Beginning offers, or creation offers the skill to nobody and no mentor or trainer can teach it. A neutral Tradition may teach both. Reflection needs no tick.
- [ ] **Check each fighting style's `Taught by`.** A style's skill is taught by the Traditions listed there. A style with none listed cannot be trained with a mentor or taken as a course.
- [ ] **Give each Academy trainer role a Tradition** (`Teaches tradition` on the NPC role). The three seeded trainer roles have none, and a trainer with no Tradition teaches none of the skills a Tradition decides. The role also needs a house to teach for, as any trainer does, or enrolling is refused as an authoring error.
- [ ] **Author courses for Villainy, Heroism and the fighting style skills** on trainer roles whose Tradition teaches them. A course on a role whose Tradition does not teach its skill is refused when saved. One that became wrong later shows on Required content, and nobody can enroll in it.
- [ ] **Set `Course difficulty, other Tradition`** on the Tradition teaching config. It is added to the course check for a student of another Tradition, and the menu tells her the course is harder before she pays. At 0 nothing is added and no harder line is shown.
- [ ] **Decide whether any distinction lets a character teach herself magic.** First add the modifier target the game looks for, since nothing seeds it: a target named `self_teaching` in a category named `self_teaching`. Then add an effect on that target to the distinction in the Distinction Builder. Any positive value grants it, and a larger value adds nothing. With no such distinction, nobody trains a magical skill without a mentor.
- [ ] **Give NPC mentors what a mentor needs.** A student can ask an NPC to teach her, and the GM who runs that NPC answers. The NPC can accept only when it belongs to a Tradition that teaches the skill and has a rating in it.



<<<ISSUE #5341>>> Stuff Apostate needs to add to prod (running list)
labels: authoring | assigned:  | opened 2026-11-28 | updated 2026-12-20

Updated 2026-12-16: an item for test filler in the condition tables was added. On 2026-12-05 items from #1000, #2844 and #5208 were folded in.

This is a running list of content that only Apostate writes, in the production admin. Nothing on it needs a code change.

## For agents

- **Add to this list instead of inventing a value.** When your work finds a production row that is missing something only Apostate can choose (a number, a name, a line of prose), edit this body and add a checkbox under "To write". Do not file a separate issue for it and do not fill the value in yourself.
- **Each item says four things.** It says what to write, where in the admin it goes, what already exists, and what stays switched off or free until it is written.
- **Check a copy of production before adding an item.** Say what you found and the date you looked.
- **Do not do the items.** They are Apostate's to write. Tick a box only after Apostate says it is done.

## To write

- [x] **The consent group of Seduce, and six group defaults. Do these before the next deploy.**
  - **Why now:** PR #5433 for #5412 merged on 2026-12-06. Consent settings now bind social actions, and a group's own default now applies. Production's code still ignores these values until the deploy, so the edits can be made at any time before it.
  - **Seduce:** Admin, Action templates (`/admin/arxii/actiontemplate/`). Open Seduce and set its consent category to Romantic, which Apostate chose on 2026-12-05.
  - **Three groups to open:** Admin, Social consent categories (`/admin/arxii/socialconsentcategory/`). Set Default mode to "Everyone except my blacklist" on `blackmail`, `drain` and `boon`.
  - **Three groups to keep friends-only:** On the same page set Default mode to "Friends and my whitelist" on `theft`, `receiving-stolen-goods` and `espionage`. Their rows say "Allowlist only" today, a value the old code never read.
  - **Check:** Each of those six rows shows All Antagonism as its parent. It did on the production copy of 2026-12-04.
  - **What exists:** On that copy Seduce has no consent group, and the six rows hold the values named above.
  - **If the deploy comes first:** Seduce is refused against every player character. Blackmail, Feed, Drain and the Boon asks stay closed between strangers. Theft, stolen goods and espionage allow only a player's whitelist, where today they also allow friends.
- [x] **Three pieces of consent copy on the Privacy page.**
  - **Where:** Admin, Social consent categories, the description of All Antagonism. The two mode descriptions are in code (`CONSENT_MODE_GUIDANCE` in `src/world/consent/constants.py`), marked PLACEHOLDER.
  - **What is wrong:** The All Antagonism description says "Defaults to Friends + whitelist". After #5412 the five social groups under it default to open. The descriptions for "Everyone" and "Everyone except my blacklist" were reworded by an agent and read like code ("a blacklist row refuses in every mode").
  - **Also on that page:** The descriptions of Feeding & Draining and Manipulative show issue numbers to players, "(#2853)" and "(#2170)".

- [x] **A social fatigue cost for each social action.**
  - **Where:** Admin, Action templates (`/admin/arxii/actiontemplate/`). Open a row and set the "Social fatigue cost" field.
  - **Rows:** Seduce, Flirt, Persuade, Deceive, Intimidate, Blackmail, Perform, Entrance, Boon, Feed, Drain and Restore to Sense. All twelve are 0 on a copy of production (checked 2026-11-28), so trying a social action costs no fatigue today.
  - **The value:** Apostate set it on 2026-12-04: a base cost of 1 on every social action.
  - **What the number does:** The actor gains that much social fatigue each time the action resolves, once per target. The effort the player picks scales it: very low is a tenth (never below 1), low is half, medium is the number as written, high is double, extreme is three and a half times.
  - **What the number is measured against:** Each 10 points of Composure gives 10 social capacity and each 10 points of Willpower gives 3, plus an amount for level. A character is Strained at 41% of capacity, Tired at 61%, Overexerted at 81% and Exhausted at 100%, and each of those levels takes one more point off their checks.
  - **What this does not cover:** The plain "Roll a Check" picker in a scene charges no fatigue and has no field for one. The three Technique Cast rows are magic actions and are not part of this item.
  - **Why it is wanted:** The personality quirks design (in progress, 2026-11-28) adds extra social or mental fatigue when a roll tagged with a like or a struggle fails. That extra is meant to sit on top of a base cost for trying, and the base is 0 everywhere.

- [x] **Two stage two headings reworded in character creation.**
  - **Where:** Admin, CG Explanations (`/admin/arxii/cgexplanation/`). Edit the "Text" of the rows with the keys `heritage_heading` and `heritage_beginnings_heading`.
  - **Another way, after #5346 is deployed:** the Edit switch on the stage edits a heading in place, and renames its help entry with it.
  - **What to write:** `heritage_heading` reads "Your Heritage" today and becomes "Heritage". `heritage_beginnings_heading` reads "Your Beginnings" today and becomes "Beginnings" (both checked on a copy of production, 2026-11-29).
  - **What it waits on:** Nothing. It can be done today.

- [x] **Help entries for character creation.** Help was built by #5346, merged 2026-11-29. This can be done once that build is deployed.
  - **Where:** Admin, Help entries. Each entry has a name, mouse-over text, a main text, a category and aliases. Staff can also write an entry on the character creation page itself: turn on the Edit switch at the top of a stage and press the Edit mark beside a heading or label.
  - **What to write:** An entry for each heading or field label that should explain itself, named exactly as the page shows it. "Choose Your Origin", "Heritage" and "Beginnings" are the first three. A heading with no entry stays plain, so nothing is owed for the ones left alone.
  - **Starting text:** The paragraph under a heading today is the starting text of that heading's entry. It is moved by hand: copy the paragraph from its row in CG Explanations (`/admin/arxii/cgexplanation/`), paste it into the new help entry, then empty the paragraph's "Text" and save, which takes it off the page. The in-place editor shows the heading, its paragraph and its help entry together, so the same move is a cut and a paste there. Either way the emptied paragraph is kept as an earlier version and can be restored.
  - **What exists:** The Help entries table has no rows on a copy of production (checked 2026-11-29).

- [ ] **What the shame and anger conditions do to a character.**
  - **Where:** Admin, Condition templates (`/admin/arxii/conditiontemplate/`). Open a condition and add rows under its check modifiers.
  - **Rows:** Embarrassed (lasts 2 hours), Humiliated (4 hours), Shamed (6 hours) and Angry (3 hours). All four exist on a copy of production with a name, a one-line description and a duration, and none has a check modifier, a stat rule or any other effect (checked 2026-11-30).
  - **What to write:** Which checks each condition makes harder, and by how much.
  - **What stays switched off until it is written:** A character who becomes Humiliated or Angry is marked with the condition and loses nothing. Two cards already lean on these: Hubris doubles the Humiliated penalty and Wrathful makes Angry stronger and harder to control.
  - **Why it is wanted:** The personality cards design (in progress, 2026-11-30) leans on conditions for what a failed roll does to a character. Apostate's first thought for these four is that they make social fatigue slower to recover, which no admin field can express yet, so this item may wait on that build.

- [ ] **What being drunk does to a character, and a withdrawal condition.**
  - **Where:** Admin, Condition templates (`/admin/arxii/conditiontemplate/`). Open Intoxicated, Dusted or Hazed and add rows under its check modifiers. Add a new condition for withdrawal.
  - **Rows:** Three conditions for drink and drugs exist on a copy of production. Intoxicated has four levels (Tipsy, Drunk, Sodden and Blackout), Dusted has four (Lulled, Drifting, Dreambound and Gone Under) and Hazed has two (Mellow and Blissed). None of the three has a check modifier or any other effect at any level. Hungover exists and has one effect. No condition for addiction or withdrawal exists (checked 2026-12-04).
  - **What to write:** Which checks each level of Intoxicated, Dusted and Hazed makes harder, and by how much. The withdrawal condition: its name, what it makes harder and how fast it fades.
  - **What stays switched off until it is written:** A drunk character loses nothing. The High Functioning Addict card in the personality cards design (#5381) softens these penalties and doubles how long withdrawal lasts, so it does nothing until both exist.
  - **What waits on a build:** Apostate ruled on 2026-12-04 that withdrawal comes on when a character has gone a week without the substance they are addicted to. Addiction is not built, nothing records what a character used in a week, and no card can slow how fast a condition fades. All three are part of the addiction design, #5427.

- [ ] **The stat of each starting Path.**
  - **Where:** Admin, Paths (`/admin/arxii/path/`). Open a row and set its stat. The field does not exist until #5394 is built and deployed.
  - **Rows:** The five starting Paths. The owner's values (2026-12-01): Steel gets Stamina, Whispers Composure, Voice Charm, Tomes Intellect and Chosen Stability.
  - **What exists:** A Path has no stat field today. Each of the five already names its magic skill (Manifestation, Susurration, Fascination, Incantation and Invocation) and carries two aspects (checked on the dev copy of production, 2026-12-02).
  - **Until it is written:** A cast on that Path rolls without a Path stat, and the Required content dashboard lists the Path.

- [ ] **A stealth penalty on Center of Attention, and more allure on Attractive.**
  - **Where:** Admin, Modifier targets (`/admin/arxii/modifiertarget/`) for the new target. The Distinction Builder for the two cards.
  - **The target to add first:** A modifier target in the category `check` whose check type is Stealth. The Penetration check and the Flee check each have a target of that kind. The Stealth check has none (checked on the dev copy of production, 2026-12-02). A roll already reads a card's modifier on its own kind of check, so no code change is needed.
  - **Center of Attention:** Add an effect of -20 on that Stealth target. Apostate's ruling of 2026-12-02 also gives the card 5 allure and 5 majesty and removes its +10 Presence. The card stays a 10 point disadvantage, as it is on production today. Apostate confirmed this on 2026-12-03: the Stealth penalty is big enough to outweigh the allure and majesty.
  - **Attractive:** Apostate's ruling of 2026-12-02 is that Attractive gives 5 allure for each rank. The card has three ranks, costs 1 point a rank and gives 2 allure a rank today. The price stays at 1 point a rank.
  - **What waits on a build:** Center of Attention also makes fame build half again faster, and no card can change that yet. The other card changes of the personality cards design are listed on #5381 and come here when that design is approved.
  - **Until it is written:** Nothing is switched off. No stage offers either card today.

- [ ] **Which social actions are whispered by default.**
  - **Where:** Admin, Action templates (`/admin/arxii/actiontemplate/`). Open a social action and set its default delivery.
  - **What exists:** Each social action has a default delivery: Pose (the whole room), Whisper (the target only), Table talk or Mutter. A player may override it on each use. The field's own help text says intimate or suggestive actions should be set to Whisper. All twelve social actions are set to Pose (checked on the dev copy of production, 2026-12-03).
  - **Why it matters now:** The personality cards design on #5381 may read this setting to tell which social actions rely on subtlety. Apostate named Flirt, Seduce and Blackmail.
  - **Until it is written:** A Flirt or a Seduce is posed to the whole room unless the player chooses a whisper each time.

- [ ] **Which aspects feed each check type.**
  - **Where:** Admin, Check types (`/admin/arxii/checktype/`). Open a check type and add its aspects with a weight.
  - **What exists:** 10 of the 70 check types have an aspect, and the other 60 have none (checked on the dev copy of production, 2026-12-03). The Performance aspect feeds the Command check and the Composure check. The Performance check has no aspect. It rolls Presence and the Performance skill, and the Perform action rolls it. A Troupe gives 10 of the Performance aspect and The Charmer gives 5. Apostate's view (2026-12-03) is that an aspect is general and a skill covers the act itself, so a check may rightly list no aspect.
  - **Until it is written:** A card's aspect bonus adds nothing to a check type that has no aspect row. A character with the Performance aspect gets no bonus from it on a Perform action.

- [ ] **Move 18 card effects off statistics and skills.**
  - **Why:** Apostate's direction of 2026-11-26 (#5317) is that a card gives its bonus on an aspect or on a kind of check, not on a statistic or a skill. The #5317 PR makes each of these effects count once, as a bonus on the sheet, and it stops them from adding statistics points in character creation. Which aspect or check each one becomes is Apostate's choice.
  - **Where:** Admin, the Distinction Builder for each card. After the #5317 PR is deployed, the Required content dashboard lists them under "Cards that change a statistic or a skill", each with a link to its card.
  - **Bonuses on a statistic:** Center of Attention +10 presence (already ruled to be removed, in the item above), Giant's Blood +10 strength, Neglected +5 willpower, Toughened Up +5 stability and +5 stamina.
  - **Penalties on a statistic:** Sheltered -5 stability, Spoiled -7 stamina, Urchin -10 stability, Vainglorious -10 willpower. Apostate ruled on 2026-12-09 that a lifelong physical flaw may lower a statistic. None of these four cards is a physical flaw, so by that ruling each one moves. Apostate decides whether any of them stays.
  - **Bonuses on a skill:** Hunter +10 survival a rank, Investigator +10 investigation a rank, Laborer +10 athletics and +5 survival a rank, Sailor +10 sailing a rank, Shipboard +10 sailing, Wilderness +10 survival, Witchy Youth +5 occult, Urchin +5 stealth.
  - **What exists:** These 18 effects are on 15 active cards (checked on a copy of the production dump of 2026-12-11).
  - **Until it is written:** Nothing is switched off. Each effect adds to every roll on that statistic or skill.

- [ ] **Generational Talent gives no statistics points.**
  - **Where:** Admin, the Distinction Builder, Generational Talent. Its one effect is +5 on the target `attribute_free_points`, and its text says "Grants 5 additional free attribute points during character creation."
  - **What is wrong:** A statistic is placed in steps of 10, and the budget counts whole steps, so 5 adds nothing. The card costs 100 points and gives nothing. To give five steps, the value would have to be 50.
  - **What exists:** No offer line places the card on any stage, so no player can take it today (checked on a copy of the production dump of 2026-12-11).
  - **Until it is written:** Nothing is switched off.

- [ ] **Test filler in the condition tables.**
  - **Where:** Admin, Condition templates (`/admin/arxii/conditiontemplate/`) and Condition categories (`/admin/arxii/conditioncategory/`).
  - **What exists:** Checked on a copy of the production dump of 2026-12-16. These rows carry the defaults of a test factory ("Condition N", "Category N", "Test condition", "Test stage", "Stage N"). The seed code stopped writing such rows with #2698, and these are older than that fix.
  - **Rows to delete:** The 13 conditions named "Condition 1" to "Condition 13". No row in any table points at one of them. Their categories then hold nothing: "Category 2" to "Category 14", and "Category 8" and "Category 22" hold nothing already.
  - **Conditions to move to a real category:** Soulfray, Corrupted by Arderi and Divine Intervention Cooldown (in "Category 0"), Corrupted by Despari ("Category 1"), Tether Strain ("Category 15"), Soul Tether Active ("Category 16"), Oathbound Resolve ("Category 17"), Oathbound Fury I ("Category 18"), Oathbound Fury II ("Category 19"), Oathbound Bulwark ("Category 20") and Oathbound Grace ("Category 21"). All 23 numbered categories are marked harmful, and the five Oathbound conditions are bonuses of 5 to 7, so their row in "Your conditions" takes the colour of harm.
  - **Descriptions to write:** 14 conditions have the description "Test condition": Soulfray, Divine Intervention Cooldown and the twelve Corruption Twists (Arderi and Despari, S2-0 to S4-1). Since #5562 this is the text a player reads on looking the condition up.
  - **Stage texts to write or clear:** 15 stages have the description "Test stage": the five stages of Tether Strain and the ten stages of the two Corruptions. Since #5562 a stage's description is the line the bearer is told on reaching the stage. An empty box tells nothing.
  - **Stage names to write:** The Corruption stages are named "Stage 1" to "Stage 5" on Arderi and "Stage 6" to "Stage 10" on Despari, so a character at the first step of Despari's reads "Corrupted by Despari · Stage 6".
  - **Timers to clear:** The same 15 stages carry "Rounds to next" of 2 beside their severity thresholds. PR #5567 for #5566 makes that timer do nothing on a stage with a threshold, so this can be done at any time.
  - **Until it is written:** Nothing is switched off. Soulfray, Corruption and Tether Strain are TehomCD's systems, so their texts may be TehomCD's to write.

- [ ] **Conditions marked helpful or harmful by their old category.** Not possible until PR #5569 for #5568 deploys.
  - **Where:** Admin, Condition templates (`/admin/arxii/conditiontemplate/`). The tick "Is negative" is on each condition's own page, and the list can be filtered by it.
  - **What exists:** Checked on a copy of the production dump of 2026-12-16. The tick used to be on the category, so every condition in a category shared one value. PR #5569 gives each condition the value its category held, and the ones below may now be wrong. Whether each is a help or a harm is ApostateCD's and TehomCD's to say.
  - **Marked helpful, from the category "Combat State":** Disarmed, Exposed, Flanked, Guarded, Off-Balance, Prone and Vulnerable.
  - **Marked helpful, from the category "Emotional":** Angry, Berserk, Disgraced, Embarrassed, Enraged, Flustered, Humiliated, Irritated, Shamed and Upset.
  - **Marked harmful, from "Category 17" to "Category 21":** Oathbound Resolve, Oathbound Fury I, Oathbound Fury II, Oathbound Bulwark and Oathbound Grace. Each gives its bearer a bonus.
  - **Until it is changed:** Nothing is switched off. A condition marked helpful is drawn in the helpful colour on its bearer's conditions list, and a ward cannot use it as its reaction.

## Character creation and a new character's first hour

These are the items from #5208, brought here so this list is the one place to tick. #5208 keeps the notes from each walk. Everything below was read on a copy of production pulled 2026-11-30, by making a character as a new account, having staff approve her, and entering the game.

### The grid a new character lands on

- [ ] **Switch off "Grants residence tenancy" on all six starting areas.**
  - **Where:** Admin, Starting areas (`/admin/arxii/startingarea/`).
  - **What exists:** All six have it switched on. No tenancy row exists yet. Both were read on a copy of production, 2026-12-11.
  - **Until it is switched off:** A character approved in Arx becomes a tenant of The City Center. A tenant may rename and redescribe the room they live in, so a new character could rename the square.
  - **Ruling:** A new character gets no tenancy on the starting room (ApostateCD, 2026-12-12). Where a new character lives is being designed.
- [ ] **A starting room for five cities.**
  - **Where:** Admin, Starting areas (`/admin/arxii/startingarea/`), the "Default starting room" field.
  - **What exists:** Only The City of Arx has one (The City Center). Kys G'Sheer, Perdition, Salvation, Tenebrum and The Bonespire have none, and production has six rooms in all, two of them Limbo and a work room. Each city needs a room first.
  - **Until it is written:** Every new character arrives in The City Center of Arx. A Tenebrum noble's sheet reads "Lives: The City Center".
- [ ] **Honor Walk published.**
  - **Where:** Admin, Room profiles (`/admin/arxii/roomprofile/`), or the room builder.
  - **What exists:** The City Center has one exit, north to Honor Walk, and Honor Walk is not published.
  - **Until it is done:** A player cannot leave The City Center. Travel reads "No destinations available."
- [ ] **What a new character starts with.**
  - **Where:** The Distinction Builder, on the card that should give it.
  - **What exists:** Suspicious Backing gives 1,000 gold. No other card or beginning gives coin, and none gives an item.
  - **Until it is written:** A new character has 0 coin and an empty inventory.
- [ ] **The City Center's comfort.**
  - **Where:** Admin, Room profiles, The City Center.
  - **What exists:** Comfort is 4 of 10.
  - **Until it is changed:** Anyone who lives there has -1 daily and -1 weekly action point regeneration.
- [ ] **Placeholder rows a player reads in The City Center.**
  - **What exists:** The Town Crier reads "PLACEHOLDER Bandit Company of Umbros robs the roads" and "Rumors of PLACEHOLDER Pirate Fleet of Arx stir near Arx". The room holds "a wall of chalked marks PLACEHOLDER".
  - **What to write:** Names for those two organizations and that object, or take them off the grid.
- [ ] **The game clock started.**
  - **Where:** Admin, Game clock (`/admin/arxii/gameclock/`). See #5250 (the pause and resume bug, still open) and PR #5253 (the staff clock page, merged).
  - **What exists:** Paused at the 1st of Dreaming, Year 1000. The home page shows "Winter, Night · Paused".
  - **Before it is resumed:** Resuming the clock before #5250 is fixed counts the whole pause as elapsed time for every domain.

### Magic

- [ ] **An action template on each technique a new character may take.**
  - **Where:** Admin, Techniques (`/admin/arxii/technique/`), the "Action template" field.
  - **What exists:** 306 of 307 techniques have none. The gift and technique lists per path are filled for all five paths. Placing techniques on paths is #4563.
  - **Until it is written:** Every beginning and tradition offers Path of Steel, Shadowcraft and Shadowdash and nothing else. The Path of the Voice, Tomes, Whispers and the Chosen cannot be taken. Each tradition's "Teaches well" line names gifts that are not on offer.
- [ ] **Shadowdash's effects.** It reads "Effects not yet catalogued."
- [ ] **A description for each of the 24 resonances.**
  - **Where:** Admin, Resonances (`/admin/arxii/resonance/`).
  - **Until it is written:** A player places ten points among names alone.
- [ ] **Facets.**
  - **Where:** Admin, Facets (`/admin/arxii/facet/`).
  - **What exists:** None a player can pick. "Add facet" opens "Nothing to pick yet."
  - **Since #5204:** Character creation asks for no facets. A player ties them on the sheet's Magic tab. That tab reads this same list.
- [ ] **An opening paragraph for the Magic stage, if one is wanted.**
  - **Where:** Admin, CG Explanations (`/admin/arxii/cgexplanation/`), the row with the key `magic_intro`. The Edit switch on the stage edits it in place.
  - **What exists:** The row is empty. The heading row `magic_heading` reads "Magic & Gifts". Both were read on a copy of production, 2026-12-11.
  - **Until it is written:** The stage opens with its heading and goes straight to the Tradition step.
  - **Rows nothing reads after #5204:** `magic_motif_heading` and `magic_motif_desc`. Both are empty on production, so there is nothing to move.
- [ ] **What each tradition trains.**
  - **Where:** Admin, Traditions (`/admin/arxii/tradition/`).
  - **What exists:** No tradition has favored affinities or teaches a skill. Metallic Order still favors 17 gifts (#5334).
  - **Until it is written:** The "What the tradition taught you" step never shows, and Magic skills start untrained.
- [ ] **Names for 22 combat styles.**
  - **Where:** Admin, Combat styles (`/admin/arxii/combatstyle/`).
  - **What exists:** 22 of 23 have PLACEHOLDER in the name. The Deadly Dance is written, and its Vows line on the sheet lists 32 names.

### Beginnings and species

- [ ] **Allowed species on four beginnings.**
  - **Where:** Admin, Beginnings (`/admin/arxii/beginnings/`), "Allowed species".
  - **What exists:** War Clans, Infernal Nobility, Reavers and Northlander have none.
  - **Until it is written:** Heritage cannot be finished on them.
- [ ] **A route for Peerage of Ariwn and for Underworld.** Neither can pass Lineage without one.
- [ ] **Family paths on eleven routes.**
  - **What exists:** War Clans, Infernal Nobility, Reavers, les Ouwoux, Tailless Sinner, The Blessed, The Simple, Work Crews, Northlander, Misbegotten and Sleeper allow only an established family with known parentage.
  - **What to write:** Each route's family paths, parentage and claimable kinds, set to what the beginning's own text says.
  - **Until it is written:** A foundling is told to select a family and shown the tool for defining a noble house.
- [ ] **A station line on fourteen beginnings, and a frame on Underworld.**
  - **Where:** Admin, Beginnings, the "Station" and "Frame" fields.
  - **What exists:** Only Umbral Nobility has a station.
- [ ] **Vesperi's description, and three codex entries.** The description begins "PLACEHOLDER". Vesperi, Dracari and Saurian have no codex entry.
- [ ] **An Uncanny color option on hair, eyes and skin, and the family members who pass one down.** Not possible until PR #5613 for #5611 deploys.
  - **Where:** Admin, Form traits (`/admin/arxii/formtrait/`). Open Hair Color, add an option named "Uncanny" with a blank color, save, then set the feature's "Unnatural option" to it. The same on Eye Color and Skin Tone if those should allow one. Then, on each family member who should pass such a color down, add a pinned appearance value for that feature set to the Uncanny option.
  - **What exists:** Hair Color, Eye Color, Skin Tone and Scale Color have no unnatural option set, and no option on them is named Uncanny or Unnatural (checked on the dev copy of production, 2026-12-20).
  - **Until it is written:** Shades, patterns and wheel colors near a listed color work. A wheel color far from every listed color is refused for every character, with "Your character cannot have that color."

### Families

- [ ] **House Veyrane PLACEHOLDER.**
  - **Where:** Admin, Families (`/admin/arxii/family/`).
  - **What exists:** It is playable with no realm, so it is offered in every realm, with the seats "Second daughter PLACEHOLDER", "First son PLACEHOLDER" and "Children of Lady Ysolde's line PLACEHOLDER". "Barony of Thornmere PLACEHOLDER" and "Duchy of Veyrane PLACEHOLDER" are listed to claim in Arx.
- [ ] **Families to join outside Umbros.** The other playable families are Katta and Valeweep in Umbros and Piropa in Inferna. A route that only joins a family has nothing to join elsewhere.
- [ ] **Katta's seat.** Its only open seat is named "Kathryn" with a fixed name, so a player who picks Katta becomes her.
- [ ] **Valeweep.** Its five openings read "Kin of House Valeweep (CG-defined)" to the player, and the house has no description.
- [ ] **Options for "Umbral Patron Deity".** The question on the Umbral Nobility family template needs one pick and has none to pick.

### Cards, goals and appearance

- [ ] **Offer lines beyond Backgrounds.**
  - **Where:** The Distinction Builder, a card's offer lines.
  - **What exists:** All 69 offer lines are in Backgrounds. No Glimpse answer gives a card.
  - **Until it is written:** The fifteen Personality cards, Attractive, Giant's Blood, Leal Agent and Generational Talent are offered nowhere. Identity, Appearance and the three Final Touches questions show no cards.
- [ ] **An Appearance section.**
  - **Where:** Admin, Appearance sections (`/admin/arxii/appearancesection/`). None exist.
- [ ] **Feature qualities.** None are written (Alluring, Menacing, Majestic), so the ten free feature points never show.
- [ ] **Goal domains are not needed.** The design on #5381 removes goal domains, and it was approved on 2026-12-05. Write none.

### The personality cards, quirks and reveries (#5381, merged 2026-12-06 as PR #5434)

The full spec, with the card table, is linked from #5381. The build is merged. Every item below can be written once that merge is deployed to production, and until a row is written its card or line does nothing and nothing breaks.

- [ ] **The personality cards: 19 new and 15 edited.**
  - **Where:** Admin, Distinctions. The card table in the spec gives each card's price and effects.
  - **Can be written today:** the four renames, the new prices, and every effect on a target that exists. The renames are Meticulous, Anger Issues, Alarmingly Ambitious and Dangerously Overconfident. Targets that exist include allure, majesty, the Subterfuge aspect and the action point targets. A renamed card keeps its slug.
  - **After the deploy:** every effect on a lever the build adds.
- [ ] **An offer line on the personality chapter for each card.** A card shows in the Final Touches grid only through a line. Can be written after the deploy.
- [ ] **Two outcome tiers above Critical Success:** Spectacular Success, then Inhumanly Successful. Chart rows that roll them are optional. Without them a new tier is reached only by a reverie.
- [ ] **The Dismay condition.** Three levels: Alas at 10 points, Alack at 30 and Woe at 90. It loses 10 a day. The levels cut mental fatigue regained by 25%, 50% and 100%. That last part can be written after the deploy.
  - **Then name it:** Admin, Quirk config, the "Dismay condition" field. A crashout gives no Dismay while that field is empty, and the Required content page says so.
- [ ] **The Spotless condition.** It gives 5 allure and never fades. Somehow Always Spotless gives it.
- [ ] **A lever target for each new lever.** A lever does nothing until its row exists. The Required content page does not list these, so the full list is here. Names are matched exactly.
  - **Where:** Admin, Modifier categories, then Admin, Modifier targets. On production only the category `goal_points` and its target `total_points` existed on 2026-12-06.
  - **13 new categories and 24 targets that a card in the spec uses:** `goal_points`: `per_goal_limit`, `flat_bonus`. `reverie`: `held_limit`, `likes_per_week`, `struggles_per_week`. `tagged_check_tier`: `like`, `struggle`. `crashout`: `fatigue_percent`. `tagged_development`: `struggle`, `like`. `tagged_resonance`: `quirk`, `goal`. `fatigue_cost`: `social`. `fatigue_regain`: `mental`. `gear_percent`: `allure`, `majesty`. `social_defense`: `tier`, `subtle_tier`, `trusted_tier`. `thread_cost`: `relationship_imbue_percent`, `relationship_pull_flat`. `reputation_loss`: `general`. `fame_gain`: `general`. `check_rank`: `social`.
  - **Nine more with no card yet:** `goal_points` / `applications_per_day`, `reverie` / `goals_per_week`, `fatigue_cost` / `physical` and `mental`, `fatigue_regain` / `physical` and `social`, and a category `fatigue_capacity` with `physical`, `social` and `mental`.
- [ ] **An aspect for noticing things.** Apostate ruled on 2026-12-08 that Paranoid and Oblivious change the rolls about noticing as a group. Add one aspect (his working name is Awareness). Saving it makes its modifier target. Then add an aspect row at weight 1 on each check about noticing: Perception, Search, Guard Detection and Scrutinize Evidence. The attack checks do not get it. This can be written today.
- [ ] **The Performance aspect on the Performance check.** Melodramatic uses the Performance aspect that exists (Apostate, 2026-12-08), and no check target is made for it. Add an aspect row for Performance at weight 1 on the Performance check, which did not carry it on the dev copy.
- [ ] **One check target for the Stealth check.** Center of Attention's -20 points at it for now. Apostate said on 2026-12-08 that the Stealth check should be split by kind of stealth, and this card is about going unremarked in a crowd. When that check exists, the row's target check type moves to it.
- [ ] **Build-rate targets for seven conditions:** Dismay, Embarrassed, Humiliated, Shamed, Intoxicated, Dusted and Hazed.
- [ ] **Which check categories are social.** A new yes or no setting on each category. Can be written after the deploy.
- [ ] **A condition that opens the dream side,** for a sleeper with the gift for it. Can be written after the deploy.
- [ ] **The presence rule for Extrovert and for Introvert.** One row each. Can be written after the deploy.
- [ ] **Help entries for Likes, Struggles, Goals and Reveries.** The headings on Final Touches link to them.
- [ ] **The phrase each social action shows while it waits for an answer.** Can be written after the deploy.
  - **Where:** Admin, Action Templates. Each row gains an "Attempt phrase" field.
  - **What it does:** While an action waits on its target, people who can see it read "Tehom is trying to" and then the phrase. `{target}` marks where the target's name goes.
  - **What to enter:** `intimidate {target}`, `persuade {target}`, `deceive {target}`, `seduce {target}`, `blackmail {target}`, `drain {target}`, `flirt with {target}`, `feed on {target}`, `ask a boon of {target}`, `calm {target} down`.
  - **What telnet says:** the same phrase, as "You try to calm Hobb down." That wording is a placeholder from the build.
  - **What happens until it is written:** The line uses the action's name in lower case. That reads wrongly for four actions: "boon", "feed", "flirt" and "restore to sense".
- [ ] **Rename the action Restore to Sense to Calm.** Can be written after the deploy.
  - **Where:** Admin, Action Templates, the row named "Restore to Sense". Set Name to `Calm`. Leave Key as `restore_sense`.
  - **What changes without it:** The telnet word `calm` and the prompt change with the deploy. The web action list shows the row's name, so it reads "Restore to Sense" until the row is edited.
- [ ] **The Calm condition's description.** Can be written today.
  - **Where:** Admin, Condition Templates, Calm. Set Description to "Calmed down and no longer aggressive."
  - **Why:** The code only writes this text on a new database. Production keeps "Calmed into holding: will not attack" until the row is edited.

### Text a player reads in creation

- [ ] **Which codex entries a new player can read.**
  - **Where:** Admin, Codex entries (`/admin/arxii/codexentry/`). The code side is #4364.
  - **What exists:** Creation links 85 entries and a new account can open none of them.
- [ ] **Three copy rows.**
  - **Where:** Admin, CG Explanations (`/admin/arxii/cgexplanation/`).
  - **What to write:** "Select a Family:" stands over the surname draw on a route with no family. Lineage's opening line reads "In this stage, distinctions that can be selected that best describes <name>'s life up to now." The Introductions paragraph names a "First Journal" that is not one of the two introductions offered.

## From #1000: strings in code

These three are Python strings, not admin rows, so they are the one exception to "nothing on it needs a code change". An agent commits them once Apostate has written the words. Checked on main on 2026-12-05: all three are unchanged, at `src/world/scenes/constants.py:111`, `src/world/societies/reaction_kinds.py:29` and `src/world/captivity/services.py:38-42`.

### From #915 (SPREAD_ASSIST reaction kind, PR #999)
- [ ] **`src/world/scenes/constants.py`** — `ReactionWindowKind.SPREAD_ASSIST` display label: `"Acclaim the Telling"` (marked `# PLACEHOLDER label`). Shown wherever reaction-kind names surface.
- [ ] **`src/world/societies/reaction_kinds.py`** — the acclaim choice label: `"PLACEHOLDER: Acclaim this telling"`. This is the chip text a player clicks to acclaim a telling.

### From #931 captivity (PR #969, merged) — already noted, still open
- [ ] **`src/world/captivity/services.py`** — `_DEFAULT_CELL_NAME` (`"A Holding Cell"`) and `_DEFAULT_CELL_DESCRIPTION` (the `PLACEHOLDER.` cell prose). The default cell flavor when a capture spawns a cell without authored name/description.

## From #2844: placeholder rows from the spy, crisis and proclamation run

These are the admin-row items of #2844. Its Python-constant items stay on #2844.

Production still holds the seed placeholder text for every row listed below (checked on the production copy of 2026-10-21: 14 of 14 spy task templates, 14 of 17 crisis types, 9 of 9 stances, 6 of 6 edicts).

- Spy task templates: https://play.arx2.com/admin/arxii/tasktemplate/
- Crisis types, with their options inline: https://play.arx2.com/admin/arxii/domaincrisistype/
- Proclamation stances: https://play.arx2.com/admin/arxii/stancearchetype/
- Edicts: https://play.arx2.com/admin/arxii/edictkind/
- "Spywork Exposure" pool: https://play.arx2.com/admin/arxii/consequencepool/?q=Spywork

- [ ] 14 spy `TaskTemplate` rows in `world/seeds/spy_tasks.py` — names/descriptions/difficulties (all 10)/durations (all 3d)
- [ ] "Spywork Exposure" consequence-pool prose ("Agent Compromised")
- [ ] 14 `DomainCrisisType` rows in `world/seeds/crisis_types.py` — prose + severities + spawn weights; option menus (PAY base 2 000c, WAIT 20% blow-over / 15% worsen)
- [ ] **MISSION options bind to ANY active MissionTemplate as a stopgap** — real per-type crisis missions need authoring
- [ ] 9 `StanceArchetype` rows in `world/seeds/proclamations.py` — wordings + axis magnitudes
- [ ] 6 `EdictKind` rows — prose + payload magnitudes (income %, weekly unrest, upkeep)

## From #5208: character creation content

Every other item of #5208 is already on this list, in the sections above. One item from #5208 is carried here struck through, because #5381 overtook it. Read from a copy of the production data of 2026-11-18, by walking character creation as a new account.

**Cards with no place on a stage** (added 2026-11-22, same copy of the data)

A card shows on a stage only when it has an offer line for that stage's chapter, added on the Distinction Builder.

- [ ] ~~Identity shows no Personality block, because no card has an offer line for the Identity chapter. There are 15 Personality cards. Eight are offered only under a Glimpse answer on the Gift stage: Ambitious, Center of Attention, Hubris, Patient, Rapacious, Secretive, Voracious, Wrathful. Seven are offered nowhere: Efficient, Hedonistic, Indolent, Overconfident, Somehow Always Broke, Tireless, Vainglorious.~~ [Overtaken by #5381: its spec removes the Personality block on the Identity stage and puts personality cards in a grid on Final Touches. The offer lines for that grid are the item "An offer line on the personality chapter for each card" above.]

#4647 is the alpha authoring walkthrough this list belongs under.

## Done

Nothing yet.





--- comment 2026-12-18 by ApostateCD
Two pull requests opened on 2026-12-18 change what has to be entered by hand for the personality cards. Neither is merged yet.

- #5580 adds a fade rate lever. Somehow Always Spotless needs it: the card keeps Spotless on its holder while Spotless fades for everyone else. Once it is deployed, Spotless is entered with "Passive decay per day" 1, and the card takes one effect of -100 on Spotless's fade target.
- #5582 adds a button on the Modifier target list, "Create the missing lever rows", and an action on the Condition template list, "Create card levers". Once it is deployed, the lever categories and targets in this list are created by the button, and the condition percent targets are created by the action. Nobody has to type them.

Still owed and not designed: a bath that gives Spotless, and a dirty condition that removes it.



<<<ISSUE #5351>>> Authoring: rows for casting in Abyssal places
labels: epic:magic, authoring | assigned:  | opened 2026-11-29 | updated 2026-11-30

Casting in Abyssal places (#3771) needs rows that staff write. The game does nothing for a place until they exist, and the Required content page lists each gap. The data migration writes the four charge step names as placeholders in angle brackets.

## Places and resisting

- [ ] Choose the resist check type. Do not add Reflection or Heroism to it: the game adds Reflection for a Primal caster and Heroism for a Celestial caster.
- [ ] Set the mental fatigue cost of a resist.
- [ ] Give the four charge steps real names in place of `<Charge Step 1>` to `<Charge Step 4>`.
- [ ] For each charge step, set the starting charge, difficulty level, kindled strength and added share. Then set one harm severity for a failure and one for a critical failure.

## Conditions and pairings

- [ ] Write two place conditions, one for Primal casting and one for Celestial casting. Make the Celestial one slightly worse.
- [ ] Give each place condition two stages with casting check penalties on each stage, a player description that warns the caster, and Break Free that the character starts.
- [ ] Write two Fortified conditions. Give each one its own remove interaction row and prevent interaction row.
- [ ] Set the place condition and the Fortified condition on each of the two pairings.
- [ ] Add the Abyssal kindling row for "A place charged with it".

## Harm

- [ ] Add the damage type the harm deals.
- [ ] Add a flow with one step that calls `deal_condition_harm` with that damage type.
- [ ] Add a trigger on "Condition Applied" that runs the flow for the harm condition.
- [ ] Add the harm condition: it lasts "Until Used", has no resist check, no progression and no damage-over-time rows, and carries the trigger.
- [ ] Set the harm condition on each pairing that harms.

## The forced Abyss (once PR #5357 is deployed)

Previously, a failed resist at a corrupting place added the Abyss to the cast by itself. Now it forces a stoke of the place's resonance, and these rows decide how much.

- [ ] On each place condition, add rows to the "Struggle outcomes" inline: one per roll outcome, each with a **Forced burn percent**. Without them a failed second-stage resist forces nothing.
- [ ] Set the strain check type on Strain config, and add a **Reach percent** row on Strain burn reach for each roll outcome. The forced stoke is refused without them.
- [ ] Optional: a **Break free result** and **Break free severity** on those rows. Left blank, a place condition moves one level only on a Critical Success or a Rally.

## Optional

- [ ] Add encouraging treatments, techniques that carry them, and conditions that help the resist check.

Please also check the harm after authoring it: a character who fails a second-stage resist loses health once and never dies from it.




<<<ISSUE #5355>>> Authoring: content for the Abyss burn, edges and healer perks (#5347)
labels: epic:magic, authoring | assigned:  | opened 2026-11-30 | updated 2026-11-30

**Problem.** #5347 builds machinery that does nothing until staff author its rows. Authored content never ships in the repo, so this checklist has its own issue.

**Checklist for staff.** Each row is authorable in admin; has no effect until entered. The pages exist once PR #5357 is deployed. Rows for places live in #5351.

**Enter these first**

- [ ] The strain check type on Strain config, and a **Reach percent** row on Strain burn reach for each roll outcome. Without them every stoke is refused.
- [ ] The Aura power config row. Set **Affinity edge percent** to 25. Without the row every affinity edge is off.
- [ ] A **Conversion type** and **Conversion multiplier** on each Affinity interaction pair. Without a rate, a hasty-fall stoke is refused and infection into the aura or threads does nothing.

**Stoking and the safe amount**

- [ ] "Infection from surplus" effects on consequences in the pools that mishap tiers use. A tier must cover every surplus. Each row names where the surplus spreads and the percent it moves.
- [ ] The same effects in each Soulfray stage pool.
- [ ] **Safe burn per spare control** on Strain config.
- [ ] **Light corruption ratio percent** on Corruption config.

**Forced stokes**

- [ ] A condition for corruption to lay as a Compulsion, set as **Compulsion condition** on Corruption config. Its category must be marked "alters behavior".
- [ ] A Compulsion on that condition. Set **Wants** to "Work a resonance into her magic".
- [ ] The roll to resist it: **Check type**, **Base difficulty level** and **Difficulty per severity**.
- [ ] "Struggle outcomes" rows on that condition. Fill in **Outcome** and **Forced burn percent**. Without them the Compulsion forces nothing. The Compulsion's resist bands are not read for this want.
- [ ] The same "Struggle outcomes" rows on each place condition, so a place of kind "corrupt" adds the Abyss.
- [ ] The Break Free fields on that condition. Break Free results come from its struggle rows or from the general rows.

**Struggle outcomes**

- [ ] **Break free tenths per severity** on each condition that should get harder to break as it deepens.
- [ ] Optional: tune the Break free outcome, Rally outcome, Application resist and Feeding restraint award pages. Fresh databases already hold rows that match the old fixed tables.
- [ ] Optional: **Break free result** and **Break free severity** on a condition's own struggle rows.

**Resonance effects and nudges**

- [ ] "Resonance effects" rows on conditions or stages. Each row needs **Resonance**, **Does**, **Amount** and **Rounds to take hold**.
- [ ] Redemptive and corrupting heal conditions: a behavior-changing condition carrying a "Push into aura" or "Accrue corruption" row.
- [ ] Healing techniques that apply those conditions. Another player character must accept any behavior-changing condition a cast carries. This holds for techniques, signatures and vows alike.

**Kindling and bonds**

- [ ] The kindling row for "someone she has a thread to is in danger here". Authored in the table "What kindles the resonances of her threads" on the Kindling config page.
- [ ] The kindling row for "covenant members present are in bad shape". It needs **Threshold percent** and a **Strength**. Authored in the table "What kindles the resonances of her threads" on the Kindling config page.
- [ ] **Reached by bond tier** on Kindling config, and **Depth threshold** on Relationship tier.
- [ ] **Bonus per bond depth** on Treatment template and **Rally ease per depth** on Movement config.

**Edges and healer perks**

- [ ] Healer vow perks that use the situations "The target's affinity is" and "The wound's source affinity is".
- [ ] **Resonance** on each Damage type, so a wound has a source affinity. Without it a wound takes the attacker's affinity.
- [ ] **Affinity** on each Combat opponent that should have one. Monsters have no other place to hold an affinity.
- [ ] **Edge mitigation percent per skill point** on Aura power config.
- [ ] **Other affinity gain floor percent** on each Affinity row.

**Other**

- [ ] A new name for the anger resonance, since Fury keeps its name as the mechanic.
- [ ] The **Skill** on each of the three affinities: Villainy, Heroism and Reflection. No repo seed sets it.
- [ ] The compromise act that an alternate self points at, then **Assumption act** on each alternate self that is a dark self.

**Notes**

- Nothing to author for the old clash tilt number. It was removed because it never reached a roll.
- The Required content page lists only the Aura power config row, the strain check and the strain reach rows. It does not list the rest.

Raised while building #5347. The maintainer asked for the authoring to go in its own issue on 2026-11-29.



<<<ISSUE #5356>>> Authoring: the magic tutorial and help entries for magic
labels: epic:magic, authoring | assigned:  | opened 2026-11-30 | updated 2026-11-30

**Problem.** Players have no plain explanation of how magic works when they use it in a scene. These pieces are the ones a player meets first:

- threads, and pulling them;
- resonance, the aura and affinities;
- kindled resonance, and the free power it gives;
- burning resonance into a cast, the safe amount, and what happens past it (#5347);
- Fury and giving up control;
- Soulfray and anima;
- corruption, Compulsions and Sineaters.

**Direction.**

- Write a help entry for each piece using the help system from #5348. The web shows an entry when a player hovers over a heading or label, and telnet's `help` reads the same entry.
- Build a magic tutorial on the existing Tutorial Chain, authored as tutorial missions in the database the way the current chain is. In it a new player casts, pulls a thread, sees a resonance become kindled and burns past the safe amount once. The tutorial runs as a fight nobody can die in, so going past safe costs her only the resonance she burned: nothing spreads into her aura or threads and she gains no extra corruption.
- Write the help entries and the tutorial in the plainest words possible, so a player can read them in the middle of a scene.

The maintainer asked for this as its own issue on 2026-11-30, while #5347 was being built.



<<<ISSUE #5384>>> Subpaths: a Prospect takes one to advance
labels: epic:magic, feature, needs-design | assigned:  | opened 2026-12-01 | updated 2026-12-02

## What this is

Previously, the five starting Paths were the only Paths that exist, and a character who reached level 3 stayed on theirs. Now each starting Path is only where a Prospect begins. At levels 3, 6, 11, 16 and 21 a character takes a subpath, a more advanced Path that blends or builds on the ones before it. Every Path, starting or sub, carries its own stats and one magic skill, and those are what its casts roll (the cast roll itself is a separate issue).

The rules below come from a planning session between the owner and TehomCD on 2026-12-01. Each rule quotes the owner's words. Character names are redacted in the quotes.

This issue is the design for the part after character creation. The part that character creation needs (a stat on each starting Path, and casts rolling it) is designed separately and goes first.

## Rules, in the owner's words

<details>
<summary>Paths: five rules. A starting Path is only a start, each Path names its own stats and skill, and the stat count grows with the stage.</summary>

- **A starting Path is only a start. A subpath comes at each later tier.** "the starting paths (Steel, Voice, Tome, Whispers, Chosen) are just that, starting paths for the prospects. When someone hits 3, they choose a subpath (like an elite class from other games where people transform/graduate classes), which would be an amalgam or more advanced comment. Then again at 6, 11, 16, 21."
- **There is no level 3 starting Path, so a Prospect takes a subpath to advance.** "there is no such thing as a level 3 path of steel for example, they would need to pick a subpath to advance."
- **Each Path defines its own stats and its own skill.** "We want the stat(s) and skill to be defined in each, so people will also be thinking about what kind of path best defines them as they level and work towards joining that path."
- **A starting Path has one stat. Each later stage adds one.** "Level 1-2 paths have 1 stat. Path of Steel is stamina, Path of Whispers is composure, path of the voice is charm, path of the tome is intelligence, path of the chosen is stability. Level 3 paths gain 1 additional stat, so they have 2. Level 6 paths (puissant) gain one additional, so 3. Level 11 paths gain one additional, so 4. Level 16 paths gaine one, so 5. Level 21 paths gain one, so 6."
- **Any combination of stats and skill is allowed, so characters grow more unique.** "I'd have other paths that are strength + charm, or any combination, and other skills like manifestation." "endless combinatons as I add lore for each, and people become more and more unique".

</details>

<details>
<summary>Choosing a future: three rules. A character may aim anywhere, minimums set how long it takes, and inefficient play is welcome.</summary>

- **A character can aim at any subpath, however far from their past.** "someone could decide they want to go in a brand new direction that is completely at odds with their old life. That just means it is incredibly long to get there".
- **Stat and skill minimums decide whether a subpath is reachable.** "leveling has stat/skill minimums I intend to set to qualify, so some could be invalid (they wouldn't meet stat cutoffs), others they could just be bad at, and some they could work to."
- **Playing inefficiently for story reasons is welcome.** "If someone wants to play in a way that is technically inefficient for story reasons I am very fine with that."

</details>

<details>
<summary>The road to a subpath: three rules. A character learns it exists, finds a teacher, then crosses.</summary>

- **A character first learns the subpath exists. That can be easy or a mystery.** "Someone learns about its existence, and that could be trivial with it being basically public, or very much a mystery they need to research. If it is a mystery, they follow down that research line until they discover it".
- **Then the character finds a teacher, who may be a person or something allegorical.** "they need to find a teacher, though that could be in an almost more allegorical sense, like communing with a god or a ghost or the like, or very classic mentor type play".
- **Then a crossing makes the character the new class and raises them to the new tier.** "Once they hit all those requirements, and then they have a crossing the threshold type event (except for level 3, but definitely for 6, 11, etc all needing an audere majora) then they become the class as they auto level to the new tier".

</details>

<details>
<summary>Learning from other Paths: one rule. A relationship can teach a skill from another Path.</summary>

- **A character can start learning another Path's skill through a relationship.** "As they play the character, they find they like doing social things. They start to learn fascination by their relationship with [a character on the Path of the Voice]. So at level 2, they start working towards becoming [the example subpath], a social-physical hybrid, and [it] is stamina + charm with fascination as its skill."

</details>

<details>
<summary>Power between tiers: two rules. A tier jump is large, and every stat counts in full.</summary>

- **A tier jump is worth a whole party of the tier below.** "generally a level 6 should be a match for a full party of level 5s. The tier increases are extremely potent. So yeah a level 21 would be a match for a half dozen level 20s."
- **Stat points keep accumulating with level.** "it would be cumulative as people levels." One stat point adds 10 to the stored value, as built in #3001 and #5091.

</details>

## What exists today

- A Path has six stages: Prospect at level 1, Potential at 3, Puissant at 6, True at 11, Grand at 16 and Transcendent at 21.
- A Path can list more than one parent Path, and can carry entry requirements. A requirement can be a stat or skill minimum, knowing a codex entry, an achievement or a relationship.
- A player can mark the Path they are working toward.
- A character can train a magic skill from a mentor who holds it, and the mentor must agree (ADR-5326).
- Level 3 goes through the Ritual of the Durance. Levels 6, 11, 16 and 21 go through an Audere Majora crossing. Both write the new Path and grant its magic.
- Only the five starting Paths exist as content. No subpath has been written.
- A Path has no stat field. Its only skill link is the casting style it uses.

## Changes this design makes

- Previously, a Prospect at level 2 with no eligible subpath still reached level 3 and stayed on the starting Path. Now a Prospect cannot pass level 2 without a subpath.
- A Path needs a list of stats whose length matches its stage. The starting Paths' single stats are part of the character creation design, not this issue.

## To design

1. **A character who is not ready.** A Prospect who has the experience for level 3 but no subpath cannot advance. Decide what holds them, and what they see while they wait.
2. **How the game knows a teacher was found.** Nothing checks "taught by". A Path can require an achievement or a relationship. Decide how a god's communion, a ghost's lesson or a mentor's yes is recorded, and who says so.
3. **Whether a hidden subpath shows on a player's list before they discover it.**
4. **How a Path's stats relate to its parents' stats.** The owner's examples include a hybrid of two starting Paths and a "strength + charm" Path whose stats match no parent. Decide whether a subpath's stats are free or must keep a parent's.
5. **Whether a character can walk away from the road.** Decide what happens to someone who aims at a subpath and later wants a different one.

## Related

#5210 (the anima ritual after creation), #4450 and ADR-5002 (a casting style carries the magic skill), #3001 (level stat points), #5091 (one scale for stats and skills), ADR-5326 (who teaches magic skills).


--- comment 2026-12-02 by ApostateCD
A ruling from the owner on 2026-12-02 that belongs to this design.

The magic check in #5394 counts no aspect for now. The owner weighed putting each magic skill under one of its Path's aspects and set it aside for this issue: "let's not have any of the magic skills sit under these aspects yet, I'd have to think about it, because where it has merit is the later subpaths that use multiple casting skills for their techniques".

That adds two things to design here:

1. A subpath's techniques may use more than one magic skill. Today a Path names one skill through its casting style.
2. How a Path's aspects and its magic skills meet, so that the magic check can carry an aspect bonus again. Today the old personal check counts only Arcana, and #5394 drops that.

The owner also retired "cast" as a term ("'Casts' is really a bad term now and dated"). The roll is called the magic check.



<<<ISSUE #5385>>> Design question: where a technique's skill is stored
labels: epic:magic, needs-design | assigned:  | opened 2026-12-01 | updated 2026-12-01

## What this is

A question for TehomCD, who owns the magic systems. The owner wants a character to keep casting a technique with the skill they were taught it with, even after they cross onto a Path that uses a different skill. The code does not work that way, and it is unclear where the skill should be stored.

The owner said this in a planning session on 2026-12-01: "I think taught techniques keep their old skill, because it means people could want to have replacement techniques taught, or alternately it means all the magic skills are potentially relevant, which is also fine by me."

On where the skill lives: "I am not sure if a technique represents a player specific instance of a technique (so ICly modifying the skill to use a different skill is something trivial), or if it is a shared version, in which case getting a brand new different version with the new skill makes more sense. But either way, I was more thinking in terms of a Gift has techniques, and techniques all have skill variants, so someone gets that skill variant that matches."

## What exists today

- A technique is a shared, staff-written catalog row. Every character who knows its Gift draws on the same row.
- A character's own record of a technique (`CharacterTechnique`) holds only the character, the technique, when it was acquired and how. It holds no skill.
- A cast adds the technique's own skill if it has one. Otherwise it adds the skill of the casting style, which is the Gift's style or else the caster's current Path style (ADR-5002).
- Previously, a character who crossed onto a new Path kept their techniques but rolled the new Path's skill on every technique that names no skill of its own. Under the owner's rule they would keep the old skill on the old techniques.

## To design

1. **Where the skill is stored.** The skill a character learned a technique with could be a column on their own record, or a technique could have one row per skill variant that the character learns. Decide which, and what a variant shares with the technique it varies.
2. **What a replacement technique is.** The owner expects players to want replacement techniques taught after a crossing. Decide whether that means learning the same technique again with the new Path's skill, or learning a different technique.
3. **What a character learns at a crossing.** A crossing grants the new Path's Gifts and starter techniques. Decide which skill variant of each the character receives.
4. **What a Gift's author writes.** If each technique has skill variants, decide whether staff write a variant per skill or the game derives them.

Character creation needs no decision from this issue. A technique picked at creation takes the starting Path's skill, as it does today.

## Related

ADR-5002 (a casting style carries its magic skill), ADR-4450 (a roll adds skill terms at call time), the subpath issue for the Path side of this design.



<<<ISSUE #5386>>> Design question: how the magic roll sits beside other rolls
labels: epic:magic, needs-design | assigned:  | opened 2026-12-01 | updated 2026-12-01

## What this is

A question for TehomCD, who owns the magic systems. Character creation will stop asking for a chosen stat and skill, and a cast will roll the stat and the magic skill of the character's Path instead. The owner wants that magic roll to stay separate from any other roll the same action makes. This issue asks how the magic roll sits beside a weapon attack, a spell with no weapon and a social action.

The owner gave this example in a planning session on 2026-12-01. The magic roll is "probably distinct from a combined other check (like for someone path of steel using a sword attack, it would be a dexterity + medium wpn for the attack and stamina + manifestation for the magic)".

For character creation and the first release, the roll structure below stays as built. Only the source of the cast stat and skill changes.

## What exists today

- **A weapon technique rolls twice.** The magic roll is the cast check plus the technique's skill. It sets the to-hit bonus, the typed damage, any conditions and morale. Then the weapon's own roll (Melee, Ranged, Thrown or Unarmed Attack) decides whether the strike lands, and a hit adds a damage roll of the same kind.
- **Any other damaging technique rolls once.** That roll is the cast check plus the technique's skill, plus the combat style's skill when it fits. When the caster holds a weapon, the weapon's stat replaces the cast stat on that roll. A warded target adds a penetration roll.
- **A technique used on a social action** rolls the social action's own check with the technique's skill added. It does not roll the cast check.

## To design

1. **The sword.** Decide what each of the two rolls should decide, and whether the split above is the one wanted.
2. **A spell with no weapon.** Decide what its one roll is made of and what the target rolls against it.
3. **The sword's stat on a spell.** Previously, a caster holding a weapon had the weapon's stat replace the cast stat on a damaging spell. Under the owner's rule that the magic roll stays separate, decide whether that swap should survive.
4. **A charm in conversation.** Decide whether the Path's stats join the social roll, or whether the social roll and the magic roll are separate here as well.

## Related

ADR-4450 (a roll adds skill terms at call time), ADR-5002 (a casting style carries its magic skill), ADR-5091 (one scale for stats and skills), and the subpath issue.



<<<ISSUE #5402>>> Author what thread perks need before a player can buy one (#4458)
labels: epic:magic, authoring | assigned:  | opened 2026-12-02 | updated 2026-12-02

This issue lists the staff authoring that #4458 (PR 5396) left. Every thread now earns perk points from its level, and a player spends them on thread perks from one catalog. That catalog replaced vow focus picks, technique signatures and the choice at a crossing.

Production holds no thread perk and no row in the points table. Until staff enter both, a thread earns 0 points and its Perks section lists nothing to buy. The Required content page lists the first item below while it is missing.

## The points

- [ ] **Fill the thread perk points table.** It is the `Thread perk points` lane of the modifier level baselines, and the Required content row is "Thread perk points per level". Each row says how many points a thread has earned in total once it reaches that level. It is a running total, not the points for that one level. A thread reads the row at its own level, or else the highest row below it.
- [ ] **Decide the row at level 0.** A new thread starts at level 0, and the thread perk points lane is the only lane that takes a row at level 0. With that row, a character can buy perks on a thread she has not imbued yet. The owner's lean on 2026-12-02 was a starting amount at level 0, which he has not chosen yet, and one more point for each level after it. A row at level 0 and one at every tenth level is enough to start. The admin page saves one row at a time.
- [ ] **Check the refund cost.** `Refund AP cost` on the Thread perk settings row is what a refund takes from the weekly action points. It starts at 3, and 0 makes a refund free. Previously this row also held a budget per vow level. Now that column is gone, because perks are paid from the thread's own points.

## The perks

- [ ] **Author thread perks for each kind of thread.** A perk's name is unique across the whole catalog. `Target kind` is the kind of thread the perk fits, and a perk with no kind fits every thread. A perk can also name one target of its kind, and then it fits only the thread on that target. The targets a perk can name are a trait, a technique, a gift, a facet, a vow, a mantle and an organization. `Trait type` makes one perk fit every stat thread or every skill thread.
- [ ] **Set each perk's gates.**
  - `Min thread level` is the lowest thread level at which the perk can be bought. It does not have to be a crossing level.
  - A perk made for a resonance or an affinity is hidden from a thread that has no points of that resonance or affinity.
  - `Required resonance points` is how many of those points the thread needs before the perk can be bought. The perk goes inactive when the thread drops below that number.
  - `Required facet` means her Motif must hold that facet before she can buy the perk.
  - Setting `Requires` to an earlier perk makes this perk an upgrade of that perk.
  - Requirement rows add any other gate, such as an achievement.
- [ ] **Set each perk's cost.** The cost is worked out from `Value` and the perk's limits, and the form shows it. It is never typed in.
- [ ] **Give each perk something to do.** A perk's condition template holds its always-on effects, and one condition template serves one perk only. The Tuning row "Thread perks that do nothing" lists a perk that has no condition effect, no vow row and no cast payload.
- [ ] **Author vow perks in the Vow Builder.** A vow perk is a thread perk whose target is the vow. A member buys it with the vow thread's points, and only when the vow is her primary vow. The added effects, situational perks and stat scalings that name a perk apply while a member holds it. Production has 42 situational rows and 57 stat scaling rows as of the dump of 2026-12-02, and none of them names a perk.
- [ ] **Author technique perks with their cast payload.** On a technique thread a perk can change the intensity, add damage profiles, apply conditions and give the room a short clause in the cast line. A thread can hold several, and their effects add up. These replace technique signatures.
- [ ] **Author relationship perks.** A relationship perk can need an open label of one relationship type, an ended label of another type on the same tie, or one side of a Soul Tether.
- [ ] **Decide which technique perks character creation offers.** A perk is offered in creation only when it has a `Creation point cost` and a `Min thread level` of 10 or lower, because a new character's threads stop at 10. The Required content page has a row that reports when no perk has a creation cost.

The owner has not yet decided how a new character's first perks are sold. The row at level 0 and the creation costs are the two levers that exist now.

## Old text and old rows

- [ ] **Reword the creation headings.** The `CGExplanation` rows `personalize_flourish_title` and `personalize_flourish_gloss` are staff text. Reword any live text that still says "signature" or "flourish".
- [ ] **Retire the Rite of Re-swearing if production has it.** A ritual row whose service path is `world.covenants.focus_picks.reswear_vow_pick` can no longer be performed, because a refund replaced the rite. Production holds 18 rituals and the count alone does not say whether this is one of them.
- [ ] **Export the content again.** The catalog table was renamed in place and kept its rows' ids. Fixtures written before the change use the old names: the models `vowfocuspick` and `vowfocuspicklimit`, and the fields `covenant_role`, `pick_level` and `pick`. They are now `threadperk`, `threadperklimit`, `target_covenant_role`, `min_thread_level` and `perk`. A fresh export from the database writes the new names.

The authoring guide's Step 24 walks through the forms.



<<<ISSUE #5409>>> Review the pace of relationships and of the threads woven into them
labels: needs-design | assigned:  | opened 2026-12-03 | updated 2026-12-03

## Why this exists

Apostate asked for this review on 2026-12-03, during the design on #5381. His words: "file a issue about reviewing all the relationship mechanics for threads and relationship development to make sure this feels right in play".

This is a review of how the pieces feel together. It is not a spec, and nothing here is ready to build.

## What prompted it

The design on #5381 adds personality cards that change what a thread woven into a relationship costs to grow (Cynical, Paranoid and Trusting). Working that out showed that "how fast a relationship grows" means three separate things in the game today, and each is paid for differently.

## What is built today

Checked on main at `3bff849cc` and on a copy of production taken on 2026-11-28.

- **Regard.** Each side of a tie has an Affection gauge and a Conflict gauge. Social actions, boons and grievances move them. Regard makes social checks against that character easier or harder. One card lever slows how fast the cardholder's own regard rises, and Weird Kid is the only card that uses it.
- **Depth.** A side gains 10 depth for the first scene the two characters share each week, and 5 depth for each action point invested. Depth never decays and has no weekly limit. No card changes it.
- **Tier.** A side claims the next tier when the pair's depth clears the threshold (25, 100, 500, 2000). The claim also needs a journal entry and XP.
- **Weaving a thread on a relationship.** It needs a weaving unlock bought with XP, and the weaver's side must have claimed tier 2. Weaving spends no resonance.
- **Growing that thread.** Resonance poured into the thread becomes developed points. A level costs the shared development curve times a multiplier set for each kind of thread. On production a Gift thread costs double, and a relationship thread costs the plain amount. Each rite also costs a flat number of action points.
- **Pulling that thread.** A pull costs 1, 3 or 6 resonance by tier, the same for every kind of thread.

## What the review should settle

- Whether the pace of depth, tiers and relationship threads feels right when all three run together for one pair of characters.
- Whether a relationship thread should cost the same to grow as every other kind except a Gift thread.
- Whether the tier 2 gate for weaving is the right gate once cards can make the thread dearer or cheaper.
- Whether the older regard lever still means what a player expects from a card that says relationships build slowly.

## Who

Threads are TehomCD's. Relationships and the cards are Apostate's. The review needs both.

## Related

- #5381 is the design that adds the card lever on the cost of a relationship thread.



<<<ISSUE #5410>>> Coordinate PostgreSQL restarts with scheduled maintenance
labels:  | assigned:  | opened 2026-12-03 | updated 2026-12-03

Tracks the maintenance interruption surfaced by #5407.

Production inspection confirmed that unattended security maintenance restarted PostgreSQL. The database recovered automatically. Coordinate database restarts with planned maintenance and keep security updates enabled.

The next step is to select the restart policy with the production operator, then validate it on staging. Check that the policy still applies security updates promptly, that any required database restart happens within the agreed maintenance window, and that the application recovers after the database becomes ready.



<<<ISSUE #5411>>> Let a character cheer another up to ease a negative mental or social condition (needs design)
labels: needs-design | assigned: ApostateCD | opened 2026-12-03 | updated 2026-12-05

## Why this exists

Apostate raised this on 2026-12-03, during the design on #5381, and asked for it to be put on his list. His words: "we should probably give characters some other coping mechanics of other people trying to cheer people up and help them shake off their negative mental and social conditions, but that's out of scope currently for what we are working on".

This is a design to open later. It is not a spec, and nothing here is ready to build.

## What prompted it

The design on #5381 adds a condition named Dismay. A failed check tagged with a goal, a like or a struggle adds to it, and it cuts how much mental fatigue a character regains. Its worst level, Woe, can last for days. Today the only way out is to wait while it fades.

## What is built today

Checked on main at `3bff849cc` and on a copy of production taken on 2026-11-28.

- **Rally.** One character rolls to help a friend against a condition that has a hold on her. A player uses the same action in a scene and in a fight. It eases every hold on her at once.
- **Restore to Sense.** One character talks a berserk ally down with a Persuasion check.
- **Treatments.** The three treatments on production tend wounds only.
- **Emotional conditions.** Embarrassed, Humiliated, Shamed and Angry each last a set number of hours and have no effects yet (#5341). No action lets another character shorten one.

## What the design should settle

- Which conditions another character can help with: Dismay, the four emotional conditions, or a wider set.
- Whether this is a new action or a wider use of Rally.
- What the helper rolls, and what the help costs the helper.
- How much one attempt takes off, and how often a character can be helped.
- Whether the one being helped must agree to it.

## Related

- #5381 is the design that adds Dismay and the cards that speed it up.
- #5341 lists the effects of the emotional conditions, which Apostate has yet to write.





<<<ISSUE #5418>>> Authoring: level totals on the check ladder that grow on a curve
labels: authoring | assigned:  | opened 2026-12-04 | updated 2026-12-04

Previously the check ladder rose in a straight line: a character needs 18 points to count as level 1, and 8 more points for each further level. The seeds and a November migration wrote those numbers. Staff should instead write totals that grow faster at each level, because the owner intends "a geometric scale, if not exponential". Staff can do all of this in the production admin. The work needs no code change.

**What the totals mean.** The total for a level is the number of points a character needs to count as that level. The game reads the total to choose which chart a roll lands on. A non-player character of that level counts as exactly that total.

**Working out a total.** A character's level adds half of that level's total to every roll (the level share setting, 0.5 today). Stats, skills, threads and other modifiers have to supply the other half. The total to write is therefore twice what those supply. A tier jump is added to both a character's roll and a level total, so it does not change this sum.

The owner's first picture, which is not final tuning:

| Level | Stats, skills and threads supply | Total to write | Level adds | Total today |
|---|---|---|---|---|
| 1 | 20 (stat 10, skill 10) | 40 | 20 | 18 |
| 2 | 60 (stat 20, skill 20, threads 20) | 120 | 60 | 26 |
| 3 | 120 | 240 | 120 | 34 |

## To do

- [ ] Look at the rows production holds now. Nobody has checked whether staff changed them.
- [ ] Work out what a character can really reach at each level from stats, skills, threads and other modifiers. If a character cannot reach a planned amount, change the plan or the sources.
- [ ] Write the check totals for levels 1 to 30 on the Modifier level baselines admin page (lane: Check).
- [ ] Retune the tier jumps on the Level tier admin page. Each is 24 points today, which will matter far less on larger totals.
- [ ] Confirm the level share on the Check scale config admin page.

## What the new totals update by themselves

Non-player character strength, difficulties that staff set as a level, and sized buffs and debuffs all read these rows. A sized buff is a part of one level, so it gets bigger when the levels get wider.

## What the new totals do not update

Flat numbers will count for less at high levels. Some are authored on items, distinctions and conditions. Others are written in code: the fatigue zone penalties, the battle posture modifiers, and the crafting accent penalty and thread bonus. This issue does not change any code. The effort settings a player picks on an action (Very Low to Extreme) are being redesigned in #5405.



<<<ISSUE #5427>>> New feature: addiction and withdrawal (needs design)
labels: needs-design | assigned: ApostateCD | opened 2026-12-04 | updated 2026-12-05

## Why this exists

Apostate laid this design out on 2026-12-04, during the design of the personality cards on #5381. One card there, High Functioning Addict, needs addiction and withdrawal, and neither is built. Addiction then grew into a system of its own, so Apostate asked for it to have its own issue.

This is a design in progress. It is not a spec, and nothing here is ready to build. Conditions, feeding and magic are TehomCD's, so he needs to see this before it is approved.

## What Apostate ruled

### What an addiction is

- An addiction is a condition that happens in play. A character can also start with one.
- A character can be addicted to an addictive substance or to an addictive compulsion. Apostate named drink, narcotics, gambling, drinking blood and devouring souls.
- A character has an addiction value for each addictive substance or activity. Each addiction is fully its own: it has its own value, its own tier and its own withdrawal points.
- A character shows one Withdrawal condition, and its level is that of the worst addiction.

### The four tiers

The tiers are thresholds on the addiction value.

| Tier | Starts at | What it does |
| --- | --- | --- |
| Craving | 15 | The character craves the thing when it is present. There is no withdrawal. |
| Dependent | 45 | A real-life week without the thing adds 1 point of withdrawal. |
| Compulsive | 135 | A check tagged with the Struggle pointed at the addiction has a penalty. The weekly run adds 2 points of withdrawal if the thing was not used that week. |
| Hopelessly Addicted | 415 | Each daily run without the thing adds 1 point of withdrawal. |

### How the value rises

- Every time a character engages in an addictive substance or activity, a silent Willpower check decides whether the value rises.
- A failure adds 1 point, or more for a more addictive thing. The gain applies at most once a scene.
- Each addictive thing sets how hard the check is and how much a failure adds. Apostate: "a very powerful narcotic that is almost guaranteed to be a failed roll and also a higher addiction value added on for failing".
- The game identifies the act through a property. Apostate: "an action or a consumable gets an Addictive property with how much".
- Blood and souls get an easy check.

### How the value falls

- The value goes down each week by 1 plus 5 times the character's withdrawal level.
- The player points one of their own Struggles at an addiction. A Struggle is the negative kind of personality quirk in #5381, and the player writes it in their own words. A check tagged with that Struggle is the check to resist.
- Each successful check to resist has a small chance to lower the value.

### Presence is left to the player

- The game does not work out whether the thing is present. The player decides, and the game trusts the player.
- Apostate: "since a successful struggle check is a positively incentivized behavior, just leave them to do it and trust their judgment". He worries that detecting presence in a room "might be really hard to do cleanly".

### Blood and souls

- Only a blood drinker or a soul devourer can gain those two addictions, because nobody else can use the Feed and Drain actions. A blood drinker is a vampire or a dhampir. A soul devourer is a shade, a Vesperi or a Vulpi, or someone under a curse.
- Needing to feed is not being addicted. The game already has a hunger for these characters (the appetites of #2853). That hunger and the addiction are two things, and one character can have both. Apostate: a Vulpi could be "addicted to eating souls and just doing it for the rush".
- Apostate called these two magical addictions, "if we care about the difference between that and natural ones". No rule tells the two kinds apart yet.

### Starting with one in character creation

- An addiction is one card with variants, and the player picks the variant. Apostate has not named the card.
- The card has three tiers, and each tier is a 5 point disadvantage. A new character may take Craving, Dependent or Compulsive.
- A character reaches Hopelessly Addicted only in play, when a Compulsive addiction worsens.
- Until this is built, the card shows in character creation marked "Not Yet Implemented". A player can still take it, knowing it has no effect in play yet. Apostate ruled this on 2026-12-04. The same holds for High Functioning Addict in #5381.

## Readings Apostate has not confirmed

- The silent check on each use covers every character, and not only one who holds the card. That is how an addiction starts in play.
- A character who takes the card starts at the threshold of the tier taken: 15, 45 or 135.
- The value drops by its weekly 1 point whether or not the character used the thing that week.
- The Addictive property holds three things: which addiction it feeds, how hard the Willpower check is, and how much a failure adds.
- The player says the thing is present by tagging a check with the Struggle they pointed at the addiction. Craving then has no effect of its own.
- The game still sees each use. A week without use adds withdrawal, so the game must know whether the character used the thing that week.
- A new character takes one variant. A Struggle points at one addiction.

## What is built today

Checked on main at `c12bb0f8d` and on a copy of production taken on 2026-11-28.

- **Drink and drugs.** One function takes every dose (`imbibe`, `world/conditions/intoxication_service.py`). It is told which condition the dose advances: Intoxicated, Dusted or Hazed. A dose leaves no record. None of the three conditions has a penalty on production (#5341).
- **Gambling.** A dice game for coin stakes is built (`world/tavern_games`). One function charges every ante and keeps one row for each character for each week. Production has no game written for it.
- **Blood and essence.** These are built as appetites (#2853). One function handles every feeding and records it with its time (`feed_anima`, `world/magic/services/feeding.py`). The Feed and Drain actions refuse a character who has no appetite. A condition named Ravenous deepens as the character's anima drops.
- **Cards.** A card can have variants and ranks. A function can raise the rank of a card a character holds, and nothing lowers one. So the tier that moves in play belongs on the condition, not on the card.
- **Runs.** A daily run and a weekly run exist, and the appetites use both.
- **A Willpower check** exists on production.
- **Addiction and withdrawal.** Neither exists. The drinking code says addiction was left out on purpose as a deeper layer (#2852).

## Still open

- How much a successful check to resist lowers the value.
- The levels of Withdrawal, what each does, and how withdrawal points come off.
- The size of the penalty at Compulsive.
- The difficulty and the amount for each addictive thing.
- The name of the card.
- Tier four starts at 415. The first three thresholds triple each time, and tripling again gives 405. Apostate wrote 415.
- What limits the gain outside a scene.

## Related

- #5381 is the personality cards design. High Functioning Addict there softens the penalties of drink and drugs and makes withdrawal last twice as long.
- #5341 lists the content Apostate writes on production. It holds the penalties of Intoxicated, Dusted and Hazed, and the Withdrawal condition.
- #2853 built the appetites, and #2852 built drink and drugs.
- #5357 uses "struggle" for breaking free of a condition. Apostate and TehomCD agreed on 2026-12-05 that the negative quirk keeps the name Struggle and that the condition system's word becomes "Break Free" for players.




<<<ISSUE #5430>>> Boon asks need a design: how a player aims one at a person and how the target answers
labels: needs-design | assigned:  | opened 2026-12-06 | updated 2026-12-06

A Boon ask needs a design for how a player aims one at a person and how the target answers it. Nothing here is built until Apostate has talked that design through.

## Where this came from

Apostate ruled on 2026-12-06, while #5412 was specified, that social actions aimed at a person leave the action panel and are reached by right-clicking the person. He then ruled that Boon asks are different and get their own issue. His words:

> So we should probably handle boons separately because we are already doing a free text field shorthand so a target sees what someone wants. A boon is different in that it is trying to capture a range of possible mechanical responses that the target is asked to do in order to give someone their boon, and a free form field doesn't work for that. Like with the other social actions, we generally are wanting to apply some kind of condition, like if you seduce someone, they are seduced and that's applying things but any use on a non piloted NPC should probably feel the same. But for boon it matters. Let's kick it and then set up an issue for it

## What the game does today

- **The ask form lives in the action panel alone.** There are four Boon asks: Boon, Con a Boon, Charm a Boon and Menace a Boon. A player picks one in the panel and then picks a target. The player then fills in what is asked (`frontend/src/scenes/components/ActionPanel.tsx:508-545`, `:1216-1224`).
- **The server refuses a Boon ask that carries no ask details.** It answers "This ask needs a boon payload." (`src/world/scenes/action_services.py:508-510`).
- **The right-click menu cannot send one.** It sends no ask details (`frontend/src/scenes/components/PersonaMenu.tsx:600-609`). Previously the menu still listed the four Boon asks, and each click failed. After #5412 the menu no longer lists them, and they stay in the action panel as they are.
- **The other social actions are still in the action panel.** #5412 does not move them, because #5381 is rebuilding that panel's roll set-up on its own branch.
- **The target's consent settings apply.** After #5412 a Boon ask aimed at a player whose settings exclude the sender reads "&lt;target&gt; is not receptive." like any other social action.

## What the design has to settle

1. How a player starts a Boon ask from a person, given that every other social action now starts there.
2. What the sender fills in, and how the range of things the target may be asked to do is shown to the sender.
3. What the target sees, and which answers the target can give.
4. What a Boon ask does against an NPC that nobody is playing.

## Ruled and not yet built

Social actions aimed at a person leave the action panel, and the right-click menu becomes the only web way to aim one. Apostate chose this on 2026-12-06 in a question dialog. The option he chose read: "Social actions aimed at a person are reached only by right-clicking that person. The panel keeps actions that need no target."

This step waits for #5381 to merge. #5381 builds the Context step of a roll into the action panel for an action aimed at a target, so the two changes touch the same screen and one design has to cover them.

## Found alongside, for Apostate to place

The checks for #5412 found three things that touch the same menu. They are listed here so they are not lost. Whether they belong to this issue is his to say.

- **The right-click menu sends no effort level, no call on favor and no strain for an enhancement.** The action panel sends all three (`ActionPanel.tsx:412-425`, `:694`, `:711`). A social action sent from the right-click menu therefore cannot carry them. Once social actions leave the panel, the menu needs them.
- **The right-click menu shows no check card before a roll.** The card of #5373 sits in the panel's target picker (`ActionPanel.tsx:1205-1212`).
- **The free text for the target has no sender.** The request has a text field that the target's view carries (`pose_text`, `src/world/scenes/action_models.py:87-90`; `src/world/scenes/action_serializers.py:1252`). No web screen and no telnet command writes it for a social action aimed at a person. The nearest thing in play is "Attach to Pose", where the action goes out with the sender's next pose.

<!-- discovery:lane=standard;state=awaiting-stakeholder -->




<<<ISSUE #5435>>> Authoring: set the level settings changed by the check difficulty rework (#5405)
labels: authoring | assigned:  | opened 2026-12-06 | updated 2026-12-06

Staff set these in the admin after the check difficulty rework (#5405) deploys. Previously each setting held a fixed number of difficulty points. Now each one counts levels above the scene's level (or above another stated level), so the old stored numbers are wrong until someone sets them. No code change is needed.

- [ ] **Survival.** On the vitals consequence settings page, set Knockout, Death, Wound and Waking ("levels above the scene"). The stored numbers are probably 2 for Death and 1 for the other three. The seeds start Death at 1 and the others at 0.
- [ ] **Flee.** On the flee settings page, set "Levels above the strongest opponent". A 0 means the strongest opponent's own level.
- [ ] **Dream peril.** On the dream peril settings page, set the resist difficulty level. A 0 means the level of whoever caused the peril, else the scene's level.
- [ ] **Fight aftermath.** On each encounter aftermath rule, set the base difficulty level. A 0 means the scene's level.
- [ ] **Escalation pace.** On each escalation curve, set the pace difficulty base level. A 0 means the scene's level.
- [ ] **Ceremony leaks.** On the ceremony settings page, set the leak detect difficulty level. A 0 means the scene's level.
- [ ] **GM limits.** On the five GM level cap rows, check the new highest check level. The migration set 3 for starting, 5 for junior, 10 for GM, 15 for experienced and 20 for senior. Staff are never limited.
- [ ] **Creature and companion levels.** On any creature template or companion archetype that should differ from its scene, set the new level (1 to 30). A blank level takes the scene's level.
- [ ] **Mission levels and words.** Existing mission templates keep their old level ranges (for example 3 to 15); only the seeds changed to 1 to 3. Narrow the ranges staff want narrower. On each mission option that should be harder or easier than its mission, pick Easy or Hard in the new difficulty word field.

The totals on the check ladder itself are in #5418.



<<<ISSUE #5440>>> Content writing: how characters look to others
labels: authoring | assigned:  | opened 2026-12-07 | updated 2026-12-12

The redesign of how a character looks to others (#5403, PR #5438) builds the screens and rules. Staff still have to write the rows and lines they show. Nothing here needs code.

Until this is done, a look still works, but it never reveals what a mask hides, no magical sight exists and perks show no magic text.

## What staff write

- [ ] **Look outcome awards.** For each result of the Perception check, set the chance that a look reveals each hidden detail. Required content lists "Look outcome awards" until a row exists.
- [ ] **Perception check type.** Confirm the check type exists in production. Required content lists it when it is missing.
- [ ] **Magical sights.** Write the condition each sight puts on the viewer and tick what it reads: aura, Mage Scars, perks, true nature. Then write or link the technique that casts it.
- [ ] **Sight expiry.** A sight nobody uses ends after one turn in a fight. Outside a fight it ends after the "sight seconds" value in the settle settings, which starts at 300. Change that number if sights should last longer or shorter.
- [ ] **Perk text.** For each thread perk, write a look text that anyone reads when they look at the character, and a sight text that only a magical sight shows.
- [ ] **Condition text.** Write the sight text on conditions that a sight should describe, including corruption.
- [ ] **Body features.** On each body trait a species adds, set "Spot on the body" and write the line it adds under Oddities.



<<<ISSUE #5577>>> New feature: production records how long a slow web request took
labels: feature, backend, needs-design | assigned:  | opened 2026-12-18 | updated 2026-12-18

## At a glance

- On 2026-12-18 at about 03:05 UTC, ApostateCD saved a condition in the production admin and opened it again. The page took 37 seconds to open. A minute later the same page opened in 2 seconds.
- Nothing on production recorded that request, so the cause could not be found afterwards.
- `http_requests.log` on production is empty. Evennia writes that file only when `DEBUG` is on. The ops doc says it holds one line per web request.
- The web proxy (Caddy) has no access log configured.
- This issue proposes two small records of slow requests: one written by the game, and one written by the proxy. Together they would show whether a slow page was slow in its own code or was waiting on a busy server.
- Logging on the production box is TehomCD's area. ApostateCD asked for this issue so that TehomCD can review both parts before anything is built.

<details>
<summary>What was checked for the 37 second page, and what it ruled out</summary>

- **The page's own work.** I opened the Condition template form in a Django shell that ran main at `b4255ebad` against the dev copy of production. The connection was read-only. The heaviest condition cost 66 queries and 0.23 seconds once the process was warm, and about 3 seconds on the first open in a new process.
- **The scheduled jobs.** All 63 jobs were run once against a copy of production dump `arxii-20261216T033015Z`. Together they took about one second, and the weekly rollover was almost all of it (#5575).
- **The server log.** ApostateCD copied `server.log` and `portal.log` from the box. Between 02:40 and 03:25 UTC the log shows one server process with no restart, no error line, every five-minute tick finishing in the second it started, and memory of 364 MB before and 381 MB after.
- **The first use of that page.** The memory lines show that condition rows first entered the process's cache between 03:01:48 and 03:16:48 UTC. So the slow request was the first use of the condition admin since the deploy on 2026-12-17. A first use is slower, but nothing measured accounts for 37 seconds.

What is left is the part nothing records: how long the request spent in the page code, and how long it waited before the page code started.

</details>

<details>
<summary>Why no request was recorded</summary>

- `Website.log` in Evennia's `evennia/server/webserver.py` writes a request line only when `settings.DEBUG` is true. Production runs with `DEBUG` off, so `/var/log/arxii/http_requests.log` stays empty. The file ApostateCD copied on 2026-12-18 was 0 bytes.
- `docs/operations/ops-access.md`, section "Reading the game logs", says `http_requests.log` is "one line per web request, including client IPs". On production that is not so.
- `infra/ansible/roles/caddy/templates/Caddyfile.j2` has no `log` directive, so Caddy writes no access log.
- Sentry samples 5% of requests for performance (`traces_sample_rate` in `src/server/conf/settings.py`), and no agent command reads it.

</details>

<details>
<summary>Part 1: a slow-request line from the game</summary>

A small Django middleware times each request. When a request takes longer than a threshold, it writes one line to `server.log` that holds the method, the path and the duration.

- **Cost.** Two clock reads and one comparison for each request. A line is written only for a slow request.
- **Level.** The line is a warning, not an error. `_FORWARDED_LEVELS` in `src/evennia_extensions/observability/sentry_twisted.py` sends error and critical lines to Sentry, and the quota is small. The build has to confirm that a warning from the standard logger does not reach Sentry.
- **Contents.** The path without its query string, and no address or account. A path does hold row numbers, such as which condition was opened.
- **Limit.** The timer starts when Django starts on the request. Time a request spends waiting for the server to be free is not counted. A request that waited 35 seconds and ran for 2 would not write a line.

</details>

<details>
<summary>Part 2: a slow-request record from the proxy</summary>

Caddy sits in front of the game, so its duration for a request includes any wait. An access log there would record what part 1 cannot see. It can be limited to slow requests if Caddy's config allows that.

- **Cost to the game.** None. Caddy is a separate process.
- **Privacy.** A Caddy access log holds the client address by default. The config should leave that field out or hash it.
- **Size.** An access log of every request, static files included, grows quickly. It needs a filter or a rotation rule under `/var/log`, where the ops login can already read.

Comparing the two durations for one request says which kind of slowness it was: both long means the page's own work, and only the proxy's long means the server was busy.

</details>

<details>
<summary>Choices for TehomCD</summary>

1. Whether to build part 1, part 2, or both.
2. The threshold for a slow request. Five seconds is the starting suggestion.
3. Whether the proxy log keeps every request or only slow ones, and what happens to the client address.
4. Whether `http_requests.log` should be removed from the ops doc or turned on in another way.

Whatever is chosen, the same pull request corrects the sentence about `http_requests.log` in `docs/operations/ops-access.md`.

</details>



<<<ISSUE #5620>>> Design question: which other commands list the valid choices when a typed name is not found
labels: needs-design | assigned:  | opened 2026-12-21 | updated 2026-12-21

## At a glance

- **What this is:** a design question about one refusal line. No code is asked for until it is answered.
- **Where it came from:** #5614 and its PR #5616. The owner ruled on 2026-12-21 that a mistyped feeling word is answered with the valid words, and chose to switch the rule on for the feel command first.
- **The question:** which other typed inputs should list their choices, and what a very long list prints.

## What is built

A player who types a feeling word that is not on the staff list reads "'adhfskhfa' not found. Choices: Angry, Content, and Seething." The rule is in the shared not-found line: `not_found(typed, choices)` in `src/actions/errors.py` adds the `CHOICES` reason, and an input shape switches it on with `lists_choices` (`src/actions/inputs/shapes.py`). The names are the labels of what the shape's `offered()` returns. Only the feel command's feeling word sets it (`DECLARABLE_MOOD` in `src/actions/definitions/mood.py`). `docs/systems/command-syntax.md` describes the rule.

Every other command still answers "'<typed>' not found." and lists nothing.

## What is open

About 130 other inputs find a row by its name (`NamedRow` in `src/actions/inputs/shapes.py`). Before each one lists its choices, three points need an answer:

1. **Length.** Some lists are short (languages she speaks, travel methods). Some hold hundreds of rows (item templates, techniques). The owner's standing rule is that scene text is never cut short, so a long list needs paging or a different answer, and that answer is not ruled.
2. **What the list gives away.** Some lists depend on what the character knows or can see. A list of every valid name could tell a player something her character has not found out. Inputs that find a person or a thing in the room are out of scope for this reason: a not-found line there must never say who or what is present.
3. **Whether the list is already on screen.** A command whose bare form already prints the choices may not need them repeated in the refusal.

## What an answer would change

Two rules are needed: one for long lists, and one for which lists are safe to print. Once both are ruled, one PR switches each remaining input on or leaves it off. That PR adds no new mechanism.



<<<ISSUE #5621>>> New feature: cosmetics in play and the gameplay around them
labels: epic:items, feature, needs-design | assigned:  | opened 2026-12-21 | updated 2026-12-21

## At a glance

- **What this is.** A design issue for cosmetics in play and the gameplay around them. Cosmetics here means dyes, wigs, lenses, makeup, hair styling, perfume and body art. It needs a design conversation with the maintainer before any spec. It holds no spec yet.
- **Why now.** Character creation now records the coloring a character was born with (PR #5613, issue #5611). The maintainer's rule for that work was that cosmetics are a layer over the natural coloring. On 2026-12-21 he asked for this issue in these words: "We need to make all cosmetics and gameplay around them".
- **What exists today.** More code than expected. A dye item changes hair color when used. A player can restyle another player's character after asking. An NPC stylist has a menu of 30 offers. The natural coloring survives all of it.
- **Why a player sees almost none of it.** On the dev copy of production no dye has ever been made, no market stall stocks one, no stylist stands in any room, and no appearance change has ever been recorded. Nothing a player can do washes a dye out. Wigs, makeup, perfume and tattoos gained in play do not exist.
- **What it would change for players.** A character could change how she looks in play and change it back. The change could matter to how she is recognized, to how she is received, or to a stylist character's living.

<details>
<summary>What is built today, checked against the code at commit d9bd1bae8</summary>

Each line says whether the code is built and reachable, built and not reachable, or absent.

| Piece | State | Where |
|---|---|---|
| A cosmetic change to the real body, with a log row for each change | Built and reachable | `change_appearance` in `src/world/forms/services/__init__.py` |
| An item that changes appearance when used. It sets one listed option, or the user names the option at use, or it blends a color onto the current one | Built and reachable through the `use` action on telnet and the web target menu | `ItemTemplateAppearanceEffect`, `use_item` in `src/world/items/services/usage.py`, `UseItemAction`, `frontend/src/game/target-menu/TargetMenuInputs.tsx` |
| Restyling another player's character, with the target asked first | Built and reachable | Makeover consent from issue #4187, `frontend/src/inventory/components/MakeoverAskNotifier.tsx` |
| An NPC stylist who sells a restyle for coppers | Built. Reachable only where a stylist is placed in a room | `StylingOfferDetails`, `run_styling_offer` in `src/world/npc_services/effects.py`, from issue #2632 |
| The natural coloring kept apart from every cosmetic change | Built and reachable | `NaturalColor`, ADR-5611 |
| Putting a trait back to its natural value | Built, not reachable. No item, action or offer calls it. It is the service a wash-out would call | `reset_trait_to_natural` in `src/world/forms/services/__init__.py` |
| A change that ends by itself: after a set real time, at the end of a scene, or when removed | Built, not reachable. The table, the admin page and the sweep that ends expired rows exist. No service creates a row. It is the place a fading dye or a worn wig would be stored | `TemporaryFormChange`, `DurationType`, the sweep in `src/world/game_clock/tasks.py` |
| Body art: tattoos, scars, brands, birthmarks, runes | Built for character creation and for staff. A player cannot gain or lose one in play | `FormMarking`, `grant_marking` in `src/world/forms/services/markings.py` |
| A scent on an item | A text hook exists on items for what a thing smells or tastes like when used. Nothing treats perfume as something a character wears | `src/world/items/models.py` |
| Wigs | Absent | |
| Makeup as its own thing | Absent. Only hair color and hair style may be changed, so a makeup item has nothing of its own to change | |
| Dyes that know the new coloring | Absent. A dye sets a listed color only. It cannot give a shade, a second color or a pattern, which character creation now can | |
| Fading | Absent. A dyed color lasts until another dye replaces it | |

Crafting can make an instance of any item template (`craft_create_item` in `src/world/items/services/crafting.py`). A player could in principle craft a dye where a station and materials exist. That path was not tested for this issue.

</details>

<details>
<summary>What the dev copy of production holds</summary>

The dev database is a nightly copy of production. This read-only query ran on it on 2026-12-21:

```python
from world.items.market.models import MarketStall, StockListing
from world.items.models import ItemTemplateAppearanceEffect, ItemInstance
from world.forms.models import FormTrait, AppearanceChangeLog, FormMarking, TemporaryFormChange
from world.npc_services.models import StylingOfferDetails
FormTrait.objects.filter(is_cosmetic=True).values_list("name", flat=True)
ItemTemplateAppearanceEffect.objects.count()
ItemInstance.objects.filter(template__appearance_effects__isnull=False).distinct().count()
StylingOfferDetails.objects.count()
AppearanceChangeLog.objects.count()
TemporaryFormChange.objects.count()
FormMarking.objects.count()
MarketStall.objects.count(), StockListing.objects.count()
StockListing.objects.filter(template__appearance_effects__isnull=False).distinct().count()
```

| Question | Answer |
|---|---|
| Traits a cosmetic may change | `hair_style`, `hair_color` |
| Item templates that change appearance | 18: twelve named like "Blue Dye", four older ones named like "Hair Dye: Black", "Prism's Dye" and "Styling Kit" |
| Instances of those templates | 0 |
| Stylist offers | 30, all on the role "Silver Shears Stylist" |
| NPCs placed in rooms | 2, a Threshold Warden and a Town Crier. No stylist |
| Market stalls and their stock | 3 stalls with 4 stock listings. None lists a cosmetic |
| Appearance changes ever recorded | 0 |
| Timed appearance changes | 0 |
| Body markings | 0 |

Eye color is not marked as cosmetic there, and no lens item exists there. The seed that describes the Ariwn Lenses has not produced a row on production.

</details>

<details>
<summary>What is missing, grouped by what a player would do</summary>

- **Get a cosmetic.** The market exists (`src/world/items/market/`), and no stall stocks a dye. No stylist is placed. The twelve dye bottles and the older four overlap.
- **Undo a cosmetic.** Nothing washes a dye out and no dye fades. A character who dyes her hair cannot return to her natural coloring. Another dye of her natural color gives the flat listed color. It does not give back her own shade or pattern.
- **Wear a cosmetic.** A wig or a lens is something worn and taken off, not a change to the body. The timed-change table is built for this and nothing writes to it.
- **Match the new coloring.** Character creation gives shades, two-color patterns and Uncanny colors. A dye gives one flat listed color.
- **Change more than hair.** Only hair color and hair style may be changed. Eyes, skin, makeup, scent and body art in play have no path.
- **Have it matter.** Nothing in this issue's reading ties a cosmetic to how a character is received or recognized. The fashion check, striking features, disguises and the identification check are the existing systems it could touch.
- **Do it for a living.** A player stylist can restyle another character with a styling kit. This reading found no fee and no reputation for that work. The change log names the stylist.

</details>

<details>
<summary>What the design conversation has to settle</summary>

These are open and belong to the maintainer. None is decided here.

- Which cosmetics exist at all, and which of them are worth a mechanic and not only a description.
- For each kind of cosmetic, whether it changes the body or is a thing worn.
- Whether dyes and makeup fade, and what washes them out.
- How a dye meets shades, patterns and Uncanny colors.
- Where a player gets cosmetics: shops, stylists, crafting, or all three.
- What cosmetics do in play beyond the look line, and how they sit beside disguises, which hide who a character is.
- What a stylist character gains from the work.
- Which of the built and unreachable pieces stay, and which are replaced.

</details>

<details>
<summary>What this rests on</summary>

- PR #5613 and issue #5611: the natural coloring, shades, patterns and Uncanny colors in character creation. ADR-5611 records why the natural coloring is stored apart.
- Issue #1108 and issue #1126: cosmetic edits and appearance-changing items.
- Issue #2632: player stylists, NPC stylist services and the styling seed content.
- Issue #4187 and issue #4189: the makeover consent ask, and how it treats a masked stylist.
- `docs/systems/forms.md`, `docs/systems/items.md` under "Cosmetic Appearance Effects", and the "Appearance & Identity" entry in `docs/systems/INDEX.md`.
- The maintainer's ruling of 2026-12-07 on the color mock: "we will have dyes, wigs, contacts, whatever, even if they are magical... this means we need to know someone's natural coloring".

</details>



<<<ISSUE #5627>>> Cleanup: remove the AI tells from the web client
labels: chore, frontend, complexity:high | assigned:  | opened 2026-12-21 | updated 2026-12-23

## At a glance

- **What this is:** a cleanup of the web client. Everything on screen that reads as written by an AI comes out, starting with the words.
- **What it is not:** a redesign. The colors, the layout, and the panels stay as they are.
- **The ruling (owner, 2026-12-23):** "I think I like our current look/layout, I would prefer we focus instead on removing obvious AI tells: the small caps, the redundant titles over sections, dots between phrases, etc. So not so much a redesign as an audit of 'this smells like AI'".
- **The order (owner, the same day):** "I do like some of the suggestions for changed fonts to be less clearly claude. But I think some of the more clear tells would be text: like 'YOURS ONLY' is so obviously AI. Finding and mercilessly killing those grating AI tells is somewhat more important than our graphical layout, which needs to be done sort of holistically so that we can have something that's consistent".
- **Why it matters to players:** the web client is the game. In the owner's words of 2026-12-21, the generated look "makes us look pretty low-effort due to the familiarity people would have (and increasingly despise) when they see it".
- **Still open:** the fonts. The owner picks a set from pictures, and the change then ships once for the whole client under its own issue.

<details>
<summary>What comes out, and what stays</summary>

**The words, first.** Every string a player or staff member can see is read: headings, labels, captions, badges, buttons, tooltips, empty states, placeholders, confirmations, errors, notifications, and the lines the server writes for the web client.

A line is deleted when it does any of these:

- sounds good and says nothing
- comments on the screen or explains a control
- reassures the reader
- repeats the title, the tab, or the panel it sits in
- could sit unchanged on any other app

A line is reworded only when a player would be lost without it. When a line is in doubt, it is deleted.

**The label habits, and what replaces each.**

- Small capitals with wide letter spacing become ordinary words in ordinary case. One shared label style does this, and the fonts stay as they are.
- A section title that repeats what the page already says is deleted. The section keeps a name for screen readers.
- The middle dot between two phrases goes. One shared component sets the parts beside each other instead.

**What stays.** A line that states a rule the player needs, a cost, a limit, a warning's risk, an error, or a question before something is destroyed. Text staff wrote stays as written.

</details>

<details>
<summary>How it ships</summary>

One pull request for each area, so each can be read in one sitting. Every one carries before and after pictures and a table of the old and new wording.

1. Scenes and play. This one also builds the shared label style and the component that replaces the middle dot.
2. The character sheet and magic
3. Character creation
4. The almanach, the roster, and the pages around them
5. Staff and GM pages
6. Lines the server writes for the web client

They build on #5626, which rewords the labels that speak to the player. When an area is done, two reviewers who know nothing about the work read its remaining strings and name the ones an AI wrote. That repeats until they find nothing worth cutting.

</details>

<details>
<summary>What was measured on main</summary>

- **Small capital labels.** 97 component files style a label as letter-spaced capitals (`uppercase` with `tracking-wide` or wider). That is why "Your conditions" read as "YOUR CONDITIONS" on screen.
- **The middle dot.** 285 lines in 154 component files join two pieces of a label with a middle dot. The owner on 2026-12-21: "It's another sort of claude signature, so I'm not a fan of it."
- **Fonts.** `frontend/index.html` loads Cinzel for headings and EB Garamond for body text, a common pick for a generated fantasy page. Cinzel has no lower case: its small letters are drawn as small capitals, so a heading set in it reads as small capitals even in ordinary case.
- **Strings.** A script that reads the client's source finds about 14,000 pieces of text that could reach the screen. Counting each wording once leaves about 9,900. A few of those are code and never show.

</details>

<details>
<summary>The redesign that was not taken</summary>

This issue first asked for a look of its own. A redesign was drafted as #5673 and shown to the owner, who chose to keep the current look. #5673 is closed and none of it was merged. The font options the owner will choose from come from that draft.

</details>

## Discovery assessment

<details>
<summary>The owner has stated the outcome, so the words need no separate spec</summary>

- Outcome: nothing on a web client screen reads as written by an AI. The tells the owner named are gone: small capitals, repeated section titles, dots between phrases, and lines like "YOURS ONLY".
- Success signal: two reviewers with no knowledge of the work read the remaining strings and name none worth cutting. The pictures of the main screens show no small capital label, no repeated title, and no middle dot.
- Stakeholder provenance: the owner set the outcome and the order in the two rulings quoted above. Players and staff who use the web client read the result.
- Impact: words and label styling in the web client. No behavior, permission, data, or API changes, and any line can be put back.
- Lane rationale: lightweight. The work is wide, but it is one kind of change. Each line gets one question, whether it reads as written by an AI, and the owner has already said what happens when it does. No choice about the product is left in it. The fonts are a choice, so they are left out of this and wait for the owner's pick.

</details>

<!-- discovery:lane=lightweight;state=complete -->



<<<ISSUE #5641>>> New feature: a hidden condition must be identified before anyone can cure it
labels: feature, backend, needs-design | assigned:  | opened 2026-12-21 | updated 2026-12-21

## At a glance

- **What this adds:** nobody can cure a hidden condition until somebody has identified it. Two parts are still open: which conditions need identifying (question 1), and what a dispel does to a condition nobody has identified (question 3).
- **Why it matters to players:** a character who is good at working things out becomes the person a sick or cursed character needs. Today a healer can cure a curse that nobody has recognized.
- **What it also fixes:** today the Treat list shows a character's hidden conditions by name to anyone in the scene.
- **Where the rule comes from:** the owner stated it on 2026-12-21 while the design of #5618 was being discussed, and agreed the same day to give it an issue of its own.
- **What is still open:** four questions for the owner. They are at the end of this issue. Nothing is built until they are answered.

<details>
<summary>The owner's words</summary>

"There's a lot of things I want to have tied [to] combat [and] the capability of knowing ... basically the smart guy who figures things out. Like, basically, conditions should only be curable if someone is able to identify them, for example."

</details>

<details>
<summary>What the game does today, as the code stood on 2026-12-21</summary>

Staff can mark a condition as hidden from other people (`ConditionTemplate.is_visible_to_others`). A curse, a compulsion and corruption are the usual examples.

- **Finding a hidden condition is built.** A character can study another character. If her roll and her senses are good enough, she reads the hidden condition, and she may tell its bearer (`study_person` in `src/world/forms/services/study.py`). The game keeps that one roll for the scene in `LookResult`.
- **Treating ignores whether the condition is hidden.** `get_treatment_candidates` in `src/world/conditions/services.py` offers a treatment for every open condition on the patient. The web client and the telnet `treat` command both print the condition's name in that list. A player can therefore open Treat on another character and read the name of a curse that nobody has found.
- **Dispelling ignores it too.** A technique removes each condition staff listed on it (`_attempt_removal` in `src/world/magic/services/condition_application.py`). The caster does not need to know that the condition is there.

The Treat list is the part that is wrong today, whatever is decided about the rest.

</details>

<details>
<summary>What can be reused</summary>

- **Study** is how a character identifies a hidden condition. This issue adds no second way to look.
- **The checks before a treatment** (`_treatment_pair_gates`) already decide which treatments are offered and which are refused. The new rule belongs there, so that the list and the refusal agree.
- **#5618** is still being designed and is not built. It would make some characters' magic stronger at the moment they work something out. Its current design counts finding a hidden condition as one of those moments, so the two features would support each other.

</details>

<details>
<summary>The questions for the owner</summary>

1. **Which conditions need identifying.** The rule under "What this adds" covers only hidden conditions. A visible wound or a visible rage could stay treatable by anyone.
2. **Who has to know about the condition.** The healer could need to have identified the condition, or it could be enough that somebody told the healer or the patient.
3. **What a dispel does to a condition nobody has identified.** The technique could fail to touch it, or it could still work at a higher difficulty.
4. **How long the knowledge lasts.** The game keeps a study's roll for one scene. A long curse may need to stay identified for as long as it lasts.

</details>



<<<ISSUE #5645>>> Authoring: the NPC who teaches the first anima ritual (#5603)
labels: epic:magic, authoring | assigned:  | opened 2026-12-22 | updated 2026-12-22

**At a glance**

- #5603 lets an NPC teach a new character her first anima ritual, and lets a tutorial mission wait for it. This issue lists what staff enter.
- Until staff place the NPC, players see no change: the sheet's Magic tab keeps its "Create anima ritual" button.
- Placing the NPC changes every new character's sheet at once, so it comes last.

**The list**

- [ ] **Open "Create the missing default rows" in the admin, tick "Anima ritual teacher" and press "Make the ticked groups".** It makes one NPC role, its offer, an outcome pool and three outcomes, with PLACEHOLDER names. It places no NPC. Rename these rows and do not delete them, because the page makes each row only once (#5640).
- [ ] **Rename the role.** Players read this name in the room and on the sheet.
- [ ] **Rename the offer and set its difficulty.** The label is the line a player picks when she talks to the NPC. "Check difficulty level" is how hard the roll is. The button sets it to 1. A harder roll gives more characters a side effect. It never stops anyone from learning the ritual.
- [ ] **Rename the three outcomes.** They are for Critical Failure, Failure and Critical Success. A player reads the name when the roll lands on that outcome. The two bad ones each leave a cosmetic Mage Scar of tier 1. More outcomes can go in the pool. None may kill, and any Mage Scar must be cosmetic. The admin refuses the others.
- [ ] **Choose the bonus for Critical Success.** The outcome has no effect until staff add one.
- [ ] **Add the mission step.** In the Mission Studio, an External act option takes the act "Anima Ritual Learned".
- [ ] **Place the NPC last,** in a published room, through the World Builder or with telnet `functionary place`. The Required content row "An NPC teaches the first anima ritual" goes green when nothing is missing.




<<<ISSUE #5658>>> [sentry] 2 unresolved issues in production
labels: sentry | assigned:  | opened 2026-12-22 | updated 2026-12-22

<!-- sentry-digest -->
Unresolved issues in Sentry. **Details are deliberately not copied here** (public repo) - open the link to read the message, culprit and stack.

| Sentry | Level | Events | Users | First seen | Last seen |
| --- | --- | --- | --- | --- | --- |
| [ARX2-1D](https://sentry.io/organizations/arx2/issues/7911567895/) | error | 1 | 0 | 2026-12-21 | 2026-12-21 |
| [ARX2-Y](https://sentry.io/organizations/arx2/issues/7771381562/) | error | 1 | 0 | 2026-12-21 | 2026-12-21 |

**Working one of these:** read it in Sentry, then establish whether a fix is already in the *deployed* build before closing anything - `docs/operations/sentry-triage.md` has the check. `sentry_resolve.py <SHORT-ID>` once the fix is live; `--status resolvedInNextRelease` when it is merged but not yet deployed. Close this digest when every row is handled - the next scheduled run opens a fresh one if anything is still unresolved.


<<<ISSUE #5666>>> Design: a player can choose to sacrifice their character for something spectacular
labels: epic:vitals, needs-design | assigned:  | opened 2026-12-22 | updated 2026-12-22

Nothing in the game lets a player choose to give up their character's life. This issue is for designing that choice. It was part of #5374, and the maintainer ruled on 2026-12-22 that it needs a design of its own.

**Why it matters.** Self-sacrifice was a major part of Arx 1. A player who loses their character that way should get to do something truly spectacular with the loss, and the other players there should see it happen.

**What exists today**

- A roll decides whether a character dies from damage or from Soulfray. The player has no say in it. #5664 adds a roll that can block lethal damage, and the player does not choose that either.
- Audere puts a certain death off until the fight ends, so a doomed character already keeps acting until then (ADR-4098, `defer_or_apply_certain_death` in `src/world/vitals/services.py`).
- A sacrifice to a being, or at a ritual, is an offering of items (#4500). It is a different thing with the same name.

**What the design has to settle**

- When a player can make this choice, and whether the character must already be close to death.
- What the character can achieve by it that they could not achieve otherwise.
- How the player confirms it, since a death cannot be undone.
- Who sees it, and how it is remembered afterwards.
- Whether it goes through the death check from #5664 or happens for certain.

This issue is done when the maintainer has approved a design that settles these five points.

This starts with a design conversation, so nothing should be built from this text alone.



<<<ISSUE #5725>>> Design question: how good a piece of trial evidence is, and how compelling a character makes it
labels: feature, needs-design | assigned:  | opened 2026-12-24 | updated 2026-12-24

## At a glance

- **What this is:** a design question about evidence at a trial. Nothing here is approved to build yet.
- **What the owner wants eventually:** a check on how compelling a character makes a piece of evidence. The quality of the evidence, real or forged, makes that check easier or harder.
- **Today:** real evidence counts for a fixed amount and nobody rolls. Forged evidence has a roll in the code, but the web page never asks for it.
- **Fixed separately:** a small bug fix will make the forger's roll happen. It settles none of the points at the end.
- **Still open:** seven points, listed at the end. None has an answer yet.

## What the owner said

2026-12-23:

> Ideally we'd want to eventually have checks around how compelling you make any given evidence, where its quality (real or forged) makes things easier or harder

"Eventually" means the full system is not being built now. This issue keeps the words and the facts together until it is picked up.

## What exists today

<details>
<summary>How a character helps somebody who is held for trial, and what each button scores</summary>

An arrested character waits for their trial, and the wanted board lists them under "Held for trial". Another player's character can press "Help them" and then one of two buttons (`frontend/src/justice/components/WantedBoard.tsx`). Both call `submit_exculpatory` in `src/world/justice/pipeline.py`.

| Button | What it adds to the defense | Roll |
|---|---|---|
| Submit evidence | 10, always (`EVIDENCE_WEIGHT_REAL`) | None |
| Manufacture it | 0 to 8, by how well a check went (`EVIDENCE_WEIGHT_MANUFACTURED_MAX`) | The code scores a roll, but nothing makes the roll. Every forgery scores 4 |

If the total reaches half the weight of the case against them, and at least 10, the prisoner is released without a trial. Otherwise the total counts for the defense when the trial is held.

Neither button asks for an item, a clue or a deed as support, so today the evidence has no quality of its own. The amounts are placeholders.

</details>

<details>
<summary>Parts of the game that already deal with evidence or persuasion</summary>

- **Evidence as an object.** A crime witnessed in a scene leaves a `CrimeEvidence` row that a character can gather, destroy or doctor (`src/world/justice/evidence.py`). Nothing connects it to a trial.
- **How good a forgery is.** A character can forge that evidence to frame somebody. How well they did is stored as a number, `tamper_quality`, which is added to the difficulty for whoever examines it (`src/world/justice/frame_jobs.py`).
- **Checks.** "Forge Evidence", "Gather Evidence" and "Scrutinize Evidence" are seeded (`src/world/seeds/security_checks.py`). At the trial the accused rolls a check named "Court Advocacy", which no seed creates.
- **Being found out.** `expose_exculpatory` makes a forger answer for evidence tampering. Nothing in the game calls it yet, so a forgery is never found out.

</details>

## Still open

1. Which check decides how compelling a character makes a piece of evidence, and whether the same check covers real and forged evidence.
2. What gives real evidence its quality, and whether it has to be something the character gathered in play, such as a `CrimeEvidence` item.
3. What gives a forgery its quality: the forger's roll, the `tamper_quality` that forged evidence can already have, or something else.
4. Whether the forger has to present the forgery, or one character can make it and another present it.
5. What happens when the check goes badly: the evidence counts for less, it counts for nothing, or it raises suspicion.
6. When and how a forgery is found out, and by whom.
7. Whether the accused and the characters helping them present evidence in the same way, and whether that happens before the trial, during it, or both.

## Related

- #2378 built arrests, trials and the two buttons.
- #1825 built the evidence a crime leaves and the forging of it to frame somebody.
