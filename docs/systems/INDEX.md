# Arx II Systems Index

[Challenge meters](challenge-meters.md) covers staff presets, live ownership and progress in scenes and combat.

> Quick reference for AI agents and developers. Each entry says what a system is for, names its
> main entry points and links to where the rest is written. Models, signatures, rules and
> history belong in the system's own document, a folder guide or a docstring, not here.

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

### Following Someone (#6004)
`follow`, `unfollow` and `ditch`: a character goes along through each exit another walks through.
Kept on `ndb` until logout. Code in `src/world/scenes/follow_services.py` and
`src/actions/definitions/following.py`.

- Main entry points: `FollowAction`, `UnfollowAction`, `DitchAction`,
  `settle_following_after_move` (called by `Character.move_to`).
- See [movement.md](movement.md).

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
  `start_directions`, `player_map_payload`, `declare_elevation`, `set_footprint`, the `world_builder` actions.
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
Code in `src/world/currency/`.

- Main entry points: `transfer` (the audited money move) and `collect_and_distribute` (income
  collection).
- See [currency.md](currency.md).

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
Improvements installed in one room, plus traps, prepared ground, and exit bars, wards and
alarms. Code in `src/world/room_features/`.

- Main entry points: `StartRoomFeatureProjectAction`, `register_room_feature_strategy`,
  `StartDefenseInstallationAction` and `react_to_unauthorized_entry`.
- See [room-features.md](room-features.md).

### Boards (player-postable bulletin boards - #3286)
Signed IC notices on a room's notice board or an organization's page. Code in
`src/world/boards/`.

- Main entry points: `create_board_post`, `PostToBoardAction` and the `board` command.
- See [boards.md](boards.md).

### Missives (IC letters between personas - #3289)
In-character letters between personas, delayed in game time, that can carry coin and items. Code
in `src/world/messengers/`.

- Main entry points: `send_missive`, `deliver_due_missives` and the `missive` command.
- See [missives.md](missives.md).

### Channels (player OOC channels - #3299)
Out-of-character chat channels (public, per organization, staff), spoken under a roster tenure.
Code in `src/world/channels/`.

- Main entry points: `post_to_channel`, `accessible_channels_for` and the `channel` command.
- See [channels.md](channels.md).

### Sanctum (Plan 4 §F — first Room Feature kind)
A consecrated room, personal or covenant, that grows resonance for the characters who weave into
it. Code in `src/world/magic/`.

- Main entry points: `perform_sanctification`, `absorb_sanctum_pool`, `perform_dissolution` and
  the `sanctum` command.
- See [sanctum.md](sanctum.md) and [magic.md](magic.md).

### Agriculture (Field + Granary crop/food system — #1864)
Food for domains: fields to collect, granaries that cap the store, and weekly eating. Code in
`src/world/agriculture/`. See [agriculture.md](agriculture.md).

### Lab (crafting-station economy — #1234)
The room feature that crafting recipes need: it wears with each attempt and is repaired for coin.
Code in `src/world/items/crafting/`.

