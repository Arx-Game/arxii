# RP Interaction & Scenes

**Status:** in-progress
**Depends on:** Checks, Relationships, Magic (aura farming)

## Overview
The core RP experience — how players interact in scenes. Arx II replaces arcane telnet commands with a modern web interface that lets players attach mechanical actions to their poses, react to each other's writing, and build skills and relationships during what would otherwise be trivial social scenes.

## Key Design Points
- **Rich text editor:** Modern compose experience replacing telnet command-line input. Lower barrier to entry for new players unfamiliar with MUSH conventions
- **Action-attached poses:** Players can embed mechanical actions directly in their writing — flirtation checks, pickpocketing attempts, dice rolls, arm wrestling, throwing objects. Seamlessly integrated into the narrative flow rather than jarring separate commands
- **Scene engagement mechanics:** Reactions/emoticons on poses, liking poses, pose-of-the-scene awards. Younger players used to social media can engage naturally
- **Passive advancement:** Social scenes mechanically advance characters — skill development, relationship building, magical discoveries can all happen during bar scenes and balls
- **Aura farming:** A character's resonance feeds off how they're perceived. Writing a dramatic entrance at a ball literally increases magical power. Making the social game mechanically meaningful
- **Scene modes:** Poses, says, whispers — different communication modes within a scene, including private exchanges
- **Persona/disguise system:** Characters can appear under alternate identities during scenes
- **Scene recording:** All scenes are recorded for continuity, story tracking, and reference
- **Dice rolling integration:** Checks and attempts woven into scene flow without disrupting narrative pacing

## What Exists

### Interaction System — DONE
- **Models:** Interaction (7-column partitioned table: persona, scene, content, mode, visibility, timestamp), InteractionReaction (bridge engagement model — emoji toggle), InteractionFavorite (private bookmarks), InteractionTargetPersona (thread derivation)
- **Identity:** Persona (unified with PersonaType: PRIMARY/ESTABLISHED/TEMPORARY) → CharacterIdentity → Character → RosterEntry. PersonaDiscovery for disguise reveal tracking.
- **Privacy:** 4-tier model (public/private/very_private/ephemeral). Scene privacy_mode sets floor. Very_private blocks staff. Ephemeral never persists.
- **Services:** create_interaction, record_interaction (reads active_persona, resolves audience), record_whisper_interaction, push_interaction (WebSocket delivery), can_view_interaction, mark_very_private, delete_interaction
- **API:** InteractionViewSet, InteractionFavoriteViewSet, InteractionReactionViewSet
- **Performance:** PostgreSQL monthly partitioning (2026-2028), BRIN indexes, UNION subquery visibility filtering
- **Real-time:** push_interaction() sends structured payloads via Evennia WebSocket to connected clients. Frontend receives via INTERACTION message type.

### Communication Flow — DONE
- **Broadcast + Record separation:** message_location() is pure real-time broadcast (no DB writes). record_interaction() handles persistence. Action classes call both explicitly.
- **Action wiring:** PoseAction, SayAction, WhisperAction all call broadcast + record
- **message_location() cleaned:** ~15 lines, no SceneMessage/Persona creation

### SceneMessage — REMOVED
- SceneMessage, SceneMessageSupplementalData, SceneMessageReaction all deleted
- MessageContext, MessageMode constants removed (Interaction uses InteractionMode)
- All viewsets, serializers, permissions, filters, factories, admin, tests removed
- Frontend fully switched to Interaction API + WebSocket

