# Arx II Systems Index

[Challenge meters](challenge-meters.md) covers staff presets, live ownership and progress in scenes and combat.

> Quick reference for AI agents and developers. For each system: what it does,
> key models, key functions/methods, and what it connects to.
>
> **For detailed documentation**, follow the links to individual system docs.

---

## Game Systems

### Events

Scheduled gatherings: an event in a room, its hosts, its invitations and its lifecycle up to
the scene it opens. Code in `src/world/events/`.

- Main entry points: the actions in `actions/definitions/events.py`, `/api/events/` and the
  `event` command.
- See [scenes.md](scenes.md) ("Events obey the invariant") and the
  [events roadmap](../roadmap/events.md).

### Magic
Auras, resonances, gifts, techniques, threads and rituals: what a character can work, how a
cast resolves and what it costs. Code in `src/world/magic/`.

- Main entry points: `use_technique` (the cast), `AuthorTechniqueAction` (technique
  authoring) and `PerformRitualAction` (rituals).
- See [magic.md](magic.md), the cast lifecycle in
  [technique-use-pipeline.md](../architecture/technique-use-pipeline.md) and the power ledger
  in [power-derivation.md](../architecture/power-derivation.md).

### Scene Interaction Threads
Anchored, nestable reply threads for scene, place and fixed-party whisper interactions, and the
rule for who can receive what is addressed to them. Code in `src/world/scenes/`.

- Main entry points: `assign_interaction_thread` (a reply) and `persona_can_receive`
  (reachability, shared by replies and tagging).
- See [scene-interaction-threads.md](scene-interaction-threads.md) and
  [ADR-0293](../adr/0293-reachability-governs-addressing-not-audience-promotion.md).

### Traits
Character stats and other trait values, and the lookup tables a check resolves against (points,
ranks, result charts). Code in `src/world/traits/`.

- Main entry points: `TraitHandler` (`character.traits`), `StatHandler` (`character.stats`) and the
  `CharacterTraitChange` provenance ledger.
- See [traits.md](traits.md).

### Skills
Skills and specializations, how they develop and rust, and the weekly training that turns action
points into development. Code in `src/world/skills/`.

- Main entry points: `train_skill`, `ManageTrainingAction` and `skill_rating`.
- See [skills.md](skills.md) and, for Magic skills, [magic.md](magic.md).

### Distinctions
Character advantages and disadvantages that change stats, rolls and abilities, picked in creation
chapters and granted in play. Code in `src/world/distinctions/`.

- Main entry points: `grant_distinction` (the one in-play grant), `check_distinction_exclusions` and
  `GMAwardDistinctionAction`.
- See [distinctions.md](distinctions.md) and
  [AGENT_GLOSSARY.md](../../src/world/distinctions/AGENT_GLOSSARY.md).

### Checks
The check resolution engine: trait points, level and modifiers become ranks and a roll on a result
chart, shown to players as a check card and line. Code in `src/world/checks/`.

- Main entry points: `perform_check`, `describe_check`, `select_consequence_from_result` and the
  scene check actions (`SceneSelfCheckAction`, `CallForCheckAction`).
- See [checks.md](checks.md).

### Authored Movement Redirection (#3416, ADR-0242)
Labyrinths, one-way thresholds and other special movement are authored as flow, trigger and
condition rows, never modeled per space. The seam is in `src/typeclasses/characters.py`.

- Main entry points: `Character.move_to` (emits `MOVE_PRE_DEPART`),
  `redirect_move_to_bearer_at_stage`, `redirect_move`, `advance_condition_stage`.
- See [movement.md](movement.md).

### Conditions
Lasting states on a character or object, such as poison, charm, concealment or drunkenness, and
what they change. Main entry points: `apply_condition`, `remove_condition`, `end_conditions` in
`src/world/conditions/`. See [conditions.md](conditions.md).

### Species
Species and subspecies (layered ones included), their stat bonuses and gifts, languages and
comprehension, sun weakness, appetites and the moon. Code in `src/world/species/`.

- Main entry points: `provision_species_gifts`, `provision_starting_languages`, `species_layers`,
  `reconcile_sunlight_exposure` and `reconcile_moon_pull`.
- See [species.md](species.md); appetite economy in [magic.md](magic.md), losing control in
  [conditions.md](conditions.md).

### Forms
What a character's body looks like: traits, markings, alternate selves, disguises and what a
viewer can read. Code in `src/world/forms/`. See [forms.md](forms.md).

### Appearance & Identity (architecture)
How the face a character wears, the real body, disguise and the written description combine
into what a viewer sees. See [appearance_and_identity.md](appearance_and_identity.md).

### Classes (Paths)
Character Paths that evolve through stages of power, the per-stage health rates and the
primary-class level. Code in `src/world/classes/`.

- Main entry points: `set_primary_class_level` (never edit `CharacterClassLevel` directly),
  `stage_for_level` and `ensure_default_character_class`.
- See [classes.md](classes.md).

### Areas
The tree of areas that rooms sit in, from a building up to a plane, with the world map,
presence and travel, area quality, room descriptions and the staff world-builder. Code in
`src/world/areas/`.

- Main entry points: `containing_areas`, `get_rooms_in_area`, `where_listing`, `find_route`,
  `TravelAction`, `declare_elevation`, `set_footprint`, the `world_builder` actions.
- See [areas.md](areas.md).

### Locations (Ambient Value Cascade)
Room and area values that cascade through the `Area` hierarchy (ambient stats, resonance,
hazard shelter, comfort), plus deed ownership and tenancy. Code in `src/world/locations/`.

- Main entry points: `effective_value`, `hazard_is_covered`, `felt_exposure`,
  `effective_owner`, `has_standing`, `grant_tenancy`, `set_primary_home`.
- See [locations.md](locations.md).

### Positioning (#530 + #1017 + #1018 + #2006 + #2209)
Named places inside a room, the edges between them and who stands where: movement, flight,
falls, walls, Ramparts, features and the tactical map. Code in `src/world/areas/positioning/`.

- Main entry points: `move_to_position`, `force_move_to_position`, `find_path`,
  `instantiate_blueprint`, `position_graph`, `MoveToPositionAction`, `CmdPosition`.
- See [areas.md](areas.md), "Positioning Submodule".

### Apartments (#5819)
A bedroom for every new character, in buildings that grow by themselves off a staff-made
Circle. Code in `src/world/apartments/`.

- Main entry points: `grant_apartment`, `grant_for_beginnings`, `grant_for_mission`,
  `apply_template`, `KnockAction`, `VisitAction`.
- See [apartments.md](apartments.md).

### Instances
Temporary rooms spawned on demand for missions, GM scenes and the like, and torn down after.
Code in `src/world/instances/`.

- Main entry points: `spawn_instanced_room`, `complete_instanced_room`.
- See [instances.md](instances.md).

### Realms
The game world's realms (Arx, Luxen and others) and their public pages: testament, societies,
houses and organizations, boards and roster. Code in `src/world/realms/`.

- Main entry points: `RealmViewSet` (`/api/realms/`), `realm_by_slug`.
- See [realms.md](realms.md).

### Weather (Climate baseline + transient weather — #1522)
Regional climate and changing weather, which feed comfort and shelter and are readable from
telnet and the web. Code in `src/world/weather/`.

- Main entry points: `roll_and_echo_weather`, `roll_region_weather`, `current_conditions`,
  `get_effective_climate`, `get_effective_weather`.
- See [weather.md](weather.md).

### Societies
Societies, organizations, membership, reputation and Legend, all scoped to personas. Code in
`src/world/societies/`.

- Main entry points: `join_organization` (membership), `bump_organization_reputation`,
  `settle_legend_for` (the one Legend mint), `honor_deed` (the Rite of Honors), `route_deed_reach`
  (scandal reach), `declare_standing`, `lodge_appeal` and `OrganizationViewSet`.
- See [societies.md](societies.md). Vacancies and houses are in [houses.md](houses.md).

### Houses (#1884)
Noble and merchant houses: titles, domains, succession and house politics. Code in
`src/world/societies/houses/`.

- See [houses.md](houses.md). Organizations and societies are in [societies.md](societies.md).

### Goals
A character's numbered goals: goal points, written progress, a bonus on a check and a monthly
completion award. Code in `src/world/goals/`.

- Main entry points: `set_character_goals`, `log_goal_progress`, `complete_goal`,
  `get_goal_bonus` and `CmdGoal`.
- See [goals.md](goals.md).

### Quirks (#5381)
A character's likes and struggles, who may see a like, struggle or goal, reveries, tagged checks
and crashouts. Code in `src/world/quirks/` and `src/world/secrets/entry_visibility.py`.

- Main entry points: `open_check_context` and `settle_check_context` (around a roll),
  `set_entry_visibility` (the one visibility writer), `earn_reverie` and `create_quirk`.
- See [quirks.md](quirks.md).

### Journals
What a character writes, who may read it, and what happens to it after death. Code in
`src/world/journals/`. See [journals.md](journals.md).

### Fatigue
Physical, social and mental fatigue: what an action costs and how it comes back. Code in
`src/world/fatigue/`. See [fatigue.md](fatigue.md).

### Action Points
The pool of time and effort that actions spend, regained daily and weekly. Code in `src/world/action_points/`.
See [action_points.md](action_points.md).

### Codex
Lore entries and what each character knows of them. An entry is the only unit of secrecy. Code
in `src/world/codex/`.

- Main entry points: `grant_codex_entry`, `file_entry_under`, `grant_to_current_holders`,
  `register_companion` and `CodexEntryViewSet`.
- See [codex.md](codex.md).

