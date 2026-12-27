# Arx II Systems Index

[Challenge meters](challenge-meters.md) covers staff presets, live ownership and progress in scenes and combat.

> Quick reference for AI agents and developers. For each system: what it does,
> key models, key functions/methods, and what it connects to.
>
> **For detailed documentation**, follow the links to individual system docs.

---

## Game Systems

### Events

Scheduled gatherings (`world/events`): an `Event` in a room, its `EventHost` faces,
`EventInvitation`s and the lifecycle actions (`actions/definitions/events.py`), reached by
`/api/events/` and the `event` command. Starting one creates its scene with owners; an
invitation records who sent it, so a block or a mute hides it
(`invitations_not_hidden`, `invited_event_ids`, `is_event_host`). Details:
[scenes.md](scenes.md) "Events obey the invariant", [../roadmap/events.md](../roadmap/events.md).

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
Character lifecycle management with web-first applications and player anonymity.

- **Playing major NPCs (#4418, ADR-4418):** `StoryNPCSettings` (O2O on `RosterEntry`:
  `listed_on_npc_roster`, `lend_policy`, `borrow_audience`, `notes_for_player`,
  `is_template`) and `NPCLoan` (`roster_entry`, `borrower`, `offered_by`, nullable `scene`,
  `status` OFFERED/REQUESTED/ACTIVE/DECLINED/ENDED; one ACTIVE loan per entry).
  Owner is `RosterEntry.created_by_account`. Services: `npc_lending` (`offer_npc`,
  `request_borrow`, `answer_loan`, `end_loan`, `end_scene_loans`, `playable_entries`),
  `npc_copy` (`copy_npc_section`, `copy_npc_as_new`), `npc_placement`
  (`place_npc_in_scene`), `activity.is_story_npc` / `story_npc_sheet_ids` /
  `is_pvp_protected_victim`, and `activity.answers_for_itself` /
  `is_staff_held_story_npc` (#5439, ADR-5439: a story NPC a staff account holds is asked
  first as a player character is; the target-side test for consent prompts and settings). `Character.active_account` returns a lent NPC's borrower;
  minted NPCs carry the `can_play()` puppet lock (`server/conf/lockfuncs.py`). API:
  `/api/roster/npcs/` (list, detail/PATCH, `templates`, `borrow`, `offers`, `answer`,
  `regard`, `preferences`, `copy-section`, `copy-as-new`; `IsGMOrGuide`);
  `entries/mine/` rows add `loan`, `npc_notes`, `is_crowd_voice`. Actions: `offer_npc`,
  `take_back_npc`, `answer_npc_loan`, `request_npc_borrow`. Copy sources are own NPCs,
  staff templates and any listed NPC; notes copy only for the owner or staff. An NPC's
  owner reads its `entries/{id}/` and manages its gallery (any story NPC they own).
  `Scene.finish_scene` and `conclude_battle` both end the scene's loans. Who plays or owns is shown through
  `cast_list_services.player_names`. Details: [roster.md](roster.md)
