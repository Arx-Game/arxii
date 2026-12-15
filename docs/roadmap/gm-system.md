# GM System

**Status:** in-progress (Phase 1 backend complete)
**Depends on:** Staff Inbox & Player Submissions (prerequisite), Stories, Roster, Scenes

## Overview
The infrastructure for player GMs to run stories, manage tables of PCs, create roster characters, grant rewards, and progress through a trust-based level system. Staff coordinates the overall game with unrestricted tooling; GMs operate within level-appropriate caps.

## Key Design Points

### GM Identity
- **GMCharacter typeclass** — in-game object that can occupy rooms and interact with PCs. No vitals, not attackable, not a combat target, configurable approachability (who can start conversations). Puppetable by the GM's account.
- **StaffCharacter typeclass** — separate typeclass for staff (not a subclass of GM). Similar "can't be attacked" immunity but exists to host custom staff tooling commands (replacing Django admin workflows for most operations). Orthogonal to GM storytelling behavior.
- **NPCs are not the parent class** — regular NPCs have vitals and are attackable. GM/Staff characters are exceptions to that default, not extensions of it.

### GM Levels (five tiers + staff)
1. **Starting GM** — minimum approved, very limited scope and rewards
2. **Junior GM** — small scope, some independence
3. **GM** — normal operational level
4. **Experienced GM** — broader scope, world-impact stories allowed
5. **Senior GM** — near-staff privileges, can mentor others
6. **Staff** — above all levels, unrestricted

Progression is driven by player feedback/upvotes tied to stories run and how players received them — an upvote system tangentially related to kudos. Exact progression curves and reward caps are late design; early implementation just has the level enum and permission hooks.

### GM Applications
- Players apply to become GMs (motivations, experience, availability)
- Applications are their own model in the `gm` app; they show up in the **staff inbox** alongside other submission types for triage
- Staff approves/denies from the shared jobs hub
- On approval: account gains a GMProfile, GM commands unlocked, abbreviated CG flow creates their GMCharacter

### GM Tables
- A **GMTable** is a container linking one GM to a set of PCs and active stories
- Table membership: PCs are assigned (primary GM responsibility), one GM owns
- PCs can participate in stories run by other GMs (storyline relationship, not table relationship)
- Lifecycle: create, rename, archive
- **Ownership transfer** — staff can reassign a table when a GM quits or idles out
- **Surrender** — a GM can voluntarily give up a story or a table
- **Idle detection** — track GM activity; staff tooling to reassign idle tables

