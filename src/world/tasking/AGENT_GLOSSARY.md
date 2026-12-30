# Tasking glossary

Domain-local vocabulary for `world/tasking`. Cross-cutting terms live in the
root `AGENT_GLOSSARY_MAP.md`.

- **Task (org task)** — a discrete, deadline-bearing job an organization issues
  against an authored template. Always terminal (COMPLETED/FAILED/EXPIRED).
  _Avoid_: "mission" (a PC-run branching graph in `world/missions`), "job",
  "operation", "assignment" (see Posting). NOT a game-clock cron task — those
  are `CronDefinition`s in `game_clock`.
- **Task template** — the authored definition a task instantiates: check,
  difficulty, duration, target shape, payout routes, risk pool.
- **Dispatch check** — the handler's roll at assignment time; models briefing
  quality. Its success level becomes the **handler margin**
  (`DISPATCH_MARGIN_STEP` tenths of a rank per level) applied to the resolution check.
- **Issue-time difficulty** — `OrgTask.derived_difficulty`: the target every
  roll on the task uses (dispatch, NPC resolution, a PC pickup's checks, read
  through `task_difficulty(task)`), set once when the steward issues it (local
  order at the target's area shifted by the steward's own check, #696 gap 8).
  Only the number is stored, never the roll; the template's static
  `check_difficulty_level` is the fallback when it is null. _Avoid_: "briefing roll"
  (that is the Dispatch check, rolled later by the handler).
- **Resolution check** — the agent's own offscreen roll at deadline; the
  tradecraft. Its outcome tier selects the payout route and grades the risk
  pool.
- **Handler** — the persona running the job: rolls dispatch, physically
  collects, receives payouts. May differ from the task's issuer (cutout play).
- **Agent** — the dispatched `assets.NPCAsset`. Only promoted assets are
  dispatchable (they have real sheets); raw functionaries are not.
  _Avoid_: "asset" alone when the dispatched-on-a-task sense is meant.
- **Outcome route** — a per-outcome-tier payout row on a template. No route for
  a tier = nothing happens (fail closed).
- **Risk pool** — the template's `actions.ConsequencePool`; the ONLY path by
  which tasking compromises or loses an agent (ADR-0092), scoped to the
  dispatched asset via `ResolutionContext.npc_asset`.
- **Posting** — a standing "stay here until recalled" placement; an
  `npc_services.NPCAssignment`, deliberately NOT a task. Tasks end; postings
  persist.
- **Report** — the prose the handler reads once a task resolves; authored per
  route via `report_template` format kwargs `{task}`/`{target}`/`{agent}`.
- **Listener** — an agent on a standing LISTENER `NPCAssignment` in a room;
  one active seat per room. _Avoid_: "spy" (any agent), "informant" (the
  `AssetRoleContext` value).
- **Buzz** — the listener's accrued intel pressure, fed ONLY by the room's
  mechanical residue (scenes, minted secrets — never prose; ADR-0175).
- **Harvest** — one threshold-crossing's catch awaiting physical collection;
  real (a caught Secret), empty (quiet week), or planted (a red herring).
- **Suppress / Flip / Plant** — counterplay verbs: freeze a listener's meter;
  turn one into a double agent; queue a false catch (ACCUSATION-provenance
  secret) on a flipped post.
- **Covert org** — an org whose `Organization.is_covert` is true (#4570: on the
  organization, not its type): hidden from public search, membership mints a
  Secret. Lives in `societies`; the board here is where its work shows.
- **Spymaster** — the parent-org oversight office (`SPYMASTER_OFFICE`): READ
  access over covert children's boards. Not command — that is always the
  child org's rank 1.
