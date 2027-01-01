# Missions and the scenario graph

Branching quest chains. A character gets a mission with broad objectives, decides at
branching points gated by skills, traits and [predicates](predicates.md), and the
consequences change the world around them. No GM arbitrates: the player picks, and a pick
or a check routes. A run's state is its current node plus snapshots, deeds and consequences
already applied, never a scratch blob.

Code: `src/world/missions/`. Terms: `src/world/missions/AGENT_GLOSSARY.md`. Status:
[roadmap](../roadmap/missions.md). The detailed rules are in the docstrings of the models and
services named here.

## Models

| Layer | Models |
|---|---|
| Authored graph | `MissionTemplate` (summary, epilogue, level band, risk tier, draw weight, visibility, `availability_rule`), `MissionNode`, `MissionOption`, `MissionOptionRoute` (one per outcome tier), `MissionOptionRouteCandidate` (weighted random turns), `MissionOptionRouteReward`, `MissionRenownAward`, `MissionOptionOpponentLine` |
| Sorting and theme | `MissionCategory` (sorts the board), `MissionTheme` (what a mission or option is about; see "Kindled resonances" in [magic.md](magic.md)) |
| Live run (play state) | `MissionInstance`, `MissionParticipant`, `MissionInvite`, `MissionNodeSnapshot`, `MissionDeedRecord`, `MissionDeedRewardLine`, `MissionRewardQueue`, `MissionTrackProgress`, `MissionGroupBallot`, `MissionSupportDeclaration`, `MissionRunTale`, `MissionRiskAcknowledgement` |
| Ways in | `MissionGiver` (`ROOM_TRIGGER`, `ENVIRONMENTAL_DETAIL`, `BOARD`), `MissionGiverCooldown`; NPC offers live in [npc-services.md](npc-services.md) |
| Support catalog | `MissionAssistPattern` (retired with `is_active`, never deleted once used), `MissionNodeSupportOption` |

## Option kinds

`OptionKind` in `constants.py`:

- `BRANCH` routes with no dice.
- `CHECK` rolls, and the outcome tier picks the route. An option is authored, or comes from a
  `mechanics.ChallengeTemplate` whose approaches fan out (`services/challenge_options.py`).
- `CONTEST` is a check whose difficulty is an authored opponent sheet's
  (`resolution._contest_opposition`). The opponent never rolls (ADR-0265).
- `EXTERNAL_ACT` cannot be picked. It resolves when the player does the real act it names
  (`ExternalAct`). The hosts call `external_acts.notify_external_act` (ADR-0112).
- `ENCOUNTER` starts a combat encounter and pauses the run. The fight's result picks the
  route (`services/encounter_option.py`, ADR-0258). It does not grade the story beat by
  itself; only the graph's ending does.

A **track node** (`MissionNode.is_track`) counts successes and failures of its `CHECK` and
`CONTEST` options until one threshold is reached (`resolution._advance_track`). Scenes with
several stages use the graph this way, not a second engine.

## Resolving a run

- `resolution.resolve_option` resolves one option. `resolution.move_to_node` is the one way a
  run reaches a node, and `resolution.finish_run` gives every part of an ending a choice
  reaches.
- Shared runs: `services/multiplayer.py` (`GroupAnswers`, `resolve_group_node`), for
  `GROUP_VOTE` and `JOINT` nodes, with support moves in `services/support.py` (ADR-0106).
- Requests that could collide take `resolution.lock_run`. The cron tasks
  `resolve_expired_group_votes` and `apply_mission_reward_batch` (`services/cron.py`) are
  registered in `world/game_clock/tasks.py`.
- A run pauses while any participant is away: `play.settle_mission_pause`. A pause that a
  scenario fight holds is lifted by the fight's end. Fights and battles have their own rule
  (`players_away`); see
  [combat-resolution-loop.md](../architecture/combat-resolution-loop.md).
- What the player reads: `play._story_text_for` for a step, and
  `resolution.tell_party_the_ending` for the epilogue. A resolution the player's tab did not
  ask for tags the message `missions_changed`, and the web client re-reads its missions. The
  Stories tray and the scene page's `ScenarioCard` keep a finished result until Continue.
- Kindled resonance: `resolve_option` calls `award_kindled_deeds` after a check, and
  `BeatOption.feeds` shows which resonance an option would feed, with no amounts.
- Every mission check passes `mission_situation_ctx` (`services/_situation.py`), so a
  covenant situational perk scoped to a mission or category can fire (ADR-0153).
- Missions charge no action points.

## Reporting and rewards

