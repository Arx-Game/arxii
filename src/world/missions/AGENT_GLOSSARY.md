# Missions glossary

**Mission**:
An authored branching graph of decision nodes a character undertakes, drawn from a `MissionTemplate` and run as a `MissionInstance` (the live run, whose state is just its current node plus durable snapshots and recorded deeds - no state blob). The umbrella term for the system; "Mission" names the concept, with template-vs-instance distinguishing the static graph from a play-through. As of #3565 (ADR-0258) the underlying node/option/route graph is a shared primitive - the **scenario graph** (see the stories glossary's Scenario / Scenario Graph entry) - and "Mission" names one wrapper around it: the giver economy (`MissionTemplate`'s cooldown, draw weight, era replacement, visibility) and contract bookkeeping (`MissionInstance`'s report style, ransom target). A story beat's body is the same graph in a different wrapper (`StoryScenario`), never a second engine.
_Avoid_: quest, job, task, scenario (reserve "scenario" for the graph wrapped in a story beat rather than a giver - see StoryScenario in the stories glossary).

**MissionTemplate**:
An authored mission: the static node graph (entered at its single entry node) plus its availability metadata — level band, risk tier, draw weight, arc scope, and visibility. The reusable definition that `MissionInstance` runs.
_Avoid_: mission definition, quest template.

**Mission Deed**:
A `MissionDeedRecord` — one recorded consequential act taken within a mission run, attributed to the acting participant's character (moral and narrative consequence follows the actor). Its structured payouts are stored as child `MissionDeedRewardLine` rows rather than a dict.
_Avoid_: deed log, mission action, consequence record.

