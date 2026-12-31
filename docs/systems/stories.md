# Stories System

Structured narrative campaign management: task-gated episode progression, multi-owner (CHARACTER / GROUP / GLOBAL) story arcs, full GM workflow (scheduling, AGM delegation, session requests), and real-time reactivity wired into external systems (achievements, conditions, codex) with login catch-up as a safety net.

**Phase 3 complete.** All backend models, services, reactivity hooks, and API endpoints are implemented. Phase 4 is the React frontend (including the narrative message UI).

**Authoring backbone + authoring API/UI shipped.** The non-linear maturity sketchpad (per-node `maturity`, `StoryOwner.UNASSIGNED`, `Episode.resting_conclusion`/`is_ending`, `Beat.kind`/`advances`/`risk`, the WAITING_FOR_GM/RESTING frontier, the per-story `StoryNote` ledger) and the authoring/run-control API + minimal UI are in: `Story.summary` ("The Story So Far"), the GM↔player visibility contract, `POST /api/episodes/{id}/promote/`, `POST /api/stories/{id}/assign-to-owner/`, query-bounded `gm-queue`/`staff-workload`, and the `StoryAuthorPage` run-control surface (promote/assign dialogs, GM Notes panel, inline progress-state banner, nimble +Beat/+Branch). See the Visibility Contract and API sections below. The page is `/stories/author`
(`/stories/author/<id>` for a chosen story); the controls are `PromoteMaturityButton`,
`OwnerAssignDialog`, `GMNotesPanel` and `ProgressStateBanner`.