### Places System — DONE (PR #348)
- **Models:** Place (sub-locations within rooms), PlacePresence (who's at which place)
- **Services:** Place management and presence tracking
- **Frontend:** PlaceBar component for sub-location display

### Scene Actions — DONE (PR #348)
- **Models:** SceneActionRequest (consent flow for targeted actions)
- **Services:** Action request creation, consent handling, resolution
- **Actions:** Social actions (flirt, taunt, etc.) in actions/definitions/social.py. Taunt (#5328) is also the fight's declared taunt: one `taunt` action, a Taunting consent group under All Antagonism, and a designated Taunted condition left on a landed taunt (`docs/systems/combat.md`, "Social maneuvers").
- **Frontend:** ActionPanel, ConsentPrompt, PersonaContextMenu components
- **Constants:** SceneActionRequestStatus, SceneActionType

### Multi-Target Action Consent (#572 follow-ups) — DONE (#1177, #1178, #1259)

Two follow-ups from the #572 multi-target dispatch foundation:

- **Per-target resolver invocation (#1178):** `respond_to_action_target()` now fires
  the registered action resolver once per accepted `SceneActionTarget` row, symmetric with
  `respond_to_action_request()`. Resolvers for multi-target actions must keep cast-level
  side-effects idempotent across invocations.
- **Additional-target consent UI (#1177):**
  - `SceneActionTarget` read-only listing endpoint — `GET /api/action-targets/` (filterable
    by `scene` and `status`); registered in scenes URL router as `action-targets`.
  - `SceneActionTargetSerializer` — flat read payload with `action_target_id`,
    `action_request_id`, `target_persona_id`, `initiator_name`, `scene`, `action_key`,
    `technique_name`, `pose_text`, `status`, `created_at`.
  - `SceneActionTargetFilter` — `scene` + `status` django-filter FilterSet.
  - Frontend `ConsentPrompt` extended: polls `GET /api/action-targets/?scene={id}&status=pending`
    every 5 s alongside the primary-request queue; renders amber consent cards for pending
    additional-target rows; Accept/Deny dispatches to
    `POST /api/action-requests/{id}/respond/` with `target_persona_id`.
- **Additional-target combat-risk parity (#1259):** `SceneActionTargetSerializer` now
  includes `combat_risk_level` (computed from the row's own target persona). `ConsentPrompt`
  renders the combat-risk warning on additional-target cards, matching primary-target behaviour.

### Effort/Difficulty Split + Defender Agency + Good-Sport Kudos — DONE (#1275)

A deliberate extension of the consent flow replacing the prior "uniform cast-level difficulty"
model with a split where the initiator controls effort and each defender controls difficulty:

- **Initiator declares effort** at dispatch via `SceneActionRequest.effort_level` (EffortLevel).
  `EFFORT_CHECK_MODIFIER[effort_level]` is added to the check pool at resolution and the
  initiator is charged social fatigue proportional to effort.
- **Abstract base `DefenderConsentFields`** (`action_models.py`) — inherited by both
  `SceneActionRequest` (primary target) and `SceneActionTarget` (additional targets). Carries:
  `difficulty_choice` (DifficultyChoice plausibility band, default NORMAL), `resolved_difficulty`,
  `resist_effort_level` (EffortLevel, optional active resistance).
- **Plausibility bands** in `ConsentCard` (frontend): "It works" → EASY, "Hard but possible" →
  HARD, "No way" → DAUNTING (accept-but-daunting, not a deny). The initiator's dispatch UI
  has an effort picker.
- **Active resistance (Slice C):** when the defender selects "Dig in (costs stamina)", a
  `resist_effort_level` is stored at consent. `compute_resist_increment(defender, resist_effort)`
  in `world.checks.services` resolves the `Composure` CheckType (willpower-weighted, seeded by
  `create_resistance_check_types()` in `world.checks.factories`) and produces a numeric increment
  added to the plausibility base. The defender is charged `RESIST_FATIGUE_BASE` (currently 1)
  social fatigue.
- **Good-sport kudos (Slice B):** `KudosDifficultyWeight` (staff-tunable band→multiplier,
  one row per DifficultyChoice) and `WeeklySocialEngagement` + `WeeklyEngagementInitiator`
  ledger. On ACCEPT, `_accrue_engagement_for_persona` in `action_services.py` calls
  `progression.services.engagement.accrue()` with `default_amount × weight_for(band)` for the
  defender's account. Anti-farm guards: NPC defender/initiator and self-targeting are skipped.
  At weekly rollover `grant_social_engagement_kudos()` grants Kudos to all ledgers meeting
  `MIN_ENGAGEMENT_BAR` distinct initiators (currently 2).
- **NPC/area fallback:** `difficulty_choice` defaults to its authored value when there is no
  consenting player; area actions use their own `difficulty_choice`.
- **Consent serializer:** `ConsentResponseSerializer` accepts `difficulty` (DifficultyChoice)
  and `resist_effort` (EffortLevel) in `POST /api/action-requests/{id}/respond/`.
- **Slice D deferred → #520:** effort↔strain unification + scene-seriousness gating remain
  out of scope and are tracked in the non-combat rounds epic.

### Scene System (core)
- **Models:** Scene (privacy_mode, summary fields), SceneParticipation, SceneSummaryRevision
- **APIs:** SceneViewSet, PersonaViewSet, SceneSummaryRevisionViewSet, PlaceViewSet, SceneActionRequestViewSet, SceneActionTargetViewSet
- **Frontend:** Scene list/detail pages, interaction feed, action panel

### Three-Mode Round Framework + Scene-Adaptive Cast — DONE (#1351)

Non-combat scene rounds (`SceneRound`) now support three action-gating modes:

- **OPEN** — every action resolves immediately, no quota.
- **POSE_ORDER** — default for social rounds; actions resolve immediately and `round_number` advances
  once `ceil(advance_quorum_pct × active_count)` distinct participants have acted this round.
- **STRICT** — actions are declared into a ledger while `is_declaration_open`; the round resolves as a
  batch when presence-gated completion is met or a GM force-resolves.

`SceneRoundDefaultsConfig` (singleton pk=1) lets staff tune `default_mode`, `advance_quorum_pct`,
`max_actions_per_round`, `per_target_repeat_lock`, and `anti_spam_seconds` without a code deploy.
`SceneActionDeclaration` is a multi-action-per-round ledger (`is_immediate` + `target_persona` FK).

`ActionBackend.SCENE_ADAPTIVE` (`actions/player_interface.py`) is the fourth dispatch backend for
actions that work inside and outside combat: anti-spam floor → `round_declaration` hook (declares
into a combat round when in one, else resolves immediately) → `is_repeat_blocked` check →
immediate execution with pose-order ledger side-effects.

`CastTechniqueAction` (key `"cast_technique"`, `actions/definitions/cast.py`) implements the unified
technique cast. The unified `cast` command (`CmdDeclareTechnique`, `commands/combat.py`) replaces
the deleted `CmdAttempt`; parses `cast <technique> [at <target>] [effort=<level>]`.

### Scene Administration Command + Per-Scene Round-Mode Control — DONE (#1445)

GM and co-owner tooling for scene lifecycle and round-mode adjustment, delivered as the
`scene` command (`CmdScene`, `commands/scene.py`) and three Actions.

**What shipped:**

- **Co-ownership model:** all characters present at scene creation become co-owners
  (`is_owner=True` on `SceneParticipation`); latecomers are non-owner participants
  (anti-grab).
- **`is_story_runner` property** on `Character` (`typeclasses/characters.py`):
  `False` on base characters; `True` on `GMCharacter` / `StaffCharacter`
  (`typeclasses/gm_characters.py`).
- **Permission helper** `actor_can_administer_scene(actor, scene)` (`scene_admin_services.py`):
  grants GM/Staff characters unconditional access; staff accounts, co-owners and the scene's
  GM follow. `actor_owns_scene` leaves the scene's GM out.
- **Service functions** (`scene_admin_services.py`): `resolve_actor_account`,
  `add_present_as_co_owners`, `finish_scene_full` (extracted from the viewset).
- **`set_scene_round_mode`** (`round_services.py`) + `RoundModeError`: applies mode/knob
  changes in-place; guards against STRICT-exit with pending deferred declarations (#1466
  removed the DANGER-immutable guard — danger rounds are ordinary STRICT rounds).
- **Actions:** `StartSceneAction` (key `"start_scene"`), `FinishSceneAction`
  (key `"finish_scene"`) in `actions/definitions/scenes.py`; `SetRoundModeAction`
  (key `"set_round_mode"`) in `actions/definitions/rounds.py`.
  `StartRoundAction` extended: knob overrides at round creation require scene admin.
- **Telnet:** `CmdScene` (`scene`) with subcommands `start [name]` / `finish` /
  `round [open|pose_order|strict] [quorum=<pct>] [cap=<n>] [lock=on/off]` / `status`.
- **Web:** `POST /api/scenes/{id}/set-round-mode/` (gated `IsSceneGMOrOwnerOrStaff`,
  dispatches `SetRoundModeAction`).

**DANGER → STRICT unification — DONE (#1466):** danger is no longer a separate round type;
an acute peril ensures an ordinary STRICT `SceneRound(start_reason=DANGER)` that ticks the
peril at presence-gated resolution and auto-ends when it clears.

**GM enrollment for ordinary GM-run scenes — DONE (#2113):** `SceneParticipation.is_gm` — the
predicate every GM-combat surface gates on — had only one production writer, the crossover
Lead-GM path; an ordinary trust-tier GM running their own table's session never got flagged.
Two writers now cover it: `enroll_present_table_gms(scene, room)` (`scene_admin_services.py`)
auto-flags a present account that owns an ACTIVE `GMTable` with an *other* present character
holding an active `GMTableMembership` on it, called from `StartSceneAction.execute()` on both
the new-scene and mid-scene-join paths; `GrantSceneGMAction` (`scene gm <name>`, key
`"grant_scene_gm"`) is the explicit fallback for cases auto-detection can't reach, gated on
`actor_can_administer_scene` plus the target holding a `GMProfile`.

### Web Round-Mode Control — DONE (#1467, parity for #1445)

Frontend parity for `scene round` (telnet):

- **`active_round` read field** on `SceneDetailSerializer` — `SceneRoundSerializer` (read-only)
  nested under the scene detail. Fields: `mode`, `advance_quorum_pct`, `max_actions_per_round`,
  `per_target_repeat_lock`, `status`, `round_number`, `is_danger`. `null` when no active round.
- **`active_round_for_room(room) -> SceneRound | None`** promoted to a public service in
  `round_services.py` (was a private action helper); consumed by `SceneDetailSerializer.get_active_round`.
- **`RoundSettingsDialog`** (`frontend/src/scenes/components/RoundSettingsDialog.tsx`) — GM/owner/
  staff-gated React dialog; reads `active_round` from the scene detail and dispatches
  `useSetRoundMode` → `POST /api/scenes/{id}/set-round-mode/`. Wired into `SceneHeader.tsx`.

**Web danger lock reconciled — DONE (#1476):** `RoundSettingsDialog` no longer locks
danger rounds. Since #1466 a danger round is an ordinary STRICT round, so the dialog lets
a scene admin reconfigure a live danger round's knobs/mode like any other round (web/telnet
parity, #1328). `is_danger` now only drives a non-blocking informational note.

**Details:** [scenes.md](../systems/scenes.md) §"Scene Administration (#1445)"

### Pre-scene RP Capture — DONE (#3069 sub-item 4)

Closes the "lead-in RP vanishes" gap the #3069 audit found: `record_interaction` writes
`scene=None` when no scene is active, and until now nothing ever attached those rows once a
scene finally started. Tehom's 2026-08-08 ruling: capture the prior unattached interactions of
the people IN the new scene by default; anyone NOT in the new scene needs explicit consent;
the starter gets truncate/cutoff controls.

**What shipped:**

- **Capture:** `capture_prescene_interactions(scene, room, starter)` (`world/scenes/precapture_services.py`),
  called from `StartSceneAction.execute()`'s new-scene branch (the one seam telnet + web share).
  A present author's unattached poses (bounded to a 24h `PRECAPTURE_WINDOW` implementation
  constant) attach immediately; everyone else gets a `PrecaptureConsentRequest`.
- **Consent:** `PrecaptureConsentRequest` (`precapture_models.py`) reuses `SceneActionRequest`'s
  `ActionRequestStatus` vocabulary. Telnet rides the existing generic offer registry
  (`accept precapture` / `decline precapture`, `precapture_offer_handler.py`) for free; web is
  `PrecaptureConsentRequestViewSet` (`/api/precapture-consent-requests/`) + a site-wide toast
  notifier (`PrecaptureConsentNotifier.tsx`).
- **Truncation:** `TruncatePrecaptureAction` (key `"truncate_precapture"`) — starter/owner-or-staff
  only, "start scene from here" semantics. Telnet: `scene capture [<n>]`. Web: `GET
  /api/scenes/{id}/precapture/` + `POST .../truncate-precapture/`, surfaced by
  `PrecapturePanel.tsx` on `SceneDetailPage` (owner-only).
- **Privacy:** a non-member's poses never appear in the scene log before they accept; the consent
  preview shows only the requester's own candidate content; declining is silent to the scene.

**Details:** [scenes.md](../systems/scenes.md) §"Pre-scene RP capture (#3069 sub-item 4)"

### Persona Telnet Switch + Shared set-active Path — DONE (#1347)

Web/telnet parity for active-persona management. Before this, `PersonaViewSet.set_active`
called `set_active_persona` directly (bypassing `action.run()`); telnet had no way to switch.

- **`SetActivePersonaAction`** (key `"set_active_persona"`, REGISTRY, `target_type=SELF`,
  kwarg `persona_id`) in `actions/definitions/personas.py` — validates persona ownership,
  wraps `world.scenes.services.set_active_persona` (still the sole mutator).
- **`PersonaViewSet.set_active`** now routes through `dispatch_player_action` → the action
  instead of calling the service directly. API request/response unchanged.
- **`CmdPersona`** (`persona`) in `commands/persona.py` — thin
  `DispatchCommand`; bare `persona`/`persona list` renders the caller's faces (active marked
  `◄ active`); `persona <name>` dispatches the action.
- **E2E:** `src/integration_tests/pipeline/test_persona_telnet_e2e.py` (telnet list/switch,
  web/telnet parity, negative cases).
- **Scope boundary:** pose/sdesc reflection of the presented persona remains **#1109**.

**Details:** [appearance_and_identity.md](../systems/appearance_and_identity.md) §"Layer 1 — Persona"

### PC-to-PC Identification Loop — DONE (#1107 slice 5, Apostate's 2026-07-03 ruling)

The mask fiction's missing other half: a viewer can now *try to find out* who's
really under a masked/disguised character, instead of a mask being an unbreakable
lock.

- **Seed:** a dedicated **Identification** `CheckType` (intellect + Investigation) —
  `ensure_identification_check` in `world/seeds/investigation_checks.py`, distinct
  from `Search` (perception + Investigation).
- **Service (`world/forms/services/identification.py`):**
  `identification_difficulty(viewer_sheet, target_character)` — baseline from the
  target's active fake overlay (`DisguiseKind` × `ConcealmentLevel`) or the bare
  "mask floor" for a name-only fake persona with no overlay, eased by an active
  `CharacterRelationship` and the target's true-persona `fame_tier` (both stack —
  PLACEHOLDER additive combine rule, contrast `social_difficulty.py`'s `max()`
  precedent). `attempt_identification(viewer, target, guess_name=None)` rolls
  `perform_check` against that difficulty (a correct named guess eases it, but never
  rescues the auto-fail band), writes a `PersonaDiscovery` row on success via the
  same writer the GM `PERSONA_LINK` clue uses (#2120 — second in-game producer), and
  fake-IDs a random active `Functionary` (new `random_active_functionary()` picker,
  `world/npc_services/functionaries.py`) on a botch — **never a real PC**. Failure
  and auto-fail share the identical player-facing message (the oracle rule).
- **Action + telnet + web:** `IdentifyAction` (registry key `identify`,
  `actions/definitions/identification.py`) — a plain registry action (not
  `ActionTemplate`-backed, unlike Deceive/Persuade), since identify's bespoke
  check pipeline and roller-only messaging don't fit the consequence-pool template
  shape. Telnet `CmdIdentify` (`identify <target>[=<guess>]`,
  `commands/identification.py`). Web reachability is a dedicated "Identify" item on
  `PersonaContextMenu.tsx` dispatching REGISTRY REST directly
  (`useDispatchPlayerAction`) — deliberately **not** listed by
  `get_player_actions`/`ActionPanel.tsx`, since every generic-panel consumer
  dispatches through the CONSENT pipeline (`createActionRequest`), which a
  no-consent private perception roll (ADR-0024) must never enter.
- **Follow-up:** crafted disguise kits (kit quality as a pierce-resistance modifier
  on the baseline) are DEFERRED per the ruling — draft child-issue body at
  `.superpowers/sdd/disguise-kit-issue-draft.md` (not yet filed).

**Details:** [appearance_and_identity.md](../systems/appearance_and_identity.md) §"Identification loop (slice 5)"

### Positioning in Scenes — DONE (#1017, spatial map #2006)
- **Scene API extension:** `SceneDetailSerializer` exposes `positions`, `position_adjacency`, `persona_positions`, and (#2006) `position_nodes`/`position_edges` — the full tactical-map graph — for the scene's room.
- **Frontend:** `SceneTacticalMap` component (`frontend/src/scenes/components/`) renders the position graph as a spatial `@xyflow/react` map — occupant avatars per node, edges styled by passability/gating, click-to-move, and a staff "Set the stage" control — replacing the earlier `RoomPositionsPanel` text-list UI (#2006). `MovementActions` extracted as a shared component (`frontend/src/combat/components/`).
- **Blueprint authoring + staging:** see `docs/roadmap/combat.md` (Positioning — Blueprints + Non-Combat Scene UI section) and `docs/systems/areas.md`.

### Technique-Driven Combat Entrance + Dramatic Moment Suggestion — DONE (#2183, ADR-0113)

A "make an entrance" backed by a technique cast resolves through **one roll**, not two: the
technique's own success level substitutes for the entrance's social check entirely and drives
every downstream consequence via a deferral matrix (inline / hostile-seeded-into-combat /
PENDING-consent / soulfray-gated), so nothing is lost when the real success level isn't known
until later (a declared cast resolving at combat round resolution, or a consent-gated request
resolving on accept).

- **`EntranceAction._execute_technique_entrance`** (`actions/definitions/social.py`) — the
  `entry <technique>[=<target>]` telnet grammar (`CmdEnter`) and the web
  `EntranceTechniqueAttachment` popover both converge here. `SceneActionRequestViewSet
  ._create_technique_entrance` (`world/scenes/action_views.py`, #2183 Task 8 fold-in)
  dispatches the same seam for the REST caller rather than the unrelated technique-as-
  `ActionEnhancement` consent path the rest of that endpoint uses.
- **Recognition bridge:** a qualifying cast never auto-tags; it creates a PENDING
  `GMPrompt` of kind `dramatic_moment` (was `DramaticMomentSuggestion`, renamed and
  moved to `world/gm` by #4101) a GM later confirms (mints a real
  `DramaticMomentTag`, full resonance + renown award) or dismisses, gated on
  `DramaticMomentType.suggest_on_technique_entrance` / `.suggestion_min_success_level`.
  Web (#4101): `GMPromptViewSet`, the one GM prompt queue — replaced the dedicated
  `DramaticMomentSuggestionViewSet`. Telnet: `CmdMoment`. Frontend: the per-pose
  `DramaticMomentSuggestionChip` embed is retired with the viewset; `GMPromptQueue`
  covers this kind alongside the narration kinds below.
- **Combat integration:** `CombatRoundAction.from_entrance` marks a hostile entrance-seeded
  declaration so the suggestion fires at round resolution once the real success level is
  known; a benign entrance cast landing on an embattled ally seats the caster into the fight
  via `seed_or_feed_encounter_from_benign_intervention` — see
  [combat.md](combat.md) "What's PROVEN".
- **Details:** [magic.md](../systems/magic.md#technique-entrance-2183) · ADR:
  [0113](../adr/0113-entrance-carries-the-cast.md).

### GM narration of mechanical events: DONE (#4101)

The `dramatic_moment` queue above generalizes to a full GM prompt queue: six more kinds
(`audere_surge`, `audere_ultimate`, `crossing`, `miracle`, `death`, `stake_outcome`), each
fired by `route_narratable_event` from its own event source, that a GM narrates with a room
line, a private line, or both, through an ordinary `EmitAction`/`PemitAction`
(`prompt` kwarg), then closes. The authored room/private defaults release only when
the prompt's event closes, never merely because a GM narrated one leg, and
`GMPrompt.subject_persona` freezes the subject's face at routing time so a later disguise
switch never rewrites an already-narrated prompt. Per-GM, per-group opt-out
(`GMPromptFilter`). Telnet parity: `gm prompts` / `gm prompt send|dismiss|done`,
`emit/prompt` / `pemit/prompt`. Web: `GMPromptQueue`/`NarrationComposer`
(`frontend/src/scenes/components/`).

**Details:** [scenes.md](../systems/scenes.md#gm-narration-of-mechanical-events-4101) ·
[magic.md](../systems/magic.md) "GM Prompt Queue" · ADR:
[4101](../adr/adr-4101-gm-prompts-are-one-queue-and-narration-links-to-the-prompt.md).

**Deferred (spec scope, not a gap in this build):** a new mechanical event wanting GM
narration needs a new `GMPromptKind` + group mapping + event-source call site.

### Companion Pose Attribution — DONE (#3294)

A companion's owner can pose *as* the companion in a social scene: the room sees the
wolfhound growl, attributed to the wolfhound, while authorship (consent/moderation/
block/mute) stays entirely the owner's.

- **Model:** `Interaction.attributed_companion` — nullable FK → `companions.Companion`,
  purely cosmetic feed attribution. `Interaction.persona` is unconditionally the owner's
  own worn face, so every existing read-visibility/block/mute surface keys on it exactly
  as a normal pose.
- **Action:** `CompanionEmoteAction` (`companion_emote`), gated by
  `CompanionPresentPrerequisite` — companion must be bound to the actor AND co-located
  (`objectdb.location == actor.location`); no ghost-posing an absent pet.
- **Telnet:** `companion emote <name|id> <text>` (`CmdCompanion`).
- **Web:** `POST /api/companions/companions/{id}/emote/`; composer "as `<companion>`"
  toggle (`CompanionSelector.tsx`) shown only when a bound companion is present
  (`CompanionSerializer.is_present`); feed row (`PoseUnit.tsx`) renders the companion as
  the actor with an owner tell built from the persona field's existing per-viewer display
  resolution.
- **Details:** [companions.md](../systems/companions.md#companion-emote-3294),
  [scenes.md](../systems/scenes.md#companion-pose-attribution-3294).

### Narrative Play Delivery: Safe Drafts, Acknowledgements, Retries, Reconnect — DONE (#3760)

The composer no longer trusts a send until the server confirms it: every pose/say/
whisper/tt dispatch now carries a `client_request_id` through an idempotency ledger,
so a retry (double-Enter, a reconnect, a reopened tab) replays cleanly instead of
creating a duplicate row or silently misdelivering to a different audience.

- **Ledger:** `PoseSubmission` (persona, client_request_id, nullable interaction FK)
  + `idempotent_record_interaction` (`world/scenes/interaction_services.py`) — looks up
  an existing submission first; a match on `comparison_fields` replays the stored
  `Interaction` (no re-roll, no duplicate); a genuine mismatch (reused id, different
  content/target/scene/place) is a `payload_conflict` (409), never a silent misfire.
  `comparison_fields` accepts a callable per field (`_comparison_fields_match`) for
  identity that isn't a plain scalar — `target_personas` is M2M, so target-identity
  comparison closes over the resolved persona-pk set. `PoseAction`/`WhisperAction`
  (`actions/definitions/communication.py`) and `submit_pose`
  (`world/scenes/interaction_views.py`) all compare target/scene/place identity, not
  just content — a content-only comparison would misclassify "same text, different
  audience" as a legitimate replay and never deliver to the new one.
- **Status lookup:** `GET /api/play/submissions/<uuid:client_request_id>/`
  (`PoseSubmissionDetailView`, `world/scenes/play_views.py`) — writer-only,
  account-scoped; backs the composer's "Check status" affordance after a connection
  drop leaves a send's outcome unknown.
- **Frontend draft store:** `useDraftStore` (`frontend/src/game/useDraftStore.ts`) —
  per-account/persona/conversation draft state (`clean`/`pending`/`rejected`/`unknown`),
  persisted to `sessionStorage` so a stranded draft survives a reload/reopened tab.
  It is the composer's **single** source of truth: `draft.content` is the textarea's
  value, so there is no second local string to keep in step (#3784 retired the
  `arx:play-draft:v1:<scope>` copy that used to hydrate the textarea while this store
  held everything else). `CommandInput.tsx`'s composer renders exactly one
  delivery-state banner at a time (pending "Sending…", rejected with reason, unknown
  "Check status"/Retry, or stranded "Unsent draft from … / Discard / Resume & retry"),
  and a newer edit typed while a request is in flight is never clobbered because
  `setContent` nulls the dispatched `clientRequestId` and `acknowledge(id)` then no-ops
  — one invariant in the store, rather than a `commandRef.current === trimmed` guard
  repeated at the REST-pose, WS-ack and companion-emote call sites.
  - `say`/`whisper`/`tt` dispatch via `executeAction` (structured ack); REST `submit_pose`
    carries the same `client_request_id`; a whisper/tt whose target/place can't currently
    be resolved (or an explicit command override) falls through to the legacy raw-WS
    `send()` path, which now also resets the v2 draft (`draftStore.discard()`) so a
    fallback dispatch never leaves a stale pending/rejected draft stranding the banner
    over an emptied textarea.
- **Reconnect:** `useGameSocket`'s reconnect-open handler reconciles every stored draft
  (writer-only status lookup) before flipping a session's `isConnected` back to `true`;
  `CommandInput`'s own `ready` prop tracks a `false -> true` transition to resolve any
  send this tab was still tracking through `pendingSpeechRef` — `markUnknown()` then an
  immediate status check, not a stuck "Sending…" forever. `SceneDetailPage.tsx` (the
  other composer host, alongside `GameWindow.tsx`) derives `ready` from
  `state.game.sessions[character]` when a session exists there, defaulting to `true`
  when none does — nothing on `/scenes/:id` ever calls `connect()`, so "no session" must
  read as "not socket-gated", never as "disconnected forever".
- **Connection generation:** `useGameSocket` stamps each socket with a generation
  counter so a stale connection's late message handler can never process a frame
  addressed to a newer one after a reconnect race.

### Weave Mechanical Actions Into Prose - DONE (#3787)

A pose can now answer a mechanical row (a combat OUTCOME, a failed check, an NPC's
ACTION) through the same reply mechanism it answers another pose with, and a resolved
combat action records whom it targeted.

- **Targets on mechanical rows.** `world.combat.interaction_services`'
  `create_action_interaction_core` and `create_npc_action_interaction` now pass the
  resolvers' own targets through the shared `write_target_personas` helper
  (`world/scenes/interaction_services.py`), populated from `focused_opponent_target` /
  `focused_ally_target` / the check's subject. Concealed tiers still record none
  (ADR-0170, unchanged).
- **The involvement mark.** Derived per viewer from `InteractionTargetPersona` rows, no
  stored flag, one phrasing across all five row kinds. Web renders it as a reader chip;
  telnet gets the equivalent plain-text line scoped to sessions that don't already get
  the structured payload (`interaction_services._send_involvement_mark`/
  `_non_web_sessions`).
- **Grouping stays whole.** `getThreadKey` (`frontend/src/scenes/hooks/useThreading.ts`)
  keys `action`/`outcome` rows by scene, never by target, so a multi-target round stays
  one reader group instead of fragmenting per victim.
- **The parent edge is derived from thread membership.** `InteractionThread` stores
  members plus a `parent` self-FK. `thread_services.thread_anchor_ids` derives each
  thread's anchor as its first member (`Min("id")`); the anchor is a member, not a
  separate column. Answering a reply nests a child thread, and the top of the tree is
  derived by walking `parent` rather than stored separately. A row's `thread` identifies
  the thread containing its answer. `get_reply_to()` derives the parent from these
  relationships and batch-checks the parent with `readable_by`; its `{id, timestamp}`
  payload comes from the parent interaction. Rendered as the reader's parent chip (web
  only - telnet can only quote). See
  [`scene-interaction-threads.md`](../systems/scene-interaction-threads.md) and ADR-0293,
  decision 4, which records the per-reply edge table (`InteractionReply`) that was built
  and then rejected at review.
- **Nested exchanges read as one card.** `root_thread_id` is serialized beside `thread_id`,
  and `ThreadedNarrativeReader` groups by it, pulling the root thread's anchor in as the
  opening pose so a three-level back-and-forth is one card rather than a standalone pose
  above a chain of fragments. `useThreading.getThreadKey` prefers it over `thread_id` for
  the same reason; mechanical rows still key by scene ahead of that branch, so the
  multi-target combat round stays whole. Server-side, `PlayThreadsView` groups by exchange
  (`play_views._exchange_keys`, two flat queries per page) and puts the anchor back at the
  head of its members when the viewer can see it.
- **Reachability.** `world.scenes.reachability.persona_can_receive` is the one shared
  predicate behind two refusals: tagging a persona outside the audience
  (`UnreachableError`) and replying from a venue that cannot reach its target
  (`InteractionThreadError`). A Place-held draft may answer a Scene-held target in the
  same scene; the reverse direction remains refused. Both refusals preserve the
  writer's draft and use the typed server error; reply refusals currently carry no
  venue hint. They are telnet-parity (the parent chip alone is web only). Player-authored
  target writes also apply `block_services.social_control_excluded_target_ids` for active
  Block and IC Mute controls, with neutral copy and no client-visible moderation state.
  See ADR-0293 and issue #3827.

### Played NPCs: no consent, flipped roll, cast list - DONE (#4418, ADR-4418)

A Story NPC (a character on the NPC shelf, not a GM or Staff OOC character) is an NPC in the rules
whoever plays it. Built: actions aimed at a played NPC resolve at once (since #5439 an NPC a staff
account holds is asked first, ADR-5439); when an NPC acts on a PC with
a contested social template the PC rolls `ActionTemplate.resist_check_type` against the NPC's own
rating (`start_resisted_action_resolution`, `mirrored_outcome`) and the wheel spins the PC's own roll;
DENY is refused (`ResistOnlyError`, `resist_only` on request and target rows) unless the category is
`SocialConsentCategory.refusable_from_npcs` (romantic). Poses carry the NPC's portrait
(`_sync_npc_persona_portrait`). The cast list (`GET /api/scenes/{id}/cast-list/`) feeds the scene
page's cast panel; crowds pose through `CombatOpponent.voice_persona`. Scene finish ends scene-scoped
NPC loans. Details: `docs/systems/scenes.md`, `docs/roadmap/gm-system.md` Phase 11.

Not built: NPC rolls against PCs; changes to combat's NPC attacks; a second resist check per template.

### A disguise's own face (#4889, #4033)
Built: a player writes a description and picks or uploads a portrait for each mask and a portrait
for each alternate self (web only; no telnet verb writes them). A stranger reads the mask's
description in `look` and on the sheet and sees its portrait; a face with no portrait shows one
placeholder staff choose (built-in grey silhouette until then). A pick is a private copy in the
opaque `faces/` folder and counts against the storage cap, which is now one shared check under a
row lock. The sheet payload no longer hands a masked character's real portrait, gallery looks,
friend flag or home to a stranger. Details: `docs/systems/appearance_and_identity.md`,
`docs/adr/adr-4889-a-face-portrait-is-a-private-copy-in-an-opaque-folder-and-counts-against-storage.md`.
Not built: a full persona sheet, per-viewer portraits, a GM or staff path to set someone else's face
from the web (staff use the admin), description history.

### One check display — DONE (#5373, ADR-5373-A, ADR-5373-B, ADR-5373-C)

Every check a player makes or watches is now described by one service and drawn by one set of
components. Previously each feature wrote its own difficulty text, modifier list and wheel, and one
screen showed "difficulty 8".

- **Built:** `describe_check` returns a check card (the chart's difficulty word and the whole rank gap,
  the chance of each success level, the outcomes that can follow with a can-kill mark, and the
  modifiers as size words). A recorded roll carries its rank gap and success level, so every
  Interaction payload carries `check_lines` and the feed draws a roll as a check line. One selection
  function draws every consequence, and one two-level wheel with one spin rule reaches everyone who can
  see the roll's Interaction. A GM's six words are rank gaps from the scene's level (the level a GM typed,
  else the running beat's, else 1; #5405), and a GM sees the word each named roller will read before calling. Telnet
  prints the same check head, and a challenge that can kill asks the player to send the command again.
  A condition can be discovered, and an outcome applying an undiscovered one shows as hidden.
- **Since #5405 (ADR-5405):** the word is measured from the scene's level (the running beat's
  level, else a level a GM set on the scene, else 1) and never from the roller's own level. The
  other systems that read a fixed point total for each word now read the word at a level, and
  `DIFFICULTY_VALUES` is removed.
- **Docs:** `docs/systems/checks.md`, "One check display".

### How a character looks to others - DONE (#5403, ADR-5403-A, ADR-5403-B)
Built: `look` shows a character's physical characteristics, Oddities, health, markings, worn
items and description, and the new `glance` shows the box and health. Each persona and kit
disguise has its own details box, edited on the web. A viewer gets one look roll per persona per
scene or day, and a passed look sets the real details beside the claimed ones. Held thread perks
and Mage Scars carry text the player writes, and a cast magical sight reads aura, scars, perks
and true nature for one look. The character page is the primary persona's page and a mask
changes nothing on it (ADR-5403-F); pages for other personas are expected later and are not
built. Details: `docs/systems/forms.md`, `docs/systems/magic.md`,
`docs/systems/conditions.md`.
Not built: authored sights and their gift, staff text on form traits, perks and library scars
(authoring), and the ideas the spec lists as floated (a Motif link for perk text, text for a
pulled thread, a sight that senses a gift's Primum).

### Studying people and things with magical sight - DONE (#5423, ADR-5423-A)
Built: a magical sight is a capability (aura sight, scar sight, perk sight, true sight, and the
aura veil against aura sight) that any condition grants at a value, so a cast, worn gear, a
species benefit or a perk can carry one, and no look uses it up. `study` is one act that reads
the scene's one look roll for something more: the hidden conditions and worn enchantments a sense
finds, the identity under a mask (telnet `identify`), a mood (telnet `sense`), how much of a
threat anyone present is (consider's bands, in a fight or out of one), and a piece's credits,
which now show only to the people they name. The look panel has a Study menu and numbered
finding lines, the persona menu a Study submenu, and the item panel a Study button; "Cast
{sight}" casts a sight and studies with it in one action, in one round even in a fight. An invasive study may be noticed once a scene,
less so with `/discreet`. A clue can be gated on a sight's strength (`min_capability`).
Details: `docs/systems/appearance_and_identity.md` "Studying", `docs/systems/conditions.md`
"Magical sight".
Not built: authored sight capabilities and content that grants them (authoring; the five
capability rows are on the Required content dashboard).

### The Context of a roll: BUILT, the owner's review of the pages pending (#5381)

Every roll a player sets up on the web can now say what it is about. Previously no set-up
could name a goal or a quirk, and the feed had nothing to show for it.

- **Built:** one shared Context menu (`frontend/src/quirks/components/CheckContext.tsx`)
  holds the active character's goals, likes and struggles and one "Reverie" checkbox with
  the count held and the limit. Six set-ups mount it: the scene action panel, the plain
  roll panel, a GM's called check, the mission step, the combat action card and the cast.
  Each sends the same three fields (`tag_goal_id`, `tag_quirk_id`, `spend_reverie`). The
  composer's Context holds the resonance mark, a goal and a like or struggle, so a pose with
  no roll can carry a tag. The server stores a scene action's and a combat action's
  Context with the stored action and takes the reverie and the goal's bonus when the roll
  happens (ADR-5381-F).
- **The feed:** a row's `check_context` is drawn beside its result as chips (Goal, Like,
  Struggle) and a Reverie mark. Only the readers the server sends it to see them. The roll's own
  player reads the tags and the reverie, staff read both, the scene's GM reads only that a
  reverie was spent, and nobody else reads anything. A record on a very private
  interaction is its player's alone. The live frame carries no tag, so the roller's own
  client reads the row again.
- **The set-up of an action on someone.** A scene action's set-up opens once its target is
  chosen, so it offers the thread pull, the effort and what the action is for, in the
  action panel and in the composer. The composer's own "Attach action" list also offers
  what the server lets the character do to the first persona the line is addressed to (the
  persona menu's own list) and attaches it on them, so it reaches the same set-up as the
  persona menu's "Attach to Pose". The pull picker leaves out its line about changing the
  focused action on a scene action, which has none to change. On the game page the actions
  button has a row of its own under the composer. On the scene page it floats, and on a phone
  the Context keeps its chevron and its reverie count clear of it.
- **Open for the owner's review of the pages.** The crashout's fatigue line arrives as its
  own narrative line. The persona menu's direct actions send no Context. The pages were
  checked against mocked API responses and not against a live server.
- **Docs:** `docs/systems/quirks.md`, "The check context" and "Who reads it";
  `docs/systems/scenes.md`.

### Relationship Integration
- (superseded by #3957) `RelationshipUpdate` and its `linked_interaction` FK / `reference_mode` are gone; prose about a tie is a journal entry about the other character, and a scene both parties posed in credits tie depth via `credit_scene_depth`

### Design Docs
- `docs/plans/2026-03-19-rp-interactions-privacy-design.md`
- `docs/plans/2026-03-20-identity-hierarchy-persona-refactor-design.md`
- `docs/plans/2026-03-21-character-identity-interaction-wiring-design.md`
- `docs/plans/2026-03-22-persona-simplification-design.md`
- `docs/plans/2026-03-23-scenemessage-deprecation-design.md`

## What's Needed for MVP

### Frontend UX (highest priority)

> **Status correction (2026-07-10 audit, epic #2155) — RESOLVED (#2156):** the
> two-surface split flagged by the audit (built-on-`/scenes/:id`-only, absent from
> `/game`) is closed. `GamePage` is now the composition root: it derives the active
> session's scene, composes `useSceneInteractions` + `useThreading` once, and feeds
> the result to the conversation rail (`ConversationRail`, #4129; was `ConversationSidebar`),
> the center feed (chat-bubble `PoseUnit`s + `SystemLane`, the latter replaced by
> in-column `FeedNoteBlock`s in #3856), and the scene toolset
> (actions/places/consent/composer modes incl. tabletalk) — all on `/game`.
> `/scenes/:id` remains the unchanged record/detail page (`SceneInteractionPanel`).
> What was built: one-play-surface composition on `/game`; per-thread unread
> backed by session last-seen (with a scene-load baseline scalar so mid-session
> new threads badge correctly); `PoseUnit` restyled as avatar-bubble chat cards
> (author, timestamp, prose, reactions — no monospace/terminal styling) with
> avatar-click opening a `CharacterCardDrawer` in place (Friend/Whisper actions);
> `viewer_is_present` on `PlaceSerializer`; pose co-location validation
> (`submit-pose` rejects a pose into a located scene the actor isn't physically
> in); and the `/game` places query fixed to key off the scene's room id rather
> than the scene id. See `docs/systems/scenes.md` for the UI composition detail
> and ADR-0111.
>
> The scene feed markdown gap the audit also flagged (`EvenniaMessage` never
> parsing `RichTextInput`'s markdown) is closed by the same restyle: the
> structured feed renders `FormattedContent`, not raw `EvenniaMessage`.
>
> **#2166 multi-character attention — DONE.** A player running several PCs at
> once gets background-character attention routing, entirely client-side and
> per-PC scoped: `GameTopBar`/`GameWindow` badge each alt character by tier
> (`sessionAttention` — red numeric for a direct whisper/@-target, muted dot
> for ambient activity, active character excluded); an unseen background
> whisper fires a switch-through toast; duel challenges and scene action
> (consent) requests addressed to ANY played character surface account-wide
> and act/respond **as the addressed character**, not whichever PC happens to
> be active (`DuelChallengeNotifier` fix + new `ConsentAttentionNotifier`,
> backed by a new `role=incoming` filter on `/api/action-requests/`); and
> every composer carries a standing "speaking as" identity chip. See
> `docs/systems/scenes.md`'s "#2166 multi-character attention" subsection.

- **Rich text editor** — DONE. `RichTextInput` (toolbar, shortcuts, color picker,
  `@name` autocomplete) composes into scenes on `/game`; the feed renders it via
  `FormattedContent`, not the legacy raw `EvenniaMessage` log
- **Smart input composer** — DONE. `ModeSelector` (pose/say/emit/whisper/tabletalk)
  plus action attachment mount on `/game`'s composer, wired to the same
  `useSceneInteractions` session the feed and toolset share; tabletalk is live
  (no longer hardcoded off)
- **Conversation threading** — DONE. `useThreading` (grouping by
  whisper-set/place/target) renders on `/game` as the conversation rail
  (`ConversationRail`, #4129: every conversation on the far left, one selected at
  a time, pages per correspondent, find in this session; the sidebar's
  Conversations mode and #2165's tab strip are gone); per-thread unread counts
  are backed by session last-seen, not stubbed to 0
- **Threaded/chronological reader, read receipts, history browsing, reference
  mode** — DONE (#3759). `ThreadedNarrativeReader` reads the live scene feed and
  historical browsing through the same component: Threads view default-collapses
  all but the most recently active thread (persisted per conversation, stable
  anchors survive font/measure changes and reload — `InteractionReadReceipt`,
  `POST /api/play/read/` including a mark-all-before-snapshot bulk path);
  Chronological view is a flat, windowed (`@tanstack/react-virtual`) alternative
  sharing the same read/collapse state. `PlaySidebar`'s History mode
  (`HistoryNavigator`) browses/searches authorized retained conversations
  (kind/date filters, cursor-paginated `/api/play/conversations/`,
  `/api/play/search/`, `/api/play/context/`) without leaving `/game`; opening a
  result switches the reader into reference mode via `GamePage`'s
  `displaySceneFeed` swap. Dwell-tracked (`IntersectionObserver`) read receipts
  feed per-thread unread counts in the reader. `GET /api/play/threads/` (paginated
  `ThreadSummary` per conversation, with real unread counts) is consumed by the History
  navigator's conversation drill-down (#3772): each readable conversation row carries a
  `Threads` disclosure that lists the conversation's reply threads (opening line, visible
  pose count, unread pill), and opening one switches the reader into reference mode
  anchored at that thread's first visible pose. The endpoint returns reply threads only;
  poses belonging to no thread are not emitted (#3772). See `docs/systems/scenes.md`
  for the endpoint list and `frontend/src/game/CLAUDE.md` for the component
  breakdown. Explicitly out of scope (kept for future work, not silently
  dropped): per-persona thumbnails in messages, richer history search/filter
  tooling.

  **Feeding server read state into the account-wide `attention.ts` badges:
  DONE (#3774).** The gap the previous paragraph flagged (badges stayed
  session-local, so a character's unread state didn't survive a change of
  device) is closed: `account_attention()` (`world/scenes/attention_services.py`)
  computes each of an account's characters' directed-unread count and
  ambient-unread flag server-side, in five queries total, deliberately without
  `InteractionQuerySet.visible_to` (see `docs/systems/scenes.md`'s "Cross-device
  attention counting" section). An open scene attributes to a character by pose
  authorship OR physical presence in its room, so a character present but
  silent still gets the ambient badge (Finding 1, #3774 final review).
  `RosterEntryViewSet.mine` carries the result
  on `MyRosterEntrySerializer` (`unread_direct`/`has_ambient_unread`/
  `attention_as_of_id`); the frontend's `characterAttention()`
  (`frontend/src/game/attention.ts`) adds each session's own live delta on top
  of that baseline, watermarked by `attention_as_of_id` so nothing double-counts,
  and `GameTopBar`/`GameWindow` both call it so a badge is correct even for a
  character with no local session in this browser tab.
- **~~Scene scheduling and discovery~~** — Split into separate concerns:
  - **Events system** (`world/events`) — scheduled RP gatherings with calendar, invitations, room modifications. See [Events roadmap](events.md) and `docs/plans/2026-03-27-events-system-design.md`
  - **Grid presence** — "who's where" on public rooms for organic RP, future graphical map. Separate feature, not part of scenes or events

### Character Setup
- **Persona auto-creation** — Part of broader CG finalization process. When a character finishes creation and enters the game: CharacterIdentity + primary Persona created, starting location assigned, society memberships initialized. See `memory/project_cg_finalization_needs.md`

### Engagement System
- **Kudos/voting/favorites** — InteractionReaction is fully integrated (model, API, frontend, admin, tests) and works well as-is. The future engagement system should design a migration path from InteractionReaction when specced, including data migration, API versioning, and partition SQL updates. Not a pre-emptive refactor
- **Scene-based XP rewards** — Earning XP for participation and quality

### Mechanical Integration
- **Aura farming** — Scene perception feeds into resonance. Dramatic moments literally increase magical power
- **Passive advancement** — Scene participation mechanically advances characters: skill development, relationship building. Certain check types award development points and prevent rust

### Ephemeral Scenes
- **Real-time delivery without persistence** — For ephemeral scenes, push_interaction already handles WebSocket delivery. Need to ensure create_interaction returns None (already does) and push_interaction still sends the payload. May need a separate code path that pushes without persisting.

## Notes
