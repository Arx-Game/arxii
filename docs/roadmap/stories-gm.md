# Stories & GM Tables

**Status:** redesign in progress — Phase 1–5 shipped, but reshaped as groundwork (see Direction below)
**Depends on:** Scenes, Missions, Codex, Relationships, Progression

## Overview
The narrative engine that tracks every character's story arc from CG backstory through every plot beat to retirement or death. GMs manage "tables" of PCs, overseeing their stories and running adventures. GM trust levels determine the scale of impact they can have on the shared world.

## Key Design Points
- **Full arc tracking:** A character's story is traced from CG backstory design through every major plot point. Past entries reference scenes, include player and GM notes, show PC reactions, and track relationship impacts
- **Story beats and steps:** Stories have structured steps summarizing what happened, with links to referenced scenes and mechanical tasks (research needed, enemies to defeat, dungeons to explore, missions to complete)
- **GM Tables:** Virtual tabletop structure. Each GM manages a slice of the world for their assigned PCs. GMs help keep track of PC stories, run adventures, maintain continuity
- **GM progression:** GMs level up through trust ratings, staff promotion, and player feedback. Newbie GMs run low-stakes non-lethal adventures. Higher-tier GMs can run world-changing stories that permanently reshape the setting
- **Task modes:** Story steps can be: missions (solo/async via mission system), research projects (offscreen cron-based rolls), or GM-scheduled sessions
- **Time reconciliation:** Three time modes coexist — canon world time (3:1 game-to-real ratio with character aging), scene time (slow RP pace where 10 minutes IC spans hours of typing), and abstract GM session time (pinned to a specific narrative moment)
- **Coordinated world:** One staffer coordinates all GMs so the game maintains a single connected continuity. Every GM's stories happen in the same world, and actions in one table can affect others
- **Player agency:** Players can reference active stories, see story beats, track what's happening, and have mechanical tasks they can pursue independently between GM sessions

## Direction (2026-05-15): Authoring framework redesign

**The Phase 1–5 model below is groundwork, not the target.** A validated heavy-design pass reshaped the authoring model. The full spec is
`docs/plans/2026-05-15-stories-authoring-framework-design.md` (gitignored;
committed on `feature/stories-authoring-framework-design`). Read it before
any stories work — treat the shipped predicate/DAG model as the substrate
being reshaped, not the spec.

What changes:

- **`Beat` becomes the umbrella**, in place: a `kind`
  (SITUATION / ENCOUNTER / TASK / REQUIREMENT) + an `advances` flag
  (a non-advancing beat is a Tangent — recorded for history, never gates a
  transition). The old flat predicate types demote to the resolution
  sub-config of TASK / REQUIREMENT.
- **Maturity ladder** — `PITCH → OUTLINE → PLOT` on Story / Chapter /
  Episode, fully independent per node. Authoring is a non-linear sketchpad:
  no ordering, parent/child, or DAG-reachability constraints. Orthogonal to
  the existing runtime status.
- **Frontier behavior** — reaching unauthored content yields
  `WAITING_FOR_GM` (infant content seeded ahead → ping owner GM, surfaces
  aged on GM/staff dashboards) or `RESTING` (nothing ahead → deliberately
  ambiguous, never `COMPLETED`). Requires a player-facing
  `Episode.resting_conclusion`.
- **Scope** gains `UNASSIGNED` (creation default; authorable but not
  runnable). Scope is **not** trust-gated. GROUP anchors to the GM table's
  people and/or an optional covenant seam.