### Help entries (#5346)
Out-of-character explanations a heading or field label links to. The codex is game lore and
never holds them (ADR-5346). Code in `src/world/help/` and `frontend/src/help/`.

- Main entry points: `save_help_entry`, `find_help_entry`, `save_cg_copy`, `HelpProvider` and
  `CardWordsEditor`.
- See [help.md](help.md).

### Investigation & Discovery
The mystery loop: a clue points at something worth finding, a character gets it by search,
trigger or an NPC, and it resolves at once or through a research project. Code in
`src/world/clues/`.

- Main entry points: `find_clue`, `search_room`, `grant_clue_target`, `start_research_project`,
  `SearchAction` and `author_clue`.
- See [investigation_and_discovery.md](investigation_and_discovery.md).

### Secrets (#1334)
Hidden facts about a character, earned and shared, while bio and story stay public. Code in
`src/world/secrets/`.

- Main entry points: `author_secret`, `grant_secret_knowledge`, `mint_accusation`,
  `mint_leverage`, `reveal_leveraged_secret` and `AuthoredSecretViewSet`.
- See [secrets.md](secrets.md).

### Justice (#1765)
Local law and persona pursuit heat: how hard local forces hunt a persona in an area, then
arrest, trial and sentence. Code in `src/world/justice/`.

- Main entry points: `accrue_heat`, `heat_for`, `maybe_guard_encounter`, `initiate_trial`,
  `schedule_sentence`, `pardon_persona` and `file_criminal_accusation`.
- See [justice.md](justice.md).

### Tidings / Public-reaction feed (#1450)
The public feed of recent events a character would have heard about. Code in
`src/world/tidings/`. See [tidings.md](tidings.md).

### Command syntax (#5350, ADR-5350)
How an action declares its inputs and a command its forms, and the shared refusal lines. Code in
`src/actions/inputs/` and `src/commands/syntax/`.

- Main entry points: `bind_inputs`, `Shape`, `Requirement`, `Form`, `parse_line` and
  `actions/errors.py`.
- See [command-syntax.md](command-syntax.md).

### Consent
Out of character settings for who may see shared things and who may aim a social action at a
character. Code in `src/world/consent/`. See [consent.md](consent.md).

### Progression
How a character advances: XP, kudos, development points, the unlocks XP buys with their
prerequisites, stat points and class levels (the Durance). Code in `src/world/progression/`.

- Main entry points: `spend_xp_for_character` (every XP purchase), `award_xp`, `award_kudos`,
  `PurchaseUnlockAction`, `check_requirements_for_unlock` and `advance_class_level_via_session`.