`report.report_to_role_for` reads `MissionTemplate.report_to_role`, else the accepting
offer's NPC role. With one, a finished run waits at `RESOLVED` until a participant reports to
that NPC's Functionary (`report.report_mission`, `ReportStyle`). Without one, it goes to
`COMPLETE` with no payout. So a template granted by a trigger or a board must set
`report_to_role`, or its authored money is never paid.

Reward lines are routed by `services/rewards.py`. The `RUMOR` sink is not built.

**Reward rule:** `MissionTemplate.reward_group_rule` (`RewardGroupRule`) says how a reward
shared by the party is split. Only `ALL_EQUAL` is built (`BUILT_REWARD_GROUP_RULES`).
`BY_ROLE` and `BY_PARTICIPATION` are planned: the payout raises `NotImplementedError` on
them, so a run of such a mission cannot finish an ending that pays the party. The template
API and the admin form therefore refuse to save either one
(`MissionTemplate.validate_reward_group_rule_is_built`). The Create Mission page still lists
all three, and shows the API's refusal under the "Reward rule" select when a save sends an
unbuilt one. The model still stores all three, so a row saved earlier keeps its rule:
it can be edited through the API when the rule is not sent, and the admin will not save it
until the rule is changed.

**Legend-risk floor (ADR-0107):** a `LEGEND_POINTS` reward or a renown award with any risk
needs a template `risk_tier` of at least `LEGEND_REWARD_MIN_TIER` (2), checked in `clean()`.
`SOLO_WARNING_RISK_TIER` (4) adds a warning for a solo character, and
An NPC offer requires an on-record risk acknowledgement when the template is at
`MISSION_RISK_ACK_TIER` (3) or higher, or when its source beat is staked.

## Ways in and player surfaces

- Triggers and boards: `services/trigger_dispatch.py`, `services/boards.py`. A room or detail
  giver gives nothing to a character who already holds the contract on an active mission of
  that kind. A board take needs the board in the room and no running cooldown.
- Discovery: `services/opportunities.py` (here, nearby, your organizations). It is a map, not
  a way to accept (ADR-0094).
- Story beats: `run.start_scenario_for_scene`; see "Story scenarios" below.
- Web: the journal page (with "Awaiting report" and `ReportMissionDialog`), and in the room
  panel "View Board" (`MissionBoardDialog`), examine-on-expand (the `look` action, which fires
  detail givers, ADR-0213) and "Talk" for NPC placements (`NpcGiversBlock`).
- Telnet: `CmdMission` (`commands/missions.py`) over the actions in
  `actions/definitions/mission_commands.py`.
- API: `/api/missions/journal/` (and its sub-actions), `/api/missions/boards/<pk>/`,
  `GET /api/scenes/{id}/scenario/` ([stories.md](stories.md)).
- A tale (`MissionRunTale`) is a player-written epilogue, canon by default and never parsed
  for mechanics (ADR-0105).
- The seeded Tutorial Chain (`world.seeds.game_content.tutorial`) is seven templates that walk
  a new character through the level 1 loops.

## Story scenarios

A story beat's body is this same graph (ADR-0258). `stories.StoryScenario` owns a
`MissionTemplate`; missions never imports `Story` (ADR-0010). Its fields and the
`POST /api/beats/{id}/scenario/` endpoint are in [stories.md](stories.md).

- `IsStaffOrScenarioOwner` (`permissions.py`) lets a Lead GM author their own story's
  scenarios through the template, node, option, route, candidate and reward viewsets, and
  read categories, outcome tiers and predicate leaves. Givers, instances and template copy and
  assign stay admin-only.
- A non-staff GM's writes are capped by risk tier (`max_risk_tier_for`), and a GM cannot
  create a bare template.
- Ending a run records the beat's outcome: the route's `beat_outcome` if set, else the tier's
  (`services/beat.py`).

## Authoring

- Mission Studio (`/api/missions/...`, `world/missions/urls.py`) is mounted at
  `/staff/missions/` and, for scenarios, at `/stories/scenarios/:id/...`.
- `services/graph_check.py` (`GET /api/missions/templates/<id>/graph-check/`) warns about graph
  problems (`GraphProblemKind`) and never blocks a save.
- A **trial** has no model: it is a mission option whose routes carry codex, training and cost
  effects. The rules are in [checks.md](checks.md); the Trial builder page is
  `web/admin/trial_builder/` (`/admin/_trial_builder/<option>/`, superuser).
- Content export: templates, nodes, options, routes, candidates, rewards, renown awards,
  categories and `MISSION` NPC offers are in `core_management.content_export.CONTENT_MODELS`,
  so a mission graph can be authored as a fixture. An offer's `source_beat` and
  `target_project` are not exported. The Tutorial Chain stays seeded by code.