**`BeatFormDialog` reached parity with `BeatSerializer` (#3562).** Every
field `BeatSerializer` accepts is now on the form: every predicate type, `target_level`, the three
consequence pools via `ConsequencePoolPicker` (with a resolved-entries
preview), `required_mission` (SITUATION/TASK, kind-gated), and `risk` up to
the caller's own `GMLevelCap.max_beat_risk` rather than staff-only. Edit
mode adds a `GET /api/beats/{id}/readiness/` strip
(`is_ready`/`problems`/`advisories`/`effective_risk`) and a lock banner when
an open stakes-contract activation locks `risk`/`target_level`/the three
consequence pools against further edits. `StoryFormDialog` gained the
matching `privacy` select. See the `Beat` model table and "StoryScenario"
below, and [stakes.md](stakes.md)'s "Readiness (GM-facing, #3562)" section,
for the field-by-field detail.

**Battle prep toggle (#3569).** For an ENCOUNTER beat, `BeatFormDialog` mounts
an Opponents/Battle toggle (`prepMode`) above the session-prep rows: Opponents
mounts the pre-existing freeform `OpponentLinesEditor`; Battle mounts
`BattlePrepEditor` (blueprint + region + name + party side + unit lines,
`frontend/src/stories/components/BattlePrepEditor.tsx`). The two are mutually
exclusive on submit, mirroring the server XOR: Battle mode sends
`staged_battle` populated and `opponent_lines: []`; Opponents mode sends
`opponent_lines` populated and, only when the beat already had a staged
battle, an explicit `staged_battle: null` to delete it. `prepMode` seeds from
whichever the beat already carries (`beat?.staged_battle ? 'battle' :
'opponents'`) so re-opening the form on an existing beat lands on the right
tab.

**Stakes editor on the beat (#3561).** A stakes-contract engine has existed
since #1770 with no web surface at all - only the Django admin could author a
`Stake`. `StakesPanel` now mounts under the beat in two places: expanded
inline in `StoryAuthorTree`'s collapsible "Stakes" chevron, and again in
`BeatFormDialog`'s edit mode after the Scenario section. It carries the
header (declared/effective risk, target level, readiness verdict, lock
banner), the beat's `Stake` rows (`StakeRow` - template, `SubjectRefFields`
subject picker now including an ASSET case, severity, player summary), and
each stake's WIN/LOSS/WITHDRAWAL `BranchColumns` (pool, escalation, narrative
summary, and the writer fields the subject kind allows - item forfeit, NPC
lifecycle/standing/regard, faction standing, or the ASSET status transition;
WIN branches also mount `RewardLinesEditor` for money/resonance payouts).
Every write goes straight through the existing `Stake`/`StakeResolution`/
`StakeRewardLine` CRUD endpoints - no new write surface. "Add stake" reads
from the `StakeTemplate` catalog banded to the beat's risk, or takes a custom
stake; both ask what a win and a loss lead to. A new beat's form asks the same
under "Outcomes" and adds the stake once the beat is saved (#6146). Custom
stakes are hidden where staff turned off the level's
`GMLevelCap.allow_custom_stakes`. The form disables under an open activation, same lock the
serializers already enforce. See [stakes.md](stakes.md)'s "Resolution"
section for how a named branch is now selected (by authored key, not a GM
pick after the fact) and the "API" table for the editor's endpoints.
`TransitionFormDialog`'s `AddRoutingRow` gained a routing mode toggle
alongside the existing beat-outcome mode: "stake column" picks one of the
beat's stakes and a `StakeResolutionColumn`, producing a
`TransitionRequiredOutcome` row with `stake` + `required_stake_column` set
instead of `required_outcome` - see the `TransitionRequiredOutcome` model
entry below.

**Source:** `src/world/stories/`
**API Base:** `/api/stories/`, `/api/chapters/`, `/api/episodes/`, `/api/beats/`, `/api/transitions/`, `/api/group-story-progress/`, `/api/global-story-progress/`, `/api/aggregate-beat-contributions/`, `/api/assistant-gm-claims/`, `/api/session-requests/`, `/api/story-notes/`

---

## Enums

```python
# constants.py
from world.stories.constants import (
    EraStatus,              # UPCOMING, ACTIVE, CONCLUDED
    StoryOwner,             # UNASSIGNED (new default), CHARACTER, GROUP, GLOBAL
    StoryMaturity,          # PITCH, OUTLINE, PLOT — authoring-completeness of a
                            # Story / Chapter / Episode node; orthogonal to runtime
                            # StoryStatus, per-node, no cross-node ordering constraint
    BeatKind,               # SITUATION, ENCOUNTER, TASK (default), REQUIREMENT —
                            # what a beat *is*; resolution still flows through
                            # predicate_type
    ProgressStatus,         # ACTIVE, WAITING_FOR_GM, RESTING, COMPLETED, FORECLOSED — finer
                            # pointer state; is_active stays True for ACTIVE /
                            # WAITING_FOR_GM / RESTING; COMPLETED and FORECLOSED clear
                            # is_active. FORECLOSED (set by complete_story) is the
                            # honest terminal state for a run still in flight when its
                            # story concludes; a nullable resolved_at/resolved_by
                            # annotation marks a staff wrap-up layered on top.
    BeatPredicateType,      # OUTCOME_TIER (default, #3565), GM_MARKED,
                            # CHARACTER_LEVEL_AT_LEAST, ACHIEVEMENT_HELD, CONDITION_HELD,
                            # CODEX_ENTRY_UNLOCKED, STORY_AT_MILESTONE, AGGREGATE_THRESHOLD,
                            # FACTION_STANDING_AT_LEAST, NPC_REGARD_AT_LEAST
    StoryMilestoneType,     # STORY_RESOLVED, CHAPTER_REACHED, EPISODE_REACHED
    BeatOutcome,            # UNSATISFIED, SUCCESS, FAILURE, EXPIRED
    BeatVisibility,         # HINTED, SECRET, VISIBLE
    AssistantClaimStatus,   # REQUESTED, APPROVED, REJECTED, CANCELLED, COMPLETED
    SessionRequestStatus,   # OPEN, SCHEDULED, RESOLVED, CANCELLED
    # ImpactTier now lives in world.societies.constants (#4599): six scope steps,
    # PERSONAL / LOCAL (default) / CITY / REGIONAL / NATION / WORLD, used for a story's
    # scope, a stake's scope and a mission's scope ("scope" always means size). canon_review_class() maps CITY/REGIONAL to
    # the review REGIONAL gets and NATION/WORLD to the review WORLD gets (#2003, ADR-0101).
    ClimaxScope,            # EPISODE, CHAPTER, STORY: what a deciding fight decides (#6136)
    CanonReviewStatus,      # PENDING, CLEARED, CHANGES_REQUESTED — lifecycle of a
                            # staff CanonReview of a world-touching story (#2003).
)

# types.py — pre-Phase-1 (unchanged)
from world.stories.types import (
    StoryStatus,            # ACTIVE, INACTIVE, COMPLETED, CANCELLED
    StoryPrivacy,           # PUBLIC, PRIVATE, INVITE_ONLY
    ParticipationLevel,     # CRITICAL, IMPORTANT, OPTIONAL
    ConnectionType,         # THEREFORE, BUT
    AnyStoryProgress,       # StoryProgress | GroupStoryProgress | GlobalStoryProgress
)
```

---

## Hierarchy

```
Era  (temporal tag — not a hierarchy parent)

Story (CHARACTER / GROUP / GLOBAL owner)
  -> Chapter (major arc)
    -> Episode (node in the episode DAG)

Episode <-- Transition --> Episode                 (directed edges; nullable target = authoring frontier)
Episode <-- Beat                                   (predicates attached to an episode)
Episode <-- EpisodeProgressionRequirement          (gates all outbound transitions from this episode)
Transition <-- TransitionRequiredOutcome           (gates this specific transition)
```

---

## Models

### Era

Temporal metaplot tag. One ACTIVE era enforced by partial unique constraint.

| Field | Type | Notes |
|-------|------|-------|
| `name` | SlugField (unique) | |
| `display_name` | CharField | Human-readable |
| `season_number` | PositiveIntegerField | Player-facing "Season N" |
| `description` | TextField | |
| `status` | EraStatus | UPCOMING / ACTIVE / CONCLUDED |
| `activated_at` | DateTimeField (nullable) | |
| `concluded_at` | DateTimeField (nullable) | |

`Era.objects.get_active()` — returns the single ACTIVE era or None.

---

### Story

Top-level campaign container.

| Field | Type | Notes |
|-------|------|-------|
| `title`, `description` | CharField / TextField | `description` = GM-facing pitch/internal authoring text (GM-only — see Visibility Contract) |
| `summary` | TextField (blank) | Player-facing "The Story So Far" — GM-maintained running recap; surfaced to players via the role-gated detail serializers, PITCH-blanked. NOT auto-generated. Added in `0031_story_summary` |
| `status` | StoryStatus | ACTIVE, INACTIVE, COMPLETED, CANCELLED |
| `privacy` | StoryPrivacy | PUBLIC, PRIVATE, INVITE_ONLY |
| `owner` | StoryOwner | Who the story belongs to: UNASSIGNED (default) / CHARACTER / GROUP / GLOBAL — `create_*_progress` rejects UNASSIGNED stories |
| `scope` | ImpactTier | How big the story is, LOCAL by default (#2003, ADR-0101, widened by #4599). PERSONAL to LOCAL are never reviewed; CITY and REGIONAL take the REGIONAL review (auto-clears for EXPERIENCED+ GMs); NATION and WORLD take the WORLD review, which needs a CLEARED `CanonReview` before staked beats pay (auto-downgrade, never hard-block). Authored by the Lead GM within their `GMLevelCap.max_impact_tier`, frozen once a review is CLEARED. A stake's scope never exceeds its story's scope. |
| `maturity` | StoryMaturity | PITCH (default) / OUTLINE / PLOT — authoring completeness |
| `character_sheet` | FK → character_sheets.CharacterSheet (nullable) | For CHARACTER-owned stories |
| `created_in_era` | FK → stories.Era (nullable) | |
| `covenant` | FK → covenants.Covenant (nullable) | For GROUP-owned stories; when a legend completion names nobody, only members of this covenant who sit at the table are credited |
| `owners` | M2M → accounts.AccountDB | Accounts that run the story besides the GM of its table. A GM who gives the story up is taken off |
| `active_gms` | M2M → gm.GMProfile | |
| `primary_table` | FK → gm.GMTable (nullable) | Lead GM's table; used for AGM claim permission check |

**Organizations a story touches (#2731).** A story names an organization by giving it a
`StoryProtectedSubject` row (`subject_kind=FACTION`, `subject_organization` set; story-level or
beat-level), the same rows custody protection reads. While the story is ACTIVE, each of its
active participants is on the business of every organization it names this way, any number of
them (`world.societies.on_business`, owner ruling 2026-12-11: "Any named org counts"). There is
no organization field on `Story` itself. `Story.cached_active_protected_subjects` holds the
active rows; `StoryProtectedSubject` clears it on save and delete (`PopsParentRowsMixin`).

---

### GM ↔ Player Visibility Contract

Authoring text on Story / Chapter / Episode is split into a **GM-only** lens and
a **player-facing** lens, enforced server-side in two independent places.

**The split:**

| Field | Audience | Notes |
|-------|----------|-------|
| `description` | GM/staff only | The internal authoring "pitch"/intent text. Stripped from the serialized payload for any non-privileged viewer |
| `consequences` (Chapter, Episode) | GM/staff only | Stripped from the serialized payload for any non-privileged viewer (absent on the Story serializer — the pop is a safe no-op there) |
| `summary` | Player-facing | "The Story So Far" running recap. Visible to players, **but blanked to `""` while the node's `maturity == PITCH`** so an unfinished node leaks nothing |
| `Transition.required_outcomes` | GM/staff only | Nested routing rules (beat- and stake-level predicates, #3563). Stripped for non-privileged viewers by `TransitionSerializer.to_representation` |
| `Episode.routing_problems` | GM/staff only | The routing report's dead-end and ambiguity lines (list and detail, #3563). Stripped by `_gm_text_gate` |

There is **no dedicated `pitch` field** — by design: `description` *is* the GM
pitch, `summary` *is* the player recap. (Resolves design follow-up I-2.)

**Owner account names (#5403).** `StoryDetailSerializer.owners` lists an owner's username only
to that player, the story's GMs (`user_is_staff_or_story_gm`: an active GM or the Lead GM of the primary
table) and staff; anybody else gets an empty list. The list serializer sends a count only.

**Enforcement point 1 — detail serializers.** `StoryDetailSerializer`,
`ChapterDetailSerializer`, and `EpisodeDetailSerializer` each override
`to_representation()` to call the shared `_gm_text_gate(serializer, data, story,
node_maturity)` helper (in `serializers.py`). The helper's role test is
`_viewer_may_see_gm_text(serializer, story)`, the one predicate behind every
GM-only field, wrapping `can_view_story_gm_text(user, story)`: authenticated AND
one of staff, the Lead GM of `story.primary_table`, or an owner of the story. If
that test fails (player, anonymous, or **no request in context**), the gate pops
`description`/`consequences` and blanks `summary` when `node_maturity == PITCH`.
**Default-deny:** with no request/user in context the most-restrictive (player)
treatment is applied, so GM text never leaks by default (locked by tests; see
`test_views_*` default-deny coverage). The Chapter gate is keyed on
`instance.story`; the Episode gate on `instance.chapter.story`. The same
`_viewer_may_see_gm_text` test also gates `Transition.required_outcomes` and
`Episode.routing_problems`, applied directly in `TransitionSerializer` and
folded into `_gm_text_gate` for Episode (#3563) rather than reusing
`classify_story_log_viewer_role`, which is a separate role classifier that
drives `serialize_story_log` beat-visibility instead (owners are privileged for
GM text but not for that log).

**Enforcement point 2 — `serialize_story_log`.** Independently, the per-beat
story log (`services/story_log.py::serialize_story_log`) gates GM-only beat
internals: `visible_internal_description` (from `beat.internal_description`) and
`visible_gm_notes` / `visible_internal_notes` (from completion/resolution
`gm_notes`) are populated **only** for privileged roles
(`_PRIVILEGED_ROLES = {VIEWER_ROLE_LEAD_GM, VIEWER_ROLE_STAFF}`); players get
`None`. Players also have SECRET-beat `player_hint` suppressed and the log
scoped to their own character's completions/resolutions. `no_access` → empty
list.

**The log of an ended story (#5833).** `StoryViewSet.log` reads the run through
`services/story_log.py::story_log_progress`: the active progress row, else the
ended one (for a Group story, the latest run at a table where the reader sits).
So the rule is the same before and after the end: a Group story's log takes a
seat at the run's table, and the entries are that run's. A war covenant is
dissolved by its story's end; its members at that moment still read the story
and its log (`stories_readable_by`).

The two enforcement points are deliberately separate: serializer
`to_representation` guards node-level authoring prose; `serialize_story_log`
guards per-beat/per-resolution narrative internals.

---

### Chapter

Major arc within a story.

| Field | Type | Notes |
|-------|------|-------|
| `story` | FK → Story | `related_name="chapters"` |
| `title`, `description` | CharField / TextField | |
| `order` | PositiveIntegerField | Unique per story |
| `is_active` | BooleanField | |
| `maturity` | StoryMaturity | PITCH (default) / OUTLINE / PLOT — authoring completeness |
| `summary`, `consequences` | TextField | |

---

### Episode

Node in the episode DAG. Transitions are the edges.

| Field | Type | Notes |
|-------|------|-------|
| `chapter` | FK → Chapter | `related_name="episodes"` |
| `title`, `description` | CharField / TextField | |
| `order` | PositiveIntegerField | Unique per chapter |
| `is_active` | BooleanField | |
| `maturity` | StoryMaturity | PITCH (default) / OUTLINE / PLOT — promotion to PLOT gated by `promote_episode_maturity` |
| `resting_conclusion` | TextField | Player-facing text shown when progress RESTS here; required before PLOT promotion |
| `is_ending` | BooleanField | Explicit "this is an ending" marker; satisfies PLOT promotion when there is no outbound transition |
| `summary`, `consequences` | TextField | |

`episode.outbound_transitions` — reverse from Transition.source_episode.
`episode.beats` — reverse from Beat.episode.
`episode.progression_requirements` — reverse from EpisodeProgressionRequirement.episode.

---

### Transition

First-class directed edge in the episode DAG.

| Field | Type | Notes |
|-------|------|-------|
| `source_episode` | FK → Episode | `related_name="outbound_transitions"` |
| `target_episode` | FK → Episode (nullable) | Null = authoring frontier |
| `connection_type` | ConnectionType | THEREFORE / BUT narrative flavor |
| `connection_summary` | TextField | Short narrative description |
| `order` | PositiveIntegerField | Tie-breaker for eligibility ordering |

`transition.required_outcomes` — reverse from TransitionRequiredOutcome.transition.

**Routing is fully automatic (#3565, retiring `TransitionMode.GM_CHOICE`).** Zero
eligible outbound transitions is the authoring frontier (`resolve_frontier`); one
eligible transition fires; several fire the lowest `(order, pk)` edge, never a
runtime GM pick - the GM's judgment call is when they author the `order` values,
not after the party has already played the beat.

`services/routing.py::routing_report(episode)` / `routing_reports_for_episodes(ids)`
build a `RoutingReport` before any of that plays out. Dead ends: a beat's FAILURE,
its EXPIRED when it has a deadline, or a stake's LOSS that no outbound transition
accepts, each tested with `rule_accepts` over a hypothetical outcome map where
anything unpinned counts as satisfiable. Ambiguities: pairs of outbound transitions
whose requirement sets never contradict (`_contradict`) - that pair is a silent
authoring mistake, since the lowest `(order, pk)` one always wins. The report is
advisory only, it never blocks saving or resolving. An episode with no outbound
transitions gets an empty report (that is the authoring frontier by design, not a
dead end), and a rule that references another episode's beat is never counted
toward a dead end. It surfaces as `routing_problems` on `EpisodeListSerializer` and
`EpisodeDetailSerializer` (the list view preloads one report per episode on the
page via `routing_reports_for_episodes`) and as `routing_ambiguous` on detail. The
payload's `required_outcomes` rows carry `beat_title` and `stake_summary` so the
graph and the author tree can render the rule without a second fetch.

`Transition.cached_required_outcomes` is a `cached_property`, and the identity map
means the same Python `Transition` instance can be handed back across unrelated
calls in one process, so a stale cached list survives past the write that changed
it. Every writer of `TransitionRequiredOutcome` rows (`save_transition.py`'s
`save_transition_with_outcomes`, and `TransitionRequiredOutcomeViewSet.perform_create` /
`perform_update` / `perform_destroy`) pops `cached_required_outcomes` from the
transition's `__dict__` right after writing, so the next read re-queries instead of
reusing the pre-write list. New code that loads rules for many transitions at once
(the way `routing_reports_for_episodes` does for a page of episodes) should follow
that function's plain filtered query keyed by `transition_id__in=...`, not a
`Prefetch(..., to_attr="cached_required_outcomes")`: Django's `to_attr` prefetch
decides whether it already ran via `hasattr(instance, to_attr)`, so it silently
no-ops on an instance the identity map already populated once, which is exactly the
same staleness bug in different clothes.

---

### EpisodeProgressionRequirement

Beat that must reach `required_outcome` before any outbound transition is eligible (AND across all rows per episode).

| Field | Type | Notes |
|-------|------|-------|
| `episode` | FK → Episode | `related_name="progression_requirements"` |
| `beat` | FK → Beat | |
| `required_outcome` | BeatOutcome | Default SUCCESS |

---

### TransitionRequiredOutcome

Per-transition routing predicate. All rows on a given transition must be satisfied (AND). OR semantics = multiple transitions.

| Field | Type | Notes |
|-------|------|-------|
| `transition` | FK → Transition | `related_name="required_outcomes"` |
| `beat` | FK → Beat | |
| `required_outcome` | BeatOutcome | |
| `required_outcome_key` | CharField (blank) | Beat-level rows only (`clean()` rejects it on episode-level rows); also requires `Beat.outcome_key` to equal this value, in addition to the outcome match above. Routes on which scenario option ended the run (#3565) - e.g. "negotiate" vs "fight" - the same shape `StakeResolution.outcome_key` used first (#1760) |
| `stake` | FK → `stories.Stake` (null) | Stake-level routing instead of beat-level (see [stakes.md](stakes.md)'s "`TransitionRequiredOutcome.stake` + `required_stake_column`" section). Exactly one predicate shape per row: `stake` set requires `required_stake_column` and forbids `required_outcome` (both enforced in `clean()`); `stake` null requires `required_outcome`. Authored via `TransitionFormDialog`'s `AddRoutingRow` stake-column mode (#3561) |
| `required_stake_column` | `StakeResolutionColumn` (blank) | With `stake` set: satisfied iff that stake's `StakeOutcome.column` equals this value |

---

### Beat

Boolean predicate attached to an episode. Flat discriminator model — all config fields are nullable; `clean()` enforces exactly the right fields for each predicate type.

**Core fields:**

| Field | Type | Notes |
|-------|------|-------|
| `episode` | FK → Episode | `related_name="beats"` |
| `predicate_type` | BeatPredicateType | See below for per-type config fields |
| `outcome` | BeatOutcome | Current state; history in BeatCompletion |
| `outcome_key` | CharField (blank) | `MissionOption.key` of the scenario option that ended the run which resolved this beat (#3565), denormalised from `BeatCompletion.outcome_key`; blank for combat, battle, decisive-check and GM-marked completions. `TransitionRequiredOutcome.required_outcome_key` routes on it |
| `visibility` | BeatVisibility | HINTED (default) / SECRET / VISIBLE |
| `internal_description` | TextField | Author/staff view |
| `player_hint` | TextField | Shown while active (HINTED or VISIBLE) |
| `player_resolution_text` | TextField | Shown in story log after completion |
| `deadline` | DateTimeField (nullable) | When it passes, the beat resolves EXPIRED as a real completion (#3558) - see "Expiry" below |
| `clock_size` | PositiveSmallIntegerField (default 0) | Scene clock size in ticks (#3567); 0 means no clock. `RunBeatAction` opens a `SceneClock` of this size when the beat runs; combat round starts and the GM's `advance_clock` gesture fill it. A full clock resolves the beat EXPIRED - see the Run Beat section's "Scene clock" below |
| `agm_eligible` | BooleanField | True = AGM may claim this beat |
| `order` | PositiveIntegerField | |
| `kind` | BeatKind | SITUATION / ENCOUNTER / TASK (default) / REQUIREMENT — what the beat *is*; resolution still flows through `predicate_type` |
| `advances` | BooleanField | Default True; False = Tangent (recorded for history, never gates a transition) |
| `risk` | CharField (RenownRisk choices) | Default NONE. The stakes-wager declaration (ADR-0067), how life-threatening/consequential this beat is, backing a full stakes contract (`Stake`/`StakeResolution`/`StakeContractActivation`, #1770). Drives Legend award magnitude on SUCCESS via `RISK_LEGEND_AWARDS`, scaled by the beat's effective risk. Authoring trust-gated in `BeatSerializer`: staff may author any value; a non-staff GM is capped to their own `GMLevelCap.max_beat_risk` (`world.gm.services.gm_max_risk`), not staff-only (#3562). While an open `StakeContractActivation` exists on the beat, `risk` is locked against any change (staff included; see [stakes.md](stakes.md)'s beat-side lock). See [stakes.md](stakes.md) for the full contract model, chain rule, and effective-risk formula |
| `target_level` | PositiveSmallIntegerField (nullable) | The character level this beat's stakes are declared against (e.g. "EXTREME at level 4"). Required (via readiness validation, not `clean()`) when `risk != NONE`. Compared against the actual party's average level at activation to compute effective risk — see [stakes.md](stakes.md). While a scene runs the beat it is also that scene's level, and a non-staff GM is held to `GMLevelCap.max_check_level` when writing it (#5405). The API returns it as null to anyone `can_view_story_gm_text` refuses |

**Expiry (#3558):** a past-deadline beat resolves through `expire_beat` /
`complete_beat_expired` (`world.stories.services.beats`), the same completion tail
every other beat resolution uses - it is not a bare field flip. Four sites call
`complete_beat_expired`, each per-beat inside its own savepoint (`_expire_each`) so
one beat's failure never aborts the sweep: the cron sweep `expire_overdue_beats`, the
two lazy sites that fire when a progress record checks its transitions
(`_expire_overdue_beats_for_episode` in `transitions.py`,
`_expire_overdue_beats_for_episodes` in `views.py`) - all three reach it through
`expire_beat`, which locks the beat and re-checks the deadline first - and the scene
clock fill (`world.scenes.clock_services._complete_filled_clock_beat`, #3567), which
calls `complete_beat_expired` directly, after the filling transaction commits, under
its own lock-then-check rather than `expire_beat`'s deadline check (a clock has no
deadline field to re-check). Expiry fires
the beat's `expired_consequences` pool with every effect type except `LEGEND_AWARD`
skipped (expiry earns no legend, ADR-0066), grades any open stakes LOSS, and closes the
open `StakeContractActivation` - see [stakes.md](stakes.md). For a GROUP-owned story the
credited participants are those of `characters_seated_for` the story at the run's table (each
once, a covenant's story without outsiders), not whoever satisfied the predicate. See ADR-0256.

**Per-predicate config fields (exactly one set should be non-null per predicate type):**

| Predicate type | Required field(s) |
|---------------|------------------|
| `CHARACTER_LEVEL_AT_LEAST` | `required_level` (PositiveIntegerField) |
| `ACHIEVEMENT_HELD` | `required_achievement` FK → achievements.Achievement |
| `CONDITION_HELD` | `required_condition_template` FK → conditions.ConditionTemplate |
| `CODEX_ENTRY_UNLOCKED` | `required_codex_entry` FK → codex.CodexEntry |
| `STORY_AT_MILESTONE` | `referenced_story` FK → Story, `referenced_milestone_type` (StoryMilestoneType), `referenced_chapter` FK → Chapter (nullable), `referenced_episode` FK → Episode (nullable) |
| `AGGREGATE_THRESHOLD` | `required_points` PositiveIntegerField |
| `FACTION_STANDING_AT_LEAST` | one of `required_society` FK → Society or `required_organization` FK → Organization, plus `required_standing` IntegerField (-1000..1000) |
| `NPC_REGARD_AT_LEAST` | `required_npc_sheet` FK → CharacterSheet (the NPC), plus `required_standing` IntegerField (-1000..1000, shared with `FACTION_STANDING_AT_LEAST`) - a named NPC's regard for the character (#3570) |
| `OUTCOME_TIER` | (no config fields; the default, #3565) - graded by a scenario run, an encounter, a battle, or a decisive check, never authored config |
| `GM_MARKED` | (no config fields; no longer the default - authored only for an out-of-band fact a machine grader cannot see, #3565) |

**Owner behaviour for auto-evaluation (`evaluate_auto_beats`):**
- CHARACTER owner: all predicate types evaluated against `progress.character_sheet`.
- GROUP / GLOBAL owner: the sheet predicates (ACHIEVEMENT_HELD, CONDITION_HELD, CODEX_ENTRY_UNLOCKED, CHARACTER_LEVEL_AT_LEAST, FACTION_STANDING_AT_LEAST, NPC_REGARD_AT_LEAST) succeed when **any** member matches: the characters seated at the run's table for GROUP (`characters_seated_for`), active `StoryParticipation` rows for GLOBAL. A success stays even if that member later leaves. STORY_AT_MILESTONE is evaluated without a sheet.
- AGGREGATE_THRESHOLD is write-path triggered (via `record_aggregate_contribution`), not evaluated by `evaluate_auto_beats`.

#### Session prep: `BeatOpponentLine` / `BeatStagedTemplate` / `BeatStagedBattle` (#3425, #3569)

A GM authors, ahead of the session, exactly what an ENCOUNTER or SITUATION beat
stages in the room — child rows on the `Beat`, no standalone reusable prep
object (copy-beat tooling is a deferred follow-up). An ENCOUNTER beat stages
either a freeform opponent roster (`BeatOpponentLine`) or a whole pre-built
battle (`BeatStagedBattle`), never both - the first kind-vs-prep XOR rule in
the app, enforced on both sides: `BeatStagedBattle.clean()` refuses to save
while the beat has any `opponent_lines`, and `BeatOpponentLine.clean()`
refuses to save while the beat has a `staged_battle`.

**`BeatOpponentLine`** (`related_name="opponent_lines"`, ENCOUNTER beats):

| Field | Type | Notes |
|-------|------|-------|
| `beat` | FK → Beat | CASCADE |
| `creature_template` | FK → combat.CreatureTemplate | PROTECT; the bestiary entry to spawn |
| `count` | PositiveSmallIntegerField | Default 1; how many to spawn |
| `position_name` | CharField (blank) | Authored position hint, resolved by name against the run-time room's `Position` set at run time (not a live FK — the room isn't known until the beat runs) |
| `order` | PositiveIntegerField | |

**`BeatStagedTemplate`** (`related_name="staged_templates"`, SITUATION beats):

| Field | Type | Notes |
|-------|------|-------|
| `beat` | FK → Beat | CASCADE |
| `situation_template` | FK → mechanics.SituationTemplate (nullable) | PROTECT |
| `challenge_template` | FK → mechanics.ChallengeTemplate (nullable) | PROTECT |
| `order` | PositiveIntegerField | |

Exactly one of `situation_template`/`challenge_template` is set per row —
enforced by a DB `CheckConstraint` (`beatstagedtemplate_exactly_one_template`)
plus a mirroring `clean()`.

**`BeatStagedBattle`** (`related_name="staged_battle"`, one per ENCOUNTER beat, #3569):

| Field | Type | Notes |
|-------|------|-------|
| `beat` | O2O → Beat | CASCADE; one staged battle per beat |
| `blueprint` | FK → battles.BattleMapBlueprint | PROTECT; the map this beat's battle is cloned from at run time |
| `name` | CharField (blank) | Battle name; blank uses the name of the blueprint |
| `region` | FK → areas.Area (nullable) | SET_NULL; optional region the battle is set in (`Battle.region`) |
| `party_side_role` | CharField (`BattleSideRole`) | Default DEFENDER; which side the running scene's party is enlisted on |

**`BeatStagedBattleUnit`** (`related_name="unit_lines"` on `BeatStagedBattle`, #3569):

| Field | Type | Notes |
|-------|------|-------|
| `staged_battle` | FK → BeatStagedBattle | CASCADE |
| `template` | FK → battles.BattleUnitTemplate | PROTECT |
| `side_role` | CharField (`BattleSideRole`) | Default ATTACKER |
| `place_name` | CharField (blank) | Blueprint place name to spawn at; blank spawns unplaced |
| `count` | PositiveSmallIntegerField | Default 1, min 1 |
| `order` | PositiveIntegerField | |

`BeatSerializer` exposes `opponent_lines`/`staged_templates` as nested
read-write child lists, and `staged_battle` as a single nested object
(`BeatStagedBattleSerializer`, with `unit_lines` nested inside it), including
the update path: a custom `update()` diffs incoming rows against the beat's
existing children **by id** (an id present + matching an existing row = edit;
no id, or an id not found = create; an existing row whose id is absent from
the payload = delete). Omitting `opponent_lines`/`staged_templates` entirely
from a PATCH leaves the rows untouched; an explicit empty list clears them.
`staged_battle` follows the same "omitted = untouched" rule but distinguishes
it from deletion by sentinel rather than by emptiness - omitting the key
entirely leaves the staged battle untouched, while `{"staged_battle": null}`
explicitly deletes it (`None` is itself a legal payload value there, unlike
an empty list). `validate()` mirrors the XOR/ENCOUNTER-only invariants as a
400 before either write lands, including on a kind change away from
ENCOUNTER while a staged battle already exists.

#### Run Beat (#3425, #3569)

`RunBeatAction` (`run_beat`, `actions/definitions/gm_story.py`) instantiates
a beat's authored session prep into the GM's live scene in one call: sets
`Scene.running_beat`, and for `kind=ENCOUNTER` branches on whether the beat
has a `BeatStagedBattle`. With no staged battle it creates a `CombatEncounter`
(`story_beat=beat`, `risk_level` mapped from `Beat.risk` — see below) and
spawns each opponent line via `spawn_opponent_lines`
(`world.combat.encounter_prep`; position looked up by name against the room's
`Position` set, an unresolvable name spawns without position rather than
refusing the line); for `kind=SITUATION`, instantiates each staged template
via `instantiate_situation`/`instantiate_challenge` exactly as
`SetSituationAction`/`PlaceChallengeAction` do. Each line runs in its own DB
savepoint - a failing line is logged and skipped, never aborting the whole
run; `result.data` reports a per-line outcome. REQUIREMENT kinds are refused
(nothing to run); re-running the same beat while it is already the scene's
`running_beat` is an idempotent no-op; running a *different* beat is
refused until the running one has its outcome.

**One running scene per beat (#3567).** Before writing a new `running_beat`,
`RunBeatAction` also refuses when a *different* active `Scene` already runs this
same beat, so a clock never couples two tables to one countdown. A battle this
beat staged runs the same beat on its own private scene by design (see the
Battle arm below) and is excluded from that check - the GM's table scene and
its spun-off battle scene both legitimately run the beat at once; any other
second scene is refused.

**Scene clock (#3567).** When `beat.clock_size > 0`, `RunBeatAction` opens a
`SceneClock` of that size via `start_scene_clock` (`world.scenes.clock_services`)
- keyed by beat, so the battle scene above shares the same clock as the GM's
table scene rather than getting its own. Re-running an already-running beat
reuses the open clock instead of opening a second one. Combat round starts
(`begin_declaration_phase`, `world.combat.services`) and the GM's
`AdvanceClockAction` (`advance_clock`, telnet `story clock [n]`) each spend one
or more ticks (`tick_scene_clock`); battle rounds never call
`begin_declaration_phase`, so a staged battle's own rounds do not tick the
clock - only combat encounters and the GM gesture do. A full clock stamps the
`SceneClock` FILLED and resolves the beat EXPIRED through `complete_beat_expired`
after the ticking transaction commits (ADR-0264). The clock also closes -
without completing the beat - when the beat completes by any other route
(`close_open_clock_for_beat`) or when the scene that opened it ends
(`close_scene_clocks(scene, SCENE_ENDED)`, called from `finish_scene_full`, which
closes only the clocks opened in *that* scene - a battle scene's own clock row
survives its GM table scene finishing, and vice versa). A re-run of the beat
after its clock closed opens a fresh one. The scene detail payload's `clock`
field (`{size, filled}`, every viewer - see [scenes.md](scenes.md)) is the
open clock on the scene's `running_beat`, not the beat's authored `clock_size`.

**Battle arm (#3569).** With a `BeatStagedBattle`, `_run_battle_beat` stages a
`Battle` instead of a `CombatEncounter`: an already-running, unconcluded
`Battle(story_beat=beat)` is returned as-is (`already_staged=True` - a GM
pressing Run twice never spawns a second battle); otherwise it calls
`stage_battle(name, risk_level, blueprint=staged.blueprint,
campaign_story=beat.episode.chapter.story, region=staged.region,
location=scene.room)` (`world.battles.staging`), sets
`battle.story_beat = beat` (so `activate_stakes_for_battle` and
`resolve_battle_beats` scope to this one beat - see battles.md's "Stakes /
Beat Wiring"), links the battle's scene to the beat's episode via
`EpisodeScene`, and grants the running GM `is_gm` on that scene (mirroring
`CreateBattleAction`). `name` falls back to the blueprint's name when
`staged.name` is blank. Every authored `BeatStagedBattleUnit` line then spawns
via `spawn_units_from_template` onto the matching `BattleSide`, at the named
blueprint place when one is given (an unknown place name logs and spawns the
unit unplaced) - each line runs in its own savepoint, log-and-continue on
failure, same as the opponent-line loop. Finally, every active non-GM
participant of the *running scene* who is physically present in the scene's
room (an account's off-scene alts are not swept in) is enlisted on
`staged.party_side_role` via `enlist_participant`. `result.data` carries
`battle_id`, `battle_scene_id`, `risk_level`, `units`, `enlisted`, and
`already_staged`. The web Run Beat tab (below) navigates to
`/scenes/{battle_scene_id}/battle` on a successful dispatch.

**Scenario start (#3565).** A SITUATION or TASK beat carrying a scenario
(`Beat.required_mission` set) also starts that scenario for the scene's
whole party via `start_scenario_for_scene(beat, scene)` -
`world.missions.services.run` - reusing an already-ACTIVE run for the same
beat (including one `gm_assign_mission` started earlier for a single
character) rather than duplicating it; the run/rejoin id surfaces in
`result.data["scenario_instance_id"]`. A SITUATION beat keeps placing its
staged templates too, in the same call. ENCOUNTER beats are unchanged by
this; an ENCOUNTER beat's `required_mission`, if any, is ignored by the run
and reported through the assign path as before. `GMListRunnableBeatsAction`
(`gm_list_runnable_beats`) rows carry `has_scenario` (`required_mission_id is
not None`) so the GM panel can show which runnable beats have a scenario
prepped before the GM presses Run.

Gated by `IsSceneGMPrerequisite` + `MinimumGMLevelPrerequisite(JUNIOR)`, plus
a re-check in `execute()` that the acting GM actually runs the beat's story:
reuses `CanMarkBeat.has_object_permission` via a duck-typed request shim
(`SimpleNamespace(user=account)`) — the same permission `BeatSerializer
.get_can_mark` already calls outside DRF.

**Risk mapping (RenownRisk → combat RiskLevel):** NONE → low, LOW → low,
then name-for-name (MODERATE/HIGH/EXTREME). `lethal` is never auto-set — GM
adjusts it afterward via the existing `UpdateEncounterSettingsAction`.
`stakes_level` is not prefilled (no beat-side source).

`GMListRunnableBeatsAction` (`gm_list_runnable_beats`) is the read side:
lists ENCOUNTER/SITUATION beats on the episode currently active (per
`get_active_progress_for_story`) on stories the acting GM runs — staff see
every table-assigned story, a non-staff GM only stories where they are the
Lead GM. Each row's `staged_battle_name` names the `BeatStagedBattle`'s
blueprint when an ENCOUNTER beat has one, else `None` - one query across all
rows, never per-row (#3569). Each row also carries `clock_size` (#3567), the
beat's authored scene clock size (0 = no clock). Feeds the web `GMAdjudicationPanel`'s Run Beat
tab, which shows a "Start siege" button (instead of the plain "Run" button)
for a `staged_battle_name`-carrying row and navigates the GM to
`/scenes/{battle_scene_id}/battle` on a successful run.

`AdvanceClockAction` (`advance_clock`, #3567) spends ticks on the acting GM's
scene's running beat's open clock: kwarg `by` (default 1, a whole number ≥ 1),
gated `IsSceneGMPrerequisite` + `MinimumGMLevelPrerequisite(JUNIOR)` - the same
gate as `RunBeatAction`. Wraps `tick_scene_clock`; refuses (`_NO_CLOCK`) when
the scene runs no beat or the beat has no open clock. `result.data` carries
`{size, filled, filled_now}` - `filled_now` is true exactly when this call
closed the clock. Telnet: `story clock [n]` (`commands/story.py`); web: the GM
story rail's Advance button (see [scenes.md](scenes.md)'s GM story rail
section).

`Scene.running_beat` (FK → `arxii.Beat`, nullable, `SET_NULL`,
`related_name="running_scenes"`, string-FK form matching
`CombatEncounter.story_beat`) is the first-class "this scene is running this
beat" pointer, written only by `RunBeatAction` and cleared by
`finish_scene_full`. Exposed on `SceneListSerializer` (inherited by the detail
serializer) as `running_beat` (`{id, risk, clock_size}`) for GM/staff viewers - never
beat internals.

#### Objective-first grading (#3559)

An OUTCOME_TIER beat never waits on a GM ruling to close. Three replacements
for the old "park it and let a GM review" path, all deleted along with
`BeatOutcome.PENDING_GM_REVIEW`:

- **Scope:** `beat_for_scene_conclusion(scene, explicit_beat)`
  (`world.stories.services.beats`) is the single seam a concluded fight or
  battle asks "which beat do I grade." An explicitly linked beat
  (`CombatEncounter.story_beat` / `Battle.story_beat`) wins when it's still
  UNSATISFIED OUTCOME_TIER; otherwise the scene's `running_beat` wins under
  the same condition **and only when its `kind` is ENCOUNTER** (a GM declared
  the fight itself as the objective). Anything else grades nothing - a brawl
  during a heist never closes the heist, and combat/battle grading each touch
  at most one beat, never every beat sharing the scene.
- **Play always ends the beat (#5849):** a fight, battle, decisive check, mission run,
  contribution or deadline that ends a legend beat never raises for who to credit. See "Who a completion credits" below.
- **Outlier clamp:** a roll that lands above or below every authored tier no
  longer parks the beat - `clamp_tier_to_pool` (`world.checks
  .consequence_resolution`) fires the best authored tier of the same polarity
  that doesn't exceed the roll (an exact match fires itself); `beat.outcome`
  still records the true rolled tier via `record_outcome_tier_completion`.
- **Withdrawal:** a fled or abandoned encounter never grades the beat at all
  - `resolve_stakes_for_withdrawal` (`world.stories.services.stake_resolution`)
  resolves the open stakes contract's WITHDRAWAL branches structurally and
  leaves the beat `UNSATISFIED`, open for a future attempt. See
  [stakes.md](stakes.md#resolution-pr2).
- **Missing tier row is content, not a pause:** `EncounterOutcomeMapping` and
  `BattleOutcomeMapping` rows are required, non-null content now - a missing
  (outcome, risk) pair or outcome logs an error and leaves the beat open
  rather than falling back to a pending state. Tracked on the admin
  required-content sentinel (`web.admin.tuning.required_content`, #3444).

---

### StoryScenario (#3565)

A story beat's body is the mission scenario graph (`MissionNode` /
`MissionOption` / `MissionOptionRoute` / route candidates - see
[missions.md](missions.md)) - not a second,
story-local option engine.
`StoryScenario` is the thin ownership link on the stories side that says
which story a scenario belongs to, so `world.missions` never imports `Story`
(ADR-0010, ADR-0258): ownership is read through the reverse relation
`template.story_scenario.story`, never the other way.

| Field | Type | Notes |
|-------|------|-------|
| `story` | FK → Story | `related_name="scenarios"`, CASCADE |
| `template` | O2O → missions.MissionTemplate | `related_name="story_scenario"`, CASCADE |
| `created_at` | DateTimeField (auto_now_add) | |

A story-owned template is created RESTRICTED with an empty `availability_rule`
and `base_weight=0`; the board and opportunity querysets exclude any
template with `story_scenario__isnull=False`, so a GM's scenario never
appears as a public quest offer. The link is immutable after creation - a
scenario is never re-parented to another story. See
[missions.md](missions.md) for the authoring gate, permission
class, and the ENCOUNTER option kind.

`Beat.required_mission` (FK → missions.MissionTemplate, nullable) is the
beat's pointer to its scenario's template, catalog or story-owned alike -
unchanged by this work. `BeatSerializer.scenario` surfaces the linked
template's id and name (or null) so the story author page can show "Design
scenario" vs "Open canvas".

`required_mission` is authored directly on `BeatFormDialog` (SITUATION/TASK
beats only, #3562) via an `EntitySearchField` over
`listMissionTemplates`/`getMissionTemplate` - the catalog-mission
alternative to the `/scenario/` bespoke-graph action above. `BeatSerializer.
validate` caps a non-staff GM's write to `scenario_scope_q(user)`
(`world.missions.permissions`, the same scope the Missions Studio API
enforces, #3565) whenever the value is set and changing; an untouched
existing value (e.g. authored by staff) is left alone. Switching a beat's
`kind` away from SITUATION/TASK in the form clears the picker's state so the
payload never silently carries a stale FK the form no longer shows.

---

### AggregateBeatContribution

Per-character contribution ledger for AGGREGATE_THRESHOLD beats.

| Field | Type | Notes |
|-------|------|-------|
| `beat` | FK → Beat | `related_name="aggregate_contributions"` |
| `character_sheet` | FK → CharacterSheet | Who contributed |
| `persona` | FK → Persona (nullable) | The face worn when contributing; a completion lists that face (#5403) |
| `roster_entry` | FK → RosterEntry (nullable) | Audit: which tenure was active |
| `points` | PositiveIntegerField | |
| `era` | FK → Era (nullable) | Active era at time of contribution |
| `source_note` | TextField | What produced this contribution |
| `recorded_at` | DateTimeField (auto_now_add) | |

`AggregateBeatContribution.objects.total_for_beat(beat)` → int sum.

---

### AssistantGMClaim

AGM claim lifecycle on an `agm_eligible` beat.

| Field | Type | Notes |
|-------|------|-------|
| `beat` | FK → Beat | `related_name="agm_claims"` |
| `assistant_gm` | FK → gm.GMProfile | The claiming AGM |
| `status` | AssistantClaimStatus | REQUESTED → APPROVED/REJECTED/CANCELLED → COMPLETED |
| `approved_by` | FK → gm.GMProfile (nullable) | Lead GM who approved/rejected |
| `rejection_note` | TextField | |
| `framing_note` | TextField | Scene framing authored by Lead GM |
| `created_at` | DateTimeField (auto_now_add) | |
| `updated_at` | DateTimeField (auto_now) | |

Partial unique constraint: no duplicate active claims per (beat, assistant_gm) where status is REQUESTED or APPROVED.

---

### SessionRequest

Scheduling request for an episode that requires GM involvement.

| Field | Type | Notes |
|-------|------|-------|
| `episode` | FK → Episode | `related_name="session_requests"` |
| `status` | SessionRequestStatus | OPEN → SCHEDULED → RESOLVED (or CANCELLED) |
| `event` | FK → events.Event (nullable) | Set when SCHEDULED |
| `open_to_any_gm` | BooleanField | If True, any GM may claim |
| `assigned_gm` | FK → gm.GMProfile (nullable) | A GM asked for by name, who can read the request. It does not decide whose queue the request is in: that is the story's present GM (#5764) |
| `initiated_by_account` | FK → accounts.AccountDB (nullable) | Who requested the session |
| `notes` | TextField | |
| `created_at` | DateTimeField (auto_now_add) | |
| `updated_at` | DateTimeField (auto_now) | |

---

### BeatCompletion

Append-only audit ledger. One row per beat outcome event. Owner-aware: exactly one of `character_sheet` / `gm_table` / neither is populated.

| Field | Type | Notes |
|-------|------|-------|
| `beat` | FK → Beat | `related_name="completions"` |
| `character_sheet` | FK → CharacterSheet (nullable) | CHARACTER owner |
| `gm_table` | FK → gm.GMTable (nullable) | GROUP owner |
| `roster_entry` | FK → roster.RosterEntry (nullable) | Audit: active tenure at time of completion |
| `outcome` | BeatOutcome | |
| `era` | FK → Era (nullable) | Active era at completion |
| `gm_notes` | TextField | |
| `danger_declared_after` | RenownRisk | Danger a GM adds when marking a GM_MARKED beat, beyond the risk set beforehand (#4599). Capped by `GMLevelCap.max_beat_risk`; settlement takes the higher of this and the contract's locked risk. Shown on the story log to the Lead GM and staff |
| `stake_activation` | OneToOne → StakeContractActivation (nullable, SET_NULL) | The contract this completion settled, so a table's run can be summed at its story end (#4599) |
| `recorded_at` | DateTimeField (auto_now_add) | |

The final beat of an ending episode (`Episode.is_ending`) also settles the table's **story end**:
the progress record flips to COMPLETED and every staked completion of that run is summed at the
story-end size (`stories.services.legend_settlement.settle_story_end`). Every way a story ends
settles it through the one function `stories.services.beats.settle_story_end_for_run`: the final
beat, and the explicit `complete_story` (which settles each active table's run before it
forecloses the progress). Every kind of beat completion goes through the shared completion tail
(`_create_completion_and_fire_pool`), so a marked outcome, an aggregate crossing and an
auto-evaluated beat all pay the beat share and can end the story. A battle's own conclusion pays
its routed beat at fight size Battle, so the tail is told `pays_legend=False` for it and the
beat share is not paid twice.

#### Who a completion credits (#5837, #5849)

One function decides it, `stories.services.beats._marked_participants`. It matters for a
covenant's (GROUP) story, when the completion awards legend (from the beat's pool or a stake
branch):

| How the beat ends | Who is credited |
|---|---|
| A beat under an open stakes contract | the contract's own list; the pool's `LEGEND_AWARD` is not fired |
| Somebody is named (a mission run's faces) | those named |
| A fight | the faces of the characters who fought |
| Points that characters add to a beat | everybody who added points, a guest under the beat's open stakes contract included |
| A decisive check, a battle, a GM's mark with nobody named | the members with a seat at the run's table, one entry for each character; on a covenant's story only those still in the covenant |

"Those who fought" are the characters still in the fight when it ends; when there are none, nobody
is credited and no member stands in. A character with two faces seated is listed once: standing, regard and reward
writers use the face seated first, and a legend deed goes to the face the character is wearing.

A completion that awards no legend keeps what was named, so its effects reach nobody new.

A fight is already marked complete when its beat is graded, so it is passed to the beat pool's
`ResolutionContext.encounter`, which prices that pool's legend (a stake branch's legend is not
passed it). A character's own story pays that character. Legend still needs a price. With no contract, no passed fight
and no declared danger, the pool pays only when a credited character is in a fight that is still
running, at that fight's danger, and only the credited characters enlisted in that fight. A mission run does not price the beat's pool.

When nobody can be credited (a world story, or an empty table), a GM's mark is refused before
anything is written. Every other way completes the beat instead: `_create_completion_and_fire_pool`
asks `_legend_goes_to_nobody`, every `LEGEND_AWARD` is left unfired, the other effects and the
stakes still fire, and a warning is logged. A mission run on a beat a GM would mark passes
`from_run=True` to skip the refusal. A fled or abandoned fight leaves a withdrawal
branch's `LEGEND_AWARD` unfired the same way.

`clean()` enforces owner consistency: CHARACTER → `character_sheet` required; GROUP → `gm_table` required; GLOBAL → both null.

---

### EpisodeResolution

Append-only audit ledger. One row per episode resolved. Owner-aware.

| Field | Type | Notes |
|-------|------|-------|
| `episode` | FK → Episode | `related_name="resolutions"` |
| `character_sheet` | FK → CharacterSheet (nullable) | CHARACTER owner |
| `gm_table` | FK → gm.GMTable (nullable) | GROUP owner |
| `chosen_transition` | FK → Transition (nullable) | Null = frontier pause |
| `resolved_by` | FK → gm.GMProfile (nullable) | |
| `era` | FK → Era (nullable) | |
| `gm_notes` | TextField | |
| `resolved_at` | DateTimeField (auto_now_add) | |

---

### StoryProgress

Per-character pointer into a CHARACTER-owned story's episode DAG.

| Field | Type | Notes |
|-------|------|-------|
| `story` | FK → Story | `related_name="progress_records"` |
| `character_sheet` | FK → CharacterSheet | Must equal `story.character_sheet` (clean() enforced) |
| `current_episode` | FK → Episode (nullable) | Null = not started or frontier |
| `is_active` | BooleanField | Stays True for ACTIVE / WAITING_FOR_GM / RESTING; COMPLETED and FORECLOSED clear it |
| `status` | ProgressStatus | ACTIVE (default) / WAITING_FOR_GM / RESTING / COMPLETED / FORECLOSED — set by `set_progress_status` / `resolve_frontier` (FORECLOSED set by `complete_story`) |
| `resolved_at` | DateTimeField (nullable) | Non-null = a FORECLOSED thread wrapped up by staff (see `resolve_foreclosed_progress`) |
| `resolved_by` | FK → gm.GMProfile (nullable, SET_NULL) | GMProfile that wrapped up the foreclosed thread |
| `started_at` | DateTimeField (auto_now_add) | |
| `last_advanced_at` | DateTimeField (auto_now) | Updated on each advance |

Unique per (story, character_sheet).

---

### GroupStoryProgress

Per-GMTable pointer into a GROUP-owned story's episode DAG. The whole table shares one trail.

| Field | Type | Notes |
|-------|------|-------|
| `story` | FK → Story | `related_name="group_progress_records"` |
| `gm_table` | FK → gm.GMTable | |
| `current_episode` | FK → Episode (nullable) | |
| `is_active` | BooleanField | Stays True for ACTIVE / WAITING_FOR_GM / RESTING; COMPLETED and FORECLOSED clear it |
| `status` | ProgressStatus | ACTIVE (default) / WAITING_FOR_GM / RESTING / COMPLETED / FORECLOSED |
| `resolved_at` | DateTimeField (nullable) | Non-null = a FORECLOSED thread wrapped up by staff (see `resolve_foreclosed_progress`) |
| `resolved_by` | FK → gm.GMProfile (nullable, SET_NULL) | GMProfile that wrapped up the foreclosed thread |
| `started_at` | DateTimeField (auto_now_add) | |
| `last_advanced_at` | DateTimeField (auto_now) | |

Unique per (story, gm_table).

---

### GlobalStoryProgress

Singleton pointer per GLOBAL-owned story.

| Field | Type | Notes |
|-------|------|-------|
| `story` | OneToOneField → Story | `related_name="global_progress"` |
| `current_episode` | FK → Episode (nullable) | |
| `is_active` | BooleanField | Stays True for ACTIVE / WAITING_FOR_GM / RESTING; COMPLETED and FORECLOSED clear it |
| `status` | ProgressStatus | ACTIVE (default) / WAITING_FOR_GM / RESTING / COMPLETED / FORECLOSED |
| `resolved_at` | DateTimeField (nullable) | Non-null = a FORECLOSED thread wrapped up by staff (see `resolve_foreclosed_progress`) |
| `resolved_by` | FK → gm.GMProfile (nullable, SET_NULL) | GMProfile that wrapped up the foreclosed thread |
| `started_at` | DateTimeField (auto_now_add) | |
| `last_advanced_at` | DateTimeField (auto_now) | |

---

### StoryNote

Append-only OOC authorial memory attached to a Story — general story notes and future-idea seeds. Distinct from per-node pitch text. **Never player-visible.** Not promotable; purely informational for the next author. No edit/delete in the API (the ViewSet omits the update/destroy mixins → PATCH/PUT/DELETE return 405).

| Field | Type | Notes |
|-------|------|-------|
| `story` | FK → Story | `related_name="notes"` |
| `author_account` | FK → accounts.AccountDB (nullable, SET_NULL) | Stamped from the requesting account in the serializer; never accepted from client input |
| `body` | TextField | Note content (blank/whitespace-only rejected by serializer) |
| `created_at` | DateTimeField (auto_now_add) | |

No `Meta.ordering` on the model; the ViewSet queryset orders `-created_at`. Access is gated by `CanAccessStoryNotes` (staff, story owner, active GM, or Lead GM of the story's primary table). The API sends `author_name`, never the account number (#5833): the account name of staff or a GM, "Story owner" for an owner who is a player, null when there is no author.

---

## Service Functions

All services in `src/world/stories/services/`.

### beats.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `evaluate_auto_beats` | `(progress: AnyStoryProgress) -> None` | Re-evaluates all non-GM_MARKED beats; flips UNSATISFIED beats whose predicate is now met; writes BeatCompletion rows; calls `maybe_create_session_request` on exit. GROUP and GLOBAL stories take any active member who meets the predicate, `FACTION_STANDING_AT_LEAST` and `NPC_REGARD_AT_LEAST` included (#5837). A completion that awards legend credits a covenant's members who sit at the table; where nobody can be credited (a world story) the beat stays open and a warning is logged. |
| `record_gm_marked_outcome` | `(*, progress, beat, outcome, gm_notes="", participants=None, extra_participants=None, resolved_by=None, outcome_key="", from_run=False) -> BeatCompletion` | GM manually resolves a GM_MARKED beat; raises `BeatNotResolvableError` if wrong type or invalid outcome. `resolved_by` (#2123) - the marking GM's `GMProfile` (Lead GM or an approved Assistant GM); when set and the outcome is SUCCESS/FAILURE, credits GM Story Reward XP via `world.stories.services.gm_rewards.credit_gm_story_reward` after commit. `None` (the default, and always the case from the machine-graded `record_outcome_tier_completion`) skips the award. On a GROUP story, a completion that awards legend (from the beat's pool or a stake branch), with nobody named and no open stakes contract: the members with a seat at the run's table are credited, through `_seated_members` (#5837), which keeps only those in the story's covenant; a beat under a contract keeps the contract's own list. A legend nobody could be given raises `LegendAwardScopeError` or `LegendAwardParticipantMissingError` before anything is written, unless `from_run=True` (a mission run reports the ending; see "Who a completion credits"). |
| `legend_mark_refusal` | `(*, progress, beat, outcome, participants, extra_participants) -> str \| None` | Why a mark would be refused for its legend; `MarkBeatInputSerializer` asks it so the web answers 400 with the sentence (#5837) |
| `record_aggregate_contribution` | `(*, beat, character_sheet, points, source_note="") -> AggregateBeatContribution` | Records contribution, re-evaluates beat atomically, flips to SUCCESS if threshold crossed |
| `record_outcome_tier_completion` | `(*, progress, beat, outcome_tier, participants=None, gm_notes="", pays_legend=True, fought=None, encounter=None) -> BeatCompletion` | Machine-graded outcome on an OUTCOME_TIER beat (#3559): `success_level > 0` is SUCCESS, else FAILURE; the pool fires at the best authored tier not exceeding the roll (`clamp_tier_to_pool`), the completion records the true tier. A fled or abandoned fight never reaches this - see `resolve_stakes_for_withdrawal` |
| `record_scenario_outcome` | `(*, progress, beat, outcome, outcome_tier, outcome_key, participants=None) -> BeatCompletion` | Records a scenario run's ending on an OUTCOME_TIER beat (#3565, closes #3560); called from `world.missions.services.beat.on_mission_complete_for_beat` via `beat_outcome_for_route`. `outcome` is SUCCESS or FAILURE only - the scenario graph already decided it (the terminal route's authored `beat_outcome`, or the tier's sign, or SUCCESS for a tier-less BRANCH terminal). `outcome_tier` is the graded tier for a CHECK/ENCOUNTER terminal (fires the tier-aware pool) or `None` for a BRANCH terminal (fires the coarse pool). `outcome_key` is the `MissionOption.key` that ended the run, written to `BeatCompletion.outcome_key` and denormalised onto `Beat.outcome_key` for `TransitionRequiredOutcome.required_outcome_key` to route on |
| `beat_for_scene_conclusion` | `(scene, explicit_beat) -> Beat \| None` | The one beat a concluded fight or battle may grade (#3559) - see [Objective-first grading](#objective-first-grading-3559) above |
| `expire_overdue_beats` | `(now=None) -> int` | Cron sweep; completes every UNSATISFIED past-deadline beat via `expire_beat` (#3558), one savepoint per beat (`_expire_each`); returns the count of beats whose outcome changed. Idempotent |
| `complete_beat_expired` | `(beat: Beat) -> BeatCompletion \| None` | Resolves a beat EXPIRED as a real completion (#3558): fires `expired_consequences` with `LEGEND_AWARD` skipped, grades open stakes LOSS, closes the contract, writes the ledger row. `None` when the story has no active progress to credit (outcome still flips). Called by `expire_beat` (deadline path) and, directly, by `world.scenes.clock_services._complete_filled_clock_beat` (scene clock fill, #3567, ADR-0264) |
| `expire_beat` | `(beat: Beat, *, now=None) -> BeatCompletion \| None` | Locks the beat row, no-ops if not UNSATISFIED or the deadline hasn't passed, else delegates to `complete_beat_expired`. Idempotent; the per-beat entry point every deadline-based expiry site calls (the scene clock fill calls `complete_beat_expired` directly instead - see above) |

### transitions.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `get_eligible_transitions` | `(progress: AnyStoryProgress) -> list[Transition]` | Returns eligible outbound transitions ordered `(order, pk)`; lazily expires overdue beats; raises `ProgressionRequirementNotMetError` if any gate is unmet |

### routing.py (#3563)

Authoring-time routing report; see the Transition section above for the full
write-up.

| Function | Signature | Description |
|----------|-----------|-------------|
| `routing_report` | `(episode: Episode) -> RoutingReport` | One episode's dead ends and ambiguities |
| `routing_reports_for_episodes` | `(episode_ids: Iterable[int]) -> dict[int, RoutingReport]` | Same report for any number of episodes, in four queries |
| `rule_accepts` | `(req, beat_outcomes, stake_columns) -> bool` | Whether one requirement could be met under a hypothetical outcome map; unpinned counts as satisfiable |
| `beat_title` | `(beat: Beat) -> str` | First line of the beat's internal description, capped for labels |

### climax.py (#6136)

| Function | Returns |
|----------|---------|
| `climax_of(beat)` | A `ClimaxReport`: `scope`, the `ClimaxScope` a fight on this beat decides (`EPISODE`, `CHAPTER` or `STORY`) or `None`, and `missing`, a sentence for the GM on each thing that keeps the fight ordinary. The beat must be settled by its fight's outcome in a story that is not marked as non-lethal, it must be the last open beat of its episode, carry a risk, and every stake must have a losing branch with its `narrative_summary` written. |

`climax_of` decides which curve is suggested for the fight, and so how fast and how far its intensity climbs (`world/combat/escalation.py` `suggested_curve`). A GM can pick another curve.

### episodes.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `_select_transition` | `(progress: AnyStoryProgress) -> Transition` | The transition that fires now (#3565): zero eligible edges is a genuine frontier (routes through `resolve_frontier`) or raises `NoEligibleTransitionError`; several eligible edges fire the lowest `(order, pk)` - routing is decided when the episode is authored, never by a GM after the players act |
| `resolve_episode` | `(*, progress, gm_notes="", resolved_by=None) -> EpisodeResolution` | Selects the transition via `_select_transition`, creates EpisodeResolution, advances progress; raises `NoEligibleTransitionError` on bad state (`AmbiguousTransitionError` is retired along with `TransitionMode.GM_CHOICE` - routing is fully automatic). Now reconciles progress.status after advancing (`_reconcile_status_after_advance`): a non-PLOT target routes through `resolve_frontier` (WAITING_FOR_GM / RESTING), a PLOT target clears a stale frontier status back to ACTIVE, a None target is left untouched. Distinguishes a genuine authoring frontier (current episode has *no* outbound transitions → `resolve_frontier`) from a transient routing block (outbound transitions exist but none routable yet → status stays ACTIVE) before re-raising `NoEligibleTransitionError`. When `resolved_by` is set: stamps `touch_gm_activity` (#2004) *and* credits GM Story Reward XP (#2123) via `gm_rewards.credit_gm_story_reward` |
| `resolve_refusal` | `(progress, episode) -> str \| None` | Why this run cannot be resolved as this episode: it is on no episode, or on another one (named). `ResolveEpisodeInputSerializer` and telnet's `ResolveEpisodeAction` both ask it before `resolve_episode` (#5837) |
| `start_refusal` | `(episode: Episode) -> str \| None` | Why the story cannot start on this episode, or `None`: the one rule of `StartStoryInputSerializer` and `start_story` (#5764) |
| `start_story` | `(episode: Episode) -> AnyStoryProgress` | Puts the active run of the episode's story on that episode, for every owner, then evaluates its beats (which opens a due session request) (#5764). Also takes a run that paused at the frontier on to an episode it has not played, and sets its status back to ACTIVE. Raises `StoryNotStartableError` when the story ended, has no active run or is on an episode already, or when the episode was resolved before |
| `_reconcile_status_after_advance` | `(progress: AnyStoryProgress) -> None` | Internal; called by `resolve_episode` after the atomic advance — see above |

### completion.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `complete_story` | `(*, story: Story) -> Story` | Idempotent (no-op if already COMPLETED). Sets `status=COMPLETED` + `completed_at`, forecloses every still-active progress record across all three owner models, dissolves any linked CAMPAIGN covenant, then credits GM Story Reward XP (#2123) to `story.primary_table.gm` (no-op when orphaned — `primary_table is None`) via `_credit_story_completion_reward` |
| `resolve_foreclosed_progress` | `(*, progress: AnyStoryProgress, resolved_by: GMProfile \| None) -> AnyStoryProgress` | Stamps `resolved_at`/`resolved_by` on a FORECLOSED progress record; idempotent; `resolved_by=None` is legal (staff without a GMProfile) |

### gm_rewards.py (#2123)

The players-served scaling formula + self-dealing guard shared by every GM Story Reward
convergence point. Depends on `world.gm` (per ADR-0010: the more specific `world.stories`
app depends on the more general/reusable `world.gm` primitives — GM identity, table
membership, the reward service itself — never the reverse).

| Function | Signature | Description |
|----------|-----------|-------------|
| `players_served_for_owner` | `(*, owner, gm_profile, character_sheet=None, gm_table=None, story=None) -> int` | CHARACTER: 1, unless the credited GM's own account owns the character (self-dealing) or no `character_sheet` was resolvable → 0. GROUP: count of `characters_seated_for` the `story` at `gm_table` (each once, and for a covenant's story only its members and those who take part), excluding the GM's own characters, capped at `MAX_GROUP_PLAYERS_SERVED` (8). GLOBAL/anything else: 0 (deferred — no players-served formula fits a world-scope story yet) |
| `credit_gm_story_reward` | `(*, resolved_by, owner, character_sheet, gm_table, story, per_player_xp, event_cap, label) -> None` | Computes `players_served_for_owner` and calls `world.gm.services.award_gm_story_reward`; no-ops when `resolved_by` is `None` or `players_served` is 0. `label` becomes the aggregate (never player-naming) tail of the XP transaction description, e.g. `"GM reward: beat #12 resolved for 3 player(s)"` |

### feedback.py (#2123)

| Function | Signature | Description |
|----------|-----------|-------------|
| `submit_story_feedback` | `(*, story, reviewer, reviewed_player, is_gm_feedback, comments, category_ratings) -> StoryFeedback` | The convergence point for creating a `StoryFeedback` row (+ its `TrustCategoryFeedbackRating` children) — replaces the ORM calls that used to live inline in `StoryFeedbackCreateSerializer.create`. When `is_gm_feedback` is set, also credits the reviewed GM with GM Story Reward XP (see `_maybe_award_gm_feedback_xp` below). Uniqueness `(story, reviewer, reviewed_player)` is the model's own constraint — enforces "one counted feedback per player per story" |
| `_maybe_award_gm_feedback_xp` | `(*, feedback, story, reviewer, reviewed_player) -> None` | Guards: reviewer must be a served participant (an active-or-historical `StoryParticipation` row in this story — never a spectator); `reviewed_player` must have a `GMProfile`; the average rating must round to a positive `rating_band` (ratings are bounded -2..2, so the band is 1 or 2). Awards `GMRewardConfig.feedback_xp_per_rating_point * rating_band` via `award_gm_story_reward`, with `event_cap` set to that same product (only the weekly ceiling can further truncate it). The XP transaction description is deliberately aggregate ("story feedback") — never names the rating player, per the leak rule |

### progress.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `get_active_progress_for_story` | `(story: Story) -> AnyStoryProgress \| None` | Dispatches on owner: CHARACTER → first active StoryProgress; GROUP → first active GroupStoryProgress; GLOBAL → global_progress OneToOne accessor |
| `advance_progress_to_episode` | `(progress, target_episode) -> None` | Updates `current_episode`, auto-stamps `last_advanced_at` and calls `activate_running_story` |
| `activate_running_story` | `(story: Story) -> None` | The one place an INACTIVE story becomes ACTIVE (#5764): it has a GM table, or is GLOBAL, and stands on an episode. Called when it is placed on an episode and when it gets a table (`tables.assign_story_to_table`). COMPLETED and CANCELLED stay |
| `create_character_progress` | `(*, story, character_sheet, current_episode=None) -> StoryProgress` | Creates progress + immediately `evaluate_auto_beats` to catch retroactive matches (Phase 3). Raises `StoryNotAssignedError` if `story.owner == UNASSIGNED` |
| `create_group_progress` | `(*, story, gm_table, current_episode=None) -> GroupStoryProgress` | GROUP equivalent of `create_character_progress`; same UNASSIGNED guard |
| `create_global_progress` | `(*, story, current_episode=None) -> GlobalStoryProgress` | GLOBAL equivalent; same UNASSIGNED guard |

### frontier.py

When a player cannot advance, decide whether the story is WAITING_FOR_GM (immature content remains — the author intends more) or RESTING (nothing authored remains — deliberately ambiguous, never COMPLETED).

| Function | Signature | Description |
|----------|-----------|-------------|
| `set_progress_status` | `(progress: AnyStoryProgress, status: ProgressStatus) -> None` | Sets `status` on any progress type; COMPLETED also clears `is_active`, every other status keeps `is_active` True. Saves `status`, `is_active`, `last_advanced_at` |
| `resolve_frontier` | `(progress: AnyStoryProgress) -> None` | Sets WAITING_FOR_GM (any Episode in the story still PITCH/OUTLINE) or RESTING (all PLOT). Never sets COMPLETED — only an explicit staff/owner action does that. Caller must only invoke when the player genuinely cannot advance. The immature-content check is a story-wide heuristic ("any Episode below PLOT"); per-DAG-reachability refinement is a documented follow-up |

### maturity.py

Maturity-promotion validation. Forward promotion is gated by minimal per-node content rules; lateral moves and demotion are always allowed (non-linear sketchpad).

| Function | Signature | Description |
|----------|-----------|-------------|
| `promote_episode_maturity` | `(episode: Episode, target: StoryMaturity) -> Episode` | Sets `episode.maturity` to `target`. Promotion *to PLOT* requires a non-empty `resting_conclusion` AND either an outbound transition or `is_ending`; otherwise raises `MaturityPromotionError`. Returns the saved episode. **Exposed via `POST /api/episodes/{id}/promote/`**, whose `PromoteEpisodeInputSerializer.validate()` mirrors this exact PLOT-gate so the violation is a 400 (not a service-raised 500). *Note: the gate predicate is currently duplicated between this service and the serializer — extracting a shared predicate is a recorded follow-up* |

### reactivity.py (Phase 3)

External-facing entry points called by achievements, conditions, codex, and progression services after mutations. Each hook invalidates the relevant `CharacterSheet` cache and re-evaluates auto-beats across the character's active stories across all three owners (CHARACTER via `StoryProgress`; GROUP via `GMTableMembership.left_at__isnull=True`; GLOBAL via active `StoryParticipation`).

| Function | Signature | Description |
|----------|-----------|-------------|
| `on_character_state_changed` | `(sheet) -> None` | General-purpose re-evaluation entry point; called by the specific hooks below, and directly by two new writers so an `NPC_REGARD_AT_LEAST`/`FACTION_STANDING_AT_LEAST` beat can flip in the same request (#3570): `world.npc_services.regard.record_npc_regard_event` (inside its transaction, after the relationships-track mirror call) and `world.societies.renown.bump_society_reputation`/`bump_organization_reputation` (after a non-zero reputation write; a zero delta is a no-op that skips the call) |
| `on_character_level_changed` | `(sheet) -> None` | Called by progression after `CharacterClassLevel` mutation; invalidates class-level cache |
| `on_achievement_earned` | `(sheet, achievement) -> None` | Called by `achievements.services.grant_achievement`; invalidates achievement cache |
| `on_condition_applied` | `(sheet, condition_instance) -> None` | Called by `conditions.services.apply_condition` after instance creation |
| `on_condition_expired` | `(sheet, condition_template) -> None` | Called by `conditions.services.remove_condition` after instance delete |
| `on_codex_entry_unlocked` | `(sheet, codex_entry) -> None` | Called by `CharacterCodexKnowledge.add_progress` when status flips UNCOVERED→KNOWN |
| `on_story_advanced` | `(story) -> None` | Internal cascade called by `resolve_episode`; re-evaluates STORY_AT_MILESTONE beats referencing the advanced story |

### login.py (Phase 3)

Hook called from `Character.at_post_puppet`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `catch_up_character_stories` | `(character) -> None` | Re-evaluates auto-beats across active stories and drains queued `NarrativeMessageDelivery` rows via `narrative.services.deliver_queued_messages`; safety net for mutations whose real-time hook didn't fire while offline |

### narrative.py (Phase 3)

Stories → narrative integration. Composes and fans out `NarrativeMessage` deliveries after BeatCompletion and EpisodeResolution rows are committed.

| Function | Signature | Description |
|----------|-----------|-------------|
| `notify_beat_completion` | `(completion, progress) -> None` | Fans out a NarrativeMessage with `category=STORY`, `related_beat_completion` populated, body defaulting to `beat.player_resolution_text` |
| `notify_episode_resolution` | `(resolution, progress) -> None` | Fans out a NarrativeMessage with `related_episode_resolution` populated, body using `transition.connection_summary` with fallback to `episode.summary` |
| `notify_foreclosed_resolved` | `(*, progress, resolved_by) -> None` | Fans out an honest closure NarrativeMessage (`category=STORY`, `related_story` set) when a FORECLOSED thread is wrapped up. Body acknowledges the thread ended unresolved — never claims completion. Called from `resolve_foreclosed_progress` |

Called from all three BeatCompletion creation sites (`_evaluate_and_record_beat`, `record_gm_marked_outcome`, `record_aggregate_contribution`) and `resolve_episode`.

### assistant_gm.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `request_claim` | `(*, beat, assistant_gm, framing_note="") -> AssistantGMClaim` | AGM requests claim; raises `BeatNotAGMEligibleError` if beat not flagged |
| `approve_claim` | `(*, claim, approver, framing_note=None) -> AssistantGMClaim` | Lead GM approves; raises `ClaimStateTransitionError` / `ClaimApprovalPermissionError` |
| `reject_claim` | `(*, claim, approver, note="") -> AssistantGMClaim` | Lead GM rejects |
| `cancel_claim` | `(*, claim) -> AssistantGMClaim` | AGM cancels own claim (REQUESTED only) |
| `complete_claim` | `(*, claim, completer) -> AssistantGMClaim` | Lead GM marks APPROVED claim COMPLETED |

### scheduling.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `maybe_create_session_request` | `(progress: AnyStoryProgress) -> SessionRequest \| None` | Idempotent; creates OPEN SessionRequest when episode has eligible transitions AND GM involvement is needed |
| `create_event_from_session_request` | `(*, session_request, name, scheduled_real_time, host_persona, location_id, description="", is_public=True) -> Event` | Bridges OPEN SessionRequest to Events system; transitions to SCHEDULED. The host may start it in a room that a GM who runs the story now (`accounts_running`) has a right to |
| `cancel_session_request` | `(*, session_request) -> SessionRequest` | OPEN → CANCELLED |
| `resolve_session_request` | `(*, session_request) -> SessionRequest` | SCHEDULED → RESOLVED |

### story_log.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `serialize_story_log` | `(story, requester_role) -> list[dict]` | Builds ordered chapter/episode/beat log with role-gated visibility |

### dashboards.py

| Function | Signature | Description |
|----------|-----------|-------------|
| `compute_story_status` | `(progress: AnyStoryProgress) -> StoryStatusSummary` | Structured status summary (StoryEpisodeStatus + position + scheduling info); callers render their own labels. The service returns no human-readable strings |
| `compute_story_status_line` | `(progress: AnyStoryProgress) -> str` | **Added in the authoring backbone** (it did not exist before — earlier doc/plan references to it were aspirational). Player-facing one-liner for the dashboard. Branches on `progress.status` FIRST: WAITING_FOR_GM / RESTING / COMPLETED return deliberately-ambiguous copy that never implies finality at a pause/rest and is reassuring at WAITING_FOR_GM; FORECLOSED returns an honest nudge (unresolved) or closure (resolved) line — never the ACTIVE fall-through; ACTIVE describes the current position from `compute_story_status`. GM/staff dashboards use the structured status + `last_advanced_at`, not this string |

---

## Exceptions

```python
from world.stories.exceptions import (
    StoryError,                         # Base; has user_message property
    BeatNotResolvableError,             # Wrong predicate type or invalid outcome
    NoEligibleTransitionError,          # No eligible outbound transition (frontier or blocked)
    ProgressionRequirementNotMetError,  # Episode-level gate not satisfied
    BeatNotAGMEligibleError,            # beat.agm_eligible is False
    ClaimStateTransitionError,          # Claim not in expected state for transition
    ClaimApprovalPermissionError,       # Approver is not Lead GM or staff
    SessionRequestNotOpenError,         # Session request not in expected state
    StoryNotAssignedError,              # create_*_progress against an UNASSIGNED story
    MaturityPromotionError,             # Episode failed PLOT-promotion validation
)
```

Never pass `str(exc)` to API responses — use `exc.user_message`.

---

## API Endpoints

### Dashboard / Custom Actions

| Method | URL | Permission | Description |
|--------|-----|------------|-------------|
| GET | `/api/stories/{pk}/log/` | Participant or staff | Story log with visibility filtering |
| GET | `/api/stories/my-active/` | Authenticated | Player's active CHARACTER-owned stories |
| GET | `/api/stories/gm-queue/` | GMProfile required | Lead GM's episodes-ready-to-run dashboard. Response includes `episodes_ready_to_run`, `pending_agm_claims`, `assigned_session_requests` (the open or scheduled request of the episode each led story stands on, whoever `assigned_gm` names, #5764), and `waiting_for_gm` (active progress rows parked at `ProgressStatus.WAITING_FOR_GM` — no eligible transition yet, a dropped ball — each with `last_advanced_at` + `days_waiting`). **Query-bounded** (follow-up #2/#3 resolved): `_collect_gm_queue` hoists every per-story lookup into a batched pass keyed on candidate episodes via the `GMQueueBuckets` / `_GMQueueInputs` dataclasses, so total query count is a small constant independent of how many stories the GM leads. Locked by `assertNumQueries` in `tests/test_views_gm_queue.py`. Response shape/values/order unchanged from the pre-bounding loop |
| GET | `/api/stories/staff-workload/` | Staff | Cross-story metrics: per-GM queue depth, `stale_stories`, `stories_at_frontier`, and `stories_waiting_for_gm` (WAITING_FOR_GM progress across all three owners, any age, with `days_waiting`). **Query-bounded** (follow-up #2 resolved): per-GM queue depth assembled from batched inputs via the `_StaffPerGMInputs` dataclass (one query per map, zero per-GM/per-story queries); the stale / waiting / frontier sections are one `.values()` scan per progress model (fixed three queries each), not per-row. Locked by `assertNumQueries` in `tests/test_views_staff_workload.py`. **Per-GM membership is status-agnostic**: the per-GM section iterates the full `GMProfile.objects.filter(tables__primary_stories__isnull=False).distinct()` set (a GM whose only primary story is non-active still appears with `episodes_ready=0` + their status-agnostic `pending_claims`) — preserved/restored after the C2 bounding refactor briefly narrowed it to active-lead-story GMs |
| POST | `/api/stories/expire-beats/` | Staff | Trigger `expire_overdue_beats` |
| POST | `/api/stories/{pk}/assign-to-owner/` | Lead GM of `story.primary_table` or staff (`IsLeadGMOnStoryOrStaff`) | Lift a story out of UNASSIGNED. Body: `{owner, character_sheet?, gm_table?}`. For a GM who is not staff, `gm_table` is the story's own table and `character_sheet` has an active seat there (#5693). Sets `Story.owner` and creates the owner-appropriate progress record atomically (CHARACTER → also sets `story.character_sheet` + `create_character_progress`; GROUP → `create_group_progress` + `assign_story_to_table`, so the GM of `gm_table` runs the story; GLOBAL → `create_global_progress`). Returns the updated `StoryDetailSerializer`. **400 if the story is not currently UNASSIGNED** (re-assignment is rejected by `AssignStoryInputSerializer.validate()` — would otherwise 500 on a duplicate progress row or silently corrupt scope). **400 on a scope↔target invariant violation** (CHARACTER requires `character_sheet` and forbids `gm_table`; GROUP requires `gm_table` and forbids `character_sheet`; GLOBAL forbids both; UNASSIGNED is not an accepted input scope — excluded from the ChoiceField) |

### Episode Custom Actions

| Method | URL | Permission | Description |
|--------|-----|------------|-------------|
| POST | `/api/episodes/{pk}/promote/` | Lead GM of `story.primary_table` or staff (`IsLeadGMOnStoryOrStaff`) | Set the episode's authoring maturity. Body: `{target}` (a `StoryMaturity` value). Calls `promote_episode_maturity`; returns the updated `EpisodeDetailSerializer`. The **PLOT-gate** is mirrored in `PromoteEpisodeInputSerializer.validate()` so a violation surfaces as a clean **400** (`MaturityPromotionError().user_message`) instead of a service-raised 500. The gate fires **only** on an upward move *to* PLOT (lateral moves and demotions are unvalidated by design — non-linear sketchpad); it requires a non-empty `resting_conclusion` AND (≥ 1 outbound transition OR `is_ending`) |
| POST | `/api/episodes/{pk}/start/` | Lead GM of `story.primary_table` or staff (`IsLeadGMOnStoryOrStaff`) | Start the story on this episode, for all three owners. No body. Calls `start_story`; returns the `EpisodeDetailSerializer`. `StartStoryInputSerializer` asks `start_refusal` first: 400 with its sentence (#5764) |
| POST | `/api/episodes/{pk}/resolve/` | Lead GM of `story.primary_table` or staff | Fire `resolve_episode`. Body: `{progress_id?, gm_notes?}` - no `chosen_transition` (#3565): routing is automatic, the lowest-order eligible edge fires. Returns 201 with the `EpisodeResolution`; a 400 with `NoEligibleTransitionError().user_message` when nothing is routable yet, and a 400 with `resolve_refusal`'s sentence when the run is on no episode or another one. |

### Beat Actions

| Method | URL | Permission | Description |
|--------|-----|------------|-------------|
| POST | `/api/beats/{pk}/mark/` | Lead GM, staff, or the Assistant GM approved for the beat (`CanMarkBeat`) | `record_gm_marked_outcome`; body: `{outcome, gm_notes?}`; 400 with the legend refusal's sentence when nobody can be credited. |
| POST | `/api/beats/{pk}/contribute/` | The player of a character who takes part in the story or in the beat's open stakes contract (`may_contribute_to_beat`, #5034), or staff | `record_aggregate_contribution`; body: `{points, source_note?}` |
| POST | `/api/beats/{pk}/scenario/` | Lead GM or staff (`CanAssignMissionToBeat`) | GM authors a scenario graph as this beat's body (#3565). Body: `{name, summary, risk_tier}`; creates the `MissionTemplate` (one entry node) plus its `StoryScenario` ownership row via `create_scenario_for_beat`, sets `beat.required_mission`, returns the `MissionTemplateSerializer` payload. Idempotent (200, not 201) when the beat already has a story-owned scenario; 400 when `required_mission` already points at a staff catalog template (a GM cannot take ownership of catalog content) |

Session prep (#3425) has no bespoke ViewSet action — `run_beat`/
`gm_list_runnable_beats` ride the generic REGISTRY action-dispatch seam
(`POST /api/actions/characters/{id}/dispatch/`, `useDispatchPlayerAction` on
the web, `GMAdjudicationPanel`'s Run Beat tab), the same seam every other
`gm_*` adjudication verb uses. See "Run Beat (#3425)" above.

**`GET /api/scenes/{id}/scenario/`** (#3565, `world.scenes.views` +
`world.scenes.scenario_services.build_scene_scenario_payload`) is the scene's
read of the mission scenario it is running - the party's node and the GM's
ballots - not a stories-app endpoint, but the run-time counterpart to
`POST /api/beats/{id}/scenario/` above. A read-only, no-writes composition:
for the caller's own participating character, the current group beat (the
same shape as `journal/{instance}/group-beat/`); for staff or a viewer with
standing on the running story (`viewer_has_story_standing`, mirroring
#3434's `GMStoryRail` gate), additionally every participant's ballot, the
current node, and the last resolved deed. Picks, votes and resolution stay
on the existing `journal/{instance}/group-pick|group-vote|resolve` actions,
unchanged.

### AGM Claim Lifecycle

| Method | URL | Permission | Description |
|--------|-----|------------|-------------|
| POST | `/api/assistant-gm-claims/{pk}/approve/` | Lead GM or staff | `approve_claim` |
| POST | `/api/assistant-gm-claims/{pk}/reject/` | Lead GM or staff | `reject_claim` |
| POST | `/api/assistant-gm-claims/{pk}/complete/` | Lead GM or staff | `complete_claim` |

### Session Request Actions

| Method | URL | Permission | Description |
|--------|-----|------------|-------------|
| POST | `/api/session-requests/{pk}/create-event/` | Whoever runs the story now, staff (`IsSessionRequestGMOrStaff`) | Bridge to events system |

### Standard ViewSet CRUD

All ViewSets support standard REST verbs (GET list/detail, POST create, PATCH/PUT update, DELETE) subject to permission class rules.

| ViewSet | Base URL | Writable by |
|---------|----------|-------------|
| StoryViewSet | `/api/stories/` | Staff (the story's own row; its parts are below); `set-non-lethal` is the Lead GM's too |
| ChapterViewSet | `/api/chapters/` | Whoever runs the story, staff |
| EpisodeViewSet | `/api/episodes/` | Whoever runs the story, staff |
| BeatViewSet | `/api/beats/` | Whoever runs the story, staff |
| TransitionViewSet | `/api/transitions/` | Lead GM of every story the row touches, staff |
| EpisodeProgressionRequirementViewSet, TransitionRequiredOutcomeViewSet | `/api/episode-progression-requirements/`, `/api/transition-required-outcomes/` | Lead GM of every story the row touches, staff |
| GroupStoryProgressViewSet | `/api/group-story-progress/` | Lead GM of the story, staff; `current_episode` is read-only |
| GlobalStoryProgressViewSet | `/api/global-story-progress/` | Staff only; `current_episode` is read-only |
| AggregateBeatContributionViewSet | `/api/aggregate-beat-contributions/` | Read-only |
| AssistantGMClaimViewSet | `/api/assistant-gm-claims/` | Read-only (AGM creates via custom action) |
| SessionRequestViewSet | `/api/session-requests/` | Read-only |
| StoryNoteViewSet | `/api/story-notes/` | **Append-only** (list + retrieve + create only; PATCH/PUT/DELETE → 405). Access gated by `CanAccessStoryNotes`: staff, story owner, active GM, or Lead GM of the story's primary table. `?story=<id>` filter (`StoryNoteFilter`). `author_account` stamped server-side and read back only as `author_name`. OOC authorial memory — never plain-player-visible |

**Who reads a story's parts (#5693).** `StoryScopedMixin` in `views.py` gives each part's
viewset the rows of the stories the caller may see, through its `story_path`:

- The list of stories (`/api/stories/`, the Browse Stories page) and one story's page, and its
  chapters, episodes, episode scenes, beats and transitions, follow one rule
  (`permissions.stories_readable_by`): a public story, one the acting character takes part in,
  their own, a group's whose table seats them (also when it has ended), and one the caller runs.
  A covenant's story is there for a seated character only while they hold an active role in that
  covenant (#5764); `my-active`, `story list` and `/api/group-story-progress/` ask the same.
- What reaches the people a Group story is about asks `participation.characters_seated_for(story,
  table)`: each seated character once, and on a covenant's story only its members and those who
  take part in it (the members sworn when the story ended still count once a war covenant is
  dissolved). It decides who gets the story's news and its OOC notice, whose level or standing
  completes a beat, who reads the story log, who may give points to a beat, who a missed
  deadline counts and how many players the GM's story reward counts.
- Stakes, resolutions, reward lines, contract activations, protected subjects, progression
  requirements and required outcomes are for the people running the story
  (`permissions.stories_run_by`: its owners and its Lead GM).

**Who runs a story (#5764).** Its owners and the GM of its `primary_table`, now.
`user_owns_or_leads_story(user, story)` is the check, `stories_run_by(user)` the query and
`accounts_running(story)` the list of accounts; every permission and serializer asks one of
these. A GM who takes on a story is not copied into `owners`: when the table or its GM changes, the
new GM runs the story and the former one does not. `drop_former_gm` also takes the former GM
off `owners` and `active_gms`: a GM who made the story's character for the table is among them.
The story's own row stays staff-only to change or delete, except whether it is non-lethal (below).

**Non-lethal stories (#6146, ADR-6146).** A story can kill unless `Story.is_non_lethal` is on.
`POST /api/stories/{id}/set-non-lethal/` sets it, for the Lead GM and staff; the author page has
the switch and players see a badge. It is refused while the story is being played
(`story_is_being_played`: an active scene that runs or is linked to it, an active mission of it, or a
locked contract on an open beat), and while an open beat has a stake wider than Personal or a branch that kills.
`services/lethality.py` answers for play: `is_in_non_lethal_story(sheet)` reads the battle the
character fights in, then the scene in their room, then their missions, and
`story_forbids_death(sheet, attacker)` adds story protection. There a blow stops at 1 health, no
death check kills, stakes stay Personal and nothing pays Legend. `LegendClaim.is_non_lethal`
carries the answer of the place a deed was done, so Legend never depends on where its earner is when
it pays; only a claim with no place and no story asks about the earner.

**Outcomes written beforehand (#6146).** `beats_without_outcomes(beats)` names the open beats that
should say what a win and a loss lead to and do not: any beat with a risk, and in a story that can
kill also every beat of an ending or of a story wider than Local. `BeatSerializer.outcomes_unwritten`
carries it to the story's GMs, and the author page marks the beat. It never stops a beat from
being saved or run.

**Secret beats (#5764).** `beats_seen_by(user, beats)` leaves a SECRET beat out for everybody
except staff, whoever runs its story, and an Assistant GM with an APPROVED claim on that beat.
`/api/beats/`, every beat or stake named in a request, the telnet verbs, the mission journal
and the fight's objective follow it, so a beat that is refused reads like a beat that does not
exist. The approval gives an Assistant GM that one beat to read and mark whatever the story's
privacy is, and nothing else of the story (`beats_approved_for`). The GM of a scene linked to
the beat's episode also knows it there (`scene decisive`). A completed SECRET beat still appears
in the story log. One player does learn of such a beat early: the one whose treasured subject
is at stake on it (#1853), until the beat has an outcome. `story beats` lists it for them as `(Hidden Beat)` with their subject,
`my-pending-signoffs` answers for it, and `story signoff` and `/api/treasured-signoffs/` take
their sign-off (`SignoffBeatField`). None of them says anything else about the beat.

**What writing does not do.** `Beat.outcome` and `Episode.maturity` are read-only on the row:
`mark` and the grading services write the one, `promote` the other. A stake, a branch or a reward
of a locked or completed contract is not deleted (`refuse_closed_contract`), and a chapter, an
episode or a beat is not deleted once a beat in it was completed or got points from a player, an
episode in it was resolved or is the one a run stands on, or a contract in it is open
(`refuse_if_played`). The same goes for a beat that an active mission, an unfinished fight or
battle, or an open scene is running.

**When a session request opens.** `maybe_create_session_request` runs when the story starts or
moves to an episode, when a beat completes, and when a beat or a transition of the running
episode is written. An edit asks only for an episode that never had a request, so one the GM
cancelled stays cancelled.

**Who reads a session request.** Whoever runs the story, the GM named in `assigned_gm`, and
the people whose story it is (`stories_of_characters`): the character of a personal story, the
active members of a group story's table (for a covenant's story, those in the covenant), and
active participants.

Staff read every row. A new viewset over a part of a story uses the mixin. `?search=` on
stories, chapters and episodes reads titles only, because their other text is hidden from
players field by field.

**Who adds to a story.** DRF asks no object permission on a create, so each create serializer
refuses in `validate`: `_refuse_unless_running` (owner or Lead GM) for a chapter or an episode,
`_refuse_unless_lead_gm` for a routing row, which checks every episode and beat it names.

**Who takes a story to a table.** `assign_to_table` needs the caller to lead the destination
table, and the story to have no table or to be at one the caller already leads
(`IsLeadGMOfDestinationTableOrStaff`). Only staff move a global story. A story at
one GM's table reaches another GM through staff, or through the player, who takes it off the
table and then offers it (`offer_to_gm`). `accept_story_offer` refuses a story that has a table
by then. A second offer to a GM who has one waiting raises `StoryGMOfferWaitingError` before the
insert, and `OfferStoryToGMInputSerializer` answers with its sentence (#5837).

`StoryDetail.can_send_ooc` says whether the reader may send the story's OOC notice
(`user_may_send_story_ooc`, the rule `IsStoryLeadGMOrStaff` asks), and `StoryList
.participants_count` is counted by the list query (#5837).

---

## Cross-App Integration

| System | Integration point |
|--------|------------------|
| **character_sheets** | `StoryProgress.character_sheet`, `BeatCompletion.character_sheet`; `CharacterSheet.cached_achievements_held` for beat evaluation; `CharacterSheet.current_level` for `CHARACTER_LEVEL_AT_LEAST` |
| **achievements** | `Beat.required_achievement` FK; `CharacterAchievement` queried for `ACHIEVEMENT_HELD` evaluation; `sheet.invalidate_achievement_cache()` must be called after granting achievements |
| **conditions** | `Beat.required_condition_template` FK; `CONDITION_HELD` asks the character's own conditions (`character.conditions.has_template`), so a condition that has faded to nothing or is suppressed does not count |
| **codex** | `Beat.required_codex_entry` FK; `CharacterCodexKnowledge.status == KNOWN` per RosterEntry for `CODEX_ENTRY_UNLOCKED` evaluation |
| **gm** | `GMProfile` for `resolved_by`, `assigned_gm`, AGM claim actors; `GMTable` for GROUP owner progress and primary_table permission check; `GMTableMembership` for queryset filtering |
| **roster** | `RosterEntry` used in `BeatCompletion.roster_entry` and `AggregateBeatContribution.roster_entry` for audit trail |
| **events** | `SessionRequest.event` FK; `create_event_from_session_request` calls `events.services.create_event` |
| **scenes** | `EpisodeScene` links scenes to episodes; `Persona` used as `host_persona` for session event creation |
| **classes** | `CharacterClassLevel` queried for `CHARACTER_LEVEL_AT_LEAST` evaluation |
| **Era** | `BeatCompletion.era`, `EpisodeResolution.era`, `AggregateBeatContribution.era` — stamped with active era at event time; `Story.created_in_era` for grouping |
| **societies / mechanics / checks (#1770)** | `Beat.risk` + `Beat.target_level` back the stakes-contract engine (`Stake`/`StakeResolution`/`RiskCalibration`/`StakeContractActivation`); `RISK_LEGEND_AWARDS` scaling consumed by `world.mechanics.effect_handlers._legend_award` via `effective_risk_for_beat`; see [stakes.md](stakes.md) |

---

## Pre-Phase-1 Models (unchanged)

### Feedback categories

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `TrustCategory` | An authored dimension a story performance is rated along ("antagonism", "mature themes"). A label for feedback, never a permission: nothing gates on it (#3726). GM trust lives on `GMProfile.level` (gm app, ADR-0097) | `name`, `display_name`, `description`, `is_active` |

### Participation & Feedback

| Model | Purpose |
|-------|---------|
| `StoryParticipation` | Character involvement in a story |
| `StoryFeedback` | Post-story feedback on a player's or GM's participation. GM feedback (`is_gm_feedback=True`) from a served participant with a positive average rating credits the reviewed GM with GM Story Reward XP (#2123) — see `services.feedback.submit_story_feedback` |
| `TrustCategoryFeedbackRating` | Per-category rating within feedback |
| `EpisodeScene` | Links scenes to episodes |
| `CrossoverInvite` | Lead-GM consent to link another GM's story to a shared event (#2002) |
| `BeatCompletion.ran_by_table` | Audit: which table's session actually resolved a beat (#2002) |

## Crossover events (#2002)

Crossover events let multiple GMs' stories share one Event/scene, resolving beats
across stories with credit and Legend flowing back to every participating story.

### Consent flow

A `CrossoverInvite` records a GM's invitation to link another GM's story episode to
a shared event. The lifecycle mirrors `StoryGMOffer` (PENDING → ACCEPTED/DECLINED/WITHDRAWN),
with a partial unique on PENDING per `(event, to_story)`.

- Only a GM who runs the event (its host, a GM of its active scene, or staff) may send
  an invite for it (`is_event_host_gm_or_staff`, #5034).
- **Accepting** creates the `EpisodeScene` link when the scene spawns (or immediately
  if the event already has an active scene) and marks the invited story's Lead GM as
  a scene GM (`SceneParticipation.is_gm=True`).
- Only whoever runs a story may accept/decline an invite for that story.
- Only the inviting GM may withdraw.

### Stakes per story

Each linked beat's contract activates for the participants opting into *that* beat
(existing party-level math and boundary screening per activation). Multi-activation on
one scene is idempotent — `activate_stakes_contract` re-fetches the existing open
activation. The existing `staked_unsatisfied_beats_for_scene` walks all `EpisodeScene`
rows, so a shared scene sees all linked stories' staked beats.

### Credit routing audit

`BeatCompletion.ran_by_table` records which table's session actually resolved a beat.
It defaults to the story's own `gm_table` today; a crossover resolution path may
override it with the resolving table. Read-only; no behavior change.

### Crossover telnet commands

| Subcommand | Purpose |
|---|---|
| `story crossover invite <event-id> story=<id> [episode=<id>] [message=<text>]` | Invite another GM's story into a shared event you run. |
| `story crossover accept <invite-id> [episode=<id>] [note=<text>]` | Accept (invited story's Lead GM only). |
| `story crossover decline <invite-id> [note=<text>]` | Decline (invited story's Lead GM only). |
| `story crossover withdraw <invite-id>` | Rescind an invite you sent. |
| `story crossover list [pending]` | Your sent + received invites. |

## GM story lifecycle (telnet)

The `story` namespace exposes the same lifecycle seams as the web story/episode/beat
endpoints. All subcommands are gated to the story's Lead GM or staff; `mark` may also
be performed by an approved Assistant GM for that beat. `complete`, `resolve`, `promote`,
`mark` and `clock` read their lines through forms (#5350), each reaching its own action; the
other sub-verbs (signoff, protect, clearance, crossover, scope, review-status, surrender) call
story services and keep their handlers until each has an action.

| Subcommand | Action key | Purpose |
|---|---|---|
| `story complete <story>` (a number or a title) | `complete_story` | Explicitly conclude a story. |
| `story resolve <episode> [notes=<notes>]` | `resolve_episode` | Advance the story's active progress through a transition. |
| `story promote <episode>=<pitch\|outline\|plot>` | `promote_episode` | Change the episode's authoring maturity. |
| `story mark <beat_id>=<outcome> [danger=<level>] [notes=<notes>]` | `mark_beat` | Record a GM-marked outcome on a beat. `danger=` declares danger afterwards (#4599), checked with `gm.services.danger_problem`, the same check as the web. |
| `story surrender <story-id>` | — (service-direct) | GM surrenders oversight; story enters "seeking GM" (#2004). |

`story mark`/`story resolve`/`story complete` (and their web-endpoint equivalents,
`BeatViewSet.mark`/`EpisodeViewSet.resolve`) all resolve the acting account's own
`GMProfile` and pass it through as `resolved_by`/credit the GM whose `primary_table`
owns the story — so an approved Assistant GM who marks a beat is credited with GM
Story Reward XP directly, never silently the Lead GM (#2123).

`story clock [<by>]` (`advance_clock`, #3567) is gated differently from the table above -
scene-GM standing on the acting GM's current scene (`IsSceneGMPrerequisite`), not the
story's Lead GM - since it paces the running beat's scene clock, not the story itself.
Spends `n` ticks (default 1) via `AdvanceClockAction`; see "Scene clock" in the Run Beat
section above.

## Player→GM recruitment loop (#2119)

A covenant that wants a GM has a discoverable action, web or telnet: an officer posts an
open, **broadcast** ask (`GroupStoryRequest`), any registered GM sees it in their queue and
claims it, and claiming creates the GROUP-owned `Story` and seats the covenant's active
members at the claiming GM's table in one step. This is deliberately not an extension of
`StoryGMOffer` — that model is a *directed* offer of a pre-existing player-owned CHARACTER
story to one specific GM; a covenant ask has no story yet and is broadcast to the whole GM
pool.

**Model** (`world.stories.models.GroupStoryRequest`): `covenant` FK → `covenants.Covenant`
(CASCADE), `requested_by_account` FK, `message` (broadcast pitch text), `status`
(`GroupStoryRequestStatus`: PENDING/ACCEPTED/WITHDRAWN — no DECLINED, since an open
broadcast has no single decliner), `claimed_by` FK → `gm.GMProfile` (nullable, SET_NULL),
`created_story` FK → `Story` (nullable, SET_NULL), `created_at`/`responded_at`/`updated_at`.
A partial-unique constraint enforces one PENDING request per covenant at a time; the
service layer does not pre-check it — `IntegrityError` is the contract (mirrors
`StoryGMOffer`'s per-(story, GM) constraint), and `RequestGMForCovenantAction` answers it in
words (#5794).

**Authoring gate:** `covenants.CovenantRank.can_request_gm` (new rank flag, mirrors
`can_lead_rituals`) — deliberately a separate authority from `can_invite`, since admitting
a member and petitioning an outside GM for oversight are different decisions. Checked via
`covenants.services.can_request_gm_for_covenant(covenant, *, character_sheet)`, the same
shape as `can_invite_to_covenant`. The request and the withdrawal pass the acting
character's sheet: a rank another of the account's characters holds grants nothing (#5288).

**Services** (`world.stories.services.tables`):
- `request_gm_for_covenant(*, covenant, requested_by_account, message="") ->
  GroupStoryRequest` — rejects a dissolved covenant.
- `claim_group_story_request(*, request, gm_profile, table=None, title="", description="")
  -> GroupStoryRequest` — `table` defaults to the GM's first ACTIVE table (mirrors
  `accept_story_offer`); creates `Story(owner=GROUP, covenant=request.covenant,
  primary_table=table, ...)` + `GroupStoryProgress`; walks the covenant's active
  `CharacterCovenantRole` rows and calls the existing `gm.services.join_table()` with the
  face each member swore under (`sworn_as`), never the one they wear at that moment (#5794)
  — **no schema change to `GMTableMembership`**, which stays deliberately persona-anchored
  (#2119 Decision 4). Sends a narrative
  notification to the requesting account.
- `withdraw_group_story_request(*, request) -> GroupStoryRequest` — PENDING → WITHDRAWN only.

**Actions** (`actions/definitions/gm_stories.py`, REGISTRY backend, `target_type=SELF`,
`costs_turn=False`): `RequestGMForCovenantAction` (`covenant_id`, `message`),
`ClaimGroupStoryRequestAction` (`request_id`, optional `table_id`/`title`/`description`),
`WithdrawGroupStoryRequestAction` (`request_id`). Registered in `actions/registry.py`.
Reachable identically from web (`POST /api/actions/characters/<id>/dispatch/`) and telnet
(`Action().run()`) — deliberately **not** a bespoke DRF `@action`, unlike `StoryGMOffer
.accept/decline/withdraw`, which is precisely why `StoryGMOffer` has no telnet verb.

**Web:** `GroupStoryRequestViewSet` (`GET /api/group-story-requests/`, read-only —
mutation goes exclusively through the dispatch endpoint). Queryset scoping: staff see
all; a GM sees the PENDING queue (any covenant) plus requests they claimed; everyone else
sees only requests for covenants where they hold an active `CharacterCovenantRole`.
`GMQueueView`/`GMDashboardView` gain `open_group_requests` — all PENDING requests,
visible to **any** `IsGMProfile`, not scoped to the GM's existing tables (the discovery
surface a brand-new GM uses to find their first table).

**Telnet:** `commands/covenant.py` — `covenant request-gm <message> [in <covenant>]`,
`covenant withdraw-gm-request [in <covenant>]`. `commands/gm_ops.py`'s `gm dashboard`
gains an "Open group requests: N" line (`[id] <covenant name>`); `gm claim <request-id>`
dispatches `ClaimGroupStoryRequestAction`.

**Leak analysis** (binding — see the issue's spec for the full table): the request
`message` is broadcast to the whole (staff-vetted) GM pool, same trust posture as other
GM-queue fields. Auto-created `GMTableMembership` rows on claim are GM-unilateral:
`join_table` has no step where a player agrees, and the seat opens the character's hooks to
the GM (secrets.md "Hooks and truths"); a member can `gm table leave` / `covenant leave`
afterward. Covenant identity in the open queue is not new exposure
(already public via the covenant list/detail pages).

## GM surrender lifecycle (#2004)

A Lead GM may surrender oversight of a story, clearing its `primary_table`
so the story enters "seeking GM" state — mirroring the player-side
`detach-from-table` flow. The `surrender_character_story(gm, story)` service
(`world/gm/services.py`) validates oversight, stamps GM activity
(`touch_gm_activity`), takes the story off the table through
`detach_story_from_table` (which clears `primary_table` and takes the former GM off `owners` and
`active_gms`, #5764), and notifies the affected player via a narrative SYSTEM message.

- **Web:** `POST /api/stories/{id}/surrender/` (Lead GM or staff). Staff who do not lead the
  story, here and typed, take it off the table through `detach_story_from_table`, with no notice
  in the GM's name. They need no GM profile.
- **Web, the Remove button on a table:** `POST /api/stories/{id}/detach-from-table/` takes the same
  path when the caller is the Lead GM, so the player is told (#5837).
- **Telnet:** `story surrender <story-id>`.
- **A Group story's run follows its table.** Taking the story off a table (or moving it) stops
  that table's `GroupStoryProgress` (`is_active` False, status unchanged). The next table takes
  the run up on the same episode (`tables.assign_story_to_table`). A stopped run is not
  finished, so `complete_story` still forecloses it.
- **Activity stamping:** `touch_gm_activity(gm_profile)` is called from every
  GM-verb service (surrender, episode resolve, stake GM-pick) so
  `GMProfile.last_active_at` tracks recency for idle-table detection.

## Canon-impact review (#2003)

A story-side review axis for world-touching content — stops plots that "could
never canonically happen" before they *pay*, without making staff a bottleneck
for routine table play. See ADR-0101 for the design rationale and ADR-0067's
disambiguation table for how `Story.scope` stays distinct from `Beat.risk`,
`combat.RiskLevel`, and `StakesLevel`.

### `Story.scope`

| Field | Type | Notes |
|-------|------|-------|
| `scope` | ImpactTier | TABLE (default) / REGIONAL / WORLD. Authored by the Lead GM at pitch time; editable until a review is CLEARED, then frozen. |

### `CanonReview`

A staff review of a world-touching story. One PENDING review per story (partial
unique constraint `unique_pending_canon_review_per_story`).

| Field | Type | Notes |
|-------|------|-------|
| `story` | FK → Story (`canon_reviews`) | CASCADE |
| `tier` | ImpactTier | Snapshot of `story.scope` at review time |
| `status` | CanonReviewStatus | PENDING (default) → CLEARED / CHANGES_REQUESTED |
| `reviewer` | FK → accounts.AccountDB (nullable) | Staff account that decided the review |
| `notes` | TextField (blank) | Staff notes (carried back to the Lead GM on CHANGES_REQUESTED) |
| `created_at` / `resolved_at` | DateTimeField | `resolved_at` stamps when status left PENDING |

### Gating — auto-downgrade, never hard-block

Mirrors the stakes pillar-7 pattern (ADR-0077):

- **WORLD tier**: staked beats are UNREADY (`validate_stakes_readiness` adds a
  canon-review problem → effective risk NONE via `StakeContractActivation`;
  the scene still runs, nothing pays) until a CLEARED review exists.
- **GLOBAL-owned WORLD-tier activation**: `create_global_progress` *additionally*
  refuses to activate without a CLEARED review (the one hard block — a GLOBAL
  story moving the metaplot is not auto-downgradable play).
- **REGIONAL tier**: auto-cleared for GMs at EXPERIENCED+ (`GMLevelCap.auto_clear_regional`).
- **TABLE tier**: never reviewed.

### Beat-level escalation heuristic

`escalation_tier_for_story(story)` derives the effective review tier from
authored beat data (never parsed from prose): a GROUP/GLOBAL story whose beats
stake a society-level FACTION subject (`StakeSubjectKind.FACTION` +
`subject_society`) or carry EXTREME declared risk escalates to ≥REGIONAL for
review purposes. Surfaced as a readiness problem, not a hard block; the author's
`scope` on the model is unchanged.

### Review-request loop (#3304)

`ensure_canon_review_for_story(story, gm_profile)` (`canon_review.py`) is the
one orchestrator every seam that can raise a story's canon-review tier routes
through, instead of calling `request_canon_review`/`clear_canon_review`
directly:

- **tier < REGIONAL** (the *escalated* effective tier, from
  `escalation_tier_for_story` — not the raw `scope`): no-op, no review.
- **tier == REGIONAL**: a review is requested; if `gm_profile` is not None and
  its level cap auto-clears REGIONAL, the review is immediately system-cleared
  (`reviewer=None`, notes `"auto-cleared by GM level cap"`) — an auditable
  stamp, not an invisible skip. `clear_canon_review` accepts `reviewer=None`
  for exactly this path; `CanonReviewViewSet.clear` always passes the
  authenticated staff account, so the web API can never produce a
  system-stamped row.
- **tier == WORLD**: always requested, never auto-cleared, at any GM level.

Callers: the web `story scope` path (`StoryViewSet.perform_update`, whenever
a PATCH/PUT changes `scope`), telnet's `story scope` (`_handle_scope`
in `commands/story.py`), and the readiness gate itself
(`stakes._canon_review_problems`, called from every `validate_stakes_readiness`
check) — the last of these uses the *escalated* tier, so a GROUP/GLOBAL story
whose beats trigger the escalation heuristic gets a review even though its
authored `scope` was never manually raised. All three calls are
idempotent (safe on every readiness check / scope save).

### GLOBAL-owned authoring gate (#3304)

`GMLevelCap.allow_global_scope_authoring` gates `POST
/api/stories/{id}/assign-to-owner/` (`AssignStoryInputSerializer`, the
`owner <-> target` invariant neighborhood): a non-staff Lead GM assigning
GLOBAL owner needs a permitting cap row (`_gm_allows_global_scope`, mirrors
`_gm_allows_custom_stakes`'s most-restrictive fallback — no GMProfile or no
cap row refuses); staff bypass unconditionally.

### Queue + verbs

- **Staff queue**: `StaffWorkloadView` (`GET /api/stories/staff-workload/`)
  surfaces `pending_canon_reviews` (aged); rendered on the frontend as the
  `PendingCanonReviewsPanel` on `StaffWorkloadPage` (list, clear with notes,
  request changes — consumes the same `CanonReviewViewSet` actions below).
- **Web verbs**: `CanonReviewViewSet` (`/api/canon-reviews/`) — staff-only
  `list`/`retrieve` + `clear` (approve) and `changes` (request changes) detail
  actions.
- **Telnet**: `canon list|clear <review> [notes=<notes>]|changes <review> notes=<notes>`
  (staff, `perm(Admin)`; a review is named by its number or its story's title; three actions in
  `actions/definitions/canon_review.py`, staff only, `list_canon_reviews`, `clear_canon_review`,
  `request_canon_changes`; a review not pending is refused "That canon review is not pending."), and `story scope <story-id>=<tier>` /
  `story review-status <story-id>` (Lead GM).
- **Notifications**: `clear_canon_review` / `request_changes` fan out a SYSTEM
  `NarrativeMessage` to the GMs who run the story (`accounts_running`).