**Mission Report**:
The after-action step that pays out a mission (#1753). A run that has someone to report to reaches `RESOLVED` at resolution instead of `COMPLETE`, then pauses until the reporter returns to a co-located report-to **Functionary** (the `report_to_role`, #1766) and reports — at which point money is delivered and the run transitions `RESOLVED → COMPLETE`. A run with no report target completes directly at resolution (legend spreads, no coin). Lives in `world.missions.services.report`.
_Avoid_: turn-in, hand-in, mission payout.

**Report Style**:
How the reporter frames the account when reporting (`ReportStyle`), modulating the payout — legend stays flat. **Humble** (understate): +1 Bene resonance, lower fame/prestige, baseline money. **Accurate** (neutral): the promised money + fame/prestige. **Embellished** (aggrandize): a manipulation check against the giver (charm + Persuasion, +Manipulation specialization if held) — success doubles the money, raises fame/prestige, grants +1 Insidia; only offered to a reporter with Persuasion. **Mostly-accurate** (omit incriminating): a Con check; success dodges the heat and society sting a criminal reward line would mint, failure applies them, and fame/prestige never move (#1765).
_Avoid_: spin, brag, framing.

**Trial**:
A mission whose good outcome tiers make a codex entry known, train or grant the technique that entry opens, and apply a cost, all in one consequence (#4343). There is no trial model: a trial is an authored `MissionTemplate` whose CHECK option routes carry consequences using `GRANT_CODEX` with `grants_known`, `TECHNIQUE_TRAINING` and a cost effect (`MAGICAL_SCARS` or `APPLY_CONDITION` on the actor). The save rules live in `world.checks.trial_rules`. A trial never raises level; Legend comes from the mission's ordinary rewards. The word "reveal" is avoided: in the magic glossary it means the ultimates Audere offers.
_Avoid_: reveal, initiation, ordeal (as a model name), perception trial.

**Mission Risk Acknowledgement**:
A `MissionRiskAcknowledgement` row (#1770 PR4) — the accepting persona's on-record "yes, I know this job is dangerous," keyed on (offer, persona) with the template's `risk_tier` snapshotted. Required by `issue_mission` for any template at or above `MISSION_RISK_ACK_TIER` (`world.missions.constants`); missing → the typed `MissionRiskUnacknowledgedError`, which the `npc_resolve` action turns into an informed-consent prompt re-run with `acknowledge_risk=yes`. The mission sibling of combat's `EncounterRiskAcknowledgement` (#777 gate).
_Avoid_: risk waiver, danger consent (consent is the ADR-0024 app), risk opt-out.

**Tale**:
A `MissionRunTale` (#2047) — a player-authored epilogue for a mission run. Free text, one per participant per run, written after the run reaches a terminal status (RESOLVED/COMPLETE/ABANDONED). Permissive-canonicity policy (ADR-0105): canon by default, never parsed for mechanics, never content-gated. On legend-minting runs, the tale seeds the author's `LegendDeedStory` for unstoried `LegendEntry` rows linked to the run's deeds.
_Avoid_: epilogue writeup, story log, mission journal entry (the journal is the ledger; the tale is the narration).

**Non-canonical fabrication**:
An elaboration in a tale that exceeds the character's demonstrated capability. In-world braggadocio — the character told a taller tale than the truth. Not a moderation case; the world reacts accordingly. The braggadocio rule is the containment mechanism (see ADR-0105).
_Avoid_: lie, fabrication, moderation case.

**Support Move**:
A flavored action a co-located participant can declare at a group beat, fanned from their own capabilities (via the ownership oracle, plus predicate-tree legs for distinction/trait combos). A declaration takes the place of the helper's pick/vote in the group flow. The helper rolls their own check; on success the easing enters the resolving check via `perform_check(extra_modifiers=...)`, and on failure a complication can fire on the helper via the existing consequence pipeline. See ADR-0106.
_Avoid_: assist, teamwork action, stat donation (helping is drama, not a bonus transfer).

**Assist Pattern**:
A `MissionAssistPattern` catalog row that auto-offers support moves wherever the run context + qualifier match. Density comes from these patterns; authored gems on specific nodes add to or suppress them. Qualifying moves light up; `rumored` ones show a veiled tease to the whole party.
_Avoid_: assist template, support catalog entry, mission perk.

**Rumored**:
A support move marked with `rumor_text`; the whole party sees the veiled tease even if no one present is qualified. Discovery is part of the fun — the journal shows an unseen-approaches count after resolution.
_Avoid_: hint, foreshadow, locked move (it's a teaser, not a gate).

**Easing**:
Bonus banked on a successful support check, injected into the resolving check via the `extra_modifiers` argument of `perform_check`. Additive aid: it stacks onto the primary actor's roll rather than replacing it.
_Avoid_: assist bonus, donated stat, flat buff (it's banked on a helper's own roll, not a stat hand-off).

**External-Act Beat**:
A `MissionOption` with `option_kind=OptionKind.EXTERNAL_ACT` and `required_act` set to an `ExternalAct` (`TECHNIQUE_CAST`, `THREAD_WOVEN`, `COVENANT_SWORN`, `ANIMA_RITUAL_LEARNED`, `STYLE_CHOSEN`, `world.missions.constants`). Presented like any option (its authored framing shows) but never pickable — it resolves only when the player performs the real, non-mission act it names. `notify_external_act(character_sheet, act)` (`world.missions.services.external_acts`) is the entry point called directly from `weave_thread`, `create_covenant`/`induct_member_via_session`, `use_technique`, `define_anima_ritual` and `choose_combat_style` after each succeeds: a cheap `has_waiting_external_act` EXISTS guard first (so a cast with nothing waiting pays exactly one indexed query, no savepoint), then a savepoint-guarded, log-and-continue `satisfy_external_act` per ADR-0112; durable acts (`THREAD_WOVEN`/`COVENANT_SWORN`/`ANIMA_RITUAL_LEARNED`/`STYLE_CHOSEN`) also fast-forward at `enter_node` when already true, but `TECHNIQUE_CAST` is transient and never fast-forwards. See ADR-0112.
_Avoid_: quest chain, onboarding engine, tutorial system.

**ENCOUNTER Option**:
A `MissionOption` with `option_kind=OptionKind.ENCOUNTER` and `encounter_risk_level` set
(#3565, ADR-0258). Picking it (or a group vote landing on it) creates a `CombatEncounter` and
spawns the option's authored `MissionOptionOpponentLine` roster, pausing the run
(`MissionInstance.is_paused`) until the fight ends. Objective-first: the fight grades its
option's route through `EncounterOutcomeMapping` (`start_encounter_for_option`/
`complete_encounter_for_option`, `world.missions.services.encounter_option`), stamped on
`CombatEncounter.scenario_deed` - never a story beat directly, and never the older
`story_beat`/`BeatOpponentLine` path a beat's own ENCOUNTER *kind* still uses for a
beat-level fight. FLED and ABANDONED are authored tiers here like any other, required content
on the admin sentinel (#3444) alongside #3559's beat-level rows.
_Avoid_: encounter beat (that's `Beat.kind=ENCOUNTER`, a different mechanism at a different
layer - one grades a beat directly, the other grades one option inside a scenario run).

**CONTEST Option**:
A `MissionOption` with `option_kind=OptionKind.CONTEST` (#3568, ADR-0265). The party rolls
`authored_check_type` against `_contest_opposition(option)` alone (#5405)
- `compute_obstacle_rating(opposition_sheet.character, opposition_check_type,
level_override=effective_combat_level(opposition_sheet))` (#5093): an NPC sheet (the usual case)
counts as its level's baseline through `level_opposition`, a level and no points, and only a
player character's sheet counts as her full total on the opposition check. `opposition_sheet` is
an authored `CharacterSheet` (usually an NPC's) whose combat level sets the difficulty; the mission's level and the option's word play no part. That sheet never rolls, never acts, and
carries no state of its own - it is authored data, exactly like an ENCOUNTER option's opponent
lines. `clean()`'s `_contest_errors` requires AUTHORED source, both `authored_check_type` and
`opposition_check_type`, and `opposition_sheet`, and forbids `branch_target` - a CONTEST always
resolves by dice, tiers and routes exactly like a CHECK's.
_Avoid_: opposed roll (the opposition never rolls - only its passive level term enters the
difficulty; an actual two-roll opposed contest was rejected, ADR-0265), resistance check
(that's `compute_resist_increment`, a different mechanism), skill duel.

**Mission level** (#5405):
The level a mission's checks are pitched at: the bottom of its level range, and at least 1 (`mission_level`). An authored check reads its option's difficulty word at this level, and mission Legend prices the threat at it.
_Avoid_: risk tier (how dangerous the mission is declared to be, not a level), level band (the whole range)

**Track Node**:
A `MissionNode` with both `track_successes` and `track_failures` set above zero (`is_track`,
#3568, ADR-0265). Its CHECK/CONTEST options' routes may not set a destination
(`MissionOptionRoute.clean()` forbids `target_node`/`is_random_set` there - "the track
decides"); instead `_route_graded_outcome` hands each graded deed to `_advance_track`, which
counts it (`tier_is_success`) on a per-run `MissionTrackProgress` row and, at a threshold,
calls `_end_track` to route to the node's authored `track_success_target`/
`track_failure_target` (null = terminal, with an authored `track_success_beat_outcome`/
`track_failure_beat_outcome`) via `enter_node`/`_finish_terminal(beat_outcome=)`. `enter_node`
resets the counter to 0/0 on every entry - a re-entered track is a fresh attempt, not a
carried-over one. `clean()` forbids a track node on `ConflictMode.JOINT` (one party attempt
would count as N per-participant attempts) and forbids ENCOUNTER/EXTERNAL_ACT options on a
track (a track's tier comes only from a rolled CHECK or CONTEST deed). The party sees only
`TrackView` (successes/needed/failures/allowed) rendered as pips on `BeatCard`/`GroupBeatCard`
- no opposition sheet, check type, or difficulty number leaks through.
_Avoid_: progress clock, countdown (both name a different mechanism - a story `Beat.clock_size`
(#3567) is a tick count filled by combat rounds/the GM's advance gesture, resolving the beat
EXPIRED when full: beat-scoped and time-driven; a track node counts graded CHECK/CONTEST deeds
at one mission node, run-scoped and roll-driven), stage gate (that's the retired
`SituationChallengeLink.depends_on`, which this replaces).

**Tutorial Chain**:
The seven-`MissionTemplate` new-player arc (`world.seeds.game_content.tutorial.seed_tutorial_dev`, the `"tutorial"` seed cluster) walking a level-1 character through room-trigger and examine-driven grants, an NPC-offered External-Act Beat, a Notice Board pickup, a Directed Summons follow-on, a covenant vow, and a Legend-Risk Floor job. Each template gates the next via the ordinary `has_completed_mission` predicate leaf on `availability_rule` — chain progress is nothing but `MissionInstance` rows; there is no dedicated tutorial-progress model or status. See ADR-0112.
_Avoid_: quest chain, onboarding engine, tutorial system.

**Notice Board**:
A `MissionGiver` with `giver_kind=GiverKind.BOARD` (#2044) — an examinable object (physically placed in a room; the giver's `target` is the board object, not the room) that lists every eligible posting for the viewer at once (preview-then-take), rather than rolling or auto-granting a single offer. `mission take <n>` (telnet, `MissionTakeAction`) and `POST /api/missions/boards/<pk>/take/` re-run eligibility before granting. On web (#3044), a room object flagged `is_mission_board` in the room-state payload opens `MissionBoardDialog` (`frontend/src/missions/components/MissionBoardDialog.tsx`) over the same take endpoint.
_Avoid_: bulletin board, job board, quest board.

**Directed Summons**:
An `OfferSummons` (`world.npc_services.models`, #2050) — a master/NPC-role's wish aimed at one specific persona, riding `NPCServiceOffer`'s existing offer rails (accept delegates to `resolve_offer` → `issue_mission`, eligibility + risk-ack intact). Authored as a `MissionOptionRouteReward` with `sink=DeedRewardSink.FOLLOW_ON_SUMMONS` (`contract_holder_only=True`, a `followon_offer` FK, optional `followon_message`/`followon_expiry_hours`) on a route — the mechanism the tutorial chain uses to hand T4's completion to T5's tutor offer. Declining or lapsing is a recorded act, not a silent no-op.
_Avoid_: quest referral, follow-up mission, forced summons (accepting still goes through the normal offer/consent path).

**Legend-Risk Floor**:
The `LEGEND_REWARD_MIN_TIER` (2 = LOW, `world.missions.constants`) gate: any `MissionOptionRouteReward` with `sink=LEGEND_POINTS`, or `MissionRenownAward` with legend-paying risk, requires its parent `MissionTemplate.risk_tier` to be at or above the floor — enforced in `clean()`, not just convention (reward lines call it on `save()` too; `MissionRenownAward` does not). Any real chance of death qualifies; a routine job pays no Legend (#4599). The tutorial chain's final template (risk_tier=4) is its only rung that pays Legend Points. The solo darkness warning is separate and starts at `SOLO_WARNING_RISK_TIER` (4 = HIGH). See ADR-0107.
_Avoid_: legend gate, high-risk requirement, legend minimum (it's a hard floor, not a soft recommendation).

**Co-Presence (Solo-Darkness) Guard**:
The structural warning-not-lockout stance for legend-tier content (ADR-0107): a solo character can always attempt legend-risk work, but the system is honest that it is "warned-lethal solo" — no party-size gate blocks the attempt, but Durance vow power stays co-presence-enforced (`revalidate_engagements`/`can_engage_membership` dim a Durance vow when no other member of the covenant is in the room with an active scene, `world.covenants`; Court and Battle vows follow their own rules) and from `SOLO_WARNING_RISK_TIER` the risk acknowledgement warns a solo character with no engaged vow. Not a mission-specific mechanism — the missions system is one of its consumers.
_Avoid_: solo lockout, party-size gate, solo penalty (there is no penalty or lockout — only honest lethality and a lit-vow requirement).

**GM-Owned Scenario**:
A `MissionTemplate` a story's own Lead GM authored, rather than staff catalog content -
identified by its `StoryScenario` link (`world.stories`, see that app's glossary). Mission
Studio's authoring viewsets are no longer staff-only: `IsStaffOrScenarioOwner`
(`world.missions.permissions`) opens reads/writes to a GM over their own `StoryScenario`-owned
rows, scoped by `scenario_scope_q` and capped at `max_risk_tier_for(user)`, while staff stay
unrestricted (#3565, ADR-0258). A GM cannot create a bare template directly - only through
`POST /api/beats/{id}/scenario/` (stories app), and cannot take ownership of an existing
catalog template. `MissionGiverViewSet`/`MissionInstanceViewSet` stay staff-only.
_Avoid_: staff template, catalog scenario (a GM-owned scenario is deliberately outside the
catalog - it never appears on boards or in `opportunities_for_character`).

**Graph Problem**:
Something the Mission Studio's graph check (#4558, `GET /api/missions/templates/<id>/graph-check/`) finds wrong with a mission's node graph, each problem carrying a `GraphProblemKind`: no entry node, unreachable node, missing tiers, a joint check with no chart tier and no success or failure route (a branch option on a joint node raises the same kind), encounter without a risk level, random route without candidates. It warns and never blocks a save; a BRANCH or EXTERNAL_ACT option with no route is an ending, not a problem.
_Avoid_: validation error, lint (a problem is advice shown beside the graph, not a refusal).

**MissionTheme** (#5124):
What a mission or one of its options is about, a `MissionTheme` row attached to a `MissionTemplate` or a `MissionOption` (`themes`). It is not a category: categories sort the board, a theme kindles a resonance. A kindling situation names a theme, and taking an option that carries it feeds the kindled resonance. Its `player_text` is the reason line a player reads.
_Avoid_: tag, mission category, topic.