### Roster Character Creation (GM-owned)
- GMs create new roster characters scoped to their table (gated by level)
- Created characters go through the normal roster application flow
- GM approves/denies applications to their table's roster (via their own job queue)
- **Site-wide staff approval shipped (#3265):** `RosterApplicationViewSet` +
  `/staff/roster-applications` give staff a review queue for applications to any
  staff-authored roster character. The table-scoped GM job queue frontend (a GM
  seeing only applications to their own table) remains open - see #3268.
- **Invite codes** — GM sends an out-of-game invite code (email); new player signs up and can claim the character during registration. Crucial for recruitment — brings in players who aren't on the game at all.

### Stories (GM's role only — stories app owns itself)
The stories app is separate and large. From the GM system's perspective, we only care about GM roles and permissions on stories:
- **Primary GM** — responsible for a PC's main storyline
- **Story author** — created and owns a story
- **Story advancer** — permission to create beats/advance a story
- **Story participant** — can run sessions for but does not own

The GM system defines these role relationships; the stories app uses them for permission checks when a GM tries to create beats, schedule sessions, or resolve tasks.

### Rewards and Gating
- GMs can grant XP, items, codex entries, legend
- All capped by GM level (exact caps are late design)
- Every grant is audit-logged (who gave what to whom, when, why, which story)
- Anti-abuse tracking: per-GM/per-week caps, unusual patterns flagged to staff
- Rewards tie into existing XP/codex/kudos systems, not a new reward pipeline

### GM Story Reward — GMs earn XP too ✅ (#2123)
The section above is about GMs granting rewards *to players*. This one is the opposite
direction: **GMs earning XP for themselves** by running stories — the incentive engine
that makes GM-ing pay enough to pull players into GMing for each other (ADR-0109: "XP
unlocks, never grants" makes XP scarce, so this is the pull). Built:

- `world.gm.services.award_gm_story_reward(*, gm_profile, players_served, per_player_xp,
  event_cap, description) -> XPTransaction | None` — the single choke point. Never
  raises (log-and-continue); every convergence point below calls it the same way.
- Every award value is a proper column on the `GMRewardConfig` singleton (pk=1,
  `load()`), never a module constant — staff-tunable in admin, seeded via the `gm`
  cluster seeder: `beat_xp_per_player`/`beat_xp_cap`, `episode_xp_per_player`/
  `episode_xp_cap`, `story_completion_xp_per_player`/`story_completion_xp_cap`,
  `weekly_reward_cap`, `feedback_xp_per_rating_point`.
- `GMWeeklyRewardTracker` (mirrors `journals.WeeklyJournalXP`'s get-or-reset-by-week
  shape) bounds total award XP per GM per `GameWeek`, regardless of which event kind
  fired it.
- Four convergence points, all riding real, reviewable story artifacts — never
  self-attested activity: a GM-marked beat (`record_gm_marked_outcome`, `resolved_by`
  param — the actual marking GM, Lead or an approved Assistant GM, never silently the
  Lead), a resolved episode (`resolve_episode`, alongside the existing
  `touch_gm_activity` stamp), a completed story (`complete_story`, credits
  `story.primary_table.gm`), and a positive story-feedback rating on GM performance
  (`world.stories.services.feedback.submit_story_feedback` — a served participant only,
  never a spectator; self-feedback already excluded upstream).
- Award magnitude scales by players served (`world.stories.services.gm_rewards
  .players_served_for_owner`, capped at 8 for GROUP owner) and event weight (beat <
  episode < story completion) — never flattened to a boolean. A GM running their own
  solo CHARACTER-owned arc is a self-dealing no-op.
- Machine-graded combat/mission outcome tiers (`record_outcome_tier_completion`) never
  award — that path never passes a GM identity through, by construction.

### Trust and Feedback ✅ (#2000)
- **`GMProfile.level` is the canonical trust ladder** — see ADR-0097. `GMLevelCap`
  (one row per `GMLevel`, seeded via `seed_default_gm_level_caps`) holds the
  per-level caps: `max_beat_risk`, `allow_custom_stakes`,
  `allow_global_scope_authoring`, `auto_clear_regional`, `max_story_areas`,
  `max_story_rooms_per_area`, `max_story_npcs`, and `allow_item_rewards`
  (#3566 - may author ITEM-sink `StakeRewardLine`s, seeded `True` for
  EXPERIENCED and SENIOR only). Staff-tunable in admin, not hardcoded.
- **Advancement is staff-only and audited** — `world.gm.services.promote_gm` is the
  only path that changes `profile.level` (promotion or demotion); every call writes a
  `GMLevelChange` row (old level, new level, `changed_by`, `reason`). No automatic
  feedback-driven promotion yet (deliberately deferred — see ADR-0097).
- **Evidence for the promotion decision** — `gm_evidence_summary(profile)` aggregates
  stories currently running, beats completed by risk tier, feedback by trust category,
  and the `GMLevelChange` audit trail, for a staff reviewer deciding on a level change.
- **API** — `GMProfileViewSet.promote` (`POST /api/gm/profiles/{id}/promote/`,
  `IsAdminUser`) and `.evidence` (`GET /api/gm/profiles/{id}/evidence/`, `IsAdminUser`).
- **Telnet** — `CmdGMTrust` (`gm trust show [account]` / `gm trust evidence <account>`
  / `gm trust promote <account>=<level> reason=<why>`), thin over the same services.
- **Consumers of the ladder** — `stories.BeatSerializer`'s risk gate and
  `stories.StakeSerializer`'s custom-stakes gate read `GMLevelCap` for the acting
  GM's level (staff bypass unchanged); `combat.StakesLevelRequirement.minimum_gm_level`
  gates a stakes-level requirement against `gm_account.gm_profile.level`
  (no profile → STARTING).
- **Table-running tools ✅ (#2117)** — `stage positions`/`stage situation`/`pemit`/`grant_item` used to gate
  on the orthogonal Evennia staff bit, leaving a trust-tier GM with no staff flag unable to stage
  positions, spawn a situation, narrate privately, or hand out story loot. All four now route
  through `MinimumGMLevelPrerequisite(minimum_level)` (`actions/prerequisites.py`) — a reusable
  Prerequisite generalizing `validate_stakes_requirement`'s staff-bypass + `gm_level_index`
  compare, with a missing `GMProfile` always failing (unlike the stakes-requirement's
  no-profile-treated-as-STARTING compromise, since these tools must also exclude non-GM accounts
  outright). Tiered by risk: `SetTheStageAction`/`PemitAction` at STARTING (cosmetic/reversible),
  `SetSituationAction`/`GrantItemAction` at JUNIOR (mints live `Challenge` rows / permanent
  `ItemInstance` grants). `GrantItemAction` (`actions/definitions/items.py`) is new — `grant_item`
  had no Action at all before this (`action = None`, business logic inline in the command,
  violating the thin-command invariant). Each telnet command's Evennia lock also loosened from
  `perm(Admin)`/`perm(Builder)` to `cmd:all()` (mirrors `commands/encounter.py`) since real
  authorization now lives entirely in the Action's prerequisite. Deliberately NOT scoped to "the
  scene the GM is running" (`Scene.is_gm`, #2113) — `stage positions`/`stage situation` are legitimately used
  before a scene exists (staging a room ahead of players arriving); scoping `grant_item`/
  `stage situation` to the caller's own running scene is a fast-follow once #2113 ships, not a
  blocker.
- Frontend (evidence panel + promote action on a staff GM-review page) is a
  deliberate scope note, not a silent skip — it rides the GM dashboard work (#2004).
- **GM adjudication toolkit ✅ (#2118, ADR-0110)** — the fast-follow promised in the
  #2117 note above: `IsSceneGMPrerequisite` (`actions/prerequisites.py`) scopes three
  new Actions to the actor's **own running scene** (`Scene.is_gm`, #2113), not the
  orthogonal staff bit or general GM-trust alone. `InvokeCatalogCheckAction`
  (`gm_invoke_check`) is the "umpire check-modifier tooling" Phase 4 called out as a
  potential future phase — a GM invokes an authored `CheckType` at a
  `DifficultyChoice` band via `perform_check`, with an optional ±1-band `edge`/
  `setback` shift (a required, echoed reason) standing in for the "GM applies +2
  difficulty" idea — never a free integer modifier, and never a stat/skill pair or a
  consequence-pool selection (the governing invariant: catalog-only invocation,
  never invention). `GMAwardAction` (`gm_award_progression`) and
  `GMApplyConditionAction` (`gm_apply_condition`) round out the toolkit, both
  additionally gated on `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`. Telnet: `gm
  check`/`gm award`/`gm condition` on `CmdGMDashboard` (`commands/gm_ops.py`).
  `GMAwardAction` gained a third `award_type="favor_token"` (#2428) — mints a Golden
  Hare from an authored `Organization` via `currency.mint_favor_token`, same JUNIOR
  fiat trust bar as `xp`/`development`; telnet `gm award <char> hare=<org>
  reason=<text>`. Two more kinds (#3055 slice 1c) write the acquisition-provenance
  ledger, so a GM-fiat grant is distinguishable from organic advancement:
  `award_type="stat"` raises an authored stat `Trait` by one stat point (`STAT_POINT_VALUE`, 10)
  (`progression.award_stat_raise`, `source=TraitChangeSource.GM_GRANT` on the written
  `CharacterTraitChange`, `granting_tenure` set to the GM's own current tenure);
  `award_type="technique"` mints a `Technique` via the shared `learn_technique` seam
  with `origin=AcquisitionOrigin.GM_GRANT`. Telnet: `gm award <char> stat=<trait>` /
  `gm award <char> technique=<name>`.
- **GM adjudication toolkit — web ✅ (#3070)** — before this, the only web-reachable
  path to a `gm ...` verb was typing it into the scene composer, which posed it to the
  room as IC text instead of running the action; a GM could not run a session from the
  browser at all. `GMAdjudicationPanel` (`frontend/src/scenes/components/`), gated on
  `scene.viewer_can_gm`, adds four tabs (Call Check, Award, Condition,
  Situation/Challenge placement) to the scene detail page, dispatching
  `gm_invoke_check`/`gm_award_progression`/`gm_apply_condition`/`set_situation`/
  `place_challenge` directly over the generic REGISTRY REST dispatch seam
  (`useDispatchPlayerAction` -> `POST /api/actions/characters/{id}/dispatch/`),
  mirroring `PersonaContextMenu.tsx`'s pre-existing `challenge`/`identify` items —
  none of these five actions carry an `ActionTemplate`, so they never appear in the
  generic `get_player_actions` listing. The REST dispatch path does no ObjectDB
  resolution of its own (`objectdb_target_kwargs` only helps the websocket
  inputfunc), so `_resolve_gm_target` (`actions/definitions/gm_adjudication.py`) now
  resolves the `target` kwarg from either an already-resolved `ObjectDB` (telnet) or
  a plain int pk (the web panel sends the target character's id directly — a
  `CharacterSheet`'s pk equals its owning `ObjectDB`'s pk). New read-only catalog
  endpoint: `checks.CheckTypeViewSet` (`GET /api/checks/check-types/`, `IsGMOrStaff`,
  `search`/`category` filters, excludes inactive and per-character-synthesized rows)
  feeds the Call Check picker — the only one of the four GM catalogs that didn't
  already have a ViewSet; `ConditionTemplateViewSet`/`SituationTemplateViewSet`/
  `ChallengeTemplateViewSet` were verified present and reused as-is. No client-side
  GM trust-tier check exists or was added — a below-tier GM's dispatch simply
  surfaces the backend's own prerequisite-refusal message via toast, the same as any
  other rejected dispatch.
- **GM fiat levers mid-combat ✅ (#3387)** — three adjacent gaps flagged in a 2026-08-26
  combat audit, ruled the same session (see ADR-0240). **Built:** a curated Edge/Setback
  one-round nudge riding the existing `gm_apply_condition` lever (two `ConditionTemplate`
  rows, `world/conditions/gm_edge_content.py`, no new mechanism) plus Quick Edge/Setback
  buttons on the panel's Condition tab; a SENIOR-gated `GMTriggerDramaticBeatAction`
  (`gm_trigger_dramatic_beat`) — a staff/senior stopgap that manually fires
  `apply_dramatic_surge` on a named character with a required, persisted `reason`, for the
  rare beat none of the automatic surge detectors catch — reachable via telnet
  (`gm dramatic <character> reason=<text>`) and a new panel Dramatic Beat tab. **Not
  built:** a GM-declaration override for `Situation` evaluators — ruled deliberate
  (ADR-0240): GMs make a situation true (positioning, encounter settings), they don't
  assert it past the evaluators.
- **GM web parity: Grant Item, Stage, Traps tabs + condition removal ✅ (#3431)** —
  the 2026-08-28 GM storytelling-tools audit found three telnet-only action families
  with zero web callers (`grant_item`, `stage_prop`/`stage_property`,
  `list_room_traps`/`arm_trap`/`gm_disarm_trap`) plus one fully absent lever: GM
  condition removal, since `GMApplyConditionAction` never got an off-switch. **Built:**
  one new backend pair (`GMRemoveConditionAction`/`GMListConditionsAction`, keys
  `gm_remove_condition`/`gm_list_conditions`, `actions/definitions/gm_adjudication.py`,
  same `IsSceneGMPrerequisite` + JUNIOR gate as `gm_apply_condition`) — removal is
  catalog-bounded to the target's own ACTIVE `ConditionInstance`s (refuses rather than
  silently no-opping) and requires a `reason` echoed in the result; the list action
  feeds the removal picker since no ViewSet exposes a target's hidden active
  conditions to the GM who applied them. Telnet: `gm condition remove <character>
  condition=<name> reason=<text>` extends the existing `gm condition` subverb.
  `GMAdjudicationPanel` gained three tabs (Grant Item, Stage — prop/property modes,
  Traps — list/arm/disarm) dispatching the pre-existing telnet-only actions, plus a
  Remove mode on the Condition tab.
- **GM story rail: running beat + protected subjects + participant conditions/vitals
  ready (#3434)** - a 2026-08-28 audit found no scene-scoped GM reference view: the
  adjudication panel's target picker showed names only, beat/story state lived on
  separate pages, and `StaffSecretsPanel` is staff-gated and per-character-page.
  **Built:** `GET /api/scenes/{id}/gm-rail/`, a composed per-viewer read (no new
  models) gated to staff or a scene's own GM at JUNIOR+ trust - beat summary
  (id/kind/risk/outcome/predicate state/pools-authored booleans) for any qualifying
  viewer; `internal_description` + opponent/staged line details + active
  `StoryProtectedSubject`s only for viewers with standing on the running story (same
  scoping `IsProtectedSubjectStoryOwnerOrStaff` enforces, never widened); room clue
  placements staff-only; present-in-room participants for the conditions/vitals
  seams. No secrets data at any tier. Paired with a fresh ruling (2026-08-29,
  superseding the 2026-08-08 #3071 note) extending `CharacterVitalsView._can_view`
  with the same trust-gated scene-GM carve-out - matching the parity combat already
  grants (`CombatParticipantSerializer._can_view_vitals`) - while
  `CharacterAnimaViewSet` deliberately keeps the #3071 staff-or-own-tenure-only gate
  (see `docs/systems/INDEX.md`'s "Pool opacity" entry). Frontend: `GMStoryRail`
  (`frontend/src/scenes/components/GMStoryRail.tsx`), a `CombatRail`-pattern sibling
  in `SceneDetailPage`'s right rail.
- **Scene clock: time pressure inside a session ✅ (#3567, ADR-0264)** - the story-prep
  system had a beat's *stakes* (risk-declared consequences) but no way to make a
  session-running GM feel a clock ticking. **Built:** `Beat.clock_size` (authored
  ticks, 0 = none) opens a `SceneClock` when `RunBeatAction` runs the beat (keyed by
  beat, so a staged battle's own private scene shares its GM table scene's clock).
  Two fill sources: every combat round start (`begin_declaration_phase`) ticks it by
  one - battle rounds never call that function, so a staged battle's own rounds don't
  tick it - and the GM's `advance_clock` gesture (telnet `story clock [n]`, web the GM
  story rail's Advance button) spends an explicit tick count; the gesture paces, it
  never decides the outcome (ADR-0030/ADR-0240). A full clock resolves the beat
  EXPIRED through the same completion tail deadline expiry uses
  (`complete_beat_expired`, #3558), scheduled via `transaction.on_commit` and
  lock-then-checked so a later failure in the same round pipeline can never roll back
  a completion already told to players (ADR-0264). `RunBeatAction` also refuses a
  second scene running the same beat (excluding that beat's own staged battle) so a
  clock never couples two tables. Player-visible on every scene viewer as pips
  (`SceneClockPips.tsx`, size/filled only - no beat, no consequence); the GM story
  rail additionally shows the authored size and the Advance control.

### Staff Character and Staff Tooling
- Staff has commands to edit world state, manage GMs, override any system
- Prefer custom tooling over Django admin for day-to-day operations
- Staff character hosts these commands; Django admin is a fallback

## What Exists
- **`world.gm` app** — GMProfile, GMApplication models with factories, admin, ViewSet, filters, serializers
- **`typeclasses.gm_characters`** — GMCharacter and StaffCharacter typeclasses (combat immune, fun rejection messages)
- **Staff inbox integration** — GMApplication appears as a triage category alongside other submission types
- **Prerequisites in place:** Roster system, Stories app (partial), Scenes, Covenants (role mechanics + Thread anchor; covenant-entity lifecycle still post-MVP — see `covenants.md`), Combat (for GM combat tools)

## What's Needed for MVP

### Phase 0 (prerequisite) — Staff Inbox & Player Submissions
- See `staff-inbox.md` for the full design
- New `player_submissions` app with `PlayerFeedback`, `BugReport`, `PlayerReport` (stub) models
- Staff inbox aggregator that reads from those + existing `RosterApplication`
- Identity summary helper on Persona for staff context
- Account history page (staff-only)
- **PlayerReport is safety-critical** — the model and submission path exist before GM onboarding, even though the full UX design comes later

### Phase 1 — GM Identity Foundation ✅
- ✅ `GMCharacter` typeclass (extends Character, combat/targeting immune, fun rejection messages)
- ✅ `StaffCharacter` typeclass (orthogonal, same immunity, hosts future staff commands)
- ✅ `GMProfile` model (OneToOne account, level, approval tracking)
- ✅ `GMApplication` model (freeform text, staff response, staff inbox integration)
- ✅ GM level TextChoices (STARTING/JUNIOR/GM/EXPERIENCED/SENIOR)
- ✅ GMApplication ViewSet (create for players, list/review/update for staff, filters)
- ✅ Staff inbox integration (GM applications appear as triage category)
- ✅ Trust/feedback — `GMProfile.level` is canonical (ADR-0097); ladder built out in
  full in #2000 (see "Trust and Feedback" above) — `GMLevelCap`, `promote_gm` +
  `GMLevelChange` audit, `gm_evidence_summary`
- Permission checks deferred to individual commands (each checks `GMProfile.level` as needed)

### Phase 2 — GM Tables ✅
- ✅ `GMTable` model (gm FK, name, status, lifecycle fields, archived_at)
- ✅ `GMTableMembership` (persona-pinned, soft-leave, unique-active-constraint, temporary-persona rejection)
- ✅ Service functions (create, archive, transfer_ownership, join, leave, retire-persona hook)
- ✅ ViewSets with staff/GM permission split and staff-only actions (archive, transfer_ownership)
- ✅ `last_active_at` stub on GMProfile (not yet auto-stamped)
- ✅ Story attachment (`Story.primary_table`, Phase 3) and frontend pages (`TablesListPage`,
  `TableDetailPage` — Stories phase 5, #407, 73fa32d2a) — both landed once Stories existed to
  attach to. #3268 built on top of that frontend rather than adding it: `RecruitmentTab` on
  `TableDetailPage` (Task 2) and `ClaimInvitePage` (Task 3) — see Phase 3 below

### Phase 3 — Roster & Recruitment ✅
- ✅ `Story.primary_table` FK links stories to tables (orphaned stories are legal, character falls out of default visibility)
- ✅ `CharacterDraft` extended with `is_gm_creation`, `target_table`, `story_title`, `story_description`
- ✅ `finalize_gm_character` service creates character + story + participation atomically; character goes to Available roster with no tenure
- ✅ Shared finalize helpers extracted from `finalize_character` for reuse
- ✅ `RosterEntry.objects.actively_overseen()` queryset filters for characters with active stories at active GM tables
- ✅ `gm_application_queue` service surfaces pending apps to the overseeing GM
- ✅ `approve_application_as_gm` / `deny_application_as_gm` — GM-side approval that verifies table ownership; delegates to existing `RosterApplication` flow so tenure creation + side effects stay intact
- ✅ `surrender_character_story` — GM releases a story, clearing `primary_table`
- ✅ `GMRosterInvite` model (single-use, 30-day default expiry, public or private with email match)
- ✅ Invite services: `create_invite`, `revoke_invite`, `claim_invite` with `select_for_update` for race safety
- ✅ API: `GMRosterInviteViewSet`, `GMApplicationQueueView`, `GMApplicationActionView`, `GMInviteClaimView`
- ✅ Staff continue to see applications via existing staff inbox; GM queue surfaces the same apps to the overseeing GM
- ✅ Frontend (#3268): `RecruitmentTab` on `TableDetailPage` (invite minting/revocation, application
  approve/deny — Task 2); `FinalizeForTableDialog` on the CG Review stage (a player-GM finalizes
  their own draft straight onto their table's Available roster, no staff review needed) and
  `ClaimInvitePage` (`/invites/claim?code=...`, any authenticated player) — Task 3
- Remaining: email delivery for private invites (follow-up), level-gated character creation exceptions (kudo points / GM leeway — post-MVP)

### Phase 4 — Reward Tooling (cut — moved to Stories)
Rewards are not a GM concern. GMs are storytellers and umpires, not
paymasters. Story beats resolve into automatic rewards/consequences based
on success conditions. GMs describe outcomes but do not decide them.
Things that belong to Stories instead:
- Story risk/stakes tiers gating reward magnitude
- Automatic reward dispatch when a beat resolves
- Anti-abuse via story-level caps, not per-GM quotas
- Audit trail via story beat history

Potential GM-specific tooling that may warrant a future phase:
- ✅ **Umpire check-modifier tooling — delivered as #2118's `InvokeCatalogCheckAction`.**
  A GM invokes an authored `CheckType` at a `DifficultyChoice` band, with an optional
  ±1-band `edge`/`setback` shift (never a free integer modifier). This is GM *shaping*
  outcomes without *deciding* them — `perform_check` still resolves by player roll
  (ADR-0030), and the shift is catalog-bounded, not fiat (ADR-0110).
- `GMAwardAction`/`GMApplyConditionAction` (#2118) are a deliberate, narrow exception
  to "rewards are not a GM concern" above: they exist specifically because there is no
  automatic story-beat award pipeline: the broken `award_scene_development_points`
  scaffold was removed in #3004 (see `docs/roadmap/planned-systems.md` for the
  recorded intent). They are fiat (JUNIOR-tier GM trust required, unlike the
  no-floor check-invocation verb) and meant for improvised story moments, not a
  replacement for story-beat rewards if that pipeline is designed and built.

### Phase 5 — Dashboards and UI (deferred until after Stories)
The GM dashboard is story-shaped, not roster-shaped. What GMs actually
need to see day-to-day:
- Their tables, with upcoming planned sessions for each
- Stories at each table, with their current beat/chapter state
- Encounters, challenges, NPCs mapped to upcoming sessions
- A calendar for session scheduling + player coordination
- Q/A with individual players (story clarifications, character
  development questions, etc.)
- Roster application review is infrequent — it's the blue-moon task,
  not the daily one

Building this frontend before Stories exists would mean throwing it
away. Deferring until after Stories is in place so the dashboard
reflects real GM workflow.

**Phase 5 is now complete (#2004):** the GM dashboard endpoint
(`GET /api/gm/dashboard/`) composes the gm-queue, tables, pending story
offers, and evidence summary; the frontend route (`/gm/dashboard`) renders
it. `surrender_character_story` is wired (`POST /api/stories/{id}/surrender/`
+ `story surrender` telnet). `touch_gm_activity` stamps `GMProfile.last_active_at`
from GM-verb services; idle-table detection surfaces on `StaffWorkloadView`
and a weekly cron summary. GMProfile presence (`is_gm`) added to the account
payload so the frontend can gate navigation without probing for 403s.
`pending_applications`/`open_invites` counts (recruitment attention, #3268) joined
the payload and render as two tiles on `GMDashboardPage`, both linking to `/tables`
since the actual review/mint actions live per-table on `RecruitmentTab`.

Day-to-day GM ops that the staff inbox + existing APIs cover for now:
- Application queue (staff / admin can action; GMs will get the
  dedicated view post-Stories)
- Invite generation (can be done via admin / API until dashboard lands)

### Phase 6 — Scenario Catalog ✅ (#2127, first increment, ADR-0110)
Extends the "discovery, never invention" shape from #2118's ad-hoc checks to the
rest of the catalog. A GM says "this is a chase" and gets back fitting authored
`SituationTemplate`s, the `CheckType`s proven to fit that kind of scene, an
authored difficulty recommendation, and — advisory only, never a live binding —
consequence-pool guidance text.

Delivered this increment:
- **Taxonomy + guidance models** (`world.gm`): `SituationKind` (cross-cutting
  tag, `minimum_gm_level` breadth gate), `CheckTypeSituationFit`,
  `SituationDifficultyGuide`, `ConsequencePoolGuide` (advisory text only — no
  code path writes a live `consequence_pool` FK), `CatalogSuggestion`.
- **`FindSituationAction`** (`gm_find_situation`) + `stage situation find <term>` —
  per-type situation browse (Decision 1: per-type listings, never a unified
  cross-type index), gated `MinimumGMLevelPrerequisite(GMLevel.STARTING)` and
  breadth-filtered on `SituationKind.minimum_gm_level` against the caller's own
  `GMLevel`.
- **Suggestion inbox**: `SubmitCatalogSuggestionAction` (`gm_submit_catalog_suggestion`)
  + `gm suggest <kind>=<text>`, gated by `PROPOSAL_KIND_MIN_LEVEL[proposal_kind]`
  (Decision 9 — proposal rights scale with `GMLevel`, breadth *and* what a GM
  may even suggest, both independently on the ladder). Routed through the
  existing `world.staff_inbox` aggregator via `SubmissionCategory
  .CATALOG_SUGGESTION`, mirroring `GMApplication`'s pipeline exactly (Decision 8).
- **Starter content**: `Chase`/`Negotiation`/`Infiltration` `SituationKind`s +
  a `SituationDifficultyGuide` row per `RenownRisk` tier, seeded idempotently
  by `world.gm.factories.seed_catalog_starter_content`, composed into the
  existing `"gm"` cluster seeder.
- **Web face (#3564)**: the browse logic moved into one service,
  `find_situations` (`world/gm/services.py`), behind two faces: telnet's
  `FindSituationAction` now formats its result instead of searching itself,
  and a new `GET /api/gm/discovery/?q=&risk=` (`DiscoveryView`,
  `IsAuthenticated` + `IsGMOrStaff`) serves the web GM panel and the beat
  form. An empty query is a kind-first cold open (every kind within the
  caller's breadth, no templates or challenges); telnet's own empty-query
  listing changed to match, so seeing kinds only at the console is the new
  behaviour, not a regression. Web: `SituationFinder.tsx`
  (`frontend/src/gm-adjudication/`) renders kind cards with fits, difficulty
  guides and advisory pool guidance, plus templates and challenges, behind a
  "Browse the catalog" toggle in beat prep's staged-templates editor, the
  scene panel's Situation tab (one-click Stage/Place), and its Call Check tab
  (band pre-fill from the running beat's risk); `CatalogSuggestionDialog.tsx`
  dispatches `gm_submit_catalog_suggestion` from the finder.

Deferred (premises verified in the #2127 spec's anti-reinvention pass):
- Encounter- and mission-type find/browse (separate PR per Decision 1).
- Crowdsourced ratification to higher-GM tiers beyond staff-only review.
- Structured `CheckType`-draft proposals (today's `CatalogSuggestion
  proposal_kind=OTHER` covers the freeform ask).
- Bounded per-invocation modifiers beyond #2118's edge/setback.
- ~~`ChallengeTemplate.severity` guidance (Decision 6 — different scale, guides a
  content author rather than a live GM).~~ Superseded by #2865: the "different
  scale" turned out to be a defect, not a design. `severity` fed
  `perform_check`'s `target_difficulty` directly, so it was always the same scale
  as `DIFFICULTY_VALUES` (the point table of that time, removed by #5405) — just authored as if it were a 1–5 rating, which put
  every authored challenge at the bottom rank.

### Check difficulty comes from a level ✅ (#5405, ADR-5405)
A scene's level comes from its running beat, else from a number a GM sets in the scene header,
else 1. `GMLevelCap.max_check_level` limits what a GM rank may set. An opponent added with no
level takes the named character's, else the creature's or companion's, else the scene's.

### Phase 6b — Quick Challenge Placement ✅ (#2865, ADR-0110)
Closes the gap #2857 opened: raising `InvokeCatalogCheckAction` to SENIOR funnelled
JUNIOR/STARTING player GMs to `stage situation`, which needs a whole authored
`SituationTemplate` — and zero were authored anywhere, nor could they be, since the
situation and `gm.*` catalog models were absent from `CONTENT_MODELS`.

Delivered:
- **`PlaceChallengeAction`** (`place_challenge`, JUNIOR-gated) — place one authored
  `ChallengeTemplate` against a GM-named target object, minting a standalone
  `ChallengeInstance` (`situation_instance=None`) via the pre-existing
  `instantiate_challenge`. Telnet: `stage situation challenge <template>=<target name>
  [edge=<why>|setback=<why>]`.
- **Per-instance band shift**: `ChallengeInstance.severity_adjustment` /
  `adjustment_reason`, two DB `CheckConstraint`s (exactly one band, reason required),
  read through `ChallengeInstance.effective_severity` by every resolution path. Band
  helpers shared with `InvokeCatalogCheckAction` in `actions/definitions/gm_shift.py`.
- **Severity scale correction**: `ChallengeTemplate.severity` documented and defaulted
  in `DIFFICULTY_VALUES` points (`1` → `45`).
- **Reveal fix**: `instantiate_challenge` honours the template's `discovery_type`
  instead of hardcoding `is_revealed=True`, which silently defeated `DISCOVERABLE`.
- **Discovery**: `FindSituationAction` searches `ChallengeTemplate` too — one
  STARTING-tier browse for both placement verbs.
- **Lore-repo home**: `mechanics.situationtemplate`/`situationchallengelink`/
  `situationtraplink` and all four `gm.*` catalog models registered in
  `CONTENT_MODELS` (natural keys added where the exporter needed them);
  `seed_catalog_starter_content` converted to `authored_or_sample` per ADR-0168, so
  the starter taxonomy is authored content rather than seeder invention.

Still content-blocked: the catalog itself. A dozen or so reusable
`ChallengeTemplate`s with authored approaches are a lore-repo authoring pass
(tracked in the lore repo), and the code half is inert without them.

### Phase 6c - GM Trap Management ✅ (#3002, ADR-0197)
#3002 was filed as "the authoring half of the trap loop," on the premise that no GM action
places or arms a trap. Verification against code falsified it: `set_situation` has placed
armed `Trap` rows since #1895, via `instantiate_situation` and `SituationTrapLink`. The
real hole was everything after placement, so the issue was rescoped to management.

Delivered:
- **Three GM actions** (`actions/definitions/traps.py`): `list_room_traps` (the only
  surface anywhere that hands out a trap id), `arm_trap` (nothing re-armed a sprung trap
  before this), and `gm_disarm_trap` (an off switch with no roll, unlike the player's
  `disarm_trap`, which detonates on a failed disarm). Telnet:
  `gm trap list|arm <id>|disarm <id>`, subverbs on the existing `gm` command.
- **Gate**: `MinimumGMLevelPrerequisite(JUNIOR)` alone. JUNIOR matches the tier that can
  already mint armed traps. WHICH traps an actor may act on is a separate, per-row check
  (`_room_traps`): staff and the active scene's GM may act on every trap in the room;
  everyone else may only act on traps they placed themselves. A first cut also required
  `IsSceneGMPrerequisite()`, but that dead-ended `set_situation`'s own documented
  pre-scene staging workflow (Phase 6b's "Table-running tools" note above: `stage situation`
  is "legitimately used before a scene exists, staging a room ahead of players
  arriving") - a GM who staged a room and placed a trap there could never manage it
  until a scene existed. These actions also reach
  technique-conjured zone hazards, not just situation-placed traps; `arm_trap` refuses to
  re-arm one whose `duration_rounds` has already ticked to 0.
- **Scene-scoped lifetime**: `instantiate_situation` gained a keyword-only
  `placed_by_sheet`, `SetSituationAction` passes the placing GM's sheet, and
  `finish_scene_full` now calls `teardown_conjured_hazards` alongside the obstacle and
  rampart teardowns. Before this, `teardown_conjured_hazards` had zero callers and every
  GM-placed trap was permanent. Admin-authored traps (null `created_by_sheet`) still are.
- **idmapper fix**: `teardown_conjured_hazards` saves per instance instead of bulk
  `.update()`, matching its two peers. A bulk update sends no `post_save`, so the identity
  map kept serving a stale `is_armed` and the GM's own listing would have lied.

Player half ✅ (#3011): `search` now rolls each hidden armed trap's own
`detect_check_type` (a sibling of `world.clues.services.search_room`, since traps carry
their own check type/difficulty and don't slot into the shared Search roll), giving a
player their first `trap_id` and closing the loop into the pre-existing `disarm_trap`.
`RoomTrapViewSet` (`GET /api/room-features/traps/?character_id=`) is the read surface —
personal like `ComfortViewSet`, armed traps that are `is_hidden=False` or already
detected by the viewer, `id`/`name`/`is_armed` only. `Trap.is_hidden=False` now means
"no roll needed" on both detection paths (entry and search) — its first readers. Web:
`TrapsBlock` in the room panel. Telnet: `trap disarm <trap name>`. See
`docs/systems/INDEX.md`'s Traps entry for the full wiring.

GM half ✅ web (#3431): the three GM management actions above were telnet-only until
`GMAdjudicationPanel` gained a Traps tab dispatching `list_room_traps`/`arm_trap`/
`gm_disarm_trap` — see the "GM web parity" bullet above.

### Phase 7 — Story Areas & Story Rooms ✅ (#2450, epic #2436 slice 3, ADR-0141)
A GM's own build-and-run space, layered on the #2436/#2449 staff world-builder grid
substrate but gated by GM trust instead of the staff flag. A GM can author a private
STORY-origin area, dig rooms into it, and grant specific characters consent-first
access to join — or spin up a disposable temp scene room for a one-off beat and
close it out when done, returning everyone who joined.

Delivered this slice:
- **Models**: `StoryArea` (GM ownership sidecar on a `GridOrigin.STORY` `Area`),
  `StoryRoomGrant` (per-character join grant, `return_location` captured at join),
  `GMLevelCap.max_story_areas`/`max_story_rooms_per_area` (per-level caps, staff
  seeds/tunes), `InstancedRoom.gm_owner` (a temp scene room a GM spun up).
- **Services** (`world.gm.story_services`): cap-checked area/room create, grant/
  revoke, join/leave (the player's own move, with a safety net when `move_to` is
  blocked), and the spin-up/close-out lifecycle for temp scene rooms.
- **Actions**: 13 GM-authored REGISTRY actions (`category="story_builder"`) mirroring
  the staff canvas's dig/link/place/remove verbs scoped to the GM's own STORY areas,
  plus 2 player-side actions (`category="story_rooms"`, no GM standing —
  authorization is the grant) for `join_story_room`/`leave_story_room`.
- **Telnet play verbs** (`commands/story_rooms.py`): `storyroom open`/`storyroom close`/`storyroom join`/
  `storyroom leave` — canvas authoring stays web-only (epic Decision 2), matching the
  "no telnet for staff authoring tools" split.
- **API**: `StoryBuilderViewSet` (`/api/gm/story-areas/`, `IsGMOrStaff`, read-only).
  Story areas/rooms are excluded from the player-facing `AreaViewSet`/
  `RoomProfileViewSet` and never publicly listed, regardless of a room's own
  `is_public` flag.
- **Frontend**: `/gm/story-builder` on the shared `map-canvas/`/world-builder
  components, with a story-specific tool palette.
- **Player web join surface (fix round)**: the spec's Decision 1 promised players
  a web button in addition to the telnet `storyroom join`/`storyroom leave` verbs; that
  surface shipped after the initial slice as `MyStoryGrantsViewSet`
  (`/api/gm/my-story-grants/`, `IsAuthenticated`, read-only) plus a
  `/story-rooms` page (`frontend/src/story-rooms/`) with a Join/Leave button per
  grant, dispatching the same `join_story_room`/`leave_story_room` REGISTRY
  actions telnet uses.

See `docs/systems/INDEX.md`'s GM section ("Story areas & story rooms") for the full
model/service/action/API rundown, and ADR-0141 for why access is a consent-first
player-side join rather than a GM summon.

**Not superseded by #3071's GM summon.** #3071 built a *separate*, narrower
mechanic (`SummonPlayerAction` / `GMSummonOffer`, see INDEX.md's "GM summon"
entry) — an already-in-play character's mid-session relocation into a live
scene the GM runs, still gated on the target's own accept/decline. It does not
touch story-room access, which stays the ADR-0141 self-service grant-and-join
shape above; both surfaces independently land on the same consent-first
principle, just for different questions ("can I move you" vs "can you enter
my story area").

### Phase 8 — GM Story-NPC On-Ramp ✅ (#3426)
A JUNIOR+ GM stands up a Story NPC before a session and can immediately speak, emote,
and act as it in scenes — web persona picker and telnet `@ic` alike — with no admin
intervention. Closes the gap `staff_characters.py`'s docstring flagged as a deliberate
follow-on: `mint_staff_character` (#3283) was staff-only, with no GM-gated sibling and
no path granting a GM a tenure on their own NPC.

Delivered:
- **Service**: `mint_story_npc` (`world.roster.services.staff_characters`) — JUNIOR+
  `GMProfile` (staff bypass) + `GMLevelCap.max_story_npcs` (new per-level cap column,
  most-restrictive/refuse when unconfigured), delegating to `mint_staff_character`'s
  working set (Character + sheet + PRIMARY persona + NPC-shelf `RosterEntry` + active
  `RosterTenure`). `check_story_npc_cap` is the shared authorization seam both mint
  paths call. In-scope bugfix: `mint_staff_character`'s shelf lookup was keyed on
  `name="NPC"`, but the seeded shelf is named "NPCs" (`roster/seeds.py`) — re-keyed on
  `roster_type` (unique), matching seeds.py's own pattern.
- **Heavyweight sibling**: `finalize_gm_character(draft, claim_as_npc=True)` — a GM
  runs a recurring antagonist through full CG, then claims it as their own NPC at
  finalize instead of landing it tenure-less on Available. Same cap check.
- **Action + telnet**: `MintStoryNPCAction` (key `mint_story_npc`,
  `actions/definitions/gm_npcs.py`, `MinimumGMLevelPrerequisite(JUNIOR)`); telnet
  `gm npc <name>[=<description>]` (`CmdGMDashboard`, `commands/gm_ops.py`).
  `CharacterDraftViewSet.finalize_gm` gained the `claim_as_npc` body flag;
  `FinalizeForTableDialog` gained the matching checkbox.
- **Leak fix**: `RosterEntryViewSet` (`AllowAny`) was listing NPC-shelf entries
  individually even though `RosterViewSet` already hid the *shelf* from non-staff —
  now excludes `RosterType.NPC` entries from the general queryset (staff and the
  entry's own tenure holder still see them).
- **Frontend**: a "My NPCs" block on `GMDashboardPage` (own NPC tenures, name + sheet
  link) plus a mint dialog dispatching `mint_story_npc`.
- **Deferred** (stated, not an oversight): no self-service release/retire action to
  free a cap slot yet — staff ends the `RosterTenure` in admin. Mid-weight statting
  presets and a cross-story NPC library are a separate `needs-design` question (#3427).

See `docs/systems/npc-lifecycle.md`'s "GM story-NPC on-ramp" section for the full
service/action/API rundown and how this relates to (but bypasses) the ambient-NPC
ladder.

### Phase 9 — GM Self-Service Character Mint & Profile Editing ✅ (#3478)
A GM or staff account can now stand up their own OOC GM/Staff character and edit
their own operational info — contact times, OOC availability notes — entirely from
the Hall, with no admin or world-builder detour.

Delivered:
- **Model**: `GMProfile.contact_times`/`ooc_info` — two freeform `TextField`s, writable
  only through the GM's own `mine` endpoint (see below); `level` stays read-only there.
- **Service**: `mint_gm_character` (`world.roster.services.staff_characters`) — role-aware
  sibling of #3283's `mint_staff_character`/#3426's `mint_story_npc`: a staff account
  mints `typeclasses.gm_characters.StaffCharacter`, an approved GM (has a `GMProfile`)
  mints `typeclasses.gm_characters.GMCharacter`, anyone else is refused. Enforces one
  GM/Staff character per account (an active `RosterTenure` on an existing GM/Staff-
  typeclassed character blocks a second mint) — narrower than `mint_story_npc`'s
  per-level cap, since this is the account's own single OOC presence, not a roster of
  NPCs. Both typeclasses' `get_display_name` append an unconditional `(GM)` tag
  (`typeclasses/gm_characters.py`'s `_MechanicallyImmuneCharacterMixin`) — every viewer
  sees it, no ambiguity about who is a GM.
- **API**: `GET`/`PATCH /api/gm/profiles/mine/` (`GMProfileViewSet.mine`) — the
  requesting account's own `GMProfile` via `GMProfileMineSerializer`; 404 for a
  non-GM/non-staff account (no profile to edit). `POST /api/gm/profiles/character/`
  (`GMProfileViewSet.character`) mints via `mint_gm_character`, returning
  `character_id`/`name`; a `StaffMintError` (already has one, name taken, blank name)
  surfaces as 400 with a player-safe message.
- **Frontend**: the Hall's GM slot (`frontend/src/home/hall/GMSlot.tsx`) is the sole
  onboarding surface — `CreateGMCharacterDialog` mints, `EditGMProfileDialog` edits
  `contact_times`/`ooc_info`; the slot itself hides its edit affordance for an account
  with no `GMProfile` row (staff-without-profile) rather than rendering the 404.
  **The world-builder page's mint form was removed** (it grew a name field + submit
  button pointed at the now-deleted `POST /api/world-builder/areas/mint-builder-
  character/` — #3283's original stopgap): the builder's no-actor banner
  (`WorldBuilderPage`, `data-testid="world-builder-actor-banner"`) is now a plain
  "set up your GM Profile from the Hall" message with a Link to `/`. The Hall's mint
  flow is the only GM-onboarding path left; `mintBuilderCharacter`
  (`frontend/src/world-builder/api.ts`) and its dead endpoint are both deleted.

### Phase 10: GM Prompt Queue & Narration ✅ (#4101)

Big mechanical moments (an Audere surge, an Audere Majora Crossing, a miracle, a death, a
resolved stake) used to fire with generic authored text and the GM running the scene got no
signal and no chance to say something specific.

Delivered:
- **One queue, seven kinds.** `DramaticMomentSuggestion` (#2183's confirm-only inbox) is
  renamed `GMPrompt`, moved to `world/gm`, and gains a `kind`: the original `dramatic_moment`
  confirm kind plus six narration kinds (`audere_surge`, `audere_ultimate`, `crossing`,
  `miracle`, `death`, `stake_outcome`), each fired by `world.gm.prompt_services
  .route_narratable_event` from its own event source. With no GM opted in, the resolved
  text delivers unprompted, byte-identical to pre-#4101 behavior.
- **Per-GM, per-group filters** (`GMPromptFilter`/`GMPromptGroup`): a GM mutes a whole
  category (Audere, miracles, deaths, stake outcomes, dramatic moments) rather than every
  prompt one by one; no row means prompted.
- **Narration is an ordinary EMIT/PEMIT.** A GM narrates through `EmitAction`/`PemitAction`'s
  `prompt` kwarg (telnet `emit prompt=<id>`/`pemit prompt=<id>`, the web composer's two send
  buttons); `GMPromptNarration` links the resulting `Interaction` back to the prompt. No cap
  on how many times a prompt may be narrated.
- **Release-on-close, never on narration.** A prompt's authored room/private defaults go
  out at most once each, independently, only when the prompt's event CLOSES (dismissed,
  marked done, or expired at scene end): a GM covering the room line now and the private
  line a moment later never double-sends either leg. Computed under a lock on the event's
  sibling prompts, pk order.
- **Prepared text** (`CharacterCrossingText`/`CharacterSurgeText`): a character's own
  authored line for their next surge or Crossing, layered under the patron variant and the
  tier default, written by staff or that character's table GM.
- **The subject's own face, frozen.** `GMPrompt.subject_persona` captures the subject's
  persona at routing time so a later disguise change never rewrites an already-narrated
  prompt; the player-facing feed tag (`narrates`) shows this frozen face through the same
  per-viewer masking every other name on the feed gets.
- **Stake outcomes reach the Lead GM, scene-less:** `StakeResolution.narrative_summary`
  now prompts the story's Lead GM wherever the stake resolved, not the scene the beat
  happened in.
- **Telnet parity:** `gm prompts` / `gm prompt send|dismiss|done <id>` (`commands/gm_ops.py`).
  `gm prompt send` narrates both authored defaults through the linked emit/pemit, then
  closes the prompt in one step.
- Full record: `docs/systems/scenes.md`'s "GM narration of mechanical events" section,
  `docs/systems/magic.md`'s "GM Prompt Queue" section, ADR-4101.

**Deferred (spec scope, not a gap in this build):** a new mechanical event wanting GM
narration needs a new `GMPromptKind` + `GMPromptGroup` mapping + event-source call site;
the queue, filter, and composer surfaces are already generic over `kind`.

### Phase 11: Playing the Cast, Guides and the NPC Roster ✅ (#4418, ADR-4418)

**What was built.** A GM plays a scene's major NPCs the way a player plays a PC, and can lend
them to a Guide.

- **Guide role.** `GuideProfile` (staff-granted in admin, `display_name` as the public handle,
  `is_active`); `GET /api/gm/guides/` for a GM choosing who to lend to; `is_guide` on the
  account payload. A Guide gets no GM panel and no GM powers.
- **Ownership and lending.** `mint_story_npc` stamps `GM_TABLE` plus `created_by_account` and creates
  `StoryNPCSettings`; `NPCLoan` (offer, request, answer, take back; scene-scoped loans end with the
  scene). While a loan is ACTIVE the borrower plays the NPC and `Character.active_account` is the
  borrower. Minted NPCs carry a `can_play()` puppet lock.
- **NPC roster.** `/gm/npcs` and `/api/roster/npcs/`: browse listed NPCs, ask to borrow, owner approves,
  copy as new or as a template, copy one section.
- **GM NPC form** on the GM dashboard, Quick and Detailed: name, portrait, description, stats via
  preset, powers, favors and opposes (`NpcRegard`), what works on them (`NpcPreference`), notes for
  whoever plays them, lending and listing. The owner edits identity, prose, stats, skills, path and
  magic through `can_edit_npc_sheet`.
- **Cast panel** on the scene page: named NPCs and crowds, who plays each, offer, take back, give a
  crowd a voice, rename and describe a crowd, place an NPC in the scene.
- **Guide play UI**: NPC and crowd tabs beside their own characters, GM notes, a pending-offer card
  (`GET /api/roster/npcs/offers/`), a response card when an action lands on the NPC.

**Rules changed.** NPC-ness is the character's, not who plays it (`is_story_npc`): no consent prompts
(except for an NPC a staff account holds, #5439, ADR-5439),
no PvP protection either way. A PC can kill a Story NPC, and a Story NPC can kill a PC; PC against
PC stays non-lethal (`is_pvp_protected_victim`, narrowed `death_is_permitted`). When an NPC acts on a
PC with a contested social template the PC rolls the template's `resist_check_type` and cannot refuse
unless the category is `refusable_from_npcs` (romantic only).

**Staff content to author.** Set `resist_check_type` on every single-target social ActionTemplate and
a `consent_category` on each (the `npc-resist-checks` Required content row lists the gaps). Until then
an NPC cannot use that template on a PC; Seduce is untagged today, so NPCs cannot seduce until staff
tag it romantic. Grant the Guide role and a `display_name` to each Guide. Regard strengths on the form
(Mild 300, Strong 700) are example values to tune after play.

**Not built (deliberate).** Languages on the NPC form (they come from species and are read-only); a
free-text Title field (no title column is modelled; GMs write titles into name or description);
"+ Add crowd" on the cast panel (opponents are added in the encounter controls); no GM panel or
co-GM powers for Guides; no player-facing NPC browsing. Crowd voices do not count against the GM's
Story NPC cap and are bounded only by the encounters the GM runs.

## Cross-System Dependencies

- **Stories app** — needs GM role relations and permission checks added as it grows
- **Roster app** — RosterApplication stays as-is but shows up in the staff inbox; GMs eventually get scoped approval permissions via delegation tiers
- **Scenes app** — GMCharacter needs to participate in scenes (likely works out of the box)
- **Combat app** — GM combat tools build on Phase 3's GM-gated encounter management
- **Trust system** — current stub needs fleshing out with the upvote mechanics; late design

## Notes

The GM system is safety-critical. Players need a reliable path to report problematic behavior before we open up new trust relationships (GMs have power over other players, so the stakes go up). The Staff Inbox & Player Submissions infrastructure must exist before GM onboarding — we do not want to grant players GM powers without the reporting system already in place.

Note that the full PlayerReport UX (form wording, flow, block/mute integration) is a separate design pass, deferred until we have the right context to design it delicately. The first PR establishes the data model and basic submission path.
