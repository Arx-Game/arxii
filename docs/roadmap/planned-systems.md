# Planned Systems — designed/intended, not built on either surface

**Purpose:** a durable home for systems and capabilities we intend to build but that have **no code
yet** (no service, model, viewset, Action, or command). Much of this was previously *implied and never
recorded* — mentioned in passing and silently lost. This registry exists so that design intent stops
disappearing. It is **explicitly incomplete and is the capture surface going forward** — add to it
freely; an entry here is recorded intent, not a commitment to a date.

**Relationship to other docs.** Per house policy (*journeys are milestones; only journey-driven issues;
no speculative issues*), planned-but-unbuilt systems live **here**, not as kanban issues — a system
graduates to an issue/milestone only when it becomes next-up. The
[player-reachability audit](../audits/2026-06-25-player-reachability-coverage.md) links its
PLANNED-UNBUILT tier here. Where a planned system *does* already have an issue/milestone, it is cited.

**Status key:** `intent` = no code; `partial` = a piece exists (named here) but the core is unbuilt;
`unrecorded` = surfaced from design conversation, not previously in any doc/issue.

> **Last full verification: 2026-08-05** — every entry below was checked against code (not docs) in
> the ledger-accuracy sweep. Twelve entries previously listed as unbuilt had in fact shipped; the
> still-unbuilt remainder was filed as issues #2985–#3004 and each is cited inline. ✅ DONE entries
> are kept as one-liners for provenance; their detail lives in the system docs.

---

## Cross-cutting primitives (build once, reused widely)

