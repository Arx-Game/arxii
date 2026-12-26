# Rooms, Buildings & Estates

**Status:** Room Builder shipped (#670 — PR1 backend + PR2 web builder)
**Depends on:** Areas (data layer), Items (containers, ownership), Roster (character ownership)

## Built (2026-07-01, #670 PR1 — Room Builder backend)

- **Space-budget model (ADR-0075):** `BuildingSizeTier` (Hut 50 → Citadel 5000,
  PLACEHOLDER) → `Building.space_budget`; rooms carry `RoomSizeTier` units
  (Micro 2 → Expanse 2500 — the shared ladder the future creature-size stat
  reads) and spend from the pool. Replaced `max_rooms`.
- **The builder:** owner-gated dig (stub: direction + name, `like=` exemplar
  copy), resize, remove (evicts to `Building.entry_room`, connectivity-guarded),
  exit link/unlink/rename; cosmetic grid coords + telnet ASCII `room/map`.
- **Project kinds:** `BUILDING_EXTENSION` (grow the budget through the funded
  contribution pipe) and `INTERIOR_DESIGN` (commission an admin-authored polish
  `ProjectTemplate` against building or room — finally wires the #676 polish
  machinery to a player verb).
- **Tenancy + primary home:** owner assigns/ends room tenancies
  (`LocationTenancy` is the one tenancy model now); tenants designate a
  primary home (Arx-1 `addhome`) that anchors `prestige_from_dwellings`
  (home room polish + building polish iff you own the home's building —
  replaced the portfolio-sum/double-count) and syncs the #1514 residence.
- **Telnet:** the `room` family (`room/dig`, `/desc`, `/name`, `/size`,
  `/public`, `/addexit`, `/removeexit`, `/renameexit`, `/drop confirm`,
  `/map`, `/home`, `/tenant`, `/evict`, `/extend`, `/decorate`), aliases
  `build` + legacy `manageroom`.
## Built (2026-07-02, #670 PR2 — building-manager API + web builder)

- **Web-addressable actions:** structural builder actions take an explicit
  `room_id` anchor (`to_room_id`/`exit_id` for links), prerequisite-gated on
  the resolved room, so the canvas operates building-wide; new `place_room`
  action for cosmetic map re-placement (drag).
- **Read API** (`/api/buildings/`): owner-gated manager payload (rooms +
  sizes + grid + tenancies, exits, budget, floors), the for-room resolver
  RoomPanel uses (permission booleans only), room-size-tier + decoration-
  template catalogs. Writes stay on action dispatch.
- **Web builder** (`frontend/src/buildings/`): "Manage Building" on RoomPanel
  opens a full-screen React Flow canvas — rooms on the grid, click a ghost
  cell to dig (direction prefilled), drag to re-place, exit-pair edges,
  floor switcher, budget meter — with a room detail panel (identity, size,
  exits, tenants, duplicate-via-`like=`, remove w/ stranded-room guard
  surfaced) and dialogs for decoration commissions + budget extensions.
  Tenants get "Set as Home" on RoomPanel.

## Built (2026-07-02, #1469 — discoverable throwback styles)

- Style tiers: default (living-realm) vs discoverable throwback
  (`is_default=False`, higher `prestige_bonus`, `cost_multiplier` knob —
  PLACEHOLDER magnitudes; charging deferred to the economy pass).
- Discovery composes the existing clue→codex→RESEARCH pipeline (ADR-0079):
  research the style's clue → contributors learn its codex entry →
  `can_build_style` opens → `room/style <name>` / `set_building_style` action
  dresses the building (climate affinities re-sync via `set_building_style`).
- Owned home building's style now feeds dwelling prestige. Ratified out of
  scope (Apostate, 2026-07-02): ship styles, caste vernaculars, out-of-place
  social reads.

## Built (2026-07-06, #1930 — condition tiers replace polish decay; ADR-0093)

- `Building.condition_tier` ladder (Decayed…**Excellent**…Immaculate;
  Immaculate name ratified by Apostate) with per-tier prestige multiplier
  (5%–200% PLACEHOLDER, tuning ledger §6) — missed upkeep now accrues
  **capped arrears first**, then slides tiers after a grace window; it never
  mutates polish/feature rows. The #676 decay curve + never-wired
  restoration half are deleted.
- Above-normal shine is a temporary spend, and the Grand Preparation is a
  **funded cleanup project** (`BUILDING_PREPARATION`): its cost is a
  proportion of the house's prestige (25%/50% PLACEHOLDER, floored),
  bankrolled via `project/donate` and sped along with AP Household Command
  checks ("Direct the Household" ContributionMethod). Completion climbs
  Excellent → Extravagantly Polished → Immaculate; dwell-decays back in ~a
  week unless the ultra-upkeep premium holds Immaculate; an underfunded
  lapse fizzles. Recovery: `settle_upkeep_arrears` + `refurbish_building`
  (priced restore to Excellent). Owner action family (telnet + web):
  `settle_building_arrears` / `refurbish_building` / `prepare_building` /
  `toggle_ultra_upkeep`.
- Mothballing: 90d-inactive owners' buildings hide from the grid
  (`is_public` snapshot/restore) and freeze accrual — ghost towns are
  authored; returning players face a bounded bill and a dulled-but-intact
  home. "Dormant" retired from buildings vocabulary.
- Renown payload shows only the qualitative `condition_label` (public
  fiction); financial state is owner-only.

## Built (2026-07-02, #1514 close-out — owner build-HUD + fixture verbs)

- `room_exposure_breakdown(room)` — per-axis pressure/mitigation/net (the
  build-to-win readout: "COLD +6, −4 hearth = +2 residual").
- Fixture verbs `place_room_fixture`/`remove_room_fixture` (+ telnet
  `room/fixture`/`room/removefixture`) — comfort decorations finally have a
  player caller; 3 PLACEHOLDER kinds seeded.
- Owner build-HUD in the web builder (ComfortSection on the room panel,
  backed by `manager/room/<id>/comfort/`).
- Deliberately not built: websocket room-state comfort duplication (the
  inhabitant surfacing shipped as #1522's REST widgets + weather echo);
  Chilled/Soaked threshold conditions (Tehom's integration, per the spec).

## Built (2026-07-12, #2276 — servant fetch)

- **Servant fetch service** (`world.npc_services.servant_fetch`): when a
  player with owner/tenant standing attempts to retrieve an item or outfit
  in another room within their estate, and an active SERVANT `NPCAssignment`
  exists, the `NotReachable` failure is intercepted at the action layer
  (`GetAction`, `TakeOutAction`, `ApplyOutfitAction`). A servant NPC
  "fetches" the item with a delayed completion (`server.reactor_timers.delay`, #3771) and
  room echoes (departure + arrival).
- **Estate-scoped:** servant lookup walks the `AreaClosure` chain (same as
  `is_owner`/`is_tenant`).
- **Cancellation:** `.ndb.active_fetch_token` (mirrors `TravelAction`); if
  the actor moves before the fetch completes, the stale callback no-ops.
  `cancel_servant_fetch` is called from `Character.at_post_move`.
- **Outfit retrieval:** servant brings individual pieces to the actor and
  equips them via the existing `equip()` service. Wardrobe stays in place.
- **Only different-room `NotReachable` qualifies** — closed-container-in-
  same-room does not trigger servant fetch.
- **Servant assignment actions** — `assign_servant` / `unassign_servant` /
  `list_servant_assignments` (mirroring the #2178 guard pattern) shipped in
  #2989; see the entry below.

## Built (2026-07-12, #2178 — guard assignment + detection)

- **`NPCAssignment` model** (`world.npc_services`): a join model with
  `DiscriminatorMixin` (Functionary XOR NPCAsset) that records which NPC is
  posted to a room, in what role (GUARD/DOORMAN/SERVANT), by which owner
  persona. One active guard per room (partial unique constraint). Retired
  assignments stay as audit history (`is_active=False`, `ended_at`).
- **Guard detection service** (`world.npc_services.guard_services`):
  `check_guard_detection(character, room)` fires from
  `Character.at_post_move` as a `run_safely` block. If the destination room
  has an active GUARD and the arriving character lacks owner/tenant standing,
  the intruder rolls their existing `Stealth` CheckType against
  Normal for the scene's level (#5405). On failure: room echo +
  owner alert (if online and co-located). On success: intruder passes
  unnoticed.
- **Assignment actions**: `assign_guard` / `unassign_guard` /
  `list_guard_assignments` (REGISTRY actions, `IsRoomOwnerPrerequisite`-gated).
- **Telnet**: `guard` command (`guard assign <npc>` / `guard unassign` /
  `guard`).
- **Servant fetch deferred** to a follow-up issue — it hooks into the
  inventory `NotReachable` path, a different subsystem.

## Built (2026-07-10, #2036 — residence declaration + room aura tagging)

- **Residence declaration widened:** `set_primary_home` now also writes
  `CharacterSheet.current_residence` (the daily resonance-trickle gate, `world/magic`'s
  Spec C) alongside the #1514 Evennia `home`, and accepts org-derived owner/tenant
  standing — not only a direct `LocationTenancy` row — by minting a personal tenancy
  first (`grant_tenancy`) when the persona's only standing comes from a shared
  family/org/Academy grant. `end_tenancy` clears `current_residence` when none of the
  character's personas may live in that room any more (#5677). `CmdHome`'s `home/set` switch was consolidated
  onto the same `SetPrimaryHomeAction` seam `room/home` and the web "Set as Home" button
  use (previously a duplicated, drifted hand-rolled check).
- **Room aura tagging (a room's declared magical character):** `room/aura <resonance>` /
  `room/aura clear <resonance>` (`TagRoomResonanceAction`/`UntagRoomResonanceAction`,
  web `RoomAuraPicker`) write/remove a `LocationValueModifier(key_type=RESONANCE)` row —
  the same aura a resident's residence trickle reads. Gated by `IsRoomTenantPrerequisite`,
  widened to owner-OR-tenant standing (previously a direct tenancy row only); tagging
  additionally requires the caller has claimed that resonance.
- **Apartment rooms (#5819):** every approved character gets a bedroom of their own in
  their Beginning's apartment building, which becomes their home; nobody is a tenant of the
  starting room. Built: the grant, mission grants, door rules and absent residents' doors.
  Knocking, the Visitor's Entry, the Homes list on the sheet, a mission step that leads
  home, and leaving apartment halls and bedrooms out of room searches and pickers are
  built.
- See `world/magic/CLAUDE.md` "Residence declaration + room aura tagging" for the full
  declare→tag→tick mechanism, including the intentional emergent synergy where a
  Sanctum's Ritual of Homecoming writes the same `LocationValueModifier` row shape onto
  its own room.

## Built (2026-07-12, #2177 — installable exit/room defenses: bars/ward/alarm)

Builds the "guards/defenses" half of the security/access slice **#1515** split off #1514
(see "Climate → comfort" below) — installable, upgradeable, non-`RoomFeatureKind`
defenses:

- **`ExitBarsDetails`** (OneToOne to `ExitProfile`) — a per-exit durability tier gating
  `ExitState.can_traverse` **alongside** the pre-existing lock check (both must pass, not
  a replacement). `BreakExitAction` (#2176) is the bypass: always succeeds, drops
  `level` by 1 per hit, dissolves (soft-delete) at 0 — the same intruder path that
  already bypasses a locked exit.
- **`RoomWardDetails`** (OneToOne to `RoomProfile`) — a magical ward funded by a
  `resonance` + `resonance_reserve`, drained by a daily `room_ward_upkeep_tick` cron;
  depletion lapses the ward (`lapsed_at`) rather than dissolving it. Reaction to an
  unauthorized entrant is **deterministic** (no check roll, Decision 5): applies a
  `reaction_condition` and/or `reaction_damage_amount`.
- **`RoomAlarmDetails`** (OneToOne to `RoomProfile`, independent of the ward — a room
  may hold both) — no resonance upkeep; echoes an unauthorized entry to the room
  (identity-transparent, ADR-0083) and notifies the owner persona offline-safe.
- Ward/alarm both react from one shared entry point, `react_to_unauthorized_entry`
  (`world/room_features/services.py`), called by
  `flows.service_functions.movement.traverse_exit` right after a successful
  unauthorized move — no new trigger/polling wiring needed.
- Install/upgrade rides the existing Project + progression-details pattern
  (`DefenseProgressionDetails`) via `StartDefenseInstallationAction` /
  `FundRoomWardAction`; surfaced on both the web (`DefenseInstallViewSet`) and telnet
  (`CmdDefense`, `defense install/upgrade/fund`).
- See "Room Features" → "Installable exit/room defenses" in `docs/systems/INDEX.md`
  for the full model/dispatch writeup.
- **Not built here (remaining #1515 scope):** windows-as-egress, and any
  ownership-role-gated *installation rights* beyond the existing owner/tenant Project
  gate (see "Ownership design notes" below).

## Built (2026-12-25, #5866, a whole grid from one table)

- The Import Data page takes a city's areas, rooms and exits as one pasted table, previews every
  row and makes them all or none (`web/admin/import_hub/grid.py`). It adds only. The rooms are
  drafts unless staff tick the box that opens them. The Atlas stays the place to edit them.

## Built (2026-07-17, epic #2436 slice 1 / #2448 — grid identity + export/import)

- **Authored-vs-runtime grid identity (ADR-0140):** `Area` gained a permanent unique
  `slug` (+ `NaturalKeyMixin`) and `RoomProfile` gained a permanent unique
  `fixture_key`; both gained a `GridOrigin` (`world.areas.constants`:
  AUTHORED/STORY/PLAYER, default PLAYER) marking who authored the row. Only
  `origin=AUTHORED` rows with their identity key set are ever exported — GM `STORY`
  areas and `PLAYER`-built rooms never leave the running game.
- **Graph-aware export:** `core_management.grid_export.export_grid_bundles()` writes
  one JSON bundle per authored area to `fixtures/grid/<area-slug>.json` in the lore
  repo — the area row, its fixture-keyed rooms, exits (skipped-and-reported when the
  destination isn't itself authored/keyed), and only the `authored:`-sourced
  `LocationValueOverride`/`LocationValueModifier` sidecar rows (weather/sanctum/
  building-style writers are excluded by construction).
- **Graph-aware import:** `core_management.grid_import.load_grid_bundles()` is the
  inverse — four ordered passes (areas by parent slug, rooms by `fixture_key`, exits
  by source/destination key, sidecars) that upsert in place and never delete an
  authored row absent from the bundles (surfaced as a report line instead).
- **StartingArea now points at real authored rooms:**
  `StartingArea.default_starting_room` retargeted from `ObjectDB` to `RoomProfile`,
  joining `CONTENT_MODELS` alongside the newly natural-keyed `weather.Climate` and
  `evennia_extensions.RoomSizeTier` — closing the #2435 crash-prone room-picker
  admin-widget gap along the way.
- **Sequencing driver:** `core_management.content_fixtures.load_world_content()`
  loads content fixtures (deferring any natural-key FK a not-yet-imported room would
  break), then the grid bundles, then retries the deferred entries — both
  `tools/build_content_fixtures.py --load` and the admin Load button call it now.
- **Admin fold-in:** the Export/Push buttons (PR #2425) got their missing view-level
  tests, and Export now reports grid area/room/file counts alongside the flat-model
  counts. See `src/web/admin/CLAUDE.md`'s "Content-Repo Export & Push" section.
- **Remaining slices (epic #2436, not built here — separate sub-issues):**
  #2449 (staff world-builder canvas, since built — see `docs/roadmap/tooling.md`),
  #2450 (GM story areas, since built — see `docs/roadmap/tooling.md` and
  `docs/roadmap/gm-system.md`), #2451 (discovery/portal authoring, since built —
  see `docs/roadmap/tooling.md`), #2452 (player room-building constraints,
  resolved — see docs/roadmap/tooling.md).
- **Details:** see `docs/systems/INDEX.md`'s "Areas" + "Grid content export/import"
  entries, `docs/adr/0140-grid-content-exports-as-graph-aware-area-bundles.md`.

## Built (2026-08-15, #2989 — servant daily-life behaviors)

- **SERVANT/DOORMAN assignment**: `assign_servant`/`unassign_servant`/
  `list_servant_assignments` and `assign_doorman`/`unassign_doorman`/
  `list_doorman_assignments` — line-for-line mirrors of the #2178 guard
  action triplet (`IsRoomOwnerPrerequisite`-gated). Telnet: `servant`,
  `doorman`.
- **Doorman announcement**: deterministic room echo naming every arrival
  when a DOORMAN is posted (`world.npc_services.doorman_services
  .announce_arrival`, wired at `Character.at_post_move`). No check, no
  gate — announces everyone. "Turning away the unwanted" (access
  challenge) stays deferred — no invitation/guest-list primitive exists.
- **Servant pampering ambience**: `servant_prepare_meal`/`servant_prepare_bath`
  reuse the #2276 servant-fetch delay+echo idiom
  (`world.npc_services.servant_ambience`). Meal is pure ambience (no
  ordinary-meal/food-vitals system exists to hook a mechanical payoff
  into — verified against code, not assumed). Bath additionally recovers a
  small flat amount of PHYSICAL fatigue through the existing #2852
  `recover_fatigue` partial-recovery seam (the same one food/drink use) —
  wired because it was a genuine one-line hook.
- **Expulsion (unresistable OOC soft gate)**: a room owner shows a
  disruptive character out — `expel_character` moves the target through an
  exit and writes an `ExpulsionBar` (new model). Owner-only authorization
  (`IsRoomOwnerPrerequisite`); a posted SERVANT/DOORMAN is narration only
  (names the escort in the room echo when one is on duty), not a separate
  trigger. No check, no roll, no prerequisite bypass on the target, ever —
  a consent/disruption valve, not a combat surface.
  `lift_expulsion_bar` clears it. Entry enforcement is pre-traversal at
  every commit-a-move seam, so the bar is checked before the barred
  character ever lands in the room:
  `flows.service_functions.movement.check_exit_traversal` (ordinary exits +
  `TravelAction`'s walking hop pacing), `world.magic.services.portal_travel
  .perform_portal_travel` (`TravelAction`'s portal fast-path — the DEFAULT
  route when a portal exists, so this closes the same bypass class the
  pre-#2177 ward/alarm bug hit in this same function), and
  `actions.definitions.movement.HomeAction` (the `home` command). Telnet:
  `expel <character>` / `expel/lift <character>`.
- **Descoped**: player-to-player message-carrying between characters —
  the issue's original ask — is folded into the Arx-1-style messenger
  system instead (ratified amendment; built as IC missives, #3289, see
  `docs/systems/missives.md`); household servants carry no
  messages. Household-scoped word-spread (notify all household members) was
  evaluated against `world.tidings.services.house_feed_for` and found to be
  a read-only aggregator with no generic push-a-message write path, not a
  one-line hook — deferred rather than force-fit.
- **Source:** `src/world/npc_services/doorman_services.py`,
  `src/world/npc_services/servant_ambience.py`,
  `src/world/npc_services/expulsion_services.py`,
  `src/actions/definitions/npc_ambience.py`.

## Built (2026-08-22, #3291 - seasonal and time-of-day room description variants)

- **`RoomDescVariant`** (`evennia_extensions.models`, next to `RoomProfile`):
  `room_profile` FK, nullable `season`/`phase` TextChoices (reusing
  `world.game_clock.constants.Season`/`TimePhase`), `description` text,
  unique on `(room_profile, season, phase)`. A row needs at least a season
  or a phase (`clean()` rejects an all-blank row, which would just
  duplicate the base description).
- **Resolution:** `resolve_room_description(profile, ic_now)`
  (`evennia_extensions.services.room_desc_variants`) picks the most
  specific match, most-specific-wins: `(season, phase)` > `(season, -)` >
  `(-, phase)`, returning `None` (keep the base desc) when nothing matches
  or the game clock has never been set.
- **Wired into `RoomState.get_display_desc`** (`flows/object_states/room_state.py`):
  the variant replaces the base desc before the area-quality suffix is
  appended; an active event `temporary_description` overlay
  (`world.events.services._apply_room_overlay`) always wins over a
  variant, unchanged from before this issue.
  `GLANCE_MODE` is unaffected.
  No mechanical enclosure gate - a fully interior room can still carry
  night/day variants, an authoring choice, not a mechanical one.
- **Authoring:** a `RoomDescVariantInline` on `RoomProfileAdmin`
  (Django admin), plus the staff world-builder canvas
  (`staff_set_room_desc_variant`/`staff_remove_room_desc_variant` REGISTRY
  actions in `actions/definitions/world_builder.py`, and the variant list
  in the room-detail read payload). The React canvas surface to author
  variants inline (parallel to the existing ambient-line/emit sections) is
  not yet wired in this PR - the backend authoring seam (actions +
  payload) is complete and tested; the frontend panel is a follow-up slice.
- **No live re-push:** a viewer sees the new desc on next look/room fetch,
  same as the existing event-overlay behavior. A phase-transition push
  would hook off `weather/tasks.py`'s existing phase-transition firing
  point, deferred until a consumer justifies it.
- **Content:** no seeded variants in this PR - content authoring is a
  separate pass.

## Overview

Rooms are the spatial substrate of the world. Buildings and estates are
collections of rooms that a character (or organization) owns and can develop.
This domain is about **what owning a room/building/estate gets you** —
the IC affordances that wealth and territory unlock — not the meta-task of
building rooms (that lives in [Tooling](tooling.md)).

## Key Design Points

- **Ownership has consequences.** Owning a room is not just a tag; it should
  unlock things. Decoration, furnishing, NPCs, security, special-purpose rooms
  (lab, vault, ballroom, smithy), location for housing valuables, place to
  hold events with reduced cost, etc. **Lab is now a real, implemented
  crafting-station kind** — a second Room Feature (`RoomFeatureServiceStrategy.LAB`)
  with a durability gate/wear/repair economy over `run_crafting_recipe` (#1234; see
  [crafting-economy.md](crafting-economy.md) and `docs/systems/items.md`). Vault,
  ballroom, smithy, and the other special-purpose kinds remain still-future.
- **Estates aggregate rooms.** A noble's manor isn't a single room — it's a
  collection of connected rooms that share an ownership boundary. Estate-level
  features (servants, security, prestige) operate at this scope.
- **Servants & retrievers** — owned NPCs that perform errands within the
  spaces their owner controls. Examples:
  - **Outfit retrieval:** "wear my Court Attire" from a parlor while the
    wardrobe is in the dressing room → servant fetches it. Room echo:
    *"A maid bows and departs to fetch your evening gown."* Delay before
    the equip lands. **Built** (#2276).
  - **Item fetch:** "bring me my sword" — servant retrieves any owned item
    from any room in the same estate. **Built** (#2276).
  - **Bath / meal / refreshment preparation** — servants set up scenes,
    delivering pose-relevant ambience; bath additionally recovers a small
    amount of fatigue. **Built** (#2989) as pure ambience — no
    household-provisioning/food-vitals system exists to hook a mechanical
    meal payoff into.
  - ~~Carrying messages~~ between rooms in the estate — **descoped** (#2989
    ratified amendment): player-to-player IC messaging is its own Arx-1-style
    messenger system (built, #3289); household servants carry no messages.
  - **Guard / announce** behaviors when visitors enter. **Built** (#2989) as
    deterministic DOORMAN arrival announcement (no check, no access
    challenge — "turning away the unwanted" needs a real invitation/
    guest-list primitive that doesn't exist yet). A disruptive character is
    instead shown out via the separate, unresistable expulsion valve.
  Servants are an alternative path that widens reach checks beyond
  same-room. The default path stays "you must be in reach" — servants
  layer on top, intercept the `NotReachable` failure case, queue the
  delayed action with appropriate echoes, and complete the original
  intent.
- **Building decoration** — interior design contributes to room "stats"
  (resonance, fashion, prestige, comfort) that affect events held there.
  See [Tooling](tooling.md) for the building/decorating mechanics.
- **Vaults & valuables storage** — secured rooms that protect items from
  theft. Owner-only access with exception lists.
- **Special-purpose rooms** — lab, smithy, library, gallery — give bonuses
  to relevant activities performed inside them.

## What Exists

- **Areas system** (`src/world/areas/`) — `Area`, hierarchical containment,
  `AreaClosure` materialized view for fast ancestor queries
- **Room creation tooling** in `src/commands/` and via Evennia builder
  commands

## Stats substrate (designed 2026-05-09 — `world.locations`)

Foundational data layer for ambient room state — crime, order, cleanliness,
lighting, noise, traffic, with cascade through the area hierarchy and
per-row decay/growth on modifiers. See
`docs/plans/2026-05-09-location-stats-design.md` for the full design.

**Key ideas:**
- Two models — `LocationValueOverride` (rare absolute claims that cut the
  cascade) and `LocationValueModifier` (common additive contributions that
  stack and decay). Each row carries either a stat (`stat_key`, StatKey
  TextChoices) or a resonance (FK to `magic.Resonance`), gated by `key_type`.
- Most-specific Override wins; absent any Override, all Modifiers in the
  chain sum + per-stat default, clamped to bounds (resonance reads start
  from 0 and are not clamped)
- `RoomProfile.is_outdoor` controls whether weather-system writes apply
- One polymorphic read service: `effective_value(room, *, stat_key=..., resonance=...) -> int`
- Many other consumer systems (encounter generator, DC modifier, weather,
  magic, events bonuses) plug in over time

## Climate → comfort (#1514, in progress)

Mechanical climate + a build-to-win comfort loop (motivated by the Arx-1 "Great Mango
Incident": flavour-only weather let a Caribbean open-air manor be built in four-season Arx).
Make climate *mechanical* so the world enforces theme through play, and let players win
against it by building — never a GM veto, just more work. Full design + anti-reinvention
ledger in issue **#1514**; security/access half (windows-as-egress, guards/defenses) split to
**#1515**.

- **Model:** typed **exposure axes** (`StatKey.COLD`/`HEAT`/`WET`/`WIND` in
  `EXPOSURE_STAT_KEYS`), each floored at 0 on the existing location-stats cascade — the floor
  *is* the "counters never harm" guarantee. Climate/weather/style push axes up; counter-fixtures
  push them down; `comfort_score(room)` reads the inverse of the summed *felt* residuals.
- **Slice 1 (done):** the COLD/HEAT axes + `room_discomfort` / `comfort_score` reads.
- **Slice 2 (done):** WET/WIND axes + **enclosure** (`RoomProfile.enclosure`,
  `RoomEnclosure` OPEN_AIR/ROOFED/WALLED/SEALED) gating the weather axes via `felt_exposure`
  (a roof stops rain, walls stop wind; temperature always seeps). Since #5018 the gate keeps out
  only the weather's rows (and the climate base): a builder's flooded cellar or a style's dark
  crypt counts indoors, and walls also keep weather's darkness (LIGHTING) out.
- **`ArchitecturalStyle` (done):** `ArchitecturalStyle` + `StyleAffinity` rows on `world.buildings`,
  with a `Building.architectural_style` FK and `set_building_style` materializing the affinities as
  cascade modifiers on the building's Area. Lore lives in a linked `CodexSubject`.
- **Decorations + comfort-level engine + in-room readout (done):** stackable `DecorationKind`/
  `RoomDecoration` (mitigation + amenity), `comfort_level` (1–10 from a wide points pool), the
  `comfort` command.
- **Residence + comfort→AP-regen (done):** primary residence reuses Evennia `home` (`home/set`,
  auto-default on first rent/acquire); `world.locations.comfort_effect` materializes
  `comfort_level − 5` as a flat `CharacterModifier` on the ap-regen targets, recomputed only on
  comfort-change events (home / style / decoration) and read for free by the regen cron.
  Widened #2036 to also declare `CharacterSheet.current_residence` (the resonance-trickle
  gate) and accept org-derived standing — see "Built (2026-07-10, #2036 — residence
  declaration + room aura tagging)" above.
- **Climate baseline (#1522, done):** `world.weather.Climate` — a per-region signed
  `temperature`/`moisture` baseline, designated via `Area.climate` and resolved
  most-specific-wins (`get_effective_climate`, mirrors realm). It decomposes onto the
  COLD/HEAT/WET/DRY exposure axes and folds into `felt_exposure` *before* the 0-floor (so a
  cooling fixture fights a desert's heat). A global per-month temperature curve
  (`MONTH_TEMPERATURE_SHIFT`, read off the IC `game_clock`) rides on top — a temperate region
  crosses into real winter cold while a tropical region's high baseline keeps "no real winter."
  Added the `DRY` exposure axis. `WIND` is deliberately *not* climate-driven (transient
  weather/magic only).
- **Transient weather (#1522, done — the dynamic driver):** `WeatherType` (climate-temp-band
  gated, `is_automated`, weighted) + `WeatherTypeExposure` + `WeatherEmit` (season/phase-gated) +
  `RegionWeatherState` (resolved most-specific-wins). `roll_region_weather` writes decaying
  source-tagged WET/WIND modifiers over the climate baseline; a `game_clock` cron rolls each
  climate region every 2 real hours (≈6 IC) and echoes one emit to online occupants as a
  `NarrativeCategory.WEATHER` message. A `time`/`weather` telnet command, a
  `GET /api/weather/conditions/` endpoint, and a React `WeatherWidget` in the top bar surface it;
  echoes are squelchable per-player (`narrative.UserCategoryMute`). The 7 types + 263 emits are
  seeded from the Arx-1 corpus. `FeastDay` forces special weather (Eclipse / Moon Madness)
  world-wide on recurring IC dates — the GM-lever automation.
- **Wind-as-mechanic combat consumer (#1555, ADR-0129, done):** `wind_penalty(felt)` banded
  SCENE check modifier (CALM/BREEZY/WINDY/GALE) on missile offense checks and the symmetric
  PC defense bonus vs. a MISSILE NPC attack — see `docs/systems/INDEX.md`'s "Combat" section.
- **Later slices:** comfort→**Conditions** ("Chilled/Soaked", Tehom-coordinated `comfort_penalty`),
  re-seed-as-upsert for edited emits, the web owner **build-HUD**, and inhabitant/owner surfacing.

## What's Needed for MVP

- **Stats substrate** — designed (see above); ready to implement
- **Ownership + tenancy model** — see "Ownership design notes" below; deferred
  to its own brainstorm
- **Room installations as system markers** — see below; each installation
  unlocks its own gameplay system and warrants its own design
- **Decoration/furnishing system — items placed in rooms confer stats: BUILT-MVP (#2991).**
  `DecorationKind.cost_coppers` prices placement (charged via `transfer()` inside
  `place_decoration`); a crafted-furniture seam (`DecorationKind.crafted_item_template`,
  `RoomDecoration.source_item_instance`, `crafted_decoration_amenity`) lets a crafted
  `ItemInstance`'s `quality_tier` scale the placed amenity per ADR-0192, riding the shipped
  crafting substrate rather than a parallel path — furniture recipe *content* stays lore-repo
  authored. See `docs/systems/INDEX.md`'s "Buildings" section.
- Estate-level aggregation — "ownership of all rooms in this area"
- ~~Servant entity~~ — **built** (#2276 fetch, #2989 assignment + pampering
  ambience). No distinct entity was needed: the existing SERVANT
  `NPCAssignment` (Functionary or NPCAsset) covers fetch/meal/bath —
  verified as a non-gap in the #2989 spec's anti-reinvention ledger.
  Servant-carried message-carrying stays out of scope: player-to-player messaging is
  the built IC missive system (#3289, #2989 ratified amendment).
- **Deed and way in for every new building — BUILT (#5766).** A house granted at creation,
  built on a permit or bought gives its owner the deed and an exit pair to a street of its
  ward (`handover_services.hand_over_building`); in a ward with no street it waits for staff
  to publish one. **Not built:** the exit goes to a street of the ward, not to the very site
  where the permit was used, because the construction project does not keep the site.
- **Property purchase / construction economy — BUILT-MVP (#2991).** `BuildingListing` +
  `purchase_building()` is the coin front door onto the existing `LocationOwnership`
  cascade: staff/content-curated sale inventory only (mirrors `PropertyGrantProfile`'s
  shape), sink coin into a ward/crown `OrganizationTreasury`. **Deferred:** player-to-player
  resale (an owner listing their own building, `WareListing`-style) — a real follow-up once
  the from-inventory loop is proven. See `docs/systems/INDEX.md`'s "Buildings" section.
- Per-room stat application during scenes (events use room stats for
  bonuses) — partially covered: room-state now surfaces `decorations`/`comfort_level`
  (#2991) so decor is legible in scenes; the RP/prestige *consequence* of high comfort
  (comfort-flex, #1522) is still unbuilt.
- Vault security rules — access lists, theft mechanics

## Ownership design notes (deferred — see 2026-05-09 brainstorm)

Captured during the location-stats design brainstorm; needs its own design pass.

- **Polymorphic owner-of-record:** rooms / buildings / higher-tier areas can
  be owned by either a **character** (Persona / RosterEntry) or an
  **organization** (noble house, adventuring party / covenant, crime family,
  guild). Likely uses `DiscriminatorMixin` on the ownership row.
- **Assigned-occupant separate from owner:** a noble house owns the manor
  (building); the head of house assigns a bedroom (room) to a noble. The
  noble has IC affordances over the bedroom but the building owner retains
  override authority and can revoke / reassign. Same model covers
  apartment rentals (landlord ↔ tenant) and inn rooms (innkeeper ↔ traveler).
  Tenancy is time-bound (lease term, indefinite-with-revocation).
- **IC affordances unlocked by ownership/assignment:** decoration
  permissions, vault access, servant assignment, defense installation
  rights — downstream consumers that read ownership state when checking
  permissions.
- **Org-side spans apps that don't all exist yet:** covenants are partially
  shipped; noble-house and crime-family entities don't yet have models.
  The ownership model should accept any qualifying organization type via
  the discriminator pattern, even before all org systems land.

## Room installations — each is its own gameplay system

Captured during the location-stats design brainstorm. Originally listed as
"decorative / invested features" in a unified bucket, but each item below
unlocks a distinct gameplay loop and warrants its own design pass:

- **Defenses** → invasion / break-and-enter / home defense gameplay
- **Anti-spy installations** → espionage gameplay loop
- **Research stations** → codex entry research & lore discovery
- **Combat arenas** → sparring-tier combat
- **Forges / alchemy benches / libraries** → crafting bonuses
- **Lairs / hideouts** → criminal organization gameplay
- **Vaults** → secured-storage rules

The shared abstraction these need — beyond the ambient stats substrate —
is a way to mark a room as "system-bearing" (this room has installation X)
and expose that to the consuming system. The marker pattern should land
when the first installation system materializes; it shouldn't be designed
in advance of any concrete system.

## Notes

- The servant/retrieval pattern was scoped out of the Outfit Phase A PR and
  parked here. When this domain gets active, the outfit-retrieval case is
  the easiest wedge to demo the system, since the Outfit model + apply
  service already raise `NotReachable` cleanly when the wardrobe is in
  another room.
- The 2026-05-06 player-and-GM brainstorm called out the need for a new
  `docs/roadmap/rooms.md` to absorb the rooms-as-system layer (state +
  installations + ownership). Until that consolidation happens, this file
  hosts the rooms-related backlog.