- See [progression.md](progression.md) and, for fixed XP, resonance and copper awards,
  [Tuning fixed awards](progression.md#tuning-fixed-awards).

### Character Sheets
The one anchor for a character's identity, profile, demographics and appearance, with the web
sheet and its visibility and staff edit rules. Code in `src/world/character_sheets/`.

- Main entry points: `create_character_with_sheet`, `CharacterSheetSerializer`,
  `update_profile_text`, `can_edit_character_sheet` and `can_edit_npc_sheet`.
- See [character_sheets.md](character_sheets.md).

### Character Creation
The staged draft, CG points, staff review, and what finalizing a draft writes to the new
character. Code in `src/world/character_creation/`.

- Main entry points: `CharacterDraft`, `finalize_character`, `submit_draft_for_review`,
  `approve_application`, `sheet_writers`, `provision_magic` and `estate_writer`.
- See [character_creation.md](character_creation.md) and
  [family-authoring-recipes.md](family-authoring-recipes.md).

### Market (#2066, standing gating #2995)
Market squares, player stalls and crafter shops. Code in `src/world/items/market/`.
See [market.md](market.md).

### Trade (#2990)
A trade of items and coin between two players that both confirm. Code in
`src/world/items/trade/`. See [trade.md](trade.md).

### Tavern Games (#3292)
Dice games for coin at a table in a social hub. Code in `src/world/tavern_games/`.
See [tavern-games.md](tavern-games.md).

### Roster
Who plays which character: rosters, tenures and applications, character slots, lent story
NPCs, OOC mail and player invites. Code in `src/world/roster/`.

- Main entry points: `RosterApplication.approve`, `character_slots`, `sweep_activity_states`,
  `set_selected_entry`, `selected_character`, `offer_npc` and `request_borrow`.
- See [roster.md](roster.md).

### Kinship (#2062)
Genealogy of persons: parentage and unions, the public record against the truth,
reincarnation chains, open family seats and heredity. Code in `src/world/roster/`
(`models/families.py`, `services/kinship.py`, `services/heredity.py`).

- Main entry points: `record_parentage`, `record_union`, `claim_appable_node`,
  `family_tree_for`, `derive_relationship` and `derive_lines_for_child`.
- See [kinship.md](kinship.md) and
  [family-authoring-recipes.md](family-authoring-recipes.md).

### GM
Game Masters, their trust ladder, tables and tools, story areas and story NPCs. Code in
`src/world/gm/`.

- Main entry points: `cap_for_profile` (what a GM's level allows) and the `gm` telnet command.
- See [gm.md](gm.md) and the [GM roadmap](../roadmap/gm-system.md).

### Beta Reset (#3055 PR 2, PR 3)
The guarded one-time wipe of play progress at the alpha to beta cutover, keeping what
character creation and authoring made. Code in `src/world/beta_reset/`.

- Main entry points: the `beta_reset` and `mark_beta_release` commands, `run_beta_cutover`
  and `wipe_pristine_world`.
- See [beta_reset.md](beta_reset.md).

### Scenes
Where roleplay is recorded: scenes, messages, who may read them, scene actions and consent,
rounds, places, reactions and perception. Code in `src/world/scenes/`.

- Main entry points: `create_scene_in_room`, `finish_scene_full`, `create_action_request` and
  `InteractionQuerySet.visible_to`.
- See [scenes.md](scenes.md). Block, mute and friendship are in
  `src/world/scenes/CLAUDE.md`.

### Stories
Player-driven narrative campaigns: stories, chapters, episodes and beats that gate the routes
between episodes, with GM authoring and running tools. Code in `src/world/stories/`.

- Main entry points: `evaluate_auto_beats`, `record_gm_marked_outcome`, `resolve_episode`,
  `RunBeatAction` and `StoryAuthorPage`.
- See [stories.md](stories.md) and, for the running scene, [scenes.md](scenes.md).

### Stakes Contract Engine (#1770 PR1-4; web editor + GM-pick retirement #3561)
The player-visible contract behind a beat's declared risk: named stakes with win, loss and
withdrawal branches, locked when play starts and resolved by the machine. Code in
`src/world/stories/`.

- Main entry points: `validate_stakes_readiness`, `activate_stakes_contract`,
  `resolve_stakes_for_completion` and `StakesPanel`.
- See [stakes.md](stakes.md).

### Custody & Cross-GM Clearance (#2001)
Protects a story's NPCs, items, factions and other assets from actors at other tables, unless a
clearance allows it. Code in `src/world/stories/`.

- Main entry points: `check_subject_custody`, `is_death_prevented_by_story`,
  `request_clearance` and `story protect` / `story clearance`.
- See [custody.md](custody.md).

### Boundaries
A player's private hard lines and treasured subjects, checked against stakes, with advisory
sharing and a scene "lines and veils" summary. Code in `src/world/boundaries/`; enforcement in
`src/world/stories/services/boundaries.py`.

- Main entry points: `check_stake_boundaries`, `grant_treasured_signoff`,
  `scene_lines_and_veils` and `stake_availability`.
- See [boundaries.md](boundaries.md).

### Narrative
In-character message delivery (story news, visions, gemits) and ambient room lines. Code in
`src/world/narrative/`.

- Main entry points: `send_narrative_message`, `broadcast_gemit`, `deliver_ambient_group` and
  `select_ambient_emit`.
- See [narrative.md](narrative.md).

### Achievements
Hidden milestones earned across every system, their rewards and titles, and the first-ever
discovery ceremonies. Code in `src/world/achievements/`.

- Main entry points: `grant_achievement`, `increment_stat`, `announce_access_change` and
  `announce_achievement`.
- See [achievements.md](achievements.md).

### Tasking (covert orgs & spy networks)
Deadline jobs an organization issues, done by an NPC agent as a check or by a player as a
mission, plus spy listeners and counterplay. Code in `src/world/tasking/`.

- Main entry points: `create_task`, `assign_agent`, `resolve_task`, `accept_task` and the
  `network` command.
- See [tasking.md](tasking.md).

### NPC Lifecycle (tier ladder)
One identity climbs and descends a ladder of tiers on the same character sheet, from ambient
staffing to a rostered character. Code in `src/world/npc_services/`.

- Main entry points: `materialize_functionary` (first engagement), `extract_asset`,
  `promote_to_standing`, `demote_to_instantiated` and `graduate_to_roster`.
- See [npc-lifecycle.md](npc-lifecycle.md).

### NPC Services
What a character can get from an NPC: offers, eligibility, standing, summons, staffing and
reactions. Code in `src/world/npc_services/`.

- Main entry points: `start_interaction`, `available_offers`, `resolve_offer` and
  `end_interaction`.
- See [npc-services.md](npc-services.md).

### NPC Guard Assignment (#2178)
A room's owner posts a guard who notices unauthorized arrivals; a sneaking one rolls Stealth.
Code in `src/world/npc_services/`.

- Main entry points: `check_guard_detection`, `NPCAssignment` and the `guard` command.
- See [npc-services.md](npc-services.md), "Posted NPCs".

### Mundane Stealth — sneak/unsneak stance (#3288, ADR-0228, ADR-5534)
A sneaking character hides who they are, never that someone is there. Code in
`src/world/stealth/`.

- Main entry points: `SneakAction`, `UnsneakAction`, `RevealToAction` and
  `has_unseen_presence`.
- See [stealth.md](stealth.md) and [conditions.md](conditions.md) for concealment.

### Servant/Doorman Assignment, Pampering Ambience, Expulsion (#2989)
Household staff who announce arrivals and prepare meals and baths, and the owner's
unresistable way to show someone out and bar them. Code in `src/world/npc_services/`.

- Main entry points: `announce_arrival`, `prepare_meal`, `prepare_bath`, `expel_character`
  and `lift_bar`.
- See [npc-services.md](npc-services.md), "Posted NPCs".

### Missions & Living Grid
Branching quest chains, and the node graph that also serves as a story beat's body: the player
picks, a pick or a check routes, and the consequences change the world. Code in
`src/world/missions/`.

- Main entry points: `resolve_option` and `resolve_group_node` (resolution), `start_scenario_for_scene` (story beats), `report_mission` (payout) and `CmdMission` (telnet).
- See [missions.md](missions.md), and the [roadmap](../roadmap/missions.md).

### Currency & Org Economy (#923–#932, #930 active collection)
Purses, treasuries, organization income, debts, physical coin, favor tokens and the org vault.
Money moves through `transfer` in `src/world/currency/`. See [currency.md](currency.md).

### Predicates (shared rule engine)
AND/OR/NOT rule trees over the acting character's own state, used by missions, NPC offers,
clues and standoffs to gate what a character qualifies for. Code in `src/world/predicates/`.

- Main entry points: `evaluate`, `CharacterPredicateContext` and `LEAF_RESOLVERS`.
- See [predicates.md](predicates.md).

### Projects (delayed multi-tick endeavors)
Long-running efforts that characters fund and contribute to, resolving later by kind. Code in
`src/world/projects/`.

- Main entry points: `open_project` (never create a `Project` by hand), `add_contribution`,
  `register_kind_handler` and `scan_active_projects`.
- See [projects.md](projects.md).

### Captivity (held characters + crowdfundable ransom)
Capturing a character and freeing them by escape, rescue, ransom or release. Code in
`src/world/captivity/`.

- Main entry points: `capture_character`, `resolve_captivity` and `demand_ransom_project`.
- See [captivity.md](captivity.md).

### Buildings (Permits + Construction + Materials)
Getting a building, laying out and furnishing its rooms, and keeping it in condition. Code in
`src/world/buildings/`.

- Main entry points: `hand_over_building` (a building built, granted or bought) and the
  `room` telnet command.
- See [buildings.md](buildings.md).

### Ships (#1832)
Ships that last between battles: commission, upgrade, repair, sanctify and sail into a battle.
Code in `src/world/ships/`.

- Main entry points: `start_ship_construction`, `materialize_ship_as_battle_vehicle` and the
  `ship` command.
- See [ships.md](ships.md).

### Companions (#672)
Creatures a character binds as room-present companions that can be ridden, posed and fought
with. Code in `src/world/companions/`.

- Main entry points: `bind_companion`, `release_companion`, `order_companion`,
  `resolve_companion_defeat` and the `companion` command.
- See [companions.md](companions.md).

### Assets (#1872)
Named NPCs a character or organization holds as informants, contacts, guards and allies.
Code in `src/world/assets/`.

- Main entry points: `NPCAsset`, `transition_asset_status`, `extract_asset` and
  `NPCAssetViewSet`.
- See [assets.md](assets.md).

### Room Features (Plan 4 framework — Subsystem E)
Plan 4 (#669, shipped via #703). Generic per-room enhancement framework — a
`RoomFeatureInstance` decorates a `RoomProfile` and dispatches per-kind logic
via a strategy enum. Shipped kinds: **SANCTUM** (see Sanctum below),
**COMMAND_CENTER** (#930), **LAB** (#1234), and the civic-hub readers
**NOTICE_BOARD** / **TOWN_CRIER** (#1450 — `active_hub_feature(room_profile)`
resolves a room's hub; crier install places a "Town Crier" `Functionary` via
`handle_town_crier_progression`), **SOCIAL_HUB** (#1694 — the
owner-upgradeable amplifier on top of `RoomProfile.is_social_hub`; see Social
Hub below), and **SHRINE** (#3778 — founded by the room's holder through
`worship.consecration_services.found_shrine`, never by a project; the
`ShrineDetails` sidecar lives in `world.worship`, see Worship & Ceremonies). Future kinds (Library, Training Room, etc. — #675) plug in by
registering a service strategy + per-kind details model.

- **Models** (`world.room_features.models`):
  - `RoomFeatureKind` — open catalog row. Carries `service_strategy`
    (TextChoices: `SANCTUM`, `LIBRARY`, `TRAINING_ROOM`, `LAB`,
    `COMMAND_CENTER`, `GRANARY`, `SIEGE_DECK`, `CAPTAINS_QUARTERS`,
    `NOTICE_BOARD`, `TOWN_CRIER`, `SOCIAL_HUB`, `SHRINE`), `max_level` (cap on
    `RoomFeatureInstance.level`), display copy, install-cost knobs.
  - `RoomFeatureKindInstallRitual` — M2M-shape: which Rituals can install
    this kind. Lets one kind admit multiple install rites
    (Sanctification of own home vs. Covenant Sanctification).
  - `RoomFeatureKindOwnerType` — M2M-shape: which `RoomFeatureOwnerType` values
    (PERSONA / ORG_NOBLE / ORG_TRADE / ORG_CRIMINAL / ORG_COVENANT / ORG_DEVOTIONAL)
    may own this kind. Consulted by Covenant Sanctification's leader gate
    (`world.magic.services.sanctum_install._covenant_ownership_allowed_for_sanctum`,
    #708); no other install path (e.g. the generic `StartRoomFeatureProjectAction`
    Project flow) checks it yet.
  - `RoomFeatureInstance` — per-(room, kind) decoration. OneToOne to
    `RoomProfile`; `level` field mutable via upgrade projects. One
    instance per room (unique constraint). `dissolved_at` (nullable
    `DateTimeField`) marks soft-deleted instances; `.active()` queryset
    excludes them.
  - `RoomFeatureProgressionDetails` — Project per-kind payload for
    `ROOM_FEATURE_PROGRESSION` projects (install + upgrade). Carries the
    `feature_kind` + `target_level` + `existing_instance` (null for
    install; set for upgrade).
- **Dispatch:** each `service_strategy` value resolves to a
  `handler(project, target_level, outcome_tier) -> None` strategy
  function (`world/room_features/services.py`). SANCTUM strategy lives at
  `world.magic.services.sanctum.handle_progression`; future kinds
  register their own.
- **Tests:** `src/world/room_features/tests/`. SANCTUM install and
  upgrade are exercised end-to-end via the SanctumDetails layer below.
- **Source:** `src/world/room_features/`
- **Traps** (`world.room_features.models.Trap`, #1051/#520 Phase 6, position-scoped #1317):
  a room-anchored (or, optionally, `Position`-anchored) hazard resolved through the shared
  check/consequence-pool path — see `trap_services.py`'s `check_room_traps_on_entry` /
  `check_traps_at_position(character, position, *, caused_by=None)`. `caused_by` is whoever forced
  the character onto the spot. The trap's harm names them, unless another player's character made
  the trap: then it names its maker, so it never kills a player's character (#5664, ADR-0023). Not a `RoomFeatureInstance` kind; a plain FK to `RoomProfile`
  since a room may hold several.
  - **Placement is situation-driven** (ADR-0199): the authored blueprint is
    `mechanics.SituationTrapLink`, and `instantiate_situation` mints an armed `Trap` per
    link. There is no standalone trap catalog row and no `place_trap` verb; a GM places
    traps with `set_situation` (telnet `stage situation <name|id>`).
  - **GM management** (#3002, `actions/definitions/traps.py`): `list_room_traps`,
    `arm_trap` and `gm_disarm_trap`, telnet `gm trap list|arm <id>|disarm <id>`. Each is
    gated on `MinimumGMLevelPrerequisite(JUNIOR)`, and each resolves the trap strictly
    within the actor's own room - but WHICH traps in that room an actor may act on is a
    per-row rule (`_room_traps`): staff and the active scene's GM may act on every trap
    there; anyone else (e.g. a JUNIOR GM staging a room ahead of a scene) may only act on
    traps they placed themselves (`created_by_sheet` matches their own sheet).
    `list_room_traps` returns a filtered list rather than refusing outright. These actions
    also reach technique-conjured zone hazards (see "Lifetime" below), not just
    situation-placed traps - `arm_trap` refuses to re-arm one whose duration is already
    spent (`duration_rounds == 0`). `arm_trap` deliberately leaves `detected_by` alone, so
    a re-armed trap fires for newcomers and stays inert for anyone who already resolved
    it. `gm_disarm_trap` rolls nothing, unlike the player's `disarm_trap`, which rolls
    `disarm_check_type` and fires the trap on a failed roll.
  - **Lifetime:** a GM-placed trap carries `created_by_sheet` (stamped by
    `instantiate_situation`'s `placed_by_sheet` kwarg) and is disarmed at scene end by
    `teardown_conjured_hazards`, wired into `finish_scene_full` beside the obstacle and
    rampart teardowns. An admin-authored trap has a null `created_by_sheet` and stays
    armed permanently. That teardown saves per instance rather than bulk-updating,
    because a bulk `.update()` sends no `post_save` and leaves SharedMemoryModel's
    identity map serving a stale `is_armed`.
  - **Player half** (#3011): detect in `search`, see what you detected, disarm it.
    `search_room_traps` (`trap_services.py`) is a sibling of `world.clues.services
    .search_room` — traps carry their own per-trap `detect_check_type`/`detect_difficulty_level`
    (clues share one Search `CheckType`), so it does not slot into the clue roll for free;
    `SearchAction` (`actions/definitions/investigation.py`) calls both and folds detected
    traps into the same result message. `Trap.is_hidden` gets its first readers here:
    `is_hidden=False` skips the roll entirely on both detection paths (entry via
    `resolve_trap_on_character`, and `search_room_traps`) — an authored obvious hazard is
    just visible, no chance to fail spotting it. A hidden trap still rolls on entry
    (`check_room_traps_on_entry`/`check_traps_at_position`), which now also messages the
    detector directly (spotted vs triggered) since entry carries no `ActionResult` of its
    own. Read surface: `RoomTrapViewSet` (`views_traps.py`, `GET
    /api/room-features/traps/`) — personal like `ComfortViewSet`/
    `PortalDestinationsViewSet` (the acting character, `X-Character-ID`, doubles as
    "present in the room"); lists armed traps that are `is_hidden=False` OR already in the viewer's own
    `detected_by` (never another character's detection, never an unarmed trap); serializer
    exposes only `id`/`name`/`is_armed` (no consequence pool, no difficulties). Frontend:
    `TrapsBlock` (`frontend/src/game/components/room-panel/TrapsBlock.tsx`) in `RoomPanel`,
    reading `useRoomTrapsQuery` (`frontend/src/room_features/`) and dispatching
    `disarm_trap` via the standard registry-action seam; a failed disarm's consequence
    message surfaces through the same toast as a success. Telnet: `trap disarm <trap name>`
    (`commands/traps.py`, `CmdDisarm`) resolves by name among the traps visible to the
    caller (same leak rule as the ViewSet) and dispatches `DisarmTrapAction` directly.
- **`PreparedGround`** (`world.room_features.models`, #2646): a room a character has
  prepared as their battleground ahead of time — "the fight was won yesterday." Plain FK
  to `RoomProfile` (a room may hold several characters' prepared grounds) but `prepared_by`
  is a OneToOne to `character_sheets.CharacterSheet` — one active prepared ground per
  character; re-preparing elsewhere MOVES the row rather than stacking a second one.
  Recorded/refreshed by `world.covenants.perks.services.record_ground_preparation_from_cast`
  — a rider on an out-of-combat standalone cast of a perception (`magic.
  TechniqueFunction.PERCEPTION`, from `functions_of`) technique by a character holding an active engaged
  `CharacterCovenantRole` whose `covenant_role.prepares_ground` flag is set (data-authored;
  not every role prepares ground), called from `world.scenes.cast_services.
  _resolve_and_pose_cast` after the cast resolves — not a new player verb, an existing one's
  side effect. Consumed by `world.combat.chosen_ground.compute_on_chosen_ground`, which
  stamps `CombatEncounter.on_chosen_ground` ([combat.md](combat.md#how-a-fight-starts)) at
  encounter-CREATE time. Not a `RoomFeatureInstance` kind.
- **Installable exit/room defenses — bars/ward/alarm** (`world.room_features.models`,
  #2177): three independent details models, siblings of `RoomFeatureInstance` (like
  `Trap` above) — **NOT** `RoomFeatureKind` instances. A room can hold a
  `RoomFeatureInstance` (e.g. LAB or SANCTUM) *and* a `RoomWardDetails` *and* a
  `RoomAlarmDetails` simultaneously; an `ExitBarsDetails` hangs off a specific exit, not
  a room, so one room's several exits can each carry their own bars independently.
  - `ExitBarsDetails` — OneToOne to `evennia_extensions.ExitProfile`. `level` scales
    durability; gates `flows.object_states.exit_state.ExitState.can_traverse`
    **alongside** the pre-existing lock check (both must pass) rather than replacing it.
    Bypassed by breaking through: `BreakExitAction` (#2176, key `break_exit`) always
    succeeds and drops `level` by 1 per hit, dissolving the row (soft-delete via
    `dissolved_at`) at 0 rather than flooring it — the same intruder path that bypasses
    a locked exit.
  - `RoomWardDetails` — OneToOne to `RoomProfile`. `level` scales the reaction;
    `resonance` (FK to `magic.Resonance`) + `resonance_reserve` fund a daily upkeep
    cost drained by the `room_ward_upkeep_tick` cron job (`world/room_features/
    services.py`); reserve hitting 0 sets `lapsed_at` (ward stops reacting, but is
    never dissolved by lapsing alone — a lapsed ward can be refunded). Reaction is
    **deterministic, not a CheckType roll** (Decision 5): applies `reaction_condition`
    (FK to `conditions.ConditionTemplate`, filtered to `ConditionTemplate.is_negative=True`
    at install time per #2280) and/or `reaction_damage_amount` to an
    unauthorized entrant. Both fields are set at install/upgrade time through
    `StartDefenseInstallationAction` (kwargs `reaction_condition`/`reaction_condition_id`
    + `reaction_damage_amount`), carried by `DefenseProgressionDetails`, and applied
    by `_install_or_level_ward` on project completion.
  - **Who reads them:** `exit-bars/`, `room-wards/` and `room-alarms/` list the defenses
    of rooms the acting persona may build in (`can_modify_room_features`, the standing
    installing asks for); staff read all (#5692).
  - `RoomAlarmDetails` — OneToOne to `RoomProfile`, independent of `RoomWardDetails`
    (a room may hold both). No resonance upkeep — only the ward is magical. On an
    unauthorized entry, echoes to the room (identity-transparent, ADR-0083) and
    notifies the room's owner persona via `send_narrative_message` (offline-safe).
  - **Reaction dispatch:** both ward and alarm react from one shared entry point,
    `react_to_unauthorized_entry(actor, room)` (`world/room_features/services.py`),
    called by `flows.service_functions.movement.traverse_exit` immediately after a
    successful unauthorized move (`_trigger_ward` / `_trigger_alarm`) — the same seam
    every exit traversal already goes through, so no separate polling/trigger wiring
    was needed.
  - **Installation/upgrade** rides the pre-existing Project + Progression-details
    pattern (`DefenseProgressionDetails`, mirroring `RoomFeatureProgressionDetails`)
    via `StartDefenseInstallationAction` / `FundRoomWardAction`
    (`actions/definitions/room_features.py`); dispatched by both the web
    `DefenseInstallViewSet` (`world/room_features/views_defense.py`) and telnet
    `CmdDefense` (`commands/defenses.py`, `defense install <bars|ward|alarm>` /
    `defense upgrade` / `defense fund`) through the same seam. Ward installs
    accept optional `condition=<name>` (telnet) / `reaction_condition_id` (web)
    and `damage=<n>` / `reaction_damage_amount` kwargs (#2280) to configure the
    ward's reaction at install time; the condition must be a harmful
    (`is_negative=True`) one.

### Boards (player-postable bulletin boards - #3286)
The IC read/write layer the Notice Board room feature and org pages were
missing: a `Board` is anchored to EITHER a `RoomProfile` (LOCATION board,
riding the shipped NOTICE_BOARD room feature) OR an `Organization` (ORG
board) - never both (DB check constraint, no JSON). Posts are signed,
persistent, exact-text notices authored by a `scenes.Persona` - a masked
persona posts under its false identity. Distinct from #2986 rumors
(distorting, spreading) and the GM-only `TableBulletinPost` (OOC,
table-scoped) - see `docs/adr/0228-board-posts-are-authored-by-persona.md`.

- **Models** (`world.boards.models`): `Board` (nullable `room_profile` /
  `organization` FKs, exactly-one-set check constraint + a per-anchor unique
  constraint - one board per room, one per org; `max_active_posts`, default
  30, newest-first display cap - no auto-expiry at MVP, older posts stay in
  the DB), `BoardPost` (`board` FK, `author_persona` FK `scenes.Persona`,
  `title`, `body`, `created_at`, `edited_at`, soft-delete
  `removed_by_persona` / `removed_at` - moderation never hard-deletes).
- **Permission booleans** on `societies.OrganizationRank`: `can_post_to_board`
  (every default rank grants it - org boards are rank-and-file coordination),
  `can_moderate_board` (leadership-only by default, mirrors
  `can_manage_ranks`).
- **Services** (`world.boards.services`): `create_board_post` /
  `edit_board_post` / `remove_board_post` (permission logic lives here,
  raises typed `BoardError`) - LOCATION posting/remove-own requires physical
  presence in the board's room; ORG posting requires `can_post_to_board`,
  removing another member's post requires `can_moderate_board` or staff.
  `get_or_create_location_board` / `get_or_create_org_board`;
  `visible_posts_for_board` (display-cap + soft-delete filter);
  `exclude_blocked_and_muted_board_authors` (mirrors
  `journals.services.exclude_blocked_and_muted_authors`).
- **Room-feature integration:** `room_features.services.handle_notice_board_progression`
  get-or-creates the LOCATION board on install; `PostToBoardAction` also
  lazily get-or-creates it at first post (covers a NOTICE_BOARD room
  installed before #3286 shipped).
- **Action-backed (ADR-0001):** `PostToBoardAction` / `EditBoardPostAction` /
  `RemoveBoardPostAction` (`actions/definitions/boards.py`); telnet
  `CmdBoard` (`board`, `board read <n>`, `board post <title>=<body>`,
  `board remove <n>`, scoped to the caller's current room) and the web
  dispatch seam converge on the same Actions.
- **API:** `BoardViewSet` / `BoardPostViewSet` (`world/boards/views.py`,
  read-only - writes go through action dispatch); ORG board visibility is
  gated on active `OrganizationMembership` (mirrors
  `tasking.views.OrgTaskViewSet`), LOCATION boards are public reads.
- **Web:** OrgPage's Board section (`orgs/pages/OrgPage.tsx`), and the room
  panel's board block (`game/components/RoomPanel.tsx`,
  `boards/components/BoardPanel.tsx`) - both share one `BoardPanel` read/post
  component.
- **Examine integration:** `actions/definitions/examine_extras.py`'s room
  section renders the LOCATION board's current postings under the existing
  Notice Board hint line.
- **Source:** `src/world/boards/` (see the app's `AGENT_GLOSSARY.md` and
  `docs/systems/boards.md` for the full write-up).

### Missives (IC letters between personas - #3289)
In-character letters carried from one persona to another by a staff-tuned
`TransmissionMethod` (a seeded universal "Messenger" at MVP), delayed in game time, with
optional coin and items held until the recipient accepts or refuses them. Not `PlayerMail`
(OOC, tenure-routed, ADR-0226); authored and addressed by `scenes.Persona`. Full write-up:
[missives.md](missives.md); decision: ADR-3289-A.

- **Models** (`world.messengers.models`): `TransmissionMethod` (natural key `name`,
  `ic_delay_minutes`, `can_carry_items`/`can_carry_coin`, `is_universal`,
  `required_capability` hook; the only one with an admin), `Missive` (sender/recipient
  Persona PROTECT, `method`, `body`, `ic_sent_at`, `available_at`, `arrival_notified_at`,
  `undeliverable`, `read_at`, `in_reply_to`), `MissiveAttachment` (item XOR coin check
  constraint, one pending attachment per item, `AttachmentResolution`). No admin for
  `Missive`/`MissiveAttachment` (private letters).
- **Services** (`world.messengers.services`): `send_missive`, `read_missive`,
  `accept_missive`, `refuse_missive`, `visible_missives_for`, `unread_count_for`,
  `get_visible_missive`, `available_methods_for`, `addressable_personas`,
  `find_addressable_persona`, `addressable_persona`, `reply_sender_for`, `sent_by`/`sent_by_q`, `deliver_due_missives`.
  Display rule in `world.messengers.display` (`display_map_for`, `shown_name`,
  `missive_correspondents`): a mask stays a mask, a typed name stays as typed.
- **Delivery:** availability is lazy (`available_at` has passed); the `missives.deliver`
  cron (every 5 real minutes, `world.messengers.tasks`) announces arrivals; a block placed in
  transit is re-checked at read time as well as in the sweep. Blocks are write-then-suppress
  (`undeliverable`, never shown; attachments stay held).
- **Actions + telnet:** `send_missive`, `reply_missive`, `read_missive`, `accept_missive`,
  `refuse_missive` (`actions/definitions/missives.py`); telnet `CmdMissive`
  (`missive`, `/read`, `/send <name>[+coin 5s][+item x]=<msg>`, `/reply`, `/accept`,
  `/refuse`); web writes go through `POST /api/actions/characters/<id>/dispatch/`.
- **API:** read-only `MissiveViewSet` at `/api/missives/` (list with `direction`/`unread`
  filters, retrieve, `unread-count/`, `addressees/?search=` for the compose To picker, id and
  name only). Push frame `missive_arrived`
  (`MissiveArrivedPayload`): ids and persona-voiced names only.
- **Web:** `frontend/src/missives/` (`MissivesSheet`, `MissiveList`, `MissiveComposeDialog`),
  opened from the top bar.
- **Source:** `src/world/messengers/` (see the app's `AGENT_GLOSSARY.md`).

### Channels (player OOC channels - #3299)
Persistent named out-of-character chat: one PUBLIC channel, one ORG channel per
non-covert, non-covenant organization, optional STAFF channels. Our own models;
Evennia's `@channel`, bridge commands, `DEFAULT_CHANNELS` and `house_<pk>`
channels are retired (migration 0394 deleted the old rows, history discarded).
A speaker is a `RosterTenure` chosen per channel, never an account name
(ADR-3299).

- **Models** (`world.channels.models`): `Channel` (`kind` PUBLIC/ORG/STAFF,
  nullable O2O `organization`, check constraint ORG iff organization;
  `display_name` reads the org name live), `ChannelMessage` (`author_tenure`
  frozen at post time), `ChannelSubscription` (per account: `display_tenure`,
  `muted`, `collapsed`, `notification_level`, `sort_order`, `last_read_at`),
  `ChannelBan`. `RosterTenure.speaker_name` renders the speaker.
- **Services** (`world.channels.services`): `accessible_channels_for` /
  `can_access_channel` / `findable_channels_for`, `eligible_tenures` /
  `default_tenure_for`, `subscribe` / `update_subscription` / `unsubscribe`,
  `post_to_channel`, `deliver_channel_message`, `history_for`,
  `hidden_author_player_ids` / `hidden_author_sheet_ids`,
  `unread_counts` / `mark_read`, `delete_channel_message` /
  `ban_channel_author` (staff), `provision_org_channel`,
  `ensure_public_channel`, `prune_channel_history` (hourly
  `channels.prune_history` task). Raises `ChannelError`.
- **Access:** ORG = account-union of active memberships held by each
  character's primary persona (never an established face) in the org or a
  non-covert vassal house (the #1884 house vassal cascade; a covert vassal cuts
  its branch). Staff read every non-covert channel; posting stays
  identity-gated. Blocked authors (account-level, or a block on the author's
  primary persona) are hidden rows ("N hidden"), account-muted authors dropped.
- **Actions** (`actions/definitions/channels.py`, account-authorized,
  `actor=None`): `post_to_channel`, `join_channel`, `leave_channel`,
  `set_channel_mute`, `set_channel_identity`, `delete_channel_message`,
  `ban_channel_author`. `account` is in `SERVER_SUPPLIED_KWARGS`
  (`actions/player_interface.py`), stripped from client dispatch kwargs, so web
  writes go through REST.
- **Telnet:** `CmdChannel` (`commands/channels.py`, `channel`/`chan`/`channels`,
  AccountCmdSet).
- **API:** `/api/channels/channels/` (+ `identities/`), `subscriptions/`
  (+ `mark-read/`), `messages/?channel=` (POST to post; staff DELETE and `ban/`).
- **Frames:** `channel_message`, `channel_message_removed`
  (`web/webclient/message_types.py`).
- **Web:** `frontend/src/channels/` - channel lines are `channel` feed lines in
  the `/game` main column under the OOC chip (`useChannelFeedNotes`), posted from
  the rail's Channels group; the `/channels` page holds the controls; the
  `PlaySidebar` "Channels" mode is the opt-in "Channels in sidebar" setting.
- **Source:** `src/world/channels/` (see its `AGENT_GLOSSARY.md` and
  `docs/systems/channels.md`).

### Sanctum (Plan 4 §F — first Room Feature kind)
Plan 4 §F (#669 §F, shipped via #703). Per-resonance per-room
generation surface installed via the Ritual of Sanctification. Two
ownership modes (`SanctumOwnerMode`): `PERSONAL` (persona-owned home)
and `COVENANT` (covenant-owned sacred ground). Resonance income is
NOT stored on the Sanctum — it accumulates per-weaver into
`SanctumPendingPayout` "wells" via the daily cron tick, and weavers
drain the well by physically visiting and performing an absorb action.

- **Models** (`world.magic.models.sanctum`):
  - `SanctumDetails` — OneToOne to `RoomFeatureInstance` (the framework
    decoration), carrying `resonance_type` (FK to `Resonance`),
    `owner_mode`, optional `founder_character_sheet` (set at
    Sanctification; null only for seed/historical/test rows), ritual
    cooldown timestamps, and `pending_sacrifice_overflow` escrow. One
    PERSONAL Sanctum per founder (partial unique constraint).
  - `SanctumPendingPayout` — per-(sanctum, weaver) "well" with separate
    `pending_weaving` + `pending_owner_bonus` totals. Capped at
    `SANCTUM_PENDING_PAYOUT_CAP = 1000` (sum of both fields); ticks
    no-op once full. Unique per (sanctum, weaver_character_sheet).
- **Key functions** (`world.magic.services.sanctum_install`):
  - `perform_sanctification(room_profile, leader, resonance, *, owner_mode) -> SanctificationResult`
    — Ritual of Sanctification entry point. Validates physical
    presence, ownership match, no-existing-feature, founder-cap (1
    Personal per founder); creates `RoomFeatureInstance` + `SanctumDetails`.
  - `perform_dissolution(sanctum, leader) -> DissolutionResult` —
    Ritual of Dissolution. Tiered recovery (BOTCH 0% / FAIL 10% /
    SUCCESS 50% / CRIT 80%); founder-vs-non-founder difficulty
    multiplier 2.0×; cascades the Sanctum decoration off the room.
  - `absorb_sanctum_pool(sanctum, weaver) -> AbsorbResult` — drains
    the weaver's `SanctumPendingPayout` into `grant_resonance` ledger
    rows (`SANCTUM_WEAVING` + `SANCTUM_OWNER_BONUS` as separate
    sources) when the weaver is physically present in the room.
- **Cron** (`world.magic.services.sanctum_cron`):
  - `sanctum_resonance_generation_tick()` — daily, registered as
    `sanctum.resonance_generation_tick`. Walks every SANCTUM
    `RoomFeatureInstance`; per-Sanctum, computes per-weaver income
    `max(thread.level, 1) × effective_value(room, resonance) ×
    LEVEL_MULTIPLIERS[level-1] × K_INCOME_RATE` and bumps the well
    (capped). Owner / active-covenant-member weavers also accrue +1
    `pending_owner_bonus` per OTHER thread.
- **Dormancy gating (#671):** `_sanctum_is_dormant(sanctum, threads)`
  early-returns from `_payout_for_sanctum` when the Sanctum is
  Dormant. PERSONAL gates on `founder.is_dormant`; COVENANT gates on
  `all(t.owner.is_dormant for t in threads)`. Public
  `world.magic.services.sanctum_state.sanctum_is_dormant(sanctum)`
  for UI / API callers.
- **Dissolution is a soft-delete** (#1497): `perform_dissolution` sets
  `RoomFeatureInstance.dissolved_at` (nullable `DateTimeField`) rather than deleting
  the row. `RoomFeatureInstance.active()` excludes dissolved instances. SANCTUM-anchored
  threads are soft-retired (`Thread.retired_at`) on dissolution; the
  `one_personal_per_character_sheet` DB `UniqueConstraint` on `SanctumDetails` was
  removed — one-personal-per-founder is enforced in the service layer (excluding
  dissolved). Re-sanctifying the same room is a deferred follow-up.
- **TELNET+WEB** (#1497): 7 REGISTRY Actions in `actions/definitions/sanctum.py`
  (keys `sanctum_install` / `sanctum_homecoming` / `sanctum_purging` / `sanctum_weave`
  / `sanctum_dissolve` / `sanctum_absorb` / `sanctum_sever`). `CmdSanctum`
  (`commands/sanctum.py`) is the namespaced telnet surface (`sanctum <subverb>`);
  the web `SanctumViewSet` dispatches the same Actions via `Action().run()`.
- **Component-gated Sanctification (#707):** both Sanctification `Ritual` rows carry seeded
  `RitualComponentRequirement` rows (a touchstone-mode row + 3 generic reagent rows, see the
  magic system doc's "Touchstones + reagents" section). `sanctum_install` validates/consumes
  them via `resolve_and_consume_ritual_components` before creating the Sanctum. `CmdSanctum`
  auto-gathers carried items (`_gather_components`); the web `install` endpoint takes an explicit
  `components` list of `ItemInstance` pks (`SanctifyActionSerializer.components`).
- **API endpoints** (`world.magic.views_sanctum`):
  - `POST /api/magic/sanctums/install/` — `perform_sanctification` wrapper.
  - `POST /api/magic/sanctums/<id>/dissolve/` — `perform_dissolution`.
  - `POST /api/magic/sanctums/<id>/absorb/` — `absorb_sanctum_pool`.
  - `GET /api/magic/sanctums/` — list + per-sanctum detail with
    viewer-context `pending_weaving` / `pending_owner_bonus` / `is_founder`.
- **Cross-app dependencies:** `world.room_features` (the framework),
  `world.locations` (`effective_value` / `LocationValueModifier`
  RESONANCE rows that feed the income pool, `effective_owner` for
  bonus eligibility), `world.magic.models.Thread` (SANCTUM-targeted
  threads with `SanctumSlotKind` PERSONAL_OWN / COVENANT / HELPER),
  `world.character_sheets` (`is_dormant` for #671 gating),
  `world.covenants` (`CharacterCovenantRole` for covenant-mode bonus).
- **Source:** `src/world/magic/models/sanctum.py`,
  `src/world/magic/services/sanctum*.py`.

### Agriculture (Field + Granary crop/food system — #1864)
Food for domains: fields to collect, granaries that cap the store, and weekly eating. Code in
`src/world/agriculture/`. See [agriculture.md](agriculture.md).

### Lab (crafting-station economy — #1234)
Second Room Feature kind (`RoomFeatureServiceStrategy.LAB`), registered by
`world.items`. A per-Lab durability meter gates and wears down under crafting
attempts, with a coppers-only repair economy.

- **Models:** `LabStationDetails` (`world.items.crafting.models`) — per-kind
  state, OneToOne to `RoomFeatureInstance` (mirrors `SanctumDetails`);
  `durability` / `max_durability` + `is_broken` property.
- **Key functions** (`world.items.crafting.station`):
  `handle_lab_progression` (the LAB strategy — installs/upgrades the feature
  instance, (re)setting durability to the new level's max on both), and
  `repair_station_durability` (coppers-only repair via
  `currency.services.transfer`, cost scales with level and points restored).
- **Crafting integration:** `CraftingRecipe.requires_station` gates
  `run_crafting_recipe` (raises `CraftingStationRequired` /
  `CraftingStationBroken`) and wears the station by 1 durability per attempt
  that reaches the roll; `CraftingQuote.station_status` surfaces a read-only
  snapshot. See [items.md](items.md) for the full pipeline.
- **TELNET+WEB:** `StartRoomFeatureProjectAction` / `RepairLabStationAction`
  (`actions/definitions/room_features.py`); `CmdLabStation` (`lab`,
  `commands/crafting_station.py`) and `LabStationViewSet`
  (`/api/items/lab-stations/`) converge on the same Actions.
- **Source:** `src/world/items/crafting/station.py`.

### Library, Training Room, Siege Deck, Captain's Quarters (#675)
Four Room Feature kinds that **broaden existing systems** via read-time
bonus lookups (mirrors Sanctum's pattern — `instance.level` is the bonus
input, no per-kind details model). Install/upgrade reuse the shared
`_install_or_level_feature` handler + `StartRoomFeatureProjectAction`.
Genuinely-new-mechanics features (Brig/prisoner, Stables/mount,
Field+Granary/crop) are split to `needs-design` follow-up issues.

- **Library** (`RoomFeatureServiceStrategy.LIBRARY`, `max_level=10`):
  discounts codex-learning AP. Consumer hook:
  `CodexTeachingOffer.accept(room_profile=...)` in
  `world/codex/models.py` calls `active_library_in(room_profile)` and
  reduces `learn_cost` by `level * LIBRARY_AP_DISCOUNT_PER_LEVEL` (floor 1).
- **Training Room** (`TRAINING_ROOM`, `max_level=3`): discounts
  technique-learning AP. Consumer hook: `learn_technique(..., location=...)`
  in `world/magic/services/technique_acquisition.py` resolves the room
  profile from the location, calls `active_training_room_in(room_profile)`,
  and reduces `ap_cost` by `level * TRAINING_ROOM_AP_DISCOUNT_PER_LEVEL`
  (floor 0). Callers `learn_technique_from_ritual` and
  `accept_technique_offer` pass `character.location`.
- **Siege Deck** (`SIEGE_DECK`, `max_level=5`, renamed from Cannon Deck —
  pre-gunpowder: ballistae/catapults/scorpions): adds to a ship's effective
  armament in battle. Maritime-gated via `allowed_building_kinds` (the
  Vessel `BuildingKind`; airship kinds added as a content edit when they
  arrive). Consumer hook: `_siege_deck_armament_bonus(ship)` in
  `world/ships/sanctum_bonus.py` sums `level *
  SIEGE_DECK_ARMAMENT_PER_LEVEL` across active Siege Decks on the ship's
  rooms; folded into the `armament` slot of `ShipStatBonus` consumed at
  `battle_bridge.py:96`.
- **Captain's Quarters** (`CAPTAINS_QUARTERS`, `max_level=1`):
  maritime-gated reachability feature (like Command Center). No numeric
  bonus; its "content" is that surfaces are reachable where it stands.
  Consumer hook deferred (`needs-design`).
- **Social Hub** (`SOCIAL_HUB`, `max_level=5`, #1694): the owner-upgradeable
  amplifier on top of `RoomProfile.is_social_hub` (#1572). Store/room owners
  (`PERSONA` / `ORG_TRADE`) install it via the plain ROOM_FEATURE_PROGRESSION
  project; `handle_social_hub_progression` flips `is_social_hub` on and
  reconciles a crowd-draw `TRAFFIC` `LocationValueModifier`
  (`sync_social_hub_traffic` → `world.locations.services.set_room_stat_modifier`,
  `level * SOCIAL_HUB_CROWD_DRAW_PER_LEVEL`). That bonus flows through the
  location cascade into `room_activity_band`, which the **deed-spreading path**
  already reads (`world/societies/spread_services.py`) — so a bigger hub spreads
  deeds further and earns more **fame** from the retelling. Prestige (awarded at
  the deed, no room context) is intentionally not hub-amplified. Dissolving
  clears the amplification (a reconcile drops the modifier; `active_social_hub_in`
  returns None) but leaves the baseline hub bool. Magnitudes PLACEHOLDER.
- **Helpers** (`world/room_features/services.py`): `active_library_in`,
  `active_training_room_in`, `active_siege_deck_in`,
  `active_captains_quarters_in`, `active_social_hub_in` — each filters by
  `service_strategy` + `.active()`, mirroring `active_hub_feature`.
- **Source:** `src/world/room_features/seeds.py`, `services.py`, `apps.py`.

### Mechanics
Modifiers, challenges, capability sources and the effects a consequence applies. Code in
`src/world/mechanics/`. See [mechanics.md](mechanics.md).

### Items & Equipment
What a character owns, carries and wears: item templates and instances, containers and theft,
outfits, crafting, gems, consumables and the organization vault. Code in `src/world/items/`.

- Main entry points: the item actions in `src/actions/definitions/items.py` (such as
  `EquipAction`, `StealAction` and `UseItemAction`).
- See [items.md](items.md). Markets and trade have their own entries.

### Covenants
Sworn group oaths with roles, a rank ladder, a Mentor's Vow for parties of unlike level and the
Court of a master and servants. Code in `src/world/covenants/`.

- A `CovenantRole` is combat power and a `CovenantRank` is authority to manage. The two are
  separate ([ADR-0043](../adr/0043-covenant-role-and-rank-are-orthogonal.md)).
- See [covenants.md](covenants.md).

### Standoffs (#4145, #4354, #4361, #4373, #4415, #4441, #4323)
The moment before a fight (round zero of a `CombatEncounter`): a party reads groups of
creatures, presses them with social approaches and names terms that settle them without
combat. Code in `src/world/standoffs/`.

- Main entry points: `open_standoff`, `standoff_read`, `standoff_press`, `standoff_terms`,
  `standoff_fight`, the `standoff_*` and `gm_standoff_*` actions and telnet `standoff`.
- See [standoffs.md](standoffs.md).

### Spectacle (#4147)
An earned display of power shakes the enemies who witness it and heartens allied NPCs.
Code in `src/world/combat/spectacle.py`.

- Main entry points: `apply_spectacle`, `deliver_spectacle`, `shake_witnesses`.
- See [combat.md](combat.md#displays-of-power),
  [standoffs.md](standoffs.md#display-of-power-and-morale-4147) and ADR-4147.

### Combat
The turn-based fight between player characters and opponents: rounds, strikes, techniques,
guarding, boss fights and duels. Code in `src/world/combat/`. See [combat.md](combat.md).

### Battles (#1592)
Large-scale war scenes (sieges, pitched fields, ships and great mounts) resolved in abstract
rounds for victory points; each `Battle` extends a `Scene`. Code in `src/world/battles/`.

- Main entry points: `declare_battle_action`, `resolve_battle_round`, `conclude_battle`,
  `stage_battle`, `BattleViewSet` and telnet `battle`.
- See [battles.md](battles.md).

### Worship & Ceremonies (#2355/#2289)
Worship of beings, favor, and the ceremonies characters hold. Code in `src/world/worship/` and
`src/world/ceremonies/`. See [worship.md](worship.md).

### Pacts with beings (#4341)
Bargains between a character and a being. See [pacts.md](pacts.md).

### Wills & Estate Settlement (#1985)
Death opens a settlement window; the estate executes through the first of three doors —
funeral finish, executor will-reading, or the deadline sweeper (14 real days, PLACEHOLDER)
— never blockable by an idler, never stealing RP (ADR-0133). Full doc:
[estates.md](estates.md).

- **Models** (`world/estates`): `Will` (OneToOne sheet; testament prose; frozen once a
  settlement exists), `WillExecutor` (persona; any one may read), `Bequest` (kind-major
  lines: SPECIFIC_ITEM/COIN_AMOUNT/ALL_COIN/BUILDING/BUSINESS/RESIDUARY/WRITINGS (#3287,
  no target FK — the corpus itself is the asset); typed persona-XOR-org recipient;
  items/businesses/WRITINGS persona-only), `EstateSettlement`
  (PENDING/SETTLED/PARKED + `settled_via`), `EstateClaim` (inherited theft grievance,
  claimant-visible only), `EstateConfig` (singleton window).
- **Services**: `open_settlement` (from `_mark_dead`, which now also stamps
  `Kinsperson.is_deceased` + fires `handle_death_for_pacts`); `execute_settlement` (ONE
  idempotent path: debts → bequests → residuary sweep → contract substitution → tenancy/
  employment end → claims → journal reveal + WRITINGS bequest grant, #3287; PARKED =
  zero-mutation rollback); `resolve_intestate_heir`
  (family-org head → public-record kin; hidden kin never auto-inherit);
  `resolve_escheat_org` (nearest `Domain.owner_org` by parent walk).
- **Ownership/theft**: `OwnershipEventType.INHERITED` (+ `PROVENANCE_EVENT_TYPES`);
  `items/services/provenance.py` hot-item reads; `receiving-stolen-goods` consent
  category (default-deny) gating `give()` + estate delivery via `RecipientConsentDenied`
  (category-generic refusal).
- **Integration**: funeral door via `ceremonies.execute_will` delegation; `will_reading`
  REGISTRY action; `estates.auto_settle` hourly cron; API `/api/estates/`
  (wills/bequests/executors CRUD own-scoped 404-not-filtered; settlements
  executor-scoped; claims claimant-scoped); `AgreementsPanel` sheet tab.
- **Source:** `src/world/estates/`
- **Details:** [estates.md](estates.md)

### Dreams (#2290)
The dream realm — a parallel layer on the room graph for sleeping/unconscious characters.
Dream reflections, mental fatigue dream danger, Dream Peril consequence pool (nightmares/
madness/death, narrated to the player via `character.msg`), thread-gated dreamwalking with
escape lever, and the deep dreaming area.
- **Models (#3003):** `DreamwalkPresence` — persisted dreamwalk anchor keyed on the host
  sheet (see ADR-0198), replacing the process-local `ndb.dreamwalk_destination` stash.
- **Services (#3003):** `dreamspace_for(sheet)` (the single "whose dreamspace does this
  character perceive" resolution point — every viewer-facing caller routes through it),
  `co_dreamers_for`, `start_dreamwalk`/`end_dreamwalk`, `has_dream_bond`,
  `dreamwalk_candidates_for`.
- **Surfaces (#3003):** `GET /api/dreams/<character_id>/` (dream-state payload — co-dreamers,
  dreamwalk host/candidates, descend/ascend availability, wake-blocked flag); FE
  `frontend/src/dreams/` (`DreamspacePanel`, takes over the play view's Room tab while
  dreamside).
- **Source:** `src/world/dreams/`
- **Details:** [dreams.md](dreams.md)

### Vitals
Health, wounds, dying and death, whatever dealt the harm. Main entry points: `take_damage`,
`process_damage_consequences` in `src/world/vitals/`. See [vitals.md](vitals.md).

### Relationships
The ties between characters: labels, depth, tiers, Affection and Conflict. Code in
`src/world/relationships/`. See [relationships.md](relationships.md).

## Core Infrastructure

### Actions
What a player does goes through one seam for each family of action, shared by web and telnet:
dispatch, the consent services or `action.run()`. Code in `src/actions/`. See
[the actions guide](../../src/actions/CLAUDE.md) and
[the three families](../architecture/unified-player-action.md#10-telnet-convergence-convention--three-player-action-families-ratified-1337).

### Flows
Authored flows and the triggers that run them when an event is emitted (`emit_event`). Code in
`src/flows/`. See [flows.md](flows.md).

### Commands
Thin telnet compatibility layer that delegates to Actions.

- **Key Classes:** `ArxCommand` (base with `action` + `resolve_action_args()`), `FrontendMetadataMixin` (for non-action commands)
- **Pattern:** Telnet text → `command.func()` → `resolve_action_args()` → `action.run()`. Web bypasses commands entirely.
- **Frontend Integration:** `ArxCommand.to_payload()` builds descriptors from action metadata. `serialize_cmdset()` aggregates them into the `commands` frame the server pushes on puppet and on every cmdset change. The web client keeps only the frame's `names` (`Session.commandNames`, read by the composer) and ignores the descriptors: it renders no form for a telnet command (ADR-4034, #4034).
- **Non-action commands:** CmdIC, CmdCharacters, CmdAccount, CmdSheet, CmdPage, builder commands
- **Dispatch families (#1337):** `DispatchCommand` (Family 1 → `dispatch_player_action()`),
  consent commands `ConsentRequestCommand`/`CmdAccept`/`CmdDeny` (Family 2 → consent
  services), `CmdWeaveThread` (Family 3 → `WeaveThreadAction.run()`). See
  [unified-player-action.md §10](../architecture/unified-player-action.md#10-telnet-convergence-convention--three-player-action-families-ratified-1337).
- **Magic ceremony/finisher commands (#1342):** `CmdRitual` (supports SERVICE and CEREMONY
  rituals; CEREMONY creates `PendingRitualEffect`), `CmdWeaveThread` (finisher for Rite of
  Weaving; consumes pending effect, calls `weave_thread`), `CmdImbue` (finisher for Rite of
  Imbuing; consumes pending effect, calls `spend_resonance_for_imbuing`).
- **Combat declaration pull (#1455):** A thread pull is a **modifier on `cast`/`clash`**
  or, since #5066, declared on its own (`combat pull <tier>=<thread>[:<resonance>][,...]`).
  `cast … pull=<thread>[:<resonance>][,…] [tier=<1-3>]` (`:<resonance>` names
  the held resonance paying for that thread, #5123; `resonance=` is refused with the
  `burn=<resonance>:<points>` usage, #5347) and
  `clash … pull=…` parsed by the shared `_CombatCommandMixin` pull parser. Both converge on
  `commit_combat_pull` / `request_technique_cast(cast_pull=…)` via
  `world/combat/pull_helpers.py`. Shared helpers: `build_cast_pull_declaration`,
  `resolve_pull_from_kwargs`, `commit_combat_pull`. Preview remains at
  `POST /api/magic/thread-pull-preview/` (read-only, unchanged).
- **Source:** `src/commands/`
- **Details:** [commands.md](commands.md)

### Behaviors
Database-driven behavior attachment for dynamic object customization.

- **Key Classes:** `BehaviorPackageDefinition`, `BehaviorPackageInstance`
- **Pattern:** Attach behaviors to objects without code changes
- **Integrates with:** typeclasses (objects), flows (behavior triggers)
- **Source:** `src/behaviors/`
- **Details:** [behaviors.md](behaviors.md)

### Typeclasses
Core Evennia object definitions (Character, Room, Exit, Account).

- **Key Classes:** `Character`, `Room`, `Exit`, `Account`, `Object`
- **Pattern:** Inherit from Evennia base classes, add Arx-specific behavior
- **Integrates with:** All systems (typeclasses are the foundation)
- **Source:** `src/typeclasses/`
- **Details:** [typeclasses.md](typeclasses.md)

### Evennia Extensions
Account data, stored images, description writers and the kept lists of identity-mapped models.
Code in `src/evennia_extensions/`. See [evennia-extensions.md](evennia-extensions.md).

### Dev Seed Orchestrator
Fills an empty development database with starter rows (`arx seed dev`). See
[content-authoring.md](content-authoring.md).

### Game Tuning & Game Ops Dashboards (#1220 / #1221)
Staff dashboards for balance values, game operations and loading the content repository. See
[tuning.md](tuning.md) and [content-authoring.md](content-authoring.md).

### Refusals a player reads

The web client prints the server's refusal as it is, so every refusal is a sentence in plain
words. `web.api.exceptions.plain_errors` says the REST framework's own sentences ("This field
is required.", 'Invalid pk "5" - object does not exist.') again with the name of the thing
("Title is missing."). The exception handler applies it; a view that answers
`serializer.errors` by hand calls it itself. The client (`frontend/src/lib/errors.ts`) puts no
field name in front, and reads the sentences of a nested body such as `draft_data`.

## Player Submissions & Staff Inbox

How players tell staff something (feedback, bug reports, conduct reports, emergency
petitions, captured errors) and the one inbox where staff triage it. Code in
`src/world/player_submissions/` and `src/world/staff_inbox/`.

- Main entry points: `run_safely`, `report_error`, `submit_petition` and `get_staff_inbox`.
- See [submissions.md](submissions.md).

---

## Downtime Announcements (#3194)

Warns players before the game goes down, for maintenance that staff schedule and for the
host's own reboot. Code in `src/world/downtime/`.

- Main entry points: `get_next_downtime`, `/api/downtime/next/` and `DowntimeBanner`.
- See [downtime.md](downtime.md).

## Registration (#3054)

Who may make and use an account: invite-gated sign-up, account mail, account settings and
two-factor sign-in, bans. Code in `src/world/registration/` and
`src/evennia_extensions/adapters.py`.

- Main entry points: `ArxAccountAdapter`, `issue_invite`, `signup_allowed`, `is_banned` and
  `build_verification_link`.
- See [registration.md](registration.md).

## Frontend

### Character Creation UI
React components for the multi-stage character creation flow, in
`frontend/src/character-creation/`.

- Main entry points: `CharacterCreationPage`, the stage components (`OriginStage`, `GiftStage`,
  etc.) and the `useDraft` hook.
- See [character_creation.md](character_creation.md).

### Game Client
WebSocket-based game interface for MUD interaction.

- **Key Components:** `GamePage`, `CommandInput`, `OutputDisplay`
- **Hooks:** `useWebSocket()`, `useGameState()`
- **Wire vocabulary (#3933, ADR-0306):** `src/core/wire_options.py` is the home of the
  `text`-frame option keys and type values every layer shares: `TextFrameOption`
  (`console`, `interaction_echo`, `on_entry`), `TextFrameType` (`lifecycle`, `arrive`,
  `look`, `error`, `move` for the logout line #4336, `ooc` for `ooc <message>` #4337) and
  `LifecycleEvent` (`become`, `switch`, `puppet`). It lives in
  `core` because none of it is protocol-specific and `flows` sits below `web`;
  `src/web/webclient/message_types.py` re-exports the names through `__all__` and keeps
  the websocket frame names themselves. `WebsocketMessageType` gained `PUPPET` (the web
  client's puppet handshake, replacing the `@ic` line it used to send on every socket
  open), `CHARACTER_DIED`, `ESTATE_SETTLEMENT_OPENED` and `OOB`.
  `src/web/tests/test_message_type_parity.py` fails when a server type has no case in
  `frontend/src/hooks/types.ts`.
- **A game Server stopped and started alone:** the Portal keeps the web sockets, but no
  character is in the world on them. After a cold start `portal_sessions_sync`
  (`server/conf/sessionhandler.py`) closes each signed-in web socket that holds no
  character, with no reason, so the client connects again and takes its character up.
- **Source:** `frontend/src/game/`

### Roster UI
Character browsing and management interface.

- **Key Components:** `RosterListPage`, `CharacterSheetPage`
- **Source:** `frontend/src/roster/`

---

## Quick Reference: "Can This Character Do X?"

These are the existing patterns for querying character capabilities across all systems.

| Question | System | How to Check |
|----------|--------|-------------|
| What is a capability's value? | conditions | `get_capability_value(target, capability_type)` (0 = effectively blocked) |
| All capability values for a character? | conditions | `get_all_capability_values(target)` → `dict[str, int]` |
| What check modifier from conditions? | conditions | `get_check_modifier(target, check_type).total_modifier` |
| What resistance to damage type? | conditions | `get_resistance_modifier(target, damage_type)` |
| Does character have a condition? | conditions | `has_condition(target, condition_template)` |
| Can character afford AP cost? | action_points | `pool.can_afford(amount)` (atomic: `pool.spend(amount)`) |
| Can character afford XP cost? | progression | `xp_data.can_spend(amount)` |
| Does character meet unlock reqs? | progression | `check_requirements_for_unlock(character, unlock)` → `tuple[bool, list[str]]` |
| What trait/stat value? | traits | `character.traits.get_trait_value(name)` (with modifiers) |
| What is character's check rank? | checks | `perform_check(character, check_type, difficulty)` → `CheckResult` |
| What distinctions does char have? | distinctions | `CharacterDistinction.objects.filter(character=char)` |
| What techniques does char know? | magic | `char.sheet_data.character_techniques.select_related("technique")` |
| What gifts does char have? | magic | `char.sheet_data.character_gifts.select_related("gift")` |
| What's char's anima pool? | magic | `character.anima.current`, `.maximum` |
| Is char in an organization? | societies | `OrganizationMembership.objects.filter(guise=guise, organization=org)` |
| What's char's reputation tier? | societies | `SocietyReputation.objects.get(guise=guise, society=society).get_tier()` |
| What tie counts toward this person? | relationships | `world.relationships.faces.counting_side(sheet_a, sheet_b)` |
| Does relationship have condition? | relationships | `.filter(conditions__name="Trusts").exists()` |
| What modifier from distinctions? | mechanics | `get_modifier_total(sheet, modifier_target)` |
| Full modifier breakdown? | mechanics | `get_modifier_breakdown(sheet, modifier_target)` |
| Is content visible to player? | consent | `content.is_visible_to(tenure)` |
| Resolve a challenge | mechanics | `resolve_challenge(character, instance, approach, source)` |

**Established prerequisite pattern:** `AbstractClassLevelRequirement.is_met_by_character(character) -> tuple[bool, str]` in progression — extend this for new prerequisite types.

**Complete gate example:** `CodexTeachingOffer.can_accept()` in `src/world/codex/models.py` — checks identity, knowledge state, prerequisites, and AP cost in sequence.

## Quick Reference: Common Tasks

| Task | System | Entry Point |
|------|--------|-------------|
| Check character's trait value | traits | `character.traits.get_trait_value(trait_name)` |
| Get character's dominant affinity | magic | `character.aura.dominant_affinity` |
| Check if character has a gift | magic | `CharacterGift.objects.filter(character=char, gift__name=name).exists()` |
| Get character's skills | skills | `CharacterTraitValue.objects.filter(character=sheet, trait__trait_type=TraitType.SKILL)` |
| Get character's distinctions | distinctions | `CharacterDistinction.objects.filter(character=char)` |
| Check mutual exclusion | distinctions | `distinction.get_mutually_exclusive()` |
| Apply a condition | conditions | `apply_condition(target, condition_template, severity=2)` |
| Process round damage | conditions | `process_round_start(target)`, `process_round_end(target)` |
| Get character's goal points | goals | `CharacterGoal.objects.filter(character=char)` |
| Get goal bonus for domain | goals | `get_goal_bonus(character_sheet, "Standing")` |
| Spend action points | action_points | `ActionPointPool.get_or_create_for_character(char).spend(cost)` |
| Check character knowledge | codex | `CharacterCodexKnowledge.objects.filter(character=char, entry__name=name).exists()` |
| Get organization membership | societies | `OrganizationMembership.objects.filter(guise=guise)` |
| Get reputation tier | societies | `SocietyReputation.objects.get(guise=guise, society=society).get_tier()` |
| Get species stat bonuses | species | `species.get_stat_bonuses_dict()` |
| Get character's unlocks | progression | `CharacterUnlock.objects.filter(character=char)` |
| Get available unlocks | progression | `get_available_unlocks_for_character(character)` |
| Sum modifiers for target | mechanics | `get_modifier_total(sheet, modifier_target)` |
| Full modifier breakdown | mechanics | `get_modifier_breakdown(sheet, modifier_target)` |
| Get area ancestry | areas | `get_ancestry(area)` |
| Get rooms in area | areas | `get_rooms_in_area(area)` |
| Spawn instanced room | instances | `spawn_instanced_room(name, desc, owner, return_loc)` |
| Complete instanced room | instances | `complete_instanced_room(room)` |
| Resolve challenge action | mechanics | `resolve_challenge(character, instance, approach, source)` |
| Standalone roll + consequences | checks | `select_consequence(char, check_type, diff, pool)` + `apply_resolution(pending, ctx)` |
| Get runtime properties on object | mechanics | `ObjectProperty.objects.filter(object=obj)` |

---

## Adding New Systems

When adding a new system, create a doc at `docs/systems/<system>.md` following the template in [magic.md](magic.md), then add an entry to this index.