- **Damage/condition immunity & vulnerability framework** — "people who can't drown," vampires harmed
  by sunlight, fire-immune species, etc. `partial` — **#1740/#1588** built the core unified seam
  (resistance counts as extra levels of toughness through `mitigate_flat_damage` and `toughness_level` since #5424; immunity = high resistance not boolean, ADR-0073) plus the first
  live trigger (Sunlight Exposure); **#1714** routed vehicle-hazard drowning/falling through it;
  **#1744** (ADR-0069) shipped the companion/location mitigation layer. Species-specific triggers
  beyond sunlight and the vehicle-hazard pair are still unbuilt.
- ✅ **Perception taxonomy + broadcast-exclusion registry + canonical perception-check seam** —
  DONE (#2997). Verified the "who perceives what is real" question against the seven shipped
  per-observer mechanisms rather than building a fourth: they split into three genuinely
  different axes (room-broadcast membership, per-viewer content shape/tiering — ADR-0170 snapshot
  vs ADR-0214 live recompute, deliberately not unified — and downstream read-time feed filtering),
  documented in `docs/systems/scenes.md`'s "Perception & altered reality" section. The one real
  gap (Axis 1 had a repeat-offender risk — `_dreamside_occupants` was already hand-rolled into
  `message_location`) is closed by `register_broadcast_exclusion`/`resolve_broadcast_exclusions`
  (`flows/service_functions/perception_registry.py`). Also shipped: the canonical single
  AD&D-style perception-check seam, `resolve_perception_check` (`world/checks
  /perception_services.py`), the ONE roll every perceive-the-real mechanic should resolve
  through going forward (ADR-0033 boundary: reveals wrongness, never identity). **Still
  `intent`, deliberately deferred pending a real consumer:** a `SceneRound` mode/variety axis for
  "different participants perceive different realities in one recorded round" — no live
  consumer yet (no haunting/vision/glamour system in flight); file its own issue when one queues,
  building on the Axis-1 registry + Axis-2 tiered-audience shape rather than new machinery.

## Scenes & RP

- **Frictionless / implicit scene start** — a directed interaction starts a scene with no staff staging
  (`ensure_scene_for_location` is built-not-wired; only explicit StartScene wires it). `partial` — #1309, ADR-0006.
- **Provisional, EPHEMERAL-by-default scenes + explicit keep-vs-discard agency** — never auto-persist
  RP; the player decides what is kept. Summary draft→agreed exists; scene-level keep/discard does not.
  `partial` — #1309, ADR-0006.
- ✅ **Auto-close an empty scene** — DONE (#1361).
- **Intimate / private relationship scene variety** — a distinct scene mode (and mechanics) for the
  scenes where relationships are tested and capstones created. `intent`.
- **GM-run-table as a live scene variety** — today `GMTable` is only a membership grouping, not a live
  scene mode a player-GM runs. `intent`.
- **Dreamstate / illusionary scene varieties** — superseded in part: dreams shipped as a room layer and
  disguise as form overlays (see the perception-taxonomy entry above). What remains is the scene-level
  shared-altered-reality mode (the deferred `SceneRound` perception-split — see that entry; no issue
  filed yet, no live consumer). Dreams also have **zero web surface** — **#3003**.
- ✅ **Community pose-of-the-scene award** — DONE (#3738): best in scene is one of the four weekly
  nomination settlement paths; nominations replaced the `WeeklyVote` budget.
- ✅ **New-player onboarding tutorial** — DONE (#1035; T1–T7 mission chain + e2e journey). Still
  `intent`: **friend list / "looking for RP" finder**; rich-text composer / conversation threading.
- **Automatic scene / story-beat development awards** — granting development points from
  scene participation and completed story beats, rather than only per-resolved-check.
  `intent`. A 2025-08 scaffold (`world/progression/services/scene_integration.py`:
  `award_scene_development_points`, `calculate_automatic_scene_awards`, and three
  category helpers) was **removed in #3004** as uncalled and broken — it read a
  nonexistent `Scene.title` and would have raised on first call, and its award
  calculation was a participation stub with an unwritten TODO list. Removing dead code
  is not a ruling that the feature is unwanted: `docs/roadmap/gm-system.md` still treats
  story-beat rewards as revivable, and `GMAwardAction` is explicitly *not* their
  replacement. What exists today is per-check development (`award_check_development`,
  hooked at the `perform_check` chokepoint via `world.checks.services
  ._award_check_development`, #3039; threaded through every production caller —
  combat, scene actions, and the resist path — by #3066) and GM fiat
  (`GMAwardAction`); neither awards from scene participation. Design is open.

## Combat depth

- **Ranged / reach / archery** — `partial`, NOT greenfield. Technique targeting already has range
  bands (`SAME`/`ADJACENT`/`ANY`, `world/magic/models/techniques.py`), a `RANGED` weapon class, and a
  `bow`→`archery` skill mapping. Missing: positioning/range enforcement, line-of-sight, distinct
  archery actions. `partial`, `unrecorded`.
- **Mounts** — `partial`: mounted **combat** is DONE (#1843 — mount/dismount companion actions, charge
  + joust, mounted bonus/lance penalty, STABLES room feature). Mounted **movement** (travel-speed or
  room-transit effect while mounted) is still unbuilt; the `travel_speed` ModifierTarget exists with
  no source populating it.
- **Verticality / flying / rooftops** — vertical space and an aerial layer player surface (a
  positioning `enter_aerial` path exists internally but no player surface). `intent`, `unrecorded`.
- ✅ **Knockback + trap-into-combat hazards** — DONE (#1317).
- ✅ **Out-of-combat reactive interpose / DANGER-round arming** — DONE (#1316).
- ✅ **Shapeshift (voluntary + rage) + combat profiles** — DONE (#1111; `assume_alternate_self` /
  `revert_alternate_self`, derived `in_control`, `ShiftFormAction`/`RevertFormAction`, ADR-0014).
- ✅ **Transformation cause-paths** — DONE (#1604; `trigger_transformation` seam, technique
  `ASSUME_ALTERNATE_SELF` effect, involuntary trigger via flows, at-will gated by capability).
- **Combo mechanics — fuller rules** — combos exist (upgrade/revert); the exact rules need design.
  `partial`, `unrecorded`.
- ✅ **Soulfray-risk accept + fury commit** — DONE (#1454).
- **Duels** — non-lethal PvP + lethal PC-vs-significant-NPC. Milestone #8; NPC-tier lethality gap M#10
  (ADR-0023/0038/0040). (The duel *Actions* exist and are web-dispatchable.)

## Magic & progression

- ✅ **Ritual anima pools (the former "spell system")** — DONE (#3001, ADR-0205). All PCs are
  Gifted, so the quiescent-floor framing dissolved; rituals became the generalized-magic home
  instead of a `Spell` model. `Ritual.anima_requirement` + contribution routes
  (channel/prick/gash/sacrifice, death harvest ×20), `hedge_accessible` wired as the
  browse+perform eligibility predicate, blood-magic taints, anima 100×level with flat +1/day
  regen, +1 stat point per level against the seeded stage caps, and the first authored
  per-stage class health rates. Ritual catalog content (Mirrorwalking, demon rites) is a
  separate authoring pass.
- ✅ **Post-CG Gift acquisition** — DONE (#1579 path-crossing grant; #2116 XP-buy/teaching-offer
  surface: `learn`, `/api/magic/gift-unlocks/purchase/`).
- ✅ **Trainer system** — DONE (#2440 TRAIN effect: NPC teaches a technique for AP + coin;
  `NPCRole.teaches_tradition`, per-technique offers with costs; seeded Academy Trainer +
  tradition-gated trainers + ghost tutelage #2460; Training Room AP discount). Check-based technique
  learning follow-ups: #2739 done; #2740 (the technique's own casting skill joins the learning roll,
  counted once) and #2741 (an Academy trainer's staff-set instruction bonus, carried by the meter, and
  no self-study penalty) done.
- **Path discovery / research / switching** — beyond listing next options. `intent`.
- ✅ **Resonance→aspect / aspect-in-magic** — resolved (#1363 closed; resonance→aspect mapping was
  rejected earlier as double-counting, #1357).
- ✅ **Soulfray progression** — DONE (#712).
- **Multi-target per-target consent state machine** — ADR-0045, `partial`.
- **ResonanceGrantReversal** — endorsements are currently irreversible. `intent` (named in code).

## Gift & resonance economy (ADR-0050–0057)

Designed as a connected set (ADRs 0050–0057); most of it has now landed. See
[`player-capability-ledger.md`](player-capability-ledger.md).

- ✅ **Major/Minor gift taxonomy** — DONE (#1577; `Gift.kind`, ADR-0050).
- ✅ **Species abilities as Minor Gifts** — DONE (#1580; `SpeciesGiftGrant` + `provision_species_gifts`,
  seeded vampire/lycan/dhampir sun-sensitivity, Wolf's Fury, Hunger, shade content; gift-lineage reach
  #2891). Content authoring continues — #2764.
- **GIFT thread anchor + per-target-kind cost** — a `GIFT` `TargetKind` + per-kind cost axis;
  gift-threads the costliest kind. ADR-0051. `intent`.
- **Gift resonance from the woven thread** — a gift's affinity read from its gift-thread resonance
  instead of the fixed `Gift.resonances` M2M. ADR-0052. `partial`.
- ✅ **The one specialization engine** — DONE (#1578; resonance × {gift, path, role} → customized
  techniques, ADR-0055/0016).
- ✅ **XP-unlock contract** — wired (#2131 closed the inert/unreachable spend loops; ADR-0053).
- **Signature technique-thread** — re-scope `TargetKind.TECHNIQUE` to a per-technique signature delta
  (own resonance, may diverge → discordant signature). ADR-0056. `partial` (the sibling gift-thread
  specialization #1581 landed). The additive signature bonus that ADR-0072 built instead was
  replaced by thread perks in #4458.
- **Fall / Redemption conversion service** — resonance-type conversion without violating the monotonic
  `lifetime_earned` invariant. ADR-0054. `intent` — the conversion-table defect is one of the four
  tracked on #2967.
- **Covenant of the Court** — new `CovenantType.COURT` reusing the covenant substrate. ADR-0057. `partial`.

## Relationships, covenants & collectives

- **Relationship mechanics** — `partial`, and much further along than previously recorded: the
  mechanical payoffs ARE consumed (`bond_combat_bonus`/`bond_bonus`/`relationship_gated_contributions`
  read by combat clash/services and scene action services), and decay is computed-on-read over
  `DECAY_DAYS` (no cron needed). Still unbuilt: teamwork/coordination gating (scope = encounter
  participants + engaged covenants — the Covenant IS the group scope, not a future Party model, see
  below), the consent/deceit safety layer, and the content passes listed in
  [relationships.md](relationships.md).
- ✅ **Adventuring-party model** — DONE: the Covenant IS the party primitive (Covenant of the
  Durance) — group formation (#519/Slice B), shared legend (`CovenantLegendCredit`), and
  coordination all ride the existing covenant substrate; no separate Party model exists or is
  planned. Missions/voyages/consent still carry their own membership slices for their own
  purposes — that's unchanged and orthogonal. Minor (guest) covenant membership + a covenant
  treasury shipped in **#2992** (ADR-0213) — see [covenants.md](covenants.md) and
  `docs/systems/covenants.md`.
- ✅ **NPC reputation model** — DONE (`NpcRegard` −1000..1000 + `NpcRegardEvent` + config, with
  society/organization twins). Gap: **shops never read it** — no standing-based pricing or access.
  **#2995**.
- ✅ **Org-level ritual-leadership permissions** — DONE (#708).
- **Society politics** — mostly built since last recorded: territory (gang turf + crime cascade),
  warfare (see below), leadership succession (houses `SuccessionLaw`/`Title`/`FealtyEdge` + heredity),
  world-event influence (proclamations/propaganda/obligations). ✅ **House Stature** — DONE
  (#3091, ADR-0209/0210): perceived-vs-true deterrence spine (renown/military/economic/allied −
  crisis drag), cohort bands scaling ambient predation, rank-relative prestige → prosperity,
  spy reads + whisper campaigns, consort/paramour union vocabulary, six-step `TitleTier`,
  first live `MOST_POWERFUL_GIFTED` rater. ✅ **Predator ecology** — DONE (#3093, ADR-0211): predator bands on the slow
  menace ladder (~10 crons rumor→raid), deterrence-blind Afflictions with SIGNS +
  capped spread, scout/sabotage spycraft, grand-display upward bluff. ✅ **Org pacts + marriage-in-play** — DONE
  (#2999, ADR-0212): OrgPact/PactKind lever instrument with ratification + stamped
  betrayal, betrothal → WEDDING rite solemnization, and the any-viewer match dossier.
  The deterrence arc (#3091 → #3093 → #2999) is complete. ✅ **Wedding consent +
  Coronation + divorce prestige** — DONE (#2358): consent-gated WEDDING solemnization
  (both spouses accept at ceremony START, union+pact mint at FINISH), CORONATION
  (solemnize-only, one-off per (honoree, title)), and unilateral `initiate_divorce`
  (both spouses' personal prestige hit, initiator steeper); remaining follow-ons are
  content passes and the still-deferred discovered-spouse-murder prestige hit (needs
  justice-app victim tracking, which doesn't exist yet).
- ✅ **Battle / army / warfare system** — DONE (`world/military`: `MilitaryUnit`/`Army` + services;
  `world/battles`: staging, resolution, fortifications, vehicles, war funding, city defense). War
  covenants now have somewhere to resolve into.

## Crafting, economy, items, estates

- ✅ **Item-creation pipeline** — DONE (`ItemCreateHandler` mints `ItemInstance` from
  `CraftingRecipeKind.ITEM_CREATE`; expressiveness arc #2881 added accents/ladders/refinement).
- **Materials / resources + harvesting loop** — `partial`: materials exist as crafting *requirements*
  (`MaterialCategory`, `CraftingMaterialRequirement`), but no player loop *produces* them —
  `world/agriculture` yields food only. Personal gathering (foraging/mining/salvage) is `intent` —
  **#2998**. Domain-level production is #2540's territory.
- **Recipe acquisition** (discover / learn / buy, skill-gated) — `intent`.
- ✅ **Crafting-station durability + repair economy** — DONE (#1234).
- ✅ **Crafting Action + telnet command** — DONE (#1866/#1931 closed the coverage gap).
- **Store / shop / vendor + player↔player trade** — `partial`: the market shipped (stalls, NPC stock,
  PC ware listings, fence #2862, finishing/service offers, fashion showcase economy #2959). ✅
  **Negotiated two-sided player↔player trade + barter** — DONE (`TradeSession`/`TradeItemStake`,
  `world/items/trade/`, atomic stage/confirm/execute; #2990). Still `intent`: **auction** — no
  bid/lot/time-boxed-escrow substrate; not two-party-confirm shaped, deferred to its own issue.
- **Ship system** — `partial`: battle vehicles (#1714), persistent ships + upgrades/repair +
  ship-as-sanctum (#1832), and **out-of-combat sea travel** (`Voyage` + actions + telnet) are all
  built. Still `intent`: **crew as named NPCs and cargo as tracked goods** — both are PLACEHOLDER
  integers on `ShipDetails`. **#3000**.
- **Servants, vaults, estates** — split by verification:
  - ✅ **Vault security / access lists / theft** — DONE (`VaultDetails` + `VaultAccessEntry` +
    vault services, org vaults with holdings/transit; `steal`/`steal_permitted` +
    `TheftNotPermitted` gate).
  - **Servant daily-life behaviors** — fetch shipped (#2276); meal/bath prep, message-carrying,
    announcing visitors, guard/doorman duty, and `assign_servant`/`unassign_servant` remain.
    **#2989**.
  - ✅ **Building→neighborhood→domain progression** — #696: built (2026-09-05 run,
    finished 2026-09-15). Items 1-2 (collection difficulty from local order/crime, the
    "Collect the Levies" worked example) shipped first; the remaining six gaps in one PR:
    Area elevation rules (`AreaElevationRequirement`, `DeclareElevationAction`: held
    buildings, area ORDER and coppers, player-declared), area→area ownership resolution
    (`effective_owner_for_area`, self-first, most-specific wins), `Domain.defenses` with
    the garrison seam (`DomainGarrisonPost`, `effective_defenses`; predation reads it),
    steward material grants and the house-set asking price (`OrgMaterialLedgerEntry`,
    `grant_material_stock`, `set_asking_price`; auto-sell prices from it), temporary
    instance entrances with area inheritance (`spawn_instanced_room(anchor_room=,
    area=)`, the `instance_entrance` package, `MissionOption.instance_area`), and the
    steward's check setting a PC run's difficulty (`OrgTask.derived_difficulty` from
    the task's level, the local order and the check's success levels, #5405; the Quarry and Lumber camp
    holding kinds with `HoldingMaterialSource` rows seed beside the Farmland). Left
    as seams: the garrison's combat contribution (`garrison_term` returns 0 until
    TehomCD's military side wires it) and every magnitude marked PLACEHOLDER.
  - ✅ **Room-feature systems** — DONE far beyond Sanctum: Library, Training Room, Lab, Command
    Center, Granary, Siege Deck, Bank, Notice Board, Town Crier, Social Hub, Vault, Brig, Stables,
    Workshop of Iniquity — all registered, seeded, with live effects. (#675/#673 closed.)
  - **Property purchase + decoration economy** — the *acquisition front door* (buy land/rooms,
    commission construction with coin) and the furnishing loop (decor → room stats read in scenes)
    are unbuilt over shipped substrate. **#2991**.
- **Touchstone items + magical reagents + personal attunement framework** — `partial`. #707 shipped
  the framework (ADR-0087); a full per-resonance/per-tier catalog is separate content-authoring work.
  Follow-up: #1859 (leveled/Path-scaled component requirements).
- **Asset / Companion subsystem** — #672 (closed as umbrella). Companion/familiar half shipped;
  NPCAsset informant promotion shipped (#1872). Still `intent`: gifts/paths built around
  companionship beyond the one shipped Gift; distinction-granted starting assets; asset gameplay
  loops (tasking/intel/income); compromise/loss lifecycle; voluntary sharing; guard/fan/minor-ally
  variants.

## Species & racial framework

- **Species/racial framework** — the substrate AND seeded ability content shipped (`SpeciesGiftGrant`
  + provisioning #1580, sun-sensitive species, moon content #2845, appetite/shade content;
  environmental vulnerability via #1740). Content authoring continues on #2764. Of #2993's two
  *mechanics* halves:
  - **Language mechanics** — [BUILT & WIRED] (#2993, ADR-0214): `Language.trait` links a
    `TraitType.LANGUAGE` Trait so per-character fluency is an ordinary `CharacterTraitValue`;
    `provision_starting_languages` grants CG starting + `is_universal` languages at
    `finalize_magic_data`; `SetLanguageAction`/`TrainLanguageAction` (+ telnet `speak`/
    `train_language`) cover sticky-default switching and weekly DP-gated training;
    `say`/`whisper`/`mutter` resolve a per-utterance language and render it per-listener via
    deterministic live comprehension (`garble_text`, never a persisted snapshot — see ADR-0214);
    `GET /api/species/my-languages/` + the composer's `LanguageSelector` and sheet
    `LanguagesSection` are the web face. See [species.md](../systems/species.md)'s Language
    Mechanics section.
  - **Racial progression** — "growing stronger at racial abilities" — still `intent`, no
    species-scoped advancement track exists in `world/progression`. Deliberately left as a
    needs-design open question rather than built alongside language mechanics: flagged in a
    2026-08-14 comment on #2993 pending TehomCD's ruling on shape (a Minor-Gift-thread pattern per
    ADR-0050/0051, a dedicated per-species track, or something else).

## GM tooling, missions, knowledge

- **Umpire check-modifier tooling** — GM applies ±difficulty/advantage in-flight. `intent`.
- **GM trust→risk leveling curve**; **live Situation/Encounter session resolvers** (beyond the GM-mark
  placeholder); **cross-table GM availability marketplace**. `intent`.
- **Mission player journey on `action.run()`** — mission play runs only through a ViewSet today
  (ADR-0001 gap); plus group invite/consent handshake (#887) and player discovery board. (The
  formerly-listed instanced-room wiring #886, categorical room binding #888, and reward sinks #932
  have all closed.) `partial`.
- **Clue/investigation journal UI** — a web surface for held clues + research pursuit; still listed in
  [investigation-discovery.md](investigation-discovery.md). Passive trigger sources landed (#1160
  closed); past-life/scandal clue kinds remain. `partial`.
- **Collaborative research** (start/contribute project) and **codex teaching** (accept/cancel) — service
  layers exist, no player surface. `partial`.
- ✅ **Returning-player wrap-up of FORECLOSED threads** — DONE (#1188, ADR-0039).
- **Achievement content + notification delivery** — the engine is built and stat hooks are wired, but
  definitions are thin and **delivery is silent** (no personal/room/gamewide announcement on earn).
  Ongoing content tracking: #2377, #2831. `partial`.
- **GM trap placement/arming** — only disarm exists; `Trap.is_armed` is set only programmatically.
  `intent` — **#3002**.

## World texture (registered 2026-08-05)

The "world feels inhabited" cluster — promised by design-tenets/ADRs or left as the unbuilt half of a
shipped system, now each filed:

- ✅ **Body markings** — DONE (#2985): `FormMarking` on `CharacterForm` (tattoo/scar/brand/
  birthmark/rune), coverage-concealed via the shared `covered_regions` predicate, Reveal + new
  Cover verb, look "Markings:" section, `GET /api/items/visible-markings/`, CG `DraftMarking`
  editor, `grant_marking` write seam (combat/soulfray scar *sourcing* remains TehomCD's consumer).
- **Gossip & rumor authoring** — tidings is read-only and derived (no models); missions' RUMOR reward
  sink is a stub; relationship gossip unbuilt. `intent` — **#2986**.
- **Bystander reaction menus** — ADR-0032's witness pop-up choice trees. **Built (#2987):**
  the WITNESS reaction-window kind (report / intervene / say nothing; anonymous), opened
  from the deed-creation seam when a public, crime-tagged, interaction-anchored deed is
  minted (combat aftermath threads the interaction; `ConsequenceEffect.crime_kinds` is the
  authored tag), `GET /api/reaction-windows/pending/`, and the scene page's witness pop-up
  (`WitnessReactionOfferGate`, alongside the flourish gate). "Report" resolves at once:
  heat against the deed-time persona plus the enforcing society's regard, through the same
  `report_witnessed_crime` core the mission CRIME_WATCH line uses. Deferred: "intervene"
  has no mechanical payoff (justice stays NPC-driven), and the generic scene-action
  pipeline still cannot fire a `LEGEND_AWARD` (it builds its context before its
  interaction exists and never populates participants; `docs/systems/justice.md`).
- **Ambient room texture** — roaming flavor emits + room-state risk telegraphing ("a seedy district
  can spawn pickpockets"); feeder stats exist, no consumer. `intent` — **#2988**.
- **Mood/stance system** — declared expressive state instead of pose-parsing (design-tenets). `intent`
  — **#2994**.
- **Block/mute system** — the OOC safety primitive staff-inbox/journals/ooc-social all depend on.
  `intent` — **#2996**.
- **IC calendar lore + festivals** — month names **built (#4185, closed #2762)**; the feast-day
  cycle over the shipped clock/`FeastDay` hook remains. `intent` — **#3638**.
- **Web surfaces for dreams & kinship** — both backends fully built, telnet/CG-only. `partial` —
  **#3003**.
- **Dead wires sweep** — scene-dp award (broken + uncalled), level-change hook (uncalled), goals XP
  (recorded, never granted), boundaries seed cluster (unwired), FACET_ATTACH production seed path
  (missing). **#3004**.

## Doors, traps & misc

- ✅ **Door lock/unlock** — DONE (#1866; `LockAction`/`UnlockAction` + `CmdLock`/`CmdUnlock`).
- **Persona minting** (create/edit/delete an identity) — reserved for future IC flows. `intent`.
- **Tidings posting/reacting/commenting** — feed is read-only; no authoring model. `intent` — **#2986**
  (folded into gossip & rumor authoring; supersedes #1450's reader-side epic).
- **Scandal reach & containment — BUILT (#1464, ADR-0082)** with civic-hub reader (#1450) and witness
  handling (#1824). Still open: an async prompted-choice containment UX at fork time; venue vitality
  (PC-owned RP hubs) is its own future umbrella.
- **Roster release / end-tenure**; **events RSVP-accept** (invitee response); **projects activation
  service** — small but real gaps where one half of a loop is unbuilt. `intent`.