- **Risk** is a plain `Beat.risk` integer (no RiskTier model). The trust→risk ladder
  has since arrived (#2000, ADR-0097): non-staff GMs are capped at their
  `GMLevelCap.max_beat_risk`/`allow_custom_stakes` (staff still bypass); see
  `docs/roadmap/gm-system.md`'s "Trust and Feedback" section.
- **Outcomes first (#6146):** a new beat asks what a win and a loss lead to, a beat that
  needs them and lacks them is marked for its GM, and a story can be marked as non-lethal.
- **Per-story OOC notes ledger** (author + timestamp), separate from
  per-node pitch text, never player-visible.

The backbone ran end-to-end at first with every richer beat resolving via
placeholder GM-mark; that placeholder default is gone as of #3565 below.
Sequenced follow-ups (each its own brainstorm):
(1) Mission/Challenge engine via existing `resolve_challenge`,
(2) ✅ Situation/Encounter resolution + Sessions - **session prep on story
beats shipped (#3425)**: `BeatOpponentLine`/`BeatStagedTemplate` let a GM
author an ENCOUNTER beat's opponent roster or a SITUATION beat's staged
situation/challenge templates ahead of the table; `RunBeatAction`
instantiates all of it into the GM's live scene in one call (creates the
`CombatEncounter` + spawns opponents, or places the situations/challenges)
and sets `Scene.running_beat` — the first-class "this scene is running this
beat" pointer #3433/#3434 consume. `GMListRunnableBeatsAction` +
`GMAdjudicationPanel`'s Run Beat tab are the read/dispatch surfaces.
**Completed by #3565** (ADR-0258): the placeholder GM-mark this follow-up
left in place is retired as the default. A SITUATION or TASK beat's body is
now the mission scenario graph, authorable by the story's own Lead GM under
the trust ladder (not staff-only) and run inside the scene via
`RunBeatAction`/`start_scenario_for_scene`, never a solo journal detour; the
party plays it, the terminal option and tier report back to the beat
(`Beat.outcome_key`), and the episode routes on which option and tier fired.
`Beat.predicate_type` now defaults to `OUTCOME_TIER`, not `GM_MARKED` - a
beat resolves from its graph, an encounter, a battle, or a decisive check by
default; GM-marked is the exception a story author opts into for an
out-of-band fact a machine grader cannot see. **Battle prep (#3569):** an
ENCOUNTER beat can now pre-stage a whole battle instead of a freeform
opponent roster - `BeatStagedBattle`/`BeatStagedBattleUnit` (blueprint,
region, party side, unit lines by template/side/place), mutually exclusive
with `BeatOpponentLine` on the same beat. `RunBeatAction` stages the `Battle`
from the blueprint, routes it to the beat (`Battle.story_beat`, so its
conclusion grades this beat and `activate_stakes_for_battle` locks only this
beat's stakes rather than every staked beat sharing the scene), spawns the
authored units, and enlists the running scene's present party on the
declared side - one press instead of the GM working through
`create_battle`/`stage_battle_map`/`spawn_battle_units`/
`enlist_battle_participant` by hand. `BeatFormDialog`'s Opponents/Battle
toggle and the Run Beat tab's "Start siege" affordance are the web surfaces.
Still open: copy-beat/reusable
prep tooling (ruled deferred at #3425 spec time),
(3) consequence + reward computation (where risk numbers gain meaning),
(4) ✅ GM leveling / the trust→risk gating hook (#2000 — see ADR-0097;
the automatic *feedback-driven earning curve* is still deliberately deferred,
promotion is staff-only for now),
(5) covenant entity.

The Phase 1–5 record below remains accurate as a description of what is in
the code - it is the substrate this redesign reshapes. **Exception:** the
Transition `mode` field and `AmbiguousTransitionError` it describes were
removed by #3565 (see "Completed by #3565" above and ADR-0258) - routing is
now fully automatic, the lowest `(order, pk)` eligible transition fires, and
there is no GM_CHOICE mode left to describe.

## What Exists

### Table sheet-update requests (#2631, 2026-07 — built)

The player-proposed / GM-vetoed sheet-change loop (ADR-0155): `gm.TableUpdateRequest`
rides `GMTableMembership` (no table → no requests), with profile-prose rewrites
(background/personality — applied at approval, snapshotted forever into
`character_sheets.ProfileTextVersion` with era + IC-date stamps) and distinction
add/rank-up/remove (table-GM approval creates-and-approves a
`distinctions.SheetUpdateRequest` on the #2628 engine — XP auto-debits at approval, no
player accept step). Review pool: staff or any GM whose table the persona sits at.
REST API + web UI (sheet Updates tab, GM queue, owner/staff-only version timeline).

### Pre-Phase-1 Foundation
- **Trust system:** removed (#3726). `PlayerTrust`, `PlayerTrustLevel` and `StoryTrustRequirement` are gone; nothing ever granted a trust level, so every gate refused everyone. GM authority is `GMProfile.level` (ADR-0097); per-story authority is `StoryParticipation.trusted_by_owner`
- **Feedback models:** StoryFeedback, TrustCategoryFeedbackRating, TrustCategory — fully built. `TrustCategory` survives as the dimension a rating is filed under, feeding the GM evidence view and GM Story Reward XP (#2123)
- **StoryParticipation** — character involvement tracking, fully built
- **Legacy APIs:** Full viewsets and serializers for the pre-Phase-1 Story/Chapter/Episode shape
- **Tests:** Model tests, view permission tests

### Phase 1 Backend Foundation (complete)

The task-gated episode progression engine is fully implemented in `src/world/stories/`.

- **Era model** — temporal metaplot era tag ("Season N" in player-facing UI); partial unique constraint enforces at most one ACTIVE era at a time; `activated_at`/`concluded_at` timestamps; admin-managed
- **Story extended** — added `scope` (CHARACTER / GROUP / GLOBAL), `character_sheet` FK, `created_in_era` FK
- **Chapter / Episode hierarchy preserved** — `Episode.connection_to_next` and `Episode.connection_summary` removed (semantics moved to Transition)
- **Transition** - first-class directed edge between episodes: `source_episode` FK, `target_episode` nullable FK, ~~`mode` (AUTO / GM_CHOICE)~~ (field removed by #3565: routing is now fully automatic, the lowest `(order, pk)` eligible edge always fires), `connection_type` (THEREFORE / BUT), `order` for tie-breaking
- **EpisodeProgressionRequirement** — a beat that must reach `required_outcome` before any outbound transition is eligible (episode-level gate; AND semantics)
- **TransitionRequiredOutcome** — per-transition routing predicate; AND across all rows; OR expressed by multiple transitions
- **Beat** — flat predicate discriminator model with `outcome`, visibility tiers, deadline scaffolding. Phase 1 predicate types: `GM_MARKED`, `CHARACTER_LEVEL_AT_LEAST`
- **BeatCompletion** — append-only audit ledger (beat, character_sheet, outcome, era, gm_notes)
- **EpisodeResolution** — append-only audit ledger (episode, character_sheet, chosen_transition, era, gm_notes)
- **StoryProgress** — per-character pointer into a CHARACTER-owned story's DAG
- **Typed exception hierarchy** - `StoryError` base; concrete: `BeatNotResolvableError`, `NoEligibleTransitionError`, ~~`AmbiguousTransitionError`~~ (removed by #3565 alongside `TransitionMode.GM_CHOICE`), `ProgressionRequirementNotMetError`
- **Services:** `evaluate_auto_beats`, `record_gm_marked_outcome`, `get_eligible_transitions`, `resolve_episode`
- **End-to-end integration test** — Crucible "Who Am I?" scenario. 121 stories tests pass; 626 tests across 5-app regression on fresh DB.

### Phase 2 Backend Completion (Waves 1–12 complete)

All Phase 2 model/service/API infrastructure is implemented. 510 stories tests pass on fresh DB.

**Wave 1 — Foundations:**
- New `BeatPredicateType` values: `ACHIEVEMENT_HELD`, `CONDITION_HELD`, `CODEX_ENTRY_UNLOCKED`, `STORY_AT_MILESTONE`, `AGGREGATE_THRESHOLD`
- New `TextChoices`: `StoryMilestoneType` (STORY_RESOLVED / CHAPTER_REACHED / EPISODE_REACHED), `AssistantClaimStatus` (REQUESTED / APPROVED / REJECTED / CANCELLED / COMPLETED), `SessionRequestStatus` (OPEN / SCHEDULED / RESOLVED / CANCELLED)
- `ProgressionRequirementNotMetError` wired into `get_eligible_transitions` (raises instead of returning `[]` when any gate is unmet)
- `StoryProgress` auto-created during CG finalization
- Legacy `Story.is_personal_story` and `Story.personal_story_character` (ObjectDB FK anti-pattern) dropped

**Wave 2 — GROUP + GLOBAL progress models:**
- `GroupStoryProgress(story, gm_table, current_episode)` — one row per GROUP-owned story; unique per (story, gm_table)
- `GlobalStoryProgress(story, current_episode)` — singleton per GLOBAL-owned story; OneToOneField
- Scope-aware helpers: `get_active_progress_for_story`, `advance_progress_to_episode` in `services/progress.py`
- `AnyStoryProgress` type alias widening all services to all three scope progress types

**Wave 3 — New beat predicate types:**
- `ACHIEVEMENT_HELD` — evaluates against `CharacterSheet.cached_achievements_held`; config field: `required_achievement` FK (achievements.Achievement)
- `CONDITION_HELD` — evaluates against the character's active conditions (`character.conditions.has_template`); config: `required_condition_template` FK (conditions.ConditionTemplate)
- `CODEX_ENTRY_UNLOCKED` — evaluates `CharacterCodexKnowledge.status == KNOWN` per RosterEntry; config: `required_codex_entry` FK (codex.CodexEntry)
- `STORY_AT_MILESTONE` — cross-story dependency with `referenced_story`, `referenced_milestone_type` (STORY_RESOLVED / CHAPTER_REACHED / EPISODE_REACHED), `referenced_chapter`, `referenced_episode`; evaluated without a CharacterSheet so usable in GROUP/GLOBAL owner
- Beat config fields are nullable on the model; `clean()` enforces exactly the right fields for each predicate type

**Wave 4 — Aggregate contribution ledger:**
- `AggregateBeatContribution(beat, character_sheet, roster_entry, points, era, source_note)` — per-character contribution ledger
- `AggregateBeatContributionManager.total_for_beat(beat)` — aggregate sum query
- `AGGREGATE_THRESHOLD` predicate: config field `required_points`; evaluates sum via ledger
- `record_aggregate_contribution(*, beat, character_sheet, points, source_note)` — records contribution, re-evaluates beat atomically, creates GROUP-scoped BeatCompletion if threshold crossed (gm_table FK set, character_sheet null)

**Wave 5 — Deadline expiry lifecycle:**
- `Beat.deadline` — DateTimeField (nullable)
- `expire_overdue_beats(now?)` - idempotent bulk sweep; completes each overdue beat EXPIRED through the shared completion tail (pool, stakes LOSS, contract close, notify), one savepoint per beat
- Lazy invocation in `get_eligible_transitions`: sweeps current episode's overdue beats before evaluating eligibility so routing reflects current deadline state even without a cron

**Wave 6 — Assistant GM claim flow:**
- `AssistantGMClaim(beat, assistant_gm, status, approved_by, rejection_note, framing_note)` model; partial unique constraint prevents duplicate active claims per (beat, assistant_gm)
- `Beat.agm_eligible` BooleanField flag
- Services in `services/assistant_gm.py`: `request_claim`, `approve_claim`, `reject_claim`, `cancel_claim`, `complete_claim`
- `_can_approve` checks Lead GM identity via `story.primary_table.gm_id == approver.pk`; staff override
- Typed exceptions: `BeatNotAGMEligibleError`, `ClaimStateTransitionError`, `ClaimApprovalPermissionError`

**Wave 7 — SessionRequest + Events bridge:**
- `SessionRequest(episode, status, event, open_to_any_gm, assigned_gm, initiated_by_account, notes)` model
- `maybe_create_session_request(progress)` - idempotent; called from write-side services; creates OPEN request when episode has eligible transitions AND GM involvement is required (as of #3565: an UNSATISFIED SITUATION/ENCOUNTER-kind beat someone has to run face-to-face, or an UNSATISFIED GM_MARKED beat - the retired GM_CHOICE transition mode is no longer a reason)
- `create_event_from_session_request(*, session_request, name, scheduled_real_time, host_persona, location_id, description, is_public)` — bridges to events system; transitions request to SCHEDULED
- `cancel_session_request(*, session_request)` — OPEN → CANCELLED
- `resolve_session_request(*, session_request)` — SCHEDULED → RESOLVED

**Wave 8 — API ViewSets (base CRUD):**
- `GroupStoryProgressViewSet` — Lead-GM-gated writes; member-filtered queryset
- `GlobalStoryProgressViewSet` — reads for all authenticated; writes staff-only
- `AggregateBeatContributionViewSet` (read-only) — player sees own; story owner sees all; staff sees all
- `AssistantGMClaimViewSet` (read-only) — AGM sees own; story owner sees beat-level; staff sees all
- `SessionRequestViewSet` (read-only) — participant-filtered per scope; staff sees all
- `BeatViewSet` — full CRUD; `BeatSerializer` expanded with all Phase 2 predicate config fields; `validate()` mirrors `Beat.clean()` for 400s on predicate-type invariant violations
- New permission classes and filter classes registered in `urls.py`

**Wave 9 — Story log visibility-filtered serializer:**
- `serialize_story_log(story, requester_role)` — builds ordered log of chapters/episodes/beats with role-gated visibility (SECRET beats hidden for players; HINTED shows `player_hint` only; VISIBLE shows `player_resolution_text` once resolved)
- `/api/stories/{pk}/log/` custom action on StoryViewSet

**Wave 10 — Dashboard endpoints:**
- `/api/stories/my-active/` — player dashboard: all active CHARACTER-owned stories for the requester's character, with status one-liner per story
- `/api/stories/gm-queue/` — Lead GM dashboard: episodes across all tables where progression requirements are met and at least one transition is eligible; ordered by staleness
- `/api/stories/staff-workload/` — staff view: all active stories across all tables with scope and GM attribution
- `compute_story_status_line(progress)` — service function producing human-readable status string for player dashboard

**Wave 11 — Action endpoints:**
- ~~`POST /api/stories/{pk}/resolve-episode/` - fire `resolve_episode` with optional `chosen_transition`~~ (moved to `POST /api/episodes/{pk}/resolve/` and lost `chosen_transition` by #3565 - routing is fully automatic)
- `POST /api/beats/{pk}/mark/` — `record_gm_marked_outcome` (GM-gated)
- `POST /api/beats/{pk}/contribute/` — `record_aggregate_contribution` (participant-gated)
- `POST /api/assistant-gm-claims/{pk}/approve/` / `reject/` / `complete/` — AGM claim lifecycle transitions
- `POST /api/session-requests/{pk}/create-event/` — bridge to events system
- `POST /api/stories/expire-beats/` — staff-only cron trigger for `expire_overdue_beats`

**Wave 12 — Integration test + docs:**
- `test_integration_phase2.py` — comprehensive GROUP-owned integration test walking all 5 new predicate types, aggregate contributions, deadline expiry, AGM claim flow, and cross-story STORY_AT_MILESTONE reference
- Roadmap, systems index, and MODEL_MAP updated

### Phase 3 Backend Completion (Waves 1–9 complete)

Real-time reactivity: six mutation-time hooks flip beats when gameplay state changes, login catch-up covers offline mutations, and a new general-purpose `world.narrative` app carries IC messages (story updates, atmosphere, visions, happenstance) to characters online and offline.

**Wave 1 — `world.narrative` app foundation:**
- New `world.narrative` app registered under `INSTALLED_APPS`, typed apps list, and `tools/check_type_annotations.py`
- `NarrativeCategory` TextChoices: STORY / ATMOSPHERE / VISIONS / HAPPENSTANCE / SYSTEM
- `NarrativeMessage(body, ooc_note, category, sender_account, related_story, related_beat_completion, related_episode_resolution, sent_at)` — immutable after send
- `NarrativeMessageDelivery(message, recipient_character_sheet, delivered_at, acknowledged_at)` — join table; one message fans out to many recipients; unique per (message, recipient)
- `send_narrative_message(...)` service: atomic create + real-time push to puppeted recipients via `character.msg()` with `|R[NARRATIVE]|n` color tag; offline recipients stay queued
- `deliver_queued_messages(sheet)` — drains queued deliveries at login
- Read API: `GET /api/narrative/my-messages/` (paginated, filterable by category/related_story/acknowledged), `POST /api/narrative/deliveries/{id}/acknowledge/`

**Wave 2 — Stories reactivity service module + story-join snapshot:**
- New `stories.services.reactivity` module exposing five external entry points: `on_character_level_changed` / `on_achievement_earned` / `on_condition_applied` / `on_condition_expired` / `on_codex_entry_unlocked` — each invalidates the relevant cached_property and re-evaluates auto-beats across the character's active stories in all three scopes
- Internal entry point `on_story_advanced(story)` used by Wave 4 cascade
- `create_character_progress` / `create_group_progress` / `create_global_progress` helpers in `services/progress.py` — each creates the progress row and immediately evaluates auto-beats to catch retroactive matches (character already has achievement when story is created)
- `finalize_gm_character` uses `create_character_progress` instead of `StoryProgress.objects.create`

**Wave 3 — External mutation hook wiring:**
- `achievements.services.grant_achievement` fires `on_achievement_earned` for each newly-created CharacterAchievement (idempotent)
- `conditions.services.apply_condition` and `bulk_apply_conditions` fire `on_condition_applied` after ConditionInstance creation
- `conditions.services.remove_condition` fires `on_condition_expired` after instance delete
- `codex.models.CharacterCodexKnowledge.add_progress` fires `on_codex_entry_unlocked` when status transitions from UNCOVERED to KNOWN
- Task 3.1 (progression → stories level-up hook) deferred: no production `CharacterClassLevel` mutation site exists yet; the reactivity entry point is in place for future wiring

**Wave 4 — Internal cascade on `resolve_episode`:**
- `resolve_episode` calls `on_story_advanced(progress.story)` after committing the EpisodeResolution. The hook scans beats with `predicate_type=STORY_AT_MILESTONE` referencing the advanced story and re-evaluates any progress currently on those beats' episodes. Closes the cross-story gate auto-clears design requirement.

**Wave 5 — GROUP/GLOBAL "ANY member" auto-evaluation:**
- `ACHIEVEMENT_HELD`, `CONDITION_HELD`, `CODEX_ENTRY_UNLOCKED`, `CHARACTER_LEVEL_AT_LEAST` now auto-detect for GROUP/GLOBAL owner — the beat flips SUCCESS when any active group member (GROUP) or story participant (GLOBAL) satisfies the predicate. SUCCESS is sticky: a member leaving does not un-flip the beat.
- Reuses the per-sheet predicate helpers so semantics match CHARACTER owner exactly.

**Wave 6 — Stories → narrative integration:**
- New `stories.services.narrative` module composes and fans out `NarrativeMessage` deliveries after BeatCompletion and EpisodeResolution rows are committed
- All three BeatCompletion creation sites (auto-eval, GM-mark, aggregate-threshold crossing) and `resolve_episode` call the notifier
- Beat bodies default to `player_resolution_text`; episode resolution bodies use `transition.connection_summary` with fallback to `episode.summary`
- Recipients resolve per scope: CHARACTER → owning sheet; GROUP → `characters_seated_for` the story at its table; GLOBAL → active StoryParticipation members' sheets

**Wave 7 — Login catch-up:**
- `stories.services.login.catch_up_character_stories(character)` re-evaluates active stories and delivers queued narrative messages
- `Character.at_post_puppet` calls the catch-up service after session puppeting — safety net for any mutation whose real-time hook didn't fire (direct admin action, data import, race condition)

**Wave 8 — Progression-side cache invalidation:**
- No-op for Phase 3: no production service mutated `CharacterClassLevel` yet at the time.
  That stopped being true in June (#1352/#1368), when `apply_class_level_advance` shipped
  as the shared in-play advancement spine. It now calls the reactivity hook directly
  (#3004) — see "Pending Wiring" below, which this closes.

**Wave 9 — End-to-end integration test:**
- `test_integration_phase3.py` — single scenario walking offline mutation → login catch-up → condition apply → resolve_episode cascade → atmosphere message → offline queue → next login delivers. Exercises the complete reactivity + narrative-integration surface.

### Phase 4 Frontend Foundation (complete)

The full React UI for the stories + narrative backend is implemented in
`frontend/src/stories/` and `frontend/src/narrative/`. All 12 waves shipped.

**`frontend/src/narrative/` — IC message delivery UI:**
- API client and React Query hooks for `/api/narrative/my-messages/` and
  `/api/narrative/deliveries/{id}/acknowledge/`
- Inline narrative message rendering in the main game text feed — light red
  visual treatment for `|R[NARRATIVE]|n` tagged messages
- Messages section embedded in the character-sheet page — browseable history
  with category filter and unread-first ordering; acknowledge button per message
- Unread counter badge in the top-level navigation, decrements on acknowledge
- 15 Vitest unit tests covering components and queries

**`frontend/src/stories/` — full player, GM, and staff UI:**
- Player active-stories list (`MyActiveStoriesPage`) — scope group sections
  (Personal / Group / Global) with filter chips
- Story detail page (`StoryDetailPage`) — current episode panel, beat list
  with aggregate progress bar for `AGGREGATE_THRESHOLD` beats, story log
  timeline (visibility-filtered per player/GM role), session-request status
- Aggregate-contribute action dialog (`ContributeBeatDialog`)
- Session-request flow UI: open-to-any-GM and schedule-with-my-GM; status
  card showing request state + scheduled event date
- Lead GM queue dashboard (`GMQueuePage`) — episodes ready to run with scope
  filter, pending AGM claims, assigned session requests
- Mark-beat dialog (`MarkBeatDialog`) for `GM_MARKED` beats
- ~~Resolve-episode dialog (`ResolveEpisodeDialog`), transition selection for
  `GM_CHOICE` episodes~~ removed by #3565: routing is fully automatic now, so
  `EpisodeReadyCard` shows an "Advance episode" button instead of a transition
  picker
- Approve/reject AGM claim dialogs (`ApproveClaimDialog`, `RejectClaimDialog`)
- Schedule-session dialog (`ScheduleEventDialog`) bridging session requests to
  the events system
- AGM opportunities page (`AGMOpportunitiesPage`) — browse + request-claim flow
- My AGM claims page (`MyAGMClaimsPage`) — status tabs, cancel/complete actions
- Staff workload dashboard (`StaffWorkloadPage`) — top-line stat cards, per-GM
  queue depth table, stale stories table, frontier stories table, manual
  expire-overdue-beats action
- Story author editor (`StoryAuthorPage`) — full CRUD for Story / Chapter /
  Episode / Beat / Transition; predicate-type-driven beat config form;
  progression requirements editor; episode DAG visualization (React Flow,
  read-only with frontier highlighting)
- Role-gated navigation: player / GM / staff / author sections visible to the
  right audience; unread-narrative badge wires into the nav
- **GMing nav group (#4188):** a header dropdown for story design and tracking
  (Dashboard, Story Builder, Tables, Lead GM Queue; a Staff section with Story
  Workload), gated on `account.is_gm || is_staff`, with one count on the trigger
  from `GET /api/gm/attention/`; the GM Dashboard opens on a "Needs attention"
  strip of the same counts, each a door (`WaitingOnYouStrip`); World holds only
  lore; the loose top-bar Story Workload link is gone (ADR-4188). A player and staff
  without a GM profile find Tables in the Story menu, and the Dashboard links to Story
  Author beside Story Builder (#5788)
- Lazy routing: all page-level imports use `React.lazy()` for route-level code
  splitting
- Error boundaries at the page level for graceful fallbacks
- 173 Vitest unit tests across stories components and queries
- Playwright e2e smoke tests: `e2e/stories-player.spec.ts` (12 tests) and
  `e2e/stories-gm.spec.ts` (20 tests) — verify all routes render without JS
  crash, asset integrity, and no uncaught exceptions

**Known Phase 4 gotchas (for future contributors):**
- `spectacular` cannot introspect `APIView`-based dashboard endpoints (the
  `my-active`, `gm-queue`, `staff-workload` views). Types for these were
  authored manually in `stories/types.ts` rather than generated.
- `account.is_gm` in the `/api/user/` payload says whether the account holds a
  `GMProfile` (#2004) and gates the GMing nav group (#4188); the GM pages still
  render their own "not a GM" fallback on a 403.
- `StaffRoute` wraps staff-only pages; `ProtectedRoute` wraps player/GM pages.
  Unauthenticated access redirects to `/login` — e2e smoke tests account for
  this by verifying crash-free rendering rather than requiring live auth.

### Phase 5: GM/Staff Workflow (complete — Waves 0–14)

Phase 5 made GMs and staff capable of running the game from the web UI.
All 14 waves shipped across two sessions.

**Group A — Table management (Waves 0–3):**
- `GMTableViewSet` and `GMTableMembershipViewSet` — full CRUD with role-aware
  permission classes (`IsGMTableOwnerOrStaff`, member-filtered queryset)
- `Story.primary_table` mutation: `assign-to-table` and `detach-from-table`
  custom actions on `StoryViewSet`; `detach_story_from_table` service
- `leave_table` auto-detaches CHARACTER-owned stories non-destructively when a
  player leaves a table (stories enter "seeking GM" state)
- Guest story-membership without table-membership: Lead GM can add an outsider
  as a story participant

**Group B — Story withdrawal + GM re-offer (Wave 3):**
- `StoryGMOffer(story, offered_to, offered_by_account, message, status, response_note, responded_at)` model with partial unique constraint on PENDING pairs
- Services: `offer_story_to_gm`, `accept_story_offer`, `decline_story_offer`, `withdraw_story_offer`
- `StoryGMOfferViewSet` with offer / accept / decline / withdraw actions
- Frontend: `ChangeMyGMDialog` on player story detail; `MyStoryOffersPage` GM offer inbox; `OfferRow` component

**Group C — GM ad-hoc messaging (Wave 7 backend, Wave 8 frontend):**
- `Gemit(body, sender_account, related_era, related_story, sent_at)` — staff-broadcast record; persistent for retroactive viewing; pushed to all sessions via `SESSION_HANDLER`
- `UserStoryMute(account, story, muted_at)` — per-user notification suppression (muted delivery rows still created; only real-time push is skipped)
- `broadcast_gemit(body, sender_account, related_era, related_story)` service — creates Gemit + pushes to all online sessions in `|G[GEMIT]|n` green
- `send_story_ooc_message(story, sender_account, body)` service — fans out `NarrativeMessage(category=STORY)` to all scope-appropriate participants; respects UserStoryMute for real-time push
- Frontend: `SendGemitDialog` (staff), `SendStoryOOCDialog` (Lead GM/staff), `GemitRenderer` (inline green display), `MuteStoryToggle` (bell icon on StoryDetailPage), `MuteSettingsPage` (`/narrative/mute-settings`)

**Group C-ext — Browse Stories public directory (Wave 9):**
- `BrowseStoriesPage` (`/stories/browse`) — public directory listing all stories the requester can see, grouped by scope with filter chips; backend visibility enforced by existing queryset

**Group D — Era lifecycle (Wave 6):**
- `advance_era(next_era)` — atomically concludes the current ACTIVE era and activates the UPCOMING era; `EraAdvanceError` for bad state transitions
- `archive_era(era)` — marks an ACTIVE era CONCLUDED without advancing to a new one; idempotent on already-CONCLUDED eras
- `EraViewSet` with `advance` and `archive` custom actions (staff-only); `EraSerializer` with status read-write
- Frontend: `EraAdminPage` (`/stories/eras`, staff) — era list with advance/archive actions and era detail showing tagged stories

**Group E — Table bulletin board (Waves 10–11):**
- `TableBulletinPost(table, story|null, author_persona, title, body, allow_replies, created_at, updated_at)` — top-level posts authored by GM/staff only; story-scoped posts visible to story members; table-wide posts visible to all table members
- `TableBulletinReply(post, author_persona, body, created_at, updated_at)` — any qualifying viewer can reply if `allow_replies=True`
- Services: `create_bulletin_post`, `reply_to_post`, `edit_bulletin_post`, `delete_bulletin_post`
- `TableBulletinPostViewSet` and `TableBulletinReplyViewSet` with story-scoped permission enforcement
- Frontend: `TableBulletin` component on `TableDetailPage` — section selector (Table-Wide / per-story); `BulletinPostCard` with inline replies; `CreateBulletinPostDialog` (GM/staff); inline edit/delete for GM/staff

**Group F — Phase 4 polish deferrals (Waves 12–13):**
- `BeatSerializer.can_mark` computed field — client-side button gating; replaces optimistic-rendering hack
- `BeatCreateBody` / `BeatUpdateBody` explicit types — replaces `Partial<Beat>` in API client and form
- DAG drag-to-add-transitions — `onConnect` handler + transition-create-on-drop in React Flow edit mode
- `POST /api/stories/transitions/{id}/save-with-outcomes/` — atomic create-or-update Transition + TransitionRequiredOutcome rows in one request
- `TransitionFormDialog` two-phase save with rollback — create transition; if outcome creation fails, delete the transition
- Mobile-responsive layout polish across stories / tables / narrative pages

**Wave 14 — End-to-end integration test + docs:**
- `test_integration_phase5.py` — 18-step scenario walking era lifecycle, table creation + membership, story assignment + withdrawal + GM offer, beat authoring + session resolution, narrative messages (story OOC + gemit + mute), table bulletin posts + replies, member self-leave with auto-detach
- Playwright e2e smoke tests: `e2e/tables.spec.ts`, `e2e/era-admin.spec.ts`, `e2e/bulletin.spec.ts` — crash-free rendering for all Phase 5 routes
- App.tsx: Phase 5 routes registered (`/tables`, `/tables/:id`, `/stories/eras`, `/stories/browse`, `/stories/my-offers`, `/narrative/mute-settings`)
- MODEL_MAP regenerated; CLAUDE.md files updated for tables, narrative, stories
- 761+ backend tests; 938+ frontend Vitest tests; Playwright smoke tests across all new routes

### #2001 — Story-asset custody + cross-GM clearance (complete)

GM-authorable protection for a story's load-bearing assets (NPCs, items, factions,
locations, custom subjects), plus a real GM-to-GM permission path to borrow another
story's protected asset for a crossover.

- `StoryProtectedSubject` (replaces the NPC-only `StoryNPCDependency`) generalizes to
  the full `StakeSubjectKind` vocabulary; `CustodyClearance` is the request/grant/deny/
  escalate/resolve/revoke lifecycle (`CustodyScope`: appear < harm < remove)
- `check_subject_custody` (`world.stories.services.custody`) is the single seam every
  enforcement point calls: the NPC death guard, `StakeSerializer` staking validation,
  `StakeResolution` writer fire-time recheck, and `add_opponent` opponent-spawning
- API: `/api/protected-subjects/` (owner/lead-GM CRUD, soft-deactivate), `/api/custody-clearances/`
  (list/create + grant/deny/escalate/resolve/revoke actions); identity-based clearance
  requests (`subject_kind` + typed ref) close a pk-discoverability gap for a requester
  who only knows the custodian's username (ADR-0099)
- Telnet: `story protect`, `story clearance` (`src/commands/story.py`)
- Frontend: `ProtectedSubjectsPanel` (StoryAuthorPage tab), `ClearanceInbox`
  (GMQueuePage section), `RequestClearanceDialog` + the grant/deny/escalate/resolve/
  revoke action components
- ADR-0098 (custody vs. player boundaries axis), ADR-0099 (identity-based clearance
  requests); full detail in `docs/systems/custody.md`

### #2119 — Player→GM recruitment loop: covenant-scoped GM requests (complete)

A covenant that wants a GM had no discoverable action anywhere, web or telnet — the only
path was a GM proactively authoring a GROUP-owned story via admin. Closes that gap for
journey 2 (form a covenant → recruit a GM → play) without imitating `StoryGMOffer`'s
web-only pattern.

- `GroupStoryRequest(covenant, requested_by_account, message, status, claimed_by,
  created_story, responded_at)` — a covenant officer's open, broadcast ask (not directed
  at one GM, unlike `StoryGMOffer`); one PENDING request per covenant (partial unique)
- `CovenantRank.can_request_gm` — new rank capability gating who may author a request,
  deliberately separate from `can_invite` (`can_request_gm_for_covenant` service)
- Services: `request_gm_for_covenant`, `claim_group_story_request` (creates the GROUP
  `Story` + `GroupStoryProgress`, seats every active `CharacterCovenantRole`'s persona at
  the claiming GM's table via the existing `join_table` — no `GMTableMembership` schema
  change), `withdraw_group_story_request`
- Three REGISTRY Actions (`RequestGMForCovenantAction`/`ClaimGroupStoryRequestAction`/
  `WithdrawGroupStoryRequestAction`) dispatched through the generic
  `POST /api/actions/characters/<id>/dispatch/` endpoint — **not** a bespoke `@action`,
  which is precisely why `StoryGMOffer` never got a telnet verb; this flow works
  identically from web and telnet from day one
- Read-only `GroupStoryRequestViewSet` (`/api/group-story-requests/`); `GMQueueView`/
  `GMDashboardView` gain `open_group_requests` (visible to any GM, not scoped to their
  existing tables/stories)
- Telnet: `covenant request-gm`/`withdraw-gm-request` (`commands/covenant.py`), `gm claim
  <request-id>` + an "Open group requests" dashboard line (`commands/gm_ops.py`)
- Frontend: `GroupStoryRequestPanel` on `CovenantDetailPage` (Request/Withdraw, gated on
  `viewer_capabilities.can_request_gm`); "Open Group Requests" section with a Claim
  control on `GMDashboardPage`
- Full detail: `docs/systems/stories.md`'s "Player→GM recruitment loop" section

## What's Needed for MVP

### Phase 6+

All MVP-blocking items from Phase 5's "What's Needed for MVP" section have landed. Remaining items are either blocked on other systems or represent quality-of-life improvements:

- ~~Organization chat channels~~ — SHIPPED (#3299): every non-covert organization has an ORG player channel (`docs/systems/channels.md`). Covenant chat is still open: covenant-backed orgs get no channel, because covenant membership is not `OrganizationMembership`
- **DAG advanced editing** — multi-select, copy/paste, layout templates, drag-position persistence; Phase 5 delivered drag-to-add; richer graph editing is Phase 6+
- **Cross-table GM availability marketplace** — the *player→GM* discovery direction shipped as #2119 (`GroupStoryRequest`, a covenant's broadcast ask any GM can browse/claim). A GM-directed (browse *players*/covenants wanting a GM, headhunting a specific one) direction remains a possible follow-up with no evidence of demand yet.
- **Notification settings UI beyond story mute** — per-category toggles for atmosphere / visions / happenstance / system; Phase 6+
- **Persona ID in account payload** — for GM/staff persona selection (surfaces in `TableBulletin` `gmPersonaId` stub); requires account payload expansion
- **Profile-driven role-aware navigation** — eliminate 403 fallbacks for GM-only routes; requires GMProfile presence in the account payload

### Pending Wiring (backend) — DONE (#3004)

**`on_character_level_changed` is now wired into production.**

`world.progression.services.advancement.apply_class_level_advance` — the shared
in-play advancement spine both the Ritual of the Durance
(`advance_class_level_via_session`) and Audere Majora (`cross_threshold`) write
through — calls `stories.services.reactivity.on_character_level_changed(sheet)`
right after invalidating the sheet's class-level cache. One call covers both
in-play paths. `world.classes.set_primary_class_level` (the CG/seed-time upsert)
deliberately does **not** call it — it runs outside story participation.

`CHARACTER_LEVEL_AT_LEAST` beats now flip in real time on an in-play advance, in
addition to login catch-up (`catch_up_character_stories`) and retroactive match
on new story progress.

### Canon-review request loop + GLOBAL-owned gate — DONE (#3304)

The #2003 canon-review lifecycle (`CanonReview`, `CanonReviewViewSet`,
`story_is_cleared` gating) shipped with no production caller ever creating a
review row — a Lead GM setting `story scope <id>=regional|world` produced a
tier that could only clear via a staff hand-created row in Django admin.
`ensure_canon_review_for_story(story, gm_profile)` (`canon_review.py`) closes
the loop: the web impact-setting path, telnet `story scope`, and the
escalation-aware readiness check now all request (and, for a REGIONAL tier
and an auto-clearing GM level, immediately system-clear) a review. See
`docs/systems/stories.md`'s "Review-request loop (#3304)" section for the
full seam-by-seam breakdown.

`allow_global_scope_authoring` (`GMLevelCap`) was similarly unconsumed outside
factories/admin — GLOBAL-owned story authoring is now gated on it at the
`assign-to-owner` owner<->target invariant, with the usual staff bypass and
most-restrictive (refuse) fallback when no cap row exists.

The staff-facing side landed too: `pending_canon_reviews` was already computed
by `StaffWorkloadView` but never rendered — `PendingCanonReviewsPanel` on
`StaffWorkloadPage` now lists the pending queue and wires
`CanonReviewViewSet`'s `clear`/`changes` actions.

### Beat form parity: required-mission authoring from the form - DONE (#3562)

The `Beat.required_mission` seam was live end to end (#1757,
`world.missions.services.beat.on_mission_complete_for_beat`, called from
`services/resolution.py`'s terminal handler) but GM-facing authoring UI to
set it existed only via a shell/admin round-trip. `BeatFormDialog` now shows
a `required_mission` picker (`EntitySearchField` over
`listMissionTemplates`/`getMissionTemplate`) for SITUATION/TASK beats, kind-
gated so switching a beat's kind away clears the picker's state rather than
silently carrying a stale FK. `BeatSerializer.validate` caps a non-staff
GM's `required_mission` write to their own `scenario_scope_q` (the same
scope the Missions Studio API enforces, #3565) - a GM cannot assign a
mission through a beat that they couldn't have authored directly.

The same pass closed every other gap between `BeatSerializer` and
`BeatFormDialog`: the form now authors all nine predicate types (adding
`faction_standing_at_least`), `target_level`, and the three consequence
pools (`success_consequences`/`failure_consequences`/`expired_consequences`)
via a new `ConsequencePoolPicker` with a resolved-entries preview
(`GET /api/magic/consequence-pool-catalog/?scope=beat`, `GET
/api/magic/consequence-pool-catalog/{id}/`); risk is offered up to the
caller's own `GMLevelCap.max_beat_risk`
(`GMProfileMineSerializer.max_beat_risk`, staff get the top of the ladder)
rather than being staff-only; a `GET /api/beats/{id}/readiness/` strip
surfaces `is_ready`/`problems`/`advisories`/`effective_risk`; and an open
stakes-contract activation renders a lock banner and disables the fields
`BeatSerializer.validate` locks server-side (`risk`, `target_level`, the
three consequence pools). `StoryFormDialog` gained the matching `privacy`
select (public/private/invite_only). See `docs/systems/stories.md`'s
authoring section and `docs/systems/stakes.md`'s readiness section for the
full detail.

### Routing rules surfaced on the graph and the tree - DONE (#3563)

Routing had already gone fully automatic in #3565 (the lowest authored
`(order, pk)` eligible outbound transition fires, never a runtime GM pick), but
the GM authoring `TransitionRequiredOutcome` rows had no way to see, before a
session ever runs, whether a beat or stake outcome had no accepting transition
(a dead end) or whether two transitions could both be eligible at once (an
ambiguity the lowest-order one would silently win). `services/routing.py`
answers both questions up front: `routing_report(episode)` /
`routing_reports_for_episodes(ids)` build a `RoutingReport`, advisory only, that
never blocks saving or resolving. The report surfaces as `routing_problems` on
`EpisodeListSerializer` and `EpisodeDetailSerializer` (the list view preloads
one report per page rather than one query per episode) and as
`routing_ambiguous` on detail, all GM-only, gated the same way as the rest of
the authoring text. `TransitionSerializer.required_outcomes` now nests each
row's routing rule (beat title, stake summary) so a rule renders without a
second fetch. On the frontend, `EpisodeDAG`'s edges carry the rule text as a
hover label and nodes with problems carry a marker; `StoryAuthorTree` prints
the rule text under each transition row and a destructive badge on episode rows
with problems. No migration - the report reads existing rows. See
`docs/systems/stories.md`'s Transition section for the dead-end/ambiguity
mechanics and the Visibility Contract for the gating.