- **Models:** `Roster`, `RosterEntry`, `RosterTenure`, `RosterApplication`, `PlayerMail`
- **Character slots (#3996, ADR-0317):** `services/slots.py` is the only counter —
  `character_slots(account)` / `assert_slot_available(...)` over tenures (not frozen or
  retired), open drafts and pending applications, one activity-requirement slot,
  staff exempt, `CHARACTER_SLOTS_BASELINE` + `PlayerData.extra_character_slots`. Roster
  vs original character is `RosterEntry.creation_provenance`; `freeze_character` /
  `release_tenure` free a slot behind `POST entries/{id}/freeze|thaw|give-up/`.
- **`Roster.roster_type` is the key (#2728):** a `RosterType` TextChoices
  (`ACTIVE`/`INACTIVE`/`AVAILABLE`/`RESTRICTED`/`FROZEN`/`PENDING`/`NPC` — PENDING and
  NPC were previously real shelves living outside the enum, matched on `name` text)
  is the unique, DB-`CheckConstraint`-enforced identity for a shelf; `name` is a
  free-text display label only, editable by staff without creating a second shelf.
  `world.roster.seeds.ensure_rosters()` is the single seeding path (idempotent,
  `get_or_create` on `roster_type`) — service functions look up a shelf via
  `Roster.objects.get(roster_type=...)`, never by calling `ensure_rosters()` at
  runtime (that function is seeding-only).
- **Activity + auto-release (#2728 §4/§6/§7):** `RosterEntry.activity_requirement` is
  **authored per character** (staff-editable), deliberately not on `Roster` — approval
  moves a character Available → Active, which would flatten a shelf-level value. It
  governs which signals count (HIGH = IC action + login; LOW = login only) and whether
  inactivity also *releases*; it no longer decides whether a character is swept at all.
  `sweep_activity_states` is **demotion-only**, scoped to the Active shelf (NPCs are
  excluded by shelf, not by a special case); promotion is event-driven via
  `mark_character_active` from `at_post_puppet`. Hiatus expiry runs after demotion so a
  lapsed vacation doesn't cost the character in the same tick. Release is narrower than
  the flag — HIGH/LOW released, NONE and OCs never — and ends the tenure rather than
  deleting it, so `RosterApplication.approve` can re-seat a returning player onto their
  own row instead of renumbering them as a second player.
- **Sweep cost is writes-only (#2728):** the cron's population is the whole active
  playerbase, so its per-character cost is what matters. It `select_related`s the shelf
  and `true_profile` and prefetches the tenures + player account via
  `Prefetch(..., to_attr="cached_tenures")` — `decay_tier` otherwise walks
  `roster_entry → current_tenure → player_data → account` per sheet.
  `RosterEntry.cached_tenures` reads `.all()` (an `order_by` on a related manager always
  re-queries, silently voiding a caller's prefetch; newest-first now lives in
  `RosterTenure.Meta.ordering`). Because `SharedMemoryModel` reuses instances, any bulk
  fill or tenure mutation must call `RosterEntry.invalidate_tenure_cache()` or the fill
  answers with a stale snapshot for the life of the process — `test_sweep_query_slope`
  guards both the slope and the cleanup.
- **`RosterApplication` uniqueness (#2162):** a PENDING-only `UniqueConstraint` on
  `(player_data, character)` (was a status-blind `unique_together`, which blocked
  re-applying for a character after denial/withdrawal, not duplicate submissions —
  those were always serializer-blocked). The create serializer catches the two-tab
  race `IntegrityError` and returns the existing `DUPLICATE_PENDING_APPLICATION`
  error code. `web.api.serializers.PendingApplicationSerializer` gained
  `character_id` (alongside `character_name`) so the frontend can match a pending
  application against `available_characters`.
- **Email service split (#2162):** `world.roster.email_service.EmailServiceBase` now
  hosts the shared `_send_email`/`_get_staff_emails` primitives, and `mail_text(html)` beside
  it makes the text part of every HTML mail (#5751); `RosterEmailService`
  extends it unchanged. `world.character_creation.email_service.CGEmailService`
  extends the same base — see Character Creation above.
- **OOC mail web surface (#2160, ADR-0226):** `PlayerMailViewSet` gained two actions —
  `POST /api/roster/mail/{id}/mark-read/` (idempotent, recipient-scoped via the queryset) and
  `GET /api/roster/mail/unread-count/` (unread + unarchived, across the requester's tenures).
  Sending mail fires `notify_mail_arrived` via `transaction.on_commit` (the
  `notify_battle_state_changed` pattern), pushing a new `WebsocketMessageType.MAIL_ARRIVED`
  (`src/web/webclient/message_types.py`) payload — `mail_id`/`sender_display`/`subject` only, no
  account identifiers. Frontend: in-scene "Message the player" quick-compose
  (`MessagePlayerDialog` pre-filling `ComposeMailForm`) from the character card, an
  `UnreadMailBadge` in the header, and a mark-read-on-open flow in `ReceivedMailList`. An
  unsent letter stays in the pose draft store (`useDraftStore`, this browser tab) until the
  server has taken it, it is emptied or the player signs out. While it is on its way each form
  that shows it is locked (`useSendMail`), and a refused one is still there. It belongs to the
  chosen sender, or to the character being played until a sender is chosen; a reply is kept with the letter it answers. No
  telnet mail command exists or is planned. PlayerMail is OOC between players; IC missives
  are the separate, built system in `world.messengers` (#3289, ADR-0226; see
  [missives.md](missives.md)).
- **Game invites (#2483):** `GameInvite` model + `GameInviteViewSet` for
  player-to-friend contextual invites. Any authenticated player may send one;
  `registration_open` is the only gate (#3182, #3726 — the `PlayerTrust`
  threshold that used to sit beside it refused every player, since nothing ever
  granted a trust level). Token-in-URL flow: inviter creates invite with a message
  → friend registers via `/register?invite=TOKEN` → claims on first login
  → invite annotates their first `DraftApplication.invited_via` FK → inviter
  gets a websocket push on submission. Services use the `game_invite` prefix
  (`create_game_invite`/`claim_game_invite`/`revoke_game_invite`) to avoid
  collision with `world/gm/services.py`'s `GMRosterInvite` functions. See
  ADR-0141. **Gated on `RegistrationConfig.registration_open` (#3182):** while
  registration is closed, `create_game_invite` and `claim_game_invite` raise
  `RegistrationClosedError` (403 at the API) and `resolve_invite` returns None
  (404) — a player invite is never a side door around the staff
  `AccountInvite` gate.
- **Staff application review queue (#3265):** `RosterApplicationViewSet`
  (`/api/roster/applications/`, staff-only via `CanApproveApplications` →
  `PlayerData.can_approve_applications()`) surfaces the review workflow the admin
  bulk actions previously gated alone. List/detail use the new
  `RosterApplicationListSerializer` and the (now-wired) pre-existing
  `RosterApplicationDetailSerializer`; `review` posts through the pre-existing
  `RosterApplicationApprovalSerializer` to `RosterApplication.approve()`/`.deny()`.
  `withdraw` is the one action for the player who applied, gated by `IsApplicant` (#5751).
  Fixed in the same change: `character_name` on both serializers now sources
  `character.character.db_key` (was `character.db_key`, one hop short of the
  `ObjectDB` - `character` here is the `CharacterSheet`, not the game object).
  Frontend: `/staff/roster-applications` (queue) + `/staff/roster-applications/:id`
  (detail, approve/deny), linked from the staff hub's "Roster Character
  Applications" card; the pre-existing hub card was retitled "Character
  Applications" to disambiguate from CG's DraftApplication queue.
- **Durable character selection (#3412 slice 1, ADR-0241):** `PlayerData.selected_entry`
  is the account's server-side "who am I browsing as" fact (state 2.5 — selected but
  not necessarily puppeting). Sole mutator `world.roster.services.selection.set_selected_entry`;
  sole reader for "who is this request acting as" `selection.selected_character(account)`
  (missions journal, NPC interactions, the persona reveal rule's web viewer since #4413;
  ADR-0260 says why not `request.user.puppet`), which reads the account's
  `cached_selected_entry` (one query per account per process);
  `POST /api/roster/entries/select/` + `selected_entry`/`selected_entry_id` on
  `GET /api/user/`. Zero lifecycle/session/puppeting side effects — selection is not
  presence. Frontend mirrors it in `gameSlice` and surfaces it as `SelectedCharacterChip`
  in `Header` — see [roster.md](roster.md)'s "Frontend: Selection Chrome" section for
  the full detail. **Per-tab browsing identity (#3479, ADR-0302):** the column is the
  default, not the only identity. Each browser tab keeps its own `RosterEntry` id in
  `sessionStorage` (`frontend/src/store/browsingIdentity.ts`, mirrored as
  `gameSlice.browsingEntryId`, read through `useBrowsingIdentity()`); the account
  refetch seeds an empty tab and never overwrites one. Every web request carries it as the
  `X-Character-ID` header `apiFetch` sets, and a view reads it as
  `ActingPersonaMixin.acting_persona` (`src/web/api/mixins.py`, #5593, ADR-5593: own
  characters only, 403 otherwise; no header falls back to the column). A character a
  page is about is named by `?character_sheet=` and guarded by `PlaysCatalogSheet`.
- **The Hall — logged-in home surface (#3412 slice 2, ADR-0245):** `GET
  /api/roster/entries/mine/` annotates `unread_narrative_count` per character (one
  aggregated JOIN/GROUP BY over unacknowledged `NarrativeMessageDelivery` rows, not
  per-row queries); `MyRosterEntrySerializer.get_unread_narrative_count` reads the
  annotation off `obj.__dict__` when present, falling back to a direct count on the
  unannotated `select`-endpoint path. Drives the "Characters" band's tidings
  `CountChip` on `/` — see [roster.md](roster.md)'s API Endpoints section. The same
  band (`CharactersBand`) carries an extra grid tile for a staff/GM account
  (`account.is_gm`/`is_staff`) — `GMSlot` (#3478), the Hall's GM onboarding/edit
  surface; see the GM section's "GM onboarding lives on the Hall" entry.
- **Presence is a server fact (#4321, ADR-4321):** `GET /api/roster/entries/mine/`
  also carries `session_count` and `room_name`, read from the sessions puppeting each
  character (`world.roster.services.presence`), and
  `POST /api/roster/entries/{id}/disconnect/` closes every session on the account's
  own character with the `quit` reason. The header chip, the Hall card and the world
  menu state presence through one client rule (`useCharacterPresence`: this tab's
  socket first, the server's count when it has none), so a second tab or device never
  says "Not in the world" about a character in a room; "Disconnect Character" offers
  "This connection" / "Every connection" only with a local socket and another session
  (`useDisconnectCharacter`). See [roster.md](roster.md)'s API Endpoints section.
- **The offscreen-act gate (#3412 slice 3, ADR-0246):** `MyRosterEntrySerializer` also
  exposes `lifecycle_state` (plain read-only `CharField` mirror of
  `CharacterSheet.lifecycle_state`, no annotation, no migration), letting the Hall's
  OffscreenActsPlate render world-voice refusal prose for a docked
  CAPTURED/DEAD/RETIRED/UNKNOWN character instead of the offscreen-act rows. The
  actual gate — `actions.offscreen_gate.offscreen_act_state` — runs server-side in
  `Action.check_availability()` for journal/goal/persona/proclamation acts; see the
  [actions guide](../../src/actions/CLAUDE.md) and ADR-0246.
- **Integrates with:** accounts, character_sheets, scenes
- **Source:** `src/world/roster/`
- **Details:** [roster.md](roster.md)

### Kinship (#2062)
Person-node genealogy: typed parentage/union edges, truth-vs-public-record via
Secrets, souls with per-life-knowledge reincarnation chains, app-in slots/pools.

- **Models:** `Family` (`kind` FK `FamilyKind`, `influence`, #3617),
  `FamilyKind` (authored rows: Commoner, Noble, Crime, or any kind staff add;
  `styles_as_house`), `Kinsperson` (5 definition tiers; heredity stubs
  `species`/`power_band`, #2815; `believed_deceased` — the public record's
  belief about a death, independent of `is_deceased` the private truth,
  #3983; `is_missing` and `obituary`, the record's two further facts, #4239), `FamilyMembership`, `UnionKind`/`Union` (`is_betrothal` on the kind and `separated_at` on the union, #4870, with `kinship.betrothal_union_kind` and `separate_union`),
  `ParentageEdge` (6 kinds; step/in-law DERIVED; `is_ritual_invoker` marks the
  Tree of Souls dominant line), `KinspersonTraitValue` (lazily-pinned parent
  colors), `Soul`/`SoulIncarnation`, `KinSlotPool`; `Secret.subject_aware` delta
- **Enums:** `PowerBand` (Quiescent→Transcendent; null = assumed sub-Puissant)
- **Services:** `world.roster.services.kinship` — viewer-aware walks
  (`derive_relationship`, `family_tree_for`, `parents_of`...), writers
  (`record_parentage`/`record_union`/`record_incarnation`, memberships,
  `mint_from_pool`/`claim_appable_node`/`define_deferred`); `OMNISCIENT` sentinel.
  `world.roster.services.heredity` (#2815) — Parent Dominance:
  `derive_lines_for_child`/`derivable_species`/`allowed_trait_options` (#5605: the
  species' colors plus the parents', the one rule every color reader uses).
  `world.societies.houses.almanach.record_public_belief` (#3983) is the one
  writer of `believed_deceased` — a house's staff/service-placed retainer
  **household** (never a `FamilyMembership`) is a societies-side concept
  built alongside it; see `docs/systems/houses.md`'s Almanach de Catenys
  section.
- **Surfaces:** `families/` (+`has_open_positions`/`area_id` filters) +
  `families/:id/tree/` + `families/:id/slots/` REST — the same `FamilyViewSet`
  is also mounted at `/api/character-creation/families/` for CG; (#3003)
  `kin/tree/<character_id>/` (viewer-filtered graph payload for one character;
  since #4210 each node also carries `roster_entry_id`, the sheet route's id,
  beside `sheet_id`; since #4209 both tree payloads carry `house` (the gate
  shape), `realm_name`, and per node `full_name`/`short_name` from
  `houses.services.tree_names_for`, and `family_tree_for` reaches one hop
  past the name to a member's visible parents and children) +
  `kin/relationship/?a=&b=` (viewer-derived relationship
  label); (#4209) the family page `/families/:id`
  (`frontend/src/kinship/pages/FamilyPage.tsx`: gate, description, roll,
  tree, selected person, open seats; linked from the sheet's House row, the
  org house block's `family_id` and the realm hub's `family_id`); CG slot claim
  (draft `claimed_kin_slot/_pool`, `_bind_kinship_node` at finalize; FE
  `KinSlotPicker`; required on the claim path since #5130, ADR-5130: the list's
  `has_open_seat` via `open_seat_family_ids`, each seat's `head_relation` via
  `relations_to` and `houses.services.head_of_family`); CG invented parents
  (name and none paths only since #5130) (`second_parent_species` + draft_data
  names/genders → `_bind_invented_parents` + `_pin_heredity_back_inference` at
  finalize; FE `InventedParentsCard`); parent-aware
  `form-options/:species_id/?draft=` (inherited option groups + `is_required`);
  telnet `sheet/family`; staff admin. (#3003) Character-sheet FE:
  `KinshipPanel` (Kinship tab, `KinTreeGraph` + relationship readout). Seeds:
  cluster `kinship`
- **Consumed by:** #1884 recognition/succession law; #1985 estates (future);
  future child-generation spec (deferred, #2815)
- **Source:** `src/world/roster/models/families.py`, `services/kinship.py`,
  `services/heredity.py`
- **Details:** [kinship.md](kinship.md) · ADR-0097 · ADR-0173

### GM
Game Masters, their trust ladder, tables and tools, story areas and story NPCs. Code in
`src/world/gm/`.

- Main entry points: `cap_for_profile` (what a GM's level allows) and the `gm` telnet command.
- See [gm.md](gm.md) and the [GM roadmap](../roadmap/gm-system.md).

### Beta Reset (#3055 PR 2, PR 3)
Guarded management command that wipes every play-provenance row back to a pristine
CG/authoring-only baseline at the alpha→beta cutover, filtering on the acquisition-
provenance ledger (ADR-0206). Never an admin surface; four independent guards (hardcoded
constant, one-way DB latch, typed confirmation phrase, verified-fresh-backup precheck)
must all pass before `--execute` touches a row; defaults to a dry-run.

- **Models:** `ReleaseLatch` (`released_at`, `released_by` PROTECT AccountDB, `note`)
- **Services:** `world.beta_reset.services.wipe_pristine_world` /
  `preview_pristine_world_wipe` / `mark_released`; `SCOPE_TABLE` is the introspectable
  per-model delete/filter list (wholesale vs provenance-filtered)
- **Cutover policy (PR 3):** `world.beta_reset.cutover.run_beta_cutover` / `plan_cutover`
  (roster characters, reserved original characters and `--carry-over` characters are released
  to Available and progress-reset, then the wipe runs, one transaction);
  `world.beta_reset.progress.reset_character_progress` / `plan_progress_reset`;
  `world.roster.services.activity.is_reserved_against` /
  `end_all_tenures_to_available`; `world.distinctions.services.delete_character_distinction`
- **Commands:** `arx manage beta_reset [--execute --confirm "..." --backup-verified-at ...
  --carry-over <sheet id>]`,
  `arx manage mark_beta_release --released-by <username>`
- **Source:** `src/world/beta_reset/`, `src/world/management/commands/beta_reset.py`,
  `src/world/management/commands/mark_beta_release.py`
- **Details:** [beta_reset.md](beta_reset.md) · ADR-0206 · ADR-0207 · ADR-3055

### Scenes
Where roleplay is recorded: scenes, messages, who may read them, scene actions and consent,
rounds, places, reactions and perception. Code in `src/world/scenes/`.

- Main entry points: `create_scene_in_room`, `finish_scene_full`, `create_action_request` and
  `InteractionQuerySet.visible_to`.
- See [scenes.md](scenes.md). Block, mute and friendship are in
  `src/world/scenes/CLAUDE.md`.

### Stories
Player-driven narrative campaign system with hierarchical structure and task-gated progression.

- **Models:** `Story` (incl. `summary` - player-facing "The Story So Far"; `description` = GM pitch; `owner` = who it belongs to, `StoryOwner`; `scope` = how big it is, `ImpactTier`), `Chapter`, `Episode`, `Transition`, `Beat` (incl. `outcome_key`, denormalised from `BeatCompletion.outcome_key`, #3565), `BeatCompletion` (incl. `outcome_key`), `EpisodeResolution`, `TransitionRequiredOutcome` (incl. `required_outcome_key`, #3565), `StoryProgress`, `GroupStoryProgress`, `GlobalStoryProgress`, `AggregateBeatContribution`, `AssistantGMClaim`, `SessionRequest`, `StoryGMOffer` (directed CHARACTER-owned player→GM offer), `GroupStoryRequest` (covenant-scoped broadcast ask for a GM, #2119 - see below), `StoryNote` (append-only OOC authorial memory, never player-visible), `Era`, `StoryParticipation`, `TrustCategory` (a feedback-rating dimension, not a gate — #3726), `BeatOpponentLine`/`BeatStagedTemplate` (session prep child rows on ENCOUNTER/SITUATION beats, #3425 - see below), `BeatStagedBattle`/`BeatStagedBattleUnit` (a whole pre-staged battle on an ENCOUNTER beat, O2O + child rows, mutually exclusive with `BeatOpponentLine`, #3569 - see below), `StoryScenario` (`story` FK + `template` O2O onto `missions.MissionTemplate`, `related_name="story_scenario"`; the ownership link that makes the mission scenario graph a story beat's body, #3565 - see below and Missions & Living Grid)
- **The scenario graph is a beat's body, not a second option engine (#3565):** a `Beat` (SITUATION or TASK kind) points at a `missions.MissionTemplate` via `required_mission`; when that template is `StoryScenario`-owned, the story's Lead GM authored it under the trust ladder rather than staff. `Transition.mode`/`TransitionMode`/`AmbiguousTransitionError` are retired: routing is fully automatic, the lowest `(order, pk)` eligible outbound transition fires, and `services/routing.py`'s `routing_report`/`RoutingReport` (surfaced as `routing_problems` on the episode payloads and `EpisodeDetailSerializer.routing_ambiguous`, #3563) warns the author tree when two transitions could both be eligible at once, or when a beat/stake outcome has no accepting transition. `Beat.predicate_type` defaults to `OUTCOME_TIER` (was `GM_MARKED`) - a beat resolves from its graph, an encounter, a battle, or a decisive check by default; GM-marked is now the exception, authored only for an out-of-band fact a machine grader cannot see. See stories.md's "StoryScenario" section and Missions & Living Grid below.
- **Session prep + Run Beat (#3425, #3569):** a GM authors `BeatOpponentLine` (creature × count × position hint) on an ENCOUNTER beat, `BeatStagedTemplate` (situation XOR challenge template) on a SITUATION beat, or - mutually exclusive with `BeatOpponentLine` - a whole `BeatStagedBattle` (blueprint/region/name/party side + `BeatStagedBattleUnit` lines) on an ENCOUNTER beat, #3569 - nested read-write on `BeatSerializer`, including the id-based-diff update path for the child lists and an omitted-vs-null convention for the single nested `staged_battle`. `RunBeatAction` (`run_beat`)/`GMListRunnableBeatsAction` (`gm_list_runnable_beats`, `actions/definitions/gm_story.py`) instantiate the authored prep into the GM's live scene in one call: for ENCOUNTER, creates a `CombatEncounter`/spawns opponents, or - when a `BeatStagedBattle` exists - stages a `Battle` from its blueprint instead (`Battle.story_beat=beat`, units spawned by side/place, the running scene's present party enlisted on the declared side, idempotent re-run); for SITUATION, instantiates situations/challenges; and sets `scenes.Scene.running_beat` (the first-class "scene is running this beat" pointer, cleared by `finish_scene_full`). Web: `BeatFormDialog`'s kind-gated repeatable rows (plus an Opponents/Battle toggle for ENCOUNTER, mounting `BattlePrepEditor` in Battle mode) + `GMAdjudicationPanel`'s Run Beat tab ("Start siege" for a staged-battle row, navigates to `/scenes/{battle_scene_id}/battle`). See stories.md's "Session prep"/"Run Beat" sections and scenes.md's "Session prep: Run Beat".
- **Scene clock (#3567; ADR-0264):** `Beat.clock_size` (0 = no clock) authors a countdown that
  `RunBeatAction` opens as a `world.scenes.models.SceneClock` (`scenes` app, keyed by beat, one
  open row per beat) when the beat runs. Filled by two sources - combat round starts
  (`begin_declaration_phase`, `world.combat.services`; battle rounds never call it, so a staged
  battle's own rounds don't tick) and the GM `advance_clock` gesture (`AdvanceClockAction`,
  `actions/definitions/gm_story.py`, telnet `story clock [n]`) - both via `tick_scene_clock`
  (`world.scenes.clock_services`, the sole writer of `SceneClock` rows: also
  `start_scene_clock`/`open_clock_for_beat`/`close_open_clock_for_beat`/`close_scene_clocks`). A
  full clock stamps FILLED and schedules the beat's EXPIRED completion via
  `transaction.on_commit`, lock-then-checked so a later round-pipeline failure can never roll
  back a completion players were already told about. `finish_scene_full` closes every clock
  opened in that scene as SCENE_ENDED (no completion); any other beat completion closes the open
  clock as COMPLETED. Player-visible on every scene viewer as `SceneDetailSerializer.clock`
  (`{size, filled}`, no beat/consequence named) rendered by `SceneClockPips.tsx` on the scene
  header; the GM story rail additionally shows the beat's authored `clock_size` plus an Advance
  control. See stories.md's "Scene clock" (Run Beat section) and scenes.md's "Scene clock".
- **Declared-risk badge (#3433):** `SceneDetailSerializer.declared_risk` - the player-visible
  sibling of the GM-gated `running_beat` field, tier string only (`RenownRisk`, never a beat
  id/name). Precedence: `scene.running_beat.risk` → the active `CombatEncounter.story_beat.risk`
  → the scene's PENDING `DecisiveCheckMarker.beat.risk` → `null`; `RenownRisk.NONE` also renders
  nothing. Web: `SceneHeader.tsx`'s `DeclaredRiskBadge`, beside the "In Combat" badge. See
  scenes.md's "Declared-risk badge" section.
- **Room art backdrop (#3556):** `SceneDetailSerializer.art_url` - the scene room's resolved art
  (`world.locations.services.resolve_area_art`: room thumbnail, then the nearest ancestor area's
  art, #3477 cascade); `null` when nothing designates art anywhere. No new authoring surface.
  Web (render-or-vanish, never a card): `SceneHeader.tsx` as a scrimmed banner behind the title,
  and `TacticalMap.tsx`'s optional `artUrl` prop (wired only from `SceneTacticalMap.tsx`) as a
  dimmed backdrop behind the position-node graph. See scenes.md's "Room art backdrop" section.
- **Authoring backbone enums:** `StoryOwner.UNASSIGNED` (new default), `StoryMaturity` (PITCH/OUTLINE/PLOT — per-node authoring completeness on Story/Chapter/Episode), `BeatKind` (SITUATION/ENCOUNTER/TASK/REQUIREMENT), `ProgressStatus` (ACTIVE/WAITING_FOR_GM/RESTING/COMPLETED on the three Progress models; **not currently exposed to the frontend** — see stories.md follow-ups)
- **`BeatPredicateType.FACTION_STANDING_AT_LEAST` (#1760):** a Beat gates on accumulated `SocietyReputation`/`OrganizationReputation.value` — `Beat.required_society`/`required_organization` (exactly one) + `required_standing`; evaluator `_evaluate_faction_standing_at_least` (`world.stories.services.beats`). Read-side complement to the Stakes Contract Engine's `FACTION` `subject_standing_delta` writer (below)
- **`BeatPredicateType.NPC_REGARD_AT_LEAST` (#3570):** a Beat gates on a named NPC's `NpcRegard` for the character, using `Beat.required_npc_sheet` (the NPC, FK → CharacterSheet, SET_NULL) + `required_standing` (shared with the faction predicate above); evaluator `_evaluate_npc_regard_at_least` reads `NpcRegard` from the NPC's primary persona toward the character's primary persona (missing row = 0, never `NPCStanding.affection` or the relationships affection track). Read-side complement to the Stakes Contract Engine's `NPC_FATE` `npc_regard_delta` writer and the structured-consequence `SHIFT_NPC_REGARD` pool effect (below); GROUP/GLOBAL scopes fall through to UNSATISFIED like the faction sibling (neither is in the ANY-member predicate set)
- **GM↔player visibility contract:** `description`/`consequences` are GM/staff-only; `summary` is player-facing ("The Story So Far"), blanked while node `maturity == PITCH`. Enforced server-side in two places: the three Detail serializers' `to_representation` (via `_gm_text_gate`, default-deny when no request) **and** `serialize_story_log` (per-beat internals gated to privileged roles). No dedicated `pitch` field by design — `description`=GM pitch, `summary`=player recap
- **Reactivity entry points (Phase 3):** `stories.services.reactivity.on_character_level_changed` / `on_achievement_earned` / `on_condition_applied` / `on_condition_expired` / `on_codex_entry_unlocked` / `on_story_advanced`. The general-purpose `on_character_state_changed` also gets called directly (#3570): `world.npc_services.regard.record_npc_regard_event` (after its regard write) and `world.societies.renown.bump_society_reputation`/`bump_organization_reputation` (after a non-zero reputation write), so an `NPC_REGARD_AT_LEAST`/`FACTION_STANDING_AT_LEAST` beat can flip in the same request
- **Key Services:** `evaluate_auto_beats`, `record_gm_marked_outcome`, `record_scenario_outcome` (`world.stories.services.beats`; a scenario run's ending on an OUTCOME_TIER beat, #3565, closes #3560), `record_aggregate_contribution`, `get_eligible_transitions` (`services/transitions.py`), `routing_report` / `routing_reports_for_episodes` (`services/routing.py`, authoring-time dead-end + ambiguity report, #3563), `resolve_episode` (reconciles ProgressStatus on advance; distinguishes routing-block from authoring frontier; routing is now fully automatic, no `chosen_transition` input), `create_character_progress` / `create_group_progress` / `create_global_progress` (reject UNASSIGNED scope), `services.frontier.resolve_frontier` / `set_progress_status`, `services.maturity.promote_episode_maturity`, `services.dashboards.compute_story_status_line`, `catch_up_character_stories` (called from `Character.at_post_puppet`), `services.scenarios.create_scenario_for_beat` (#3565, the write side of `POST /api/beats/{id}/scenario/`)
- **API Endpoints:** `POST /api/episodes/{id}/promote/` (set node maturity; PLOT-gate mirrored in `PromoteEpisodeInputSerializer` → 400 on gate violation), `POST /api/episodes/{id}/resolve/` (fire `resolve_episode`; body `{progress_id?, gm_notes?}` - no `chosen_transition`, #3565, routing is automatic), `POST /api/beats/{id}/scenario/` (GM authors a scenario graph as the beat's body, #3565: creates the `MissionTemplate` + `StoryScenario` row, sets `beat.required_mission`; idempotent), `GET /api/scenes/{id}/scenario/` (#3565, `world.scenes` - the running scenario's node/options for the party, ballots + node for the GM, see stories.md), `POST /api/stories/{id}/assign-to-owner/` (lift a story out of UNASSIGNED; sets owner + creates the matching progress record; 400 if already-assigned or owner↔target invariant violated), `GET /api/stories/gm-queue/` + `GET /api/stories/staff-workload/` (now query-bounded with `assertNumQueries` locks; staff-workload per-GM membership is status-agnostic), plus standard ViewSet CRUD and the existing `log/` / `my-active/` / beat-`mark`/`contribute` / AGM-claim / session-request actions, and append-only `/api/story-notes/`
- **Authoring/run-control UI:** `StoryAuthorPage` (`/stories/author`, and
  `/stories/author/<id>` for the chosen story) carries the run-control surface — `PromoteMaturityButton` (inline PLOT-gate 400), `ScopeAssignDialog`, GM Notes tab (StoryNote), inline `ProgressStateBanner`, Resolve/Mark run-control, nimble +Beat/+Branch quick-add; `BeatFormDialog` exposes kind/advances/risk (risk staff-gated); forms use "Internal GM Description" / "The Story So Far" labels + episode `resting_conclusion`/`is_ending`
- **Integrates with:** scenes (episode content), roster (participants), achievements / conditions / codex / classes (predicate evaluation + reactivity hooks fire from their services), narrative (beat completions and episode resolutions emit NarrativeMessages)
- **Player→GM recruitment loop (#2119):** `GroupStoryRequest` — a covenant officer's open,
  broadcast ask for a GM (PENDING/ACCEPTED/WITHDRAWN; one PENDING per covenant, DB partial-unique
  constraint). Authoring gated by `covenants.CovenantRank.can_request_gm` (new flag, mirrors
  `can_lead_rituals`) via `covenants.services.can_request_gm_for_covenant`. Services
  (`stories.services.tables`): `request_gm_for_covenant`, `claim_group_story_request` (creates the
  GROUP-owned `Story` + `GroupStoryProgress` bound to the claiming GM's table, and seats every
  active `CharacterCovenantRole`'s persona at that table via the existing `gm.services.join_table`
  — no schema change to `GMTableMembership`), `withdraw_group_story_request`. Actions
  (`actions/definitions/gm_stories.py`): `RequestGMForCovenantAction`, `ClaimGroupStoryRequestAction`,
  `WithdrawGroupStoryRequestAction` — REGISTRY backend, reachable from web via the generic
  `POST /actions/characters/<id>/dispatch/` **and** telnet (`covenant request-gm`/
  `withdraw-gm-request`, `gm claim <id>`) — deliberately not a bespoke DRF `@action` (the gap that
  left `StoryGMOffer` telnet-less). Read-only `GroupStoryRequestViewSet`
  (`/api/group-story-requests/`; staff see all, any GM sees the PENDING queue + their own claims,
  others see only their own covenants' requests). `GMQueueView`/`GMDashboardView` gain
  `open_group_requests` (visible to any GM, not scoped to existing tables/stories).
- **Source:** `src/world/stories/`
- **Details:** [stories.md](stories.md)

### Stakes Contract Engine (#1770 PR1-4; web editor + GM-pick retirement #3561)
GM-authored, player-visible "what's actually at risk" contract backing a story
`Beat`'s risk declaration — named stakes with WIN/LOSS/WITHDRAWAL branches, banded
by designer-tunable calibration rows, priced for the actual party at scene-start
lock (activation wired at every commit surface, PR4), read by the Legend award,
resolved per-stake at beat completion (machine grading; a named branch is chosen
by the completing beat's authored `outcome_key`, never a runtime GM pick - #3561,
ADR-0259), and paying authored win-reward lines through an anti-farming activation
gate (PR3). ADR-0067. The full contract is now editable from the story author
page (`StakesPanel` on the beat, #3561) - see the "Web editor + GM-pick
retirement" entry below.

- **Models:** `RiskCalibration` (per-tier severity floor/ceiling + `max_fuse_hops`
  chain-rule bound; `reward_floor`/`reward_ceiling` band the WIN reward total —
  PR3, ceiling 0 = unconfigured), `StakeTemplate`
  (menu-first catalog, `min_risk`/`max_risk` band), `Stake` (beat FK
  `related_name="stakes"`; typed subject FKs incl. `subject_asset` (#3561, →
  `assets.NPCAsset`) + `subject_label`; `player_summary`),
  `StakeResolution` (stake FK `related_name="resolutions"`; `column`
  WIN/LOSS/WITHDRAWAL; `outcome_key` (#1760 — designer slug naming a branch
  within `column`'s polarity, blank = plain default; unique
  `(stake, column, outcome_key)`); `consequence_pool`; `escalates_to_risk`;
  PR2 writer payloads `forfeits_subject_item` / `subject_standing_delta`
  (dispatch by `subject_kind` — `NPC_FATE` writes `NPCStanding`, `FACTION`
  writes `SocietyReputation`/`OrganizationReputation`, #1760) /
  `sets_subject_lifecycle` — pillar-12 validated; `machine_match_lifecycle_state`
  (#1760 — generalizes the old NPC-vitals DEAD-only override to the full
  `LifecycleState` ladder; a match wins over the beat-derived column, even
  crossing WIN/LOSS polarity); `npc_regard_delta` (#2039 writer, exposed on the
  serializer #3561) and `transitions_subject_asset` (#3561 writer, `ASSET`-only,
  transitions `subject_asset` to COMPROMISED/LOST/DISMISSED)), `StakeRewardLine`
  (PR3; ITEM/CLUE/CODEX sinks added #3566; resolution FK
  `related_name="reward_lines"`; `sink` MONEY/RESONANCE/ITEM/CLUE/CODEX;
  `amount` per-participant money-equivalent scalar (pinned to
  `item_template.value` for ITEM); `resonance`/`item_template` (PROTECT)/
  `clue` (PROTECT)/`codex_entry` (PROTECT) each required iff `sink` matches),
  `StakeContractActivation`
  (lock + audit row; partial-unique open-per-beat; `effective_risk`),
  `StakeOutcome` (PR2 per-stake resolution audit/routing row; exactly one per
  stake; `method` is always MACHINE since #3561 retired `GM_PICK`);
  `Beat.target_level`; `TransitionRequiredOutcome.stake` +
  `required_stake_column` (PR2 stake-level transition routing, authorable via
  `TransitionFormDialog`'s stake-column routing mode, #3561).
- **Enums:** `StakeSeverity` (SETBACK…REMOVAL, 1-5), `StakeSubjectKind` (incl.
  `ASSET`, #3561), `StakeResolutionColumn`, `StakeOutcomeMethod` (`MACHINE` only
  since #3561 retired `GM_PICK`), `StakeRewardSink` (MONEY/RESONANCE/ITEM/CLUE/
  CODEX, #3566 added the last three - no Legend sink; Legend stays automatic),
  `RISK_LADDER`, `DEFAULT_RISK_CALIBRATIONS`.
- **Key Services (`world.stories.services.stakes`):** `compute_effective_risk`
  (party-level-vs-target-level curve, `LEVELS_PER_TIER=2`, bounded +1 under-level
  upgrade), `validate_stakes_readiness` (severity bands + WIN reward band (PR3)
  + jeopardy-reachability fuse walk over the failure cascade — PITCH episodes
  never count),
  `activate_stakes_contract` (idempotent lock; unready → effective `NONE`),
  `effective_risk_for_beat` (read seam consumed by `_legend_award`),
  `resolve_open_activation` (wired into the beat-completion tail).
- **Key Services (`world.stories.services.stake_resolution`, PR2; branch
  selection reworked #3561):** `resolve_stakes_for_completion` (completion-tail
  machine grading; NPC-vitals DEAD → LOSS override; `outcome_key`-matched named
  branch selection, #3561; withdrawal and revoked-consent branch firing both
  record the empty outcome when unauthored, Decision 2 #3561; idempotent audit
  rows), `_branch_for_column` (#3561 - the shared branch picker: lifecycle
  match, then `outcome_key` match, then plain default, then first authored),
  `stake_resolution_payload_problems` + `sheet_is_player_held` (pillar-12
  no-fiat validation; #3561 added the `transitions_subject_asset`-requires-ASSET
  check), `_apply_stake_rewards` (PR3 - WIN payout per line x
  participant, gated on a ready effective-risk-bearing activation; each
  line x participant delivery individually try/excepted since #3566 so one
  failure doesn't stop the rest; sinks: `currency.deliver_mission_money`,
  `magic.grant_resonance` with `GainSource.STAKE_REWARD`,
  `items.narrative_grants.grant_touchstone_item_to_character` (#3566),
  `clues.grant_clue_target` (#3566), `codex.grant_codex_entry` (#3566);
  deliberately NOT the missions deed router). CLUE/CODEX delivery
  (`_deliver_knowledge_reward_line`) skips an NPC participant with no
  `roster_entry_or_none` while MONEY/RESONANCE/ITEM still pay that
  participant (#3566).
  `resolve_stake_by_gm_pick` and `POST /api/stakes/{id}/resolve/` are removed
  (#3561, ADR-0259). Cross-app writers: `items.forfeit_item_instance`
  (soft-forfeit), `npc_services.adjust_npc_affection`,
  `roster.set_lifecycle_state`, `assets.transition_asset_status` (#3561);
  `vitals._mark_dead` now propagates
  `LifecycleState.DEAD` to the roster lifecycle.
- **Opt-in surfaces (PR4):** `check_stake_boundaries`
  (`world.stories.services.boundaries` — real hard-line/treasured-subject
  registry since #1771, see [Boundaries](#boundaries) below;
  `StakeBoundaryReport` in `world.stories.types`; `blocked_reason_private` is
  staff-only, ADR-0033); `stakes_summary_for_beat` +
  `StakesSummarySerializer`/`StakeSummarySerializer` (pillar 9 — branch contents
  never serialized; `StakeSummarySerializer.reward_kinds`, #3566, is the one
  exception in spirit only - sorted/deduped payout *category* labels
  (`REWARD_KIND_BY_SINK`: money/resonance/item/knowledge, CLUE and CODEX both
  read as "knowledge"), never an amount or a target); `GET
  /api/beats/{id}/stakes-summary/`; `GET
  /api/scenes/{id}/stakes-summary/` (#3561 - the scene-scoped sibling, since a
  player never receives the running beat's id from any scene payload; delegates
  to the same builder); `combat_stakes` on
  both consent-prompt serializers (`world.scenes.action_serializers`) rendered
  by `ConsentPrompt`; activation wired at `create_pvp_duel`/`create_lethal_duel`/
  `seed_or_feed_encounter_from_cast` (via `combat.beat_wiring.
  activate_stakes_for_scene` + `staked_unsatisfied_beats_for_scene`), at
  `issue_mission` (via `missions.services.beat.activate_stakes_for_instance`), at the first
  act of anyone on a mission run (`activate_stakes_for_party`, before the result, #5780),
  and via the `declare_stakes` GM action (freeform scenes);
  `missions.MissionRiskAcknowledgement` + `MISSION_RISK_ACK_TIER` gate with the
  two-phase `acknowledge_risk` opt-in inside `npc_resolve`
  (`MissionRiskUnacknowledgedError`); `InteractionOfferSerializer.risk_tier`
  pre-accept surfacing. NPC mission offers now carry the opt-in themselves
  (#1780): `MissionOfferDetails.source_beat` (staff-authored, exposed on
  `MissionOfferDetailsSerializer`) copies onto `MissionInstance.source_beat` at
  `issue_mission`, so the risk gate also fires — and surfaces the linked
  beat's `player_summary` stake lines — whenever that beat is staked
  (`risk != NONE`), independent of the template's own `risk_tier`; ADR-0085
  puts the FK on `MissionOfferDetails`, not the unified `NPCServiceOffer`.
  `MissionOfferDetails.target_project` (#2045) copies onto
  `MissionInstance.target_project` at `issue_mission` — same instance-binding
  shape as `source_beat`. A PROJECT reward sink (`DeedRewardSink.PROJECT`)
  routes through `apply_deed_rewards` → `add_contribution(kind=MISSION)` →
  `maybe_complete_immediately`. Loud refusal at issuance when PROJECT lines
  exist but no project is bound; soft-skip-with-notice at payout when the
  project is non-ACTIVE or null. ADR-0103.
  GM-tier mission assignment (#2048): `gm_assign_mission` creates a
  `MissionInstance` with `source_beat` set (direct drop, no accept gate).
  `Beat.required_mission` is wired as the beat's authoring pointer
  (writable on `BeatSerializer`). Stakes arm lazily on the player's first
  beat action (engagement-armed stakes), not at assignment time.
  `BeatViewSet.assign_mission` action (`POST /api/beats/{id}/assign-mission/`,
  `CanAssignMissionToBeat` — Lead GM or staff). ADR-0104.
- **Web editor + GM-pick retirement (#3561, ADR-0259):** `StakesPanel` mounted
  under the beat in `StoryAuthorTree` (collapsible) and `BeatFormDialog` (edit
  mode) - `StakeRow` (template, `SubjectRefFields` subject picker with a new
  ASSET case), `BranchColumns` (WIN/LOSS/WITHDRAWAL, per-subject-kind writer
  fields), `RewardLinesEditor`, `ReadinessStrip`. Every write goes through the
  existing CRUD viewsets - no new write endpoint. `TransitionFormDialog`'s
  `AddRoutingRow` gained a stake-column routing mode (writes
  `TransitionRequiredOutcome.stake`/`required_stake_column`). `GMStoryRail`
  gained a Stakes section (`rail_services._serialize_stakes`/
  `_serialize_activation`) showing each stake's outcome once fired plus the
  activation strip. `SceneHeader`'s declared-risk badge is now a toggle opening
  a "What is wagered" panel reading the scene stakes-summary endpoint above.
  `NPCAssetViewSet`'s search (`?name=`) backs the ASSET subject picker, widened
  for a non-staff GM to their own assets plus assets promoted within a story
  they lead (never every player's assets). Readiness gained two problems for
  named-branch authoring gaps: a column with a named branch but no default,
  and a named key the beat's scenario doesn't declare.
- **Three-concepts disambiguation:** `Beat.risk`+contract (stakes/reward) is
  distinct from `combat.RiskLevel` (cast-pull acknowledgement gate) and
  `combat.StakesLevel` (GM access scope) — see stakes.md.
- **Integrates with:** stories (`Beat.risk`/`target_level`, `Transition` fuse
  walk + stake-level routing), societies (`RISK_LEGEND_AWARDS`), mechanics
  (`_legend_award` scaling), checks (`Consequence.character_loss` reachability
  test; branch pools via the shared `_fire_pool_with_context`), combat
  (FLED/ABANDONED withdrawal wire + PR4 activation seams), items /
  npc_services / roster / assets (writers - `assets.transition_asset_status`,
  #3561), currency / magic (PR3 win-reward sinks),
  scenes / missions / actions (PR4 opt-in surfaces; #3561 adds the GM rail
  Stakes section + scene stakes-summary)
- **Source:** `src/world/stories/` (models/services/serializers/views — search `#1770`)
- **Details:** [stakes.md](stakes.md)

### Custody & Cross-GM Clearance (#2001)
GM-authorable protection guarding a story's load-bearing assets (NPCs, items, factions,
locations, custom subjects — `StoryProtectedSubject`, replaces the NPC-only
`StoryNPCDependency`) from being appeared-with/harmed/removed by actors at *other*
tables, absent an active `CustodyClearance` at sufficient scope (APPEAR < HARM <
REMOVE). One seam (`check_subject_custody`) gates every enforcement point: the NPC
death guard, stake authoring, `StakeResolution` writer fire-time recheck, and
`add_opponent` spawning. Clearance requests may name the protection by pk or (the only
self-serviceable path when the requester doesn't know the pk — see ADR-0099) by
`subject_kind` + typed identity ref, fanning out across every story independently
protecting that identity. Grant/deny is the protecting story's Lead GM only (no staff
bypass); a denied or stale request escalates to staff. Story-declared narrative
structure — distinct from `world.boundaries` (player-declared emotional safety, see
below); ADR-0098.
- **Key Models:** `StoryProtectedSubject`, `CustodyClearance`
- **Key Services (`world.stories.services.custody` / `custody_clearance`):**
  `check_subject_custody`, `is_death_prevented_by_story`, `request_clearance`,
  `grant_clearance`/`deny_clearance`, `escalate_clearance`, `resolve_escalation`,
  `revoke_clearance`, `matching_active_protected_subjects`
- **API:** `/api/protected-subjects/` (owner/lead-GM CRUD, soft-deactivate `DELETE`),
  `/api/custody-clearances/` (list/create + `grant`/`deny`/`escalate`/`resolve`/`revoke`
  actions)
- **Telnet:** `story protect`, `story clearance` (`src/commands/story.py`)
- **Frontend:** `ProtectedSubjectsPanel` (StoryAuthorPage tab), `ClearanceInbox`
  (GMQueuePage section) — `frontend/src/stories/components/`
- **Integrates with:** stakes (custody gates on `StakeSerializer`/`StakeResolution`
  writers), boundaries (shared `_subject_identity` matching, separate axis), combat
  (`add_opponent` APPEAR gate), GM (`GMProfile`/`GMTable.gm` custodian identity)
- **Source:** `src/world/stories/` (search `#2001`)
- **Details:** [custody.md](custody.md)

### Boundaries
Player-private content-boundary registry backing `check_stake_boundaries` (#1771):
hard lines (auto-blocked `ContentTheme` matches, always private) and treasured
subjects (specific entities requiring an explicit pre-scene sign-off), plus a
consent-style sharing layer, a scene "lines & veils" aggregate, and a privacy-safe
GM availability read. ADR-0086 (extends ADR-0024, ADR-0033).

- **Models:** `ContentTheme` (NaturalKey on `key`, staff-authored),
  `PlayerBoundary` (owner `PlayerData`; `kind` HARD_LINE/ADVISORY; `theme` FK,
  `PROTECT`; `detail`; + `VisibilityMixin`), `TreasuredSubject` (owner
  `RosterTenure`; `subject_kind`; typed subject FKs mirroring `Stake` —
  `character_sheets.CharacterSheet` / `items.ItemInstance` / `societies.Society` /
  `societies.Organization`, all `SET_NULL`; `subject_label`; + `VisibilityMixin`).
  Stories-side: `StakeTemplate.content_themes` (M2M → `ContentTheme`),
  `TreasuredSignoff` (beat/player_data/treasured_subject FKs; `active` property).
- **Enums:** `BoundaryKind` (HARD_LINE/ADVISORY), `TreasuredSubjectKind` (mirrors
  `StakeSubjectKind` values verbatim, no `stories` import — ADR-0010).
- **Two matching mechanisms:** hard lines are a coarse `ContentTheme` intersection
  (player hard-line ∩ `StakeTemplate.content_themes` blocks the whole contract);
  treasured subjects are a fine specific-entity identity match
  (`_subject_identity`, shared by the enforcement check and the withdrawal
  override) requiring a `TreasuredSignoff`, not a block.
- **Key Services (`world.boundaries.services`):** `scene_lines_and_veils(scene,
  viewer_tenure) -> SceneLinesAndVeils` — anonymized, hard-line-free scene
  aggregate (`world.boundaries.types`: `SharedAdvisoryBoundary`,
  `SharedTreasuredSubject`, `SceneLinesAndVeils`).
- **Key Services (`world.stories.services.boundaries`, per ADR-0010 dependency
  direction — `boundaries` never imports `stories`):** `check_stake_boundaries`
  (real registry since #1771, unchanged contract), `grant_treasured_signoff`,
  `withdraw_treasured_signoff`, `stake_availability(beat, character_sheets) ->
  StakeAvailability` (`world.stories.types`: `available`/`blocked`/
  `needs_signoff` counts only). Resolution override:
  `resolve_stakes_for_completion` routes a withdrawn treasured stake to
  `StakeResolutionColumn.WITHDRAWAL` at ordinary completion (siblings unaffected).
- **API:** `/api/boundaries/` — `content-themes` (read-only), `player-boundaries`,
  `treasured-subjects` (owner-scoped `ModelViewSet`s, no staff carve-out),
  `scenes/{id}/lines-and-veils/`; `/api/treasured-signoffs/` +
  `/api/beats/{id}/stake-availability/` (mounted on the stories router, same
  dependency-direction reason).
- **Frontend:** `frontend/src/boundaries/` — `BoundariesPage`
  (`/profile/boundaries`, a Profile tab): boundary authoring, treasured-subject
  flagging, pre-scene sign-off; `SceneLinesAndVeilsCard` on `SceneDetailPage`.
- **Privacy invariant (ADR-0033/ADR-0086):** hard-line `theme`/`detail` and
  `blocked_reason_private` never reach a player- or GM-facing surface —
  structurally (owner-scoped querysets, hard-line-only-ever-excluded queries,
  counts-only value objects), not by convention.
- **Seed data:** `world.boundaries.factories.make_default_content_themes()` — a
  small starter `ContentTheme` set (child endangerment, suicide/self-harm, sexual
  violence, torture); not yet wired into a `world/seeds/clusters.py` cluster.
- **Integrates with:** stories (stakes contract enforcement + resolution), consent
  (`VisibilityMixin` reuse), roster (`RosterTenure` ownership), character_sheets /
  items / societies (typed subject FKs), scenes (`persona_handler` participant
  resolution for the lines-&-veils aggregate).
- **Source:** `src/world/boundaries/`; enforcement/sign-off/availability in
  `src/world/stories/services/boundaries.py`
- **Details:** [boundaries.md](boundaries.md)

### Narrative
General-purpose IC message delivery — GM/Staff/automated messages to characters. Used by stories for beat and episode-resolution informs; also available for atmosphere, visions, happenstance.

- **Models:** `NarrativeMessage` (body, ooc_note, category, sender_account, optional related_story / related_beat_completion / related_episode_resolution FKs), `NarrativeMessageDelivery` (message + recipient_character_sheet, delivered_at, acknowledged_at), `AmbientEmoteLine` (authored prose + weight/cooldown/fire-chance), `AmbientEmoteCondition` (0+ leaf conditions per line, AND/OR-composed)
- **Categories:** STORY, ATMOSPHERE, VISIONS, HAPPENSTANCE, SYSTEM, COVENANT, RENOWN,
  WEATHER (weather tick emits),
  ABILITY (access-change notifications — gained/lost techniques or capabilities; also used
  by `announce_achievement` for first-ever Discovery ceremonies on discoverable content)
- **Key Services:**
  - `send_narrative_message(recipients, body, category, ...)` — atomic create + fan-out + real-time push to puppeted recipients via `character.msg()` with the `|R[NARRATIVE]|n` color tag (a VISIONS message gets `|G[VISION]|n`, #3779) and `{"type": "narrative", "category": ...}` on the frame, then a `story_messages_changed` frame on commit, on which the web client reads the list and unread numbers again; offline recipients stay queued
  - `deliver_queued_messages(sheet)` — drains queued deliveries at login (called from `at_post_puppet` via stories login service)
- **Pattern:** One message fans out to many recipients via NarrativeMessageDelivery rows (e.g., GM sends covenant message to 5 of 8 members — one message, five delivery rows). Messages are immutable; delivery rows track per-recipient state.
- **API Endpoints:** `GET /api/narrative/my-messages/?character_sheet=<id>` (required; a character the requester can act as, `PlaysCatalogSheet`; paginated, filterable by category / related_story / acknowledged), `POST /api/narrative/deliveries/{id}/acknowledge/`
- **Integrates with:** stories (beat completions + episode resolutions emit messages via `stories.services.narrative`), character_sheets (recipient), accounts (sender)
- **Ambient room reactions (#2471 v2):** `AmbientEmoteLine` (authored prose + weight/cooldown/
  fire-chance) + `AmbientEmoteCondition` (0+ leaf conditions per line, AND/OR-composed) — species/
  resonance-threshold/distinction/fame-tier/legend-deed conditions compile (`world.narrative.ambient_content
  .compile_line_filter`) to real Trigger-system filter conditions, extending the DSL's existing
  method-dispatch pattern (`Character.has_property`/`has_capability`/`shares_covenant_with`) with
  four methods (`has_resonance_at_least`/`has_public_distinction`/`fame_tier_at_least`/
  `has_legend_deeds`). The `LEGEND_DEED` condition (#2523) gates on the entering persona having
  common-knowledge, non-secret deeds (via `Persona.legend_murmur` handler, cached). Lines with
  `{name}`/`{deeds}` placeholders in their body are dynamically templated from the entering
  persona's display name and deed titles (`_render_body`); static lines pass through unchanged,
  and a line whose slot cannot be filled is not sent (#5422). `entry_line_problem(text)` refuses
  any other word in braces. One delivery path, `send_entry_text(EntryText, character, room, *, wait_keys)`
  (`narrative/types.py` holds `EntryText`), serves room and area lines and a Mage Scar's text
  (`MagicalAlterationTemplate.entry_line`/`own_entry_line`, #5422), which
  `deliver_scar_lines(character, room)` sends from `Character.at_post_move`. Every entry line waits
  in the room it fired in: `Room.line_cooldowns` (`narrative/line_cooldowns.py`, `LineCooldowns`,
  `line_key`, `scar_line_key`, `scar_bearer_key`), in memory only, the cooldown mechanism for
  lines (PR #5505).
  Dispatched via the existing Flows/Triggers `MOVED` event: at grid-bundle import
  (`core_management.grid_import._install_ambient_triggers`), lines are grouped by their compiled,
  identical condition set, and each distinct group gets one DERIVED `TriggerDefinition`/
  `FlowDefinition`/`Trigger` (not authored directly, not a fixed config singleton — computed from
  content, like `RegionWeatherState`). `deliver_ambient_group` only picks among an
  already-matched group's own lines (weighted + cooldown + fire-chance); it never re-decides
  whether a condition matched. Supersedes `world.societies.fame_reactions` (#881, retired).
- **Ambient room texture (#2988):** `AmbientEmit` (periodic room-*linger* flavor — fires
  while occupants remain, unlike entry-triggered `AmbientEmoteLine`; text-only, no NPC/
  encounter spawning). One model serves both roaming flavor and risk telegraphing — the only
  difference is whether `gate_stat_key` is set (a `StatKey` gate against
  `world.locations.services.effective_value`, single axis per row, mirrors `WeatherType`'s
  `min`/`max_temperature` shape). Plain nullable `area`/`room_profile` scope (not a
  `DiscriminatorMixin` pair — most rows are scope-free); selection
  (`world.narrative.ambient_texture.select_ambient_emit`) picks the most-specific non-empty
  scope pool (room > area > generic), filters season/phase flags (`WeatherEmit`'s exact
  shape) + cooldown + the state gate, then weighted-picks
  (`checks.outcome_utils.select_weighted`). Driver
  `roll_and_echo_ambient_texture` rides the `game_clock` scheduler exactly like
  `roll_and_echo_weather` (shared phase-transition guard,
  `game_clock.task_registry.phase_transitioned_since_last_run`); delivery audience is derived
  from **live sessions** (`evennia.SESSION_HANDLER`), never a grid-wide room scan. Delivered
  via `send_narrative_message` under `NarrativeCategory.ATMOSPHERE` (never `message_location`
  — this is a systemic emit, not actor-driven scene text). Content round-trip splits by scope
  like `AmbientEmoteLine`/`WeatherEmit`: room/area-scoped rows are meant to ride the
  grid-import bundle (not yet wired — admin-authored only today); scope-free gated-pool rows
  ride `content_export.py`'s natural-key round trip (`CONTENT_MODELS` entry
  `narrative.ambientemit`, filtered to `area`/`room_profile` both null via `EXPORT_FILTERS`).
  Risk telegraphing (a "seedy district can spawn pickpockets" read) is text-only here — actual
  encounter/NPC spawning off the gate is #2378's job, a later consumer of the same substrate.
- **Source:** `src/world/narrative/`

### Achievements
Cross-cutting meta-engagement layer: hidden milestones characters earn across every game system,
plus the shared access-change announcement surface that fires discovery ceremonies when a character
gains a discoverable content item for the first time.

- **Models:** `StatDefinition` (normalized stat key — dot-separated, e.g.
  `"relationships.total_established"`; `CONTENT_MODELS` since #2698), `StatTracker` (per-character integer counter),
  `Achievement` (staff-authored; `hidden` default True, `notification_level`, chained via
  `prerequisite` self-FK, `is_active`; natural key `slug`; `CONTENT_MODELS` since #2832),
  `AchievementStatRequirement` (stat threshold comparison per
  achievement; composite natural key `(achievement, stat, threshold, comparison)`; `CONTENT_MODELS` since #2832;
  renamed from `AchievementRequirement` by #2906's Task 3, disambiguating it from
  `progression.AchievementRequirement`),
  `Discovery` (OneToOne → `Achievement`; records first-ever earner timestamp plus a required
  `discovered_by_tenure` FK → `roster.RosterTenure` (`on_delete=PROTECT`) +
  `shared_with_tenures` M2M for simultaneous co-discoverers, anchoring the
  discovery to the (player-as-this-character) join object — a sheet with no player tenure is
  structurally incapable of claiming a first-ever slot, #3055),
  `CharacterAchievement` (earned record; required `earned_by_tenure` FK →
  `roster.RosterTenure` (`on_delete=PROTECT`, #3055) — stamped from the earning sheet's
  current tenure inside `grant_achievement`, giving every co-earner of a party grant their
  own individually durable (player, character) pairing, not just the primary `Discovery`
  slot's discoverer. No `discovery` FK exists — removed #3055 as a redundant parallel
  mechanism (credit died with the character, couldn't distinguish primary/shared);
  `is_discoverer()` derives discoverer status by comparing `earned_by_tenure` against the
  achievement's `Discovery.discovered_by_tenure`/`shared_with_tenures`),
  `RewardDefinition` (TITLE / BONUS / COSMETIC / PRESTIGE / DISTINCTION reward catalog;
  `distinction` nullable FK → `distinctions.Distinction`, mirrors `modifier_target`, #2037;
  natural key `key`; `CONTENT_MODELS` since #2832),
  `AchievementReward` (per-achievement reward with optional `reward_value` amount, or an
  explicit rank for DISTINCTION; composite natural key `(achievement, reward)`; `CONTENT_MODELS` since #2832),
  `PersonaTitle` (earned display-only title record on a `Persona`, not the character sheet,
  #3466; exactly one of `reward` (TITLE `RewardDefinition`) or `legend_entry`
  (`societies.LegendEntry`) is set — see `maybe_grant_deed_title`),
  `ConditionStatRule` (bridge: condition event type → stat increment; composite natural key
  `(stat, condition, event_type)`; `CONTENT_MODELS` since #2832),
  **`DiscoverableContent`** (abstract base — adds nullable `discovery_achievement` FK to any
  content model whose instances can be discovered for the first time; inherited by `Technique`,
  `CovenantRole`, and `CodexEntry`; null = not discoverable; see ADR-0061)
- **Enums:** `NotificationLevel` (PERSONAL / ROOM / GAMEWIDE), `ComparisonType` (GTE / EQ / LTE),
  `RewardType` (TITLE / BONUS / COSMETIC / PRESTIGE / DISTINCTION), `ConditionEventType` (GAINED),
  `AccessChangeSource` (ASSUMED_ALTERNATE_SELF / REVERTED_ALTERNATE_SELF /
  COVENANT_ROLE_ENGAGED / COVENANT_ROLE_DISENGAGED / CHARACTER_CREATION / PATH_ADVANCEMENT /
  GIFT_ACQUISITION / TECHNIQUE_GRANT / ACADEMY_TRAINING / CODEX_LEARNING)
- **Handlers:** `character_sheet.stats` (`StatHandler`) — `get(stat_def) -> int`,
  `increment(stat_def, n, *, check_achievements=True) -> int` (atomic F() expression; checks
  requirement thresholds after increment unless `check_achievements=False`, used by the batch
  seam below, #3075)
- **Key Services (`world/achievements/services.py`):** `grant_achievement(achievement,
  sheets) -> AchievementGrantResult` (`world/achievements/types.py` — frozen dataclass with
  `character_achievements: list[CharacterAchievement]` and `created_discovery: Discovery |
  None`, the latter non-None only when this call minted the achievement's Discovery row, the
  "first-ever" ceremony signal `execute_ceremony_beat` reads). Drops any sheet that fails
  `can_earn_achievements`, returning an empty result and creating no Discovery if none
  remain; for a first-ever grant, the Discovery's `discovered_by_tenure` is the *first*
  eligible sheet in the list — the triggering sheet for party grants; the remaining eligible
  sheets' tenures land in `Discovery.shared_with_tenures` as simultaneous shared credit;
  co-earners still get `CharacterAchievement` rows but no second Discovery, #3055; every
  earner's own `CharacterAchievement.earned_by_tenure` is stamped from that sheet's own
  current tenure, #3055),
  `can_earn_achievements(character_sheet) -> bool` (current, non-staff `RosterTenure`; #3024,
  ADR-0202), `apply_achievement_rewards(sheet, achievement)`,
  `get_stat(sheet, stat_def) -> int`, `increment_stat(sheet, stat_def, n) -> int`,
  `increment_stat_for_group(sheets, stat_def, n=1) -> None` (#3075, batch stat-check seam below)
- **Discoverers are named by face (#5403):** `grant_achievement` records the face each
  discoverer wore in `Discovery.discoverer_faces`, and `discoverer_names` reads those names
  (an older row with none falls back to the tenures' character names).
- **Display rule (#3063):** `DiscoverySerializer.shared` (`world/achievements/serializers.py`)
  is `True` iff `shared_with_tenures` is non-empty — the primary `discovered_by_tenure` FK is
  pure bookkeeping in the group case (it has to point somewhere) and must never be read as a
  display privilege; every co-discoverer displays symmetrically as "shared". **A group grant
  must be ONE `grant_achievement(achievement, sheets)` call, never a per-sheet loop** — looping
  `grant_achievement`/`execute_ceremony_beat` once per participant lets the first iteration's
  call claim the sole `Discovery` row before the others run, so co-participants earn the
  `CharacterAchievement` but never land in `shared_with_tenures`. `fire_combo_discovery`
  (`world/combat/combo_discovery.py`) is the reference implementation: it grants the whole combo
  participant group in one call rather than routing through the single-sheet
  `execute_ceremony_beat` helper (see that module's docstring).
- **Batch stat-check seam (#3075):** `increment_stat_for_group(sheets, stat, amount=1)`
  increments every sheet's tracker with the per-sheet achievement check deferred
  (`StatHandler.increment(..., check_achievements=False)`), then runs ONE group evaluation
  (`_check_achievements_for_group`, the same evaluator `_check_achievements` delegates into for
  the single-sheet case) — per candidate achievement, the crossing set is every sheet (caller
  order) that meets the requirements now and doesn't already hold it, and `grant_achievement` is
  called once per achievement with that set, so the first crossing sheet takes the primary
  Discovery slot and the rest share it. A sheet that doesn't cross this increment earns the
  achievement solo, non-shared, later. Wired callers: combat encounter completion
  (`world/combat/services/::_increment_completion_counters`, bucketed by outcome via
  `world/combat/achievement_counters.py::increment_combat_counter_for_group`) and relationship
  reciprocation (`world/relationships/services.py::create_first_impression`).
- **Access-change + discovery surface (`world/achievements/discovery.py` — ADR-0061):**
  - `announce_access_change(character_sheet, *, gained, lost, source)` — sends an ABILITY
    `NarrativeMessage` to the character listing what techniques/capabilities changed, then for
    each gained item with a non-null `discovery_achievement` FK fires `grant_achievement` and
    `announce_achievement`. Source-agnostic: callers never branch on covenant vs. form vs. CG.
    Gated by two eligibility checks before the per-item loop: (1) the same `can_earn_achievements`
    predicate `grant_achievement` enforces globally (#3024, ADR-0202), checked again here only to
    skip the ceremony (not the plain gained/lost message) early; (2) content reachable through a
    CG catalog table is excluded regardless of route (`_cg_catalog_exclusions`, #2899). Gate (2)
    remains local to this function by design; gate (1) is inherited by every `grant_achievement`
    caller, including paths outside this function such as `execute_ceremony_beat`; see
    `world/achievements/CLAUDE.md`.
  - `announce_achievement(earners, *, is_first, first_body, personal_body, category)` —
    gamewide to all active player sheets when `is_first` (first-ever Discovery); otherwise
    personal to the earner list.
- **Wired callers of `announce_access_change`:** `world/forms/services.py` (assume/revert
  alternate self), `world/covenants/services.py` (engage/disengage covenant role, via
  `_announce_capability_diff`), `world/character_creation/services.py` (CG starter-catalog
  Gift/Technique grant), `world/magic/services/technique_acquisition.py` (`learn_technique`),
  `world/magic/services/path_magic.py` (`grant_path_magic`), `world/codex/services.py`
  (`grant_codex_entry`, #2899)
- **API Endpoints:**
  - `GET /api/achievements/persona-titles/?persona=<id>` — a persona's earned titles, newest
    first; `persona` is required (400 if absent), #3466
- **Integrates with:** magic (`Technique` inherits `DiscoverableContent`; `discovery_achievement`
  FK), covenants (`CovenantRole` inherits `DiscoverableContent`), codex (`CodexEntry` inherits
  `DiscoverableContent`; `codex.entries_learned` stat, #2899), narrative
  (`send_narrative_message` with ABILITY category), roster (`active_player_character_sheets()`
  for gamewide first-ever recipient selection), mechanics (BONUS reward → `CharacterModifier`),
  societies (PRESTIGE reward → `award_deed_prestige`), distinctions (DISTINCTION reward →
  `grant_distinction(origin=ACHIEVEMENT_AUTO_GRANT)`, #2037), conditions (`ConditionStatRule`
  bridge), stories (reactivity hook `on_achievement_earned`)
- **Source:** `src/world/achievements/`
- **Glossary:** `src/world/achievements/AGENT_GLOSSARY.md`

### Tasking (covert orgs & spy networks)
The dual-fulfillment job primitive (#2820, all 5 phases): an org issues a discrete,
deadline-bearing `OrgTask` against an authored template; an NPC agent resolves it
offscreen as a double check (handler dispatch margin × agent tradecraft roll) with
outcome-tier payout routes, or a PC runs the template's linked mission into the
same routes. Spy networks, tax runs, crime jobs, and military actions are
consumers, not systems.

- **Models:** `TaskTemplate` (check + duration + `target_kind` + nullable
  `mission_template`/`consequence_pool`), `TaskOutcomeRoute` (per
  `traits.CheckOutcome` tier: money, clue-pool draw, report template; fail closed;
  nullable `collection_success_level` — set = this route lands the issuing org's
  `currency.collect_org_income` graded at that level via `success_level_override`,
  with the handler as collector; null = no collection, #696 item 2), `OrgTask`
  (status lifecycle, `DiscriminatorMixin` target, nullable `derived_difficulty`:
  the steward-set target every roll on the task uses via `task_difficulty`, #696
  gap 8), `TaskFulfillment`
  (`npc_asset` XOR `mission_instance`, stored dispatch check, report),
  `ListenerPost` (buzz meter on a LISTENER `NPCAssignment` + hidden counterplay
  state), `ListenerHarvest` (caught Secret XOR planted red herring)
- **Services:** `create_task` (derives `derived_difficulty` at issue: local order via
  the template's level moved by `locations.services.area_order_pressure` and then by the
  steward's own check, `BRIEFING_TENTHS_PER_SUCCESS` per success level, #5405; the roll is
  never stored), `assign_agent`
  (own or issuing-org agents),
  `resolve_task` (risk via consequence pool with `ResolutionContext.npc_asset`
  scoping per ADR-0092), `resolve_due_tasks` (hourly cron), `accept_task` +
  `resolve_task_for_mission` (PC path, `_finish_terminal` seam),
  `listener_services` (post/sweep/collect — weekly cron `tasking.listener_sweep`;
  mechanical residue only, ADR-0175), `counterplay_services`
  (suppress/flip/plant/detect/clear; `espionage` consent category)
- **Covert layer (societies/assets):** `Organization.is_covert` (#4570: on the organization, not its type),
  `Organization.parent_org`, `OrganizationMembership.covert_secret`
  (`sync_covert_membership_secret` — level tracks rank tier),
  `NPCAsset.promoter_org` XOR `promoter_persona` (`transfer_asset_to_org`),
  `SPYMASTER_OFFICE` + `can_oversee_org`/`overseen_org_ids` (parent READ access)
- **API:** `/api/tasking/` — staff `templates/`+`routes/`; member `tasks/`
  (create/assign/accept), `roster/`, `posts/` (+collect), `counterplay/`;
  React `OperationsSection` (Roster/Postings/Operations) on `OrgPage`
- **Spy Job Kit (#2833):** ten route payouts (`spy_payouts.py`) —
  movements report, unmask (PERSONA_LINK), gossip heat ±, building
  condition ±, suborn-NPC, the incriminating-residue rule (handler
  secret + hub trail), plus cross-system payouts: domain report, domain
  unrest ± (foment/soothe), organization report (treasury banded),
  military strength assay; issue-time espionage consent gate covers PCs
  AND PC-led orgs/domains; sample templates in `world/seeds/spy_tasks.py`
- **Domain collection worked example (#696 item 3):** "Collect the Levies" —
  a DOMAIN-target `TaskTemplate` (`category=DOMAIN`, `check_type=Tax
  Collection`) linked to a single-node CHECK `MissionTemplate` of the same
  name, so a member can `accept_task` it as a mission; each terminal
  `CheckOutcome` tier's route grades `collection_success_level` straight off
  `currency.COLLECTION_BAND_PCTS`' own floors (2/1/0/-1; Critical Failure
  below -1 = catastrophe) — one payout surface, no mission-side MONEY reward.
  PLACEHOLDER prose/tuning throughout; seeded by
  `world.seeds.domain_tasks.seed_domain_collection_task` (the `domain_tasks`
  cluster, after `governance` + `missions`/`checks`).
- **Actions + telnet:** 11 REGISTRY actions (`actions/definitions/tasking.py`)
  are the ADR-0001 seam — viewsets dispatch through them; telnet `network`
  family (`commands/network.py`: board/issue/assign/accept/post/collect/
  sweep/clear/suppress/flip/plant)
- **Boundary:** standing "stay until recalled" postings are `NPCAssignment`
  rows, never tasks — every task ends; prose is never a surveillance input
- **Source:** `src/world/tasking/` · **Doc:** `docs/systems/tasking.md` ·
  **ADRs:** 0174, 0175
- **Glossary:** `src/world/tasking/AGENT_GLOSSARY.md`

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

Player-to-staff contact surfaces plus the unified staff triage inbox.

- **Models** (`world.player_submissions.models`): `PlayerFeedback`, `BugReport` (optional
  GitHub-issue mirror via `github_issues.py`), `PlayerReport` (conduct), `SystemErrorReport`
  (auto-captured runtime errors, #1164 — deduplicated by `signature`, occurrence-counted),
  `Petition` (#2288 — emergency-only structured staff contact: `PetitionCategory`
  UNFAIR_DEATH / SCENE_CONDUCT_EMERGENCY / STUCK_UNPLAYABLE / OTHER_EMERGENCY, per-category
  required refs, one OPEN petition per account via partial unique constraint),
  `SubmitterStanding` (#2288 — per-account track record: `actioned_count` /
  `dismissed_count` / `ignored_count` + `is_ignored` perma-ignore bit).
- **Services** (`world.player_submissions.services`): `run_safely` / `report_error`
  (the #1164 error-capture boundary — never silent-suppress), `submit_petition`
  (one-open gate + category-ref validation), `resolve_petition` / `record_resolution`
  (stamps `SubmitterStanding`; `PlayerFeedbackViewSet.perform_update` stamps the same
  counters on feedback resolution), `set_ignored`, `kudos_total_for` /
  `sender_context` (kudos + standing columns for triage).
- **Endpoints:** `/api/player-submissions/` — `feedback/`, `bug-reports/`,
  `player-reports/` (creating one names the reported face by `reported_persona_name` or by
  `reported_persona`, the id a look window's Report link carries, #5403), `system-errors/`,
  `petitions/` (create/list/retrieve scoped
  self-or-staff; staff `resolve` action validates REVIEWED/DISMISSED; staff
  `ignore-sender` action flips the silent perma-ignore bit; `sender_context`
  serializes staff-only so the ignore bit never leaks to the sender).
- **Web:** player `/petition` page (`PetitionPage` — category picker with
  per-category refs, one-open notice, own-petition history; linked from the
  Profile menu beside feedback/bug-report); staff `StaffPetitionDetailPage`
  (`/staff/petitions/:id` — resolve with notes, sender track record,
  perma-ignore toggle); `StaffInboxPage` gains the Petitions category, sender
  kudos/standing chips, a sender-kudos sort, and the show-ignored reveal.
  Telnet: `petition` is a pointer + own-status check only
  (`commands/account/staff_contact.py`), never a filing surface.
- **Staff inbox** (`world.staff_inbox`): `get_staff_inbox(categories, include_ignored)`
  aggregates open items from every source into `InboxItem` rows (petition items carry
  `sender_context`; petitions from `is_ignored` senders are silently excluded unless
  `include_ignored=True`), `get_account_submission_history` for per-account drill-down.
  Endpoint `/api/staff-inbox/` (`IsAdminUser`).
- **Source:** `src/world/player_submissions/`, `src/world/staff_inbox/`

---

## Downtime Announcements (#3194)

Players get warned before the game goes down — staff-declared maintenance
windows plus the host's automatic security reboot, derived live from systemd's
scheduled-shutdown file rather than typed twice.

- **Models** (`world.downtime.models`): `DowntimeWindow` (`starts_at`,
  `expected_duration_minutes`, player-facing `message`, `canceled_at`;
  authored in the admin, the `RegistrationConfig` staff-surface pattern).
- **Services** (`world.downtime.services`): `get_next_downtime()` — merges the
  next un-canceled window with the scheduled reboot parsed from
  `settings.SCHEDULED_SHUTDOWN_FILE` (`/run/systemd/shutdown/scheduled`);
  returns the frozen `PlannedDowntime` dataclass or None.
- **Endpoints:** `/api/downtime/next/` (public GET, polled by the banner).
- **Web:** `DowntimeBanner` in `Layout` — 5-minute poll, renders within 24h of
  the window, flips to in-progress copy once it starts.
- **Source:** `src/world/downtime/`
- **Details:** [downtime.md](downtime.md)

## Registration (#3054)

Invitation-gated account registration — closed by default; staff issue per-email
single-use invites or flip a DB-singleton toggle to open registration for early
access, no deploy required.

- **Models** (`world.registration.models`): `RegistrationConfig` (singleton pk=1,
  `registration_open` bool, mirrors `world.scenes.SceneRoundDefaultsConfig`),
  `AccountInvite` (`email`, unique `token` via `secrets.token_urlsafe(32)`,
  `invited_by` PROTECT, `expires_at`, `redeemed_at`/`redeemed_by`, `revoked_at`,
  `note`; derived `status` property — `InviteStatus` PENDING/REDEEMED/REVOKED/
  EXPIRED, never stored), `AccountMailFailure` (#3193 — ledger of failed
  account-mail sends, written by the adapter's `send_mail` catch, read-only
  admin).
- **Services** (`world.registration.services`): `issue_invite` (active-invite
  dedup), `revoke_invite`, `signup_allowed` (the neutral bool predicate — never
  distinguishes *why* signup is refused), `redeem_invite` (stamps redemption from
  the adapter's `save_user`), `record_mail_failure`, `build_verification_link`
  (#3193 — on-demand allauth HMAC key for an unverified address; raises
  `AlreadyVerifiedError` when there is nothing to verify).
- **Adapter seam:** `evennia_extensions.adapters.ArxAccountAdapter
  .is_open_for_signup` overrides the previously-unused allauth hook, re-parsing
  the already-cached `request.body` JSON to read `email`/`invite_token` (the
  headless `SignupView.post` calls this hook before the validated `SignupInput`
  exists). Proven at the real endpoint by journey tests, not just unit tests.
- **Endpoints:** `/api/registration/status/` (public GET, `{"open": bool}`, no
  invite enumeration); `/api/staff/invites/` (staff `IsAdminUser` — issue/list/
  retrieve + `revoke` action); `/api/staff/verification-link/` (#3193 — staff
  POST `{email}` → verification URL for an unverified account, audit-logged).
- **Mail resilience (#3193):** `ArxAccountAdapter.send_mail` catches every
  provider failure — a mail outage must not 500 signup or login; failures land
  in `AccountMailFailure` and the client tolerates non-JSON error bodies.
- **Web:** `RegisterPage` (invite field auto-filled from `?invite=`, invite-only
  notice when closed with no token); `StaffInvitesPage` (`/staff/invites`, linked
  from the Staff Hub) — issue/list/filter/revoke/copy-link + Copy Verification
  Link (#3193).
- **Settings:** `NEW_ACCOUNT_REGISTRATION_ENABLED = False` closes telnet `create`;
  connect-screen copy points telnet users at the website.
- **Adjacent (already built, verified via anti-reinvention pass):** the staff
  manual-verify fallback for a Resend misdelivery already exists —
  `EmailAddressAdmin.mark_as_verified`/`mark_as_unverified` in
  `evennia_extensions/admin.py`.
- **Source:** `src/world/registration/`, `src/evennia_extensions/adapters.py`
- **Account settings (#3591):** `/profile/account` lets a signed-in player change
  email and password and manage two-factor authentication (2FA), all through
  `allauth.headless` endpoints (no home-grown credential views). The one
  first-party field is `PlayerData.block_telnet_login_with_2fa` (opt-in on top of
  opt-in 2FA, read by `Account.authenticate`, written by
  `GET`/`PATCH /api/account/security-settings/`); TOTP secrets and recovery-code
  seeds are encrypted at rest by `MFA_ADAPTER = evennia_extensions.mfa_adapter
  .ArxMFAAdapter` under `MFA_SECRETS_KEY`, checked at startup and by the
  `mfa-secrets-key` required-content probe. See ADR-0266 (telnet block is a
  second opt-in) and ADR-0267 (dedicated encryption key), and registration.md's
  "Account settings" section for endpoints and runbooks.
- **Bans and boot (#5679):** `evennia_extensions/ban_list.py:is_banned` is the one
  check at web sign-in, on signed-in web requests, on the game websocket and on telnet;
  `ServerSessionHandler.end_session` ends a session so that the web client stays out.
- **Checks on what a client sends (#5699):** `evennia_extensions/nicks.py` (nick limits and
  matching), `server/conf/screen_size.py` (screen size range), and the saved sign-in check in
  `server/portal/secure_websocket.py`.
- **Details:** [registration.md](registration.md)

---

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