- Main entry points: `handle_lab_progression`, `repair_station_durability` and the `lab` command.
- See [items.md](items.md#crafting-station-gatewear-1234).

### Library, Training Room, Siege Deck, Captain's Quarters (#675)
Room features read at the time of use: AP discounts, ship armament, and (with the Social Hub)
wider spread of deeds. Code in `src/world/room_features/`.

- Main entry points: `active_library_in`, `active_training_room_in`, `active_siege_deck_in` and
  `sync_social_hub_traffic`.
- See [room-features.md](room-features.md#kinds).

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
A death opens a settlement window. A funeral, an executor's will-reading or the deadline sweeper
executes the estate, so no idle player can block it (ADR-0133). Code in `src/world/estates/`.

- Main entry points: `open_settlement`, `execute_settlement` and the `will_reading` action.
- See [estates.md](estates.md).

### Dreams (#2290)
The dream realm over the room graph, for unconscious characters and sleepers a condition opens it
to: dream danger, dreamwalking and the deep dreaming. Code in `src/world/dreams/`.

- Main entry points: `dreamspace_for`, `DreamwalkAction` and `resolve_dream_peril_collapse`.
- See [dreams.md](dreams.md).

### Vitals
Health, wounds, dying and death, whatever dealt the harm. Main entry point: `deal_harm`
in `src/world/vitals/harm/`. See [vitals.md](vitals.md).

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
The telnet compatibility layer: it reads a typed line and hands it to an Action. The web client
does not go through it. Code in `src/commands/`.

- Main entry points: `ArxCommand` (runs one action), `DispatchCommand` (goes through
  `dispatch_player_action`) and `commands_frame` (the command names the web client is sent).
- See [the commands guide](../../src/commands/CLAUDE.md),
  [its reference](../../src/commands/REFERENCE.md) and
  [ADR-4034](../adr/adr-4034-the-web-client-renders-no-form-for-a-telnet-command.md).

### Behaviors
Hooks attached to one object in the database, so that it behaves differently (a locked exit, an
instance entrance). Code in `src/behaviors/`.

- Main entry points: `BehaviorPackageDefinition`, `BehaviorPackageInstance` and
  `register_behavior_package`.
- See [the behaviors guide](../../src/behaviors/CLAUDE.md).

### Typeclasses
The Evennia object classes with Arx behavior added. Code in `src/typeclasses/`.

- Main entry points: `Character`, `Room`, `Exit`, `Object` and `Account`.
- See [the typeclasses guide](../../src/typeclasses/CLAUDE.md).

### Evennia Extensions
Account data, stored images, description writers and the kept lists of identity-mapped models.
Code in `src/evennia_extensions/`. See [evennia-extensions.md](evennia-extensions.md).

### Dev Seed Orchestrator
Fills an empty development database with starter rows (`arx seed dev`). See
[content-authoring.md](content-authoring.md).

### Game Tuning & Game Ops Dashboards (#1220 / #1221)
Staff dashboards for balance values, game operations and loading the content repository. See
[tuning.md](tuning.md) and [content-authoring.md](content-authoring.md).

### Patch notes (#6241)
The public `/patch-notes` page, read from the repository's GitHub releases. No table: staff
write the text on the release itself. How to release is in
[infra/README.md](../../infra/README.md), "Releasing a version".

- Main entry points: `web.patch_notes.patch_notes` and `GET /api/patch-notes/`.

### Refusals a player reads
The web client prints the server's refusal as it is, so every refusal is a sentence in plain
words. Code in `src/web/api/exceptions.py` and `frontend/src/lib/errors.ts`.

- Main entry points: `plain_errors` (a view that answers `serializer.errors` by hand calls it
  itself) and `throwApiError` (the client's reader).
- See the docstrings in [exceptions.py](../../src/web/api/exceptions.py) and
  [errors.ts](../../frontend/src/lib/errors.ts).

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
The web game screen at `/game`, fed over a WebSocket. Code in `frontend/src/game/`.

- Main entry points: `GamePage`, `ChatWindow`, `CommandInput`, `useGameSocket`, and the shared
  wire names in `src/core/wire_options.py` and `WebsocketMessageType`.
- See [the game folder guide](../../frontend/src/game/CLAUDE.md) and
  [ADR-0306](../adr/0306-tagged-compatibility-text-frontends-decide.md).

### Roster UI
Finding a character and reading one's sheet. Code in `frontend/src/roster/`.

- Main entry points: `RosterListPage` and `CharacterSheetPage`.
- See [roster.md](roster.md).

---

## Quick Reference: "Can This Character Do X?"

These are the existing patterns for querying character capabilities across all systems.

| Question | System | How to Check |
|----------|--------|-------------|
| What value do conditions give a capability? | conditions | `get_capability_value(sheet, capability_type)` (conditions only, floor 0) |
| What is a capability's effective value? | conditions | `get_effective_capability_value(sheet, capability_type)` (all sources) |
| All capability values from conditions and thread grants? | conditions | `get_all_capability_values(sheet)` → `dict[int, int]` by capability pk |
| What check modifier from conditions? | conditions | `get_check_modifier(sheet, check_type).total_modifier` |
| What resistance to damage type? | conditions | `get_resistance_modifier(sheet, damage_type)` |
| Does character have a condition? | conditions | `has_condition(target, condition_template)` |
| Can character afford AP cost? | action_points | `pool.can_afford(amount)` (atomic: `pool.spend(amount)`) |
| Can character afford XP cost? | progression | `xp_data.can_spend(amount)` |
| Does character meet unlock reqs? | progression | `check_requirements_for_unlock(character, unlock)` → `tuple[bool, list[str]]` |
| What trait/stat value? | traits | `character.traits.get_trait_value(name)` (with modifiers) |
| How do they stand against a check, without a roll? | checks | `preview_check_difficulty(character, check_type, difficulty)` (rank difference) |
| Roll a check | checks | `perform_check(character, check_type, difficulty)` → `CheckResult` |
| What distinctions does char have? | distinctions | `CharacterDistinction.objects.filter(character=sheet)` |
| What techniques does char know? | magic | `char.sheet_data.character_techniques.select_related("technique")` |
| What gifts does char have? | magic | `char.sheet_data.character_gifts.select_related("gift")` |
| What's char's anima pool? | magic | `character.anima.current`, `.maximum` |
| Is char in an organization? | societies | `OrganizationMembership.objects.active().filter(persona=persona, organization=org)` |
| What's char's reputation tier? | societies | `SocietyReputation.objects.get(persona=persona, society=society).get_tier()` |
| What tie counts toward this person? | relationships | `world.relationships.faces.counting_side(sheet_a, sheet_b)` |
| Does relationship have condition? | relationships | `CharacterRelationship.objects.filter(source=sheet_a, target=sheet_b, conditions__name="Trusts").exists()` |
| What modifier from distinctions? | mechanics | `get_modifier_total(sheet, modifier_target)` |
| Full modifier breakdown? | mechanics | `get_modifier_breakdown(sheet, modifier_target)` |
| Is content visible to player? | consent | `content.is_visible_to(tenure)` |
| Resolve a challenge | mechanics | `resolve_challenge(character, instance, approach, capability_source)` |

**Established prerequisite pattern:** `AbstractUnlockRequirement.is_met_by_character(character) -> tuple[bool, str]` in progression — extend this for new prerequisite types.

**Complete gate example:** `CodexTeachingOffer.can_accept()` in `src/world/codex/models.py` — checks identity, knowledge state, prerequisites, and AP cost in sequence.

## Quick Reference: Common Tasks

| Task | System | Entry Point |
|------|--------|-------------|
| Check character's trait value | traits | `character.traits.get_trait_value(trait_name)` |
| Get character's dominant affinity | magic | `character.aura.dominant_affinity` |
| Check if character has a gift | magic | `CharacterGift.objects.filter(character=sheet, gift__name=name).exists()` |
| Get character's skills | skills | `CharacterTraitValue.objects.filter(character=sheet, trait__trait_type=TraitType.SKILL)` |
| Get character's distinctions | distinctions | `CharacterDistinction.objects.filter(character=sheet)` |
| Check mutual exclusion | distinctions | `distinction.get_mutually_exclusive()` |
| Apply a condition | conditions | `apply_condition(target, condition_template, severity=2)` |
| Process round damage | conditions | `process_round_start(target)`, `process_round_end(target)` |
| Get character's goals and their points | goals | `CharacterGoal.objects.filter(character=sheet)` |
| Get one goal's bonus | goals | `get_goal_bonus(goal)` |
| Spend action points | action_points | `ActionPointPool.get_or_create_for_character(char).spend(cost)` |
| Check character knowledge | codex | `CharacterCodexKnowledge.objects.filter(roster_entry=roster_entry, entry__name=name, status=CodexKnowledgeStatus.KNOWN).exists()` |
| Get organization membership | societies | `OrganizationMembership.objects.active().filter(persona=persona)` |
| Get reputation tier | societies | `SocietyReputation.objects.get(persona=persona, society=society).get_tier()` |
| Get species stat bonuses | species | `species.get_stat_bonuses_dict()` |
| Get character's unlocks | progression | `CharacterUnlock.objects.filter(character=sheet)` |
| Get available unlocks | progression | `get_available_unlocks_for_character(character)` |
| Sum modifiers for target | mechanics | `get_modifier_total(sheet, modifier_target)` |
| Full modifier breakdown | mechanics | `get_modifier_breakdown(sheet, modifier_target)` |
| Get area ancestry | areas | `get_ancestry(area)` |
| Get rooms in area | areas | `get_rooms_in_area(area)` |
| Spawn instanced room | instances | `spawn_instanced_room(name, desc, owner, return_loc)` |
| Complete instanced room | instances | `complete_instanced_room(room)` |
| Resolve challenge action | mechanics | `resolve_challenge(character, instance, approach, capability_source)` |
| Standalone roll + consequences | checks | `select_consequence(char, check_type, diff, consequences)` + `apply_resolution(pending, context)` |
| Get runtime properties on object | mechanics | `ObjectProperty.objects.filter(object=obj)` |

---

## Adding New Systems

When adding a new system, create a doc at `docs/systems/<system>.md` following the template in
[magic.md](magic.md). Then add a short entry to this index: what the system is for and its code
path, the names of its main entry points, and a link to the doc. Everything else goes in the doc.
